# Progress of long jobs: a percentage that only goes forward and reaches 100 only on success, and an honest time left
# (#310, D-146).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated clips and a controlled clock. HOME and TMPDIR must be scratch folders when this runs."""
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import job_progress
import preference_guard
import remux_helper as worker
from test_exact_sections import READY, make

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'src'
SWIFTC = shutil.which('swiftc')
ARCH = subprocess.run(['/usr/bin/uname', '-m'], capture_output=True, text=True).stdout.strip()


def fractions(text):
    return [float(line.split('=', 1)[1]) for line in text.splitlines() if line.startswith('MEEDYA_PROGRESS=')]


def steps(text):
    return [json.loads(line.split('=', 1)[1]) for line in text.splitlines() if line.startswith('MEEDYA_STEP=')]


class Tracker(unittest.TestCase):
    def setUp(self):
        self.lines, self.time = [], [0.0]
        self.tracker = job_progress.Tracker([('a', 'First', 'write', 100), ('b', 'Second', 'read', 300)],
                                            self.lines.append, lambda: self.time[0])

    def tearDown(self):
        self.tracker.close()

    def values(self):
        return fractions('\n'.join(self.lines))

    def test_a_silent_step_still_shows_the_worker_is_alive(self):
        import time
        self.tracker.step('b')
        deadline = time.time() + 6
        while 'MEEDYA_BEAT=1' not in self.lines and time.time() < deadline:
            time.sleep(0.1)
        self.assertIn('MEEDYA_BEAT=1', self.lines)
        self.assertEqual(self.values(), sorted(self.values()))

    def test_steps_are_weighted_by_bytes_and_movement_inside_them_shows(self):
        self.tracker.step('a')
        self.time[0] = 1
        self.tracker.inner(0.5)
        self.assertEqual(self.values()[-1], 0.125)
        self.tracker.step('b')
        self.assertEqual(self.values()[-1], 0.25)
        self.time[0] = 2
        self.tracker.read(150)
        self.assertEqual(self.values()[-1], 0.625)
        last = steps('\n'.join(self.lines))[-1]
        self.assertEqual((last['step'], last['kind'], last['left'], last['later']), ('Second', 'read', 150, []))

    def test_it_never_goes_back_never_says_it_has_finished_and_prints_sparingly(self):
        self.tracker.step('b')
        self.time[0] = 1
        self.tracker.inner(0.9)
        high = self.values()[-1]
        # A step made again adds work; the percentage holds rather than going back.
        self.tracker.step('again', 'Joining again', 'write', 10000)
        self.assertEqual(self.values()[-1], high)
        count = len(self.lines)
        for n in range(1000):
            self.tracker.read(1000000)
        self.assertEqual(len(self.lines), count)
        self.time[0] = 5
        self.tracker.read(1)
        self.assertEqual(self.values(), sorted(self.values()))
        self.assertLess(self.values()[-1], 1)

    def test_a_watched_folder_moves_the_step(self):
        with tempfile.TemporaryDirectory() as folder:
            self.tracker.step('a', watch=folder)
            Path(folder, 'part').write_bytes(b'x' * 50)
            self.time[0] = 2
            self.tracker.sample()
            self.tracker.close()
            self.assertEqual(self.values()[-1], 0.125)

    def test_an_unmeasured_step_says_so(self):
        self.tracker.step('a')
        self.assertIsNone(steps('\n'.join(self.lines))[-1]['inner'])


@unittest.skipUnless(READY, 'needs FFmpeg with x265, and MKVToolNix')
class Joins(unittest.TestCase):
    def join(self, extension, patches=(), fails=False):
        with tempfile.TemporaryDirectory() as held:
            folder = Path(held)
            clips = [make(folder / f'{n}.mp4', n) for n in (0, 1)]
            job = {'sources': list(map(str, clips)), 'destination': str(folder / f'joined{extension}'),
                   'trims': [{}, {'start': '26', 'unit': 'frames'}]}
            printed = io.StringIO()
            started = [patch.object(worker, 'start_run_log', return_value=(folder / 'log', None)),
                       patch.object(worker, 'close_run_log'), patch.object(job_progress, 'EVERY', 0),
                       patch.object(worker, 'report_failure', lambda stage, error: print(f'{stage}: {error}')),
                       patch('sys.stdout', printed), *patches]
            for item in started:
                item.start()
            try:
                if fails:
                    with self.assertRaises(SystemExit):
                        worker.run_join_job(job)
                else:
                    worker.run_join_job(job)
            finally:
                for item in reversed(started):
                    item.stop()
            self.assertIsNone(job_progress.current)
            return printed.getvalue()

    def test_a_join_goes_forward_names_its_steps_and_reaches_100(self):
        for extension in ('.mkv', '.mp4'):
            with self.subTest(extension):
                text = self.join(extension)
                values = fractions(text)
                self.assertEqual(values, sorted(values), values)
                self.assertEqual(values[-1], 1.0)
                self.assertEqual(sum(value >= 1 for value in values), 1)
                self.assertGreater(len(set(values)), 8, values)
                names = [item['step'] for item in steps(text)]
                for wanted in ('Cutting section 2 of 2', 'Appending the sections', 'Checking the joined file',
                               'Checking what the joined file holds'):
                    self.assertIn(wanted, names)
                checking = [item['inner'] for item in steps(text) if item['step'] == 'Checking the joined file']
                self.assertGreater(len({value for value in checking if value}), 3, 'the check moves as it reads')

    def test_a_failed_join_never_says_100(self):
        text = self.join('.mkv', [patch.object(worker, 'join_inventory_check', side_effect=ValueError('injected'))],
                         fails=True)
        self.assertTrue(fractions(text))
        self.assertLess(max(fractions(text)), 1)


@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class Estimates(unittest.TestCase):
    def test_the_time_left_with_a_controlled_clock(self):
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder, 'progress-estimate-check')
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
                 '-target', f'{ARCH}-apple-macos13.0', '-module-cache-path', str(Path(folder, 'cache')),
                 str(SRC / 'ProgressEstimate.swift'), str(SRC / 'SettingsStore.swift'),
                 str(ROOT / 'tests' / 'memory_settings.swift'), str(ROOT / 'tests' / 'progress_estimate_check.swift'),
                 '-o', str(program)], capture_output=True, text=True, timeout=900)
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            ran = preference_guard.run(self, [program], timeout=120)
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
            self.assertIn('DONE', ran.stdout)

    def build(self, folder, *names):
        program = Path(folder, 'progress-flood-check')
        built = subprocess.run(
            ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-O', '-suppress-warnings',
             '-target', f'{ARCH}-apple-macos13.0', '-module-cache-path', str(Path(folder, 'cache')),
             *[str(SRC / name) for name in names], str(ROOT / 'tests' / 'memory_settings.swift'),
             str(ROOT / 'tests' / 'progress_flood_check.swift'), '-o', str(program)],
            capture_output=True, text=True, timeout=900)
        self.assertEqual(built.returncode, 0, built.stderr[-3000:])
        return program

    def test_a_flood_of_output_and_six_hours_stay_bounded(self):
        with tempfile.TemporaryDirectory() as folder:
            program = self.build(folder, 'OutputPump.swift', 'ProgressEstimate.swift', 'SettingsStore.swift')
            ran = preference_guard.run(self, [program], timeout=300)
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
            self.assertIn('DONE', ran.stdout)
            print(ran.stdout, file=sys.stderr)
            leaks = Path('/usr/bin/leaks')
            if leaks.exists():
                found = subprocess.run([str(leaks), '--atExit', '--', str(program)], capture_output=True, text=True,
                                       timeout=600)
                text = found.stdout + found.stderr
                if 'leaks for' not in text:
                    self.skipTest('leaks could not examine the program here: ' + text[-300:])
                self.assertIn('0 leaks for 0 total leaked bytes', text)

    def test_every_timer_observer_and_reader_has_its_teardown(self):
        pairs = (('Timer.scheduledTimer', '.invalidate()'), ('addObserver(', 'removeObserver('),
                 ('readabilityHandler = {', 'readabilityHandler = nil'), ('makeTimerSource', '.cancel()'),
                 ('.sink', '.cancel()'), ('Task.detached', '.cancel()'))
        for path in sorted(SRC.glob('*.swift')):
            text = path.read_text(encoding='utf-8')
            for made, ended in pairs:
                if made in text and made != 'Task.detached':
                    self.assertIn(ended, text, f'{path.name} makes {made} but never ends it')
            for line in text.splitlines():
                if 'Timer.scheduledTimer' in line or 'center.addObserver(' in line:
                    self.assertIn('[weak ', line, f'{path.name}: {line.strip()}')
        app = (SRC / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
        # The output is read away from the window, handed over in batches, and the reader stops with the job.
        self.assertIn('OutputBatcher()', app)
        self.assertIn('defer { reading.cancel() }', app)
        self.assertIn('BoundedLog.shortened', app)
        self.assertNotIn('transcript.count', app)

    def test_every_job_bar_has_the_percentage_and_the_time(self):
        app = (SRC / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
        self.assertGreaterEqual(app.count('JobProgressView('), 5)
        self.assertNotIn('ProgressView(value: workflow.jobFraction)', app)
        views = (SRC / 'ProgressViews.swift').read_text(encoding='utf-8')
        for needed in ('.periodic(from: .now, by: 1)', 'accessibilityValue(', 'announcementRequested', 'saidStalled',
                       'Whole queue', 'Estimating…'):
            self.assertIn(needed, views)
        build = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
        self.assertIn('struct ElapsedNote', (SRC / 'ResizableSheet.swift').read_text(encoding='utf-8'))
        for name in ('job_progress.py', 'ProgressEstimate.swift', 'ProgressViews.swift', 'OutputPump.swift'):
            self.assertIn(name, build)


if __name__ == '__main__':
    unittest.main()
