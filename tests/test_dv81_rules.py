# Rules for changing Dolby Vision 7 to 8.1 (#582, D-429), Python side: who may do it, what it predicts, how one sample changes.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Offline tests: no dovi_tool, no FFmpeg. The tool-dependent checks are in test_dv81_worker.py."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'src' / 'engine'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import hdr_metadata as hdr  # noqa: E402
from test_hdr_metadata import analyze, dovi, nal, video  # noqa: E402


def ops(**changes):
    base = {'generate': None, 'strip_dolby_vision': False, 'strip_hdr10plus': False, 'to81': False, 'accept_fel': False}
    base.update(changes)
    return base


def p7():
    return analyze(video([dovi(7, 6, el=1)]))


class Eligibility(unittest.TestCase):
    def reason(self, analysis, blocker=None):
        eligible, reasons = hdr.eligibility(analysis, blocker)
        return ('dv-to-81' in eligible), reasons.get('dv-to-81')

    def test_profile_7_is_allowed(self):
        self.assertEqual(self.reason(p7()), (True, None))

    def test_each_refused_profile_has_its_own_plain_reason(self):
        cases = [(dovi(5, 0), 'p5'), (dovi(8, 1), 'p81'), (dovi(8, 2), 'p82'), (dovi(8, 4), 'p84'),
                 (dovi(20, 0), 'p20'), (dovi(4, 2), 'old'), (dovi(9, 0), 'old'), (dovi(10, 0), 'old')]
        seen = set()
        for record, key in cases:
            ok, reason = self.reason(analyze(video([record])))
            self.assertFalse(ok)
            self.assertEqual(reason, hdr.TO81_REASONS[key])
            seen.add(reason)
        # 5, 8.1, 8.2, 8.4, 20 and the old profiles do not share one reason.
        self.assertEqual(len(seen), 6)

    def test_no_dolby_vision_and_non_hevc_and_dual_stream(self):
        self.assertEqual(self.reason(analyze(video())), (False, hdr.TO81_REASONS['none']))
        stream = video([dovi(7, 6, el=1)], codec_name='h264')
        blocker = hdr.stream_blocker(stream, {'streams': [stream]})
        self.assertIn('HEVC', blocker)
        self.assertEqual(self.reason(analyze(stream), blocker), (False, blocker))
        dual = video([dovi(7, 6, el=1)], disposition={'dependent': 1})
        blocker = hdr.stream_blocker(dual, {'streams': [dual]})
        self.assertEqual(self.reason(analyze(dual), blocker), (False, hdr.TO81_REASONS['dual-stream']))

    def test_profile_7_needs_the_base_layer_and_compatibility_6(self):
        self.assertEqual(hdr.to81_decision({'profile': 7, 'compatibility': 6, 'rpu': True, 'bl': True}), (True, ''))
        self.assertEqual(hdr.to81_decision({'profile': 7, 'compatibility': 6, 'rpu': True, 'bl': False}),
                         (False, hdr.TO81_REASONS['dual-stream']))
        for compatibility in (1, 0, 2, None):
            self.assertEqual(hdr.to81_decision({'profile': 7, 'compatibility': compatibility, 'rpu': True, 'bl': True}),
                             (False, hdr.TO81_REASONS['p7-base']))
        self.assertEqual(self.reason(analyze(video([dovi(7, 1, el=1)]))), (False, hdr.TO81_REASONS['p7-base']))

    def test_the_action_is_listed(self):
        self.assertIn('dv-to-81', hdr.ACTIONS)


class Operations(unittest.TestCase):
    def test_normalize_reads_the_two_switches_and_refuses_text(self):
        got = hdr.normalize_ops({'stream': 0, 'convert_dolby_vision_81': True, 'accept_fel_loss': True})
        self.assertTrue(got['to81'] and got['accept_fel'])
        self.assertFalse(hdr.normalize_ops({'stream': 0})['to81'])
        with self.assertRaises(ValueError):
            hdr.normalize_ops({'convert_dolby_vision_81': 'yes'})
        with self.assertRaises(ValueError):
            hdr.normalize_ops({'accept_fel_loss': 1})

    def test_active_tools_and_description(self):
        self.assertTrue(hdr.ops_active(ops(to81=True)))
        self.assertFalse(hdr.ops_active(ops()))
        self.assertEqual(hdr.required_tools(ops(to81=True)), {'dovi_tool'})
        self.assertEqual(hdr.required_tools(ops()), set())
        self.assertEqual(hdr.describe_ops(ops(to81=True)), 'Dolby Vision 7 to 8.1')

    def test_validate_accepts_profile_7_and_names_the_reason_otherwise(self):
        hdr.validate_ops(p7(), ops(to81=True))
        with self.assertRaises(ValueError) as caught:
            hdr.validate_ops(analyze(video([dovi(5, 0)])), ops(to81=True))
        self.assertIn('wrong colours', str(caught.exception))

    def test_it_cannot_be_combined_with_adding_or_removing_dolby_vision(self):
        for other in ({'strip_dolby_vision': True}, {'generate': 'hdr10'}):
            with self.assertRaises(ValueError):
                hdr.validate_ops(p7(), ops(to81=True, **other))

    def test_prediction(self):
        result = hdr.predicted_result(p7(), ops(to81=True))
        self.assertEqual((result['dolby_vision']['profile'], result['dolby_vision']['compatibility']), (8, 1))
        self.assertFalse(result['dolby_vision']['el'])
        self.assertEqual(result['converted_from'], 7)
        self.assertIn('dolby-vision', result['formats'])
        self.assertNotIn('converted_from', hdr.predicted_result(p7(), ops()))


class OneSample(unittest.TestCase):
    def sample(self, *units):
        return hdr.join_nals(list(units), 4)

    def test_enhancement_layer_dropped_and_rpu_replaced_in_place(self):
        slice_unit, old_rpu, new_rpu, el = nal(1, b'\x01\x02'), nal(62, b'old'), nal(62, b'new'), nal(63, b'el')
        sei = nal(39, b'\x80')
        new, stats = hdr.transform_sample(self.sample(sei, slice_unit, old_rpu, el), 4, ops(to81=True), new_rpu)
        self.assertEqual(hdr.split_nals(new, 4), [sei, slice_unit, new_rpu])
        self.assertEqual((stats['el_removed'], stats['rpu_replaced']), (1, 1))

    def test_rpu_in_front_of_other_units_keeps_its_place(self):
        slice_unit, old_rpu, new_rpu = nal(1, b'\x01'), nal(62, b'old'), nal(62, b'new')
        new, _ = hdr.transform_sample(self.sample(old_rpu, slice_unit), 4, ops(to81=True), new_rpu)
        self.assertEqual(hdr.split_nals(new, 4), [new_rpu, slice_unit])

    def test_zero_or_two_rpus_or_a_missing_unit_is_refused(self):
        new_rpu = nal(62, b'new')
        for units in ((nal(1),), (nal(62, b'a'), nal(62, b'b'))):
            with self.assertRaises(ValueError):
                hdr.transform_sample(self.sample(*units), 4, ops(to81=True), new_rpu)
        with self.assertRaises(ValueError):
            hdr.transform_sample(self.sample(nal(62, b'a')), 4, ops(to81=True), None)

    def test_other_operations_are_unchanged(self):
        new, stats = hdr.transform_sample(self.sample(nal(1), nal(62, b'a'), nal(63, b'b')), 4, ops(strip_dolby_vision=True))
        self.assertEqual(hdr.split_nals(new, 4), [nal(1)])
        self.assertNotIn('rpu_replaced', stats)


if __name__ == '__main__':
    unittest.main()
