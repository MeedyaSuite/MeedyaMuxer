# Check the worker tidy items of #195 (B7), one test or more for each.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Small checks on generated data. Each test names the item of #195 it covers."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import remux_helper as worker


class FailedReadsFailClosed(unittest.TestCase):
    def test_a_failed_subtitle_probe_is_not_read_as_no_text_subtitles(self):  # item 4
        with patch.object(worker, 'run', side_effect=RuntimeError('ffprobe failed')):
            with self.assertRaisesRegex(ValueError, r'clip\.mp4 could not be read.*Nothing was joined'):
                worker.has_mov_text(Path('clip.mp4'))

    def test_a_good_probe_still_answers(self):
        with patch.object(worker, 'run', return_value='mov_text\n'):
            self.assertTrue(worker.has_mov_text(Path('clip.mp4')))
        with patch.object(worker, 'run', return_value='subrip\n'):
            self.assertFalse(worker.has_mov_text(Path('clip.mp4')))


class ToolErrorsKeepTheToolsOwnText(unittest.TestCase):
    def test_a_failed_ffmpeg_shows_its_own_message_not_a_guess_about_subtitles(self):  # item 5
        error = worker.command_failure('/x/ffmpeg', 183, 'Invalid data found when processing input\n')
        text = str(error)
        self.assertIn('exited with status 183', text)
        self.assertIn('Invalid data found when processing input', text)
        self.assertNotIn('subtitle', text.lower())


if __name__ == '__main__':
    unittest.main()
