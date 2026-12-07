# Tests for the #440 C31 clean-ups in remux_helper.py: the shared first-packet query and the public mp4_edits accessors.
# Copyright © 2026 MWBM Partners. All rights reserved.

# These pin that the clean-ups changed no behaviour: delayed_aac_start and delayed_dolby_start still give the same answers
# through the one shared query, and remux_helper reaches the movie's tracks through mp4_edits' public names.
import sys
import unittest
from fractions import Fraction
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

import mp4_edits
import remux_helper as worker


# Run a function with a fake ffprobe reply. Inputs: the function, a start time text, the reply's packets.
def ask(function, start, packets):
    stream = {'index': 1, 'start_time': start, 'sample_rate': '48000'}
    with patch.object(worker, 'tool', return_value='ffprobe'), \
            patch.object(worker, 'run', return_value=worker.json.dumps({'packets': packets})) as run:
        return function(Path('a.mkv'), stream), run


# Tests of the shared first-packet query and the two functions that use it.
class FirstPacketTests(unittest.TestCase):
    # No packets: no first packet to report.
    def test_no_packets_gives_none(self):
        self.assertIsNone(ask(lambda p, s: worker.first_packet_skip(p, s), '0.1', [])[0])

    # The time and the first non-zero skip are returned; a missing time is zero.
    def test_time_and_skip(self):
        packets = [{'pts_time': '-0.021333', 'side_data_list': [{'skip_samples': 0}, {'skip_samples': 1024}]}]
        self.assertEqual(ask(lambda p, s: worker.first_packet_skip(p, s), '0.1', packets)[0],
                         (Fraction('-0.021333'), 1024))
        self.assertEqual(ask(lambda p, s: worker.first_packet_skip(p, s), '0.1', [{}])[0], (Fraction(0), None))

    # AAC: a positive start with a first packet before zero and skipped samples is kept; everything else is None.
    def test_aac_start(self):
        packets = [{'pts_time': '-0.021333', 'side_data_list': [{'skip_samples': 1024}]}]
        self.assertEqual(ask(worker.delayed_aac_start, '0.1', packets)[0], (Fraction('0.1'), Fraction(1024, 48000)))
        self.assertIsNone(ask(worker.delayed_aac_start, '0.1', [dict(packets[0], pts_time='0.0')])[0])
        self.assertIsNone(ask(worker.delayed_aac_start, '0.1', [])[0])
        self.assertIsNone(ask(worker.delayed_aac_start, '0.1', [{'pts_time': '-0.02'}])[0])

    # A start of zero or less asks nothing of FFprobe, for both functions.
    def test_zero_start_does_not_run_ffprobe(self):
        for function in (worker.delayed_aac_start, worker.delayed_dolby_start):
            result, run = ask(function, '0.000000', [])
            self.assertIsNone(result)
            run.assert_not_called()


# Tests that the public track accessors are the same functions as the private ones.
class PublicAccessorTests(unittest.TestCase):
    def test_same_functions(self):
        self.assertIs(mp4_edits.movie_tracks, mp4_edits._tracks)
        self.assertIs(mp4_edits.track_number, mp4_edits._track_number)

    def test_remux_helper_uses_no_private_name(self):
        text = (Path(__file__).resolve().parents[1] / 'src' / 'remux_helper.py').read_text(encoding='utf-8')
        self.assertNotIn('mp4_edits._tracks', text)
        self.assertNotIn('mp4_edits._track_number', text)
        self.assertNotIn('opus_only', text)


if __name__ == '__main__':
    unittest.main()
