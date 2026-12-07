# Checks the music tag writers for M4A, MP4, MOV, MKV and MKA (#391, D-245, D-246): what is written, that it reads back, and that
# nothing else in the file changes.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Generated files only (FFmpeg and MKVToolNix make and check them). No network.

The Matroska names are pinned here against the vetted Matroska tagging page (https://www.matroska.org/technical/tagging.html,
checked 7 December 2026): STANDARD holds the names that page defines, EXTENSION the Vorbis-style names Matroska has no word for."""
import copy
import json
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'tests'))
import library_metadata as library
import media_fixtures as media

REC = 'b1a9c0e9-d987-4042-ae91-78d6a3267d69'
REL = '1e477f68-c407-4eae-ad01-518528cedc2c'
GRP = 'f44f4f73-a714-31a1-a4b8-bfcaaf311f50'
ART = '83d91898-7763-47d7-b03b-b92132375c47'
RTK = '0f2d1c3a-7e0b-4c0e-9b1a-2f2f4d9d3a11'
MKVEXTRACT = shutil.which('mkvextract') or '/opt/homebrew/bin/mkvextract'
MKVPROPEDIT = shutil.which('mkvpropedit') or '/opt/homebrew/bin/mkvpropedit'
HAVE_MKV = Path(MKVEXTRACT).exists() and Path(MKVPROPEDIT).exists()

# The names the Matroska tagging page defines, and the level each is written at.
STANDARD = {'30': {'TITLE', 'ARTIST', 'PART_NUMBER', 'ISRC', 'GENRE'},
            '50': {'TITLE', 'ARTIST', 'TOTAL_PARTS', 'DATE_RELEASED', 'LABEL', 'CATALOG_NUMBER', 'BARCODE'}}
# Names Matroska does not define: Picard's Vorbis-style names, as MeedyaSuite uses them.
EXTENSION = {'30': {'MUSICBRAINZ_TRACKID', 'MUSICBRAINZ_RELEASETRACKID', 'MUSICBRAINZ_ARTISTID'},
             '50': {'DISCNUMBER', 'TOTALDISCS', 'ORIGINALDATE', 'MUSICBRAINZ_ALBUMID', 'MUSICBRAINZ_RELEASEGROUPID',
                    'MUSICBRAINZ_ALBUMARTISTID', 'MEEDYASUITE_LIBRARY_METADATA'}}


def full_record():
    record = library.new_music_record()
    record.update(title='Money', artist='Pink Floyd', album='The Dark Side of the Moon', album_artist='Pink Floyd',
                  track=2, track_total=10, disc=1, disc_total=2, date='1973-03-01', original_date='1973-03-01',
                  genres=['Rock', 'Progressive rock'], isrc='GBAYE7300030', label='Harvest', catalog_number='SHVL 804',
                  barcode='077774646421')
    record['ids'] = {'musicbrainz_recording': REC, 'musicbrainz_release': REL, 'musicbrainz_release_group': GRP,
                     'musicbrainz_artist': ART, 'musicbrainz_album_artist': ART, 'musicbrainz_release_track': RTK}
    return record


COMPARED = ('title', 'artist', 'album', 'album_artist', 'track', 'track_total', 'disc', 'disc_total', 'date',
            'original_date', 'genres', 'isrc', 'label', 'catalog_number', 'barcode', 'ids')


class Base(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.dir = Path(self.directory.name)


class NamesTests(Base):
    def test_only_known_fields_are_written(self):
        names = library.music_names_to_write(full_record())
        self.assertEqual(names['TRACKNUMBER'], ['2'])
        self.assertEqual(names['TOTALTRACKS'], ['10'])
        self.assertEqual(names['GENRE'], ['Rock', 'Progressive rock'])
        self.assertEqual(names['MUSICBRAINZ_TRACKID'], [REC])

    def test_empty_and_bad_values_are_left_out(self):
        record = library.new_music_record()
        record.update(title='Money', track=0, isrc='')
        record['ids'] = {'musicbrainz_recording': 'not-an-id'}
        self.assertEqual(library.music_names_to_write(record), {'TITLE': ['Money']})


class Mp4ItemsTests(Base):
    def test_music_atoms_and_media_kind(self):
        items = library.packaged_items([], full_record(), None)
        kinds = dict((k, v) for k, v in items if k != b'----')
        self.assertEqual(library._tag_text(kinds[b'\xa9nam']), 'Money')
        self.assertEqual(library._tag_text(kinds[b'\xa9gen']), 'Rock, Progressive rock')
        self.assertEqual(dict(library.atoms(kinds[b'stik']))[b'data'][8:], bytes([1]))
        self.assertEqual(dict(library.atoms(kinds[b'trkn']))[b'data'][8:], struct.pack('>HHHH', 0, 2, 10, 0))
        self.assertEqual(dict(library.atoms(kinds[b'disk']))[b'data'][8:], struct.pack('>HHH', 0, 1, 2))
        self.assertNotIn(b'hdvd', kinds)

    def test_a_video_is_a_music_video_and_the_person_can_change_it(self):
        resolution = {'width': 1920, 'height': 1080, 'quality': '1080-class'}
        kind = lambda record, res: dict(library.atoms(dict(library.packaged_items([], record, res))[b'stik']))[b'data'][8:]
        self.assertEqual(kind(full_record(), resolution), bytes([6]))
        changed = full_record()
        changed['media_kind'] = 9
        self.assertEqual(kind(changed, resolution), bytes([9]))
        self.assertEqual(kind(full_record(), None), bytes([1]))

    def test_freeform_names_agree_with_the_reader(self):
        items = library.packaged_items([], full_record(), None)
        written = {}
        for key, value in items:
            if key == b'----':
                parts = dict(library.atoms(value))
                written[parts[b'mean'][4:].decode() + ':' + parts[b'name'][4:].decode()] = library._tag_text(value)
        for vorbis, picard in library.MUSIC_ID_NAMES.items():
            self.assertIn('com.apple.iTunes:' + picard, written, picard)
        for name in library.MUSIC_OTHER_NAMES:
            self.assertIn('com.apple.iTunes:' + name, written, name)
        self.assertIn('org.meedyasuite.metadata:Library Metadata', written)

    def test_other_tags_stay_and_edited_empty_fields_clear(self):
        before = [(b'\xa9cmt', library.data('keep me')), (b'\xa9nam', library.data('Old')),
                  (b'----', library.freeform('Keep', 'x', b'com.example'))]
        record = full_record()
        record['label'] = ''
        after = library.packaged_items(before + [(b'----', library.freeform('LABEL', 'Old Label', b'com.apple.iTunes'))],
                                       record, None, edited_fields=('label',))
        kinds = [k for k, _ in after]
        self.assertIn(b'\xa9cmt', kinds)
        texts = [library._tag_text(v) for k, v in after if k == b'\xa9nam']
        self.assertEqual(texts, ['Money'])
        names = [dict(library.atoms(v))[b'name'][4:].decode() for k, v in after if k == b'----']
        self.assertIn('Keep', names)
        self.assertNotIn('LABEL', names)


@unittest.skipUnless(media.FFMPEG, 'FFmpeg is needed to make the sound files')
class M4aTests(Base):
    def sound(self, name='a.m4a'):
        path = self.dir / name
        subprocess.run([media.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=duration=1', str(path)], check=True)
        return path

    def picture(self, color):
        path = self.dir / (color + '.jpg')
        subprocess.run([media.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', f'color=c={color}:s=64x64', '-frames:v', '1',
                        str(path)], check=True)
        return path.read_bytes()

    def packets(self, path):
        return subprocess.run([media.FFMPEG, '-v', 'error', '-i', str(path), '-map', '0:a', '-c', 'copy', '-f', 'md5', '-'],
                              capture_output=True, text=True, check=True).stdout

    def test_write_read_back_and_nothing_else_changes(self):
        path = self.sound()
        library.write_mp4_tags(path, [(b'\xa9cmt', library.data('keep me'))], replace=True)
        before = self.packets(path)
        record = full_record()
        library.write_mp4(path, record, None, self.picture('red'))
        again = library.music_from_file(path)
        for field in COMPARED:
            self.assertEqual(again[field], record[field], field)
        tags = library.read_apple_tags(path)
        self.assertEqual(tags[b'\xa9cmt'], 'keep me')
        self.assertEqual(tags[b'stik'], 1)
        self.assertEqual(self.packets(path), before)

    def test_a_new_cover_goes_first_and_the_old_one_stays(self):
        path = self.sound()
        old, new = self.picture('blue'), self.picture('red')
        library.write_mp4_covers(path, [old], [{}])
        library.write_mp4(path, full_record(), None, new)
        with path.open('rb') as file:
            meta = library.inspect_mp4(file)[3]
        covers = [entry[8:] for kind, value in library.atoms(dict(meta)[b'ilst']) if kind == b'covr'
                  for name, entry in library.atoms(value) if name == b'data']
        self.assertEqual(covers, [new, old])

    def test_a_second_write_replaces_the_first(self):
        path = self.sound()
        record = full_record()
        library.write_mp4(path, record, None)
        record['title'] = 'Us and Them'
        library.write_mp4(path, record, None)
        again = library.music_from_file(path)
        self.assertEqual(again['title'], 'Us and Them')
        with path.open('rb') as file:
            meta = library.inspect_mp4(file)[3]
        titles = [k for k, _ in library.atoms(dict(meta)[b'ilst']) if k == b'\xa9nam']
        self.assertEqual(len(titles), 1)


def tags_of(path):
    """{level: {name: [text]}} of the file-level tags, read with mkvextract."""
    root = library.matroska_tags(path, MKVEXTRACT)
    found = {}
    for tag in root.findall('Tag'):
        level = library.matroska_tag_level(tag)
        if level is None:
            continue
        for simple in tag.iter('Simple'):
            found.setdefault(level, {}).setdefault(simple.findtext('Name'), []).append(simple.findtext('String'))
    return found, {library.matroska_tag_level(t): t.findtext('Targets/TargetType') for t in root.findall('Tag')}


@unittest.skipUnless(media.FFMPEG and HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
class MatroskaTests(Base):
    def sound(self, name='a.mka'):
        path = self.dir / name
        subprocess.run([media.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=duration=1', str(path)], check=True)
        return path

    def write(self, path, record):
        scratch = self.dir / 'scratch'
        scratch.mkdir(exist_ok=True)
        return library.write_matroska(path, record, scratch, (MKVPROPEDIT, MKVEXTRACT, None))

    def packets(self, path):
        return subprocess.run([media.FFMPEG, '-v', 'error', '-i', str(path), '-map', '0:a', '-c', 'copy', '-f', 'md5', '-'],
                              capture_output=True, text=True, check=True).stdout

    def test_names_and_levels_are_the_pinned_ones(self):
        groups = library.matroska_music_groups(full_record())
        self.assertEqual(sorted(groups), ['30', '50'])
        for level, (target, pairs) in groups.items():
            names = {name for name, _ in pairs}
            self.assertLessEqual(names, STANDARD[level] | EXTENSION[level], level)
            # Every name this app writes is either one the Matroska page defines or a listed extension.
        self.assertEqual({name for name, _ in groups['30'][1]}, STANDARD['30'] | EXTENSION['30'])
        self.assertEqual({name for name, _ in groups['50'][1]}, STANDARD['50'] | EXTENSION['50'])
        self.assertEqual((groups['30'][0], groups['50'][0]), ('TRACK', 'ALBUM'))
        # TOTAL_PARTS is the track total, at the album level (the page defines it for the level above the tracks).
        self.assertIn(('TOTAL_PARTS', '10'), groups['50'][1])
        self.assertIn(('PART_NUMBER', '2'), groups['30'][1])
        # The record label is the page's LABEL, not PUBLISHER.
        self.assertIn(('LABEL', 'Harvest'), groups['50'][1])
        self.assertNotIn('PUBLISHER', {name for name, _ in groups['50'][1]})

    def test_a_concert_is_a_concert_target_and_a_whole_album_has_one_level(self):
        record = full_record()
        record['concert'] = True
        self.assertEqual(library.matroska_music_groups(record)['50'][0], 'CONCERT')
        whole = library.new_music_record()
        whole.update(title='The Wall', album='The Wall', artist='Pink Floyd', date='1979-11-30')
        groups = library.matroska_music_groups(whole)
        self.assertEqual(sorted(groups), ['50'])
        self.assertIn(('TITLE', 'The Wall'), groups['50'][1])
        self.assertIn(('ARTIST', 'Pink Floyd'), groups['50'][1])

    def test_write_read_back_and_nothing_else_changes(self):
        path = self.sound()
        xml = self.dir / 'old.xml'
        xml.write_text('<?xml version="1.0"?><Tags><Tag><Targets><TargetTypeValue>50</TargetTypeValue></Targets>'
                       '<Simple><Name>MY_OWN_TAG</Name><String>keep</String></Simple></Tag></Tags>')
        subprocess.run([MKVPROPEDIT, str(path), '--tags', 'global:' + str(xml)], check=True, capture_output=True)
        before = self.packets(path)
        record = full_record()
        self.write(path, record)
        again = library.music_from_file(path, None, MKVEXTRACT)
        for field in COMPARED:
            # The reader keeps the release date to the day and reads PART_NUMBER and TOTAL_PARTS back as the track.
            self.assertEqual(again[field], record[field], field)
        found, targets = tags_of(path)
        self.assertEqual(found['50']['MY_OWN_TAG'], ['keep'])
        self.assertEqual((targets['30'], targets['50']), ('TRACK', 'ALBUM'))
        self.assertEqual(found['30']['PART_NUMBER'], ['2'])
        self.assertEqual(found['50']['TOTAL_PARTS'], ['10'])
        self.assertEqual(self.packets(path), before)

    def test_a_second_write_replaces_the_first(self):
        path = self.sound()
        record = full_record()
        self.write(path, record)
        record['title'], record['label'] = 'Us and Them', 'EMI'
        self.write(path, record)
        found, _ = tags_of(path)
        self.assertEqual(found['30']['TITLE'], ['Us and Them'])
        self.assertEqual(found['50']['LABEL'], ['EMI'])
        self.assertEqual(len(found['50']['MEEDYASUITE_LIBRARY_METADATA']), 1)

    def test_the_reader_reads_the_matroska_defined_names(self):
        # TOTAL_PARTS at the album level and LABEL both read back (the reader and the writer agree).
        xml = ET.fromstring('<Tags><Tag><Targets><TargetTypeValue>50</TargetTypeValue></Targets>'
                            '<Simple><Name>TOTAL_PARTS</Name><String>12</String></Simple>'
                            '<Simple><Name>LABEL</Name><String>Harvest</String></Simple></Tag></Tags>')
        names = library.music_names_from_matroska(xml)
        self.assertEqual((names['TOTALTRACKS'], names['LABEL']), (['12'], ['Harvest']))


if __name__ == '__main__':
    unittest.main()
