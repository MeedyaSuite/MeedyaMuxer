# Reading a file for Properties: parallel tools, time limits, output caps, partial results, revisions and the cache (P2).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Fake programs (small Python scripts that sleep, print too much, fail or print broken JSON) prove the limits, the cap, the
process-group kill and the partial result. The end-to-end test runs the real command on generated media and is skipped
without FFmpeg, FFprobe and MediaInfo. HOME and TMPDIR must be scratch folders when this runs."""
# json decodes the revision files the reader writes and encodes fake tool output.
import json
# os.kill, os.environ and os.utime are used for process checks, locale settings and file times.
import os
# Path builds file paths.
from pathlib import Path
# shutil.which finds ffmpeg, ffprobe and mediainfo for the end-to-end tests.
import shutil
# subprocess starts fake programs and the real worker command.
import subprocess
# sys.path is extended so src/ and tests/ can be imported.
import sys
# tempfile makes scratch folders.
import tempfile
# time.sleep and time.monotonic make and measure waits (time limits are the thing under test).
import time
# unittest is the test framework.
import unittest

# The repository root.
ROOT = Path(__file__).resolve().parents[1]
# Make src/ importable.
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
# Make tests/ importable.
sys.path.insert(0, str(ROOT / 'tests'))
# properties_read runs the tools in parallel under limits and builds the revisions (the code under test).
import properties_read as read
# properties_model supplies the schema number that the end-to-end test compares.
import properties_model as model

# The system Python 3, used to run the small fake-tool scripts, so the tests do not depend on PATH.
PYTHON = '/usr/bin/python3'
# Stored FFprobe and MediaInfo outputs, one folder per case.
FIXTURES = ROOT / 'tests' / 'fixtures' / 'properties'


# Returns True while a process with this id still exists. os.kill with signal 0 sends nothing; it only checks that the process can be signalled.
def pids_alive(pid):
    # Ask the system about the process.
    try:
        # Signal 0 performs the existence and permission checks without delivering a signal.
        os.kill(pid, 0)
    # ProcessLookupError (no such process) is an OSError.
    except OSError:
        # Gone.
        return False
    # Still there.
    return True


# Shared set-up for the reading tests: a scratch folder, a stand-in media file, and helpers that write small fake-tool scripts and build a 'plan' (the tools to run, their versions and the cache folder).
class Base(unittest.TestCase):
    # Each test gets a fresh scratch folder and a stand-in 'media' file (the tools are fakes, so its bytes do not matter).
    def setUp(self):
        # A self-deleting temporary folder.
        holder = tempfile.TemporaryDirectory()
        # Delete it after the test.
        self.addCleanup(holder.cleanup)
        # Resolved path (no symlinks) of the scratch folder.
        self.root = Path(holder.name).resolve()
        # Path of the stand-in media file.
        self.media = self.root / 'clip.mkv'
        # Fill it with placeholder bytes.
        self.media.write_bytes(b'not really media')

    # Writes a Python script with the given body into the scratch folder and returns the argument list that runs it, [python, path]. Used as a fake tool command.
    def script(self, name, body):
        # Where the script goes.
        path = self.root / name
        # Write the script text.
        path.write_text(body, encoding='utf-8')
        # The command list the reader will start.
        return [PYTHON, str(path)]

    # Returns the stored text of a fixture file (for example ffprobe.json of the mkv_hdr10 case).
    def fixture(self, case, name):
        # Read it as UTF-8 text.
        return (FIXTURES / case / name).read_text(encoding='utf-8')

    # Makes a fake tool that just prints the given text. The text goes in a file; the script reads and writes it, so no quoting problems arise.
    def printer(self, name, text):
        # File holding the text to print.
        holder = self.root / (name + '.txt')
        # Store the text.
        holder.write_text(text, encoding='utf-8')
        # A script that copies that file to standard output; {...!r} puts a safely quoted path in the script.
        return self.script(name + '.py', f'import sys\nsys.stdout.write(open({str(holder)!r}, encoding="utf-8").read())\n')

    # Builds a complete plan dictionary with fake FFprobe, MediaInfo and text-report tools that print the stored mkv_hdr10 outputs, fixed tool versions, a cache folder and build number 71. Keyword arguments replace entries.
    def plan(self, **more):
        # FFprobe prints the stored JSON.
        plan = {'ffprobe': self.printer('ff', self.fixture('mkv_hdr10', 'ffprobe.json')),
                # MediaInfo prints its stored JSON.
                'mediainfo': self.printer('mi', self.fixture('mkv_hdr10', 'mediainfo.json')),
                # The plain text report is the words 'text report'.
                'mediainfo_text': self.printer('mit', 'text report'),
                # The full text report is 'full text report'.
                'mediainfo_full': self.printer('mif', 'full text report'),
                # Tool and app versions; they are part of the cache key (a new tool version must not reuse an old cache).
                'versions': {'ffprobe': '9.1', 'mediainfo': '26.10', 'ours': '71'}, 'cache': str(self.root / 'cache'),
                # The app build number, also part of the cache key.
                'build': '71'}
        # Apply the test's overrides (for example a hanging FFprobe, or None for a missing tool).
        plan.update(more)
        # The finished plan.
        return plan

    # Runs read_properties on the stand-in file with a plan and optional limits. Returns (final model, list of every published revision as parsed JSON, list of progress messages).
    def run_read(self, plan, limits=None):
        # Paths of published revision files, and progress messages.
        published, said = [], []
        # published.append and said.append are the callbacks the reader calls for each revision file and each progress message.
        built = read.read_properties(str(self.media), plan, published.append, said.append, limits)
        # Read back each published file so tests can inspect every revision.
        return built, [json.loads(Path(p).read_text(encoding='utf-8')) for p in published], said


# Protects run_tool: one tool run with a time limit and an output cap, killing the whole process group on overrun, and reporting missing, failed and unparseable results in plain words.
class RunTool(Base):
    # Scenario: a program that starts a child process and then sleeps for 60 s, run with a 1 s limit. A failure means a runaway tool could keep running (and its children) after the read gave up.
    def test_a_program_that_sleeps_is_stopped_with_everything_it_started(self):
        # File where the fake program will record its child's process id.
        marker = self.root / 'child.pid'
        # The script starts a 60-second /bin/sleep child, writes the child's pid to the marker, then sleeps 60 s itself.
        argv = self.script('sleeper.py', f'import subprocess, time\nchild = subprocess.Popen(["/bin/sleep", "60"])\n'
                                         # (Continuation: write the child's pid, then sleep.)
                                         f'open({str(marker)!r}, "w").write(str(child.pid))\ntime.sleep(60)\n')
        # Start time, to prove the limit was enforced promptly.
        started = time.monotonic()
        # Run with a 1-second limit.
        result = read.run_tool(argv, limit=1)
        # The result says it timed out.
        self.assertEqual(result.state, 'timedOut')
        # It returned within 8 s, not after the 60 s sleep.
        self.assertLess(time.monotonic() - started, 8)
        # The message states the limit in plain words.
        self.assertIn('did not finish within 1 s', result.message)
        # Give the system a moment to finish removing the killed processes.
        time.sleep(0.5)
        # The child must be gone too: the whole process group was killed.
        self.assertFalse(pids_alive(int(marker.read_text())), 'the child of the stopped program is still running')

    # Scenario: a program that prints 100 kB chunks for ever, with a 1,000,000-byte cap. A failure means one noisy tool could use up memory.
    def test_a_program_that_prints_too_much_is_stopped_at_the_cap(self):
        # An endless loop printing 100,000 'x' characters and flushing each time.
        argv = self.script('flood.py', 'import sys\nwhile True:\n    sys.stdout.write("x" * 100000)\n    sys.stdout.flush()\n')
        # Limit 20 s, cap 1 MB: the cap is reached long before the limit.
        result = read.run_tool(argv, limit=20, cap=1_000_000)
        # Exceeding the cap is a failure, not a time-out.
        self.assertEqual(result.state, 'failed')
        # The message says the program printed more than the cap.
        self.assertIn('more than', result.message)
        # Only a little more than the cap was kept (the last chunk may overshoot).
        self.assertLessEqual(len(result.out), 1_100_000)

    # Scenario: a program that writes to its error output and exits with status 3. A failure means the user would not see why the tool failed.
    def test_a_failing_program_says_what_it_said(self):
        # Error text 'first' then 'it broke' on separate lines, then exit status 3.
        result = read.run_tool(self.script('bad.py', 'import sys\nsys.stderr.write("first\\nit broke\\n")\nsys.exit(3)\n'))
        # A non-zero exit is a failure.
        self.assertEqual(result.state, 'failed')
        # The message includes the program's last error line.
        self.assertIn('it broke', result.message)

    # Scenario: a program path that does not exist. A failure means the reader crashes or calls it a failure instead of 'missing'.
    def test_a_missing_program_is_missing_not_a_crash(self):
        # A path with nothing at it gives the state 'missing'.
        self.assertEqual(read.run_tool([str(self.root / 'nothing')]).state, 'missing')

    # Scenario: a tool prints text that is not JSON, then valid JSON that is not an object. A failure means a bad tool answer is accepted as data.
    def test_broken_json_marks_the_source_failed(self):
        # Run a script printing '{not json'.
        result = read.run_tool(self.script('junk.py', 'print("{not json")\n'))
        # Try to parse its output as FFprobe's JSON.
        value, shown = read.parse_json(result, 'FFprobe')
        # No value comes back.
        self.assertIsNone(value)
        # The source is marked failed.
        self.assertEqual(shown.state, 'failed')
        # A script printing the valid JSON list [1], which is not the expected object.
        value, shown = read.parse_json(read.run_tool(self.script('list.py', 'print("[1]")\n')), 'FFprobe')
        # Also rejected.
        self.assertIsNone(value)


# Protects read_properties end to end with fake tools: the two published revisions, hung or failing checks, partial results and refused paths.
class Reading(Base):
    # Scenario: a plan with one fast check that reports Dolby Atmos. A failure means the app would not get a quick first model followed by a complete one, or the final model would miss data.
    def test_two_revisions_are_published_through_files_and_the_model_is_complete(self):
        # A check factory returning one check: its name, a function giving our own facts, and its time limit (5 s).
        checks = lambda movie, info: [('audio kind', lambda: {'streams': {'1': {'audio.spatial': ['Dolby Atmos']}}}, 5)]
        # Run the read with that check.
        built, revisions, said = self.run_read(self.plan(make_checks=checks))
        # Two revisions were published, numbered 1 and 2.
        self.assertEqual([r['revision'] for r in revisions], [1, 2])
        # In the first, our own checks are still running.
        self.assertEqual(revisions[0]['sources'][0]['state'], 'running')
        # In the final model they are done.
        self.assertEqual(built['sources'][0]['state'], 'done')
        # Final states of all four sources: the scan was not requested.
        self.assertEqual({s['id']: s['state'] for s in built['sources']},
                         # (Continuation: expected states.)
                         {'ours': 'done', 'mediainfo': 'done', 'ffprobe': 'done', 'scan': 'notRun'})
        # The Atmos result from our check appears as a badge.
        self.assertIn('Atmos', [b['text'] for s in built['sections'] for b in s['badges']])
        # The plain MediaInfo report is kept.
        self.assertEqual(built['raw']['mediainfoText'], 'text report')
        # And the full report.
        self.assertEqual(built['raw']['mediainfoFullText'], 'full text report')
        # A progress message said our checks 1 of 1 had finished.
        self.assertTrue(any('our checks 1 of 1' in line for line in said))
        # The model names the file.
        self.assertEqual(built['file']['name'], 'clip.mkv')

    # Scenario: one check sleeps 30 s with a 1 s limit, another is quick. A failure means one stuck check blocks the whole read or goes unnamed.
    def test_a_check_that_hangs_is_named_and_the_rest_still_arrives(self):
        # Start time.
        started = time.monotonic()
        # A check that never finishes in time.
        hang = lambda: time.sleep(30)
        # Two checks: HDR (hangs, 1 s limit) and audio kind (fast, 5 s limit).
        checks = lambda movie, info: [('HDR', hang, 1), ('audio kind', lambda: {'streams': {'1': {'audio.compression': 'Lossless'}}}, 5)]
        # Run.
        built, revisions, _ = self.run_read(self.plan(make_checks=checks))
        # Finished within 10 s.
        self.assertLess(time.monotonic() - started, 10)
        # The 'ours' source row.
        ours = built['sources'][0]
        # Marked timed out.
        self.assertEqual(ours['state'], 'timedOut')
        # The message names the check and its limit.
        self.assertIn('Our HDR check did not finish within 1 s', ours['message'])
        # A notice tells the user.
        self.assertTrue(any('Our checks did not finish' in n['text'] for n in built['notices']))
        # Both revisions were still published.
        self.assertEqual(len(revisions), 2)

    # Scenario: a check raises RuntimeError('mkvmerge said no'). A failure means one broken check stops the rest or hides its reason.
    def test_a_check_that_fails_is_named_and_nothing_else_stops(self):
        # The failing check.
        def broken():
            # Simulated tool failure.
            raise RuntimeError('mkvmerge said no')
        # Run with that check (5 s limit).
        built, _, _ = self.run_read(self.plan(make_checks=lambda m, i: [('Matroska details', broken, 5)]))
        # Our checks are marked failed.
        self.assertEqual(built['sources'][0]['state'], 'failed')
        # The reason is in the message.
        self.assertIn('mkvmerge said no', built['sources'][0]['message'])

    # Scenario: FFprobe sleeps 60 s with a 1 s tool limit while MediaInfo works. A failure means FFprobe's hang would block MediaInfo's answer.
    def test_ffprobe_hanging_gives_a_partial_model_from_mediainfo(self):
        # A fake FFprobe that sleeps for a minute.
        hang = self.script('hang.py', 'import time\ntime.sleep(60)\n')
        # Start time.
        started = time.monotonic()
        # Per-tool limit of 1 s.
        built, revisions, _ = self.run_read(self.plan(ffprobe=hang), limits={'tool': 1})
        # Prompt return.
        self.assertLess(time.monotonic() - started, 10)
        # Source states by id.
        states = {s['id']: s['state'] for s in built['sources']}
        # FFprobe timed out.
        self.assertEqual(states['ffprobe'], 'timedOut')
        # MediaInfo finished.
        self.assertEqual(states['mediainfo'], 'done')
        # A video section still exists, built from MediaInfo alone.
        self.assertTrue([s for s in built['sections'] if s['kind'] == 'video'])

    # Scenario: no MediaInfo command at all. A failure means a machine without MediaInfo gets an error instead of a model that says it is missing.
    def test_mediainfo_not_installed_is_said(self):
        # All three MediaInfo entries are None.
        built, _, _ = self.run_read(self.plan(mediainfo=None, mediainfo_text=None, mediainfo_full=None))
        # MediaInfo is reported as missing.
        self.assertEqual({s['id']: s['state'] for s in built['sources']}['mediainfo'], 'missing')

    # Scenario: both FFprobe and MediaInfo exit with status 1. A failure means the app would get no model, or a model that hides that nothing could be read.
    def test_both_tools_failing_still_publishes_one_revision_that_says_so(self):
        # A script that exits with status 1 straight away.
        bad = self.script('bad2.py', 'import sys\nsys.exit(1)\n')
        # Use it for both tools.
        built, revisions, _ = self.run_read(self.plan(ffprobe=bad, mediainfo=bad))
        # Only one revision is published (there is nothing more to wait for).
        self.assertEqual(len(revisions), 1)
        # A notice says the file could not be read.
        self.assertTrue(any('could not read' in n['text'] for n in built['notices']))

    # Scenario: a folder, a relative name, a name starting with '-', and /dev/null. A failure means a path that is not a real file could be passed to the tools (a leading '-' could even be taken as a tool option).
    def test_a_folder_or_a_relative_path_is_refused_in_plain_words(self):
        # A folder is refused.
        with self.assertRaises(ValueError):
            # The scratch folder itself.
            read.read_properties(str(self.root), self.plan(), print)
        # A relative path is refused.
        with self.assertRaises(ValueError):
            # Not absolute.
            read.read_properties('clip.mkv', self.plan(), print)
        # A leading dash is refused.
        with self.assertRaises(ValueError):
            # Looks like command options.
            read.read_properties('-rf', self.plan(), print)
        # A device file is refused.
        with self.assertRaises(ValueError):
            # Exists but is not a regular file.
            read.read_properties('/dev/null', self.plan(), print)


# Protects the result cache: complete results are reused, changed files or upgraded tools miss, incomplete results are never stored, the folder is bounded, and damaged entries are ignored.
class Cache(Base):
    # Returns the sorted names of result files in the cache folder, ignoring the 'run-' working files.
    def cache_files(self):
        # Generator expression over *.json files not starting with 'run-'.
        return sorted(p.name for p in (self.root / 'cache').glob('*.json') if not p.name.startswith('run-'))

    # Scenario: read once, then read again with an FFprobe that would fail if run. A failure means a finished result is not stored or re-reading runs the tools again.
    def test_a_complete_result_is_cached_and_used_again(self):
        # First read, with one quick check.
        built, _, _ = self.run_read(self.plan(make_checks=lambda m, i: [('audio kind', lambda: {}, 5)]))
        # One cache file now exists.
        self.assertEqual(len(self.cache_files()), 1)
        # NOTE: unused variable; nothing reads it.
        calls = []
        # Second read: FFprobe now exits with status 9, so success proves the cache was used.
        again, revisions, _ = self.run_read(self.plan(ffprobe=self.script('count.py', 'import sys\nsys.exit(9)\n')))
        # From the cache only the final revision (number 2) is published.
        self.assertEqual([r['revision'] for r in revisions], [2])
        # The model says it came from the cache.
        self.assertTrue(again['cached'])
        # The summary is identical to the first read's.
        self.assertEqual(again['summary'], built['summary'])

    # Scenario: change the file, then upgrade a tool version. A failure means stale results could be shown for a changed file or after a tool upgrade.
    def test_the_cache_misses_after_the_file_changes_or_a_tool_is_upgraded(self):
        # First read; creates cache entry 1.
        self.run_read(self.plan(make_checks=lambda m, i: [('a', lambda: {}, 5)]))
        # Change the file's content and size.
        self.media.write_bytes(b'changed contents')
        # Set its access and change times to 1 second after 1970, so its identity differs.
        os.utime(self.media, (1, 1))
        # Read again: a miss, so entry 2.
        self.run_read(self.plan(make_checks=lambda m, i: [('a', lambda: {}, 5)]))
        # Two entries now.
        self.assertEqual(len(self.cache_files()), 2)
        # A plan identical except for a newer MediaInfo.
        newer = self.plan(make_checks=lambda m, i: [('a', lambda: {}, 5)])
        # MediaInfo 27.0 replaces 26.10.
        newer['versions'] = {**newer['versions'], 'mediainfo': '27.0'}
        # Read again: another miss.
        self.run_read(newer)
        # Three entries now.
        self.assertEqual(len(self.cache_files()), 3)

    # Scenario: a failing FFprobe, then a hanging check. A failure means an incomplete result is cached and shown as if it were complete next time.
    def test_failed_or_timed_out_sources_are_never_cached(self):
        # FFprobe exits with status 1.
        self.run_read(self.plan(ffprobe=self.script('bad3.py', 'import sys\nsys.exit(1)\n')))
        # Nothing was cached.
        self.assertEqual(self.cache_files(), [])
        # A check that times out.
        hang = lambda: time.sleep(30)
        # Read with the hanging check (1 s limit).
        self.run_read(self.plan(make_checks=lambda m, i: [('HDR', hang, 1)]))
        # Still nothing cached.
        self.assertEqual(self.cache_files(), [])

    # Scenario: eight old entries plus a notes file, pruned to 5 entries; then pruned by size. A failure means the cache could grow without limit or delete files that are not its own.
    def test_the_cache_is_bounded_and_removes_the_least_recently_used(self):
        # A separate cache folder.
        folder = self.root / 'bounded'
        # Create it.
        folder.mkdir()
        # Eight fake entries.
        for number in range(8):
            # Names are 64 hexadecimal digits plus .json, like real cache keys.
            path = folder / (f'{number:064x}.json')
            # About 113 bytes each.
            path.write_text('{"schema": 1}' + ' ' * 100, encoding='utf-8')
            # Set increasing times so entry 0 is the least recently used.
            os.utime(path, (1000 + number, 1000 + number))
        # A file whose name is not a cache key; it must be left alone.
        (folder / 'notes.json').write_text('keep me', encoding='utf-8')
        # Keep at most 5 entries, with a huge size allowance.
        removed = read.prune(folder, entries=5, size=10 ** 9)
        # Three removed (8 minus 5).
        self.assertEqual(removed, 3)
        # Names left.
        left = sorted(p.name for p in folder.iterdir())
        # The foreign file survives.
        self.assertIn('notes.json', left)
        # Five entries plus the notes file.
        self.assertEqual(len(left), 6)
        # The oldest entry was removed.
        self.assertNotIn(f'{0:064x}.json', left)
        # The newest entry was kept.
        self.assertIn(f'{7:064x}.json', left)
        # Now limit by size: 250 bytes allows only two of the 113-byte entries.
        read.prune(folder, entries=100, size=250)
        # Fewer than three cache-key files (69 characters long) remain.
        self.assertLess(len([p for p in folder.iterdir() if len(p.name) == 69]), 3)

    # Scenario: a cache file holding invalid JSON under the right key. A failure means a corrupt cache file could break reading instead of being ignored.
    def test_a_damaged_or_foreign_cache_entry_is_ignored(self):
        # The plan's cache folder.
        folder = self.root / 'cache'
        # Create it.
        folder.mkdir()
        # The file's size and times, which are part of its identity.
        status = os.stat(self.media)
        # The cache key this file and plan would use.
        key = read.identity(str(self.media), status, self.plan()['versions'], '71')
        # Plant a damaged entry under that key.
        (folder / f'{key}.json').write_text('{ not json', encoding='utf-8')
        # Read with the plan.
        built, revisions, _ = self.run_read(self.plan())
        # The first revision is 1: the reader ran normally instead of using the damaged entry.
        self.assertEqual(revisions[0]['revision'], 1)


# Class-level skip: needs the real tools.
@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe') and shutil.which('mediainfo'),
                     'FFmpeg, FFprobe and MediaInfo are needed')
# Protects the real command line (remux_helper.py --properties) on generated media: published files, line length, locale and name handling, and refusal of folders. Skipped without FFmpeg, FFprobe and MediaInfo.
class EndToEnd(unittest.TestCase):
    # Scenario: run the real worker on a 2 s MKV, then again. A failure means the real command does not publish two revisions, prints over-long lines, or the second run is not served from the cache.
    def test_the_command_on_generated_media(self):
        # Scratch folder.
        with tempfile.TemporaryDirectory() as holder:
            # Resolved path.
            root = Path(holder).resolve()
            # The clip to make.
            clip = root / 'clip.mkv'
            # Make a 2-second 320x180 test picture with a 440 Hz tone, MPEG-4 video and AAC sound.
            subprocess.run([shutil.which('ffmpeg'), '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=24:d=2', '-f', 'lavfi',
                            # (Continuation: sound input, codecs and output path.)
                            '-i', 'sine=frequency=440:d=2', '-c:v', 'mpeg4', '-c:a', 'aac', str(clip)], check=True, timeout=120)
            # A private home folder and temporary folder for the worker.
            home, scratch = root / 'home', root / 'tmp'
            # Create home.
            home.mkdir()
            # Create the temporary folder.
            scratch.mkdir()
            # A minimal environment: PATH to find the tools, scratch HOME and TMPDIR, src/ for imports, a private cache folder and a test build id.
            env = {'PATH': os.environ.get('PATH', ''), 'HOME': str(home), 'TMPDIR': str(scratch), 'PYTHONPATH': str(ROOT / 'src' / 'engine'),
                   # (Continuation: cache folder and build id.)
                   'MEEDYA_PROPERTIES_CACHE': str(root / 'cache'), 'MEEDYA_APP_BUILD': 'test'}
            # Run the real worker with --properties on the clip; -B stops Python writing .pyc files into the source folder.
            done = subprocess.run([PYTHON, '-B', str(ROOT / 'src' / 'engine' / 'remux_helper.py'), '--properties', str(clip)],
                                  # (Continuation: capture text output, 3-minute limit, the minimal environment.)
                                  capture_output=True, text=True, timeout=180, env=env)
            # Exit status 0.
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr[-2000:])
            # The file paths printed on MEEDYA_PROPERTIES_FILE= lines.
            names = [line.split('=', 1)[1] for line in done.stdout.splitlines() if line.startswith('MEEDYA_PROPERTIES_FILE=')]
            # Two revision files were announced.
            self.assertEqual(len(names), 2, done.stdout)
            # Every output line...
            for line in done.stdout.splitlines():
                # ...is short, because the app reads output line by line; the data itself goes in files.
                self.assertLess(len(line), 2000)
            # The last revision file, as the final model.
            final = json.loads(Path(names[-1]).read_text(encoding='utf-8'))
            # It carries the current schema number.
            self.assertEqual(final['schema'], model.SCHEMA)
            # FFprobe finished.
            self.assertEqual({s['id']: s['state'] for s in final['sources']}['ffprobe'], 'done')
            # MediaInfo finished.
            self.assertEqual({s['id']: s['state'] for s in final['sources']}['mediainfo'], 'done')
            # A video section exists.
            self.assertTrue([s for s in final['sections'] if s['kind'] == 'video'])
            # The raw MediaInfo text is not empty.
            self.assertTrue(final['raw']['mediainfoText'])
            # Run the same command a second time.
            again = subprocess.run([PYTHON, '-B', str(ROOT / 'src' / 'engine' / 'remux_helper.py'), '--properties', str(clip)],
                                   # (Continuation: same options.)
                                   capture_output=True, text=True, timeout=180, env=env)
            # From the cache only one revision file is announced.
            self.assertEqual(len([l for l in again.stdout.splitlines() if l.startswith('MEEDYA_PROPERTIES_FILE=')]), 1)

    # Scenario: C locale (plain ASCII) and a file name with an accent, an en dash and Japanese letters. A failure means such names or a poor locale garble text, so users with non-English names would see broken results.
    def test_a_non_utf8_locale_and_a_non_ascii_name_still_work(self):
        # Scratch folder.
        with tempfile.TemporaryDirectory() as holder:
            # Resolved path.
            root = Path(holder).resolve()
            # A non-ASCII file name.
            clip = root / 'Café – 日本語.mkv'
            # Make a 1-second test clip.
            subprocess.run([shutil.which('ffmpeg'), '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=24:d=1', '-c:v', 'mpeg4',
                            # (Continuation: output path; fail the test if FFmpeg fails.)
                            str(clip)], check=True, timeout=120)
            # A hostile environment: the C locale, and Python's UTF-8 helpers switched off, to prove the worker states its own locale.
            env = {'PATH': os.environ.get('PATH', ''), 'HOME': str(root), 'TMPDIR': str(root), 'PYTHONPATH': str(ROOT / 'src' / 'engine'),
                   # (Continuation: locale and cache settings.)
                   'LC_ALL': 'C', 'LANG': 'C', 'PYTHONUTF8': '0', 'PYTHONCOERCECLOCALE': '0',
                   # (Continuation: private cache folder.)
                   'MEEDYA_PROPERTIES_CACHE': str(root / 'cache')}
            # Run the worker; output is captured as bytes (no text=True) so decoding is under the test's control.
            done = subprocess.run([PYTHON, '-B', str(ROOT / 'src' / 'engine' / 'remux_helper.py'), '--properties', str(clip)],
                                  # (Continuation: options.)
                                  capture_output=True, timeout=180, env=env)
            # Exit status 0.
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr[-2000:])
            # Announced file paths, decoded from UTF-8 bytes.
            names = [l.split(b'=', 1)[1].decode('utf-8') for l in done.stdout.splitlines() if l.startswith(b'MEEDYA_PROPERTIES_FILE=')]
            # Two revision files.
            self.assertEqual(len(names), 2)
            # The final model.
            final = json.loads(Path(names[-1]).read_text(encoding='utf-8'))
            # The file name survived intact.
            self.assertEqual(final['file']['name'], 'Café – 日本語.mkv')
            # The raw text has several real lines.
            self.assertGreater(len(final['raw']['mediainfoText'].splitlines()), 3)   # real lines, not one escaped line
            # FFprobe's text is JSON (starts with a brace).
            self.assertTrue(final['raw']['ffprobeText'].lstrip().startswith('{'))

    # Scenario: --properties given a folder. A failure means the command crashes or prints something the app cannot read.
    def test_a_folder_is_refused_with_one_plain_line(self):
        # Scratch folder used as the (wrong) input.
        with tempfile.TemporaryDirectory() as holder:
            # Run the worker on the folder.
            done = subprocess.run([PYTHON, '-B', str(ROOT / 'src' / 'engine' / 'remux_helper.py'), '--properties', holder],
                                  # (Continuation: options.)
                                  capture_output=True, text=True, timeout=60,
                                  # (Continuation: scratch HOME and TMPDIR.)
                                  env={'PATH': os.environ.get('PATH', ''), 'HOME': holder, 'TMPDIR': holder})
            # Exit status 2 means a refused request.
            self.assertEqual(done.returncode, 2)
            # One plain error line for the app.
            self.assertTrue(done.stdout.startswith('MEEDYA_PROPERTIES_ERROR='))


# json again under another name, used by the fake tool results below. NOTE: import statements in the middle of the file.
import json as _json
# threading makes a thread that holds a lock, for the lock test.
import threading
# properties_ours holds our own checks (audio, HDR and Matroska details).
import properties_ours as ours
# chapter_files holds the chapter reader whose time limits are tested.
import chapter_files
# remux_helper is the worker module that provides the real tool functions.
import remux_helper as worker


# Protects the fixes made after the Opus review of commit 854a8d5 (S3, S4 and the locale): spatial-audio proof, missing light levels, Matroska track matching, child-program control and the stated locale.
class ReviewFixes(Base):
    """What the Opus review of 854a8d5 found (S3, S4 and the locale)."""

    # Helper: runs our audio checks on one made-up stream (stereo by default) with extra FFprobe fields, and returns that stream's facts dictionary.
    def audio(self, **stream):
        # A one-stream FFprobe-style description; the keyword arguments add or replace fields.
        movie = {'streams': [{'index': 0, 'codec_type': 'audio', 'channels': 2, **stream}]}
        # Run our audio checks and return the facts for stream '0' (empty if none).
        return ours.audio_facts(worker, movie)['streams'].get('0', {})

    # Scenario: a track title or handler name that says Atmos or DTS:X on a stereo AAC track. A failure means a name alone can claim spatial audio the stream cannot have.
    def test_a_title_naming_atmos_on_stereo_aac_is_only_a_hint(self):
        # Title says Dolby Atmos.
        found = self.audio(codec_name='aac', tags={'title': 'English - Dolby Atmos'})
        # Not accepted as spatial audio.
        self.assertNotIn('audio.spatial', found)
        # But kept as a hint.
        self.assertIn('Dolby Atmos', found['audio.title_hint'])
        # Handler name says DTS:X.
        found = self.audio(codec_name='aac', tags={'handler_name': 'DTS:X mix'})
        # Also not accepted.
        self.assertNotIn('audio.spatial', found)

    # Scenario: streams whose profile, codec or channel layout proves spatial audio. A failure means real Atmos, IAMF or Ambisonics is missed.
    def test_a_profile_or_codec_still_proves_spatial_audio(self):
        # E-AC-3 with a profile naming Dolby Atmos.
        self.assertEqual(self.audio(codec_name='eac3', profile='Dolby Digital Plus + Dolby Atmos')['audio.spatial'], ['Dolby Atmos'])
        # The IAMF codec (Immersive Audio Model and Formats).
        self.assertEqual(self.audio(codec_name='iamf')['audio.spatial'], ['IAMF'])
        # An ambisonic channel layout.
        self.assertEqual(self.audio(codec_name='pcm_s16le', channel_layout='ambisonic 1')['audio.spatial'], ['Ambisonics'])

    # Scenario: HDR analysis that found MaxCLL but no MaxFALL. A failure means a missing light level would be shown as 0 (a false statement) instead of 'not stated'.
    def test_missing_light_levels_are_not_stated_and_not_zero(self):
        # A stand-in for the worker module offering only the HDR analysis function.
        class Fake:
            # A plain function in the class, no self.
            @staticmethod
            # Returns stream 0 with no HDR formats and a maximum content light level of 1000 only.
            def analyze_movie_hdr(path, movie):
                # The stand-in result.
                return {0: {'formats': [], 'content_light': {'max_cll': 1000}}}
        # Run our HDR facts on it.
        found = ours.hdr_facts(Fake, '/x', {})['streams']['0']
        # MaxCLL is shown in candelas per square metre.
        self.assertEqual(found['video.maxcll'], '1000 cd/m2')
        # MaxFALL is honestly 'not stated'.
        self.assertEqual(found['video.maxfall'], 'not stated')

    # Scenario: FFprobe lists audio then video, mkvmerge lists video then audio. A failure means languages and flags go to the wrong stream when track order differs.
    def test_matroska_tracks_are_matched_by_kind_and_place_not_by_position(self):
        # FFprobe order: audio (index 0), video (index 1).
        movie = {'streams': [{'index': 0, 'codec_type': 'audio'}, {'index': 1, 'codec_type': 'video'}]}
        # mkvmerge order: video first, then audio with a Canadian-French tag and the default flag.
        listing = {'tracks': [{'type': 'video', 'properties': {'language': 'und'}},
                              # (Continuation: the audio track.)
                              {'type': 'audio', 'properties': {'language_ietf': 'fr-CA', 'default_track': True}}]}

        # A stand-in tool runner that returns the listing as JSON bytes.
        def fake(argv, limit, cap, env, name):
            # A successful result carrying the JSON.
            return read.ToolResult('done', out=_json.dumps(listing).encode())
        # Match by kind and place, then collect the facts per stream.
        found = ours.matroska_facts(fake, 'mkvmerge', '/x.mkv', movie)['streams']
        # The audio stream (index 0) got the French tag and the default flag.
        self.assertEqual(found['0'], {'audio.language': 'fr-CA', 'audio.flags': ['default']})
        # The video stream got its language 'und' (undetermined).
        self.assertEqual(found['1'], {'video.language': 'und'})

    # Scenario: FFprobe shows one audio stream, mkvmerge two. A failure means facts would be assigned to a guessed track when the lists do not agree.
    def test_a_kind_with_a_different_count_in_the_two_programs_is_skipped(self):
        # One audio stream.
        movie = {'streams': [{'index': 0, 'codec_type': 'audio'}]}
        # Two audio tracks.
        listing = {'tracks': [{'type': 'audio', 'properties': {'language': 'eng'}}, {'type': 'audio', 'properties': {'language': 'fra'}}]}
        # Run with a runner that always returns that listing.
        found = ours.matroska_facts(lambda *a: read.ToolResult('done', out=_json.dumps(listing).encode()), 'm', '/x', movie)
        # Nothing is assigned.
        self.assertEqual(found['streams'], {})

    # Helper: a check that runs its own program (as the HDR, caption and chapter checks do), which records its process id and then sleeps. Returns the check function.
    def slow_check(self, pidfile, seconds=47):
        """A check that starts its own program the way the HDR, caption and chapter checks do (subprocess.run)."""
        # The program the check starts.
        script = self.root / 'slow.py'
        # It writes its own process id to the pid file, then sleeps.
        script.write_text(f"import os, time\nopen({str(pidfile)!r}, 'w').write(str(os.getpid()))\ntime.sleep({seconds})\n")

        # The check function itself.
        def check():
            # Start the program and wait for it (the timeout is a little longer than its sleep).
            subprocess.run([PYTHON, str(script)], timeout=seconds + 5)
            # No facts.
            return {}
        # Hand the check to the caller.
        return check

    # Helper: a plan whose FFprobe prints a minimal valid answer, has no MediaInfo, and runs one check with the given time limit.
    def plan_with(self, check, limit):
        # A fake FFprobe printing an empty stream list.
        probe = self.script('probe.py', 'import json; print(json.dumps({"streams": [], "format": {}}))')
        # The plan; no cache and no versions.
        return {'ffprobe': probe, 'mediainfo': None, 'make_checks': lambda movie, info: [('slow', check, limit)],
                # (Continuation: caching switched off.)
                'cache': None, 'versions': {}}

    # Scenario: a check starts a 47-second program with a 1 s check limit and a 2 s overall limit. A failure means a program started by a check keeps running after the read has ended.
    def test_a_program_a_check_started_itself_is_stopped_with_the_read(self):
        # Where the program records its id.
        pidfile = self.root / 'pid.txt'
        # Start time.
        started = time.monotonic()
        # Run the read with that check and an overall limit of 2 s.
        read.read_properties(str(self.media), self.plan_with(self.slow_check(pidfile), 1), lambda name: None,
                             # (Continuation: the overall limit.)
                             limits={'overall': 2})
        # The read returned promptly.
        self.assertLess(time.monotonic() - started, 10)
        # The program's process id.
        pid = int(pidfile.read_text())
        # Wait up to four seconds for it to disappear.
        for _ in range(40):
            # It is gone.
            if not pids_alive(pid):
                # Stop waiting.
                break
            # Check again in a tenth of a second.
            time.sleep(0.1)
        # It must be gone.
        self.assertFalse(pids_alive(pid), 'the check\'s own program was left running')

    # Scenario: chapter_files._run called inside and outside bounded(). A failure means listing the packet times of a very large file could be cut short in normal use, or the Properties read could run without a limit.
    def test_the_chapter_reader_has_no_limit_outside_a_properties_read(self):
        """Listing the packet times of a very large file (frame_times and the chapter picture jobs) may take as long as it takes."""
        # By default the reader has no time limit and no output cap.
        self.assertEqual(chapter_files._run.__defaults__, (None, None))
        # A program that waits 2 s then prints 'late'.
        slow = self.root / 'slow2.py'
        # Write it.
        slow.write_text('import time\ntime.sleep(2)\nprint("late")\n')
        # Inside this block a 1 s limit applies.
        with chapter_files.bounded(limit=1, cap=1024):
            # The 2-second program must be stopped with ValueError.
            with self.assertRaises(ValueError):
                # Run it under the limit.
                chapter_files._run([PYTHON, str(slow)])
        # Outside the block the same program completes normally (not bounded again afterwards).
        self.assertEqual(chapter_files._run([PYTHON, str(slow)]).strip(), b'late')   # not bounded again afterwards
        # Will record the bounds in force when the document is read.
        seen = []
        # Keep the real function.
        saved = chapter_files.read_document
        # Replace it with a recorder that notes the active bounds and returns an empty result.
        chapter_files.read_document = lambda path, tools: seen.append(getattr(chapter_files._bounds, 'values', None)) or ({}, {})
        # Restore the real function even if the call fails.
        try:
            # The worker's wrapper must set the Properties bounds around the read.
            worker.read_chapter_document('/x')
        # Always restore.
        finally:
            # Put the real function back.
            chapter_files.read_document = saved
        # The recorded bounds are the module's own limit and cap.
        self.assertEqual(seen, [(chapter_files.RUN_LIMIT, chapter_files.RUN_CAP)])   # the Properties read is bounded

    # Scenario: a check whose first program is stopped when the read ends, and which then wakes up and tries to start a second. A failure means a late check could start new programs after the read was abandoned.
    def test_no_program_is_started_after_the_read_has_stopped(self):
        # Where the second program would record its id.
        pidfile = self.root / 'second.txt'
        # The second program.
        second = self.root / 'second.py'
        # Writes its id then sleeps 47 s.
        second.write_text(f"import os, time\nopen({str(pidfile)!r}, 'w').write(str(os.getpid()))\ntime.sleep(47)\n")
        # The first program.
        first = self.root / 'first.py'
        # Just sleeps 47 s.
        first.write_text('import time\ntime.sleep(47)\n')

        # The check function.
        def check():
            # Start the first program; it is stopped when the read ends.
            subprocess.run([PYTHON, str(first)])          # stopped by the read's end
            # A check that wakes up late...
            time.sleep(0.5)                                # a check that wakes up late...
            # ...and tries to start another program, which must be refused.
            subprocess.run([PYTHON, str(second)])          # ...and tries to start another program
            # No facts.
            return {}
        # After the test, reset the tracking state and restore the real subprocess.Popen, which worker_mode replaces.
        self.addCleanup(lambda: (read._tracking.update(worker=False, stopping=False, count=0), setattr(subprocess, 'Popen', read._real_popen)))
        # Switch on the mode the real worker uses, which tracks every program started.
        read.worker_mode()
        # Run with an overall limit of 2 s.
        read.read_properties(str(self.media), self.plan_with(check, 1), lambda name: None, limits={'overall': 2})
        # Allow time for the late check to try.
        time.sleep(2)
        # The second program never ran.
        self.assertFalse(pidfile.exists(), 'a program was started after the read stopped')

    # Scenario: one program prints without end, one sleeps 30 s. A failure means the chapter reader can hang or use unlimited memory on a runaway tool.
    def test_the_chapter_reader_stops_a_program_that_runs_on_or_prints_too_much(self):
        # A program that prints 64 kB chunks for ever.
        script = self.root / 'loud.py'
        # Write it.
        script.write_text("import sys\nwhile True:\n    sys.stdout.write('x' * 65536)\n    sys.stdout.flush()\n")
        # It must be stopped with ValueError.
        with self.assertRaises(ValueError) as caught:
            # Limit 20 s, cap 1 MiB.
            chapter_files._run([PYTHON, str(script)], limit=20, cap=1024 * 1024)
        # The error says it printed more than the cap.
        self.assertIn('printed more than', str(caught.exception))
        # A program that sleeps 30 s.
        sleeper = self.root / 'sleeper.py'
        # Write it.
        sleeper.write_text('import time\ntime.sleep(30)\n')
        # Start time.
        started = time.monotonic()
        # A 1 s limit must stop it.
        with self.assertRaises(ValueError):
            # Run it with a 1 s limit.
            chapter_files._run([PYTHON, str(sleeper)], limit=1)
        # It was stopped promptly.
        self.assertLess(time.monotonic() - started, 6)
        # A well-behaved program still works and returns its output.
        self.assertEqual(chapter_files._run([PYTHON, '-c', 'print("ok")']).strip(), b'ok')

    # Scenario: another thread holds the lock that guards the list of running programs for 4 s. A failure means stop_all() could wait for ever and the app could not cancel.
    def test_stopping_never_waits_for_ever_on_the_list_of_programs(self):
        # A flag the helper thread sets once it holds the lock.
        holding = threading.Event()

        # Thread body: take the lock, announce it, keep it for 4 s.
        def hold():
            # Take the lock that stop_all() also needs.
            with read.children_lock:
                # Tell the test the lock is held.
                holding.set()
                # Keep it for 4 seconds.
                time.sleep(4)
        # A daemon thread, so it cannot keep the test process alive.
        thread = threading.Thread(target=hold, daemon=True)
        # Start it.
        thread.start()
        # Wait up to 2 s for it to hold the lock.
        holding.wait(2)
        # Start time.
        started = time.monotonic()
        # Must give up waiting for the lock rather than block for the full 4 s.
        read.stop_all()
        # It returned within 2.5 s.
        self.assertLess(time.monotonic() - started, 2.5)
        # Wait for the helper thread to finish and release the lock.
        thread.join()

    # Scenario: the parent has LC_ALL and LANG set to C. A failure means tools could print in the user's locale and break parsing.
    def test_the_locale_is_stated_for_every_program_whatever_the_parent_has(self):
        # A fake tool that prints the two locale variables it sees.
        script = self.script('env.py', 'import os; print(os.environ.get("LC_ALL"), os.environ.get("LANG"))')
        # Remember the real values.
        saved = {k: os.environ.get(k) for k in ('LC_ALL', 'LANG')}
        # Set both to the C locale for this test.
        os.environ['LC_ALL'] = os.environ['LANG'] = 'C'
        # Restore the variables afterwards.
        try:
            # Run through run_tool.
            result = read.run_tool(script)
            # The tool saw en_US.UTF-8 for both.
            self.assertEqual(result.out.decode().split(), ['en_US.UTF-8', 'en_US.UTF-8'])
            # Switch on program tracking, as the worker does.
            read.track_programs(True)
            # Switch tracking off again afterwards.
            try:
                # Run the script through plain subprocess.run, which tracking intercepts.
                out = subprocess.run(script, capture_output=True, text=True).stdout
            # Always switch it off.
            finally:
                # Switch off.
                read.track_programs(False)
            # A plain subprocess.run also saw the stated locale.
            self.assertEqual(out.split(), ['en_US.UTF-8', 'en_US.UTF-8'])
        # Put the environment back.
        finally:
            # Each saved variable.
            for key, value in saved.items():
                # It was not set before.
                if value is None:
                    # Remove it again.
                    os.environ.pop(key, None)
                # It had a value.
                else:
                    # Restore it.
                    os.environ[key] = value


# Run the tests when this file is executed directly.
if __name__ == '__main__':
    unittest.main()
