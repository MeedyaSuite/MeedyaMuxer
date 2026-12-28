# The Input Files rows: a "..." menu, buttons that fold into it when the row is narrow, and rows that can be selected (D-533).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Run with: PYTHONPATH=src/engine:src/apple:tests /usr/bin/python3 -m unittest test_input_rows

tests/input_row_layout_check.swift is built with src/apple/InputRowParts.swift and hosts the real folding row in windows that are never
ordered front, at 900, 580, 450 and 300 points wide, with a short and a very long name. The app's own row view is private to its file,
so the source checks below hold the real row, the menu, the selection and the keys to the pattern. Skipped without swiftc."""
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import preference_guard
from swift_source import app_source

SRC = ROOT / 'src'
SWIFTC = shutil.which('swiftc')
ARCH = subprocess.run(['/usr/bin/uname', '-m'], capture_output=True, text=True).stdout.strip()
APP = app_source()
ROW = (SRC / 'apple' / 'InputFileRow.swift').read_text(encoding='utf-8')
PARTS = (SRC / 'apple' / 'InputRowParts.swift').read_text(encoding='utf-8')
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
GUIDE = (ROOT / 'docs' / 'USER_GUIDE.md').read_text(encoding='utf-8')


class SourceRules(unittest.TestCase):
    """The row, its menu and the keys, read as text."""

    def test_the_check_never_brings_a_window_forward(self):
        # Scenario: the compiled check must not show a window or steal focus.
        text = (ROOT / 'tests' / 'input_row_layout_check.swift').read_text(encoding='utf-8')
        for forbidden in ('orderFront', 'makeKeyAndOrderFront', 'orderFrontRegardless', '.activate(ignoringOtherApps', 'runModal'):
            self.assertNotIn(forbidden, text)
        self.assertIn('setActivationPolicy(.prohibited)', text)

    def test_the_new_file_is_built_into_the_app(self):
        # Scenario: a file missing from the compile list would break the build.
        line = next(line for line in BUILD.splitlines() if 'MacRemuxHelperApp.swift' in line and '-o' in line)
        self.assertIn('"$apple_src/InputRowParts.swift"', line)

    def test_every_row_has_a_menu_with_the_right_click_actions(self):
        # Scenario: Show Properties, View Metadata and Show in Finder are on a "..." menu, and the menu holds the buttons' actions when folded.
        self.assertIn('func inputRowMenu(', ROW)
        menu = ROW[ROW.index('func inputRowMenu('):ROW.index('/// The badge of one row')]
        self.assertIn('Menu {', menu)
        self.assertIn('fileMenu(source)', menu)
        for action in ('Edit Options…', 'Queue This File', 'Remove from List'):
            self.assertIn(f'Button("{action}")', menu)
        # The menu button is named for VoiceOver.
        self.assertIn('.accessibilityLabel("More actions for', menu)
        # The right-click menu lists Show Properties, View Metadata and Show in Finder.
        right_click = APP[APP.index('func fileMenu('):]
        for action in ('Show Properties', 'View Metadata', 'Show in Finder'):
            self.assertIn(f'Button("{action}")', right_click[:6000])

    def test_the_row_folds_with_a_view_that_fits(self):
        # Scenario: the buttons fold into the menu when narrow, by ViewThatFits and not by a guessed width.
        self.assertIn('ViewThatFits(in: .horizontal)', PARTS)
        self.assertIn('FoldingRow(', ROW)
        self.assertNotIn('GeometryReader', PARTS)

    def test_rows_select_and_keys_use_macos_13_commands(self):
        # Scenario: click selects; arrow keys and Delete use onMoveCommand / onDeleteCommand, never onKeyPress (macOS 14 only).
        self.assertIn('SelectableRow(', ROW)
        for needed in ('.onTapGesture', '.onDeleteCommand', '.onMoveCommand', '.focusable()'):
            self.assertIn(needed, PARTS)
        for source in (PARTS, ROW, APP):
            self.assertNotIn('.onKeyPress', source)
        # Delete is a command that reaches the row only when the row has the focus, and the removal also refuses while a field is edited.
        remove = APP[APP.index('func removeSelectedSource()'):]
        self.assertLess(remove.index('firstResponder is NSText'), remove.index('removeSource(source)'))

    def test_command_i_shows_the_properties_of_the_selected_row(self):
        # Scenario: Command-I is a menu item that shows the Properties of the selected row; Edit Options stays on the row button and the menu.
        self.assertRegex(APP, r'Button\("Show Properties for Selected File"\)[\s\S]{0,200}\.keyboardShortcut\("i"\)')
        self.assertIn('func showProperties(of source: URL)', APP)
        self.assertIn('Button("Edit Options…") { workflow.openEditor(for: source) }', ROW)

    def test_a_removed_row_is_not_left_selected(self):
        # Scenario: removing a row clears the selection when it was the selected one.
        removal = APP[APP.index('private func removeSources('):]
        self.assertIn('selectedSource = nil', removal[:800])

    def test_the_guide_names_the_menu_and_the_keys(self):
        # Scenario: the guide describes the menu, the narrow fold, the selection and the keys.
        for text in ('"..." menu', 'folds', 'Delete', 'Command-I', 'arrow keys'):
            self.assertIn(text, GUIDE)


@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class RealLayout(unittest.TestCase):
    """The folding row measured in hidden windows at narrow and wide widths."""

    def test_the_row_folds_when_narrow_and_not_when_wide(self):
        # Scenario: 900 wide shows the buttons (even with a very long name); 580, 450 and 300 show only the menu; nothing runs past the width.
        with tempfile.TemporaryDirectory() as holder:
            root = Path(holder).resolve()
            (root / 'main.swift').write_text((ROOT / 'tests' / 'input_row_layout_check.swift').read_text(encoding='utf-8'), encoding='utf-8')
            program = root / 'input-row-layout-check'
            built = subprocess.run(['/usr/bin/xcrun', 'swiftc', '-swift-version', '5', '-suppress-warnings', '-target', f'{ARCH}-apple-macos13.0',
                                    '-module-cache-path', str(root / 'cache'), str(SRC / 'apple' / 'InputRowParts.swift'), str(root / 'main.swift'),
                                    '-o', str(program)], capture_output=True, text=True, timeout=900)
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            done = preference_guard.run(self, [str(program)], timeout=300)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr[-3000:])
            self.assertEqual(done.stdout.strip().splitlines()[-1], 'PASSED', done.stdout)


if __name__ == '__main__':
    unittest.main()
