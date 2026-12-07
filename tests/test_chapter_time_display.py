# What the chapter editor shows and accepts for a time, as the source says (#390 WP3, D-235, D-237).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""The windows are not opened here. The arithmetic itself is checked by the Swift program of
tests/test_chapter_editor_contract.py (the shared cases of tests/chapter_time_cases.json); this file pins the wiring
that only the source can show: that the display always uses nine places and the setting is gone (D-278), the field's
error text and note, and that Return on an untouched box does not turn the exact time into the rounded one."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
EDITOR = (ROOT / 'src' / 'ChapterEditor.swift').read_text(encoding='utf-8')
MODEL = (ROOT / 'src' / 'ChapterModel.swift').read_text(encoding='utf-8')
APP = (ROOT / 'src' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
GUIDE = (ROOT / 'docs' / 'USER_GUIDE.md').read_text(encoding='utf-8')


class TimeDisplay(unittest.TestCase):
    def test_the_nine_places_setting_is_gone_and_nine_places_are_always_shown(self):
        # D-278: the display no longer follows the output, so the setting and its helpers must not exist.
        for text in (MODEL, EDITOR, APP):
            self.assertNotIn('alwaysNine', text)
        self.assertNotIn('Always show chapter times to nine decimal places', APP)
        self.assertNotIn('static func places(for', MODEL)
        self.assertIn('static func shown(_ nanoseconds: Int64) -> String { label(nanoseconds, places: 9) }', MODEL)

    def test_every_chapter_time_goes_through_the_nine_place_text(self):
        # The list columns, the fields and the spoken row come from `timeText`; lengths and positions from `lengthText`.
        self.assertIn('return ChapterClock.shown(value)', EDITOR)
        self.assertNotRegex(EDITOR, r'ChapterClock\.label\((?!nanoseconds|\$0|clock)')
        # The columns are wide enough for nine places, in the header and in every row.
        self.assertNotIn('frame(width: 104', EDITOR)
        self.assertGreaterEqual(EDITOR.count('session.timeColumnWidth'), 6)

    def test_the_edition_filter_sheet_shows_nine_places_in_wide_columns(self):
        sheet = (ROOT / 'src' / 'EditionFilterSheet.swift').read_text(encoding='utf-8')
        self.assertNotIn('seconds.milliseconds', sheet)
        self.assertNotIn('frame(width: 92', sheet)
        self.assertNotRegex(sheet, r'ChapterClock\.label\([^,()]*\)')

    def test_the_field_says_how_to_type_a_time_and_what_will_be_saved(self):
        self.assertIn('Use hours:minutes:seconds, with up to nine decimal places, such as 0:41.174 or 0:00:41.174000000.', EDITOR)
        self.assertNotIn('seconds.milliseconds', EDITOR)
        self.assertIn('session.roundingNote(chapter.start)', EDITOR)
        self.assertIn('session.roundingNote(chapter.end)', EDITOR)
        self.assertIn('so this is saved as', MODEL)

    def test_return_on_an_untouched_box_leaves_the_exact_time_alone(self):
        body = re.search(r'private func submit\(\) \{(.*?)\n    \}', EDITOR, re.S).group(1)
        self.assertIn('if draft == text { bad = false; return }', body)
        self.assertLess(body.index('draft == text'), body.index('commit(draft)'))

    def test_the_guide_describes_nine_places_and_no_setting(self):
        self.assertNotIn('Always show chapter times to nine decimal places', GUIDE)
        self.assertIn('### Chapter time precision', GUIDE)
        self.assertIn('always shows it to nine decimal places', GUIDE)

if __name__ == '__main__':
    unittest.main()
