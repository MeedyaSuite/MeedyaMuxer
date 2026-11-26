# Check safe local tag edits, replacement gating, track preferences and video quality labels.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Checks for the safe fields accepted by the metadata editor."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'src'))

import remux_helper as worker


# Exercise local editor validation and publication plans.
class MetadataEditorTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.source = Path(folder.name, 'input.mkv')
        self.source.touch()
        self.record = {'type': 'episode', 'title': 'Old title', 'season': 1, 'episode': 2, 'show': 'Show'}
        self.movie = {
            'streams': [
                {'index': 0, 'codec_type': 'video', 'codec_name': 'hevc', 'tags': {'title': 'Old Video'}},
                {'index': 1, 'codec_type': 'video', 'disposition': {'attached_pic': 1}},
                {'index': 2, 'codec_type': 'attachment'},
            ],
        }
        self.document = worker.metadata_editor_document(self.source, self.movie, self.record)
        self.edits = {'revision': self.document['revision'], 'destination': folder.name, 'fields': {}, 'tracks': {}}

    def test_all_tracks_are_listed_and_technical_tracks_are_read_only(self):
        self.assertEqual([track['id'] for track in self.document['tracks']], ['0', '1', '2'])
        self.assertEqual([track['id'] for track in self.document['tracks'] if track['editable']], ['0'])
        self.assertEqual(self.document['tracks'][0]['title'], 'Old Video')

    def test_rejects_technical_metadata_and_unsupported_tracks(self):
        for fields, tracks in [({'codec_name': 'aac'}, {}), ({}, {'1': 'Cover'}), ({}, {'2': 'Attachment'})]:
            with self.subTest(fields=fields, tracks=tracks), self.assertRaisesRegex(ValueError, 'shown in the editor'):
                worker.save_metadata_editor(self.source, self.record, self.document,
                                            dict(self.edits, fields=fields, tracks=tracks), None, ('mkv',))

    def test_rejects_stale_source(self):
        self.source.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'source changed'):
            worker.save_metadata_editor(self.source, self.record, self.document,
                                        dict(self.edits, tracks={'0': 'New Video'}), None, ('mkv',))

    def test_sends_only_changed_fields_and_titles_to_packager(self):
        changes = dict(self.edits, fields={'genres': 'Comedy\nDrama', 'episode': '5', 'title': 'Old title'},
                       tracks={'0': 'Edited Video'})
        result = {'quality': 'SD', 'width': 128, 'height': 96}
        with patch.object(worker.library, 'package', return_value=result) as package, \
                patch.object(worker, 'confirm_completion'):
            worker.save_metadata_editor(self.source, self.record, self.document, changes, None, ('mkv',))
        self.assertEqual(package.call_args.args[2]['genres'], ['Comedy', 'Drama'])
        self.assertEqual(package.call_args.args[2]['episode'], 5)
        self.assertEqual(package.call_args.kwargs['track_names'], {0: 'Edited Video'})
        self.assertEqual(package.call_args.kwargs['edited_fields'], {'genres', 'episode'})


    def test_replaces_verified_media_at_original_path_and_keeps_sidecar(self):
        self.source.write_bytes(b'old media')
        self.edits['revision'] = self.document['revision'] = list(worker.file_revision(self.source))
        trashed = self.source.with_suffix('.trash')
        sidecar = self.source.with_suffix('.nfo')
        sidecar.write_text('existing metadata')

        def stage(source, output, *_args, **kwargs):
            self.assertTrue(kwargs['media_only'])
            self.assertEqual(source.read_bytes(), b'old media')
            output.mkdir()
            (output / source.name).write_bytes(b'verified media')

        def trash(source, revision):
            self.assertEqual(worker.file_revision(source), revision)
            source.rename(trashed)
            return trashed

        changes = dict(self.edits, tracks={'0': 'New Video'}, replaceOriginal=True)
        with patch.object(worker.library, 'package', side_effect=stage), patch.object(worker, 'trash_original', side_effect=trash):
            worker.save_metadata_editor(self.source, self.record, self.document, changes, None, ('mkv',))
        self.assertEqual(self.source.read_bytes(), b'verified media')
        self.assertEqual(trashed.read_bytes(), b'old media')
        self.assertEqual(sidecar.read_text(), 'existing metadata')

    def test_failed_verification_never_moves_original_to_trash(self):
        changes = dict(self.edits, tracks={'0': 'New Video'}, replaceOriginal=True)
        with patch.object(worker.library, 'package', side_effect=ValueError('verification failed')), \
                patch.object(worker, 'trash_original') as trash:
            with self.assertRaisesRegex(ValueError, 'verification failed'):
                worker.save_metadata_editor(self.source, self.record, self.document, changes, None, ('mkv',))
            trash.assert_not_called()
        self.assertTrue(self.source.is_file())


# Verify validation of track flags, profiles and native references.
class TrackPropertyTests(unittest.TestCase):
    def setUp(self):
        def track(index, codec):
            options = [
                {'id': key, 'kind': kind, 'value': value}
                for key, kind, value in [('enabled', 'flag', '1'), ('language', 'text', 'eng'),
                                         ('group', 'text', '1'), ('fallback', 'reference', '')]
            ]
            return {'id': str(index), 'mediaKind': 'audio', 'codec': codec, 'options': options}
        self.document = {'tracks': [track(0, 'ac3'), track(1, 'aac')]}
        self.state = ({'0': 7, '1': 8}, {}, None, None)

    def test_fallback_is_stored_as_native_track_id(self):
        edits, _ = worker.prepare_track_property_edits(self.document, {'0': {'fallback': '1'}}, self.state)
        self.assertEqual(edits, {0: {'fallback': 8}})

    def test_rejects_mixed_groups_and_cyclic_fallbacks(self):
        for changes, error in [
            ({'0': {'fallback': '1'}, '1': {'group': '2'}}, 'nonzero alternate group'),
            ({'0': {'fallback': '1'}, '1': {'fallback': '0'}}, 'cannot form a loop'),
        ]:
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, error):
                worker.prepare_track_property_edits(self.document, changes, self.state)

    def test_rejects_disabling_all_audio(self):
        changes = {'0': {'enabled': '0'}, '1': {'enabled': '0'}}
        with self.assertRaisesRegex(ValueError, 'at least one audio track'):
            worker.prepare_track_property_edits(self.document, changes, self.state)

    def test_fallback_language_uses_legacy_aliases(self):
        self.assertEqual(worker.editor_language('fr-CA'), ('fr-CA', 'fra'))
        self.assertEqual(worker.editor_language('fre'), ('fre', 'fra'))


# Cover cropped dimensions, primary stream selection and manual quality overrides.
class VideoQualityTests(unittest.TestCase):
    def test_widescreen_and_pillarbox_crops_use_both_edges(self):
        for width, height, expected in [(3840, 1600, 3), (2880, 2160, 3), (1920, 800, 2),
                                        (1440, 1080, 2), (1280, 540, 1), (3840, 200, 0)]:
            with self.subTest(width=width, height=height):
                track = {'codec_type': 'video', 'width': width, 'height': height, 'index': 0}
                resolution = worker.library.dimensions({'streams': [track]})
                self.assertEqual(worker.library.video_quality_code({}, resolution), expected)

    def test_primary_video_takes_priority_over_another_video_and_artwork(self):
        main = {'codec_type': 'video', 'width': 1920, 'height': 800, 'index': 2,
                'disposition': {'default': 1}}
        incidental = dict(main, index=1, width=640, height=360, disposition={})
        artwork = dict(main, index=0, width=3840, height=2160, disposition={'default': 1, 'attached_pic': 1})
        resolution = worker.library.dimensions({'streams': [artwork, incidental, main]})
        self.assertEqual(resolution['stream_index'], 2)
        self.assertIsNone(worker.library.video_quality_code({'video_quality_tag': None}, resolution))
        self.assertEqual(worker.library.video_quality_code({'video_quality_tag': 0}, resolution), 0)
