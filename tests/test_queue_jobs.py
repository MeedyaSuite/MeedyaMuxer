# Joins and metadata jobs in the Queue tab (D-313, D-315, issue #503).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Source rules for the queued join and metadata jobs, and a compiled check of the pure rules in src/QueueJobs.swift.
The app is not launched here and no window is opened."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = (ROOT / 'src' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')


def function(signature):
    """The text of one function of the app, from its header to the closing brace at the same indent."""
    start = APP.index(signature)
    return APP[start:APP.index('\n    }\n', start)]


class SharedJoinCheck(unittest.TestCase):
    # Scenario: every join question and the dry run are reached only through checkJoin. A failure means a second way of
    # starting a join could skip a protection.
    def test_every_join_question_and_the_dry_run_are_reached_only_through_the_shared_check(self):
        shared = function('private func checkJoin(')
        for call in ('choosePairing(', 'chooseSpeakers(', 'approveJoinLosses(', 'approveLeftOut(',
                     'approveKeyframeStarts(', 'chooseAudioConversion(', 'compareClips(', 'stopJoinForSpace('):
            # Every use of the name apart from its own declaration is inside the shared check.
            uses = [m for m in re.finditer(r'(?<![A-Za-z])' + re.escape(call), APP)
                    if not APP[:m.start()].endswith('func ')]
            self.assertGreater(len(uses), 0, call)
            self.assertEqual(len(uses), len(re.findall(r'(?<![A-Za-z])' + re.escape(call), shared)), call)
        # The dry run is started in one place only.
        self.assertEqual(APP.count('arguments: ["--join-check", json]'), 1)
        self.assertIn('arguments: ["--join-check", json]', function('private func compareClips('))
        # The tool check and the Auro-3D check come first.
        self.assertIn('checkTools(script)', shared)
        self.assertIn('auroChoiceProblem(', shared)

    def test_join_clips_goes_through_the_shared_check(self):
        self.assertIn('checkJoin', function('func joinClips()'))


if __name__ == '__main__':
    unittest.main()
