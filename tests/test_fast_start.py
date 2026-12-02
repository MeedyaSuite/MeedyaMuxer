"""make_fast_start (D-116, #225, package F1): the index goes in front, the media bytes stay equal, bad files are refused.

Every file is generated in a temporary folder. Nothing here uses real recordings.
"""
import os
import shutil
import struct
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'tests'))
import library_metadata as library  # noqa: E402
import mp4_edits  # noqa: E402
import media_fixtures as media  # noqa: E402


def top_kinds(path):
    with open(path, 'rb') as file:
        return [item[0] for item in library.find_boxes(file, 0, file.seek(0, 2))]


@unittest.skipUnless(media.FFMPEG, 'FFmpeg is not installed')
class MakeFastStartTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = Path(tempfile.mkdtemp(prefix='fast-start-'))
        cls.clip = media.make_clip(cls.folder / 'clip-base.mp4', media.H264, 1, seconds=3)
        # FFmpeg without +faststart writes the index at the end.
        cls.tail = cls.folder / 'tail.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', cls.clip, '-c', 'copy', cls.tail)
        cls.tail_mov = cls.folder / 'tail.mov'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', cls.clip, '-c', 'copy', cls.tail_mov)
        cls.m4a = cls.folder / 'tail.m4a'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', cls.clip, '-vn', '-c:a', 'copy', cls.m4a)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.folder, ignore_errors=True)

    def test_the_sources_really_have_the_index_at_the_end(self):
        for path in (self.tail, self.tail_mov, self.m4a):
            self.assertFalse(library.movie_layout(path)['fast_start'], path.name)

    def test_mp4_mov_and_m4a_get_the_index_in_front_with_the_reserve_and_equal_samples(self):
        for path, reserve in ((self.tail, mp4_edits.RESERVE_VIDEO), (self.tail_mov, mp4_edits.RESERVE_VIDEO),
                              (self.m4a, mp4_edits.RESERVE_SOUND)):
            with self.subTest(path.name):
                target = self.folder / f'out-{path.name}'
                target.unlink(missing_ok=True)
                self.assertTrue(mp4_edits.make_fast_start(path, target, reserve))
                kinds = top_kinds(target)
                self.assertLess(kinds.index(b'moov'), kinds.index(b'mdat'))
                self.assertEqual(kinds[kinds.index(b'moov') + 1], b'free')
                self.assertGreaterEqual(mp4_edits.reserve_after_index(target), reserve)
                self.assertEqual(mp4_edits._digest_tracks(path), mp4_edits._digest_tracks(target))
                # FFmpeg reads it and finds the same packets.
                self.assertEqual(media.run(media.FFMPEG, '-v', 'error', '-i', path, '-map', '0', '-c', 'copy',
                                           '-f', 'md5', '-'),
                                 media.run(media.FFMPEG, '-v', 'error', '-i', target, '-map', '0', '-c', 'copy',
                                           '-f', 'md5', '-'))

    def test_the_reserve_is_chosen_by_what_the_file_holds(self):
        self.assertEqual(mp4_edits.reserve_for(self.tail), mp4_edits.RESERVE_VIDEO)
        self.assertEqual(mp4_edits.reserve_for(self.m4a), mp4_edits.RESERVE_SOUND)

    def test_a_file_that_is_already_fast_start_with_enough_reserve_is_left_alone(self):
        first = self.folder / 'first.mp4'
        first.unlink(missing_ok=True)
        mp4_edits.make_fast_start(self.tail, first, 4096)
        second = self.folder / 'second.mp4'
        second.unlink(missing_ok=True)
        self.assertFalse(mp4_edits.make_fast_start(first, second, 4096))
        self.assertFalse(second.exists())
        # A larger reserve is made.
        self.assertTrue(mp4_edits.make_fast_start(first, second, 64 * 1024))
        self.assertGreaterEqual(mp4_edits.reserve_after_index(second), 64 * 1024)
        self.assertEqual(mp4_edits._digest_tracks(first), mp4_edits._digest_tracks(second))

    def test_a_fast_start_file_from_ffmpeg_gets_a_reserve(self):
        ffmpeg_made = self.folder / 'ffmpeg-fast.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.clip, '-c', 'copy',
                  '-movflags', '+faststart', ffmpeg_made)
        self.assertTrue(library.movie_layout(ffmpeg_made)['fast_start'])
        target = self.folder / 'ffmpeg-fast-reserved.mp4'
        target.unlink(missing_ok=True)
        self.assertTrue(mp4_edits.make_fast_start(ffmpeg_made, target, mp4_edits.RESERVE_VIDEO))
        self.assertGreaterEqual(mp4_edits.reserve_after_index(target), mp4_edits.RESERVE_VIDEO)

    def test_chapters_survive(self):
        listed = self.folder / 'chapters.ffmeta'
        listed.write_text(';FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=1500\ntitle=One\n'
                          '[CHAPTER]\nTIMEBASE=1/1000\nSTART=1500\nEND=3000\ntitle=Two\n')
        source = self.folder / 'chapters.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.clip, '-i', listed, '-map', '0',
                  '-map_chapters', '1', '-c', 'copy', source)
        target = self.folder / 'chapters-fast.mp4'
        mp4_edits.make_fast_start(source, target, 8192)
        listing = lambda p: media.run(shutil.which('ffprobe'), '-v', 'error', '-show_chapters', '-of', 'json', p)
        self.assertEqual(listing(source), listing(target))

    def test_a_fragmented_file_is_refused(self):
        fragmented = self.folder / 'frag.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.clip, '-c', 'copy',
                  '-movflags', 'frag_keyframe+empty_moov', fragmented)
        target = self.folder / 'frag-out.mp4'
        with self.assertRaises(ValueError):
            mp4_edits.make_fast_start(fragmented, target)
        self.assertFalse(target.exists())

    def test_two_indexes_a_missing_index_and_a_compressed_index_are_refused(self):
        data = self.tail.read_bytes()
        with open(self.tail, 'rb') as file:
            moov = [item for item in library.find_boxes(file, 0, len(data)) if item[0] == b'moov'][0]
        two = self.folder / 'two.mp4'
        two.write_bytes(data + data[moov[1]:moov[1] + moov[2]])
        compressed = self.folder / 'cmov.mp4'
        body = library.box(b'cmov', b'dcom' + bytes(8))
        compressed.write_bytes(data[:moov[1]] + library.box(b'moov', body))
        nothing = self.folder / 'nothing.mp4'
        nothing.write_bytes(data[:moov[1]][:32] + b'')
        for path in (two, compressed, nothing):
            with self.subTest(path.name), self.assertRaises(ValueError):
                mp4_edits.make_fast_start(path, self.folder / 'refused.mp4')
        self.assertFalse((self.folder / 'refused.mp4').exists())

    def test_a_damaged_file_stops_with_a_value_error_and_leaves_no_target(self):
        data = self.tail.read_bytes()
        broken = self.folder / 'broken.mp4'
        broken.write_bytes(data[:len(data) // 2])
        target = self.folder / 'broken-out.mp4'
        with self.assertRaises(ValueError):
            mp4_edits.make_fast_start(broken, target)
        self.assertFalse(target.exists())

    def test_progress_is_reported_and_ends_at_one(self):
        seen = []
        target = self.folder / 'progress.mp4'
        target.unlink(missing_ok=True)
        mp4_edits.make_fast_start(self.tail, target, 8192, seen.append)
        self.assertEqual(seen[-1], 1.0)
        self.assertEqual(seen, sorted(seen))


class OffsetTests(unittest.TestCase):
    """Box-level fixtures: a table of 32-bit offsets and a table of 64-bit ones."""

    def stbl(self, kind, offsets):
        form = 'I' if kind == b'stco' else 'Q'
        return library.box(b'trak', library.box(b'mdia', library.box(b'minf', library.box(
            b'stbl', library.box(kind, bytes(4) + struct.pack('>I', len(offsets))
                                 + struct.pack(f'>{len(offsets)}{form}', *offsets))))))

    def offsets(self, body, kind):
        found = []

        def walk(data):
            for key, value in library.atoms(data):
                if key in mp4_edits.CONTAINERS:
                    walk(value)
                elif key == kind:
                    count = struct.unpack_from('>I', value, 4)[0]
                    found.append(struct.unpack_from(f'>{count}{"I" if kind == b"stco" else "Q"}', value, 8))
        walk(body)
        return found[0]

    def test_32_bit_offsets_move(self):
        moved = mp4_edits._remap_offsets(self.stbl(b'stco', [100, 200]), lambda e: e + 50)
        self.assertEqual(self.offsets(moved, b'stco'), (150, 250))

    def test_64_bit_offsets_move(self):
        moved = mp4_edits._remap_offsets(self.stbl(b'co64', [100, 2 ** 33]), lambda e: e + 50)
        self.assertEqual(self.offsets(moved, b'co64'), (150, 2 ** 33 + 50))

    def test_offsets_that_pass_4_gib_turn_a_32_bit_table_into_a_64_bit_one(self):
        moved = mp4_edits._remap_offsets(self.stbl(b'stco', [100, 0xFFFFFF00]), lambda e: e + 0x1000)
        self.assertEqual(self.offsets(moved, b'co64'), (4196, 0xFFFFFF00 + 0x1000))
        with self.assertRaises(IndexError):
            self.offsets(moved, b'stco')


@unittest.skipUnless(media.FFMPEG and os.environ.get('MEEDYA_LARGE_TESTS') == '1', 'set MEEDYA_LARGE_TESTS=1 (needs about 5 GB, sparse)')
class LargeFileTests(unittest.TestCase):
    def test_a_file_whose_offsets_cross_4_gib_gets_a_64_bit_table(self):
        folder = Path(tempfile.mkdtemp(prefix='fast-start-large-'))
        try:
            clip = media.make_clip(folder / 'c.mp4', media.H264, 3, seconds=2)
            tail = folder / 'tail.mp4'
            media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', clip, '-c', 'copy', tail)
            data = tail.read_bytes()
            with open(tail, 'rb') as file:
                boxes = list(library.find_boxes(file, 0, len(data)))
            kinds = [b[0] for b in boxes]
            self.assertEqual(kinds[-2:], [b'mdat', b'moov'])
            mdat, moov = boxes[-2:]
            self.assertEqual(kinds.count(b'mdat'), 1)
            payload = data[mdat[1] + 8:mdat[1] + mdat[2]]
            body = data[moov[1] + 8:moov[1] + moov[2]]
            # The media data gets a sparse hole in front of the samples, so that the last 32-bit chunk offset
            # lies 1000 bytes under 4 GiB; moving the media behind the index then has to widen the table.
            start = mdat[1] + 16
            hole = 0xFFFFFFFF - 1000 - start - len(payload)
            shift = start + hole - (mdat[1] + 8)
            index = library.box(b'moov', mp4_edits._remap_offsets(body, lambda e: e + shift, widen=False))
            big = folder / 'big.mp4'
            with open(big, 'wb') as out:
                out.write(data[:mdat[1]])
                out.write(struct.pack('>I4sQ', 1, b'mdat', 16 + hole + len(payload)))
                out.seek(out.tell() + hole)
                out.write(payload)
                out.write(index)
            self.assertIn(b'stco', index)
            target = folder / 'big-fast.mp4'
            mp4_edits.make_fast_start(big, target, 8192)
            after = top_kinds(target)
            self.assertLess(after.index(b'moov'), after.index(b'mdat'))
            with open(target, 'rb') as file:
                moov_box = [b for b in library.find_boxes(file, 0, file.seek(0, 2)) if b[0] == b'moov'][0]
                file.seek(moov_box[1])
                self.assertIn(b'co64', file.read(moov_box[2]))
            self.assertEqual(mp4_edits._digest_tracks(big), mp4_edits._digest_tracks(target))
        finally:
            shutil.rmtree(folder, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()
