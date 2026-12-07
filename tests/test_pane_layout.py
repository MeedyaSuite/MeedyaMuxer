# The chapter editor's own split view: the sizing rules, run with no window (D-139).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""tests/pane_layout_check.swift is built with src/PaneSplit.swift and run; its settings are a dictionary in memory, and
tests/preference_guard.py checks that nothing appeared in the real ~/Library/Preferences. The views themselves are
measured by tests/test_player_layout.py. HOME and TMPDIR must be scratch folders when this runs."""
# Path builds file locations; used below to find the repo, src folder and temp files.
from pathlib import Path
# re is imported but this module never calls it (NOTE: unused import).
import re
# shutil.which finds swiftc on PATH so the Swift tests can be skipped when it is missing.
import shutil
# subprocess runs uname, swiftc and the compiled check program.
import subprocess
# sys.path is edited below so the shared helper module can be imported.
import sys
# tempfile gives the Swift build a throw-away folder that is removed afterwards.
import tempfile
# unittest is the test framework these classes extend.
import unittest

# Make the tests folder importable so 'preference_guard' (which proves the real preferences were not touched) loads.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# preference_guard wraps a program run and fails if anything appeared in ~/Library/Preferences.
import preference_guard

# Repository root: this file is in tests/, so parents[1] is one level up.
ROOT = Path(__file__).resolve().parents[1]
# Folder holding the app's Swift and Python sources.
SRC = ROOT / 'src'
# Full path of swiftc, or None when no Swift compiler is installed (used by skipUnless below).
SWIFTC = shutil.which('swiftc')
# Text of BuildApp.command, which lists the Swift files compiled into the app; the Source tests search it.
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
# CPU architecture name (arm64 or x86_64) so the Swift target triple matches this machine.
ARCH = subprocess.run(['/usr/bin/uname', '-m'], capture_output=True, text=True).stdout.strip()


# Source-text tests: they read BuildApp.command and PaneSplit.swift and pin that the split view is compiled in and has
# its drag, reset and VoiceOver features. They protect D-139 from a silent loss of those features, because the
# window itself is never launched in a test.
class Source(unittest.TestCase):
    # Scenario: find the compile line for the app. A failure means PaneSplit.swift or SettingsStore.swift was dropped from
    # the app build, so the split view would not link.
    def test_the_split_view_is_built_with_the_app(self):
        # Pick the one line of BuildApp.command that compiles the app (it names the app's main file and has an -o output flag).
        line = next(line for line in BUILD.splitlines() if 'MacRemuxHelperApp.swift' in line and '-o' in line)
        # Both files must be on that line: the split view and the settings store that remembers divider positions.
        for name in ('PaneSplit.swift', 'SettingsStore.swift'):
            # The file is listed as a quoted "$sources/..." path in the build script; absence means it is not built into the app.
            self.assertIn(f'"$sources/{name}"', line)

    # Scenario: read PaneSplit.swift and require each interaction feature by name. A failure means a divider lost dragging,
    # double-click reset, resize cursors or its VoiceOver label/value/adjust action.
    def test_a_divider_can_be_dragged_reset_and_used_with_voiceover(self):
        # Whole text of the Swift source, searched as plain strings (not parsed).
        text = (SRC / 'PaneSplit.swift').read_text(encoding='utf-8')
        # Features required: dragging, global coordinates, double-click reset, the two resize cursors, and the VoiceOver label,
        # value and adjustable action.
        for needed in ('DragGesture', 'coordinateSpace: .global', 'onTapGesture(count: 2', 'resizeLeftRight', 'resizeUpDown',
                       'accessibilityLabel(label)', 'accessibilityValue(', 'accessibilityAdjustableAction'):
            # Each required token must appear somewhere in the file.
            self.assertIn(needed, text)
        # A divider must not be focusable: it would steal the arrow keys from the list or the player.
        self.assertNotIn('.focusable', text)  # a divider never takes the arrow keys from the list or the player


# Rules test: builds the Swift sizing rules with tests/pane_layout_check.swift and runs it with no window. It protects
# the pure sizing arithmetic (minimum widths, saved positions, reset) of D-139. Skipped when swiftc is absent.
@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class Rules(unittest.TestCase):
    # Scenario: compile and run the Swift check. A failure means the split-view rules are wrong or fail to compile.
    def test_the_rules_hold(self):
        # Build inside a throw-away folder so no build product is left in the repo.
        with tempfile.TemporaryDirectory() as folder:
            # Where the compiled check program will be written.
            program = Path(folder, 'pane-layout-check')
            # Compile the split view, an in-memory settings stand-in and the check main file into one program (15 minute cap).
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
                 '-target', f'{ARCH}-apple-macos13.0', '-module-cache-path', str(Path(folder, 'cache')),
                 str(SRC / 'PaneSplit.swift'), str(SRC / 'SettingsStore.swift'), str(ROOT / 'tests' / 'memory_settings.swift'),
                 str(ROOT / 'tests' / 'pane_layout_check.swift'), '-o', str(program)],
                capture_output=True, text=True, timeout=900)
            # A non-zero exit means swiftc failed; the last 3000 characters of its error are shown.
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            # Run the program through the guard, which also fails if real preferences were written (2 minute cap).
            ran = preference_guard.run(self, [program], timeout=120)
            # The check program exits non-zero when any of its rules fail; its output explains which.
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
            # The program prints DONE only when it ran to its end, so a crash that exits 0 cannot pass.
            self.assertIn('DONE', ran.stdout)


# Run the tests when the file is executed directly.
if __name__ == '__main__':
    # unittest.main finds and runs the classes above.
    unittest.main()
