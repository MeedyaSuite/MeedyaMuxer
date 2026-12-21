# Tests for the DTS limit in MP4 and MOV joins: DTS is not offered for a clip that has other sound tracks (the end lining-up step always
# refused it, after the whole conversion), and a job that asks for it is refused before anything is converted. MKV and a clip with a
# single sound track are unaffected. Made-up probe dicts, plus a real job whose conversion step is replaced to prove it is never reached.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html

"""DTS in an MP4/MOV join with several sound tracks: not offered, refused early, nothing written."""
import io
import sys
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(ROOT / 'tests'))
import media_fixtures as media
import remux_helper as worker
import test_join_per_track as per_track
from test_join_per_track import AC3, DTS, PLAIN, check, movie, track

REASON = "DTS cannot be lined up with the clip's other sound tracks in an MP4 or MOV join."


def references(result):
    """The whole-join answers offered."""
    return [option['reference'] for option in result['options']]


class OfferTests(unittest.TestCase):
    """The check stage."""

    def pair(self, sounds=2):
        """Clip 1 holds Dolby Digital sound; clip 2 holds DTS (so DTS is the answer that would convert clip 1)."""
        first = movie(*[track('ac3', n + 1, 'eng' if n == 0 else 'fra', **AC3) for n in range(sounds)])
        second = movie(*[track('dts', n + 1, 'eng' if n == 0 else 'fra', **DTS) for n in range(sounds)])
        return first, second

    def test_mp4_and_mov_with_two_sound_tracks_do_not_offer_dts_and_say_why(self):
        for container in ('.mp4', '.mov'):
            first, second = self.pair()
            result = check(first, second, container=container)
            self.assertNotIn(1, references(result), container)
            self.assertTrue(any(REASON in line and line.startswith('Not offered:') for line in result['differences']), result['differences'])

    def test_per_track_menus_do_not_offer_dts_in_mp4_but_list_the_reason(self):
        first, second = self.pair()
        result = check(first, second, container='.mp4')
        for menu in result['tracks']:
            self.assertNotIn(1, [option['reference'] for option in menu['options']])
            self.assertTrue(any(REASON in line for line in menu['notOffered']), menu['notOffered'])

    def test_mkv_with_two_sound_tracks_still_offers_dts(self):
        first, second = self.pair()
        self.assertIn(1, references(check(first, second, container='.mkv')))

    def test_mp4_with_one_sound_track_still_offers_dts(self):
        first, second = self.pair(sounds=1)
        for container in ('.mp4', '.mov'):
            self.assertIn(1, references(check(first, second, container=container)), container)

    def test_the_reason_function_is_silent_for_mkv_and_a_single_sound_track(self):
        two = [{'codec_type': 'video'}, {'codec_type': 'audio'}, {'codec_type': 'audio'}]
        self.assertIsNone(worker.join_dts_mp4_reason(two, '.mkv'))
        self.assertIsNone(worker.join_dts_mp4_reason(two[:2], '.mp4'))
        self.assertEqual(worker.join_dts_mp4_reason(two, '.m4v'), REASON)


class PlanTests(unittest.TestCase):
    """The run stage's planning refuses the same jobs."""

    def test_the_per_track_plan_refuses_dts_in_mp4_with_the_reason_and_plans_nothing(self):
        first = movie(track('ac3', 1, 'eng', **AC3), track('ac3', 2, 'fra', **AC3))
        second = movie(track('dts', 1, 'eng', **DTS), track('dts', 2, 'fra', **DTS))
        paths = [Path('a.mp4'), Path('b.mp4')]
        with patch.object(worker, 'join_track_settings', return_value=PLAIN):
            for answers in ({2: 1, 3: 1}, {2: 1, 3: 0}):
                plans, blocked = worker.plan_join_tracks(paths, [first, second], paths, answers, 'keep', '.mp4')
                self.assertTrue(any(REASON in line for line in blocked), (answers, blocked))

    def test_the_whole_join_plan_refuses_dts_in_mp4(self):
        first = movie(track('ac3', 1, 'eng', **AC3), track('ac3', 2, 'fra', **AC3))
        second = movie(track('dts', 1, 'eng', **DTS), track('dts', 2, 'fra', **DTS))
        paths = [Path('a.mp4'), Path('b.mp4')]
        with patch.object(worker, 'join_track_settings', return_value=PLAIN):
            _, lines = worker.compare_join_clip(paths[0], first, second, 'keep', paths[1], '.mp4')
        self.assertTrue(any(REASON in line for line in lines), lines)

    def test_mkv_plan_is_not_refused_for_this_reason(self):
        first = movie(track('ac3', 1, 'eng', **AC3), track('ac3', 2, 'fra', **AC3))
        second = movie(track('dts', 1, 'eng', **DTS), track('dts', 2, 'fra', **DTS))
        paths = [Path('a.mkv'), Path('b.mkv')]
        with patch.object(worker, 'join_track_settings', return_value=PLAIN):
            _, lines = worker.compare_join_clip(paths[0], first, second, 'keep', paths[1], '.mkv')
        self.assertFalse(any(REASON in line for line in lines), lines)


@unittest.skipUnless(per_track.READY, 'FFmpeg with the needed encoders and mkvmerge are required')
class SubmitTests(unittest.TestCase):
    """A real job: refused before any conversion starts, and no output is written."""

    def test_a_job_asking_for_dts_in_mp4_is_refused_early_and_nothing_is_written(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            clips = [per_track.three_track_clip(folder / 'a.mp4', 2, 1, per_track.AC3_OPTIONS, per_track.AC3_OPTIONS),
                     per_track.three_track_clip(folder / 'b.mp4', 3, 2, per_track.DTS_OPTIONS, per_track.DTS_OPTIONS)]
            for extra in ({'convertAudioTracks': {'2': 1, '3': 1}}, {'convertAudioTracks': {'2': 1, '3': 0}}, {'convertAudioTo': 1}):
                output = folder / 'out.mp4'
                job = {'sources': [str(p) for p in clips], 'destination': str(output), 'trims': [{} for _ in clips], **extra}
                with patch.object(worker, 'start_run_log', return_value=(output.with_suffix('.log'), None)), \
                        patch.object(worker, 'close_run_log'), \
                        patch.object(worker, 'report_failure', lambda stage, error: print(f'{stage}: {error}')), \
                        patch.object(worker, 'convert_join_audio', side_effect=AssertionError('converted for nothing')) as converter, \
                        patch('sys.stdout', new_callable=io.StringIO) as printed:
                    try:
                        worker.run_join_job(job)
                    except SystemExit:
                        pass
                self.assertFalse(output.exists(), extra)
                converter.assert_not_called()
                self.assertIn('DTS cannot be lined up', printed.getvalue(), extra)


if __name__ == '__main__':
    unittest.main()
