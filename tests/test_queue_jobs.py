# Joins and metadata jobs in the Queue tab (D-313, D-315, issue #503).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Source rules for the queued join and metadata jobs, and a compiled check of the pure rules in src/QueueJobs.swift.
The app is not launched here and no window is opened."""
import re
import shutil
import subprocess
import tempfile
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


@unittest.skipUnless(shutil.which('swiftc'), 'swiftc is needed')
class QueueJobsProgram(unittest.TestCase):
    # Scenario: build the pure rules with their fixed cases and run them: clashes both ways, order, moving.
    def test_the_fixed_cases_pass(self):
        with tempfile.TemporaryDirectory() as holder:
            folder = Path(holder).resolve()
            program = folder / 'queue-jobs-check'
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
                 '-module-cache-path', str(folder / 'cache'), str(ROOT / 'src' / 'QueueJobs.swift'),
                 str(ROOT / 'tests' / 'queue_jobs_check.swift'), '-o', str(program)],
                capture_output=True, text=True, timeout=600)
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            done = subprocess.run([str(program)], capture_output=True, text=True, timeout=120)
            self.assertEqual(done.returncode, 0, done.stdout[-3000:])
            self.assertTrue(done.stdout.strip().endswith('OK'), done.stdout[-1000:])


class OneQueue(unittest.TestCase):
    # Scenario: the rules file is built into the app, and remux jobs are checked with the shared clash rule.
    def test_the_rules_are_built_in_and_used(self):
        build = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
        self.assertIn('"$sources/QueueJobs.swift"', build)
        self.assertIn('QueueJobRules.clash(', function('private func prepareJobs('))


if __name__ == '__main__':
    unittest.main()
