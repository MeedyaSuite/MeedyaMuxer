# Short temporary names, locked files, access-control entries and plain messages in the web-optimising step.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Small fixes of 3 December 2026 for the review of #225. Generated clips only, in a temporary folder."""
# os.chflags sets macOS file flags and os.stat reads them.
import os
# Path builds file names.
from pathlib import Path
# shutil.copyfile duplicates files and shutil.which finds chmod.
import shutil
# Runs chmod and ls for access-control entries.
import subprocess
# Used for sys.path and the platform check.
import sys
# Makes the throwaway folder.
import tempfile
# The test framework.
import unittest
# mock.patch replaces functions to force errors.
from unittest import mock

# The repository root.
ROOT = Path(__file__).resolve().parent.parent
# Make src importable.
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
# Make the fixtures importable.
sys.path.insert(0, str(ROOT / 'tests'))
# Clip generator and FFmpeg path (noqa E402: import after the path change).
import media_fixtures as media  # noqa: E402
# The MP4 editing code whose fast-start step is forced to fail in one test.
import mp4_edits  # noqa: E402
# The remux worker (probe, layout_step).
import remux_helper as worker  # noqa: E402
# The module under test.
import web_optimised  # noqa: E402

# Short name for the metadata library.
library = worker.library


# Protects (review of #225, small fixes of 3 December 2026): web-optimising copes with very
# long file names, a Finder-locked file, lock flags and access-control entries on the copy,
# messages with one full stop, and a clean-up that never raises. A failure means a user's
# file could be left damaged, temp files left behind, or an odd error shown. Skipped without FFmpeg.
@unittest.skipUnless(media.FFMPEG, 'FFmpeg is needed')
class NameAndLockTests(unittest.TestCase):
    @classmethod
    # Makes one 2-second MP4 template once.
    def setUpClass(cls):
        # Self-deleting temporary folder.
        folder = tempfile.TemporaryDirectory()
        # Delete it after the last test.
        cls.addClassCleanup(folder.cleanup)
        # Keep its path.
        cls.folder = Path(folder.name)
        # Generate a 2-second H.264 clip.
        base = media.make_clip(cls.folder / 'base.mp4', media.H264, 0, seconds=2)
        # Path of the template.
        cls.tail = cls.folder / 'tail.mp4'
        # Stream-copy it so its index is at the end and optimising has work to do.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', base, '-c', 'copy', cls.tail)

    # Helper: makes a fresh copy of the template under a new name and returns the path.
    def copy(self, name):
        # Destination path.
        path = self.folder / name
        # Copy the bytes.
        shutil.copyfile(self.tail, path)
        # Return the path.
        return path

    # Helper: names of hidden (dot-prefixed) entries in a folder, which is how leftover
    # temporary files would look.
    def temporaries(self, folder):
        # List comprehension over the folder's entries.
        return [p.name for p in Path(folder).iterdir() if p.name.startswith('.')]

    # Scenario: a 245-character file name (241 plus .mp4). A temporary name that appends
    # suffixes to the original would exceed the 255-byte file name limit; it must still work and
    # leave no temporary file. A failure means long-named files cannot be optimised.
    def test_a_name_of_241_characters_is_optimised(self):
        # A copy with a very long name.
        path = self.copy('L' * 241 + '.mp4')
        # Optimise: it must succeed.
        self.assertEqual(web_optimised.optimise(path, setting=True), 'done')
        # Fast start is now on.
        self.assertTrue(library.movie_layout(path)['fast_start'])
        # No hidden temporary file is left in the folder.
        self.assertEqual(self.temporaries(self.folder), [])

    # Scenario: the same long-name case through the metadata library's package() writer.
    def test_a_library_package_of_a_very_long_name_works(self):
        # A copy with a 245-character name.
        source = self.copy('K' * 241 + '.mp4')
        # Read its metadata.
        record = library.from_embedded(source, worker.probe)
        # Edit the title so a rewrite is needed.
        record['title'] = 'New title'
        # Destination folder.
        out = self.folder / 'package'
        # Write the packaged copy with fast start kept.
        library.package(source, out, record, worker.probe, faststart=worker.layout_step(keep_fast_start=True))
        # The packaged file has fast start.
        self.assertTrue(library.movie_layout(out / source.name)['fast_start'])

    # Skipped where os.chflags does not exist (non-macOS).
    @unittest.skipUnless(hasattr(os, 'chflags'), 'macOS file flags are needed')
    # Scenario: a file with the immutable flag (Finder's Locked box). The optimiser may succeed
    # or leave the file as it is ('kept'), but must not raise and must leave no '.mm-' temporary
    # file. A failure means locked files cause errors or litter.
    def test_a_locked_file_is_kept_and_leaves_nothing_behind(self):
        # A copy to lock.
        path = self.copy('locked.mp4')
        # Add the UF_IMMUTABLE flag (0x2) to the flags it already has, which is what Finder's Locked box sets.
        os.chflags(path, os.stat(path).st_flags | 0x2)  # UF_IMMUTABLE, what Finder's Locked box sets
        # Make sure the file is unlocked again afterwards so the temporary folder can be deleted.
        try:
            # Either outcome is acceptable; an exception would fail the test.
            self.assertIn(web_optimised.optimise(path, setting=True), ('done', 'kept'))
            # No hidden temporary names starting '.mm-' remain.
            self.assertEqual([n for n in self.temporaries(self.folder) if n.startswith('.mm-')], [])
        # Runs even when an assertion fails.
        finally:
            # Clear all flags (unlock).
            os.chflags(path, 0)

    # Skipped where os.chflags does not exist.
    @unittest.skipUnless(hasattr(os, 'chflags'), 'macOS file flags are needed')
    # Scenario: copying attributes from a file that is immutable and append-only must not make
    # the target locked too, or the rest of the rewrite could not finish. A failure means a
    # replacement file is born locked.
    def test_flags_that_lock_are_not_copied_to_the_new_file(self):
        # Two copies: where flags come from and where they go.
        source, target = self.copy('flag-source.mp4'), self.copy('flag-target.mp4')
        # Set UF_IMMUTABLE (0x2) and UF_APPEND (0x4) on the source.
        os.chflags(source, 0x2 | 0x4)  # immutable and append-only
        # try/finally guarantees the flags are cleared, or the immutable source could not be deleted with the folder.
        try:
            # Copy attributes from source to target.
            library.copy_file_attributes(source, target)
            # Neither lock bit (0x2 or 0x4) is set on the target.
            self.assertEqual(os.stat(target).st_flags & 0x6, 0)
        # Always unlock the source.
        finally:
            # Clear the flags on the source.
            os.chflags(source, 0)

    # Skipped except on macOS with chmod, because access-control entries (ACLs) are a macOS feature here.
    @unittest.skipUnless(shutil.which('chmod') and sys.platform == 'darwin', 'macOS access-control entries are needed')
    # Scenario: an ACL 'everyone deny delete' on the source must reach the target. Skipped if the
    # folder's file system cannot hold ACLs. A failure means such protections are dropped.
    def test_access_control_entries_are_copied(self):
        # Source and target copies.
        source, target = self.copy('acl-source.mp4'), self.copy('acl-target.mp4')
        # Try to add the ACL; a non-zero exit code means this folder cannot hold ACLs...
        if subprocess.run(['chmod', '+a', 'everyone deny delete', str(source)], capture_output=True).returncode:
            # ...so skip rather than fail.
            self.skipTest('this folder cannot hold access-control entries')
        # Copy attributes; the ACL should come along.
        library.copy_file_attributes(source, target)
        # List the target in long form with ACLs (-e) and capture the text.
        listing = subprocess.run(['ls', '-le', str(target)], capture_output=True, text=True).stdout
        # Clean up both files' ACLs...
        for path in (source, target):
            # ...with chmod -N (remove ACLs); check=False ignores failure, so the folder can be deleted.
            subprocess.run(['chmod', '-N', str(path)], check=False)
        # The ACL text appears in the target's listing.
        self.assertIn('deny delete', listing)

    # Scenario: when the fast-start step fails with an error whose text already ends in a full
    # stop, the user message must not end up with two (..). A failure means untidy messages.
    def test_a_message_has_one_full_stop(self):
        # A copy to optimise.
        path = self.copy('message.mp4')
        # Collects the messages the optimiser shows.
        said = []
        # Make the fast-start step raise ValueError('Something went wrong.').
        with mock.patch.object(mp4_edits, 'make_fast_start', side_effect=ValueError('Something went wrong.')):
            # The file is left as it was ('kept') and the message goes to the list.
            self.assertEqual(web_optimised.optimise(path, say=said.append, setting=True), 'kept')
        # A message was produced and it has no doubled full stop.
        self.assertTrue(said and '..' not in said[0], said)

    # Scenario: remove_quietly must swallow errors, here a PermissionError from os.unlink, since
    # it runs while another error is being handled. A failure means clean-up could hide the real
    # problem with a new exception.
    def test_cleanup_never_raises(self):
        # Make every os.unlink call raise PermissionError.
        with mock.patch('os.unlink', side_effect=PermissionError(1, 'no')):
            # Call it on a path; the test passes if nothing is raised.
            web_optimised.remove_quietly(self.folder / 'nothing-here')


# Allows running this file directly.
if __name__ == '__main__':
    unittest.main()
