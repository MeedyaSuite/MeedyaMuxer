# Check safe local tag edits, replacement gating, track preferences and video quality labels.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Checks for the safe fields accepted by the metadata editor."""
# Standard library: sys edits the import path so the src folder can be found.
import sys  # sys.path is extended below so the src folder can be found
# tempfile gives each test a throw-away folder that is deleted afterwards.
import tempfile
# unittest is the test framework; every class below derives from TestCase.
import unittest
# Path is used for all file locations so no string path handling is needed.
from pathlib import Path
# patch swaps the packager and trash functions for fakes, so no real media is touched.
from unittest.mock import patch

# Put the repository's src folder first on the import path so remux_helper is found without installing it.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'src' / 'engine'))

# The module under test: it holds the metadata editor functions (document building, validation, saving).
import remux_helper as worker


# Exercise local editor validation and publication plans.
# Protects the metadata editor's save path. The editor lets a person change only safe
# tags (genres, episode number, titles of editable tracks). These tests guard that technical
# fields and artwork/attachment tracks stay read-only, that a stale source file is refused,
# that only really changed values go to the packager, and that replacing the original file
# never happens unless the new file was verified first (the original must not be lost).
class MetadataEditorTests(unittest.TestCase):
    # Build a fresh editor document for a tiny fake MKV before every test.
    # A failure here means the fixture itself is broken, not the code under test.
    def setUp(self):
        # Create a private scratch folder for this test.
        folder = tempfile.TemporaryDirectory()
        # Register deletion of the folder so it is removed even when the test fails.
        self.addCleanup(folder.cleanup)
        # Path of the pretend source media file.
        self.source = Path(folder.name, 'input.mkv')
        # Create the file empty; its size and modified time form the 'revision' stamp.
        self.source.touch()
        # Library record: the tags the library currently holds for this episode.
        self.record = {'type': 'episode', 'title': 'Old title', 'season': 1, 'episode': 2, 'show': 'Show'}
        # Fake ffprobe output: one real video track plus a cover picture and an attachment.
        self.movie = {
            'streams': [
                # Track 0: the only genuine video track, so the only one the editor may rename.
                {'index': 0, 'codec_type': 'video', 'codec_name': 'hevc', 'tags': {'title': 'Old Video'}},
                # Track 1: embedded cover art (attached_pic flag), shown but read-only.
                {'index': 1, 'codec_type': 'video', 'disposition': {'attached_pic': 1}},
                # Track 2: an attachment (such as a font), shown but read-only.
                {'index': 2, 'codec_type': 'attachment'},
            ],
        }
        # Build the editor document the user interface would receive.
        self.document = worker.metadata_editor_document(self.source, self.movie, self.record)
        # Baseline 'no changes' edit request; tests copy it with dict(...) and add their own changes.
        self.edits = {'revision': self.document['revision'], 'destination': folder.name, 'fields': {}, 'tracks': {}}

    # Scenario: a document for a file with three tracks. Failure means a track is hidden from the
    # user, or artwork/attachments wrongly become editable.
    def test_all_tracks_are_listed_and_technical_tracks_are_read_only(self):
        # All three tracks must be listed, in order.
        self.assertEqual([track['id'] for track in self.document['tracks']], ['0', '1', '2'])
        # Only the real video track may be editable.
        self.assertEqual([track['id'] for track in self.document['tracks'] if track['editable']], ['0'])
        # The existing title tag is shown so the user can see what they are changing.
        self.assertEqual(self.document['tracks'][0]['title'], 'Old Video')

    # Scenario: attempts to edit a codec name, cover art or an attachment. Failure means a save
    # could alter technical data or a track the editor must not touch.
    def test_rejects_technical_metadata_and_unsupported_tracks(self):
        # Three bad requests: technical field, artwork track, attachment track.
        for fields, tracks in [({'codec_name': 'aac'}, {}), ({}, {'1': 'Cover'}), ({}, {'2': 'Attachment'})]:
            # Each case is reported separately, and each must raise ValueError mentioning the editor rule.
            with self.subTest(fields=fields, tracks=tracks), self.assertRaisesRegex(ValueError, 'shown in the editor'):
                # Attempt the save; dict(self.edits, ...) is the baseline request with this case's changes.
                worker.save_metadata_editor(self.source, self.record, self.document,
                                            dict(self.edits, fields=fields, tracks=tracks), None, ('mkv',))

    # Scenario: the file changes on disk after the editor was opened. Failure means edits could
    # be applied to a different file than the user saw.
    def test_rejects_stale_source(self):
        # Change the file so its size/modified time no longer match the stored revision.
        self.source.write_bytes(b'changed')
        # The save must refuse with a 'source changed' error.
        with self.assertRaisesRegex(ValueError, 'source changed'):
            # Run the save; the source file was changed, so it must be refused.
            worker.save_metadata_editor(self.source, self.record, self.document,
                                        dict(self.edits, tracks={'0': 'New Video'}), None, ('mkv',))

    # Scenario: three fields submitted, one of them equal to the current value. Failure means
    # unchanged tags are rewritten (which could overwrite good data) or values are mis-typed.
    def test_sends_only_changed_fields_and_titles_to_packager(self):
        # Genres arrive as text with newlines, episode as text, and title is unchanged.
        changes = dict(self.edits, fields={'genres': 'Comedy\nDrama', 'episode': '5', 'title': 'Old title'},
                       tracks={'0': 'Edited Video'})
        # Fake packager result so the rest of the save can finish.
        result = {'quality': 'SD', 'width': 128, 'height': 96}
        # Replace the real packager with a recording fake.
        with patch.object(worker.library, 'package', return_value=result) as package, \
                patch.object(worker, 'confirm_completion'):
            # Run the save with the fake packager installed.
            worker.save_metadata_editor(self.source, self.record, self.document, changes, None, ('mkv',))
        # Genres text was split on newlines into a list.
        self.assertEqual(package.call_args.args[2]['genres'], ['Comedy', 'Drama'])
        # Episode was converted from text to an integer.
        self.assertEqual(package.call_args.args[2]['episode'], 5)
        # Track titles are passed keyed by integer track index.
        self.assertEqual(package.call_args.kwargs['track_names'], {0: 'Edited Video'})
        # The unchanged title is not listed as edited.
        self.assertEqual(package.call_args.kwargs['edited_fields'], {'genres', 'episode'})


    # Scenario: 'replace original' is chosen and packaging succeeds. Failure means the new file
    # is not at the original path, the old file is lost rather than trashed, or the .nfo sidecar is damaged.
    def test_replaces_verified_media_at_original_path_and_keeps_sidecar(self):
        # Give the source some content to recognise later.
        self.source.write_bytes(b'old media')
        # Recompute the revision stamp after the write so the stale-source check passes.
        self.edits['revision'] = self.document['revision'] = list(worker.file_revision(self.source))
        # Where the fake trash puts the old file.
        trashed = self.source.with_suffix('.trash')
        # A metadata sidecar file next to the media.
        sidecar = self.source.with_suffix('.nfo')
        # Sidecar content that must survive unchanged.
        sidecar.write_text('existing metadata')

        # Fake packager: writes the 'verified' replacement into the output folder.
        def stage(source, output, *_args, **kwargs):
            # Replacement mode must package media only, leaving sidecars alone.
            self.assertTrue(kwargs['media_only'])
            # The packager must read the original, still untouched.
            self.assertEqual(source.read_bytes(), b'old media')
            # Create the staging output folder.
            output.mkdir()
            # Write the new media under the same file name.
            (output / source.name).write_bytes(b'verified media')

        # Fake trash: moves the original aside only if it is still the expected revision.
        def trash(source, revision):
            # The trash step must be given the correct revision.
            self.assertEqual(worker.file_revision(source), revision)
            # Move the old file to the trash stand-in.
            source.rename(trashed)
            # Report where the old file went.
            return trashed

        # Request: rename track 0 and replace the original file.
        changes = dict(self.edits, tracks={'0': 'New Video'}, replaceOriginal=True)
        # Install both fakes for the save.
        with patch.object(worker.library, 'package', side_effect=stage), patch.object(worker, 'trash_original', side_effect=trash):
            # Run the save with both fakes installed.
            worker.save_metadata_editor(self.source, self.record, self.document, changes, None, ('mkv',))
        # The original path now holds the new media.
        self.assertEqual(self.source.read_bytes(), b'verified media')
        # The old media is kept in the trash, not deleted.
        self.assertEqual(trashed.read_bytes(), b'old media')
        # The sidecar was not rewritten.
        self.assertEqual(sidecar.read_text(), 'existing metadata')

    # Scenario: packaging fails verification. Failure means the original could be trashed with
    # no good replacement, losing the only good copy.
    def test_failed_verification_never_moves_original_to_trash(self):
        # Same replace request as above.
        changes = dict(self.edits, tracks={'0': 'New Video'}, replaceOriginal=True)
        # Make the packager fail as verification would.
        with patch.object(worker.library, 'package', side_effect=ValueError('verification failed')), \
                patch.object(worker, 'trash_original') as trash:
            # The error must reach the caller.
            with self.assertRaisesRegex(ValueError, 'verification failed'):
                # Run the save; the verification error must reach the caller.
                worker.save_metadata_editor(self.source, self.record, self.document, changes, None, ('mkv',))
            # The trash function must never have been called.
            trash.assert_not_called()
        # The original file is still in place.
        self.assertTrue(self.source.is_file())


# Verify validation of track flags, profiles and native references.
# Protects validation of per-track property edits (enabled flag, language, alternate group,
# fallback reference). Failure means invalid combinations such as loops or all-audio-disabled
# could be written into a file.
class TrackPropertyTests(unittest.TestCase):
    # Prepare the shared document, state and helper used by the cases below.
    def setUp(self):
        # Helper building one fake audio track entry with the four editable options.
        def track(index, codec):
            # Each option has an id, a kind (flag/text/reference) and its current value.
            options = [
                {'id': key, 'kind': kind, 'value': value}
                for key, kind, value in [('enabled', 'flag', '1'), ('language', 'text', 'eng'),
                                         ('group', 'text', '1'), ('fallback', 'reference', '')]
            ]
            # Track entry in the shape the editor document uses.
            return {'id': str(index), 'mediaKind': 'audio', 'codec': codec, 'options': options}
        # Two audio tracks: AC-3 and AAC.
        self.document = {'tracks': [track(0, 'ac3'), track(1, 'aac')]}
        # State tuple; first item maps editor track ids to native track numbers 7 and 8.
        self.state = ({'0': 7, '1': 8}, {}, None, None)

    # Scenario: track 0 falls back to track 1. Failure means the file would reference the wrong track.
    def test_fallback_is_stored_as_native_track_id(self):
        # Prepare the edit; the second return value is not needed here.
        edits, _ = worker.prepare_track_property_edits(self.document, {'0': {'fallback': '1'}}, self.state)
        # Editor id '1' was translated to native id 8.
        self.assertEqual(edits, {0: {'fallback': 8}})

    # Scenario: a fallback into a track with a nonzero group, and two tracks falling back to each
    # other. Failure means invalid or looping fallbacks are accepted.
    def test_rejects_mixed_groups_and_cyclic_fallbacks(self):
        # Each pair is a bad edit and the error text it must raise.
        for changes, error in [
            ({'0': {'fallback': '1'}, '1': {'group': '2'}}, 'nonzero alternate group'),
            ({'0': {'fallback': '1'}, '1': {'fallback': '0'}}, 'cannot form a loop'),
        ]:
            # Report each case separately and require the matching error.
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, error):
                # Run the preparation with these changes; it must raise the matching error.
                worker.prepare_track_property_edits(self.document, changes, self.state)

    # Scenario: both audio tracks switched off. Failure means a file with no playable sound could be produced.
    def test_rejects_disabling_all_audio(self):
        # Disable both tracks.
        changes = {'0': {'enabled': '0'}, '1': {'enabled': '0'}}
        # Must be refused with the at-least-one rule.
        with self.assertRaisesRegex(ValueError, 'at least one audio track'):
            # Run the preparation with both tracks turned off.
            worker.prepare_track_property_edits(self.document, changes, self.state)

    # Scenario: language codes are normalised. Failure means old three-letter bibliographic codes
    # like 'fre' no longer map to 'fra'.
    def test_fallback_language_uses_legacy_aliases(self):
        # Regional tag keeps its text and maps to three-letter 'fra'.
        self.assertEqual(worker.editor_language('fr-CA'), ('fr-CA', 'fra'))
        # Legacy 'fre' alias maps to 'fra'.
        self.assertEqual(worker.editor_language('fre'), ('fre', 'fra'))


# Cover cropped dimensions, primary stream selection and manual quality overrides.
# Protects the quality label (SD/HD/4K style code) derived from picture size, including
# widescreen crops, and the choice of the primary video stream. Failure means files get a wrong quality label.
class VideoQualityTests(unittest.TestCase):
    # Scenario: cropped sizes where height or width alone would mislead. Failure means a crop
    # like 3840x1600 is labelled lower than its true class.
    def test_widescreen_and_pillarbox_crops_use_both_edges(self):
        # Sizes with the expected quality code; the last (3840x200) is too thin and gets 0.
        for width, height, expected in [(3840, 1600, 3), (2880, 2160, 3), (1920, 800, 2),
                                        (1440, 1080, 2), (1280, 540, 1), (3840, 200, 0)]:
            # Report each size separately.
            with self.subTest(width=width, height=height):
                # One fake video stream.
                track = {'codec_type': 'video', 'width': width, 'height': height, 'index': 0}
                # Measure it as the library does.
                resolution = worker.library.dimensions({'streams': [track]})
                # With no manual override the code must match.
                self.assertEqual(worker.library.video_quality_code({}, resolution), expected)

    # Scenario: three video streams (artwork, a small extra, the main feature). Failure means the
    # label is based on cover art or an extra instead of the real picture.
    def test_primary_video_takes_priority_over_another_video_and_artwork(self):
        # The real picture, marked default.
        main = {'codec_type': 'video', 'width': 1920, 'height': 800, 'index': 2,
                'disposition': {'default': 1}}
        # A small non-default extra video.
        incidental = dict(main, index=1, width=640, height=360, disposition={})
        # Large cover art that must be ignored despite being marked default.
        artwork = dict(main, index=0, width=3840, height=2160, disposition={'default': 1, 'attached_pic': 1})
        # Measure all three.
        resolution = worker.library.dimensions({'streams': [artwork, incidental, main]})
        # The main stream was chosen.
        self.assertEqual(resolution['stream_index'], 2)
        # A tag of None means 'no label'.
        self.assertIsNone(worker.library.video_quality_code({'video_quality_tag': None}, resolution))
        # A manual tag of 0 overrides the measured size.
        self.assertEqual(worker.library.video_quality_code({'video_quality_tag': 0}, resolution), 0)
