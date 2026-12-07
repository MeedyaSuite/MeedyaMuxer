# The chapter-picture chooser help names the real size limit (#440, A10).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""The open-panel help text always said 2160 pixels even when the setting was lower."""
import unittest
from pathlib import Path

# Folder of the repository.
ROOT = Path(__file__).resolve().parents[1]


class ChooserHelp(unittest.TestCase):
    # Scenario: the Swift source of the chapter picture chooser. Expectation: its help text uses the setting, not 2160.
    def test_the_help_text_uses_the_chapter_side_setting(self):
        source = (ROOT / 'src' / 'ChapterPictures.swift').read_text(encoding='utf-8')
        start = source.index('panel.message =')
        message = source[start:source.index('\n', start)]
        self.assertIn('\\(PictureSettings.chapterSide)', message)
        self.assertNotIn('2160', message)


if __name__ == '__main__':
    unittest.main()
