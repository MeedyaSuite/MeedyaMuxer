# Tests for what the worker writes to the Run Log (D-561, build 110 step W5): file names that say what and when, a folder the tests can redirect,
# plain choices with no [], {} or null and no secrets, clip facts, and the one summary line that ends a run.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html

"""Run Log file names, MEEDYA_LOG_DIR, plain_job_choices, join_clip_fact_lines, run_summary_line and the summary at the end of real jobs."""
import io
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(ROOT / 'tests'))
import remux_helper as worker
import test_join_per_track as per_track
from test_join_drift_forecast import make_clip

SUMMARY = 'MEEDYA_RUN_SUMMARY='


class LogFileTests(unittest.TestCase):
    """start_run_log."""

    def test_the_file_is_named_for_its_kind_and_time_and_goes_to_the_folder_the_environment_names(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {'MEEDYA_LOG_DIR': folder}):
            home = Path.home() / 'Library' / 'Logs' / 'MacRemuxHelper'
            before = set(home.glob('*')) if home.exists() else set()
            for kind in ('join', 'check', 'remux', 'tags', 'disc', 'setup'):
                path, handler = worker.start_run_log(kind)
                worker.close_run_log(handler)
                self.assertEqual(path.parent, Path(folder))
                self.assertRegex(path.name, rf'^{kind}-\d{{8}}-\d{{6}}-.+\.log$')
            self.assertEqual(set(home.glob('*')) if home.exists() else set(), before)

    def test_every_run_kind_names_its_log(self):
        source = Path(worker.__file__).read_text(encoding='utf-8')
        for kind in ('join', 'check', 'remux', 'tags', 'disc'):
            self.assertIn(f"start_run_log('{kind}')", source)


class ChoiceLineTests(unittest.TestCase):
    """plain_job_choices."""

    JOB = {'source': '/a/b.mkv', 'destination': '/a/c.mp4', 'subtitles': [], 'options': {}, 'trim': None, 'overwrite': False, 'package': True,
           'tracks': [0, 2], 'tmdbKey': 'SECRET1', 'tvdbPin': 'SECRET2', 'runToken': 'SECRET3', 'nested': {'a': [], 'b': 'x'}}

    def test_only_what_was_chosen_is_shown_without_brackets_braces_or_null(self):
        lines = worker.plain_job_choices(self.JOB)
        text = '\n'.join(lines)
        for bad in ('[]', '{}', 'null', 'None', 'False', '[', '{'):
            self.assertNotIn(bad, text)
        self.assertIn('Package: yes', text)
        self.assertIn('Tracks: 0, 2', text)
        self.assertIn('Nested: b: x', text)
        self.assertNotIn('Overwrite', text)

    def test_no_key_pin_or_token_is_written(self):
        text = '\n'.join(worker.plain_job_choices(self.JOB))
        for secret in ('SECRET1', 'SECRET2', 'SECRET3'):
            self.assertNotIn(secret, text)

    def test_nothing_chosen_gives_no_heading(self):
        self.assertEqual(worker.plain_job_choices({'a': None, 'b': [], 'c': False}), [])


class SummaryLineTests(unittest.TestCase):
    """run_summary_line."""

    def test_success_and_failure_lines(self):
        with tempfile.TemporaryDirectory() as folder:
            made = Path(folder) / 'x.mkv'
            made.write_bytes(b'123')
            ok = json.loads(worker.run_summary_line('join', 6.04, None, [made])[len(SUMMARY):])
            self.assertEqual((ok['result'], ok['seconds'], ok['files']), ('ok', 6.0, [{'path': str(made), 'bytes': 3}]))
            failed = json.loads(worker.run_summary_line('join', 1, ValueError('Choose MKV output.'))[len(SUMMARY):])
            self.assertEqual((failed['result'], failed['reason']), ('failed', 'Choose MKV output.'))

    def test_the_run_token_goes_in_front(self):
        with patch.object(worker, 'RUN_TOKEN', 'tok'):
            self.assertTrue(worker.run_summary_line('join', 1).startswith(SUMMARY + 'tok:'))


@unittest.skipUnless(per_track.READY, 'FFmpeg with the needed encoders and mkvmerge are required')
class RealRunTests(unittest.TestCase):
    """A real small join and a failing one."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.clips = [make_clip(cls.folder / f'{n}.mkv', 2, [('ac3', '5.1')], seed=n) for n in range(2)]

    def join(self, name, clips):
        """Run a join with the log redirected; returns (printed text, exit code)."""
        output = self.folder / name
        job = {'sources': [str(path) for path in clips], 'destination': str(output)}
        with patch.dict(os.environ, {'MEEDYA_LOG_DIR': str(self.folder / 'logs')}), patch('sys.stdout', new_callable=io.StringIO) as printed:
            code = None
            try:
                worker.run_join_job(job)
            except SystemExit as stop:
                code = stop.code
        return printed.getvalue(), code, output

    def test_a_join_ends_with_a_summary_and_shows_its_clips_in_plain_words(self):
        before = set((self.folder / 'logs').glob('join-*.log'))
        text, code, output = self.join('ok.mkv', self.clips)
        self.assertIsNone(code, text[-600:])
        summary = [line for line in text.splitlines() if line.startswith(SUMMARY)]
        self.assertEqual(len(summary), 1)
        self.assertEqual(json.loads(summary[0][len(SUMMARY):])['result'], 'ok')
        self.assertIn('Clip 1: 0.mkv', text)
        self.assertIn('Clip 2: 1.mkv', text)
        self.assertEqual(len(set((self.folder / 'logs').glob('join-*.log')) - before), 1)

    def test_a_failed_join_ends_with_a_failed_summary_and_a_reason(self):
        text, code, output = self.join('nope.mkv', [self.clips[0], self.folder / 'missing.mkv'])
        self.assertEqual(code, 1)
        summary = [line for line in text.splitlines() if line.startswith(SUMMARY)]
        self.assertEqual(len(summary), 1)
        self.assertEqual(json.loads(summary[0][len(SUMMARY):])['result'], 'failed')


if __name__ == '__main__':
    unittest.main()
