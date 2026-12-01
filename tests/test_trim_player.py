# Check that the trim player ends every FFmpeg process it starts.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Builds src/TrimPlayer.swift with a check program and runs it on generated clips. No window is opened.

Skipped without swiftc, FFmpeg and ffprobe. The sound in the clips is silence.
"""
import os
from pathlib import Path
import shutil
import signal
import subprocess
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
FFMPEG = shutil.which('ffmpeg')


def command_of(pid):
    return subprocess.run(['/bin/ps', '-o', 'command=', '-p', pid], capture_output=True, text=True).stdout.strip()


@unittest.skipUnless(FFMPEG and shutil.which('ffprobe') and shutil.which('swiftc'),
                     'swiftc, ffmpeg and ffprobe are needed')
class TrimPlayerProcessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name).resolve()
        cls.program = cls.folder / 'trim-player-check'
        subprocess.run(['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
                        str(ROOT / 'src/TrimPlayer.swift'), str(ROOT / 'tests/trim_player_check.swift'),
                        '-o', str(cls.program)], check=True, capture_output=True, timeout=300)
        one, two, endless = (cls.folder / name for name in ('one.mp4', 'two.mp4', 'endless.mp4'))
        # Long and large enough that FFmpeg fills its pipe long before the clip ends.
        subprocess.run([FFMPEG, '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=640x360:r=25:d=40', '-f', 'lavfi',
                        '-i', 'anullsrc=r=48000:cl=stereo', '-t', '40', '-c:v', 'mpeg4', '-c:a', 'aac', str(one)],
                       check=True, timeout=120)
        shutil.copyfile(one, two)
        os.mkfifo(endless)
        cls.clips = [str(one), str(two), str(endless)]

    def check(self, *extra):
        result = subprocess.run([str(self.program), *self.clips, *extra], capture_output=True, text=True, timeout=180)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout

    def test_stopping_switching_and_closing_leave_no_process(self):
        self.assertIn('PASSED', self.check())

    def test_quitting_leaves_no_process(self):
        lines = dict((line.split(' ', 1) + [''])[:2] for line in self.check('quit').splitlines())
        started = lines['STARTED'].split()
        self.assertGreaterEqual(len(started), 3)
        time.sleep(1)
        # Only a process still working on this test's own files counts, and only such a process is ended.
        left = [pid for pid in started if str(self.folder) + '/' in command_of(pid)]
        for pid in left:
            os.kill(int(pid), signal.SIGKILL)
        self.assertEqual((left, lines['QUIT'].split()), ([], []))


if __name__ == '__main__':
    unittest.main()
