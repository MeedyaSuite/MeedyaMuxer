# What the chapter editor shows and accepts for a time, as the source says (#390 WP3, D-235, D-237).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""The windows are not opened here. The arithmetic itself is checked by the Swift program of
tests/test_chapter_editor_contract.py (the shared cases of tests/chapter_time_cases.json); this file pins the wiring
that only the source can show: that the display always uses nine places and the setting is gone (D-278), the field's
error text and note, and that Return on an untouched box does not turn the exact time into the rounded one."""
# Path for file paths, re for the multi-line pattern that isolates one Swift function.
from pathlib import Path
# re builds the multi-line pattern that cuts out one Swift function.
import re
# unittest is the standard test framework.
import unittest

# Repository root.
ROOT = Path(__file__).resolve().parents[1]
# Source texts read once at import time: the chapter editor, the chapter model (ChapterClock), the app file with the
# settings screen, and the user guide. Every test below searches these strings.
EDITOR = (ROOT / 'src' / 'apple' / 'ChapterEditor.swift').read_text(encoding='utf-8')
# The chapter model source, which holds the wording of the rounding note.
MODEL = (ROOT / 'src' / 'apple' / 'ChapterModel.swift').read_text(encoding='utf-8')
# The app source, where the settings screen lives.
APP = (ROOT / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
# The user guide, searched for the precision section.
GUIDE = (ROOT / 'docs' / 'USER_GUIDE.md').read_text(encoding='utf-8')


# TimeDisplay protects how the chapter editor shows and accepts times: always nine decimal places (D-278), one shared
# text path for every time shown, an honest error message, and no accidental rounding on Return. The windows are not
# opened, so each test pins the source text that creates the behaviour.
class TimeDisplay(unittest.TestCase):
    # Scenario: look for the removed "always nine places" setting in all three Swift files, and for the fixed
    # nine-place helper. Failure means the old setting or its helpers came back, or shown() stopped using nine places.
    def test_the_nine_places_setting_is_gone_and_nine_places_are_always_shown(self):
        # D-278: the display no longer follows the output, so the setting and its helpers must not exist.
        for text in (MODEL, EDITOR, APP):
            # The old setting's variable name must not appear anywhere.
            self.assertNotIn('alwaysNine', text)
        # The old menu label must be gone from the app.
        self.assertNotIn('Always show chapter times to nine decimal places', APP)
        # The old helper that chose places per output format must be gone.
        self.assertNotIn('static func places(for', MODEL)
        # The one remaining formatter must be fixed at 9 places.
        self.assertIn('static func shown(_ nanoseconds: Int64) -> String { label(nanoseconds, places: 9) }', MODEL)

    # Scenario: check that the editor routes times through ChapterClock.shown, never calls label() directly with other
    # arguments, and sizes the columns for nine places. Failure means some column or field could show a different
    # precision from the rest, or a nine-place time would be cut off.
    def test_every_chapter_time_goes_through_the_nine_place_text(self):
        # The list columns, the fields and the spoken row come from `timeText`; lengths and positions from `lengthText`.
        # The central text function returns the nine-place text.
        self.assertIn('return ChapterClock.shown(value)', EDITOR)
        # A label() call is allowed only when its first argument starts with nanoseconds, $0 or clock (the negative lookahead);
        # anything else would bypass shown().
        self.assertNotRegex(EDITOR, r'ChapterClock\.label\((?!nanoseconds|\$0|clock)')
        # The columns are wide enough for nine places, in the header and in every row.
        # The old narrow fixed width must be gone.
        self.assertNotIn('frame(width: 104', EDITOR)
        # The shared width setting is used at least six times (header plus every row column).
        self.assertGreaterEqual(EDITOR.count('session.timeColumnWidth'), 6)

    # Scenario: read EditionFilterSheet.swift and check it no longer uses millisecond text or the old narrow column,
    # and calls label() only in forms that carry a precision. Failure means that sheet shows times differently.
    def test_the_edition_filter_sheet_shows_nine_places_in_wide_columns(self):
        # Source text of the sheet that lets the user filter chapters by edition.
        sheet = (ROOT / 'src' / 'apple' / 'EditionFilterSheet.swift').read_text(encoding='utf-8')
        # The old three-place wording must be gone.
        self.assertNotIn('seconds.milliseconds', sheet)
        # The old narrow column width must be gone.
        self.assertNotIn('frame(width: 92', sheet)
        # A label() call with a single argument (no places given) is forbidden.
        self.assertNotRegex(sheet, r'ChapterClock\.label\([^,()]*\)')

    # Scenario: check the help text under the time field and that the rounding note is shown for both start and end.
    # Failure means the user is no longer told the accepted format, or no longer warned when what they typed will be
    # saved rounded to the file's precision.
    def test_the_field_says_how_to_type_a_time_and_what_will_be_saved(self):
        # The exact help sentence shown to users.
        self.assertIn('Use hours:minutes:seconds, with up to nine decimal places, such as 0:41.174 or 0:00:41.174000000.', EDITOR)
        # The old three-place wording must be gone from the editor too.
        self.assertNotIn('seconds.milliseconds', EDITOR)
        # The rounding note is requested for the start time and for the end time.
        self.assertIn('session.roundingNote(chapter.start)', EDITOR)
        # The end-time field must ask for the rounding note too.
        self.assertIn('session.roundingNote(chapter.end)', EDITOR)
        # The note's wording itself lives in the model.
        self.assertIn('so this is saved as', MODEL)

    # Scenario: extract the body of submit() (what Return does in the time box). Failure means pressing Return without
    # typing would re-parse the shown text and could replace the exact stored time with the rounded displayed one.
    def test_return_on_an_untouched_box_leaves_the_exact_time_alone(self):
        # re.S lets . match newlines; the lazy .*? stops at the first closing brace at four-space indent (end of function).
        body = re.search(r'private func submit\(\) \{(.*?)\n    \}', EDITOR, re.S).group(1)
        # An unchanged draft returns early and clears the error flag.
        self.assertIn('if draft == text { bad = false; return }', body)
        # The early return must come before the commit, otherwise it is dead code.
        self.assertLess(body.index('draft == text'), body.index('commit(draft)'))

    # Scenario: search docs/USER_GUIDE.md for the chapter time precision section. Failure means the guide still
    # describes the removed setting or lost its description of the nine-place display.
    def test_the_guide_describes_nine_places_and_no_setting(self):
        # The removed setting's label must not be documented.
        self.assertNotIn('Always show chapter times to nine decimal places', GUIDE)
        # The section heading and the replacement sentence must exist.
        self.assertIn('### Chapter time precision', GUIDE)
        # The guide's replacement sentence for the removed setting.
        self.assertIn('always shows it to nine decimal places', GUIDE)

# Lets the file be run directly with python3 as well as through unittest discovery.
if __name__ == '__main__':
    # Run the tests when the file is executed directly.
    unittest.main()
