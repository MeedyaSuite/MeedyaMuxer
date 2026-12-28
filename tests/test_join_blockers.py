# Tests for D-566: everything that stops a join is listed at once, by one function used by Check Clips, the review window and the job start.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html

"""Real small clips made with FFmpeg where sound is read; made-up probes where only the probe matters."""
import io
import json
import subprocess
import sys
import tempfile
import unittest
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
VIDEO = {'index': 0, 'codec_type': 'video', 'codec_name': 'h264', 'disposition': {}}


class FakeProblemTests(unittest.TestCase):
    """Made-up probes: the cut of a trimmed clip and the lists."""

    def test_a_trimmed_clip_with_dvd_picture_subtitles_is_a_blocker_with_two_fixes(self):
        movie = {'streams': [VIDEO, {'index': 1, 'codec_type': 'subtitle', 'codec_name': 'dvd_subtitle'}]}
        found = worker.join_trim_blockers([Path('a.mkv'), Path('b.mkv')], [movie, movie], [(None, None), (5, None)], '.mkv')
        self.assertEqual(len(found), 1)
        self.assertEqual((found[0]['clip'], found[0]['track']), (2, 2))
        self.assertEqual(found[0]['fixes'], ['useWholeClip', 'leaveOutTrack'])
        self.assertIn('picture subtitles', found[0]['reason'])

    def test_the_same_clip_used_whole_is_not_a_blocker(self):
        movie = {'streams': [VIDEO, {'index': 1, 'codec_type': 'subtitle', 'codec_name': 'dvd_subtitle'}]}
        self.assertEqual(worker.join_trim_blockers([Path('a.mkv'), Path('b.mkv')], [movie, movie], [(None, None)] * 2, '.mkv'), [])

    def test_a_trimmed_clip_with_two_video_tracks_is_a_blocker(self):
        movie = {'streams': [VIDEO, dict(VIDEO, index=1)]}
        found = worker.join_trim_blockers([Path('a.mkv')], [movie], [(None, 4)], '.mkv')
        self.assertEqual([item['fixes'] for item in found], [['useWholeClip']])

    def test_a_trimmed_opus_clip_without_mkvtoolnix_is_a_blocker(self):
        movie = {'streams': [VIDEO, {'index': 1, 'codec_type': 'audio', 'codec_name': 'opus'}]}
        with patch.object(worker, 'mkv_tool_path', return_value=None):
            found = worker.join_trim_blockers([Path('a.mkv')], [movie], [(3, None)], '.mkv')
        self.assertEqual(len(found), 1)
        self.assertIn('MKVToolNix', found[0]['reason'])

    def test_the_mkv_fix_is_named_only_for_an_output_that_is_not_mkv(self):
        text = 'A hole in the sound. Choose MKV output.'
        self.assertEqual(worker.join_blocker(text, '.mov')['fixes'], ['useMKV'])
        self.assertEqual(worker.join_blocker(text, '.mkv')['fixes'], [])

    def test_the_refusal_line_carries_the_list_and_keeps_the_old_fields(self):
        blocked = worker.JoinBlocked([worker.join_blocker('First. Choose MKV output.', '.mov', clip=1),
                                      worker.join_blocker('Second.', '.mov', clip=2, fixes=['removeClip'])])
        line = worker.join_refusal_line(blocked, '.mov', 'tok')
        payload = json.loads(line.split(':', 1)[1].split(':', 1)[1] if False else line[len('MEEDYA_JOIN_REFUSED=tok:'):])
        self.assertEqual([item['clip'] for item in payload['blockers']], [1, 2])
        self.assertTrue(payload['useMKV'])
        self.assertIn('2 things stop this join', payload['reason'])
        self.assertEqual(set(payload), {'reason', 'kind', 'useMKV', 'blockers'})

    def test_a_plain_error_is_one_item(self):
        payload = json.loads(worker.join_refusal_line(ValueError('Nothing here.'), '.mkv')[len('MEEDYA_JOIN_REFUSED='):])
        self.assertEqual(len(payload['blockers']), 1)
        self.assertEqual(payload['reason'], 'Nothing here.')


@unittest.skipUnless(per_track.READY, 'FFmpeg with the needed encoders and mkvmerge are required')
class RealClipTests(unittest.TestCase):
    """Real clips."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.good = make_clip(cls.folder / 'good.mov', 4, [AC3, MP3], seed=0)
        cls.holey = with_hole(make_clip(cls.folder / 'raw.mov', 4, [AC3, MP3], seed=2), cls.folder / 'holey.mkv', 0)
        cls.holey2 = with_hole(make_clip(cls.folder / 'raw2.mov', 4, [AC3, MP3], seed=3), cls.folder / 'holey2.mkv', 0)
        cls.broken = cls.folder / 'broken.mkv'
        cls.broken.write_text('this is not a media file')

    def blockers(self, sources, extension, **extra):
        job = {'sources': [str(path) for path in sources], 'destination': str(self.folder / f'out{extension}'), **extra}
        with patch.object(worker, 'progress'):
            return worker.join_blockers(job, [Path(path) for path in sources], worker.join_job_trims(job, len(sources)), extension)

    def test_two_holes_and_an_unreadable_file_are_listed_together(self):
        problems, movies = self.blockers([self.good, self.holey, self.broken], '.mov')
        self.assertIsNone(movies)
        self.assertEqual([item['clip'] for item in problems], [3])
        problems, _ = self.blockers([self.good, self.holey, self.holey2], '.mov')
        self.assertEqual(sorted(item['clip'] for item in problems), [2, 3])
        self.assertTrue(all('useMKV' in item['fixes'] for item in problems))

    def test_every_unreadable_file_is_named(self):
        other = self.folder / 'broken2.mkv'
        other.write_text('also not media')
        problems, movies = self.blockers([self.broken, self.good, other], '.mkv')
        self.assertIsNone(movies)
        self.assertEqual([item['clip'] for item in problems], [1, 3])
        self.assertTrue(all(item['fixes'] == ['removeClip'] for item in problems))

    def test_several_different_problems_are_listed_not_just_the_first(self):
        with patch.object(worker, 'refuse_sound_mp4_cannot_hold', side_effect=ValueError('MP2 cannot go in MP4. Choose MKV output.')), \
                patch.object(worker, 'check_join_hdr', side_effect=ValueError('The clips mix HDR kinds.')):
            problems, movies = self.blockers([self.good, self.holey], '.mov')
        self.assertEqual(len(problems), 3)
        self.assertIsNotNone(movies)

    def test_the_check_and_the_job_start_use_the_same_list(self):
        refusals = []
        for run, name in ((worker.run_join_check, 'check'), (worker.run_join_job, 'job')):
            job = {'sources': [str(self.good), str(self.holey), str(self.holey2)], 'destination': str(self.folder / f'{name}.mov')}
            with patch.object(worker, 'start_run_log', return_value=(self.folder / 'x.log', None)), patch.object(worker, 'close_run_log'), \
                    patch.object(worker, 'report_failure'), patch.object(worker, 'RUN_TOKEN', None), \
                    patch.object(worker.job_control, 'staging', side_effect=AssertionError('a working folder was made')), \
                    patch('sys.stdout', new_callable=io.StringIO) as printed:
                with self.assertRaises(SystemExit):
                    run(job)
            line = next(l for l in printed.getvalue().splitlines() if l.startswith('MEEDYA_JOIN_REFUSED='))
            refusals.append(json.loads(line[len('MEEDYA_JOIN_REFUSED='):]))
        self.assertEqual(refusals[0]['blockers'], refusals[1]['blockers'])
        self.assertEqual(len(refusals[0]['blockers']), 2)

    def test_pcm_chosen_for_a_track_with_a_gap_is_found_before_the_job_in_mkv_too(self):
        job = {'sources': [str(self.good), str(self.holey)], 'destination': str(self.folder / 'o.mkv'), 'convertAudioTo': worker.LOSSLESS_AUDIO}
        other = self.folder / 'mix.mkv'
        make_clip(other, 4, [('dts', '5.1'), MP3], seed=5)
        job['sources'] = [str(other), str(self.holey)]
        problems, _ = self.blockers([other, self.holey], '.mkv', convertAudioTo=worker.LOSSLESS_AUDIO)
        self.assertTrue(any('gap or overlap' in item['reason'] and 'PCM' in item['reason'] for item in problems), problems)


if __name__ == '__main__':
    unittest.main()
