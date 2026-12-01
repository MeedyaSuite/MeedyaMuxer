# Saving a finished file where no hard links can be made (run plan P22, #68).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""A kill between reserving the name and moving the file in must not leave an empty file under the real name. The
no-hard-link case is made by refusing os.link, as such a drive does. Everything is in a temporary folder."""
import errno
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import library_metadata as library
import remux_helper as worker
from fractions import Fraction


def no_links(*args, **kwargs):
    raise OSError(errno.ENOTSUP, 'no hard links here')


class PublishFileTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.staged = self.folder / 'staged.bin'
        self.staged.write_bytes(b'finished')
        self.destination = self.folder / 'final.bin'

    def test_without_hard_links_the_file_arrives_whole(self):
        with patch.object(os, 'link', no_links):
            library.publish_file(self.staged, self.destination)
        self.assertEqual(self.destination.read_bytes(), b'finished')

    def test_without_hard_links_an_existing_file_is_never_replaced(self):
        self.destination.write_bytes(b'someone else')
        with patch.object(os, 'link', no_links), self.assertRaises(FileExistsError):
            library.publish_file(self.staged, self.destination)
        self.assertEqual(self.destination.read_bytes(), b'someone else')
        self.assertTrue(self.staged.exists())

    def test_a_kill_before_the_move_leaves_nothing_under_the_name(self):
        # The step before the move is stopped as a kill would stop it, on the main way and on the last resort.
        with patch.object(os, 'link', no_links), patch.object(library, '_rename_without_replacing',
                                                              side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                library.publish_file(self.staged, self.destination)
        self.assertFalse(self.destination.exists())
        with patch.object(os, 'link', no_links), patch.object(library, '_rename_without_replacing',
                                                              return_value=False), \
                patch.object(os, 'replace', side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                library.publish_file(self.staged, self.destination)
        self.assertFalse(self.destination.exists())
        self.assertEqual(self.staged.read_bytes(), b'finished')

    def test_the_last_resort_still_works_where_the_rename_cannot_be_used(self):
        with patch.object(os, 'link', no_links), patch.object(library, '_rename_without_replacing',
                                                              return_value=False):
            library.publish_file(self.staged, self.destination)
        self.assertEqual(self.destination.read_bytes(), b'finished')

    def test_no_empty_file_ever_appears_under_the_name_on_the_main_path(self):
        seen = []
        real = library._rename_without_replacing

        def watch(staged, destination):
            seen.append(Path(destination).exists())
            return real(staged, destination)

        with patch.object(os, 'link', no_links), patch.object(library, '_rename_without_replacing', watch):
            library.publish_file(self.staged, self.destination)
        self.assertEqual(seen, [False])


class MissingDurationTests(unittest.TestCase):
    def test_pictures_without_a_duration_get_the_usual_spacing_as_the_trim_player_does(self):
        # The trim player takes the middle step of the sorted times (src/TrimPlayer.swift, ClipTimeline.read).
        packets = {0: [{'pts': Fraction(n, 25) if n != 3 else Fraction(3, 25), 'duration': Fraction(0)}
                       for n in (0, 2, 1, 3, 4)],
                   1: [{'pts': Fraction(n), 'duration': Fraction(0)} for n in range(3)]}
        worker.fill_missing_durations(packets, [0])
        self.assertEqual({packet['duration'] for packet in packets[0]}, {Fraction(1, 25)})
        # Only video is touched: other tracks keep what the file said.
        self.assertEqual({packet['duration'] for packet in packets[1]}, {Fraction(0)})

    def test_durations_the_file_states_are_kept(self):
        packets = {0: [{'pts': Fraction(n, 25), 'duration': Fraction(1, 30) if n else Fraction(0)} for n in range(4)]}
        worker.fill_missing_durations(packets, [0])
        self.assertEqual([packet['duration'] for packet in packets[0]],
                         [Fraction(1, 25)] + [Fraction(1, 30)] * 3)


if __name__ == '__main__':
    unittest.main()
