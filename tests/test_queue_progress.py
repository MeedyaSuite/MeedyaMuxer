# Issue #404: the pure rules for the overall queue progress and the job states.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""The app is Swift and is not launched here. src/QueueProgress.swift is built with tests/queue_progress_check.swift (no
window is opened) and run; the source rules check the file stays pure, is in the build list and that both tabs use the
one shared view. HOME and TMPDIR must be scratch folders. Skipped without swiftc."""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SWIFTC = shutil.which('swiftc')
RULES = (ROOT / 'src' / 'QueueProgress.swift').read_text(encoding='utf-8')
APP = (ROOT / 'src' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')


@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class QueueProgressProgram(unittest.TestCase):
    def test_the_fixed_cases_pass(self):
        with tempfile.TemporaryDirectory() as holder:
            folder = Path(holder).resolve()
            program = folder / 'queue-progress-check'
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
                 '-module-cache-path', str(folder / 'cache'), str(ROOT / 'src' / 'QueueProgress.swift'),
                 str(ROOT / 'tests' / 'queue_progress_check.swift'), '-o', str(program)],
                capture_output=True, text=True, timeout=600)
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            done = subprocess.run([str(program)], capture_output=True, text=True, timeout=120)
            self.assertEqual(done.returncode, 0, done.stdout[-3000:])
            self.assertTrue(done.stdout.strip().endswith('OK'), done.stdout[-1000:])


class QueueProgressSource(unittest.TestCase):
    def test_the_file_is_in_the_build_list_and_stays_pure(self):
        self.assertIn('"$sources/QueueProgress.swift"', BUILD)
        for word in ('import SwiftUI', 'import AppKit', 'UserDefaults', 'NSAlert'):
            self.assertNotIn(word, RULES, word)

    def test_both_tabs_use_the_one_shared_overall_progress_view(self):
        self.assertEqual(len(re.findall(r'QueueOverallProgressView\(', APP)), 2)
        self.assertNotIn('Text(workflow.progressLabel)', APP)

    def test_the_queue_tab_has_a_finished_list_and_a_clear_button(self):
        self.assertIn('Button("Clear Finished"', APP)
        self.assertIn('workflow.finishedJobs', APP)

    def test_the_overall_fraction_comes_from_the_pure_rules_not_a_second_copy(self):
        self.assertIn('QueueProgressMath.fraction(', APP)


if __name__ == '__main__':
    unittest.main()
