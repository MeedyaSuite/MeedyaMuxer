# Tests for tools/ocr_eval/ocr_eval_lib.py: edit distance, error rates, music-note scores and line joining.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Fast tests that need no Vision, no images and no Swift: only the pure scoring functions."""
# importlib.util loads the library by file path, because tools/ocr_eval is not an importable package.
import importlib.util
# Path locates the library relative to this test file.
from pathlib import Path
# unittest is the standard test framework.
import unittest

# Absolute path of the library under test.
LIB = Path(__file__).resolve().parents[1] / 'tools' / 'ocr_eval' / 'ocr_eval_lib.py'
# Build a module spec from the path.
spec = importlib.util.spec_from_file_location('ocr_eval_lib', LIB)
# Create the module object and run its code.
lib = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lib)
# The music-note characters as plain strings, so the tests read clearly.
EIGHTH, BEAMED = '♪', '♫'


# Protects the scoring maths the D-300 baseline and every later step rely on.
class OcrEvalTests(unittest.TestCase):
    """Checks of each pure function with small hand-worked examples."""

    # Known distances worked out by hand.
    def test_edit_distance(self):
        """Classic examples, empty strings and symmetry."""
        # kitten to sitting needs 3 edits.
        self.assertEqual(lib.edit_distance('kitten', 'sitting'), 3)
        # Equal strings need none.
        self.assertEqual(lib.edit_distance('abc', 'abc'), 0)
        # Empty against text is the text length, both ways round.
        self.assertEqual(lib.edit_distance('', 'abc'), 3)
        self.assertEqual(lib.edit_distance('abcd', ''), 4)
        # The distance does not depend on direction.
        self.assertEqual(lib.edit_distance('flaw', 'lawn'), lib.edit_distance('lawn', 'flaw'))

    # Error rate is edits per expected character, with layout ignored.
    def test_cer(self):
        """One wrong letter in ten is 10%; spacing and Unicode spelling are ignored; empty cases do not divide by zero."""
        # One replaced letter in ten characters.
        self.assertAlmostEqual(lib.cer('abcdefghij', 'abcdefghiX'), 0.1)
        # Extra spaces and line breaks do not count.
        self.assertEqual(lib.cer('a  b\nc', 'a b c'), 0.0)
        # An e plus combining accent equals the single letter é.
        self.assertEqual(lib.cer('café', 'café'), 0.0)
        # Nothing expected: perfect when nothing read, 1.0 otherwise.
        self.assertEqual(lib.cer('', ''), 0.0)
        self.assertEqual(lib.cer('', 'x'), 1.0)
        # Reading far too much can exceed 100%.
        self.assertGreater(lib.cer('a', 'abcd'), 1.0)

    # Counting notes and the recall share.
    def test_note_recall(self):
        """Recall is found over expected, capped at 1, and undefined when no note was expected."""
        # Both notes found.
        self.assertEqual(lib.note_recall(f'{EIGHTH} la {EIGHTH}', f'{EIGHTH} la {BEAMED}'), 1.0)
        # One of two found.
        self.assertEqual(lib.note_recall(f'{EIGHTH} la {EIGHTH}', 'J la s'), 0.0)
        self.assertEqual(lib.note_recall(f'{EIGHTH} la {EIGHTH}', f'{EIGHTH} la s'), 0.5)
        # Extra read notes do not raise recall above 1.
        self.assertEqual(lib.note_recall(f'{EIGHTH} la', f'{EIGHTH} la {EIGHTH}{EIGHTH}'), 1.0)
        # No notes expected: not defined.
        self.assertIsNone(lib.note_recall('hello', f'hello {EIGHTH}'))

    # False notes only exist where none was expected.
    def test_false_note(self):
        """True when an invented note appears, False when clean, None when notes were expected."""
        # Invented note.
        self.assertTrue(lib.false_note('hello', f'{EIGHTH} hello'))
        # Clean.
        self.assertFalse(lib.false_note('hello', 'hello'))
        # Notes were expected, so the question does not apply.
        self.assertIsNone(lib.false_note(f'{EIGHTH} hello', 'hello'))

    # Joining Vision boxes in reading order.
    def test_join_lines(self):
        """Rows go top to bottom, boxes on one row go left to right, and nothing gives an empty string."""
        # Two rows given out of order, the lower one first.
        lines = [{'text': 'second', 'x': 0.1, 'y': 0.6, 'w': 0.3, 'h': 0.1},
                 {'text': 'first', 'x': 0.1, 'y': 0.1, 'w': 0.3, 'h': 0.1}]
        self.assertEqual(lib.join_lines(lines), 'first second')
        # One row split into two boxes, the right one listed first.
        split = [{'text': 'world', 'x': 0.5, 'y': 0.2, 'w': 0.3, 'h': 0.1},
                 {'text': 'Hello', 'x': 0.1, 'y': 0.21, 'w': 0.3, 'h': 0.1}]
        self.assertEqual(lib.join_lines(split), 'Hello world')
        # No boxes.
        self.assertEqual(lib.join_lines([]), '')

    # The summary adds counts, not averages of averages.
    def test_summarise(self):
        """Character error rate is total edits over total length; note recall and false notes are counted correctly."""
        # One exact music line, one wrong plain line, one plain line with an invented note.
        scores = [lib.score_pair(f'{EIGHTH} la', f'{EIGHTH} la'),
                  lib.score_pair('abcd', 'abXd'),
                  lib.score_pair('hey', f'{EIGHTH} hey')]
        result = lib.summarise(scores)
        # Three images.
        self.assertEqual(result['images'], 3)
        # Edits 0 + 1 + 2 over lengths 4 + 4 + 3.
        self.assertAlmostEqual(result['cer'], 3 / 11)
        # Only the first is exact.
        self.assertAlmostEqual(result['exact_rate'], 1 / 3)
        # The one expected note was found.
        self.assertEqual(result['note_recall'], 1.0)
        # Of two images without expected notes, one got an invented note.
        self.assertEqual(result['false_note_rate'], 0.5)
        # An empty group reports nothing rather than failing.
        self.assertIsNone(lib.summarise([])['cer'])


# Allow running this file directly.
if __name__ == '__main__':
    unittest.main()
