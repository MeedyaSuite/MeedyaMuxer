# join_space.gigabytes rounds an exact tenth to itself (#440, A8).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""2.0 GB used to be shown as 2.1 GB when rounding up, because 0.1 was always added."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import join_space


class Gigabytes(unittest.TestCase):
    # Scenario: exact tenths and just over. Expectation: an exact tenth stays; one byte over goes up.
    def test_rounding_up_keeps_an_exact_tenth(self):
        self.assertEqual(join_space.gigabytes(2_000_000_000), '2.0 GB')
        self.assertEqual(join_space.gigabytes(2_000_000_001), '2.1 GB')
        self.assertEqual(join_space.gigabytes(2_100_000_000), '2.1 GB')

    # Scenario: rounding down. Expectation: the tenth below.
    def test_rounding_down(self):
        self.assertEqual(join_space.gigabytes(2_090_000_000, up=False), '2.0 GB')

    # Scenario: a small, non-zero need. Expectation: never shown as 0.0 GB.
    def test_a_small_need_is_never_zero_when_rounding_up(self):
        self.assertEqual(join_space.gigabytes(1, up=True), '0.1 GB')

    # Scenario: from 10 GB up. Expectation: unchanged whole numbers.
    def test_whole_numbers_from_ten(self):
        self.assertEqual(join_space.gigabytes(10_000_000_000), '10 GB')
        self.assertEqual(join_space.gigabytes(10_000_000_001), '11 GB')


if __name__ == '__main__':
    unittest.main()
