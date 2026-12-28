# The pairing part of the join review window as plain rules (D-562, D-563, plan b110 step A4); the window itself is pinned in test_join_review_window_cards.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""tests/join_review_layout_check.swift is built with src/apple/JoinReviewLayout.swift and run with no window. Skipped without swiftc."""
import shutil
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_completion_action as harness


@unittest.skipUnless(shutil.which('swiftc'), 'swiftc is needed')
class JoinReviewLayoutProgram(unittest.TestCase):
    # Every fixed case passes: the Lion King rows, side-by-side or stacked at several widths, long and right-to-left names.
    def test_the_fixed_cases_pass(self):
        harness.build_and_run(self, ['JoinReviewLayout.swift', 'JoinReview.swift', 'LossNotice.swift', 'JoinAudioChoice.swift', 'JoinSoundDrift.swift', 'SettingsStore.swift'], 'join_review_layout_check.swift')


if __name__ == '__main__':
    unittest.main()
