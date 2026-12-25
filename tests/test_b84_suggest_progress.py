# Protects the Suggest Chapters progress line (build 84, package P0, D-343, issue #538): plain words, never raw program text.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Builds the sheet's Swift file with src/apple/ProgressEstimate.swift and tests/b84_suggest_progress_check.swift, runs it, and checks
by reading the source that the sheet no longer shows the helper's text as it arrives. The owner saw
{"step": "Looking at the pictures", "kind": "read", "inner": 0.2369, ...} in the sheet; this keeps that from returning.
HOME and TMPDIR must be scratch folders when this runs. Skipped without swiftc."""
# shutil.which finds the Swift compiler on PATH.
import shutil
from srclayout import src_folder  # which src/ folder holds a file name (D-440)
# subprocess runs swiftc and the compiled check program.
import subprocess
# tempfile makes the scratch folder for the build.
import tempfile
# unittest is the test framework.
import unittest
# Path builds file paths.
from pathlib import Path

# The repository root (this file is in tests/).
ROOT = Path(__file__).resolve().parent.parent
# The Swift compiler, or None (then the build test is skipped).
SWIFTC = shutil.which('swiftc')
# The CPU type (arm64 or x86_64) for the swiftc target triple.
ARCH = subprocess.run(['/usr/bin/uname', '-m'], capture_output=True, text=True).stdout.strip()
# The app files the sheet depends on; compiled with the check program, no window is opened.
FILES = ('ChapterModel.swift', 'LossNotice.swift', 'ChapterPlayer.swift', 'ChapterEditor.swift', 'EditionFilterSheet.swift', 'SuggestChaptersSheet.swift',
         'LanguageSuggestionField.swift', 'ChapterPictures.swift', 'TrimPlayer.swift', 'TrimText.swift', 'KeptPart.swift', 'ClipLengths.swift', 'JoinClipRows.swift', 'FFmpegSide.swift', 'ResizableSheet.swift', 'SettingsStore.swift', 'PaneSplit.swift',
         'OutputPump.swift', 'ChapterWorkerStream.swift', 'ProgressEstimate.swift')
# The sheet's source text.
SHEET = (ROOT / 'src' / 'apple' / 'SuggestChaptersSheet.swift').read_text(encoding='utf-8')


# Builds and runs the Swift check: the owner's exact line, damaged JSON, an empty line and an older plain-words line.
# A failure means the sheet could show raw program text again, or the percent or time left is wrong.
@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class Line(unittest.TestCase):
    # Scenario: compile the real sheet code with the check program and run it; it prints DONE only when every check passes.
    def test_the_progress_line_is_plain_words(self):
        # A scratch folder for the build, removed afterwards.
        with tempfile.TemporaryDirectory() as folder:
            # Resolve symlinks so the compiler sees one stable path.
            root = Path(folder).resolve()
            # swiftc treats a file called main.swift as the program's top-level code.
            (root / 'main.swift').write_text((ROOT / 'tests' / 'b84_suggest_progress_check.swift').read_text(encoding='utf-8'), encoding='utf-8')
            # Where the compiled program will be.
            program = root / 'progress-check'
            # Compile the app files, the in-memory settings and main.swift into one program.
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-swift-version', '5', '-suppress-warnings', '-target', f'{ARCH}-apple-macos13.0',
                 '-module-cache-path', str(root / 'cache'), *[str(ROOT / 'src' / src_folder(name) / name) for name in FILES],
                 str(ROOT / 'tests' / 'memory_settings.swift'), str(root / 'main.swift'), '-o', str(program)],
                capture_output=True, text=True, timeout=900)
            # A failed build shows the end of the compiler's message.
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            # Run the program; a non-zero exit means a check failed.
            ran = subprocess.run([str(program)], capture_output=True, text=True, timeout=120)
            # The output names the failed checks.
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
            # DONE is printed only after every check ran.
            self.assertIn('DONE', ran.stdout)


# Protects the wiring the Swift check cannot see: that the sheet's model really uses the new reader.
class Wiring(unittest.TestCase):
    # Scenario: the model's absorb function must pass the raw lines to SuggestRules.status, and the old cut-off-only reading must be gone.
    def test_the_model_uses_the_plain_words_reader(self):
        # The model hands both raw lines on, with its estimator.
        self.assertIn('SuggestRules.status(progress: line, step: stepLine, estimator: &estimator', SHEET)
        # The old code showed everything after MEEDYA_STEP= as it came; that line must not return.
        self.assertNotIn('let words = step.map { String($0.dropFirst("MEEDYA_STEP=".count)) }', SHEET)
        # Damaged text is turned into plain words.
        self.assertIn('"Working…"', SHEET)

    # Scenario: the sheet must decode the report with the app's own StepReport, and the estimator is fresh for each reading.
    def test_the_report_is_decoded_and_the_estimate_restarts(self):
        # The report type shared with the main window's progress bar.
        self.assertIn('JSONDecoder().decode(StepReport.self', SHEET)
        # Each reading of the file starts a new estimate.
        self.assertGreaterEqual(SHEET.count('estimator = ProgressEstimator(now:'), 1)
        # Nothing is saved from this estimate: no settings store is passed.
        self.assertNotIn('ProgressEstimator(now: ProcessInfo.processInfo.systemUptime, store', SHEET)


# Run the tests when the file is run directly.
if __name__ == '__main__':
    unittest.main()
