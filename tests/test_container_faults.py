# Check remux, join and metadata faults that showed up between containers.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Regression tests with small generated files. Each is skipped when its media tools are missing."""
import io
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import remux_helper as worker

FFMPEG = shutil.which('ffmpeg') and shutil.which('ffprobe')
# Named colours, so that MP4 and MOV can record the picture's range.
PICTURE = ('-vf', 'setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709,format=yuv420p',
           '-c:v', 'libx264')
VIDEO = ('-f', 'lavfi', '-i', 'testsrc=s=160x120:r=25:d=1')
SOUND = ('-f', 'lavfi', '-i', 'sine=d=1:r=48000')


def has_encoder(name):
    return bool(FFMPEG) and f' {name} ' in subprocess.run(
        ('ffmpeg', '-hide_banner', '-encoders'), capture_output=True, text=True).stdout


@unittest.skipUnless(FFMPEG, 'FFmpeg is not installed')
class GeneratedFileTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def make(self, name, *arguments):
        target = self.folder / name
        subprocess.run(('ffmpeg', '-v', 'error', '-nostdin', '-y', *map(str, arguments), str(target)),
                       check=True, capture_output=True)
        return target


class RawAv1Tests(GeneratedFileTests):
    @unittest.skipUnless(has_encoder('libsvtav1'), 'No AV1 encoder')
    def test_raw_av1_is_copied_and_verified(self):
        source = self.make('raw.obu', *VIDEO, '-c:v', 'libsvtav1', '-preset', '12', '-f', 'obu')
        for extension in ('.mkv', '.mp4'):
            with self.subTest(extension=extension):
                output = self.folder / f'copy{extension}'
                worker.copy_plain(source, output, lambda _: None)
                self.assertTrue(output.is_file())


class OpusMovTests(unittest.TestCase):
    def test_mov_refuses_opus_before_any_work(self):
        movie = {'format': {'format_name': 'matroska,webm'},
                 'streams': [{'index': 0, 'codec_type': 'audio', 'codec_name': 'opus'}]}
        with self.assertRaisesRegex(RuntimeError, 'MOV cannot copy Opus'):
            worker.check_mux_compatibility(movie, '.mov')
        for extension in ('.mp4', '.mkv'):
            worker.check_mux_compatibility(movie, extension)


class OpusRemuxTests(GeneratedFileTests):
    @unittest.skipUnless(has_encoder('libopus'), 'No Opus encoder')
    def test_opus_is_refused_for_mov_at_planning(self):
        source = self.make('opus.mkv', *VIDEO, *SOUND, *PICTURE, '-c:a', 'libopus')
        output = self.folder / 'opus.mov'
        with self.assertRaisesRegex(RuntimeError, 'MOV cannot copy Opus with FFmpeg. Use MP4 or MKV.'):
            worker.remux(source, output, lambda _: None)
        self.assertFalse(output.exists())
        worker.remux(source, self.folder / 'opus.mp4', lambda _: None)


class PlainPcmLayoutTests(unittest.TestCase):
    def movie(self, container, layout, channels):
        track = {'index': 0, 'codec_type': 'audio', 'codec_name': 'pcm_s16le', 'channels': channels,
                 'disposition': {}}
        if layout:
            track['channel_layout'] = layout
        return {'format': {'format_name': container}, 'streams': [track]}

    def test_only_plain_mono_and_stereo_may_go_unnamed_in_mkv(self):
        for layout, channels in (('mono', 1), ('stereo', 2)):
            worker.verify_metadata(self.movie('mov,mp4', layout, channels),
                                   self.movie('matroska,webm', None, channels))
        for layout, channels, container in (('downmix', 2, 'matroska,webm'), ('5.1', 6, 'matroska,webm'),
                                            ('stereo', 2, 'mov,mp4')):
            with self.subTest(layout=layout, container=container), \
                    self.assertRaisesRegex(RuntimeError, 'channel layout'):
                worker.verify_metadata(self.movie('mov,mp4', layout, channels),
                                       self.movie(container, None, channels))


class PcmRemuxTests(GeneratedFileTests):
    def test_mono_and_stereo_pcm_mov_become_mkv(self):
        for channels in (1, 2):
            with self.subTest(channels=channels):
                source = self.make(f'pcm{channels}.mov', *VIDEO, *SOUND, *PICTURE, '-c:a', 'pcm_s24le',
                                   '-ac', channels, '-fflags', '+bitexact')
                output = self.folder / f'pcm{channels}.mkv'
                worker.remux(source, output, lambda _: None)
                self.assertTrue(output.is_file())


class HearingImpairedFlagTests(unittest.TestCase):
    def movie(self, container, brand=None, **flags):
        track = {'index': 0, 'codec_type': 'subtitle', 'codec_name': 'mov_text', 'disposition': flags}
        return {'format': {'format_name': container, 'tags': {'major_brand': brand} if brand else {}},
                'streams': [track]}

    def test_captions_counts_as_hearing_impaired_only_where_the_container_says_so(self):
        mkv = self.movie('matroska,webm', hearing_impaired=1, captions=0)
        mp4 = self.movie('mov,mp4', 'isom', hearing_impaired=1, captions=1)
        mov = self.movie('mov,mp4', 'qt  ', hearing_impaired=1, captions=0)
        for before, after in ((mkv, mp4), (mp4, mkv), (mp4, mov), (mov, mp4)):
            worker.verify_metadata(before, after)

    def test_other_flag_changes_still_fail(self):
        cases = (
            (self.movie('matroska,webm', hearing_impaired=1, captions=0),
             self.movie('mov,mp4', 'isom', hearing_impaired=0, captions=1)),
            (self.movie('matroska,webm', hearing_impaired=0, captions=0),
             self.movie('mov,mp4', 'isom', hearing_impaired=1, captions=1)),
            (self.movie('matroska,webm', hearing_impaired=1, captions=0, forced=1),
             self.movie('mov,mp4', 'isom', hearing_impaired=1, captions=1, forced=0)),
            (self.movie('mov,mp4', 'isom', hearing_impaired=1, captions=1),
             self.movie('mov,mp4', 'isom', hearing_impaired=1, captions=0)),
        )
        for before, after in cases:
            with self.assertRaisesRegex(RuntimeError, 'disposition'):
                worker.verify_metadata(before, after)


class HearingImpairedRemuxTests(GeneratedFileTests):
    def test_marked_subtitle_survives_mp4_and_mov(self):
        words = self.folder / 'words.srt'
        words.write_text('1\n00:00:00,200 --> 00:00:00,800\n[door slams]\n', encoding='utf-8')
        source = self.make('marked.mkv', *VIDEO, *SOUND, '-i', words, *PICTURE, '-c:a', 'aac', '-c:s', 'srt',
                           '-disposition:s:0', 'forced+hearing_impaired', '-metadata:s:s:0', 'language=eng')
        first = self.folder / 'first.mp4'
        worker.remux(source, first, lambda _: None)
        for name, origin in (('second.mov', first), ('third.mp4', self.folder / 'second.mov')):
            output = self.folder / name
            worker.remux(origin, output, lambda _: None)
            flags = worker.probe(output)['streams'][2]['disposition']
            self.assertEqual((flags['hearing_impaired'], flags['forced']), (1, 1), name)


class RecordedDateTests(unittest.TestCase):
    def test_reads_one_date_in_utc(self):
        def movie(value):
            return {'format': {'tags': {'creation_time': value}}}

        self.assertEqual(worker.recorded_date(movie('2019-03-04T05:06:07.000000Z')), '2019-03-04T05:06:07Z')
        self.assertEqual(worker.recorded_date(movie('2019-03-04T05:06:07+01:00')),
                         '2019-03-04T04:06:07Z')
        for value in ('', 'yesterday', '2019-03-04T05:06:07Z;2020-01-01T00:00:00Z'):
            self.assertIsNone(worker.recorded_date(movie(value)))


@unittest.skipUnless(shutil.which('mkvmerge'), 'MKVToolNix is not installed')
class JoinDateTests(GeneratedFileTests):
    def join(self, extension, dated, merge=True):
        draft = self.make(f'draft-{extension[1:]}-{dated}-{merge}.mkv', *VIDEO, *SOUND, *PICTURE, '-c:a', 'ac3')
        clips = [draft.with_name(f'{name}-{draft.name}') for name in ('one', 'two')]
        # Clips written by MKVToolNix join with it again, which is the route that dated the file.
        for clip in clips:
            subprocess.run(('mkvmerge', '-q', *(('--date', '2019-03-04T05:06:07Z') if dated else ('--no-date',)),
                            '-o', str(clip), str(draft)), check=True, capture_output=True)
        output = self.folder / f'joined-{dated}-{merge}{extension}'
        finder = worker.find_tool
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), \
                patch.object(worker, 'find_tool', side_effect=lambda name, places:
                             None if name == 'mkvmerge' and not merge else finder(name, places)), \
                patch('sys.stdout', new_callable=io.StringIO) as printed:
            worker.run_join_job({'sources': list(map(str, clips)), 'destination': str(output)})
        self.assertEqual('FFmpeg stream copy' in printed.getvalue(), not merge)
        return worker.probe(output)['format'].get('tags', {}).get('creation_time')

    def test_a_join_adds_no_date(self):
        for extension, merge in (('.mkv', True), ('.mkv', False), ('.mp4', True)):
            with self.subTest(extension=extension, merge=merge):
                self.assertIsNone(self.join(extension, False, merge))

    def test_a_join_keeps_the_first_clips_date(self):
        for extension, merge in (('.mkv', True), ('.mkv', False), ('.mp4', True)):
            with self.subTest(extension=extension, merge=merge):
                self.assertTrue(self.join(extension, True, merge).startswith('2019-03-04T05:06:07'))


if __name__ == '__main__':
    unittest.main()
