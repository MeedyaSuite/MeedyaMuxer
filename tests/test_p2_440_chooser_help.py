# The chapter-picture chooser help names the real size limit (#440, A10).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""The open-panel help text always said 2160 pixels even when the setting was lower."""
import unittest  # unittest is the standard test framework.
# Path builds the file location of the Swift source.
from pathlib import Path

# Folder of the repository.
ROOT = Path(__file__).resolve().parents[1]


# Test class: the open-panel help text.
class ChooserHelp(unittest.TestCase):
    # Scenario: the Swift source of the chapter picture chooser. Expectation: its help text uses the setting, not 2160.
    def test_the_help_text_uses_the_chapter_side_setting(self):
        # Read the Swift source as text: the app is not launched, so the text is what can be pinned.
        source = (ROOT / 'src' / 'apple' / 'ChapterPictures.swift').read_text(encoding='utf-8')
        # Find where the help text is assigned.
        start = source.index('panel.message =')
        # Cut out that one line, to the end of the line.
        message = source[start:source.index('\n', start)]
        # It uses the real setting; the backslash pair is Swift string interpolation.
        self.assertIn('\\(PictureSettings.chapterSide)', message)
        # The old fixed number 2160 must be gone.
        self.assertNotIn('2160', message)


# Run the tests when the file is run directly.
if __name__ == '__main__':
    # unittest's own runner.
    unittest.main()
