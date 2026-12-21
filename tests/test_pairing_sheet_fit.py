# The "Check how the tracks are paired" window must fit the screen when 3 or more clips are joined, checked from the Swift source.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""The app is not launched here. The source must show: a size taken from the visible screen, a scroll view that scrolls sideways and
up and down, clip columns that shrink to a floor before scrolling, full names kept in tooltips, and the heading and both buttons
on the alert itself (outside the scrolling table)."""
# re finds names in the source text; Path builds file locations; unittest is the test framework.
import re
import unittest
from pathlib import Path

# The app source, read as text.
APP = (Path(__file__).resolve().parents[1] / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
# The body of the pairing function.
BODY = APP.split('private func choosePairing(', 1)[1].split('    /// Asks how clips with different speaker layouts', 1)[0]


class PairingSheetFit(unittest.TestCase):
    # Scenario: the size comes from the visible screen area less a margin, not from a fixed 1000 points.
    def test_size_is_limited_by_the_screen(self):
        self.assertIn('SheetSizing.largest(on: SheetSizing.screenSize())', BODY)
        self.assertIn('room.width - alertChromeWidth', BODY)
        self.assertIn('room.height - alertChromeHeight', BODY)
        self.assertNotIn('1000)', BODY)

    # Scenario: the table scrolls both ways and the clip columns shrink to a floor of 120 points first.
    def test_table_scrolls_and_columns_shrink(self):
        self.assertIn('scroll.hasHorizontalScroller = true', BODY)
        self.assertIn('scroll.hasVerticalScroller = true', BODY)
        self.assertIn('scroll.autohidesScrollers = true', BODY)
        self.assertIn('defer { withExtendedLifetime(tooltipKeepers) {} }', BODY)
        self.assertIn('scroll.documentView = grid', BODY)
        self.assertRegex(BODY, r'min\(max\(spare / CGFloat\(max\(pairing\.clips\.count, 1\)\), 120\), 260\)')

    # Scenario: the heading text and both buttons are on the alert, which is outside the scrolling table.
    def test_heading_and_buttons_are_outside_the_scroll_area(self):
        self.assertIn('alert.accessoryView = scroll', BODY)
        self.assertIn('alert.messageText = "Check how the tracks are paired"', BODY)
        self.assertIn('alert.addButton(withTitle: "Use This Pairing")', BODY)
        self.assertIn('alert.addButton(withTitle: "Cancel").keyEquivalent = "\\u{1b}"', BODY)
        # The buttons are never added to the grid or the scroll view.
        self.assertNotIn('scroll.addSubview', BODY)

    # Scenario: cut text keeps its full text on hover, and the existing VoiceOver label stays.
    def test_full_names_stay_available(self):
        self.assertIn('field.toolTip = full', BODY)
        self.assertIn('label.toolTip = label.stringValue', BODY)
        self.assertIn('PairingTooltipKeeper(button)', BODY)
        self.assertIn('button?.toolTip = button?.titleOfSelectedItem', APP)
        self.assertIn('setAccessibilityLabel("\\(row.label) from \\(pairing.clips[column])")', BODY)

    # Scenario: the "Output track" column is first and one column per clip follows, in order (keyboard order unchanged).
    def test_first_column_and_order(self):
        self.assertTrue(re.search(r'\[NSTextField\(labelWithString: "Output track"\)\] \+ pairing\.clips\.enumerated\(\)', BODY))
        self.assertIn('rows.append([label] + buttons)', BODY)


if __name__ == '__main__':
    unittest.main()
