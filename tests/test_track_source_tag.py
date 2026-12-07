# A per-track free-text Source tag in MKV, listed as a loss for MP4 and MOV (#368, D-221).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated files only (FFmpeg makes a tiny clip, MKVToolNix puts it in a Matroska file and writes a track tag). The
metadata editor's own functions write, read back, change and clear the tag; a remux and a join into MKV keep it; going to
MP4 or MOV lists it before the job. Skipped without FFmpeg and MKVToolNix.

HOME and TMPDIR must be scratch folders when this runs."""
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import loss_items
import media_fixtures as media
import remux_helper as worker

library = worker.library
MKVMERGE = shutil.which('mkvmerge') or '/opt/homebrew/bin/mkvmerge'
MKVPROPEDIT = shutil.which('mkvpropedit') or '/opt/homebrew/bin/mkvpropedit'
TOOLS = Path(MKVMERGE).exists() and Path(MKVPROPEDIT).exists() and media.FFMPEG


class OneName(unittest.TestCase):
    """The tag's name is a constant in one place, so that the owner can say another name later (D-221)."""

    def test_the_name_defaults_to_source_and_is_used_by_the_editor_table(self):
        self.assertEqual(library.MKV_SOURCE_TAG, 'SOURCE')
        self.assertEqual(library.MKV_TRACK_TEXT_TAGS['track_source'], library.MKV_SOURCE_TAG)
        self.assertEqual(library.MKV_TRACK_TEXT_TAGS['track_description'], 'DESCRIPTION')
        self.assertEqual(library.MKV_TRACK_TEXT_TAGS['track_comment'], 'COMMENT')
        self.assertEqual(worker.TRACK_PROPERTY_LABELS['track_source'], 'Source')

    def test_the_literal_name_is_written_once(self):
        for name in ('library_metadata.py', 'remux_helper.py', 'loss_items.py', 'matroska_keep.py'):
            text = (ROOT / 'src' / name).read_text(encoding='utf-8')
            hits = re.findall(r"""['"]SOURCE['"]""", text)
            self.assertEqual(len(hits), 1 if name == 'library_metadata.py' else 0, name)

    def test_reading_accepts_any_letter_case(self):
        tags = ET.fromstring('<Tags><Tag><Targets><TrackUID>7</TrackUID></Targets>'
                             '<Simple><Name>Source</Name><String>Disc</String></Simple></Tag></Tags>')
        self.assertEqual([(key, simple.findtext('String')) for key, group in library.matroska_track_text(tags).items()
                          for _, simple in group], [((7, 'SOURCE'), 'Disc')])

    def test_the_other_name_is_used_everywhere_if_the_constant_changes(self):
        with patch.dict(library.MKV_TRACK_TEXT_TAGS, {'track_source': 'SOURCE_NOTE'}):
            self.assertEqual(worker.track_note_losses({'streams': [
                {'index': 1, 'codec_type': 'audio', 'codec_name': 'aac', 'tags': {'SOURCE_NOTE': 'x', 'SOURCE': 'y'}}]}),
                ['audio track 2: track note Source_note (x)'])


@unittest.skipUnless(TOOLS, 'FFmpeg and MKVToolNix are needed')
class WithFiles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        holder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(holder.cleanup)
        cls.folder = Path(holder.name).resolve()
        cls.sources = [cls.make(number, tag) for number, tag in ((0, 'Web (HBO)'), (1, 'Disc'))]
        cls.plain = cls.make(2, None)

    @classmethod
    def make(cls, number, tag):
        clip = media.make_clip(cls.folder / f'clip{number}.mp4', seconds=2, number=number)
        path = cls.folder / f'clip{number}.mkv'
        subprocess.run([media.FFMPEG, '-v', 'error', '-y', '-i', clip, '-c', 'copy', path], check=True)
        if tag is not None:
            cls.set_source(path, tag)
        return path

    @classmethod
    def set_source(cls, path, text):
        uid = json.loads(subprocess.run([MKVMERGE, '-J', path], capture_output=True, text=True, check=True).stdout
                         )['tracks'][1]['properties']['uid']
        tags = cls.folder / f'{path.stem}-tags.xml'
        tags.write_text(f'<?xml version="1.0"?><Tags><Tag><Targets><TrackUID>{uid}</TrackUID></Targets><Simple>'
                        f'<Name>{library.MKV_SOURCE_TAG}</Name><String>{text}</String></Simple></Tag></Tags>',
                        encoding='utf-8')
        subprocess.run([MKVPROPEDIT, path, '--tags', f'all:{tags}'], check=True, capture_output=True)

    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.work = Path(holder.name).resolve()
        saved = dict(worker.detail_approval)
        self.addCleanup(worker.detail_approval.update, saved)
        worker.detail_approval.update(accepted=set(), confirm=lambda names: True)

    def stream_tags(self, path, index=1):
        return worker.probe(path)['streams'][index].get('tags', {})

    def editor(self, path):
        movie = worker.probe(path)
        record = library.from_embedded(path, lambda _: movie, worker.matroska_package_tools()[1])
        document = worker.metadata_editor_document(path, movie, record)
        return movie, record, document, worker.track_editor_state(path, movie, document['tracks'])

    def save(self, path, properties):
        movie, record, document, state = self.editor(path)
        destination = self.work / f'saved-{len(list(self.work.iterdir()))}'
        destination.mkdir()
        edits = {'revision': document['revision'], 'destination': str(destination), 'fields': {}, 'tracks': {},
                 'trackProperties': properties}
        with patch.object(worker, 'confirm_completion'), patch('sys.stdout', new_callable=io.StringIO):
            worker.save_metadata_editor(path, record, document, edits, None, worker.matroska_package_tools(), state)
        output, = destination.glob(f'*/{path.name}')
        return output

    def option(self, document, track, key):
        return next((item for item in document['tracks'][track]['options'] if item['id'] == key), None)

    def test_the_editor_shows_source_for_every_mkv_track_with_the_stored_text(self):
        _, _, document, _ = self.editor(self.sources[0])
        for number in (0, 1):
            self.assertEqual(self.option(document, number, 'track_source')['kind'], 'text')
            self.assertEqual(self.option(document, number, 'track_source')['label'], 'Source')
        self.assertEqual(self.option(document, 1, 'track_source')['value'], 'Web (HBO)')
        self.assertEqual(self.option(document, 0, 'track_source')['value'], '')
        self.assertIsNotNone(self.option(document, 1, 'track_description'))

    def test_write_read_back_edit_and_clear(self):
        first = self.save(self.plain, {'1': {'track_source': 'Blu-ray, 2019 release'}})
        self.assertEqual(self.stream_tags(first)['SOURCE'], 'Blu-ray, 2019 release')
        self.assertNotIn('SOURCE', self.stream_tags(first, 0))
        _, _, document, _ = self.editor(first)
        self.assertEqual(self.option(document, 1, 'track_source')['value'], 'Blu-ray, 2019 release')
        second = self.save(first, {'1': {'track_source': 'Netflix'}})
        self.assertEqual(self.stream_tags(second)['SOURCE'], 'Netflix')
        third = self.save(second, {'1': {'track_source': ''}})
        self.assertNotIn('SOURCE', self.stream_tags(third))
        _, _, document, _ = self.editor(third)
        self.assertEqual(self.option(document, 1, 'track_source')['value'], '')

    def test_source_does_not_disturb_description_or_comment(self):
        first = self.save(self.plain, {'1': {'track_description': 'About it', 'track_comment': 'Remark'}})
        second = self.save(first, {'1': {'track_source': 'Web'}})
        tags = self.stream_tags(second)
        self.assertEqual((tags['DESCRIPTION'], tags['COMMENT'], tags['SOURCE']), ('About it', 'Remark', 'Web'))

    def test_control_characters_are_refused_and_other_text_is_kept(self):
        movie, record, document, state = self.editor(self.plain)
        for bad in ('line\x00break', 'bell\x07'):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, 'control characters'):
                worker.prepare_track_property_edits(document, {'1': {'track_source': bad}}, state)
        edits, _ = worker.prepare_track_property_edits(document, {'1': {'track_source': 'Ünïcode · 字幕 & <x>'}}, state)
        self.assertEqual(edits[1]['track_source'][1], 'Ünïcode · 字幕 & <x>')
        saved = self.save(self.plain, {'1': {'track_source': 'Ünïcode · 字幕 & <x>'}})
        self.assertEqual(self.stream_tags(saved)['SOURCE'], 'Ünïcode · 字幕 & <x>')

    def test_nothing_else_in_the_file_changes_with_a_source_edit(self):
        before = media.picture_hashes(self.plain)
        saved = self.save(self.plain, {'1': {'track_source': 'Disc'}})
        self.assertEqual(media.picture_hashes(saved), before)
        self.assertEqual(self.stream_tags(saved, 0).get('language'), self.stream_tags(self.plain, 0).get('language'))

    def test_a_remux_into_mkv_keeps_it(self):
        output = self.work / 'again.mkv'
        worker.remux(self.sources[0], output, lambda _: None)
        self.assertEqual(self.stream_tags(output)['SOURCE'], 'Web (HBO)')

    def test_a_join_into_mkv_keeps_the_first_clips_tag(self):
        output = self.work / 'joined.mkv'
        with patch.object(worker, 'start_run_log', return_value=(self.work / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO) as printed:
            try:
                worker.run_join_job({'sources': [str(path) for path in self.sources], 'destination': str(output)})
            except SystemExit:
                self.fail(printed.getvalue()[-2000:])
        self.assertEqual(self.stream_tags(output)['SOURCE'], 'Web (HBO)')

    def test_going_to_mp4_or_mov_is_listed_before_the_job_with_the_value(self):
        phrases = worker.predicted_inventory_loss(self.sources[0], {'MP4': None, 'MOV': None, 'MKV': None})
        self.assertEqual(phrases['MP4'], ['audio track 2: track note Source (Web [HBO])'])
        self.assertEqual(phrases['MOV'], phrases['MP4'])
        self.assertNotIn('MKV', phrases)
        fields = worker.loss_fields(self.sources[0], {'MP4': {}, 'MKV': {}})
        item, = fields['lossItems']['MP4']
        self.assertEqual((item['kind'], item['detail'], item['value'], item['track']),
                         ('track-text', 'Track note "Source"', 'Web [HBO]', 2))
        self.assertIn('Not kept in MP4', item['effect'])
        self.assertEqual(item['severity'], loss_items.COSMETIC)
        self.assertNotIn('MKV', fields['lossItems'])
        self.assertEqual(worker.predicted_inventory_loss(self.plain, {'MP4': None}), {})

    def test_a_join_to_mp4_lists_it_for_the_first_clip(self):
        job = {'sources': [str(path) for path in self.sources], 'destination': str(self.work / 'joined.mp4')}
        items = worker.join_loss_items(job, [Path(path) for path in job['sources']],
                                       [worker.probe(Path(path)) for path in job['sources']],
                                       [ET.Element('Chapters') for _ in job['sources']])
        notes = [item for item in items if item['kind'] == 'track-text']
        self.assertEqual([(item['value'], item['file']) for item in notes], [('Web [HBO]', 'clip0.mkv')])

    def test_the_item_is_an_approved_id_and_its_value_never_changes_the_id(self):
        phrase, = worker.predicted_inventory_loss(self.sources[0], {'MP4': None})['MP4']
        item = loss_items.make_item(phrase, worker.probe(self.sources[0]), 'MP4', 'clip0.mkv')
        self.assertEqual(item['id'], 'audio track 2: track note Source')
        self.assertEqual(loss_items.classify(phrase)[0], 'track-text')


if __name__ == '__main__':
    unittest.main()
