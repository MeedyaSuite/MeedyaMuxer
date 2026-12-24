# The Remuxing tab is three parts that never overlap or clip, and every tab keeps its controls reachable (D-185).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""tests/main_window_layout_check.swift is built with src/apple/MainWindowLayout.swift, PaneSplit.swift and the settings store.
It hosts the real three-part column (Input Files, Batch Defaults, the bottom block with the Run Log) in windows that are
never ordered front, with stand-in rows as tall as a real row, and with 1, 5 and 50 files at 520 and 450 points high.
It checks that a whole row is visible, that the parts do not overlap or run out of the column, that Batch Defaults gets
every remaining point, and that a remembered size is kept but never leaves another part below its minimum. The app's
own views are private to its file, so the source checks below hold the Remuxing tab and the other tabs to the pattern.
HOME and TMPDIR must be scratch folders when this runs. Skipped without swiftc."""
# Path: object-style file paths that work from any current folder.
from pathlib import Path
# re: regular expressions, used to read the window's minimum height from the source.
import re
# shutil.which finds swiftc on PATH; None means the compiled test is skipped.
import shutil
# subprocess: runs uname and the Swift compiler.
import subprocess
# sys: edits the import search path and writes to the error stream.
import sys
# tempfile: scratch folder for the compiled check program.
import tempfile
# unittest: the standard test framework.
import unittest

# Repository root: this file is in tests/, so two levels up from the file is the project folder.
ROOT = Path(__file__).resolve().parents[1]
# Put tests/ on the path for the shared helper preference_guard.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Test helper that runs a program while guarding the owner's real preferences.
import preference_guard
from swift_source import app_source

# Folder holding the app's Swift and Python sources.
SRC = ROOT / 'src'
# Full path to swiftc, or None when no Swift compiler is installed.
SWIFTC = shutil.which('swiftc')
# CPU architecture name (arm64 or x86_64) used as the compile target.
ARCH = subprocess.run(['/usr/bin/uname', '-m'], capture_output=True, text=True).stdout.strip()
# Text of the main app source; its views are private, so tests read it as text.
APP = app_source()
# Text of the build script, to confirm the layout file is in the compile list.
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')


# Protects the layout rules by reading source text, since the app's own views cannot be built in a test. A failure
# means a tab went back to guessed heights, lost a label, or can clip its controls in a small window (D-185).
class SourceRules(unittest.TestCase):
    # Scenario: read the Swift check program. A failure means the check could put a window in front of the owner.
    def test_the_check_never_brings_a_window_forward(self):
        # Source text of the compiled check.
        text = (ROOT / 'tests' / 'main_window_layout_check.swift').read_text(encoding='utf-8')
        # Calls that would show a window, steal focus or open a modal dialog.
        for forbidden in ('orderFront', 'makeKeyAndOrderFront', 'orderFrontRegardless', '.activate(ignoringOtherApps', 'runModal'):
            # None may appear.
            self.assertNotIn(forbidden, text)
        # The program must run as a background-only app.
        self.assertIn('setActivationPolicy(.prohibited)', text)

    # Scenario: read the app source and build script. A failure means the Remuxing tab uses a guessed fixed height
    # again, or the measured-column file is not built into the app.
    def test_the_remuxing_tab_uses_the_measured_column_not_a_guessed_height(self):
        # The layout file must be in the compile list.
        self.assertIn('"$apple_src/MainWindowLayout.swift"', BUILD)
        # The three-part column must be used.
        self.assertIn('ThreePartColumn(', APP)
        # The old guessed file-list height must be gone.
        self.assertNotIn('fileListHeight', APP)
        # The old guessed log height must be gone.
        self.assertNotIn('workflow.logHeight', APP)
        # The old guessed destination height must be gone.
        self.assertNotIn('destinationHeight', APP)
        # The first row is measured, so the list knows how tall a real row is.
        self.assertIn('.measured(\\.firstRow, if: source == workflow.sources.first)', APP)

    # Scenario: look for the visible labels in the sources. A failure means a heading or button people (and VoiceOver
    # users) rely on was renamed or removed.
    def test_the_labels_are_kept(self):
        # Each is a label that must still exist somewhere in the app or the layout file.
        for label in ('"Files to add"', 'Text("Input Files · ', 'Text("Batch Defaults").font(.headline)',
                      '"New Job Destination"', 'primaryWorkflowButton(Button(workflow.remuxAllNowLabel', '"Run Log"'):
            # Search the two files together; the label is the failure message.
            self.assertIn(label, APP + (SRC / 'apple' / 'MainWindowLayout.swift').read_text(encoding='utf-8'), label)
        # The log's resize handle keeps its spoken label.
        self.assertIn('label: "Run Log height"', (SRC / 'apple' / 'MainWindowLayout.swift').read_text(encoding='utf-8'))
        # The file list's resize handle keeps its spoken label.
        self.assertIn('label: "Input Files height"', (SRC / 'apple' / 'MainWindowLayout.swift').read_text(encoding='utf-8'))

    # Scenario: check how the other tabs are wrapped. A failure means a tab can clip its controls in a short window
    # instead of scrolling.
    def test_the_other_tabs_scroll_instead_of_clipping(self):
        # The content views of the Joining, Properties and Metadata-file tabs.
        for name in ('joiningContent', 'propertiesContent', 'metadataFileContent'):
            # Each must sit inside ScrollsWhenCramped with some minimum height (raw f-string; braces are doubled).
            self.assertRegex(APP, rf'ScrollsWhenCramped\(minimumHeight: \d+\) \{{ {name} \}}')
        # The generic content tab uses a 460 point minimum.
        self.assertIn('ScrollsWhenCramped(minimumHeight: 460) { content }', APP)
        # A list keeps a 120 point minimum so Delete still works on it.
        self.assertIn('.frame(minHeight: 120)\n            .onDeleteCommand', APP)

    # Scenario: read the window's declared minimum height. A failure means the window can be made shorter than the
    # three parts need.
    def test_the_window_is_tall_enough_for_the_three_parts(self):
        # Capture the minHeight number from the window's frame declaration.
        minimum = int(re.search(r'\.frame\(minWidth: 580, minHeight: (\d+)', APP).group(1))
        # It must be at least 600 points.
        self.assertGreaterEqual(minimum, 600)

    # Scenario: read the queue's source. A failure means waiting jobs are clipped in a small fixed box again, or the
    # tab no longer shows how many jobs are waiting.
    def test_waiting_jobs_are_not_in_a_fixed_height_box_and_the_tab_shows_the_count(self):
        # D-231 (#387): four waiting jobs showed as two rows in a 66 point box; the list now takes all its rows.
        self.assertIn('pendingQueue(expanded: true)', APP)
        # The old call without the expanded flag must not return.
        self.assertNotIn('            pendingQueue()\n', APP)
        # The tab title shows the number of waiting jobs.
        self.assertIn('Queue (\\(workflow.pendingJobs.count))', APP)
        # D-527: the Queue tab holds its jobs in one scrolling list.
        self.assertIn('pendingQueue(expanded: true, inList: true)', APP)


# Protects the real layout maths: compiles the layout code and runs it against hidden windows. Skipped without
# swiftc. A failure means parts overlap, clip or leave Batch Defaults short of space.
@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class RealColumn(unittest.TestCase):
    # Scenario: compile and run the check at 1, 5 and 50 files. A failure means the build broke or a measured layout
    # rule was violated (the program prints the details).
    def test_the_three_parts_fit_at_one_five_and_fifty_files(self):
        # Scratch folder that deletes itself.
        with tempfile.TemporaryDirectory() as holder:
            # Resolved path, symlinks removed.
            root = Path(holder).resolve()
            # Copy the check source to main.swift, the entry file name swiftc expects.
            (root / 'main.swift').write_text((ROOT / 'tests' / 'main_window_layout_check.swift').read_text(encoding='utf-8'),
                                             encoding='utf-8')
            # Where the compiled program goes.
            program = root / 'main-window-layout-check'
            # Compile the layout file, the split-pane file, the settings store and a stand-in settings file (900 s cap).
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-swift-version', '5', '-suppress-warnings', '-target', f'{ARCH}-apple-macos13.0',
                 '-module-cache-path', str(root / 'cache'), str(SRC / 'apple' / 'MainWindowLayout.swift'), str(SRC / 'apple' / 'PaneSplit.swift'),
                 str(SRC / 'apple' / 'SettingsStore.swift'), str(ROOT / 'tests' / 'memory_settings.swift'), str(root / 'main.swift'),
                 '-o', str(program)], capture_output=True, text=True, timeout=900)
            # The compile must succeed; the tail of the compiler output explains a failure.
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            # Run the program under the preference guard with a 400 second cap.
            done = preference_guard.run(self, [str(program)], timeout=400)
            # Forward the program's MEASURED lines to the test log so the sizes can be read afterwards.
            sys.stderr.write(''.join(line + '\n' for line in done.stdout.splitlines() if line.startswith('MEASURED')))
            # Exit code 0 means every layout rule held.
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr[-3000:])
            # The last line printed must be PASSED.
            self.assertEqual(done.stdout.strip().splitlines()[-1], 'PASSED', done.stdout)


# Run the tests when this file is executed directly.
if __name__ == '__main__':
    # Start the unittest runner.
    unittest.main()
