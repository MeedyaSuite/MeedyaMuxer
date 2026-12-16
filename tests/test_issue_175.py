# Check the standard turn offset in joins (#175 placement).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Described clips. Nothing is played."""
# Path is used to give the clip names; sys edits the import path; unittest is the framework.
from pathlib import Path
# sys.path is edited next.
import sys
# unittest supplies TestCase.
import unittest

# Put the project src folder first so the code under test is imported.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Put the tests folder on the path so the helper below can be imported.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# remux_helper is the worker program, the code under test.
import remux_helper as worker
# video builds a described video-track dictionary (no real file) with a given turn matrix.
from test_lesser_findings import video


# Helper: a described video track with the given 3x3 turn matrix (nine numbers) and picture size.
def turned(matrix, width=1920, height=1080):
    # Take the base track and set its width and height.
    return dict(video(matrix=matrix), width=width, height=height)


# Tests for how joins treat clips that are turned by a quarter turn. They protect the rule (#175) that the standard offset in the turn matrix is not a different placement;
# a failure means clips from an iPhone and from FFmpeg are refused for joining, or a real difference is missed.
class PlacementWithTurns(unittest.TestCase):
    # Helper: describe one clip per given video track and ask the worker whether they can be joined (it raises ValueError when not).
    def read(self, *tracks):
        # One described movie per track, with no container details.
        movies = [{'streams': [track], 'format': {}} for track in tracks]
        # Run the placement check over the named clips and movies.
        worker.refuse_mixed_placement([Path(f'clip{n}.mov') for n in range(len(movies))], movies)

    # A quarter turn: what an iPhone writes (offset 1080 across) and what FFmpeg writes (none).
    # A quarter turn as an iPhone writes it: the last row holds an offset of 1080 across.
    iphone = (0, 1, 0, -1, 0, 0, 1080, 0, 1)
    # The same quarter turn as FFmpeg writes it: no offset.
    ffmpeg = (0, 1, 0, -1, 0, 0, 0, 0, 1)

    # Scenario: iPhone-style and FFmpeg-style turned clips are judged the same placement in every order. A failure means such clips are refused for a join.
    def test_an_iphone_portrait_clip_joins_one_turned_by_ffmpeg(self):
        # iPhone clip then FFmpeg clip must pass (no exception).
        self.read(turned(self.iphone), turned(self.ffmpeg))
        # The other order must pass too.
        self.read(turned(self.ffmpeg), turned(self.iphone))
        # Two iPhone clips must pass.
        self.read(turned(self.iphone), turned(self.iphone))

    # Scenario: the standard offset for a turn is computed for a quarter turn, a half turn and no turn. A failure means the rule cannot tell a standard offset from a real shift.
    def test_the_standard_offset_is_found_for_each_turn(self):
        # Convert a matrix to the 16.16 fixed-point integers that MP4 stores (65536 is 1.0).
        numbers = lambda m: [round(v * 65536) for v in m]
        # A quarter turn gives an offset of (1080, 0).
        self.assertEqual(worker.standard_turn_offset(numbers(self.iphone), 1920, 1080), (1080, 0))
        # A half turn gives (width, height).
        self.assertEqual(worker.standard_turn_offset(numbers((-1, 0, 0, 0, -1, 0, 0, 0, 1)), 1920, 1080), (1920, 1080))
        # No turn gives (0, 0).
        self.assertEqual(worker.standard_turn_offset(numbers((1, 0, 0, 0, 1, 0, 0, 0, 1)), 1920, 1080), (0, 0))

    # Scenario: an offset that differs from the standard one by 100 across or 40 down is a real different placement and is refused. A failure means real shifts are ignored.
    def test_an_offset_beyond_the_standard_one_is_still_a_different_placement(self):
        # A clip shifted 100 pixels extra across must be refused.
        with self.assertRaises(ValueError):
            # Compare the iPhone clip with an extra-shifted one.
            self.read(turned(self.iphone), turned((0, 1, 0, -1, 0, 0, 1180, 0, 1)))
        # A clip shifted 40 pixels down must be refused too.
        with self.assertRaises(ValueError):
            # Compare the iPhone clip with a downward-shifted one.
            self.read(turned(self.iphone), turned((0, 1, 0, -1, 0, 0, 1080, 40, 1)))


# Run the tests when the file is executed directly.
if __name__ == '__main__':
    # unittest.main discovers and runs the classes above.
    unittest.main()
