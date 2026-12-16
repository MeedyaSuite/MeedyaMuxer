# #541: a chapter whose start moves loses its AUTOMATIC picture (the save takes it again at the new start); a picture the person
# chose is never touched. These are source-rule tests: the editor needs a window and a video, which a test cannot open.
import unittest
from pathlib import Path

# The editor source as text.
EDITOR = (Path(__file__).resolve().parents[1] / 'src' / 'apple' / 'ChapterEditor.swift').read_text(encoding='utf-8')


# Scenario: read setTimes. A failure means a moved chapter keeps a picture from where it used to start, or a chosen picture is dropped.
class StaleAutomaticPicture(unittest.TestCase):
    def body(self):
        # The text of the setTimes function only.
        start = EDITOR.index('func setTimes(')
        return EDITOR[start:EDITOR.index('/// Whether the chapter or set can be edited.', start)]

    # Only an automatic picture is dropped, only with the setting on, and in the same step as the move.
    def test_only_an_automatic_picture_goes_and_in_the_same_step(self):
        text = self.body()
        # Only the automatic origin counts.
        self.assertIn('old.picture?.origin == "automatic"', text)
        # The per-file choice (which follows the setting unless the person overrode it) that makes the save take it again must be on.
        self.assertIn('makesPictures', text)
        # The picture is cleared inside the one change that moves the start.
        self.assertLess(text.index('chapter.picture = nil'), text.index('chapter.start = start'))
        # The person is told.
        self.assertIn('The automatic picture of this chapter was taken away', text)
        # No other origin is named anywhere in the rule.
        self.assertNotIn('origin == "file"', text)


if __name__ == '__main__':
    unittest.main()
