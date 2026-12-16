# Checks the music tag writers for MP3 and FLAC (#391, D-246): the tag changes, everything else is copied exactly.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Generated files only: the tags are built here byte by byte, the sound is stand-in bytes (the writers copy it and
the tests compare it), and pictures are made with FFmpeg. No network."""
# hashlib.sha256 compares the sound bytes before and after a rewrite.
import hashlib
# struct builds FLAC block fields (little-endian comment lengths, big-endian picture fields).
import struct
# subprocess runs FFmpeg to draw the test pictures.
import subprocess
# sys.path is edited below so src/ and tests/ modules import.
import sys
# tempfile gives every test its own scratch folder.
import tempfile
# unittest is the test framework.
import unittest
# Path builds file locations.
from pathlib import Path

# Repository root (this file is in tests/).
ROOT = Path(__file__).resolve().parents[1]
# Put src/ on the import path for the worker modules.
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
# Put tests/ on the import path for the shared test helpers.
sys.path.insert(0, str(ROOT / 'tests'))
# chapter_sound holds the MP3 and FLAC tag writers under test.
import chapter_sound
# library_metadata holds the music record and the reader that reads tags back, so each write can be checked by reading it again.
import library_metadata as library
# media_fixtures says where FFmpeg is.
import media_fixtures as media
# Helpers that build ID3 frames and tags byte by byte (frame, tag, text, txxx).
from test_music_record import frame, tag, text, txxx
# full_record builds a complete music record and COMPARED lists the fields that must survive a write and read back.
from test_music_tags_mp4_mkv import full_record, COMPARED

# Stand-in sound: an MP3 frame header followed by 5120 bytes; the writers never decode it, they only copy it, so any bytes work.
SOUND = b'\xff\xfb\x90\x00' + bytes(range(256)) * 20
# A fixed MusicBrainz release-track id; it is never used in this file (NOTE: unused constant, full_record carries its own copy).
RTK = '0f2d1c3a-7e0b-4c0e-9b1a-2f2f4d9d3a11'


# Shared base: gives every test its own scratch folder and a way to make a small cover picture.
class Base(unittest.TestCase):
    # Before each test make a temporary folder.
    def setUp(self):
        # addCleanup deletes it afterwards even if the test fails.
        self.directory = tempfile.TemporaryDirectory()
        # The folder as a Path.
        self.addCleanup(self.directory.cleanup)
        self.dir = Path(self.directory.name)

    # Helper: draw a 64x48 one-colour picture with FFmpeg and return its bytes.
    def picture(self, name, color='red'):
        # Where the picture is written.
        path = self.dir / name
        # One frame of a solid colour from the lavfi virtual source; the file extension picks the format (jpg or png).
        subprocess.run([media.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', f'color=c={color}:s=64x48', '-frames:v', '1',
                        str(path)], check=True)
        # Return the file's bytes, which is what the writers take as a cover.
        return path.read_bytes()


# MP3 tests: the ID3v2 tag writer must change only the tags asked for, keep every other frame byte for byte, keep the sound identical, and refuse tags it cannot rewrite safely (#391, D-246).
class Mp3Tests(Base):
    # Helper: write a stand-in MP3 made from the given tag frames and the stand-in sound, and return its path.
    def make(self, frames, version=3, name='a.mp3'):
        # Where the file goes.
        path = self.dir / name
        # Build the tag at the chosen ID3 version (3 or 4), then append the sound.
        path.write_bytes(tag(frames, version) + SOUND)
        # Return the path.
        return path

    # Helper: write music tags into a copy of 'source' and return the new path and the writer's result.
    def written(self, source, names, cover=None, name='out.mp3'):
        # Where the output goes.
        target = self.dir / name
        # Call the MP3 tag writer with the tag names, and an optional cover.
        result = chapter_sound.write_music_mp3(source, target, names, cover)
        # Return both.
        return target, result

    # Helper: the version, frames and end offset of the tag in a file.
    def frames_of(self, path):
        # Read the bytes of the tag at the start of the file.
        head = chapter_sound.tag_head(path)
        # Parse them.
        return chapter_sound.read_tag(head)

    # Helper: a SHA-256 of everything after the tag, which is the sound.
    def sound_of(self, path):
        # Open the file for reading in bytes.
        with open(path, 'rb') as file:
            # Skip to the end of the tag (the third value from the tag parser).
            file.seek(chapter_sound.read_tag(chapter_sound.tag_head(path))[2])
            # Hash the remaining bytes and return the hex text.
            return hashlib.sha256(file.read()).hexdigest()

    # Scenario: the names the writer uses for custom text frames (TXXX) and standard text frames agree with the reader. A failure means a field is written under a name the reader would not find again.
    def test_the_txxx_names_agree_with_the_reader(self):
        # Each writer name with its TXXX description.
        for vorbis, description in chapter_sound.ID3_TXXX_NAMES.items():
            # Names the reader treats as MusicBrainz ids must have the same description.
            if vorbis in library.MUSIC_ID_NAMES:
                # Same description required.
                self.assertEqual(description, library.MUSIC_ID_NAMES[vorbis])
            # Otherwise it must be one of the reader's other names.
            else:
                # That name is in the other-names list.
                self.assertIn(vorbis, library.MUSIC_OTHER_NAMES)
        # Each name with its standard text frame id.
        for vorbis, frame_id in chapter_sound.ID3_TEXT_FRAMES.items():
            # The reader maps that frame id back to the same name.
            self.assertEqual(library.ID3_MUSIC_FRAMES[frame_id], vorbis)

    # Scenario: an ID3 2.4 file with other frames, an old title, an old album id and an old picture is rewritten. Names written are replaced, anything else is copied byte for byte, the new front cover is added beside the old picture, and the sound is the same. A failure means the writer lost or duplicated data.
    def test_version_2_4_round_trip_keeps_other_frames_and_the_sound(self):
        # A picture frame (type 0 'other') that the writer must keep untouched.
        other_picture = frame('APIC', b'\x00image/jpeg\x00\x00\x00' + b'\xff\xd8other', 4)
        # A tag in version 2.4 with an old title, composer, the picture, a rating (POPM), a unique id (UFID), a custom KEEP field and an old MusicBrainz album id.
        source = self.make([text('TIT2', 'Old Title', version=4), text('TCOM', 'Roger Waters', version=4), other_picture,
                            frame('POPM', b'me\0\x80\0\0\0\x05', 4), frame('UFID', b'http://other.example\0abc', 4),
                            txxx('KEEP', 'this', 4), txxx('MusicBrainz Album Id', 'old', 4)], 4)
        # A new front cover picture.
        cover = self.picture('c.jpg')
        # A full music record to write.
        record = full_record()
        # Write all the names and the cover.
        target, result = self.written(source, library.music_names_to_write(record), cover)
        # The tag stays at version 2.4.
        self.assertEqual(result['version'], 4)
        # Read the written tag back as a record.
        again = library.music_from_file(target)
        # Every compared field must read back as written.
        for field in COMPARED:
            self.assertEqual(again[field], record[field], field)
        # Parse the original tag.
        _, before, _ = self.frames_of(source)
        # Parse the written tag.
        version, after, _ = self.frames_of(target)
        # The version did not change.
        self.assertEqual(version, 4)
        # Raw bytes of every written frame.
        raw_after = [raw for _, raw in after]
        # Frames this writer does not write are copied byte for byte, in order.
        # Walk the frames of the original.
        for identifier, raw in before:
            # Composer, rating, picture, unique id and KEEP custom field are all untouched kinds.
            if identifier in ('TCOM', 'POPM', 'APIC') or raw.startswith(b'UFID') or b'KEEP' in raw:
                # Their exact bytes must still be in the new tag.
                self.assertIn(raw, raw_after, identifier)
        # One title, one album ID: the old copies are gone.
        # Exactly one title frame.
        self.assertEqual([i for i, _ in after].count('TIT2'), 1)
        # Exactly one custom frame for the plain album id (not the release or artist ids).
        self.assertEqual(sum(1 for i, r in after if i == 'TXXX' and b'Album Id' in r and b'Release' not in r and b'Artist' not in r), 1)
        # The sound after the tag is the same.
        self.assertEqual(self.sound_of(target), self.sound_of(source))
        # The old picture stays, the new front cover is type 3.
        # The picture type of each picture frame.
        types = [chapter_sound._apic_type(raw) for i, raw in after if i == 'APIC']
        # One old (type 0) and the new front cover (type 3).
        self.assertEqual(sorted(types), [0, 3])

    # Scenario (#557 item 5): an MP3's own cover test. A JPEG and a PNG cover are each written as one front-cover (type 3) picture frame with the exact bytes and the matching picture type name. A failure means the MP3 cover is re-encoded, mislabelled or duplicated.
    def test_an_mp3_cover_is_written_with_its_exact_bytes_and_type_name(self):
        # Each picture format with the type name an MP3 reader needs.
        for name, mime in (('c.jpg', b'image/jpeg'), ('c.png', b'image/png')):
            # The picture bytes.
            cover = self.picture(name)
            # A bare tag with one title, then the cover written beside it.
            source = self.make([text('TIT2', 'Old')], name=f'in-{name}.mp3')
            # Write with the cover.
            target, _ = self.written(source, library.music_names_to_write(full_record()), cover, name=f'out-{name}.mp3')
            # The picture frames of the written tag.
            pictures = [raw for i, raw in self.frames_of(target)[1] if i == 'APIC']
            # Exactly one, as the front cover.
            self.assertEqual(len(pictures), 1)
            # It is type 3 (front cover).
            self.assertEqual(chapter_sound._apic_type(pictures[0]), 3)
            # It names its picture format and holds the bytes exactly as given.
            self.assertIn(mime, pictures[0][:32])
            # The bytes are the picture's own, not a re-encoded copy.
            self.assertTrue(pictures[0].endswith(cover))

    # Scenario: a 2.3 tag stays 2.3 and the date is written as year (TYER) and day-month (TDAT), not the 2.4 TDRC frame. A failure means the writer upgrades the tag version or writes frames old players cannot read.
    def test_version_2_3_stays_and_dates_are_split(self):
        # A 2.3 tag with title, year 1999 and day-month 0101.
        source = self.make([text('TIT2', 'Old'), text('TYER', '1999'), frame('TDAT', b'\x000101')])
        # Full record.
        record = full_record()
        # Write the names.
        target, _ = self.written(source, library.music_names_to_write(record))
        # Read the written tag.
        version, frames, _ = self.frames_of(target)
        # Version still 2.3.
        self.assertEqual(version, 3)
        # Frame ids found.
        ids = [i for i, _ in frames]
        # One year frame and one day-month frame, replaced not added.
        self.assertEqual((ids.count('TYER'), ids.count('TDAT')), (1, 1))
        # No 2.4 date frame appears in a 2.3 tag.
        self.assertNotIn('TDRC', ids)
        # Read the file back as a record.
        again = library.music_from_file(target)
        # Each compared field must match.
        for field in COMPARED:
            self.assertEqual(again[field], record[field], field)

    # Scenario: a file without any tag gets a new 2.4 tag and the sound is byte for byte the same after it. A failure means the sound moves or is damaged.
    def test_a_file_with_no_tag_gets_one_and_the_sound_is_the_same(self):
        # A file with only sound.
        source = self.dir / 'plain.mp3'
        # Write the stand-in bytes.
        source.write_bytes(SOUND)
        # Write title and artist.
        target, result = self.written(source, {'TITLE': ['Money'], 'ARTIST': ['Pink Floyd']})
        # The new tag is version 2.4.
        self.assertEqual(result['version'], 4)
        # Everything after the new tag equals the original sound.
        self.assertEqual(target.read_bytes()[chapter_sound.size_of_tag(target):], SOUND)
        # The title reads back.
        self.assertEqual(library.music_from_file(target)['title'], 'Money')

    # Scenario: chapters (CHAP and CTOC frames) written before survive a music-tag rewrite unchanged. A failure means a music-tag edit deletes the file's chapters.
    def test_chapters_survive(self):
        # A tag with only a title.
        source = self.make([text('TIT2', 'Old')])
        # Where the chaptered file goes.
        withchapters = self.dir / 'ch.mp3'
        # Add two chapters, Intro and Main, with their times in nanoseconds.
        chapter_sound.write_mp3(source, withchapters, [(0, 1_000_000_000, 'Intro'), (1_000_000_000, 2_000_000_000, 'Main')])
        # Read the chapters back as they were.
        before = chapter_sound.read_chapters(chapter_sound.tag_head(withchapters))
        # Rewrite the tag with a full record and a cover.
        target, _ = self.written(withchapters, library.music_names_to_write(full_record()), self.picture('c.jpg'))
        # Chapters after are the same as before.
        self.assertEqual(chapter_sound.read_chapters(chapter_sound.tag_head(target)), before)
        # Read the frames.
        _, frames, _ = self.frames_of(target)
        # Two chapter frames.
        self.assertEqual([i for i, _ in frames].count('CHAP'), 2)
        # One table of contents frame.
        self.assertEqual([i for i, _ in frames].count('CTOC'), 1)

    # Scenario: a tag at ID3 version 2.2 (which the writer will not rewrite) and a tag with a flag bit set are refused with ValueError and no output file is made. A failure means the writer could damage a tag it does not understand.
    def test_a_tag_it_cannot_rewrite_is_refused_and_nothing_is_written(self):
        # Source path for the old tag.
        old = self.dir / 'old.mp3'
        # A good 2.3 tag, used as a base.
        body = tag([text('TIT2', 'x')], 3)
        # Change the version byte to 2 to fake a 2.2 tag.
        old.write_bytes(b'ID3\x02' + body[4:] + SOUND)
        # Where the writer would write.
        target = self.dir / 'out.mp3'
        # The writer must raise ValueError.
        with self.assertRaises(ValueError):
            # Try to write.
            chapter_sound.write_music_mp3(old, target, {'TITLE': ['y']})
        # No output exists.
        self.assertFalse(target.exists())
        # Source path for the flagged tag.
        flagged = self.dir / 'flag.mp3'
        # Set a flag bit in byte 5 (the tag's flags) so it looks like an unsupported option, such as unsynchronisation.
        flagged.write_bytes(body[:5] + b'\x80' + body[6:] + SOUND)
        # The writer must raise ValueError again.
        with self.assertRaises(ValueError):
            # Try to write.
            chapter_sound.write_music_mp3(flagged, target, {'TITLE': ['y']})
        # No output exists.
        self.assertFalse(target.exists())

    # Scenario: two genres in a 2.4 tag are written as two values. A failure means a multi-genre record is cut down to one genre.
    def test_several_genres_in_a_version_2_4_tag(self):
        # An empty 2.4 tag.
        source = self.make([], 4)
        # Write Rock and Pop.
        target, _ = self.written(source, {'GENRE': ['Rock', 'Pop']})
        # Both read back, in order.
        self.assertEqual(library.music_from_file(target)['genres'], ['Rock', 'Pop'])


# Helper: build a FLAC file from comment lines, extra metadata blocks and sound bytes. Layout: the 'fLaC' marker, then blocks with a type, a length and the data; the last block has bit 0x80 set.
def flac_bytes(comments, extra_blocks=(), audio=b'\xff\xf8' * 40):
    # The vendor string of the comment block.
    vendor = b'test'
    # Comment block: vendor length and text, then the number of comments, all little-endian 32-bit numbers.
    body = struct.pack('<I', len(vendor)) + vendor + struct.pack('<I', len(comments))
    # For each comment line.
    for line in comments:
        # Encode as UTF-8.
        raw = line.encode('utf-8')
        # Each comment is a little-endian length and the text.
        body += struct.pack('<I', len(raw)) + raw
    # Block list: type 0 (the stream info, 34 zero bytes), type 4 (the comments), then any extras.
    blocks = [(0, bytes(34)), (4, body), *extra_blocks]
    # Start with the FLAC marker.
    out = b'fLaC'
    # Walk the blocks with their positions.
    for index, (kind, data) in enumerate(blocks):
        # Write the type byte (adding 0x80 to the last one), a 3-byte big-endian length and the data.
        out += bytes([kind | (0x80 if index == len(blocks) - 1 else 0)]) + len(data).to_bytes(3, 'big') + data
    # Finally the sound frames.
    return out + audio


# Helper: build one FLAC picture block: type, mime text, empty description, size and colour fields, then the picture bytes.
def picture_block(kind, data, mime=b'image/jpeg'):
    # Picture type, mime length and text, description length 0, then width, height, depth and colour count, then the data length and data (all big-endian).
    return (struct.pack('>I', kind) + struct.pack('>I', len(mime)) + mime + struct.pack('>I', 0)
            + struct.pack('>IIII', 8, 8, 24, 0) + struct.pack('>I', len(data)) + data)


# FLAC tests: the writer must replace the comments it writes, keep every other block and the sound exactly, and refuse files that are not FLAC (#391, D-246).
class FlacTests(Base):
    # Scenario: a FLAC with a seek table, an old front cover, another picture, padding and a lower-case Album comment is rewritten with a full record and a cover. A failure means a block or comment was lost, duplicated or the sound moved.
    def test_round_trip_keeps_other_blocks_and_comments(self):
        # An old front cover (type 3) and another picture (type 0).
        old_front, other = picture_block(3, b'\xff\xd8old'), picture_block(0, b'\xff\xd8other')
        # Where the source goes.
        source = self.dir / 'a.flac'
        # Comments old title, old artist, a replay gain value to keep and an Album in different capitals; blocks seek table (3), the two pictures and padding (1).
        source.write_bytes(flac_bytes(['TITLE=Old', 'ARTIST=Old', 'REPLAYGAIN_TRACK_GAIN=-1.0 dB', 'Album=Old Album'],
                                      [(3, bytes(18)), (6, old_front), (6, other), (1, bytes(100))]))
        # New cover as PNG.
        cover = self.picture('c.png')
        # Full record.
        record = full_record()
        # Target.
        target = self.dir / 'out.flac'
        # Write names and cover.
        result = chapter_sound.write_music_flac(source, target, library.music_names_to_write(record), cover)
        # No notes (no problems to report).
        self.assertEqual(result['notes'], [])
        # Read it back.
        again = library.music_from_file(target)
        # Each compared field matches.
        for field in COMPARED:
            self.assertEqual(again[field], record[field], field)
        # Blocks of the source.
        _, before, _ = chapter_sound.flac_blocks(source)
        # Blocks of the target.
        _, after, _ = chapter_sound.flac_blocks(target)
        # The seek table, the other picture and the padding are the same bytes; the old front cover is replaced.
        # For each source block.
        for kind, data in before:
            # Stream info, seek table, padding or the other picture.
            if kind in (0, 3, 1) or data == other:
                # It must be unchanged in the target.
                self.assertIn((kind, data), after)
        # The old front cover is gone.
        self.assertNotIn((6, old_front), after)
        # Pictures in the target.
        pictures = [d for k, d in after if k == 6]
        # Exactly two: the other picture and the new cover.
        self.assertEqual(len(pictures), 2)
        # One is a front cover (type 3) holding the new bytes.
        self.assertTrue(any(d.startswith(struct.pack('>I', 3)) and cover in d for d in pictures))
        # The replay gain comment, which this writer does not write, is kept.
        self.assertIn(b'REPLAYGAIN_TRACK_GAIN=-1.0 dB', target.read_bytes())
        # The same name in another case is replaced, not duplicated.
        # The old Album line is gone.
        self.assertNotIn(b'Album=Old Album', target.read_bytes())
        # The last 80 bytes are the original sound.
        self.assertEqual(target.read_bytes()[-80:], b'\xff\xf8' * 40)
        # The inventory (everything except the comments we write, and a digest of the sound) matches.
        self.assertEqual(chapter_sound.flac_inventory(source)['rest'], chapter_sound.flac_inventory(target)['rest'])

    # Scenario: CHAPTER lines inside the FLAC comments are kept while the title is replaced. A failure means a tag edit removes the file's chapters.
    def test_chapters_survive(self):
        # Source path.
        source = self.dir / 'c.flac'
        # Comments with a title and one chapter and its name.
        source.write_bytes(flac_bytes(['TITLE=Old', 'CHAPTER001=00:00:00.000', 'CHAPTER001NAME=Intro']))
        # Target path.
        target = self.dir / 'out.flac'
        # Replace only the title.
        chapter_sound.write_music_flac(source, target, {'TITLE': ['New']})
        # Read the output bytes.
        data = target.read_bytes()
        # The chapter time line is still there.
        self.assertIn(b'CHAPTER001=00:00:00.000', data)
        # So is the chapter name.
        self.assertIn(b'CHAPTER001NAME=Intro', data)
        # The old title is gone.
        self.assertNotIn(b'TITLE=Old', data)

    # Scenario: a FLAC without a comment block gets one. A failure means a file with no tags cannot be tagged.
    def test_a_flac_with_no_comment_block_gets_one(self):
        # Source path.
        source = self.dir / 'n.flac'
        # A FLAC with only the stream info block (marked last, 34 bytes) and a little sound.
        blocks = b'fLaC' + bytes([0x80]) + (34).to_bytes(3, 'big') + bytes(34) + b'\xff\xf8' * 4
        # Write it.
        source.write_bytes(blocks)
        # Target path.
        target = self.dir / 'out.flac'
        # Write a title.
        chapter_sound.write_music_flac(source, target, {'TITLE': ['New']})
        # It reads back.
        self.assertEqual(library.music_from_file(target)['title'], 'New')

    # Scenario: a file that is not FLAC raises ValueError and nothing is written. A failure means a wrong file could be overwritten or a bad output left behind.
    def test_not_flac_is_refused_and_nothing_is_written(self):
        # Source path.
        source = self.dir / 'x.flac'
        # Text that is not FLAC.
        source.write_bytes(b'not a flac file')
        # Target path.
        target = self.dir / 'out.flac'
        # The writer must raise ValueError.
        with self.assertRaises(ValueError):
            # Try to write.
            chapter_sound.write_music_flac(source, target, {'TITLE': ['New']})
        # No output.
        self.assertFalse(target.exists())


# Run the tests when the file is executed directly.
if __name__ == '__main__':
    # unittest.main finds and runs the classes above.
    unittest.main()
