# A per-track free-text Source tag in MKV, listed as a loss for MP4 and MOV (#368, D-221).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated files only (FFmpeg makes a tiny clip, MKVToolNix puts it in a Matroska file and writes a track tag). The
metadata editor's own functions write, read back, change and clear the tag; a remux and a join into MKV keep it; going to
MP4 or MOV lists it before the job. Skipped without FFmpeg and MKVToolNix.

HOME and TMPDIR must be scratch folders when this runs."""
# io.StringIO captures printed output so a failing job's messages can be shown.
import io
from srclayout import src_folder  # which src/ folder holds a file name (D-440)
# json parses mkvmerge's track report.
import json
# Path builds file names.
from pathlib import Path
# re searches source files for the literal tag name.
import re
# shutil.which finds the MKVToolNix programs on PATH.
import shutil
# Runs FFmpeg and MKVToolNix programs.
import subprocess
# Used only to extend sys.path.
import sys
# Makes throwaway folders for the generated clips.
import tempfile
# The test framework.
import unittest
# patch temporarily replaces objects so tests do not touch real state.
from unittest.mock import patch
# Parses and builds the Matroska tag XML that mkvpropedit reads.
from xml.etree import ElementTree as ET

# The repository root, two levels above this file; used to find src and read source text.
ROOT = Path(__file__).resolve().parents[1]
# Make the project's src folder importable.
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
# Make the shared media_fixtures helper importable.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Builds and classifies the 'what would be lost' items shown before a job.
import loss_items
# Shared test helpers: FFmpeg path, clip generator, picture hashes.
import media_fixtures as media
# The remux worker and metadata editor under test.
import remux_helper as worker

# Short name for the metadata library module the worker already imported.
library = worker.library
# Path of mkvmerge (reads Matroska structure): found on PATH, else the Homebrew default.
MKVMERGE = shutil.which('mkvmerge') or '/opt/homebrew/bin/mkvmerge'
# Path of mkvpropedit (edits Matroska tags in place), same lookup.
MKVPROPEDIT = shutil.which('mkvpropedit') or '/opt/homebrew/bin/mkvpropedit'
# True only when both MKVToolNix programs exist and FFmpeg was found; gates the file tests.
TOOLS = Path(MKVMERGE).exists() and Path(MKVPROPEDIT).exists() and media.FFMPEG


# Protects: the per-track free-text tag name lives in one constant (D-221, #368), so the
# owner can rename it later in one place. A failure means the name was hard-coded elsewhere
# or one code path no longer follows the constant. These tests need no media files.
class OneName(unittest.TestCase):
    """The tag's name is a constant in one place, so that the owner can say another name later (D-221)."""

    # Scenario: read the constants. The default tag name must be SOURCE, the editor's table
    # must map track_source to it, and the sibling description/comment tags must keep their names.
    # A failure means the editor would read or write the wrong tag.
    def test_the_name_defaults_to_source_and_is_used_by_the_editor_table(self):
        # The default Matroska tag name.
        self.assertEqual(library.MKV_SOURCE_TAG, 'SOURCE')
        # The editor table uses the constant rather than its own copy.
        self.assertEqual(library.MKV_TRACK_TEXT_TAGS['track_source'], library.MKV_SOURCE_TAG)
        # The description tag name is unchanged.
        self.assertEqual(library.MKV_TRACK_TEXT_TAGS['track_description'], 'DESCRIPTION')
        # The comment tag name is unchanged.
        self.assertEqual(library.MKV_TRACK_TEXT_TAGS['track_comment'], 'COMMENT')
        # The label users see in the editor is 'Source'.
        self.assertEqual(worker.TRACK_PROPERTY_LABELS['track_source'], 'Source')

    # Scenario: scan four source files as text. The quoted word SOURCE may appear exactly
    # once, in library_metadata.py (the constant), and nowhere else. A failure means a second
    # copy of the name was added that would not follow a rename.
    def test_the_literal_name_is_written_once(self):
        # Each module that deals with track tags.
        for name in ('library_metadata.py', 'remux_helper.py', 'loss_items.py', 'matroska_keep.py'):
            # Read the module's source code as one string.
            text = (ROOT / 'src' / src_folder(name) / name).read_text(encoding='utf-8')
            # Find every occurrence of SOURCE inside single or double quotes.
            hits = re.findall(r"""['"]SOURCE['"]""", text)
            # One hit allowed in the library, none elsewhere; the file name is the failure message.
            self.assertEqual(len(hits), 1 if name == 'library_metadata.py' else 0, name)

    # Scenario: a Matroska tag written as 'Source' (not SOURCE) for track 7 is read back
    # under the canonical name. A failure means files tagged by other programs are ignored.
    def test_reading_accepts_any_letter_case(self):
        # Hand-written Matroska tags XML aimed at track UID 7...
        tags = ET.fromstring('<Tags><Tag><Targets><TrackUID>7</TrackUID></Targets>'
                             # ...with a mixed-case name 'Source' and the value 'Disc'.
                             '<Simple><Name>Source</Name><String>Disc</String></Simple></Tag></Tags>')
        # Flatten the parsed result to (key, text) pairs...
        self.assertEqual([(key, simple.findtext('String')) for key, group in library.matroska_track_text(tags).items()
                          # ...which must be one pair: track 7, canonical name SOURCE, value Disc.
                          for _, simple in group], [((7, 'SOURCE'), 'Disc')])

    # Scenario: temporarily rename the tag to SOURCE_NOTE in the table. The loss forecast must
    # then talk about SOURCE_NOTE and ignore the old SOURCE tag. A failure means the forecast
    # hard-codes the name.
    def test_the_other_name_is_used_everywhere_if_the_constant_changes(self):
        # Swap the table entry for the duration of the block; patch.dict restores it afterwards.
        with patch.dict(library.MKV_TRACK_TEXT_TAGS, {'track_source': 'SOURCE_NOTE'}):
            # Ask for the losses of a hand-made stream list...
            self.assertEqual(worker.track_note_losses({'streams': [
                # ...one AAC audio stream carrying both the renamed tag (x) and the old name (y).
                {'index': 1, 'codec_type': 'audio', 'codec_name': 'aac', 'tags': {'SOURCE_NOTE': 'x', 'SOURCE': 'y'}}]}),
                # Only the renamed tag is reported, with its value; the old SOURCE tag is ignored.
                ['audio track 2: track note Source_note (x)'])


# Protects: the whole life of the track Source tag in real Matroska files: written, read
# back, changed, cleared, kept by a remux and a join into MKV, and forecast as a loss for MP4
# and MOV. A failure means track source text is lost or corrupted, or other fields are
# disturbed by a Source edit. Skipped when FFmpeg or MKVToolNix is missing.
@unittest.skipUnless(TOOLS, 'FFmpeg and MKVToolNix are needed')
class WithFiles(unittest.TestCase):
    @classmethod
    # Builds three small MKV files once: two with Source text, one without.
    def setUpClass(cls):
        # Temporary folder object that cleans itself up.
        holder = tempfile.TemporaryDirectory()
        # Delete it after the last test, even if setup fails.
        cls.addClassCleanup(holder.cleanup)
        # Resolve symlinks (macOS /var is a link to /private/var) so paths compare equal later.
        cls.folder = Path(holder.name).resolve()
        # Two tagged clips: clip 0 says 'Web (HBO)', clip 1 says 'Disc'.
        cls.sources = [cls.make(number, tag) for number, tag in ((0, 'Web (HBO)'), (1, 'Disc'))]
        # A third clip with no Source tag, for the write and edit tests.
        cls.plain = cls.make(2, None)

    @classmethod
    # Helper: makes clip number N as MKV and tags its first audio track with text (or none).
    # Returns the MKV path. Runs FFmpeg and, when a tag is given, mkvpropedit.
    def make(cls, number, tag):
        # Generate a 2-second MP4 with video and audio; the number makes each clip's picture differ.
        clip = media.make_clip(cls.folder / f'clip{number}.mp4', seconds=2, number=number)
        # Where the Matroska copy goes.
        path = cls.folder / f'clip{number}.mkv'
        # Copy the streams into an MKV without re-encoding; check=True raises on failure.
        subprocess.run([media.FFMPEG, '-v', 'error', '-y', '-i', clip, '-c', 'copy', path], check=True)
        # Only tag the clips that should carry text.
        if tag is not None:
            # Write the track tag with the helper below.
            cls.set_source(path, tag)
        # Return the MKV path.
        return path

    @classmethod
    # Helper: writes the Source tag onto track 2 (the first audio track) of an MKV in place.
    # Input: path and text. Side effects: writes a tags XML file and runs mkvmerge and mkvpropedit.
    def set_source(cls, path, text):
        # Ask mkvmerge for a JSON description of the file...
        uid = json.loads(subprocess.run([MKVMERGE, '-J', path], capture_output=True, text=True, check=True).stdout
                         # ...and take the unique ID of track index 1 (the audio track), which a Matroska tag must name to attach to it.
                         )['tracks'][1]['properties']['uid']
        # Where to put the temporary tags XML.
        tags = cls.folder / f'{path.stem}-tags.xml'
        # Write a Matroska tags document targeting that track UID...
        tags.write_text(f'<?xml version="1.0"?><Tags><Tag><Targets><TrackUID>{uid}</TrackUID></Targets><Simple>'
                        # ...with the tag name from the constant and the given text.
                        f'<Name>{library.MKV_SOURCE_TAG}</Name><String>{text}</String></Simple></Tag></Tags>',
                        # Save as UTF-8.
                        encoding='utf-8')
        # Apply the tags in place (all: replaces every tag in the file) without rewriting the media.
        subprocess.run([MKVPROPEDIT, path, '--tags', f'all:{tags}'], check=True, capture_output=True)

    # Runs before every test: a fresh work folder and a clean, auto-agreeing approval state.
    def setUp(self):
        # Per-test temporary folder object.
        holder = tempfile.TemporaryDirectory()
        # Delete the folder after the test.
        self.addCleanup(holder.cleanup)
        # Resolved path used for saves and outputs.
        self.work = Path(holder.name).resolve()
        # Copy the worker's global approval state so it can be put back.
        saved = dict(worker.detail_approval)
        # Restore that state after the test.
        self.addCleanup(worker.detail_approval.update, saved)
        # Start with nothing pre-accepted and a confirm callback that says yes to any listed loss.
        worker.detail_approval.update(accepted=set(), confirm=lambda names: True)

    # Helper: returns the tag dictionary of one stream (default index 1, the audio track) from ffprobe.
    def stream_tags(self, path, index=1):
        # Probe the file and pick the stream's tags, or an empty dict if there are none.
        return worker.probe(path)['streams'][index].get('tags', {})

    # Helper: opens the metadata editor model for a file.
    # Returns (probe result, record, editor document, track state).
    def editor(self, path):
        # Run ffprobe through the worker.
        movie = worker.probe(path)
        # Build the metadata record from the file's own embedded tags, reusing the probe and the MKVToolNix tool path.
        record = library.from_embedded(path, lambda _: movie, worker.matroska_package_tools()[1])
        # Build the editor's document (fields, tracks, options and a revision stamp).
        document = worker.metadata_editor_document(path, movie, record)
        # Also compute the per-track state the saver needs, and return all four.
        return movie, record, document, worker.track_editor_state(path, movie, document['tracks'])

    # Helper: saves track property edits through the real editor save path into a new folder.
    # Input: source path and {track: {property: value}}. Returns the saved file's path.
    def save(self, path, properties):
        # Open the editor model for the file.
        movie, record, document, state = self.editor(path)
        # A new numbered folder, so repeated saves never overwrite one another.
        destination = self.work / f'saved-{len(list(self.work.iterdir()))}'
        # Create the folder.
        destination.mkdir()
        # The edit request as the app sends it: the document revision (guards against stale edits), the destination and no field or track-list changes...
        edits = {'revision': document['revision'], 'destination': str(destination), 'fields': {}, 'tracks': {},
                 # ...only the track property changes under test.
                 'trackProperties': properties}
        # Silence the completion dialog and swallow printed output while saving.
        with patch.object(worker, 'confirm_completion'), patch('sys.stdout', new_callable=io.StringIO):
            # Run the real save: writes a copy of the file with the edits applied.
            worker.save_metadata_editor(path, record, document, edits, None, worker.matroska_package_tools(), state)
        # Find the saved file one folder down; the comma unpacks exactly one match, failing if there are none or several.
        output, = destination.glob(f'*/{path.name}')
        # Return the saved file's path.
        return output

    # Helper: finds the editor option with the given id on a track, or None.
    def option(self, document, track, key):
        # First matching option, else None (next() with a default).
        return next((item for item in document['tracks'][track]['options'] if item['id'] == key), None)

    # Scenario: open a file whose second track carries 'Web (HBO)'. Every MKV track, even the
    # untagged video, must offer a Source text box, filled in only where text is stored.
    # A failure means the editor hides the field or shows the wrong text.
    def test_the_editor_shows_source_for_every_mkv_track_with_the_stored_text(self):
        # Only the editor document is needed.
        _, _, document, _ = self.editor(self.sources[0])
        # Both tracks: video (0) and audio (1).
        for number in (0, 1):
            # The field is a free-text box.
            self.assertEqual(self.option(document, number, 'track_source')['kind'], 'text')
            # It is labelled Source.
            self.assertEqual(self.option(document, number, 'track_source')['label'], 'Source')
        # The audio track shows its stored text.
        self.assertEqual(self.option(document, 1, 'track_source')['value'], 'Web (HBO)')
        # The video track has none, so the box is empty.
        self.assertEqual(self.option(document, 0, 'track_source')['value'], '')
        # The neighbouring Description field is still offered.
        self.assertIsNotNone(self.option(document, 1, 'track_description'))

    # Scenario: set text on an untagged file, re-open it, change it, then clear it with an
    # empty string. A failure means one of the four steps does not persist correctly, notably
    # that clearing does not remove the tag.
    def test_write_read_back_edit_and_clear(self):
        # Write text containing a comma and spaces to track 1.
        first = self.save(self.plain, {'1': {'track_source': 'Blu-ray, 2019 release'}})
        # The saved audio stream carries exactly that text.
        self.assertEqual(self.stream_tags(first)['SOURCE'], 'Blu-ray, 2019 release')
        # The video stream must not get it.
        self.assertNotIn('SOURCE', self.stream_tags(first, 0))
        # Re-open the saved file in the editor.
        _, _, document, _ = self.editor(first)
        # The editor reads the stored text back.
        self.assertEqual(self.option(document, 1, 'track_source')['value'], 'Blu-ray, 2019 release')
        # Change the text on the saved file.
        second = self.save(first, {'1': {'track_source': 'Netflix'}})
        # The new text replaced the old.
        self.assertEqual(self.stream_tags(second)['SOURCE'], 'Netflix')
        # Clear it with an empty string.
        third = self.save(second, {'1': {'track_source': ''}})
        # The tag must be gone, not stored empty.
        self.assertNotIn('SOURCE', self.stream_tags(third))
        # Re-open the cleared file.
        _, _, document, _ = self.editor(third)
        # The editor shows an empty box.
        self.assertEqual(self.option(document, 1, 'track_source')['value'], '')

    # Scenario: save description and comment, then add Source in a second save. All three must
    # be present. A failure means saving one tag text wipes its neighbours.
    def test_source_does_not_disturb_description_or_comment(self):
        # First save: description and comment only.
        first = self.save(self.plain, {'1': {'track_description': 'About it', 'track_comment': 'Remark'}})
        # Second save: add Source only.
        second = self.save(first, {'1': {'track_source': 'Web'}})
        # Read the audio stream's tags from the result.
        tags = self.stream_tags(second)
        # All three survive with their values.
        self.assertEqual((tags['DESCRIPTION'], tags['COMMENT'], tags['SOURCE']), ('About it', 'Remark', 'Web'))

    # Scenario: text containing a NUL or a bell character must be refused with a clear error;
    # Unicode text with symbols and XML characters must be accepted and round-trip exactly.
    # A failure means bad characters could corrupt the tags XML, or good text gets mangled.
    def test_control_characters_are_refused_and_other_text_is_kept(self):
        # Open the editor model for the untagged file.
        movie, record, document, state = self.editor(self.plain)
        # Two strings holding control characters (NUL and BEL).
        for bad in ('line\x00break', 'bell\x07'):
            # Each must raise ValueError mentioning 'control characters'.
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, 'control characters'):
                # Validate the edit; this is where the refusal happens.
                worker.prepare_track_property_edits(document, {'1': {'track_source': bad}}, state)
        # Valid text with accents, a middle dot, Chinese characters, an ampersand and angle brackets.
        edits, _ = worker.prepare_track_property_edits(document, {'1': {'track_source': 'Ünïcode · 字幕 & <x>'}}, state)
        # The prepared edit carries the text unchanged.
        self.assertEqual(edits[1]['track_source'][1], 'Ünïcode · 字幕 & <x>')
        # Really save it, which exercises the XML escaping.
        saved = self.save(self.plain, {'1': {'track_source': 'Ünïcode · 字幕 & <x>'}})
        # The file holds exactly the same text.
        self.assertEqual(self.stream_tags(saved)['SOURCE'], 'Ünïcode · 字幕 & <x>')

    # Scenario: a Source edit must leave the pictures and the video's language alone.
    # A failure means the save re-encodes or damages other parts of the file.
    def test_nothing_else_in_the_file_changes_with_a_source_edit(self):
        # Hash the decoded frames of the original.
        before = media.picture_hashes(self.plain)
        # Save with a Source edit.
        saved = self.save(self.plain, {'1': {'track_source': 'Disc'}})
        # The frames are identical.
        self.assertEqual(media.picture_hashes(saved), before)
        # The video's language tag is unchanged.
        self.assertEqual(self.stream_tags(saved, 0).get('language'), self.stream_tags(self.plain, 0).get('language'))

    # Scenario: remux a tagged MKV to MKV. A failure means a plain remux drops the Source text.
    def test_a_remux_into_mkv_keeps_it(self):
        # Destination of the remux.
        output = self.work / 'again.mkv'
        # Run the real remux, ignoring progress messages.
        worker.remux(self.sources[0], output, lambda _: None)
        # The text is still on the audio track.
        self.assertEqual(self.stream_tags(output)['SOURCE'], 'Web (HBO)')

    # Scenario: join two tagged clips into one MKV. The first clip's Source text wins.
    # A failure means joining drops track text.
    def test_a_join_into_mkv_keeps_the_first_clips_tag(self):
        # Destination of the join.
        output = self.work / 'joined.mkv'
        # Redirect the run log into the work folder so no real log is written, skip closing it,
        # and capture what the job prints (one with-statement continued over two lines).
        with patch.object(worker, 'start_run_log', return_value=(self.work / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO) as printed:
            # The join job reports failure by exiting, so catch that.
            try:
                # Run the real join of both clips.
                worker.run_join_job({'sources': [str(path) for path in self.sources], 'destination': str(output)})
            # A SystemExit means the job failed.
            except SystemExit:
                # Fail the test and show the last 2000 characters of output to explain why.
                self.fail(printed.getvalue()[-2000:])
        # The joined file carries the first clip's text.
        self.assertEqual(self.stream_tags(output)['SOURCE'], 'Web (HBO)')

    # Scenario: ask what would be lost converting a tagged MKV to MP4, MOV and MKV.
    # MP4 and MOV must list the Source text (with the value, brackets swapped for square ones
    # so it reads safely), MKV nothing, and an untagged file nothing. A failure means the user
    # is not warned before losing track text.
    def test_going_to_mp4_or_mov_is_listed_before_the_job_with_the_value(self):
        # Forecast losses for three targets in one call.
        phrases = worker.predicted_inventory_loss(self.sources[0], {'MP4': None, 'MOV': None, 'MKV': None})
        # MP4 gets one loss line naming the track, the note name and the value.
        self.assertEqual(phrases['MP4'], ['audio track 2: track note Source (Web [HBO])'])
        # MOV behaves identically.
        self.assertEqual(phrases['MOV'], phrases['MP4'])
        # MKV loses nothing, so it has no entry.
        self.assertNotIn('MKV', phrases)
        # The richer structure the app displays, for MP4 and MKV.
        fields = worker.loss_fields(self.sources[0], {'MP4': {}, 'MKV': {}})
        # Exactly one loss item for MP4.
        item, = fields['lossItems']['MP4']
        # Check the item's kind, wording, value and track number...
        self.assertEqual((item['kind'], item['detail'], item['value'], item['track']),
                         # ...as 'track-text', the quoted name, the value and track 2.
                         ('track-text', 'Track note "Source"', 'Web [HBO]', 2))
        # The effect text says plainly it is not kept in MP4.
        self.assertIn('Not kept in MP4', item['effect'])
        # It is only cosmetic, not a serious loss.
        self.assertEqual(item['severity'], loss_items.COSMETIC)
        # No items for MKV.
        self.assertNotIn('MKV', fields['lossItems'])
        # An untagged file forecasts nothing.
        self.assertEqual(worker.predicted_inventory_loss(self.plain, {'MP4': None}), {})

    # Scenario: joining two tagged clips to MP4 lists the loss once, for the first clip only,
    # with that clip's file name. A failure means the forecast is duplicated or points at
    # the wrong file.
    def test_a_join_to_mp4_lists_it_for_the_first_clip(self):
        # A join request: both clips into an MP4 destination.
        job = {'sources': [str(path) for path in self.sources], 'destination': str(self.work / 'joined.mp4')}
        # Ask for the join's loss items, passing the job, the source paths...
        items = worker.join_loss_items(job, [Path(path) for path in job['sources']],
                                       # ...each source's probe result...
                                       [worker.probe(Path(path)) for path in job['sources']],
                                       # ...and an empty chapters element per source (no chapters to consider).
                                       [ET.Element('Chapters') for _ in job['sources']])
        # Keep only the track text items.
        notes = [item for item in items if item['kind'] == 'track-text']
        # One note: the first clip's value and file name.
        self.assertEqual([(item['value'], item['file']) for item in notes], [('Web [HBO]', 'clip0.mkv')])

    # Scenario: the loss item's id (what the user approves) is built from the wording without
    # the value. A failure means changing the text would make a previous approval stop matching.
    def test_the_item_is_an_approved_id_and_its_value_never_changes_the_id(self):
        # Get the single forecast phrase.
        phrase, = worker.predicted_inventory_loss(self.sources[0], {'MP4': None})['MP4']
        # Turn it into a display item for MP4 and the first clip.
        item = loss_items.make_item(phrase, worker.probe(self.sources[0]), 'MP4', 'clip0.mkv')
        # The id has no value in it.
        self.assertEqual(item['id'], 'audio track 2: track note Source')
        # The phrase classifies as the track-text kind.
        self.assertEqual(loss_items.classify(phrase)[0], 'track-text')


# Allows running this file directly.
if __name__ == '__main__':
    unittest.main()
