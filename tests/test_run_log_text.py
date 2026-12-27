# The words the app writes in the Run Log: header, summary, "~", lines shown once, Copy for Support (D-561, plan b110 step A2).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""tests/run_log_text_check.swift is built with src/apple/RunLogText.swift and OutputPump.swift and run with no window, then the app
source is read to pin where the header, the "shown once" rule, the summary and the home-folder change are wired. Skipped without swiftc."""
import shutil
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import swift_source
import test_completion_action as harness

ROOT = Path(__file__).resolve().parents[1]
APP = (swift_source.APPLE / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')


@unittest.skipUnless(shutil.which('swiftc'), 'swiftc is needed')
class RunLogTextProgram(unittest.TestCase):
    # Every fixed case of the pure rules passes.
    def test_the_fixed_cases_pass(self):
        harness.build_and_run(self, ['RunLogText.swift', 'OutputPump.swift', 'SettingsStore.swift'], 'run_log_text_check.swift')


class RunLogTextWiring(unittest.TestCase):
    # The new file is built into the app and read by the source tests.
    def test_the_file_is_in_the_build_and_the_source_list(self):
        self.assertIn('"$apple_src/RunLogText.swift"', BUILD)
        self.assertIn('RunLogText.swift', swift_source.APP_FILES)

    # The header and "~" are added where the log grows, so every direct append is covered.
    def test_the_log_gets_its_header_and_tilde_when_it_grows(self):
        body = APP[APP.index('@Published private(set) var transcript = ""'):APP.index('fileprivate func appendToTranscript')]
        self.assertIn('RunLogText.tidied(old: oldValue, new: transcript', body)
        self.assertIn('BoundedLog.shortened', body)
        self.assertIn('logRepeats.startAttempt()', body)

    # The worker's own version line is not copied into the pane, and a join's repeated lines are shown once.
    def test_the_worker_version_line_and_repeats_are_filtered(self):
        self.assertGreaterEqual(APP.count('RunLogText.isWorkerVersionLine(line)'), 2)
        self.assertGreaterEqual(APP.count('logRepeats.shows(line)'), 2)
        self.assertIn('logRepeats.startRun()', APP)

    # Each job ends with the summary after its closing line.
    def test_each_job_ends_with_a_summary(self):
        loop = APP[APP.index('JobBanner.finish(number: jobNumber'):]
        loop = loop[:loop.index('// A join that ended says so')]
        self.assertIn('appendToTranscript(runLogSummary(outcome: outcome', loop)
        self.assertIn('return RunLogText.summary(facts)', APP)

    # Copy for Support uses the pure text.
    def test_copy_for_support(self):
        self.assertIn('RunLogText.supportText(transcript: transcript', APP)


if __name__ == '__main__':
    unittest.main()
