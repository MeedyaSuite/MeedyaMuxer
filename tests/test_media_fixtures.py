# Prove that the test support itself finds every picture and places sound correctly.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Checks of the generated fixtures, the sample matching and the Apple check. Skipped without the tools."""
from array import array
from pathlib import Path
import random
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import apple_check
import media_fixtures as media


class SoundMatchingTests(unittest.TestCase):
    def test_a_shifted_copy_is_found_with_its_shift(self):
        random.seed(5)
        source = array('h', (random.randint(-9000, 9000) for _ in range(12000)))
        for shift in (0, 7, -250, 1024):
            moved = array('h', bytes(8000)) + source
            self.assertEqual(media.find_sound(source, 5000, moved, 5000 + 4000 - shift), (shift, 0.0))


@unittest.skipUnless(media.FFMPEG, 'FFmpeg is not installed')
class AppleCheckTests(unittest.TestCase):
    @unittest.skipUnless(apple_check.SWIFTC, 'swiftc is not installed')
    def test_avfoundation_finds_every_picture_and_sound_in_place(self):
        with tempfile.TemporaryDirectory() as folder:
            clip = media.make_clip(Path(folder, 'clip.mp4'), media.H264)
            rate = media.KINDS[media.H264][1]
            pictures, sound = apple_check.decode(clip, rate)
            # H.264 decoding is exact, so Apple's brightness planes must be FFmpeg's, picture for picture.
            expected = media.picture_hashes(clip, brightness=True)
            self.assertEqual(len(set(expected)), 120)
            self.assertEqual([brightness for _, _, brightness in pictures], expected)
            self.assertEqual(len({whole for _, whole, _ in pictures}), 120)
            for number, (time, _, _) in enumerate(pictures):
                self.assertAlmostEqual(time, number / 30, places=5)
            source = media.timed_sound(clip, rate)
            for offset in (0.5, 2.0, 3.5):
                lag, difference = media.find_sound(source, round(offset * rate), sound, round(offset * rate))
                self.assertEqual(lag, 0, f'at {offset} s, mean difference {difference}')
                self.assertLess(difference, 50)


if __name__ == '__main__':
    unittest.main()
