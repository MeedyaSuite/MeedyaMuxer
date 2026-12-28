# Tests of "Fix streaming layout": judging a file's layout (layout_state) and repairing it in place (layout_repair), D-596.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html

"""layout_state names the layout of a file; repair() fixes a bad one losslessly, leaves a fine one alone and refuses the rest."""
# struct packs the hand-made boxes.
import struct
# sys sets the import path.
import sys
# unittest is the test framework.
import unittest
# Path builds file paths.
from pathlib import Path
# patch replaces a function for one test.
from unittest.mock import patch

# Put src/engine and tests on the import path.
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(ROOT / 'tests'))
import layout_repair_fixtures as fixtures  # noqa: E402
import mp4_edits  # noqa: E402


# What layout_state says for each kind of file.
@unittest.skipUnless(fixtures.READY, 'FFmpeg with x264 is needed')
class LayoutStateTests(unittest.TestCase):
    # The shared files.
    @classmethod
    def setUpClass(cls):
        cls.files = fixtures.Files()

    # Remove them.
    @classmethod
    def tearDownClass(cls):
        cls.files.close()

    # A file with the index at the end.
    def test_index_at_the_end(self):
        state, words = mp4_edits.layout_state(self.files.clip)
        self.assertEqual(state, 'index at end')
        self.assertIn('end', words)

    # Index first, data in playing order, and no spare room after the index: still fine.
    def test_index_first_without_reserve_is_fine(self):
        self.assertEqual(mp4_edits.reserve_after_index(self.files.fine), 0)
        self.assertEqual(mp4_edits.layout_state(self.files.fine)[0], 'fine')

    # Index first, but a subtitle block far from the picture.
    def test_subtitle_data_far_from_the_picture_is_spread(self):
        state, words = mp4_edits.layout_state(self.files.spread)
        self.assertEqual(state, 'spread')
        self.assertIn('far from the picture', words)

    # Index first, tables the code cannot read: not called fine.
    def test_unreadable_tables_are_cannot_tell(self):
        with patch.object(mp4_edits, '_layout_tracks', side_effect=ValueError('unusual')):
            self.assertEqual(mp4_edits.layout_state(self.files.fine)[0], 'cannot tell')

    # Fragmented files are not supported.
    def test_fragmented_is_not_supported(self):
        state, words = mp4_edits.layout_state(self.files.fragmented)
        self.assertEqual(state, 'not supported')
        self.assertIn('fragment', words)

    # A file with an index but no media data is not supported.
    def test_no_media_is_not_supported(self):
        path = self.files.root / 'empty.mp4'
        path.write_bytes(struct.pack('>I4s', 16, b'ftyp') + b'isom\0\0\0\0' + struct.pack('>I4s', 8, b'moov'))
        self.assertEqual(mp4_edits.layout_state(path)[0], 'not supported')

    # layout_state writes nothing.
    def test_judging_changes_nothing(self):
        before = self.files.spread.read_bytes()
        mp4_edits.layout_state(self.files.spread)
        self.assertEqual(self.files.spread.read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
