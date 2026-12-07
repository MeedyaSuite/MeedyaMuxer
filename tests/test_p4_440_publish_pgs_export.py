# Tests for #440 item A5: a failed clean-up in publish_pgs_export must not hide the real reason the export failed.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html
#
# Purpose: when publishing the media file fails, the roll-back removes the companions and the folder. If the folder
# holds a stray file, rmdir fails; the user must still see the original error.

"""Patches library.publish_file to fail on the media file and leaves a stray file in the .subtitles folder."""
from pathlib import Path  # Builds file paths.
from unittest import mock  # Replaces publish_file.
import shutil  # Copies files.
import sys  # Adds the source folder to the import path.
import tempfile  # Makes a scratch folder.
import unittest  # The test framework.

# The worker's source folder is not a package, so it goes on the import path.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import remux_helper as worker  # The worker.


class PublishPgsExport(unittest.TestCase):
    # The original error comes through even when the clean-up itself fails.
    def test_original_error_survives_failed_cleanup(self):
        # A scratch folder with a media file and one companion.
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            media, sidecars = root / 'in.mkv', root / 'side'
            sidecars.mkdir()
            media.write_bytes(b'm')
            (sidecars / 'a.sup').write_bytes(b's')
            destination = root / 'out.mkv'

            # Publish companions normally, fail on the media file, and drop a stray file into the folder.
            def publish(source, target):
                # The media file fails.
                if source == media:
                    # A stray file makes the roll-back's rmdir fail.
                    (root / 'out.mkv.subtitles' / 'stray.txt').write_bytes(b'x')
                    raise OSError('the real reason')
                shutil.copy(source, target)
            with mock.patch.object(worker.library, 'publish_file', publish):
                with self.assertRaises(OSError) as caught:
                    worker.publish_pgs_export(media, destination, sidecars)
            # The user sees the real reason, not "Directory not empty".
            self.assertEqual(str(caught.exception), 'the real reason')


if __name__ == '__main__':
    unittest.main()
