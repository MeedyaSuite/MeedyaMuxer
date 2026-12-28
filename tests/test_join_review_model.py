# The review window's model (build 102, J9, D-522): one decision, stale checks dropped, Stop during a check, no double start.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""tests/join_review_model_check.swift is built with src/apple/JoinReviewWindow.swift and the files it uses, and run with canned checks and no
window (only the model is used). Skipped without swiftc."""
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
# Protects the review window's model: a failure means a join could start or be queued twice, Join could work before every tick, or a stale
# check could overwrite a newer one.
class JoinReviewModelProgram(unittest.TestCase):
    # Scenario: every fixed case passes.
    def test_the_fixed_cases_pass(self):
        # Build the check against the files it needs and run it.
        harness.build_and_run(self, ['JoinReviewWindow.swift', 'JoinReviewLayout.swift', 'ResizableSheet.swift', 'JoinReviewBuilder.swift', 'JoinReview.swift', 'JoinChecking.swift', 'JoinRefusal.swift', 'LossNotice.swift', 'JoinAudioChoice.swift',
                                     'JoinSoundDrift.swift', 'SettingsStore.swift'], 'join_review_model_check.swift')


if __name__ == '__main__':
    unittest.main()
