# When a join alerts the person while another app is in front (D-538, #700).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""tests/join_alerts_check.swift is built with src/apple/JoinAlerts.swift and run with no window. Skipped without swiftc."""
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
# Protects the join alerts: a failure means the person could be told at the wrong time, or not told.
class JoinAlertsProgram(unittest.TestCase):
    # Scenario: every fixed case passes.
    def test_the_fixed_cases_pass(self):
        # Build the check against the rules and run it.
        harness.build_and_run(self, ['JoinAlerts.swift', 'SettingsStore.swift'], 'join_alerts_check.swift')


if __name__ == '__main__':
    unittest.main()
