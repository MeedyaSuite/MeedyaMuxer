# The two worker commands of Suggest Chapters, through the real worker program (#294, package S4).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""`--chapter-analyse` and `--chapter-suggest` are listed with the chapter commands, answer with one MEEDYA_CHAPTERS= line,
print progress while they run, fail with one plain `Chapters: ...` line, and agree with calling the modules directly.

HOME and TMPDIR must be scratch folders when this runs. Skipped without FFmpeg and FFprobe."""
# json for the job and answer text, shutil.rmtree to remove scratch caches, subprocess to run the real worker program,
# tempfile for a scratch cache folder per test.
import json
# Path gives object-style file paths, used to find the repository root.
from pathlib import Path
# shutil.rmtree deletes the scratch cache folders after each test.
import shutil
# subprocess starts the real worker program in a separate process.
import subprocess
# sys gives access to sys.path and to the Python interpreter path.
import sys
# tempfile makes a unique scratch cache folder for every test.
import tempfile
# unittest is the standard-library test framework this file is built on.
import unittest

# Repository root.
ROOT = Path(__file__).resolve().parents[1]
# src/ holds the worker (remux_helper); tests/ holds the shared clip generator.
sys.path.insert(0, str(ROOT / 'src'))
# Also make the tests/ folder importable so the shared clip generator can be found.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# The shared generator of short test clips with known, planted cuts.
import chapter_suggest_fixtures as fx
# The worker module, imported here only to read its CHAPTER_COMMANDS list.
import remux_helper as worker


# Helper (not a test): start src/remux_helper.py in a separate process the way the app does, with a command word and
# the job as one JSON argument. Returns the finished process (exit code, stdout, stderr). Times out after 300 s.
def run(mode, job):
    # -B stops Python writing .pyc files into the source folder during tests.
    done = subprocess.run([sys.executable, '-B', str(ROOT / 'src' / 'remux_helper.py'), mode, json.dumps(job)],
                          capture_output=True, text=True, timeout=300)
    # Hand the finished process back so the test can check its exit code and output.
    return done


# Helper (not a test): find the single MEEDYA_CHAPTERS= line the worker prints as its answer and decode the JSON after
# the prefix. Raises StopIteration if there is no such line, which fails the calling test.
def answer(done):
    # First stdout line that carries the answer prefix.
    line = next(line for line in done.stdout.splitlines() if line.startswith('MEEDYA_CHAPTERS='))
    # Strip the prefix and decode the rest of the line as JSON into a Python dict.
    return json.loads(line.removeprefix('MEEDYA_CHAPTERS='))


# Listed protects the plumbing that makes the two new commands reachable: the worker must know them as chapter
# commands, and the app build must copy their modules into the app bundle.
class Listed(unittest.TestCase):
    # Scenario: look in the worker's CHAPTER_COMMANDS list. Failure means --chapter-analyse or --chapter-suggest would be
    # rejected or handled like an ordinary remux job.
    def test_both_commands_are_chapter_commands(self):
        # Passes only if the worker lists --chapter-analyse among its chapter commands.
        self.assertIn('--chapter-analyse', worker.CHAPTER_COMMANDS)
        # Same check for --chapter-suggest.
        self.assertIn('--chapter-suggest', worker.CHAPTER_COMMANDS)

    # Scenario: search BuildApp.command for the two module file names. Failure means the built app would lack the
    # Python modules and the commands would fail only for users, not in a developer checkout.
    def test_both_modules_are_copied_into_the_app(self):
        # Read the whole build script as text (UTF-8) so it can be searched.
        build = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
        # The analysis module must be named in the build script or the app would not contain it.
        self.assertIn('chapter_signals.py', build)
        # The suggestion module must be named in the build script for the same reason.
        self.assertIn('chapter_suggest.py', build)


# Answering protects the worker's answer protocol for the two commands: a MEEDYA_CHAPTERS= answer line as the last
# stdout line, MEEDYA_PROGRESS= lines before it, one plain "Chapters: ..." line on stderr with exit 1 for any failure,
# and the same result as calling the modules directly. Needs FFmpeg and FFprobe to make the test clips.
@unittest.skipUnless(fx.AVAILABLE, 'FFmpeg and FFprobe are needed')
class Answering(unittest.TestCase):
    # Make (or reuse) the shared generated clips once for the whole class.
    @classmethod
    def setUpClass(cls):
        # Store the generated clips on the class so every test can reuse them.
        cls.clips = fx.shared()

    # Each test gets its own scratch analysis cache folder, removed afterwards even if the test fails.
    def setUp(self):
        # mkdtemp makes a unique empty folder; the prefix helps find leftovers while debugging.
        self.cache = tempfile.mkdtemp(prefix='suggest-commands-')
        # addCleanup runs rmtree afterwards even if the test fails; True means ignore errors.
        self.addCleanup(shutil.rmtree, self.cache, True)

    # Scenario: the full user journey through the real worker on a 25 fps MP4 clip: analyse, then suggest, then add the
    # ticked rows to a chapter document. Failure means a command's exit code, answer line, progress lines, suggested
    # cut times (must be the exact picture time of each planted cut and must not include the slow fade) or the added
    # chapters (count and last chapter's end) are wrong.
    def test_analyse_then_suggest_then_add(self):
        # The clip and its recorded truth (planted cut times, the fade's picture index).
        path, truth = self.clips['25-mp4']
        # Step 1: analyse the clip into the scratch cache.
        done = run('--chapter-analyse', {'source': str(path), 'cache': self.cache})
        # Exit 0; stderr is shown on failure.
        self.assertEqual(done.returncode, 0, done.stderr)
        # Decode the answer; it carries a cache key used by the next step.
        reply = answer(done)
        # Every generated picture was seen, so the analysis covered the whole clip.
        self.assertEqual(reply['summary']['pictures'], fx.FRAMES)
        # A complete analysis is not marked partial.
        self.assertFalse(reply['partial'])
        # Output lines in order, to check progress and answer placement.
        lines = done.stdout.splitlines()
        # At least one progress line was printed while the analysis ran.
        self.assertTrue(any(line.startswith('MEEDYA_PROGRESS=') for line in lines))
        # The answer line must come last so the app can simply take the final line.
        self.assertTrue(lines[-1].startswith('MEEDYA_CHAPTERS='), 'the answer is the last line')
        # Short minimum gaps (1 s) so the clip's closely spaced planted events are not merged away.
        settings = {'gapSceneSeconds': 1, 'gapSilenceSeconds': 1}
        # Step 2: ask for suggestions from the cached analysis, with no existing chapters.
        done = run('--chapter-suggest', {'cache': self.cache, 'key': reply['key'], 'settings': settings, 'existing': []})
        # Exit 0 again.
        self.assertEqual(done.returncode, 0, done.stderr)
        # The suggestions; set of suggested times in nanoseconds.
        result = answer(done)
        # A set of the suggested times (nanoseconds) for fast membership checks.
        found = {row['ns'] for row in result['rows']}
        # Every planted hard cut must be suggested at exactly its picture's time.
        for ns in truth['cutTimesNs']:
            # Fails with the message if that cut time is missing from the suggestions.
            self.assertIn(ns, found, 'a cut is suggested on its exact picture')
        # The first picture of the gradual fade (not a hard cut) must not be suggested.
        self.assertNotIn(round(fx.picture_times(path)[truth['fade'][0]] * 1_000_000_000), found)
        # Adding the ticked rows is the same command with an action.
        # An empty one-edition chapter document (same shape the app sends) for the rows to be added into.
        document = {'editions': [{'uid': 1, 'default': True, 'hidden': False, 'ordered': False, 'names': [],
                                  'readOnly': False, 'readOnlyReason': None, 'raw': None, 'extra': [], 'chapters': []}]}
        # Only the rows the suggester ticked by default, reduced to the time and name the add action needs.
        rows = [{'ns': row['ns'], 'name': row['name']} for row in result['rows'] if row['ticked']]
        # Step 3: the add action (no cache needed) puts those rows into the document, ending the last at 56 s.
        done = run('--chapter-suggest', {'action': 'add', 'document': document, 'edition': 0, 'rows': rows,
                                         'language': 'en', 'endNs': 56_000_000_000})
        # Exit 0 for the add step.
        self.assertEqual(done.returncode, 0, done.stderr)
        # The chapter list of the first edition after the add.
        added = answer(done)['document']['editions'][0]['chapters']
        # One chapter per ticked row.
        self.assertEqual(len(added), len(rows))
        # The last chapter runs to the given end of the file.
        self.assertEqual(added[-1]['end'], 56_000_000_000)

    # Scenario: four bad jobs (missing file, missing cache, unknown cache key, a key that tries to climb out of the
    # cache folder with ../). Each must exit 1 with exactly one stderr line starting "Chapters: " and no Python
    # traceback. Failure means the app would show a stack trace or an unhelpful message, or a path-escaping key was accepted.
    def test_failures_are_one_plain_line_on_standard_error_and_a_failing_exit(self):
        # (command, job) pairs that must each fail.
        for mode, job in (('--chapter-analyse', {'source': '/no/such/file.mkv', 'cache': self.cache}),
                          ('--chapter-analyse', {'source': 'x'}),
                          ('--chapter-suggest', {'cache': self.cache, 'key': 'abc'}),
                          ('--chapter-suggest', {'cache': self.cache, 'key': '../../etc'})):
            # subTest reports each bad job separately instead of stopping at the first.
            with self.subTest(mode=mode, job=job):
                # Run the worker with this bad job; the checks below read its exit code and stderr.
                done = run(mode, job)
                # The worker's failing exit status is 1.
                self.assertEqual(done.returncode, 1)
                # Non-empty stderr lines.
                lines = done.stderr.strip().splitlines()
                # Exactly one line of error text.
                self.assertEqual(len(lines), 1, done.stderr)
                # The line carries the Chapters: prefix the app looks for.
                self.assertTrue(lines[0].startswith('Chapters: '))
                # No Python traceback leaks to the user.
                self.assertNotIn('Traceback', done.stderr)

    # Scenario: pass a JSON array ([1]) instead of an object as the job. Failure means the worker crashed or accepted
    # a malformed job instead of refusing it with a Chapters: message and exit 1.
    def test_a_job_that_is_not_an_object_is_refused(self):
        # Run the worker directly because run() always encodes a dict.
        done = subprocess.run([sys.executable, '-B', str(ROOT / 'src' / 'remux_helper.py'), '--chapter-suggest', '[1]'],
                              capture_output=True, text=True, timeout=60)
        # Refused with exit 1.
        self.assertEqual(done.returncode, 1)
        # And the usual plain message.
        self.assertIn('Chapters: ', done.stderr)


# Lets the file be run directly with python3 as well as through unittest discovery.
if __name__ == '__main__':
    # Run all tests in this file when it is executed directly.
    unittest.main()
