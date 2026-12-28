# Tests that layout_state and layout_repair report a file whose data cannot be re-ordered honestly (D-607, D-605, D-602, D-604).
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html

"""A trimmed uncompressed-sound MOV with its index in front is 'left in its old order', never 'fine'; repair skips it with a plain reason."""
# os reads file facts.
import os
# shutil removes the working folder.
import shutil
# sys sets the import path.
import sys
# tempfile makes the working folder.
import tempfile
# unittest is the test framework.
import unittest
# Path builds file paths.
from pathlib import Path

# Put src/engine and tests on the import path.
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(ROOT / 'tests'))
import layout_repair  # noqa: E402
import media_fixtures as media  # noqa: E402
import mp4_edits  # noqa: E402
import mp4_layout_probe as probe  # noqa: E402
from test_mp4_layout_trimmed_pcm import trim_sound_end  # noqa: E402

# Everything here needs FFmpeg and the x264 encoder.
READY = bool(media.FFMPEG) and media.has_encoder('libx264')


# The judgement and the repair of trimmed PCM files.
@unittest.skipUnless(READY, 'FFmpeg with x264 is needed')
class OldOrderTests(unittest.TestCase):
    # A short clip with PCM sound, index at the end, and its sound's end trimmed.
    @classmethod
    def setUpClass(cls):
        cls.root = Path(tempfile.mkdtemp(prefix='oldorder-'))
        cls.plain = cls.root / 'plain.mov'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=25:d=10', '-f', 'lavfi',
                  '-i', 'anoisesrc=d=10:r=48000:seed=7', '-ac', '2', '-c:v', 'libx264', '-preset', 'ultrafast', '-c:a', 'pcm_s16le',
                  '-strict', '-2', cls.plain)
        cls.end = cls.root / 'end.mov'
        shutil.copyfile(cls.plain, cls.end)
        trim_sound_end(cls.end)
        cls.count = 0

    # Remove the folder.
    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.root, ignore_errors=True)

    # A copy of a clip in its own folder.
    def fresh(self, clip):
        type(self).count += 1
        folder = self.root / f'case{self.count}'
        folder.mkdir()
        copy = folder / clip.name
        shutil.copyfile(clip, copy)
        return copy

    # The same trimmed file with the index moved to the front (the old way).
    def indexed(self):
        copy = self.fresh(self.end)
        target = copy.with_name('front.mov')
        self.assertTrue(mp4_edits.make_fast_start(copy, target))
        return target

    # Untrimmed index at the end: still 'index at end'.
    def test_untrimmed_is_judged_as_before(self):
        self.assertEqual(mp4_edits.layout_state(self.plain)[0], 'index at end')

    # Trimmed, index in front: not fine, with the stable reason.
    def test_trimmed_with_index_in_front_is_left_in_old_order(self):
        state, words = mp4_edits.layout_state(self.indexed())
        self.assertEqual(state, 'not supported')
        self.assertEqual(words, 'left in its old order: ' + mp4_edits.TRIMMED_PCM_REASON)

    # Trimmed, index at the end: the index move is still offered.
    def test_trimmed_with_index_at_the_end_still_needs_the_index_moved(self):
        self.assertEqual(mp4_edits.layout_state(self.end)[0], 'index at end')

    # Repair of the index-first trimmed file skips with the plain reason, changes nothing.
    def test_repair_skips_an_old_order_file(self):
        path = self.indexed()
        data, inode = path.read_bytes(), os.stat(path).st_ino
        said = []
        result = layout_repair.repair(path, said.append)
        self.assertEqual((result.state, result.code), ('skipped', 'old order'))
        self.assertIn(mp4_edits.TRIMMED_PCM_REASON, result.reason)
        self.assertEqual(path.read_bytes(), data)
        self.assertEqual(os.stat(path).st_ino, inode)

    # Repair of the index-at-end trimmed file moves the index only, keeps every sample, and counts as fixed.
    def test_repair_moves_the_index_of_a_trimmed_file(self):
        path = self.fresh(self.end)
        samples = probe.sample_hashes(path)
        result = layout_repair.repair(path, [].append)
        self.assertEqual(result.state, 'fixed')
        self.assertEqual(mp4_edits.index_place(path), 'front')
        self.assertEqual(probe.sample_hashes(path), samples)
        self.assertEqual(mp4_edits.layout_state(path)[0], 'not supported')

    # A file over the unit limit (made tiny for the test) with its index in front is also not called fine.
    def test_a_file_over_the_unit_limit_is_left_in_old_order(self):
        copy = self.fresh(self.plain)
        target = copy.with_name('front.mov')
        from unittest.mock import patch
        with patch.object(mp4_edits, 'SAMPLE_LIMIT', 1):
            self.assertTrue(mp4_edits.make_fast_start(copy, target))
            state, words = mp4_edits.layout_state(target)
            result = layout_repair.repair(target, [].append)
        self.assertEqual(state, 'not supported')
        self.assertTrue(words.startswith(mp4_edits.OLD_ORDER_PREFIX), words)
        self.assertEqual((result.state, result.code), ('skipped', 'old order'))

    # A file whose tables are damaged (a chunk outside the media data) is "cannot tell", never "left in its old order on purpose" (D-609).
    def test_a_damaged_file_is_cannot_tell_not_old_order(self):
        from unittest.mock import patch
        copy = self.fresh(self.plain)
        target = copy.with_name('front.mov')
        self.assertTrue(mp4_edits.make_fast_start(copy, target))
        with patch.object(mp4_edits, '_layout_verdict', return_value=(None, 'a chunk lies outside the media data')):
            state, words = mp4_edits.layout_state(target)
            result = layout_repair.repair(target, [].append)
        self.assertEqual(state, 'cannot tell')
        self.assertIn('a chunk lies outside the media data', words)
        self.assertEqual((result.state, result.code), ('skipped', 'cannot tell'))

    # The old-order skip says nothing about "nothing to fix" (subtitles may really be far from the picture) (D-609).
    def test_the_old_order_skip_does_not_claim_nothing_to_fix(self):
        copy = self.fresh(self.plain)
        target = copy.with_name('front.mov')
        from unittest.mock import patch
        with patch.object(mp4_edits, 'SAMPLE_LIMIT', 1):
            self.assertTrue(mp4_edits.make_fast_start(copy, target))
            result = layout_repair.repair(target, [].append)
        self.assertTrue(result.reason.startswith('left in its old order: '), result.reason)
        self.assertNotIn('nothing to fix', result.reason)


if __name__ == '__main__':
    unittest.main()
