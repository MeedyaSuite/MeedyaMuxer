# Issue #404: the pure rules for the overall queue progress and the job states.
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# This test module protects the queue progress rules in src/apple/QueueProgress.swift. It has two halves: one compiles
# and runs a small Swift program against the real rules file, and the other reads the app source as plain text to
# pin structural promises (the rules file stays free of UI code, is in the build list, and both tabs share one view).

"""The app is Swift and is not launched here. src/apple/QueueProgress.swift is built with tests/queue_progress_check.swift (no
window is opened) and run; the source rules check the file stays pure, is in the build list and that both tabs use the
one shared view. HOME and TMPDIR must be scratch folders. Skipped without swiftc."""
# Path gives object-style file paths instead of string juggling.
from pathlib import Path
# re is used below to count how many times a view is constructed in the app source.
import re
# shutil.which finds the swiftc compiler on PATH (None when it is missing).
import shutil
# subprocess runs the Swift compiler and then the compiled check program.
import subprocess
# tempfile gives a throw-away folder so the compiled program never lands in the repository.
import tempfile
# unittest is the standard test framework used by the whole tests folder.
import unittest
from swift_source import app_source

# Repository root: this file is tests/<name>.py, so parents[1] is the folder above tests/.
ROOT = Path(__file__).resolve().parents[1]
# Location of the Swift compiler, or None; used to skip the compile test when Swift is not installed.
SWIFTC = shutil.which('swiftc')
# Text of the pure queue-progress rules file, read once so the source tests can search it.
RULES = (ROOT / 'src' / 'apple' / 'QueueProgress.swift').read_text(encoding='utf-8')
# Text of the main app file, searched to prove the tabs use the shared progress view.
APP = app_source()
# Text of the build script, searched to prove the rules file is compiled into the app.
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')


# Class: runs the real Swift rules through a compiled check program. It protects the arithmetic of overall queue
# progress and the job state rules, because a wrong fraction would show users a misleading progress bar. Skipped
# when swiftc is not installed so the suite still runs on machines without Xcode tools.
@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class QueueProgressProgram(unittest.TestCase):
    # Scenario: build QueueProgress.swift together with tests/queue_progress_check.swift and run the result.
    # A failure means either the rules no longer compile on their own or one of the fixed cases in the Swift check
    # program now gives a different answer (the program prints the failing case on stdout).
    def test_the_fixed_cases_pass(self):
        # A temporary folder holds the compiled program and the module cache, and is deleted afterwards.
        with tempfile.TemporaryDirectory() as holder:
            # resolve() turns any symlinked temp path into the real one so compiler paths are stable.
            folder = Path(holder).resolve()
            # Where the compiled check executable will be written.
            program = folder / 'queue-progress-check'
            # Compile the rules file plus the check main file into one executable; capture output for messages.
            built = subprocess.run(
                # -parse-as-library lets the check file hold top-level types; warnings are hidden to keep output short.
                ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
                 # A private module cache keeps the compile away from the user's real cache.
                 '-module-cache-path', str(folder / 'cache'), str(ROOT / 'src' / 'apple' / 'QueueProgress.swift'), str(ROOT / 'src' / 'apple' / 'LossNotice.swift'), str(ROOT / 'src' / 'apple' / 'SettingsStore.swift'),
                 # The check program and the output path complete the swiftc command line.
                 str(ROOT / 'tests' / 'queue_progress_check.swift'), '-o', str(program)],
                # Ten minutes is generous because the first Swift compile on a cold machine can be slow.
                capture_output=True, text=True, timeout=600)
            # A non-zero exit means the compile failed; the tail of stderr shows the compiler's complaint.
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            # Run the freshly built program; it exits non-zero and prints details if any case fails.
            done = subprocess.run([str(program)], capture_output=True, text=True, timeout=120)
            # Exit code 0 is the program's claim that every fixed case passed.
            self.assertEqual(done.returncode, 0, done.stdout[-3000:])
            # The program must also end with the word OK, so a program that exits 0 without running cases fails.
            self.assertTrue(done.stdout.strip().endswith('OK'), done.stdout[-1000:])


# Class: text-level checks on the Swift sources. They protect the design promises of issue #404: the rules file is
# pure logic (no UI), it is built into the app, and both queue tabs use one shared progress view.
class QueueProgressSource(unittest.TestCase):
    # Scenario: look at the build script and the rules file text. A failure means the file fell out of the build
    # list (the app would not compile) or UI/storage code leaked into the pure rules (they could no longer be
    # tested without a window).
    def test_the_file_is_in_the_build_list_and_stays_pure(self):
        # The quoted path must appear in BuildApp.command's compile list.
        self.assertIn('"$apple_src/QueueProgress.swift"', BUILD)
        # These imports and types would tie the rules to the UI or to saved settings.
        for word in ('import SwiftUI', 'import AppKit', 'UserDefaults', 'NSAlert'):
            # The word is passed as the message so a failure names which forbidden item was found.
            self.assertNotIn(word, RULES, word)

    # Scenario: count constructions of the shared view in the app source. A failure means a tab again draws its
    # own progress text, so the two tabs could disagree about overall progress.
    def test_both_tabs_use_the_one_shared_overall_progress_view(self):
        # Exactly two uses: one per tab. The regex escapes the bracket so it matches the call, not a declaration.
        self.assertEqual(len(re.findall(r'QueueOverallProgressView\(', APP)), 2)
        # The old per-tab label must be gone.
        self.assertNotIn('Text(workflow.progressLabel)', APP)

    # Scenario: look for the finished-jobs list and its button in the app text. A failure means users lost the
    # way to see finished jobs or to clear them.
    def test_the_queue_tab_has_a_finished_list_and_a_clear_button(self):
        # The button title users see.
        self.assertIn('Button("Clear Finished"', APP)
        # The data source that feeds the finished list.
        self.assertIn('workflow.finishedJobs', APP)

    # Scenario: look for the call into the pure rules. A failure means the fraction is computed by a second,
    # separate copy of the maths that the Swift check program does not cover.
    def test_the_overall_fraction_comes_from_the_pure_rules_not_a_second_copy(self):
        # The app must call the tested function by name.
        self.assertIn('QueueProgressMath.fraction(', APP)


    # Scenario (D-527): finished rows know where they saved and where their log is; the Queue tab offers Show in Finder and Show Log.
    def test_finished_rows_offer_show_in_finder_and_show_log(self):
        self.assertIn('var savedPath: String? = nil', RULES)
        self.assertIn('var logPath: String? = nil', RULES)
        self.assertIn('Button("Show in Finder")', APP)
        self.assertIn('Button("Show Log")', APP)
        # The rows are made with the saved file and the worker's log path.
        # A disc save may become an MKV, so the saved path is the worker's own when it gave one (S2).
        self.assertIn('savedPath: savedPath, logPath: workerLogPath', APP)
        self.assertIn('let savedPath = discSaved?.path ?? job.folder.appendingPathComponent(job.outputName).path', APP)
        # A failed row keeps its log path in the saved queue, as an optional key so older files still load.
        store = (ROOT / 'src' / 'apple' / 'QueueStore.swift').read_text(encoding='utf-8')
        self.assertIn('var logPath: String? = nil', store)
        self.assertIn('SavedPutBack(job: record($0), note: row.note, logPath: row.logPath)', APP)
        self.assertIn('static let currentVersion = 3', store)


# Standard idiom: running this file directly runs its tests.
if __name__ == '__main__':
    # Start the unittest runner.
    unittest.main()
