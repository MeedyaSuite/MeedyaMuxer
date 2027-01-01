# Free space that macOS can clear is counted (D-633): the rule, the pause guard and a full drive.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Nothing here fills a disk: the free and forecast figures are stand-ins."""
# errno names the "no space" error.
import errno
# os.environ turns the setting off and on.
import os
# Path is the object-style file path.
from pathlib import Path
# signal gives the pause and carry-on numbers.
import signal
# subprocess starts a harmless child to pause.
import subprocess
# sys.path is edited next.
import sys
# tempfile makes scratch folders.
import tempfile
# time paces the real guard thread.
import time
# unittest supplies TestCase.
import unittest
# patch swaps a function for a fake during one with-block.
from unittest.mock import patch

# The engine folder first, so the code under test is imported.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# The module under test.
import free_space
# The module that pauses the tools and removes working folders.
import job_control

# One gigabyte, decimal.
GB = 1000 ** 3


# Run a body with stand-in figures: `free` from the drive, `important` from macOS, and the setting on or off.
def figures(free, important, setting=None, total=2000):
    usage = free_space.shutil.disk_usage('/')._replace(free=free * GB, total=total * GB)
    forecast = important if callable(important) else (lambda folder: important * GB)
    environment = {} if setting is None else {free_space.ENV: setting}
    return (patch.object(free_space.shutil, 'disk_usage', lambda folder: usage),
            patch.object(free_space, 'important', forecast),
            patch.dict(os.environ, environment, clear=False))


class Rule(unittest.TestCase):
    def setUp(self):
        # Start without the setting, and put the environment back afterwards: other tests in this process rely on it.
        environment = patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        os.environ.pop(free_space.ENV, None)

    def room(self, *arguments, **named):
        first, second, third = figures(*arguments, **named)
        with first, second, third:
            return free_space.room('/')

    def test_the_reported_case_fits(self):
        room = self.room(92, 173)
        self.assertEqual((room.free, room.expected, room.usable), (92 * GB, 81 * GB, 158 * GB))

    def test_fifteen_gigabytes_are_kept_back(self):
        self.assertEqual(self.room(92, 120).usable, 105 * GB)

    def test_no_forecast_means_plain_free_space(self):
        self.assertEqual(self.room(92, 0).usable, 92 * GB)
        self.assertEqual(self.room(92, 0).expected, 0)

    def test_a_forecast_below_free_space_is_ignored(self):
        self.assertEqual(self.room(92, 50).usable, 92 * GB)

    def test_the_setting_turns_it_off(self):
        self.assertEqual(self.room(92, 173, setting='0').usable, 92 * GB)

    def test_a_real_read_is_a_number_and_never_raises(self):
        self.assertIsInstance(free_space.important(Path.home()), int)
        self.assertEqual(free_space.important('/no/such/folder/at/all'), 0)

    def test_a_check_that_relies_on_clearing_arms_the_guard(self):
        first, second, third = figures(92, 173)
        with first, second, third, patch.object(job_control, 'arm_space_guard') as armed:
            self.assertTrue(free_space.check('/', 50 * GB)[0])
            armed.assert_not_called()
            self.assertTrue(free_space.check('/', 115 * GB)[0])
            armed.assert_called_once()
            self.assertFalse(free_space.check('/', 200 * GB)[0])

    def test_the_refusal_names_both_figures(self):
        room = self.room(92, 173)
        words = free_space.said(room)
        for expected in ('92 GB is free now', 'about 81 GB more', '15 GB is kept free'):
            self.assertIn(expected, words)
        self.assertEqual(free_space.said(self.room(92, 0)), '92 GB is free')

    def test_running_out_is_recognised(self):
        first, second, third = figures(92, 173)
        with first, second, third:
            full = OSError(errno.ENOSPC, 'No space left on device')
            wrapped = RuntimeError('the tool failed')
            wrapped.__cause__ = full
            self.assertTrue(free_space.ran_out(full, '/'))
            self.assertTrue(free_space.ran_out(wrapped, '/'))
            self.assertTrue(free_space.ran_out(RuntimeError('av: No space left on device'), '/'))
            self.assertFalse(free_space.ran_out(RuntimeError('a different fault'), '/'))
        first, second, third = figures(0, 0)
        with first, second, third:
            self.assertTrue(free_space.ran_out(RuntimeError('unknown words'), '/'))
        # A drive that does not know its size is not called full.
        first, second, third = figures(0, 0, total=0)
        with first, second, third:
            self.assertFalse(free_space.ran_out(RuntimeError('unknown words'), '/'))


class Guard(unittest.TestCase):
    def guard(self, **named):
        self.free, self.expected, self.now, self.sent = 20 * GB, 80 * GB, 0.0, []
        return job_control.SpaceGuard(lambda: self.free, lambda: self.expected, self.sent.append, lambda words: None,
                                      lambda: self.now)

    def test_it_pauses_when_nearly_full_and_carries_on_when_cleared(self):
        guard = self.guard()
        guard.step()
        self.assertEqual(self.sent, [])
        self.free = 4 * GB
        guard.step()
        self.assertEqual(self.sent, [signal.SIGSTOP])
        self.free = 9 * GB
        guard.step()
        self.assertEqual(self.sent, [signal.SIGSTOP, signal.SIGCONT])

    def test_it_gives_up_waiting_and_does_not_pause_again(self):
        guard = self.guard()
        self.free = 4 * GB
        guard.step()
        self.now = job_control.CLEAR_WAIT + 1
        guard.step()
        guard.step()
        self.assertEqual(self.sent, [signal.SIGSTOP, signal.SIGCONT])

    def test_space_still_rising_extends_the_wait(self):
        guard = self.guard()
        self.free = 4 * GB
        guard.step()
        self.now, self.free = job_control.CLEAR_WAIT - 1, 6 * GB
        guard.step()
        self.now = job_control.CLEAR_WAIT + 5
        guard.step()
        # Only ever the pause, sent again each look so that a tool started since is paused too.
        self.assertEqual(set(self.sent), {signal.SIGSTOP})

    def test_nothing_to_clear_means_no_pause(self):
        guard = self.guard()
        self.free, self.expected = 4 * GB, 0
        guard.step()
        self.assertEqual(self.sent, [])

    def test_release_always_carries_on_and_stays_released(self):
        guard = self.guard()
        self.free = 4 * GB
        guard.step()
        guard.release()
        guard.step()
        self.assertEqual(self.sent, [signal.SIGSTOP, signal.SIGCONT])

    def test_a_real_child_is_paused_and_can_still_be_ended(self):
        child = subprocess.Popen(('/bin/sleep', '30'))
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        guard = job_control.SpaceGuard(lambda: GB, lambda: 80 * GB, lambda number: os.kill(child.pid, number),
                                       lambda words: None, time.monotonic)
        guard.step()
        state = lambda: subprocess.run(('/bin/ps', '-o', 'state=', '-p', str(child.pid)), capture_output=True,
                                       text=True).stdout.strip()
        time.sleep(0.2)
        self.assertTrue(state().startswith('T'), state())
        guard.release()
        time.sleep(0.2)
        self.assertFalse(state().startswith('T'), state())

    def test_stop_wakes_a_paused_tool(self):
        sent = []
        with patch.object(job_control, '_signal_tools', sent.append), patch.object(job_control, '_say'), \
                patch.object(job_control, 'published', return_value=False), patch.object(job_control.threading, 'Timer'):
            with self.assertRaises(job_control.Cancelled):
                job_control._stop()
        job_control.reset()
        self.assertEqual(sent, [signal.SIGTERM, signal.SIGCONT])


class CleanUp(unittest.TestCase):
    def test_a_folder_is_removed_although_the_drive_was_full_at_first(self):
        held = tempfile.mkdtemp()
        Path(held, 'part').write_bytes(b'x')
        real, calls = __import__('shutil').rmtree, []

        def once_full(path, *arguments, **named):
            calls.append(path)
            if len(calls) == 1:
                raise OSError(errno.ENOSPC, 'No space left on device')
            real(path, *arguments, **named)

        with patch('shutil.rmtree', once_full), patch.object(job_control.time, 'sleep') as slept:
            self.assertTrue(job_control.remove_folder(held))
        self.assertFalse(Path(held).exists())
        slept.assert_called_with(1)


if __name__ == '__main__':
    unittest.main()
