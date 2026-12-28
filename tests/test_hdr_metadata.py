# Exercise HDR classification, sample rewriting and native index verification with synthetic fixtures.
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# What this file is for: src/engine/hdr_metadata.py decides what kind of HDR a video track holds (SDR, HDR10,
# HDR10+, HLG, Dolby Vision profiles), which conversions are safe, and performs them by rewriting HEVC
# samples inside an MP4 (adding or removing Dolby Vision RPU units, HDR10+ SEI messages and the dvvC/dvcC
# configuration box). These tests use tiny hand-made streams and a minimal hand-written MP4 writer, so they
# run quickly and need no FFmpeg or Dolby tools. Other test files (test_hdr_worker.py) reuse several helpers
# defined here: build_mp4, sei, nal and the message constants.

# Standard-library imports: hashing, binary packing, paths, temp folders, unittest and exact fractions.
# SHA-256 checksums of samples.
import hashlib
# Packs numbers into big-endian MP4 bytes.
import struct
# sys.path edit below.
import sys
# Scratch folders deleted afterwards.
import tempfile
# Python's built-in test framework.
import unittest
# Exact rational numbers, so luminance values do not suffer float rounding.
from fractions import Fraction
# Object-style file paths.
from pathlib import Path

# Make the project's src/ folder importable (this file sits in tests/, src/ is its sibling).
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'src' / 'engine'))

# hdr = module under test; atoms/box/encode_boxes are the project's MP4 box reader and writers.
import hdr_metadata as hdr  # noqa: E402
from library_metadata import atoms, box, encode_boxes  # noqa: E402

# ffprobe-style side-data records used to build fake streams. Mastering display: max 1000 nits, min 0.005 nits.
MASTERING = {'side_data_type': 'Mastering display metadata', 'max_luminance': '10000000/10000',
             'min_luminance': '50/10000'}
# Content light level: MaxCLL 1000 nits, MaxFALL 400 nits.
LIGHT = {'side_data_type': 'Content light level metadata', 'max_content': 1000, 'max_average': 400}
# HDR10+ dynamic metadata (SMPTE ST 2094-40); only the type name matters to the classifier.
HDR10PLUS = {'side_data_type': 'HDR Dynamic Metadata SMPTE2094-40 (HDR10+)'}


# Builds an ffprobe-style Dolby Vision configuration record for a fake stream.
# Inputs: profile, bl_signal_compatibility_id (1 = HDR10 base, 4 = HLG base, 0 = none), el (enhancement
# layer flag) and level. Returns a dict as ffprobe would report it.
def dovi(profile=8, compatibility=1, el=0, level=6):
    # Dictionary shaped like ffprobe's Dolby Vision configuration record.
    return {'side_data_type': 'DOVI configuration record', 'dv_profile': profile, 'dv_level': level,
            'rpu_present_flag': 1, 'el_present_flag': el, 'bl_present_flag': 1,
            'dv_bl_signal_compatibility_id': compatibility}


# Builds an ffprobe-style video stream description: 4K 24000/1001 fps 10-bit HEVC Main 10 by default.
# side = side-data records; transfer = colour transfer name (smpte2084 = PQ); extra keyword arguments
# override or add stream fields (for example codec_name='h264' to build a blocked case).
def video(side=(), transfer='smpte2084', **extra):
    # Default stream fields: 4K 10-bit HEVC, BT.2020 colour.
    stream = {'index': 0, 'codec_type': 'video', 'codec_name': 'hevc', 'profile': 'Main 10',
              'pix_fmt': 'yuv420p10le', 'width': 3840, 'height': 2160, 'avg_frame_rate': '24000/1001',
              'color_transfer': transfer, 'color_primaries': 'bt2020', 'color_space': 'bt2020nc',
              'side_data_list': list(side), 'disposition': {}}
    # dict.update lets callers replace any default above.
    stream.update(extra)
    # Give back the finished fake stream.
    return stream


# Runs the classifier on a fake stream and fake per-frame data. complete=False means the frame scan was
# cut short (stream-only evidence).
def analyze(stream, frames=(), complete=True):
    # Classify; the frame list is copied so the caller's tuple is not shared.
    return hdr.analyze_stream(stream, list(frames), complete)


# Protects hdr.analyze_stream, the classifier that names a track's HDR formats and builds its one-line
# summary. A regression would show the wrong format badge in the app or enable the wrong conversions.
# Verify how stream and frame evidence contributes to an HDR classification.
class ClassificationTests(unittest.TestCase):
    # Scenario: BT.709 video with no HDR data. Failure means ordinary video is labelled HDR.
    def test_sdr(self):
        # BT.709 is the standard-dynamic-range colour setup.
        a = analyze(video(transfer='bt709', color_color_primaries='bt709'))
        # The detected formats, in display order.
        self.assertEqual(a['formats'], ['sdr'])
        # The one-line summary shown to users.
        self.assertEqual(a['summary'], 'SDR')

    # Scenario: PQ video with mastering and light-level data. Failure means plain HDR10 is misnamed or its
    # numbers (1000 nit maximum, MaxCLL/MaxFALL) are parsed wrongly.
    def test_hdr10(self):
        # Classify a fake stream with the given evidence.
        a = analyze(video([MASTERING, LIGHT]))
        # The detected formats, in display order.
        self.assertEqual(a['formats'], ['hdr10'])
        # The one-line summary shown to users.
        self.assertEqual(a['summary'], 'HDR10')
        # '10000000/10000' is parsed as an exact fraction: 1000 nits.
        self.assertEqual(a['mastering']['max_luminance'], Fraction(1000))
        # MaxCLL and MaxFALL as parsed.
        self.assertEqual(a['content_light'], {'max_cll': 1000, 'max_fall': 400})

    # Scenario: PQ transfer but no mastering data. Failure means such a stream is called full HDR10 although
    # conversions that need mastering data would then fail.
    def test_pq_without_mastering(self):
        # Classify a fake stream with the given evidence.
        a = analyze(video())
        # The detected formats, in display order.
        self.assertEqual(a['formats'], ['pq'])
        # The one-line summary shown to users.
        self.assertEqual(a['summary'], 'PQ HDR (no mastering metadata)')

    # Scenario: HDR10+ evidence appears only in a frame's side data, not on the stream. Failure means
    # dynamic metadata hidden in frames is missed.
    def test_hdr10plus_from_frames(self):
        # Classify a fake stream with the given evidence.
        a = analyze(video([MASTERING]), [{'color_transfer': 'smpte2084', 'side_data_list': [HDR10PLUS]}])
        # The detected formats, in display order.
        self.assertEqual(a['formats'], ['hdr10plus', 'hdr10'])
        # The one-line summary shown to users.
        self.assertEqual(a['summary'], 'HDR10+ · HDR10')

    # Scenario: Dolby Vision profile 8.1 (HDR10-compatible base) plus mastering data. Failure means the
    # profile number or the HDR10 fallback is missing from the summary.
    def test_dolby_vision_81_hdr10(self):
        # Classify a fake stream with the given evidence.
        a = analyze(video([dovi(), MASTERING]))
        # The detected formats, in display order.
        self.assertEqual(a['formats'], ['dolby-vision', 'hdr10'])
        # The one-line summary shown to users.
        self.assertEqual(a['summary'], 'Dolby Vision 8.1 · HDR10')

    # Scenario: Dolby Vision 8.1 whose frames also carry HDR10+. Failure means the hybrid is not recognised
    # or the order of formats changes.
    def test_dolby_vision_81_hdr10plus(self):
        # Classify a fake stream with the given evidence.
        a = analyze(video([dovi(), MASTERING]), [{'side_data_list': [HDR10PLUS]}])
        # The detected formats, in display order.
        self.assertEqual(a['formats'], ['dolby-vision', 'hdr10plus', 'hdr10'])

    # Scenario: Dolby Vision profile 5 (no HDR10 compatibility, unknown transfer tags). Failure means
    # profile 5 is reported with a fallback it does not have.
    def test_dolby_vision_5(self):
        # Classify a fake stream with the given evidence.
        a = analyze(video([dovi(5, 0)], transfer='unknown', color_primaries='unknown'))
        # The detected formats, in display order.
        self.assertEqual(a['formats'], ['dolby-vision'])
        # The one-line summary shown to users.
        self.assertEqual(a['summary'], 'Dolby Vision 5')

    # Scenario: Dolby Vision 8.4 with an HLG (arib-std-b67) base. Failure means HLG-based Dolby Vision is
    # reported as HDR10-based.
    def test_dolby_vision_84_hlg(self):
        # Classify a fake stream with the given evidence.
        a = analyze(video([dovi(8, 4)], transfer='arib-std-b67'))
        # The detected formats, in display order.
        self.assertEqual(a['formats'], ['dolby-vision', 'hlg'])
        # The one-line summary shown to users.
        self.assertEqual(a['summary'], 'Dolby Vision 8.4 · HLG')

    # Scenario: Dolby Vision profile 7 with an enhancement layer (Blu-ray style). Failure means the
    # enhancement layer is not mentioned, which matters because it cannot be handled like single-layer files.
    def test_dolby_vision_7_enhancement_layer(self):
        # Classify a fake stream with the given evidence.
        a = analyze(video([dovi(7, 6, el=1), MASTERING]))
        # The detected formats, in display order.
        self.assertEqual(a['formats'], ['dolby-vision', 'hdr10'])
        # The one-line summary shown to users.
        self.assertEqual(a['summary'], 'Dolby Vision 7.6 (enhancement layer) · HDR10')

    # Scenario: HLG transfer only. Failure means HLG video is not recognised.
    def test_hlg(self):
        # Classify a fake stream with the given evidence.
        a = analyze(video(transfer='arib-std-b67'))
        # The detected formats, in display order.
        self.assertEqual(a['formats'], ['hlg'])

    # Scenario: Dolby Vision known only from per-frame RPU data, with no configuration record. Failure means
    # the source of the evidence or the unknown profile is misreported.
    def test_dolby_vision_in_frames_only(self):
        # Classify a fake stream with the given evidence.
        a = analyze(video([MASTERING]), [{'side_data_list': [{'side_data_type': 'Dolby Vision RPU Data'}]}])
        # Evidence came from frames, not from the stream header.
        self.assertEqual(a['dolby_vision']['source'], 'frames')
        # No configuration record means the profile cannot be known.
        self.assertIsNone(a['dolby_vision']['profile'])
        # The one-line summary shown to users.
        self.assertEqual(a['summary'], 'Dolby Vision (profile unknown) · HDR10')

    # Scenario: an incomplete scan (complete=False). Failure means partial scans are not flagged, so later
    # code would trust missing frame data.
    def test_stream_only_scan(self):
        # An incomplete frame scan is labelled stream-only.
        self.assertEqual(analyze(video([MASTERING]), complete=False)['scan'], 'stream-only')


# Helper: runs classification and blocker checks and returns ((allowed actions, disabled reasons),
# analysis, blocker text). movie defaults to a file with just this one stream; mkv_signal is Matroska
# element data used to detect settings that cannot be rewritten.
def eligible(stream, frames=(), movie=None, complete=True, mkv_signal=None):
    # Classify a fake stream with the given evidence.
    a = analyze(stream, frames, complete)
    # The blocker is a plain-English reason this stream cannot be converted at all (or empty).
    blocker = hdr.stream_blocker(stream, movie or {'streams': [stream]}, mkv_signal)
    # Allowed actions plus reasons for the others.
    return hdr.eligibility(a, blocker), a, blocker


# Protects hdr.eligibility and hdr.stream_blocker, which decide which HDR operations the app offers and why
# the others are greyed out. A regression could offer an unsafe conversion (damaged file) or hide a safe one.
# Exercise safe HDR operations and their disabled reasons.
class EligibilityTests(unittest.TestCase):
    # Scenario: an HDR10+ source with full mastering data. Failure means the wrong set of actions is allowed
    # or the disabled-reason text is lost.
    def test_hdr10plus_source(self):
        # Ask which actions are allowed and why the others are not.
        (ok, reasons), _, _ = eligible(video([MASTERING, LIGHT]), [{'side_data_list': [HDR10PLUS]}])
        # Allowed: make Dolby Vision from the HDR10+ data, or strip HDR10+.
        self.assertEqual(ok, {'dv-from-hdr10plus', 'strip-hdr10plus'})
        # Making it from plain HDR10 is disabled because the source is HDR10+.
        self.assertIn('HDR10+', reasons['dv-from-hdr10'])
        # The disabled reason text shown to the user.
        self.assertEqual(reasons['strip-dv'], 'No Dolby Vision metadata.')

    # Scenario: plain HDR10. Failure means the only valid conversion (Dolby Vision from HDR10) is not offered.
    def test_hdr10_source(self):
        # Ask which actions are allowed.
        (ok, _), _, _ = eligible(video([MASTERING, LIGHT]))
        # Exactly this set of actions is allowed: the instant route, and the two that measure each scene (H5, H6).
        self.assertEqual(ok, {'dv-from-hdr10', 'dv-from-measured', 'add-hdr10plus'})

    # Scenario: mastering data but no light levels. Failure means generation is allowed without MaxCLL/MaxFALL,
    # which the instant route needs; only the measured routes (which measure them) remain.
    def test_hdr10_without_light_level(self):
        # Ask which actions are allowed and why the others are not.
        (ok, reasons), _, _ = eligible(video([MASTERING]))
        # Only the measured routes.
        self.assertEqual(ok, {'dv-from-measured', 'add-hdr10plus'})
        # The reason mentions the missing light levels.
        self.assertIn('MaxCLL', reasons['dv-from-hdr10'])

    # Scenario: HDR10+ frames but no mastering data. Failure means generation from HDR10+ is offered without
    # the mastering values it needs.
    def test_hdr10plus_without_mastering(self):
        # Ask which actions are allowed.
        (ok, _), _, _ = eligible(video(), [{'side_data_list': [HDR10PLUS]}])
        # That action must not be offered.
        self.assertNotIn('dv-from-hdr10plus', ok)

    # Scenario: a file that is already Dolby Vision 8.1. Failure means it is offered Dolby Vision generation
    # again, or cannot have it removed.
    def test_dolby_vision_81(self):
        # Ask which actions are allowed and why the others are not.
        (ok, reasons), _, _ = eligible(video([dovi(), MASTERING]))
        # Exactly this set of actions is allowed (HDR10+ can be added to Dolby Vision 8.1, H5).
        self.assertEqual(ok, {'strip-dv', 'add-hdr10plus'})
        # The disabled reason text shown to the user.
        self.assertEqual(reasons['dv-from-hdr10'], 'This video already has Dolby Vision.')

    # Scenario: Dolby Vision 7 with an enhancement layer. Failure means it cannot be stripped back to its base.
    def test_dolby_vision_7_strip(self):
        # Ask which actions are allowed.
        (ok, _), _, _ = eligible(video([dovi(7, 6, el=1), MASTERING]))
        # Removing Dolby Vision must be offered.
        self.assertIn('strip-dv', ok)

    # Scenario: profile 5 has no usable base to fall back to, but 8.4 (HLG base) and 8.2 (SDR base) keep their base picture
    # (D-549). Failure means removing Dolby Vision is offered for profile 5, or refused for the two that keep their base.
    def test_dolby_vision_5_cannot_strip_84_and_82_can(self):
        # Profile 5 stream.
        (ok5, _), _, _ = eligible(video([dovi(5, 0)], transfer='unknown'))
        # Profile 8.4 (HLG) stream.
        (ok84, _), _, _ = eligible(video([dovi(8, 4)], transfer='arib-std-b67'))
        # Profile 8.2 (SDR) stream.
        (ok82, _), _, _ = eligible(video([dovi(8, 2)], transfer='bt709'))
        # Profile 5 cannot be removed.
        self.assertNotIn('strip-dv', ok5)
        # 8.4 and 8.2 can: the base stays.
        self.assertIn('strip-dv', ok84)
        self.assertIn('strip-dv', ok82)

    # Scenario: the frame scan was incomplete. Failure means generation is allowed on partial evidence.
    def test_stream_only_scan_disables_generation(self):
        # Ask which actions are allowed.
        (ok, _), _, _ = eligible(video([MASTERING, LIGHT]), complete=False)
        # No action is allowed.
        self.assertEqual(ok, set())

    # Scenario: HLG video in BT.2020 colours (D-549). Failure means Dolby Vision 8.4 is not offered, or offered on
    # a video that already has Dolby Vision, has HDR10+, is not BT.2020, or whose frames were not scanned.
    def test_hlg_action(self):
        # Plain HLG, BT.2020.
        (ok, _), _, _ = eligible(video(transfer='arib-std-b67', color_primaries='bt2020'))
        self.assertEqual(ok, {'dv84-from-hlg'})
        # Not BT.2020: refused with a reason.
        (ok, reasons), _, _ = eligible(video(transfer='arib-std-b67', color_primaries='bt709'))
        self.assertNotIn('dv84-from-hlg', ok)
        self.assertIn('BT.2020', reasons['dv84-from-hlg'])
        # Already Dolby Vision 8.4.
        (ok, reasons), _, _ = eligible(video([dovi(8, 4)], transfer='arib-std-b67', color_primaries='bt2020'))
        self.assertNotIn('dv84-from-hlg', ok)
        self.assertEqual(reasons['dv84-from-hlg'], 'This video already has Dolby Vision.')
        # Incomplete scan.
        (ok, _), _, _ = eligible(video(transfer='arib-std-b67', color_primaries='bt2020'), complete=False)
        self.assertNotIn('dv84-from-hlg', ok)
        # HDR10+ frames on HLG: refused.
        (ok, _), _, _ = eligible(video(transfer='arib-std-b67', color_primaries='bt2020'), [{'side_data_list': [HDR10PLUS]}])
        self.assertNotIn('dv84-from-hlg', ok)

    # Scenario: seven streams that each break one safety rule (not HEVC, stereo 3D, dependent layer,
    # interlaced, 8-bit, Main profile instead of Main 10, already tagged dvh1). Failure means a stream that
    # cannot be rewritten safely is offered conversions.
    def test_blockers(self):
        # Full HDR10 data, so only the broken property blocks.
        base = [MASTERING, LIGHT]
        # One fake stream per rule.
        cases = {
            'h264': video(base, codec_name='h264'),
            'stereo': video(base, tags={'stereo_mode': 'left_right'}),
            'dependent': video(base, disposition={'dependent': 1}),
            'interlaced': video(base, field_order='tt'),
            '8-bit': video(base, pix_fmt='yuv420p'),
            'main': video(base, profile='Main'),
            'dvh1': video(base, codec_tag_string='dvh1'),
        }
        # Check each case.
        for name, stream in cases.items():
            # One sub-test per case so every failure is listed.
            with self.subTest(name):
                # Ask for allowed actions and the blocker text.
                (ok, _), _, blocker = eligible(stream)
                # Nothing allowed, and a blocker reason must exist.
                self.assertEqual(ok, set())
                # A blocker reason must exist.
                self.assertTrue(blocker)

    # Scenario (build 99 D-551): an ordinary one-view Dolby Vision profile 5 dvh1 file is refused with a reason that says it is profile 5
    # (own colours, left to MeedyaConverter), not "multiview"; real two-view video and a profile 8 dvh1 file still say multiview.
    def test_profile_5_dvh1_reason_is_not_multiview(self):
        (_, _), _, blocker = eligible(video([dovi(5, 0)], codec_tag_string='dvh1'))
        self.assertIn('profile 5', blocker)
        self.assertIn('MeedyaConverter', blocker)
        self.assertNotIn('multiview', blocker)
        (_, _), _, two_view = eligible(video([dovi(5, 0)], codec_tag_string='dvh1', view_ids_available='0,1'))
        self.assertIn('multiview', two_view)
        (_, _), _, eight = eligible(video([dovi(8, 1)], codec_tag_string='dvh1'))
        self.assertIn('multiview', eight)

    # Scenario: a second video track marked dependent (the enhancement layer of a dual-track file). Failure
    # means dual-track Dolby Vision files are treated as simple single-layer ones.
    def test_second_dependent_video_blocks(self):
        # The base layer stream.
        main = video([MASTERING, LIGHT])
        # index=1 and the dependent disposition mark this as the second layer.
        other = video(index=1, disposition={'dependent': 1})
        # Ask for allowed actions and the blocker text.
        (ok, _), _, blocker = eligible(main, movie={'streams': [main, other]})
        # No action is allowed.
        self.assertEqual(ok, set())
        # The blocker names the dual-track layout.
        self.assertIn('Dual-track', blocker)

    # Scenario: Matroska elements that carry a Dolby Vision projection (key 0x7670, a Matroska
    # BlockAdditionMapping type) versus an empty signal. Failure means a Matroska file with such settings
    # is converted and loses them, or a clean file is refused.
    def test_matroska_projection_blocks(self):
        # Ask for allowed actions and the blocker text.
        (ok, _), _, blocker = eligible(video([MASTERING, LIGHT]), mkv_signal=({0x7670: b'x'}, ()))
        # No action is allowed.
        self.assertEqual(ok, set())
        # A blocker reason must exist.
        self.assertTrue(blocker)
        # An empty signal must not block.
        (ok, _), _, _ = eligible(video([MASTERING, LIGHT]), mkv_signal=({}, ()))
        # Exactly this set of actions is allowed.
        self.assertEqual(ok, {'dv-from-hdr10', 'dv-from-measured', 'add-hdr10plus'})


# Protects hdr.normalize_ops, validate_ops, required_tools and ops_active, which check a requested HDR job
# before any work starts. A regression would accept impossible jobs or demand the wrong external tools.
# Verify HDR job request validation and tool requirements.
class OperationTests(unittest.TestCase):
    # Scenario: normalising a request, and three invalid requests. Failure means missing options are not
    # defaulted, or bad input is accepted.
    def test_normalize(self):
        # Normalise a valid request.
        ops = hdr.normalize_ops({'stream': 0, 'generate_dolby_vision': 'hdr10plus'})
        # Unspecified options default to off; the unrelated 'stream' key is dropped.
        self.assertEqual(ops, {'generate': 'hdr10plus', 'strip_dolby_vision': False, 'strip_hdr10plus': False,
                               'to81': False, 'accept_fel': False, 'add_plus': False})
        # 'hlg' is a supported generation source (Dolby Vision 8.4).
        self.assertEqual(hdr.normalize_ops({'generate_dolby_vision': 'hlg'})['generate'], 'hlg')
        # An unknown source is refused.
        with self.assertRaises(ValueError):
            hdr.normalize_ops({'generate_dolby_vision': 'sdr'})
        # The strip flags must be real booleans, not the number 1.
        with self.assertRaises(ValueError):
            # Number instead of boolean.
            hdr.normalize_ops({'strip_hdr10plus': 1})
        # A list is not a request dictionary.
        with self.assertRaises(ValueError):
            # Wrong type.
            hdr.normalize_ops([])

    # Scenario: valid and invalid combinations against two sources (HDR10+ and plain HDR10). Failure means an
    # impossible request passes validation.
    def test_validate(self):
        # Source with HDR10+ frames.
        plus = analyze(video([MASTERING, LIGHT]), [{'side_data_list': [HDR10PLUS]}])
        # Plain HDR10 source.
        plain = analyze(video([MASTERING, LIGHT]))
        # Builds a full options dictionary, overriding only the named keys.
        make = lambda **k: {'generate': None, 'strip_dolby_vision': False, 'strip_hdr10plus': False, **k}
        # These two are valid and must not raise.
        hdr.validate_ops(plus, make(generate='hdr10plus'))
        # Valid: generate from HDR10.
        hdr.validate_ops(plain, make(generate='hdr10'))
        # Each pair is an impossible request: wrong generation source, stripping what is not there, or
        # generating Dolby Vision while stripping Dolby Vision.
        for analysis, ops in ((plus, make(generate='hdr10')), (plain, make(generate='hdr10plus')),
                              (plain, make(strip_dolby_vision=True)), (plain, make(strip_hdr10plus=True)),
                              (plus, make(generate='hdr10plus', strip_dolby_vision=True))):
            # The call inside must raise.
            with self.assertRaises(ValueError):
                # Validate the impossible request.
                hdr.validate_ops(analysis, ops)

    # Scenario: which external programs each job needs. Failure means the app would start a job missing a
    # tool, or demand tools that are not needed.
    def test_required_tools(self):
        # Options with only the generate value set.
        make = lambda g: {'generate': g, 'strip_dolby_vision': False, 'strip_hdr10plus': False}
        # From HDR10+ both tools are needed; from HDR10 only dovi_tool; no generation needs none.
        self.assertEqual(hdr.required_tools(make('hdr10plus')), {'hdr10plus_tool', 'dovi_tool'})
        # HDR10 needs only dovi_tool.
        self.assertEqual(hdr.required_tools(make('hdr10')), {'dovi_tool'})
        # HLG needs only dovi_tool (the throwaway encode uses FFmpeg).
        self.assertEqual(hdr.required_tools(make('hlg')), {'dovi_tool'})
        # Nothing to generate needs no tools.
        self.assertEqual(hdr.required_tools(make(None)), set())
        # ops_active says whether the request does anything at all.
        self.assertFalse(hdr.ops_active(make(None)))
        # Generation counts as active.
        self.assertTrue(hdr.ops_active(make('hdr10')))


# Protects hdr.predicted_result, title_variants and describe_ops, which tell the user what a conversion
# will produce. A regression would put wrong HDR names in output titles or in the confirmation text.
# Check both displayed HDR formats and operation descriptions.
class TitleTests(unittest.TestCase):
    # Helper: full options dictionary with chosen keys overridden.
    def ops(self, **k):
        # Option dictionary with the chosen overrides.
        return {'generate': None, 'strip_dolby_vision': False, 'strip_hdr10plus': False, **k}

    # Scenario: generate Dolby Vision from HDR10+ and also strip HDR10+. Failure means the predicted title
    # variants or the plain-English description are wrong.
    def test_generated_from_hdr10plus(self):
        # Classify a fake stream with the given evidence.
        a = analyze(video([MASTERING, LIGHT]), [{'side_data_list': [HDR10PLUS]}])
        # Predict the converted file's HDR.
        result = hdr.predicted_result(a, self.ops(generate='hdr10plus'))
        # Title labels for the result.
        self.assertEqual(hdr.title_variants(result), ['Dolby Vision', 'HDR10+'])
        # Plain-English description of the operation.
        self.assertEqual(hdr.describe_ops(self.ops(generate='hdr10plus', strip_hdr10plus=True)),
                         'Dolby Vision 8.1 from HDR10+ · remove HDR10+')

    # Scenario: strip Dolby Vision from an 8.1 file. Failure means the result still claims Dolby Vision.
    def test_strip_dolby_vision(self):
        # Classify a fake stream with the given evidence.
        a = analyze(video([dovi(), MASTERING]))
        # Predict the converted file's HDR.
        result = hdr.predicted_result(a, self.ops(strip_dolby_vision=True))
        # Title labels for the result.
        self.assertEqual(hdr.title_variants(result), ['HDR'])
        # No Dolby Vision remains.
        self.assertIsNone(result['dolby_vision'])

    # Scenario: removing Dolby Vision from a hybrid (with HDR10+) and a static (HDR10 only) source, and
    # removing both. Failure means the text does not name which HDR layer is kept.
    def test_dolby_vision_removal_names_the_retained_hdr(self):
        # Dolby Vision with HDR10+ frames.
        hybrid = analyze(video([dovi(), MASTERING]), [{'side_data_list': [HDR10PLUS]}])
        # Dolby Vision with static HDR10 only.
        static = analyze(video([dovi(), MASTERING]))
        # Request: remove Dolby Vision.
        strip_dv = self.ops(strip_dolby_vision=True)
        # Request: remove Dolby Vision and HDR10+.
        strip_both = self.ops(strip_dolby_vision=True, strip_hdr10plus=True)
        # The wording is shown to users and is pinned exactly.
        self.assertEqual(hdr.describe_ops(strip_dv, hybrid), 'Remove Dolby Vision (Keep HDR10+)')
        # Plain-English description of the operation.
        self.assertEqual(hdr.describe_ops(strip_dv, static), 'Remove Dolby Vision (Keep HDR10 Base)')
        # Plain-English description of the operation.
        self.assertEqual(hdr.describe_ops(strip_both, hybrid), 'Remove Dolby Vision and HDR10+ (Keep HDR10 Base)')
        # The predicted format lists match the descriptions.
        self.assertEqual(hdr.predicted_result(hybrid, strip_dv)['formats'], ['hdr10plus', 'hdr10'])
        # Predicted format list.
        self.assertEqual(hdr.predicted_result(hybrid, strip_both)['formats'], ['hdr10'])

    # Scenario: strip HDR10+ but keep Dolby Vision. Failure means the title loses Dolby Vision or does not
    # show the remaining generic HDR.
    def test_strip_hdr10plus_from_dolby_vision(self):
        # Classify a fake stream with the given evidence.
        a = analyze(video([dovi(), MASTERING]), [{'side_data_list': [HDR10PLUS]}])
        # Predict the converted file's HDR.
        result = hdr.predicted_result(a, self.ops(strip_hdr10plus=True))
        # Title labels for the result.
        self.assertEqual(hdr.title_variants(result), ['Dolby Vision', 'HDR'])

    # Scenario: HLG with no operations. Failure means HLG is not carried into the title.
    def test_hlg(self):
        # Classify a fake stream with the given evidence.
        a = analyze(video(transfer='arib-std-b67'))
        # Title labels for the result.
        self.assertEqual(hdr.title_variants(hdr.predicted_result(a, self.ops())), ['HLG'])

    # Scenario: adding Dolby Vision to HLG, and removing 8.4 and 8.2 (D-549). Failure means the result is named 8.1, the
    # compatibility is not 4, or the removal text claims an HDR10 base.
    def test_hlg_dolby_vision_84(self):
        a = analyze(video(transfer='arib-std-b67', color_primaries='bt2020'))
        result = hdr.predicted_result(a, self.ops(generate='hlg'))
        self.assertEqual(result['dolby_vision']['compatibility'], 4)
        self.assertEqual(hdr.title_variants(result), ['Dolby Vision', 'HLG'])
        self.assertEqual(hdr.describe_ops(self.ops(generate='hlg')), 'Dolby Vision 8.4 from HLG')
        has84 = analyze(video([dovi(8, 4)], transfer='arib-std-b67'))
        self.assertEqual(hdr.describe_ops(self.ops(strip_dolby_vision=True), has84), 'Remove Dolby Vision (Keep HLG Base)')
        self.assertEqual(hdr.predicted_result(has84, self.ops(strip_dolby_vision=True))['formats'], ['hlg'])
        has82 = analyze(video([dovi(8, 2)], transfer='bt709'))
        self.assertEqual(hdr.describe_ops(self.ops(strip_dolby_vision=True), has82), 'Remove Dolby Vision (Keep SDR Base)')

    # Scenario: the fixed-data fallback config for HLG (D-549). Failure means it demands mastering data (HLG has none) or
    # names the wrong profile.
    def test_hlg_generator_config(self):
        a = analyze(video(transfer='arib-std-b67', color_primaries='bt2020'))
        config = hdr.generator_config(a, 96, 'hlg')
        self.assertEqual((config['profile'], config['length']), ('8.4', 96))
        self.assertEqual(config['shots'][0]['duration'], 96)

    # Scenario: HDR10+ asked for on an HLG, SDR or 8.4 base (D-550). Failure means the engine would write HDR10+ onto a
    # picture it does not describe.
    def test_hdr10plus_refused_on_hlg_and_sdr(self):
        make = lambda **k: {'generate': None, 'strip_dolby_vision': False, 'strip_hdr10plus': False, 'add_plus': True, **k}
        for a in (analyze(video(transfer='arib-std-b67', color_primaries='bt2020')), analyze(video([dovi(8, 4)], transfer='arib-std-b67')),
                  analyze(video([dovi(8, 2)], transfer='bt709'))):
            with self.assertRaises(ValueError):
                hdr.validate_ops(a, make())
            self.assertIsNotNone(hdr.hdr10plus_base_refusal(a))
        self.assertIsNone(hdr.hdr10plus_base_refusal(analyze(video([MASTERING, LIGHT]))))


# HEVC NAL header bytes for a prefix SEI unit: nal_unit_type 39 is stored in bits 1-6 of the first byte
# (so 39 << 1), and the second byte carries layer 0 / temporal id plus one (value 1).
SEI_HEADER = bytes((39 << 1, 1))


# Helper: builds one prefix-SEI NAL unit holding the given (payload type, payload bytes) messages, using
# the project's own encoder (which also adds emulation-prevention bytes where needed).
def sei(*messages):
    # Encode the messages into one SEI unit (adds escape bytes).
    return hdr.encode_sei_nal(SEI_HEADER, messages)


# Helper: builds a minimal HEVC NAL unit: 2-byte header for NAL type `kind` plus a payload.
def nal(kind, payload=b'\x11\x22'):
    # Header byte 1 = type in bits 1-6; byte 2 = layer/temporal info; then payload.
    return bytes((kind << 1, 1)) + payload


# Test messages as (SEI payload type, bytes). Type 4 is user_data_registered_itu_t_t35: HDR10+ is carried
# in it (T.35 prefix hdr.HDR10PLUS_T35 then data). Type 137 is mastering_display_colour_volume (24 bytes).
HDR10PLUS_MESSAGE = (4, hdr.HDR10PLUS_T35 + b'\x00\x00\x01\x02\x03payload')
# Mastering message: type 137 with 24 payload bytes (values do not matter here).
MASTERING_MESSAGE = (137, bytes(range(24)))
# A type 4 message that is NOT HDR10+ (starts with the ATSC "GA94" closed-caption marker), to prove removal
# of HDR10+ leaves other T.35 messages alone.
CAPTION_MESSAGE = (4, b'\xb5\x00\x31GA94\x03abc')


# Protects the numerical helpers behind Dolby Vision: PQ code conversion, level choice, the 24-byte
# configuration record and box, and the generator configuration. A regression would write wrong Dolby
# Vision levels or brightness values into files.
# Check numerical conversions used in Dolby Vision metadata.
class NumberTests(unittest.TestCase):
    # Scenario: convert nits to 12-bit PQ codes. Failure means brightness is encoded wrongly in the
    # generated Dolby Vision data (0 -> 0, 10000 nits -> 4095, with known values for 100 and 1000).
    def test_pq_codes(self):
        # 10,000 nits is the top of the PQ range.
        self.assertEqual(hdr.pq_code(10000), 4095)
        # Black is code 0.
        self.assertEqual(hdr.pq_code(0), 0)
        # assertAlmostEqual with delta=1 allows rounding differences of one code.
        self.assertAlmostEqual(hdr.pq_code(100), 2081, delta=1)
        # 1000 nits.
        self.assertAlmostEqual(hdr.pq_code(1000), 3079, delta=1)

    # Scenario: Dolby Vision level from resolution and frame rate. Failure means the level written into the
    # file is wrong, which can make players reject or mis-handle the stream.
    def test_levels(self):
        # 4K at 23.976 fps is level 6; 1080p24 is level 3; 4K at 60 fps (given as a string) is level 9.
        self.assertEqual(hdr.dovi_level(3840, 2160, Fraction(24000, 1001)), 6)
        # 1080p at 24 fps.
        self.assertEqual(hdr.dovi_level(1920, 1080, 24), 3)
        # Frame rate given as a string.
        self.assertEqual(hdr.dovi_level(3840, 2160, '60'), 9)
        # 8K at 240 fps is beyond every defined level.
        with self.assertRaises(ValueError):
            # Beyond every defined level.
            hdr.dovi_level(7680, 4320, 240)

    # Scenario: build the configuration record and wrap it in a box. Failure means the bytes differ from the
    # Dolby specification layout, or the box type is wrong.
    def test_record(self):
        # Build the 24-byte record.
        record = hdr.dovi_record(8, 6, 1)
        # The record is 24 bytes (4 meaningful bytes then reserved zeros).
        self.assertEqual(len(record), 24)
        # Major 1, minor 0, then profile 8 / level 6 / flags / compatibility 1 packed into bits.
        self.assertEqual(record[:5], bytes.fromhex('0100103510'))
        # Profile 8 uses the box type dvvC; profile 7 with an enhancement layer uses dvcC.
        self.assertEqual(hdr.dovi_box_type(record), b'dvvC')
        # Profile 7 with enhancement layer uses dvcC.
        self.assertEqual(hdr.dovi_box_type(hdr.dovi_record(7, 6, 6, el=True)), b'dvcC')
        # Wrap the record in a box.
        boxed = hdr.dovi_box(record)
        # Box bytes 4-8 hold the type; total size = 8-byte box header + 24-byte record.
        self.assertEqual(boxed[4:8], b'dvvC')
        # 8-byte header + 24-byte record.
        self.assertEqual(len(boxed), 32)

    # Scenario: convert ffprobe's Dolby Vision fields back into the binary record. Failure means a file's
    # existing Dolby Vision settings are not preserved.
    def test_record_from_side_data(self):
        # Round trip for profile 8.1.
        self.assertEqual(hdr.record_from_side_data(dovi(8, 1, level=6)), hdr.dovi_record(8, 6, 1))
        # Round trip for profile 7 with enhancement layer.
        self.assertEqual(hdr.record_from_side_data(dovi(7, 6, el=1)),
                         hdr.dovi_record(7, 6, 6, el=True))

    # Scenario: build the dovi_tool generator configuration from HDR10 data, for HDR10+ and static modes.
    # Failure means generated Dolby Vision metadata carries wrong levels, shots or luminance limits.
    def test_generator_config(self):
        # Classify a fake stream with the given evidence.
        a = analyze(video([MASTERING, LIGHT]))
        # Config for HDR10+ mode.
        plus = hdr.generator_config(a, 240, 'hdr10plus')
        # Level 6 holds the static mastering numbers: 1000 / 0.005 nits and MaxCLL / MaxFALL.
        self.assertEqual(plus['level6'], {
            'max_display_mastering_luminance': 1000, 'min_display_mastering_luminance': 50,
            'max_content_light_level': 1000, 'max_frame_average_light_level': 400})
        # Profile 8.1, content-mapping version V40, 240 frames.
        self.assertEqual((plus['profile'], plus['cm_version'], plus['length']), ('8.1', 'V40', 240))
        # In HDR10+ mode the per-shot data comes from the HDR10+ file, so no shots are listed here.
        self.assertNotIn('shots', plus)
        # Config for static HDR10 mode.
        static = hdr.generator_config(a, 240, 'hdr10')
        # Static mode: one shot covering the whole clip with a Level 1 block.
        block = static['shots'][0]['metadata_blocks'][0]['Level1']
        # One shot over the whole clip.
        self.assertEqual((static['shots'][0]['start'], static['shots'][0]['duration']), (0, 240))
        # Peak brightness 1000 nits as a PQ code.
        self.assertEqual(block['max_pq'], hdr.pq_code(1000))
        # Average brightness 400 nits as a PQ code.
        self.assertEqual(block['avg_pq'], hdr.pq_code(400))
        # Without mastering data a configuration cannot be built.
        with self.assertRaises(ValueError):
            # No mastering data, so this must raise.
            hdr.generator_config(analyze(video()), 1, 'hdr10')


# Protects the low-level HEVC helpers: splitting and joining length-prefixed NAL units, SEI message
# parsing with emulation prevention, and removal of HDR10+ messages. A regression would corrupt video
# samples when metadata is edited.
# Check HEVC NAL and SEI parsing against controlled payloads.
class NalTests(unittest.TestCase):
    # Scenario: split and join with 2- and 4-byte length fields, plus malformed input. Failure means samples
    # are cut in the wrong place.
    def test_split_join(self):
        # NAL types 32 (VPS), 1 (slice) and 39 (prefix SEI).
        nals = [nal(32), nal(1, b'\x00' * 7), nal(39)]
        # Length fields of 2 and 4 bytes.
        for size in (2, 4):
            # Joining then splitting must return the original units.
            self.assertEqual(hdr.split_nals(hdr.join_nals(nals, size), size), nals)
        # A zero-length unit is invalid.
        with self.assertRaises(ValueError):
            # Zero-length unit.
            hdr.split_nals(b'\x00\x00\x00\x00', 4)
        # A declared length of 9 with only one byte of data is truncated.
        with self.assertRaises(ValueError):
            # Length 9 but only 1 byte follows.
            hdr.split_nals(b'\x00\x00\x00\x09\x01', 4)
        # nal_type reads the type from the header's bits (62 = Dolby Vision RPU).
        self.assertEqual(hdr.nal_type(nal(62)), 62)

    # Scenario: payloads that contain 00 00 00 / 00 00 01 / 00 00 03 runs. Failure means emulation
    # prevention is wrong: the stream could contain a false start code, or the payload would not read back.
    def test_escape_round_trip(self):
        # Each payload holds a byte run that needs escaping.
        for payload in (b'\x00\x00\x00', b'\x00\x00\x01', b'\x00\x00\x03', b'\x00\x00\x00\x00\x02', b'\x05\x06'):
            # Wrap as an SEI message of type 4.
            message = (4, payload)
            # Encode with escaping.
            encoded = sei(message)
            # Reading it back must give the original message.
            self.assertEqual(list(hdr.split_sei(encoded, 2)), [message])
            # After the 2-byte header, no start-code-like byte run may remain.
            self.assertNotIn(b'\x00\x00\x00', encoded[2:])
            # No false 00 00 01 start code.
            self.assertNotIn(b'\x00\x00\x01', encoded[2:])

    # Scenario: a message whose type (300) and size (512) need more than one byte each. Failure means long
    # SEI sizes (coded with 0xFF extension bytes) are read wrongly.
    def test_long_message_sizes(self):
        # Type 300 needs two bytes; payload 512 bytes.
        message = (300, bytes(range(256)) * 2)
        # Reads back unchanged.
        self.assertEqual(list(hdr.split_sei(sei(message), 2)), [message])

    # Scenario: remove HDR10+ from SEI units that hold only it, mixed with mastering data, or beside
    # captions, and from non-SEI input. Failure means HDR10+ remains, or other messages are lost.
    def test_remove_hdr10plus(self):
        # SEI unit with just HDR10+.
        only = sei(HDR10PLUS_MESSAGE)
        # A unit with only HDR10+ disappears entirely (None) and one message was removed.
        self.assertEqual(hdr.remove_hdr10plus(only), (None, 1))
        # SEI unit with mastering data and HDR10+.
        mixed = sei(MASTERING_MESSAGE, HDR10PLUS_MESSAGE)
        # Remove HDR10+.
        cleaned, removed = hdr.remove_hdr10plus(mixed)
        # One message removed.
        self.assertEqual(removed, 1)
        # Only the mastering message is left.
        self.assertEqual(list(hdr.split_sei(cleaned, 2)), [MASTERING_MESSAGE])
        # Running it again changes nothing.
        self.assertEqual(hdr.remove_hdr10plus(cleaned), (cleaned, 0))
        # SEI unit with mastering data only.
        plain = sei(MASTERING_MESSAGE)
        # Nothing to remove: returned unchanged.
        self.assertEqual(hdr.remove_hdr10plus(plain), (plain, 0))
        # Caption message beside HDR10+.
        captions = sei(CAPTION_MESSAGE, HDR10PLUS_MESSAGE)
        # Remove HDR10+ only.
        kept, _ = hdr.remove_hdr10plus(captions)
        # The caption message (also type 4) must survive.
        self.assertEqual(list(hdr.split_sei(kept, 2)), [CAPTION_MESSAGE])
        # A non-SEI unit passes through untouched.
        self.assertEqual(hdr.remove_hdr10plus(nal(1)), (nal(1), 0))
        # hdr10plus_payloads extracts the HDR10+ data from a list of units, skipping the others.
        self.assertEqual(hdr.hdr10plus_payloads([only, nal(1), plain]), [HDR10PLUS_MESSAGE[1]])


# Protects hdr.transform_sample and related helpers, which edit one video sample at a time. A regression
# would drop or misplace NAL units, corrupting video, or leave unwanted HDR data behind.
# Check that HDR edits retain unrelated NAL payloads.
class SampleTransformTests(unittest.TestCase):
    # Option set meaning "do nothing"; tests copy it with one option on.
    OFF = {'generate': None, 'strip_dolby_vision': False, 'strip_hdr10plus': False}

    # Helper: builds one sample from NAL units using the given length-field size (default 4 bytes).
    def sample(self, *nals, size=4):
        # Length-prefix and concatenate.
        return hdr.join_nals(list(nals), size)

    # Scenario: strip Dolby Vision from a sample holding an RPU (type 62) and an enhancement-layer unit
    # (type 63). Failure means Dolby Vision units remain or other units are lost.
    def test_strip_dolby_vision(self):
        # Sample: VPS, slice, RPU, enhancement layer.
        sample = self.sample(nal(32), nal(1), nal(62), nal(63))
        # Strip Dolby Vision.
        result, stats = hdr.transform_sample(sample, 4, dict(self.OFF, strip_dolby_vision=True))
        # Only the VPS and slice remain.
        self.assertEqual(hdr.split_nals(result, 4), [nal(32), nal(1)])
        # The statistics count one RPU and one enhancement-layer unit removed.
        self.assertEqual((stats['rpu_removed'], stats['el_removed']), (1, 1))

    # Scenario: strip HDR10+ from two SEI units, one shared with mastering data. Failure means HDR10+ messages
    # remain or the count is wrong.
    def test_strip_hdr10plus(self):
        # Two SEI units and a slice.
        sample = self.sample(sei(MASTERING_MESSAGE, HDR10PLUS_MESSAGE), nal(1), sei(HDR10PLUS_MESSAGE))
        # Strip HDR10+.
        result, stats = hdr.transform_sample(sample, 4, dict(self.OFF, strip_hdr10plus=True))
        # Two HDR10+ messages removed (one from each SEI unit).
        self.assertEqual(stats['hdr10plus_removed'], 2)
        # Units left.
        out = hdr.split_nals(result, 4)
        # The SEI that held only HDR10+ vanishes: two units remain (mastering SEI and slice).
        self.assertEqual(len(out), 2)
        # No HDR10+ data remains.
        self.assertEqual(hdr.hdr10plus_payloads(out), [])

    # Scenario: insert a new RPU: before the end-of-sequence unit (36) if one exists, otherwise at the end
    # (after a suffix SEI, type 40). Failure means the RPU is misplaced and players ignore it.
    def test_inject_before_end_of_sequence(self):
        # A fake RPU unit.
        rpu = nal(62, b'rpu')
        # Slice, end of sequence, end of bitstream.
        sample = self.sample(nal(1), nal(36), nal(37))
        # Inject the RPU.
        result, _ = hdr.transform_sample(sample, 4, self.OFF, rpu)
        # RPU lands before the end markers.
        self.assertEqual(hdr.split_nals(result, 4), [nal(1), rpu, nal(36), nal(37)])
        # Slice plus suffix SEI.
        result, _ = hdr.transform_sample(self.sample(nal(1), nal(40)), 4, self.OFF, rpu)
        # RPU appended at the end.
        self.assertEqual(hdr.split_nals(result, 4), [nal(1), nal(40), rpu])

    # Scenario: inject an RPU into a sample that already has one. Failure means two RPUs end up in one frame.
    def test_existing_rpu_blocks_injection(self):
        # The call inside must raise.
        with self.assertRaises(ValueError):
            # Sample already holds an RPU.
            hdr.transform_sample(self.sample(nal(1), nal(62)), 4, self.OFF, nal(62))

    # Scenario: the "core signature" (units that must never change) is the same with or without Dolby
    # Vision and HDR10+ extras, and is preserved by a full strip. Failure means the check used to prove
    # video was not altered is unreliable.
    def test_core_signature_is_stable(self):
        # Plain sample: VPS, mastering SEI, slice.
        base = [nal(32), sei(MASTERING_MESSAGE), nal(1)]
        # Same sample plus HDR10+ and Dolby Vision units.
        decorated = [nal(32), sei(MASTERING_MESSAGE, HDR10PLUS_MESSAGE), sei(HDR10PLUS_MESSAGE),
                     nal(1), nal(62), nal(63)]
        # Extras do not change the signature.
        self.assertEqual(hdr.core_signature(base), hdr.core_signature(decorated))
        # A one-item tuple loop: strip everything removable from the decorated sample.
        for ops in ({'generate': None, 'strip_dolby_vision': True, 'strip_hdr10plus': True},):
            # Strip everything removable.
            result, _ = hdr.transform_sample(hdr.join_nals(decorated, 4), 4, ops)
            # After stripping, the signature equals the plain version's.
            self.assertEqual(hdr.core_signature(hdr.split_nals(result, 4)), hdr.core_signature(base))

    # Scenario: split an Annex B byte stream (start codes 00 00 00 01 and 00 00 01, with trailing zeros).
    # Failure means dovi_tool output cannot be split into units.
    def test_split_annexb(self):
        # Three units with 4-byte and 3-byte start codes and trailing zeros.
        data = (b'\x00\x00\x00\x01' + nal(62, b'a') + b'\x00\x00\x01' + nal(62, b'bb')
                + b'\x00\x00\x00\x01' + nal(62, b'c') + b'\x00\x00')
        # All three units found.
        self.assertEqual(hdr.split_annexb(data), [nal(62, b'a'), nal(62, b'bb'), nal(62, b'c')])
        # Empty input gives no units.
        self.assertEqual(hdr.split_annexb(b''), [])

    # Scenario: convert dovi_tool's raw RPU records into HEVC NAL units (prefixing the 2-byte type-62
    # header), and reject a wrong count or a bad prefix. Failure means generated RPUs are misframed.
    def test_generated_rpu_records_become_hevc_nals(self):
        # A raw RPU as dovi_tool writes it (starts with 0x19).
        raw = b'\x19\x08\x09\x40\x00\x00\x03\x01\x80'
        # The same record wrapped as a NAL: header 0x7c 0x01 = type 62.
        hevc = b'\x7c\x01' + raw
        # Annex B start code.
        start = b'\x00\x00\x00\x01'
        # One raw record and one already-wrapped record both come out wrapped.
        self.assertEqual(hdr.generated_rpu_nals(start + raw + start + hevc, 2), [hevc, hevc])
        # Asked for 2 but only 1 present.
        with self.assertRaisesRegex(ValueError, 'Expected 2.*found 1'):
            # Only one record.
            hdr.generated_rpu_nals(start + raw, 2)
        # The second record starts with a bad prefix.
        with self.assertRaisesRegex(ValueError, 'RPU 2 has an invalid payload prefix'):
            # Second record has a bad prefix.
            hdr.generated_rpu_nals(start + raw + start + b'\x7c\x01bad', 2)

    # Scenario: map decode-order timestamps to display-order ranks (needed because RPUs are listed in
    # display order). Failure means RPUs attach to the wrong frames after B-frame reordering.
    def test_presentation_ranks(self):
        # Decode order of an I P B B style stream: pts 0, 3, 1, 2.
        self.assertEqual(hdr.presentation_ranks([0, 3, 1, 2]), [0, 3, 1, 2])
        # Already ordered input gives 0, 1, 2 (ranks, not the raw times).
        self.assertEqual(hdr.presentation_ranks([0, 1000, 2000]), [0, 1, 2])
        # Out-of-order input.
        self.assertEqual(hdr.presentation_ranks([2000, 0, 1000]), [2, 0, 1])
        # Duplicate times are ambiguous.
        with self.assertRaises(ValueError):
            # Duplicate time.
            hdr.presentation_ranks([0, 1, 1])
        # A missing time cannot be ranked.
        with self.assertRaises(ValueError):
            # Missing time.
            hdr.presentation_ranks([0, None])


# Helper (also imported by test_hdr_worker.py): writes a minimal one-track hvc1 MP4 to `path` from raw
# sample bytes. moov_first puts the index (moov) before the media data; entry_children are extra boxes placed
# inside the sample entry (for example a Dolby Vision box).
def build_mp4(path, samples, moov_first=False, entry_children=()):
    """Write a minimal one-track hvc1 MP4 with two chunks."""
    # File type box: major brand 'isom', minor version 0x200, compatible brand 'isom'.
    ftyp = box(b'ftyp', b'isom\x00\x00\x02\x00isom')
    # Minimal HEVC decoder configuration: version 1, padding, then length-size byte 0xFF (4-byte lengths) and 0.
    hvcc = box(b'hvcC', bytes([1] + [0] * 20 + [0xFF, 0]))
    # Visual sample entry: 6 reserved bytes, data reference index 1, 70 bytes of picture fields (all zero),
    # then the hvcC box and any extra child boxes.
    entry = bytes(6) + struct.pack('>H', 1) + bytes(70) + hvcc + b''.join(entry_children)
    # Sample description table: version/flags 0, one entry, of type hvc1.
    stsd = struct.pack('>II', 0, 1) + box(b'hvc1', entry)
    # Number of samples.
    count = len(samples)
    # Time-to-sample: one run of `count` samples, each 1000 ticks long.
    stts = struct.pack('>IIII', 0, 1, count, 1000)
    # Sample-to-chunk: two entries - chunk 1 holds 3 samples, chunk 2 holds 2 (the first pack's [:8] keeps
    # only version/flags and the entry count 2; the next two packs add the entries).
    stsc = struct.pack('>IIIII', 0, 2, 1, 3, 1)[:8] + struct.pack('>III', 1, 3, 1) + struct.pack('>III', 2, 2, 1)
    # Sample sizes: version/flags, sample size 0 (meaning "sizes vary"), count, then each size.
    stsz = struct.pack('>III', 0, 0, count) + struct.pack(f'>{count}I', *[len(x) for x in samples])

    # Builds the whole moov box for given chunk offsets (it is built twice when moov comes first, since the
    # offsets depend on moov's own size).
    def moov(offsets):
        # Chunk offsets: version/flags, two entries.
        stco = struct.pack('>II', 0, 2) + struct.pack('>II', *offsets)
        # Sample table box holding all the tables above.
        stbl = encode_boxes([(b'stsd', stsd), (b'stts', stts), (b'stsc', stsc), (b'stsz', stsz), (b'stco', stco)])
        # Track header: version 0, flags 3 (enabled, in movie), track id 1, rest zero.
        tkhd = bytes([0, 0, 0, 3]) + bytes(8) + struct.pack('>I', 1) + bytes(100)
        # Handler: handler type 'vide' (video).
        hdlr = bytes(8) + b'vide' + bytes(13)
        # Media header: timescale 24000 and duration count * 1000.
        mdhd = bytes(4) + bytes(8) + struct.pack('>II', 24000, count * 1000) + bytes(4)
        # Media information box wrapping the sample table.
        minf = box(b'stbl', stbl)
        # Media box.
        mdia = encode_boxes([(b'mdhd', mdhd), (b'hdlr', hdlr), (b'minf', minf)])
        # Track box.
        trak = encode_boxes([(b'tkhd', tkhd), (b'mdia', mdia)])
        # Movie box: header plus track.
        return box(b'moov', encode_boxes([(b'mvhd', bytes(100)), (b'trak', trak)]))

    # All sample bytes in one media data payload.
    payload = b''.join(samples)
    # Media data box.
    mdat = box(b'mdat', payload)
    # When moov comes first, measure its size using dummy offsets so the real offsets can be computed.
    size = len(moov((0, 0))) if moov_first else 0
    # Absolute offset of the first sample: ftyp + moov (if first) + 8-byte mdat header.
    start = len(ftyp) + size + 8
    # Chunk 2 begins after the first three samples.
    offsets = (start, start + sum(len(x) for x in samples[:3]))
    # Assemble the file in the chosen order.
    body = ftyp + moov(offsets) + mdat if moov_first else ftyp + mdat + moov(offsets)
    # Write the file.
    Path(path).write_bytes(body)


# Helper: one sample made of a single slice NAL whose payload length and bytes depend on k, so every
# sample is different in both size and content.
def sample_nals(k):
    # One slice unit of k+2 bytes.
    return hdr.join_nals([nal(1, bytes([k]) * (k + 2))], 4)


# Protects the MP4 reading and rewriting code: track layout parsing, sample iteration, rewriting with a
# new Dolby Vision box, and in-place box edits. A regression would produce MP4 files with a broken index
# that players cannot seek in or that lose frames.
# Exercise native MP4 index and sample rewriting.
class Mp4Tests(unittest.TestCase):
    # Builds a fresh five-sample MP4 for each test in a temp folder.
    def setUp(self):
        # Scratch folder.
        self.folder = tempfile.TemporaryDirectory()
        # addCleanup runs even if the test fails.
        self.addCleanup(self.folder.cleanup)
        # Its path.
        self.dir = Path(self.folder.name)
        # Five distinct samples.
        self.samples = [sample_nals(k) for k in range(5)]
        # Source file path.
        self.source = self.dir / 'source.mp4'
        # Write the synthetic MP4.
        build_mp4(self.source, self.samples)

    # Helper: parses the top level of a file after its ftyp box into a dict of box type -> payload.
    # Assumes the file starts with the standard ftyp used by build_mp4. (Not called by any test in this file.)
    def table(self, path):
        # Parse the boxes after ftyp.
        movie = dict(atoms(Path(path).read_bytes()[len(box(b'ftyp', b'isom\x00\x00\x02\x00isom')):]))
        # Give back the box dictionary.
        return movie

    # Helper: returns (dict of the sample table boxes, dict of top-level boxes) for a file. Handles the
    # 64-bit box size form (size field 1, real size in the next 8 bytes).
    def stbl(self, path):
        # Whole file.
        data = Path(path).read_bytes()
        # Start at the first byte.
        offset = 0
        # Top-level boxes.
        top = {}
        # Walk the top-level boxes until the end of the file.
        while offset < len(data):
            # First four bytes: box size (including header).
            size = int.from_bytes(data[offset:offset + 4], 'big')
            # Normal header: 4 bytes size + 4 bytes type.
            header = 8
            # size == 1 means a 64-bit size follows the type field.
            if size == 1:
                # 64-bit size.
                size = int.from_bytes(data[offset + 8:offset + 16], 'big')
                # Header with the 64-bit size field.
                header = 16
            # Store the payload under its four-character type.
            top[data[offset + 4:offset + 8]] = data[offset + header:offset + size]
            # Next box.
            offset += size
        # Descend moov -> trak -> mdia -> minf -> stbl.
        trak = dict(atoms(dict(atoms(top[b'moov']))[b'trak']))
        # Sample table boxes and top-level boxes.
        return dict(atoms(dict(atoms(dict(atoms(trak[b'mdia']))[b'minf']))[b'stbl'])), top

    # Scenario: parse the synthetic file and read its samples back. Failure means the layout reader
    # misreports sizes, length field width or sample entry type, or iter_samples returns wrong bytes.
    def test_read_and_iterate(self):
        # Parse the track.
        layout = hdr.read_video_track(self.source)
        # hvcC says 4-byte NAL length fields.
        self.assertEqual(layout['length_size'], 4)
        # Sample sizes read correctly.
        self.assertEqual(layout['sizes'], [len(x) for x in self.samples])
        # Sample entry type.
        self.assertEqual(layout['entry_type'], b'hvc1')
        # Samples read back unchanged.
        self.assertEqual(list(hdr.iter_samples(self.source, layout)), self.samples)

    # Scenario: the sample entry says avc1 (H.264) instead of hvc1. Failure means an unsupported codec is
    # rewritten as if it were HEVC.
    def test_unsupported_entry(self):
        # Same-length replacement keeps every offset valid.
        data = self.source.read_bytes().replace(b'hvc1', b'avc1')
        # Where the damaged copy goes.
        bad = self.dir / 'bad.mp4'
        # Write it.
        bad.write_bytes(data)
        # The call inside must raise.
        with self.assertRaises(ValueError):
            # Unsupported codec.
            hdr.read_video_track(bad)

    # Scenario: rewrite every sample adding an RPU and a dvvC box. Failure means counts, checksum, sizes,
    # chunk table, timing table or box order in the new file are wrong (a broken index would not play).
    def test_rewrite_adds_record_and_sizes(self):
        # Build the 24-byte record.
        record = hdr.dovi_record(8, 6, 1)
        # A fake RPU unit.
        rpu = nal(62, b'rpu')
        # Where the output goes.
        target = self.dir / 'converted.mp4'
        # Collects progress fractions reported while rewriting.
        fractions = []

        # Per-sample change: append the RPU to every sample (index 0 of the result is the new bytes).
        def transform(k, sample):
            # Only the new sample bytes.
            return hdr.transform_sample(sample, 4, {}, rpu)[0]

        # Rewrite the file.
        count, digest = hdr.rewrite_mp4_samples(self.source, target, transform, record, fractions.append)
        # All five samples rewritten.
        self.assertEqual(count, 5)
        # The last progress report is 100 percent.
        self.assertEqual(fractions[-1], 1.0)
        # Expected new samples.
        expected = [transform(k, x) for k, x in enumerate(self.samples)]
        # Reference checksum: SHA-256 over the SHA-256 digests of each new sample, in order.
        combined = hashlib.sha256()
        # Fold each sample's digest into the combined hash.
        for sample in expected:
            # Add this sample's SHA-256 digest.
            combined.update(hashlib.sha256(sample).digest())
        # The reported checksum matches.
        self.assertEqual(digest, combined.hexdigest())
        # Parse the output.
        layout = hdr.read_video_track(target)
        # New sample sizes include the added unit.
        self.assertEqual(layout['sizes'], [len(x) for x in expected])
        # The rewrite stores all samples as one chunk.
        self.assertEqual(len(layout['chunk_offsets']), 1)
        # Samples read back as expected.
        self.assertEqual(list(hdr.iter_samples(target, layout)), expected)
        # Source tables.
        old, _ = self.stbl(self.source)
        # Output tables.
        new, top = self.stbl(target)
        # Timing is unchanged.
        self.assertEqual(new[b'stts'], old[b'stts'])
        # Offsets are now 64-bit (co64) because the output may exceed 4 GB; stco is gone.
        self.assertIn(b'co64', new)
        # The 32-bit offsets are gone.
        self.assertNotIn(b'stco', new)
        # The Dolby Vision box was added to the sample description.
        self.assertIn(hdr.dovi_box(record), new[b'stsd'])
        # Output layout: ftyp, then media data, then the index (moov at the end).
        self.assertEqual(list(top)[:3], [b'ftyp', b'mdat', b'moov'])

    # Scenario: the source has a Dolby Vision box and the rewrite is given record None. Failure means the box
    # is not removed, or samples change.
    def test_rewrite_removes_record(self):
        # A record already present in the source.
        old_record = hdr.dovi_record(8, 6, 1)
        # Source containing a Dolby Vision box.
        source = self.dir / 'with_dv.mp4'
        # Write it.
        build_mp4(source, self.samples, entry_children=(hdr.dovi_box(old_record),))
        # Where the output goes.
        target = self.dir / 'stripped.mp4'
        # Identity transform: samples are copied unchanged; None means no record in the output.
        hdr.rewrite_mp4_samples(source, target, lambda k, sample: sample, None)
        # Output tables.
        new, _ = self.stbl(target)
        # The box is gone.
        self.assertNotIn(b'dvvC', new[b'stsd'])
        # Sample bytes are untouched.
        self.assertEqual(list(hdr.iter_samples(target, hdr.read_video_track(target))), self.samples)

    # Scenario: add, replace and remove the Dolby Vision box directly in an existing file, and address a
    # track that does not exist. Failure means in-place edits leave stale or duplicate boxes.
    def test_set_boxes_in_place(self):
        # Build the 24-byte record.
        record = hdr.dovi_record(8, 6, 1)
        # Dictionary key 1 is the track number.
        hdr.set_mp4_dovi_boxes(self.source, {1: record})
        # Re-read the tables.
        new, _ = self.stbl(self.source)
        # The new box is present.
        self.assertIn(hdr.dovi_box(record), new[b'stsd'])
        # Replace with a different level (9).
        other = hdr.dovi_record(8, 9, 1)
        # Replace with the second record.
        hdr.set_mp4_dovi_boxes(self.source, {1: other})
        # Re-read the tables.
        new, _ = self.stbl(self.source)
        # The replacement is present.
        self.assertIn(hdr.dovi_box(other), new[b'stsd'])
        # The old box must be gone, not left beside the new one.
        self.assertNotIn(hdr.dovi_box(record), new[b'stsd'])
        # None removes the box.
        hdr.set_mp4_dovi_boxes(self.source, {1: None})
        # Re-read the tables.
        new, _ = self.stbl(self.source)
        # The box is gone.
        self.assertNotIn(b'dvvC', new[b'stsd'])
        # Track 99 does not exist.
        with self.assertRaises(ValueError):
            # No such track.
            hdr.set_mp4_dovi_boxes(self.source, {99: record})

    # Scenario: edit in place a file whose index comes before the media data. Failure means the edit would
    # shift sample positions without fixing the offsets, which is refused on purpose.
    def test_set_boxes_requires_tail_index(self):
        # Where the index-first file goes.
        front = self.dir / 'front.mp4'
        # Write it with moov first.
        build_mp4(front, self.samples, moov_first=True)
        # The call inside must raise.
        with self.assertRaises(ValueError):
            # In-place edit must be refused.
            hdr.set_mp4_dovi_boxes(front, {1: hdr.dovi_record(8, 6, 1)})


# Build 84 P17: a film with two video tracks (the first Dolby Vision 8.1 with HDR10+, the second plain HDR10). Each track is
# judged on its own, so the app can judge "add Dolby Vision" on the main (first) track only. Failure means the facts sent to
# the app for a track are wrong, or the HDR10+ is not seen.
class TwoVideoFilmTests(unittest.TestCase):
    # The first track has Dolby Vision, HDR10 and HDR10+: only the two removals are offered, with plain reasons.
    def test_main_track_with_all_three(self):
        (ok, reasons), _, _ = eligible(video([dovi(), MASTERING, LIGHT]), [{'side_data_list': [HDR10PLUS]}])
        self.assertEqual(ok, {'strip-dv', 'strip-hdr10plus'})
        self.assertEqual(reasons['dv-from-hdr10'], 'This video already has Dolby Vision.')
        self.assertEqual(reasons['dv-from-hdr10plus'], 'This video already has Dolby Vision.')

    # The second track is plain HDR10: it alone could take the add, which is why the app must not judge by "any track".
    def test_second_plain_track(self):
        (ok, reasons), _, _ = eligible(video([MASTERING, LIGHT], index=1))
        self.assertEqual(ok, {'dv-from-hdr10', 'dv-from-measured', 'add-hdr10plus'})
        self.assertEqual(reasons['strip-hdr10plus'], 'No HDR10+ metadata.')

    # A scan that read no frames cannot say there is no HDR10+, so the reason says the frames could not be sampled.
    def test_empty_scan_does_not_claim_no_hdr10plus(self):
        (ok, reasons), _, _ = eligible(video([dovi(), MASTERING]), [], complete=False)
        self.assertNotIn('strip-hdr10plus', ok)
        self.assertIn('could not be sampled', reasons['strip-hdr10plus'])


# Allows running this file directly with python3.
if __name__ == '__main__':
    # Run every test in this file.
    unittest.main()
