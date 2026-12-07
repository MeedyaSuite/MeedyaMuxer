# Checks the music tag writers for M4A, MP4, MOV, MKV and MKA (#391, D-245, D-246): what is written, that it reads back, and that
# nothing else in the file changes.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Generated files only (FFmpeg and MKVToolNix make and check them). No network.

The Matroska names are pinned here against the vetted Matroska tagging page (https://www.matroska.org/technical/tagging.html,
checked 7 December 2026): STANDARD holds the names that page defines, EXTENSION the Vorbis-style names Matroska has no word for."""
# copy is imported but not used in this file (NOTE: unused import).
import copy
# json is imported but not used in this file (NOTE: unused import).
import json
# shutil.which finds the MKVToolNix tools.
import shutil
# struct.pack builds the expected track and disc atom bytes.
import struct
# subprocess runs FFmpeg to make sound files and mkvpropedit to plant a tag.
import subprocess
# sys.path is edited below so src/ and tests/ modules import.
import sys
# tempfile gives every test its own scratch folder.
import tempfile
# unittest is the test framework.
import unittest
# ElementTree parses the Matroska tag XML text in one test.
import xml.etree.ElementTree as ET
# Path builds file locations.
from pathlib import Path

# Repository root (this file is in tests/).
ROOT = Path(__file__).resolve().parents[1]
# Put src/ on the import path for the worker modules.
sys.path.insert(0, str(ROOT / 'src'))
# Put tests/ on the import path for media_fixtures.
sys.path.insert(0, str(ROOT / 'tests'))
# library_metadata is the code under test: music record, MP4 atom writers, Matroska tag writers and readers.
import library_metadata as library
# media_fixtures says where FFmpeg is.
import media_fixtures as media

# Fixed MusicBrainz ids (recording, release, release group, artist) used in the sample record. test_music_tags_mp3_flac imports REC, REL, GRP and ART from test_music_record, not from here.
REC = 'b1a9c0e9-d987-4042-ae91-78d6a3267d69'
# Release id.
REL = '1e477f68-c407-4eae-ad01-518528cedc2c'
# Release group id.
GRP = 'f44f4f73-a714-31a1-a4b8-bfcaaf311f50'
# Artist id.
ART = '83d91898-7763-47d7-b03b-b92132375c47'
# A fixed MusicBrainz release-track id for the sample record.
RTK = '0f2d1c3a-7e0b-4c0e-9b1a-2f2f4d9d3a11'
# Find mkvextract (reads Matroska tags) on the path, or in the usual Homebrew folder.
MKVEXTRACT = shutil.which('mkvextract') or '/opt/homebrew/bin/mkvextract'
# Find mkvpropedit (edits Matroska tags in place) the same way.
MKVPROPEDIT = shutil.which('mkvpropedit') or '/opt/homebrew/bin/mkvpropedit'
# True only when both tools exist; the Matroska tests are skipped otherwise.
HAVE_MKV = Path(MKVEXTRACT).exists() and Path(MKVPROPEDIT).exists()

# The names the Matroska tagging page defines, and the level each is written at.
# The names the Matroska tagging page defines, and the level each is written at.
STANDARD = {'30': {'TITLE', 'ARTIST', 'PART_NUMBER', 'ISRC', 'GENRE'},
            '50': {'TITLE', 'ARTIST', 'TOTAL_PARTS', 'DATE_RELEASED', 'LABEL', 'CATALOG_NUMBER', 'BARCODE'}}
# Names Matroska does not define: Picard's Vorbis-style names, as MeedyaSuite uses them.
# Names Matroska does not define: Picard's Vorbis-style names, as MeedyaSuite uses them.
EXTENSION = {'30': {'MUSICBRAINZ_TRACKID', 'MUSICBRAINZ_RELEASETRACKID', 'MUSICBRAINZ_ARTISTID'},
             '50': {'DISCNUMBER', 'TOTALDISCS', 'ORIGINALDATE', 'MUSICBRAINZ_ALBUMID', 'MUSICBRAINZ_RELEASEGROUPID',
                    'MUSICBRAINZ_ALBUMARTISTID', 'MEEDYASUITE_LIBRARY_METADATA'}}


# Helper: a complete music record (Pink Floyd, Money) that every writer test uses.
def full_record():
    # A fresh empty record with every field set to its default.
    record = library.new_music_record()
    # Fill in text, number and list fields.
    record.update(title='Money', artist='Pink Floyd', album='The Dark Side of the Moon', album_artist='Pink Floyd',
                  track=2, track_total=10, disc=1, disc_total=2, date='1973-03-01', original_date='1973-03-01',
                  genres=['Rock', 'Progressive rock'], isrc='GBAYE7300030', label='Harvest', catalog_number='SHVL 804',
                  barcode='077774646421')
    # Attach the MusicBrainz ids the writers store as tags.
    record['ids'] = {'musicbrainz_recording': REC, 'musicbrainz_release': REL, 'musicbrainz_release_group': GRP,
                     'musicbrainz_artist': ART, 'musicbrainz_album_artist': ART, 'musicbrainz_release_track': RTK}
    # Return the record.
    return record


# The fields that must read back unchanged after a write.
COMPARED = ('title', 'artist', 'album', 'album_artist', 'track', 'track_total', 'disc', 'disc_total', 'date',
            'original_date', 'genres', 'isrc', 'label', 'catalog_number', 'barcode', 'ids')


# Shared base: gives every test its own scratch folder.
class Base(unittest.TestCase):
    # Before each test make a temporary folder.
    def setUp(self):
        # addCleanup deletes it after the test.
        self.directory = tempfile.TemporaryDirectory()
        # The folder as a Path.
        self.addCleanup(self.directory.cleanup)
        # The same folder as a Path.
        self.dir = Path(self.directory.name)


# Name tests: which record fields turn into tag names to write (Vorbis-style names), and which are left out (#391, D-245).
class NamesTests(Base):
    # Scenario: only known fields are written under their standard names, with the right text. A failure means a field is written under a wrong name or number format.
    def test_only_known_fields_are_written(self):
        # Build the names to write for the full record.
        names = library.music_names_to_write(full_record())
        # Track number 2 as text.
        self.assertEqual(names['TRACKNUMBER'], ['2'])
        # Total tracks.
        self.assertEqual(names['TOTALTRACKS'], ['10'])
        # Several genres stay a list.
        self.assertEqual(names['GENRE'], ['Rock', 'Progressive rock'])
        # The MusicBrainz recording id goes under MUSICBRAINZ_TRACKID.
        self.assertEqual(names['MUSICBRAINZ_TRACKID'], [REC])

    # Scenario: an empty text, a zero track and a malformed id are left out, so no junk tag is written. A failure means an empty or bad value overwrites a good tag.
    def test_empty_and_bad_values_are_left_out(self):
        # A new empty record.
        record = library.new_music_record()
        # Set a title, a zero track number and an empty ISRC.
        record.update(title='Money', track=0, isrc='')
        # An id that is not a UUID.
        record['ids'] = {'musicbrainz_recording': 'not-an-id'}
        # Only the title is written.
        self.assertEqual(library.music_names_to_write(record), {'TITLE': ['Money']})


# MP4 item tests: the Apple atom items built for M4A, MP4 and MOV files (iTunes style), without touching a file (#391, D-245).
class Mp4ItemsTests(Base):
    # Scenario: music atoms and the media kind are built and read back right. A failure means the title, genres, media kind, track and disc atoms have wrong content.
    def test_music_atoms_and_media_kind(self):
        # Build the items for the full record, with no existing items and no video size.
        items = library.packaged_items([], full_record(), None)
        # Collect the plain items (not the free-form ones) into a dictionary keyed by atom name.
        kinds = dict((k, v) for k, v in items if k != b'----')
# The title atom (copyright sign plus nam) reads as Money.
        self.assertEqual(library._tag_text(kinds[b'\xa9nam']), 'Money')
# The genre atom joins the genres into one text.
        self.assertEqual(library._tag_text(kinds[b'\xa9gen']), 'Rock, Progressive rock')
# Media kind (stik) is 1, which means music.
        self.assertEqual(dict(library.atoms(kinds[b'stik']))[b'data'][8:], bytes([1]))
# The track atom holds 0, track 2, total 10, 0 as four big-endian 16-bit numbers.
        self.assertEqual(dict(library.atoms(kinds[b'trkn']))[b'data'][8:], struct.pack('>HHHH', 0, 2, 10, 0))
# The disc atom holds 0, disc 1, total 2 as three big-endian 16-bit numbers.
        self.assertEqual(dict(library.atoms(kinds[b'disk']))[b'data'][8:], struct.pack('>HHH', 0, 1, 2))
# A music file has no HD-video flag atom.
        self.assertNotIn(b'hdvd', kinds)

    # Scenario: a file with a 1080-class picture becomes a music video (media kind 6), the person's own choice overrides it, and no picture gives plain music (1). A failure means the media kind is wrong.
    def test_a_video_is_a_music_video_and_the_person_can_change_it(self):
# The picture size facts of a 1080-class video.
        resolution = {'width': 1920, 'height': 1080, 'quality': '1080-class'}
# A small function that builds the items for a record and returns the media kind byte.
        kind = lambda record, res: dict(library.atoms(dict(library.packaged_items([], record, res))[b'stik']))[b'data'][8:]
# With a 1080 picture the kind is 6, which means music video.
        self.assertEqual(kind(full_record(), resolution), bytes([6]))
# Make a second record.
        changed = full_record()
# The person picks kind 9.
        changed['media_kind'] = 9
# The person's own choice wins over the automatic one.
        self.assertEqual(kind(changed, resolution), bytes([9]))
# With no picture it is plain music (1).
        self.assertEqual(kind(full_record(), None), bytes([1]))

    # Scenario: the free-form atoms written (com.apple.iTunes names, and the app's own metadata) match the names the reader looks for. A failure means a field is written but never read back.
    def test_freeform_names_agree_with_the_reader(self):
        # Build the items.
        items = library.packaged_items([], full_record(), None)
        # Collect names written.
        written = {}
        # Walk the items.
        for key, value in items:
            # Only free-form atoms (----).
            if key == b'----':
                # Split into mean (owner) and name atoms.
                parts = dict(library.atoms(value))
                # Key: owner then name; value: the text.
                written[parts[b'mean'][4:].decode() + ':' + parts[b'name'][4:].decode()] = library._tag_text(value)
        # Each MusicBrainz name the reader uses must have been written.
        for vorbis, picard in library.MUSIC_ID_NAMES.items():
            # Check each one.
            self.assertIn('com.apple.iTunes:' + picard, written, picard)
        # So must the other music names.
        for name in library.MUSIC_OTHER_NAMES:
            # Check each one.
            self.assertIn('com.apple.iTunes:' + name, written, name)
        # And the app's own library metadata under its own owner name.
        self.assertIn('org.meedyasuite.metadata:Library Metadata', written)

    # Scenario: other tags stay, and a field the person emptied is removed. Existing comment and the free-form Keep stay; the old title is replaced; the old LABEL free-form is removed because its edit left it empty. A failure means edits delete the person's other tags or leave stale ones.
    def test_other_tags_stay_and_edited_empty_fields_clear(self):
# Existing items: a comment, an old title and a free-form tag called Keep.
        before = [(b'\xa9cmt', library.data('keep me')), (b'\xa9nam', library.data('Old')),
                  (b'----', library.freeform('Keep', 'x', b'com.example'))]
        # The full sample record.
        record = full_record()
        # The person emptied the label field.
        record['label'] = ''
        # Rewrite with an old LABEL free-form tag added and the label marked as edited, so the empty value clears it.
        after = library.packaged_items(before + [(b'----', library.freeform('LABEL', 'Old Label', b'com.apple.iTunes'))],
                                       record, None, edited_fields=('label',))
        # Atom names after.
        kinds = [k for k, _ in after]
        # The comment stays.
        self.assertIn(b'\xa9cmt', kinds)
        # Title texts after.
        texts = [library._tag_text(v) for k, v in after if k == b'\xa9nam']
        # Only the new title.
        self.assertEqual(texts, ['Money'])
        # Free-form names after.
        names = [dict(library.atoms(v))[b'name'][4:].decode() for k, v in after if k == b'----']
        # Keep stays.
        self.assertIn('Keep', names)
        # LABEL is gone.
        self.assertNotIn('LABEL', names)


# M4A tests: the real writer on a generated sound file: tags written and read back, other tags kept, covers added, and the audio packets untouched (#391, D-245). Skipped without FFmpeg.
@unittest.skipUnless(media.FFMPEG, 'FFmpeg is needed to make the sound files')
class M4aTests(Base):
    # Helper: a one-second sine tone M4A file.
    def sound(self, name='a.m4a'):
        # Where it goes.
        path = self.dir / name
        # FFmpeg makes the file; the output name decides the container.
        subprocess.run([media.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=duration=1', str(path)], check=True)
        # Return the path.
        return path

    # Helper: a 64x64 one-colour JPEG in bytes.
    def picture(self, color):
        # Where it goes.
        path = self.dir / (color + '.jpg')
        # FFmpeg draws one frame.
        subprocess.run([media.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', f'color=c={color}:s=64x64', '-frames:v', '1',
                        str(path)], check=True)
        # Return its bytes.
        return path.read_bytes()

    # Helper: a checksum of the audio packets, copied without decoding. Two equal checksums mean the sound is bit for bit the same.
    def packets(self, path):
        # Run FFmpeg with the md5 output and return its text.
        return subprocess.run([media.FFMPEG, '-v', 'error', '-i', str(path), '-map', '0:a', '-c', 'copy', '-f', 'md5', '-'],
                              capture_output=True, text=True, check=True).stdout

    # Scenario: the writer writes the tags, reads them back, keeps an existing comment and does not change the audio packets. A failure means the sound is altered by tagging.
    def test_write_read_back_and_nothing_else_changes(self):
        # A new sound file.
        path = self.sound()
        # Plant a comment ('keep me'), replacing any existing items.
        library.write_mp4_tags(path, [(b'\xa9cmt', library.data('keep me'))], replace=True)
        # Checksum of the audio before.
        before = self.packets(path)
        # Full record.
        record = full_record()
        # Write the record and a red cover.
        library.write_mp4(path, record, None, self.picture('red'))
        # Read it as a record.
        again = library.music_from_file(path)
        # Each compared field matches.
        for field in COMPARED:
            # Each compared field must come back equal; the field name is the failure message.
            self.assertEqual(again[field], record[field], field)
        # Read the raw Apple tags.
        tags = library.read_apple_tags(path)
        # The planted comment is still there.
        self.assertEqual(tags[b'\xa9cmt'], 'keep me')
        # Media kind 1, music.
        self.assertEqual(tags[b'stik'], 1)
        # The audio is unchanged.
        self.assertEqual(self.packets(path), before)

    # Scenario: a new cover is written first and the old cover stays second. A failure means the old cover moves first and becomes the one shown.
    def test_a_new_cover_goes_first_and_the_old_one_stays(self):
        # A new sound file.
        path = self.sound()
        # A blue old cover and a red new one.
        old, new = self.picture('blue'), self.picture('red')
        # Plant the old cover.
        library.write_mp4_covers(path, [old], [{}])
        # Write with the new cover.
        library.write_mp4(path, full_record(), None, new)
        # Open the file.
        with path.open('rb') as file:
            # Read the meta box from the file's atom tree.
            meta = library.inspect_mp4(file)[3]
        # Collect every picture in the cover atom, in order.
        covers = [entry[8:] for kind, value in library.atoms(dict(meta)[b'ilst']) if kind == b'covr'
                  for name, entry in library.atoms(value) if name == b'data']
        # The new cover first and the old second.
        self.assertEqual(covers, [new, old])

    # Scenario: writing twice replaces the first write, not adds to it. A failure means a second tag edit leaves two titles.
    def test_a_second_write_replaces_the_first(self):
        # A new sound file.
        path = self.sound()
        # Full record.
        record = full_record()
        # First write.
        library.write_mp4(path, record, None)
        # Change the title.
        record['title'] = 'Us and Them'
        # Second write.
        library.write_mp4(path, record, None)
        # Read it back.
        again = library.music_from_file(path)
        # The new title.
        self.assertEqual(again['title'], 'Us and Them')
        # Open the file.
        with path.open('rb') as file:
            # Read the meta box.
            meta = library.inspect_mp4(file)[3]
        # Find title atoms.
        titles = [k for k, _ in library.atoms(dict(meta)[b'ilst']) if k == b'\xa9nam']
        # Only one.
        self.assertEqual(len(titles), 1)


# Helper: the tags of a Matroska file read with mkvextract, as {level: {name: [values]}}, plus the target type at each level.
def tags_of(path):
    """{level: {name: [text]}} of the file-level tags, read with mkvextract."""
    # Extract the tags as an XML tree.
    root = library.matroska_tags(path, MKVEXTRACT)
    # The dictionary of what was found.
    found = {}
    # Each tag element.
    for tag in root.findall('Tag'):
        # The level (30 or 50) of this tag, or None.
        level = library.matroska_tag_level(tag)
        # Skip tags we do not handle.
        if level is None:
            # Move on.
            continue
        # Each simple name and value in the tag.
        for simple in tag.iter('Simple'):
            # Add the value under its level and name.
            found.setdefault(level, {}).setdefault(simple.findtext('Name'), []).append(simple.findtext('String'))
    # Return the values and the target type of each level.
    return found, {library.matroska_tag_level(t): t.findtext('Targets/TargetType') for t in root.findall('Tag')}


# Matroska tests: the real writer on a generated MKA file: which names go at which level, other tags kept, a second write replaces the first, and the sound is untouched (#391, D-245). Skipped without FFmpeg and MKVToolNix.
@unittest.skipUnless(media.FFMPEG and HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
class MatroskaTests(Base):
    # Helper: a one-second sine tone MKA file.
    def sound(self, name='a.mka'):
        # Where it goes.
        path = self.dir / name
        # FFmpeg makes the file.
        subprocess.run([media.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=duration=1', str(path)], check=True)
        # Return the path.
        return path

    # Helper: write the record into the file with the MKVToolNix tools.
    def write(self, path, record):
        # A scratch folder for the writer's temporary files.
        scratch = self.dir / 'scratch'
        # Create it.
        scratch.mkdir(exist_ok=True)
        # Call the writer with the paths of mkvpropedit and mkvextract (and no third tool).
        return library.write_matroska(path, record, scratch, (MKVPROPEDIT, MKVEXTRACT, None))

    # Helper: the MD5 of the file's audio packets, copied without decoding, to prove the sound is unchanged.
    def packets(self, path):
        # ffmpeg -c copy -f md5 prints one hash of all audio packets.
        return subprocess.run([media.FFMPEG, '-v', 'error', '-i', str(path), '-map', '0:a', '-c', 'copy', '-f', 'md5', '-'],
                              capture_output=True, text=True, check=True).stdout

    # Scenario: the groups of names are the pinned ones: levels 30 and 50 only, each name from the standard or extension list, and the key cases (TOTAL_PARTS at album level, LABEL not PUBLISHER). A failure means names no longer match the Matroska tagging page.
    def test_names_and_levels_are_the_pinned_ones(self):
        # Build the groups for the full record.
        groups = library.matroska_music_groups(full_record())
        # Only the track and album levels (30 and 50) are used.
        self.assertEqual(sorted(groups), ['30', '50'])
        # For each level, its target type and its pairs of names and values.
        for level, (target, pairs) in groups.items():
            # Names at that level.
            names = {name for name, _ in pairs}
            # All must be in the standard or extension lists.
            self.assertLessEqual(names, STANDARD[level] | EXTENSION[level], level)
            # Every name this app writes is either one the Matroska page defines or a listed extension.
        # The names at track level are exactly the pinned ones.
        self.assertEqual({name for name, _ in groups['30'][1]}, STANDARD['30'] | EXTENSION['30'])
        # And at album level.
        self.assertEqual({name for name, _ in groups['50'][1]}, STANDARD['50'] | EXTENSION['50'])
        # Track level is TRACK and album level is ALBUM.
        self.assertEqual((groups['30'][0], groups['50'][0]), ('TRACK', 'ALBUM'))
        # TOTAL_PARTS is the track total, at the album level (the page defines it for the level above the tracks).
        # The total is 10.
        self.assertIn(('TOTAL_PARTS', '10'), groups['50'][1])
        # The part number is 2 at track level.
        self.assertIn(('PART_NUMBER', '2'), groups['30'][1])
        # The record label is the page's LABEL, not PUBLISHER.
        # Label Harvest.
        self.assertIn(('LABEL', 'Harvest'), groups['50'][1])
        # PUBLISHER is not used.
        self.assertNotIn('PUBLISHER', {name for name, _ in groups['50'][1]})

    # Scenario: a concert uses the CONCERT target, and an album with no track facts has only the album level. A failure means the wrong target type is written.
    def test_a_concert_is_a_concert_target_and_a_whole_album_has_one_level(self):
        # Full record.
        record = full_record()
        # Mark it a concert.
        record['concert'] = True
        # The album level target is CONCERT.
        self.assertEqual(library.matroska_music_groups(record)['50'][0], 'CONCERT')
        # A record with only album facts.
        whole = library.new_music_record()
        # Fill it.
        whole.update(title='The Wall', album='The Wall', artist='Pink Floyd', date='1979-11-30')
        # Build the groups.
        groups = library.matroska_music_groups(whole)
        # Only level 50.
        self.assertEqual(sorted(groups), ['50'])
        # The title is there.
        self.assertIn(('TITLE', 'The Wall'), groups['50'][1])
        # The artist is there.
        self.assertIn(('ARTIST', 'Pink Floyd'), groups['50'][1])

    # Scenario: write, read back, keep an unrelated tag the person already had, and do not change the audio. A failure means tag writing damages other data or the sound.
    def test_write_read_back_and_nothing_else_changes(self):
        # A new sound file.
        path = self.sound()
        # Where the planted tag XML goes.
        xml = self.dir / 'old.xml'
        # Plant a tag the writer must not remove.
        xml.write_text('<?xml version="1.0"?><Tags><Tag><Targets><TargetTypeValue>50</TargetTypeValue></Targets>'
                       '<Simple><Name>MY_OWN_TAG</Name><String>keep</String></Simple></Tag></Tags>')
        # Plant it with mkvpropedit.
        subprocess.run([MKVPROPEDIT, str(path), '--tags', 'global:' + str(xml)], check=True, capture_output=True)
        # Audio checksum before.
        before = self.packets(path)
        # Full record.
        record = full_record()
        # Write it.
        self.write(path, record)
        # Read it back as a record.
        again = library.music_from_file(path, None, MKVEXTRACT)
        # Each compared field.
        for field in COMPARED:
            # The reader keeps the release date to the day and reads PART_NUMBER and TOTAL_PARTS back as the track.
            # Read the raw tags.
            self.assertEqual(again[field], record[field], field)
        # The planted tag is still there.
        found, targets = tags_of(path)
        # Track and album target types.
        self.assertEqual(found['50']['MY_OWN_TAG'], ['keep'])
        # Track number is 2.
        self.assertEqual((targets['30'], targets['50']), ('TRACK', 'ALBUM'))
        # Total parts is 10.
        self.assertEqual(found['30']['PART_NUMBER'], ['2'])
        # Audio unchanged.
        self.assertEqual(found['50']['TOTAL_PARTS'], ['10'])
        # The audio packets must be unchanged.
        self.assertEqual(self.packets(path), before)

    # Scenario: a second write replaces the first, with one library-metadata blob. A failure means duplicates build up.
    def test_a_second_write_replaces_the_first(self):
        # A new sound file.
        path = self.sound()
        # Full record.
        record = full_record()
        # First write.
        self.write(path, record)
        # Change the title and label.
        record['title'], record['label'] = 'Us and Them', 'EMI'
        # Second write.
        self.write(path, record)
        # Read the tags.
        found, _ = tags_of(path)
        # The new title.
        self.assertEqual(found['30']['TITLE'], ['Us and Them'])
        # The new label.
        self.assertEqual(found['50']['LABEL'], ['EMI'])
        # Only one library-metadata blob.
        self.assertEqual(len(found['50']['MEEDYASUITE_LIBRARY_METADATA']), 1)

    # Scenario: the reader understands the names Matroska defines (TOTAL_PARTS at album level, and LABEL). A failure means the reader and the writer disagree on the names.
    def test_the_reader_reads_the_matroska_defined_names(self):
        # TOTAL_PARTS at the album level and LABEL both read back (the reader and the writer agree).
        # A small tags XML with those two names.
        xml = ET.fromstring('<Tags><Tag><Targets><TargetTypeValue>50</TargetTypeValue></Targets>'
                            '<Simple><Name>TOTAL_PARTS</Name><String>12</String></Simple>'
                            '<Simple><Name>LABEL</Name><String>Harvest</String></Simple></Tag></Tags>')
        # Parse the names.
        names = library.music_names_from_matroska(xml)
        # TOTALTRACKS is 12 and LABEL is Harvest.
        self.assertEqual((names['TOTALTRACKS'], names['LABEL']), (['12'], ['Harvest']))


# Run the tests when the file is executed directly.
if __name__ == '__main__':
    # unittest.main finds and runs the classes above.
    unittest.main()
