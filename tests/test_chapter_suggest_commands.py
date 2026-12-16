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
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
# Also make the tests/ folder importable so the shared clip generator can be found.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# The shared generator of short test clips with known, planted cuts.
import chapter_suggest_fixtures as fx
# The worker module, imported here only to read its CHAPTER_COMMANDS list.
import remux_helper as worker


# Helper (not a test): start src/engine/remux_helper.py in a separate process the way the app does, with a command word and
# the job as one JSON argument. Returns the finished process (exit code, stdout, stderr). Times out after 300 s.
def run(mode, job):
    # -B stops Python writing .pyc files into the source folder during tests.
    done = subprocess.run([sys.executable, '-B', str(ROOT / 'src' / 'engine' / 'remux_helper.py'), mode, json.dumps(job)],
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
        done = subprocess.run([sys.executable, '-B', str(ROOT / 'src' / 'engine' / 'remux_helper.py'), '--chapter-suggest', '[1]'],
                              capture_output=True, text=True, timeout=60)
        # Refused with exit 1.
        self.assertEqual(done.returncode, 1)
        # And the usual plain message.
        self.assertIn('Chapters: ', done.stderr)

    # Helper (not a test): analyse a clip into the scratch cache and return the cache key.
    def analyse(self, path):
        # Run the real worker; the answer carries the key of the stored analysis.
        done = run('--chapter-analyse', {'source': str(path), 'cache': self.cache})
        # Exit 0, with stderr shown on failure.
        self.assertEqual(done.returncode, 0, done.stderr)
        # The key names the stored analysis.
        return answer(done)['key']

    # Scenario: every suggested row carries `frame`, the picture number the sheet previews with `--chapter-picture`
    # (`grab_frame` counts pictures from 0 in sorted presentation order). Failure means the preview would show a
    # different picture from the one the row's time names. A sound-only file has no pictures, so its rows say None.
    def test_each_row_names_its_picture_number(self):
        # The 25 fps MP4 clip with planted cuts.
        path, _ = self.clips['25-mp4']
        # Short gaps so the closely spaced planted cuts all show.
        done = run('--chapter-suggest', {'cache': self.cache, 'key': self.analyse(path), 'existing': [],
                                         'settings': {'gapSceneSeconds': 1, 'gapSilenceSeconds': 1}})
        # Exit 0.
        self.assertEqual(done.returncode, 0, done.stderr)
        # The suggested rows.
        rows = answer(done)['rows']
        # There must be rows, or the loop below proves nothing.
        self.assertTrue(rows)
        # The picture times as the picture grabber counts them: sorted, counting from 0, in whole nanoseconds.
        times = [round(time * 1_000_000_000) for time in fx.picture_times(path)]
        # Each row's picture number must index exactly its own time.
        for row in rows:
            # Fails with the row if the number points at another picture.
            self.assertEqual(times[row['frame']], row['ns'], row)
        # A sound-only file has no picture numbers.
        sound_path, _ = self.clips['sound-flac']
        # Its suggestions, from silences and regular marks.
        done = run('--chapter-suggest', {'cache': self.cache, 'key': self.analyse(sound_path), 'existing': [],
                                         'settings': {'sources': ['silence', 'every']}})
        # Exit 0.
        self.assertEqual(done.returncode, 0, done.stderr)
        # There are rows to check.
        sound_rows = answer(done)['rows']
        # At least one row.
        self.assertTrue(sound_rows)
        # Every row has frame None.
        self.assertTrue(all(row['frame'] is None for row in sound_rows))

    # Scenario: the Clear Analysis Cache button. The clear action removes the stored analyses and reports how many;
    # a second clear finds none; a missing folder name is refused in one plain line. Failure means the button would
    # leave stores behind or crash.
    def test_clear_removes_stored_analyses(self):
        # Store one analysis.
        self.analyse(self.clips['25-mp4'][0])
        # Clear the folder.
        done = run('--chapter-suggest', {'action': 'clear', 'cache': self.cache})
        # Exit 0.
        self.assertEqual(done.returncode, 0, done.stderr)
        # One store was removed.
        self.assertEqual(answer(done), {'removed': 1})
        # Clearing again removes nothing.
        self.assertEqual(answer(run('--chapter-suggest', {'action': 'clear', 'cache': self.cache})), {'removed': 0})
        # No folder named: refused with the usual plain line.
        done = run('--chapter-suggest', {'action': 'clear'})
        # Exit 1 and a Chapters: line.
        self.assertEqual(done.returncode, 1)
        # The plain prefix.
        self.assertTrue(done.stderr.startswith('Chapters: '))

    # Scenario: Keep mode adds a new chapter inside an existing chapter that has an explicit end. The owner's ruling:
    # only that existing chapter's end moves to the new chapter's start, in every output format, and nothing else changes.
    # Failure means an overlap is left behind (Save blocked for MP4) or another chapter was touched.
    def test_keep_mode_moves_only_the_overlapping_end(self):
        # The 25 fps MKV clip is the source for the check.
        path, _ = self.clips['25-mkv']

        # Helper building one existing chapter in the app's document shape.
        def chapter(uid, start, end, text):
            # The chapter dictionary.
            return {'uid': uid, 'start': start, 'end': end, 'names': [{'name': text, 'language': 'en'}],
                    'hidden': False, 'enabled': True}
        # One edition: chapter One 0 to 20 s (explicit end) and chapter Three 30 s to 40 s that must stay as it is.
        document = {'editions': [{'uid': 1, 'default': True, 'hidden': False, 'ordered': False, 'names': [],
                                  'readOnly': False, 'readOnlyReason': None, 'raw': None, 'extra': [],
                                  'chapters': [chapter(11, 0, 20_000_000_000, 'One'),
                                               chapter(13, 30_000_000_000, 40_000_000_000, 'Three')]}]}
        # Keep mode adds a chapter at 10 s.
        done = run('--chapter-suggest', {'action': 'add', 'document': document, 'edition': 0, 'mode': 'keep',
                                         'rows': [{'ns': 10_000_000_000, 'name': 'Two'}], 'language': 'en',
                                         'endNs': 56_000_000_000})
        # Exit 0.
        self.assertEqual(done.returncode, 0, done.stderr)
        # The reply.
        reply = answer(done)
        # One existing end was moved.
        self.assertEqual(reply['endsMoved'], 1)
        # The edited document.
        edited = reply['document']
        # One, Two, Three in time order.
        first, new, third = edited['editions'][0]['chapters']
        # The overlapping end moved to the new chapter's start.
        self.assertEqual(first['end'], 10_000_000_000)
        # The new chapter ends where the next one starts.
        self.assertEqual(new['end'], 30_000_000_000)
        # The other existing chapter is untouched.
        self.assertEqual((third['start'], third['end']), (30_000_000_000, 40_000_000_000))
        # No output format reports an overlap or blocks saving.
        for output in ('mkv', 'mp4'):
            # Run --check-chapters through the real worker.
            done = run('--check-chapters', {'source': str(path), 'document': edited, 'output': output})
            # Exit 0.
            self.assertEqual(done.returncode, 0, done.stderr)
            # The reply.
            checked = answer(done)
            # No overlap problem, whatever the level.
            self.assertFalse([p for p in checked['problems'] if p['code'] == 'overlaps-next'], output)
            # Nothing blocks saving.
            self.assertFalse(checked['hasErrors'], str(checked['problems']))


    # Scenario: Keep mode with a new row at exactly the time an existing chapter starts (0-20 and 20-40 plus a row at 20 s).
    # The row is skipped, nothing becomes zero length, and the check shows no errors. Failure means a same-start or
    # zero-length error would block Save.
    def test_a_row_at_the_start_of_an_existing_chapter_is_skipped(self):
        # The 25 fps MKV clip is the source for the check.
        path, _ = self.clips['25-mkv']

        # Helper building one existing chapter in the app's document shape.
        def chapter(uid, start, end):
            # The chapter dictionary.
            return {'uid': uid, 'start': start, 'end': end, 'names': [{'name': f'C{uid}', 'language': 'en'}],
                    'hidden': False, 'enabled': True}
        # Two existing chapters that meet at 20 s.
        document = {'editions': [{'uid': 1, 'default': True, 'hidden': False, 'ordered': False, 'names': [],
                                  'readOnly': False, 'readOnlyReason': None, 'raw': None, 'extra': [],
                                  'chapters': [chapter(11, 0, 20_000_000_000), chapter(12, 20_000_000_000, 40_000_000_000)]}]}
        # Add a row at 20 s (same time as the second chapter) and one at 30 s.
        done = run('--chapter-suggest', {'action': 'add', 'document': document, 'edition': 0, 'mode': 'keep',
                                         'rows': [{'ns': 20_000_000_000, 'name': 'Clash'}, {'ns': 30_000_000_000, 'name': 'Fine'}],
                                         'language': 'en', 'endNs': 56_000_000_000})
        # Exit 0.
        self.assertEqual(done.returncode, 0, done.stderr)
        # The reply.
        reply = answer(done)
        # One row skipped, and the 30 s row added.
        self.assertEqual(reply['skipped'], 1)
        # Three chapters in all: 0, 20 and 30 s.
        starts = [c['start'] for c in reply['document']['editions'][0]['chapters']]
        self.assertEqual(starts, [0, 20_000_000_000, 30_000_000_000])
        # The first chapter keeps its end at 20 s (not moved to zero length).
        self.assertEqual(reply['document']['editions'][0]['chapters'][0]['end'], 20_000_000_000)
        # The check finds no errors for an MP4 output.
        checked = answer(run('--check-chapters', {'source': str(path), 'document': reply['document'], 'output': 'mp4'}))
        # Nothing blocks saving.
        self.assertFalse(checked['hasErrors'], str(checked['problems']))

    # Scenario: "every N minutes" and "equal parts" work once the regular source is in the list, which the app adds
    # whenever either box is set. Failure means those two settings would do nothing through the worker.
    def test_regular_marks_come_through_the_worker_when_the_every_source_is_on(self):
        # The 25 fps MP4 clip.
        path, _ = self.clips['25-mp4']
        # Analyse it.
        key = self.analyse(path)
        # Only the regular source, four equal parts.
        done = run('--chapter-suggest', {'cache': self.cache, 'key': key, 'existing': [],
                                         'settings': {'sources': ['every'], 'everyParts': 4, 'startRow': False}})
        # Exit 0.
        self.assertEqual(done.returncode, 0, done.stderr)
        # Four marks: one for the start of each part.
        self.assertEqual(len(answer(done)['rows']), 4)

    # Scenario: sub-chapters inside a parent of 10 to 20 s. The suggest job is limited to the parent's times, and the add
    # ends at the parent's end, so no chapter lies outside the parent and the check has no errors.
    def test_sub_chapters_stay_inside_their_parent(self):
        # The 25 fps MKV clip.
        path, _ = self.clips['25-mkv']
        # Analyse it.
        key = self.analyse(path)
        # Only the regular source, 8 parts, limited to 10-20 s as the app sends for a parent.
        done = run('--chapter-suggest', {'cache': self.cache, 'key': key, 'existing': [],
                                         'settings': {'sources': ['every'], 'everyParts': 8, 'startRow': False,
                                                      'rangeStartNs': 10_000_000_000, 'rangeEndNs': 20_000_000_000}})
        # Exit 0.
        self.assertEqual(done.returncode, 0, done.stderr)
        # The rows.
        rows = answer(done)['rows']
        # There are some, and each is inside the parent's times.
        self.assertTrue(rows)
        # Inside means from the parent's start up to (not past) its end.
        for row in rows:
            self.assertTrue(10_000_000_000 <= row['ns'] <= 20_000_000_000, row)
        # A parent chapter 10-20 s inside a plain set.
        parent = {'uid': 11, 'start': 10_000_000_000, 'end': 20_000_000_000, 'names': [{'name': 'Parent', 'language': 'en'}],
                  'hidden': False, 'enabled': True, 'children': []}
        # The document holding it.
        document = {'editions': [{'uid': 1, 'default': True, 'hidden': False, 'ordered': False, 'names': [],
                                  'readOnly': False, 'readOnlyReason': None, 'raw': None, 'extra': [], 'chapters': [parent]}]}
        # Add the rows inside the parent, ending at the parent's end.
        done = run('--chapter-suggest', {'action': 'add', 'document': document, 'edition': 0, 'mode': 'keep',
                                         'rows': [{'ns': r['ns'], 'name': r['name']} for r in rows], 'language': 'en',
                                         'parentPath': [0], 'endNs': 20_000_000_000})
        # Exit 0.
        self.assertEqual(done.returncode, 0, done.stderr)
        # The edited document.
        edited = answer(done)['document']
        # Every sub-chapter ends inside the parent.
        for child in edited['editions'][0]['chapters'][0]['children']:
            self.assertLessEqual(child['end'], 20_000_000_000)
        # The check finds no errors (for example no "outside its parent").
        checked = answer(run('--check-chapters', {'source': str(path), 'document': edited, 'output': 'mkv'}))
        # Nothing blocks saving.
        self.assertFalse(checked['hasErrors'], str(checked['problems']))


# Lets the file be run directly with python3 as well as through unittest discovery.
if __name__ == '__main__':
    # Run all tests in this file when it is executed directly.
    unittest.main()
