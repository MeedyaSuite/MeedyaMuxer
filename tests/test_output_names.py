# The rules for output file names, one table run against the app's Swift and the worker (#306, D-143).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""tests/output_name_check.swift is built with src/apple/OutputName.swift and run with no window; its settings are a
dictionary in memory. HOME and TMPDIR must be scratch folders when this runs."""
# io.StringIO is used to swallow what the worker prints to stdout during the job tests.
import io
# json reads the shared table of file-name cases (tests/output_name_cases.json).
import json
# Path builds file locations.
from pathlib import Path
# shutil.which finds swiftc so the Swift test can be skipped without it.
import shutil
# subprocess runs uname and swiftc.
import subprocess
# sys.path is edited below so src/ and tests/ modules import.
import sys
# tempfile gives each test a throw-away folder.
import tempfile
# unittest is the test framework.
import unittest
# patch replaces worker functions (logging, failure reporting, probing) for the length of a with-block.
from unittest.mock import patch

# Put src/ on the import path so output_names and remux_helper load.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Put tests/ on the import path so preference_guard loads.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# output_names is the Python rule set for output file names (length, bad characters, taken names).
import output_names
# preference_guard fails a run that wrote to the real ~/Library/Preferences.
import preference_guard
# remux_helper is the worker whose join and remux jobs must refuse bad output names.
import remux_helper as worker

# Repository root (this file is in tests/).
ROOT = Path(__file__).resolve().parents[1]
# Folder with the app's Swift and Python sources.
SRC = ROOT / 'src'
# Full path of swiftc, or None when it is not installed.
SWIFTC = shutil.which('swiftc')
# CPU architecture name so the Swift target matches this machine.
ARCH = subprocess.run(['/usr/bin/uname', '-m'], capture_output=True, text=True).stdout.strip()
# The shared table of name cases, read by both the Python and Swift sides so the two rule sets cannot drift apart.
TABLE = ROOT / 'tests' / 'output_name_cases.json'


# Worker-side naming rules: runs the shared case table through output_names and checks the taken-name refusal and the
# file-system lookup. It protects #306 and D-143 (one set of rules for output names).
class Worker(unittest.TestCase):
    # Scenario: every case in the table gives the error and warning outcome the table says. A failure means the Python rule
    # set disagrees with the shared table (and so with the Swift rules).
    def test_the_table(self):
        # Load the table: a dict with a list of name cases and a list of key pairs.
        table = json.loads(TABLE.read_text(encoding='utf-8'))
        # One case: a label, a name, the folder, the name derived from the source, and whether the disk is FAT.
        for item in table['names']:
            # subTest names the case by label so one failing case does not hide the rest.
            with self.subTest(item['label']):
                # Ask the rules for the problems with this name; errors block saving, warnings only tell the user.
                errors, warnings = output_names.problems(item['name'], item['folder'], item['derived'], item['fat'])
                # An error must exist exactly when the table says so.
                self.assertEqual(bool(errors), item['errors'], errors)
                # A warning must exist exactly when the table says so.
                self.assertEqual(bool(warnings), item['warning'], warnings)
        # Each key row holds two names and whether they must count as the same file.
        for first, second, same in table['keys']:
            # The comparison key folds capitals and Unicode forms, so names that differ only that way must match when the table says.
            self.assertEqual(output_names.key(first) == output_names.key(second), same, (first, second))

    # Scenario: Cafe with an accent exists; the same name with other capitals is refused, a different name is allowed, and
    # the existing file is not touched. A failure means the program could overwrite a file, or wrongly refuse a free name.
    def test_a_taken_name_is_refused_whatever_its_capitals_or_normalisation(self):
        # Throw-away folder removed at the end.
        with tempfile.TemporaryDirectory() as folder:
            # Create the existing file with the content 'kept' as the thing that must survive.
            Path(folder, 'Café.mkv').write_bytes(b'kept')
            # Two spellings that mean the same file on a case-insensitive disk.
            for name in ('Café.mkv', 'café.MKV'):
                # Each must raise ValueError whose message says the name already exists.
                with self.assertRaisesRegex(ValueError, 'already exists'):
                    # The check raises for a taken name.
                    output_names.check_output(Path(folder, name))
            # A different name ('Cafe 2') must pass: no exception is expected.
            output_names.check_output(Path(folder, 'Café 2.mkv'))
            # The original file must still hold its original bytes: checking never writes.
            self.assertEqual(Path(folder, 'Café.mkv').read_bytes(), b'kept')

    # Scenario: the file-system lookup reports apfs for '/' and an empty string for a missing folder. A failure means the
    # FAT/exFAT rules (which are stricter) could be applied or skipped on the wrong disk. This test assumes the machine
    # runs APFS at '/'.
    def test_the_file_system_is_read(self):
        # The root of a Mac is APFS, so the name must be 'apfs'.
        self.assertEqual(output_names.filesystem_type('/'), 'apfs')
        # A path that does not exist gives an empty answer, not an error.
        self.assertEqual(output_names.filesystem_type('/no/such/folder'), '')


# Job-level tests: the worker's join and remux jobs must stop on a bad or taken output name before writing anything.
# They protect D-143: the worker is the last guard even if the app's own check were skipped.
class Jobs(unittest.TestCase):
    """The worker still refuses a path that exists, and never changes the file there."""

    # Each test gets a folder with one source file called clip.mkv that holds text, not media (the jobs fail before reading it).
    def setUp(self):
        # A temporary folder object.
        held = tempfile.TemporaryDirectory()
        # addCleanup removes the folder after the test even if it fails.
        self.addCleanup(held.cleanup)
        # The folder as a Path.
        self.folder = Path(held.name)
        # The path of the stand-in source file.
        self.source = self.folder / 'clip.mkv'
        # Write 9 bytes that are not a real video; the name checks must refuse before the content matters.
        self.source.write_bytes(b'not media')

    # Helper: run a join job to the given destination name and return the failure message the worker reported.
    def join(self, destination):
        # Collects every message passed to report_failure.
        said = []
        # Patch four things for this block: the run-log start (fixed value, no log file), log closing, stdout (silenced) and report_failure (records the message instead of sending it to the app).
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO), \
                patch.object(worker, 'report_failure', lambda stage, error: said.append(str(error))):
            # The job ends by calling sys.exit, which raises SystemExit; the test expects that.
            with self.assertRaises(SystemExit):
                # Run the join job with one source and the chosen destination file name.
                worker.run_join_job({'sources': [str(self.source)], 'destination': str(self.folder / destination)})
        # Return the first (and only) failure message.
        return said[0]

    # Scenario: a join to a name that already exists (even in another capital or accent form) is refused and the existing
    # file is untouched. A failure means a join could overwrite the user's earlier file.
    def test_a_join_never_replaces(self):
        # The existing file, written with an accented e (escape sequence), holding 'kept'.
        Path(self.folder, 'Caf\u00e9_joined.mkv').write_bytes(b'kept')
        # The second name uses a combining accent and different capitals: it must be recognised as the same file.
        for name in ('Caf\u00e9_joined.mkv', 'cafe\u0301_JOINED.mkv'):
            # Both spellings get the same plain refusal asking for an unused path (measured; the old test also accepted "already exists").
            self.assertEqual(self.join(name), 'Choose an unused MKV, MP4 or MOV output path.')
        # The original file still holds 'kept'.
        self.assertEqual(Path(self.folder, 'Caf\u00e9_joined.mkv').read_bytes(), b'kept')

    # Scenario: a join to a name with a colon, or one too long, is refused with a plain message. A failure means a name
    # that cannot be saved is accepted and fails later.
    def test_a_join_refuses_a_name_the_rules_refuse(self):
        # A colon is not allowed in a name; the message says it cannot be used.
        self.assertIn('cannot be used', self.join('a:b.mkv'))
        # 252 letters plus .mkv is over the length limit; the message says too long.
        self.assertIn('too long', self.join('a' * 252 + '.mkv'))

    # Scenario: a remux job gets the same refusals for bad names, and an existing file is left alone. A failure means
    # remux skips the name rules that join applies.
    def test_a_remux_refuses_them_too(self):
        # A file that already exists in the folder, as the thing that must survive.
        Path(self.folder, 'kept.mp4').write_bytes(b'kept')
        # Two bad names with the phrase each must produce.
        for name, words in (('a:b.mp4', 'cannot be used'), ('a' * 243 + '.mp4', 'too long')):
            # Messages collected for this one run.
            said = []
            # Same patching as for the join, plus a pretend dependency check and probe so the job reaches the name check.
            with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                    patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO), \
                    patch.object(worker, 'check_dependencies', return_value=True), \
                    patch.object(worker, 'probe', return_value={'streams': [], 'format': {}}), \
                    patch.object(worker, 'report_failure', lambda stage, error: said.append(str(error))):
                # run_native_job may end by SystemExit after reporting failure.
                try:
                    # Run the remux job with the bad destination.
                    worker.run_native_job({'source': str(self.source), 'destination': str(self.folder / name),
                                           'subtitles': True})
                # The SystemExit is expected: the failure was reported first.
                except SystemExit:
                    # Nothing to do; the message was recorded.
                    pass
            # The recorded message must contain the expected words.
            self.assertIn(words, said[0])
        # The existing file must be unchanged.
        self.assertEqual(Path(self.folder, 'kept.mp4').read_bytes(), b'kept')


# Source-text tests: the app is not launched, so the Swift source is read as text to pin how output names reach the
# window (the name field, the planned name and the reservation). They protect #306 from losing those wiring steps.
class Sources(unittest.TestCase):
    """The app is not launched here, so how the names reach the window is read from the source."""

    # Load the Swift texts once per test.
    def setUp(self):
        # The app's main Swift file.
        self.app = (SRC / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
        # The Swift file with the name field views.
        self.views = (SRC / 'apple' / 'OutputNameViews.swift').read_text(encoding='utf-8')

    # Helper: return the part of the app source from one marker up to the next marker.
    def block(self, start, end):
        # Position of the start marker.
        first = self.app.index(start)
        # Slice from there to the end marker found after it; raises ValueError if the marker is missing (so a renamed function fails loudly).
        return self.app[first:self.app.index(end, first)]

    # Scenario: the join takes its name from the field, never from a save dialog. A failure means the old save panel came
    # back or the join no longer reserves its name.
    def test_the_join_uses_the_field_and_no_save_dialog(self):
        # The text of the joinClips function.
        join = self.block('func joinClips()', 'private func stopJoin(')
        # No save panel must appear in it.
        self.assertNotIn('NSSavePanel', join)
        # It must ask for a planned join name.
        self.assertIn('plannedJoin(listing: true)', join)
        # It must reserve the chosen name so two jobs cannot pick the same file.
        self.assertIn('joinReservation = OutputNamer.reservationKey', join)
        # The Join button must be disabled while the name is unusable.
        self.assertIn('!workflow.joinNameUsable', self.app)
        # The old fixed default name must be gone.
        self.assertNotIn('Joined Clips.', self.app)

    # Scenario: queued jobs use the planned name and reserve it. A failure means a queued job could choose its own name or
    # clash with another job.
    def test_a_queued_job_takes_the_planned_name_and_reserves_it(self):
        # The text of prepareJobs, up to the next function.
        jobs = self.block('private func prepareJobs(', 'func addToQueue()')
        # Things that must be present: planned outputs, the plan name, the reservation key and the reserved-set insert.
        for needed in ('plannedOutputs(runnable, listing: true)', 'output.plan.name',
                       'OutputNamer.reservationKey', 'reservedDestinations.insert(destinationKey)'):
            # Each must appear.
            self.assertIn(needed, jobs)
        # The old ' - remux' suffix naming must be gone.
        self.assertNotIn(' - remux', self.app)

    # Scenario: the free-space check runs before the join process starts. A failure means the app could start a join that
    # then runs out of disk.
    def test_space_is_said_before_the_join_starts(self):
        # The check is in JoinChecking.swift; the shared check in the app calls it, and a join is queued only from what it found.
        checking = (SRC / 'apple' / 'JoinChecking.swift').read_text(encoding='utf-8')
        run = checking[checking.index('func runJoinCheck('):]
        # The space is read from the worker's result on the first comparison, before any question, and again on the last.
        self.assertLess(run.index('check.space'), run.index('check.pairing'))
        self.assertIn('kind: .space', run)
        # In the app the check comes before the job is made, and a refused check ends in stopJoin, never in the join.
        join = self.block('private func checkJoin(', 'private func joinRequest(')
        self.assertLess(join.index('runJoinCheck('), join.index('queuedJoin(ready)'))
        self.assertIn('return stopJoin(refusal, clips: request.clips)', join)
        # The join's own arguments are made only from a finished check.
        self.assertIn('arguments: ["--join", ready.json]', self.app)
        # The space refusal still says the same sentence and shows the worker's message.
        self.assertIn('Not enough free space to join. Nothing was written.', checking)

    # Scenario: the name field is labelled for VoiceOver, shows a warning symbol and a Back to Default button, and all the
    # new files are in the build. A failure means an accessibility label or a source file was dropped.
    def test_the_field_is_labelled_and_says_its_state_in_words(self):
        # Features in OutputNameViews.swift that must exist.
        for needed in ('accessibilityLabel("File name for', 'accessibilityValue(', 'Full name \\(plan.name)',
                       'exclamationmark.triangle', 'Back to Default'):
            # Each must appear in the views file.
            self.assertIn(needed, self.views)
        # Text of the build script, which lists the compiled files.
        build = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
        # The four source files this feature needs.
        for name in ('OutputName.swift', 'OutputNameViews.swift', 'output_names.py', 'join_space.py'):
            # Each must be named in the build script.
            self.assertIn(name, build)


# Swift test: builds the Swift naming rules with tests/output_name_check.swift and runs them against the same table.
# Skipped when swiftc is absent.
@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class App(unittest.TestCase):
    # Scenario: compile and run the Swift side. A failure means the Swift naming rules differ from the table or do not build.
    def test_the_table_and_the_naming_rules_hold(self):
        # A throw-away folder holds the compiled program and its work area.
        with tempfile.TemporaryDirectory() as folder:
            # Where the compiled program goes.
            program = Path(folder, 'output-name-check')
            # Compile the name rules, an in-memory settings stand-in and the check main file into one program (15 minute cap).
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
                 '-target', f'{ARCH}-apple-macos13.0', '-module-cache-path', str(Path(folder, 'cache')),
                 str(SRC / 'apple' / 'OutputName.swift'), str(SRC / 'apple' / 'SettingsStore.swift'),
                 str(ROOT / 'tests' / 'memory_settings.swift'), str(ROOT / 'tests' / 'output_name_check.swift'),
                 '-o', str(program)], capture_output=True, text=True, timeout=900)
            # A non-zero exit means swiftc failed; the end of its error is shown.
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            # The folder the program may create files in while testing taken names.
            work = Path(folder, 'work')
            # Make that folder.
            work.mkdir()
            # Run through the guard, giving the program the table path and the work folder (2 minute cap).
            ran = preference_guard.run(self, [program, TABLE, work], timeout=120)
            # The program exits non-zero if a rule failed; its output says which.
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
            # DONE is printed only if it ran to the end.
            self.assertIn('DONE', ran.stdout)


# Run the tests when the file is executed directly.
if __name__ == '__main__':
    # unittest.main finds and runs the classes above.
    unittest.main()
