# A typed time is applied on losing the keyboard, as well as on Return, by a setting that is on by default (D-237, #393).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Source-level checks of src/apple/ChapterEditor.swift and the Settings page in src/apple/MacRemuxHelperApp.swift, plus a real run of
the pure rule: the `TypedValueSetting` enum is cut out of the source, compiled with swiftc and run. Nothing was clicked and
the app was not launched. HOME and TMPDIR should be scratch folders. The run is skipped without swiftc."""
# Path builds file names.
from pathlib import Path
# Regular expressions find and test pieces of Swift source text.
import re
# shutil.which locates the swiftc compiler.
import shutil
# Compiles and runs the small Swift program.
import subprocess
# Makes a throwaway folder for the compiled program.
import tempfile
# The test framework.
import unittest

# The repository root.
ROOT = Path(__file__).resolve().parents[1]
# The chapter editor's Swift source as one string; the tests search it.
EDITOR = (ROOT / 'src' / 'apple' / 'ChapterEditor.swift').read_text(encoding='utf-8')
# The app's Swift source, which holds the Settings page.
APP = (ROOT / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
# Path of the Swift compiler or None; gates the compile-and-run test.
SWIFTC = shutil.which('swiftc')


# Helper: cuts the source of the ChapterTimeField view out of the editor file, from its
# declaration up to the next type, so assertions only look at that view. Raises ValueError
# (from str.index) if either marker has moved or been renamed.
def field_source():
    # Offset where the time field type begins.
    start = EDITOR.index('private struct ChapterTimeField')
    # Slice up to the next type, searching only after the start.
    return EDITOR[start:EDITOR.index('struct LanguageTagField', start)]


# Protects (D-237, #393): a typed chapter time is applied when the field loses keyboard
# focus as well as on Return, through one shared code path, and Escape restores the old
# value. These are pinned-text checks on the Swift source, so they fail when the code is
# rewritten even if it still works; nothing is run or clicked.
class TypedValueFocusSource(unittest.TestCase):
    # Scenario: the field's source must route Return and focus loss through one submit()
    # function, with only one call to commit(draft). A failure means a second copy of the commit
    # logic was added, which could make the two ways of finishing a typed time disagree.
    def test_return_and_focus_loss_share_one_path(self):
        # The field's source text.
        body = field_source()
        # The shared function exists.
        self.assertIn('private func submit()', body)
        # Return calls it.
        self.assertIn('.onSubmit { submit() }', body)
        # The focus-loss branch also uses submit().
        # The focus-loss branch applies through submit(), not through a second copy of the commit logic.
        # When the rule says apply, the field calls submit().
        self.assertIn('case .apply: submit()', body)
        # commit(draft) appears exactly once, inside submit().
        self.assertEqual(body.count('commit(draft)'), 1)

    # Scenario: pressing Escape must reset the typed text to the stored value and clear the
    # error flag. A failure means Escape stops undoing a half-typed time.
    def test_escape_restores_the_old_value(self):
        # The field has an exit-command handler that does exactly that.
        self.assertRegex(field_source(), r'\.onExitCommand \{ draft = text; bad = false \}')

    # Scenario: the 'apply on focus loss' setting defaults to true and the field reads it from
    # user defaults using that default. A failure means the feature turns off or ignores the setting.
    def test_setting_defaults_on_and_is_read_by_the_field(self):
        # The default constant is true.
        self.assertIn('static let applyOnFocusLossDefault = true', EDITOR)
        # The field's @AppStorage property uses the setting key with that default on the same line.
        self.assertRegex(field_source(), r'@AppStorage\(TypedValueSetting\.applyOnFocusLossKey\)[^\n]*applyOnFocusLossDefault')

    # Scenario: each time field has an id tied to its chapter and runs code on disappearing, so
    # a typed value is applied to the chapter it was typed for when the row scrolls away or
    # changes. A failure risks a pending edit landing on the wrong chapter.
    def test_pending_edit_is_kept_with_its_own_chapter(self):
        # Source from the first Start field's use onward.
        body = EDITOR[EDITOR.index('ChapterTimeField(title: usesFrames ? "Start'):]
        # Start fields have an id beginning start-.
        self.assertIn('.id("start-', body)
        # End fields have an id beginning end-.
        self.assertIn('.id("end-', body)
        # The field handles being removed from view.
        self.assertIn('.onDisappear', field_source())

    # Scenario: the Chapters settings page offers the checkbox, with a tooltip (.help), wired to
    # the same key. A failure means users cannot turn the behaviour off or do not know what it does.
    def test_settings_page_has_the_checkbox_with_a_tooltip(self):
        # Start at the chapter settings page type.
        page = APP[APP.index('private struct ChapterSettings'):]
        # Stop where the next settings page starts.
        page = page[:page.index('private struct PictureLimitSettings')]
        # The checkbox with its exact wording, bound to the stored value.
        self.assertIn('Toggle("Apply a typed time when you click or tab away", isOn: $applyOnFocusLoss)', page)
        # The line after the toggle starts a .help( tooltip.
        self.assertRegex(page, r'Toggle\("Apply a typed time[^\n]*\n\s+\.help\(')
        # The page stores the choice under the shared key.
        self.assertIn('TypedValueSetting.applyOnFocusLossKey', page)


# Protects: the pure rule TypedValueSetting.onFocusLoss really behaves as designed, by
# compiling and running it. A failure means the rule's decisions are wrong (not just its
# text). Skipped without the Swift compiler.
@unittest.skipUnless(SWIFTC, 'swiftc is not installed')
class TypedValueRule(unittest.TestCase):
    # Scenario: cut the TypedValueSetting enum out of ChapterEditor.swift, add a tiny main
    # program with five checks, compile with swiftc and run it. Expected: same text gives nothing
    # to do (setting on or off), changed text applies when the setting is on and reverts when off,
    # and the default is on. The program prints 'OK 5' only if all five hold.
    def test_rule_runs(self):
        # Find the enum from its line start to the first closing brace at line start (non-greedy; re.S lets . cross lines, re.M makes ^ match each line).
        match = re.search(r'^enum TypedValueSetting \{.*?^\}\n', EDITOR, re.S | re.M)
        # The enum must exist in the source at that shape.
        self.assertIsNotNone(match)
        # The Swift program text that exercises the enum (kept in a string, so no comments are placed inside it):
        # it defines check(), which prints FAIL and exits 1 on a false condition, and five calls to it.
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
        # Build in a throwaway folder.
        with tempfile.TemporaryDirectory() as tmp:
            # Path of the generated Swift file.
            source = Path(tmp) / 'main.swift'
            # Write Foundation import, the extracted enum and the test program into one file.
            source.write_text('import Foundation\n' + match.group(0) + main, encoding='utf-8')
            # Where the executable goes.
            binary = Path(tmp) / 'rule'
            # Compile with a module cache inside the temp folder (keeps HOME clean) to the binary path.
            built = subprocess.run([SWIFTC, '-module-cache-path', str(Path(tmp) / 'cache'), str(source), '-o', str(binary)],
                                   # Capture compiler output as text.
                                   capture_output=True, text=True)
            # Compilation must succeed; show errors otherwise.
            self.assertEqual(built.returncode, 0, built.stderr)
            # Run the program.
            ran = subprocess.run([str(binary)], capture_output=True, text=True)
            # All five checks passed.
            self.assertEqual(ran.stdout.strip(), 'OK 5', ran.stdout + ran.stderr)


# Allows running this file directly.
if __name__ == '__main__':
    unittest.main()
