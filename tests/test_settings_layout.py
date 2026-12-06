# The Settings window is one size for every section and its pages fit it (D-180).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""tests/settings_layout_check.swift is built with src/SettingsLayout.swift as main.swift. It hosts the real Settings shell
(the sidebar and the page frame) in windows that are never ordered front, once per section, with a short page and with a
page far taller than the window, and checks that the window asks for the same size every time. It also asks a page of the
hardest controls (long toggle and picker labels, a long note) how much width it needs at the opening width and at the
smallest width, and fails if it needs more than the page has. The pages of the app itself are private views in the app's
file and cannot be hosted here, so the source checks below hold them to the same pattern: every section is built on
SettingsPage, none sets its own width, and the window is never given a different size per tab.

Set MEEDYA_LAYOUT_PICTURES to an existing folder to also save a picture of each window. Nothing was dragged or clicked.
HOME and TMPDIR must be scratch folders when this runs. Skipped without swiftc."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import preference_guard

SRC = ROOT / 'src'
SWIFTC = shutil.which('swiftc')
ARCH = subprocess.run(['/usr/bin/uname', '-m'], capture_output=True, text=True).stdout.strip()
APP = (SRC / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
LAYOUT = (SRC / 'SettingsLayout.swift').read_text(encoding='utf-8')
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')


class SourceRules(unittest.TestCase):
    def test_the_check_never_brings_a_window_forward(self):
        text = (ROOT / 'tests' / 'settings_layout_check.swift').read_text(encoding='utf-8')
        for forbidden in ('orderFront', 'makeKeyAndOrderFront', 'orderFrontRegardless', '.activate(ignoringOtherApps', 'runModal'):
            self.assertNotIn(forbidden, text)
        self.assertIn('setActivationPolicy(.prohibited)', text)

    def test_every_section_has_a_page_built_on_the_shared_page(self):
        names = re.findall(r'\b(\w+)\b', LAYOUT[LAYOUT.index('case general'):LAYOUT.index('var id')])[1:]
        self.assertEqual(len(names), 11, names)
        scene = APP[APP.index('        Settings {'):]
        for name in names:
            self.assertIn(f'case .{name}:', scene, name)
            self.assertEqual(len(re.findall(rf'SettingsSection\.{name}\.title', APP + (SRC / 'OutputNameViews.swift').read_text(encoding='utf-8')
                                            + (SRC / 'CatalogSettings.swift').read_text(encoding='utf-8'))), 1, name)

    def test_no_page_sets_its_own_width_or_uses_a_tab_bar(self):
        settings = APP[APP.index('/// Lets the user set the starting subtitle'):APP.index('private let appTitle')]
        for forbidden in ('.frame(width:', '.padding(20)', '.tabItem', 'TabView'):
            self.assertNotIn(forbidden, settings)
            self.assertNotIn(forbidden, APP[APP.index('        Settings {'):])
        for name in ('OutputNameViews.swift', 'CatalogSettings.swift'):
            text = (SRC / name).read_text(encoding='utf-8')
            self.assertNotIn('.frame(width: 420', text)
            self.assertNotIn('.frame(width: 520', text)

    def test_the_window_has_one_size_and_the_new_file_is_built(self):
        self.assertIn('idealWidth: SettingsLayout.width', LAYOUT)
        self.assertIn('idealHeight: SettingsLayout.height', LAYOUT)
        self.assertIn('.resizableSheet(minWidth: SettingsLayout.minimumWidth', LAYOUT)
        self.assertIn('.windowResizability(.contentMinSize)', APP)
        self.assertNotIn('.windowResizability(.contentSize)', APP)
        self.assertIn('"$sources/SettingsLayout.swift"', BUILD)
        self.assertIn('GuideButton(topic: "Settings")', APP)

    def test_long_explanations_are_kept_behind_an_information_button(self):
        self.assertIn('detail: "While a join, remux, export, save', APP)
        self.assertIn('.popover(isPresented: $showing', LAYOUT)
        self.assertIn('More about this setting', LAYOUT)


@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class RealShell(unittest.TestCase):
    def test_the_window_is_the_same_size_for_every_section_and_pages_fit(self):
        with tempfile.TemporaryDirectory() as holder:
            root = Path(holder).resolve()
            (root / 'main.swift').write_text((ROOT / 'tests' / 'settings_layout_check.swift').read_text(encoding='utf-8'),
                                             encoding='utf-8')
            program = root / 'settings-layout-check'
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-swift-version', '5', '-suppress-warnings', '-target', f'{ARCH}-apple-macos13.0',
                 '-module-cache-path', str(root / 'cache'), str(SRC / 'SettingsLayout.swift'), str(SRC / 'ResizableSheet.swift'),
                 str(SRC / 'SettingsStore.swift'), str(root / 'main.swift'),
                 '-o', str(program)], capture_output=True, text=True, timeout=900)
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            command = [str(program)]
            pictures = os.environ.get('MEEDYA_LAYOUT_PICTURES')
            if pictures:
                command.append(pictures)
            done = preference_guard.run(self, command, timeout=400)
            sys.stderr.write(''.join(line + '\n' for line in done.stdout.splitlines() if line.startswith('MEASURED')))
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr[-3000:])
            self.assertEqual(done.stdout.strip().splitlines()[-1], 'PASSED', done.stdout)


if __name__ == '__main__':
    unittest.main()
