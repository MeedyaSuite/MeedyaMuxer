# Check the Run Log lines about the start method of a section (#172 point 1).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""join_start_choices says why a method was not used. It must not say "another method is used" when the method the
user asked for was used, and must not say one reason twice. The clip's packets and the choice are supplied here, so
no media tool runs."""
from fractions import Fraction
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import remux_helper as worker

PACKETS = [{'pts': Fraction(n, 25), 'duration': Fraction(1, 25), 'key': n % 10 == 0} for n in range(40)]


def lines_for(choice, prefer):
    said = []
    movie = {'streams': [{'index': 0, 'codec_type': 'video', 'codec_name': 'hevc'}]}
    with patch.object(worker, 'window_packets', return_value=PACKETS), \
            patch.object(worker.exact_starts, 'choose_start_method', return_value=choice), \
            patch.object(worker, 'lead_in_obstacle', return_value=None), \
            patch.object(worker, 'append_obstacle', return_value=None), \
            patch.object(worker, 'progress', said.append):
        worker.join_start_choices([Path('a.mp4')], [movie], [(Fraction(1, 2), None)], '.mp4', False,
                                  preferences={0: prefer})
    return said


class StartChoiceLogTests(unittest.TestCase):
    def test_a_long_run_asked_for_and_used_does_not_say_another_method_is_used(self):
        choice = {'method': 'recompress', 'passed_over': None, 'preference_note': 'this run is long: it takes a while'}
        [line] = lines_for(choice, 'recompress')
        self.assertTrue(line.endswith('it takes a while.'), line)
        self.assertNotIn('another method', line)

    def test_a_preference_that_could_not_be_used_says_another_method_is_used(self):
        choice = {'method': 'lead-in', 'passed_over': 'it is H.264',
                  'preference_note': 're-compression was asked for but not used, because it is H.264'}
        [line] = lines_for(choice, 'recompress')
        self.assertIn('so another method is used', line)

    def test_a_reason_is_said_once(self):
        choice = {'method': 'lead-in', 'passed_over': 'it is H.264',
                  'preference_note': 're-compression was asked for but not used, because it is H.264'}
        self.assertEqual(sum('it is H.264' in line for line in lines_for(choice, 'recompress')), 1)
        # With Automatic there is no note, so the reason is still said, once.
        plain = {'method': 'lead-in', 'passed_over': 'it is H.264', 'preference_note': None}
        [line] = lines_for(plain, 'automatic')
        self.assertIn('a re-compressed start was not used, because it is H.264', line)


if __name__ == '__main__':
    unittest.main()
