# Saving chapters in MP3 and FLAC keeps every other tag frame and block (review finding 2 of the chapter worker).
# Copyright © 2026 MWBM Partners. All rights reserved.
# How this file fits: a regression test for saving chapters into audio-only files. MP3 keeps chapters in ID3v2 CHAP and
# CTOC frames; FLAC keeps them as Vorbis comments. The save must change only those and leave every other frame or block
# (rating, unique id, lyrics, seek table, cue sheet) and the sound data untouched. It drives tests/chapter_saving.py (a
# Saver that calls the worker's save_chapters) and reads the files back with small parsers written in this file, so the
# check does not depend on the code under test.
"""Generated files only. An FFmpeg rewrite dropped POPM, UFID and USLT frames, turned ID3v2.3 into v2.4, and dropped a
FLAC seek table, cue sheet and application block while the checks passed. The tag is now rewritten in place."""
# hashlib fingerprints the sound data so a test can prove it did not change.
import hashlib
# Path builds file paths and reads bytes.
from pathlib import Path
# struct packs the binary numbers of ID3 frames and FLAC blocks.
import struct
# subprocess is imported but not used in this module.
import subprocess
# sys gives the import path.
import sys
# tempfile makes the throwaway folder shared by the tests.
import tempfile
# unittest is the test framework.
import unittest
# patch is imported but not used in this module.
from unittest.mock import patch

# Make src importable without installing.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
# Make the sibling fixture modules importable.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Provides vorbis_comments, which reads FLAC comments back.
import chapter_files
# Shared fixtures: tool paths, HAVE_MKV flag, and the run helper.
import chapter_fixtures as fx
# The Saver test double that calls the worker's save step.
import chapter_saving as saving
# The chapter model: new_chapter and new_edition.
import chapters
# Detects FFmpeg.
import media_fixtures as media
# The worker module, imported but not used directly in this file.
import remux_helper as worker


# Build one raw ID3v2 frame: 4-letter identifier, 4-byte size, 2 flag bytes, then the body.
# Inputs: identifier text, body bytes, version (3 = ID3v2.3 with a plain big-endian size, otherwise v2.4 with a
# 7-bits-per-byte "synchsafe" size). Output: the frame bytes.
def frame(identifier, body, version=3):
    # v2.3 stores the size as a normal 32-bit big-endian number; v2.4 stores 4 bytes of 7 bits each (top bit zero).
    size = struct.pack('>I', len(body)) if version == 3 else bytes(
        [(len(body) >> 21) & 127, (len(body) >> 14) & 127, (len(body) >> 7) & 127, len(body) & 127])
    # Identifier, size, two zero flag bytes, body.
    return identifier.encode() + size + b'\0\0' + body


# Build a whole ID3v2 tag from frames, with 64 bytes of zero padding at the end (as real taggers leave).
# Inputs: list of frame bytes, version (3 or 4), header flags byte (0x80 = unsynchronisation). Output: tag bytes.
def tag(frames, version=3, flags=0):
    # All frames followed by padding.
    data = b''.join(frames) + b'\0' * 64
    # Length of everything after the 10 byte header.
    n = len(data)
    # "ID3", version and revision, flags, then the tag size as a 4 byte synchsafe number, then the data.
    return b'ID3' + bytes([version, 0, flags]) + bytes([(n >> 21) & 127, (n >> 14) & 127, (n >> 7) & 127, n & 127]) + data


def frames_of(path):
    """[(id, whole raw frame)] of an ID3v2.3 or v2.4 tag, with the version, read here and not by the app."""
    # Read the entire file.
    data = Path(path).read_bytes()
    # Byte 3 of the header is the ID3v2 major version (3 or 4).
    version = data[3]
    # Tag size from the 4 synchsafe bytes at offsets 6..9 (7 bits each).
    size = (data[6] & 127) << 21 | (data[7] & 127) << 14 | (data[8] & 127) << 7 | (data[9] & 127)
    # Start after the 10 byte header with an empty result list.
    at, out = 10, []
    # Walk frames until the tag ends or the first zero byte (padding) is met.
    while at < 10 + size and data[at]:
        # Frame body length: plain big-endian in v2.3, synchsafe in v2.4.
        length = (int.from_bytes(data[at + 4:at + 8], 'big') if version == 3 else
                  (data[at + 4] & 127) << 21 | (data[at + 5] & 127) << 14 | (data[at + 6] & 127) << 7 | (data[at + 7] & 127))
        # Record the identifier and the complete raw frame (10 byte header plus body).
        out.append((data[at:at + 4].decode(), data[at:at + 10 + length]))
        # Move to the next frame.
        at += 10 + length
    # Also return everything after the tag: the sound data.
    return version, out, data[10 + size:]


# Parse a FLAC file into its metadata blocks. Input: path. Output: (list of (block type, body bytes), the bytes after
# the last block, which are the audio frames). Each block header is 4 bytes: bit 7 = last-block flag, low 7 bits =
# type, then a 24 bit big-endian length.
def flac_blocks(path):
    # Read the whole file.
    data = Path(path).read_bytes()
    # Skip the 4 byte "fLaC" marker.
    at, blocks = 4, []
    # Loop until the block flagged "last" is read.
    while True:
        # Type is the low 7 bits of the first byte; size is the next 3 bytes.
        kind, size = data[at] & 127, int.from_bytes(data[at + 1:at + 4], 'big')
        # Keep the type and body.
        blocks.append((kind, data[at + 4:at + 4 + size]))
        # Top bit set means this was the last metadata block.
        last = data[at] & 128
        # Advance past header and body.
        at += 4 + size
        # On the last block, return the blocks and the audio that follows.
        if last:
            return blocks, data[at:]


# A hand-built FLAC CUESHEET block body (type 5): 128 byte catalogue number, lead-in samples, flags, reserved bytes,
# 2 tracks (one real, one lead-out), each with index points. It exists so the test can prove the cue sheet survives.
CUE = (b'\0' * 128 + struct.pack('>Q', 88200) + b'\x80' + b'\0' * 258 + bytes([2])
       + struct.pack('>QB12sB13sB', 0, 1, b'\0' * 12, 0, b'\0' * 13, 1) + struct.pack('>QB3s', 0, 1, b'\0' * 3)
       + struct.pack('>QB12sB13sB', 88200, 170, b'\0' * 12, 0, b'\0' * 13, 0))


# Protects the audio-only save path: only chapter data may change. A failure means a person's rating, lyrics, ids,
# tag version, seek table, cue sheet or sound would be lost or altered by a chapter edit. Skipped without FFmpeg and
# MKVToolNix, which make the sample audio.
@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
class SoundTagsSurvive(unittest.TestCase):
    # One temporary root for the whole class, removed afterwards by addClassCleanup.
    @classmethod
    def setUpClass(cls):
        # Create the throwaway folder.
        holder = tempfile.TemporaryDirectory()
        # Make sure it is deleted when the class finishes, even after a failure.
        cls.addClassCleanup(holder.cleanup)
        # Remember the path as a Path.
        cls.root = Path(holder.name)
        # Counter that gives each test its own sub folder.
        cls.number = 0

    # Before each test: a fresh numbered folder and a Saver working in it.
    def setUp(self):
        # Next case number (stored on the class so it keeps counting).
        SoundTagsSurvive.number += 1
        # Folder for this test only.
        self.folder = self.root / f'case{self.number}'
        # Create it.
        self.folder.mkdir()
        # The save helper for this folder.
        self.saver = saving.Saver(self.folder)

    # Helper (not a test): build song.mp3 = a hand-made ID3 tag in front of 4 seconds of FFmpeg sound.
    # Inputs: tag header flags and ID3 version (3 or 4). Output: the path. The tag holds title, rating (POPM), unique id
    # (UFID), lyrics (USLT), a custom text (TXXX), private data (PRIV), artist and one chapter (CHAP) with a sub-frame.
    def mp3(self, flags=0, version=3):
        # Where the tagless sound goes first.
        raw = self.folder / 'raw.mp3'
        # Make 4 seconds of sine wave as MP3 with no ID3 tags of its own.
        fx.run('ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=d=4', '-c:a', 'libmp3lame', '-write_id3v2', '0',
               '-write_id3v1', '0', raw)
        # CHAP body: element id, start/end ms, two "no offset" markers, then a title and a link sub-frame.
        chap = (b'chp0\0' + struct.pack('>IIII', 0, 2000, 0xFFFFFFFF, 0xFFFFFFFF) + frame('TIT2', b'\x00Old one', version)
                + frame('WXXX', b'\x00link\0http://example.org/x', version))
        # The frames the save must keep, plus the CHAP it is allowed to rewrite.
        frames = [frame('TIT2', b'\x03Title\0', version),
                  frame('POPM', b'a@b.c\0' + bytes([196]) + struct.pack('>I', 7), version),
                  frame('UFID', b'http://musicbrainz.org\0abc-123', version),
                  frame('USLT', b'\x00eng\0Lyrics line', version), frame('TXXX', b'\x00mine\0val', version),
                  frame('PRIV', b'owner\0data', version), frame('TPE1', b'\x03Artist\0', version),
                  frame('CHAP', chap, version)]
        # The final file name.
        path = self.folder / 'song.mp3'
        # Tag first, then the sound.
        path.write_bytes(tag(frames, version, flags) + raw.read_bytes())
        # Give the path to the test.
        return path

    # Scenario: add a second chapter to an MP3 that has many other frames. A failure means a frame was dropped or
    # altered, the tag version changed from 2.3 to 2.4, the sound changed, or the old chapter's link was lost.
    def test_mp3_keeps_rating_ids_lyrics_the_tag_version_and_the_sound(self):
        # Build the sample.
        path = self.mp3()
        # Parse it independently before the save.
        before_version, before, rest = frames_of(path)
        # Fingerprint of the sound after the tag.
        digest = hashlib.sha256(rest).hexdigest()

        # The edit: append a second chapter at 2.5 seconds.
        def change(document):
            # The first edition's chapter list.
            rows = document['editions'][0]['chapters']
            # Add the chapter (start in nanoseconds).
            rows.append(chapters.new_chapter(2_500_000_000, [{'name': 'Second', 'language': 'und'}]))
        # Save through the real worker code.
        self.saver.save(path, change)
        # Parse again after the save.
        version, after, rest_after = frames_of(path)
        self.assertEqual(version, before_version)   # still ID3v2.3
        # The raw bytes of every frame that is not a chapter frame.
        kept = [raw for identifier, raw in before if identifier != 'CHAP']
        # They must be byte-identical after the save (CHAP and CTOC, the table of contents, may change).
        self.assertEqual([raw for identifier, raw in after if identifier not in ('CHAP', 'CTOC')], kept)
        # The sound data is unchanged.
        self.assertEqual(hashlib.sha256(rest_after).hexdigest(), digest)
        # Read the chapters back through the app's reader.
        document = self.saver.read(path)[0]
        # The first name of each chapter of the first edition.
        names = [c['names'][0]['name'] for c in document['editions'][0]['chapters']]
        # Old chapter kept, new chapter added.
        self.assertEqual(names, ['Old one', 'Second'])
        # the first chapter's own link sub-frame was kept
        chaps = [raw for identifier, raw in after if identifier == 'CHAP']
        # The WXXX link text must still be inside the first CHAP frame.
        self.assertIn(b'http://example.org/x', chaps[0])

    # Scenario: a tag with the whole-tag unsynchronisation flag, which the in-place rewrite cannot handle safely. A
    # failure means the save went ahead (and may corrupt the tag) or left the file changed or left temp files.
    def test_mp3_with_features_that_cannot_be_rewritten_is_refused_and_unchanged(self):
        path = self.mp3(flags=0x80)   # whole-tag unsynchronisation
        # Checksum of the file before the attempt.
        before = saving.sha(path)
        # The save must raise a ValueError that mentions unsynchronisation.
        with self.assertRaisesRegex(ValueError, 'unsynchronisation'):
            # The lambda adds a second chapter (it is the same edit as above).
            self.saver.save(path, lambda d: d['editions'][0]['chapters'].append(
                chapters.new_chapter(2_500_000_000, [{'name': 'Second', 'language': 'und'}])))
        # The file is byte-identical.
        self.assertEqual(saving.sha(path), before)
        # No .meedya-chapters- temp files remain.
        self.assertEqual(self.saver.leftovers(path), [])

    # Scenario: a FLAC with a seek table, application block, cue sheet and artist tag gets a chapter. A failure means
    # one of those blocks changed or vanished, the audio changed, or the chapter comments were not written.
    def test_flac_keeps_its_seek_table_cue_sheet_application_block_and_sound(self):
        # Where the plain FLAC goes first.
        raw = self.folder / 'raw.flac'
        # 4 seconds of sine wave encoded as FLAC with an artist comment.
        fx.run('ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=d=4', '-c:a', 'flac', '-metadata',
               'artist=Test Artist', raw)
        # Split it into metadata blocks and audio.
        blocks, audio = flac_blocks(raw)
        # Insert a SEEKTABLE (type 3, two points; the second is a placeholder), an APPLICATION block (type 2) and the
        # cue sheet (type 5) after STREAMINFO.
        blocks = [blocks[0], (3, struct.pack('>QQH', 0, 0, 4096) + struct.pack('>QQH', 0xFFFFFFFFFFFFFFFF, 0, 0)),
                  (2, b'abcdXYZ'), (5, CUE)] + blocks[1:]
        # Start the new file with the FLAC marker.
        out = b'fLaC'
        # Write each block header and body.
        for index, (kind, data) in enumerate(blocks):
            # Header byte: type plus the last-block flag (128) on the final block; then a 24 bit length; then the body.
            out += bytes([kind | (128 if index == len(blocks) - 1 else 0)]) + len(data).to_bytes(3, 'big') + data
        # The final file name.
        path = self.folder / 'song.flac'
        # Metadata first, then the original audio frames.
        path.write_bytes(out + audio)
        # Parse the starting point.
        before, sound = flac_blocks(path)
        # Save through the worker, adding one edition with one chapter.
        self.saver.save(path, lambda d: d['editions'].append(chapters.new_edition(
            [chapters.new_chapter(0, [{'name': 'One', 'language': 'und'}])], True)))
        # Parse the result.
        after, sound_after = flac_blocks(path)
        # The audio frames are untouched.
        self.assertEqual(sound_after, sound)
        # STREAMINFO (0), APPLICATION (2), SEEKTABLE (3) and CUESHEET (5) must be byte-identical.
        for kind in (0, 2, 3, 5):
            self.assertEqual([d for k, d in after if k == kind], [d for k, d in before if k == kind], kind)
        # Read the Vorbis comments back from the saved file.
        comments = chapter_files.vorbis_comments(path)
        # The new chapter name is there.
        self.assertIn('CHAPTER001NAME=One', comments)
        # The earlier artist tag survived too.
        self.assertTrue(any(c.lower().startswith('artist=') for c in comments))


# Allow running this file directly with python3.
if __name__ == '__main__':
    # Hand over to unittest's runner.
    unittest.main()
