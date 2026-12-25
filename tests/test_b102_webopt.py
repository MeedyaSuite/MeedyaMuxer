# #718: a large MP4 was web-optimised slowly (the sample check looked up each chunk's row by scanning every row) and the
# whole file was rewritten twice when a library package followed. These tests guard the speed, the checking power of the
# sample check, and the single rewrite. Generated files only.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Tests for #718: fast sample check, still strict, and one rewrite per file."""
import os
import shutil
import struct
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(ROOT / 'tests'))
import media_fixtures as media  # noqa: E402
import mp4_edits  # noqa: E402
import synthetic_mp4  # noqa: E402


# The sample check must not slow down as rows and chunks grow, and must still notice any difference.
class SampleCheckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)

    # Many chunks and thousands of rows: the old row-by-row lookup took about 70 seconds for 100 000 chunks; this size would
    # have taken tens of seconds and must now take well under the limit.
    def test_many_chunks_and_rows_are_checked_fast(self):
        path = self.folder / 'many.mp4'
        rows = synthetic_mp4.build(path, 60000, 100)
        self.assertGreater(rows, 8000)
        started = time.time()
        digest = mp4_edits._digest_tracks(path)
        self.assertLess(time.time() - started, 5.0)
        self.assertEqual(len(digest[0][0]), sum(1 for _ in digest[0][0]))

    # The rewrite and its check give the same answer as before on a file with irregular chunks, and the output equals the input
    # sample for sample.
    def test_a_rewrite_of_an_irregular_file_checks_out(self):
        path = self.folder / 'irregular.mp4'
        synthetic_mp4.build(path, 3000, 700, mix=0.3)
        target = self.folder / 'irregular-fast.mp4'
        self.assertTrue(mp4_edits.make_fast_start(path, target, mp4_edits.RESERVE_SOUND))
        self.assertEqual(mp4_edits._digest_tracks(path), mp4_edits._digest_tracks(target))

    # One changed byte in the media data is noticed.
    def test_a_single_flipped_byte_fails_the_check(self):
        path = self.folder / 'flip-source.mp4'
        synthetic_mp4.build(path, 500, 300)
        target = self.folder / 'flip-fast.mp4'
        self.assertTrue(mp4_edits.make_fast_start(path, target, mp4_edits.RESERVE_SOUND))
        data = bytearray(target.read_bytes())
        # The middle of the file lies in the media data.
        middle = len(data) // 2
        data[middle] ^= 0x01
        target.write_bytes(bytes(data))
        with self.assertRaises(ValueError):
            mp4_edits._check_fast_start(path, target, mp4_edits.RESERVE_SOUND)

    # A different sample size in the index is noticed, even with the same media bytes.
    def test_a_wrong_sample_size_fails_the_check(self):
        first = self.folder / 'size-a.mp4'
        second = self.folder / 'size-b.mp4'
        synthetic_mp4.build(first, 200, 300)
        synthetic_mp4.build(second, 200, 300)
        # Both files are equal; now change one sample's size by one byte in the second file's size table.
        data = bytearray(second.read_bytes())
        place = data.rfind(b'stsz') + 4 + 4
        constant, count = struct.unpack_from('>II', data, place)
        # Make the sizes a list: not possible in place, so change the uniform size instead (all samples one byte larger).
        struct.pack_into('>I', data, place, constant + 1)
        second.write_bytes(bytes(data))
        self.assertNotEqual(mp4_edits._digest_tracks(first), mp4_edits._digest_tracks(second))

    # A chunk offset that is off by one byte is noticed.
    def test_a_wrong_chunk_offset_fails_the_check(self):
        first = self.folder / 'offset-a.mp4'
        second = self.folder / 'offset-b.mp4'
        synthetic_mp4.build(first, 200, 300)
        synthetic_mp4.build(second, 200, 300)
        data = bytearray(second.read_bytes())
        place = data.rfind(b'stco') + 4 + 4 + 4 + 4 * 50
        value = struct.unpack_from('>I', data, place)[0]
        struct.pack_into('>I', data, place, value + 1)
        second.write_bytes(bytes(data))
        self.assertNotEqual(mp4_edits._digest_tracks(first), mp4_edits._digest_tracks(second))

    # A chunk that runs past the end of the file is refused.
    def test_a_sample_outside_the_file_is_refused(self):
        path = self.folder / 'short.mp4'
        synthetic_mp4.build(path, 200, 300)
        data = path.read_bytes()
        # Cut the media data short by moving the index over it is complex; instead point a chunk far past the end.
        data = bytearray(data)
        place = data.rfind(b'stco') + 4 + 4 + 4 + 4 * 10
        struct.pack_into('>I', data, place, len(data) + 1000)
        path.write_bytes(bytes(data))
        with self.assertRaises(ValueError):
            mp4_edits._digest_tracks(path)


# A remux followed by a package rewrites the whole file once, not twice (#718).
@unittest.skipUnless(media.FFMPEG and media.has_encoder('libx264') and shutil.which('mkvmerge'),
                     'FFmpeg with x264 and MKVToolNix are needed')
class OneRewriteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import remux_helper as worker
        cls.worker = worker
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        base = media.make_clip(cls.folder / 'base.mp4', media.H264, 0, seconds=3)
        # A Matroska file with chapters, as a disc rip has.
        cls.mkv = media.add_text(base, cls.folder / 'chapters.mkv', chapters=((0, 1500, 'One'), (1500, 3000, 'Two')))

    # Count the whole-file rewrites (make_fast_start calls that write) during a remux and a package.
    def run_chain(self, name):
        worker = self.worker
        library = worker.library
        output = self.folder / name
        real = mp4_edits.make_fast_start
        writes = []

        def counting(source, target, *arguments, **named):
            wrote = real(source, target, *arguments, **named)
            if wrote:
                writes.append(str(source))
            return wrote
        with patch.dict(os.environ, {'MEEDYA_WEB_OPTIMISED': '1'}), patch.object(mp4_edits, 'make_fast_start', counting):
            worker.remux(self.mkv, output, lambda line: None, package_follows=True)
            after_remux = len(writes)
            record = library.from_embedded(output, worker.probe, None)
            record['title'] = 'A changed title'
            library.package(output, self.folder / (name + '-package'), record, worker.probe, faststart=worker.layout_step())
        return after_remux, len(writes), self.folder / (name + '-package') / output.name

    # With chapters in the file and a package after the remux, the remux and its chapter step write nothing; the package
    # writes the whole file once and leaves the index in front.
    def test_remux_with_chapters_then_package_rewrites_once(self):
        after_remux, total, packaged = self.run_chain('chapters.mp4')
        self.assertEqual(after_remux, 0)
        self.assertEqual(total, 1)
        self.assertTrue(self.worker.library.movie_layout(packaged)['fast_start'])
        self.assertGreater(len(self.worker.probe(packaged).get('chapters', [])), 0)


if __name__ == '__main__':
    unittest.main()
