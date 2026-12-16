# Tests of make_fast_start in src/engine/mp4_edits.py: moving the MP4 index (the moov box) in front of the media data (mdat).
# A "fast start" file lets a player begin playing from the web before the whole file has arrived. The tests build small
# files with FFmpeg and small hand-made box edits, then check the layout, the media bytes, chapters and the refusals.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""make_fast_start (D-116, #225, package F1): the index goes in front, the media bytes stay equal, bad files are refused.

Every file is generated in a temporary folder. Nothing here uses real recordings.
"""
import os  # os reads the MEEDYA_LARGE_TESTS setting.
# shutil copies files and removes folders.
import shutil
# struct builds binary box fields.
import struct
# sys gives access to the import path.
import sys
# tempfile makes private working folders.
import tempfile
# unittest is the test framework.
import unittest
# Path builds file paths.
from pathlib import Path

# Project root is one folder above tests/; src/ and tests/ go on the import path (the noqa marks late imports as intended).
ROOT = Path(__file__).resolve().parent.parent
# Put src/ on the import path so the worker modules can be imported.
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
# Put tests/ on the import path for the fixture helpers.
sys.path.insert(0, str(ROOT / 'tests'))
# library_metadata reads MP4 boxes; mp4_edits holds make_fast_start; media_fixtures makes the sample clips.
import library_metadata as library  # noqa: E402
import mp4_edits  # noqa: E402
import media_fixtures as media  # noqa: E402


# Lists the four-letter names of a file's top-level MP4 boxes in file order (for example ftyp, moov, mdat). Input: a path.
# Reading the whole file's box list shows whether the index (moov) comes before or after the media data (mdat).
def top_kinds(path):
    # Open as bytes; find_boxes walks boxes between offset 0 and the end (seek(0, 2) moves to the end and returns its offset).
    with open(path, 'rb') as file:
        # List the box names; seek(0, 2) returns the file size, the end of the search range.
        return [item[0] for item in library.find_boxes(file, 0, file.seek(0, 2))]


# Protects make_fast_start (D-116, #225): the index must end up in front of the media data with free room after it for
# later edits, the media samples must be byte-identical, and damaged or unsuitable files must be refused cleanly. A failure
# means web playback starts slowly, media is changed or lost, or a bad file produces a half-written output.
@unittest.skipUnless(media.FFMPEG, 'FFmpeg is not installed')
class MakeFastStartTests(unittest.TestCase):
    # Builds the shared source files once: an H.264 clip and copies of it as MP4, MOV and sound-only M4A, all with the
    # index at the end (FFmpeg's default without +faststart).
    @classmethod
    def setUpClass(cls):
        # Private folder for every file made here (removed in tearDownClass).
        cls.folder = Path(tempfile.mkdtemp(prefix='fast-start-'))
        # A 3 second H.264 clip as the base.
        cls.clip = media.make_clip(cls.folder / 'clip-base.mp4', media.H264, 1, seconds=3)
        # FFmpeg without +faststart writes the index at the end.
        cls.tail = cls.folder / 'tail.mp4'
        # Copy without +faststart: the index stays at the end.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', cls.clip, '-c', 'copy', cls.tail)
        # The same streams in a QuickTime (.mov) container.
        cls.tail_mov = cls.folder / 'tail.mov'
        # The same for QuickTime (.mov).
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', cls.clip, '-c', 'copy', cls.tail_mov)
        # Sound only (-vn drops video) in an M4A container.
        cls.m4a = cls.folder / 'tail.m4a'
        # Sound only: -vn drops the video, -c:a copy keeps the sound as it is.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', cls.clip, '-vn', '-c:a', 'copy', cls.m4a)

    # Removes the temporary folder; ignore_errors keeps cleanup from hiding the real test result.
    @classmethod
    def tearDownClass(cls):
        # Delete the whole folder; ignore_errors stops cleanup problems hiding the test result.
        shutil.rmtree(cls.folder, ignore_errors=True)

    # Scenario: the three source files. Failure means the fixtures are not what later tests assume (so they prove nothing).
    def test_the_sources_really_have_the_index_at_the_end(self):
        # Every source must have the index at the end.
        for path in (self.tail, self.tail_mov, self.m4a):
            # movie_layout reports fast_start True only when the index is in front.
            self.assertFalse(library.movie_layout(path)['fast_start'], path.name)

    # Scenario: MP4, MOV and M4A are each rewritten with a reserve (video: RESERVE_VIDEO, sound: RESERVE_SOUND bytes of
    # free space). Failure means the index is not first, the reserve is missing, or the sample data differs.
    def test_mp4_mov_and_m4a_get_the_index_in_front_with_the_reserve_and_equal_samples(self):
        # MP4 and MOV get the video reserve, M4A the sound reserve.
        for path, reserve in ((self.tail, mp4_edits.RESERVE_VIDEO), (self.tail_mov, mp4_edits.RESERVE_VIDEO),
                              (self.m4a, mp4_edits.RESERVE_SOUND)):
            # Name the file in a failure message.
            with self.subTest(path.name):
                # Output path for this file.
                target = self.folder / f'out-{path.name}'
                # Start from nothing, in case an earlier run left the file.
                target.unlink(missing_ok=True)
                # make_fast_start returns True when it wrote a new file.
                self.assertTrue(mp4_edits.make_fast_start(path, target, reserve))
                # List the top-level boxes of the output.
                kinds = top_kinds(target)
                # moov comes before mdat...
                self.assertLess(kinds.index(b'moov'), kinds.index(b'mdat'))
                # ...and a free box (reserved space for later edits) follows it directly.
                self.assertEqual(kinds[kinds.index(b'moov') + 1], b'free')
                # The reserve really is at least the requested size.
                self.assertGreaterEqual(mp4_edits.reserve_after_index(target), reserve)
                # A per-track digest of the sample data must be the same before and after.
                self.assertEqual(mp4_edits._digest_tracks(path), mp4_edits._digest_tracks(target))
                # FFmpeg reads it and finds the same packets.
                self.assertEqual(media.run(media.FFMPEG, '-v', 'error', '-i', path, '-map', '0', '-c', 'copy',
                                           '-f', 'md5', '-'),
                                 media.run(media.FFMPEG, '-v', 'error', '-i', target, '-map', '0', '-c', 'copy',
                                           '-f', 'md5', '-'))

    # Scenario: a video file and a sound-only file. Failure means sound files get the large video reserve or the reverse.
    def test_the_reserve_is_chosen_by_what_the_file_holds(self):
        # A video file gets the video reserve.
        self.assertEqual(mp4_edits.reserve_for(self.tail), mp4_edits.RESERVE_VIDEO)
        # A sound-only file gets the sound reserve.
        self.assertEqual(mp4_edits.reserve_for(self.m4a), mp4_edits.RESERVE_SOUND)

    # Scenario: run twice with the same reserve, then with a larger one. Failure means a finished file is rewritten for
    # nothing, or a bigger reserve is ignored.
    def test_a_file_that_is_already_fast_start_with_enough_reserve_is_left_alone(self):
        # Output path of the first pass.
        first = self.folder / 'first.mp4'
        # Remove any file left by an earlier run.
        first.unlink(missing_ok=True)
        # First pass makes the fast start file with a 4096 byte reserve.
        mp4_edits.make_fast_start(self.tail, first, 4096)
        # Output path of the second pass.
        second = self.folder / 'second.mp4'
        # Remove any file left by an earlier run.
        second.unlink(missing_ok=True)
        # Second pass has nothing to do: returns False and writes nothing.
        self.assertFalse(mp4_edits.make_fast_start(first, second, 4096))
        # And no output file was written.
        self.assertFalse(second.exists())
        # A larger reserve is made.
        self.assertTrue(mp4_edits.make_fast_start(first, second, 64 * 1024))
        # The larger reserve is really there.
        self.assertGreaterEqual(mp4_edits.reserve_after_index(second), 64 * 1024)
        # And the samples are still identical.
        self.assertEqual(mp4_edits._digest_tracks(first), mp4_edits._digest_tracks(second))

    # Scenario: a file FFmpeg already made with +faststart (index first but no reserve). Failure means such files never
    # get the room needed for later in-place edits.
    def test_a_fast_start_file_from_ffmpeg_gets_a_reserve(self):
        # Output path of the FFmpeg-made fast start file.
        ffmpeg_made = self.folder / 'ffmpeg-fast.mp4'
        # -movflags +faststart makes FFmpeg move the index to the front itself.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.clip, '-c', 'copy',
                  '-movflags', '+faststart', ffmpeg_made)
        # Sanity check: FFmpeg did put the index in front.
        self.assertTrue(library.movie_layout(ffmpeg_made)['fast_start'])
        # Output path of our rewrite.
        target = self.folder / 'ffmpeg-fast-reserved.mp4'
        # Remove any file left by an earlier run.
        target.unlink(missing_ok=True)
        # It still gets rewritten, because the reserve is missing.
        self.assertTrue(mp4_edits.make_fast_start(ffmpeg_made, target, mp4_edits.RESERVE_VIDEO))
        # The reserve is now present.
        self.assertGreaterEqual(mp4_edits.reserve_after_index(target), mp4_edits.RESERVE_VIDEO)

    # Scenario: a file with two chapters. Failure means moving the index drops or changes the chapter list.
    def test_chapters_survive(self):
        # An FFmetadata file: two chapters in milliseconds (0-1.5 s "One", 1.5-3 s "Two").
        listed = self.folder / 'chapters.ffmeta'
        # Write the chapter list text.
        listed.write_text(';FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=1500\ntitle=One\n'
                          '[CHAPTER]\nTIMEBASE=1/1000\nSTART=1500\nEND=3000\ntitle=Two\n')
        # Output path of the file with chapters.
        source = self.folder / 'chapters.mp4'
        # Take the chapters from the second input (-map_chapters 1) while copying every stream of the first.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.clip, '-i', listed, '-map', '0',
                  '-map_chapters', '1', '-c', 'copy', source)
        # Output path.
        target = self.folder / 'chapters-fast.mp4'
        # Move the index to the front.
        mp4_edits.make_fast_start(source, target, 8192)
        # Small helper: ffprobe's JSON list of the chapters of a file.
        listing = lambda p: media.run(shutil.which('ffprobe'), '-v', 'error', '-show_chapters', '-of', 'json', p)
        # Identical chapter listings before and after.
        self.assertEqual(listing(source), listing(target))

    # Scenario: a fragmented MP4 (media in many pieces, as used for streaming). Failure means it is rewritten wrongly or
    # a half-written target is left behind.
    def test_a_fragmented_file_is_refused(self):
        # Output path of the fragmented file.
        fragmented = self.folder / 'frag.mp4'
        # frag_keyframe+empty_moov makes FFmpeg write a fragmented file.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.clip, '-c', 'copy',
                  '-movflags', 'frag_keyframe+empty_moov', fragmented)
        # Where a rewrite would go.
        target = self.folder / 'frag-out.mp4'
        # ValueError is the function's "this file cannot be handled" signal.
        with self.assertRaises(ValueError):
            # The call under test must raise ValueError.
            mp4_edits.make_fast_start(fragmented, target)
        # And nothing is left at the target path.
        self.assertFalse(target.exists())

    # Scenario: a file with two indexes, one with no index at all, and one with a compressed index (cmov). Failure means
    # an ambiguous or unreadable file is accepted and rewritten into something wrong.
    def test_two_indexes_a_missing_index_and_a_compressed_index_are_refused(self):
        # The whole source as bytes.
        data = self.tail.read_bytes()
        # Find the moov box as (kind, start offset, size) in the source.
        with open(self.tail, 'rb') as file:
            # The index box as (kind, start, size).
            moov = [item for item in library.find_boxes(file, 0, len(data)) if item[0] == b'moov'][0]
        # Path for the two-index file.
        two = self.folder / 'two.mp4'
        # Append a second copy of the index after the first.
        two.write_bytes(data + data[moov[1]:moov[1] + moov[2]])
        # Path for the compressed-index file.
        compressed = self.folder / 'cmov.mp4'
        # An index whose only child is a cmov (compressed movie) box, an old format this code does not unpack.
        body = library.box(b'cmov', b'dcom' + bytes(8))
        # The file up to the index, then the index with only the compressed child.
        compressed.write_bytes(data[:moov[1]] + library.box(b'moov', body))
        # Path for the file with no index.
        nothing = self.folder / 'nothing.mp4'
        # Cut the file off before the index, leaving only its first 32 bytes.
        nothing.write_bytes(data[:moov[1]][:32] + b'')
        # Try each bad file.
        for path in (two, compressed, nothing):
            # Name the file in a failure, and expect ValueError.
            with self.subTest(path.name), self.assertRaises(ValueError):
                # The refused output path.
                mp4_edits.make_fast_start(path, self.folder / 'refused.mp4')
        # No output may exist for any of them.
        self.assertFalse((self.folder / 'refused.mp4').exists())

    # Scenario: a file cut in half. Failure means a damaged file produces output or raises something other than ValueError.
    def test_a_damaged_file_stops_with_a_value_error_and_leaves_no_target(self):
        # The whole source as bytes.
        data = self.tail.read_bytes()
        # Path for the damaged file.
        broken = self.folder / 'broken.mp4'
        # Keep only the first half of the bytes (the index at the end is lost).
        broken.write_bytes(data[:len(data) // 2])
        # Where a rewrite would go.
        target = self.folder / 'broken-out.mp4'
        # The call must raise ValueError.
        with self.assertRaises(ValueError):
            # Call under test.
            mp4_edits.make_fast_start(broken, target)
        # No output may exist.
        self.assertFalse(target.exists())

    # Scenario: a progress callback is passed. Failure means the progress bar never completes or goes backwards.
    def test_progress_is_reported_and_ends_at_one(self):
        # seen collects every value the function reports (a fraction from 0 to 1).
        seen = []
        # Output path.
        target = self.folder / 'progress.mp4'
        # Remove any file left by an earlier run.
        target.unlink(missing_ok=True)
        # Pass seen.append as the progress callback.
        mp4_edits.make_fast_start(self.tail, target, 8192, seen.append)
        # The last report is complete...
        self.assertEqual(seen[-1], 1.0)
        # ...and the values never go down.
        self.assertEqual(seen, sorted(seen))


# Protects _remap_offsets, which shifts every chunk offset (stco, 32 bit; co64, 64 bit) when the index moves in front of
# the media data. A failure means players would look for the samples at the wrong place after the move.
class OffsetTests(unittest.TestCase):
    """Box-level fixtures: a table of 32-bit offsets and a table of 64-bit ones."""

    # Test helper: builds a trak > mdia > minf > stbl > stco/co64 box tree holding the given offsets. kind is b'stco'
    # (4 bytes per offset) or b'co64' (8 bytes). Each table is version/flags (4 zero bytes), a count and the offsets.
    def stbl(self, kind, offsets):
        # struct code: 'I' unsigned 32-bit, 'Q' unsigned 64-bit.
        form = 'I' if kind == b'stco' else 'Q'
        # Nested box() calls build trak > mdia > minf > stbl > table, from the inside out.
        return library.box(b'trak', library.box(b'mdia', library.box(b'minf', library.box(
            b'stbl', library.box(kind, bytes(4) + struct.pack('>I', len(offsets))
                                 + struct.pack(f'>{len(offsets)}{form}', *offsets))))))

    # Test helper: reads back the offsets of the first table of the given kind from a box body, by walking the tree.
    def offsets(self, body, kind):
        # Collects each table found (as a tuple of numbers).
        found = []

        # Recursive walk down through container boxes until the wanted table is reached.
        def walk(data):
            # Walk every box at this level.
            for key, value in library.atoms(data):
                # Container boxes are searched inside.
                if key in mp4_edits.CONTAINERS:
                    # Recursive call into the container.
                    walk(value)
                # The wanted table has been found.
                elif key == kind:
                    # Skip 4 bytes of version/flags, read the entry count, then that many big-endian numbers.
                    count = struct.unpack_from('>I', value, 4)[0]
                    # Read count numbers (4 bytes each for stco, 8 for co64), starting 8 bytes in.
                    found.append(struct.unpack_from(f'>{count}{"I" if kind == b"stco" else "Q"}', value, 8))
        # Start the walk at the top of the body.
        walk(body)
        # Return the first table found; raises IndexError if there is none.
        return found[0]

    # Scenario: two 32-bit offsets all moved by 50. Failure means offsets are not shifted or are shifted wrongly.
    def test_32_bit_offsets_move(self):
        # Shift every offset by 50.
        moved = mp4_edits._remap_offsets(self.stbl(b'stco', [100, 200]), lambda e: e + 50)
        # The shifted offsets.
        self.assertEqual(self.offsets(moved, b'stco'), (150, 250))

    # Scenario: a 64-bit table including a value above 4 GiB. Failure means large files are corrupted.
    def test_64_bit_offsets_move(self):
        # Shift every offset by 50.
        moved = mp4_edits._remap_offsets(self.stbl(b'co64', [100, 2 ** 33]), lambda e: e + 50)
        # The 64-bit value above 4 GiB must be preserved and shifted.
        self.assertEqual(self.offsets(moved, b'co64'), (150, 2 ** 33 + 50))

    # Scenario: a 32-bit offset that would pass 4 GiB after the move. Failure means it silently wraps around instead of
    # the table being widened to 64 bits.
    def test_offsets_that_pass_4_gib_turn_a_32_bit_table_into_a_64_bit_one(self):
        # Shift by 0x1000 so the second offset passes 4 GiB.
        moved = mp4_edits._remap_offsets(self.stbl(b'stco', [100, 0xFFFFFF00]), lambda e: e + 0x1000)
        # The new table is 64 bit: 100 + 0x1000 = 4196, and the large one is shifted too.
        self.assertEqual(self.offsets(moved, b'co64'), (4196, 0xFFFFFF00 + 0x1000))
        # The old 32-bit table must be gone: looking for it finds nothing (IndexError from found[0]).
        with self.assertRaises(IndexError):
            # Looking for the old 32-bit table must now fail.
            self.offsets(moved, b'stco')


# Protects the 4 GiB case with a real (sparse, about 5 GB logical) file: after the move the table must become 64 bit and
# the media must be unchanged. Only runs when MEEDYA_LARGE_TESTS=1, because it needs a lot of disk address space.
@unittest.skipUnless(media.FFMPEG and os.environ.get('MEEDYA_LARGE_TESTS') == '1', 'set MEEDYA_LARGE_TESTS=1 (needs about 5 GB, sparse)')
class LargeFileTests(unittest.TestCase):
    # Scenario: a file whose last 32-bit chunk offset is 1000 bytes below 4 GiB. Failure means the move overflows 32 bits.
    def test_a_file_whose_offsets_cross_4_gib_gets_a_64_bit_table(self):
        # Private folder, removed in the finally block below.
        folder = Path(tempfile.mkdtemp(prefix='fast-start-large-'))
        try:
            # Small clip with its index at the end.
            clip = media.make_clip(folder / 'c.mp4', media.H264, 3, seconds=2)
            # Path of the tail-index copy.
            tail = folder / 'tail.mp4'
            # Copy without +faststart, so the index is at the end.
            media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', clip, '-c', 'copy', tail)
            # The whole file as bytes.
            data = tail.read_bytes()
            # All top-level boxes as (kind, start, size).
            with open(tail, 'rb') as file:
                # Top-level boxes as (kind, start, size).
                boxes = list(library.find_boxes(file, 0, len(data)))
            # Their names.
            kinds = [b[0] for b in boxes]
            # Layout assumption of the fixture: media data then the index, with exactly one mdat.
            self.assertEqual(kinds[-2:], [b'mdat', b'moov'])
            # The last two boxes are the media data and the index.
            mdat, moov = boxes[-2:]
            # There must be only one media data box.
            self.assertEqual(kinds.count(b'mdat'), 1)
            # Bytes after the 8 byte box headers.
            payload = data[mdat[1] + 8:mdat[1] + mdat[2]]
            # The index body, after its 8 byte header.
            body = data[moov[1] + 8:moov[1] + moov[2]]
            # The media data gets a sparse hole in front of the samples, so that the last 32-bit chunk offset
            # lies 1000 bytes under 4 GiB; moving the media behind the index then has to widen the table.
            start = mdat[1] + 16
            # How many bytes to skip so that the last chunk offset is 1000 bytes under 4 GiB.
            hole = 0xFFFFFFFF - 1000 - start - len(payload)
            # How far the media data moves forward.
            shift = start + hole - (mdat[1] + 8)
            # Rebuild the index with every offset moved by that shift (widen=False keeps the 32-bit table).
            index = library.box(b'moov', mp4_edits._remap_offsets(body, lambda e: e + shift, widen=False))
            # Path of the large file.
            big = folder / 'big.mp4'
            # Write the file in pieces so the hole stays sparse.
            with open(big, 'wb') as out:
                # The boxes before the media data.
                out.write(data[:mdat[1]])
                # A 64-bit-size mdat header (size field 1, then the real size as 8 bytes).
                out.write(struct.pack('>I4sQ', 1, b'mdat', 16 + hole + len(payload)))
                # Skip ahead without writing: the skipped bytes form a sparse hole on disk.
                out.seek(out.tell() + hole)
                # Write the media data after the hole.
                out.write(payload)
                # Then the index at the end.
                out.write(index)
            # The fixture still uses a 32-bit table.
            self.assertIn(b'stco', index)
            # Output path.
            target = folder / 'big-fast.mp4'
            # Move the index to the front; the offsets now pass 4 GiB.
            mp4_edits.make_fast_start(big, target, 8192)
            # Top-level boxes of the output.
            after = top_kinds(target)
            # The index must be in front.
            self.assertLess(after.index(b'moov'), after.index(b'mdat'))
            # The new index must contain a 64-bit table.
            with open(target, 'rb') as file:
                # Find the index box in the output.
                moov_box = [b for b in library.find_boxes(file, 0, file.seek(0, 2)) if b[0] == b'moov'][0]
                # Go to its start.
                file.seek(moov_box[1])
                # The bytes of the new index must contain a co64 table.
                self.assertIn(b'co64', file.read(moov_box[2]))
            # And the samples are unchanged.
            self.assertEqual(mp4_edits._digest_tracks(big), mp4_edits._digest_tracks(target))
        finally:
            # Always remove the big sparse file.
            shutil.rmtree(folder, ignore_errors=True)


# Run the tests when this file is executed directly.
if __name__ == '__main__':
    # unittest.main discovers and runs the tests of this file.
    unittest.main()
