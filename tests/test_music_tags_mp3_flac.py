# Checks the music tag writers for MP3 and FLAC (#391, D-246): the tag changes, everything else is copied exactly.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Generated files only: the tags are built here byte by byte, the sound is stand-in bytes (the writers copy it and
the tests compare it), and pictures are made with FFmpeg. No network."""
import hashlib
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'tests'))
import chapter_sound
import library_metadata as library
import media_fixtures as media
from test_music_record import frame, tag, text, txxx, REC, REL, GRP, ART
from test_music_tags_mp4_mkv import full_record, COMPARED

SOUND = b'\xff\xfb\x90\x00' + bytes(range(256)) * 20
RTK = '0f2d1c3a-7e0b-4c0e-9b1a-2f2f4d9d3a11'


class Base(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.dir = Path(self.directory.name)

    def picture(self, name, color='red'):
        path = self.dir / name
        subprocess.run([media.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', f'color=c={color}:s=64x48', '-frames:v', '1',
                        str(path)], check=True)
        return path.read_bytes()


class Mp3Tests(Base):
    def make(self, frames, version=3, name='a.mp3'):
        path = self.dir / name
        path.write_bytes(tag(frames, version) + SOUND)
        return path

    def written(self, source, names, cover=None, name='out.mp3'):
        target = self.dir / name
        result = chapter_sound.write_music_mp3(source, target, names, cover)
        return target, result

    def frames_of(self, path):
        head = chapter_sound.tag_head(path)
        return chapter_sound.read_tag(head)

    def sound_of(self, path):
        with open(path, 'rb') as file:
            file.seek(chapter_sound.read_tag(chapter_sound.tag_head(path))[2])
            return hashlib.sha256(file.read()).hexdigest()

    def test_the_txxx_names_agree_with_the_reader(self):
        for vorbis, description in chapter_sound.ID3_TXXX_NAMES.items():
            if vorbis in library.MUSIC_ID_NAMES:
                self.assertEqual(description, library.MUSIC_ID_NAMES[vorbis])
            else:
                self.assertIn(vorbis, library.MUSIC_OTHER_NAMES)
        for vorbis, frame_id in chapter_sound.ID3_TEXT_FRAMES.items():
            self.assertEqual(library.ID3_MUSIC_FRAMES[frame_id], vorbis)

    def test_version_2_4_round_trip_keeps_other_frames_and_the_sound(self):
        other_picture = frame('APIC', b'\x00image/jpeg\x00\x00\x00' + b'\xff\xd8other', 4)
        source = self.make([text('TIT2', 'Old Title', version=4), text('TCOM', 'Roger Waters', version=4), other_picture,
                            frame('POPM', b'me\0\x80\0\0\0\x05', 4), frame('UFID', b'http://other.example\0abc', 4),
                            txxx('KEEP', 'this', 4), txxx('MusicBrainz Album Id', 'old', 4)], 4)
        cover = self.picture('c.jpg')
        record = full_record()
        target, result = self.written(source, library.music_names_to_write(record), cover)
        self.assertEqual(result['version'], 4)
        again = library.music_from_file(target)
        for field in COMPARED:
            self.assertEqual(again[field], record[field], field)
        _, before, _ = self.frames_of(source)
        version, after, _ = self.frames_of(target)
        self.assertEqual(version, 4)
        raw_after = [raw for _, raw in after]
        # Frames this writer does not write are copied byte for byte, in order.
        for identifier, raw in before:
            if identifier in ('TCOM', 'POPM', 'APIC') or raw.startswith(b'UFID') or b'KEEP' in raw:
                self.assertIn(raw, raw_after, identifier)
        # One title, one album ID: the old copies are gone.
        self.assertEqual([i for i, _ in after].count('TIT2'), 1)
        self.assertEqual(sum(1 for i, r in after if i == 'TXXX' and b'Album Id' in r and b'Release' not in r and b'Artist' not in r), 1)
        self.assertEqual(self.sound_of(target), self.sound_of(source))
        # The old picture stays, the new front cover is type 3.
        types = [chapter_sound._apic_type(raw) for i, raw in after if i == 'APIC']
        self.assertEqual(sorted(types), [0, 3])

    def test_version_2_3_stays_and_dates_are_split(self):
        source = self.make([text('TIT2', 'Old'), text('TYER', '1999'), frame('TDAT', b'\x000101')])
        record = full_record()
        target, _ = self.written(source, library.music_names_to_write(record))
        version, frames, _ = self.frames_of(target)
        self.assertEqual(version, 3)
        ids = [i for i, _ in frames]
        self.assertEqual((ids.count('TYER'), ids.count('TDAT')), (1, 1))
        self.assertNotIn('TDRC', ids)
        again = library.music_from_file(target)
        for field in COMPARED:
            self.assertEqual(again[field], record[field], field)

    def test_a_file_with_no_tag_gets_one_and_the_sound_is_the_same(self):
        source = self.dir / 'plain.mp3'
        source.write_bytes(SOUND)
        target, result = self.written(source, {'TITLE': ['Money'], 'ARTIST': ['Pink Floyd']})
        self.assertEqual(result['version'], 4)
        self.assertEqual(target.read_bytes()[chapter_sound.size_of_tag(target):], SOUND)
        self.assertEqual(library.music_from_file(target)['title'], 'Money')

    def test_chapters_survive(self):
        source = self.make([text('TIT2', 'Old')])
        withchapters = self.dir / 'ch.mp3'
        chapter_sound.write_mp3(source, withchapters, [(0, 1_000_000_000, 'Intro'), (1_000_000_000, 2_000_000_000, 'Main')])
        before = chapter_sound.read_chapters(chapter_sound.tag_head(withchapters))
        target, _ = self.written(withchapters, library.music_names_to_write(full_record()), self.picture('c.jpg'))
        self.assertEqual(chapter_sound.read_chapters(chapter_sound.tag_head(target)), before)
        _, frames, _ = self.frames_of(target)
        self.assertEqual([i for i, _ in frames].count('CHAP'), 2)
        self.assertEqual([i for i, _ in frames].count('CTOC'), 1)

    def test_a_tag_it_cannot_rewrite_is_refused_and_nothing_is_written(self):
        old = self.dir / 'old.mp3'
        body = tag([text('TIT2', 'x')], 3)
        old.write_bytes(b'ID3\x02' + body[4:] + SOUND)
        target = self.dir / 'out.mp3'
        with self.assertRaises(ValueError):
            chapter_sound.write_music_mp3(old, target, {'TITLE': ['y']})
        self.assertFalse(target.exists())
        flagged = self.dir / 'flag.mp3'
        flagged.write_bytes(body[:5] + b'\x80' + body[6:] + SOUND)
        with self.assertRaises(ValueError):
            chapter_sound.write_music_mp3(flagged, target, {'TITLE': ['y']})
        self.assertFalse(target.exists())

    def test_several_genres_in_a_version_2_4_tag(self):
        source = self.make([], 4)
        target, _ = self.written(source, {'GENRE': ['Rock', 'Pop']})
        self.assertEqual(library.music_from_file(target)['genres'], ['Rock', 'Pop'])


def flac_bytes(comments, extra_blocks=(), audio=b'\xff\xf8' * 40):
    vendor = b'test'
    body = struct.pack('<I', len(vendor)) + vendor + struct.pack('<I', len(comments))
    for line in comments:
        raw = line.encode('utf-8')
        body += struct.pack('<I', len(raw)) + raw
    blocks = [(0, bytes(34)), (4, body), *extra_blocks]
    out = b'fLaC'
    for index, (kind, data) in enumerate(blocks):
        out += bytes([kind | (0x80 if index == len(blocks) - 1 else 0)]) + len(data).to_bytes(3, 'big') + data
    return out + audio


def picture_block(kind, data, mime=b'image/jpeg'):
    return (struct.pack('>I', kind) + struct.pack('>I', len(mime)) + mime + struct.pack('>I', 0)
            + struct.pack('>IIII', 8, 8, 24, 0) + struct.pack('>I', len(data)) + data)


class FlacTests(Base):
    def test_round_trip_keeps_other_blocks_and_comments(self):
        old_front, other = picture_block(3, b'\xff\xd8old'), picture_block(0, b'\xff\xd8other')
        source = self.dir / 'a.flac'
        source.write_bytes(flac_bytes(['TITLE=Old', 'ARTIST=Old', 'REPLAYGAIN_TRACK_GAIN=-1.0 dB', 'Album=Old Album'],
                                      [(3, bytes(18)), (6, old_front), (6, other), (1, bytes(100))]))
        cover = self.picture('c.png')
        record = full_record()
        target = self.dir / 'out.flac'
        result = chapter_sound.write_music_flac(source, target, library.music_names_to_write(record), cover)
        self.assertEqual(result['notes'], [])
        again = library.music_from_file(target)
        for field in COMPARED:
            self.assertEqual(again[field], record[field], field)
        _, before, _ = chapter_sound.flac_blocks(source)
        _, after, _ = chapter_sound.flac_blocks(target)
        # The seek table, the other picture and the padding are the same bytes; the old front cover is replaced.
        for kind, data in before:
            if kind in (0, 3, 1) or data == other:
                self.assertIn((kind, data), after)
        self.assertNotIn((6, old_front), after)
        pictures = [d for k, d in after if k == 6]
        self.assertEqual(len(pictures), 2)
        self.assertTrue(any(d.startswith(struct.pack('>I', 3)) and cover in d for d in pictures))
        self.assertIn(b'REPLAYGAIN_TRACK_GAIN=-1.0 dB', target.read_bytes())
        # The same name in another case is replaced, not duplicated.
        self.assertNotIn(b'Album=Old Album', target.read_bytes())
        self.assertEqual(target.read_bytes()[-80:], b'\xff\xf8' * 40)
        self.assertEqual(chapter_sound.flac_inventory(source)['rest'], chapter_sound.flac_inventory(target)['rest'])

    def test_chapters_survive(self):
        source = self.dir / 'c.flac'
        source.write_bytes(flac_bytes(['TITLE=Old', 'CHAPTER001=00:00:00.000', 'CHAPTER001NAME=Intro']))
        target = self.dir / 'out.flac'
        chapter_sound.write_music_flac(source, target, {'TITLE': ['New']})
        data = target.read_bytes()
        self.assertIn(b'CHAPTER001=00:00:00.000', data)
        self.assertIn(b'CHAPTER001NAME=Intro', data)
        self.assertNotIn(b'TITLE=Old', data)

    def test_a_flac_with_no_comment_block_gets_one(self):
        source = self.dir / 'n.flac'
        blocks = b'fLaC' + bytes([0x80]) + (34).to_bytes(3, 'big') + bytes(34) + b'\xff\xf8' * 4
        source.write_bytes(blocks)
        target = self.dir / 'out.flac'
        chapter_sound.write_music_flac(source, target, {'TITLE': ['New']})
        self.assertEqual(library.music_from_file(target)['title'], 'New')

    def test_not_flac_is_refused_and_nothing_is_written(self):
        source = self.dir / 'x.flac'
        source.write_bytes(b'not a flac file')
        target = self.dir / 'out.flac'
        with self.assertRaises(ValueError):
            chapter_sound.write_music_flac(source, target, {'TITLE': ['New']})
        self.assertFalse(target.exists())


if __name__ == '__main__':
    unittest.main()
