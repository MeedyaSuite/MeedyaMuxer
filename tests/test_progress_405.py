# Progress through the whole job: no parking at 98 percent, no long silence in a verifying step (#405).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""The long checking steps of a remux, a join and a library package report through src/check_steps.py.

Checked here, on small generated clips:
* the bar only goes forward, reaches 100 only on the very last progress line, and stays below 100 until then;
* every checking step is named 'Check n of m: ...' and the Run Log has a line when it starts and when it ends, with
  its time;
* no step goes longer than a few seconds without the bar advancing, shown with a real run and with a mock stage that
  takes six seconds (the real stages of a small clip are too fast to show it). The helper thread's constants are made
  short for that test (QUIET and TICK; their real values are 3 and 1 seconds) and the read speed is set low (DEFAULT_RATE),
  so that the small clip stands for a large file on a slow drive.

The Swift app is not launched here. Its 'No progress seen' rule (60 seconds without the bar advancing, in
src/ProgressEstimate.swift) is unchanged: these tests show the worker no longer leaves it that long.
HOME and TMPDIR must be scratch folders when this runs. Skipped without FFmpeg with x265, and MKVToolNix."""
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_steps
import job_progress
import media_fixtures as media
import remux_helper as worker
from test_exact_sections import READY, make

# The longest the bar may stand still in these tests, in seconds.
LONGEST_STILL = 3.5


class Stamped(io.StringIO):
    """A standard output that remembers when each finished line was written."""

    def __init__(self):
        super().__init__()
        self.stamps, self.pending = [], ''

    def write(self, text):
        self.pending += text
        while '\n' in self.pending:
            line, self.pending = self.pending.split('\n', 1)
            self.stamps.append((time.monotonic(), line))
        return super().write(text)


def progress_values(stamps):
    """[(time, value)] of the MEEDYA_PROGRESS lines."""
    return [(at, float(line.split('=', 1)[1])) for at, line in stamps if line.startswith('MEEDYA_PROGRESS=')]


def longest_still(stamps):
    """The longest gap, in seconds, between one advance and the next, counted as the app counts one
    (src/ProgressEstimate.swift): the whole bar rises, a new step begins, or the bytes left in the step go down."""
    best, high, last, step, left = 0.0, -1.0, None, None, None
    for at, line in stamps:
        moved = False
        if line.startswith('MEEDYA_PROGRESS='):
            value = float(line.split('=', 1)[1])
            if value > high + 0.0001:
                high, moved = value, True
        elif line.startswith('MEEDYA_STEP='):
            report = json.loads(line.split('=', 1)[1])
            if report['step'] != step or (report.get('left') is not None and left is not None
                                          and report['left'] < left):
                moved = True
            step, left = report['step'], report.get('left')
        if moved:
            if last is not None:
                best = max(best, at - last)
            last = at
    return best


class Reporting(unittest.TestCase):
    """The step helper on its own, with a fake clock and no worker."""

    def setUp(self):
        self.lines, self.bar, self.phases, self.now = [], [], [], [0.0]
        self.reporter = check_steps.Reporter(self.lines.append, self.phases.append, self.bar.append,
                                             clock=lambda: self.now[0], beat=False)
        check_steps.current = self.reporter
        self.addCleanup(setattr, check_steps, 'current', None)

    def test_units_move_the_bar_inside_the_slice_and_leaving_ends_it(self):
        with check_steps.check('reading', 0.2, 0.4, number=(1, 2)):
            check_steps.units(1, 4)
            check_steps.units(2, 4)
            self.assertAlmostEqual(self.bar[-1], 0.3)
            check_steps.units(1, 4)
            self.assertAlmostEqual(self.bar[-1], 0.3, msg='it never goes back')
        self.assertAlmostEqual(self.bar[-1], 0.4)
        self.assertEqual(self.phases, ['Check 1 of 2: reading'])
        self.assertEqual(self.lines[0], 'Started: Check 1 of 2: reading')
        self.assertRegex(self.lines[-1], r'^Finished: Check 1 of 2: reading \(\d+\.\d s\)$')

    def test_a_silent_step_creeps_but_never_reaches_the_end_of_its_slice(self):
        with check_steps.check('hashing', 0.0, 1.0):
            seen = []
            for second in range(1, 600):
                self.now[0] = float(second)
                self.reporter.tick()
                seen.append(self.bar[-1] if self.bar else 0.0)
            self.assertEqual(seen, sorted(seen))
            self.assertLessEqual(max(seen), check_steps.CREEP_TOP)
            self.assertGreater(seen[-1], 0.5)
            self.assertGreater(seen[-1], seen[10], 'it keeps moving while the step is within its expected time')
            self.assertEqual(seen[-1], seen[-100], 'it stops long after the expected time, so a hang shows')
        self.assertEqual(self.bar[-1], 1.0)

    def test_after_real_units_stop_the_creep_goes_on_from_there(self):
        with check_steps.check('verifying', 0.0, 1.0):
            check_steps.units(8, 10)
            self.assertAlmostEqual(self.bar[-1], 0.8)
            seen = []
            for second in range(1, 40):
                self.now[0] = float(second)
                self.reporter.tick()
                seen.append(self.bar[-1])
            self.assertGreater(seen[-1], 0.85, 'the silent end of a step moves on from where its work had reached')
            self.assertLess(seen[-1], 0.98)

    def test_real_units_hold_off_the_creep(self):
        with check_steps.check('hashing', 0.0, 1.0):
            for second in range(1, 10):
                self.now[0] = float(second)
                check_steps.units(second, 100)
                self.reporter.tick()
            self.assertAlmostEqual(self.bar[-1], 0.09)

    def test_a_failed_step_is_logged_as_stopped_and_does_not_reach_its_end(self):
        with self.assertRaises(ValueError):
            with check_steps.check('hashing', 0.0, 0.5):
                raise ValueError('x')
        self.assertTrue(self.lines[-1].startswith('Stopped: '))
        self.assertFalse(self.bar and self.bar[-1] >= 0.5)

    def test_a_plan_shares_the_slice_by_weight_and_numbers_the_steps(self):
        parts = check_steps.plan(0.8, 0.9, [('a', 1), ('b', 3)])
        self.assertEqual([(words, number) for words, _, _, number in parts], [('a', (1, 2)), ('b', (2, 2))])
        self.assertAlmostEqual(parts[0][2], 0.825)
        self.assertAlmostEqual(parts[1][2], 0.9)

    def test_nothing_happens_without_a_job(self):
        check_steps.current = None
        with check_steps.check('x'):
            check_steps.units(1, 2)
        sequence = check_steps.Sequence(0, 1, [('a', 1, None)])
        sequence.next()
        sequence.done()


@unittest.skipUnless(READY, 'needs FFmpeg with x265, and MKVToolNix')
class Worker(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        holder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(holder.cleanup)
        cls.folder = Path(holder.name).resolve()
        # A small MKV, made from a generated MP4 by copying its tracks.
        clip = make(cls.folder / 'clip.mp4', 1, seconds=6)
        cls.mkv = cls.folder / 'clip.mkv'
        media.run(media.FFMPEG, '-v', 'error', '-y', '-i', clip, '-c', 'copy', cls.mkv)
        cls.clips = [make(cls.folder / f'join{n}.mp4', n, seconds=4) for n in (0, 1)]

    def remux(self, name, patches=(), package=True):
        destination = self.folder / name
        job = {'source': str(self.mkv), 'destination': str(destination), 'subtitles': True, 'aac': False,
               'audio_changes': False, 'titles': [], 'package': package}
        out = Stamped()
        started = [patch('sys.stdout', out), patch.object(worker, 'check_dependencies', return_value=True), *patches]
        for item in started:
            item.start()
        try:
            worker.run_native_job(job, batch=True)
        finally:
            for item in reversed(started):
                item.stop()
        self.assertIsNone(check_steps.current)
        return out.stamps

    def check_run(self, stamps):
        values = [value for _, value in progress_values(stamps)]
        self.assertEqual(values, sorted(values), 'the bar never goes back')
        self.assertEqual(values[-1], 1.0)
        self.assertEqual(sum(value >= 1 for value in values), 1, 'only the very last line says 100')
        lines = [line for _, line in stamps]
        started = [line for line in lines if line.startswith('Started: Check ')]
        finished = [line for line in lines if re.match(r'Finished: Check \d+ of \d+: .* \(\d+\.\d s\)$', line)]
        self.assertGreaterEqual(len(started), 8, 'the remux checks and the package checks are named')
        self.assertEqual(len(started), len(finished), 'every check that starts ends, with its time')
        phases = [line for line in lines if line.startswith('MEEDYA_STATISTICS=') and '"Check ' in line]
        self.assertEqual(len(phases), len(started), 'the stage text names each check')
        return values

    def test_a_remux_with_a_package_moves_through_the_whole_bar_and_names_every_check(self):
        stamps = self.remux('whole.mp4')
        values = self.check_run(stamps)
        # The old behaviour parked near 98 percent in the package; now the remux ends at 60 percent of the bar.
        before_package = [value for _, value in progress_values(stamps)
                          if value <= 0.6]
        self.assertTrue(before_package)
        self.assertGreater(len({round(value, 2) for value in values}), 15)
        self.assertLess(longest_still(stamps), LONGEST_STILL)
        self.assertTrue((self.folder / 'whole.mp4').is_file())

    def test_a_slow_check_keeps_the_bar_moving(self):
        real = worker.inventory_check

        def slow(*arguments, **named):
            time.sleep(6)
            return real(*arguments, **named)

        stamps = self.remux('slow.mp4', [patch.object(worker, 'inventory_check', slow),
                                         patch.object(check_steps, 'QUIET', 0.5),
                                         patch.object(check_steps, 'TICK', 0.25),
                                         patch.object(check_steps, 'DEFAULT_RATE', 1e5)])
        self.check_run(stamps)
        self.assertLess(longest_still(stamps), LONGEST_STILL, 'the slow check never leaves the bar still for long')
        # And without the helper the same run does stand still, which is what the owner saw.
        with patch.object(check_steps, 'QUIET', 999):
            stamps = self.remux('still.mp4', [patch.object(worker, 'inventory_check', slow)])
        self.assertGreater(longest_still(stamps), 5.0)

    def join(self, patches=()):
        destination = self.folder / f'joined{time.monotonic_ns()}.mp4'
        job = {'sources': list(map(str, self.clips)), 'destination': str(destination)}
        out = Stamped()
        started = [patch('sys.stdout', out), patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)),
                   patch.object(worker, 'close_run_log'), *patches]
        for item in started:
            item.start()
        try:
            worker.run_join_job(job)
        finally:
            for item in reversed(started):
                item.stop()
        self.assertIsNone(check_steps.current)
        return out.stamps

    def test_a_join_logs_each_step_with_its_time_and_goes_forward(self):
        stamps = self.join()
        values = [value for _, value in progress_values(stamps)]
        self.assertEqual(values, sorted(values))
        self.assertEqual(values[-1], 1.0)
        self.assertEqual(sum(value >= 1 for value in values), 1)
        lines = [line for _, line in stamps]
        for wanted in ('Checking the joined file', 'Checking what the joined file holds'):
            self.assertIn(f'Started: {wanted}', lines)
            self.assertTrue(any(re.match(rf'Finished: {wanted} \(\d+\.\d s\)$', line) for line in lines), wanted)

    def test_a_slow_join_check_keeps_the_bar_moving(self):
        real = worker.join_inventory_check

        def slow(*arguments, **named):
            time.sleep(6)
            return real(*arguments, **named)

        stamps = self.join([patch.object(worker, 'join_inventory_check', slow), patch.object(check_steps, 'QUIET', 0.5),
                            patch.object(check_steps, 'TICK', 0.25), patch.object(check_steps, 'DEFAULT_RATE', 1e5),
                            patch.object(job_progress, 'EVERY', 0)])
        self.assertLess(longest_still(stamps), LONGEST_STILL)


if __name__ == '__main__':
    unittest.main()
