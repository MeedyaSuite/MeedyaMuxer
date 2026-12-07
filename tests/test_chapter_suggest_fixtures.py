# The generated clips for the suggest-chapters tests prove themselves before any test relies on them (#294, package S1).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Picture count, strictly rising time stamps, truth records that match the files, and the whole set made quickly.

HOME and TMPDIR must be scratch folders when this runs. Skipped without FFmpeg and FFprobe."""
# time.monotonic times the clip generation; Path and sys put tests/ on the import path for the fixture module.
from pathlib import Path
# sys: its path list is edited below so the fixture module can be found.
import sys
# time: gives the monotonic clock used to time the clip generation.
import time
# unittest: the test framework that runs the class below.
import unittest

# Put tests/ on the import path so chapter_suggest_fixtures (the generator being checked) can be imported.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# The module that builds and checks the generated clips; imported after the path edit so it resolves.
import chapter_suggest_fixtures as fx


# Fixtures protects the generated test clips that all the Suggest Chapters tests rely on. If a clip had the wrong
# number of pictures, repeated time stamps or a truth record that disagrees with the file, every later test would
# produce misleading failures, so the clips are checked first. Needs FFmpeg and FFprobe.
@unittest.skipUnless(fx.AVAILABLE, 'FFmpeg and FFprobe are needed')
class Fixtures(unittest.TestCase):
    # Build (or fetch from the per-run cache) the whole clip set once, and record how long that took.
    @classmethod
    def setUpClass(cls):
        # Monotonic clock: unaffected by the system clock changing during the run.
        started = time.monotonic()
        # fx.shared() builds the clip set once per run, or returns the cached set, as a dict of name to (path, truth record).
        cls.clips = fx.shared()
        # Elapsed seconds, read by the speed test below; a cached set makes this near zero.
        cls.seconds = time.monotonic() - started

    # Scenario: the clip set must be ready within 30 seconds. Failure means generation became too slow for the
    # test run (or the machine is overloaded); it is not a correctness failure of the clips.
    def test_the_set_is_made_in_well_under_thirty_seconds(self):
        # Another test module may have made the set already; then it took none of this test's time.
        self.assertLess(self.seconds, 30)

    # Scenario: for each clip that has pictures, probe the file. fx.check itself rejects repeated or falling time stamps;
    # this test also compares the count to the plan. Failure means a generated clip is damaged or the plan changed.
    def test_every_picture_clip_has_the_planned_picture_count_and_rising_stamps(self):
        # Walk every generated clip with its file path and its truth record (the plan the generator recorded).
        for name, (path, truth) in self.clips.items():
            # Sound-only clips have no 'frames' entry in their truth record.
            if 'frames' in truth:
                # Picture time stamps in seconds, from FFprobe.
                times = fx.check(path)
                # The probed picture count must equal the planned count fx.FRAMES; the name is the failure message so the bad clip is identified.
                self.assertEqual(len(times), fx.FRAMES, name)

    # Scenario: compare the clip names to the expected sets: picture clips named by frame rate and container, and
    # sound clips named by codec. Failure means a clip was dropped or renamed and tests that look it up would KeyError.
    def test_the_three_rates_and_two_containers_are_all_there(self):
        # Picture clips start with the frame rate digit.
        self.assertEqual({name for name in self.clips if name[0].isdigit()},
                         {'25-mkv', '25-mp4', '23.976-mkv', '29.97-mp4'})
        # Sound clips start with the word sound.
        self.assertEqual({name for name in self.clips if name.startswith('sound')},
                         {'sound-flac', 'sound-mp3', 'sound-aac'})

    # Scenario: for each picture clip, the recorded truth time of every planted cut must equal the real time of that
    # picture in the file (rounded to whole nanoseconds), and the black run must have a positive length. Failure
    # means the truth record and the file disagree, so tests that expect cuts at the truth times could never pass.
    def test_truth_cut_times_are_the_files_own_picture_times(self):
        # Walk every clip again; sound-only clips are skipped just below.
        for name, (path, truth) in self.clips.items():
            # Skip sound-only clips.
            if 'frames' not in truth:
                # Sound clips have nothing to compare, so move on to the next clip.
                continue
            # Time of every picture in seconds.
            times = fx.picture_times(path)
            # Pair each cut's picture index with its recorded time in nanoseconds.
            for index, nanoseconds in zip(truth['cuts'], truth['cutTimesNs']):
                # Compare the file's real picture time (seconds to whole nanoseconds) with the recorded truth time; a mismatch names the clip.
                self.assertEqual(round(times[index] * 1_000_000_000), nanoseconds, name)
            # The black run is the 50 pictures 500 to 549, so it lasts 50 picture steps.
            self.assertGreater(truth['blackEndNs'], truth['blackStartNs'])

    # Scenario: ask the checker to expect one more picture than the file has. It must raise AssertionError; if it
    # does not, the checker could not detect a clip that lost a picture and the other checks here would be worthless.
    def test_a_clip_that_lost_a_picture_is_refused(self):
        # Any picture clip will do; the truth record is not needed, hence the underscore.
        path, _ = self.clips['25-mkv']
        # assertRaises passes only if the block raises AssertionError, proving the checker really detects a missing picture.
        with self.assertRaises(AssertionError):
            # Ask the checker for one more picture than the file holds; it must refuse.
            fx.check(path, frames=fx.FRAMES + 1)


# Lets the file be run directly with python3 as well as through unittest discovery.
if __name__ == '__main__':
    # Run this file's tests through unittest when started directly.
    unittest.main()
