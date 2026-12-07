# The Remuxing tab is three parts that never overlap or clip, and every tab keeps its controls reachable (D-185).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""tests/main_window_layout_check.swift is built with src/MainWindowLayout.swift, PaneSplit.swift and the settings store.
It hosts the real three-part column (Input Files, Batch Defaults, the bottom block with the Run Log) in windows that are
never ordered front, with stand-in rows as tall as a real row, and with 1, 5 and 50 files at 520 and 450 points high.
It checks that a whole row is visible, that the parts do not overlap or run out of the column, that Batch Defaults gets
every remaining point, and that a remembered size is kept but never leaves another part below its minimum. The app's
own views are private to its file, so the source checks below hold the Remuxing tab and the other tabs to the pattern.
HOME and TMPDIR must be scratch folders when this runs. Skipped without swiftc."""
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
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')


class SourceRules(unittest.TestCase):
    def test_the_check_never_brings_a_window_forward(self):
        text = (ROOT / 'tests' / 'main_window_layout_check.swift').read_text(encoding='utf-8')
        for forbidden in ('orderFront', 'makeKeyAndOrderFront', 'orderFrontRegardless', '.activate(ignoringOtherApps', 'runModal'):
            self.assertNotIn(forbidden, text)
        self.assertIn('setActivationPolicy(.prohibited)', text)

    def test_the_remuxing_tab_uses_the_measured_column_not_a_guessed_height(self):
        self.assertIn('"$sources/MainWindowLayout.swift"', BUILD)
        self.assertIn('ThreePartColumn(', APP)
        self.assertNotIn('fileListHeight', APP)
        self.assertNotIn('workflow.logHeight', APP)
        self.assertNotIn('destinationHeight', APP)
        self.assertIn('.measured(\\.firstRow, if: source == workflow.sources.first)', APP)

    def test_the_labels_are_kept(self):
        for label in ('"Files to add"', 'Text("Input Files · ', 'Text("Batch Defaults").font(.headline)',
                      '"New Job Destination"', 'primaryWorkflowButton(Button("Remux Now"', '"Run Log"'):
            self.assertIn(label, APP + (SRC / 'MainWindowLayout.swift').read_text(encoding='utf-8'), label)
        self.assertIn('label: "Run Log height"', (SRC / 'MainWindowLayout.swift').read_text(encoding='utf-8'))
        self.assertIn('label: "Input Files height"', (SRC / 'MainWindowLayout.swift').read_text(encoding='utf-8'))

    def test_the_other_tabs_scroll_instead_of_clipping(self):
        for name in ('joiningContent', 'propertiesContent', 'metadataFileContent'):
            self.assertRegex(APP, rf'ScrollsWhenCramped\(minimumHeight: \d+\) \{{ {name} \}}')
        self.assertIn('ScrollsWhenCramped(minimumHeight: 460) { content }', APP)
        self.assertIn('.frame(minHeight: 120)\n            .onDeleteCommand', APP)

    def test_the_window_is_tall_enough_for_the_three_parts(self):
        minimum = int(re.search(r'\.frame\(minWidth: 580, minHeight: (\d+)', APP).group(1))
        self.assertGreaterEqual(minimum, 600)

    def test_waiting_jobs_are_not_in_a_fixed_height_box_and_the_tab_shows_the_count(self):
        # D-231 (#387): four waiting jobs showed as two rows in a 66 point box; the list now takes all its rows.
        self.assertIn('pendingQueue(expanded: true)', APP)
        self.assertNotIn('            pendingQueue()\n', APP)
        self.assertIn('Queue (\\(workflow.pendingJobs.count))', APP)


@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class RealColumn(unittest.TestCase):
    def test_the_three_parts_fit_at_one_five_and_fifty_files(self):
        with tempfile.TemporaryDirectory() as holder:
            root = Path(holder).resolve()
            (root / 'main.swift').write_text((ROOT / 'tests' / 'main_window_layout_check.swift').read_text(encoding='utf-8'),
                                             encoding='utf-8')
            program = root / 'main-window-layout-check'
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-swift-version', '5', '-suppress-warnings', '-target', f'{ARCH}-apple-macos13.0',
                 '-module-cache-path', str(root / 'cache'), str(SRC / 'MainWindowLayout.swift'), str(SRC / 'PaneSplit.swift'),
                 str(SRC / 'SettingsStore.swift'), str(ROOT / 'tests' / 'memory_settings.swift'), str(root / 'main.swift'),
                 '-o', str(program)], capture_output=True, text=True, timeout=900)
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            done = preference_guard.run(self, [str(program)], timeout=400)
            sys.stderr.write(''.join(line + '\n' for line in done.stdout.splitlines() if line.startswith('MEASURED')))
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr[-3000:])
            self.assertEqual(done.stdout.strip().splitlines()[-1], 'PASSED', done.stdout)


if __name__ == '__main__':
    unittest.main()
