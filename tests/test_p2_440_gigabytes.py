# join_space.gigabytes rounds an exact tenth to itself (#440, A8).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""2.0 GB used to be shown as 2.1 GB when rounding up, because 0.1 was always added."""
import sys  # sys puts the repository's src folder on the import path.
# unittest is the standard test framework.
import unittest
# Path builds the file location of src/.
from pathlib import Path

# Make src/ importable: the worker modules are not an installed package.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# join_space.gigabytes is the code under test.
import join_space


# Test class: gigabyte wording used in the join space notices.
class Gigabytes(unittest.TestCase):
    # Scenario: exact tenths and just over. Expectation: an exact tenth stays; one byte over goes up.
    def test_rounding_up_keeps_an_exact_tenth(self):
        # Exactly 2.0 GB must not be pushed up to 2.1 GB.
        self.assertEqual(join_space.gigabytes(2_000_000_000), '2.0 GB')
        # One byte over 2.0 GB rounds up to 2.1 GB.
        self.assertEqual(join_space.gigabytes(2_000_000_001), '2.1 GB')
        # An exact tenth (2.1 GB) stays 2.1 GB.
        self.assertEqual(join_space.gigabytes(2_100_000_000), '2.1 GB')

    # Scenario: rounding down. Expectation: the tenth below.
    def test_rounding_down(self):
        # 2.09 GB rounds down to the tenth below, 2.0 GB.
        self.assertEqual(join_space.gigabytes(2_090_000_000, up=False), '2.0 GB')

    # Scenario: a small, non-zero need. Expectation: never shown as 0.0 GB.
    def test_a_small_need_is_never_zero_when_rounding_up(self):
        # A single byte needs 0.1 GB, never the useless 0.0 GB.
        self.assertEqual(join_space.gigabytes(1, up=True), '0.1 GB')

    # Scenario: from 10 GB up. Expectation: unchanged whole numbers.
    def test_whole_numbers_from_ten(self):
        # From 10 GB up the figure is whole, and an exact 10 GB stays 10.
        self.assertEqual(join_space.gigabytes(10_000_000_000), '10 GB')
        # One byte over 10 GB rounds up to 11 GB.
        self.assertEqual(join_space.gigabytes(10_000_000_001), '11 GB')


# Run the tests when the file is run directly.
if __name__ == '__main__':
    # unittest's own runner.
    unittest.main()
