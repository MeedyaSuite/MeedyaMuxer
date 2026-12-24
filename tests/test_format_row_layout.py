# The output-format row of the option panels stays one tidy line while a file is being read and when it is ready (issue #709).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""tests/format_row_layout_check.swift is built with src/apple/OptionColumns.swift and hosts the real FormatRow and TwoColumnOptions
in windows that are never shown: reading state (video formats only), ready state, and every format at 560 and 760 points wide.
It checks the row is one line with no gap above, the picker stays inside the panel, and the right column is never squeezed to a sliver.
The source checks hold the panels to the fix: they use FormatRow and TwoColumnOptions, and the reading state offers video formats only.
HOME and TMPDIR must be scratch folders when this runs. Skipped without swiftc."""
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


# The panels use the fixed row and frame; nothing fixes the picker's size any more.
class FixSource(unittest.TestCase):
    # Scenario: the panels use FormatRow and TwoColumnOptions, and the file is in the build list. A failure means the old
    # fixed-size picker could come back.
    def test_the_panels_use_the_format_row_and_the_two_column_frame(self):
        app = app_source()
        self.assertIn('FormatRow(formats:', app)
        self.assertIn('TwoColumnOptions(left:', app)
        columns = (SRC / 'apple' / 'OptionColumns.swift').read_text(encoding='utf-8')
        self.assertNotIn('.fixedSize()\n            // Tooltip: only formats', app)
        self.assertNotIn('.pickerStyle(.segmented)\n            .fixedSize()', columns)
        self.assertIn('OptionColumns.swift', (ROOT / 'BuildApp.command').read_text(encoding='utf-8'))

    # Scenario: while files are still being read the batch offers the video formats only. A failure means the long list of
    # sound-only formats could widen the row while reading.
    def test_the_reading_state_offers_video_formats_only(self):
        app = app_source()
        self.assertIn('inspections.isEmpty ? MediaTypes.outputs.filter { !MediaTypes.audioOutputs.contains($0) }', app)


# Compiles and runs the layout check.
@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class RealRow(unittest.TestCase):
    # Scenario: build and run the check. A failure means the row has a gap, the picker runs out of the panel, or the right
    # column is squeezed (the program prints the details).
    def test_the_row_is_tidy_while_reading_and_when_ready(self):
        with tempfile.TemporaryDirectory() as holder:
            root = Path(holder).resolve()
            (root / 'main.swift').write_text((ROOT / 'tests' / 'format_row_layout_check.swift').read_text(encoding='utf-8'), encoding='utf-8')
            program = root / 'format-row-layout-check'
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-swift-version', '5', '-suppress-warnings', '-target', f'{ARCH}-apple-macos13.0',
                 '-module-cache-path', str(root / 'cache'), str(SRC / 'apple' / 'OptionColumns.swift'), str(root / 'main.swift'),
                 '-o', str(program)], capture_output=True, text=True, timeout=900)
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            done = preference_guard.run(self, [str(program)], timeout=400)
            sys.stderr.write(''.join(line + '\n' for line in done.stdout.splitlines() if line.startswith('MEASURED')))
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr[-3000:])
            self.assertEqual(done.stdout.strip().splitlines()[-1], 'PASSED', done.stdout)


if __name__ == '__main__':
    unittest.main()
