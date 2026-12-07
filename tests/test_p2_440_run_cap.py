# chapter_files._run names the size cap even when the program ends before the first check (#440, A4).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""A program that prints more than the cap and exits at once used to give back the cut output, so the user saw a parse error
instead of the clear 'printed more than N MB' message."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import chapter_files


class RunCap(unittest.TestCase):
    # Scenario: the program prints 3 MB and exits at once, the cap is 1 MB. Expectation: ValueError naming the cap.
    def test_a_quick_program_over_the_cap_is_refused(self):
        with self.assertRaises(ValueError) as caught:
            chapter_files._run([sys.executable, '-c', 'import sys; sys.stdout.write("x" * 3000000)'], limit=20, cap=1024 * 1024)
        self.assertIn('printed more than 1 MB', str(caught.exception))

    # Scenario: output within the cap. Expectation: all of it comes back.
    def test_output_within_the_cap_is_returned(self):
        self.assertEqual(chapter_files._run([sys.executable, '-c', 'print("hi")'], limit=20, cap=1024 * 1024), b'hi\n')


if __name__ == '__main__':
    unittest.main()
