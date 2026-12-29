# The error for a source that cannot be used names the file and the real reason (not "Choose an MKV, MP4, M4V or MOV source file." for everything).
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html
"""Run with: PYTHONPATH=src/engine:tests /usr/bin/python3 -B -m unittest test_source_problem

A missing or moved file, a folder, a link that points nowhere, a cloud stand-in and a file of the wrong kind each get their own plain sentence
from the real remux entry point (`_remux`), and a cloud placeholder is only ever looked at (never opened)."""
import os
import stat
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import remux_helper as worker
import video_preservation


class SourceProblemSentences(unittest.TestCase):
    """Every reason has its own sentence, raised as the same RuntimeError as before."""

    def setUp(self):
        # A private folder for the files of one test.
        made = tempfile.TemporaryDirectory()
        self.addCleanup(made.cleanup)
        self.folder = Path(made.name).resolve()

    def refusal(self, source):
        """The text of the RuntimeError the real entry point raises for this source."""
        with self.assertRaises(RuntimeError) as caught:
            worker._remux(str(source), str(self.folder / 'out.mp4'), lambda _text: None)
        return str(caught.exception)

    def test_a_missing_file_is_said_to_be_missing(self):
        # Scenario: the file was moved or renamed after it was chosen.
        self.assertEqual(self.refusal(self.folder / 'Film.mkv'), 'Film.mkv was not found. It may have been moved or renamed.')

    def test_a_folder_is_said_to_be_a_folder(self):
        # Scenario: a folder named like a video file.
        (self.folder / 'Movies.mkv').mkdir()
        self.assertEqual(self.refusal(self.folder / 'Movies.mkv'), 'Movies.mkv is a folder, not a video file.')

    def test_a_broken_link_is_said_to_point_nowhere(self):
        # Scenario: a link whose target has gone.
        os.symlink(self.folder / 'gone.mkv', self.folder / 'Link.mkv')
        self.assertEqual(self.refusal(self.folder / 'Link.mkv'), 'Link.mkv is a link that points nowhere.')

    def test_a_cloud_stand_in_is_said_to_be_only_in_the_cloud(self):
        # Scenario: the small stand-in a cloud service leaves for a file that is not on this Mac.
        (self.folder / '.Film.mkv.icloud').write_bytes(b'x')
        self.assertEqual(self.refusal(self.folder / '.Film.mkv.icloud'), '.Film.mkv.icloud is only in the cloud, not on this Mac. Download it first.')

    def test_a_file_held_in_the_cloud_is_never_opened(self):
        # Scenario: the file system marks the data as held in the cloud; the sentence says so and the file is not opened.
        real = os.lstat(self.folder)
        fake = types.SimpleNamespace(st_mode=stat.S_IFREG | 0o644, st_flags=video_preservation.DATALESS_FLAG, st_size=real.st_size)
        with patch.object(worker.os, 'lstat', return_value=fake), patch('builtins.open', side_effect=AssertionError('opened')):
            self.assertEqual(worker.source_problem(self.folder / 'Film.mkv'), 'Film.mkv is only in the cloud, not on this Mac. Download it first.')

    def test_a_file_of_the_wrong_kind_is_named(self):
        # Scenario: a text file chosen as a source.
        (self.folder / 'notes.txt').write_text('x')
        self.assertEqual(self.refusal(self.folder / 'notes.txt'), 'notes.txt is not an MKV, MP4, M4V or MOV file.')

    def test_a_usable_file_has_no_problem(self):
        # Scenario: an ordinary video file is not refused by the helper.
        (self.folder / 'Film.mkv').write_bytes(b'x')
        self.assertIsNone(worker.source_problem(self.folder / 'Film.mkv'))


if __name__ == '__main__':
    unittest.main()
