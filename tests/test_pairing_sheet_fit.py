# The track pairing in the join review window must fit any screen and stay readable, checked from the Swift source (D-522, build 102 J9).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""The app is not launched here. The source must show: the pairing is a list that scrolls inside the window (so any number of clips and tracks
reach the person), the window is a resizable sheet cut to a small screen, each clip's full name is kept (wrapped, never cut), and the heading
and the buttons are outside the scrolling list."""
# Path builds file locations; unittest is the test framework.
import unittest
from pathlib import Path

# The window and the glue, read as text.
APPLE = Path(__file__).resolve().parents[1] / 'src' / 'apple'
WINDOW = (APPLE / 'JoinReviewWindow.swift').read_text(encoding='utf-8')
BUILDER = (APPLE / 'JoinReviewBuilder.swift').read_text(encoding='utf-8')


class PairingSheetFit(unittest.TestCase):
    # Scenario: the list scrolls and the window takes its size from the screen, so many clips and tracks never run off it.
    def test_the_list_scrolls_and_the_sheet_fits_the_screen(self):
        self.assertIn('ScrollView {', WINDOW)
        self.assertIn('.resizableSheet(minWidth: 600, minHeight: 380, idealWidth: 900, idealHeight: 700, autosaveName: "joinReview")', WINDOW)

    # Scenario: the heading and the buttons are outside the scrolling list, so they stay in view.
    def test_heading_and_buttons_are_outside_the_scroll_area(self):
        body = WINDOW[WINDOW.index('var body: some View'):WINDOW.index('// MARK: Sections')]
        self.assertLess(body.index('heading\n'), body.index('ScrollView {'))
        self.assertIn('Text("Review before joining")', WINDOW)
        self.assertLess(body.index('ScrollView {'), body.index('footer'))
        self.assertIn('.keyboardShortcut(.cancelAction)', WINDOW)

    # Scenario: every clip's full name and track name stay readable: wrapped, not cut, and spoken with the row's name.
    def test_full_names_stay_available(self):
        self.assertIn('Text(question.prompt).fixedSize(horizontal: false, vertical: true)', WINDOW)
        self.assertIn('prompt: "Clip \\(clip + 1): \\(name)"', BUILDER)
        self.assertIn('"\\(question.group), \\(question.prompt)"', WINDOW)

    # Scenario: one question for each clip of each output track, in order, with the worker's suggestion chosen first.
    def test_one_question_for_each_clip_of_each_track_in_order(self):
        self.assertIn('for (row, track) in pairing.rows.enumerated()', BUILDER)
        self.assertIn('for (clip, cell) in track.cells.enumerated()', BUILDER)
        self.assertIn('let place = cell.choices.firstIndex { $0.index == cell.selected } ?? 0', BUILDER)


if __name__ == '__main__':
    unittest.main()
