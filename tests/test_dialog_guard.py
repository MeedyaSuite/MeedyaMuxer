# A worker the app did not start must never show a window (#433), and a question that is shown names its job.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""No network and no real dialog. The two-Ghosts catalog replies from test_catalog_auto stand in for an unsure lookup."""
# Path builds the file path of the project source folder.
from pathlib import Path
# sys lets us extend the import path and hide the unittest module in some tests.
import sys
# unittest is the standard test framework.
import unittest
# patch temporarily replaces things in the worker so no real dialog or process is started.
from unittest.mock import patch

# Make the application source importable.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Make the tests folder importable for test_catalog_auto.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# The worker module whose dialog functions are under test.
import remux_helper as worker
# Fixtures with fake catalog replies for two shows called Ghosts.
import test_catalog_auto as auto


# Protects the rule that a worker not started by the app (for example run by hand or by a test) must never open a window (#433).
# Failure means a stray run could pop up osascript dialogs on the person's screen.
class RealDialogGuard(unittest.TestCase):
    # Scenario: a test run that reaches the real dialog function. Failure means a test could open a real window.
    def test_a_test_run_that_reaches_the_real_dialog_function_fails_loudly(self):
        # Even with a run token present, tests must stub the dialog; here nobody did, so the guard must raise.
        # Even with a run token set, a test must patch the dialog; osascript is never started.
        # Pretend the app's run token exists and replace subprocess.run so any attempt to start osascript is detected.
        with patch.object(worker, 'RUN_TOKEN', 'TOKEN'), patch.object(worker.subprocess, 'run') as run:
            # The call must raise RuntimeError.
            with self.assertRaises(RuntimeError):
                # Ask for a dialog.
                worker.dialog('display dialog (item 1 of argv)', 'hello')
        # No process was started.
        run.assert_not_called()

    # Scenario: the test-only switch ALLOW_TEST_OSASCRIPT. It is off by default and only lifts the unittest refusal, not the other rules. Failure means the guard could be bypassed.
    def test_the_test_only_switch_is_off_by_default_and_only_lifts_the_unittest_refusal(self):
        # The switch is off by default.
        self.assertFalse(worker.ALLOW_TEST_OSASCRIPT)
        # Part 1: switch off, so the dialog is refused.
        # Switch off: a dialog script is refused and osascript is never started.
        # Token present and subprocess.run stubbed.
        with patch.object(worker, 'RUN_TOKEN', 'TOKEN'), patch.object(worker.subprocess, 'run') as run:
            # Must raise RuntimeError.
            with self.assertRaises(RuntimeError):
                # Ask for a dialog.
                worker.dialog('display dialog (item 1 of argv)', 'hello')
        # Nothing was started.
        run.assert_not_called()
        # Part 2: switch on but no run token, so the separate dialogs_allowed rule refuses and the answer is None (Cancel).
        # Switch on, but no run token: the other rule (dialogs_allowed) still refuses, answering Cancel.
        # Switch on, no token, refusal already logged, a non-app terminal, and subprocess.run stubbed.
        with patch.object(worker, 'ALLOW_TEST_OSASCRIPT', True), patch.object(worker, 'RUN_TOKEN', None), \
                patch.object(worker, 'dialog_refusal_logged', True), patch.object(worker.subprocess, 'run') as run, \
                patch.dict(worker.os.environ, {'TERM_PROGRAM': 'other'}):
            # The answer is None (Cancel).
            self.assertIsNone(worker.dialog('display dialog (item 1 of argv)', 'hello'))
        # Nothing was started.
        run.assert_not_called()
        # Part 3: switch on and a token, so the command is reached (stubbed, so no window).
        # Switch on and a run token: the command is reached (mocked here, so no window).
        # Switch on, token present, subprocess.run stubbed.
        with patch.object(worker, 'ALLOW_TEST_OSASCRIPT', True), patch.object(worker, 'RUN_TOKEN', 'TOKEN'), \
                patch.object(worker.subprocess, 'run') as run:
            # Pretend osascript succeeded.
            run.return_value.returncode = 0
            # Pretend it printed OK.
            run.return_value.stdout = 'OK\n'
            # The dialog returns the printed text without the newline.
            self.assertEqual(worker.dialog('display dialog (item 1 of argv)', 'hello'), 'OK')
        # The command was run exactly once.
        run.assert_called_once()

    # Scenario: no token and not a test: the dialog is refused, answers Cancel (None) and logs just once. Failure means windows could open or the log would fill up.
    def test_without_the_app_the_dialog_is_refused_and_answers_cancel(self):
        # Collect progress messages.
        lines = []
        # Hide the test harness so the non-test code path runs.
        # Hide the test harness so the non-test branch runs: no token and not a watched Terminal.
        # Restore sys.modules afterwards, with no token, the logged flag reset, subprocess.run stubbed, progress captured and a non-app terminal.
        with patch.dict(sys.modules), patch.object(worker, 'RUN_TOKEN', None), \
                patch.object(worker, 'dialog_refusal_logged', False), \
                patch.object(worker.subprocess, 'run') as run, patch.object(worker, 'progress', lines.append), \
                patch.dict(worker.os.environ, {'TERM_PROGRAM': 'other'}):
            # Remove 'unittest' from sys.modules so the worker believes it is not under test.
            del sys.modules['unittest']
            # First question: refused, answer None.
            self.assertIsNone(worker.dialog('display dialog (item 1 of argv)', 'hello'))
            # Second question: refused again.
            self.assertIsNone(worker.dialog('display dialog (item 1 of argv)', 'again'))
        # No process was started.
        run.assert_not_called()
        # Only one log line, not one per question.
        self.assertEqual(len(lines), 1)      # one Run Log line, not one per question
        # The line says the app did not start this run.
        self.assertIn('did not start this run', lines[0])

    # Scenario: the picture-crop question with no app. It must take the safe default (None: keep the original only) without a window. Failure means a crop prompt could open or a destructive default be chosen.
    def test_the_crop_question_takes_the_safe_default_without_the_app(self):
        # Hide the test harness, no token, refusal already logged, subprocess stubbed, non-app terminal.
        with patch.dict(sys.modules), patch.object(worker, 'RUN_TOKEN', None), \
                patch.object(worker, 'dialog_refusal_logged', True), patch.object(worker.subprocess, 'run') as run, \
                patch.dict(worker.os.environ, {'TERM_PROGRAM': 'other'}):
            # Remove 'unittest' from sys.modules so the non-test path runs.
            del sys.modules['unittest']
            # The answer is None: keep the original only.
            self.assertIsNone(worker.ask_pgs_crop())      # keep the original only
        # Nothing was started.
        run.assert_not_called()

    # Scenario: with and without a run token. Failure means dialogs_allowed gives the wrong answer to who may ask.
    def test_who_may_ask(self):
        # With a token the answer is yes.
        with patch.object(worker, 'RUN_TOKEN', 'TOKEN'):
            # Dialogs are allowed.
            self.assertTrue(worker.dialogs_allowed())
        # Without one the answer is no.
        with patch.object(worker, 'RUN_TOKEN', None):
            # Dialogs are not allowed.
            self.assertFalse(worker.dialogs_allowed())


# Protects the catalog lookup when it is unsure between two shows: without the app it skips, and with the app the question shown names its job fully. Failure means a person could be asked something they cannot identify.
class UnsureLookup(auto.Base):
    # Sets up the 'two Ghosts' situation and runs the automatic lookup. Returns (result, extra) from run_quiet.
    def two_ghosts(self):
        # Pretend a TMDB token is configured so the lookup goes ahead.
        worker.tmdb_credential = 'token'
        # Use only TMDB for episodes.
        worker.catalog_settings['episode'] = ['tmdb']
        # Run the lookup for episode 1x1 of Ghosts, with a full file path and no job position.
        return self.run_quiet(worker.lookup_automatic, self.episode('Ghosts', 1, 1),
                              Path('/Volumes/Films/Ghosts/Ghosts S01E01.mkv'), None)

    # Scenario: ask mode with no run token. The lookup must skip and never reach the dialog. Failure means a window could open without the app.
    def test_ask_mode_without_a_run_token_skips_and_never_reaches_the_dialog(self):
        # No token.
        worker.RUN_TOKEN = None
        # Run the lookup.
        result, _ = self.two_ghosts()
        # The result is 'skipped' and no dialog was recorded.
        self.assertEqual((result, self.dialogs), ('skipped', []))
        # A log line says the app did not start this run.
        self.assertTrue(any('did not start this run' in line for line in self.lines))

    # Scenario: the question shows the full path, the position (file 2 of 5) and what was read. Failure means the person cannot tell which file is being asked about.
    def test_the_question_names_the_full_path_the_position_and_what_was_read(self):
        # A stand-in answer that picks nothing.
        self.answer = lambda script, prompt, ok, *rows: None
        # Pretend this is job 2 of 5.
        with patch.object(worker, 'JOB_POSITION', (2, 5)):
            # Run the lookup.
            self.two_ghosts()
        # The prompt text of the first recorded dialog.
        prompt = self.dialogs[0][1][0]
        # The question wording.
        self.assertIn('Which catalog entry is this file?', prompt)
        # The full file path.
        self.assertIn('Full path: /Volumes/Films/Ghosts/Ghosts S01E01.mkv', prompt)
        # The position line.
        self.assertIn('This is file 2 of 5.', prompt)
        # What was read from the file's name.
        self.assertIn('Read from the file: show Ghosts', prompt)
        # What was searched for.
        self.assertIn('Searched for:', prompt)

    # Scenario: the app gave no position. The prompt must not contain a 'file x of y' line. Failure means a made-up position is shown.
    def test_no_position_line_when_the_app_did_not_say(self):
        # A stand-in answer that picks nothing.
        self.answer = lambda script, prompt, ok, *rows: None
        # Run the lookup with no position.
        self.two_ghosts()
        # Take the prompt text before 'Not sure', drop its first lines, remove 'Full path' and check ' of ' is absent.
        self.assertNotIn(' of ', self.dialogs[0][1][0].split('Not sure')[0].split('\n', 3)[-1].replace('Full path', ''))


# Allow running this file directly.
if __name__ == '__main__':
    # Run every test in this module.
    unittest.main()
