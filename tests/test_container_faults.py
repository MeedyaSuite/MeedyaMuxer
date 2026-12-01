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


if __name__ == '__main__':
    unittest.main()
