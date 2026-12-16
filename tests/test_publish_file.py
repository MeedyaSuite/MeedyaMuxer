# Saving a finished file where no hard links can be made (run plan P22, #68).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""A kill between reserving the name and moving the file in must not leave an empty file under the real name. The
no-hard-link case is made by refusing os.link, as such a drive does. Everything is in a temporary folder."""
# errno holds the symbolic error numbers (ENOTSUP) the fake link failure reports.
import errno
# os is patched (os.link, os.replace) to simulate a drive that cannot hard-link.
import os
# Path builds file paths.
from pathlib import Path
# sys.path is extended so the src modules can be imported.
import sys
# tempfile makes a throw-away folder for each test.
import tempfile
# unittest is the test framework.
import unittest
# patch temporarily replaces functions and restores them afterwards.
from unittest.mock import patch

# Make the repository's src folder importable (parents[1] is the repository root).
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# library_metadata holds publish_file, the function under test.
import library_metadata as library
# remux_helper holds fill_missing_durations, tested at the bottom of this file.
import remux_helper as worker
# Fraction gives exact frame times without rounding errors.
from fractions import Fraction


# Stand-in for os.link that always fails the way FAT, exFAT and some network shares do.
def no_links(*args, **kwargs):
    # ENOTSUP ("operation not supported") is in the library's NO_HARD_LINKS set, so it triggers the fallback methods.
    raise OSError(errno.ENOTSUP, 'no hard links here')


# Protects publish_file (#68): when a drive cannot hard-link, the finished file must still arrive whole under its final
# name, must never replace an existing file, and a kill part-way must never leave an empty file under that name.
class PublishFileTests(unittest.TestCase):
    # Gives each test a staged file holding b'finished' and a destination path that does not exist yet.
    def setUp(self):
        # A temporary folder object that deletes itself.
        folder = tempfile.TemporaryDirectory()
        # Register its removal to run after the test, pass or fail.
        self.addCleanup(folder.cleanup)
        # Keep the folder as a Path.
        self.folder = Path(folder.name)
        # The staged (not yet published) file.
        self.staged = self.folder / 'staged.bin'
        # Its content, a marker the tests compare against later.
        self.staged.write_bytes(b'finished')
        # The final name the file should be published to; nothing exists there yet.
        self.destination = self.folder / 'final.bin'

    # Scenario: hard links fail, the name is free. A failure means the file never reaches its final name without links.
    def test_without_hard_links_the_file_arrives_whole(self):
        # Replace os.link with the failing stand-in for the duration of the block.
        with patch.object(os, 'link', no_links):
            # Publish the staged file to the destination.
            library.publish_file(self.staged, self.destination)
        # The destination holds the complete content.
        self.assertEqual(self.destination.read_bytes(), b'finished')

    # Scenario: hard links fail and someone else's file already has the name. A failure means a finished file could
    # silently overwrite another file, or the staged copy could be lost.
    def test_without_hard_links_an_existing_file_is_never_replaced(self):
        # Pre-create the destination with different content.
        self.destination.write_bytes(b'someone else')
        # Both the link failure and the expectation of FileExistsError are set up in one with-statement.
        with patch.object(os, 'link', no_links), self.assertRaises(FileExistsError):
            # Publishing must refuse.
            library.publish_file(self.staged, self.destination)
        # The other file is untouched.
        self.assertEqual(self.destination.read_bytes(), b'someone else')
        # The staged file is still there, so the work is not lost.
        self.assertTrue(self.staged.exists())

    # Scenario: a kill (KeyboardInterrupt stands in for it) strikes at the move step on both fallback routes. A failure
    # means an empty file could be left under the real name, which later runs would take for a finished one.
    def test_a_kill_before_the_move_leaves_nothing_under_the_name(self):
        # The step before the move is stopped as a kill would stop it, on the main way and on the last resort.
        with patch.object(os, 'link', no_links), patch.object(library, '_rename_without_replacing',
                                                              side_effect=KeyboardInterrupt):
            # The interruption must propagate to the caller.
            with self.assertRaises(KeyboardInterrupt):
                # Main route: the exclusive rename is interrupted.
                library.publish_file(self.staged, self.destination)
        # Nothing may exist under the final name.
        self.assertFalse(self.destination.exists())
        # Second route: the exclusive rename reports "cannot be used" (False) and os.replace is interrupted.
        with patch.object(os, 'link', no_links), patch.object(library, '_rename_without_replacing',
                                                              return_value=False), \
                patch.object(os, 'replace', side_effect=KeyboardInterrupt):
            # The interruption again propagates.
            with self.assertRaises(KeyboardInterrupt):
                # Last-resort route: the name is claimed then os.replace is interrupted.
                library.publish_file(self.staged, self.destination)
        # The claim file must have been removed.
        self.assertFalse(self.destination.exists())
        # And the finished file is still safe in staging.
        self.assertEqual(self.staged.read_bytes(), b'finished')

    # Scenario: hard links fail and the exclusive rename says it cannot be used. A failure means drives that cannot do
    # either get no way to publish at all.
    def test_the_last_resort_still_works_where_the_rename_cannot_be_used(self):
        # No links, and the rename helper reports False ("not possible here").
        with patch.object(os, 'link', no_links), patch.object(library, '_rename_without_replacing',
                                                              return_value=False):
            # The claim-then-replace route publishes the file.
            library.publish_file(self.staged, self.destination)
        # Content arrived whole.
        self.assertEqual(self.destination.read_bytes(), b'finished')

    # Scenario: observe the name at the moment the main route's rename starts. A failure means the name was claimed
    # (an empty file visible) before the move, which is the window the main route exists to remove.
    def test_no_empty_file_ever_appears_under_the_name_on_the_main_path(self):
        # Records whether the destination existed at each call.
        seen = []
        # Keep the genuine function so the wrapper can still do the real rename.
        real = library._rename_without_replacing

        # Wrapper that notes the destination's state, then delegates.
        def watch(staged, destination):
            # Record whether anything exists under the name right now.
            seen.append(Path(destination).exists())
            # Do the real rename and pass its result back.
            return real(staged, destination)

        # No links, and the watching wrapper in place of the rename helper.
        with patch.object(os, 'link', no_links), patch.object(library, '_rename_without_replacing', watch):
            # Publish.
            library.publish_file(self.staged, self.destination)
        # Called exactly once, and the name was free when it was called.
        self.assertEqual(seen, [False])


# Protects remux_helper.fill_missing_durations: a video picture with no stated duration must get the clip's usual
# spacing, matching what the trim player computes, while stated durations and non-video tracks are left alone.
class MissingDurationTests(unittest.TestCase):
    # Scenario: video track 0 has zero durations and unsorted times; track 1 is not video. A failure means the
    # worker and the trim player would disagree about picture lengths, or other tracks would be altered.
    def test_pictures_without_a_duration_get_the_usual_spacing_as_the_trim_player_does(self):
        # The trim player takes the middle step of the sorted times (src/apple/TrimPlayer.swift, ClipTimeline.read).
        # Track 0: five pictures at 25 a second in shuffled order, every duration zero (the conditional is a no-op that
        # yields the same value either way). Track 1: three one-second-apart packets, durations zero.
        packets = {0: [{'pts': Fraction(n, 25) if n != 3 else Fraction(3, 25), 'duration': Fraction(0)}
                       for n in (0, 2, 1, 3, 4)],
                   1: [{'pts': Fraction(n), 'duration': Fraction(0)} for n in range(3)]}
        # Fill in missing durations for video track 0 only.
        worker.fill_missing_durations(packets, [0])
        # Every picture of track 0 now lasts 1/25 second, the middle gap.
        self.assertEqual({packet['duration'] for packet in packets[0]}, {Fraction(1, 25)})
        # Only video is touched: other tracks keep what the file said.
        self.assertEqual({packet['duration'] for packet in packets[1]}, {Fraction(0)})

    # Scenario: only the first picture lacks a duration; the others state 1/30. A failure means real durations from
    # the file would be overwritten.
    def test_durations_the_file_states_are_kept(self):
        # Four pictures at 25 a second; picture 0 has duration 0, pictures 1 to 3 state 1/30.
        packets = {0: [{'pts': Fraction(n, 25), 'duration': Fraction(1, 30) if n else Fraction(0)} for n in range(4)]}
        # Fill the gaps.
        worker.fill_missing_durations(packets, [0])
        # Picture 0 gets the usual spacing (1/25); the other three keep 1/30.
        self.assertEqual([packet['duration'] for packet in packets[0]],
                         [Fraction(1, 25)] + [Fraction(1, 30)] * 3)


# Run the tests when this file is executed directly.
if __name__ == '__main__':
    unittest.main()
