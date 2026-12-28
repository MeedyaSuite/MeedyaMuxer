# The kept-part band and the Play the Join ranges (D-541, #702).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""tests/kept_part_check.swift is built with src/apple/KeptPart.swift plus ClipLengths.swift and run with no window. Skipped without swiftc."""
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
# Protects the kept-part band and the Play the Join ranges: a failure means the wrong part could be shaded or played.
class KeptPartProgram(unittest.TestCase):
    # Scenario: every fixed case passes.
    def test_the_fixed_cases_pass(self):
        # Build the check against the rules and run it.
        harness.build_and_run(self, ['KeptPart.swift', 'ClipLengths.swift', 'SettingsStore.swift'], 'kept_part_check.swift')


if __name__ == '__main__':
    unittest.main()
