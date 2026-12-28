# Tests for D-579: the MP4 and MOV sound-hole check looks only at the part of a trimmed clip that the cut copy holds (from the keyframe the start moves back to).
# Real (small, synthetic) clips made with FFmpeg; skipped where FFmpeg with the needed encoders or mkvmerge is missing.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html

"""A hole outside the kept part is not refused (check and job agree), a hole in it or between its keyframe and its start is, and every hole is carried."""
import subprocess
import sys
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(ROOT / 'tests'))
import remux_helper as worker
import test_join_per_track as per_track
from test_join_drift_forecast import make_clip
from test_join_nearly_equal_lengths import pick, printed_lines
from test_join_sound_hole_check import with_hole

AC3, MP3 = ('ac3', '5.1'), ('mp3', 'stereo')


class WindowRuleTests(unittest.TestCase):
    """sound_holes_in_kept_part: which holes the cut copy would hold. No media is read."""

    HOLE = (Fraction(24, 25), Fraction(1056, 1000), Fraction(1, 10))

    def test_a_clip_used_whole_holds_every_hole(self):
        self.assertEqual(worker.sound_holes_in_kept_part([self.HOLE], None), [self.HOLE])

    def test_a_hole_before_the_start_or_after_the_end_or_ending_the_kept_part_inside_it_is_not_held(self):
        for window in ((Fraction(5, 2), Fraction(4)), (Fraction(0), Fraction(1, 2)), (Fraction(0), Fraction(1))):
            self.assertEqual(worker.sound_holes_in_kept_part([self.HOLE], window, Fraction(window[0])), [], window)

    def test_a_hole_inside_the_start_or_between_the_keyframe_and_the_start_is_held(self):
        self.assertEqual(worker.sound_holes_in_kept_part([self.HOLE], (Fraction(0), Fraction(3))), [self.HOLE])
        self.assertEqual(worker.sound_holes_in_kept_part([self.HOLE], (Fraction(1), Fraction(3)), Fraction(1)), [self.HOLE])
        self.assertEqual(worker.sound_holes_in_kept_part([self.HOLE], (Fraction(6, 5), Fraction(3)), Fraction(1)), [self.HOLE])
        # Without the keyframe the hole before the start is not seen.
        self.assertEqual(worker.sound_holes_in_kept_part([self.HOLE], (Fraction(6, 5), Fraction(3))), [])


@unittest.skipUnless(per_track.READY, 'FFmpeg with the needed encoders and mkvmerge are required')
class KeptSectionHoleTests(unittest.TestCase):
    """run_join_check and run_join_job for MOV output with a clean clip and a clip whose Dolby sound has a gap at about 1.05 s."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.good = make_clip(cls.folder / 'good.mov', 6, [AC3, MP3], seed=5)
        cls.holey = with_hole(make_clip(cls.folder / 'raw.mov', 4, [AC3, MP3], seed=2), cls.folder / 'holey.mkv', 0)

    def both(self, trim):
        """(the check's refusal reason or None, whether the job made the file) for `trim` on the holey clip."""
        out = self.folder / 'out.mov'
        out.unlink(missing_ok=True)
        job = {'sources': [str(self.good), str(self.holey)], 'destination': str(out), 'trims': [{}, trim], 'startMode': 'keyframe',
               'mp4SoundDriftLimitMs': 20, 'mp4OverLimit': 'refuse'}
        refusal = pick(printed_lines(worker.run_join_check, dict(job), self.folder), 'MEEDYA_JOIN_REFUSED=')
        lines = printed_lines(worker.run_join_job, dict(job), self.folder)
        return (refusal or {}).get('reason'), out.exists(), (pick(lines, 'MEEDYA_JOIN_REFUSED=') or {}).get('reason')

    def test_a_hole_outside_the_kept_part_is_accepted_by_the_check_and_the_job(self):
        for trim in ({'start': '2.5', 'end': '4'}, {'start': '0', 'end': '0.5'}, {'start': '0', 'end': '1.0'}):
            with self.subTest(trim=trim):
                early, made, late = self.both(trim)
                self.assertIsNone(early)
                self.assertTrue(made, late)

    def test_a_hole_in_the_kept_part_or_just_before_its_start_is_refused_early_and_by_the_job(self):
        for trim in ({'start': '0', 'end': '3'}, {'start': '1.0', 'end': '3'}, {'start': '1.2', 'end': '3'}):
            with self.subTest(trim=trim):
                early, made, late = self.both(trim)
                self.assertTrue(early and 'has a hole' in early, early)
                self.assertFalse(made)
                self.assertTrue(late and 'has a hole' in late, late)

    def test_the_whole_clip_is_still_refused(self):
        early, made, _ = self.both({})
        self.assertTrue(early and 'has a hole' in early)
        self.assertFalse(made)


@unittest.skipUnless(per_track.READY, 'FFmpeg with the needed encoders and mkvmerge are required')
class EveryHoleIsCarriedTests(unittest.TestCase):
    """A clip with two holes: both are carried, and an early one outside the kept part does not hide the later one inside it."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        raw = make_clip(cls.folder / 'raw.mov', 6, [AC3, MP3], seed=2)
        cls.two = cls.folder / 'two.mkv'
        subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-y', '-i', str(raw), '-map', '0', '-c', 'copy', '-bsf:a:0',
                        "noise=drop='between(n,30,32)+between(n,130,132)'", str(cls.two)], check=True, capture_output=True)
        cls.movie = worker.join_probe(cls.two)

    def test_both_holes_are_carried(self):
        with self.assertRaises(ValueError):
            worker.check_join_sound_holes([self.two], [self.movie], [None])
        found = worker.packet_all_sound_holes(self.two, [1])[1]
        self.assertEqual(len(found), 2, found)

    def test_a_carried_early_hole_does_not_hide_a_later_one_inside_the_kept_part(self):
        # First a check of a window that holds neither hole's bytes of interest (it keeps only 2 to 4 s, between them): nothing is refused, and both holes are carried.
        carried = worker.check_join_sound_holes([self.two], [self.movie], [None], windows=[(Fraction(2), Fraction(4))])
        self.assertEqual(len(carried[0]['holes']['1']), 2)
        # The window moves to hold the later hole only: the carried result is used, and the later hole is refused.
        with patch.object(worker, 'packet_all_sound_holes', side_effect=AssertionError('read again')):
            with self.assertRaises(ValueError):
                worker.check_join_sound_holes([self.two], [self.movie], [None], carried, windows=[(Fraction(2), Fraction(6))])
            # Neither hole inside a window between them: accepted from the same carried result.
            worker.check_join_sound_holes([self.two], [self.movie], [None], carried, windows=[(Fraction(2), Fraction(4))])


if __name__ == '__main__':
    unittest.main()
