# Check the Run Log lines about the start method of a section (#172 point 1).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""join_start_choices says why a method was not used. It must not say "another method is used" when the method the
user asked for was used, and must not say one reason twice. The clip's packets and the choice are supplied here, so
no media tool runs."""
# Fraction: exact rational numbers, so picture times such as 3/25 s compare without rounding error.
from fractions import Fraction
# Path: object-style file paths that work from any current folder.
from pathlib import Path
# sys: edits the import search path.
import sys
# unittest: the standard test framework.
import unittest
# patch replaces functions with stand-ins for the length of a with-block.
from unittest.mock import patch

# Put src/ on the import path so the worker module loads without installing anything.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# The main worker module containing join_start_choices.
import remux_helper as worker

# 40 made-up video packets at 25 a second (each 1/25 s long); every 10th is a keyframe.
PACKETS = [{'pts': Fraction(n, 25), 'duration': Fraction(1, 25), 'key': n % 10 == 0} for n in range(40)]


# Run join_start_choices for one clip with the media tools stubbed out, and return the log lines it wrote.
# Inputs: the choice record the rules would return, and the person's preferred start method for clip 0.
def lines_for(choice, prefer):
    # Collects the lines the function reports.
    said = []
    # A minimal probe result: one HEVC video stream.
    movie = {'streams': [{'index': 0, 'codec_type': 'video', 'codec_name': 'hevc'}]}
    # Replace the packet reader with the fixed list, the rules with the given choice, both obstacle checks with
    # "no obstacle", and the progress reporter with the list's append.
    with patch.object(worker, 'window_packets', return_value=PACKETS), \
            patch.object(worker.exact_starts, 'choose_start_method', return_value=choice), \
            patch.object(worker, 'lead_in_obstacle', return_value=None), \
            patch.object(worker, 'append_obstacle', return_value=None), \
            patch.object(worker, 'progress', said.append):
        # One clip a.mp4 starting 0.5 s in with no end trim, joined to .mp4, with the person's preference.
        worker.join_start_choices([Path('a.mp4')], [movie], [(Fraction(1, 2), None)], '.mp4', False,
                                  preferences={0: prefer})
    # The lines logged.
    return said


# Protects the wording of the Run Log lines about how each section's start was made (#172 point 1): no false "another
# method is used", and no reason repeated. A failure means the log misleads the person about what was done.
class StartChoiceLogTests(unittest.TestCase):
    # Scenario: the person asked for re-compression and it was used (a long run). Failure: the line still claims
    # another method was used.
    def test_a_long_run_asked_for_and_used_does_not_say_another_method_is_used(self):
        # The rules chose recompress, nothing was passed over, and a note says the run is long.
        choice = {'method': 'recompress', 'passed_over': None, 'preference_note': 'this run is long: it takes a while'}
        # Exactly one line is expected (the single-item list unpacks into line).
        [line] = lines_for(choice, 'recompress')
        # The line ends with the note.
        self.assertTrue(line.endswith('it takes a while.'), line)
        # And does not say "another method".
        self.assertNotIn('another method', line)

    # Scenario: re-compression was asked for but H.264 cannot use it, so the lead-in method was chosen. Failure: the
    # person is not told that a different method replaced theirs.
    def test_a_preference_that_could_not_be_used_says_another_method_is_used(self):
        # The rules chose lead-in, passing over recompress because the video is H.264.
        choice = {'method': 'lead-in', 'passed_over': 'it is H.264',
                  'preference_note': 're-compression was asked for but not used, because it is H.264'}
        # One line expected.
        [line] = lines_for(choice, 'recompress')
        # It must say another method is used.
        self.assertIn('so another method is used', line)

    # Scenario: the same refusal with and without a preference note. Failure: the reason "it is H.264" appears twice
    # in one line, or disappears when the person chose Automatic.
    def test_a_reason_is_said_once(self):
        # Same choice record as above.
        choice = {'method': 'lead-in', 'passed_over': 'it is H.264',
                  'preference_note': 're-compression was asked for but not used, because it is H.264'}
        # Count the lines containing the reason (True counts as 1): exactly one.
        self.assertEqual(sum('it is H.264' in line for line in lines_for(choice, 'recompress')), 1)
        # With Automatic there is no note, so the reason is still said, once.
        plain = {'method': 'lead-in', 'passed_over': 'it is H.264', 'preference_note': None}
        # One line expected.
        [line] = lines_for(plain, 'automatic')
        # It states the reason in the default wording.
        self.assertIn('a re-compressed start was not used, because it is H.264', line)


# Run the tests when this file is started directly.
if __name__ == '__main__':
    # Hand over to unittest's runner.
    unittest.main()
