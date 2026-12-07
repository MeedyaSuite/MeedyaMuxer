# A typed time is applied on losing the keyboard, as well as on Return, by a setting that is on by default (D-237, #393).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Source-level checks of src/ChapterEditor.swift and the Settings page in src/MacRemuxHelperApp.swift, plus a real run of
the pure rule: the `TypedValueSetting` enum is cut out of the source, compiled with swiftc and run. Nothing was clicked and
the app was not launched. HOME and TMPDIR should be scratch folders. The run is skipped without swiftc."""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
EDITOR = (ROOT / 'src' / 'ChapterEditor.swift').read_text(encoding='utf-8')
APP = (ROOT / 'src' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
SWIFTC = shutil.which('swiftc')


def field_source():
    start = EDITOR.index('private struct ChapterTimeField')
    return EDITOR[start:EDITOR.index('struct LanguageTagField', start)]


class TypedValueFocusSource(unittest.TestCase):
    def test_return_and_focus_loss_share_one_path(self):
        body = field_source()
        self.assertIn('private func submit()', body)
        self.assertIn('.onSubmit { submit() }', body)
        # The focus-loss branch applies through submit(), not through a second copy of the commit logic.
        self.assertIn('case .apply: submit()', body)
        self.assertEqual(body.count('commit(draft)'), 1)

    def test_escape_restores_the_old_value(self):
        self.assertRegex(field_source(), r'\.onExitCommand \{ draft = text; bad = false \}')

    def test_setting_defaults_on_and_is_read_by_the_field(self):
        self.assertIn('static let applyOnFocusLossDefault = true', EDITOR)
        self.assertRegex(field_source(), r'@AppStorage\(TypedValueSetting\.applyOnFocusLossKey\)[^\n]*applyOnFocusLossDefault')

    def test_pending_edit_is_kept_with_its_own_chapter(self):
        body = EDITOR[EDITOR.index('ChapterTimeField(title: usesFrames ? "Start'):]
        self.assertIn('.id("start-', body)
        self.assertIn('.id("end-', body)
        self.assertIn('.onDisappear', field_source())

    def test_settings_page_has_the_checkbox_with_a_tooltip(self):
        page = APP[APP.index('private struct ChapterSettings'):]
        page = page[:page.index('private struct PictureLimitSettings')]
        self.assertIn('Toggle("Apply a typed time when you click or tab away", isOn: $applyOnFocusLoss)', page)
        self.assertRegex(page, r'Toggle\("Apply a typed time[^\n]*\n\s+\.help\(')
        self.assertIn('TypedValueSetting.applyOnFocusLossKey', page)


@unittest.skipUnless(SWIFTC, 'swiftc is not installed')
class TypedValueRule(unittest.TestCase):
    def test_rule_runs(self):
        match = re.search(r'^enum TypedValueSetting \{.*?^\}\n', EDITOR, re.S | re.M)
        self.assertIsNotNone(match)
        main = '''
let S = TypedValueSetting.self
func check(_ ok: Bool, _ what: String) { if !ok { print("FAIL " + what); exit(1) } }
check(S.applyOnFocusLossDefault, "default is on")
check(S.onFocusLoss(typed: "1:00", stored: "1:00", setting: true) == .nothing, "same text, on")
check(S.onFocusLoss(typed: "1:00", stored: "1:00", setting: false) == .nothing, "same text, off")
check(S.onFocusLoss(typed: "2:00", stored: "1:00", setting: true) == .apply, "changed, on applies")
check(S.onFocusLoss(typed: "2:00", stored: "1:00", setting: false) == .revert, "changed, off reverts")
print("OK 5")
'''
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'main.swift'
            source.write_text('import Foundation\n' + match.group(0) + main, encoding='utf-8')
            binary = Path(tmp) / 'rule'
            built = subprocess.run([SWIFTC, '-module-cache-path', str(Path(tmp) / 'cache'), str(source), '-o', str(binary)],
                                   capture_output=True, text=True)
            self.assertEqual(built.returncode, 0, built.stderr)
            ran = subprocess.run([str(binary)], capture_output=True, text=True)
            self.assertEqual(ran.stdout.strip(), 'OK 5', ran.stdout + ran.stderr)


if __name__ == '__main__':
    unittest.main()
