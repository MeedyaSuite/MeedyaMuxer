# Tests for D-571: the early lossless check counts a sound gap only inside the kept section of a trimmed clip, and picks the longest clip by its kept length.
# Real (small, synthetic) clips made with FFmpeg; skipped where FFmpeg with the needed encoders or mkvmerge is missing.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html

"""A gap outside the kept section is accepted early, a gap inside it is refused early, and the longest clip is chosen by its trimmed length."""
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
from test_join_sound_hole_check import with_hole

AC3, MP3 = ('ac3', '5.1'), ('mp3', 'stereo')


@unittest.skipUnless(per_track.READY, 'FFmpeg with the needed encoders and mkvmerge are required')
class TrimmedGapTests(unittest.TestCase):
    """join_blockers on a clip whose Dolby sound has a gap at about one second."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.other = make_clip(cls.folder / 'mix.mkv', 4, [('dts', '5.1'), MP3], seed=5)
        cls.holey = with_hole(make_clip(cls.folder / 'raw.mov', 4, [AC3, MP3], seed=2), cls.folder / 'holey.mkv', 0)

    def gap_lines(self, trims, sources=None):
        """The early blockers that name a gap, for the film `mix.mkv` and the holey clip, with PCM chosen for the whole join."""
        sources = sources or [self.other, self.holey]
        job = {'sources': [str(path) for path in sources], 'destination': str(self.folder / 'o.mkv'), 'convertAudioTo': worker.LOSSLESS_AUDIO}
        with patch.object(worker, 'progress'):
            problems, _ = worker.join_blockers(job, sources, trims, '.mkv', trimming=True)
        return [item for item in problems if 'gap or overlap' in item['reason']]

    def test_a_gap_before_the_kept_section_is_not_refused_early(self):
        self.assertEqual(self.gap_lines([(None, None), (Fraction(2, 1) + Fraction(1, 2), Fraction(4))]), [])

    def test_a_gap_after_the_kept_section_is_not_refused_early(self):
        self.assertEqual(self.gap_lines([(None, None), (Fraction(0), Fraction(1, 2))]), [])

    def test_a_gap_inside_the_kept_section_is_refused_early(self):
        found = self.gap_lines([(None, None), (Fraction(0), Fraction(3))])
        self.assertTrue(found and 'holey.mkv' in found[0]['reason'] and 'PCM' in found[0]['reason'], found)

    def test_the_whole_clip_is_still_refused(self):
        self.assertTrue(self.gap_lines([(None, None), (None, None)]))

    def test_the_longest_clip_is_chosen_by_the_kept_length(self):
        """The film trimmed to 1 s is shorter than the 4 s clip, so the clip is the pattern, as in the job."""
        seen = []
        real = worker.plan_lossless_audio

        def spy(sources, movies, reference, *args, **kwargs):
            seen.append(reference)
            return real(sources, movies, reference, *args, **kwargs)
        with patch.object(worker, 'plan_lossless_audio', spy):
            self.gap_lines([(None, Fraction(1)), (None, None)])
            self.gap_lines([(None, None), (None, Fraction(1))])
        self.assertEqual(seen[-2:], [1, 0])


if __name__ == '__main__':
    unittest.main()
