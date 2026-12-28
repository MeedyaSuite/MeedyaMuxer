# Tests for the CEA frame rate chooser (build 80): a Matroska-made MP4 reported 100/1 for a 25 fps film.
import sys
import unittest
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'src' / 'engine'))
import caption_tracks  # noqa: E402


class CeaRate(unittest.TestCase):
    def test_exact_real_rate_kept(self):
        self.assertEqual(caption_tracks.cea_frame_rate(Fraction(25), Fraction(2485, 100)), Fraction(25))

    def test_wrong_real_rate_uses_average(self):
        # The reported case: real rate 100/1, average 12475/502 (24.85).
        self.assertEqual(caption_tracks.cea_frame_rate(Fraction(100), Fraction(12475, 502)), Fraction(25))

    def test_ntsc_stays_exact(self):
        self.assertEqual(caption_tracks.cea_frame_rate(Fraction(24000, 1001)), Fraction(24000, 1001))

    def test_ambiguous_close_rates_refused(self):
        # 23.86 is within 1% of both 24 and 23.976: no guess.
        self.assertIsNone(caption_tracks.cea_frame_rate(Fraction(100), Fraction(2386, 100)))

    def test_far_rate_refused(self):
        self.assertIsNone(caption_tracks.cea_frame_rate(Fraction(100), Fraction(15)))
        self.assertIsNone(caption_tracks.cea_frame_rate(None, Fraction(0)))



class VersionLine(unittest.TestCase):
    def test_version_from_environment(self):
        import os
        from unittest import mock
        import remux_helper
        with mock.patch.dict(os.environ, {'MEEDYA_APP_VERSION': 'v0.29.0', 'MEEDYA_APP_BUILD': '80'}):
            self.assertEqual(remux_helper.app_version_line(), 'MeedyaMuxer v0.29.0 · build 80')
        with mock.patch.dict(os.environ, {'MEEDYA_APP_VERSION': 'v0.28.1 · build 79'}):
            self.assertEqual(remux_helper.app_version_line(), 'MeedyaMuxer v0.28.1 · build 79')


if __name__ == '__main__':
    unittest.main()
