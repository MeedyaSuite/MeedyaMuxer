# Exercise HDR classification, sample rewriting and native index verification with synthetic fixtures.
# Copyright © 2026 MWBM Partners. All rights reserved.

import hashlib
import struct
import sys
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'src'))

import hdr_metadata as hdr  # noqa: E402
from library_metadata import atoms, box, encode_boxes  # noqa: E402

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


# Verify how stream and frame evidence contributes to an HDR classification.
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


# Exercise safe HDR operations and their disabled reasons.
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


# Verify HDR job request validation and tool requirements.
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


# Check both displayed HDR formats and operation descriptions.
class TitleTests(unittest.TestCase):
    def ops(self, **k):
        return {'generate': None, 'strip_dolby_vision': False, 'strip_hdr10plus': False, **k}

    def test_generated_from_hdr10plus(self):
        a = analyze(video([MASTERING, LIGHT]), [{'side_data_list': [HDR10PLUS]}])
        result = hdr.predicted_result(a, self.ops(generate='hdr10plus'))
        self.assertEqual(hdr.title_variants(result), ['Dolby Vision', 'HDR10+'])
        self.assertEqual(hdr.describe_ops(self.ops(generate='hdr10plus', strip_hdr10plus=True)),
                         'Dolby Vision 8.1 from HDR10+ · remove HDR10+')

    def test_strip_dolby_vision(self):
        a = analyze(video([dovi(), MASTERING]))
        result = hdr.predicted_result(a, self.ops(strip_dolby_vision=True))
        self.assertEqual(hdr.title_variants(result), ['HDR'])
        self.assertIsNone(result['dolby_vision'])

    def test_dolby_vision_removal_names_the_retained_hdr(self):
        hybrid = analyze(video([dovi(), MASTERING]), [{'side_data_list': [HDR10PLUS]}])
        static = analyze(video([dovi(), MASTERING]))
        strip_dv = self.ops(strip_dolby_vision=True)
        strip_both = self.ops(strip_dolby_vision=True, strip_hdr10plus=True)
        self.assertEqual(hdr.describe_ops(strip_dv, hybrid), 'Remove Dolby Vision (Keep HDR10+)')
        self.assertEqual(hdr.describe_ops(strip_dv, static), 'Remove Dolby Vision (Keep HDR10 Base)')
        self.assertEqual(hdr.describe_ops(strip_both, hybrid), 'Remove Dolby Vision and HDR10+ (Keep HDR10 Base)')
        self.assertEqual(hdr.predicted_result(hybrid, strip_dv)['formats'], ['hdr10plus', 'hdr10'])
        self.assertEqual(hdr.predicted_result(hybrid, strip_both)['formats'], ['hdr10'])

    def test_strip_hdr10plus_from_dolby_vision(self):
        a = analyze(video([dovi(), MASTERING]), [{'side_data_list': [HDR10PLUS]}])
        result = hdr.predicted_result(a, self.ops(strip_hdr10plus=True))
        self.assertEqual(hdr.title_variants(result), ['Dolby Vision', 'HDR'])

    def test_hlg(self):
        a = analyze(video(transfer='arib-std-b67'))
        self.assertEqual(hdr.title_variants(hdr.predicted_result(a, self.ops())), ['HLG'])


SEI_HEADER = bytes((39 << 1, 1))


def sei(*messages):
    return hdr.encode_sei_nal(SEI_HEADER, messages)


def nal(kind, payload=b'\x11\x22'):
    return bytes((kind << 1, 1)) + payload


HDR10PLUS_MESSAGE = (4, hdr.HDR10PLUS_T35 + b'\x00\x00\x01\x02\x03payload')
MASTERING_MESSAGE = (137, bytes(range(24)))
CAPTION_MESSAGE = (4, b'\xb5\x00\x31GA94\x03abc')


# Check numerical conversions used in Dolby Vision metadata.
class NumberTests(unittest.TestCase):
    def test_pq_codes(self):
        self.assertEqual(hdr.pq_code(10000), 4095)
        self.assertEqual(hdr.pq_code(0), 0)
        self.assertAlmostEqual(hdr.pq_code(100), 2081, delta=1)
        self.assertAlmostEqual(hdr.pq_code(1000), 3079, delta=1)

    def test_levels(self):
        self.assertEqual(hdr.dovi_level(3840, 2160, Fraction(24000, 1001)), 6)
        self.assertEqual(hdr.dovi_level(1920, 1080, 24), 3)
        self.assertEqual(hdr.dovi_level(3840, 2160, '60'), 9)
        with self.assertRaises(ValueError):
            hdr.dovi_level(7680, 4320, 240)

    def test_record(self):
        record = hdr.dovi_record(8, 6, 1)
        self.assertEqual(len(record), 24)
        self.assertEqual(record[:5], bytes.fromhex('0100103510'))
        self.assertEqual(hdr.dovi_box_type(record), b'dvvC')
        self.assertEqual(hdr.dovi_box_type(hdr.dovi_record(7, 6, 6, el=True)), b'dvcC')
        boxed = hdr.dovi_box(record)
        self.assertEqual(boxed[4:8], b'dvvC')
        self.assertEqual(len(boxed), 32)

    def test_record_from_side_data(self):
        self.assertEqual(hdr.record_from_side_data(dovi(8, 1, level=6)), hdr.dovi_record(8, 6, 1))
        self.assertEqual(hdr.record_from_side_data(dovi(7, 6, el=1)),
                         hdr.dovi_record(7, 6, 6, el=True))

    def test_generator_config(self):
        a = analyze(video([MASTERING, LIGHT]))
        plus = hdr.generator_config(a, 240, 'hdr10plus')
        self.assertEqual(plus['level6'], {
            'max_display_mastering_luminance': 1000, 'min_display_mastering_luminance': 50,
            'max_content_light_level': 1000, 'max_frame_average_light_level': 400})
        self.assertEqual((plus['profile'], plus['cm_version'], plus['length']), ('8.1', 'V40', 240))
        self.assertNotIn('shots', plus)
        static = hdr.generator_config(a, 240, 'hdr10')
        block = static['shots'][0]['metadata_blocks'][0]['Level1']
        self.assertEqual((static['shots'][0]['start'], static['shots'][0]['duration']), (0, 240))
        self.assertEqual(block['max_pq'], hdr.pq_code(1000))
        self.assertEqual(block['avg_pq'], hdr.pq_code(400))
        with self.assertRaises(ValueError):
            hdr.generator_config(analyze(video()), 1, 'hdr10')


# Check HEVC NAL and SEI parsing against controlled payloads.
class NalTests(unittest.TestCase):
    def test_split_join(self):
        nals = [nal(32), nal(1, b'\x00' * 7), nal(39)]
        for size in (2, 4):
            self.assertEqual(hdr.split_nals(hdr.join_nals(nals, size), size), nals)
        with self.assertRaises(ValueError):
            hdr.split_nals(b'\x00\x00\x00\x00', 4)
        with self.assertRaises(ValueError):
            hdr.split_nals(b'\x00\x00\x00\x09\x01', 4)
        self.assertEqual(hdr.nal_type(nal(62)), 62)

    def test_escape_round_trip(self):
        for payload in (b'\x00\x00\x00', b'\x00\x00\x01', b'\x00\x00\x03', b'\x00\x00\x00\x00\x02', b'\x05\x06'):
            message = (4, payload)
            encoded = sei(message)
            self.assertEqual(list(hdr.split_sei(encoded, 2)), [message])
            self.assertNotIn(b'\x00\x00\x00', encoded[2:])
            self.assertNotIn(b'\x00\x00\x01', encoded[2:])

    def test_long_message_sizes(self):
        message = (300, bytes(range(256)) * 2)
        self.assertEqual(list(hdr.split_sei(sei(message), 2)), [message])

    def test_remove_hdr10plus(self):
        only = sei(HDR10PLUS_MESSAGE)
        self.assertEqual(hdr.remove_hdr10plus(only), (None, 1))
        mixed = sei(MASTERING_MESSAGE, HDR10PLUS_MESSAGE)
        cleaned, removed = hdr.remove_hdr10plus(mixed)
        self.assertEqual(removed, 1)
        self.assertEqual(list(hdr.split_sei(cleaned, 2)), [MASTERING_MESSAGE])
        self.assertEqual(hdr.remove_hdr10plus(cleaned), (cleaned, 0))
        plain = sei(MASTERING_MESSAGE)
        self.assertEqual(hdr.remove_hdr10plus(plain), (plain, 0))
        captions = sei(CAPTION_MESSAGE, HDR10PLUS_MESSAGE)
        kept, _ = hdr.remove_hdr10plus(captions)
        self.assertEqual(list(hdr.split_sei(kept, 2)), [CAPTION_MESSAGE])
        self.assertEqual(hdr.remove_hdr10plus(nal(1)), (nal(1), 0))
        self.assertEqual(hdr.hdr10plus_payloads([only, nal(1), plain]), [HDR10PLUS_MESSAGE[1]])


# Check that HDR edits retain unrelated NAL payloads.
class SampleTransformTests(unittest.TestCase):
    OFF = {'generate': None, 'strip_dolby_vision': False, 'strip_hdr10plus': False}

    def sample(self, *nals, size=4):
        return hdr.join_nals(list(nals), size)

    def test_strip_dolby_vision(self):
        sample = self.sample(nal(32), nal(1), nal(62), nal(63))
        result, stats = hdr.transform_sample(sample, 4, dict(self.OFF, strip_dolby_vision=True))
        self.assertEqual(hdr.split_nals(result, 4), [nal(32), nal(1)])
        self.assertEqual((stats['rpu_removed'], stats['el_removed']), (1, 1))

    def test_strip_hdr10plus(self):
        sample = self.sample(sei(MASTERING_MESSAGE, HDR10PLUS_MESSAGE), nal(1), sei(HDR10PLUS_MESSAGE))
        result, stats = hdr.transform_sample(sample, 4, dict(self.OFF, strip_hdr10plus=True))
        self.assertEqual(stats['hdr10plus_removed'], 2)
        out = hdr.split_nals(result, 4)
        self.assertEqual(len(out), 2)
        self.assertEqual(hdr.hdr10plus_payloads(out), [])

    def test_inject_before_end_of_sequence(self):
        rpu = nal(62, b'rpu')
        sample = self.sample(nal(1), nal(36), nal(37))
        result, _ = hdr.transform_sample(sample, 4, self.OFF, rpu)
        self.assertEqual(hdr.split_nals(result, 4), [nal(1), rpu, nal(36), nal(37)])
        result, _ = hdr.transform_sample(self.sample(nal(1), nal(40)), 4, self.OFF, rpu)
        self.assertEqual(hdr.split_nals(result, 4), [nal(1), nal(40), rpu])

    def test_existing_rpu_blocks_injection(self):
        with self.assertRaises(ValueError):
            hdr.transform_sample(self.sample(nal(1), nal(62)), 4, self.OFF, nal(62))

    def test_core_signature_is_stable(self):
        base = [nal(32), sei(MASTERING_MESSAGE), nal(1)]
        decorated = [nal(32), sei(MASTERING_MESSAGE, HDR10PLUS_MESSAGE), sei(HDR10PLUS_MESSAGE),
                     nal(1), nal(62), nal(63)]
        self.assertEqual(hdr.core_signature(base), hdr.core_signature(decorated))
        for ops in ({'generate': None, 'strip_dolby_vision': True, 'strip_hdr10plus': True},):
            result, _ = hdr.transform_sample(hdr.join_nals(decorated, 4), 4, ops)
            self.assertEqual(hdr.core_signature(hdr.split_nals(result, 4)), hdr.core_signature(base))

    def test_split_annexb(self):
        data = (b'\x00\x00\x00\x01' + nal(62, b'a') + b'\x00\x00\x01' + nal(62, b'bb')
                + b'\x00\x00\x00\x01' + nal(62, b'c') + b'\x00\x00')
        self.assertEqual(hdr.split_annexb(data), [nal(62, b'a'), nal(62, b'bb'), nal(62, b'c')])
        self.assertEqual(hdr.split_annexb(b''), [])

    def test_generated_rpu_records_become_hevc_nals(self):
        raw = b'\x19\x08\x09\x40\x00\x00\x03\x01\x80'
        hevc = b'\x7c\x01' + raw
        start = b'\x00\x00\x00\x01'
        self.assertEqual(hdr.generated_rpu_nals(start + raw + start + hevc, 2), [hevc, hevc])
        with self.assertRaisesRegex(ValueError, 'Expected 2.*found 1'):
            hdr.generated_rpu_nals(start + raw, 2)
        with self.assertRaisesRegex(ValueError, 'RPU 2 has an invalid payload prefix'):
            hdr.generated_rpu_nals(start + raw + start + b'\x7c\x01bad', 2)

    def test_presentation_ranks(self):
        # Decode order of an I P B B style stream: pts 0, 3, 1, 2.
        self.assertEqual(hdr.presentation_ranks([0, 3, 1, 2]), [0, 3, 1, 2])
        self.assertEqual(hdr.presentation_ranks([0, 1000, 2000]), [0, 1, 2])
        self.assertEqual(hdr.presentation_ranks([2000, 0, 1000]), [2, 0, 1])
        with self.assertRaises(ValueError):
            hdr.presentation_ranks([0, 1, 1])
        with self.assertRaises(ValueError):
            hdr.presentation_ranks([0, None])


def build_mp4(path, samples, moov_first=False, entry_children=()):
    """Write a minimal one-track hvc1 MP4 with two chunks."""
    ftyp = box(b'ftyp', b'isom\x00\x00\x02\x00isom')
    hvcc = box(b'hvcC', bytes([1] + [0] * 20 + [0xFF, 0]))
    entry = bytes(6) + struct.pack('>H', 1) + bytes(70) + hvcc + b''.join(entry_children)
    stsd = struct.pack('>II', 0, 1) + box(b'hvc1', entry)
    count = len(samples)
    stts = struct.pack('>IIII', 0, 1, count, 1000)
    stsc = struct.pack('>IIIII', 0, 2, 1, 3, 1)[:8] + struct.pack('>III', 1, 3, 1) + struct.pack('>III', 2, 2, 1)
    stsz = struct.pack('>III', 0, 0, count) + struct.pack(f'>{count}I', *[len(x) for x in samples])

    def moov(offsets):
        stco = struct.pack('>II', 0, 2) + struct.pack('>II', *offsets)
        stbl = encode_boxes([(b'stsd', stsd), (b'stts', stts), (b'stsc', stsc), (b'stsz', stsz), (b'stco', stco)])
        tkhd = bytes([0, 0, 0, 3]) + bytes(8) + struct.pack('>I', 1) + bytes(100)
        hdlr = bytes(8) + b'vide' + bytes(13)
        mdhd = bytes(4) + bytes(8) + struct.pack('>II', 24000, count * 1000) + bytes(4)
        minf = box(b'stbl', stbl)
        mdia = encode_boxes([(b'mdhd', mdhd), (b'hdlr', hdlr), (b'minf', minf)])
        trak = encode_boxes([(b'tkhd', tkhd), (b'mdia', mdia)])
        return box(b'moov', encode_boxes([(b'mvhd', bytes(100)), (b'trak', trak)]))

    payload = b''.join(samples)
    mdat = box(b'mdat', payload)
    size = len(moov((0, 0))) if moov_first else 0
    start = len(ftyp) + size + 8
    offsets = (start, start + sum(len(x) for x in samples[:3]))
    body = ftyp + moov(offsets) + mdat if moov_first else ftyp + mdat + moov(offsets)
    Path(path).write_bytes(body)


def sample_nals(k):
    return hdr.join_nals([nal(1, bytes([k]) * (k + 2))], 4)


# Exercise native MP4 index and sample rewriting.
class Mp4Tests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.dir = Path(self.folder.name)
        self.samples = [sample_nals(k) for k in range(5)]
        self.source = self.dir / 'source.mp4'
        build_mp4(self.source, self.samples)

    def table(self, path):
        movie = dict(atoms(Path(path).read_bytes()[len(box(b'ftyp', b'isom\x00\x00\x02\x00isom')):]))
        return movie

    def stbl(self, path):
        data = Path(path).read_bytes()
        offset = 0
        top = {}
        while offset < len(data):
            size = int.from_bytes(data[offset:offset + 4], 'big')
            header = 8
            if size == 1:
                size = int.from_bytes(data[offset + 8:offset + 16], 'big')
                header = 16
            top[data[offset + 4:offset + 8]] = data[offset + header:offset + size]
            offset += size
        trak = dict(atoms(dict(atoms(top[b'moov']))[b'trak']))
        return dict(atoms(dict(atoms(dict(atoms(trak[b'mdia']))[b'minf']))[b'stbl'])), top

    def test_read_and_iterate(self):
        layout = hdr.read_video_track(self.source)
        self.assertEqual(layout['length_size'], 4)
        self.assertEqual(layout['sizes'], [len(x) for x in self.samples])
        self.assertEqual(layout['entry_type'], b'hvc1')
        self.assertEqual(list(hdr.iter_samples(self.source, layout)), self.samples)

    def test_unsupported_entry(self):
        data = self.source.read_bytes().replace(b'hvc1', b'avc1')
        bad = self.dir / 'bad.mp4'
        bad.write_bytes(data)
        with self.assertRaises(ValueError):
            hdr.read_video_track(bad)

    def test_rewrite_adds_record_and_sizes(self):
        record = hdr.dovi_record(8, 6, 1)
        rpu = nal(62, b'rpu')
        target = self.dir / 'converted.mp4'
        fractions = []

        def transform(k, sample):
            return hdr.transform_sample(sample, 4, {}, rpu)[0]

        count, digest = hdr.rewrite_mp4_samples(self.source, target, transform, record, fractions.append)
        self.assertEqual(count, 5)
        self.assertEqual(fractions[-1], 1.0)
        expected = [transform(k, x) for k, x in enumerate(self.samples)]
        combined = hashlib.sha256()
        for sample in expected:
            combined.update(hashlib.sha256(sample).digest())
        self.assertEqual(digest, combined.hexdigest())
        layout = hdr.read_video_track(target)
        self.assertEqual(layout['sizes'], [len(x) for x in expected])
        self.assertEqual(len(layout['chunk_offsets']), 1)
        self.assertEqual(list(hdr.iter_samples(target, layout)), expected)
        old, _ = self.stbl(self.source)
        new, top = self.stbl(target)
        self.assertEqual(new[b'stts'], old[b'stts'])
        self.assertIn(b'co64', new)
        self.assertNotIn(b'stco', new)
        self.assertIn(hdr.dovi_box(record), new[b'stsd'])
        self.assertEqual(list(top)[:3], [b'ftyp', b'mdat', b'moov'])

    def test_rewrite_removes_record(self):
        old_record = hdr.dovi_record(8, 6, 1)
        source = self.dir / 'with_dv.mp4'
        build_mp4(source, self.samples, entry_children=(hdr.dovi_box(old_record),))
        target = self.dir / 'stripped.mp4'
        hdr.rewrite_mp4_samples(source, target, lambda k, sample: sample, None)
        new, _ = self.stbl(target)
        self.assertNotIn(b'dvvC', new[b'stsd'])
        self.assertEqual(list(hdr.iter_samples(target, hdr.read_video_track(target))), self.samples)

    def test_set_boxes_in_place(self):
        record = hdr.dovi_record(8, 6, 1)
        hdr.set_mp4_dovi_boxes(self.source, {1: record})
        new, _ = self.stbl(self.source)
        self.assertIn(hdr.dovi_box(record), new[b'stsd'])
        other = hdr.dovi_record(8, 9, 1)
        hdr.set_mp4_dovi_boxes(self.source, {1: other})
        new, _ = self.stbl(self.source)
        self.assertIn(hdr.dovi_box(other), new[b'stsd'])
        self.assertNotIn(hdr.dovi_box(record), new[b'stsd'])
        hdr.set_mp4_dovi_boxes(self.source, {1: None})
        new, _ = self.stbl(self.source)
        self.assertNotIn(b'dvvC', new[b'stsd'])
        with self.assertRaises(ValueError):
            hdr.set_mp4_dovi_boxes(self.source, {99: record})

    def test_set_boxes_requires_tail_index(self):
        front = self.dir / 'front.mp4'
        build_mp4(front, self.samples, moov_first=True)
        with self.assertRaises(ValueError):
            hdr.set_mp4_dovi_boxes(front, {1: hdr.dovi_record(8, 6, 1)})


if __name__ == '__main__':
    unittest.main()
