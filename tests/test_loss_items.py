# P1-A of the loss notice (#217, #218, D-113, D-114): loss items in the worker, exact predictions, approval by ids.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated files only (real FFmpeg and MKVToolNix). HOME and TMPDIR must be scratch folders when this runs."""
# io.StringIO captures printed output so the tests can read what the worker said.
import io
# json parses the report lines the worker prints (MEEDYA_UNAGREED_LOSSES= and MEEDYA_JOIN_CHECK=).
import json
# Path: object-style file paths that work from any current folder.
from pathlib import Path
# shutil.which finds mkvmerge and mkvpropedit on PATH.
import shutil
# subprocess: imported but not used below.
import subprocess
# sys: edits the import search path.
import sys
# tempfile: scratch folders.
import tempfile
# unittest: the standard test framework.
import unittest
# patch replaces functions or streams with stand-ins for the length of a with-block.
from unittest.mock import patch

# Put src/ on the import path so the worker modules load without installing anything.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
# Put tests/ on the path for the shared media helper.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Module that compares before and after streams and reports what a copy would lose.
import inventory
# Module that turns loss phrases into structured items (kind, severity, wording).
import loss_items
# Module describing Matroska structures that a copy can drop.
import matroska_keep
# Helper that finds FFmpeg and makes small clips.
import media_fixtures as media
# The main worker module.
import remux_helper as worker

# True only when FFmpeg with x264 and x265 and the MKVToolNix tools are all present.
READY = bool(media.FFMPEG and media.has_encoder('libx265') and media.has_encoder('libx264')
             and shutil.which('mkvmerge') and shutil.which('mkvpropedit'))
# The id (the exact phrase) of the chroma-location loss item, used by many tests below.
CHROMA = 'video track 1: chroma location'


# Protects the loss-item table: every kind of loss has a severity, a wording and a prediction rule, and every
# phrase the checks can produce maps to a known kind. A failure means a loss could reach the owner unclassified or
# with the wrong severity, so the approval notice would mislead.
class Table(unittest.TestCase):
    """The severity table of design 1.2, the wording, and the coverage of every phrase the checks can produce."""

    # Build a list of sample loss phrases by running the real check functions on made-up before and after streams,
    # then adding a few phrases that come from other places. Returns a list of text phrases.
    def samples(self):
        # A video stream with four properties.
        before = {'codec_type': 'video', 'field_order': 'tt', 'chroma_location': 'topleft', 'closed_captions': 1,
                  'film_grain': 1}
        # What the same video would lose when each property is reset.
        video = inventory.stream_losses(before, {'codec_type': 'video', 'field_order': 'progressive',
                                                 'chroma_location': 'left', 'closed_captions': 0, 'film_grain': 0})
        # An audio stream that loses its start delay.
        audio = inventory.stream_losses({'codec_type': 'audio', 'initial_padding': 2000, 'sample_rate': 48000,
                                         'codec_name': 'aac'}, {'codec_type': 'audio', 'initial_padding': 0})
        # Language and title names that disappear.
        names = inventory.name_losses({'tags': {'language': 'fra', 'title': 'Doublage'}}, {'tags': {}},
                                      lambda item: item.get('tags', {}))
        # File-level losses (three programmes dropped).
        file_level = inventory.file_losses({'format': {'nb_programs': 3}}, {})
        # Losses in the video's own units (an MD5 differs and a set loses a member).
        units = inventory.unit_losses(('MD5=1', {'a', 'b'}), ('MD5=2', {'a'}))
        # Per-stream pairs for the overall loss function.
        pairs = [(before, {'codec_type': 'video'}, 1)]
        # File tags and chapters that disappear.
        tags = inventory.losses(pairs, {'format': {'tags': {'comment': 'x'}}, 'chapters': [1]},
                                {'format': {'tags': {}}, 'chapters': []}, lambda item: item.get('tags', {}))
        # Prefix per-stream phrases with their track, then append the other kinds and some hand-written phrases.
        return [f'video track 1: {item}' for item in [*video, *audio, *names]] + [
            *file_level, *[f'video track 1: {item}' for item in units], *tags,
            'time code track 6: reel name (A001C003)', 'time code track 6: encoder_version',
            'the language of audio track 2', 'the regional language of audio track 2', 'default flag on track 3',
            '2 video track(s) of the first clip became 1 in the joined file', worker.TEXT_STYLING,
            worker.UNREADABLE_DETAILS, 'Recording place']

    # Scenario: compare the kinds and the prediction table. A failure means a kind has no rule (or a rule has no
    # kind), or an answer is not one of the two allowed, or a reason is blank.
    def test_every_kind_has_a_prediction_rule_or_an_explicit_cannot_be_predicted_entry(self):
        # The two tables must name exactly the same kinds.
        self.assertEqual(set(loss_items.KINDS), set(loss_items.PREDICTION))
        # Check each rule.
        for kind, (answer, reason) in loss_items.PREDICTION.items():
            # The answer must be one of two known values.
            self.assertIn(answer, ('predicted', 'cannot be predicted'), kind)
            # A reason must be written down.
            self.assertTrue(reason, kind)

    # Scenario: turn every sample phrase into an item. A failure means a phrase falls into the catch-all kind "other"
    # (unclassified) or one of the expected kinds is never produced.
    def test_every_phrase_the_checks_can_produce_becomes_an_item_of_a_covered_kind(self):
        # Kinds seen so far.
        kinds = set()
        # Check each phrase.
        for phrase in self.samples():
            # Build the item.
            item = loss_items.make_item(phrase)
            # Its kind must have a prediction rule.
            self.assertIn(item['kind'], loss_items.PREDICTION, phrase)
            # It must not be the unclassified kind.
            self.assertNotEqual(item['kind'], 'other', phrase)
            # Remember the kind.
            kinds.add(item['kind'])
        # These nineteen kinds must all appear among the samples.
        for expected in ('field-order', 'chroma-location', 'sound-start-delay', 'captions-flag', 'film-grain-flag',
                         'language', 'title', 'file-tag', 'chapters', 'programmes', 'video-units', 'reel-name',
                         'timecode-tag', 'language-region', 'track-flag', 'video-track-count', 'subtitle-styling',
                         'unreadable', 'recording-detail'):
            # Each expected kind must be present.
            self.assertIn(expected, kinds)

    # Scenario: build an item from each Matroska structure word. A failure means a new Matroska structure was added
    # to the keep list without a loss kind.
    def test_the_matroska_words_are_covered_too(self):
        # Every word the Matroska module can use.
        for word in matroska_keep.WORDS.values():
            # It must become the matroska-structure kind.
            self.assertEqual(loss_items.make_item(f'{word} of track 2')['kind'], 'matroska-structure')

    # Scenario: compare severities with the written design table. A failure means a loss is shown as more or less
    # serious than designed (for example an unrecoverable loss shown as cosmetic).
    def test_every_severity_is_as_the_design_table_says(self):
        # The designed severity of each kind.
        wanted = {'title': 'cosmetic', 'language-region': 'cosmetic', 'language': 'playback',
                  'chroma-location': 'playback', 'field-order': 'playback', 'sound-start-delay': 'playback',
                  'captions-flag': 'playback', 'film-grain-flag': 'playback', 'file-tag': 'cosmetic',
                  'chapters': 'playback', 'programmes': 'playback', 'subtitle-styling': 'playback',
                  'reel-name': 'unrecoverable', 'timecode-tag': 'unrecoverable', 'recording-detail': 'unrecoverable',
                  'matroska-structure': 'unrecoverable', 'unreadable': 'unrecoverable'}
        # Severity seen for each kind in the sample items.
        seen = {}
        # Build items from the samples.
        for phrase in self.samples():
            # One item.
            item = loss_items.make_item(phrase)
            # Remember its severity under its kind.
            seen[item['kind']] = item['severity']
        # Compare with the design.
        for kind, severity in wanted.items():
            # The table itself must agree.
            self.assertEqual(KINDS_SEVERITY(kind), severity, kind)
            # And so must the item, when the samples include that kind.
            if kind in seen:
                self.assertEqual(seen[kind], severity, kind)

    # Scenario: build one fully described item from a probe-style description. A failure means a field the app reads
    # is missing or the wording given to the owner changed.
    def test_an_item_carries_every_field_and_the_words_of_the_design(self):
        # One HEVC 4K video stream whose chroma location is top-left.
        movie = {'streams': [{'index': 0, 'codec_type': 'video', 'codec_name': 'hevc', 'width': 3840, 'height': 2160,
                              'chroma_location': 'topleft'}]}
        # Build the item for an MP4 copy of Trailer.mkv.
        item = loss_items.make_item(CHROMA, movie, 'MP4', 'Trailer.mkv')
        # Exactly these eleven fields, no more and no fewer.
        self.assertEqual(set(item), {'id', 'file', 'scope', 'track', 'trackLabel', 'kind', 'detail', 'value', 'effect',
                                     'severity', 'text'})
        # The id is the phrase, the scope is one track, and it is track 1.
        self.assertEqual((item['id'], item['scope'], item['track']), (CHROMA, 'track', 1))
        # The label tells the owner which track, the codec and the picture size.
        self.assertEqual(item['trackLabel'], 'Video track 1 · HEVC 3840×2160')
        # The plain-English name of the property.
        self.assertEqual(item['detail'], 'Colour sample position (chroma location)')
        # The value is shown with a hyphen.
        self.assertEqual(item['value'], 'top-left')
        # The effect says what players will do instead.
        self.assertIn('Players will assume "left"', item['effect'])
        # The text carries the severity label.
        self.assertIn('[Affects playback or quality]', item['text'])

    # Scenario: build items from four phrases (one duplicate in different wording). A failure means unrecoverable
    # losses are not listed first, duplicates are not merged, or the id drops more than its last bracket.
    def test_items_are_sorted_cannot_be_recovered_first_and_ids_lose_only_the_last_bracket(self):
        # Four phrases: a file tag, a chroma phrase, a recording place and the chroma phrase with its detail bracket.
        items = loss_items.items_from_phrases(['file tag comment', CHROMA, 'Recording place',
                                               'video track 1: chroma location (topleft became left)'])
        # Order: unrecoverable, then playback, then cosmetic.
        self.assertEqual([item['severity'] for item in items], ['unrecoverable', 'playback', 'cosmetic'])
        # The two chroma phrases merged into one item.
        self.assertEqual(len(items), 3)
        # Only the last bracket is removed; here the brackets belong to the title, so the name is unchanged.
        self.assertEqual(loss_items.predicted_name('audio track 2: title (a (b))'), 'audio track 2: title (a (b))')
        # The trailing detail bracket is removed, leaving the id.
        self.assertEqual(loss_items.predicted_name('video track 1: chroma location (x became y)'), CHROMA)

    # Scenario: build the run-log block. A failure means the log does not list every agreed item, or the header
    # count is wrong, or an empty list still prints a block.
    def test_the_run_log_block_names_every_item(self):
        # Two items.
        items = loss_items.items_from_phrases([CHROMA, 'file tag comment'])
        # The log lines.
        lines = loss_items.block(items)
        # The header states the count.
        self.assertEqual(lines[0], 'Details this copy will not keep, agreed before it started (2):')
        # Then one dash line per item.
        self.assertEqual(lines[1:], [f'- {item["text"]}' for item in items])
        # No items, no block.
        self.assertEqual(loss_items.block([]), [])

    # Scenario: an MP4 holds the title as its "name" entry. A failure means a title that survived is reported lost,
    # or a changed one is not reported.
    def test_a_title_is_not_lost_when_mp4_holds_it_as_its_name_entry(self):
        # Read the tags dictionary from a stream description.
        tags = lambda item: item.get('tags', {})
        # Same value under "name": nothing lost.
        self.assertEqual(inventory.name_losses({'tags': {'title': 'English'}}, {'tags': {'name': 'English'}}, tags), [])
        # A different value under "name": the title is lost.
        self.assertEqual(inventory.name_losses({'tags': {'title': 'English'}}, {'tags': {'name': 'Other'}}, tags),
                         ['title (English)'])


# Return the designed severity of a loss kind (the second part of its entry in the KINDS table).
def KINDS_SEVERITY(kind):
    # KINDS maps a kind to a tuple whose second element is the severity.
    return loss_items.KINDS[kind][1]


# Encode a 2-second generated clip (320x240 test picture, 48 kHz sine sound) as HEVC video and AAC sound.
# path: output file; extra: further FFmpeg arguments such as metadata or encoder settings.
def encode_hevc(path, *extra):
    # Two generated sources, HEVC and AAC encoders, yuv420p pixels for wide compatibility; * unpacks extra.
    media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x240:r=25:d=2',
              '-f', 'lavfi', '-i', 'sine=d=2:sample_rate=48000', '-c:v', 'libx265', '-pix_fmt', 'yuv420p',
              '-c:a', 'aac', *extra, path)


# Protects the end-to-end behaviour on real generated files: false alarms are gone, real losses are predicted and
# shown, approvals are checked by id, and an unshown loss stops the job with nothing saved (#217, #218). Skipped
# without FFmpeg (x264 and x265) and MKVToolNix.
@unittest.skipUnless(READY, 'FFmpeg with x264 and x265, and MKVToolNix, are needed')
class OnGeneratedFiles(unittest.TestCase):
    # Build the three case files once for the whole class.
    @classmethod
    def setUpClass(cls):
        # Scratch folder object that cleans itself up.
        holder = tempfile.TemporaryDirectory()
        # Register the cleanup for when the class finishes.
        cls.addClassCleanup(holder.cleanup)
        # Path of the scratch folder.
        cls.folder = Path(holder.name)
        # Metadata arguments: a video title, an audio title and an audio language.
        titles = ('-metadata:s:v:0', 'title=Main picture', '-metadata:s:a:0', 'title=English stereo',
                  '-metadata:s:a:0', 'language=eng')
        # Case A: a titled MKV whose HEVC states its chroma location itself, as does the wrapper.
        cls.case_a = cls.folder / 'a.mkv'
        # chromaloc=2 makes x265 write the chroma location into the video itself.
        encode_hevc(cls.case_a, '-x265-params', 'log-level=none:chromaloc=2', *titles)
        # Case B: the wrapper says top-left and the video says nothing. Case C: the wrapper says left.
        cls.case_b, cls.case_c = cls.folder / 'b.mkv', cls.folder / 'c.mkv'
        # Same recipe for both; only the vertical siting value differs (1 is top-left, 0 is left).
        for target, vertical in ((cls.case_b, '1'), (cls.case_c, '0')):
            # Encode without chroma information in the video itself.
            encode_hevc(target, '-x265-params', 'log-level=none')
            # Set the Matroska chroma siting flags in the wrapper only.
            media.run('mkvpropedit', target, '--edit', 'track:v1', '--set', 'chroma-siting-horizontal=1',
                      '--set', f'chroma-siting-vertical={vertical}')
        # A second copy of case B, to join with the first.
        cls.second_b = cls.folder / 'b2.mkv'
        # Copy the bytes.
        cls.second_b.write_bytes(cls.case_b.read_bytes())
        # A second copy of case A.
        cls.second_a = cls.folder / 'a2.mkv'
        # Copy the bytes.
        cls.second_a.write_bytes(cls.case_a.read_bytes())

    # Scenario: probe each case. A failure means the fixture files are not the three situations the other tests rely
    # on (video and wrapper both say, wrapper only, video silent but wrapper says left).
    def test_the_fixtures_are_the_three_cases_of_the_design(self):
        # Return (chroma location as probed, chroma location the video itself states).
        def states(path):
            # First stream is the video.
            video = worker.probe(path)['streams'][0]
            # The pair of answers.
            return video['chroma_location'], worker.video_own_chroma(path, video)
        # Case A: both say top-left.
        self.assertEqual(states(self.case_a), ('topleft', 'topleft'))
        # Case B: the wrapper says top-left, the video says left (its default).
        self.assertEqual(states(self.case_b), ('topleft', 'left'))
        # Case C: both say left.
        self.assertEqual(states(self.case_c), ('left', 'left'))

    # Inspect a file the way the app does when it is added to the queue; returns the inspection dictionary.
    def inspect(self, path):
        # Probe the file, then build the inspection.
        return worker.queue_inspection(worker.probe(path), str(path))

    # Run a whole remux job in-process with output captured. source: input file; extension: output type; more: extra
    # job fields (such as the approved losses). Returns (output path, printed text, exit status).
    def job(self, source, extension='mp4', **more):
        # A fresh folder per job so outputs never collide.
        output = Path(tempfile.mkdtemp(dir=self.folder)) / f'out.{extension}'
        # The job description as the app would send it; **more adds or overrides fields.
        job = {'source': str(source), 'destination': str(output), 'subtitles': True, 'aac': False,
               'audio_changes': False, 'titles': [], **more}
        # One buffer for standard output and error.
        printed = io.StringIO()
        # Exit status; 0 means success.
        status = 0
        # Capture output and skip the real tool check.
        with patch('sys.stdout', printed), patch('sys.stderr', printed), \
                patch.object(worker, 'check_dependencies', return_value=True):
            # The worker may end the process with SystemExit.
            try:
                # Run as one file of a batch.
                worker.run_native_job(job, batch=True)
            # Catch the exit so the test can inspect it.
            except SystemExit as stopped:
                # Keep the exit code.
                status = stopped.code
        # Everything the tests need to check.
        return output, printed.getvalue(), status

    # Find the MEEDYA_UNAGREED_LOSSES= line in the printed text and parse its JSON list; None when it is absent.
    def unagreed(self, text):
        # First matching line, or None.
        line = next((line for line in text.splitlines() if line.startswith('MEEDYA_UNAGREED_LOSSES=')), None)
        # Parse the part after the first '='.
        return None if line is None else json.loads(line.split('=', 1)[1])

    # The false alarms of #217 are gone.
    # Scenario: a titled MKV whose video states its chroma location, saved as MP4 or MOV. A failure means the owner
    # is again asked to approve a loss that does not happen (the #217 false alarm).
    def test_a_titled_mkv_whose_video_states_its_chroma_location_saves_as_mp4_with_nothing_to_approve(self):
        # What the app would show for this file.
        info = self.inspect(self.case_a)
        # Both Apple-style containers.
        for container in ('MP4', 'MOV'):
            # No loss items.
            self.assertEqual(info['lossItems'].get(container, []), [])
            # No plain-name losses either.
            self.assertEqual(info['detailLoss'].get(container, []), [])
        # Run the job approving nothing.
        output, text, status = self.job(self.case_a, accept_metadata_loss=[], accept_losses=[])
        # It must succeed; the printed text explains a failure.
        self.assertFalse(status, text)
        # The file was written.
        self.assertTrue(output.exists())
        # No loss block in the log.
        self.assertNotIn('Details this copy will not keep', text)
        # No unagreed-loss report line.
        self.assertNotIn('MEEDYA_UNAGREED_LOSSES', text)

    # Scenario: wrapper says left, video is silent (case C). A failure means this harmless case is reported as a loss.
    def test_the_wrapper_saying_left_while_the_video_is_silent_is_no_loss_either(self):
        # No loss items for MP4.
        self.assertEqual(self.inspect(self.case_c)['lossItems'].get('MP4', []), [])
        # Run the job approving nothing.
        output, text, status = self.job(self.case_c, accept_metadata_loss=[], accept_losses=[])
        # It must succeed.
        self.assertFalse(status, text)
        # The file was written.
        self.assertTrue(output.exists())

    # Scenario: wrapper alone says top-left (case B). A failure means the real loss is not predicted, not shown, not
    # blocked when unagreed, not saved when agreed, or not logged before the copy.
    def test_the_wrapper_alone_saying_top_left_is_predicted_shown_agreed_and_logged(self):
        # Inspection of case B.
        info = self.inspect(self.case_b)
        # Items predicted for MP4.
        shown = info['lossItems']['MP4']
        # Exactly the chroma item.
        self.assertEqual([item['id'] for item in shown], [CHROMA])
        # Its kind, severity and value.
        self.assertEqual((shown[0]['kind'], shown[0]['severity'], shown[0]['value']),
                         ('chroma-location', 'playback', 'top-left'))
        # The plain-name list agrees.
        self.assertEqual(info['detailLoss']['MP4'], [CHROMA])
        # Nothing agreed: the check after the copy names it, the job stops and nothing is saved.
        output, text, status = self.job(self.case_b)
        # The job must fail.
        self.assertTrue(status)
        # No output file.
        self.assertFalse(output.exists())
        # The report names exactly the chroma item.
        self.assertEqual([item['id'] for item in self.unagreed(text)], [CHROMA])
        # Exactly the ids shown carry the copy; the log names each of them and the check after the copy.
        ids = [item['id'] for item in shown]
        # Run again, approving both by id and as full items.
        output, text, status = self.job(self.case_b, accept_metadata_loss=ids, accept_losses=shown)
        # It must succeed.
        self.assertFalse(status, text)
        # The file was written.
        self.assertTrue(output.exists())
        # Log lines that start with "- " are the item lines.
        lines = [line for line in text.splitlines() if line.startswith('- ')]
        # One per shown item, worded as predicted.
        self.assertEqual(lines, [f'- {item["text"]}' for item in shown])
        # The header with the count.
        self.assertIn('Details this copy will not keep, agreed before it started (1):', text)
        # The agreement is logged before the after-copy check that says "Not kept, as agreed".
        self.assertLess(text.index('agreed before it started'), text.index('Not kept, as agreed'))
        # Nothing was unagreed this time.
        self.assertNotIn('MEEDYA_UNAGREED_LOSSES', text)

    # Scenario: an older app sends only plain names (no item objects). A failure means the older app can no longer
    # approve a loss, or the log omits the agreement.
    def test_an_older_app_that_sends_only_the_plain_names_still_runs_and_is_logged(self):
        # Plain names the app would have approved.
        names = self.inspect(self.case_b)['detailLoss']['MP4']
        # Run approving by name only.
        output, text, status = self.job(self.case_b, accept_metadata_loss=names)
        # It must succeed.
        self.assertFalse(status, text)
        # The file was written.
        self.assertTrue(output.exists())
        # The agreement is still logged.
        self.assertIn('agreed before it started (1):', text)

    # Scenario: approve using the retired blanket class name. A failure means the old blanket approval still lets
    # losses through.
    def test_the_old_class_name_no_longer_approves_anything(self):
        # Run with only the legacy class name approved.
        output, text, status = self.job(self.case_b, accept_metadata_loss=[loss_items.LEGACY_CLASS])
        # The job must fail.
        self.assertTrue(status)
        # No output.
        self.assertFalse(output.exists())
        # The unagreed-loss report was printed.
        self.assertIn('MEEDYA_UNAGREED_LOSSES', text)

    # A loss that was not shown stops the job.
    # Scenario: inject a loss that the earlier prediction did not show. A failure means an unshown loss is saved
    # silently, an output is left behind, or the same id cannot be approved afterwards.
    def test_a_loss_found_after_the_copy_that_was_not_shown_stops_the_job_with_nothing_saved(self):
        # Keep the real check so the stand-in can add to its answer.
        real = worker.inventory_check
        # An extra loss phrase the prediction never showed.
        surprise = 'video track 1: field order (top first became progressive or unknown)'
        # Replace the check with one that adds the surprise (a lambda accepting any arguments).
        with patch.object(worker, 'inventory_check', lambda *a, **k: [*real(*a, **k), surprise]):
            # Run approving nothing.
            output, text, status = self.job(self.case_a, accept_metadata_loss=[], accept_losses=[])
        # The job must fail.
        self.assertTrue(status)
        # No output file.
        self.assertFalse(output.exists())
        # The job's folder must also be empty: nothing partly written.
        self.assertEqual(list(output.parent.iterdir()), [])
        # The report items.
        items = self.unagreed(text)
        # Exactly the surprise, with its kind and severity.
        self.assertEqual([(item['id'], item['kind'], item['severity']) for item in items],
                         [('video track 1: field order', 'field-order', 'playback')])
        # The log says nothing was saved.
        self.assertIn('Nothing was saved', text)
        # With that id agreed, the same job saves.
        with patch.object(worker, 'inventory_check', lambda *a, **k: [*real(*a, **k), surprise]):
            # Approve by the id.
            output, text, status = self.job(self.case_a, accept_metadata_loss=['video track 1: field order'])
        # It must succeed.
        self.assertFalse(status, text)
        # The file was written.
        self.assertTrue(output.exists())

    # Scenario: inject a loss of the video's own SEI messages and approve its id. A failure means this kind of loss
    # can be waved through by id, though it can only be approved with the full item shown beforehand.
    def test_a_loss_of_the_videos_own_messages_is_never_approved_by_an_id(self):
        # Keep the real check.
        real = worker.inventory_check
        # The injected phrase: SEI messages inside the video are dropped.
        phrase = 'video track 1: the SEI messages inside the video (such as captions, HDR details and markers)'
        # Add it to the check's answer.
        with patch.object(worker, 'inventory_check', lambda *a, **k: [*real(*a, **k), phrase]):
            # Approve it by its predicted name.
            output, text, status = self.job(self.case_a, accept_metadata_loss=[loss_items.predicted_name(phrase)])
        # The job must still fail.
        self.assertTrue(status)
        # No output.
        self.assertFalse(output.exists())
        # The report names the video-units kind.
        self.assertEqual(self.unagreed(text)[0]['kind'], 'video-units')

    # Joins.
    # Run the join pre-check in-process and return its parsed MEEDYA_JOIN_CHECK= report.
    # clips: input files; extension: output type; more: extra job fields.
    def check(self, clips, extension, **more):
        # The job description.
        job = {'sources': [str(clip) for clip in clips], 'destination': str(self.folder / f'x.{extension}'), **more}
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

    # Run a real join in-process. Returns (output path, printed text, list of failures reported).
    def join(self, clips, extension, **more):
        # A fresh folder per join.
        output = Path(tempfile.mkdtemp(dir=self.folder)) / f'joined.{extension}'
        # The job description.
        job = {'sources': [str(clip) for clip in clips], 'destination': str(output), **more}
        # Printed output buffer and the list of reported failures.
        printed, failed = io.StringIO(), []
        # Capture output, avoid a real run log, and record failures instead of printing them.
        with patch('sys.stdout', printed), patch('sys.stderr', io.StringIO()), \
                patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), \
                patch.object(worker, 'report_failure', lambda stage, error: failed.append(error)):
            # The worker may end with SystemExit after reporting a failure.
            try:
                # Run the join.
                worker.run_join_job(job)
            # A failed join exits; the failure is already recorded.
            except SystemExit:
                # Nothing more to do.
                pass
        # Everything the tests need.
        return output, printed.getvalue(), failed

    # Scenario: join two copies of case B to MP4 and MKV, and case A to MP4. A failure means the check misses the
    # first clip's loss, shows one for MKV, an unagreed join saves a file, an agreed one fails, or an approval of
    # unrelated ids is accepted.
    def test_the_join_check_lists_what_the_first_clip_would_lose_and_it_can_be_approved(self):
        # Check of the B + B join to MP4.
        found = self.check([self.case_b, self.second_b], 'mp4')
        # One loss, the chroma item, attributed to the first clip's file.
        self.assertEqual([(item['id'], item['file']) for item in found['losses']], [(CHROMA, 'b.mkv')])
        # MKV keeps the property, so nothing is lost there.
        self.assertEqual(self.check([self.case_b, self.second_b], 'mkv')['losses'], [])
        # Case A states it in the video itself, so nothing is lost.
        self.assertEqual(self.check([self.case_a, self.second_a], 'mp4')['losses'], [])
        # Nothing approved: the join stops with the item named and nothing saved.
        output, text, failed = self.join([self.case_b, self.second_b], 'mp4')
        # No output.
        self.assertFalse(output.exists())
        # The failure is the unagreed-losses error.
        self.assertIsInstance(failed[0], worker.UnagreedLosses)
        # The ids shown are exactly what is approved.
        ids = [item['id'] for item in found['losses']]
        # Join again with the approval.
        output, text, failed = self.join([self.case_b, self.second_b], 'mp4', acceptedLosses=ids,
                                         acceptDetailLoss=True, acceptedLossItems=found['losses'])
        # No failure reported.
        self.assertFalse(failed, failed)
        # The file was written.
        self.assertTrue(output.exists())
        # The agreement is logged.
        self.assertIn('agreed before it started (1):', text)
        # An approval of other ids approves nothing here.
        output, text, failed = self.join([self.case_b, self.second_b], 'mp4', acceptedLosses=['audio track 2: title'],
                                         acceptDetailLoss=True)
        # No output.
        self.assertFalse(output.exists())
        # The message says the loss was not among those agreed.
        self.assertIn('not among the details you agreed', str(failed[0]))

    # Scenario: an older app sends only the blanket flag acceptDetailLoss. A failure means such an app can no longer
    # join clips with a loss.
    def test_an_older_app_that_only_says_acceptDetailLoss_still_joins(self):
        # Join with the blanket flag only.
        output, text, failed = self.join([self.case_b, self.second_b], 'mp4', acceptDetailLoss=True)
        # No failure.
        self.assertFalse(failed, failed)
        # The file was written.
        self.assertTrue(output.exists())


# Run the tests when this file is executed directly.
if __name__ == '__main__':
    # Start the unittest runner.
    unittest.main()
