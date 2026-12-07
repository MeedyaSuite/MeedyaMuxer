# What the chapter editor shows and accepts for a time, as the source says (#390 WP3, D-235, D-237).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""The windows are not opened here. The arithmetic itself is checked by the Swift program of
tests/test_chapter_editor_contract.py (the shared cases of tests/chapter_time_cases.json); this file pins the wiring
that only the source can show: the setting and its default, the places used by every place a time is shown, the field's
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
    def test_the_nine_places_setting_exists_and_is_off_by_default(self):
        self.assertIn('static let alwaysNineKey = "ChapterTimesAlwaysNinePlaces"', MODEL)
        self.assertIn('static let alwaysNineDefault = false', MODEL)
        self.assertRegex(APP, r'@AppStorage\(ChapterClock\.alwaysNineKey\)[^\n]*alwaysNineDefault')
        self.assertIn('Toggle("Always show chapter times to nine decimal places", isOn: $alwaysNine)', APP)

    def test_every_chapter_time_goes_through_the_output_aware_text(self):
        # The list columns, the fields and the spoken row come from `timeText`; lengths and positions from `lengthText`.
        self.assertIn('ChapterClock.shown(value, output: output, alwaysNine: ChapterClock.alwaysNine)', EDITOR)
        self.assertNotRegex(EDITOR, r'ChapterClock\.label\((?!nanoseconds|\$0|clock)')
        # The columns are as wide as the places need, in the header and in every row.
        self.assertNotIn('frame(width: 104', EDITOR)
        self.assertGreaterEqual(EDITOR.count('session.timeColumnWidth'), 6)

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

    def test_the_guide_describes_the_setting(self):
        self.assertIn('Always show chapter times to nine decimal places', GUIDE)
        self.assertIn('### Chapter time precision', GUIDE)


if __name__ == '__main__':
    unittest.main()
