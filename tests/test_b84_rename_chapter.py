# Renaming a chapter from the chapter list (build 84, package P16).
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html
"""Source-rule tests (the Swift files are read as text). The Swift behaviour itself (only the main name changes, other
languages untouched, one Undo and Redo, a locked list refuses, empty and spaced text kept as the name boxes keep it) is
tested in tests/chapter_session_check.swift, mode `rename`, run by tests/test_chapter_editor_session.py. Nothing here
opens the app."""
# Path builds file paths.
from pathlib import Path
# unittest is the test framework.
import unittest
from srclayout import src_folder  # which src/ folder holds a file name (D-440)

# The repository root.
ROOT = Path(__file__).resolve().parents[1]


# Reads one source file as text.
def source(name):
    # UTF-8 text of src/<name>.
    return (ROOT / 'src' / src_folder(name) / name).read_text(encoding='utf-8')


# Protects P16: the list rename goes through one pure rule and the session's single change path, and every way in exists.
class RenameWiring(unittest.TestCase):
    # Scenario: read the session. A failure means a rename may take more than one Undo step or skip the lock check.
    def test_the_session_renames_in_one_change_with_the_pure_rule(self):
        # The session source.
        text = source('ChapterEditor.swift')
        # The rename function's body, up to the next function.
        start = text.index('func rename(_ path: ChapterPath, to text: String)')
        body = text[start:text.index('func beginRename', start)]
        # One change call is one Undo step.
        self.assertEqual(body.count('change('), 1)
        # The pure rule is used, and a locked or read-only row is refused.
        self.assertIn('ChapterListRules.renamed(', body)
        self.assertIn('!locked', body)
        self.assertIn('document.isEditable(path)', body)
        # The rule itself exists in the model.
        self.assertIn('static func renamed(_ names: [ChapterName], to text: String, newLanguage: String = "und") -> [ChapterName]', source('ChapterModel.swift'))

    # Scenario: read the views. A failure means a way into the rename (double-click, menu item, in-place box) was lost.
    def test_double_click_menu_and_box_exist(self):
        # The editor source.
        text = source('ChapterEditor.swift')
        # Double-click on the name starts it.
        self.assertIn('.simultaneousGesture(TapGesture(count: 2).onEnded { session.beginRename(path) })', text)
        # VoiceOver can rename too (#542 item 6).
        self.assertIn('.accessibilityAction(named: "Rename") { session.beginRename(path) }', text)
        # The Rename item is in the shared menu content (right-click and Edit menu).
        self.assertIn('Button("Rename") { if let path { session.beginRename(path) } }', text)
        # The box commits on Return and on losing the keyboard, and Escape cancels.
        self.assertIn('.onSubmit { commit() }', text)
        self.assertIn('.onExitCommand { session.renaming = nil }', text)

    # Scenario: read the guide. A failure means the guide no longer says how to rename.
    def test_the_guide_says_how_to_rename(self):
        # The user guide text.
        guide = (ROOT / 'docs' / 'USER_GUIDE.md').read_text(encoding='utf-8')
        # Both ways in are described.
        self.assertIn('### Renaming a chapter', guide)
        self.assertIn('Double-click', guide)
        self.assertIn('**Rename**', guide)


# Run the tests when the file is started directly.
if __name__ == '__main__':
    # unittest.main discovers and runs the classes above.
    unittest.main()
