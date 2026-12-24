# The Joining clip row's playing time and the total under the list (D-536, #699).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""tests/clip_lengths_check.swift is built with src/apple/ClipLengths.swift and run with no window. Skipped without swiftc."""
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


# Skip if swiftc is missing, because this test compiles Swift.
@unittest.skipUnless(shutil.which('swiftc'), 'swiftc is needed')
# Protects the clip row words and the total: a failure means a row could show the wrong playing time.
class ClipLengthsProgram(unittest.TestCase):
    # Scenario: every fixed case of the length rules passes.
    def test_the_fixed_cases_pass(self):
        # Build the check against the rules and run it.
        harness.build_and_run(self, ['ClipLengths.swift', 'SettingsStore.swift'], 'clip_lengths_check.swift')


if __name__ == '__main__':
    unittest.main()
