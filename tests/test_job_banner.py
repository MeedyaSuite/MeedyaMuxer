# Run Log job banners: the pure text and the bounded log (D-313).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Builds src/apple/OutputPump.swift with tests/job_banner_check.swift and runs it, then pins the places in the app, worker, build
script and guide that make the banners appear. Nothing here runs a real job or opens a window."""
import ast
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'src'
APP = (SRC / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
WORKER = (SRC / 'engine' / 'remux_helper.py').read_text(encoding='utf-8')
GUIDE = (ROOT / 'docs' / 'USER_GUIDE.md').read_text(encoding='utf-8')
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')


@unittest.skipUnless(shutil.which('swiftc'), 'swiftc is needed')
class BannerProgram(unittest.TestCase):
    # The text of a banner, a closing line and the bounded log behave as written.
    def test_the_check_program_passes(self):
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder, 'check')
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
                 '-module-cache-path', str(Path(folder, 'cache')), str(SRC / 'apple' / 'OutputPump.swift'),
                 str(ROOT / 'tests' / 'job_banner_check.swift'), '-o', str(program)],
                capture_output=True, text=True, timeout=900)
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            ran = subprocess.run([str(program)], capture_output=True, text=True, timeout=120)
            self.assertEqual(ran.returncode, 0, ran.stdout[-3000:] + ran.stderr[-1000:])
            self.assertIn('DONE', ran.stdout)


class SourcePins(unittest.TestCase):
    # Each job of a run gets an opening banner and a closing line, and nothing clears the log between jobs.
    def test_the_job_loop_writes_banners_and_does_not_clear(self):
        loop = APP[APP.index('private func startRun('):]
        loop = loop[:loop.index('Remux stopped. Nothing was saved.')]
        self.assertIn('JobBanner.start(', loop)
        self.assertIn('JobBanner.finish(', loop)
        self.assertEqual(len(re.findall(r'transcript = ""', loop)), 1, 'the Run Log is cleared once per run only')
        self.assertLess(loop.index('transcript = ""'), loop.index('while !next.isEmpty'))

    # The IAMF copy is told apart from the file's ordinary job, which has the same file name.
    def test_the_iamf_copy_job_has_its_own_kind(self):
        self.assertIn('jobKind: .iamfCopy', APP)
        self.assertIn('return "IAMF copy"', (SRC / 'apple' / 'QueueJobs.swift').read_text(encoding='utf-8'))

    # The closing line can name the worker's log, and the worker is told the job's name.
    def test_the_log_path_and_job_name_are_passed(self):
        self.assertIn('line.hasPrefix("Run log: ")', APP)
        self.assertIn('workerSettings["jobName"] = name', APP)

    # The worker's own log names the job under the version line.
    def test_the_worker_writes_the_job_lines_under_the_version_line(self):
        ast.parse(WORKER)
        start = WORKER[WORKER.index('def start_run_log('):]
        start = start[:start.index('return Path(name), handler')]
        self.assertLess(start.index('app_version_line()'), start.index("'Job: %s'"))
        self.assertIn("'Queue position %d of %d'", start)
        self.assertIn('JOB_POSITION, JOB_NAME', WORKER)

    # No new source file, so the build list does not change.
    def test_the_banner_lives_in_a_file_the_build_already_compiles(self):
        self.assertIn('struct JobBanner', (SRC / 'apple' / 'OutputPump.swift').read_text(encoding='utf-8'))
        self.assertIn('$apple_src/OutputPump.swift', BUILD)

    def test_the_guide_describes_the_banners(self):
        self.assertIn('Job 1 of 3', GUIDE)


if __name__ == '__main__':
    unittest.main()
