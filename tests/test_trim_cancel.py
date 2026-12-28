# Escape cancels the trim player and Done (Return) keeps the changes (D-542, #703).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""The player is a window and is not launched here. What is checked is the source: the Cancel button is the Escape button, Done is the
Return button, the earlier starts, ends and methods are remembered when the player opens, and Cancel puts them back before it closes."""
# Path: object-style file paths that work from any current folder.
from pathlib import Path
# unittest: the standard test framework.
import unittest

# Repository root: this file is in tests/, so two levels up is the project folder.
ROOT = Path(__file__).resolve().parents[1]
# The trim player's source.
PLAYER = (ROOT / 'src' / 'apple' / 'TrimPlayer.swift').read_text(encoding='utf-8')
# The user guide, which lists the player's keys.
GUIDE = (ROOT / 'docs' / 'USER_GUIDE.md').read_text(encoding='utf-8')


# Protects D-542: a failure means Escape keeps changes again, or Cancel no longer puts the earlier values back.
class TrimCancel(unittest.TestCase):
    # Scenario: read the source of the player's two buttons.
    def test_escape_is_cancel_and_return_is_done(self):
        # Cancel puts the earlier values back, then closes, and is the Escape button.
        self.assertIn('Button("Cancel") { putEarlierBack(); done() }.keyboardShortcut(.cancelAction)', PLAYER)
        # Done only closes, and is the Return button.
        self.assertIn('Button("Done") { done() }.keyboardShortcut(.defaultAction)', PLAYER)
        # Done must no longer be the Escape button.
        self.assertNotIn('Button("Done") { done() }.keyboardShortcut(.cancelAction)', PLAYER)

    # Scenario: read the source around the opening of the player and the putting back.
    def test_the_earlier_values_are_remembered_once_and_put_back(self):
        # They are remembered when the sheet appears, for every clip, and only once.
        opening = PLAYER[PLAYER.index('.onAppear {'):PLAYER.index('model.load(clip)')]
        self.assertIn('if earlier.isEmpty', opening)
        self.assertIn('earlier[entry.id] = (now.start, now.end, method(entry.id))', opening)
        # Putting back restores the start, the end and the start method of every remembered clip.
        putting = PLAYER[PLAYER.index('private func putEarlierBack()'):PLAYER.index('/// Sets the section\'s start to the frame on screen')]
        self.assertIn('apply(id, before.start, before.end)', putting)
        self.assertIn('chooseMethod(id, before.method)', putting)

    # Scenario: read the guide's list of keys.
    def test_the_guide_no_longer_says_escape_closes(self):
        # The old line is gone and the new ones are there.
        self.assertNotIn('- **Escape**: close\n', GUIDE)
        self.assertIn('- **Escape**: cancel.', GUIDE)
        self.assertIn('- **Return**: Done.', GUIDE)


if __name__ == '__main__':
    unittest.main()
