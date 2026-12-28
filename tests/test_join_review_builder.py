# The glue between the worker's join check and the one review window (build 102, J9, D-522): questions out, answers back into the job.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""tests/join_review_builder_check.swift is built with src/apple/JoinReviewBuilder.swift, JoinReview.swift, JoinChecking.swift and the rule
files it uses, and run with canned worker lines and no window. Skipped without swiftc."""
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
# Protects the review window's glue: a failure means a wrong answer could be sent to the worker, a loss or drift could be agreed that was
# not shown, or a stale or repeated check could change the job.
class JoinReviewBuilderProgram(unittest.TestCase):
    # Scenario: every fixed case passes.
    def test_the_fixed_cases_pass(self):
        # Build the check against the files it needs and run it.
        harness.build_and_run(self, ['JoinReviewBuilder.swift', 'JoinReviewLayout.swift', 'JoinReview.swift', 'JoinChecking.swift', 'JoinRefusal.swift', 'LossNotice.swift', 'JoinAudioChoice.swift',
                                     'JoinSoundDrift.swift', 'SettingsStore.swift'], 'join_review_builder_check.swift')


if __name__ == '__main__':
    unittest.main()
