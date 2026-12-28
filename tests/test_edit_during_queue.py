# Trim and Chapters while a queue runs (D-528, issue #691).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""A compiled check of the pure file-use rules (tests/file_use_check.swift) and source checks of how the window uses them.
The app is not launched here and no window is opened."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from swift_source import app_source

ROOT = Path(__file__).resolve().parents[1]
APP = app_source()
ROW = (ROOT / 'src' / 'apple' / 'InputFileRow.swift').read_text(encoding='utf-8')


def function(signature):
    """The text of one function of the app, from its header to the closing brace at the same indent."""
    start = APP.index(signature)
    return APP[start:APP.index('\n    }\n', start)]


@unittest.skipUnless(shutil.which('swiftc'), 'swiftc is needed')
class FileUseProgram(unittest.TestCase):
    # Scenario: build the pure rules with their fixed cases and run them. A failure means a running job's file could be
    # opened, or a save could go ahead over a file a job now uses.
    def test_the_fixed_cases_pass(self):
        with tempfile.TemporaryDirectory() as holder:
            folder = Path(holder).resolve()
            program = folder / 'file-use-check'
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
                 '-module-cache-path', str(folder / 'cache'), str(ROOT / 'src' / 'apple' / 'QueueJobs.swift'),
                 str(ROOT / 'tests' / 'file_use_check.swift'), '-o', str(program)],
                capture_output=True, text=True, timeout=600)
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            done = subprocess.run([str(program)], capture_output=True, text=True, timeout=120)
            self.assertEqual(done.returncode, 0, done.stdout[-3000:])
            self.assertTrue(done.stdout.strip().endswith('OK'), done.stdout[-1000:])


class Wiring(unittest.TestCase):
    # Scenario: the buttons are open while a queue runs, and every way in goes through the file-use check.
    def test_buttons_follow_the_queue_not_every_run(self):
        self.assertIn('!workflow.editsAllowedNow', ROW)
        self.assertNotIn('workflow.running', ROW[ROW.index('func inputRowButtons'):ROW.index('Edit Options…')])
        self.assertIn('var editsAllowedNow: Bool { !running || queueRunning }', APP)

    # Scenario: Trim and Chapters refuse a file a job uses, saying why in one line.
    def test_opening_checks_the_file_use_rule(self):
        self.assertIn('fileUseRefusal(source, replacing: false)', function('func openTrim('))
        chapters = function('func showChapters(')
        self.assertIn('fileUseRefusal(source, replacing: !forRemux)', chapters)
        self.assertIn('forRemux ? editsAllowedNow : !running', chapters)
        self.assertIn('workflow.openTrim(of: source)', APP)
        self.assertNotIn('workflow.trimmingRemux = RemuxTrimTarget', APP + ROW)

    # Scenario: a save is checked again at save time and refused with the edits kept.
    def test_save_is_rechecked(self):
        self.assertIn('FileUseRules.saveRefusal(', function('func showChapters('))

    # Scenario: each job is looked at again as it starts, and the queue says why it waits and bounces the Dock.
    def test_start_recheck_and_waiting_line(self):
        self.assertIn('editorHolds(upcoming)', APP)
        self.assertIn('Waiting for you: close the editor to continue', APP)
        self.assertIn('requestUserAttention(.criticalRequest)', function('private func catalogQuestionChanged('))
        self.assertIn('!catalogSheetVisible', function('private func catalogQuestionChanged('))

    # Scenario: the Mac cannot shut down while the Remuxing trim window is open.
    def test_finish_blocker_covers_the_remuxing_trim_window(self):
        blocker = APP[APP.index('fileprivate var finishBlocker'):]
        blocker = blocker[:blocker.index('return nil')]
        self.assertIn('trimmingRemux != nil', blocker)


if __name__ == '__main__':
    unittest.main()
