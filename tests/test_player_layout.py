# The chapter editor's player and the trim player are generously sized (D-139): measured on the real views.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""tests/player_layout_check.swift is built with the app's chapter and player files. It hosts the real chapter editor and
trim player in windows that are never ordered front, at the size each opens at on four screens, and reads the size of the
picture area the views themselves report. The clips are made here with FFmpeg's test pattern; nothing is played. Divider
settings are held in memory, and tests/preference_guard.py checks that nothing appeared in the real ~/Library/Preferences.

Set MEEDYA_LAYOUT_PICTURES to an existing folder to also save a picture of each window.

HOME and TMPDIR must be scratch folders when this runs. Skipped without swiftc, FFmpeg and ffprobe."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import preference_guard

SRC = ROOT / 'src'
SWIFTC = shutil.which('swiftc')
FFMPEG = shutil.which('ffmpeg')
ARCH = subprocess.run(['/usr/bin/uname', '-m'], capture_output=True, text=True).stdout.strip()
FILES = ('ChapterModel.swift', 'LossNotice.swift', 'ChapterPlayer.swift', 'ChapterEditor.swift', 'EditionFilterSheet.swift', 'LanguageSuggestionField.swift', 'ChapterPictures.swift',
         'TrimPlayer.swift', 'ResizableSheet.swift', 'SettingsStore.swift', 'PaneSplit.swift', 'OutputPump.swift', 'ChapterWorkerStream.swift')


class NeverShown(unittest.TestCase):
    def test_the_check_never_brings_a_window_forward_or_plays(self):
        text = (ROOT / 'tests' / 'player_layout_check.swift').read_text(encoding='utf-8')
        for forbidden in ('orderFront', 'makeKeyAndOrderFront', 'orderFrontRegardless', '.activate(ignoringOtherApps',
                          'togglePlay', 'runModal'):
            self.assertNotIn(forbidden, text)
        self.assertIn('setActivationPolicy(.prohibited)', text)


@unittest.skipUnless(SWIFTC and FFMPEG and shutil.which('ffprobe'), 'swiftc, FFmpeg and ffprobe are needed')
class RealViews(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        holder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(holder.cleanup)
        root = Path(holder.name).resolve()
        (root / 'main.swift').write_text((ROOT / 'tests' / 'player_layout_check.swift').read_text(encoding='utf-8'),
                                         encoding='utf-8')
        cls.program = root / 'player-layout-check'
        built = subprocess.run(
            ['/usr/bin/xcrun', 'swiftc', '-swift-version', '5', '-suppress-warnings', '-target', f'{ARCH}-apple-macos13.0',
             '-module-cache-path', str(root / 'cache'), *[str(SRC / name) for name in FILES],
             str(ROOT / 'tests' / 'memory_settings.swift'), str(root / 'main.swift'), '-o', str(cls.program)],
            capture_output=True, text=True, timeout=900)
        if built.returncode:
            raise RuntimeError(built.stderr[-3000:])
        cls.clip = cls.make(root / 'wide.mp4', '1920x1080')
        cls.narrow = cls.make(root / 'narrow.mp4', '1280x720')

    @staticmethod
    def make(path, size):
        subprocess.run([FFMPEG, '-v', 'error', '-f', 'lavfi', '-i', f'testsrc2=s={size}:r=25:d=2', '-c:v', 'mpeg4', '-q:v', '3',
                        str(path)], check=True, timeout=120)
        return path

    def run_mode(self, *arguments):
        pictures = os.environ.get('MEEDYA_LAYOUT_PICTURES')
        command = [self.program, *arguments]
        if pictures and arguments[0] != 'rules':
            if len(arguments) == 2:
                command.append('-')
            command.append(pictures)
        done = preference_guard.run(self, command, timeout=400)
        sys.stderr.write(''.join(line + '\n' for line in done.stdout.splitlines()
                                 if line.startswith(('MEASURED', 'DECODED', 'ERRORS'))))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr[-3000:])
        self.assertEqual(done.stdout.strip().splitlines()[-1], 'PASSED', done.stdout)

    def test_the_chapter_editor_gives_the_player_the_room(self):
        self.run_mode('editor', self.clip, SRC / 'remux_helper.py')

    def test_the_trim_player_opens_large(self):
        self.run_mode('trim', self.clip)

    def test_the_decoding_width_and_the_cache_budget(self):
        self.run_mode('rules', self.narrow)


if __name__ == '__main__':
    unittest.main()
