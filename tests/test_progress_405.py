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
# io.StringIO is the base class of Stamped, the time-stamping stand-in for standard output.
import io
# json decodes the MEEDYA_STEP= progress lines.
import json
# Path builds file paths.
from pathlib import Path
# re matches the "Finished: Check n of m" log lines.
import re
# subprocess is imported but not used directly in this file (NOTE: unused import).
import subprocess
# sys.path is extended below so src/ and tests/ modules can be imported.
import sys
# tempfile makes the folder for generated clips.
import tempfile
# time provides the monotonic clock and sleep used to measure stillness.
import time
# unittest is the test framework.
import unittest
# patch temporarily replaces worker functions, constants and stdout.
from unittest.mock import patch

# Make src/ importable (the worker modules), two folders up from this file's own folder.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
# Make tests/ importable (the fixture helpers).
sys.path.insert(0, str(Path(__file__).resolve().parent))
# check_steps is the helper that reports the long checking steps; its Reporter and constants are tested here.
import check_steps
# job_progress throttles progress lines; its EVERY setting is patched in the slow join test.
import job_progress
# media_fixtures runs FFmpeg to build test clips.
import media_fixtures as media
# remux_helper is the worker whose run_native_job and run_join_job are exercised.
import remux_helper as worker
# READY says whether FFmpeg with x265 and MKVToolNix are present; make() builds a small clip.
from test_exact_sections import READY, make

# The longest the bar may stand still in these tests, in seconds.
LONGEST_STILL = 3.5


# A stand-in for standard output that notes the time each complete line arrived, so the tests can measure how long the
# progress bar stood still. It still keeps the text like a normal StringIO.
class Stamped(io.StringIO):
    """A standard output that remembers when each finished line was written."""

    # Starts with an empty list of (time, line) pairs and an empty buffer for a partly written line.
    def __init__(self):
        # Set up the ordinary StringIO first.
        super().__init__()
        # stamps: finished lines with their time; pending: text after the last newline.
        self.stamps, self.pending = [], ''

    # Called by print(): adds the text to the buffer, stamps each completed line, then stores the text as usual.
    def write(self, text):
        # Buffer the new text (print may send a line in several pieces).
        self.pending += text
        # Handle every complete line now in the buffer.
        while '\n' in self.pending:
            # Split off the first line; the rest stays pending.
            line, self.pending = self.pending.split('\n', 1)
            # monotonic() never goes backwards, unlike the wall clock, so gaps are always valid.
            self.stamps.append((time.monotonic(), line))
        # Also keep the text in the normal StringIO store, and return its character count as write() should.
        return super().write(text)


# Picks the progress lines out of stamped output; returns [(time, value)] where value is the bar position 0.0 to 1.0.
def progress_values(stamps):
    """[(time, value)] of the MEEDYA_PROGRESS lines."""
    # The number after '=' is the bar fraction; only lines starting MEEDYA_PROGRESS= count.
    return [(at, float(line.split('=', 1)[1])) for at, line in stamps if line.startswith('MEEDYA_PROGRESS=')]


# Measures the longest time (seconds) the progress display did not advance, using the same notion of "advance" as the
# Swift app so a pass here means the app would not show "No progress seen". stamps is the list from Stamped.
def longest_still(stamps):
    """The longest gap, in seconds, between one advance and the next, counted as the app counts one
    (src/ProgressEstimate.swift): the whole bar rises, a new step begins, or the bytes left in the step go down."""
    # best: longest gap so far; high: highest bar value seen; last: time of the last advance; step/left: current step name
    # and bytes left in it.
    best, high, last, step, left = 0.0, -1.0, None, None, None
    # Walk the output in order.
    for at, line in stamps:
        # Becomes True when this line counts as the display advancing.
        moved = False
        # A whole-bar progress line.
        if line.startswith('MEEDYA_PROGRESS='):
            # The new bar value.
            value = float(line.split('=', 1)[1])
            # Only a rise of more than 0.0001 counts, so rounding noise is not "movement".
            if value > high + 0.0001:
                # Remember the new high and count it as movement.
                high, moved = value, True
        # A step report line (JSON after '=').
        elif line.startswith('MEEDYA_STEP='):
            # Decode the JSON object.
            report = json.loads(line.split('=', 1)[1])
            # A new step name, or fewer bytes left than before in the same step, counts as movement.
            if report['step'] != step or (report.get('left') is not None and left is not None
                                          and report['left'] < left):
                # Mark the advance.
                moved = True
            # Remember the current step and its bytes left for the next comparison.
            step, left = report['step'], report.get('left')
        # If the display advanced on this line...
        if moved:
            # ...and there was an earlier advance...
            if last is not None:
                # ...the gap between them may be the longest so far.
                best = max(best, at - last)
            # This line is now the latest advance.
            last = at
    # The longest still period in seconds.
    return best


# Protects the Reporter in src/check_steps.py with a fake clock: the bar must only move forward inside each step's slice,
# creep during silent work but never to the end of the slice, and every step must be logged as started and ended.
class Reporting(unittest.TestCase):
    """The step helper on its own, with a fake clock and no worker."""

    # Gives each test a Reporter driven by a fake clock (self.now[0], advanced by hand) with no background thread, plus
    # lists that collect log lines, stage texts and bar values.
    def setUp(self):
        # lines: log lines; bar: bar fractions; phases: stage texts; now: a one-item list so the lambda below sees changes.
        self.lines, self.bar, self.phases, self.now = [], [], [], [0.0]
        # The three callbacks append to the lists; beat=False stops the "worker alive" lines.
        self.reporter = check_steps.Reporter(self.lines.append, self.phases.append, self.bar.append,
                                             clock=lambda: self.now[0], beat=False)
        # Install it as the module's current job reporter, which check() and units() use.
        check_steps.current = self.reporter
        # After the test, put current back to None so other tests are unaffected.
        self.addCleanup(setattr, check_steps, 'current', None)

    # Scenario: one step covering 0.2 to 0.4 of the bar, with units reported. A failure means the bar leaves its slice,
    # goes backwards, or the step is not logged with its number and time.
    def test_units_move_the_bar_inside_the_slice_and_leaving_ends_it(self):
        # Step 1 of 2, named 'reading', owning the bar from 20% to 40%.
        with check_steps.check('reading', 0.2, 0.4, number=(1, 2)):
            # One of four units done, then two of four: halfway.
            check_steps.units(1, 4)
            check_steps.units(2, 4)
            # Halfway through the 0.2..0.4 slice is 0.3.
            self.assertAlmostEqual(self.bar[-1], 0.3)
            # A smaller figure arrives (1 of 4), as from a late report.
            check_steps.units(1, 4)
            # The bar stays at 0.3: it never goes back.
            self.assertAlmostEqual(self.bar[-1], 0.3, msg='it never goes back')
        # Leaving the with-block ends the step, which fills the slice to 0.4.
        self.assertAlmostEqual(self.bar[-1], 0.4)
        # The stage text shows the step number and words.
        self.assertEqual(self.phases, ['Check 1 of 2: reading'])
        # The first log line announces the step.
        self.assertEqual(self.lines[0], 'Started: Check 1 of 2: reading')
        # The last log line says it finished, with the time to one decimal place.
        self.assertRegex(self.lines[-1], r'^Finished: Check 1 of 2: reading \(\d+\.\d s\)$')

    # Scenario: a step that reports no units for ten minutes of fake time. A failure means the bar either stands still
    # (the "parked at 98 percent" bug, #405), reaches the end early, or keeps creeping so a hang would be hidden.
    def test_a_silent_step_creeps_but_never_reaches_the_end_of_its_slice(self):
        # A step over the whole bar, with no reports from the work.
        with check_steps.check('hashing', 0.0, 1.0):
            # Bar values seen after each fake second.
            seen = []
            # 599 seconds of fake time.
            for second in range(1, 600):
                # Move the fake clock to this second.
                self.now[0] = float(second)
                # Let the reporter take its periodic look.
                self.reporter.tick()
                # Record the latest bar value (0.0 if nothing has been shown yet).
                seen.append(self.bar[-1] if self.bar else 0.0)
            # The bar never went backwards.
            self.assertEqual(seen, sorted(seen))
            # The creep stops at CREEP_TOP (0.9 of the slice), never the full slice.
            self.assertLessEqual(max(seen), check_steps.CREEP_TOP)
            # By the end it has crept past halfway.
            self.assertGreater(seen[-1], 0.5)
            # It was still rising after 10 seconds.
            self.assertGreater(seen[-1], seen[10], 'it keeps moving while the step is within its expected time')
            # Long after the expected time the value is flat, so a genuinely hung step shows as stuck.
            self.assertEqual(seen[-1], seen[-100], 'it stops long after the expected time, so a hang shows')
        # Ending the step completes its slice.
        self.assertEqual(self.bar[-1], 1.0)

    # Scenario: real work reaches 80%, then goes silent. A failure means the creep restarts from the beginning of the
    # slice (the bar jumps back) or races to 100.
    def test_after_real_units_stop_the_creep_goes_on_from_there(self):
        # A step over the whole bar.
        with check_steps.check('verifying', 0.0, 1.0):
            # Eight of ten units done.
            check_steps.units(8, 10)
            # The bar shows 0.8.
            self.assertAlmostEqual(self.bar[-1], 0.8)
            # Bar values during the silence.
            seen = []
            # 39 seconds of fake silence.
            for second in range(1, 40):
                # Advance the fake clock.
                self.now[0] = float(second)
                # Periodic look.
                self.reporter.tick()
                # Record the bar value.
                seen.append(self.bar[-1])
            # It crept on beyond 0.85...
            self.assertGreater(seen[-1], 0.85, 'the silent end of a step moves on from where its work had reached')
            # ...but stayed below 0.98.
            self.assertLess(seen[-1], 0.98)

    # Scenario: a step that reports steady units every second. A failure means the estimate creep is added on top of
    # real progress, so the bar would show more than the work has done.
    def test_real_units_hold_off_the_creep(self):
        # A step over the whole bar.
        with check_steps.check('hashing', 0.0, 1.0):
            # Nine seconds, each reporting `second` of 100 units.
            for second in range(1, 10):
                # Move the fake clock.
                self.now[0] = float(second)
                # Report real progress.
                check_steps.units(second, 100)
                # A periodic look, which must not creep because the step is not silent.
                self.reporter.tick()
            # The bar shows exactly the real 9 percent.
            self.assertAlmostEqual(self.bar[-1], 0.09)

    # Scenario: the work inside a step raises. A failure means a failed step is logged as finished or filled to its end,
    # which would make an error look like success in the Run Log.
    def test_a_failed_step_is_logged_as_stopped_and_does_not_reach_its_end(self):
        # The with-block must let the exception through.
        with self.assertRaises(ValueError):
            # A step covering the first half of the bar.
            with check_steps.check('hashing', 0.0, 0.5):
                # Simulated failure in the work.
                raise ValueError('x')
        # The log says "Stopped: ...".
        self.assertTrue(self.lines[-1].startswith('Stopped: '))
        # The bar did not reach the step's end of 0.5 (an empty list also passes this).
        self.assertFalse(self.bar and self.bar[-1] >= 0.5)

    # Scenario: split 0.8..0.9 between two steps weighted 1 and 3. A failure means the slices are the wrong size or the
    # "Check n of m" numbering is wrong.
    def test_a_plan_shares_the_slice_by_weight_and_numbers_the_steps(self):
        # Two steps: 'a' weight 1 and 'b' weight 3.
        parts = check_steps.plan(0.8, 0.9, [('a', 1), ('b', 3)])
        # Names with their (number, of) pair: a is 1 of 2, b is 2 of 2.
        self.assertEqual([(words, number) for words, _, _, number in parts], [('a', (1, 2)), ('b', (2, 2))])
        # 'a' gets a quarter of 0.1, so it ends at 0.825.
        self.assertAlmostEqual(parts[0][2], 0.825)
        # 'b' ends at the end of the whole slice.
        self.assertAlmostEqual(parts[1][2], 0.9)

    # Scenario: the helpers are called when no job is running (current is None). A failure means the worker would crash
    # when run outside the app (for example from the command line).
    def test_nothing_happens_without_a_job(self):
        # Remove the reporter installed by setUp.
        check_steps.current = None
        # check() and units() must silently do nothing.
        with check_steps.check('x'):
            check_steps.units(1, 2)
        # A one-step Sequence over the whole bar.
        sequence = check_steps.Sequence(0, 1, [('a', 1, None)])
        # Starting and finishing it must not raise (there are no assertions: the test passes if no exception occurs).
        sequence.next()
        # Finish the sequence.
        sequence.done()


# Protects the real worker paths (remux with package, join) end to end on small generated clips: progress only rises,
# 100 appears once at the very end, every check is named and timed, and a slow check never leaves the bar still.
@unittest.skipUnless(READY, 'needs FFmpeg with x265, and MKVToolNix')
class Worker(unittest.TestCase):
    # Builds one small MKV and two small MP4 clips for all the tests in this class.
    @classmethod
    def setUpClass(cls):
        # Scratch folder, removed after the last test.
        holder = tempfile.TemporaryDirectory()
        # Registered cleanup runs even if setup fails.
        cls.addClassCleanup(holder.cleanup)
        # Resolved path of the folder.
        cls.folder = Path(holder.name).resolve()
        # A small MKV, made from a generated MP4 by copying its tracks.
        clip = make(cls.folder / 'clip.mp4', 1, seconds=6)
        # Where the MKV goes.
        cls.mkv = cls.folder / 'clip.mkv'
        # '-c copy' rewraps without re-encoding, so it is fast.
        media.run(media.FFMPEG, '-v', 'error', '-y', '-i', clip, '-c', 'copy', cls.mkv)
        # Two 4-second clips for the join tests (different numbers give different content).
        cls.clips = [make(cls.folder / f'join{n}.mp4', n, seconds=4) for n in (0, 1)]

    # Runs a remux-with-package job of the shared MKV into `name`, capturing time-stamped output. patches are extra
    # unittest.mock patchers started for the duration; package=False skips the library package. Returns the stamps.
    def remux(self, name, patches=(), package=True):
        # Output file path.
        destination = self.folder / name
        # The job the app would send: keep subtitles, no AAC conversion, no audio changes, no titles, optional package.
        job = {'source': str(self.mkv), 'destination': str(destination), 'subtitles': True, 'aac': False,
               'audio_changes': False, 'titles': [], 'package': package}
        # The time-stamping standard output.
        out = Stamped()
        # Patchers: capture stdout, pretend the tool check passed, plus any extras.
        started = [patch('sys.stdout', out), patch.object(worker, 'check_dependencies', return_value=True), *patches]
        # Start every patch by hand (they are stopped in the finally block).
        for item in started:
            # Activate it.
            item.start()
        # try/finally guarantees the patches are removed even when the job raises.
        try:
            # Run the remux as the batch runner would.
            worker.run_native_job(job, batch=True)
        # Always undo the patches.
        finally:
            # Stop in reverse order of starting, the safe order for nested patches.
            for item in reversed(started):
                # Deactivate it.
                item.stop()
        # The job must have cleared the module's current reporter when it finished.
        self.assertIsNone(check_steps.current)
        # The captured lines with their times.
        return out.stamps

    # Asserts the shared rules for a finished remux run and returns the list of bar values.
    def check_run(self, stamps):
        # Every bar value in order.
        values = [value for _, value in progress_values(stamps)]
        # Sorted equals original means never decreasing.
        self.assertEqual(values, sorted(values), 'the bar never goes back')
        # The last progress line is exactly 100 percent.
        self.assertEqual(values[-1], 1.0)
        # Exactly one line at or above 1.0, so 100 is never shown early.
        self.assertEqual(sum(value >= 1 for value in values), 1, 'only the very last line says 100')
        # Just the text of each line.
        lines = [line for _, line in stamps]
        # Run Log lines that open a numbered check.
        started = [line for line in lines if line.startswith('Started: Check ')]
        # Lines that close one, with its time in seconds to one decimal place.
        finished = [line for line in lines if re.match(r'Finished: Check \d+ of \d+: .* \(\d+\.\d s\)$', line)]
        # At least eight numbered checks across the remux and its package.
        self.assertGreaterEqual(len(started), 8, 'the remux checks and the package checks are named')
        # Each started check has a matching finished line.
        self.assertEqual(len(started), len(finished), 'every check that starts ends, with its time')
        # Statistics lines whose JSON carries a "Check ..." stage text.
        phases = [line for line in lines if line.startswith('MEEDYA_STATISTICS=') and '"Check ' in line]
        # One stage text per check.
        self.assertEqual(len(phases), len(started), 'the stage text names each check')
        # Give the values back to the caller for further checks.
        return values

    # Scenario: a normal remux plus package. A failure means the bar jumps, parks, or hides a check from the user (#405).
    def test_a_remux_with_a_package_moves_through_the_whole_bar_and_names_every_check(self):
        # Run it.
        stamps = self.remux('whole.mp4')
        # Apply the shared rules.
        values = self.check_run(stamps)
        # The old behaviour parked near 98 percent in the package; now the remux ends at 60 percent of the bar.
        before_package = [value for _, value in progress_values(stamps)
                          if value <= 0.6]
        # There are bar values in the remux part (up to 0.6).
        self.assertTrue(before_package)
        # More than 15 distinct values at two decimals: the bar moves smoothly rather than in a few jumps.
        self.assertGreater(len({round(value, 2) for value in values}), 15)
        # The bar never stood still for LONGEST_STILL seconds.
        self.assertLess(longest_still(stamps), LONGEST_STILL)
        # The output file exists.
        self.assertTrue((self.folder / 'whole.mp4').is_file())

    # Scenario: the inventory check takes six seconds, with the helper made fast and the read speed made slow. A
    # failure means a long silent check would leave the bar still long enough for the app to say no progress.
    def test_a_slow_check_keeps_the_bar_moving(self):
        # The genuine check function, to be called after the delay.
        real = worker.inventory_check

        # Stand-in that waits six seconds and then does the real work.
        def slow(*arguments, **named):
            # Simulate a long check on a big file on a slow drive.
            time.sleep(6)
            # Pass the call through so the job still completes correctly.
            return real(*arguments, **named)

        # Patch in the slow check, a quiet period of 0.5 s, a look every 0.25 s and a 100 kB/s assumed read rate.
        stamps = self.remux('slow.mp4', [patch.object(worker, 'inventory_check', slow),
                                         patch.object(check_steps, 'QUIET', 0.5),
                                         patch.object(check_steps, 'TICK', 0.25),
                                         patch.object(check_steps, 'DEFAULT_RATE', 1e5)])
        # The usual rules still hold.
        self.check_run(stamps)
        # The bar was never still for long.
        self.assertLess(longest_still(stamps), LONGEST_STILL, 'the slow check never leaves the bar still for long')
        # And without the helper the same run does stand still, which is what the owner saw.
        with patch.object(check_steps, 'QUIET', 999):
            # QUIET of 999 s means the creep never starts, so this is the old behaviour.
            stamps = self.remux('still.mp4', [patch.object(worker, 'inventory_check', slow)])
        # The still time exceeds 5 seconds, proving the test can fail (the slow step lasts six).
        self.assertGreater(longest_still(stamps), 5.0)

    # Runs a join of the two shared clips under time-stamped output; patches are extra patchers. Returns the stamps.
    def join(self, patches=()):
        # A unique output name per call from the nanosecond clock, so repeated joins never collide.
        destination = self.folder / f'joined{time.monotonic_ns()}.mp4'
        # The job as the app would send it.
        job = {'sources': list(map(str, self.clips)), 'destination': str(destination)}
        # The time-stamping standard output.
        out = Stamped()
        # Patchers: capture stdout, send the run log to a harmless path, ignore closing it, plus extras.
        started = [patch('sys.stdout', out), patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)),
                   patch.object(worker, 'close_run_log'), *patches]
        # Start each patch.
        for item in started:
            # Activate it.
            item.start()
        # try/finally guarantees the patches are removed.
        try:
            # Run the join.
            worker.run_join_job(job)
        # Always undo.
        finally:
            # Reverse order of starting.
            for item in reversed(started):
                # Deactivate it.
                item.stop()
        # The reporter must be cleared again.
        self.assertIsNone(check_steps.current)
        # Time-stamped output.
        return out.stamps

    # Scenario: a normal join. A failure means the join's bar goes back, reaches 100 early, or its two checking steps are
    # not logged with a start and a timed end.
    def test_a_join_logs_each_step_with_its_time_and_goes_forward(self):
        # Run it.
        stamps = self.join()
        # Bar values in order.
        values = [value for _, value in progress_values(stamps)]
        # Never decreasing.
        self.assertEqual(values, sorted(values))
        # Ends at 100.
        self.assertEqual(values[-1], 1.0)
        # Only one line reaches 100.
        self.assertEqual(sum(value >= 1 for value in values), 1)
        # Plain text of each line.
        lines = [line for _, line in stamps]
        # The two named checking steps of a join.
        for wanted in ('Checking the joined file', 'Checking what the joined file holds'):
            # A start line.
            self.assertIn(f'Started: {wanted}', lines)
            # And a timed finish line for it.
            self.assertTrue(any(re.match(rf'Finished: {wanted} \(\d+\.\d s\)$', line) for line in lines), wanted)

    # Scenario: the join's inventory check takes six seconds. A failure means a slow join check leaves the bar still
    # long enough for the app's "No progress seen" rule.
    def test_a_slow_join_check_keeps_the_bar_moving(self):
        # The genuine function, to be called after the delay.
        real = worker.join_inventory_check

        # Stand-in that waits six seconds then does the real work.
        def slow(*arguments, **named):
            # Simulate a slow check.
            time.sleep(6)
            # Pass the call through.
            return real(*arguments, **named)

        # Patch the slow check, the fast helper settings, a low read rate, and job_progress.EVERY of 0 so progress
        # lines are not held back by the usual throttle.
        stamps = self.join([patch.object(worker, 'join_inventory_check', slow), patch.object(check_steps, 'QUIET', 0.5),
                            patch.object(check_steps, 'TICK', 0.25), patch.object(check_steps, 'DEFAULT_RATE', 1e5),
                            patch.object(job_progress, 'EVERY', 0)])
        # The bar was never still for long.
        self.assertLess(longest_still(stamps), LONGEST_STILL)


# Run the tests when this file is executed directly.
if __name__ == '__main__':
    unittest.main()
