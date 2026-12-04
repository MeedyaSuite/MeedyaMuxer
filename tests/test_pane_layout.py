# The chapter editor's own split view: the sizing rules, run with no window (D-139).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""tests/pane_layout_check.swift is built with src/PaneSplit.swift and run; its settings are a dictionary in memory, and
tests/preference_guard.py checks that nothing appeared in the real ~/Library/Preferences. The views themselves are
measured by tests/test_player_layout.py. HOME and TMPDIR must be scratch folders when this runs."""
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import preference_guard

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'src'
SWIFTC = shutil.which('swiftc')
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
ARCH = subprocess.run(['/usr/bin/uname', '-m'], capture_output=True, text=True).stdout.strip()


class Source(unittest.TestCase):
    def test_the_split_view_is_built_with_the_app(self):
        line = next(line for line in BUILD.splitlines() if 'MacRemuxHelperApp.swift' in line and '-o' in line)
        for name in ('PaneSplit.swift', 'SettingsStore.swift'):
            self.assertIn(f'"$sources/{name}"', line)

    def test_a_divider_can_be_dragged_reset_and_used_with_voiceover(self):
        text = (SRC / 'PaneSplit.swift').read_text(encoding='utf-8')
        for needed in ('DragGesture', 'coordinateSpace: .global', 'onTapGesture(count: 2', 'resizeLeftRight', 'resizeUpDown',
                       'accessibilityLabel(label)', 'accessibilityValue(', 'accessibilityAdjustableAction'):
            self.assertIn(needed, text)
        self.assertNotIn('.focusable', text)  # a divider never takes the arrow keys from the list or the player


@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class Rules(unittest.TestCase):
    def test_the_rules_hold(self):
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder, 'pane-layout-check')
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
                 '-target', f'{ARCH}-apple-macos13.0', '-module-cache-path', str(Path(folder, 'cache')),
                 str(SRC / 'PaneSplit.swift'), str(SRC / 'SettingsStore.swift'), str(ROOT / 'tests' / 'memory_settings.swift'),
                 str(ROOT / 'tests' / 'pane_layout_check.swift'), '-o', str(program)],
                capture_output=True, text=True, timeout=900)
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            ran = preference_guard.run(self, [program], timeout=120)
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
            self.assertIn('DONE', ran.stdout)


if __name__ == '__main__':
    unittest.main()
