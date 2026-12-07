# Picture details do not say 'Converted from PNG to PNG' (#440, A9).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""A PNG chapter picture prepared as PNG was described as converted from PNG to PNG."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
import image_rules


class Details(unittest.TestCase):
    # Scenario: a PNG source, a PNG result. Expectation: no 'Converted from' line.
    def test_png_to_png_is_not_called_a_conversion(self):
        lines = image_rules.details('png', {}, {'format': 'PNG', 'width': 10, 'height': 10}, 'no limit')
        self.assertFalse([line for line in lines if 'Converted from' in line], lines)

    # Scenario: a PNG source, a JPEG result. Expectation: the line stays.
    def test_png_to_jpeg_still_says_converted(self):
        lines = image_rules.details('png', {}, {'format': 'JPEG', 'width': 10, 'height': 10}, 'no limit')
        self.assertIn('Converted from PNG to JPEG.', lines)

    # Scenario: a WebP source and a PNG result. Expectation: the line stays.
    def test_webp_to_png_says_converted(self):
        lines = image_rules.details('webp', {}, {'format': 'PNG', 'width': 10, 'height': 10}, 'no limit')
        self.assertIn('Converted from WebP to PNG.', lines)


if __name__ == '__main__':
    unittest.main()
