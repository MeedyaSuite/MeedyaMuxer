# chapter_files._run names the size cap even when the program ends before the first check (#440, A4).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""A program that prints more than the cap and exits at once used to give back the cut output, so the user saw a parse error
instead of the clear 'printed more than N MB' message."""
# sys is used for the Python path and for sys.executable.
import sys
# unittest is the standard test framework.
import unittest
# Path builds the file location of src/.
from pathlib import Path

# Make src/ importable: the worker modules are not an installed package.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# chapter_files._run runs a program and caps how much it may print.
import chapter_files


# Test class: the size cap on a program's output.
class RunCap(unittest.TestCase):
    # Scenario: the program prints 3 MB and exits at once, the cap is 1 MB. Expectation: ValueError naming the cap.
    def test_a_quick_program_over_the_cap_is_refused(self):
        # A 3 MB print against a 1 MB cap must raise ValueError; assertRaises keeps the exception for inspection.
        with self.assertRaises(ValueError) as caught:
            # Run Python itself as the noisy program; it writes 3 MB and exits at once, before any size check could run.
            chapter_files._run([sys.executable, '-c', 'import sys; sys.stdout.write("x" * 3000000)'], limit=20, cap=1024 * 1024)
        # The message names the cap in MB, the clear text the user should see instead of a parse error.
        self.assertIn('printed more than 1 MB', str(caught.exception))

    # Scenario: output within the cap. Expectation: all of it comes back.
    def test_output_within_the_cap_is_returned(self):
        # A tiny output under the cap comes back unchanged, as bytes.
        self.assertEqual(chapter_files._run([sys.executable, '-c', 'print("hi")'], limit=20, cap=1024 * 1024), b'hi\n')


# Run the tests when the file is run directly.
if __name__ == '__main__':
    # unittest's own runner.
    unittest.main()
