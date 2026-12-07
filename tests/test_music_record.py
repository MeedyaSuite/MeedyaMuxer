# Checks the music record: tags read from M4A, MP3, FLAC and MKA files into one record, and the file-name guesser.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Generated files only: MP3 and FLAC tags are built here byte by byte, M4A and MKA files are made with FFmpeg and
tagged with this app's own writer and mkvpropedit. No network."""
# json writes the saved-record text used in the M4A test.
import json
# shutil.which finds the MKVToolNix programs on the PATH.
import shutil
# struct packs numbers into the exact byte layouts the tag formats use.
import struct
# subprocess runs FFmpeg and mkvpropedit to make real sound files.
import subprocess
# sys.path is edited below so the project's own modules can be imported.
import sys
# tempfile gives each test its own throwaway folder.
import tempfile
# unittest is the test framework.
import unittest
# Path is used for the repository root and the generated files.
from pathlib import Path

# The repository root: this file is tests/<name>.py, so parents[1] is the folder above tests.
ROOT = Path(__file__).resolve().parents[1]
# Put src first on the import path so the real library module is imported.
sys.path.insert(0, str(ROOT / 'src'))
# Put tests on the path for the shared media_fixtures helper.
sys.path.insert(0, str(ROOT / 'tests'))
# library_metadata holds the readers under test (from_embedded, music_from_file, music_from_filename).
import library_metadata as library
# media_fixtures finds FFmpeg (media.FFMPEG is None when it is missing).
import media_fixtures as media

# A MusicBrainz recording ID (one specific song), made up in the UUID shape.
REC = 'b1a9c0e9-d987-4042-ae91-78d6a3267d69'
# A MusicBrainz release ID (one specific edition of an album).
REL = '1e477f68-c407-4eae-ad01-518528cedc2c'
# A MusicBrainz release-group ID (the album as a whole, across editions).
GRP = 'f44f4f73-a714-31a1-a4b8-bfcaaf311f50'
# A MusicBrainz artist ID.
ART = '83d91898-7763-47d7-b03b-b92132375c47'
# Where mkvextract is: from the PATH, else the Homebrew location; tests that need it skip when it is absent.
MKVEXTRACT = shutil.which('mkvextract') or '/opt/homebrew/bin/mkvextract'
# Where mkvpropedit (which writes Matroska tags) is, found the same way.
MKVPROPEDIT = shutil.which('mkvpropedit') or '/opt/homebrew/bin/mkvpropedit'


# Helpers that build tag bytes by hand, so the readers are tested against exact bytes rather than against files this app wrote itself.
# ---------------------------------------------------------------- building tags by hand

# One ID3v2 frame; the size is plain in v2.3 and syncsafe in v2.4.
# A frame is the unit of an ID3 tag: a 4-letter name, a size, two flag bytes, then the body.
# One ID3v2 frame; the size is plain in v2.3 and syncsafe in v2.4.
def frame(identifier, body, version=3):
    # v2.3 stores the size as a plain big-endian 32-bit number (struct '>I'); v2.4 stores it as four bytes of 7 bits each (syncsafe, top bit always 0).
    size = struct.pack('>I', len(body)) if version == 3 else bytes(
        [(len(body) >> 21) & 127, (len(body) >> 14) & 127, (len(body) >> 7) & 127, len(body) & 127])
    # Frame = name + size + two zero flag bytes + body.
    return identifier.encode() + size + b'\0\0' + body


# A whole ID3v2 tag with padding.
# The 10-byte tag header is 'ID3', the version, a flags byte and a syncsafe size of everything after the header.
# A whole ID3v2 tag with padding.
def tag(frames, version=3):
    # Join the frames and add 32 zero bytes of padding (players expect room to rewrite).
    data = b''.join(frames) + b'\0' * 32
    # The size the header must state.
    n = len(data)
    # Header: 'ID3', major version, revision 0, flags 0, then the size as four 7-bit bytes, then the data.
    return b'ID3' + bytes([version, 0, 0]) + bytes([(n >> 21) & 127, (n >> 14) & 127, (n >> 7) & 127, n & 127]) + data


# A text frame in Latin-1 (v2.3) or UTF-8 (v2.4); several strings are separated by a NUL.
# The first body byte is the text-encoding marker: 0 is ISO-8859-1, 3 is UTF-8.
# A text frame in Latin-1 (v2.3) or UTF-8 (v2.4); several strings are separated by a NUL.
def text(identifier, *values, version=3):
    # Choose the encoding marker to match the version.
    encoding = 0 if version == 3 else 3
    # Marker byte, then the values joined by NUL bytes and encoded to match.
    return frame(identifier, bytes([encoding]) + b'\0'.join(v.encode('latin-1' if version == 3 else 'utf-8') for v in values), version)


# A user text frame in UTF-16 with a byte-order mark: the description, then the value.
# This is how tools store names such as 'MusicBrainz Album Id' that have no frame of their own.
# A user text frame in UTF-16 with a byte-order mark: the description, then the value.
def txxx(description, value, version=3):
    # A small encoder: BOM FF FE (little-endian UTF-16), the text, then a two-byte NUL end.
    utf16 = lambda s: b'\xff\xfe' + s.encode('utf-16-le') + b'\0\0'
    # Encoding marker 1 means UTF-16 with BOM; the description comes first, then the value.
    return frame('TXXX', b'\x01' + utf16(description) + utf16(value), version)


# A FLAC file: marker, one empty STREAMINFO block, then a comment block that is last.
# The file is not playable audio; it is just enough structure for the tag reader.
# A FLAC file: marker, one empty STREAMINFO block, then a comment block that is last.
def flac(comments):
    # The vendor text every Vorbis comment block starts with.
    vendor = b'test'
    # Comment block body: vendor length and text, then the count of comments (little-endian 32-bit numbers).
    body = struct.pack('<I', len(vendor)) + vendor + struct.pack('<I', len(comments))
    # Add each comment as length plus UTF-8 text.
    for line in comments:
        # Comments are UTF-8 'NAME=value' text.
        raw = line.encode('utf-8')
        # Little-endian length, then the bytes.
        body += struct.pack('<I', len(raw)) + raw
    # 'fLaC' marker; a 34-byte STREAMINFO block (type 0, not last) with a zero body of the standard size.
    return (b'fLaC' + bytes([0x00]) + (34).to_bytes(3, 'big') + bytes(34) +
            # Then block type 4 (Vorbis comment) with the last-block bit set (0x84), its 3-byte length, its body, and some junk bytes standing in for audio.
            bytes([0x84]) + len(body).to_bytes(3, 'big') + body + b'\xff\xf8' * 8)


# Common base for the tests here: every test gets a throwaway folder and a helper to write a file into it.
class Base(unittest.TestCase):
    # Runs before each test.
    def setUp(self):
        # Create the temporary folder.
        self.directory = tempfile.TemporaryDirectory()
        # Delete it after the test, even on failure.
        self.addCleanup(self.directory.cleanup)
        # Keep its path as a Path object.
        self.dir = Path(self.directory.name)

    # Write bytes to a named file in the test folder and return its path.
    def write(self, name, data):
        # Build the full path.
        path = self.dir / name
        # Write the bytes in one call.
        path.write_bytes(data)
        # Hand the path back.
        return path


# Protects reading MP3 (ID3v2) tags into the music record: both tag versions, genres, IDs, and what happens to bad values.
# A failure means songs would show wrong or missing tags in the library.
class Mp3Tests(Base):
    # Scenario: a full ID3v2.3 tag; every field of the record must be filled correctly. A failure means a field is read from the wrong frame or not converted.
    def test_id3v23_tags(self):
        # Write an MP3 with all the frames, followed by fake audio bytes (an MPEG sync pattern repeated).
        path = self.write('a.mp3', tag([
            text('TIT2', 'Comfortably Numb'), text('TPE1', 'Pink Floyd'), text('TALB', 'The Wall'),
            text('TPE2', 'Pink Floyd'), text('TRCK', '6/26'), text('TPOS', '2/2'), text('TYER', '1979'),
            text('TORY', '1979'), text('TCON', '(17)Rock'), text('TSRC', 'GB-AYE-79-00498'), text('TPUB', 'Harvest'),
            txxx('CATALOGNUMBER', 'SHDW 411'), txxx('BARCODE', '077774646421'),
            txxx('MusicBrainz Album Id', REL), txxx('MusicBrainz Release Group Id', GRP),
            txxx('MusicBrainz Artist Id', ART),
            frame('UFID', b'http://musicbrainz.org\0' + REC.encode('ascii'))]) + b'\xff\xfb' * 50)
        # Read it the way the app reads any file (from_embedded picks the reader by file type).
        record = library.from_embedded(path)
        # It must be treated as music.
        self.assertEqual(record['type'], 'music')
        # Title, artist, album and album artist come from TIT2, TPE1, TALB and TPE2.
        self.assertEqual((record['title'], record['artist'], record['album'], record['album_artist']),
                         ('Comfortably Numb', 'Pink Floyd', 'The Wall', 'Pink Floyd'))
        # '6/26' and '2/2' must be split into number and total.
        self.assertEqual((record['track'], record['track_total'], record['disc'], record['disc_total']), (6, 26, 2, 2))
        # Date comes from TYER and original date from TORY (v2.3 year frames).
        self.assertEqual((record['date'], record['original_date']), ('1979', '1979'))
        # The '(17)' prefix is an old numeric genre code and is stripped, leaving 'Rock' as given.
        self.assertEqual(record['genres'], ['Rock'])
        # The ISRC (a recording code) is stored without its dashes; the label comes from TPUB.
        self.assertEqual((record['isrc'], record['label'], record['catalog_number'], record['barcode']),
                         ('GBAYE7900498', 'Harvest', 'SHDW 411', '077774646421'))
        # The four MusicBrainz IDs are collected under readable names; the recording ID comes from the UFID frame.
        self.assertEqual(record['ids'], {'musicbrainz_recording': REC, 'musicbrainz_release': REL,
                                         'musicbrainz_release_group': GRP, 'musicbrainz_artist': ART})
        # A clean read must not carry an error note.
        self.assertNotIn('read_error', record)

    # Scenario: v2.4 uses UTF-8 text, several genres in one frame, and a full timestamp in TDRC. A failure means accents break or the date is not cut to the day.
    def test_id3v24_utf8_and_two_genres(self):
        # Write a v2.4 tag with non-ASCII names.
        path = self.write('b.mp3', tag([text('TIT2', 'Café', version=4), text('TPE1', 'Björk', version=4),
                                        text('TCON', 'Rock', 'Pop', version=4), text('TDRC', '2011-03-07T10:00', version=4)],
                                       version=4))
        # Read it with the music reader.
        record = library.music_from_file(path)
        # Accents survive and the time of day is cut from the date.
        self.assertEqual((record['title'], record['artist'], record['date']), ('Café', 'Björk', '2011-03-07'))
        # The two values in one genre frame become two genres, in order.
        self.assertEqual(record['genres'], ['Rock', 'Pop'])

    # Scenario: a bad ISRC and IDs that are not valid. A failure means bad data is 'fixed' silently or invented.
    def test_a_bad_id_or_isrc_is_left_out_not_repaired(self):
        # Write a bad ISRC, an upper-case release ID and an artist ID that is not a UUID.
        path = self.write('c.mp3', tag([text('TSRC', 'nope'), txxx('MusicBrainz Album Id', REL.upper()),
                                        txxx('MusicBrainz Artist Id', 'not-an-id')]))
        # Read it.
        record = library.music_from_file(path)
        # A bad ISRC is left blank, not repaired.
        self.assertEqual(record['isrc'], '')
        # An upper-case ID is the same ID and is lowered; one that is not a UUID is dropped.
        # Only the release ID remains, in lower case.
        self.assertEqual(record['ids'], {'musicbrainz_release': REL})

    # Scenario: an MP3 with no tag at all. A failure means a crash or made-up values.
    def test_no_tag_gives_an_empty_record(self):
        # Read a file that is only fake audio bytes.
        record = library.music_from_file(self.write('d.mp3', b'\xff\xfb' * 100))
        # It is still a music record, with empty title and artist.
        self.assertEqual((record['type'], record['title'], record['artist']), ('music', '', ''))
        # No IDs.
        self.assertEqual(record['ids'], {})

    # Scenario: a tag version the reader refuses. A failure means the error would be raised to the caller instead of being noted on the record.
    def test_a_tag_the_reader_refuses_is_reported_not_raised(self):
        # An ID3v2.2 tag cannot be rewritten, so it is refused with a reason.
        # A minimal ID3v2.2 header followed by padding.
        path = self.write('e.mp3', b'ID3\x02\x00\x00\x00\x00\x00\x10' + bytes(16))
        # Read it.
        record = library.music_from_file(path)
        # No title was read.
        self.assertEqual(record['title'], '')
        # The reason names ID3v2.2.
        self.assertIn('ID3v2.2', record['read_error'])


# Protects reading Vorbis comments from FLAC files into the music record.
class FlacTests(Base):
    # Scenario: a FLAC with the usual comments including repeated genres and mixed-case names. A failure means fields or IDs are lost.
    def test_vorbis_comments(self):
        # Write the FLAC with all the comments.
        path = self.write('a.flac', flac([
            'TITLE=Money', 'ARTIST=Pink Floyd', 'ALBUM=The Dark Side of the Moon', 'ALBUMARTIST=Pink Floyd',
            'TRACKNUMBER=2', 'TOTALTRACKS=10', 'DISCNUMBER=1/1', 'DATE=1973-03-01', 'ORIGINALDATE=1973',
            'GENRE=Rock', 'GENRE=Prog', 'GENRE=Rock', 'ISRC=GBAYE7300030', 'LABEL=Harvest', 'CATALOGNUMBER=SHVL 804',
            'BARCODE=5099902987614', 'MUSICBRAINZ_TRACKID=' + REC, 'MUSICBRAINZ_ALBUMID=' + REL,
            'MUSICBRAINZ_RELEASEGROUPID=' + GRP, 'musicbrainz_artistid=' + ART, 'COMMENT=hello']))
        # Read it.
        record = library.from_embedded(path)
        # It must be music.
        self.assertEqual(record['type'], 'music')
        # Title, album, track number and total from TITLE, ALBUM, TRACKNUMBER and TOTALTRACKS.
        self.assertEqual((record['title'], record['album'], record['track'], record['track_total']),
                         ('Money', 'The Dark Side of the Moon', 2, 10))
        # 'DISCNUMBER=1/1' is split into disc and total.
        self.assertEqual((record['disc'], record['disc_total']), (1, 1))
        # Repeated genres are kept once, in order.
        # The duplicate Rock is dropped; order is kept.
        self.assertEqual(record['genres'], ['Rock', 'Prog'])
        # The lower-case 'musicbrainz_artistid' is still found (field names are not case sensitive).
        self.assertEqual(record['ids']['musicbrainz_artist'], ART)
        # COMMENT is carried over.
        self.assertEqual(record['comment'], 'hello')
        # A full date is kept as given.
        self.assertEqual(record['date'], '1973-03-01')

    # Scenario: a FLAC with no comments. A failure means a crash or invented values.
    def test_a_flac_with_no_comments_is_an_empty_record(self):
        # Read it.
        record = library.music_from_file(self.write('b.flac', flac([])))
        # Empty title, no genres, no IDs.
        self.assertEqual((record['title'], record['genres'], record['ids']), ('', [], {}))

    # Scenario: a file named .flac that is really something else. A failure means the problem is raised or ignored instead of reported.
    def test_not_a_flac_is_reported(self):
        # A RIFF header (a WAV file) is not FLAC.
        record = library.music_from_file(self.write('c.flac', b'RIFF....'))
        # The record carries the reason 'not FLAC'.
        self.assertIn('not FLAC', record['read_error'])


# Protects reading tags from real M4A and MKA files, made with FFmpeg and tagged by this app or MKVToolNix.
# It proves the reader and the app's own writer agree.
# Skipped when FFmpeg is not installed, because real sound files are needed.
@unittest.skipUnless(media.FFMPEG, 'FFmpeg is needed to make the sound files')
class FfmpegFileTests(Base):
    # Make a one-second sine tone file with the extension in name; FFmpeg picks the container from it.
    def sound(self, name):
        # Where the file goes.
        path = self.dir / name
        # Run FFmpeg quietly; check=True raises if it fails.
        subprocess.run([media.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=duration=1', str(path)], check=True)
        # Hand back the path.
        return path

    # Scenario: tag an M4A with the app's writer, then read it back. A failure means write and read disagree about the iTunes-style atoms.
    def test_m4a_tags_written_by_the_app_are_read_back(self):
        # Make the empty M4A.
        path = self.sound('a.m4a')
        # The M4A tag items: the (4-character atom name, data) pairs. Names starting with 0xA9 are the classic title, artist, album, genre and year atoms.
        items = [(b'\xa9nam', library.data('Money')), (b'\xa9ART', library.data('Pink Floyd')),
                 (b'\xa9alb', library.data('The Dark Side of the Moon')), (b'aART', library.data('Pink Floyd')),
                 (b'\xa9gen', library.data('Rock, Prog')), (b'\xa9day', library.data('1973-03-01')),
                 # trkn holds track number and total in 16-bit fields (a leading zero, the track, the total, a zero).
                 (b'trkn', library.data(struct.pack('>HHHH', 0, 2, 10, 0), 0)),
                 # disk holds disc number and total in the same style.
                 (b'disk', library.data(struct.pack('>HHH', 0, 1, 2), 0)),
                 # '----' atoms are free-form: a name and a value under the com.apple.iTunes owner. These carry the MusicBrainz IDs.
                 (b'----', library.freeform('MusicBrainz Track Id', REC, b'com.apple.iTunes')),
                 (b'----', library.freeform('MusicBrainz Album Id', REL, b'com.apple.iTunes')),
                 (b'----', library.freeform('ISRC', 'GBAYE7300030', b'com.apple.iTunes')),
                 (b'----', library.freeform('CATALOGNUMBER', 'SHVL 804', b'com.apple.iTunes')),
                 (b'----', library.freeform('BARCODE', '5099902987614', b'com.apple.iTunes'))]
        # Write the items into the file, replacing any tags it already has.
        library.write_mp4_tags(path, items, replace=True)
        # Read the file back.
        record = library.from_embedded(path)
        # It must be music.
        self.assertEqual(record['type'], 'music')
        # Basic text fields come back unchanged.
        self.assertEqual((record['title'], record['artist'], record['album'], record['album_artist']),
                         ('Money', 'Pink Floyd', 'The Dark Side of the Moon', 'Pink Floyd'))
        # Track 2 of 10 and disc 1 of 2 come back from trkn and disk.
        self.assertEqual((record['track'], record['track_total'], record['disc'], record['disc_total']), (2, 10, 1, 2))
        # 'Rock, Prog' in one genre atom becomes two genres.
        self.assertEqual(record['genres'], ['Rock', 'Prog'])
        # ISRC, catalog number and barcode come back from the free-form atoms.
        self.assertEqual((record['isrc'], record['catalog_number'], record['barcode']), ('GBAYE7300030', 'SHVL 804', '5099902987614'))
        # Only the two IDs that were written appear.
        self.assertEqual(record['ids'], {'musicbrainz_recording': REC, 'musicbrainz_release': REL})

    # Scenario: a saved record stored in the file fills in blanks only. A failure means saved data would overwrite what the tag says.
    def test_a_saved_music_record_fills_only_empty_fields(self):
        # Make the empty M4A.
        path = self.sound('b.m4a')
        # A saved record as JSON: it has a title and a label.
        saved = json.dumps({'type': 'music', 'title': 'Saved', 'label': 'Saved Label'})
        # Write a tag title plus a free-form 'Library Metadata' atom holding the saved record.
        library.write_mp4_tags(path, [(b'\xa9nam', library.data('From the tag')),
                                      (b'----', library.freeform('Library Metadata', saved))], replace=True)
        # Read it with the music reader.
        record = library.music_from_file(path)
        # The title stays the tag's value; the label (not in the tag) is filled from the saved record.
        self.assertEqual((record['title'], record['label']), ('From the tag', 'Saved Label'))

    # Skip unless both MKVToolNix programs exist.
    @unittest.skipUnless(Path(MKVEXTRACT).exists() and Path(MKVPROPEDIT).exists(), 'MKVToolNix is needed')
    # Scenario: a Matroska audio file with tags at album level (50) and song level (30). The song's values win for track data and the album level supplies album and artist. A failure means album and song tags are mixed up.
    def test_mka_tags_at_the_song_and_album_levels(self):
        # Make the empty MKA.
        path = self.sound('a.mka')
        # Where the tag XML file goes.
        xml = self.dir / 'tags.xml'
        # Write the tag file: a level-50 (album) tag and a level-30 (track) tag. The %s places hold the two MusicBrainz IDs.
        xml.write_text('''<?xml version="1.0"?><Tags>
<Tag><Targets><TargetTypeValue>50</TargetTypeValue></Targets>
 <Simple><Name>TITLE</Name><String>The Dark Side of the Moon</String></Simple>
 <Simple><Name>ARTIST</Name><String>Pink Floyd</String></Simple>
 <Simple><Name>DATE_RELEASED</Name><String>1973-03-01</String></Simple>
 <Simple><Name>PUBLISHER</Name><String>Harvest</String></Simple>
 <Simple><Name>MUSICBRAINZ_ALBUMID</Name><String>%s</String></Simple></Tag>
<Tag><Targets><TargetTypeValue>30</TargetTypeValue></Targets>
 <Simple><Name>TITLE</Name><String>Money</String></Simple>
 <Simple><Name>ARTIST</Name><String>Pink Floyd feat. X</String></Simple>
 <Simple><Name>PART_NUMBER</Name><String>2</String></Simple>
 <Simple><Name>TOTAL_PARTS</Name><String>10</String></Simple>
 <Simple><Name>ISRC</Name><String>GBAYE7300030</String></Simple>
 <Simple><Name>MUSICBRAINZ_TRACKID</Name><String>%s</String></Simple></Tag>
</Tags>''' % (REL, REC))
        # mkvpropedit writes the tags into the file (global: names the global tags option).
        subprocess.run([MKVPROPEDIT, str(path), '--tags', 'global:' + str(xml)], check=True, capture_output=True)
        # Read through from_embedded, giving it the path to mkvextract.
        record = library.from_embedded(path, None, MKVEXTRACT)
        # It must be music.
        self.assertEqual(record['type'], 'music')
        # Title and artist are the song's; album and album artist come from the album level.
        self.assertEqual((record['title'], record['artist'], record['album'], record['album_artist']),
                         ('Money', 'Pink Floyd feat. X', 'The Dark Side of the Moon', 'Pink Floyd'))
        # Track, total, date (from DATE_RELEASED) and label (from PUBLISHER).
        self.assertEqual((record['track'], record['track_total'], record['date'], record['label']), (2, 10, '1973-03-01', 'Harvest'))
        # The ISRC from the song level.
        self.assertEqual(record['isrc'], 'GBAYE7300030')
        # Recording ID from the song tag, release ID from the album tag.
        self.assertEqual(record['ids'], {'musicbrainz_recording': REC, 'musicbrainz_release': REL})

    # Skip unless both MKVToolNix programs exist.
    @unittest.skipUnless(Path(MKVEXTRACT).exists() and Path(MKVPROPEDIT).exists(), 'MKVToolNix is needed')
    # Scenario: only one tag level in the file. A failure means a single-level file would be read as an album instead of a song.
    def test_a_single_level_mka_is_the_song(self):
        # Make the empty MKA.
        path = self.sound('b.mka')
        # Where the tag XML file goes.
        xml = self.dir / 'tags.xml'
        # Write a single level-50 tag with title, artist and album.
        xml.write_text('<?xml version="1.0"?><Tags><Tag><Targets><TargetTypeValue>50</TargetTypeValue></Targets>'
                       '<Simple><Name>TITLE</Name><String>Money</String></Simple>'
                       '<Simple><Name>ARTIST</Name><String>Pink Floyd</String></Simple>'
                       '<Simple><Name>ALBUM</Name><String>The Dark Side of the Moon</String></Simple></Tag></Tags>')
        # Write the tags into the file.
        subprocess.run([MKVPROPEDIT, str(path), '--tags', 'global:' + str(xml)], check=True, capture_output=True)
        # Read it with the music reader.
        record = library.music_from_file(path, None, MKVEXTRACT)
        # It is treated as the song, with the three values filled.
        self.assertEqual((record['title'], record['artist'], record['album']), ('Money', 'Pink Floyd', 'The Dark Side of the Moon'))


# Protects the file-name guesser, which fills in fields when a sound file has no tags.
# It must guess only when the name is clear, because a wrong guess would put wrong text in the library.
class FileNameTests(unittest.TestCase):
    # Shortcut: guess from a file name; kind is 'track' or 'album'.
    def parse(self, name, kind='track'):
        # Hand the name to the library as a Path.
        return library.music_from_filename(Path(name), kind)

    # Scenario: the common track-name layouts. A failure means a layout is no longer recognised or the wrong part is called the title.
    def test_track_forms(self):
        # Number, dash, title.
        self.assertEqual(self.parse('05 - Money.flac'), {'track': 5, 'title': 'Money'})
        # Number, dot, title.
        self.assertEqual(self.parse('05. Money.mp3'), {'track': 5, 'title': 'Money'})
        # Number, space, title.
        self.assertEqual(self.parse('05 Money.mp3'), {'track': 5, 'title': 'Money'})
        # Artist - title.
        self.assertEqual(self.parse('Pink Floyd - Money.m4a'), {'artist': 'Pink Floyd', 'title': 'Money'})
        # Number - artist - title.
        self.assertEqual(self.parse('05 - Pink Floyd - Money.m4a'), {'track': 5, 'artist': 'Pink Floyd', 'title': 'Money'})
        # Artist - number - title.
        self.assertEqual(self.parse('Pink Floyd - 05 - Money.m4a'), {'track': 5, 'artist': 'Pink Floyd', 'title': 'Money'})
        # Artist - album - number - title.
        self.assertEqual(self.parse('Pink Floyd - The Wall - 06 - Comfortably Numb.flac'),
                         {'artist': 'Pink Floyd', 'album': 'The Wall', 'track': 6, 'title': 'Comfortably Numb'})
        # Underscores stand for spaces.
        self.assertEqual(self.parse('Pink_Floyd_-_Money.mp3'), {'artist': 'Pink Floyd', 'title': 'Money'})

    # Scenario: album file names. A failure means album and year are not split out.
    def test_album_forms(self):
        # Artist - album.
        self.assertEqual(self.parse('Pink Floyd - The Wall.mka', 'album'), {'artist': 'Pink Floyd', 'album': 'The Wall'})
        # A year in brackets at the end becomes the year.
        self.assertEqual(self.parse('Pink Floyd - The Wall (1979).mka', 'album'),
                         {'artist': 'Pink Floyd', 'album': 'The Wall', 'year': '1979'})

    # Scenario: names with too little to go on. A failure means a guess is made from an unclear name.
    def test_names_that_are_not_clear_give_nothing(self):
        # None of these has a clear pattern.
        for name in ('Money.mp3', 'track01.mp3', '05.mp3', 'Pink Floyd - 05.mp3', 'a - b - c - d - e.mp3'):
            # Each must give None (name shown if it does not).
            self.assertIsNone(self.parse(name), name)
        # A single word is not an album name.
        self.assertIsNone(self.parse('Money.mka', 'album'))
        # An artist followed only by a number is not an artist and album.
        self.assertIsNone(self.parse('Pink Floyd - 05.mka', 'album'))

    # Scenario: hyphens inside names like Jay-Z. A failure means the artist is split in half.
    def test_a_dash_inside_a_word_is_never_a_separator(self):
        # Only ' - ' with spaces separates; Jay-Z stays whole.
        self.assertEqual(self.parse('Jay-Z - Run This Town.mp3'), {'artist': 'Jay-Z', 'title': 'Run This Town'})
        # A hyphenated single word gives nothing.
        self.assertIsNone(self.parse('Spider-Man.mp3'))


# Protects the list of file types treated as music and the shape of a fresh record.
class DispatchTests(Base):
    # Scenario: sound suffixes are music, video ones are not. A failure means a video file would get a music record or the reverse.
    def test_only_sound_files_become_music(self):
        # Sound file types.
        for suffix in ('.m4a', '.mp3', '.flac', '.mka', '.ogg', '.opus'):
            # Each is in the music list.
            self.assertIn(suffix, library.MUSIC_SUFFIXES)
        # Video file types.
        for suffix in ('.mkv', '.mp4', '.mov', '.m4v', '.ts'):
            # None is in the music list.
            self.assertNotIn(suffix, library.MUSIC_SUFFIXES)

    # Scenario: a new record has every field, and the id table is not shared. A failure means missing keys crash the readers or two records share one table.
    def test_the_record_always_has_every_field(self):
        # Make a new record.
        record = library.new_music_record()
        # Every field name the app relies on.
        for key in ('type', 'title', 'artist', 'album', 'album_artist', 'track', 'track_total', 'disc', 'disc_total',
                    'date', 'original_date', 'genres', 'isrc', 'label', 'catalog_number', 'barcode', 'comment', 'ids'):
            # Each key must exist.
            self.assertIn(key, record)
        # Two new records must have separate 'ids' tables (a shared one would leak IDs between songs).
        self.assertIsNot(library.new_music_record()['ids'], record['ids'])


# Run the tests when this file is executed directly.
if __name__ == '__main__':
    # unittest.main discovers and runs the classes above.
    unittest.main()
