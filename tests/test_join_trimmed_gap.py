# Tests for D-571: the early lossless check counts a sound gap only inside the kept section of a trimmed clip, and picks the longest clip by its kept length.
# Real (small, synthetic) clips made with FFmpeg; skipped where FFmpeg with the needed encoders or mkvmerge is missing.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html

"""A gap outside the kept section is accepted early, a gap inside it is refused early, and the longest clip is chosen by its trimmed length."""
import io
import json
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


def run_check(folder, sources, trims, extension='.mkv'):
    """The answer of run_join_check (None when refused) and the refusal line's JSON (None when not refused) for `sources` with `trims` (dicts as the app sends)."""
    job = {'sources': [str(path) for path in sources], 'destination': str(folder / f'out{extension}'), 'trims': trims}
    with patch.object(worker, 'start_run_log', return_value=(folder / 'x.log', None)), patch.object(worker, 'close_run_log'), \
            patch.object(worker, 'report_failure', lambda stage, error: print(f'FAILURE {stage}: {error}')), \
            patch('sys.stdout', new_callable=io.StringIO) as printed:
        try:
            worker.run_join_check(job)
        except SystemExit:
            pass
    lines = printed.getvalue().splitlines()
    pick = lambda mark: next((json.loads(line.split('=', 1)[1]) for line in lines if line.startswith(mark)), None)
    return pick('MEEDYA_JOIN_CHECK='), pick('MEEDYA_JOIN_REFUSED=')


@unittest.skipUnless(per_track.READY, 'FFmpeg with the needed encoders and mkvmerge are required')
class OptionsOfTrimmedClipTests(unittest.TestCase):
    """D-576: the choices (and the per-track menu) of a trimmed clip are built from its kept section, not its whole original."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.film = make_clip(cls.folder / 'film.mkv', 6, [('pcm', 'stereo'), MP3], seed=5)
        cls.clean = make_clip(cls.folder / 'clean.mkv', 4, [('ac3', 'stereo'), MP3], seed=2)
        cls.holey = with_hole(cls.clean, cls.folder / 'holey.mkv', 0)

    def references(self, clip, trim):
        """The references offered for the whole join, and the ones offered by each per-track menu, for the film plus `clip` trimmed to `trim`."""
        answer, refusal = run_check(self.folder, [self.film, clip], [{}, trim])
        self.assertIsNotNone(answer, refusal)
        return [o['reference'] for o in answer['options']], [[o['reference'] for o in menu['options']] for menu in answer.get('tracks') or []]

    def test_a_gap_before_or_after_the_kept_part_still_offers_every_choice(self):
        for trim in ({'start': '2.5', 'end': '4'}, {'start': '0', 'end': '0.5'}):
            whole, menus = self.references(self.holey, trim)
            self.assertEqual(sorted(whole), [-3, -2, -1, 1], (trim, whole))
            self.assertTrue(menus and all(sorted(menu) == [-3, -2, -1, 1] for menu in menus), (trim, menus))

    def test_a_clean_clip_trimmed_offers_every_choice(self):
        whole, _ = self.references(self.clean, {'start': '2.5', 'end': '4'})
        self.assertEqual(sorted(whole), [-3, -2, -1, 1])

    def test_a_gap_inside_the_kept_part_still_leaves_lossless_out(self):
        whole, _ = self.references(self.holey, {'start': '0', 'end': '3'})
        self.assertEqual(whole, [1])


@unittest.skipUnless(per_track.READY, 'FFmpeg with the needed encoders and mkvmerge are required')
class DropoutAtTheEdgeTests(unittest.TestCase):
    """D-577: a gap counts only when it lies wholly inside the kept part; a kept part that starts or ends inside the gap holds no gap."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.film = make_clip(cls.folder / 'film.mkv', 9, [('pcm', 'stereo'), MP3], seed=5)
        raw = make_clip(cls.folder / 'long.mkv', 8, [('ac3', 'stereo'), MP3], seed=2)
        cls.dropout = cls.folder / 'dropout.mkv'
        subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-y', '-i', str(raw), '-map', '0', '-c', 'copy', '-bsf:a:0',
                        "noise=drop='between(n,120,214)'", str(cls.dropout)], check=True, capture_output=True)

    def early_gap(self, trim):
        """True when the early PCM check names a gap for the film plus the dropout clip trimmed to `trim`."""
        job = {'sources': [str(self.film), str(self.dropout)], 'destination': str(self.folder / 'o.mkv'), 'convertAudioTo': worker.LOSSLESS_AUDIO}
        window = [(None, None), (Fraction(trim[0]), Fraction(trim[1]))]
        with patch.object(worker, 'progress'):
            problems, _ = worker.join_blockers(job, [self.film, self.dropout], window, '.mkv', trimming=True)
        return any('gap or overlap' in item['reason'] for item in problems)

    def test_a_kept_part_that_ends_inside_the_gap_is_not_refused(self):
        self.assertFalse(self.early_gap((0, 5)))

    def test_a_kept_part_that_starts_inside_the_gap_is_not_refused(self):
        self.assertFalse(self.early_gap((6, 8)))

    def test_a_kept_part_holding_the_whole_gap_is_refused(self):
        self.assertTrue(self.early_gap((0, 7.5)))
        self.assertTrue(self.early_gap((3, 7.5)))


if __name__ == '__main__':
    unittest.main()
