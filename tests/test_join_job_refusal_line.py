# Tests that a failed join (not only a failed check) sends the machine-readable refusal line, with the run token (D-564, #719).
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html

"""A failed run_join_job prints one MEEDYA_JOIN_REFUSED line; a stopped one prints none."""
import io
import json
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

MARK = 'MEEDYA_JOIN_REFUSED='


@unittest.skipUnless(per_track.READY, 'FFmpeg with the needed encoders and mkvmerge are required')
class JobRefusalLineTests(unittest.TestCase):
    """run_join_job with the first step made to fail."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        for number, name in enumerate(('a.mkv', 'b.mkv')):
            make_clip(cls.folder / name, 1, [('ac3', '5.1')], seed=number)

    def run_failing(self, error, extension='.mov', token=None):
        """Run a join whose clip reading raises `error`; returns (the refusal lines printed, whether it exited with 1)."""
        job = {'sources': [str(self.folder / 'a.mkv'), str(self.folder / 'b.mkv')], 'destination': str(self.folder / f'out{extension}')}
        exited = None
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'x.log', None)), patch.object(worker, 'close_run_log'), \
                patch.object(worker, 'report_failure'), patch.object(worker, 'RUN_TOKEN', token), \
                patch.object(worker, 'read_join_inputs', side_effect=error), patch('sys.stdout', new_callable=io.StringIO) as printed:
            try:
                worker.run_join_job(job)
            except SystemExit as stop:
                exited = stop.code
            except KeyboardInterrupt:
                exited = 'stopped'
        return [line for line in printed.getvalue().splitlines() if line.startswith(MARK)], exited

    def test_a_failed_job_sends_one_refusal_line_that_offers_mkv(self):
        lines, exited = self.run_failing(ValueError('b.mkv: track 2 DTS sound has a hole of 0.038 s at 668.240 s. Choose MKV output.'))
        self.assertEqual(exited, 1)
        self.assertEqual(len(lines), 1)
        payload = json.loads(lines[0][len(MARK):])
        self.assertTrue(payload['useMKV'])
        self.assertIn('has a hole', payload['reason'])

    def test_the_line_carries_the_run_token(self):
        lines, _ = self.run_failing(ValueError('Choose MKV output.'), token='abc123')
        self.assertTrue(lines[0].startswith(MARK + 'abc123:'))

    def test_an_internal_fault_gives_a_plain_reason_not_the_errors_own_text(self):
        for error in (KeyError('streams'), IndexError('list index out of range'), TypeError('bad operand')):
            lines, exited = self.run_failing(error)
            self.assertEqual(exited, 1)
            payload = json.loads(lines[0][len(MARK):])
            self.assertEqual(payload['reason'], 'The helper hit an unexpected problem. See the Run Log.')
            self.assertEqual(payload['blockers'][0]['reason'], payload['reason'])
            self.assertNotIn('streams', lines[0])

    def test_a_stopped_job_sends_none(self):
        lines, exited = self.run_failing(KeyboardInterrupt())
        self.assertEqual(lines, [])

    def test_a_job_that_needs_details_agreed_leaves_that_to_its_own_line(self):
        lines, _ = self.run_failing(worker.UnagreedLosses('A detail is not kept.', ['a detail']))
        self.assertEqual(lines, [])


if __name__ == '__main__':
    unittest.main()
