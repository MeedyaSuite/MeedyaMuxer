# Dropped folders and mixed drops: media is added, everything else is named with its reason (D-531, D-546, D-484).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Run with: PYTHONPATH=src/engine:src/apple:tests /usr/bin/python3 -m unittest test_dropped_files

Compiles src/apple/DroppedFiles.swift with tests/dropped_files_check.swift (no window; the app is never launched), makes temporary folders
holding hidden files, a package, links, disc folders, a disc image and 150 files, and lets the Swift program walk them. The source checks
below hold the app's four ways of adding files to one shared path. Skipped without swiftc."""
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from swift_source import app_source

ROOT = Path(__file__).resolve().parents[1]
APPLE = ROOT / 'src' / 'apple'
SWIFTC = shutil.which('swiftc')
APP = app_source()
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')


class WalkOnRealFolders(unittest.TestCase):
    """The pure rules, run by a compiled program on real temporary folders."""

    @classmethod
    def setUpClass(cls):
        if not SWIFTC:
            raise unittest.SkipTest('swiftc is not installed')
        cls.base = tempfile.mkdtemp(prefix='dropped-files-')
        mixed = Path(cls.base) / 'mixed'
        (mixed / 'Sub').mkdir(parents=True)
        for name in ('a.mkv', 'b.mp4', 'notes.txt', 'pic.jpg', '.hidden.mkv', '.DS_Store'):
            (mixed / name).write_bytes(b'x')
        (mixed / 'Sub' / 'c.mkv').write_bytes(b'x')
        (mixed / 'Sub' / 'd.mp3').write_bytes(b'x')
        (mixed / 'Thing.app' / 'Contents').mkdir(parents=True)
        (mixed / 'Thing.app' / 'Contents' / 'inside.mkv').write_bytes(b'x')
        os.symlink(mixed / 'a.mkv', mixed / 'Link.mkv')
        os.symlink(mixed / 'Sub', mixed / 'LinkDir')
        (mixed / 'Movie' / 'VIDEO_TS').mkdir(parents=True)
        (mixed / 'Movie' / 'inside-disc.mkv').write_bytes(b'x')
        (mixed / 'image.iso').write_bytes(b'x')
        many = Path(cls.base) / 'many'
        many.mkdir()
        for number in range(1, 151):
            (many / f'f{number}.mkv').write_bytes(b'x')
        cls.program = os.path.join(cls.base, 'dropped-files-check')
        built = subprocess.run(['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
                                '-module-cache-path', os.path.join(cls.base, 'cache'), str(APPLE / 'DroppedFiles.swift'),
                                str(ROOT / 'tests' / 'dropped_files_check.swift'), '-o', cls.program],
                               capture_output=True, text=True, timeout=900)
        assert built.returncode == 0, built.stderr[-3000:]

    @classmethod
    def tearDownClass(cls):
        """Remove only what this class made."""
        shutil.rmtree(cls.base, ignore_errors=True)

    def test_the_walk_and_the_wording(self):
        # Scenario: hidden files, a package, links, discs, a disc image and 150 files are sorted, and every item is kept or named.
        done = subprocess.run([self.program, self.base], capture_output=True, text=True, timeout=120)
        self.assertEqual((done.returncode, done.stdout.strip().splitlines()[-1]), (0, 'OK'), done.stdout)


class OneSharedPath(unittest.TestCase):
    """The four ways of adding files go through one function, off the main thread, and the build knows the new file."""

    def test_the_file_is_built_into_the_app(self):
        # Scenario: a file missing from the compile list would break the build.
        self.assertIn('DroppedFiles.swift', BUILD)
        self.assertIn('DroppedFiles.swift', (ROOT / 'tests' / 'test_dropped_files.py').read_text(encoding='utf-8'))

    def test_every_entry_uses_the_shared_intake(self):
        # Scenario: Add Files, the drop, Open With and the Add Clips / metadata pickers all call intake, so skipped items are always named.
        for entry in ('func addFiles()', 'func dropFiles(', 'func openFiles(', 'func addJoinClips()', 'func chooseMetadataSource()'):
            start = APP.index(entry)
            body = APP[start:start + 6500]
            self.assertIn('intake(', body, entry)

    def test_the_walk_is_off_the_main_thread(self):
        # Scenario: a big folder must not freeze the window while it is walked.
        text = APP[APP.index('private func intake('):]
        self.assertRegex(text[:2500], r'DispatchQueue\.global\(qos: \.userInitiated\)\.async')
        self.assertIn('DroppedFiles.scan(', text[:2500])

    def test_the_disc_check_comes_first(self):
        # Scenario: one dropped disc still opens the disc sheet before any folder is walked (D-484).
        drop = APP[APP.index('func dropFiles('):APP.index('fileprivate func openFiles(')]
        self.assertLess(drop.index('DiscRules.classify'), drop.index('self.intake('))
        opened = APP[APP.index('fileprivate func openFiles('):]
        self.assertLess(opened.index('DiscRules.classify'), opened.index('intake('))

    def test_the_big_folder_question_and_the_quiet_line(self):
        # Scenario: over 100 files asks first; the skipped are named in one line shown on every tab, with no pop-up for them.
        self.assertIn('DroppedFiles.needsAsk(', APP)
        self.assertIn('DroppedFiles.question(', APP)
        self.assertIn('droppedNote', APP)
        shown = APP.index('if let note = workflow.droppedNote')
        self.assertLess(shown, APP.index('switch workflow.tab', shown))
        # The line is not an alert: the only alert in intake is the big-folder question.
        intake = APP[APP.index('private func intake('):APP.index('private func intake(') + 6000]
        self.assertEqual(intake.count('NSAlert()'), 1)


if __name__ == '__main__':
    unittest.main()
