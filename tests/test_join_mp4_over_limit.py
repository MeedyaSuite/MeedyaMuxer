# Tests for what an MP4 or MOV join does when its sound would drift more than the limit (D-497): Refuse, Ask each time, Keep with a warning,
# the hard cap of 100 ms, and the checks of the finished file. Made-up figures for the rules; real clips joined into MP4 for the run.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html

"""The over-the-limit choice: refuse, ask each time, keep with a warning; never past the hard cap."""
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
import mp4_edits
import remux_helper as worker
import test_join_mp4_drift as drift
import test_join_per_track as per_track


def made(words=('German', 'Dolby Digital')):
    """Two made-up sections with one sound track, named the way the layout names it."""
    return [{'name': f'{n}.mp4', 'sound': [{'codec': 'ac3', 'label': words[1], 'language': words[0]}]} for n in range(2)]


class RuleTests(unittest.TestCase):
    """The pure rules: the choice, the policy, the agreed ids and the list of drifts above the limit."""

    def test_a_missing_choice_refuses_and_the_three_words_are_read(self):
        self.assertEqual(worker.join_over_limit({}), 'refuse')
        for word in ('refuse', 'ask', 'keep'):
            self.assertEqual(worker.join_over_limit({'mp4OverLimit': word}), word)
        for bad in ('', 'Ask', 'yes', 3, True, ['ask']):
            with self.assertRaises(ValueError):
                worker.join_over_limit({'mp4OverLimit': bad})

    def test_the_policy_is_a_plain_limit_for_refuse_and_the_hard_cap_for_ask_and_keep(self):
        self.assertEqual(worker.join_drift_policy({'mp4SoundDriftLimitMs': 20}, '.mkv'), 0)
        refuse = worker.join_drift_policy({'mp4SoundDriftLimitMs': 20}, '.mp4')
        self.assertEqual((refuse, worker.drift_allowed(refuse), worker.drift_mode(refuse)), (20, 20, 'refuse'))
        for mode in ('ask', 'keep'):
            policy = worker.join_drift_policy({'mp4SoundDriftLimitMs': 20, 'mp4OverLimit': mode}, '.mov')
            self.assertEqual((int(policy), worker.drift_allowed(policy), worker.drift_mode(policy)), (100, 20, mode))
            self.assertGreater(policy, 0)
        # Limit 0 with Ask each time still works to the hard cap, and every drift above nothing is then over the limit.
        zero = worker.join_drift_policy({'mp4SoundDriftLimitMs': 0, 'mp4OverLimit': 'ask'}, '.mp4')
        self.assertEqual((int(zero), worker.drift_allowed(zero)), (100, 0))

    def test_agreed_ids_are_read_and_the_largest_figure_kept(self):
        ids = ['sound drift: track 3 (German, Dolby Digital): 11 ms in clip 2', 'sound drift: track 3 (German, Dolby Digital): 14 ms in clip 2']
        self.assertEqual(worker.join_agreed_drift({'agreedDrift': ids}), {(3, 2): 14})
        self.assertEqual(worker.join_agreed_drift({}), {})
        for bad in ('x', ['sound drift: nothing'], [3]):
            with self.assertRaises(ValueError):
                worker.join_agreed_drift({'agreedDrift': bad})

    def test_the_list_holds_only_drifts_above_the_limit_with_the_figure_rounded_up(self):
        errors = {0: [Fraction(-27, 1000) + Fraction(1, 10000)]}
        items = worker.drift_items(errors, made(), 20)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]['ms'], 27)
        self.assertEqual(items[0]['id'], 'sound drift: track 1 (German, Dolby Digital): 27 ms in clip 2')
        self.assertEqual(items[0]['text'], 'The German, Dolby Digital sound of clip 2 may be up to 27 ms early after the join (your limit is 20 ms)')
        self.assertEqual(worker.drift_items({0: [Fraction(20, 1000)]}, made(), 20), [])
        # Limit 0: any drift at all counts as over the limit, by design.
        self.assertEqual(len(worker.drift_items({0: [Fraction(1, 10000)]}, made(), 0)), 1)
        self.assertEqual(worker.drift_items({0: [Fraction(0)]}, made(), 0), [])

    def test_only_ask_needs_agreement_and_a_smaller_agreed_figure_does_not_count(self):
        items = worker.drift_items({0: [Fraction(27, 1000)]}, made(), 20)
        ask, keep = worker.JoinDriftPolicy(100, 20, 'ask'), worker.JoinDriftPolicy(100, 20, 'keep')
        self.assertEqual(worker.drift_not_agreed(items, ask, {}), items)
        self.assertEqual(worker.drift_not_agreed(items, ask, {(1, 2): 25}), items)
        # One millisecond of tolerance: a made track can come out a sample or two longer than forecast (S1 of the third review).
        self.assertEqual(worker.drift_not_agreed(items, ask, {(1, 2): 26}), [])
        self.assertEqual(worker.drift_not_agreed(items, ask, {(1, 2): 27}), [])
        self.assertEqual(worker.drift_not_agreed(items, ask, {(1, 2): 30}), [])
        self.assertEqual(worker.drift_not_agreed(items, keep, {}), [])
        self.assertEqual(worker.drift_not_agreed(items, 20, {}), [])
        self.assertIn('you have not agreed to it', worker.drift_refusal_text(items))

    def test_drift_past_the_hard_cap_is_refused_whatever_the_choice_or_agreement(self):
        # Sound that stops 0.9 s early in the first clip drifts far more than 100 ms.
        short = drift.sections(lengths=(Fraction(3), Fraction(3)), packets=[200, 282])
        for section, name in zip(short, ('a.mp4', 'b.mp4')):
            section['sound'][0].update(label='Dolby Digital', language='German')
        for mode in ('ask', 'keep'):
            policy = worker.JoinDriftPolicy(100, 20, mode)
            with patch.object(worker, 'join_layout_sections', return_value=short):
                with self.assertRaises(worker.JoinNotSaved) as caught:
                    worker.check_join_sound(Path('x.mp4'), [{}, {}], [Path('a.mp4'), Path('b.mp4')], policy,
                                            {(1, 2): 100000, (1, 3): 100000})
            self.assertIn('ever allows', str(caught.exception))
            self.assertIn('Nothing was saved.', str(caught.exception))
        # The same words from the layout itself.
        starts = mp4_edits.exact_section_starts(short, 1000, 100)
        with self.assertRaises(mp4_edits.DriftError) as caught:
            mp4_edits.sound_layout(short, 0, [round(s * 1000) for s in starts], round((starts[-1] + 3) * 1000), 1000, 100)
        self.assertIn('MeedyaMuxer ever allows', str(caught.exception))
        self.assertIn('Choose MKV. Nothing was saved.', str(caught.exception))


@unittest.skipUnless(per_track.READY, 'FFmpeg with the needed encoders and mkvmerge are required')
class RunTests(unittest.TestCase):
    """Real clips: DTS made beside DTS of a shorter clip drifts 10.67 ms, which is over a limit of 5."""

    A, D = per_track.AC3_OPTIONS, per_track.DTS_OPTIONS
    setUpClass = drift.RealTests.__dict__['setUpClass']
    clip = drift.RealTests.clip

    def join(self, name, mode, agreed=None, limit=5, measured=None):
        """Join two DTS clips into MP4 with the choice and agreed ids; returns (output, printed text, the agreed-able items)."""
        clips = [self.clip(f'{name}-{n}', '.mp4', seconds, n + 1, self.D) for n, seconds in enumerate((2, 3))]
        output = self.folder / f'{name}-out.mp4'
        job = {'sources': [str(path) for path in clips], 'destination': str(output), 'trims': [{}, {}], 'mp4SoundDriftLimitMs': limit}
        if mode:
            job['mp4OverLimit'] = mode
        movies = [worker.join_probe(path) for path in clips]
        policy = worker.join_drift_policy(job, '.mp4')
        forecast = worker.predict_join_drift(clips, movies, worker.join_job_trims(job, 2), None, '.mp4', policy)
        items = (forecast or {}).get('items', [])
        if agreed == 'all':
            job['agreedDrift'] = [item['id'] for item in items]
        elif agreed is not None:
            job['agreedDrift'] = agreed
        real = mp4_edits.written_drift
        with patch.object(worker, 'start_run_log', return_value=(output.with_suffix('.log'), None)), patch.object(worker, 'close_run_log'), \
                patch.object(worker, 'report_failure', lambda stage, error: print(f'{stage}: {error}')), \
                patch.object(mp4_edits, 'written_drift', (lambda path, sections: measured(real(path, sections))) if measured else real), \
                patch('sys.stdout', new_callable=io.StringIO) as printed:
            try:
                worker.run_join_job(job)
            except SystemExit:
                pass
        return output, printed.getvalue(), items

    def test_refuse_is_what_d496_did(self):
        output, printed, items = self.join('refuse', 'refuse')
        self.assertFalse(output.exists())
        self.assertEqual(items, [])
        self.assertIn('more than the 5 ms allowed in Settings, Joining. Choose MKV, or raise the limit. Nothing was saved.', printed)

    def test_a_job_without_the_choice_refuses_too(self):
        output, printed, _ = self.join('missing', None)
        self.assertFalse(output.exists())
        self.assertIn('Choose MKV, or raise the limit. Nothing was saved.', printed)

    def test_ask_offers_the_figure_and_refuses_when_it_was_not_agreed(self):
        output, printed, items = self.join('ask-no', 'ask')
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]['ms'], 11)
        self.assertIn('sound of clip 2 may be up to 11 ms', items[0]['text'])
        self.assertIn('(your limit is 5 ms)', items[0]['text'])
        self.assertFalse(output.exists(), printed[-1500:])
        self.assertIn('you have not agreed to it', printed)
        self.assertIn('Nothing was saved.', printed)

    def test_ask_with_a_smaller_agreed_figure_refuses(self):
        _, _, items = self.join('ask-small-probe', 'ask')
        small = [items[0]['id'].replace(f': {items[0]["ms"]} ms', ': 3 ms')]
        output, printed, _ = self.join('ask-small', 'ask', agreed=small)
        self.assertFalse(output.exists())
        self.assertIn('you have not agreed to it', printed)

    def test_ask_with_the_figure_agreed_makes_the_file_and_logs_predicted_and_measured(self):
        output, printed, items = self.join('ask-yes', 'ask', agreed='all')
        self.assertTrue(output.exists(), printed[-2000:])
        self.assertIn('predicted up to 11 ms, measured up to 11 ms', printed)
        self.assertIn('because you agreed to it', printed)

    def test_ask_refuses_a_finished_file_worse_than_the_agreed_figure(self):
        def worse(found):
            """Pretend the written file drifts 3 ms more than predicted."""
            return {number: [error + Fraction(3, 1000) if error >= 0 else error - Fraction(3, 1000) for error in errors]
                    for number, errors in found.items()}
        output, printed, _ = self.join('ask-worse', 'ask', agreed='all', measured=worse)
        self.assertFalse(output.exists(), printed[-1500:])
        self.assertIn('more than the 11 ms you agreed to. Nothing was saved.', printed)
        self.assertNotIn('could not be written and checked', printed)
        self.assertEqual(list(self.folder.glob('.mm-aligned-*')), [])

    def test_keep_makes_the_file_without_asking_and_warns(self):
        output, printed, items = self.join('keep', 'keep')
        self.assertTrue(output.exists(), printed[-2000:])
        self.assertEqual(len(items), 1)
        self.assertIn('Warning: The', printed)
        self.assertIn('because Settings, Joining says to keep it with a warning', printed)
        self.assertIn('predicted up to 11 ms, measured up to 11 ms', printed)

    def test_keep_refuses_a_finished_file_more_than_a_millisecond_worse_than_predicted(self):
        def worse(found):
            """Pretend the written file drifts 3 ms more than predicted."""
            return {number: [error + Fraction(3, 1000) if error >= 0 else error - Fraction(3, 1000) for error in errors]
                    for number, errors in found.items()}
        output, printed, _ = self.join('keep-worse', 'keep', measured=worse)
        self.assertFalse(output.exists(), printed[-1500:])
        self.assertIn('more than the 11 ms forecast. Nothing was saved.', printed)
        self.assertNotIn('could not be written and checked', printed)

    def test_limit_zero_with_ask_asks_about_any_drift(self):
        output, printed, items = self.join('zero-ask', 'ask', limit=0)
        self.assertEqual(len(items), 1)
        self.assertFalse(output.exists())
        self.assertIn('(your limit is 0 ms)', items[0]['text'])


class CapTests(unittest.TestCase):
    """Two caps that no limit, choice or agreement can pass (D-497): early sound 60 ms, late sound 100 ms. Plus means late."""

    def check(self, error_ms, mode, agreed, limit=20):
        """Run the pre-export check with a made-up drift of error_ms (+ late) on one track; returns the refusal text or None."""
        made_up = drift.sections(lengths=(Fraction(3), Fraction(3)))
        for section in made_up:
            section['sound'][0].update(label='Dolby Digital', language='German')
        found = {'errors': [Fraction(error_ms, 1000)], 'worst': Fraction(abs(error_ms), 1000), 'keep': [1, 1], 'exact': False}
        policy = worker.join_drift_policy({'mp4SoundDriftLimitMs': limit, 'mp4OverLimit': mode}, '.mp4')
        with patch.object(worker, 'join_layout_sections', return_value=made_up), patch.object(mp4_edits, 'sound_trims', return_value=found):
            try:
                worker.check_join_sound(Path('x.mp4'), [{}, {}], [Path('a.mp4'), Path('b.mp4')], policy, agreed)
            except worker.JoinNotSaved as error:
                return str(error)
        return None

    def test_early_59_and_61(self):
        for mode in ('ask', 'keep'):
            # 59 early: kept (Keep) or needs the agreement (Ask).
            self.assertIsNone(self.check(-59, mode, {(1, 2): 59}), mode)
            # 61 early: always refused, even agreed.
            text = self.check(-61, mode, {(1, 2): 61})
            self.assertIn('more than the 60 ms early that MeedyaMuxer ever allows', text, mode)
            self.assertIn('Nothing was saved.', text)
        self.assertIn('you have not agreed to it', self.check(-59, 'ask', {}))
        self.assertIsNone(self.check(-59, 'keep', None))

    def test_late_99_and_101(self):
        for mode in ('ask', 'keep'):
            self.assertIsNone(self.check(99, mode, {(1, 2): 99}), mode)
            text = self.check(101, mode, {(1, 2): 101})
            self.assertIn('more than the 100 ms late that MeedyaMuxer ever allows', text, mode)
        self.assertIn('you have not agreed to it', self.check(99, 'ask', {}))
        self.assertIsNone(self.check(99, 'keep', None))

    def test_refuse_with_a_high_limit_still_stops_early_sound_at_60(self):
        self.assertIsNone(self.check(-59, 'refuse', None, limit=100))
        self.assertIn('more than the 60 ms early that MeedyaMuxer ever allows', self.check(-61, 'refuse', None, limit=100))
        self.assertIsNone(self.check(99, 'refuse', None, limit=100))
        self.assertIn('more than the 100 ms late that MeedyaMuxer ever allows', self.check(101, 'refuse', None, limit=100))

    def test_the_typed_limit_applies_to_both_directions(self):
        self.assertIn('more than the 20 ms allowed in Settings, Joining', self.check(-25, 'refuse', None))
        self.assertIn('more than the 20 ms allowed in Settings, Joining', self.check(25, 'refuse', None))

    def test_the_finished_file_is_refused_past_either_cap_even_when_agreed(self):
        made_up = drift.sections(lengths=(Fraction(3), Fraction(3)))
        for section in made_up:
            section['sound'][0].update(label='Dolby Digital', language='German')
        for measured, words in ((-61, 'early'), (101, 'late')):
            with tempfile.TemporaryDirectory() as folder:
                output = Path(folder) / 'out.mp4'
                output.write_bytes(b'x')
                plan = {'drift': {'tracks': {0: [Fraction(measured // abs(measured) * 50, 1000)]}}}
                policy = worker.JoinDriftPolicy(100, 20, 'ask')
                with patch.object(mp4_edits, 'written_drift', return_value={0: [Fraction(measured, 1000)]}):
                    with self.assertRaises(worker.JoinNotSaved) as caught:
                        worker.judge_written_drift(output, plan, made_up, policy, {(1, 2): 100})
                self.assertIn(f'{words} at clip 2', str(caught.exception))
                self.assertIn('ever allows', str(caught.exception))
                self.assertFalse(output.exists())


class SwiftWiringTests(unittest.TestCase):
    """The app carries the choice and the agreed figures into the job; Return cannot choose Join anyway. (The pure rules are run by
    test_join_mp4_drift.DriftSettingProgram with tests/join_sound_drift_check.swift.)"""

    def test_the_choice_is_in_the_job_the_page_and_the_dialog(self):
        app = (ROOT / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text()
        self.assertIn('"mp4OverLimit": JoinSoundDrift.overLimit', app)
        self.assertIn('@AppStorage(JoinSoundDrift.overKey)', app)
        # The watched join agrees to exactly the ticked figures in the one review window (D-522); a join held for review in the Queue tab still asks.
        builder = (ROOT / 'src' / 'apple' / 'JoinReviewBuilder.swift').read_text()
        self.assertIn('options["agreedDrift"] = JoinSoundDrift.agreedIds(approval.drift)', builder)
        self.assertIn('options["agreedDrift"] = JoinSoundDrift.agreedIds(items)', app)
        # The check's own types moved to JoinChecking.swift (build 102, J2).
        checking = (ROOT / 'src' / 'apple' / 'JoinChecking.swift').read_text()
        self.assertIn('let drift: Lenient<[JoinSoundDrift.Item]>?', checking)
        self.assertIn('let drift: Lenient<JoinSoundDrift.Offer>?', checking)
        # Join anyway is the first button and has no key equivalent; Return gives Choose MKV.
        self.assertIn('alert.addButton(withTitle: "Join anyway").keyEquivalent = ""', app)
        self.assertIn('alert.addButton(withTitle: "Choose MKV").keyEquivalent = "\\r"', app)
        # The engine refuses what is not agreed, and a missing field means Refuse.
        self.assertEqual(worker.join_over_limit({}), 'refuse')


if __name__ == '__main__':
    unittest.main()
