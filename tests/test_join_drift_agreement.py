# Regression tests for the third review of the MP4 and MOV sound drift work (D-496, D-497): a made track's figure the person agreed to is judged with one
# millisecond of tolerance (S1), a join whose drift cannot be forecast is not given a wrong figure and the run reports the real one for the person
# to agree to (S2, S3), and the recommended answers of two or more differing tracks make the file (S4).
# Real (small, synthetic) clips made with FFmpeg; skipped where FFmpeg with the needed encoders or mkvmerge is missing.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html

"""Agreement with the drift: tolerance, the unforecast notice, the run's own question, and per-track recommended answers."""
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(ROOT / 'tests'))
import remux_helper as worker
import test_join_drift_forecast as forecast
import test_join_per_track as per_track

# The marker line the worker prints for the app, and the one-millisecond tolerance.
MARKER = 'MEEDYA_DRIFT_AGREEMENT='


@unittest.skipUnless(per_track.READY, 'FFmpeg with the needed encoders and mkvmerge are required')
class AgreementTests(unittest.TestCase):
    """Real clips joined into MP4 the way the app sends the job."""

    A, D, M = ('ac3', '5.1'), ('dts', '5.1'), ('mp3', 'stereo')
    clips = forecast.ForecastTests.clips
    job = forecast.ForecastTests.job
    checked = forecast.ForecastTests.checked
    joined = forecast.ForecastTests.joined

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)

    # printed_by with the worker's real report_failure, so the line the app reads is printed.
    def printed_by(self, action, job):
        """Run the check or the join with the real failure report; returns the printed text."""
        output = Path(job['destination'])
        with patch.object(worker, 'start_run_log', return_value=(output.with_suffix('.log'), None)), patch.object(worker, 'close_run_log'), \
                patch('sys.stdout', new_callable=io.StringIO) as printed, patch('sys.stderr', printed):
            try:
                action(job)
            except SystemExit:
                pass
        return printed.getvalue()

    def marker_items(self, text):
        """The drift items of the worker's question line, or None when it printed none."""
        line = next((each for each in text.splitlines() if each.startswith(MARKER)), None)
        return None if line is None else json.loads(line[len(MARKER):].split(':', 1)[1] if not line[len(MARKER):].startswith('[') else line[len(MARKER):])

    def accept_losses(self, job, checked):
        """Agree to every detail the check listed, as the app does after showing them."""
        job['acceptedLosses'] = sorted({item['id'] for option in checked.get('options', []) for item in option['losses']}
                                       | {item['id'] for menu in checked.get('tracks', []) for option in menu['options'] for item in option['losses']}
                                       | {item['id'] for item in checked.get('losses', [])})

    def test_s1_the_one_box_answer_the_check_offered_is_made_when_agreed(self):
        """Clips [Dolby, DTS] 2.5 s and [DTS, DTS] 3 s, limit 5, Ask: answer 'match clip 1' (one box), agree to the figure shown: the file is made."""
        clips = self.clips('s1', [(2.5, [self.A, self.D], None), (3, [self.D, self.D], None)])
        job, output = self.job('s1', clips, 5, 'ask')
        checked, text = self.checked(job)
        self.assertIsNotNone(checked, text[-800:])
        option = next(each for each in checked['options'] if each['reference'] == 0)
        self.assertTrue(option['drift'], 'the answer carried no drift figure')
        job['convertAudioTo'] = 0
        self.accept_losses(job, checked)
        job['agreedDrift'] = [item['id'] for item in option['drift']]
        text, _ = self.joined(job)
        self.assertTrue(output.exists(), text[-1800:])
        self.assertNotIn('not agreed', text)

    def test_s1_a_figure_one_millisecond_short_is_agreed_and_two_short_is_not(self):
        """The tolerance is one whole millisecond, for a track and clip that were agreed; a track never agreed is not agreed at any figure."""
        item = {'id': 'x', 'ms': 12, 'track': 1, 'clip': 2}
        ask = worker.JoinDriftPolicy(100, 5, 'ask')
        self.assertEqual(worker.DRIFT_AGREE_TOLERANCE_MS, 1)
        self.assertEqual(worker.drift_not_agreed([item], ask, {(1, 2): 11}), [])
        self.assertEqual(worker.drift_not_agreed([item], ask, {(1, 2): 10}), [item])
        self.assertEqual(worker.drift_not_agreed([item], ask, {}), [item])
        self.assertEqual(worker.drift_not_agreed([dict(item, ms=1)], ask, {}), [dict(item, ms=1)])
        self.assertEqual(worker.drift_not_agreed([item], ask, {(1, 3): 99, (2, 2): 99}), [item])

    def test_s2_a_trimmed_clip_with_a_made_track_is_not_given_a_wrong_figure_and_the_run_asks_with_the_real_one(self):
        """Clips [DTS, MP3] 3.4 s cut 0.7 to 3 and [Dolby, MP3] 3 s from 0.5, answer 'match clip 2': no figure at the check, the run
        names the real figure (about 16 ms early, not the 1 ms forecast before), and agreeing to it makes the file."""
        clips = self.clips('s2', [(3.4, [self.D, self.M], None), (3, [self.A, self.M], None)])
        trims = [{'start': '0.7', 'end': '3'}, {'start': '0.5'}]
        job, output = self.job('s2', clips, 5, 'ask', trims=trims)
        checked, text = self.checked(job)
        self.assertIsNotNone(checked, text[-800:])
        self.assertTrue(all(not option.get('drift') for option in checked['options']), 'a figure was given that cannot be trusted')
        job['convertAudioTo'] = 1
        self.accept_losses(job, checked)
        # Without agreement: nothing saved, and the worker names the real figures for the app.
        printed = self.printed_by(worker.run_join_job, job)
        self.assertFalse(output.exists())
        items = self.marker_items(printed)
        self.assertTrue(items, printed[-1500:])
        self.assertEqual((items[0]['track'], items[0]['clip']), (1, 2))
        self.assertIn('early', items[0]['text'])
        self.assertIn(items[0]['ms'], (15, 16, 17))
        # Agreeing to exactly those figures: the file is made.
        job['agreedDrift'] = [item['id'] for item in items]
        text, _ = self.joined(job)
        self.assertTrue(output.exists(), text[-1800:])

    def test_s3_an_end_trimmed_exact_join_is_not_refused_by_a_wrong_forecast(self):
        """Clips [Dolby, DTS] 3 s twice, clip 1 ends at 2.5, limit 5 with Refuse: the join is exact (0 ms) and must be made."""
        clips = self.clips('s3', [(3, [self.A, self.D], None), (3, [self.A, self.D], None)])
        job, output = self.job('s3', clips, 5, 'refuse', trims=[{'end': '2.5'}, {}])
        checked, text = self.checked(job)
        self.assertIsNotNone(checked, text[-800:])
        self.assertTrue(any('cannot be forecast' in note for note in checked.get('notices', [])), checked.get('notices'))
        text, _ = self.joined(job)
        self.assertTrue(output.exists(), text[-1800:])
        self.assertNotIn('ms early', text)
        self.assertNotIn('ms late', text)

    def test_a_drift_past_a_cap_is_a_plain_refusal_with_no_question_for_the_app(self):
        """Sound 150 ms short at the end of clip 1 passes the late cap whatever is agreed: no drift question is printed."""
        clips = self.clips('cap', [(3, [self.A, ('pcm', 'stereo')], {0: 2.85}), (3, [self.A, ('pcm', 'stereo')], None)])
        job, output = self.job('cap', clips, 20, 'ask', extra={'agreedDrift': ['sound drift: track 1 (English, Dolby Digital): 999 ms in clip 2']})
        printed = self.printed_by(worker.run_join_job, job)
        self.assertFalse(output.exists())
        self.assertNotIn(MARKER, printed)

    def test_s4_the_recommended_answers_of_two_differing_tracks_make_the_file_sent_per_track(self):
        """Clips [Dolby, DTS] 2.5 s and [DTS, Dolby] 3 s: both menus recommend 'match clip 2'. Sent per track (what the app now always does for two
        or more tracks) the join asks with the real figures and is made once they are agreed; sent as one whole-join answer it is refused."""
        clips = self.clips('s4', [(2.5, [self.A, self.D], None), (3, [self.D, self.A], None)])
        job, output = self.job('s4', clips, 5, 'ask')
        checked, text = self.checked(job)
        self.assertIsNotNone(checked, text[-800:])
        menus = checked['tracks']
        self.assertEqual(len(menus), 2)
        recommended = {menu['output']: next(each for each in menu['options'] if each['recommended']) for menu in menus}
        self.accept_losses(job, checked)
        # The whole-join form of the same answers is refused by the engine, which is why the app does not send it for two or more tracks.
        whole = dict(job, convertAudioTo=1)
        self.assertFalse(output.exists())
        printed = self.printed_by(worker.run_join_job, whole)
        self.assertFalse(output.exists())
        self.assertIn('DTS can only sit beside', printed)
        # The per-track form.
        job['convertAudioTracks'] = {str(key): value['reference'] for key, value in recommended.items()}
        job['agreedDrift'] = sorted({item['id'] for value in recommended.values() for item in value['drift']})
        text, _ = self.joined(job)
        self.assertTrue(output.exists(), text[-1800:])


if __name__ == '__main__':
    unittest.main()
