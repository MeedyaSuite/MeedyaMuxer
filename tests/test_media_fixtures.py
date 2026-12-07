# Prove that the test support itself finds every picture and places sound correctly.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Checks of the generated fixtures, the sample matching and the Apple check. Skipped without the tools."""
# array('h') holds 16-bit signed sound samples compactly.
from array import array
# Path for the temporary clip location and the tests folder.
from pathlib import Path
# random makes a repeatable noise signal for the sound-matching test.
import random
# sys edits the import path.
import sys
# tempfile provides a folder removed after the test.
import tempfile
# unittest is the test framework.
import unittest

# Put the tests folder first so the helper modules next to this file import.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Helper that decodes a clip with Apple's AVFoundation through a small Swift program.
import apple_check
# Helper that generates test clips with FFmpeg and compares picture/sound.
import media_fixtures as media


# Protects media.find_sound, the routine other tests use to line up two sound tracks. If it
# were wrong, every sync test built on it could pass or fail for the wrong reason.
class SoundMatchingTests(unittest.TestCase):
    # Scenario: the same noise delayed by several known amounts. Failure means the matcher
    # reports the wrong shift or a non-zero difference for an exact copy.
    def test_a_shifted_copy_is_found_with_its_shift(self):
        # Fixed seed so the noise, and therefore the test, is repeatable.
        random.seed(5)
        # 12000 random 16-bit samples as the reference sound.
        source = array('h', (random.randint(-9000, 9000) for _ in range(12000)))
        # Shifts in samples: none, small, negative and large.
        for shift in (0, 7, -250, 1024):
            # Prepend 4000 silent samples (8000 bytes) so there is room to search either side.
            moved = array('h', bytes(8000)) + source
            # The matcher must report exactly the shift and zero difference.
            self.assertEqual(media.find_sound(source, 5000, moved, 5000 + 4000 - shift), (shift, 0.0))


# Skip the class when FFmpeg is missing, since it makes the clip.
@unittest.skipUnless(media.FFMPEG, 'FFmpeg is not installed')
# Protects the Apple-side decoding check: AVFoundation (Apple's media framework) must see
# every picture and the sound in the same place as FFmpeg does. Failure means the test
# support, or a file's Apple compatibility, is broken.
class AppleCheckTests(unittest.TestCase):
    # Skip when the Swift compiler is missing, as the check program is compiled on the fly.
    @unittest.skipUnless(apple_check.SWIFTC, 'swiftc is not installed')
    # Scenario: a 120-picture H.264 clip is decoded by AVFoundation. Failure means pictures are
    # missing, in a different order, mistimed, or the sound is offset.
    def test_avfoundation_finds_every_picture_and_sound_in_place(self):
        # Scratch folder removed afterwards.
        with tempfile.TemporaryDirectory() as folder:
            # Generate the H.264 test clip in it.
            clip = media.make_clip(Path(folder, 'clip.mp4'), media.H264)
            # Sound sampling rate for this kind of clip.
            rate = media.KINDS[media.H264][1]
            # Decode with AVFoundation: pictures as (time, whole-frame hash, brightness hash) plus the sound samples.
            pictures, sound = apple_check.decode(clip, rate)
            # H.264 decoding is exact, so Apple's brightness planes must be FFmpeg's, picture for picture.
            # FFmpeg's own brightness hash of every picture.
            expected = media.picture_hashes(clip, brightness=True)
            # All 120 pictures differ, so the order check is meaningful.
            self.assertEqual(len(set(expected)), 120)
            # Apple's pictures match FFmpeg's, one for one and in order.
            self.assertEqual([brightness for _, _, brightness in pictures], expected)
            # No picture was repeated or dropped.
            self.assertEqual(len({whole for _, whole, _ in pictures}), 120)
            # Check each picture's time stamp.
            for number, (time, _, _) in enumerate(pictures):
                # Frame n is at n/30 s (30 frames per second).
                self.assertAlmostEqual(time, number / 30, places=5)
            # FFmpeg's reference sound samples.
            source = media.timed_sound(clip, rate)
            # Compare the sound at three places in the clip.
            for offset in (0.5, 2.0, 3.5):
                # Search for the best alignment near that point.
                lag, difference = media.find_sound(source, round(offset * rate), sound, round(offset * rate))
                # Apple's sound must be exactly in step.
                self.assertEqual(lag, 0, f'at {offset} s, mean difference {difference}')
                # The remaining sample difference must be small.
                self.assertLess(difference, 50)


# Run the tests when this file is executed directly.
if __name__ == '__main__':
    unittest.main()
