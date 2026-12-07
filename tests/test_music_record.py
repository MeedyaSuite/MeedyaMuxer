# Checks the music record: tags read from M4A, MP3, FLAC and MKA files into one record, and the file-name guesser.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Generated files only: MP3 and FLAC tags are built here byte by byte, M4A and MKA files are made with FFmpeg and
tagged with this app's own writer and mkvpropedit. No network."""
import json
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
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
MKVEXTRACT = shutil.which('mkvextract') or '/opt/homebrew/bin/mkvextract'
MKVPROPEDIT = shutil.which('mkvpropedit') or '/opt/homebrew/bin/mkvpropedit'


# ---------------------------------------------------------------- building tags by hand

# One ID3v2 frame; the size is plain in v2.3 and syncsafe in v2.4.
def frame(identifier, body, version=3):
    size = struct.pack('>I', len(body)) if version == 3 else bytes(
        [(len(body) >> 21) & 127, (len(body) >> 14) & 127, (len(body) >> 7) & 127, len(body) & 127])
    return identifier.encode() + size + b'\0\0' + body


# A whole ID3v2 tag with padding.
def tag(frames, version=3):
    data = b''.join(frames) + b'\0' * 32
    n = len(data)
    return b'ID3' + bytes([version, 0, 0]) + bytes([(n >> 21) & 127, (n >> 14) & 127, (n >> 7) & 127, n & 127]) + data


# A text frame in Latin-1 (v2.3) or UTF-8 (v2.4); several strings are separated by a NUL.
def text(identifier, *values, version=3):
    encoding = 0 if version == 3 else 3
    return frame(identifier, bytes([encoding]) + b'\0'.join(v.encode('latin-1' if version == 3 else 'utf-8') for v in values), version)


# A user text frame in UTF-16 with a byte-order mark: the description, then the value.
def txxx(description, value, version=3):
    utf16 = lambda s: b'\xff\xfe' + s.encode('utf-16-le') + b'\0\0'
    return frame('TXXX', b'\x01' + utf16(description) + utf16(value), version)


# A FLAC file: marker, one empty STREAMINFO block, then a comment block that is last.
def flac(comments):
    vendor = b'test'
    body = struct.pack('<I', len(vendor)) + vendor + struct.pack('<I', len(comments))
    for line in comments:
        raw = line.encode('utf-8')
        body += struct.pack('<I', len(raw)) + raw
    return (b'fLaC' + bytes([0x00]) + (34).to_bytes(3, 'big') + bytes(34) +
            bytes([0x84]) + len(body).to_bytes(3, 'big') + body + b'\xff\xf8' * 8)


class Base(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.dir = Path(self.directory.name)

    def write(self, name, data):
        path = self.dir / name
        path.write_bytes(data)
        return path


class Mp3Tests(Base):
    def test_id3v23_tags(self):
        path = self.write('a.mp3', tag([
            text('TIT2', 'Comfortably Numb'), text('TPE1', 'Pink Floyd'), text('TALB', 'The Wall'),
            text('TPE2', 'Pink Floyd'), text('TRCK', '6/26'), text('TPOS', '2/2'), text('TYER', '1979'),
            text('TORY', '1979'), text('TCON', '(17)Rock'), text('TSRC', 'GB-AYE-79-00498'), text('TPUB', 'Harvest'),
            txxx('CATALOGNUMBER', 'SHDW 411'), txxx('BARCODE', '077774646421'),
            txxx('MusicBrainz Album Id', REL), txxx('MusicBrainz Release Group Id', GRP),
            txxx('MusicBrainz Artist Id', ART),
            frame('UFID', b'http://musicbrainz.org\0' + REC.encode('ascii'))]) + b'\xff\xfb' * 50)
        record = library.from_embedded(path)
        self.assertEqual(record['type'], 'music')
        self.assertEqual((record['title'], record['artist'], record['album'], record['album_artist']),
                         ('Comfortably Numb', 'Pink Floyd', 'The Wall', 'Pink Floyd'))
        self.assertEqual((record['track'], record['track_total'], record['disc'], record['disc_total']), (6, 26, 2, 2))
        self.assertEqual((record['date'], record['original_date']), ('1979', '1979'))
        self.assertEqual(record['genres'], ['Rock'])
        self.assertEqual((record['isrc'], record['label'], record['catalog_number'], record['barcode']),
                         ('GBAYE7900498', 'Harvest', 'SHDW 411', '077774646421'))
        self.assertEqual(record['ids'], {'musicbrainz_recording': REC, 'musicbrainz_release': REL,
                                         'musicbrainz_release_group': GRP, 'musicbrainz_artist': ART})
        self.assertNotIn('read_error', record)

    def test_id3v24_utf8_and_two_genres(self):
        path = self.write('b.mp3', tag([text('TIT2', 'Café', version=4), text('TPE1', 'Björk', version=4),
                                        text('TCON', 'Rock', 'Pop', version=4), text('TDRC', '2011-03-07T10:00', version=4)],
                                       version=4))
        record = library.music_from_file(path)
        self.assertEqual((record['title'], record['artist'], record['date']), ('Café', 'Björk', '2011-03-07'))
        self.assertEqual(record['genres'], ['Rock', 'Pop'])

    def test_a_bad_id_or_isrc_is_left_out_not_repaired(self):
        path = self.write('c.mp3', tag([text('TSRC', 'nope'), txxx('MusicBrainz Album Id', REL.upper()),
                                        txxx('MusicBrainz Artist Id', 'not-an-id')]))
        record = library.music_from_file(path)
        self.assertEqual(record['isrc'], '')
        # An upper-case ID is the same ID and is lowered; one that is not a UUID is dropped.
        self.assertEqual(record['ids'], {'musicbrainz_release': REL})

    def test_no_tag_gives_an_empty_record(self):
        record = library.music_from_file(self.write('d.mp3', b'\xff\xfb' * 100))
        self.assertEqual((record['type'], record['title'], record['artist']), ('music', '', ''))
        self.assertEqual(record['ids'], {})

    def test_a_tag_the_reader_refuses_is_reported_not_raised(self):
        # An ID3v2.2 tag cannot be rewritten, so it is refused with a reason.
        path = self.write('e.mp3', b'ID3\x02\x00\x00\x00\x00\x00\x10' + bytes(16))
        record = library.music_from_file(path)
        self.assertEqual(record['title'], '')
        self.assertIn('ID3v2.2', record['read_error'])


class FlacTests(Base):
    def test_vorbis_comments(self):
        path = self.write('a.flac', flac([
            'TITLE=Money', 'ARTIST=Pink Floyd', 'ALBUM=The Dark Side of the Moon', 'ALBUMARTIST=Pink Floyd',
            'TRACKNUMBER=2', 'TOTALTRACKS=10', 'DISCNUMBER=1/1', 'DATE=1973-03-01', 'ORIGINALDATE=1973',
            'GENRE=Rock', 'GENRE=Prog', 'GENRE=Rock', 'ISRC=GBAYE7300030', 'LABEL=Harvest', 'CATALOGNUMBER=SHVL 804',
            'BARCODE=5099902987614', 'MUSICBRAINZ_TRACKID=' + REC, 'MUSICBRAINZ_ALBUMID=' + REL,
            'MUSICBRAINZ_RELEASEGROUPID=' + GRP, 'musicbrainz_artistid=' + ART, 'COMMENT=hello']))
        record = library.from_embedded(path)
        self.assertEqual(record['type'], 'music')
        self.assertEqual((record['title'], record['album'], record['track'], record['track_total']),
                         ('Money', 'The Dark Side of the Moon', 2, 10))
        self.assertEqual((record['disc'], record['disc_total']), (1, 1))
        # Repeated genres are kept once, in order.
        self.assertEqual(record['genres'], ['Rock', 'Prog'])
        self.assertEqual(record['ids']['musicbrainz_artist'], ART)
        self.assertEqual(record['comment'], 'hello')
        self.assertEqual(record['date'], '1973-03-01')

    def test_a_flac_with_no_comments_is_an_empty_record(self):
        record = library.music_from_file(self.write('b.flac', flac([])))
        self.assertEqual((record['title'], record['genres'], record['ids']), ('', [], {}))

    def test_not_a_flac_is_reported(self):
        record = library.music_from_file(self.write('c.flac', b'RIFF....'))
        self.assertIn('not FLAC', record['read_error'])


@unittest.skipUnless(media.FFMPEG, 'FFmpeg is needed to make the sound files')
class FfmpegFileTests(Base):
    def sound(self, name):
        path = self.dir / name
        subprocess.run([media.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=duration=1', str(path)], check=True)
        return path

    def test_m4a_tags_written_by_the_app_are_read_back(self):
        path = self.sound('a.m4a')
        items = [(b'\xa9nam', library.data('Money')), (b'\xa9ART', library.data('Pink Floyd')),
                 (b'\xa9alb', library.data('The Dark Side of the Moon')), (b'aART', library.data('Pink Floyd')),
                 (b'\xa9gen', library.data('Rock, Prog')), (b'\xa9day', library.data('1973-03-01')),
                 (b'trkn', library.data(struct.pack('>HHHH', 0, 2, 10, 0), 0)),
                 (b'disk', library.data(struct.pack('>HHH', 0, 1, 2), 0)),
                 (b'----', library.freeform('MusicBrainz Track Id', REC, b'com.apple.iTunes')),
                 (b'----', library.freeform('MusicBrainz Album Id', REL, b'com.apple.iTunes')),
                 (b'----', library.freeform('ISRC', 'GBAYE7300030', b'com.apple.iTunes')),
                 (b'----', library.freeform('CATALOGNUMBER', 'SHVL 804', b'com.apple.iTunes')),
                 (b'----', library.freeform('BARCODE', '5099902987614', b'com.apple.iTunes'))]
        library.write_mp4_tags(path, items, replace=True)
        record = library.from_embedded(path)
        self.assertEqual(record['type'], 'music')
        self.assertEqual((record['title'], record['artist'], record['album'], record['album_artist']),
                         ('Money', 'Pink Floyd', 'The Dark Side of the Moon', 'Pink Floyd'))
        self.assertEqual((record['track'], record['track_total'], record['disc'], record['disc_total']), (2, 10, 1, 2))
        self.assertEqual(record['genres'], ['Rock', 'Prog'])
        self.assertEqual((record['isrc'], record['catalog_number'], record['barcode']), ('GBAYE7300030', 'SHVL 804', '5099902987614'))
        self.assertEqual(record['ids'], {'musicbrainz_recording': REC, 'musicbrainz_release': REL})

    def test_a_saved_music_record_fills_only_empty_fields(self):
        path = self.sound('b.m4a')
        saved = json.dumps({'type': 'music', 'title': 'Saved', 'label': 'Saved Label'})
        library.write_mp4_tags(path, [(b'\xa9nam', library.data('From the tag')),
                                      (b'----', library.freeform('Library Metadata', saved))], replace=True)
        record = library.music_from_file(path)
        self.assertEqual((record['title'], record['label']), ('From the tag', 'Saved Label'))

    @unittest.skipUnless(Path(MKVEXTRACT).exists() and Path(MKVPROPEDIT).exists(), 'MKVToolNix is needed')
    def test_mka_tags_at_the_song_and_album_levels(self):
        path = self.sound('a.mka')
        xml = self.dir / 'tags.xml'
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
        subprocess.run([MKVPROPEDIT, str(path), '--tags', 'global:' + str(xml)], check=True, capture_output=True)
        record = library.from_embedded(path, None, MKVEXTRACT)
        self.assertEqual(record['type'], 'music')
        self.assertEqual((record['title'], record['artist'], record['album'], record['album_artist']),
                         ('Money', 'Pink Floyd feat. X', 'The Dark Side of the Moon', 'Pink Floyd'))
        self.assertEqual((record['track'], record['track_total'], record['date'], record['label']), (2, 10, '1973-03-01', 'Harvest'))
        self.assertEqual(record['isrc'], 'GBAYE7300030')
        self.assertEqual(record['ids'], {'musicbrainz_recording': REC, 'musicbrainz_release': REL})

    @unittest.skipUnless(Path(MKVEXTRACT).exists() and Path(MKVPROPEDIT).exists(), 'MKVToolNix is needed')
    def test_a_single_level_mka_is_the_song(self):
        path = self.sound('b.mka')
        xml = self.dir / 'tags.xml'
        xml.write_text('<?xml version="1.0"?><Tags><Tag><Targets><TargetTypeValue>50</TargetTypeValue></Targets>'
                       '<Simple><Name>TITLE</Name><String>Money</String></Simple>'
                       '<Simple><Name>ARTIST</Name><String>Pink Floyd</String></Simple>'
                       '<Simple><Name>ALBUM</Name><String>The Dark Side of the Moon</String></Simple></Tag></Tags>')
        subprocess.run([MKVPROPEDIT, str(path), '--tags', 'global:' + str(xml)], check=True, capture_output=True)
        record = library.music_from_file(path, None, MKVEXTRACT)
        self.assertEqual((record['title'], record['artist'], record['album']), ('Money', 'Pink Floyd', 'The Dark Side of the Moon'))


class FileNameTests(unittest.TestCase):
    def parse(self, name, kind='track'):
        return library.music_from_filename(Path(name), kind)

    def test_track_forms(self):
        self.assertEqual(self.parse('05 - Money.flac'), {'track': 5, 'title': 'Money'})
        self.assertEqual(self.parse('05. Money.mp3'), {'track': 5, 'title': 'Money'})
        self.assertEqual(self.parse('05 Money.mp3'), {'track': 5, 'title': 'Money'})
        self.assertEqual(self.parse('Pink Floyd - Money.m4a'), {'artist': 'Pink Floyd', 'title': 'Money'})
        self.assertEqual(self.parse('05 - Pink Floyd - Money.m4a'), {'track': 5, 'artist': 'Pink Floyd', 'title': 'Money'})
        self.assertEqual(self.parse('Pink Floyd - 05 - Money.m4a'), {'track': 5, 'artist': 'Pink Floyd', 'title': 'Money'})
        self.assertEqual(self.parse('Pink Floyd - The Wall - 06 - Comfortably Numb.flac'),
                         {'artist': 'Pink Floyd', 'album': 'The Wall', 'track': 6, 'title': 'Comfortably Numb'})
        self.assertEqual(self.parse('Pink_Floyd_-_Money.mp3'), {'artist': 'Pink Floyd', 'title': 'Money'})

    def test_album_forms(self):
        self.assertEqual(self.parse('Pink Floyd - The Wall.mka', 'album'), {'artist': 'Pink Floyd', 'album': 'The Wall'})
        self.assertEqual(self.parse('Pink Floyd - The Wall (1979).mka', 'album'),
                         {'artist': 'Pink Floyd', 'album': 'The Wall', 'year': '1979'})

    def test_names_that_are_not_clear_give_nothing(self):
        for name in ('Money.mp3', 'track01.mp3', '05.mp3', 'Pink Floyd - 05.mp3', 'a - b - c - d - e.mp3'):
            self.assertIsNone(self.parse(name), name)
        self.assertIsNone(self.parse('Money.mka', 'album'))
        self.assertIsNone(self.parse('Pink Floyd - 05.mka', 'album'))

    def test_a_dash_inside_a_word_is_never_a_separator(self):
        self.assertEqual(self.parse('Jay-Z - Run This Town.mp3'), {'artist': 'Jay-Z', 'title': 'Run This Town'})
        self.assertIsNone(self.parse('Spider-Man.mp3'))


class DispatchTests(Base):
    def test_only_sound_files_become_music(self):
        for suffix in ('.m4a', '.mp3', '.flac', '.mka', '.ogg', '.opus'):
            self.assertIn(suffix, library.MUSIC_SUFFIXES)
        for suffix in ('.mkv', '.mp4', '.mov', '.m4v', '.ts'):
            self.assertNotIn(suffix, library.MUSIC_SUFFIXES)

    def test_the_record_always_has_every_field(self):
        record = library.new_music_record()
        for key in ('type', 'title', 'artist', 'album', 'album_artist', 'track', 'track_total', 'disc', 'disc_total',
                    'date', 'original_date', 'genres', 'isrc', 'label', 'catalog_number', 'barcode', 'comment', 'ids'):
            self.assertIn(key, record)
        self.assertIsNot(library.new_music_record()['ids'], record['ids'])


if __name__ == '__main__':
    unittest.main()
