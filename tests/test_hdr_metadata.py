import sys
import unittest
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'src'))

import hdr_metadata as hdr  # noqa: E402

MASTERING = {'side_data_type': 'Mastering display metadata', 'max_luminance': '10000000/10000',
             'min_luminance': '50/10000'}
LIGHT = {'side_data_type': 'Content light level metadata', 'max_content': 1000, 'max_average': 400}
HDR10PLUS = {'side_data_type': 'HDR Dynamic Metadata SMPTE2094-40 (HDR10+)'}


def dovi(profile=8, compatibility=1, el=0, level=6):
    return {'side_data_type': 'DOVI configuration record', 'dv_profile': profile, 'dv_level': level,
            'rpu_present_flag': 1, 'el_present_flag': el, 'bl_present_flag': 1,
            'dv_bl_signal_compatibility_id': compatibility}


def video(side=(), transfer='smpte2084', **extra):
    stream = {'index': 0, 'codec_type': 'video', 'codec_name': 'hevc', 'profile': 'Main 10',
              'pix_fmt': 'yuv420p10le', 'width': 3840, 'height': 2160, 'avg_frame_rate': '24000/1001',
              'color_transfer': transfer, 'color_primaries': 'bt2020', 'color_space': 'bt2020nc',
              'side_data_list': list(side), 'disposition': {}}
    stream.update(extra)
    return stream


def analyze(stream, frames=(), complete=True):
    return hdr.analyze_stream(stream, list(frames), complete)


class ClassificationTests(unittest.TestCase):
    def test_sdr(self):
        a = analyze(video(transfer='bt709', color_primaries='bt709'))
        self.assertEqual(a['formats'], ['sdr'])
        self.assertEqual(a['summary'], 'SDR')

    def test_hdr10(self):
        a = analyze(video([MASTERING, LIGHT]))
        self.assertEqual(a['formats'], ['hdr10'])
        self.assertEqual(a['summary'], 'HDR10')
        self.assertEqual(a['mastering']['max_luminance'], Fraction(1000))
        self.assertEqual(a['content_light'], {'max_cll': 1000, 'max_fall': 400})

    def test_pq_without_mastering(self):
        a = analyze(video())
        self.assertEqual(a['formats'], ['pq'])
        self.assertEqual(a['summary'], 'PQ HDR (no mastering metadata)')

    def test_hdr10plus_from_frames(self):
        a = analyze(video([MASTERING]), [{'color_transfer': 'smpte2084', 'side_data_list': [HDR10PLUS]}])
        self.assertEqual(a['formats'], ['hdr10plus', 'hdr10'])
        self.assertEqual(a['summary'], 'HDR10+ · HDR10')

    def test_dolby_vision_81_hdr10(self):
        a = analyze(video([dovi(), MASTERING]))
        self.assertEqual(a['formats'], ['dolby-vision', 'hdr10'])
        self.assertEqual(a['summary'], 'Dolby Vision 8.1 · HDR10')

    def test_dolby_vision_81_hdr10plus(self):
        a = analyze(video([dovi(), MASTERING]), [{'side_data_list': [HDR10PLUS]}])
        self.assertEqual(a['formats'], ['dolby-vision', 'hdr10plus', 'hdr10'])

    def test_dolby_vision_5(self):
        a = analyze(video([dovi(5, 0)], transfer='unknown', color_primaries='unknown'))
        self.assertEqual(a['formats'], ['dolby-vision'])
        self.assertEqual(a['summary'], 'Dolby Vision 5')

    def test_dolby_vision_84_hlg(self):
        a = analyze(video([dovi(8, 4)], transfer='arib-std-b67'))
        self.assertEqual(a['formats'], ['dolby-vision', 'hlg'])
        self.assertEqual(a['summary'], 'Dolby Vision 8.4 · HLG')

    def test_dolby_vision_7_enhancement_layer(self):
        a = analyze(video([dovi(7, 6, el=1), MASTERING]))
        self.assertEqual(a['formats'], ['dolby-vision', 'hdr10'])
        self.assertEqual(a['summary'], 'Dolby Vision 7.6 (enhancement layer) · HDR10')

    def test_hlg(self):
        a = analyze(video(transfer='arib-std-b67'))
        self.assertEqual(a['formats'], ['hlg'])

    def test_dolby_vision_in_frames_only(self):
        a = analyze(video([MASTERING]), [{'side_data_list': [{'side_data_type': 'Dolby Vision RPU Data'}]}])
        self.assertEqual(a['dolby_vision']['source'], 'frames')
        self.assertIsNone(a['dolby_vision']['profile'])
        self.assertEqual(a['summary'], 'Dolby Vision (profile unknown) · HDR10')

    def test_stream_only_scan(self):
        self.assertEqual(analyze(video([MASTERING]), complete=False)['scan'], 'stream-only')


def eligible(stream, frames=(), movie=None, complete=True, mkv_signal=None):
    a = analyze(stream, frames, complete)
    blocker = hdr.stream_blocker(stream, movie or {'streams': [stream]}, mkv_signal)
    return hdr.eligibility(a, blocker), a, blocker


class EligibilityTests(unittest.TestCase):
    def test_hdr10plus_source(self):
        (ok, reasons), _, _ = eligible(video([MASTERING, LIGHT]), [{'side_data_list': [HDR10PLUS]}])
        self.assertEqual(ok, {'dv-from-hdr10plus', 'strip-hdr10plus'})
        self.assertIn('HDR10+', reasons['dv-from-hdr10'])
        self.assertEqual(reasons['strip-dv'], 'No Dolby Vision metadata.')

    def test_hdr10_source(self):
        (ok, _), _, _ = eligible(video([MASTERING, LIGHT]))
        self.assertEqual(ok, {'dv-from-hdr10'})

    def test_hdr10_without_light_level(self):
        (ok, reasons), _, _ = eligible(video([MASTERING]))
        self.assertEqual(ok, set())
        self.assertIn('MaxCLL', reasons['dv-from-hdr10'])

    def test_hdr10plus_without_mastering(self):
        (ok, _), _, _ = eligible(video(), [{'side_data_list': [HDR10PLUS]}])
        self.assertNotIn('dv-from-hdr10plus', ok)

    def test_dolby_vision_81(self):
        (ok, reasons), _, _ = eligible(video([dovi(), MASTERING]))
        self.assertEqual(ok, {'strip-dv'})
        self.assertEqual(reasons['dv-from-hdr10'], 'Already Dolby Vision.')

    def test_dolby_vision_7_strip(self):
        (ok, _), _, _ = eligible(video([dovi(7, 6, el=1), MASTERING]))
        self.assertIn('strip-dv', ok)

    def test_dolby_vision_5_and_84_cannot_strip(self):
        (ok5, _), _, _ = eligible(video([dovi(5, 0)], transfer='unknown'))
        (ok84, _), _, _ = eligible(video([dovi(8, 4)], transfer='arib-std-b67'))
        self.assertNotIn('strip-dv', ok5)
        self.assertNotIn('strip-dv', ok84)

    def test_stream_only_scan_disables_generation(self):
        (ok, _), _, _ = eligible(video([MASTERING, LIGHT]), complete=False)
        self.assertEqual(ok, set())

    def test_reserved_hlg_action(self):
        (ok, reasons), _, _ = eligible(video(transfer='arib-std-b67'))
        self.assertNotIn('dv84-from-hlg', ok)
        self.assertEqual(reasons['dv84-from-hlg'], hdr.RESERVED_REASON)

    def test_blockers(self):
        base = [MASTERING, LIGHT]
        cases = {
            'h264': video(base, codec_name='h264'),
            'stereo': video(base, tags={'stereo_mode': 'left_right'}),
            'dependent': video(base, disposition={'dependent': 1}),
            'interlaced': video(base, field_order='tt'),
            '8-bit': video(base, pix_fmt='yuv420p'),
            'main': video(base, profile='Main'),
            'dvh1': video(base, codec_tag_string='dvh1'),
        }
        for name, stream in cases.items():
            with self.subTest(name):
                (ok, _), _, blocker = eligible(stream)
                self.assertEqual(ok, set())
                self.assertTrue(blocker)

    def test_second_dependent_video_blocks(self):
        main = video([MASTERING, LIGHT])
        other = video(index=1, disposition={'dependent': 1})
        (ok, _), _, blocker = eligible(main, movie={'streams': [main, other]})
        self.assertEqual(ok, set())
        self.assertIn('Dual-track', blocker)

    def test_matroska_projection_blocks(self):
        (ok, _), _, blocker = eligible(video([MASTERING, LIGHT]), mkv_signal=({0x7670: b'x'}, ()))
        self.assertEqual(ok, set())
        self.assertTrue(blocker)
        (ok, _), _, _ = eligible(video([MASTERING, LIGHT]), mkv_signal=({}, ()))
        self.assertEqual(ok, {'dv-from-hdr10'})


class OperationTests(unittest.TestCase):
    def test_normalize(self):
        ops = hdr.normalize_ops({'stream': 0, 'generate_dolby_vision': 'hdr10plus'})
        self.assertEqual(ops, {'generate': 'hdr10plus', 'strip_dolby_vision': False, 'strip_hdr10plus': False})
        with self.assertRaises(ValueError):
            hdr.normalize_ops({'generate_dolby_vision': 'hlg'})
        with self.assertRaises(ValueError):
            hdr.normalize_ops({'strip_hdr10plus': 1})
        with self.assertRaises(ValueError):
            hdr.normalize_ops([])

    def test_validate(self):
        plus = analyze(video([MASTERING, LIGHT]), [{'side_data_list': [HDR10PLUS]}])
        plain = analyze(video([MASTERING, LIGHT]))
        make = lambda **k: {'generate': None, 'strip_dolby_vision': False, 'strip_hdr10plus': False, **k}
        hdr.validate_ops(plus, make(generate='hdr10plus'))
        hdr.validate_ops(plain, make(generate='hdr10'))
        for analysis, ops in ((plus, make(generate='hdr10')), (plain, make(generate='hdr10plus')),
                              (plain, make(strip_dolby_vision=True)), (plain, make(strip_hdr10plus=True)),
                              (plus, make(generate='hdr10plus', strip_dolby_vision=True))):
            with self.assertRaises(ValueError):
                hdr.validate_ops(analysis, ops)

    def test_required_tools(self):
        make = lambda g: {'generate': g, 'strip_dolby_vision': False, 'strip_hdr10plus': False}
        self.assertEqual(hdr.required_tools(make('hdr10plus')), {'hdr10plus_tool', 'dovi_tool'})
        self.assertEqual(hdr.required_tools(make('hdr10')), {'dovi_tool'})
        self.assertEqual(hdr.required_tools(make(None)), set())
        self.assertFalse(hdr.ops_active(make(None)))
        self.assertTrue(hdr.ops_active(make('hdr10')))


class TitleTests(unittest.TestCase):
    def ops(self, **k):
        return {'generate': None, 'strip_dolby_vision': False, 'strip_hdr10plus': False, **k}

    def test_generated_from_hdr10plus(self):
        a = analyze(video([MASTERING, LIGHT]), [{'side_data_list': [HDR10PLUS]}])
        result = hdr.predicted_result(a, self.ops(generate='hdr10plus'))
        self.assertEqual(hdr.title_variants(result), ['Generated Dolby Vision', 'HDR10+'])
        self.assertEqual(hdr.describe_ops(self.ops(generate='hdr10plus', strip_hdr10plus=True)),
                         'Dolby Vision 8.1 from HDR10+ · remove HDR10+')

    def test_strip_dolby_vision(self):
        a = analyze(video([dovi(), MASTERING]))
        result = hdr.predicted_result(a, self.ops(strip_dolby_vision=True))
        self.assertEqual(hdr.title_variants(result), ['HDR'])
        self.assertIsNone(result['dolby_vision'])

    def test_strip_hdr10plus_from_dolby_vision(self):
        a = analyze(video([dovi(), MASTERING]), [{'side_data_list': [HDR10PLUS]}])
        result = hdr.predicted_result(a, self.ops(strip_hdr10plus=True))
        self.assertEqual(hdr.title_variants(result), ['Dolby Vision', 'HDR'])

    def test_hlg(self):
        a = analyze(video(transfer='arib-std-b67'))
        self.assertEqual(hdr.title_variants(hdr.predicted_result(a, self.ops())), ['HLG'])


if __name__ == '__main__':
    unittest.main()
