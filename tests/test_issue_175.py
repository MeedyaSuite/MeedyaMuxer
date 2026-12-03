# Check the standard turn offset in joins (#175 placement).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Described clips. Nothing is played."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import remux_helper as worker
from test_lesser_findings import video


def turned(matrix, width=1920, height=1080):
    return dict(video(matrix=matrix), width=width, height=height)


class PlacementWithTurns(unittest.TestCase):
    def read(self, *tracks):
        movies = [{'streams': [track], 'format': {}} for track in tracks]
        worker.refuse_mixed_placement([Path(f'clip{n}.mov') for n in range(len(movies))], movies)

    # A quarter turn: what an iPhone writes (offset 1080 across) and what FFmpeg writes (none).
    iphone = (0, 1, 0, -1, 0, 0, 1080, 0, 1)
    ffmpeg = (0, 1, 0, -1, 0, 0, 0, 0, 1)

    def test_an_iphone_portrait_clip_joins_one_turned_by_ffmpeg(self):
        self.read(turned(self.iphone), turned(self.ffmpeg))
        self.read(turned(self.ffmpeg), turned(self.iphone))
        self.read(turned(self.iphone), turned(self.iphone))

    def test_the_standard_offset_is_found_for_each_turn(self):
        numbers = lambda m: [round(v * 65536) for v in m]
        self.assertEqual(worker.standard_turn_offset(numbers(self.iphone), 1920, 1080), (1080, 0))
        self.assertEqual(worker.standard_turn_offset(numbers((-1, 0, 0, 0, -1, 0, 0, 0, 1)), 1920, 1080), (1920, 1080))
        self.assertEqual(worker.standard_turn_offset(numbers((1, 0, 0, 0, 1, 0, 0, 0, 1)), 1920, 1080), (0, 0))

    def test_an_offset_beyond_the_standard_one_is_still_a_different_placement(self):
        with self.assertRaises(ValueError):
            self.read(turned(self.iphone), turned((0, 1, 0, -1, 0, 0, 1180, 0, 1)))
        with self.assertRaises(ValueError):
            self.read(turned(self.iphone), turned((0, 1, 0, -1, 0, 0, 1080, 40, 1)))


if __name__ == '__main__':
    unittest.main()
