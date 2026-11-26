# Check HDR worker staging, timing and payload verification independently of external encoders.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Tests for the HDR staging helpers in remux_helper that need no FFmpeg or HDR tools."""
import sys
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'src'))

import hdr_metadata as hdr  # noqa: E402
import remux_helper as worker  # noqa: E402
from test_hdr_metadata import HDR10PLUS_MESSAGE, MASTERING_MESSAGE, build_mp4, nal, sei  # noqa: E402


# Compare presentation times across differing rational clocks.
class PacketTimingTests(unittest.TestCase):
    def test_same_times_across_time_bases(self):
        a = (Fraction(1, 1000), [(0, 0, 41, 'K'), (42, 42, 41, '_')])
        b = (Fraction(1, 16000), [(0, -672, 666, 'K'), (672, 0, 666, '_')])
        self.assertTrue(worker.same_presentation_times(a, b))

    def test_different_times(self):
        a = (Fraction(1, 1000), [(0, 0, 1, ''), (42, 42, 1, '')])
        b = (Fraction(1, 1000), [(0, 0, 1, ''), (60, 60, 1, '')])
        self.assertFalse(worker.same_presentation_times(a, b))
        self.assertFalse(worker.same_presentation_times(a, (a[0], a[1][:1])))
        self.assertFalse(worker.same_presentation_times(a, (a[0], [(None, 0, 1, ''), (42, 42, 1, '')])))


# Check native signaling normalization and staged-track verification.
class SideDataTests(unittest.TestCase):
    def test_order_does_not_matter(self):
        one = [{'side_data_type': 'A', 'x': 1}, {'side_data_type': 'B', 'x': 2}]
        self.assertEqual(worker.side_data_key(one), worker.side_data_key(list(reversed(one))))
        self.assertNotEqual(worker.side_data_key(one), worker.side_data_key(one[:1]))
        changed = [dict(one[0], x=9), one[1]]
        self.assertNotEqual(worker.side_data_key(one), worker.side_data_key(changed))

    def test_staged_stream_check(self):
        base = {'codec_name': 'hevc', 'pix_fmt': 'yuv420p10le', 'width': 3840, 'height': 2160,
                'color_transfer': 'smpte2084', 'side_data_list': [{'side_data_type': 'X'}]}
        record = hdr.record_fields(hdr.dovi_record(8, 6, 1))
        with_record = dict(base, side_data_list=base['side_data_list'] + [
            dict(record, side_data_type=worker.DOVI_SIDE_DATA)])
        worker.check_staged_stream('file', base, with_record, record)
        worker.check_staged_stream('file', base, base, None)
        with self.assertRaises(RuntimeError):
            worker.check_staged_stream('file', base, base, record)
        with self.assertRaises(RuntimeError):
            worker.check_staged_stream('file', base, with_record, None)
        with self.assertRaises(RuntimeError):
            worker.check_staged_stream('file', base, with_record, dict(record, dv_level=9))
        with self.assertRaises(RuntimeError):
            worker.check_staged_stream('file', base, dict(with_record, pix_fmt='yuv420p'), record)

    def test_record_fields_round_trip(self):
        self.assertEqual(hdr.record_fields(hdr.dovi_record(8, 6, 1)), {
            'dv_profile': 8, 'dv_level': 6, 'dv_bl_signal_compatibility_id': 1,
            'rpu_present_flag': 1, 'el_present_flag': 0, 'bl_present_flag': 1})
        self.assertEqual(hdr.record_fields(hdr.dovi_record(7, 6, 6, el=True))['el_present_flag'], 1)


# Check that per-sample verification catches unexpected HDR or video changes.
class ConvertedSampleTests(unittest.TestCase):
    OFF = {'generate': None, 'strip_dolby_vision': False, 'strip_hdr10plus': False}

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        self.samples = [hdr.join_nals([sei(MASTERING_MESSAGE, HDR10PLUS_MESSAGE), nal(1, bytes([k]) * 5), nal(36)], 4)
                        for k in range(5)]
        self.split = self.dir / 'split.mp4'
        build_mp4(self.split, self.samples)

    def convert(self, ops, rpus=None, ranks=None):
        converted = self.dir / 'converted.mp4'
        transform_ops = {key: ops[key] for key in ('strip_dolby_vision', 'strip_hdr10plus')}
        ranks = ranks or list(range(5))

        def change(k, sample):
            return hdr.transform_sample(sample, 4, transform_ops, rpus[ranks[k]] if ops['generate'] else None)[0]

        hdr.rewrite_mp4_samples(self.split, converted, change, None)
        return converted

    def test_generated_rpus_pass(self):
        rpus = [nal(62, bytes([k]) * 4) for k in range(5)]
        ops = dict(self.OFF, generate='hdr10plus')
        converted = self.convert(ops, rpus)
        self.assertEqual(worker.verify_converted_samples(self.split, converted, ops, rpus, list(range(5)), 4), 5)

    def test_wrong_rpu_order_fails(self):
        rpus = [nal(62, bytes([k]) * 4) for k in range(5)]
        ops = dict(self.OFF, generate='hdr10plus')
        converted = self.convert(ops, rpus)
        with self.assertRaises(RuntimeError):
            worker.verify_converted_samples(self.split, converted, ops, rpus, [1, 0, 2, 3, 4], 4)

    def test_strip_hdr10plus_passes_and_unexpected_change_fails(self):
        ops = dict(self.OFF, strip_hdr10plus=True)
        converted = self.convert(ops)
        self.assertEqual(worker.verify_converted_samples(self.split, converted, ops, [], [], 4), 5)
        # The same output must fail when HDR10+ was supposed to be kept.
        with self.assertRaises(RuntimeError):
            worker.verify_converted_samples(self.split, converted, self.OFF, [], [], 4)

    def test_video_change_is_detected(self):
        ops = self.OFF
        converted = self.dir / 'converted.mp4'
        hdr.rewrite_mp4_samples(self.split, converted,
                                lambda k, s: s.replace(b'\x02' * 5, b'\x09' * 5), None)
        with self.assertRaises(RuntimeError):
            worker.verify_converted_samples(self.split, converted, ops, [], [], 4)


if __name__ == '__main__':
    unittest.main()
