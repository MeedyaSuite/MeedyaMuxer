# Tests for #440 item A5: a failed clean-up in publish_pgs_export must not hide the real reason the export failed.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html
#
# Purpose: when publishing the media file fails, the roll-back removes the subtitle files placed beside it (D-554). If one of them
# is already gone, the clean-up must not hide the original error: the user must still see it.

"""Patches library.publish_file to fail on the media file after removing a placed subtitle file."""
from pathlib import Path  # Builds file paths.
from unittest import mock  # Replaces publish_file.
import shutil  # Copies files.
import sys  # Adds the source folder to the import path.
import tempfile  # Makes a scratch folder.
import unittest  # The test framework.

# The worker's source folder is not a package, so it goes on the import path.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
import remux_helper as worker  # The worker.


# Test class: rolling back a failed PGS export.
class PublishPgsExport(unittest.TestCase):
    # The original error comes through even when the clean-up itself fails.
    def test_original_error_survives_failed_cleanup(self):
        # A scratch folder with a media file and one companion.
        with tempfile.TemporaryDirectory() as scratch:
            # Folder of this test's paths.
            root = Path(scratch)
            # A media file and a folder of companions.
            media, sidecars = root / 'in.mkv', root / 'side'
            # Create the companions folder.
            sidecars.mkdir()
            # One byte stands in for the media file.
            media.write_bytes(b'm')
            # One byte stands in for a PGS subtitle companion.
            (sidecars / '03.en.sup').write_bytes(b's')
            # Where the export is published to.
            destination = root / 'out.mkv'

            # Publish companions normally, fail on the media file, and drop a stray file into the folder.
            def publish(source, target):
                # The media file fails.
                if source == media:
                    # A placed file that has already vanished makes the roll-back's unlink fail.
                    (root / 'out.en.sup').unlink()
                    # Raise the error the user should see in the end.
                    raise OSError('the real reason')
                # Companions are copied normally, so there is something to roll back.
                shutil.copy(source, target)
            # Replace the library's publish step with the failing stand-in.
            with mock.patch.object(worker.library, 'publish_file', publish):
                # The original error must come out of the export.
                with self.assertRaises(OSError) as caught:
                    # Run the export; the failure and the broken roll-back happen inside it.
                    worker.publish_pgs_export(media, destination, sidecars)
            # The user sees the real reason, not "No such file".
            self.assertEqual(str(caught.exception), 'the real reason')


# Run the tests when the file is run directly.
if __name__ == '__main__':
    # unittest's own runner.
    unittest.main()
