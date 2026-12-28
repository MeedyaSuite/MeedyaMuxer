# Each Joining clip row's own Trim…, Use Again and remove buttons, and the menu they fold into on a narrow window (D-536, #699).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Source pins: the row's buttons act on the row's own clip, not on a hidden selection, and fold into a menu when there is no room."""
# unittest: the standard test framework.
import unittest
# The app's Swift source, joined.
from swift_source import app_source

# The whole app source as one string.
SRC = app_source()


# Protects the row buttons: a failure means a button could act on the wrong clip or vanish on a narrow window.
class JoinRowButtons(unittest.TestCase):
    # Scenario: each button names this row's clip.
    def test_buttons_act_on_their_own_row(self):
        self.assertIn('Button("Trim…") { openTrim(entry) }', SRC)
        self.assertIn('Button("Use Again") { workflow.repeatJoinClip(entry.id) }', SRC)
        self.assertIn('workflow.removeJoinClip(clip: entry.id)', SRC)
        # The removal by id leaves the selection alone unless the removed clip was the selected one.
        body = SRC.split('func removeJoinClip(clip id: UUID) {', 1)[1].split('/// Empty the join list', 1)[0]
        self.assertIn('if wasSelected', body)
        self.assertIn('joinTyped[removed.id] = nil', body)

    # Scenario: on a narrow row the three fold into one menu, and the name column keeps a minimum width.
    def test_narrow_rows_fold_into_a_menu(self):
        self.assertIn('ViewThatFits(in: .horizontal)', SRC)
        self.assertIn('.accessibilityLabel("Actions for \\(clip.lastPathComponent)")', SRC)
        self.assertIn('.frame(minWidth: 160, alignment: .leading)', SRC)


if __name__ == '__main__':
    unittest.main()
