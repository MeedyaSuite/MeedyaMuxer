# The Ready / Needs attention badge on each input row (D-520).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""A compiled check of src/apple/FileReadiness.swift, and source rules that keep the row showing the badge, the full reason and
the two fix buttons. The app is not launched."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from swift_source import app_source

ROOT = Path(__file__).resolve().parents[1]
APP = app_source()
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
ROW = (ROOT / 'src' / 'apple' / 'InputFileRow.swift').read_text(encoding='utf-8')


@unittest.skipUnless(shutil.which('swiftc'), 'swiftc is needed')
class ReadinessProgram(unittest.TestCase):
    # Scenario: build the pure rules with their fixed cases and run them.
    def test_the_fixed_cases_pass(self):
        with tempfile.TemporaryDirectory() as holder:
            folder = Path(holder).resolve()
            program = folder / 'file-readiness-check'
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
                 '-module-cache-path', str(folder / 'cache'), str(ROOT / 'src' / 'apple' / 'FileReadiness.swift'),
                 str(ROOT / 'tests' / 'file_readiness_check.swift'), '-o', str(program)],
                capture_output=True, text=True, timeout=600)
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            done = subprocess.run([str(program)], capture_output=True, text=True, timeout=120)
            self.assertEqual(done.returncode, 0, done.stdout[-3000:])
            self.assertTrue(done.stdout.strip().endswith('OK'), done.stdout[-1000:])


class RowShowsTheBadge(unittest.TestCase):
    # Scenario: the row shows an icon and a word, with the full reason wrapped and a VoiceOver label.
    def test_badge_icon_word_reason_and_voiceover(self):
        self.assertIn('Label(state.word, systemImage: state.symbol)', ROW)
        self.assertIn('.fixedSize(horizontal: false, vertical: true)', ROW[ROW.index('if let reason = state.reason'):])
        self.assertNotIn('lineLimit', ROW[ROW.index('func readinessLine'):ROW.index('func inputNameLine')])
        self.assertIn('.accessibilityLabel(state.spoken(file: source.lastPathComponent))', ROW)

    # Scenario: the two fix buttons exist, each for that one file.
    def test_fix_buttons(self):
        self.assertIn('Button(fix.title) { workflow.applyFix(fix, to: source) }', ROW)
        fix = (ROOT / 'src' / 'apple' / 'FileReadiness.swift').read_text(encoding='utf-8')
        self.assertIn('"Use MKV for This File"', fix)
        self.assertIn('"Try Again"', fix)
        self.assertIn('func retryInspection(of source: URL)', APP)
        self.assertIn('inspect([source])', APP)

    # Scenario: Use MKV changes only this file's own format, through the same record the Edit Options sheet writes (D-518).
    def test_use_mkv_sets_one_option_for_the_file(self):
        body = APP[APP.index('func applyFix('):APP.index('/// Ends the reading of files')]
        self.assertIn('chosen.format = "MKV"', body)
        self.assertIn('saveOptions(chosen, for: source)', body)

    # Scenario: each failure's reason is kept per file, not only in the Run Log.
    def test_failure_reason_is_kept_per_file(self):
        self.assertIn('@Published private(set) var failureReasons: [URL: String] = [:]', APP)
        self.assertIn('failureReasons[url] = failure.reason', APP)
        self.assertIn('failureReasons[source] ?? "The file could not be read."', APP)

    # Scenario: the build compiles the file.
    def test_built_in(self):
        self.assertIn('"$apple_src/FileReadiness.swift"', BUILD)


if __name__ == '__main__':
    unittest.main()
