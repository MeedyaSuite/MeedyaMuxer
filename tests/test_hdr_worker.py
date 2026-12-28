# Check HDR worker staging, timing and payload verification independently of external encoders.
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# What this file is for: when MeedyaMuxer converts HDR metadata (for example adding or stripping Dolby
# Vision or HDR10+) it stages a rewritten copy of the video and then proves the copy is faithful. The proof
# helpers live in remux_helper (the worker). These tests exercise those helpers with tiny hand-built MP4
# files and dictionaries, so they run in milliseconds and need no FFmpeg, dovi_tool or hdr10plus_tool.

"""Tests for the HDR staging helpers in remux_helper that need no FFmpeg or HDR tools."""
# Standard-library imports: path setup, temporary folders, unittest and exact fractions for time bases.
import shutil  # copies the sample clip
import sys  # sys.path is extended below so src/ can be imported
# tempfile gives each test a scratch folder.
import tempfile
# unittest is the standard test framework.
import unittest
# Fraction holds exact time bases such as 1/90000 without float rounding.
from fractions import Fraction
# Path builds file paths in the scratch folder.
from pathlib import Path

# Make the project's src/ folder importable (this file sits in tests/, src/ is its sibling).
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'src' / 'engine'))

# hdr = HDR metadata code; worker = the remux pipeline. noqa: E402 silences "import not at top of file".
import hdr_metadata as hdr  # noqa: E402
import remux_helper as worker  # noqa: E402
# Reuse the sample builders from the HDR metadata tests: ready-made SEI messages, MP4 writer and NAL builders.
from test_hdr_metadata import HDR10PLUS_MESSAGE, MASTERING_MESSAGE, build_mp4, nal, sei  # noqa: E402


# Protects worker.same_presentation_times, which decides whether two video tracks show every frame at the
# same moment even when they count time in different units. A regression would make the converted video
# look different from the original (false alarm) or let a re-timed video pass unnoticed.
# Compare presentation times across differing rational clocks.
class PacketTimingTests(unittest.TestCase):
    # Scenario: the same two frames expressed with a 1/1000 s clock and a 1/16000 s clock (the second has
    # negative decode times, as B-frame streams do). A failure means equal timelines are reported as different.
    def test_same_times_across_time_bases(self):
        # Each packet is (presentation time, decode time, duration, flag): time-base then packets.
        a = (Fraction(1, 1000), [(0, 0, 41, 'K'), (42, 42, 41, '_')])
        # 672 / 16000 s = 0.042 s = 42 / 1000 s, so b describes the same moments as a.
        b = (Fraction(1, 16000), [(0, -672, 666, 'K'), (672, 0, 666, '_')])
        # Must compare equal after converting both to seconds.
        self.assertTrue(worker.same_presentation_times(a, b))

    # Scenario: three ways the timelines can disagree. A failure means a changed, truncated or unreadable
    # timeline passes the check.
    def test_different_times(self):
        # Reference timeline: frames at 0 ms and 42 ms.
        a = (Fraction(1, 1000), [(0, 0, 1, ''), (42, 42, 1, '')])
        # Same clock but the second frame is at 60 ms.
        b = (Fraction(1, 1000), [(0, 0, 1, ''), (60, 60, 1, '')])
        # A moved frame is a difference.
        self.assertFalse(worker.same_presentation_times(a, b))
        # A missing frame (one packet against two) is a difference.
        self.assertFalse(worker.same_presentation_times(a, (a[0], a[1][:1])))
        # A frame whose presentation time is unknown (None) can never be called equal.
        self.assertFalse(worker.same_presentation_times(a, (a[0], [(None, 0, 1, ''), (42, 42, 1, '')])))


# Protects the side-data comparison helpers: side_data_key (a comparable fingerprint of a stream's HDR
# records) and check_staged_stream (the post-staging sanity check). A regression would let a staged file
# with wrong or missing Dolby Vision data be accepted.
# Check native signaling normalization and staged-track verification.
class SideDataTests(unittest.TestCase):
    # Scenario: the same side-data items in two orders, then a removed item, then a changed value. Failure
    # means item order matters (false alarm) or a real change goes unseen.
    def test_order_does_not_matter(self):
        # Two items distinguished by side_data_type.
        one = [{'side_data_type': 'A', 'x': 1}, {'side_data_type': 'B', 'x': 2}]
        # Reversing the list must not change the fingerprint.
        self.assertEqual(worker.side_data_key(one), worker.side_data_key(list(reversed(one))))
        # Dropping an item must change it.
        self.assertNotEqual(worker.side_data_key(one), worker.side_data_key(one[:1]))
        # dict(one[0], x=9) copies the first item with x changed; a changed value must change the key.
        changed = [dict(one[0], x=9), one[1]]
        # The changed value must give a different fingerprint.
        self.assertNotEqual(worker.side_data_key(one), worker.side_data_key(changed))

    # Scenario: staged-stream checks with and without a Dolby Vision record. Failure means a staged file
    # that gained, lost or altered the record (or changed pixel format) is not rejected, or a good one is.
    def test_staged_stream_check(self):
        # A plain 4K 10-bit PQ HEVC stream description with one unrelated side-data item.
        base = {'codec_name': 'hevc', 'pix_fmt': 'yuv420p10le', 'width': 3840, 'height': 2160,
                'color_transfer': 'smpte2084', 'side_data_list': [{'side_data_type': 'X'}]}
        # Dolby Vision profile 8, level 6, compatibility id 1, as ffprobe-style fields.
        record = hdr.record_fields(hdr.dovi_record(8, 6, 1))
        # The same stream with the Dolby Vision record added to its side data.
        with_record = dict(base, side_data_list=base['side_data_list'] + [
            dict(record, side_data_type=worker.DOVI_SIDE_DATA)])
        # Record expected and present: passes (no exception).
        worker.check_staged_stream('file', base, with_record, record)
        # No record expected and none present: passes.
        worker.check_staged_stream('file', base, base, None)
        # Record expected but missing from the staged stream: must raise.
        with self.assertRaises(RuntimeError):
            # Staged stream lacks the expected record: the check raises.
            worker.check_staged_stream('file', base, base, record)
        # Record present but none expected: must raise.
        with self.assertRaises(RuntimeError):
            # Staged stream has a record nobody expected: the check raises.
            worker.check_staged_stream('file', base, with_record, None)
        # Record present but with a different level (9 instead of 6): must raise.
        with self.assertRaises(RuntimeError):
            # Staged stream has level 9 where level 6 was expected: the check raises.
            worker.check_staged_stream('file', base, with_record, dict(record, dv_level=9))
        # Pixel format changed from 10-bit to 8-bit during staging: must raise.
        with self.assertRaises(RuntimeError):
            # Staged stream is 8-bit where 10-bit was expected: the check raises.
            worker.check_staged_stream('file', base, dict(with_record, pix_fmt='yuv420p'), record)

    # Scenario: build a Dolby Vision record and expand it to fields, for a single-layer file and for a
    # dual-layer one (el=True). Failure means the field expansion is wrong, so every later comparison is.
    def test_record_fields_round_trip(self):
        # Profile 8.1: base layer and RPU present, no enhancement layer.
        self.assertEqual(hdr.record_fields(hdr.dovi_record(8, 6, 1)), {
            'dv_profile': 8, 'dv_level': 6, 'dv_bl_signal_compatibility_id': 1,
            'rpu_present_flag': 1, 'el_present_flag': 0, 'bl_present_flag': 1})
        # Profile 7 with an enhancement layer: the el_present_flag must be 1.
        self.assertEqual(hdr.record_fields(hdr.dovi_record(7, 6, 6, el=True))['el_present_flag'], 1)


# Protects worker.verify_converted_samples, the per-sample proof that a rewritten video differs from the
# original only where the requested HDR change says it should. A regression would let corrupted video or
# misplaced Dolby Vision data (RPU) pass as a good conversion.
# Check that per-sample verification catches unexpected HDR or video changes.
class ConvertedSampleTests(unittest.TestCase):
    # Option set meaning "change nothing"; tests copy it with one option switched on.
    OFF = {'generate': None, 'strip_dolby_vision': False, 'strip_hdr10plus': False}

    # Builds a small 5-sample MP4 where each sample holds an SEI unit (mastering + HDR10+ messages), one
    # video slice unit and one further unit, with 4-byte NAL length fields.
    def setUp(self):
        # Temporary folder removed after each test.
        folder = tempfile.TemporaryDirectory()
        # Delete the scratch folder after the test, pass or fail.
        self.addCleanup(folder.cleanup)
        # Path form of that folder.
        self.dir = Path(folder.name)
        # One sample per k: join_nals length-prefixes each unit; the slice body is five copies of byte k so
        # each sample is distinct.
        self.samples = [hdr.join_nals([sei(MASTERING_MESSAGE, HDR10PLUS_MESSAGE), nal(1, bytes([k]) * 5), nal(36)], 4)
                        for k in range(5)]
        # The "split" (pre-conversion) file the tests treat as the original.
        self.split = self.dir / 'split.mp4'
        # Write the samples into a minimal MP4.
        build_mp4(self.split, self.samples)

    # Helper: rewrites self.split sample by sample using hdr.transform_sample with the given operations,
    # as the real converter does, and returns the new file. rpus = generated Dolby Vision data per frame;
    # ranks = which rpu goes with each sample (display order mapping).
    def convert(self, ops, rpus=None, ranks=None):
        # Output file of the simulated conversion.
        converted = self.dir / 'converted.mp4'
        # transform_sample only understands the two strip options, so pick just those out of ops.
        transform_ops = {key: ops[key] for key in ('strip_dolby_vision', 'strip_hdr10plus')}
        # Default mapping: sample k uses rpu k.
        ranks = ranks or list(range(5))

        # Per-sample callback for rewrite_mp4_samples: returns the transformed sample bytes.
        def change(k, sample):
            # Index 0 of the result is the new sample; an RPU is added only when generating.
            return hdr.transform_sample(sample, 4, transform_ops, rpus[ranks[k]] if ops['generate'] else None)[0]

        # Rewrite the MP4 sample by sample (the last argument None = no progress callback).
        hdr.rewrite_mp4_samples(self.split, converted, change, None)
        # Hand back the path of the rewritten file.
        return converted

    # Scenario: generate an RPU per sample and verify with the correct order. Failure means a correct
    # conversion is rejected, or the count of verified samples is wrong.
    def test_generated_rpus_pass(self):
        # Five fake RPU units (NAL type 62), each with distinct content.
        rpus = [nal(62, bytes([k]) * 4) for k in range(5)]
        # Request generation (Dolby Vision from HDR10+).
        ops = dict(self.OFF, generate='hdr10plus')
        # Convert with the right order.
        converted = self.convert(ops, rpus)
        # Must verify all 5 samples and return that count.
        self.assertEqual(worker.verify_converted_samples(self.split, converted, ops, rpus, list(range(5)), 4), 5)

    # Scenario: the file was built with rpus in order, but verification is told they belong in another
    # order. Failure means mis-ordered Dolby Vision data (a visible flicker bug) would not be detected.
    def test_wrong_rpu_order_fails(self):
        # Same five fake RPUs.
        rpus = [nal(62, bytes([k]) * 4) for k in range(5)]
        # Generation requested.
        ops = dict(self.OFF, generate='hdr10plus')
        # Built in the right order.
        converted = self.convert(ops, rpus)
        # Verifying with ranks [1, 0, ...] (first two swapped) must raise.
        with self.assertRaises(RuntimeError):
            # Verification with the swapped order must raise RuntimeError.
            worker.verify_converted_samples(self.split, converted, ops, rpus, [1, 0, 2, 3, 4], 4)

    # Scenario: strip HDR10+ from every sample. Passing with the strip option and failing when the
    # verifier is told to keep it proves the check compares against the stated intent.
    def test_strip_hdr10plus_passes_and_unexpected_change_fails(self):
        # Strip request.
        ops = dict(self.OFF, strip_hdr10plus=True)
        # Convert accordingly.
        converted = self.convert(ops)
        # Verifies all 5 samples when the strip was intended.
        self.assertEqual(worker.verify_converted_samples(self.split, converted, ops, [], [], 4), 5)
        # The same output must fail when HDR10+ was supposed to be kept.
        with self.assertRaises(RuntimeError):
            # Verifying against 'change nothing' must raise, as HDR10+ was removed unexpectedly.
            worker.verify_converted_samples(self.split, converted, self.OFF, [], [], 4)

    # Scenario: a conversion that secretly alters video data (five 0x02 bytes become 0x09). Failure means
    # silent video corruption would pass verification.
    def test_video_change_is_detected(self):
        # No HDR change is requested.
        ops = self.OFF
        # Where the tampered file goes.
        converted = self.dir / 'converted.mp4'
        # Rewrite every sample, replacing the 0x02 slice bytes of sample 2 (the only one with them).
        hdr.rewrite_mp4_samples(self.split, converted,
                                lambda k, s: s.replace(b'\x02' * 5, b'\x09' * 5), None)
        # The verifier must notice the changed video bytes.
        with self.assertRaises(RuntimeError):
            # The tampered video bytes must make verification raise.
            worker.verify_converted_samples(self.split, converted, ops, [], [], 4)


# ---------------------------------------------------------------- real files: HLG and Dolby Vision 8.4 (D-549)

# Real small clips and the real FFmpeg and dovi_tool (these cases are skipped when a tool or encoder is missing). They prove that
# adding Dolby Vision 8.4 to an HLG video and removing 8.4 or 8.2 leave the decoded pictures identical, that the three containers
# carry the right record, and that HDR10+ is refused on an HLG picture. Apple's encoder is used for the measured data; the fixed-data
# route is tried by making that encoder fail.
import hashlib  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import subprocess  # noqa: E402
from unittest import mock  # noqa: E402
from fractions import Fraction as _Fraction  # noqa: E402

import media_fixtures as media  # noqa: E402

# The real Dolby Vision tool, as the other tests look for it.
REAL_DOVI = '/opt/homebrew/bin/dovi_tool'
# Everything these cases need.
HLG_READY = bool(media.FFMPEG and media.has_encoder('libx265') and media.has_encoder('hevc_videotoolbox') and Path(REAL_DOVI).is_file())


# A 1 second 640x360 10-bit HLG clip (BT.2020) with B-frames, as an MP4. `transfer` and `tag` let a case make an SDR or PQ clip.
def make_clip(folder, name='hlg.mp4', transfer='arib-std-b67', primaries='bt2020', matrix='bt2020nc'):
    path = Path(folder) / name
    media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=640x360:r=24:d=1',
              '-vf', f'format=yuv420p10le,setparams=color_primaries={primaries}:color_trc={transfer}:colorspace={matrix}',
              '-c:v', 'libx265', '-tag:v', 'hvc1', '-x265-params', 'log-level=none:keyint=12:bframes=3', path)
    return path


# A hash of the decoded pictures of the first video stream (what a viewer sees), via FFmpeg's frame checksums.
def picture_hash(path):
    out = subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-i', str(path), '-map', '0:v:0', '-f', 'framehash',
                          '-hash', 'sha256', '-'], capture_output=True, text=True, check=True).stdout
    # Only the data lines (not the comment lines starting with #), without the timing fields that a container may change.
    return hashlib.sha256('\n'.join(line.split(',')[-1].strip() for line in out.splitlines() if line and not line.startswith('#')).encode()).hexdigest()


# The first video stream's ffprobe dictionary.
def first_video(path):
    return [stream for stream in worker.probe(path)['streams'] if stream['codec_type'] == 'video'][0]


@unittest.skipUnless(HLG_READY, 'FFmpeg with x265 and Apple\'s HEVC encoder, and dovi_tool, are needed')
class HlgDolbyVisionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = tempfile.TemporaryDirectory()
        cls.addClassCleanup(scratch.cleanup)
        cls.scratch = Path(scratch.name)
        cls.source = make_clip(cls.scratch)

    def setUp(self):
        self.out = Path(tempfile.mkdtemp(dir=self.scratch))

    # Run the worker on `source` with one conversion on video track 0.
    def convert(self, source, name, **choice):
        output = self.out / name
        worker.remux(source, output, lambda _: None, hdr_conversions={0: hdr.normalize_ops(choice)})
        return output

    # Scenario: add Dolby Vision 8.4 to an HLG video in MP4, MKV and MOV. The decoded pictures must be identical to the source,
    # the record must be profile 8 compatibility 4, the video stays HLG, and MP4/MOV carry the ambient viewing environment box.
    def test_hlg_to_dolby_vision_84_in_every_container(self):
        wanted = picture_hash(self.source)
        for extension in ('mp4', 'mkv', 'mov'):
            with self.subTest(extension=extension):
                output = self.convert(self.source, f'dv84.{extension}', generate_dolby_vision='hlg')
                self.assertEqual(picture_hash(output), wanted)
                video = first_video(output)
                record = worker.dovi_side_data(video)
                self.assertIsNotNone(record)
                self.assertEqual((record['dv_profile'], record['dv_bl_signal_compatibility_id']), (8, 4))
                self.assertEqual(video['color_transfer'], 'arib-std-b67')
                # The hvc1 tag is kept for MP4 and MOV.
                if extension != 'mkv':
                    self.assertEqual(video['codec_tag_string'], 'hvc1')
                    self.assertIn(b'amve', Path(output).read_bytes())

    # Scenario: the measured route makes one unit per picture, and when Apple's encoder fails the fixed data is used, with a Run Log
    # line that says the measured data was unavailable. The picture is identical either way.
    def test_measured_and_fixed_data(self):
        folder = self.out / 'work'
        folder.mkdir()
        split = folder / 'split.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.source, '-map', '0:v:0', '-c', 'copy', split)
        count = int(first_video(split)['nb_frames'])
        analysis = {'mastering': None, 'content_light': None}
        lines = []
        units, made = worker.hlg_dolby_vision_rpus(split, folder, count, analysis, REAL_DOVI, lines.append)
        self.assertEqual((made, len(units), lines), ('measured', count, []))
        # Make the encoder fail: the real run function is used for everything else.
        real = worker.run
        def failing(*command, **keywords):
            if 'hevc_videotoolbox' in command:
                raise RuntimeError('encoder unavailable')
            return real(*command, **keywords)
        fixed_folder = self.out / 'fixed'
        fixed_folder.mkdir()
        with mock.patch.object(worker, 'run', failing):
            units, made = worker.hlg_dolby_vision_rpus(split, fixed_folder, count, analysis, REAL_DOVI, lines.append)
            self.assertEqual((made, len(units)), ('fixed', count))
            self.assertTrue(lines and 'unavailable' in lines[0] and 'fixed' in lines[0], lines)
            # And the whole job still works on the fixed data.
            output = self.convert(self.source, 'fixed.mp4', generate_dolby_vision='hlg')
        self.assertEqual(picture_hash(output), picture_hash(self.source))
        self.assertEqual(worker.dovi_side_data(first_video(output))['dv_bl_signal_compatibility_id'], 4)

    # Scenario (build 99 review S1): an HLG MP4 that already has an ambient viewing environment box gets 8.4 added to MP4 and MOV.
    # Before the fix the expected side data listed the box twice and the check failed with "changed its side data list".
    # The round trip (add 8.4, remove it, add it again) must also work.
    def test_hlg_with_existing_amve_adds_84(self):
        src = self.out / 'amve.mp4'
        shutil.copy(self.source, src)
        track = int(first_video(src)['id'], 0)
        hdr.set_mp4_hdr_boxes(src, {track: [{'side_data_type': 'Ambient viewing environment', 'ambient_illuminance': '3140000/10000',
                                              'ambient_light_x': '15635/50000', 'ambient_light_y': '16450/50000'}]})
        self.assertIn(b'amve', src.read_bytes())
        for extension in ('mp4', 'mov'):
            with self.subTest(extension=extension):
                output = self.convert(src, f'amve84.{extension}', generate_dolby_vision='hlg')
                self.assertEqual(worker.dovi_side_data(first_video(output))['dv_bl_signal_compatibility_id'], 4)
        added = self.convert(src, 'round1.mp4', generate_dolby_vision='hlg')
        stripped = self.convert(added, 'round2.mp4', strip_dolby_vision=True)
        again = self.convert(stripped, 'round3.mp4', generate_dolby_vision='hlg')
        self.assertEqual(worker.dovi_side_data(first_video(again))['dv_bl_signal_compatibility_id'], 4)
        # MKV cannot hold the ambient note: it is dropped, the job does not fail and the pictures are unchanged (#714).
        mkv_added = self.convert(src, 'amve84.mkv', generate_dolby_vision='hlg')
        self.assertEqual(worker.dovi_side_data(first_video(mkv_added))['dv_bl_signal_compatibility_id'], 4)
        self.assertEqual(picture_hash(mkv_added), picture_hash(self.source))
        # A 8.4 file saved as MKV with Dolby Vision removed.
        mkv_stripped = self.convert(added, 'strip84.mkv', strip_dolby_vision=True)
        self.assertIsNone(worker.dovi_side_data(first_video(mkv_stripped)))
        self.assertEqual(picture_hash(mkv_stripped), picture_hash(self.source))

    # Scenario (#714): a plain copy (no HDR change) of an MP4 with an ambient note to MKV works and keeps the pictures.
    def test_plain_amve_copy_to_mkv(self):
        src = self.out / 'plainamve.mp4'
        shutil.copy(self.source, src)
        track = int(first_video(src)['id'], 0)
        hdr.set_mp4_hdr_boxes(src, {track: [{'side_data_type': 'Ambient viewing environment', 'ambient_illuminance': '3140000/10000',
                                              'ambient_light_x': '15635/50000', 'ambient_light_y': '16450/50000'}]})
        output = self.out / 'plainamve.mkv'
        lines = []
        worker.remux(src, output, lines.append)
        self.assertEqual(picture_hash(output), picture_hash(self.source))
        self.assertTrue(any('ambient viewing environment' in str(line) for line in lines))

    # Scenario (build 99 note 1): a variable-frame-rate HLG clip (19 pictures with gaps) must give 19 measured units, not fall back to fixed data.
    def test_variable_frame_rate_measures_every_picture(self):
        vfr = self.out / 'vfr.mp4'
        drops = '+'.join(f'eq(n,{n})' for n in (3, 4, 9, 13, 20))
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=640x360:r=24:d=1',
                  '-vf', f"select='not({drops})',format=yuv420p10le,setparams=color_primaries=bt2020:color_trc=arib-std-b67:colorspace=bt2020nc",
                  '-fps_mode', 'vfr', '-c:v', 'libx265', '-tag:v', 'hvc1', '-x265-params', 'log-level=none:keyint=12:bframes=0', vfr)
        count = int(first_video(vfr)['nb_frames'])
        self.assertEqual(count, 19)
        folder = self.out / 'vfrwork'
        folder.mkdir()
        lines = []
        units, made = worker.hlg_dolby_vision_rpus(vfr, folder, count, {'mastering': None, 'content_light': None}, REAL_DOVI, lines.append)
        self.assertEqual((made, len(units), lines), ('measured', 19, []))

    # Scenario: remove Dolby Vision 8.4 again. The decoded pictures are identical, no record remains and the video is still HLG.
    def test_remove_dolby_vision_84_keeps_hlg(self):
        with84 = self.convert(self.source, 'with84.mkv', generate_dolby_vision='hlg')
        for extension in ('mp4', 'mkv', 'mov'):
            with self.subTest(extension=extension):
                output = self.convert(with84, f'strip84.{extension}', strip_dolby_vision=True)
                self.assertEqual(picture_hash(output), picture_hash(self.source))
                video = first_video(output)
                self.assertIsNone(worker.dovi_side_data(video))
                self.assertEqual(video['color_transfer'], 'arib-std-b67')

    # Scenario: remove Dolby Vision 8.2 (an SDR base). A real SDR clip is given an 8.2 record and units, then stripped.
    def test_remove_dolby_vision_82_keeps_sdr(self):
        sdr = make_clip(self.out, 'sdr.mp4', transfer='bt709', primaries='bt709', matrix='bt709')
        # Units from dovi_tool, put in with the project's own writer and a compatibility 2 record.
        count = int(first_video(sdr)['nb_frames'])
        (self.out / 'g.json').write_text(json.dumps({'cm_version': 'V40', 'profile': '8.1', 'length': count}))
        media.run(REAL_DOVI, 'generate', '-j', self.out / 'g.json', '-o', self.out / 'g.bin')
        rpus = hdr.generated_rpu_nals((self.out / 'g.bin').read_bytes(), count)
        times = worker.packet_times(sdr, 0)[1]
        ranks = hdr.presentation_ranks([packet[0] for packet in times])
        length = hdr.read_video_track(sdr)['length_size']
        off = {'strip_dolby_vision': False, 'strip_hdr10plus': False}
        with82 = self.out / 'with82.mp4'
        hdr.rewrite_mp4_samples(sdr, with82, lambda k, sample: hdr.transform_sample(sample, length, off, rpus[ranks[k]])[0],
                                hdr.dovi_record(8, hdr.dovi_level(640, 360, _Fraction(24)), 2))
        self.assertEqual(worker.dovi_side_data(first_video(with82))['dv_bl_signal_compatibility_id'], 2)
        output = self.convert(with82, 'strip82.mkv', strip_dolby_vision=True)
        self.assertEqual(picture_hash(output), picture_hash(sdr))
        self.assertIsNone(worker.dovi_side_data(first_video(output)))

    # Scenario: HDR10+ or HDR10 routes on an HLG picture are refused, and nothing is written.
    def test_hdr10plus_on_hlg_is_refused(self):
        for choice in ({'generate_dolby_vision': 'hdr10plus'}, {'generate_dolby_vision': 'hdr10'}):
            with self.subTest(choice=choice):
                with self.assertRaises((ValueError, RuntimeError)):
                    self.convert(self.source, 'refused.mp4', **choice)
                self.assertFalse((self.out / 'refused.mp4').exists())


# Allows running this file directly with python3.
if __name__ == '__main__':
    # unittest.main runs the classes above.
    unittest.main()
