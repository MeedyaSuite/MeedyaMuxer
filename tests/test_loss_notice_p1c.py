# P1-C and P2-B: the app's side of the loss notice and the lossless companion settings (#217, #218, #219).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""The app is Swift and is not launched here, so nothing in a dialog was clicked. What is checked is the part that
can be: src/apple/LossNotice.swift and src/apple/CompanionPlans.swift are built with tests/loss_notice_check.swift (no window is
opened, no dialog is run), and the check reads what the worker really printed for generated files. The worker's
output comes from `queue_inspection`, `run_join_check` and `run_native_job` on generated clips.

HOME and TMPDIR must be scratch folders when this runs. Skipped without swiftc, FFmpeg and ffprobe."""
# io.StringIO captures printed output so the tests can read what the worker said.
import io
from srclayout import src_folder  # which src/ folder holds a file name (D-440)
# json writes inspection files for the Swift program and parses the worker's report lines.
import json
# Path: object-style file paths that work from any current folder.
from pathlib import Path
# re: finds the Swift file names in the build script.
import re
# shutil.which finds swiftc on PATH.
import shutil
# subprocess: runs the Swift compiler and the compiled check program.
import subprocess
# sys: edits the import search path.
import sys
# tempfile: scratch folders.
import tempfile
# unittest: the standard test framework.
import unittest
# patch replaces functions or streams with stand-ins for the length of a with-block.
from unittest.mock import patch

# Repository root: this file is in tests/, so two levels up is the project folder.
ROOT = Path(__file__).resolve().parents[1]
# Put src/ on the import path so the worker modules load without installing anything.
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
# Put tests/ on the path for the shared helpers.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Module that turns loss phrases into structured items.
import loss_items
# Helper that finds FFmpeg and makes small clips.
import media_fixtures as media
# Test helper that runs a program while guarding the owner's real preferences.
import preference_guard
# The main worker module.
import remux_helper as worker
# Another test file, borrowed for its helpers that make audio companion test clips.
import test_audio_companions_219 as companion_tests
# The first loss-items test file, borrowed for its samples and constants.
import test_loss_items as loss_tests
from swift_source import app_source

# Helpers for making a WAV file and a clip around it.
make_clip, make_wav = companion_tests.make_clip, companion_tests.make_wav
# Shared constants and encoder from the loss-items tests: the chroma item id, tool readiness, the HEVC encoder.
CHROMA, READY, encode_hevc = loss_tests.CHROMA, loss_tests.READY, loss_tests.encode_hevc

# Full path to swiftc, or None when no Swift compiler is installed.
SWIFTC = shutil.which('swiftc')
# Text of the build script, to read the compile list from.
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
# Text of the main app source; its views are private, so tests read it as text.
APP = app_source()
# The Swift files added for this feature, which must be in the app build.
NEW_FILES = ('LossNotice.swift', 'CompanionPlans.swift', 'SettingsStore.swift')


# Read the Swift source file names from the app's compile command in BuildApp.command. Returns a list of file
# names in build order.
def app_sources():
    """The Swift files BuildApp.command builds into the app, in its order."""
    # The compile command line: the one naming the main file and an output.
    line = next(line for line in BUILD.splitlines() if 'MacRemuxHelperApp.swift' in line and '-o' in line)
    # Every "$apple_src/Name.swift" in it; the regex captures just the file name.
    return re.findall(r'"\$apple_src/([A-Za-z]+\.swift)"', line)


# Protects the app build: the new files are in the compile list and every listed file type-checks together.
# Skipped without swiftc. A failure means the app would not build or would build without the loss notice.
@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class AppBuild(unittest.TestCase):
    # Scenario: read the compile list and type-check it with the compiler. A failure means a new file is missing from
    # the list, missing on disk, or the files no longer type-check.
    def test_every_swift_file_of_the_app_is_in_the_build_list_and_all_of_them_type_check(self):
        # Files the build compiles.
        listed = app_sources()
        # Each new file must be listed and exist.
        for name in NEW_FILES:
            # The message names the missing file.
            self.assertIn(name, listed, f'{name} is not in the BuildApp.command source list')
            # And the file must be on disk.
            self.assertTrue((ROOT / 'src' / src_folder(name) / name).exists())
        # Scratch folder for the compiler's module cache.
        with tempfile.TemporaryDirectory() as folder:
            # Type-check only (no code is produced) as a library, for the app's minimum macOS (13.0) and this CPU.
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-typecheck', '-parse-as-library', '-swift-version', '5',
                 '-target', subprocess.run(['/usr/bin/uname', '-m'], capture_output=True, text=True).stdout.strip()
                 + '-apple-macos13.0', '-module-cache-path', str(Path(folder, 'cache')),
                 *[str(ROOT / 'src' / src_folder(name) / name) for name in listed]], capture_output=True, text=True, timeout=600)
        # Exit code 0 means every file type-checks; the tail of the compiler output explains a failure.
        self.assertEqual(built.returncode, 0, built.stderr[-3000:])


# Protects the app's reading of what the worker really prints: a compiled Swift check program reads inspection and
# join files made by the worker for generated clips and must word them as the worker does. Skipped without swiftc,
# FFmpeg (x264, x265) and MKVToolNix. A failure means the app and worker disagree about losses or companions.
@unittest.skipUnless(SWIFTC and READY, 'swiftc, FFmpeg with x264 and x265, and MKVToolNix are needed')
class FromTheWorker(unittest.TestCase):
    # Compile the Swift check program once and make the generated clips for the whole class.
    @classmethod
    def setUpClass(cls):
        # Scratch folder object that cleans itself up.
        holder = tempfile.TemporaryDirectory()
        # Register the cleanup for when the class finishes.
        cls.addClassCleanup(holder.cleanup)
        # Resolved path (symlinks removed) of the scratch folder.
        cls.folder = Path(holder.name).resolve()
        # Where the compiled program goes.
        cls.program = cls.folder / 'loss-notice-check'
        # Compile the three app files with the check program and a stand-in settings store (600 s cap).
        built = subprocess.run(
            ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
             '-module-cache-path', str(cls.folder / 'cache'), *[str(ROOT / 'src' / src_folder(name) / name) for name in NEW_FILES],
             str(ROOT / 'tests' / 'loss_notice_check.swift'), str(ROOT / 'tests' / 'memory_settings.swift'), '-o', str(cls.program)],
            capture_output=True, text=True, timeout=600)
        # A failed build is raised as an error so every test shows the cause.
        if built.returncode:
            raise RuntimeError(built.stderr[-3000:])
        # A titled HEVC MKV whose wrapper alone states a chroma location (the loss that is predicted and real).
        cls.case_b = cls.folder / 'b.mkv'
        # Encode the clip with an English audio title and no chroma information in the video.
        encode_hevc(cls.case_b, '-x265-params', 'log-level=none', '-metadata:s:a:0', 'title=English stereo')
        # Set the chroma siting flags (top-left) in the Matroska wrapper only.
        media.run('mkvpropedit', cls.case_b, '--edit', 'track:v1', '--set', 'chroma-siting-horizontal=1',
                  '--set', 'chroma-siting-vertical=1')
        # A second copy for joins.
        cls.second_b = cls.folder / 'b2.mkv'
        # Copy the bytes.
        cls.second_b.write_bytes(cls.case_b.read_bytes())
        # PCM 7.1 with a different tone in every channel, in MOV: a lossless source ALAC cannot hold as it stands.
        wav = cls.folder / 'seven-one.wav'
        # Generate the WAV file.
        make_wav(wav)
        # The MOV that will carry it.
        cls.seven = cls.folder / 'seven.mov'
        # Wrap the WAV in a MOV with 24-bit PCM sound.
        make_clip(cls.seven, wav, 'pcm_s24le')

    # Run the compiled check program with arguments. It must exit 0 and end with PASSED. Returns the parsed JSON
    # when its first line is JSON, otherwise the whole printed text.
    def check(self, *arguments):
        # Run under the preference guard with a 120 second cap.
        done = preference_guard.run(self, [self.program, *arguments], timeout=120)
        # Exit code 0, with the output shown on failure.
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        # The last line must be PASSED.
        self.assertTrue(done.stdout.rstrip().endswith('PASSED'), done.stdout)
        # Parse a JSON first line (object or list); otherwise return the text.
        return json.loads(done.stdout.splitlines()[0]) if done.stdout.startswith(('{', '[')) else done.stdout

    # Run the worker's queue inspection on a file and save it as JSON for the Swift program.
    # Returns (the inspection dictionary, the path of the saved file).
    def inspection(self, path, name):
        # What the app is sent when a file joins the queue.
        info = worker.queue_inspection(worker.probe(path), str(path))
        # Where to save it.
        target = self.folder / name
        # Write it as JSON.
        target.write_text(json.dumps(info), encoding='utf-8')
        # Both the data and the file.
        return info, target

    # Run a remux job in-process with output captured. Returns (output path, printed text, exit status).
    def run_job(self, source, **more):
        # A fresh folder per job.
        output = Path(tempfile.mkdtemp(dir=self.folder)) / 'out.mp4'
        # The job description as the app would send it; **more adds or overrides fields.
        job = {'source': str(source), 'destination': str(output), 'subtitles': True, 'aac': False,
               'audio_changes': False, 'titles': [], **more}
        # One buffer for output, and a zero exit status.
        printed, status = io.StringIO(), 0
        # Capture output and skip the real tool check.
        with patch('sys.stdout', printed), patch('sys.stderr', printed), \
                patch.object(worker, 'check_dependencies', return_value=True):
            # The worker may end with SystemExit.
            try:
                # Run as one file of a batch.
                worker.run_native_job(job, batch=True)
            # Catch the exit so the test can inspect it.
            except SystemExit as stopped:
                # Keep the exit code.
                status = stopped.code
        # Everything the tests need.
        return output, printed.getvalue(), status

    # Run the join pre-check in-process and return its parsed MEEDYA_JOIN_CHECK= report.
    def join_check(self, clips, extension):
        # The job description.
        job = {'sources': [str(clip) for clip in clips], 'destination': str(self.folder / f'x.{extension}')}
        # Buffer for printed output.
        printed = io.StringIO()
        # Capture output and avoid writing a real run log.
        with patch('sys.stdout', printed), patch('sys.stderr', io.StringIO()), \
                patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'):
            # Run the check.
            worker.run_join_check(job)
        # Find the report line.
        line = next(line for line in printed.getvalue().splitlines() if line.startswith('MEEDYA_JOIN_CHECK='))
        # Parse its JSON.
        return json.loads(line.split('=', 1)[1])

    # The pure rules.
    # Scenario: run the program's built-in rule checks (no files). A failure means a rule of the notice (wording,
    # ordering, approvals) is broken inside the Swift code.
    def test_the_rules_of_the_notice_hold(self):
        # The program prints PASSED only when all its rules hold.
        self.check('rules')

    # What the app reads from an inspection.
    # Scenario: feed the worker's real inspection of case B to the app's reader. A failure means the app reads the
    # ids, kinds, wording or summary differently from the worker, or mishandles an older worker's plain names.
    def test_the_app_reads_the_workers_items_and_words_them_as_the_worker_does(self):
        # Inspect case B and save the JSON.
        info, path = self.inspection(self.case_b, 'inspection-b.json')
        # Ask the Swift reader about the MP4 target.
        read = self.check('items', path, 'MP4')
        # One item, with the chroma id.
        self.assertEqual(read['ids'], [CHROMA])
        # Its kind, severity and value.
        self.assertEqual((read['kinds'], read['severities'], read['values']), (['chroma-location'], ['playback'], ['top-left']))
        # The one-line summary.
        self.assertEqual(read['summary'], '1 affects playback or quality')
        # The warning sentence shown to the owner.
        self.assertEqual(read['warning'], 'MP4 cannot keep 1 detail (affects playback or quality).')
        # The group heading for the track.
        self.assertEqual(read['groups'], ['Video track 1 · HEVC 320×240'])
        # The text spoken by VoiceOver begins with the track, severity, detail and "Not kept."
        self.assertTrue(read['spoken'].startswith('Video track 1, HEVC 320×240. Affects playback or quality. '
                                                  'Colour sample position (chroma location), top-left. Not kept.'))
        # The ids sent back to the worker.
        self.assertEqual(read['roundTripIds'], [CHROMA])
        # A playback loss is not cosmetic.
        self.assertFalse(read['cosmeticOnly'])
        # A worker without the new field is read through the old names, which keep their meaning and are not cosmetic.
        self.assertEqual(read['legacyIds'], info['detailLoss']['MP4'])
        # Old names must not be treated as cosmetic.
        self.assertFalse(read['legacyAnyCosmetic'])
        # A format with nothing lost says nothing.
        self.assertEqual(self.check('items', path, 'MKV')['ids'], [])

    # Scenario: build a sample holding every kind of item and read it with the app's reader. A failure means a kind
    # is read wrongly, ordering is not most-serious-first, or the summary counts are wrong.
    def test_every_kind_of_item_the_worker_can_make_is_read_and_its_line_is_rebuilt_the_same(self):
        # The sample phrases from the first test file (building the class by method name only to reach samples()).
        phrases = loss_tests.Table(methodName='samples').samples()
        # A hand-made inspection holding items and plain names for MP4.
        sample = {'lossItems': {'MP4': loss_items.items_from_phrases(phrases, None, 'MP4')}, 'detailLoss': {'MP4': phrases}}
        # Where to save it.
        path = self.folder / 'inspection-all.json'
        # Write it.
        path.write_text(json.dumps(sample), encoding='utf-8')
        # Ask the Swift reader.
        read = self.check('items', path, 'MP4')
        # Same ids in the same order.
        self.assertEqual(read['ids'], [item['id'] for item in sample['lossItems']['MP4']])
        # Same severities.
        self.assertEqual(read['severities'], [item['severity'] for item in sample['lossItems']['MP4']])
        # Most serious first, as the worker sorts them.
        order = ['unrecoverable', 'playback', 'cosmetic']
        # Convert each severity to its rank.
        ranks = [order.index(level) for level in read['severities']]
        # Ranks must already be in ascending order.
        self.assertEqual(ranks, sorted(ranks))
        # The sample must include every severity, or the ordering test proves little.
        for level in order:
            # The message explains a missing level.
            self.assertIn(level, read['severities'], 'the sample holds every severity')
        # How many items of each severity.
        counts = {level: read['severities'].count(level) for level in order}
        # The wording the summary uses for each severity.
        words = {'unrecoverable': 'cannot be recovered', 'playback': 'affects playback or quality', 'cosmetic': 'cosmetic'}
        # The summary joins the non-empty counts with a middle dot.
        self.assertEqual(read['summary'], ' · '.join(f'{counts[level]} {words[level]}' for level in order if counts[level]))

    # Scenario: take the items the app would send back, round-trip them through Swift, and run a job with them. A
    # failure means the app changes the items, or the worker rejects or fails to log what the app sends.
    def test_what_the_app_sends_back_is_accepted_by_the_worker_and_logged(self):
        # Inspect case B.
        info, path = self.inspection(self.case_b, 'inspection-send.json')
        # The items shown to the owner for MP4.
        shown = info['lossItems']['MP4']
        # Where to save them.
        file = self.folder / 'shown.json'
        # Write them.
        file.write_text(json.dumps(shown), encoding='utf-8')
        # Let the Swift program decode and re-encode them as the app would send them (first printed line is JSON).
        sent = json.loads(subprocess.run([str(self.program), 'echo', str(file)], capture_output=True, text=True,
                                         timeout=60).stdout.splitlines()[0])
        # Same ids.
        self.assertEqual([item['id'] for item in sent], [item['id'] for item in shown])
        # Same wording.
        self.assertEqual([item['text'] for item in sent], [item['text'] for item in shown])
        # Run the job approving exactly what was sent.
        output, text, status = self.run_job(self.case_b, accept_metadata_loss=[item['id'] for item in sent],
                                            accept_losses=sent)
        # It must succeed.
        self.assertFalse(status, text)
        # The file was written.
        self.assertTrue(output.exists())
        # The agreement is logged with the count.
        self.assertIn('Details this copy will not keep, agreed before it started (1):', text)
        # And the item's text is in the log.
        self.assertIn(f'- {shown[0]["text"]}', text)

    # Scenario: run a job with nothing agreed, then let the Swift reader parse the stop report. A failure means the
    # app cannot read the stopped job's report or offer to run it again with the detail agreed.
    def test_a_job_stopped_for_an_unagreed_detail_is_read_and_can_be_run_again_with_it_agreed(self):
        # Run approving nothing.
        output, text, status = self.run_job(self.case_b)
        # The job must stop.
        self.assertTrue(status)
        # Nothing saved.
        self.assertFalse(output.exists())
        # Save the printed text as a log file.
        log = self.folder / 'stopped.txt'
        # Write it.
        log.write_text(text, encoding='utf-8')
        # Ask the Swift reader to parse the stop report.
        read = self.check('unagreed', log)
        # It must find the chroma item.
        self.assertEqual(read['ids'], [CHROMA])
        # And report that it can be agreed (re-run).
        self.assertTrue(read['agreeable'])

    # What the app reads from a join check.
    # Scenario: a real join check for B + B to MP4, then an empty one for MKV, then one without a losses field. A
    # failure means the app misreads the losses, or silently accepts an older worker's check where it should fall back.
    def test_the_join_check_losses_are_read_before_the_join_and_sent_back_as_ids(self):
        # The check result for MP4.
        found = self.join_check([self.case_b, self.second_b], 'mp4')
        # Where to save it.
        path = self.folder / 'join-check.json'
        # Write it.
        path.write_text(json.dumps(found), encoding='utf-8')
        # Ask the Swift reader.
        read = self.check('join', path)
        # The chroma id.
        self.assertEqual(read['ids'], [CHROMA])
        # Attributed to the first clip's file.
        self.assertEqual(read['files'], ['b.mkv'])
        # Severity of the item.
        self.assertEqual(read['severities'], ['playback'])
        # One item is sent back.
        self.assertEqual(read['sent'], 1)
        # Nothing to list for MKV: the check carries an empty list, which is not the same as no list.
        empty = self.join_check([self.case_b, self.second_b], 'mkv')
        # Save it over the same file.
        path.write_text(json.dumps(empty), encoding='utf-8')
        # No ids this time.
        self.assertEqual(self.check('join', path)['ids'], [])
        # An older worker's check has no losses at all; the app then falls back to the notices.
        del empty['losses']
        # Save the version without the field.
        path.write_text(json.dumps(empty), encoding='utf-8')
        # The program is expected to report a problem (it does not exit cleanly), so run it directly.
        failed = subprocess.run([str(self.program), 'join', str(path)], capture_output=True, text=True)
        # The program's message says the check must carry losses.
        self.assertIn('the join check carries losses', failed.stdout)

    # The companions.
    # Scenario: read the worker's lossless-companion plan for a 7.1 PCM file under many settings. A failure means a
    # row of the file list or the Edit Options text says the wrong thing about which FLAC or ALAC copies will be made.
    def test_the_file_row_and_edit_options_word_the_workers_plan(self):
        # Inspect the 7.1 file.
        info, path = self.inspection(self.seven, 'inspection-seven.json')
        # The worker must say companions can be made.
        self.assertIn('companion-alac', info['capabilities'])

        # Ask the Swift program for the row and lines for a container, the ALAC/FLAC switches and the setting.
        def row(container, alac, flac, setting):
            # Delegate to check() with the arguments in the order the program expects.
            return self.check('companions', path, container, alac, flac, setting)

        # MP4 with ALAC on and the setting "FLAC and wide ALAC".
        both = row('MP4', 1, 0, 'flac-and-alac-wide')
        # The row names both copies.
        self.assertEqual(both['row'], 'Lossless: track 2 → FLAC 7.1 + ALAC 7.1 wide')
        # The codecs added to the one track.
        self.assertEqual(both['addCodecs'], [['flac', 'alac']])
        # The space estimate sentence.
        self.assertTrue(both['space'].startswith('Together the lossless copies add up to '))
        # A detail line mentions both copies with their size limits.
        self.assertTrue(any('FLAC 7.1 (up to' in line and 'ALAC 7.1 wide (up to' in line for line in both['lines']))
        # FLAC as well as ALAC asked for: still one FLAC and one ALAC.
        self.assertEqual(row('MKV', 1, 1, 'flac-and-alac-wide')['row'], 'Lossless: track 2 → FLAC 7.1 + ALAC 7.1 wide')
        # FLAC only in MKV.
        self.assertEqual(row('MKV', 0, 1, 'skip')['row'], 'Lossless: track 2 → FLAC 7.1')
        # The setting "flac" gives FLAC only.
        self.assertEqual(row('MP4', 1, 0, 'flac')['row'], 'Lossless: track 2 → FLAC 7.1')
        # The setting "alac-wide" gives ALAC 7.1 wide only.
        self.assertEqual(row('MP4', 1, 0, 'alac-wide')['row'], 'Lossless: track 2 → ALAC 7.1 wide')
        # The setting "alac-downmix" gives a 5.1 ALAC.
        self.assertEqual(row('MP4', 1, 0, 'alac-downmix')['row'], 'Lossless: track 2 → ALAC 5.1')
        # Nothing can be made: the row says so and Edit Options gives the worker's reason.
        none = row('MP4', 1, 0, 'skip')
        # The row points to Edit Options.
        self.assertEqual(none['row'], 'No lossless copy for track 2 (see Edit Options)')
        # A line states the ALAC copy was skipped.
        self.assertTrue(any(line.startswith('No ALAC copy: Skipped:') for line in none['lines']), none['lines'])
        # MOV holds ALAC 7.1 wide but not FLAC, and says why when the setting asks for FLAC only.
        mov = row('MOV', 1, 0, 'flac-and-alac-wide')
        # Only the ALAC copy is made.
        self.assertEqual(mov['row'], 'Lossless: track 2 → ALAC 7.1 wide')
        # A line explains MOV cannot hold FLAC.
        self.assertTrue(any('MOV cannot hold FLAC' in line for line in mov['lines']), mov['lines'])
        # FLAC only in MOV.
        mov_flac = row('MOV', 1, 0, 'flac')
        # Nothing can be made.
        self.assertEqual(mov_flac['row'], 'No lossless copy for track 2 (see Edit Options)')
        # And the reason is given.
        self.assertTrue(any('MOV cannot hold FLAC' in line for line in mov_flac['lines']), mov_flac['lines'])

    # Scenario: for every container and setting in the worker's plan, compare what the app reads with the plan. A
    # failure means the app lists different codecs or tracks than the worker planned.
    def test_the_apps_reading_agrees_with_the_plan_for_every_format_and_setting(self):
        # Inspect the 7.1 file.
        info, path = self.inspection(self.seven, 'inspection-grid.json')
        # Each container the worker planned for.
        for container, plans in info['companionPlans'].items():
            # Each setting's outcomes.
            for setting, outcomes in plans['alac'].items():
                # One sub-result per container and setting.
                with self.subTest(container=container, setting=setting):
                    # Ask the Swift reader (ALAC on, FLAC off).
                    read = self.check('companions', path, container, 1, 0, setting)
                    # Expected codecs per track, ordered flac before alac.
                    expected = [sorted((add['codec'] for add in outcome['adds']), key={'flac': 0, 'alac': 1}.get)
                                for outcome in outcomes]
                    # Same codecs.
                    self.assertEqual(read['addCodecs'], expected)
                    # Same track numbers.
                    self.assertEqual(read['tracks'], [outcome['track'] for outcome in outcomes])

    # Scenario: remove the plan from an inspection, as an older worker would. A failure means the app invents a plan
    # instead of falling back to the old wording.
    def test_no_plan_from_an_older_worker_leaves_the_old_wording(self):
        # Inspect the 7.1 file.
        info, path = self.inspection(self.seven, 'inspection-older.json')
        # Remove the plan.
        del info['companionPlans']
        # Save the modified inspection.
        path.write_text(json.dumps(info), encoding='utf-8')
        # The program is expected to complain, so run it directly instead of through check().
        failed = subprocess.run([str(self.program), 'companions', str(path), 'MP4', '1', '0', 'skip'],
                                capture_output=True, text=True)
        # The program's message says it was sent a plan, so the case is detected.
        self.assertIn('the worker sent a plan for MP4', failed.stdout)


# Protects what the app sends and reads, by name, in the Swift source. A failure means the job fields, dialogs or
# settings keys the notice depends on were renamed or removed.
class Wiring(unittest.TestCase):
    """What the app sends and reads, by name. The app itself is not launched."""

    # Scenario: look for the new job fields and dialog calls, and for the old prompts. A failure means a field the
    # worker needs is not sent, or the old approve-everything prompt came back.
    def test_the_job_carries_the_new_fields_and_the_old_prompts_are_gone(self):
        # Each snippet must appear in the app source.
        for text in ('let accept_metadata_loss: [String]', 'let accept_losses: [LossItem]', 'let speaker_fallback: String',
                     'accept_losses: agreed', 'speaker_fallback: selected.effectiveSpeakerFallback',
                     'options["acceptedLosses"]', 'options["acceptedLossItems"]', 'options["acceptDetailLoss"] = true',
                     'MEEDYA_UNAGREED_LOSSES=', 'LossDialog.ask(', 'LossDialog.stoppedJob(', 'LossDialog.review('):
            # Present.
            self.assertIn(text, APP)
        # The old blanket approval of every predicted name must be gone.
        self.assertNotIn('info.detailLoss?[selected.format]', APP, 'the old approval of every predicted name is gone')
        # The old approval function (matched by its opening lines) must be gone too.
        self.assertNotIn('private func approveDetailLoss(_ files: [URL]) -> Bool {\n        let affected = files.compactMap '
                         '{ source -> (URL, String, [String])?', APP)

    # Scenario: compare positions in the source. A failure means the join starts before the losses are shown, or an
    # older worker's join check no longer falls back to the old prompt.
    def test_the_join_shows_the_losses_before_it_starts_and_an_older_worker_keeps_the_old_prompt(self):
        # The losses are shown and agreed in the review window (D-522); the job is made only after its decision.
        shown = APP.index('JoinReviewModel(')
        started = APP.index('["--join", ready.json]')
        # The window must be shown first.
        self.assertLess(shown, started)
        # The older worker (no item list) still gets the notices shown and agreed with the same tick, and the same two flags.
        builder = (ROOT / 'src' / 'apple' / 'JoinReviewBuilder.swift').read_text(encoding='utf-8')
        self.assertIn('made.leftOut = found.losses?.value == nil ? (found.notices ?? []) : review.leftOut', builder)
        self.assertIn('options["allowPlainChapters"] = true', builder)
        self.assertIn('options["acceptDetailLoss"] = true', builder)

    # Scenario: read the run function's source. A failure means a stopped job halts the whole queue instead of
    # being recorded for review while the rest continue.
    def test_the_stopped_job_does_not_halt_the_queue(self):
        # The text of startRun, up to the next documented function.
        run = APP[APP.index('private func startRun'):APP.index('/// Start the Python worker')]
        # The stopped job is queued for review.
        self.assertIn('stoppedReviews.append(StoppedReview(job: job, items: unagreedItems))', run)
        # The review counter is increased.
        self.assertIn('reviews += 1', run)
        # Between that append and the end of the active job there must be no "break" that would end the queue.
        self.assertNotIn('break', run.split('stoppedReviews.append')[1].split('activeJob = nil')[0])

    # Scenario: read the settings keys. A failure means a new setting reuses an old key, or an old setting key was
    # removed (which would lose the owner's saved preference).
    def test_the_new_settings_use_their_own_keys_and_every_old_key_is_kept(self):
        # The new loss-choice key is defined in the loss notice file.
        self.assertIn('static let choiceKey = "cosmeticLossChoice"', (ROOT / 'src/apple/LossNotice.swift').read_text())
        # The new speaker-fallback key is defined in the companion plans file.
        self.assertIn('static let key = "alacSpeakerFallback"', (ROOT / 'src/apple/CompanionPlans.swift').read_text())
        # These older keys must remain in the app so saved preferences still apply.
        for key in ('trashSourceAfterExportByDefault', 'keepDataSidecar', 'preferredAACEncoder', 'fdkAACVBRMode',
                    'protectUncheckedAuroTracks', 'keepSubtitlesByDefault', 'createCEA608ByDefault',
                    'createCEA708ByDefault'):
            # The quoted key must still appear.
            self.assertIn(f'"{key}"', APP)

    # Scenario: read the FLAC option rules. A failure means FLAC is offered for MOV (which cannot hold it), or the
    # reason shown for the greyed-out option is lost.
    def test_flac_is_offered_for_mkv_and_mp4_and_never_for_mov(self):
        # FLAC is allowed only for MKV and MP4.
        self.assertIn('((format == "MKV" || format == "MP4") && addFLAC, "flac")', APP)
        # The reason moved into the option rules (#388); the panel still shows the row for MOV, greyed, through them.
        self.assertIn('Not available in MOV: MOV cannot hold FLAC.', (ROOT / 'src/apple/OptionApplicability.swift').read_text())
        # The panel's FLAC row is declared through the option rules.
        self.assertIn('option(OptionText.flac, \\.addFLAC, .flac,', APP)


# Run the tests when this file is executed directly.
if __name__ == '__main__':
    # Start the unittest runner.
    unittest.main()
