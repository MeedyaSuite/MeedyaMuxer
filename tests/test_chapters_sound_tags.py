# Saving chapters in MP3 and FLAC keeps every other tag frame and block (review finding 2 of the chapter worker).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated files only. An FFmpeg rewrite dropped POPM, UFID and USLT frames, turned ID3v2.3 into v2.4, and dropped a
FLAC seek table, cue sheet and application block while the checks passed. The tag is now rewritten in place."""
import hashlib
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import chapter_files
import chapter_fixtures as fx
import chapter_saving as saving
import chapters
import media_fixtures as media
import remux_helper as worker


def frame(identifier, body, version=3):
    size = struct.pack('>I', len(body)) if version == 3 else bytes(
        [(len(body) >> 21) & 127, (len(body) >> 14) & 127, (len(body) >> 7) & 127, len(body) & 127])
    return identifier.encode() + size + b'\0\0' + body


def tag(frames, version=3, flags=0):
    data = b''.join(frames) + b'\0' * 64
    n = len(data)
    return b'ID3' + bytes([version, 0, flags]) + bytes([(n >> 21) & 127, (n >> 14) & 127, (n >> 7) & 127, n & 127]) + data


def frames_of(path):
    """[(id, whole raw frame)] of an ID3v2.3 or v2.4 tag, with the version, read here and not by the app."""
    data = Path(path).read_bytes()
    version = data[3]
    size = (data[6] & 127) << 21 | (data[7] & 127) << 14 | (data[8] & 127) << 7 | (data[9] & 127)
    at, out = 10, []
    while at < 10 + size and data[at]:
        length = (int.from_bytes(data[at + 4:at + 8], 'big') if version == 3 else
                  (data[at + 4] & 127) << 21 | (data[at + 5] & 127) << 14 | (data[at + 6] & 127) << 7 | (data[at + 7] & 127))
        out.append((data[at:at + 4].decode(), data[at:at + 10 + length]))
        at += 10 + length
    return version, out, data[10 + size:]


def flac_blocks(path):
    data = Path(path).read_bytes()
    at, blocks = 4, []
    while True:
        kind, size = data[at] & 127, int.from_bytes(data[at + 1:at + 4], 'big')
        blocks.append((kind, data[at + 4:at + 4 + size]))
        last = data[at] & 128
        at += 4 + size
        if last:
            return blocks, data[at:]


CUE = (b'\0' * 128 + struct.pack('>Q', 88200) + b'\x80' + b'\0' * 258 + bytes([2])
       + struct.pack('>QB12sB13sB', 0, 1, b'\0' * 12, 0, b'\0' * 13, 1) + struct.pack('>QB3s', 0, 1, b'\0' * 3)
       + struct.pack('>QB12sB13sB', 88200, 170, b'\0' * 12, 0, b'\0' * 13, 0))


@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
class SoundTagsSurvive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        holder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(holder.cleanup)
        cls.root = Path(holder.name)
        cls.number = 0

    def setUp(self):
        SoundTagsSurvive.number += 1
        self.folder = self.root / f'case{self.number}'
        self.folder.mkdir()
        self.saver = saving.Saver(self.folder)

    def mp3(self, flags=0, version=3):
        raw = self.folder / 'raw.mp3'
        fx.run('ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=d=4', '-c:a', 'libmp3lame', '-write_id3v2', '0',
               '-write_id3v1', '0', raw)
        chap = (b'chp0\0' + struct.pack('>IIII', 0, 2000, 0xFFFFFFFF, 0xFFFFFFFF) + frame('TIT2', b'\x00Old one', version)
                + frame('WXXX', b'\x00link\0http://example.org/x', version))
        frames = [frame('TIT2', b'\x03Title\0', version),
                  frame('POPM', b'a@b.c\0' + bytes([196]) + struct.pack('>I', 7), version),
                  frame('UFID', b'http://musicbrainz.org\0abc-123', version),
                  frame('USLT', b'\x00eng\0Lyrics line', version), frame('TXXX', b'\x00mine\0val', version),
                  frame('PRIV', b'owner\0data', version), frame('TPE1', b'\x03Artist\0', version),
                  frame('CHAP', chap, version)]
        path = self.folder / 'song.mp3'
        path.write_bytes(tag(frames, version, flags) + raw.read_bytes())
        return path

    def test_mp3_keeps_rating_ids_lyrics_the_tag_version_and_the_sound(self):
        path = self.mp3()
        before_version, before, rest = frames_of(path)
        digest = hashlib.sha256(rest).hexdigest()

        def change(document):
            rows = document['editions'][0]['chapters']
            rows.append(chapters.new_chapter(2_500_000_000, [{'name': 'Second', 'language': 'und'}]))
        self.saver.save(path, change)
        version, after, rest_after = frames_of(path)
        self.assertEqual(version, before_version)   # still ID3v2.3
        kept = [raw for identifier, raw in before if identifier != 'CHAP']
        self.assertEqual([raw for identifier, raw in after if identifier not in ('CHAP', 'CTOC')], kept)
        self.assertEqual(hashlib.sha256(rest_after).hexdigest(), digest)
        document = self.saver.read(path)[0]
        names = [c['names'][0]['name'] for c in document['editions'][0]['chapters']]
        self.assertEqual(names, ['Old one', 'Second'])
        # the first chapter's own link sub-frame was kept
        chaps = [raw for identifier, raw in after if identifier == 'CHAP']
        self.assertIn(b'http://example.org/x', chaps[0])

    def test_mp3_with_features_that_cannot_be_rewritten_is_refused_and_unchanged(self):
        path = self.mp3(flags=0x80)   # whole-tag unsynchronisation
        before = saving.sha(path)
        with self.assertRaisesRegex(ValueError, 'unsynchronisation'):
            self.saver.save(path, lambda d: d['editions'][0]['chapters'].append(
                chapters.new_chapter(2_500_000_000, [{'name': 'Second', 'language': 'und'}])))
        self.assertEqual(saving.sha(path), before)
        self.assertEqual(self.saver.leftovers(path), [])

    def test_flac_keeps_its_seek_table_cue_sheet_application_block_and_sound(self):
        raw = self.folder / 'raw.flac'
        fx.run('ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=d=4', '-c:a', 'flac', '-metadata',
               'artist=Test Artist', raw)
        blocks, audio = flac_blocks(raw)
        blocks = [blocks[0], (3, struct.pack('>QQH', 0, 0, 4096) + struct.pack('>QQH', 0xFFFFFFFFFFFFFFFF, 0, 0)),
                  (2, b'abcdXYZ'), (5, CUE)] + blocks[1:]
        out = b'fLaC'
        for index, (kind, data) in enumerate(blocks):
            out += bytes([kind | (128 if index == len(blocks) - 1 else 0)]) + len(data).to_bytes(3, 'big') + data
        path = self.folder / 'song.flac'
        path.write_bytes(out + audio)
        before, sound = flac_blocks(path)
        self.saver.save(path, lambda d: d['editions'].append(chapters.new_edition(
            [chapters.new_chapter(0, [{'name': 'One', 'language': 'und'}])], True)))
        after, sound_after = flac_blocks(path)
        self.assertEqual(sound_after, sound)
        for kind in (0, 2, 3, 5):
            self.assertEqual([d for k, d in after if k == kind], [d for k, d in before if k == kind], kind)
        comments = chapter_files.vorbis_comments(path)
        self.assertIn('CHAPTER001NAME=One', comments)
        self.assertTrue(any(c.lower().startswith('artist=') for c in comments))


if __name__ == '__main__':
    unittest.main()
