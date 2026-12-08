# Tests that an unreadable or second user data box no longer breaks the 3D copy check (build 78 package F).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""A source whose 'udta' box has stray bytes must not stop the copy check with an error when it has no readable chapters;
a readable chapter box in either user data box is still found, and a copy that lost a real chapter list still fails."""
# Why this test exists: the Opus review found a malformed 'udta' made the check raise before the plain-words wording.
# sys changes the import path; tempfile makes scratch folders; unittest is the framework; Path builds paths.
import sys
import tempfile
import unittest
from pathlib import Path

# The tests folder holds the fixtures module.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import two_view_fixtures as fixtures  # noqa: E402
import two_view_copy  # noqa: E402
from test_two_view_copy import tree  # noqa: E402
from test_b78b_chapters import TITLES, chpl_box  # noqa: E402


# Protects the chapter reading and the check against damaged or doubled user data.
class UdtaTests(unittest.TestCase):
    # A scratch folder per test.
    def setUp(self):
        # Created and removed with the test.
        folder = tempfile.TemporaryDirectory()
        # Remove it afterwards.
        self.addCleanup(folder.cleanup)
        # Keep the path.
        self.folder = Path(folder.name)

    # Write a hand-built two-view file with the given user data payloads appended to its movie index. Output: the path.
    def make(self, name, *payloads):
        # The path.
        path = self.folder / name
        # Write the bytes.
        path.write_bytes(tree())
        # Add each user data box.
        if payloads:
            # Append them to the movie index.
            fixtures.edit_index(path, lambda movie: [*movie, *((b'udta', payload) for payload in payloads)])
        # The path.
        return path

    # Scenario: a source with stray bytes after its user data boxes and no chapters. The copy passes as before. Failure means such files are refused again.
    def test_stray_bytes_in_the_source_do_not_stop_the_check(self):
        # Source and copy share the same damaged user data.
        source = self.make('s.mp4', b'\x00\x00\x00')
        # Passes quietly.
        two_view_copy.verify_two_view_copy(source, self.make('c.mp4', b'\x00\x00\x00'))
        # The copy with no user data passes too.
        two_view_copy.verify_two_view_copy(source, self.make('c2.mp4'))

    # Scenario: a source with a real chapter box and a copy without it still fails, whether the copy has no user data or only damaged user data. Failure means a lost chapter list could pass.
    def test_a_copy_missing_a_real_chapter_list_still_fails(self):
        # The source has chapters.
        source = self.make('s.mp4', chpl_box(TITLES))
        # No user data and damaged user data in the copy.
        for name, payloads in (('none.mp4', ()), ('bad.mp4', (b'\x00\x00\x00',))):
            # Name the copy in a failure.
            with self.subTest(copy=name):
                # Refused in plain words.
                with self.assertRaisesRegex(RuntimeError, 'chapters'):
                    # Check it.
                    two_view_copy.verify_two_view_copy(source, self.make(name, *payloads))

    # Scenario: chapters in a second user data box are found, and the damaged first one is ignored. Failure means only the first box is looked at.
    def test_every_user_data_box_is_looked_at(self):
        # A damaged box first, then a good one.
        path = self.make('m.mp4', b'\x00\x00\x00', chpl_box(TITLES))
        # The chapters are found.
        self.assertIsNotNone(two_view_copy.chapter_box(two_view_copy.read_movie(path)[2]))
        # The put-back works on a copy with a damaged box and no chapters.
        copy = self.make('d.mp4', b'\x00\x00\x00')
        # It changes the copy.
        two_view_copy.carry_descriptions(path, copy)
        # The copy holds the chapters now.
        self.assertEqual(two_view_copy.chapter_box(two_view_copy.read_movie(copy)[2]), two_view_copy.chapter_box(two_view_copy.read_movie(path)[2]))


if __name__ == '__main__':
    unittest.main()
