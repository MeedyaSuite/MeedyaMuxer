# The faults an independent review found in counting and clearing space (D-633, D-634).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Stand-in figures only: nothing is reserved and no disk is filled."""
import inspect
import os
from pathlib import Path
import signal
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
import free_space
import job_control
import join_space
import make_room
import remux_helper
import web_optimised

GB = 1000 ** 3


def drive(free, expected):
    return free_space.Room(free * GB, expected * GB, max(free, free + expected - 15) * GB, 2000 * GB)


class OrdinaryCopies(unittest.TestCase):
    def prepare(self, found, wanted=True):
        with patch.object(free_space, 'room', return_value=found), \
                patch.object(make_room, 'wanted', return_value=wanted), patch.object(make_room, 'once') as once, \
                patch.object(free_space.shutil, 'disk_usage', return_value=type('U', (), {'free': found.free})()), \
                patch.object(job_control, 'arm_space_guard') as armed:
            result = free_space.prepare('/', 100 * GB)
        return result, once.called, armed.called

    def test_a_large_copy_asks_for_space_and_is_watched_and_is_never_refused(self):
        self.assertEqual(self.prepare(drive(92, 81)), (None, True, True))
        # A forecast too small to cover the copy is not chased; the copy is still watched.
        self.assertEqual(self.prepare(drive(20, 30)), (None, False, True))
        self.assertEqual(self.prepare(drive(92, 81), wanted=False), (None, False, True))

    def test_room_to_spare_or_no_forecast_does_nothing(self):
        self.assertEqual(self.prepare(drive(500, 81)), (None, False, False))
        self.assertEqual(self.prepare(drive(20, 0)), (None, False, False))

    def test_every_large_copy_starts_with_it(self):
        for function in (remux_helper._remux, remux_helper.copy_plain, remux_helper.copy_programmes,
                         remux_helper.copy_spatial_movie):
            self.assertIn('free_space.prepare(', inspect.getsource(function), function.__name__)


class Extras(unittest.TestCase):
    def test_web_optimising_never_asks_macos_to_clear(self):
        self.assertIn('free_space.check(path.parent, needed, free_bytes, clear=False)',
                      inspect.getsource(web_optimised))


class MkvmergeFullDrive(unittest.TestCase):
    def test_its_own_error_line_reaches_the_full_drive_test(self):
        words = free_space.with_errors('MKVToolNix reported warnings or errors (exit 2).',
                                       ['#GUI#error Could not write: No space left on device'])
        self.assertTrue(free_space.ran_out(RuntimeError(words), '/'))
        self.assertEqual(free_space.with_errors('A.', []), 'A.')

    def test_the_append_keeps_the_lines_and_the_trial_fallback_stops(self):
        source = Path(remux_helper.__file__).read_text(encoding='utf-8')
        self.assertIn('free_space.with_errors(f\'MKVToolNix reported warnings or errors (exit {status}).\', errors)', source)
        trial = source[:source.index('FFmpeg stream copy could not be verified either')]
        self.assertIn('stop_if_drive_full(error, attempt_folder)', trial[trial.rindex('except (OSError'):])


class OneGuardPerDrive(unittest.TestCase):
    def tearDown(self):
        job_control.release_space_guards()
        job_control._guards.clear()

    def test_two_folders_on_one_drive_share_a_guard(self):
        with tempfile.TemporaryDirectory() as first, tempfile.TemporaryDirectory() as second:
            job_control.arm_space_guard(first, lambda: 100 * GB, lambda: 0)
            job_control.arm_space_guard(second, lambda: 100 * GB, lambda: 0)
            self.assertEqual(len(job_control._guards), 1)

    def test_the_helper_that_lists_the_tools_is_never_paused_with_them(self):
        with patch.object(job_control.subprocess, 'run', return_value=type('R', (), {'stdout': ''})()) as run:
            job_control._tools()
        self.assertTrue(run.call_args.kwargs.get('start_new_session'))

    def test_a_tool_started_during_a_pause_is_paused_too(self):
        sent = []
        guard = job_control.SpaceGuard(lambda: GB, lambda: 80 * GB, sent.append, lambda words: None, clock=lambda: 0.0)
        guard.step()
        guard.step()
        self.assertEqual(sent, [signal.SIGSTOP, signal.SIGSTOP])


class LaterSmallPoints(unittest.TestCase):
    def test_a_guard_takes_the_newest_folder_of_its_drive(self):
        with tempfile.TemporaryDirectory() as first, tempfile.TemporaryDirectory() as second, \
                patch.object(job_control, '_guards', {}), patch.object(job_control.threading, 'Thread'):
            job_control.arm_space_guard(first, lambda: 1, lambda: 1)
            job_control.arm_space_guard(second, lambda: 2, lambda: 2)
            (guard,) = job_control._guards.values()
            self.assertEqual((guard.read_free(), guard.read_expected()), (2, 2))

    def test_a_forecast_that_cannot_cover_the_copy_is_not_chased(self):
        with patch.object(free_space, 'room', return_value=drive(92, 1)), \
                patch.object(make_room, 'wanted', return_value=True), patch.object(make_room, 'once') as once, \
                patch.object(job_control, 'arm_space_guard') as arm, patch('shutil.disk_usage') as usage:
            usage.return_value.free = 92 * 10**9
            free_space.prepare(Path('.'), 100 * 10**9)
        once.assert_not_called()
        arm.assert_called_once()


class ClearingWords(unittest.TestCase):
    def test_nothing_to_reserve_means_no_wait(self):
        said = []
        cleared = make_room.make_room('/', 115 * GB, 166 * GB, lambda: 9 * GB, said.append,
                                      reserve=lambda *a: self.fail('nothing to reserve'), sleep=lambda s: self.fail('no wait'))
        self.assertEqual((cleared, said), (0, []))

    def test_a_join_that_goes_ahead_is_not_told_it_was_refused(self):
        words = join_space.report(115 * GB, 'x', GB, 92 * GB, '/', expected=30 * GB, allowed=True)
        self.assertTrue(words.startswith('Space for this join:'), words)
        self.assertNotIn('Nothing was joined', words)
        self.assertNotIn('but 15', words)
        self.assertIn('found.expected, allowed=fits)', Path(remux_helper.__file__).read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
