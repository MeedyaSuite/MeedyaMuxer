# The join check compares what a section's last sound packet PLAYS, not how long it is stored as (D-201).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""verify_join_packets with made-up packet lists: no media tools needed.

FFmpeg 9.1 and Apple's encoder store a track's last sound packet as one whole frame with the end padding marked;
MKVToolNix may store only the part that plays, with the same mark. Both play the same samples, so the join check must
accept that, and must still refuse a packet whose played length really differs.
"""
from fractions import Fraction
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import remux_helper as worker

RATE = 48000


def seconds(samples):
    return f'{float(Fraction(samples, RATE)):.9f}'


def streams(codec):
    return [{'index': 0, 'codec_type': 'video', 'codec_name': 'hevc'},
            {'index': 1, 'codec_type': 'audio', 'codec_name': codec, 'sample_rate': str(RATE)}]


def packets(frame, last, padding, count=3):
    """Video packet, then `count` sound packets of one frame whose last one is stored `last` samples long."""
    rows = [(0, {'pts_time': '0.000000', 'duration_time': '0.040000', 'data_hash': 'v', 'flags': 'K_'})]
    for number in range(count):
        stored = last if number == count - 1 else frame
        rows.append((1, {'pts_time': seconds(number * frame), 'duration_time': seconds(stored),
                         'data_hash': f'a{number}', 'discard_padding': str(padding if number == count - 1 else 0)}))
    return rows


def check(codec, frame, source_rows, output_rows, ended=None):
    def scan(path, consume, hashed=True, window=None):
        for index, row in (source_rows if path.name == 'source.mp4' else output_rows):
            consume(index, dict(row))

    with tempfile.TemporaryDirectory() as folder, \
            patch.object(worker, 'scan_join_packets', scan), \
            patch.object(worker, 'probe', lambda path: {'streams': streams(codec)}), \
            patch.object(worker, 'sound_frame_length', lambda path, track: frame):
        worker.verify_join_packets([Path('source.mp4')], Path('joined.mkv'), [{'streams': streams(codec)}],
                                   Path(folder), ended=ended)


class PlayedLengthTests(unittest.TestCase):
    def test_a_whole_frame_and_the_part_that_plays_are_the_same_sound(self):
        # 9.1 and Apple store 1024 samples with 256 of padding; MKVToolNix stores the 768 that play, same mark.
        check('aac', 1024, packets(1024, 1024, 256), packets(1024, 768, 256))
        check('aac', 1024, packets(1024, 768, 256), packets(1024, 1024, 256))

    def test_ac3_whole_frame_and_played_part_are_the_same_sound(self):
        check('ac3', 1536, packets(1536, 1536, 1280), packets(1536, 256, 1280))

    def test_a_packet_stored_the_same_way_passes(self):
        check('aac', 1024, packets(1024, 1024, 256), packets(1024, 1024, 256))

    def test_a_genuinely_shortened_last_packet_is_refused(self):
        for codec, frame, padding in (('aac', 1024, 256), ('ac3', 1536, 1280)):
            for kept in (frame - padding - 200, frame - padding - 1000, 100):
                with self.subTest(codec=codec, kept=kept), self.assertRaisesRegex(ValueError, 'packet duration in track 2'):
                    check(codec, frame, packets(frame, frame, padding), packets(frame, kept, padding))

    def test_a_genuinely_lengthened_last_packet_is_refused(self):
        # Played 768 in the source; 900 stored in the join (not a whole frame, so all of it plays).
        with self.assertRaisesRegex(ValueError, 'packet duration in track 2'):
            check('aac', 1024, packets(1024, 1024, 256), packets(1024, 900, 256))
        with self.assertRaisesRegex(ValueError, 'packet duration in track 2'):
            check('ac3', 1536, packets(1536, 256, 1280), packets(1536, 400, 1280))

    def test_a_padding_free_change_is_still_refused_for_ac3(self):
        with self.assertRaisesRegex(ValueError, 'packet duration in track 2'):
            check('ac3', 1536, packets(1536, 1000, 0), packets(1536, 1536, 0))

    def test_a_changed_padding_mark_is_still_refused(self):
        with self.assertRaisesRegex(ValueError, 'priming or end padding'):
            check('aac', 1024, packets(1024, 1024, 256), packets(1024, 768, 512))

    def test_a_difference_in_an_earlier_packet_is_never_forgiven(self):
        output = packets(1024, 1024, 256)
        output[1][1]['duration_time'] = seconds(700)
        with self.assertRaisesRegex(ValueError, 'packet duration in track 2'):
            check('aac', 1024, packets(1024, 1024, 256), output)

    def test_the_older_short_to_whole_case_still_says_what_was_added(self):
        ended = {}
        check('aac', 1024, packets(1024, 768, 256), packets(1024, 1024, 256), ended)
        self.assertEqual(ended, {(0, 1): 256})
        ended = {}
        check('aac', 1024, packets(1024, 1024, 256), packets(1024, 768, 256), ended)
        self.assertEqual(ended, {})


if __name__ == '__main__':
    unittest.main()
