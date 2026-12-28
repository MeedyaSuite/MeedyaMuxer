# The app compiles the way BuildApp.command really compiles it (build 102 failure class).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Runs the app's real compile command (same files and flags as BuildApp.command) as far as the SIL stage with the output thrown
away, so errors that plain -typecheck skips (for example 'escaping closure captures non-escaping parameter') fail the suite and
not the build. Takes about 15 seconds. Nothing is built or written outside a temporary folder."""
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('swiftc') and shutil.which('zsh'), 'swiftc and zsh are needed')
class RealAppCompile(unittest.TestCase):
    # Scenario: the whole app goes through the build script's own swiftc flags with no error.
    def test_the_real_flags_compile_without_error(self):
        done = subprocess.run(['/bin/zsh', str(ROOT / 'tests' / 'real_app_compile_check.zsh'), str(ROOT)],
                              capture_output=True, text=True, timeout=900)
        self.assertEqual(done.returncode, 0, (done.stdout + done.stderr)[-3000:])


if __name__ == '__main__':
    unittest.main()
