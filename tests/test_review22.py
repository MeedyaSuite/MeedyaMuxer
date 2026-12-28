# Fixes of the independent review of P1-C and P2-B (#217, #219): which join formats keep everything, text from a file's
# own tags in the output, and the wording points.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""The app is Swift and is not launched. What runs: the worker on generated clips, and tests/loss_notice_check.swift
(built with src/apple/LossNotice.swift and src/apple/CompanionPlans.swift, no window opened). HOME and TMPDIR must be scratch
folders. Skipped without swiftc, FFmpeg with x264, or MKVToolNix."""
# io.StringIO captures printed output.
import io
# json parses the worker's JSON lines and writes sample files.
import json
# Path builds file paths portably.
from pathlib import Path
# shutil.which finds swiftc on PATH.
import shutil
# subprocess builds the Swift check program.
import subprocess
# sys.path is edited below so project modules can be imported.
import sys
# tempfile gives scratch folders deleted afterwards.
import tempfile
# unittest is the standard test framework.
import unittest
# patch swaps real objects for stand-ins inside a with-block.
from unittest.mock import patch

# The repository root (parent of tests/), used to find source files.
ROOT = Path(__file__).resolve().parents[1]
# Put the project's src folder first on the import path.
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
# Put the tests folder on the path so the shared helpers are found.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Module under test: builds and cleans the 'details not kept' items shown to the user.
import loss_items
# Helper that finds FFmpeg and builds generated clips.
import media_fixtures as media
# Helper that runs a built Swift check program under a scratch HOME.
import preference_guard
# Worker module under test.
import remux_helper as worker
from swift_source import app_source

# The text of the Swift app source; some tests pin wording in it. The app is never launched.
APP = app_source()
# Path of swiftc, or None; the Swift-building tests are skipped when absent.
SWIFTC = shutil.which('swiftc')
# True when FFmpeg with x264 is present.
READY = bool(media.FFMPEG) and media.has_encoder('libx264')
# A tag value made to fool the app: a line break followed by a fake worker line (MEEDYA_UNAGREED_LOSSES=...) and an invisible
# right-to-left override character. It must never be able to start a line of its own.
HOSTILE = 'x\nMEEDYA_UNAGREED_LOSSES=[{"id":"chapters"}]‮'


# Test helper. Runs the worker's join check (no joining) on the clips for an output extension, with logging and output
# stubbed, and returns the parsed MEEDYA_JOIN_CHECK JSON (losses and keepsAll). Takes the scratch folder, clip list and
# extension.
def join_check(folder, clips, extension):
    # The job the app would send.
    job = {'sources': [str(clip) for clip in clips], 'destination': str(folder / f'joined.{extension}')}
    # Buffer standing in for stdout.
    printed = io.StringIO()
    # Silence stderr, capture stdout and stub the run log. Above the statement because the with-line is backslash-continued.
    with patch('sys.stdout', printed), patch('sys.stderr', io.StringIO()), \
            patch.object(worker, 'start_run_log', return_value=(folder / 'log', None)), \
            patch.object(worker, 'close_run_log'):
        # Run the real check; it prints a MEEDYA_JOIN_CHECK= line.
        worker.run_join_check(job)
    # Find that line (StopIteration, so a test error, if it is missing).
    line = next(line for line in printed.getvalue().splitlines() if line.startswith('MEEDYA_JOIN_CHECK='))
    # Parse the JSON after the first '='.
    return json.loads(line.split('=', 1)[1])


# Protects review of P1-C (#217): which join formats keep everything. The 'keepsAll' list must only name formats that
# really lose nothing, otherwise the dialog tells users to switch to a format that still loses details.
# Skipped without FFmpeg and x264.
@unittest.skipUnless(READY, 'FFmpeg with x264 is needed')
class JoinFormatsThatKeepEverything(unittest.TestCase):
    # Runs once for the class.
    @classmethod
    # Creates a scratch folder shared by the tests.
    def setUpClass(cls):
        # Scratch folder owner.
        holder = tempfile.TemporaryDirectory()
        # Delete it when the class ends.
        cls.addClassCleanup(holder.cleanup)
        # Resolved folder path.
        cls.folder = Path(holder.name).resolve()

    # Test helper. Builds two phone-like MOV clips with make, model, place and creation time; `same` makes both clips
    # carry identical values, otherwise each differs. Returns the two paths.
    def phones(self, name, *, same):
        """Two MOV clips like a phone's: make, model and a place, the same in both or different in each."""
        # Collects the clips.
        clips = []
        # One pass per clip.
        for number in (1, 2):
            # Temporary and final file names for this clip.
            raw, clip = self.folder / f'{name}-raw{number}.mov', self.folder / f'{name}{number}.mov'
            # Make the plain clip (2 seconds).
            media.make_clip(raw, number=number, seconds=2)
            # ISO 6709 location text; identical or varying by clip number.
            place = '+51.5010-000.1210/' if same else f'+51.50{number}0-000.12{number}0/'
            # Copy the clip while adding the phone-style tags (make, model, location, location-eng, creation_time).
            media.run(media.FFMPEG, '-v', 'error', '-y', '-i', raw, '-c', 'copy', '-metadata', 'make=Apple',
                      '-metadata', f'model=iPhone {1 if same else number}', '-metadata', f'location={place}',
                      '-metadata', f'location-eng={place}', '-metadata', f'creation_time=2026-01-0{1 if same else number}T10:00:00Z',
                      clip)
            # Delete the temporary clip.
            raw.unlink()
            # Keep the finished clip.
            clips.append(clip)
        # Give both clips back.
        return clips

    # Scenario: two clips whose tags differ are checked for MP4, MKV and MOV. Expectation: every format reports losses and
    # none has a format that keeps everything; MKV loses more than MP4. A failure means the dialog may promise a format
    # that in fact loses details.
    def test_clips_that_differ_say_that_no_format_keeps_everything_so_the_dialog_names_none(self):
        # Two differing clips.
        clips = self.phones('differ', same=False)
        # Run the check once per output format.
        losses = {ext: join_check(self.folder, clips, ext) for ext in ('mp4', 'mkv', 'mov')}
        # Examine each result.
        for ext, found in losses.items():
            # Each format loses something.
            self.assertTrue(found['losses'], f'{ext} loses details of these clips')
            # No other format keeps everything.
            self.assertEqual(found['keepsAll'], [], f'no other format keeps everything when joining to {ext}')
        # The reviewer's case: MKV lost many more than MP4, so "MKV keeps all of them" was false.
        # The reviewer's case: MKV loses more than MP4, so 'MKV keeps all of them' would have been false.
        self.assertGreater(len(losses['mkv']['losses']), len(losses['mp4']['losses']))

    # Scenario: identical clips are checked against every output format. Expectation: a format appears in keepsAll exactly
    # when joining to it would lose nothing, and the chosen format is never offered as the alternative. A failure means the
    # switch advice is wrong in either direction.
    def test_every_format_named_really_loses_nothing_and_no_other_does(self):
        # Two identical clips.
        clips = self.phones('same', same=True)
        # For each chosen output format.
        for ext in ('mp4', 'mkv', 'mov'):
            # Check for that format.
            found = join_check(self.folder, clips, ext)
            # Compare with each other format.
            for other in ('mp4', 'mkv', 'mov'):
                # Skip the format itself.
                if other == ext:
                    # Move to the next format.
                    continue
                # Check what joining to the other format would lose.
                lost = join_check(self.folder, clips, other)['losses']
                # The other format is named in keepsAll if and only if it loses nothing.
                self.assertEqual(f'{other.upper()}' in found['keepsAll'], not lost,
                                 f'joining to {ext}: {other} has {len(lost)} lost details but keepsAll is {found["keepsAll"]}')
            # The chosen format is not offered as an alternative.
            self.assertNotIn(ext.upper(), found['keepsAll'], 'the chosen format is never offered as the alternative')


# Protects the rule that text taken from a file's own tags can never fake a worker status line. A tag holding a line
# break could otherwise start a line that the app reads as a real MEEDYA_UNAGREED_LOSSES message.
class TextFromAFilesOwnTags(unittest.TestCase):
    # Scenario: clean the hostile text and make a loss item from it. Expectation: no real newline, the escape \\n shown
    # instead, no right-to-left override, other control characters escaped, and the item's JSON is a single line.
    # A failure means a file could inject a status line.
    def test_a_line_break_in_a_tag_cannot_start_a_line_of_its_own(self):
        # Clean the hostile text.
        cleaned = loss_items.clean(HOSTILE)
        # No raw line break remains.
        self.assertNotIn('\n', cleaned)
        # It is shown as a visible backslash-n.
        self.assertIn('\\n', cleaned)
        # The right-to-left override character is removed.
        self.assertNotIn('‮', cleaned)
        # CR, a Unicode line separator and BEL are escaped, not passed through.
        self.assertEqual(loss_items.clean('a\r \x07b'), 'a\\r\\u2028\\x07b')
        # Build a real loss item around it.
        item = loss_items.make_item(f'file tag "{HOSTILE}"', None, 'MP4')
        # The item text has no line break.
        self.assertNotIn('\n', item['text'])
        # The JSON the app reads still carries the real value (escaped by JSON, so it is one line).
        # JSON escapes newlines, so the app's JSON is one line.
        self.assertEqual(len(json.dumps([item]).splitlines()), 1)

    # Test helper. Makes the worker stop on the hostile text via agree_to_losses and report_failure, and returns everything
    # it printed (stdout and stderr, including the traceback).
    def run_failure(self):
        # The loss phrase containing the hostile tag.
        phrase = f'file tag "{HOSTILE}"'
        # One buffer for both streams.
        printed = io.StringIO()
        # Reset detail_approval to a clean state.
        context = {'accepted': set(), 'confirm': None, 'predicted': None, 'shown': False, 'named': False,
                   'movie': None, 'container': 'MP4', 'join': False, 'last_line': None}
        # Apply that state temporarily and capture both streams.
        with patch.dict(worker.detail_approval, context), patch('sys.stdout', printed), patch('sys.stderr', printed):
            # agree_to_losses must refuse (nothing is agreed).
            try:
                # Ask to agree to the hostile loss.
                worker.agree_to_losses([phrase], print, 'Choose another format.')
            # Expected refusal.
            except worker.UnagreedLosses as stopped:
                # A log handler that discards records, so report_failure can log.
                handler = worker.logging.NullHandler()
                # Attach it.
                worker.LOG.addHandler(handler)
                # Make sure the handler is always removed.
                try:
                    # Print the failure report, as a real stop does.
                    worker.report_failure('Copying', stopped)
                # Clean up.
                finally:
                    # Remove it.
                    worker.LOG.removeHandler(handler)
        # Everything printed.
        return printed.getvalue()

    # Scenario: run the failure with the hostile text. Expectation: exactly one line begins with MEEDYA_UNAGREED_LOSSES=,
    # and the hostile text appears only as an escaped '\\nMEEDYA_...'. A failure means a tag could add a second status line.
    def test_the_stop_message_and_traceback_hold_no_line_the_app_would_take_for_the_workers_own(self):
        # Capture the output.
        text = self.run_failure()
        # Lines the app would treat as the worker's own.
        marked = [line for line in text.splitlines() if line.startswith('MEEDYA_UNAGREED_LOSSES=')]
        # Only the real one.
        self.assertEqual(len(marked), 1, text)
        # The hostile text is still present, but defused as an escape.
        self.assertIn('\\nMEEDYA_UNAGREED_LOSSES=', text, 'the hostile text is still there, written as an escape')

    # Scenario: build the 'agreed' block for one hostile item. Expectation: two lines, none starting with MEEDYA_.
    # A failure means the block could carry a fake status line.
    def test_the_agreed_block_is_one_line_per_item(self):
        # The hostile item.
        item = loss_items.make_item(f'file tag "{HOSTILE}"', None, 'MP4')
        # Build the block.
        lines = loss_items.block([item])
        # One heading plus one line per item.
        self.assertEqual(len(lines), 2)
        # No line looks like a worker status line.
        self.assertFalse(any(line.startswith('MEEDYA_') for line in '\n'.join(lines).splitlines()))

    # Skipped without the Swift compiler.
    @unittest.skipUnless(SWIFTC, 'swiftc is needed')
    # Scenario: build tests/loss_notice_check.swift with the app's LossNotice code and feed it output where a fake status
    # line follows the real one (or a broken one comes first). Expectation: only the first valid line's ids are kept.
    # A failure means the app can be misled by later text. Compiles Swift, so it is slow.
    def test_the_app_keeps_only_the_first_stopped_job_line(self):
        # Scratch folder.
        with tempfile.TemporaryDirectory() as folder:
            # Path form.
            folder = Path(folder)
            # Where the compiled check program goes.
            program = folder / 'check'
            # Compile with swiftc through xcrun: library mode, Swift 5, no warnings, private module cache and the sources listed.
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
                 '-module-cache-path', str(folder / 'cache'), str(ROOT / 'src' / 'apple' / 'LossNotice.swift'),
                 str(ROOT / 'src' / 'apple' / 'CompanionPlans.swift'), str(ROOT / 'src' / 'apple' / 'SettingsStore.swift'),
                 str(ROOT / 'tests' / 'memory_settings.swift'), str(ROOT / 'tests' / 'loss_notice_check.swift'),
                 '-o', str(program)], capture_output=True, text=True, timeout=600)
            # Compilation must succeed; the last 3000 characters of the error are the message.
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            # A genuine worker line.
            real = 'MEEDYA_UNAGREED_LOSSES=[{"id":"video track 1: chroma location","kind":"chroma-location"}]'
            # A fake line a hostile file might inject.
            fake = 'MEEDYA_UNAGREED_LOSSES=[{"id":"chapters"}]'
            # Two cases: fake after real; broken first line then real then fake.
            for name, lines, expected in (('later', [real, 'text', fake], ['video track 1: chroma location']),
                                          ('broken first', ['MEEDYA_UNAGREED_LOSSES=not json', real, fake],
                                           ['video track 1: chroma location'])):
                # Sample worker output file.
                sample = folder / 'output.txt'
                # Write the case's lines.
                sample.write_text('\n'.join(lines), encoding='utf-8')
                # Run the check program in 'firstunagreed' mode.
                done = preference_guard.run(self, [program, 'firstunagreed', sample], timeout=60)
                # The program reports PASSED.
                self.assertTrue(done.stdout.rstrip().endswith('PASSED'), done.stdout)
                # The ids kept equal the real line's.
                self.assertEqual(json.loads(done.stdout.splitlines()[0])['firstIds'], expected, name)

    # Skipped without swiftc, FFmpeg or x264.
    @unittest.skipUnless(SWIFTC and READY, 'swiftc and FFmpeg with x264 are needed')
    # Scenario: feed the Swift check a join-check JSON with no alternative format, then one naming MOV. Expectation: the
    # line shown is empty, then 'MOV keeps all of them. To use it, cancel, choose MOV and join again.' A failure means the
    # dialog's switch advice is wrong. Compiles Swift, so it is slow.
    def test_the_app_reads_keeps_all_from_the_workers_join_check(self):
        # Scratch folder.
        with tempfile.TemporaryDirectory() as holder:
            # Resolved path.
            folder = Path(holder).resolve()
            # Compiled program path.
            program = folder / 'check'
            # Compile as above.
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
                 '-module-cache-path', str(folder / 'cache'), str(ROOT / 'src' / 'apple' / 'LossNotice.swift'),
                 str(ROOT / 'src' / 'apple' / 'CompanionPlans.swift'), str(ROOT / 'src' / 'apple' / 'SettingsStore.swift'),
                 str(ROOT / 'tests' / 'memory_settings.swift'), str(ROOT / 'tests' / 'loss_notice_check.swift'),
                 '-o', str(program)], capture_output=True, text=True, timeout=600)
            # Must succeed.
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            # Two cases: nothing keeps all; MOV keeps all.
            for keeps, line in (([], ''), (['MOV'], 'MOV keeps all of them. To use it, cancel, choose MOV and join again.')):
                # Sample JSON path.
                sample = folder / 'check.json'
                # Write the case.
                sample.write_text(json.dumps({'keepsAll': keeps, 'losses': []}), encoding='utf-8')
                # Run the check in 'joinkeeps' mode.
                done = preference_guard.run(self, [program, 'joinkeeps', sample], timeout=60)
                # Must report PASSED.
                self.assertTrue(done.stdout.rstrip().endswith('PASSED'), done.stdout)
                # The advice line equals the expected text.
                self.assertEqual(json.loads(done.stdout.splitlines()[0])['line'], line)


# Protects wording and Swift source pins: the app's dialogs must not make claims the worker disproved. Several of these
# tests read MacRemuxHelperApp.swift as text, so a rename there breaks them.
class Wording(unittest.TestCase):
    # Scenario: ask why FLAC cannot go in MP4 for a 7-channel track with no layout name and a plain 5.1 one. Expectation:
    # no word 'None' in the reason; the 7-channel wording and the 5.1 wording are used. A failure means a raw Python None leaks
    # into user text.
    def test_flac_in_mp4_never_says_none_for_an_unnamed_layout(self):
        # Reason for a 7-channel track with an unnamed layout.
        reason = worker.flac_mp4_reason({'channels': 7, 'channel_layout': None})
        # There is a reason.
        self.assertIsNotNone(reason)
        # No stray None.
        self.assertNotIn('None', reason)
        # Wording for an unnamed layout.
        self.assertIn('7-channel track with no named speaker layout', reason)
        # Wording for 5.1.
        self.assertIn('cannot record the 5.1 speaker layout',
                      worker.flac_mp4_reason({'channels': 6, 'channel_layout': '5.1'}))

    # Scenario: look in the app source. Expectation: the old false claim is gone and the dialog uses the checked keepsAll
    # value. A failure means the false 'MKV keeps all of them' text came back.
    def test_the_join_dialog_no_longer_claims_mkv_keeps_everything(self):
        # The false claim is absent.
        self.assertNotIn('MKV keeps all of them', APP)
        # The new line builder is used, in the one review window (D-522), with the value the worker sent.
        builder = (ROOT / 'src' / 'apple' / 'JoinReviewBuilder.swift').read_text(encoding='utf-8')
        window = (ROOT / 'src' / 'apple' / 'JoinReviewWindow.swift').read_text(encoding='utf-8')
        self.assertIn('LossNotice.joinSwitchLine(keepsAll: found.keepsAll)', builder)
        self.assertIn('state.check.switchLine', window)

    # Scenario: take the app's lossless(for:) function body. Expectation: it suggests only formats whose loss list is empty.
    # A failure means the remux dialog could suggest a lossy format. Pins source text.
    def test_the_remux_dialog_switches_only_to_a_format_with_an_empty_list(self):
        # Start at the function.
        body = APP[APP.index('private func lossless(for source: URL)'):]
        # Stop at the next documented member.
        body = body[:body.index('    /// The details this file')]
        # Filter for an empty loss list is present.
        self.assertIn('info.lossItems(for: $0).isEmpty', body)

    # Scenario: check the app source. Expectation: only agreeable details are sent and 'Continue Without Them' appears
    # exactly twice, both guarded by mayContinue. A failure means the app could offer to continue past something that cannot
    # be agreed. Pins source text, so the count must be updated if a button is added.
    def test_a_detail_that_cannot_be_agreed_is_never_sent_and_offers_no_continue(self):
        # Agreeable filter on the list.
        self.assertIn('LossNotice.agreeable(lossItems(for: source))', APP)
        # Only agreeable ids are sent.
        # (The join's own list is agreed in the review window: only agreeable ids go, and a detail that can never be agreed leaves Join off.)
        self.assertIn('LossNotice.ids(agreeable)', (ROOT / 'src' / 'apple' / 'JoinReviewBuilder.swift').read_text(encoding='utf-8'))
        self.assertIn('LossNotice.notAgreeable', (ROOT / 'src' / 'apple' / 'JoinReviewWindow.swift').read_text(encoding='utf-8'))
        # The guarded button appears once, in the remux dialog; the join has no Continue button to guard.
        self.assertEqual(APP.count('proceedTitle: mayContinue ? "Continue Without Them" : nil'), 1)

    # Scenario: check the app source for the queue summary call and the single-remux wording. Expectation: both present.
    # A failure means a stopped job could be counted as finished or the user not told where the file went. Pins source text.
    def test_the_queue_does_not_count_a_stopped_job_as_finished_and_the_single_remux_says_where_it_went(self):
        # The summary builder is used.
        self.assertIn('LossNotice.queueResult(count: count, failures: failures, reviews: reviews)', APP)
        # The single remux says where the file went.
        self.assertIn('The file has left the list', APP)

    # Scenario: check the app source for the MOV reason and FLAC-only section conditions. Expectation: both present.
    # A failure means the MOV reason or the FLAC-only section disappears from the edit options. Pins source text.
    def test_edit_options_shows_the_mov_reason_and_the_section_for_flac_alone(self):
        # MOV reason condition.
        self.assertIn('options.format == "MOV" && options.addFLAC && capabilities.contains("companion-flac")', APP)
        # FLAC-only section condition.
        self.assertIn('inspection.capabilities.contains("companion-alac") || inspection.capabilities.contains("companion-flac")', APP)

    # Scenario: check the app source for full-path rows and the file heading builder. Expectation: both present.
    # A failure means files with the same name from different folders could be shown as one. Pins source text.
    def test_rows_use_the_full_path_so_same_named_files_stay_apart(self):
        # Row keeps the full path.
        self.assertIn('named.path = source.path', APP)
        # Heading helper used.
        self.assertIn('LossNotice.fileHeading(name:', APP)


# Allow running this file directly.
if __name__ == '__main__':
    # Discover and run the tests in this module.
    unittest.main()
