# A worker the app did not start must never show a window (#433), and a question that is shown names its job.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""No network and no real dialog. The two-Ghosts catalog replies from test_catalog_auto stand in for an unsure lookup."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import remux_helper as worker
import test_catalog_auto as auto


class RealDialogGuard(unittest.TestCase):
    def test_a_test_run_that_reaches_the_real_dialog_function_fails_loudly(self):
        # Even with a run token set, a test must patch the dialog; osascript is never started.
        with patch.object(worker, 'RUN_TOKEN', 'TOKEN'), patch.object(worker.subprocess, 'run') as run:
            with self.assertRaises(RuntimeError):
                worker.dialog('display dialog (item 1 of argv)', 'hello')
        run.assert_not_called()

    def test_the_test_only_switch_is_off_by_default_and_only_lifts_the_unittest_refusal(self):
        self.assertFalse(worker.ALLOW_TEST_OSASCRIPT)
        # Switch off: a dialog script is refused and osascript is never started.
        with patch.object(worker, 'RUN_TOKEN', 'TOKEN'), patch.object(worker.subprocess, 'run') as run:
            with self.assertRaises(RuntimeError):
                worker.dialog('display dialog (item 1 of argv)', 'hello')
        run.assert_not_called()
        # Switch on, but no run token: the other rule (dialogs_allowed) still refuses, answering Cancel.
        with patch.object(worker, 'ALLOW_TEST_OSASCRIPT', True), patch.object(worker, 'RUN_TOKEN', None), \
                patch.object(worker, 'dialog_refusal_logged', True), patch.object(worker.subprocess, 'run') as run, \
                patch.dict(worker.os.environ, {'TERM_PROGRAM': 'other'}):
            self.assertIsNone(worker.dialog('display dialog (item 1 of argv)', 'hello'))
        run.assert_not_called()
        # Switch on and a run token: the command is reached (mocked here, so no window).
        with patch.object(worker, 'ALLOW_TEST_OSASCRIPT', True), patch.object(worker, 'RUN_TOKEN', 'TOKEN'), \
                patch.object(worker.subprocess, 'run') as run:
            run.return_value.returncode = 0
            run.return_value.stdout = 'OK\n'
            self.assertEqual(worker.dialog('display dialog (item 1 of argv)', 'hello'), 'OK')
        run.assert_called_once()

    def test_without_the_app_the_dialog_is_refused_and_answers_cancel(self):
        lines = []
        # Hide the test harness so the non-test branch runs: no token and not a watched Terminal.
        with patch.dict(sys.modules), patch.object(worker, 'RUN_TOKEN', None), \
                patch.object(worker, 'dialog_refusal_logged', False), \
                patch.object(worker.subprocess, 'run') as run, patch.object(worker, 'progress', lines.append), \
                patch.dict(worker.os.environ, {'TERM_PROGRAM': 'other'}):
            del sys.modules['unittest']
            self.assertIsNone(worker.dialog('display dialog (item 1 of argv)', 'hello'))
            self.assertIsNone(worker.dialog('display dialog (item 1 of argv)', 'again'))
        run.assert_not_called()
        self.assertEqual(len(lines), 1)      # one Run Log line, not one per question
        self.assertIn('did not start this run', lines[0])

    def test_the_crop_question_takes_the_safe_default_without_the_app(self):
        with patch.dict(sys.modules), patch.object(worker, 'RUN_TOKEN', None), \
                patch.object(worker, 'dialog_refusal_logged', True), patch.object(worker.subprocess, 'run') as run, \
                patch.dict(worker.os.environ, {'TERM_PROGRAM': 'other'}):
            del sys.modules['unittest']
            self.assertIsNone(worker.ask_pgs_crop())      # keep the original only
        run.assert_not_called()

    def test_who_may_ask(self):
        with patch.object(worker, 'RUN_TOKEN', 'TOKEN'):
            self.assertTrue(worker.dialogs_allowed())
        with patch.object(worker, 'RUN_TOKEN', None):
            self.assertFalse(worker.dialogs_allowed())


class UnsureLookup(auto.Base):
    def two_ghosts(self):
        worker.tmdb_credential = 'token'
        worker.catalog_settings['episode'] = ['tmdb']
        return self.run_quiet(worker.lookup_automatic, self.episode('Ghosts', 1, 1),
                              Path('/Volumes/Films/Ghosts/Ghosts S01E01.mkv'), None)

    def test_ask_mode_without_a_run_token_skips_and_never_reaches_the_dialog(self):
        worker.RUN_TOKEN = None
        result, _ = self.two_ghosts()
        self.assertEqual((result, self.dialogs), ('skipped', []))
        self.assertTrue(any('did not start this run' in line for line in self.lines))

    def test_the_question_names_the_full_path_the_position_and_what_was_read(self):
        self.answer = lambda script, prompt, ok, *rows: None
        with patch.object(worker, 'JOB_POSITION', (2, 5)):
            self.two_ghosts()
        prompt = self.dialogs[0][1][0]
        self.assertIn('Which catalog entry is this file?', prompt)
        self.assertIn('Full path: /Volumes/Films/Ghosts/Ghosts S01E01.mkv', prompt)
        self.assertIn('This is file 2 of 5.', prompt)
        self.assertIn('Read from the file: show Ghosts', prompt)
        self.assertIn('Searched for:', prompt)

    def test_no_position_line_when_the_app_did_not_say(self):
        self.answer = lambda script, prompt, ok, *rows: None
        self.two_ghosts()
        self.assertNotIn(' of ', self.dialogs[0][1][0].split('Not sure')[0].split('\n', 3)[-1].replace('Full path', ''))


if __name__ == '__main__':
    unittest.main()
