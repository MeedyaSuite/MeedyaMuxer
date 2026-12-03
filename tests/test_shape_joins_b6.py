# Joins across picture shapes through the ordinary join (B6, #191, D-101): trims, chapters, subtitles, PCM, HEVC, sound
# placement. Generated clips, real FFmpeg and MKVToolNix, Apple's reader where swiftc is there.
# Copyright © 2026 MWBM Partners. All rights reserved.
import io
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import apple_check
import library_metadata as library
import media_fixtures as media
import picture_shapes
import remux_helper as worker
from test_joining import SoundPositionTests
from test_picture_shapes import video_table

READY = bool(media.FFMPEG and media.has_encoder('libx265') and media.has_encoder('libx264')
             and shutil.which('mkvmerge') and media.has_encoder('aac_at') and apple_check.SWIFTC)
SARS = ('16/15', '64/45', '16/15')


def data_hashes(path, selector):
    text = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', selector, '-show_entries', 'packet=data_hash',
                           '-show_data_hash', 'sha256', '-of', 'csv', str(path)], capture_output=True, text=True).stdout
    return [line.split(',')[1] for line in text.splitlines() if line]


def decoded_shapes(tool, path):
    """The runs of decoded pictures that Apple's reader gives, as the pixel shape each carries (tools/shapecheck.swift)."""
    text = subprocess.run([str(tool), str(path)], capture_output=True, text=True).stdout
    block = text.split('decoded:', 1)[1]
    return [line.split('samples:', 1)[1].strip() for line in block.splitlines() if 'samples:' in line]


class NoRecompressedHevcStartTests(unittest.TestCase):
    def test_a_recompressed_hevc_start_gives_way_in_a_shape_join(self):  # R18 S2
        movie = {'streams': [{'codec_type': 'video', 'codec_name': 'hevc', 'disposition': {}}]}
        other = {'streams': [{'codec_type': 'video', 'codec_name': 'h264', 'disposition': {}}]}
        methods = ['recompress', 'recompress', 'copy']
        choices = [{'method': 'recompress', 'alternative': {'method': 'lead-in'}},
                   {'method': 'recompress', 'alternative': None}, {'method': 'copy'}]
        said = worker.no_recompressed_hevc_start_across_shapes(
            [Path('a.mov'), Path('b.mov'), Path('c.mov')], [movie, other, movie], methods, choices)
        self.assertEqual(methods, ['lead-in', 'recompress', 'copy'])
        self.assertEqual(choices[0], {'method': 'lead-in'})
        self.assertEqual(len(said), 1)
        self.assertIn('Clip 1 (a.mov)', said[0])
        self.assertIn('hidden lead-in', said[0])


@unittest.skipUnless(READY, 'FFmpeg with x264, x265 and Apple AAC, MKVToolNix and swiftc are needed')
class ShapeSoundTests(unittest.TestCase):
    # The sound-position checks of the ordinary join (tests/test_joining.py, SoundPositionTests), run on clips of
    # three picture shapes: 4:3, 16:9, 4:3.
    join = SoundPositionTests.join
    readings = SoundPositionTests.readings
    check = SoundPositionTests.check

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.made = {}
        cls.tool = cls.folder / 'shapecheck'
        built = subprocess.run([apple_check.SWIFTC, '-O', '-module-cache-path', str(cls.folder / 'cache'),
                                str(Path(__file__).resolve().parents[1] / 'tools' / 'shapecheck.swift'), '-o',
                                str(cls.tool)], capture_output=True, text=True)
        if built.returncode:
            cls.tool = None

    def clips(self, kind, codec):
        if (kind, codec) not in self.made:
            extension = 'mov' if codec == 'pcm' else 'mp4'
            self.made[kind, codec] = [
                media.make_clip(self.folder / f'{kind}-{codec}-{n}.{extension}', kind, n, codec=codec, bursts=True,
                                sar=sar) for n, sar in enumerate(SARS)]
        return self.made[kind, codec]

    def descriptions(self, output):
        _, sizes, described, entries = video_table(output)
        pasp = [struct.unpack('>II', dict(library.atoms(payload[picture_shapes.PAYLOAD_HEAD:]))[b'pasp'])
                for _, payload in entries]
        return sizes, described, pasp

    CASES = ((media.H264, 'aac', False, ('.mp4', '.mov')), (media.H264, 'aac', True, ('.mp4', '.mov')),
             (media.HEVC, 'aac', False, ('.mov',)), (media.HEVC, 'aac', True, ('.mov',)),
             (media.H264, 'pcm', False, ('.mov',)), (media.H264, 'pcm', True, ('.mov',)))

    def test_every_section_is_in_its_own_shape_and_in_step(self):
        for kind, codec, trim, outputs in self.CASES:
            clips = self.clips(kind, codec)
            for extension in outputs:
                with self.subTest(video=kind, sound=codec, trim=trim, output=extension):
                    output, planned, text = self.join(clips, f'{kind}-{codec}-{trim}{extension}', trim)
                    self.assertIn('differ in picture shape', text)
                    # Sound at each join sits on its own pictures within a millisecond (Apple: two pictures), so
                    # the 5.3 ms a join used to add to each later clip is gone.
                    worst = self.check(clips, clips, output, planned, media.KINDS[kind][1], trim)
                    self.assertEqual(set(worst), {'Apple', 'by time', 'one run'})
                    sizes, described, pasp = self.descriptions(output)
                    self.assertEqual(pasp, [(16, 15), (64, 45)])
                    self.assertEqual(sorted(set(described)), [1, 2])
                    # 4:3, 16:9, 4:3: the third section uses the first description again.
                    self.assertEqual(described[0], 1)
                    self.assertEqual(described[-1], 1)
                    self.assertEqual(len([1 for a, b in zip(described, described[1:]) if a != b]), 2)
                    self.assertEqual(len(sizes), len(described))
                    if self.tool:
                        # Apple's reader decodes each section in its own shape: 4:3, 16:9, 4:3 (R18 S2).
                        runs = decoded_shapes(self.tool, output)
                        self.assertEqual(len(runs), 3, runs)
                        self.assertEqual(runs[0], runs[2])
                        self.assertNotEqual(runs[0], runs[1])

    def test_whole_clips_keep_every_video_and_sound_packet(self):
        clips = self.clips(media.H264, 'aac')
        output, planned, text = self.join(clips, 'identical.mp4', False)
        for selector in ('v', 'a'):
            wanted = [h for clip in clips for h in data_hashes(clip, selector)]
            self.assertEqual(data_hashes(output, selector), wanted, selector)
        self.assertEqual([p.name for p in self.folder.iterdir() if p.name.startswith('.meedya')], [])


@unittest.skipUnless(media.FFMPEG and media.has_encoder('libx264') and shutil.which('mkvmerge'),
                     'FFmpeg with x264 and MKVToolNix are needed')
class ShapeJoinOtherTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.mp4 = [media.make_clip(cls.folder / f'p{n}.mp4', media.H264, n, seconds=3, sar=sar)
                   for n, sar in enumerate(SARS[:2])]
        # MKV sources with chapters and a subtitle track.
        cls.mkv = [media.add_text(clip, cls.folder / f'{clip.stem}.mkv', cues=[(100, 900, f'cue {n}')],
                                  chapters=[(0, 1500, f'one {n}'), (1500, 3000, f'two {n}')])
                   for n, clip in enumerate(cls.mp4)]

    def job(self, function, clips, name, trims=None):
        job = {'sources': [str(c) for c in clips], 'destination': str(self.folder / name)}
        if trims:
            job['trims'] = trims
        out, failed = io.StringIO(), None
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', out), \
                patch.object(worker, 'report_failure') as report:
            try:
                function(job)
            except SystemExit:
                failed = str(report.call_args.args[1])
        return out.getvalue(), failed

    def test_chapters_and_subtitles_from_mkv_clips_are_kept(self):
        text, failed = self.job(worker.run_join_job, self.mkv, 'text.mp4')
        self.assertIsNone(failed, text)
        movie = worker.probe(self.folder / 'text.mp4')
        # MP4 may also list its chapter text track as a data track.
        self.assertEqual([t['codec_type'] for t in movie['streams']][:3], ['video', 'audio', 'subtitle'])
        self.assertEqual(len(movie['chapters']), 4)
        _, _, described, entries = video_table(self.folder / 'text.mp4')
        self.assertEqual(sorted(set(described)), [1, 2])

    def test_clips_that_differ_in_frame_rate_as_well_as_shape_join_with_every_picture(self):
        # Measured on 2 December 2026: 25 and 29.97 a second, 4:3 then 16:9, join into MP4 with every check passing.
        clips = []
        for number, (rate, sar) in enumerate((('25', '16/15'), ('30000/1001', '64/45'))):
            path = self.folder / f'rate{number}.mp4'
            media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
                      f'testsrc=s=720x576:r={rate}:d=3', '-f', 'lavfi', '-i', 'sine=f=440:d=3:r=48000', '-c:v',
                      'libx264', '-g', '25', '-vf', f'setsar={sar}', '-c:a', 'aac', path)
            clips.append(path)
        text, failed = self.job(worker.run_join_job, clips, 'rates.mp4')
        self.assertIsNone(failed, text)
        output = self.folder / 'rates.mp4'
        _, sizes, described, entries = video_table(output)
        self.assertEqual(sorted(set(described)), [1, 2])
        self.assertEqual(len(sizes), sum(len(data_hashes(clip, 'v')) for clip in clips))
        self.assertEqual(data_hashes(output, 'v'), [h for clip in clips for h in data_hashes(clip, 'v')])

    def test_clips_of_one_shape_with_different_encoder_settings_are_refused(self):
        # R18 S1: the third clip shares the first one's shape but not its setup data, so it would not decode.
        odd = self.folder / 'odd.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.mp4[0], '-c:v', 'libx264', '-x264-params',
                  'cabac=0', '-c:a', 'copy', odd)
        clips = [self.mp4[0], self.mp4[1], odd]
        for function in (worker.run_join_job, worker.run_join_check):
            with self.subTest(function=function.__name__):
                text, failed = self.job(function, clips, 'setup.mp4')
                self.assertIn('different encoder settings', failed or '')
        self.assertFalse((self.folder / 'setup.mp4').exists())

    def test_a_shape_stated_only_by_the_file_wrapper_is_refused_early(self):
        # R18 minor 1: copying with -aspect changes only the wrapper, so there is no picture of the new shape to lift.
        wrapped = self.folder / 'wrapped.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.mp4[0], '-c', 'copy', '-aspect', '16:9', wrapped)
        for function in (worker.run_join_job, worker.run_join_check):
            with self.subTest(function=function.__name__):
                text, failed = self.job(function, [self.mp4[0], wrapped], 'wrapped-out.mp4')
                # The video states 16:15 itself and the wrapper says another shape: both are named (R19-A M3).
                self.assertIn('Clip 2 (wrapped.mp4) states one picture shape in its file wrapper', failed or '')
                self.assertIn('a different one inside the video (16:15)', failed or '')
        self.assertFalse((self.folder / 'wrapped-out.mp4').exists())

    def test_an_output_named_shapes_joins(self):
        # R18 minor 2: the work file of the shape step no longer takes the name an output may have.
        text, failed = self.job(worker.run_join_job, self.mp4, 'shapes.mp4')
        self.assertIsNone(failed, text)
        self.assertTrue((self.folder / 'shapes.mp4').exists())

    def test_a_file_that_does_not_decode_cleanly_stops_the_join(self):
        broken = self.folder / 'broken.mp4'
        data = bytearray(self.mp4[0].read_bytes())
        for at in range(len(data) // 3, len(data) // 3 + 4000, 7):
            data[at] ^= 0xFF
        broken.write_bytes(bytes(data))
        with self.assertRaisesRegex(ValueError, '(cannot be decoded|may be damaged).*Nothing was joined'):
            worker.verify_every_picture_decodes(broken)
        worker.verify_every_picture_decodes(self.mp4[0])

    def test_a_join_across_shapes_into_mkv_is_still_refused(self):
        text, failed = self.job(worker.run_join_job, self.mp4, 'refused.mkv')
        self.assertIn('MKV can declare only one picture shape', failed)
        self.assertFalse((self.folder / 'refused.mkv').exists())

    def test_clips_that_also_differ_in_size_are_refused(self):
        big = self.folder / 'big.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=640x360:r=30:d=2',
                  '-c:v', 'libx264', '-vf', 'setsar=64/45', big)
        text, failed = self.job(worker.run_join_job, [self.mp4[0], big], 'size.mp4')
        self.assertTrue(failed)
        self.assertFalse((self.folder / 'size.mp4').exists())

    def test_a_join_check_says_ready_for_trims_across_shapes(self):
        text, failed = self.job(worker.run_join_check, self.mp4, 'x.mp4', [{'start': '1'}, {}])
        self.assertIsNone(failed, text)
        line = next(line for line in text.splitlines() if line.startswith('MEEDYA_JOIN_CHECK='))
        self.assertTrue(json.loads(line.split('=', 1)[1])['ready'])


if __name__ == '__main__':
    unittest.main()
