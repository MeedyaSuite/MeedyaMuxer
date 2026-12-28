# Tests for the #440 C31 clean-ups in remux_helper.py: the shared first-packet query and the public mp4_edits accessors.
# Copyright © 2026 MWBM Partners. All rights reserved.

# These pin that the clean-ups changed no behaviour: delayed_aac_start and delayed_dolby_start still give the same answers
# through the one shared query, and remux_helper reaches the movie's tracks through mp4_edits' public names.
import sys  # sys puts the repository's src folder on the import path.
# unittest is the standard test framework.
import unittest
# Fraction gives exact packet times, so a comparison never fails on float rounding.
from fractions import Fraction
# Path builds the file locations.
from pathlib import Path
# patch replaces ffprobe and the tool runner with fakes, so no real program runs.
from unittest.mock import patch

# Make src/ importable: the worker modules are not an installed package.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))

# mp4_edits is checked for its public accessor names.
import mp4_edits
# remux_helper is the worker whose clean-ups these tests pin.
import remux_helper as worker


# Run a function with a fake ffprobe reply. Inputs: the function, a start time text, the reply's packets.
def ask(function, start, packets):
    # A minimal ffprobe stream record: the index, the start time under test and a 48 kHz rate for the skip-sample maths.
    stream = {'index': 1, 'start_time': start, 'sample_rate': '48000'}
    # Fake the tool lookup and the run, so the reply is the JSON built from the given packets and no ffprobe is needed.
    with patch.object(worker, 'tool', return_value='ffprobe'), \
            patch.object(worker, 'run', return_value=worker.json.dumps({'packets': packets})) as run:
        # Return the function's answer and the mock, so a test can check whether ffprobe was called.
        return function(Path('a.mkv'), stream), run


# Tests of the shared first-packet query and the two functions that use it.
class FirstPacketTests(unittest.TestCase):
    # No packets: no first packet to report.
    # An empty packet list gives no first packet.
    def test_no_packets_gives_none(self):
        # Index 0 is the answer; [1] (the mock) is ignored here.
        self.assertIsNone(ask(lambda p, s: worker.first_packet_skip(p, s), '0.1', [])[0])

    # The time and the first non-zero skip are returned; a missing time is zero.
    def test_time_and_skip(self):
        # Two skip entries: the first is 0 and must be passed over, the second (1024) is the real skip.
        packets = [{'pts_time': '-0.021333', 'side_data_list': [{'skip_samples': 0}, {'skip_samples': 1024}]}]
        # A negative first packet time and the first non-zero skip are both returned.
        self.assertEqual(ask(lambda p, s: worker.first_packet_skip(p, s), '0.1', packets)[0],
                         (Fraction('-0.021333'), 1024))
        # A packet with no time reads as zero and no skip.
        self.assertEqual(ask(lambda p, s: worker.first_packet_skip(p, s), '0.1', [{}])[0], (Fraction(0), None))

    # AAC: a positive start with a first packet before zero and skipped samples is kept; everything else is None.
    def test_aac_start(self):
        # One packet before zero with 1024 skipped samples: the shape of a delayed AAC start.
        packets = [{'pts_time': '-0.021333', 'side_data_list': [{'skip_samples': 1024}]}]
        # The stream start (0.1) is kept together with the skip in seconds: 1024 samples at 48000 Hz.
        self.assertEqual(ask(worker.delayed_aac_start, '0.1', packets)[0], (Fraction('0.1'), Fraction(1024, 48000)))
        # A first packet at 0.0 is not before zero, so there is nothing delayed to report.
        self.assertIsNone(ask(worker.delayed_aac_start, '0.1', [dict(packets[0], pts_time='0.0')])[0])
        # No packets at all gives None.
        self.assertIsNone(ask(worker.delayed_aac_start, '0.1', [])[0])
        # A negative time with no skipped samples gives None.
        self.assertIsNone(ask(worker.delayed_aac_start, '0.1', [{'pts_time': '-0.02'}])[0])

    # A start of zero or less asks nothing of FFprobe, for both functions.
    def test_zero_start_does_not_run_ffprobe(self):
        # Both functions share the early exit, so both are tried.
        for function in (worker.delayed_aac_start, worker.delayed_dolby_start):
            # Ask with a start of zero and no packets, keeping the mock to inspect.
            result, run = ask(function, '0.000000', [])
            # The answer is None.
            self.assertIsNone(result)
            # ffprobe must not have been started: a zero start cannot be delayed.
            run.assert_not_called()


# Tests that the public track accessors are the same functions as the private ones.
class PublicAccessorTests(unittest.TestCase):
    # Test: the public names are the very same function objects.
    def test_same_functions(self):
        # movie_tracks is the old private _tracks under a public name.
        self.assertIs(mp4_edits.movie_tracks, mp4_edits._tracks)
        # track_number is the old private _track_number under a public name.
        self.assertIs(mp4_edits.track_number, mp4_edits._track_number)

    # Test: remux_helper no longer reaches into private names.
    def test_remux_helper_uses_no_private_name(self):
        # Read the worker's source as text from the repository's src folder.
        text = (Path(__file__).resolve().parents[1] / 'src' / 'engine' / 'remux_helper.py').read_text(encoding='utf-8')
        # The private track list name must be gone.
        self.assertNotIn('mp4_edits._tracks', text)
        # The private track number name must be gone.
        self.assertNotIn('mp4_edits._track_number', text)
        # A removed dead name must not come back.
        self.assertNotIn('opus_only', text)


# Run the tests when the file is run directly.
if __name__ == '__main__':
    # unittest's own runner.
    unittest.main()
