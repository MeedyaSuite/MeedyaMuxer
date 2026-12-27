# Progress of long jobs: a percentage that only goes forward and reaches 100 only on success, and an honest time left
# (#310, D-146).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated clips and a controlled clock. HOME and TMPDIR must be scratch folders when this runs."""
# Standard library imports: io.StringIO captures printed text, json parses the progress lines, Path for file paths, shutil.which finds swiftc,
# subprocess runs the compiler and the check programs, sys for the import path and stderr, tempfile for scratch folders, unittest as the framework, patch to replace functions.
import io
from srclayout import src_folder  # which src/ folder holds a file name (D-440)
# json.loads turns the step lines the worker prints into dictionaries.
import json
# Path is the object-style file path.
from pathlib import Path
# shutil.which looks for the Swift compiler.
import shutil
# subprocess builds and runs the Swift check programs.
import subprocess
# sys.path is edited next and sys.stderr is used to show a check's output.
import sys
# tempfile makes scratch folders.
import tempfile
# unittest supplies TestCase and the skip decorators.
import unittest
# patch swaps a function for a fake during one with-block.
from unittest.mock import patch

# Put the project src folder first so the code under test is imported.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Put the tests folder on the path as well.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# job_progress is the Python progress tracker: percentage, steps and time left.
import job_progress
# preference_guard runs a program with a scratch HOME and checks it did not touch the real preferences.
import preference_guard
# remux_helper is the worker program whose join job reports progress.
import remux_helper as worker
# READY says the media tools are installed and make creates a small test clip; reused from the exact-sections tests.
from test_exact_sections import READY, make

# ROOT is the repository folder.
ROOT = Path(__file__).resolve().parents[1]
# SRC is the folder with the app's Swift and Python sources.
SRC = ROOT / 'src'
# Path of the Swift compiler, or None; the Swift tests are skipped without it.
SWIFTC = shutil.which('swiftc')
# The machine type (arm64 or x86_64), used as the compile target.
ARCH = subprocess.run(['/usr/bin/uname', '-m'], capture_output=True, text=True).stdout.strip()


# Helper: collect every MEEDYA_PROGRESS=<fraction> value from the worker's printed text, as floats between 0 and 1.
def fractions(text):
    # Split each matching line at the first '=' and convert the right side to a number.
    return [float(line.split('=', 1)[1]) for line in text.splitlines() if line.startswith('MEEDYA_PROGRESS=')]


# Helper: collect every MEEDYA_STEP=<json> line from the printed text as dictionaries (step name, kind, bytes left and so on).
def steps(text):
    # Split at the first '=' and parse the JSON on the right.
    return [json.loads(line.split('=', 1)[1]) for line in text.splitlines() if line.startswith('MEEDYA_STEP=')]


# Tests for job_progress.Tracker driven by a controlled clock. They protect that the percentage only goes forward, weights steps by their work,
# never claims to be finished early and prints sparingly (#310, D-146); a failure means a jumping bar, a premature 100 percent or a flood of output.
class Tracker(unittest.TestCase):
    # Runs before each test: make a tracker with two steps (a: 100 bytes of writing, b: 300 bytes of reading) and a clock the test controls.
    def setUp(self):
        # lines collects printed output; time is a one-item list so the test can change the fake clock.
        self.lines, self.time = [], [0.0]
        # The tracker prints to lines.append and reads the fake clock instead of real time.
        self.tracker = job_progress.Tracker([('a', 'First', 'write', 100), ('b', 'Second', 'read', 300)],
                                            self.lines.append, lambda: self.time[0])

    # Runs after each test: stop the tracker's background thread.
    def tearDown(self):
        # Close the tracker.
        self.tracker.close()

    # Helper: the progress fractions printed so far.
    def values(self):
        # Join the lines into text and read the fractions.
        return fractions('\n'.join(self.lines))

    # Scenario: a step that reports nothing still prints a heartbeat (MEEDYA_BEAT=1) within about 6 seconds, so the app knows the worker is alive. A failure means a quiet step looks hung.
    def test_a_silent_step_still_shows_the_worker_is_alive(self):
        # time is the real clock here, because the heartbeat uses a real timer.
        import time
        # Begin step b and then print nothing.
        self.tracker.step('b')
        # Give up waiting after 6 seconds.
        deadline = time.time() + 6
        # Poll until the heartbeat line appears or the deadline passes.
        while 'MEEDYA_BEAT=1' not in self.lines and time.time() < deadline:
            # Wait a tenth of a second between polls.
            time.sleep(0.1)
        # The heartbeat must have been printed.
        self.assertIn('MEEDYA_BEAT=1', self.lines)
        # The progress values must never decrease (sorted order equals printed order).
        self.assertEqual(self.values(), sorted(self.values()))

    # Scenario: steps are weighted by their byte counts (a 100, b 300 of 400) and movement inside a step shows. A failure means the percentage is not proportional to the work.
    def test_steps_are_weighted_by_bytes_and_movement_inside_them_shows(self):
        # Begin step a (a quarter of the work).
        self.tracker.step('a')
        # Move the fake clock to one second.
        self.time[0] = 1
        # Report a step half done.
        self.tracker.inner(0.5)
        # Half of a quarter is 0.125.
        self.assertEqual(self.values()[-1], 0.125)
        # Begin step b; step a counts as complete.
        self.tracker.step('b')
        # A quarter is done.
        self.assertEqual(self.values()[-1], 0.25)
        # Move the fake clock to two seconds.
        self.time[0] = 2
        # Report 150 bytes read in step b.
        self.tracker.read(150)
        # A quarter plus half of the three quarters (150 of 300) is 0.625.
        self.assertEqual(self.values()[-1], 0.625)
        # The most recent step line.
        last = steps('\n'.join(self.lines))[-1]
        # It names step b, its kind, 150 bytes left and nothing later.
        self.assertEqual((last['step'], last['kind'], last['left'], last['later']), ('Second', 'read', 150, []))

    # Scenario: the percentage never goes back, never reaches 100 before the end, and a flood of tiny updates prints almost nothing. A failure means a jumping bar, an early 100 percent or a crowded log.
    def test_it_never_goes_back_never_says_it_has_finished_and_prints_sparingly(self):
        # Begin step b.
        self.tracker.step('b')
        # Move the fake clock to one second.
        self.time[0] = 1
        # Report the step 90 percent done.
        self.tracker.inner(0.9)
        # Remember the highest value so far.
        high = self.values()[-1]
        # A step made again adds work; the percentage holds rather than going back.
        # Add a large new step, which would lower the fraction if it were recomputed naively.
        self.tracker.step('again', 'Joining again', 'write', 10000)
        # The printed percentage holds rather than going back.
        self.assertEqual(self.values()[-1], high)
        # Remember how many lines have been printed.
        count = len(self.lines)
        # A thousand tiny updates at the same clock time.
        for n in range(1000):
            # Each reports a million bytes.
            self.tracker.read(1000000)
        # No new line may have been printed (output is rate limited).
        self.assertEqual(len(self.lines), count)
        # Move the fake clock on by several seconds.
        self.time[0] = 5
        # Report one more byte so a new line can be printed.
        self.tracker.read(1)
        # The values are still in rising order.
        self.assertEqual(self.values(), sorted(self.values()))
        # The tracker never says it has finished; only the job's success can do that.
        self.assertLess(self.values()[-1], 1)

    # Scenario: a step that watches a folder measures progress from the bytes written there. A failure means long writes show no movement.
    def test_a_watched_folder_moves_the_step(self):
        # A scratch folder to watch.
        with tempfile.TemporaryDirectory() as folder:
            # Begin step a, watching that folder.
            self.tracker.step('a', watch=folder)
            # Write 50 bytes (half of step a's 100) into it.
            Path(folder, 'part').write_bytes(b'x' * 50)
            # Move the fake clock on.
            self.time[0] = 2
            # Take a measurement of the folder size.
            self.tracker.sample()
            # Close the tracker so no more lines arrive.
            self.tracker.close()
            # Half of a quarter is 0.125.
            self.assertEqual(self.values()[-1], 0.125)

    # Scenario: a step with no measure has no inner progress (None). A failure means a made-up inner value is shown.
    def test_an_unmeasured_step_says_so(self):
        # Begin step a without watching anything.
        self.tracker.step('a')
        # Its inner progress must be None.
        self.assertIsNone(steps('\n'.join(self.lines))[-1]['inner'])


# Tests that run a real join and read the progress it prints. Skipped without FFmpeg with x265 and MKVToolNix.
# They protect that progress goes forward, names its steps, reaches 100 only on success and never on failure; a failure means a misleading bar.
@unittest.skipUnless(READY, 'needs FFmpeg with x265, and MKVToolNix')
class Joins(unittest.TestCase):
    # Helper: run a real two-clip join to the given type with extra patches; return everything printed. fails=True expects the job to exit.
    def join(self, extension, patches=(), fails=False):
        # A scratch folder.
        with tempfile.TemporaryDirectory() as held:
            # Path form of it.
            folder = Path(held)
            # Make two small clips.
            clips = [make(folder / f'{n}.mp4', n) for n in (0, 1)]
            # The job: both clips, a destination, and a trim that starts the second clip at frame 26.
            job = {'sources': list(map(str, clips)), 'destination': str(folder / f'joined{extension}'),
                   'trims': [{}, {'start': '26', 'unit': 'frames'}]}
            # Buffer for printed text.
            printed = io.StringIO()
            # Patches: no real run log, no failure screen, print progress on every update (EVERY 0), failures printed as text, output captured, plus the caller's patches.
            started = [patch.object(worker, 'start_run_log', return_value=(folder / 'log', None)),
                       patch.object(worker, 'close_run_log'), patch.object(job_progress, 'EVERY', 0),
                       patch.object(worker, 'report_failure', lambda stage, error: print(f'{stage}: {error}')),
                       patch('sys.stdout', printed), *patches]
            # Start every patch.
            for item in started:
                # Activate it.
                item.start()
            # try/finally so the patches are undone even if the join raises.
            try:
                # The failing variant expects the job to exit.
                if fails:
                    # The job ends with SystemExit when it fails.
                    with self.assertRaises(SystemExit):
                        # Run the join.
                        worker.run_join_job(job)
                # The normal variant expects success.
                else:
                    # Run the join.
                    worker.run_join_job(job)
            # Always undo the patches.
            finally:
                # Undo in reverse order.
                for item in reversed(started):
                    # Deactivate it.
                    item.stop()
            # The tracker must have been closed and cleared.
            self.assertIsNone(job_progress.current)
            # Return the printed text.
            return printed.getvalue()

    # Scenario: a join prints rising progress, ends at exactly 1.0 once, has many distinct values and names its steps. A failure means a stuck, jumping or unlabelled bar.
    def test_a_join_goes_forward_names_its_steps_and_reaches_100(self):
        # Both output types.
        for extension in ('.mkv', '.mp4'):
            # Report each separately.
            with self.subTest(extension):
                # Run the join.
                text = self.join(extension)
                # The progress values.
                values = fractions(text)
                # They never decrease.
                self.assertEqual(values, sorted(values), values)
                # The last value is 100 percent.
                self.assertEqual(values[-1], 1.0)
                # Only one value reaches 100 percent.
                self.assertEqual(sum(value >= 1 for value in values), 1)
                # There are more than 8 distinct values, so the bar moves smoothly.
                self.assertGreater(len(set(values)), 8, values)
                # The step names printed.
                names = [item['step'] for item in steps(text)]
                # Four steps every join must announce.
                for wanted in ('Cutting section 2 of 2', 'Appending the sections', 'Checking the joined file',
                               'Checking what the joined file holds'):
                    # Each must appear.
                    self.assertIn(wanted, names)
                # The inner progress values of the checking step.
                checking = [item['inner'] for item in steps(text) if item['step'] == 'Checking the joined file']
                # More than three distinct non-empty values show the check moves as it reads.
                self.assertGreater(len({value for value in checking if value}), 3, 'the check moves as it reads')

    # Scenario: a join made to fail (an injected error in the inventory check) never prints 100 percent. A failure means a failed job looks finished.
    def test_a_failed_join_never_says_100(self):
        # Run a join whose inventory check raises ValueError.
        text = self.join('.mkv', [patch.object(worker, 'join_inventory_check', side_effect=ValueError('injected'))],
                         fails=True)
        # Some progress was printed before the failure.
        self.assertTrue(fractions(text))
        # No value reached 1.
        self.assertLess(max(fractions(text)), 1)


# Tests of the Swift progress code: time left, output flooding and the clean-up of timers. Skipped without swiftc.
# They protect that estimates stay sensible, memory use stays bounded under a flood of output and nothing leaks; a failure means a wrong time left or a leak.
@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class Estimates(unittest.TestCase):
    # Scenario: build the Swift estimate check and run it; it prints DONE when all its cases pass. A failure means the time-left maths is wrong (see the check's output).
    def test_the_time_left_with_a_controlled_clock(self):
        # A scratch folder for the build.
        with tempfile.TemporaryDirectory() as folder:
            # Where the compiled check goes.
            program = Path(folder, 'progress-estimate-check')
            # Compile ProgressEstimate and its helpers with swiftc for this machine, with a private module cache.
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
                 '-target', f'{ARCH}-apple-macos13.0', '-module-cache-path', str(Path(folder, 'cache')),
                 str(SRC / 'apple' / 'ProgressEstimate.swift'), str(SRC / 'apple' / 'SettingsStore.swift'),
                 str(ROOT / 'tests' / 'memory_settings.swift'), str(ROOT / 'tests' / 'progress_estimate_check.swift'),
                 '-o', str(program)], capture_output=True, text=True, timeout=900)
            # Compilation must succeed; the last 3000 characters of the error are shown if not.
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            # Run the check with a scratch HOME and a 120 second limit.
            ran = preference_guard.run(self, [program], timeout=120)
            # It must exit 0.
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
            # It prints DONE only when every case ran.
            self.assertIn('DONE', ran.stdout)

    # Helper: compile the flood check with the named Swift source files (optimised with -O) and return the program path.
    def build(self, folder, *names):
        # Where the compiled check goes.
        program = Path(folder, 'progress-flood-check')
        # Compile with swiftc through xcrun; -O optimises so the timing of the flood is realistic.
        built = subprocess.run(
            ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-O', '-suppress-warnings',
             '-target', f'{ARCH}-apple-macos13.0', '-module-cache-path', str(Path(folder, 'cache')),
             *[str(SRC / src_folder(name) / name) for name in names], str(ROOT / 'tests' / 'memory_settings.swift'),
             str(ROOT / 'tests' / 'progress_flood_check.swift'), '-o', str(program)],
            capture_output=True, text=True, timeout=900)
        # Compilation must succeed.
        self.assertEqual(built.returncode, 0, built.stderr[-3000:])
        # Hand back the program path.
        return program

    # Scenario: a flood of output and a simulated six hour job keep memory bounded, and the program leaks nothing (checked with the leaks tool). A failure means unbounded growth or a leak.
    def test_a_flood_of_output_and_six_hours_stay_bounded(self):
        # A scratch folder for the build.
        with tempfile.TemporaryDirectory() as folder:
            # Build the flood check with the output pump and the estimate code.
            program = self.build(folder, 'OutputPump.swift', 'ProgressEstimate.swift', 'SettingsStore.swift', 'RunLogText.swift', 'RunLogDock.swift', 'PaneSplit.swift')
            # Run it with a scratch HOME and a 300 second limit.
            ran = preference_guard.run(self, [program], timeout=300)
            # It must exit 0.
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
            # It prints DONE when it completes.
            self.assertIn('DONE', ran.stdout)
            # Show the check's measurements in the test log.
            print(ran.stdout, file=sys.stderr)
            # Apple's leaks tool.
            leaks = Path('/usr/bin/leaks')
            # Only run it where it exists.
            if leaks.exists():
                # Run the program under leaks, which reports unreleased memory when the program exits.
                found = subprocess.run([str(leaks), '--atExit', '--', str(program)], capture_output=True, text=True,
                                       timeout=600)
                # Gather both output streams.
                text = found.stdout + found.stderr
                # Without the summary line leaks could not examine the program.
                if 'leaks for' not in text:
                    # Skip with the reason rather than fail.
                    self.skipTest('leaks could not examine the program here: ' + text[-300:])
                # No leaks were found.
                self.assertIn('0 leaks for 0 total leaked bytes', text)

    # Scenario: every Swift timer, observer, reader and subscription in the sources has a matching clean-up, and timers and observers capture self weakly. A failure means a leak waiting to happen.
    def test_every_timer_observer_and_reader_has_its_teardown(self):
        # Pairs of (what starts a long-lived thing, what ends it).
        pairs = (('Timer.scheduledTimer', '.invalidate()'), ('addObserver(', 'removeObserver('),
                 ('readabilityHandler = {', 'readabilityHandler = nil'), ('makeTimerSource', '.cancel()'),
                 ('.sink', '.cancel()'), ('Task.detached', '.cancel()'))
        # Look at every Swift source file in a fixed order.
        for path in sorted((SRC / 'apple').glob('*.swift')):
            # Read the file text.
            text = path.read_text(encoding='utf-8')
            # Check each pair.
            for made, ended in pairs:
                # Task.detached is skipped because detached tasks end on their own.
                if made in text and made != 'Task.detached':
                    # A file that starts one must also contain the matching end.
                    self.assertIn(ended, text, f'{path.name} makes {made} but never ends it')
            # Look at every line.
            for line in text.splitlines():
                # Lines that start timers or notification observers.
                if 'Timer.scheduledTimer' in line or 'center.addObserver(' in line:
                    # They must capture self weakly so they do not keep the object alive.
                    self.assertIn('[weak ', line, f'{path.name}: {line.strip()}')
        # The whole app source as text; this test pins source text so keep comments out of pinned Swift snippets.
        app = (SRC / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
        # The output is read away from the window, handed over in batches, and the reader stops with the job.
        # Output is handed to the window in batches.
        self.assertIn('OutputBatcher()', app)
        # The reader stops when the job ends.
        self.assertIn('defer { reading.cancel() }', app)
        # The log shown is length-limited.
        self.assertIn('BoundedLog.shortened', app)
        # The old unbounded transcript counting is gone.
        self.assertNotIn('transcript.count', app)

    # Scenario: the app shows every job bar through JobProgressView with percentage and time left. A failure means a job screen shows a bare bar.
    def test_every_job_bar_has_the_percentage_and_the_time(self):
        # The app source as text.
        app = (SRC / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
        # At least five job screens use the shared view.
        self.assertGreaterEqual(app.count('JobProgressView('), 5)
        # The plain bar is no longer used directly.
        self.assertNotIn('ProgressView(value: workflow.jobFraction)', app)
        # The progress views source as text.
        views = (SRC / 'apple' / 'ProgressViews.swift').read_text(encoding='utf-8')
        # Features the shared view must have: a once-a-second refresh, accessibility value, announcements, a stalled notice, the queue total and an estimating label.
        for needed in ('.periodic(from: .now, by: 1)', 'accessibilityValue(', 'announcementRequested', 'saidStalled',
                       'Whole queue', 'Estimating…'):
            # Each must be present.
            self.assertIn(needed, views)
        # The build script text.
        build = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
        # The elapsed-time note view lives in ResizableSheet.swift.
        self.assertIn('struct ElapsedNote', (SRC / 'apple' / 'ResizableSheet.swift').read_text(encoding='utf-8'))
        # Files the build must include.
        for name in ('job_progress.py', 'ProgressEstimate.swift', 'ProgressViews.swift', 'OutputPump.swift'):
            # Each must be named in BuildApp.command.
            self.assertIn(name, build)


# Run the tests when the file is executed directly.
if __name__ == '__main__':
    # unittest.main discovers and runs the classes above.
    unittest.main()
