# Build 77 package C: flush wording (#238), flush request (#239), working-folder message (#321 item 1), and 8-bit packed formats (#440). Copyright © 2026 MWBM Partners. All rights reserved.

"""Real behaviour, no network, no media tools: the web-optimise swap is run with the index rewrite stubbed to a small file."""
# os reads the environment and flushes.
import os
# Path builds file paths.
from pathlib import Path
# sys.path is extended so src/ can be imported.
import sys
# tempfile makes scratch folders.
import tempfile
# unittest is the test framework.
import errno
import unittest
# patch replaces one function for the length of a test.
from unittest import mock

# The repository root.
ROOT = Path(__file__).resolve().parents[1]
# Make src/ importable.
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
# The code under test.
import job_control
import properties_model as model
import web_optimised


# A rewrite stand-in: writes a small new file at the target and says the swap is needed.
def fake_rewrite(source, target, reserve, update_progress=None, about_to_write=None, note=None):
    # Write the stand-in new file.
    Path(target).write_bytes(b'new file')
    # True means "a rewrite was made".
    return True


# The web-optimise swap, with its flush steps under control.
class FlushTests(unittest.TestCase):
    # Run optimise() on a small file with the rewrite stubbed. Input: what flush_to_disk should do for a folder.
    def run_swap(self, folder_flush):
        # A scratch folder holding the file.
        directory = tempfile.TemporaryDirectory()
        # Remove it afterwards.
        self.addCleanup(directory.cleanup)
        # The file to be rewritten.
        path = Path(directory.name, 'film.mp4')
        # Old bytes.
        path.write_bytes(b'old file')
        # Lines the job said.
        said = []
        # The real flush for files; the stand-in for the folder.
        real = web_optimised.flush_to_disk

        # Fail only for the folder.
        def flush(target):
            # Folder: use the stand-in behaviour.
            if Path(target).is_dir():
                # Raise or return as told.
                return folder_flush()
            # File: the real flush.
            return real(target)
        # Stub the file-format steps.
        with mock.patch.object(web_optimised.mp4_edits, 'reserve_for', return_value=0), \
                mock.patch.object(web_optimised.mp4_edits, 'already_web_optimised', return_value=False), \
                mock.patch.object(web_optimised.mp4_edits, 'make_fast_start', fake_rewrite), \
                mock.patch.object(web_optimised.library, 'copy_file_attributes', lambda *_: None), \
                mock.patch.object(web_optimised, 'flush_to_disk', flush):
            # Run the swap.
            result = web_optimised.optimise(path, say=said.append, setting=True)
        # What came back, what was said, what the file holds now and what is left in the folder.
        return result, said, path.read_bytes(), sorted(entry.name for entry in path.parent.iterdir())

    # A failed folder flush after the swap must say the new file is in place, not that the old one was kept.
    def test_folder_flush_failure_says_the_new_file_is_in_place(self):
        # Make the folder flush fail.
        def fail():
            # A disk fault.
            raise OSError('Input/output error')
        # Run.
        result, said, content, names = self.run_swap(fail)
        # The new bytes are there and the job counts it done.
        self.assertEqual((result, content), ('done', b'new file'))
        # One message, which says in place and flush, and not the old "saved with its index at the end".
        self.assertEqual(len(said), 1)
        self.assertIn('is in place', said[0])
        self.assertIn('flush', said[0])
        self.assertNotIn('index at the end', said[0])
        # No temporary file is left.
        self.assertEqual(names, ['film.mp4'])

    # With nothing failing there is no message.
    def test_clean_swap_is_silent(self):
        # Run with a flush that works.
        result, said, content, _ = self.run_swap(lambda: None)
        # Done, quiet, new bytes.
        self.assertEqual((result, said, content), ('done', [], b'new file'))

    # flush_to_disk asks for F_FULLFSYNC, and only falls back to fsync when that is refused.
    def test_flush_asks_for_full_sync_then_falls_back(self):
        # A scratch file.
        directory = tempfile.TemporaryDirectory()
        # Remove it afterwards.
        self.addCleanup(directory.cleanup)
        # The file.
        path = Path(directory.name, 'a')
        # Some bytes.
        path.write_bytes(b'x')
        # Record the calls instead of making them.
        with mock.patch.object(web_optimised.fcntl, 'fcntl') as full, mock.patch.object(web_optimised.os, 'fsync') as plain:
            # Flush.
            web_optimised.flush_to_disk(path)
        # The strong request was made with the right code, and fsync was not needed.
        self.assertEqual(full.call_count, 1)
        self.assertEqual(full.call_args[0][1], web_optimised.fcntl.F_FULLFSYNC)
        plain.assert_not_called()
        # Now the strong request is refused.
        with mock.patch.object(web_optimised.fcntl, 'fcntl', side_effect=OSError(errno.ENOTSUP, 'not supported')), \
                mock.patch.object(web_optimised.os, 'fsync') as plain:
            # Flush.
            web_optimised.flush_to_disk(path)
        # The ordinary flush ran.
        self.assertEqual(plain.call_count, 1)
        # If even fsync fails, the failure reaches the caller.
        with mock.patch.object(web_optimised.fcntl, 'fcntl', side_effect=OSError('x')), \
                mock.patch.object(web_optimised.os, 'fsync', side_effect=OSError('disk')):
            # Raised.
            with self.assertRaises(OSError):
                web_optimised.flush_to_disk(path)


# The working folder's kept-folder message follows what is known about the original.
class KeptFolderTests(unittest.TestCase):
    # Make a scratch HOME and folder, run staging with the body, and return (what was said, whether the folder is left).
    def run_staging(self, body):
        # Scratch area.
        directory = tempfile.TemporaryDirectory()
        # Remove it afterwards.
        self.addCleanup(directory.cleanup)
        # Keep the registry of working folders out of the real home.
        home = mock.patch.dict(os.environ, {'HOME': directory.name})
        # Start it.
        home.start()
        # Stop it afterwards.
        self.addCleanup(home.stop)
        # Messages.
        said = []
        # The place for the folder.
        parent = Path(directory.name, 'out')
        # Create it.
        parent.mkdir()
        # Capture what job_control says.
        with mock.patch.object(job_control, '_say', said.append):
            # Run the block; a failure inside is expected and ignored here.
            try:
                # Make the working folder.
                with job_control.staging('.library-package-', str(parent)) as folder:
                    # Remember the path.
                    self.folder = folder
                    # The test's steps.
                    body()
            # The body may fail on purpose.
            except RuntimeError:
                # Ignored.
                pass
        # Whether the working folder is still there.
        return said, os.path.isdir(self.folder)

    # The original is only in the Trash: folder kept and the strong sentence is said.
    def test_original_in_trash_keeps_folder_and_says_so(self):
        # Steps.
        def body():
            # Mark, report the move, then fail.
            with job_control.precious(job_control.ORIGINAL):
                # The original went to the Trash.
                job_control.note_original_moved()
                # The publish failed.
                raise RuntimeError('publish failed')
        # Run.
        said, kept = self.run_staging(body)
        # Kept, with the sentence.
        self.assertTrue(kept)
        self.assertEqual(len(said), 1)
        self.assertIn('holds the only copy of the saved file until the original is put back', said[0])

    # The original was put back: the folder holds copies only, is removed, and nothing is said.
    def test_original_put_back_removes_folder_without_the_sentence(self):
        # Steps.
        def body():
            # Mark, then report that the original is back, then fail.
            with job_control.precious(job_control.ORIGINAL):
                # Moved, then restored.
                job_control.note_original_moved()
                # Restored.
                job_control.note_original_in_place()
                # The publish failed.
                raise RuntimeError('publish failed')
        # Run.
        said, kept = self.run_staging(body)
        # Removed, quiet.
        self.assertFalse(kept)
        self.assertEqual(said, [])

    # Nothing reported (for example a failure before anything moved, with a caller that does not report): the folder is
    # STILL kept, and the sentence that claims the only copy is not said.
    def test_unreported_state_keeps_folder_with_neutral_wording(self):
        # Steps.
        def body():
            # Mark, then fail without any report.
            with job_control.precious(job_control.ORIGINAL):
                # Failed before anything moved.
                raise RuntimeError('trash failed')
        # Run.
        said, kept = self.run_staging(body)
        # Kept.
        self.assertTrue(kept)
        # A neutral line, not the claim.
        self.assertEqual(len(said), 1)
        self.assertIn('in case it holds the only copy', said[0])
        self.assertNotIn('holds the only copy of the saved file until', said[0])


# The 8-bit packed pixel formats.
class PackedFormats(unittest.TestCase):
    # Each name FFprobe uses for an 8-bit packed or semi-planar picture says 8; a nearby 10-bit name does not.
    def test_depth_table(self):
        # (pixel format, expected depth)
        table = [('bgr0', 8), ('rgb0', 8), ('0rgb', 8), ('0bgr', 8), ('nv16', 8), ('nv24', 8), ('nv42', 8),
                 ('nv12', 8), ('p010le', 10), ('rgb48le', None), ('unknownfmt', None)]
        # Check each.
        for pix_fmt, expected in table:
            # Name in the failure message.
            with self.subTest(pix_fmt=pix_fmt):
                # Compare.
                self.assertEqual(model.ff_depth({'codec_type': 'video', 'pix_fmt': pix_fmt}), expected)


if __name__ == '__main__':
    unittest.main()
