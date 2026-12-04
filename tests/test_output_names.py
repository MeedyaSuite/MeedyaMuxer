# The rules for output file names, one table run against the app's Swift and the worker (#306, D-143).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""tests/output_name_check.swift is built with src/OutputName.swift and run with no window; its settings are a
dictionary in memory. HOME and TMPDIR must be scratch folders when this runs."""
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import output_names
import preference_guard
import remux_helper as worker

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'src'
SWIFTC = shutil.which('swiftc')
ARCH = subprocess.run(['/usr/bin/uname', '-m'], capture_output=True, text=True).stdout.strip()
TABLE = ROOT / 'tests' / 'output_name_cases.json'


class Worker(unittest.TestCase):
    def test_the_table(self):
        table = json.loads(TABLE.read_text(encoding='utf-8'))
        for item in table['names']:
            with self.subTest(item['label']):
                errors, warnings = output_names.problems(item['name'], item['folder'], item['derived'], item['fat'])
                self.assertEqual(bool(errors), item['errors'], errors)
                self.assertEqual(bool(warnings), item['warning'], warnings)
        for first, second, same in table['keys']:
            self.assertEqual(output_names.key(first) == output_names.key(second), same, (first, second))

    def test_a_taken_name_is_refused_whatever_its_capitals_or_normalisation(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, 'Café.mkv').write_bytes(b'kept')
            for name in ('Café.mkv', 'café.MKV'):
                with self.assertRaisesRegex(ValueError, 'already exists'):
                    output_names.check_output(Path(folder, name))
            output_names.check_output(Path(folder, 'Café 2.mkv'))
            self.assertEqual(Path(folder, 'Café.mkv').read_bytes(), b'kept')

    def test_the_file_system_is_read(self):
        self.assertEqual(output_names.filesystem_type('/'), 'apfs')
        self.assertEqual(output_names.filesystem_type('/no/such/folder'), '')


class Jobs(unittest.TestCase):
    """The worker still refuses a path that exists, and never changes the file there."""

    def setUp(self):
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.folder = Path(held.name)
        self.source = self.folder / 'clip.mkv'
        self.source.write_bytes(b'not media')

    def join(self, destination):
        said = []
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO), \
                patch.object(worker, 'report_failure', lambda stage, error: said.append(str(error))):
            with self.assertRaises(SystemExit):
                worker.run_join_job({'sources': [str(self.source)], 'destination': str(self.folder / destination)})
        return said[0]

    def test_a_join_never_replaces(self):
        Path(self.folder, 'Caf\u00e9_joined.mkv').write_bytes(b'kept')
        for name in ('Caf\u00e9_joined.mkv', 'cafe\u0301_JOINED.mkv'):
            self.assertRegex(self.join(name), 'unused|already exists')
        self.assertEqual(Path(self.folder, 'Caf\u00e9_joined.mkv').read_bytes(), b'kept')

    def test_a_join_refuses_a_name_the_rules_refuse(self):
        self.assertIn('cannot be used', self.join('a:b.mkv'))
        self.assertIn('too long', self.join('a' * 252 + '.mkv'))

    def test_a_remux_refuses_them_too(self):
        Path(self.folder, 'kept.mp4').write_bytes(b'kept')
        for name, words in (('a:b.mp4', 'cannot be used'), ('a' * 243 + '.mp4', 'too long')):
            said = []
            with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                    patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO), \
                    patch.object(worker, 'check_dependencies', return_value=True), \
                    patch.object(worker, 'probe', return_value={'streams': [], 'format': {}}), \
                    patch.object(worker, 'report_failure', lambda stage, error: said.append(str(error))):
                try:
                    worker.run_native_job({'source': str(self.source), 'destination': str(self.folder / name),
                                           'subtitles': True})
                except SystemExit:
                    pass
            self.assertIn(words, said[0])
        self.assertEqual(Path(self.folder, 'kept.mp4').read_bytes(), b'kept')


class Sources(unittest.TestCase):
    """The app is not launched here, so how the names reach the window is read from the source."""

    def setUp(self):
        self.app = (SRC / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
        self.views = (SRC / 'OutputNameViews.swift').read_text(encoding='utf-8')

    def block(self, start, end):
        first = self.app.index(start)
        return self.app[first:self.app.index(end, first)]

    def test_the_join_uses_the_field_and_no_save_dialog(self):
        join = self.block('func joinClips()', 'private func stopJoin(')
        self.assertNotIn('NSSavePanel', join)
        self.assertIn('plannedJoin(listing: true)', join)
        self.assertIn('joinReservation = OutputNamer.reservationKey', join)
        self.assertIn('!workflow.joinNameUsable', self.app)
        self.assertNotIn('Joined Clips.', self.app)

    def test_a_queued_job_takes_the_planned_name_and_reserves_it(self):
        jobs = self.block('private func prepareJobs(', 'func addToQueue()')
        for needed in ('plannedOutputs(runnable, listing: true)', 'output.plan.name',
                       'OutputNamer.reservationKey', 'reservedDestinations.insert(destinationKey)'):
            self.assertIn(needed, jobs)
        self.assertNotIn(' - remux', self.app)

    def test_space_is_said_before_the_join_starts(self):
        join = self.block('func joinClips()', 'private func stopJoin(')
        self.assertLess(join.index('check.space'), join.index('arguments: ["--join", json]'))
        self.assertIn('stopJoinForSpace', join)

    def test_the_field_is_labelled_and_says_its_state_in_words(self):
        for needed in ('accessibilityLabel("File name for', 'accessibilityValue(', 'Full name \\(plan.name)',
                       'exclamationmark.triangle', 'Back to Default'):
            self.assertIn(needed, self.views)
        build = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
        for name in ('OutputName.swift', 'OutputNameViews.swift', 'output_names.py', 'join_space.py'):
            self.assertIn(name, build)


@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class App(unittest.TestCase):
    def test_the_table_and_the_naming_rules_hold(self):
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder, 'output-name-check')
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
                 '-target', f'{ARCH}-apple-macos13.0', '-module-cache-path', str(Path(folder, 'cache')),
                 str(SRC / 'OutputName.swift'), str(SRC / 'SettingsStore.swift'),
                 str(ROOT / 'tests' / 'memory_settings.swift'), str(ROOT / 'tests' / 'output_name_check.swift'),
                 '-o', str(program)], capture_output=True, text=True, timeout=900)
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            work = Path(folder, 'work')
            work.mkdir()
            ran = preference_guard.run(self, [program, TABLE, work], timeout=120)
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
            self.assertIn('DONE', ran.stdout)


if __name__ == '__main__':
    unittest.main()
