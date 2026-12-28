# The Joining clip rows wiring text (D-536, #699).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""tests/join_clip_rows_check.swift is built with src/apple/JoinClipRows.swift and run with no window. Skipped without swiftc."""
# shutil.which finds swiftc on PATH.
import shutil
# sys edits the import search path.
import sys
# unittest: the standard test framework.
import unittest
# Path: object-style file paths.
from pathlib import Path

# Put tests/ on the path for the shared build helper.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# The shared helper that compiles Swift files with a check program and runs it.
import test_completion_action as harness
from swift_source import app_source
# The build script, to check the new file is in its compile list.
BUILD = (Path(__file__).resolve().parents[1] / 'BuildApp.command').read_text(encoding='utf-8')


# Skip if swiftc is missing, because this test compiles Swift.
@unittest.skipUnless(shutil.which('swiftc'), 'swiftc is needed')
# Protects the clip row words and the total: a failure means a row could show the wrong playing time.
class JoinClipRowsProgram(unittest.TestCase):
    # Scenario: every fixed case of the length rules passes.
    def test_the_fixed_cases_pass(self):
        # Build the check against the rules and run it.
        harness.build_and_run(self, ['JoinClipRows.swift', 'KeptPart.swift', 'ClipLengths.swift', 'TrimText.swift', 'TrimPlayer.swift', 'FFmpegSide.swift', 'ChapterPlayer.swift', 'ChapterModel.swift', 'LossNotice.swift', 'ResizableSheet.swift', 'SettingsStore.swift'], 'join_clip_rows_check.swift')


# Protects the wiring of the lengths into the Joining window: a failure means the rows or the total are no longer shown, or the worker is asked on the main thread.
class JoinClipRowsWiring(unittest.TestCase):
    # Scenario: read the app source. A failure means a piece of the wiring (row text, total, unreadable line, background read) is gone.
    def test_the_rows_the_total_and_the_background_read_are_wired_in(self):
        # The app and every file split out of it.
        app = app_source()
        # The new file is built into the app.
        self.assertIn('JoinClipRows.swift', BUILD)
        # The row text, the total and the unreadable line are drawn.
        for text in ('JoinClipRows.rowText(state: state', 'JoinClipRows.totalLine(rows: rows, unit: unit)', 'JoinClipRows.unreadableLine(count:',
                     'joinLengthLines', 'readClipFacts(added.map(\\.url))', '"--clip-facts"'):
            self.assertIn(text, app)
        # The worker is run on a detached task, never on the main actor.
        reader = app[app.index('enum ClipFactsReader'):app.index('/// What examining one track')]
        self.assertIn('Task.detached', reader)
        # The list being emptied forgets the lengths.
        self.assertIn('joinClipFacts = [:]', app)


if __name__ == '__main__':
    unittest.main()
