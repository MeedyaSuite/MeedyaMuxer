# Reproduce and check the review findings of #183 (R13): joins across picture shapes, television recordings, the
# raw-packet sidecar. One test group per finding.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Real FFmpeg and MKVToolNix on small generated clips, in a temporary folder. Nothing is played."""
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import broadcast_fixtures as fixtures
import plain_copy
import remux_helper as worker

READY = bool(shutil.which('ffmpeg') and shutil.which('ffprobe') and shutil.which('mkvmerge'))


def ffmpeg(*arguments):
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-nostdin', *map(str, arguments)], check=True)


def clip(path, sar, audio=('-c:a', 'aac'), size='720x576', extra=()):
    ffmpeg('-f', 'lavfi', '-i', f'testsrc=s={size}:r=25:d=2', '-f', 'lavfi', '-i', 'sine=f=440:d=2:r=48000',
           '-c:v', 'libx264', '-bf', '2', '-vf', f'setsar={sar}', *audio, *extra, '-fflags', '+bitexact', path)
    return path


@unittest.skipUnless(READY, 'FFmpeg and MKVToolNix are needed')
class ReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)

    def job(self, sources, name, function=None, **more):
        job = {'sources': [str(s) for s in sources], 'destination': str(self.folder / name), **more}
        out, failed = io.StringIO(), None
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', out), \
                patch.object(worker, 'report_failure') as report:
            try:
                (function or worker.run_join_job)(job)
            except SystemExit:
                failed = str(report.call_args.args[1])
        return out.getvalue(), failed

    def test_s1_sound_the_old_route_could_not_hold_is_joined_or_refused_in_plain_words(self):
        # B6: the ordinary join carries PCM across a change of shape; ALAC and FLAC are refused by its own sound
        # rules, with a reason that does not mention a transport stream, and nothing is saved.
        for label, extension, audio in (('pcm', '.mov', ('-c:a', 'pcm_s16le')), ('alac', '.mov', ('-c:a', 'alac')),
                                        ('flac', '.mkv', ('-c:a', 'flac'))):
            first = clip(self.folder / f's1-{label}-43{extension}', '16/15', audio)
            second = clip(self.folder / f's1-{label}-169{extension}', '64/45', audio)
            for output in ('.mp4', '.mov'):
                with self.subTest(sound=label, output=output):
                    name = f's1-{label}{output}'
                    text, failed = self.job([first, second], name)
                    if label == 'pcm':
                        self.assertIsNone(failed, text)
                        codecs = [s['codec_name'] for s in json.loads(subprocess.run(
                            ['ffprobe', '-v', 'error', '-show_entries', 'stream=codec_name', '-of', 'json',
                             str(self.folder / name)], capture_output=True, text=True).stdout)['streams']]
                        self.assertEqual(codecs, ['h264', 'pcm_s16le'])
                    else:
                        self.assertTrue(failed and 'transport stream' not in failed, (failed, text))
                        self.assertFalse((self.folder / name).exists())
        self.assertEqual([p.name for p in self.folder.iterdir() if p.name.startswith('.meedya')], [])

    def test_s1_sound_a_transport_stream_holds_still_joins(self):
        first, second = (clip(self.folder / f's1-aac-{n}.mp4', sar) for n, sar in ((43, '16/15'), (169, '64/45')))
        text, failed = self.job([first, second], 's1-aac.mp4')
        self.assertIsNone(failed, text)
        streams = json.loads(subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'stream=codec_type',
                                             '-of', 'json', str(self.folder / 's1-aac.mp4')],
                                            capture_output=True, text=True).stdout)['streams']
        self.assertEqual([s['codec_type'] for s in streams], ['video', 'audio'])

    def test_s2_clips_of_another_size_are_not_joined_as_a_change_of_shape(self):
        first = clip(self.folder / 's2-small.mp4', '1/1', size='1280x720')
        second = clip(self.folder / 's2-large.mp4', '1/1', size='1920x1080')
        self.assertIsNone(worker.shape_only_differences(worker.read_join_inputs([first, second])))
        text, failed = self.job([first, second], 's2-size.mp4')
        self.assertNotIn('picture shapes kept', text)
        self.assertFalse((self.folder / 's2-size.mp4').exists())

    def test_s2_turned_clips_are_not_joined_across_shapes_with_their_turn_dropped(self):
        turned = []
        for sar in ('16/15', '64/45'):
            plain = clip(self.folder / f's2-plain-{sar[:2]}.mov', sar)
            path = self.folder / f's2-turned-{sar[:2]}.mov'
            ffmpeg('-display_rotation:v:0', '90', '-i', plain, '-c', 'copy', '-fflags', '+bitexact', path)
            turned.append(path)
        self.assertIsNone(worker.shape_only_differences(worker.read_join_inputs(turned)))
        text, failed = self.job(turned, 's2-turned.mov')
        self.assertNotIn('picture shapes kept', text)

    def test_s2_a_change_of_aspect_alone_is_still_the_shape_route(self):
        first, second = (clip(self.folder / f's2-same-{n}.mp4', sar) for n, sar in ((43, '16/15'), (169, '64/45')))
        self.assertTrue(worker.shape_only_differences(worker.read_join_inputs([first, second])))

    def test_s2_details_of_a_later_clip_that_differ_need_approval_across_shapes(self):
        # The ordinary join keeps the first clip's recording details; a later clip's different ones are lost, so the
        # join asks first (as it does for clips of one shape).
        clips = []
        for sar, number, title in (('16/15', 43, 'Holiday'), ('64/45', 169, 'Garden')):
            plain = clip(self.folder / f's2d-{number}-plain.mov', sar)
            path = self.folder / f's2d-{number}.mov'
            ffmpeg('-i', plain, '-c', 'copy', '-metadata', f'title={title}',
                   '-metadata', 'creation_time=2026-05-06T10:00:00Z', '-movflags', 'use_metadata_tags',
                   '-fflags', '+bitexact', path)
            clips.append(path)
        text, failed = self.job(clips, 's2d-refused.mov')
        self.assertTrue(failed and 'recording details would not be kept' in failed, (failed, text))
        self.assertFalse((self.folder / 's2d-refused.mov').exists())
        text, failed = self.job(clips, 's2d-approved.mov', acceptDetailLoss=True)
        self.assertIsNone(failed, text)
        text, failed = self.job(clips, 's2d-x.mov', function=worker.run_join_check)
        line = next(line for line in text.splitlines() if line.startswith('MEEDYA_JOIN_CHECK='))
        self.assertTrue(json.loads(line.split('=', 1)[1])['notices'])

    def test_s3_a_recording_that_changes_shape_is_not_joined_into_mp4_or_mov_in_one_shape(self):
        changing = self.folder / 's3-changing.ts'
        fixtures.make_continuous(changing, seconds=2)
        steady = self.folder / 's3-steady.ts'
        fixtures.make_recording(steady, seconds=2, aspect='4:3')
        for extension in ('.mp4', '.mov'):
            with self.subTest(extension=extension):
                text, failed = self.job([changing, steady], f's3-joined{extension}')
                self.assertTrue(failed and 'changes its picture shape partway' in failed, (failed, text))
                self.assertFalse((self.folder / f's3-joined{extension}').exists())
        other = self.folder / 's3-other.ts'
        fixtures.make_recording(other, seconds=2, aspect='4:3', frequency=300)
        text, failed = self.job([steady, other], 's3-checked.mp4', function=worker.run_join_check)
        self.assertIsNone(failed, text)
        text, failed = self.job([changing, steady], 's3-checked-changing.mov', function=worker.run_join_check)
        self.assertTrue(failed and 'changes its picture shape partway' in failed, (failed, text))

    def damaged_recording(self, name, lead=b'', stray_at=None):
        fixtures.make_recording_with_subtitles(self.folder / f'{name}-clean.ts', seconds=3)
        data = (self.folder / f'{name}-clean.ts').read_bytes()
        if stray_at is not None:
            data = data[:188 * stray_at] + b'\x00' + data[188 * stray_at:]
        (self.folder / f'{name}.ts').write_bytes(lead + data)
        return self.folder / f'{name}.ts'

    def test_s4_the_sidecar_finds_its_place_again_after_a_stray_byte(self):
        clean = self.folder / 's4-clean.ts'
        fixtures.make_recording_with_subtitles(clean, seconds=3)
        broken = self.damaged_recording('s4-stray', stray_at=30)
        skipped = [0]
        found = [pid for pid, _, _ in worker.raw_packets(broken, skipped)]
        self.assertEqual(skipped[0], 1)
        self.assertEqual(found, [pid for pid, _, _ in worker.raw_packets(clean)])
        # The copy says so and does not let the original go to the Trash.
        log = []
        with self.assertRaises(RuntimeError) as caught:
            worker.copy_plain(broken, self.folder / 's4-stray.mkv', log.append)
        self.assertIn('Do not delete the original', str(caught.exception))
        side = self.folder / 's4-stray - data.ts'
        kept = [pid for pid, _, _ in worker.raw_packets(side)]
        every = [pid for pid, _, _ in worker.raw_packets(clean)]
        self.assertTrue(set(kept) - {0})
        for pid in set(kept):
            self.assertEqual(kept.count(pid), every.count(pid), hex(pid))
        self.assertTrue(any('did not fit' in line for line in log), log)

    def test_s4_a_recording_that_starts_with_junk_bytes_is_copied(self):
        junk = self.damaged_recording('s4-junk', lead=b'JUNK' * 7)
        skipped = [0]
        list(worker.raw_packets(junk, skipped))
        self.assertEqual(skipped[0], 28)
        log = []
        with self.assertRaises(RuntimeError) as caught:
            worker.copy_plain(junk, self.folder / 's4-junk.mp4', log.append)
        self.assertIn('did not fit', str(caught.exception))
        self.assertNotIn('not laid out', str(caught.exception))
        self.assertTrue((self.folder / 's4-junk.mp4').exists())

    def test_minor_the_side_speaker_note_does_not_say_six_channels_for_five(self):
        note = plain_copy.LABEL_NOTE.format(number=1, layout='5.0(side)', usual=plain_copy.USUAL_LAYOUTS['5.0(side)'])
        self.assertNotIn('six', note)
        self.assertIn('five-channel', note)

    def test_minor_the_newest_installed_copy_is_used_not_the_first_folder_with_one(self):
        folders = []
        for name, version in (('old', '95.0'), ('new', '103.0')):
            folder = self.folder / f'tools-{name}'
            folder.mkdir()
            program = folder / 'mkvmerge'
            program.write_text(f'#!/bin/sh\necho "mkvmerge v{version} (\'fake\') 64-bit"\n')
            program.chmod(0o755)
            folders.append(str(folder))
        worker.mkv_tool_version.cache_clear()
        with patch.object(worker, 'MKV_INSTALLED_DIRECTORIES', tuple(folders)), \
                patch.object(worker, 'bundled_mkv_directory', return_value=self.folder / 'nothing-bundled'):
            path, kind, version = worker.choose_mkv_tool('mkvmerge')
        self.assertEqual((Path(path).parent.name, kind, version), ('tools-new', 'installed', (103, 0)))
        worker.mkv_tool_version.cache_clear()

    def test_175_a_join_with_no_subtitle_cue_in_any_section_is_refused_clearly_for_mp4_and_works_for_mkv(self):
        import media_fixtures as media
        from test_exact_sections import sections_joined
        clips = [media.add_text(media.make_clip(self.folder / f'cue{n}.mp4', media.H264, n, seconds=3),
                                self.folder / f'cue{n}.mkv', cues=[(2500, 2900, 'late')]) for n in range(2)]
        trims = [(clips[0], None, '1'), (clips[1], None, '1')]
        sections_joined(trims, self.folder / 'cue-joined.mkv', times=True)
        with self.assertRaises(AssertionError) as caught:
            sections_joined(trims, self.folder / 'cue-joined.mp4', times=True)
        self.assertIn('has no cues in what is being saved', str(caught.exception))
        self.assertNotIn('EBML', str(caught.exception))
        self.assertFalse((self.folder / 'cue-joined.mp4').exists())


if __name__ == '__main__':
    unittest.main()
