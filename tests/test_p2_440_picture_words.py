# Picture details do not say 'Converted from PNG to PNG' (#440, A9).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""A PNG chapter picture prepared as PNG was described as converted from PNG to PNG."""
import sys  # sys puts the repository's src folder on the import path.
# unittest is the standard test framework.
import unittest
# Path builds the file location of src/.
from pathlib import Path

# Repository root, used to find src/.
ROOT = Path(__file__).resolve().parents[1]
# Make src/ importable: the worker modules are not an installed package.
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
# image_rules.details builds the lines shown under a prepared picture.
import image_rules


# Test class: the 'Converted from' detail line.
class Details(unittest.TestCase):
    # Scenario: a PNG source, a PNG result. Expectation: no 'Converted from' line.
    def test_png_to_png_is_not_called_a_conversion(self):
        # Source format png, result format PNG: nothing was converted.
        lines = image_rules.details('png', {}, {'format': 'PNG', 'width': 10, 'height': 10}, 'no limit')
        # No line may contain 'Converted from'; the lines are shown if the check fails.
        self.assertFalse([line for line in lines if 'Converted from' in line], lines)

    # Scenario: a PNG source, a JPEG result. Expectation: the line stays.
    def test_png_to_jpeg_still_says_converted(self):
        # Source png, result JPEG: a real conversion.
        lines = image_rules.details('png', {}, {'format': 'JPEG', 'width': 10, 'height': 10}, 'no limit')
        # The exact sentence is present.
        self.assertIn('Converted from PNG to JPEG.', lines)

    # Scenario: a WebP source and a PNG result. Expectation: the line stays.
    def test_webp_to_png_says_converted(self):
        # Source webp, result PNG: a real conversion.
        lines = image_rules.details('webp', {}, {'format': 'PNG', 'width': 10, 'height': 10}, 'no limit')
        # The exact sentence is present, with WebP in its usual capitals.
        self.assertIn('Converted from WebP to PNG.', lines)


# Run the tests when the file is run directly.
if __name__ == '__main__':
    # unittest's own runner.
    unittest.main()
