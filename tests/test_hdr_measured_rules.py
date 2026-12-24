# Rules for the measured HDR routes: when HDR10+ may be added, when Dolby Vision 8.1 may be made from measured data, and what is written.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""What these tests prove, in plain words (no tool or file is needed).

- 'Add HDR10+' is offered for an HDR10 picture without HDR10+ (also when MaxCLL is missing), on Dolby Vision 8.1, and on profile 7
  only together with the change to 8.1; never on HLG, SDR, an 8.2 or 8.4 base, a picture that already has HDR10+, or when the frames
  could not be scanned.
- 'Dolby Vision from measured data' is offered for HDR10 with no Dolby Vision and no HDR10+, with or without MaxCLL.
- A colour matrix other than BT.2020 non-constant, or a bit depth other than 10, is refused with a plain sentence; a missing colour
  range counts as limited.
- Job validation, tools needed, the predicted result, the description and the dovi_tool settings (one shot per scene) are right.
- The HDR10+ message goes in front of the first picture-data unit, once, and never into a picture that has one."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import hdr_measure as measure
import hdr_metadata as hdr
from test_hdr_metadata import HDR10PLUS, LIGHT, MASTERING, analyze, dovi, eligible, nal, video


def ops(**keys):
    return hdr.normalize_ops(dict(keys))


class Eligibility(unittest.TestCase):
    def test_plain_hdr10_with_and_without_light_levels(self):
        for side in ([MASTERING, LIGHT], [MASTERING]):
            (ok, _), _, _ = eligible(video(side))
            self.assertTrue({'add-hdr10plus', 'dv-from-measured'} <= ok, side)

    def test_dolby_vision_81_may_get_hdr10plus_but_not_a_second_generation(self):
        (ok, reasons), _, _ = eligible(video([dovi(8, 1), MASTERING, LIGHT]))
        self.assertIn('add-hdr10plus', ok)
        self.assertNotIn('dv-from-measured', ok)
        self.assertEqual(reasons['dv-from-measured'], 'This video already has Dolby Vision.')

    def test_profile_7_is_allowed_for_the_action_but_validation_needs_the_81_change(self):
        stream = video([dovi(7, 6, el=1), MASTERING, LIGHT])
        (ok, _), analysis, _ = eligible(stream)
        self.assertIn('add-hdr10plus', ok)
        with self.assertRaises(ValueError) as caught:
            hdr.validate_ops(analysis, ops(add_hdr10plus=True))
        self.assertIn('7 to 8.1', str(caught.exception))
        hdr.validate_ops(analysis, ops(add_hdr10plus=True, convert_dolby_vision_81=True))

    def test_each_refusal_has_its_own_plain_reason(self):
        cases = {
            'hlg': (video([dovi(8, 4)], transfer='arib-std-b67'), 'HLG'),
            'sdr82': (video([dovi(8, 2)], transfer='bt709'), 'SDR'),
            'has-plus': (video([MASTERING, LIGHT], index=0), None),
            'profile10': (video([dovi(10, 1), MASTERING]), 'Dolby Vision 8.1'),
        }
        (ok, reasons), _, _ = eligible(cases['hlg'][0])
        self.assertNotIn('add-hdr10plus', ok)
        self.assertIn('HLG', reasons['add-hdr10plus'])
        (ok, reasons), _, _ = eligible(cases['sdr82'][0])
        self.assertNotIn('add-hdr10plus', ok)
        self.assertIn('SDR', reasons['add-hdr10plus'])
        (ok, reasons), _, _ = eligible(video([MASTERING, LIGHT]), [{'side_data_list': [HDR10PLUS]}])
        self.assertNotIn('add-hdr10plus', ok)
        self.assertEqual(reasons['add-hdr10plus'], 'This video already has HDR10+.')
        # HDR10+ present: Dolby Vision is made from it, not from a measurement.
        self.assertNotIn('dv-from-measured', ok)
        self.assertIn('HDR10+', reasons['dv-from-measured'])
        (ok, reasons), _, _ = eligible(cases['profile10'][0])
        self.assertNotIn('add-hdr10plus', ok)
        self.assertIn('Dolby Vision 8.1', reasons['add-hdr10plus'])

    def test_a_scan_that_read_no_frames_offers_nothing(self):
        (ok, reasons), _, _ = eligible(video([MASTERING, LIGHT]), complete=False)
        self.assertFalse({'add-hdr10plus', 'dv-from-measured'} & ok)
        self.assertIn('sampled', reasons['add-hdr10plus'])
        self.assertIn('sampled', reasons['dv-from-measured'])

    def test_pictures_that_cannot_be_measured_are_refused_in_plain_words(self):
        for extra, words in (({'color_space': 'bt2020c'}, 'bt2020nc'), ({'color_space': 'bt709'}, 'bt2020nc'),
                             ({'color_space': None}, 'bt2020nc'), ({'pix_fmt': 'yuv420p12le'}, '10-bit')):
            with self.subTest(extra=extra):
                (ok, reasons), _, _ = eligible(video([MASTERING, LIGHT], **extra))
                self.assertFalse({'add-hdr10plus', 'dv-from-measured'} & ok)
                self.assertIn(words, reasons['add-hdr10plus'])
                self.assertIn(words, reasons['dv-from-measured'])

    def test_a_blocked_stream_blocks_both_new_actions(self):
        (ok, reasons), _, blocker = eligible(video([MASTERING, LIGHT]), mkv_signal=({0x7670: b'x'}, ()))
        self.assertTrue(blocker)
        self.assertEqual(ok, set())
        self.assertEqual(reasons['add-hdr10plus'], blocker)
        self.assertEqual(reasons['dv-from-measured'], blocker)

    def test_colour_range(self):
        self.assertTrue(hdr.is_full_range({'color_range': 'pc'}))
        for value in ('tv', None, 'unknown'):
            self.assertFalse(hdr.is_full_range({'color_range': value}))
        self.assertEqual(analyze(video([MASTERING], color_range='pc'))['color_range'], 'pc')
        self.assertIsNone(analyze(video([MASTERING]))['color_range'])


class Validation(unittest.TestCase):
    def setUp(self):
        self.plain = analyze(video([MASTERING, LIGHT]))

    def test_new_keys_are_normalised(self):
        self.assertEqual(ops(generate_dolby_vision='measured')['generate'], 'measured')
        self.assertTrue(ops(add_hdr10plus=True)['add_plus'])
        self.assertFalse(ops()['add_plus'])
        with self.assertRaises(ValueError):
            ops(add_hdr10plus='yes')
        self.assertTrue(hdr.ops_active(ops(add_hdr10plus=True)))
        self.assertTrue(hdr.ops_active(ops(generate_dolby_vision='measured')))

    def test_valid_requests(self):
        for choice in ({'add_hdr10plus': True}, {'generate_dolby_vision': 'measured'},
                       {'generate_dolby_vision': 'measured', 'add_hdr10plus': True}):
            hdr.validate_ops(self.plain, ops(**choice))

    def test_removal_with_adding_is_refused(self):
        for choice in ({'add_hdr10plus': True, 'strip_hdr10plus': True}, {'add_hdr10plus': True, 'strip_dolby_vision': True}):
            with self.assertRaises(ValueError) as caught:
                hdr.validate_ops(self.plain, ops(**choice))
            self.assertIn('cannot be combined', str(caught.exception))

    def test_a_refused_action_names_the_video_and_the_reason(self):
        sdr = analyze(video([dovi(8, 2)], transfer='bt709'))
        with self.assertRaises(ValueError) as caught:
            hdr.validate_ops(sdr, ops(add_hdr10plus=True))
        self.assertIn('SDR', str(caught.exception))
        with self.assertRaises(ValueError):
            hdr.validate_ops(sdr, ops(generate_dolby_vision='measured'))

    def test_tools(self):
        self.assertEqual(hdr.required_tools(ops(add_hdr10plus=True)), {'hdr10plus_tool'})
        self.assertEqual(hdr.required_tools(ops(generate_dolby_vision='measured')), {'dovi_tool'})
        self.assertEqual(hdr.required_tools(ops(generate_dolby_vision='measured', add_hdr10plus=True)), {'dovi_tool', 'hdr10plus_tool'})
        self.assertEqual(hdr.required_tools(ops(add_hdr10plus=True, convert_dolby_vision_81=True)), {'dovi_tool', 'hdr10plus_tool'})


class Results(unittest.TestCase):
    def test_predicted_formats_and_text(self):
        plain = analyze(video([MASTERING, LIGHT]))
        result = hdr.predicted_result(plain, ops(add_hdr10plus=True))
        self.assertEqual(result['formats'], ['hdr10plus', 'hdr10'])
        self.assertEqual(hdr.title_variants(result), ['HDR10+'])
        result = hdr.predicted_result(plain, ops(add_hdr10plus=True, generate_dolby_vision='measured'))
        self.assertEqual(result['formats'], ['dolby-vision', 'hdr10plus', 'hdr10'])
        self.assertEqual((result['dolby_vision']['profile'], result['dolby_vision']['compatibility']), (8, 1))
        self.assertEqual(hdr.title_variants(result), ['Dolby Vision', 'HDR10+'])
        with81 = analyze(video([dovi(8, 1), MASTERING]))
        self.assertEqual(hdr.predicted_result(with81, ops(add_hdr10plus=True))['formats'], ['dolby-vision', 'hdr10plus', 'hdr10'])
        self.assertEqual(hdr.describe_ops(ops(add_hdr10plus=True)), 'HDR10+ from measured scenes')
        self.assertEqual(hdr.describe_ops(ops(generate_dolby_vision='measured')), 'Dolby Vision 8.1 from measured scenes')

    def test_generator_settings_have_one_shot_per_scene(self):
        analysis = analyze(video([MASTERING]))
        scenes = [{'first': 0, 'pictures': 30}, {'first': 30, 'pictures': 20}]
        shots = [{'start': 0, 'duration': 30, 'metadata_blocks': [{'Level1': {'min_pq': 0, 'max_pq': 3000, 'avg_pq': 1500}}]},
                 {'start': 30, 'duration': 20, 'metadata_blocks': [{'Level1': {'min_pq': 5, 'max_pq': 2300, 'avg_pq': 900}}]}]
        config = hdr.generator_config(analysis, 50, 'measured', shots=shots)
        self.assertEqual((config['profile'], config['length'], config['shots']), ('8.1', 50, shots))
        # No MaxCLL in the file: the brightest measured code, in nits (code 3000 is about 1000 nits... the exact value is the PQ curve's).
        self.assertEqual(config['level6']['max_frame_average_light_level'], 0)
        self.assertEqual(config['level6']['max_content_light_level'], hdr.measured_nits(3000))
        self.assertTrue(500 < hdr.measured_nits(3000) < 2000)
        # The file's own figures win when it has them.
        config = hdr.generator_config(analyze(video([MASTERING, LIGHT])), 50, 'measured', shots=shots)
        self.assertEqual((config['level6']['max_content_light_level'], config['level6']['max_frame_average_light_level']), (1000, 400))
        with self.assertRaises(ValueError):
            hdr.generator_config(analysis, 50, 'measured')
        self.assertEqual((hdr.measured_nits(0), hdr.measured_nits(4095)), (0, 10000))


class Insertion(unittest.TestCase):
    OFF = {'strip_dolby_vision': False, 'strip_hdr10plus': False}

    def sample(self, *units):
        return hdr.join_nals(list(units), 4)

    def test_one_message_goes_before_the_first_picture_unit(self):
        payload = measure.t35_payload({'AverageRGB': 5, 'MaxScl': [1, 2, 3], 'LuminanceDistributions': {
            'DistributionIndex': [1, 5, 10, 25, 50, 75, 90, 95, 99], 'DistributionValues': [1, 0, 255, 2, 3, 4, 5, 6, 7]}})
        vps, sps, pps, slice_a, slice_b = nal(32, b'v'), nal(33, b's'), nal(34, b'p'), nal(1, b'\x01\x02'), nal(1, b'\x03')
        new, _ = hdr.transform_sample(self.sample(vps, sps, pps, slice_a, slice_b), 4, self.OFF, plus=payload)
        units = hdr.split_nals(new, 4)
        self.assertEqual([hdr.nal_type(u) for u in units], [32, 33, 34, 39, 1, 1])
        self.assertEqual(hdr.hdr10plus_payloads(units), [payload])
        # Everything else is as it was.
        self.assertEqual([u for u in units if hdr.nal_type(u) != 39], [vps, sps, pps, slice_a, slice_b])

    def test_a_picture_that_has_one_already_is_refused(self):
        payload = bytes(hdr.HDR10PLUS_T35) + b'\x00' * 10
        existing = hdr.encode_sei_nal(b'\x4e\x01', [(4, payload)])
        with self.assertRaises(ValueError):
            hdr.transform_sample(self.sample(existing, nal(1, b'\x01')), 4, self.OFF, plus=payload)

    def test_no_picture_data_is_refused_and_no_plus_changes_nothing(self):
        with self.assertRaises(ValueError):
            hdr.transform_sample(self.sample(nal(32, b'v')), 4, self.OFF, plus=b'\xb5' + b'\x00' * 10)
        sample = self.sample(nal(32, b'v'), nal(1, b'\x01'))
        self.assertEqual(hdr.transform_sample(sample, 4, self.OFF)[0], sample)


if __name__ == '__main__':
    unittest.main()
