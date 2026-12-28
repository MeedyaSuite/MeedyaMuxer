# The chapter editor's app side against the worker's real output (package C6, C7).
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html
"""The app is Swift and is not launched here, so nothing in the window was clicked. What is checked is the part that
can be: every Swift file of the app type-checks as BuildApp.command lists them, and the editor's data model
(src/apple/ChapterModel.swift, built with tests/chapter_editor_check.swift and no window) reads what `--read-chapters`,
`--check-chapters` and `--save-chapters` really produce, writes it back without losing a field, and sends a job the
worker accepts. Generated files only; the Trash is a folder.

HOME and TMPDIR must be scratch folders when this runs. Skipped without swiftc, FFmpeg and MKVToolNix."""
# json reads and writes the replies the worker prints and the files the Swift check program reads.
import json
from srclayout import src_folder  # which src/ folder holds a file name (D-440)
# Path builds file paths.
from pathlib import Path
# re pulls the Swift file names out of the build script text.
import re
# shutil.which finds swiftc on PATH.
import shutil
# subprocess runs swiftc, the Swift check program and the worker.
import subprocess
# sys gives the Python interpreter path and the import path.
import sys
# tempfile makes scratch folders.
import tempfile
# unittest is the test framework.
import unittest
# patch replaces the worker's Trash step with a fake that moves a file into a scratch folder.
from unittest.mock import patch

# The repository root (this file is in tests/).
ROOT = Path(__file__).resolve().parents[1]
# The worker's source folder is not a package, so add it to the import path.
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
# The tests folder holds the shared fixture modules and test_edition_filter.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# The worker's chapter command functions (read, check, generate jobs).
import chapter_files
# Builds small generated media and chapter files for tests.
import chapter_fixtures as fx
# A helper that saves chapters into a scratch Trash and reads the result back.
import chapter_saving as saving
# The chapter document model: conversion, counting, validation.
import chapters
# The edition-generation rules that the Swift sheet mirrors.
import edition_filter as ef
# Shared media fixtures (FFMPEG path and clip makers).
import media_fixtures as media
# test_edition_filter supplies the sample "concert" document.
import test_edition_filter as tef
# The worker itself, for save_chapters and trash_original.
import remux_helper as worker

# The Swift compiler, or None when Xcode tools are missing (then the Swift tests are skipped).
SWIFTC = shutil.which('swiftc')
# The build script as text: it lists every Swift file and every worker file copied into the app.
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
# Swift files added for the chapter editor; each must appear in the build list.
NEW_FILES = ('ChapterModel.swift', 'ChapterPlayer.swift', 'ChapterEditor.swift', 'EditionFilterSheet.swift', 'SuggestChaptersSheet.swift', 'LanguageSuggestionField.swift', 'ChapterPictures.swift', 'ChapterWorkerStream.swift', 'ProgressEstimate.swift')
# The Swift files compiled with the check program (no window code), enough to test the data model.
MODEL_FILES = ('ChapterModel.swift', 'LossNotice.swift', 'SettingsStore.swift')
# The CPU type (arm64 or x86_64), used to pick the swiftc target triple.
ARCH = subprocess.run(['/usr/bin/uname', '-m'], capture_output=True, text=True).stdout.strip()


# Reads BuildApp.command and returns the Swift file names on the app's compile line, in order.
# Input: none (uses BUILD). Output: a list of file names. Raises StopIteration if the compile line is not found.
def app_sources():
    # The compile line is the one that names MacRemuxHelperApp.swift and has an -o (output) flag.
    line = next(line for line in BUILD.splitlines() if 'MacRemuxHelperApp.swift' in line and '-o' in line)
    # Each source appears as "$apple_src/Name.swift"; the regex captures only the file name.
    return re.findall(r'"\$apple_src/([A-Za-z]+\.swift)"', line)


# Protects the app build: the chapter editor's files must be on the build list and the whole app must type-check.
# Without this a new Swift file could be forgotten by the build script, or break the build unseen.
@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class AppBuild(unittest.TestCase):
    # Scenario: type-check (no linking, no window) every Swift file the build script lists.
    # A failure means a chapter file is missing from BuildApp.command or the app no longer compiles.
    def test_the_chapter_files_are_in_the_build_list_and_every_app_file_type_checks(self):
        # The file names in build order.
        listed = app_sources()
        # Each new chapter file must be named in the list.
        for name in NEW_FILES:
            # The message names the missing file so the fix (add it to the list) is obvious.
            self.assertIn(name, listed, f'{name} is not in the BuildApp.command source list')
        # A scratch folder holds the compiler's module cache so nothing is written to the real home folder.
        with tempfile.TemporaryDirectory() as folder:
            # -typecheck stops after type checking; -parse-as-library because there is no main.swift; the target is macOS 13.
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-typecheck', '-parse-as-library', '-swift-version', '5',
                 '-target', f'{ARCH}-apple-macos13.0', '-module-cache-path', str(Path(folder, 'cache')),
                 *[str(ROOT / 'src' / src_folder(name) / name) for name in listed]], capture_output=True, text=True, timeout=900)
        # Exit code 0 means every file type-checks; the last 3000 characters of the error text show why not.
        self.assertEqual(built.returncode, 0, built.stderr[-3000:])

    # Scenario: look for each worker file the chapter commands need in the build script text.
    # A failure means the built app would lack a Python module or data file and the chapter commands would crash.
    def test_the_worker_files_the_chapter_commands_need_are_copied_into_the_app(self):
        # Python modules and language data files the chapter commands load at run time.
        for name in ('chapters.py', 'chapter_files.py', 'chapter_signals.py', 'chapter_suggest.py', 'chapter_save.py', 'chapter_sound.py', 'chapter_mp4.py',
                     'language-names.txt', 'language_tags.py', 'language-subtag-registry.txt', 'iso-639-2.txt'):
            # The name must appear somewhere in the build script.
            self.assertIn(name, BUILD)


# Protects the worker's language commands, which are the single source of language rules for the app
# (the app has none of its own). A failure in this class means the picker or the tag check shows wrong data.
class LanguageCommands(unittest.TestCase):
    """`--language-tags` and `--check-language` (D-123): the app holds no language rules of its own."""

    # Runs the worker script as a separate program with the given arguments and returns the JSON it prints.
    # Output: a dict. Raises StopIteration if the program printed no MEEDYA_CHAPTERS= line; times out after 120 seconds.
    def run_worker(self, *arguments):
        # -B stops Python writing .pyc cache files; the interpreter is the one running the tests.
        done = subprocess.run([sys.executable, '-B', str(ROOT / 'src' / 'engine' / 'remux_helper.py'), *arguments],
                              capture_output=True, text=True, timeout=120)
        # The worker prints its JSON reply on one line that starts with the marker MEEDYA_CHAPTERS=.
        line = next(line for line in done.stdout.splitlines() if line.startswith('MEEDYA_CHAPTERS='))
        # Strip the marker (str.removeprefix, Python 3.9) and parse the rest as JSON.
        return json.loads(line.removeprefix('MEEDYA_CHAPTERS='))

    # Scenario: ask for the language lists the app's picker shows.
    # A failure means the picker would lack languages, scripts, regions or variants, or the data date is malformed.
    def test_the_lists_for_the_picker(self):
        # The '-' argument means "no extra options".
        reply = self.run_worker('--language-tags', '-')
        # The registry file date is an ISO date (year-month-day).
        self.assertRegex(reply['fileDate'], r'^\d{4}-\d{2}-\d{2}$')
        # All four lists must be present and non-empty.
        for key in ('languages', 'scripts', 'regions', 'variants'):
            # An empty list would fail here; the key name is the failure message.
            self.assertTrue(reply[key], key)
        # Find the English entry (subtag "en").
        english = next(item for item in reply['languages'] if item['subtag'] == 'en')
        # Its display name is the plain word.
        self.assertEqual(english['name'], 'English')
        # South Africa is a known English region, so the region list is attached to the language.
        self.assertIn('ZA', english['regions'])
        # A script entry carries exactly a subtag and a name.
        self.assertEqual(set(reply['scripts'][0]), {'subtag', 'name'})
        # A variant entry also carries the language prefixes it may follow.
        self.assertEqual(set(reply['variants'][0]), {'subtag', 'name', 'prefixes'})

    # Scenario: check one valid tag (Traditional Chinese, Taiwan, in lower case), one bad region and an empty tag.
    # A failure means tags are no longer normalised, the legacy codes are wrong, or bad tags are accepted.
    def test_one_tag_checked(self):
        # The input is lower case on purpose; the worker must fix the capitals.
        good = self.run_worker('--check-language', 'zh-hant-tw')
        # The full reply: normalised tag, the legacy 3-letter code (chi), the MP4 code (zho), script, region, no variants.
        self.assertEqual(good, {'valid': True, 'tag': 'zh-Hant-TW', 'name': good['name'], 'legacyCode': 'chi',
                                'mp4Code': 'zho', 'script': 'Hant', 'region': 'TW', 'variants': []})
        # The readable name mentions Taiwan.
        self.assertIn('Taiwan', good['name'])
        # WW is not a registered region, so the tag must be rejected.
        bad = self.run_worker('--check-language', 'en-WW')
        # The reply says invalid, not an exception.
        self.assertEqual(bad['valid'], False)
        # The reason names the offending part in plain words.
        self.assertIn('"WW" is not a registered region', bad['reason'])
        # An empty tag is invalid too.
        self.assertFalse(self.run_worker('--check-language', '')['valid'])


# Protects the contract between the worker (Python) and the app's data model (Swift): what the worker prints must be read
# by ChapterModel.swift without loss, and what the model sends back must be accepted by the worker. The Swift side runs as
# a window-less check program; the worker side runs for real on generated files. A failure here means the app and the worker
# disagree about a field, a number or a rule, which would show as lost chapter data or a refused save.
@unittest.skipUnless(SWIFTC and media.FFMPEG and fx.HAVE_MKV, 'swiftc, FFmpeg and MKVToolNix are needed')
class FromTheWorker(unittest.TestCase):
    # Builds the Swift check program once and makes one short base clip for the whole class.
    @classmethod
    def setUpClass(cls):
        # A scratch folder for the build and all cases; removed when the class finishes.
        holder = tempfile.TemporaryDirectory()
        # addClassCleanup removes the scratch folder when the class finishes, even if setup fails later.
        cls.addClassCleanup(holder.cleanup)
        # resolve() removes symlinks so paths compare equal later.
        cls.root = Path(holder.name).resolve()
        # Where the compiled check program will be.
        cls.program = cls.root / 'chapter-editor-check'
        # Compile the model files plus the check program with swiftc into one executable.
        built = subprocess.run(
            ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
             '-target', f'{ARCH}-apple-macos13.0', '-module-cache-path', str(cls.root / 'cache'),
             *[str(ROOT / 'src' / src_folder(name) / name) for name in MODEL_FILES], str(ROOT / 'tests' / 'chapter_editor_check.swift'),
             '-o', str(cls.program)], capture_output=True, text=True, timeout=900)
        # A failed build aborts the whole class with the compiler's message.
        if built.returncode:
            # Raise with the tail of the compiler output, which names the real error.
            raise RuntimeError(built.stderr[-3000:])
        # A six-second MP4 clip that tests copy into MKV files.
        cls.base = fx.clip(cls.root, 'base.mp4', seconds=6)
        # A counter that gives each test its own folder.
        cls.number = 0

    # Gives each test a fresh numbered folder and a Saver (a helper with a scratch Trash) inside it.
    def setUp(self):
        # Increment the class-wide counter (self.number would only change the instance).
        FromTheWorker.number += 1
        # The per-test folder.
        self.folder = self.root / f'case{self.number}'
        # mkdir fails if the folder exists, which catches two tests sharing a case number.
        self.folder.mkdir()
        # The Saver provides tools, a fake Trash and a reader for saved files.
        self.saver = saving.Saver(self.folder)

    # Runs the Swift check program with a mode name and arguments.
    # Output: its text output without the final PASSED line. Fails the test if the exit code is not 0 or PASSED is missing.
    def swift(self, *arguments):
        # Arguments are turned into text because Path objects are allowed by callers.
        done = subprocess.run([str(self.program), *map(str, arguments)], capture_output=True, text=True, timeout=120)
        # A non-zero exit means a Swift assertion failed or the program crashed.
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        # Split the output into lines.
        lines = done.stdout.strip().splitlines()
        # The program prints PASSED last only when every check ran.
        self.assertEqual(lines[-1], 'PASSED', done.stdout)
        # Return everything before PASSED (usually JSON) to the caller.
        return '\n'.join(lines[:-1])

    # Scenario: run the Swift program's fixed-rules mode (rules that need no input file).
    # A failure means a built-in rule of ChapterModel.swift changed.
    def test_the_fixed_rules_of_the_model(self):
        # The Swift program checks its fixed rules and exits non-zero on any failure.
        self.swift('rules')

    # Scenario: Swift and Python both read one JSON file of time cases.
    # A failure means the app's ChapterClock and the worker's time maths disagree.
    def test_the_shared_chapter_time_cases_give_the_same_answers_in_swift_as_in_the_worker(self):
        # #390 (D-235): one case file read by the worker's test and by the app's ChapterClock, so they cannot drift apart.
        # The path is passed as an argument; swift() turns it into text.
        self.swift('times', ROOT / 'tests' / 'chapter_time_cases.json')

    # Scenario: run the Swift copy of the edition-generation rules.
    # A failure means the Swift rule tree, the Songs preset or the ordered-set clock is wrong.
    def test_the_generate_edition_rules_run_in_swift(self):
        # Rule tree round trip, the Songs preset, and the clock of an ordered set (#392).
        self.swift('editionrules')

    # Scenario: give the Swift program the worker's preset list and compare it with the Swift built-in Songs preset.
    # A failure means the app's Songs preset and the worker's differ, so the sheet would preview one thing and save another.
    def test_the_songs_preset_is_the_same_json_in_the_app_and_the_worker(self):
        # The worker's built-in presets as a dict.
        presets = ef.builtin_presets()
        # Write them where the Swift program can read them.
        file = self.folder / 'presets.json'
        # json.dumps turns the presets into text the Swift program can read.
        file.write_text(json.dumps(presets), encoding='utf-8')
        # The Swift program prints its own preset ("app") and the worker's list as it decoded and re-encoded it ("worker").
        both = json.loads(self.swift('presets', file))
        # The app's Songs preset must equal the worker's.
        self.assertEqual(both['app'], presets['songs'])
        # The worker list must survive the Swift round trip unchanged.
        self.assertEqual(both['worker'], presets)

    # Helper: builds the generate job the app's sheet would send for the sample concert and runs it in the worker.
    # Input: change, an optional function that edits the concert document first. Output: (job dict, worker result dict).
    def generate_with_the_apps_job(self, change=None):
        """The job the sheet sends for the Songs preset on the plan's concert, run through the worker's own job function."""
        # The sample concert document from the edition-filter tests.
        document = tef.concert()
        # Apply the caller's edit (for example removing a chapter end).
        if change:
            # Run the edit the caller passed in on the document.
            change(document)
        # Save the document so the Swift program can read it.
        document_file = self.folder / 'concert.json'
        # Write the document as JSON for the Swift program.
        document_file.write_text(json.dumps(document), encoding='utf-8')
        # The Swift program builds the job JSON exactly as the app would.
        job = json.loads(self.swift('filterjob', document_file))
        # Round-trip the job through JSON so the worker gets a fresh copy it may modify.
        return job, chapter_files.generate_job(json.loads(json.dumps(job)))

    # Scenario: the sheet's job for the Songs preset is run by the worker.
    # A failure means the job's shape changed (keys, rules, overrides) or the worker no longer accepts it.
    def test_the_job_the_sheet_sends_is_accepted_by_the_worker(self):
        # Build and run the job.
        job, result = self.generate_with_the_apps_job()
        # `source` (the media file) is left out when nil; the worker then uses the duration the job carries.
        # The job's top-level keys.
        self.assertEqual(set(job), {'document', 'request', 'duration'})
        # The request's keys; adding or dropping one is a contract change.
        self.assertEqual(set(job['request']), {'rules', 'source', 'strategy', 'cutInner', 'overrides', 'workedOutEnds',
                                                'names', 'default'})
        # The rules sent are the Songs preset's rules.
        self.assertEqual(job['request']['rules'], ef.builtin_presets()['songs']['rules'])
        # Chapter 103 is forced in by hand.
        self.assertEqual(job['request']['overrides'], {'103': 'include'})
        # The new set is not marked as the default edition (assertIs because it must be the False object, not just falsy).
        self.assertIs(job['request']['default'], False)
        # The hand override added the "Welcome and Prayer" chapter to the four songs.
        self.assertEqual(result['preview']['totals']['count'], 5)
        # The forced-in chapter is among the preview rows.
        self.assertIn('Welcome and Prayer', [row['name'] for row in result['preview']['rows']])
        # No problems were reported.
        self.assertEqual(result['problems'], [])

    # Scenario: the worker's generate reply is read by the Swift model and described back.
    # A failure means the app drops or alters a field of the preview (nanosecond times, lists, totals).
    def test_the_app_reads_the_workers_preview_back_unchanged(self):
        # Only the worker's result is needed here.
        _job, result = self.generate_with_the_apps_job()
        # Save it as the app would receive it.
        file = self.folder / 'generate.reply.json'
        # Write the generate reply as JSON, the way the app would receive it.
        file.write_text(json.dumps(result), encoding='utf-8')
        # The Swift program decodes it and prints what it saw.
        seen = json.loads(self.swift('filterreply', file))
        # Every key and exact nanosecond of every row, the not-added and left-out lists, the merges and the totals.
        self.assertEqual(seen['preview'], result['preview'])
        # Five chapters in the new set.
        self.assertEqual(seen['chapters'], 5)
        # The set is ordered (plays by its own timeline).
        self.assertTrue(seen['ordered'])
        # And it is not the default edition.
        self.assertFalse(seen['isDefault'])
        # The first chapter's unique id survives.
        self.assertEqual(seen['firstUID'], result['edition']['chapters'][0]['uid'])
        # No problems.
        self.assertEqual(seen['problems'], [])

    # Scenario: a chapter has no end time, so the worker refuses to make a set but still sends a preview.
    # A failure means a refusal loses its preview or the app misreads the problem code.
    def test_a_refusal_has_no_set_but_still_a_preview_the_app_can_read(self):
        # Edit function: remove the end time of the sixth chapter of the first edition.
        def no_end(document):
            # Removing one chapter's end makes the generate request invalid, so the worker refuses it.
            document['editions'][0]['chapters'][5]['end'] = None
        # Run the job on the damaged document.
        _job, result = self.generate_with_the_apps_job(no_end)
        # A refusal has no edition.
        self.assertIsNone(result['edition'])
        # Save the reply for the Swift program.
        file = self.folder / 'refused.reply.json'
        # Write the refusal reply as JSON for the Swift program to decode.
        file.write_text(json.dumps(result), encoding='utf-8')
        # The Swift program prints what it decoded; the next lines check it.
        seen = json.loads(self.swift('filterreply', file))
        # -1 means "no set was made".
        self.assertEqual(seen['chapters'], -1)
        # The problem code is passed through.
        self.assertEqual(seen['problems'], ['generate-missing-end'])
        # The preview is still readable and equal.
        self.assertEqual(seen['preview'], result['preview'])

    # Scenario: run the Swift picture-rule checks.
    # A failure means a chapter-picture rule in the Swift model changed.
    def test_the_chapter_picture_rules(self):
        # The Swift program checks the picture rules and exits non-zero on any failure.
        self.swift('pictures')

    # Scenario: a kept picture description made by the worker goes through the Swift model and comes back identical.
    # A failure means the app would drop or alter picture fields when the person saves other edits.
    def test_a_chapter_picture_survives_the_worker_to_app_to_worker_round_trip(self):
        # The worker describes a kept picture; the app decodes it as a typed field and sends it back unchanged.
        # Imported here because only this test needs the picture store.
        import chapter_pictures as pictures
        # Re-imported locally (same module as the top-level import).
        import chapters
        # A tiny hand-made JPEG header (start of image, frame header 16x32, end of image): enough to be stored and described.
        jpeg = (b'\xff\xd8\xff\xc0\x00\x11\x08\x00\x10\x00\x20\x03\x01\x22\x00\x02\x11\x01\x03\x11\x01\xff\xd9')
        # A rich sample chapter list parsed from Matroska XML.
        document = chapters.from_matroska_xml(fx.RICH)
        # Store the JPEG in a pictures folder and attach the returned description to the first chapter.
        document['editions'][0]['chapters'][0]['picture'] = pictures.store(self.folder / 'pics', jpeg, 'kept', 'from the file')
        # Shape the document as a --read-chapters reply.
        reply = {'document': document, 'info': {'format': 'mp4', 'hasVideo': True, 'notes': [], 'revision': [1, 2], 'readOnly': False},
                 'problems': [], 'losses': []}
        # Where the reply file is written.
        file = self.folder / 'pic.read.json'
        # Write the reply as JSON for the Swift program.
        file.write_text(json.dumps(reply), encoding='utf-8')
        # "echo" makes the Swift model decode the document and encode it again.
        echoed = json.loads(self.swift('echo', file))
        # The first chapter after the round trip.
        first = echoed['editions'][0]['chapters'][0]
        # Its picture must equal what the worker described.
        self.assertEqual(first['picture'], document['editions'][0]['chapters'][0]['picture'])

    # Scenario: the worker's real language lists are fed to the Swift picker rules.
    # A failure means the picker's rules (matching, suggestions) fail on real data.
    def test_the_language_picker_rules_against_the_workers_lists(self):
        # Run the worker's --language-tags command and capture its output.
        reply = subprocess.run([sys.executable, '-B', str(ROOT / 'src' / 'engine' / 'remux_helper.py'), '--language-tags', '-'],
                               capture_output=True, text=True, timeout=120).stdout
        # Find the marker line.
        line = next(line for line in reply.splitlines() if line.startswith('MEEDYA_CHAPTERS='))
        # Where the language lists are saved.
        file = self.folder / 'lists.json'
        # Save just the JSON part.
        file.write_text(line.removeprefix('MEEDYA_CHAPTERS='), encoding='utf-8')
        # The Swift program checks the lists it reads from the file.
        self.swift('languages', file)

    # Helper: what --read-chapters prints for a file, and that reply saved to a JSON file.
    # Input: path of a media file. Output: (reply dict, path of the saved JSON).
    def read_reply(self, path):
        """What `--read-chapters` prints, through the worker's own command function."""
        # inspect_job is the function behind --read-chapters; tools are the scratch tool paths.
        reply = chapter_files.inspect_job(str(path), self.saver.tools)
        # The saved file is named after the media file so several can sit in one folder.
        file = self.folder / f'{Path(path).name}.read.json'
        # Write the reply as JSON so the Swift program can read it.
        file.write_text(json.dumps(reply), encoding='utf-8')
        # Return both the reply and the file it was saved to.
        return reply, file

    # Scenario: three files (a rich MKV, an MKV with an ordered set, a flat MP4) are read and passed through the Swift model.
    # A failure means some field of the worker's reply (names, times, flags, losses) is lost or changed by the app.
    def test_every_field_of_a_read_reply_survives_the_app_unchanged(self):
        # Build the three sample files in the case folder.
        cases = [fx.with_xml(self.folder, fx.RICH, 'rich.mkv', source=self.base),
                 fx.with_xml(self.folder, fx.LINKED, 'ordered.mkv', source=self.base),
                 fx.flat_mp4(self.folder, 'flat.mp4')]
        # Check each file; subTest reports failures per file instead of stopping at the first.
        for path in cases:
            # Each file is its own sub-test, named after the file.
            with self.subTest(path.name):
                # Read through the worker.
                reply, file = self.read_reply(path)
                # The Swift round trip must give back exactly the document.
                echoed = json.loads(self.swift('echo', file))
                # The decoded and re-encoded document must equal the worker's document.
                self.assertEqual(echoed, reply['document'])
                # The Swift program's summary of the reply.
                summary = json.loads(self.swift('summary', file))
                # Counts must match the worker's own counting.
                self.assertEqual(summary['chapters'], chapters.count_chapters(reply['document']))
                # The edition count must match.
                self.assertEqual(summary['editions'], len(reply['document']['editions']))
                # The revision stamp (used to detect a changed file before saving) is kept.
                self.assertEqual(summary['revision'], reply['info']['revision'])
                # Problem codes and loss kinds are kept in order.
                self.assertEqual(summary['problems'], [p['code'] for p in reply['problems']])
                # The loss kinds must match, in order.
                self.assertEqual(summary['losses'], [item['kind'] for item in reply['losses']])
        # The ordered MKV must report at least one set the app treats as read-only.
        ordered = json.loads(self.swift('summary', self.folder / 'ordered.mkv.read.json'))
        # At least one set is read-only, so the app will not offer to edit it.
        self.assertGreaterEqual(ordered['readOnlySets'], 1)

    # Helper: read a file, let the Swift program make a scripted set of edits, and return the job it would send.
    # Input: path of the media file, output (the format name 'mkv' or 'mp4'). Output: (reply, read file, job dict).
    def edited_job(self, path, output):
        # Read the media file through the worker and save the reply.
        reply, file = self.read_reply(path)
        # Where the Swift program's job JSON is stored.
        job_file = self.folder / 'job.json'
        # The Swift "edit" mode prints the job JSON for the chosen output format.
        job_file.write_text(self.swift('edit', file, output), encoding='utf-8')
        # Load the job back as a dict so fields can be added.
        job = json.loads(job_file.read_text(encoding='utf-8'))
        # The app adds the source path itself, so the test does the same.
        job['source'] = str(path)
        # Ask the worker to check times against real picture numbers.
        job['checkFrames'] = True
        # Return the read reply, the read file and the finished job.
        return reply, file, job

    # Scenario: the whole MKV path: read, edit in Swift, check in the worker, hand back to Swift, save in the worker.
    # A failure means the app's job is refused, a time is mis-converted, the saved names differ, or the old file is not kept
    # untouched in the Trash.
    def test_the_jobs_the_app_makes_are_accepted_checked_and_saved_by_the_worker_in_mkv(self):
        # A sample MKV with the rich chapter list.
        path = fx.with_xml(self.folder, fx.RICH, 'rich.mkv', source=self.base)
        # Read the file and let the Swift program make its scripted edits for MKV.
        reply, read_file, job = self.edited_job(path, 'mkv')
        # The job must include one chapter time given as a picture number ("frame")...
        self.assertTrue(any(isinstance(c['start'], dict) and 'frame' in c['start']
                            for e in job['document']['editions'] for c in e['chapters']), 'the job sends a picture number')
        # ...and one given in milliseconds ("ms").
        self.assertTrue(any(isinstance(c['start'], dict) and 'ms' in c['start']
                            for e in job['document']['editions'] for c in e['chapters']), 'the job sends milliseconds')
        # The worker checks the job (the --check-chapters step); a deep copy keeps the original job intact.
        checked = chapter_files.check_job(json.loads(json.dumps(job)), self.saver.tools)
        # Where the check reply is saved.
        check_file = self.folder / 'checked.json'
        # Write the check reply as JSON for the Swift program.
        check_file.write_text(json.dumps(checked), encoding='utf-8')
        # The Swift model reads the check reply.
        seen = json.loads(self.swift('checked', check_file))
        # The Swift model counts the same chapters as the worker's own count of the checked document.
        self.assertEqual(seen['chapters'], chapters.count_chapters(checked['document']))
        self.assertIn(3_250_000_000, seen['times'])   # {"ms": 3250} became exactly this
        # A checksum of the original file, to prove later it was moved to the Trash untouched.
        before = saving.sha(path)
        # Where the save job is written.
        save_file = self.folder / 'save.json'
        # The Swift program builds the save job from the check reply and the read reply.
        save_file.write_text(self.swift('savejob', check_file, path, read_file), encoding='utf-8')
        # Load the save job back so its fields can be checked.
        save = json.loads(save_file.read_text(encoding='utf-8'))
        # The save job carries the revision stamp from the read, so a changed file would be refused.
        self.assertEqual(save['revision'], reply['info']['revision'])
        # The job asks to replace the original (the old file goes to the Trash).
        self.assertTrue(save['replaceOriginal'])
        # Real Trash is replaced by a scratch folder, and print is silenced (the worker prints its reply).
        with patch.object(worker, 'trash_original', side_effect=self.saver.fake_trash), patch('builtins.print'):
            # Save through the worker's real save routine, with the fake Trash and silenced printing.
            worker.save_chapters(save, self.saver.tools)
        # Read the saved file back; [0] is the document.
        saved = self.saver.read(path)[0]
        # First chapter name of every chapter in the first edition.
        names = [c['names'][0]['name'] for c in saved['editions'][0]['chapters']]
        # The scripted rename, the 3.25 s add and the picture-number add all landed.
        self.assertIn('Renamed in the app', names)
        # The chapter added at 3.25 seconds exists.
        self.assertIn('Added at 3.25 s', names)
        # The chapter added by picture number exists.
        self.assertIn('Added at picture 3', names)
        # The scripted edit also added one new set.
        self.assertEqual(len(saved['editions']), len(reply['document']['editions']) + 1)
        # The sub-chapters of the first chapter.
        sub = saved['editions'][0]['chapters'][0]['children']
        # The sub-chapter added in the app is the first child.
        self.assertEqual([c['names'][0]['name'] for c in sub][:1], ['Sub-chapter from the app'])
        self.assertEqual(saving.sha(self.saver.trash / f'1-{path.name}'), before)   # the old file, untouched, in the Trash

    # Scenario: the same scripted edit on a flat MP4, which cannot hold nested chapters or several sets.
    # A failure means the worker no longer warns that nesting and extra sets would be lost in MP4.
    def test_the_same_edit_for_an_mp4_is_checked_with_its_losses_listed(self):
        # A flat MP4 with chapters.
        path = fx.flat_mp4(self.folder, 'flat.mp4')
        # Read the MP4 and let the Swift program make the same scripted edits for MP4.
        reply, read_file, job = self.edited_job(path, 'mp4')
        # Check only; this test does not save.
        checked = chapter_files.check_job(json.loads(json.dumps(job)), self.saver.tools)
        # Where the check reply is saved.
        check_file = self.folder / 'checked.json'
        # Write the check reply as JSON for the Swift program.
        check_file.write_text(json.dumps(checked), encoding='utf-8')
        # The Swift program lists which losses the check reply names.
        seen = json.loads(self.swift('checked', check_file))
        self.assertIn('chapter-nesting', seen['losses'])   # the sub-chapter and the new set are not kept in MP4
        # The extra set is a loss in MP4 as well.
        self.assertIn('chapter-sets', seen['losses'])


# Scenario (#581 point 1): the editor's last-resort error line is never an indented trace line. Source-rule check, because the
# Swift is not run here; a failure means an internal fault can show a stack line as the message.
class LastResortLineSkipsTraceLines(unittest.TestCase):
    def test_both_fallbacks_skip_indented_lines(self):
        editor = (ROOT / 'src' / 'apple' / 'ChapterEditor.swift').read_text(encoding='utf-8')
        stream = (ROOT / 'src' / 'apple' / 'ChapterWorkerStream.swift').read_text(encoding='utf-8')
        self.assertIn('!$0.hasPrefix(" ") && !$0.hasPrefix("\\t")', editor)
        self.assertIn('!line.hasPrefix(" ") && !line.hasPrefix("\\t")', stream)


# Run the tests when the file is started directly.
if __name__ == '__main__':
    # unittest.main discovers and runs the classes above.
    unittest.main()
