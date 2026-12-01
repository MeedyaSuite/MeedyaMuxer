# Check remux, join and metadata faults that showed up between containers.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Regression tests with small generated files. Each is skipped when its media tools are missing."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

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


if __name__ == '__main__':
    unittest.main()
