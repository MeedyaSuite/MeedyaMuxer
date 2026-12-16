# The join check compares what a section's last sound packet PLAYS, not how long it is stored as (D-201).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""verify_join_packets with made-up packet lists: no media tools needed.

FFmpeg 9.1 and Apple's encoder store a track's last sound packet as one whole frame with the end padding marked;
MKVToolNix may store only the part that plays, with the same mark. Both play the same samples, so the join check must
accept that, and must still refuse a packet whose played length really differs.
"""
# Fraction does exact arithmetic, so sample counts convert to seconds without rounding surprises.
from fractions import Fraction
# Path is the object-style file path.
from pathlib import Path
# sys.path is edited next.
import sys
# tempfile makes the scratch folder passed to the check.
import tempfile
# unittest is the test framework.
import unittest
# patch swaps the worker's scanning functions for fakes during a call.
from unittest.mock import patch

# Put the project src folder first so the code under test is imported.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Put the tests folder on the path as well.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# remux_helper is the worker program that runs verify_join_packets.
import remux_helper as worker

# RATE is the sound sample rate used by every test: 48000 samples a second.
RATE = 48000


# Helper: convert a sample count to a seconds text with nine decimals, the way ffprobe prints packet times.
def seconds(samples):
    # Divide exactly, convert to a float and format with nine decimal places.
    return f'{float(Fraction(samples, RATE)):.9f}'


# Helper: the stream list of a made-up file: stream 0 is HEVC video and stream 1 is audio of the given codec (track 2 in people's counting).
def streams(codec):
    # Two dictionaries, as ffprobe would describe them.
    return [{'index': 0, 'codec_type': 'video', 'codec_name': 'hevc'},
            {'index': 1, 'codec_type': 'audio', 'codec_name': codec, 'sample_rate': str(RATE)}]


# Helper: build a made-up packet list for one video packet and `count` sound packets of `frame` samples, the last one stored `last` samples long.
def packets(frame, last, padding, count=3):
    """Video packet, then `count` sound packets of one frame whose last one is stored `last` samples long."""
    # The first row is one video packet (stream index 0) with a start time, duration, hash and key-frame flags.
    rows = [(0, {'pts_time': '0.000000', 'duration_time': '0.040000', 'data_hash': 'v', 'flags': 'K_'})]
    # One row per sound packet.
    for number in range(count):
        # Only the last packet may be stored shorter or longer than a whole frame.
        stored = last if number == count - 1 else frame
        # Add a sound packet (stream index 1) with its start, stored duration, a distinct hash and its end-padding mark (only the last has padding).
        rows.append((1, {'pts_time': seconds(number * frame), 'duration_time': seconds(stored),
                         'data_hash': f'a{number}', 'discard_padding': str(padding if number == count - 1 else 0)}))
    # Return the list of (stream index, packet fields) pairs.
    return rows


# Helper: run verify_join_packets over made-up source and output packet lists with the real checking code and fake file scanning; raises ValueError when the check refuses.
def check(codec, frame, source_rows, output_rows, ended=None):
    # Fake packet scanner: feeds the made-up rows for the source or the output to the check instead of reading a file.
    def scan(path, consume, hashed=True, window=None):
        # Pick the source rows for source.mp4 and the output rows for anything else.
        for index, row in (source_rows if path.name == 'source.mp4' else output_rows):
            # Hand the check a copy of each row, so the check cannot change the test data.
            consume(index, dict(row))

    # Patch the scanner, the probe and the frame length with fakes, and give the check a scratch folder; one with-statement holds all four.
    with tempfile.TemporaryDirectory() as folder, \
            patch.object(worker, 'scan_join_packets', scan), \
            patch.object(worker, 'probe', lambda path: {'streams': streams(codec)}), \
            patch.object(worker, 'sound_frame_length', lambda path, track: frame):
        # Run the real check with one source, the joined output and the scratch folder; ended collects the padding that was added at section ends.
        worker.verify_join_packets([Path('source.mp4')], Path('joined.mkv'), [{'streams': streams(codec)}],
                                   Path(folder), ended=ended)


# Tests that the join check compares what the last sound packet PLAYS, not how long it is stored (D-201). They protect that a whole frame with padding and
# the played part alone count as the same sound, while a real difference is still refused; a failure means false refusals of good joins or missed damage.
class PlayedLengthTests(unittest.TestCase):
    # Scenario: AAC stores 1024 samples with 256 of padding in one file and the 768 that play in the other; both orders must pass. A failure means harmless storage differences stop joins.
    def test_a_whole_frame_and_the_part_that_plays_are_the_same_sound(self):
        # 9.1 and Apple store 1024 samples with 256 of padding; MKVToolNix stores the 768 that play, same mark.
        # Source stores the whole frame, output only the played part.
        check('aac', 1024, packets(1024, 1024, 256), packets(1024, 768, 256))
        # The reverse order.
        check('aac', 1024, packets(1024, 768, 256), packets(1024, 1024, 256))

    # Scenario: the same rule for AC-3 (1536 samples a frame, 1280 padding, 256 play). A failure means AC-3 joins are refused wrongly.
    def test_ac3_whole_frame_and_played_part_are_the_same_sound(self):
        # Whole frame against the 256 samples that play.
        check('ac3', 1536, packets(1536, 1536, 1280), packets(1536, 256, 1280))

    # Scenario: identical storage passes. A failure means even a plain join is refused.
    def test_a_packet_stored_the_same_way_passes(self):
        # Both sides store the whole frame.
        check('aac', 1024, packets(1024, 1024, 256), packets(1024, 1024, 256))

    # Scenario: a last packet that plays less than the source (200 or 1000 samples shorter, or only 100) is refused. A failure means real audio loss goes unnoticed.
    def test_a_genuinely_shortened_last_packet_is_refused(self):
        # Try AAC and AC-3 settings.
        for codec, frame, padding in (('aac', 1024, 256), ('ac3', 1536, 1280)):
            # Three stored lengths that are all shorter than the 768 or 256 samples that play.
            for kept in (frame - padding - 200, frame - padding - 1000, 100):
                # Report each case separately and expect a ValueError naming the packet duration in track 2.
                with self.subTest(codec=codec, kept=kept), self.assertRaisesRegex(ValueError, 'packet duration in track 2'):
                    # Source stores the whole frame; the output stores too little.
                    check(codec, frame, packets(frame, frame, padding), packets(frame, kept, padding))

    # Scenario: an output that plays more than the source (900 stored, not a whole frame, so all of it plays) is refused. A failure means added sound goes unnoticed.
    def test_a_genuinely_lengthened_last_packet_is_refused(self):
        # Played 768 in the source; 900 stored in the join (not a whole frame, so all of it plays).
        # The AAC case must be refused.
        with self.assertRaisesRegex(ValueError, 'packet duration in track 2'):
            # Source plays 768 samples; output stores 900.
            check('aac', 1024, packets(1024, 1024, 256), packets(1024, 900, 256))
        # The AC-3 case must be refused.
        with self.assertRaisesRegex(ValueError, 'packet duration in track 2'):
            # Source plays 256 samples; output stores 400.
            check('ac3', 1536, packets(1536, 256, 1280), packets(1536, 400, 1280))

    # Scenario: with no padding mark, a last packet that is shorter or longer is a real change and is refused. A failure means silent length changes pass.
    def test_a_padding_free_change_is_still_refused_for_ac3(self):
        # A refusal naming the packet duration is expected.
        with self.assertRaisesRegex(ValueError, 'packet duration in track 2'):
            # Source stores 1000 samples, output a whole 1536, both with no padding.
            check('ac3', 1536, packets(1536, 1000, 0), packets(1536, 1536, 0))

    # Scenario: a different end-padding mark (256 against 512) is refused as a change of priming or end padding. A failure means a changed encoder delay goes unnoticed.
    def test_a_changed_padding_mark_is_still_refused(self):
        # A refusal naming priming or end padding is expected.
        with self.assertRaisesRegex(ValueError, 'priming or end padding'):
            # The output marks 512 samples of padding instead of 256.
            check('aac', 1024, packets(1024, 1024, 256), packets(1024, 768, 512))

    # Scenario: the leniency applies to the last packet only; a shorter earlier packet is refused. A failure means damage in the middle of a track slips through.
    def test_a_difference_in_an_earlier_packet_is_never_forgiven(self):
        # Start from an ordinary output.
        output = packets(1024, 1024, 256)
        # Shorten the first sound packet (row 1) to 700 samples.
        output[1][1]['duration_time'] = seconds(700)
        # A refusal is expected.
        with self.assertRaisesRegex(ValueError, 'packet duration in track 2'):
            # Compare the ordinary source with the damaged output.
            check('aac', 1024, packets(1024, 1024, 256), output)

    # Scenario: when a short last packet becomes a whole frame the check passes and records the 256 padding samples added at that section end, and in the other direction records nothing. A failure means the report of added padding is lost.
    def test_the_older_short_to_whole_case_still_says_what_was_added(self):
        # A dictionary the check fills with (file, track) to padding added.
        ended = {}
        # Source stores the short part, output the whole frame.
        check('aac', 1024, packets(1024, 768, 256), packets(1024, 1024, 256), ended)
        # The check records 256 samples added for file 0, stream 1.
        self.assertEqual(ended, {(0, 1): 256})
        # A fresh dictionary.
        ended = {}
        # Source stores the whole frame, output the short part.
        check('aac', 1024, packets(1024, 1024, 256), packets(1024, 768, 256), ended)
        # Nothing is recorded in this direction.
        self.assertEqual(ended, {})


# Run the tests when the file is executed directly.
if __name__ == '__main__':
    # unittest.main discovers and runs the classes above.
    unittest.main()
