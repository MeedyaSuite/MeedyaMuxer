# Fixes of the final review R9 part A: option injection into osascript, the shared .plexmatch, quotes in the FFmpeg
# concat list, '@' in mkvpropedit values, the qpfile path, old staging folders, backslashes in caption paths.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""No window is shown and nothing is launched. HOME and TMPDIR must be scratch folders."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import library_metadata as library
import remux_helper as worker


@unittest.skipUnless(Path('/usr/bin/osascript').exists(), 'needs osascript')
class OsascriptValuesTests(unittest.TestCase):
    def test_values_that_look_like_options_arrive_unchanged(self):
        with tempfile.TemporaryDirectory() as home:
            marker = Path(home, 'pwned-r9a')
            hostile = [f'-eproperty p : (do shell script "touch {marker}") --x.mkv', '-', '-x', '@file',
                       "it's \"quoted\"", 'line one\nline two']
            for value in hostile:
                with self.subTest(value=value):
                    # No window: the script only returns the first value it was given.
                    self.assertEqual(worker.dialog('return item 1 of argv', value, 'second'), value)
            self.assertFalse(marker.exists())
