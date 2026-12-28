# Issue #440 A3: a tool that prints a great deal of error text must not stall Properties. Copyright © 2026 MWBM Partners. All rights reserved.

"""A fake program writes 1 MB to standard error, then valid output, then exits 0. run_tool used to stop reading the error
pipe at 64 KiB, so the program blocked on a full pipe until the time limit. Run with scratch HOME and TMPDIR."""
# Path builds file paths.
from pathlib import Path
# sys.path is extended so src/ can be imported.
import sys
# tempfile makes the scratch folder for the fake program.
import tempfile
# unittest is the test framework.
import unittest

# The repository root.
ROOT = Path(__file__).resolve().parents[1]
# Make src/ importable.
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
# properties_read holds run_tool, the code under test.
import properties_read as read


# One test: noisy error output must not block the program.
class StderrDrain(unittest.TestCase):
    # The program writes 1 MB of errors, then JSON, and exits 0; the result must be done and quick.
    def test_noisy_stderr_does_not_stall(self):
        # A scratch folder removed at the end.
        with tempfile.TemporaryDirectory() as folder:
            # The fake program's script.
            script = Path(folder) / 'noisy.py'
            # It fills standard error, then prints its output.
            script.write_text('import sys\nsys.stderr.write("e" * (1024 * 1024))\nsys.stderr.flush()\nprint("{}")\n')
            # Run it with a limit far above what the work needs.
            result = read.run_tool(['/usr/bin/python3', str(script)], limit=20, name='Fake')
        # It finished normally.
        self.assertEqual(result.state, 'done', result.message)
        # The output arrived.
        self.assertEqual(result.out.strip(), b'{}')
        # Well inside the 20 s limit (a stall would take the whole limit).
        self.assertLess(result.seconds, 10)


# Run the tests when the file is run directly.
if __name__ == '__main__':
    # unittest's own runner.
    unittest.main()
