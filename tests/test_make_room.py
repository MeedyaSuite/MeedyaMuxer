# Making macOS clear space before a job (D-634), on a pretend drive and clock.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Nothing here fills a disk. The only real reservation is 64 MB."""
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
import free_space
import job_control
import make_room

GB = 1000 ** 3


# A drive and a clock. macOS clears `rate` bytes a second, up to `clearable`, once free space is under 12 GB.
class Drive:
    def __init__(self, free=86, clearable=80, rate=1.0, lag=0, delay=5):
        self.now, self.clock_now, self.held, self.returning = free * GB, 0.0, 0, 0
        self.clearable, self.rate, self.lag, self.delay = clearable * GB, rate * GB, lag, delay
        self.low_since = None
        self.lowest = self.now
        self.said, self.open = [], 0

    def free(self):
        return int(self.now)

    def clock(self):
        return self.clock_now

    def sleep(self, seconds):
        self.clock_now += seconds
        if self.now < 12 * GB and self.low_since is None:
            self.low_since = self.clock_now
        if self.low_since is not None and self.clock_now - self.low_since >= self.delay:
            step = min(self.clearable, self.rate * seconds)
            self.clearable -= step
            self.now += step
        if self.returning and self.clock_now >= self.back_at:
            self.now += self.returning
            self.returning = 0

    def piece(self, folder, size):
        drive = self

        class Piece:
            def __init__(self):
                drive.now -= size
                drive.held += size
                drive.open += 1
                drive.lowest = min(drive.lowest, drive.now)

            def close(self):
                drive.open -= 1
                drive.held -= size
                if drive.lag:
                    drive.returning += size
                    drive.back_at = drive.clock_now + drive.lag
                else:
                    drive.now += size

        return Piece()

    def run(self, needed=115, forecast=166):
        return make_room.make_room('/', needed * GB, forecast * GB, self.free, self.said.append,
                                   reserve=self.piece, clock=self.clock, sleep=self.sleep)


class Rounds(unittest.TestCase):
    def test_clearing_reaches_the_target_and_everything_is_given_back(self):
        drive = Drive()
        cleared = drive.run()
        self.assertEqual(drive.open, 0)
        self.assertGreaterEqual(drive.free(), 115 * GB)
        self.assertGreaterEqual(cleared, 35 * GB)
        self.assertGreaterEqual(drive.lowest, 10.9 * GB)

    def test_it_waits_for_space_that_comes_back_late(self):
        drive = Drive(lag=150)
        drive.run()
        self.assertGreaterEqual(drive.free(), 115 * GB)
        self.assertTrue(any('giving the space back' in words for words in drive.said))

    def test_nothing_cleared_gives_up_and_releases(self):
        drive = Drive(clearable=0)
        self.assertLess(drive.run(), GB)
        self.assertEqual((drive.open, drive.free()), (0, 86 * GB))
        self.assertLess(drive.clock_now, 200)
        self.assertTrue(any('did not clear' in words for words in drive.said))

    def test_a_trickle_stops_at_the_time_limit(self):
        drive = Drive(rate=0.05, clearable=80)
        drive.run()
        self.assertEqual(drive.open, 0)
        self.assertLess(drive.clock_now, make_room.HOLD_LIMIT + make_room.RETURN_LIMIT + 5)

    def test_a_sudden_drop_releases_pieces(self):
        drive = Drive(clearable=0)

        def sleep(seconds):
            drive.sleep(seconds)
            if 10 < drive.clock_now < 10.3:
                drive.now -= 5 * GB

        make_room.make_room('/', 115 * GB, 166 * GB, drive.free, drive.said.append,
                            reserve=drive.piece, clock=drive.clock, sleep=sleep)
        self.assertEqual(drive.open, 0)

    def test_an_error_or_a_stop_releases_everything(self):
        for error in (OSError(28, 'No space left on device'), job_control.Cancelled()):
            drive = Drive()

            def sleep(seconds):
                raise error

            call = lambda: make_room.make_room('/', 115 * GB, 166 * GB, drive.free, drive.said.append,
                                               reserve=drive.piece, clock=drive.clock, sleep=sleep)
            if isinstance(error, OSError):
                call()
            else:
                self.assertRaises(job_control.Cancelled, call)
            self.assertEqual(drive.open, 0)

    def test_a_real_small_reservation_has_no_name_and_is_given_back(self):
        with tempfile.TemporaryDirectory() as folder:
            before = shutil.disk_usage(folder).free
            piece = make_room.reserve(folder, 64 * 1000 * 1000)
            try:
                self.assertEqual(os.listdir(folder), [])
                self.assertGreaterEqual(os.fstat(piece.fileno()).st_blocks * 512, 64 * 1000 * 1000)
                self.assertFalse(os.get_inheritable(piece.fileno()))
            finally:
                piece.close()
            self.assertGreater(before, 0)


class WhenItRuns(unittest.TestCase):
    def setUp(self):
        environment = patch.dict(os.environ, {make_room.ENV: '1'})
        environment.start()
        self.addCleanup(environment.stop)
        os.environ.pop(free_space.ENV, None)
        make_room.forget()
        self.addCleanup(make_room.forget)
        self.calls = []

    def check(self, free=92, important=173, needed=115, **named):
        usage = shutil.disk_usage('/')._replace(free=free * GB)
        with patch.object(free_space.shutil, 'disk_usage', lambda folder: usage), \
                patch.object(free_space, 'important', lambda folder: important * GB), \
                patch.object(make_room, 'make_room', lambda *a, **k: self.calls.append(a)), \
                patch.object(job_control, 'arm_space_guard', lambda *a: None):
            return free_space.check('/', needed * GB, **named)[0]

    def test_once_per_drive(self):
        self.assertTrue(self.check())
        self.assertTrue(self.check())
        self.assertEqual(len(self.calls), 1)

    def test_not_when_it_should_not(self):
        os.environ[make_room.ENV] = '0'
        self.check()
        os.environ.pop(make_room.ENV)
        self.check()
        os.environ[make_room.ENV] = '1'
        self.check(free=200)
        self.check(important=0)
        self.assertFalse(self.check(important=100))
        self.check(clear=False)
        self.check(given=200 * GB)
        os.environ[free_space.ENV] = '0'
        self.check()
        self.assertEqual(self.calls, [])

    def test_a_job_that_fitted_still_starts_when_the_figures_lag_afterwards(self):
        figures = [173, 97]
        usage = shutil.disk_usage('/')._replace(free=92 * GB)
        with patch.object(free_space.shutil, 'disk_usage', lambda folder: usage), \
                patch.object(free_space, 'important', lambda folder: figures.pop(0) * GB if figures else 97 * GB), \
                patch.object(make_room, 'make_room', lambda *a, **k: None), \
                patch.object(job_control, 'arm_space_guard', lambda *a: None):
            self.assertTrue(free_space.check('/', 115 * GB)[0])

    def test_the_app_offers_the_setting_off_by_default(self):
        root = Path(__file__).resolve().parents[1] / 'src' / 'apple'
        side = (root / 'FFmpegSide.swift').read_text()
        app = (root / 'MacRemuxHelperApp.swift').read_text()
        self.assertIn('"MEEDYA_CLEAR_FIRST"', side)
        self.assertIn('@AppStorage(ClearableSpace.clearFirstKey) private var clearsSpaceFirst = false', app)
        self.assertIn('Toggle(ClearableSpace.clearFirstTitle', app)


if __name__ == '__main__':
    unittest.main()
