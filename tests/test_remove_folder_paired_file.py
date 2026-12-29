# Tests of job_control.remove_folder when a paired file vanishes part-way (ExFAT/FAT32 "._name" files, S1 of the D-596 review, D-606).
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html

"""A FileNotFoundError from the delete means "gone" only when the folder itself is gone; otherwise it is tried again."""
# os checks the folder.
import os
# shutil is the real delete that the patch wraps.
import shutil
# sys sets the import path.
import sys
# unittest is the test framework.
import unittest
# tempfile makes the scratch folder.
import tempfile
# Path builds file paths.
from pathlib import Path
# patch replaces a function for one test.
from unittest.mock import patch

# Put src/engine on the import path.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'src' / 'engine'))
import job_control  # noqa: E402


# remove_folder against a paired file that disappears while the folder is being deleted.
class RemoveFolderPairedFileTests(unittest.TestCase):
    # A scratch folder with a working folder holding a file.
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.folder = Path(scratch.name) / '.meedya-layout-test'
        self.folder.mkdir()
        (self.folder / 'copy.mp4').write_bytes(b'x' * 100)

    # The delete fails once with "no such file" while the folder is still there: the folder must still be removed.
    def test_a_missing_paired_file_does_not_leave_the_folder_behind(self):
        real = shutil.rmtree
        calls = []

        # The first call removes the file, then reports a vanished paired file, as ExFAT does.
        def flaky(path, *arguments, **keywords):
            calls.append(path)
            if len(calls) == 1:
                os.unlink(Path(path) / 'copy.mp4')
                raise FileNotFoundError(2, 'No such file or directory', str(Path(path) / '._copy.mp4'))
            return real(path, *arguments, **keywords)
        with patch.object(shutil, 'rmtree', flaky):
            self.assertTrue(job_control.remove_folder(str(self.folder)))
        self.assertEqual(len(calls), 2)
        self.assertFalse(os.path.lexists(self.folder))

    # A folder that is already gone still counts as removed.
    def test_a_folder_that_is_already_gone_counts_as_removed(self):
        shutil.rmtree(self.folder)
        self.assertTrue(job_control.remove_folder(str(self.folder)))

    # A folder that keeps failing is reported as not removed, never as gone.
    def test_a_folder_that_cannot_be_removed_is_reported(self):
        said = []
        with patch.object(shutil, 'rmtree', side_effect=FileNotFoundError(2, 'No such file')), \
                patch.object(job_control, '_say', said.append), patch.object(job_control.time, 'sleep'):
            self.assertFalse(job_control.remove_folder(str(self.folder)))
        self.assertTrue(os.path.lexists(self.folder))
        self.assertTrue(said)


if __name__ == '__main__':
    unittest.main()
