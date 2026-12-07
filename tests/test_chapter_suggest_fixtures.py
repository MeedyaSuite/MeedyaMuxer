# The generated clips for the suggest-chapters tests prove themselves before any test relies on them (#294, package S1).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Picture count, strictly rising time stamps, truth records that match the files, and the whole set made quickly.

HOME and TMPDIR must be scratch folders when this runs. Skipped without FFmpeg and FFprobe."""
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import chapter_suggest_fixtures as fx


@unittest.skipUnless(fx.AVAILABLE, 'FFmpeg and FFprobe are needed')
class Fixtures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        started = time.monotonic()
        cls.clips = fx.shared()
        cls.seconds = time.monotonic() - started

    def test_the_set_is_made_in_well_under_thirty_seconds(self):
        # Another test module may have made the set already; then it took none of this test's time.
        self.assertLess(self.seconds, 30)

    def test_every_picture_clip_has_the_planned_picture_count_and_rising_stamps(self):
        for name, (path, truth) in self.clips.items():
            if 'frames' in truth:
                times = fx.check(path)
                self.assertEqual(len(times), fx.FRAMES, name)

    def test_the_three_rates_and_two_containers_are_all_there(self):
        self.assertEqual({name for name in self.clips if name[0].isdigit()},
                         {'25-mkv', '25-mp4', '23.976-mkv', '29.97-mp4'})
        self.assertEqual({name for name in self.clips if name.startswith('sound')},
                         {'sound-flac', 'sound-mp3', 'sound-aac'})

    def test_truth_cut_times_are_the_files_own_picture_times(self):
        for name, (path, truth) in self.clips.items():
            if 'frames' not in truth:
                continue
            times = fx.picture_times(path)
            for index, nanoseconds in zip(truth['cuts'], truth['cutTimesNs']):
                self.assertEqual(round(times[index] * 1_000_000_000), nanoseconds, name)
            # The black run is the 50 pictures 500 to 549, so it lasts 50 picture steps.
            self.assertGreater(truth['blackEndNs'], truth['blackStartNs'])

    def test_a_clip_that_lost_a_picture_is_refused(self):
        path, _ = self.clips['25-mkv']
        with self.assertRaises(AssertionError):
            fx.check(path, frames=fx.FRAMES + 1)


if __name__ == '__main__':
    unittest.main()
