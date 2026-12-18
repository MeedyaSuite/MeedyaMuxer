# Tests for reading picture-area signals: MKV crop, MP4 clean aperture, AFD and Dolby Vision Level 5 (#618, D-462, D-463, stage 3).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Unit tests with no media (AFD message parsing, shapes, Level 5 reports, wording) and tests on synthetic clips made at test time by
make_display_fixtures.py. A test that needs a tool or an encoder that is missing skips with the reason."""
# json: probes and sidecar files.
import json
# os: the Setting reaches the worker as an environment variable.
import os
# shutil: scratch folders.
import shutil
# subprocess: ffprobe.
import subprocess
# sys: import path.
import sys
# tempfile: scratch folders.
import tempfile
# unittest: the framework.
import unittest
# Fraction: sample aspect ratios.
from fractions import Fraction
# Path: file names.
from pathlib import Path
# mock: sets the environment for one test.
from unittest import mock

# Repository root, source and tests folders on the import path.
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import display_section as ds
import display_signals as sig
import make_display_fixtures as fixtures
import meedyameta as reader
import properties_ours as ours

# The tools the readers need.
TOOLS = {'ffmpeg': fixtures.FFMPEG, 'ffprobe': fixtures.FFPROBE}
# True when FFmpeg and ffprobe are present.
HAVE_FFMPEG = fixtures.have(fixtures.FFMPEG) and fixtures.have(fixtures.FFPROBE)


def probe(path):
    """FFprobe's streams and format of a file as a dict."""
    # Run it.
    out = subprocess.run([fixtures.FFPROBE, '-v', 'error', '-show_streams', '-show_format', '-of', 'json', str(path)],
                         capture_output=True, text=True, check=True).stdout
    # Parse.
    return json.loads(out)


def sei_unit(payload_bytes):
    """An H.264 SEI unit (header byte 0x06) holding one T.35 message with the given payload."""
    # Type 4, size, payload, stop bit.
    return bytes([0x06, 4, len(payload_bytes)]) + payload_bytes + b'\x80'


def afd_payload(data):
    """A T.35 payload for ATSC DTG1 with the given afd_data bytes."""
    # Country, provider, identifier, data.
    return bytes([0xB5, 0x00, 0x31]) + b'DTG1' + bytes(data)


class AfdMessages(unittest.TestCase):
    """afd_messages on byte strings."""

    # Scenario: a good message gives its 4-bit code; flag off gives None; nothing is skipped.
    def test_good_and_flag_off(self):
        self.assertEqual(sig.afd_messages(sei_unit(afd_payload([0b01000001, 0xF0 | 10])), 1), ([10], 0))
        self.assertEqual(sig.afd_messages(sei_unit(afd_payload([0b00000001])), 1), ([None], 0))

    # Scenario: damaged or other messages never give a code; the AFD-looking damaged ones are counted.
    def test_malformed_messages_are_skipped_and_counted(self):
        # Flag on but the code byte is missing.
        self.assertEqual(sig.afd_messages(sei_unit(afd_payload([0b01000001])), 1), ([], 1))
        # Flag on, code byte without the 1111 marker.
        self.assertEqual(sig.afd_messages(sei_unit(afd_payload([0b01000001, 0x0A])), 1), ([], 1))
        # Too long.
        self.assertEqual(sig.afd_messages(sei_unit(afd_payload([0b01000001, 0xFA, 0x00])), 1), ([], 1))
        # Reserved top bit set.
        self.assertEqual(sig.afd_messages(sei_unit(afd_payload([0b11000001, 0xFA])), 1), ([], 1))
        # No data at all.
        self.assertEqual(sig.afd_messages(sei_unit(afd_payload([])), 1), ([], 1))
        # A message that claims more bytes than the unit holds.
        self.assertEqual(sig.afd_messages(bytes([0x06, 4, 200, 0xB5, 0x00]), 1), ([], 1))
        # Another provider or identifier is not AFD and is not counted.
        self.assertEqual(sig.afd_messages(sei_unit(bytes([0xB5, 0x00, 0x32]) + b'DTG1' + bytes([0x41, 0xFA])), 1), ([], 0))
        self.assertEqual(sig.afd_messages(sei_unit(bytes([0xB5, 0x00, 0x31]) + b'GA94' + bytes([0x41, 0xFA])), 1), ([], 0))
        # Garbage and empty units never raise.
        self.assertEqual(sig.afd_messages(b'\x06', 1), ([], 0))
        self.assertEqual(sig.afd_messages(b'\x06\xff\xff\xff', 1), ([], 0))

    # Scenario: emulation-prevention bytes are removed before parsing, so a message after an escaped one is still found.
    def test_emulation_bytes_are_removed(self):
        # A user-data-unregistered message (type 5) whose bytes include 00 00 03 01 (escaped zeros), then the AFD message.
        other = bytes([5, 4, 0x00, 0x00, 0x03, 0x01, 0x07])
        unit = bytes([0x06]) + other + bytes([4, 9]) + afd_payload([0x41, 0xF9]) + b'\x80'
        self.assertEqual(sig._unescape(bytes([0, 0, 3, 1, 9])), bytes([0, 0, 1, 9]))
        self.assertEqual(sig.afd_messages(unit, 1), ([9], 0))


class Shapes(unittest.TestCase):
    """The crop an AFD code fixes, and the runs made from codes."""

    # Scenario: 16:9, 4:3 and 14:9 in common frames, with and without a sample aspect ratio.
    def test_afd_crop(self):
        self.assertEqual(sig._afd_crop(10, (1920, 1080), None), {'left': 0, 'top': 0, 'right': 0, 'bottom': 0})
        self.assertEqual(sig._afd_crop(9, (1920, 1080), None), {'left': 240, 'top': 0, 'right': 240, 'bottom': 0})
        self.assertEqual(sig._afd_crop(11, (1920, 1080), None), {'left': 120, 'top': 0, 'right': 120, 'bottom': 0})
        # 720x576 with a 16:9 pixel shape (16:11): the picture is 704 wide.
        self.assertEqual(sig._afd_crop(10, (720, 576), Fraction(16, 11)), {'left': 8, 'top': 0, 'right': 8, 'bottom': 0})
        # A 4:3 frame holding a 16:9 picture: bars above and below.
        self.assertEqual(sig._afd_crop(10, (1440, 1080), Fraction(1)), {'left': 0, 'top': 135, 'right': 0, 'bottom': 135})
        # Codes that fix no exact shape.
        for code in (0, 2, 3, 4, 8, 13, 14, 15):
            self.assertIsNone(sig._afd_crop(code, (1920, 1080), None))

    # Scenario: equal codes in a row make one run, a gap or another code ends it, code 8 and flag off make none, times follow the
    # presentation order even when pictures are stored out of order.
    def test_afd_runs(self):
        # Stored order of pictures with B-frames: presentation times in nanoseconds.
        times = [0, 120, 40, 80, 240, 160, 200, 360, 280, 320]
        codes = [(0, 10), (1, 10), (2, 10), (3, 10), (5, 4), (6, 4), (8, None), (9, 8)]
        runs = sig.afd_runs(codes, times, (1920, 1080), None, end_ns=400)
        self.assertEqual([(r['start'], r['end'], r['code']) for r in runs], [(0, 160, 10), (160, 240, 4)])
        self.assertIn('crop', runs[0])
        self.assertNotIn('crop', runs[1])
        for run in runs:
            self.assertEqual((run['source'], run['confirmed'], run['confidence']), ('afd', False, 100))
        # The runs are valid in the shared section.
        ds.make(1, (1920, 1080), runs)
        # A run that reaches the last picture ends at end_ns; without it the run is dropped, not guessed.
        last = sig.afd_runs([(7, 10)], times, (1920, 1080), None, end_ns=400)
        self.assertEqual((last[0]['start'], last[0]['end']), (360, 400))
        self.assertEqual(sig.afd_runs([(7, 10)], times, (1920, 1080), None), [])

    # Scenario: a run whose crop would leave less than half the picture keeps its code and has no crop.
    def test_afd_run_with_a_bad_box_has_no_crop(self):
        runs = sig.afd_runs([(0, 9)], [0, 40], (200, 1000), None, end_ns=80)
        self.assertEqual(len(runs), 1)
        self.assertNotIn('crop', runs[0])


class Level5Reports(unittest.TestCase):
    """The report dovi_tool writes is untrusted data."""

    # Scenario: a good report gives its non-zero ranges; zero areas make no range.
    def test_good_report(self):
        data = {'active_area': {'crop': True, 'presets': [{'id': 0, 'left': 0, 'right': 0, 'top': 96, 'bottom': 96},
                                                          {'id': 1, 'left': 0, 'right': 0, 'top': 0, 'bottom': 0}],
                                'edits': {'48-95': 1, '0-47': 0}}}
        ranges, count = sig._level5_ranges(data)
        self.assertEqual(ranges, [(0, 47, {'left': 0, 'top': 96, 'right': 0, 'bottom': 96})])
        self.assertEqual(count, 96)
        # All-zero everywhere: no range.
        data['active_area']['edits'] = {'all': 1}
        self.assertEqual(sig._level5_ranges(data)[0], [])
        # A bare "all" with a real area covers every picture, not picture 0 alone (#620): counted, and as runs over 5 pictures.
        data['active_area']['edits'] = {'all': 0}
        self.assertEqual(sig._level5_ranges(data, 96)[0], [(0, 95, {'left': 0, 'top': 96, 'right': 0, 'bottom': 96})])
        bare = sig._level5_ranges(data)[0]
        runs = sig.level5_runs(bare, [0, 40, 80, 120, 160], (1920, 1080), end_ns=200)
        self.assertEqual([(r['start'], r['end']) for r in runs], [(0, 200)])
        # A single picture and "all".
        data['active_area']['edits'] = {'3': 0}
        self.assertEqual(sig._level5_ranges(data)[0], [(3, 3, {'left': 0, 'top': 96, 'right': 0, 'bottom': 96})])

    # Scenario: hostile values are refused (not used), never raise anything but RuntimeError.
    def test_hostile_reports(self):
        def report(**changes):
            # A good report with edits.
            data = {'active_area': {'presets': [{'id': 0, 'left': 0, 'right': 0, 'top': 96, 'bottom': 96}], 'edits': {'0-9': 0}}}
            data['active_area'].update(changes)
            return data
        bad = [
            {'active_area': 'x'}, [], None, report(presets='x'), report(edits=[]),
            report(presets=[{'id': 0, 'left': 0, 'right': 0, 'top': -1, 'bottom': 0}]),
            report(presets=[{'id': 0, 'left': 0, 'right': 0, 'top': 1.5, 'bottom': 0}]),
            report(presets=[{'id': 0, 'left': 0, 'right': 0, 'top': 10 ** 9, 'bottom': 0}]),
            report(presets=[{'id': 0, 'left': 0, 'right': 0, 'top': True, 'bottom': 0}]),
            report(presets=[{'id': 0, 'left': 0, 'right': 0, 'top': 1}]),
            report(edits={'0-9': 7}), report(edits={'a-b': 0}), report(edits={'9-0': 0}), report(edits={'-5': 0}),
            report(edits={'0-99999999999': 0}),
        ]
        for case in bad:
            with self.subTest(case=str(case)[:60]):
                with self.assertRaises(RuntimeError):
                    sig._level5_ranges(case)

    # Scenario: a box larger than the picture, or leaving less than half, is left out of the runs with a note.
    def test_level5_runs_check_the_picture_rules(self):
        notes = []
        runs = sig.level5_runs([(0, 1, {'left': 0, 'top': 700, 'right': 0, 'bottom': 700}), (0, 1, {'left': 0, 'top': 100, 'right': 0, 'bottom': 100})],
                               [0, 40], (1920, 1080), 80, notes)
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]['crop']['top'], 100)
        self.assertEqual(len(notes), 1)

    # Scenario: dovi_tool counts pictures in SHOWN order, so with B-frames (times stored out of order) picture 0-1 are the two earliest.
    def test_level5_ranges_count_pictures_in_shown_order(self):
        box = {'left': 0, 'top': 100, 'right': 0, 'bottom': 100}
        stored = [0, 120_000_000, 40_000_000, 80_000_000]
        runs = sig.level5_runs([(0, 1, box)], stored, (1920, 1080), 160_000_000)
        self.assertEqual((runs[0]['start'], runs[0]['end']), (0, 80_000_000))


class Clap(unittest.TestCase):
    """The clean aperture box."""

    # Scenario: a centred aperture, an offset one, and unusable ones.
    def test_clap_box(self):
        import struct
        def box(*numbers):
            return struct.pack('>iiiiiiii', *numbers)
        # 1920x804 of 1920x1080, centred: 138 above and below.
        self.assertEqual(ours.clap_box(box(1920, 1, 804, 1, 0, 1, 0, 1), (1920, 1080)), {'left': 0, 'top': 138, 'right': 0, 'bottom': 138})
        # Half a pixel left over rounds the crop down.
        self.assertEqual(ours.clap_box(box(1919, 1, 804, 1, 0, 1, 0, 1), (1920, 1080))['left'], 0)
        # An offset moves the aperture.
        self.assertEqual(ours.clap_box(box(1920, 1, 800, 1, 0, 1, 10, 1), (1920, 1080)), {'left': 0, 'top': 150, 'right': 0, 'bottom': 130})
        # Zero denominator, no size, and a box outside the picture.
        self.assertIsNone(ours.clap_box(box(1920, 0, 804, 1, 0, 1, 0, 1), (1920, 1080)))
        self.assertIsNone(ours.clap_box(box(1920, 1, 804, 1, 0, 1, 0, 1), None))
        self.assertIsNone(ours.clap_box(box(1920, 1, 804, 1, 0, 1, 500, 1), (1920, 1080)))


class Wording(unittest.TestCase):
    """The words Properties shows."""

    # Scenario: each source gives its row in the words of the plan.
    def test_describe(self):
        runs = [{'start': 0, 'end': 4_000_000_000, 'crop': {'left': 0, 'top': 138, 'right': 0, 'bottom': 138}, 'source': 'mkv-pixelcrop', 'confirmed': False, 'confidence': 100},
                {'start': 0, 'end': 4_000_000_000, 'crop': {'left': 0, 'top': 138, 'right': 0, 'bottom': 138}, 'source': 'mp4-clap', 'confirmed': False, 'confidence': 100},
                {'start': 0, 'end': 5_712_000_000_000, 'crop': {'left': 0, 'top': 140, 'right': 0, 'bottom': 140}, 'source': 'dolby-vision-level5', 'confirmed': False, 'confidence': 100},
                {'start': 0, 'end': 7_200_000_000_000, 'code': 10, 'source': 'afd', 'confirmed': False, 'confidence': 100}]
        facts = sig.describe(runs, True, (1920, 1080))
        self.assertEqual(facts['video.crop_mkv'], '138 pixels cut above and below, whole film'.replace('whole film', 'from 0:00:00 to 0:00:04'))
        self.assertEqual(facts['video.crop_mp4'], 'shows 1920 by 804 of 1920 by 1080')
        self.assertEqual(facts['video.dolby_vision_level5'], '140 pixels above and below, from 0:00:00 to 1:35:12, on the sampled pictures')
        self.assertEqual(facts['video.afd'], '16:9 picture centred (code 10), from 0:00:00 to 2:00:00, on the sampled pictures')
        # A full read says whole film for the container crop.
        self.assertEqual(sig.describe(runs[:1], False)['video.crop_mkv'], '138 pixels cut above and below, whole film')

    # Scenario: _ns reads decimal seconds without floats and refuses anything odd.
    def test_ns(self):
        self.assertEqual(sig._ns('95.125000'), 95_125_000_000)
        self.assertEqual(sig._ns('0'), 0)
        for odd in ('N/A', '', '-1', '1e3', None, '1.2.3', '9' * 30):
            self.assertIsNone(sig._ns(odd), odd)


@unittest.skipUnless(HAVE_FFMPEG, 'FFmpeg and ffprobe are needed')
class Containers(unittest.TestCase):
    """container_signals on synthetic clips."""

    def setUp(self):
        # A fresh folder.
        self.folder = Path(tempfile.mkdtemp(prefix='display-sig-'))
        self.addCleanup(shutil.rmtree, self.folder, True)

    # Scenario: an MKV crop and an MP4 clean aperture each give one whole-film run; a plain file gives none.
    def test_mkv_and_mp4(self):
        mkv = fixtures.mkv_with_crop(self.folder)
        if mkv is None:
            self.skipTest('mkvmerge or libx264 is missing')
        runs, notes = sig.container_signals(mkv, probe(mkv))
        self.assertEqual((len(runs), notes), (1, []))
        self.assertEqual((runs[0]['source'], runs[0]['crop'], runs[0]['start']), ('mkv-pixelcrop', {'left': 0, 'top': 40, 'right': 0, 'bottom': 40}, 0))
        self.assertGreater(runs[0]['end'], 3_000_000_000)
        ds.make(1, (640, 360), runs)
        mp4 = fixtures.mp4_with_clap(self.folder)
        if mp4 is None:
            self.skipTest('this FFmpeg writes no clean aperture box')
        runs, notes = sig.container_signals(mp4, probe(mp4))
        self.assertEqual((runs[0]['source'], runs[0]['crop']), ('mp4-clap', {'left': 0, 'top': 40, 'right': 0, 'bottom': 40}))
        plain = fixtures.base_clip(self.folder)
        self.assertEqual(sig.container_signals(plain, probe(plain)), ([], []))

    # Scenario: a crop that leaves less than half the picture is a note, not a run.
    def test_a_crop_that_leaves_too_little_is_a_note(self):
        base = fixtures.base_clip(self.folder)
        if base is None or not fixtures.have(fixtures.MKVMERGE):
            self.skipTest('mkvmerge or libx264 is missing')
        path = self.folder / 'bad.mkv'
        subprocess.run([fixtures.MKVMERGE, '-q', '-o', str(path), '--cropping', '0:0,170,0,170', str(base)], check=True, capture_output=True)
        runs, notes = sig.container_signals(path, probe(path))
        self.assertEqual(runs, [])
        self.assertTrue(notes and 'less than half' in notes[0])


@unittest.skipUnless(HAVE_FFMPEG, 'FFmpeg and ffprobe are needed')
class Pictures(unittest.TestCase):
    """AFD and Dolby Vision Level 5 read from clips with B-frames."""

    def setUp(self):
        # A fresh folder.
        self.folder = Path(tempfile.mkdtemp(prefix='display-sig-'))
        self.addCleanup(shutil.rmtree, self.folder, True)

    # Scenario: AFD in the first half of an H.264 and of an HEVC clip is read back as one run over the first half, with the code and the
    # exact shape for code 9; the rest of the clip has none.
    def test_afd_in_both_codecs(self):
        for codec in ('h264', 'hevc'):
            with self.subTest(codec):
                path = fixtures.clip_with_afd(self.folder, codec, {i: fixtures.afd_sei(codec, 9) for i in range(50)})
                if path is None:
                    self.skipTest(f'no {codec} encoder')
                result = sig.read_signals(path, probe(path), TOOLS, 'full')
                runs = [r for r in result['runs'] if r['source'] == 'afd']
                self.assertEqual(len(runs), 1, result)
                self.assertEqual((runs[0]['code'], runs[0]['start']), (9, 0))
                # 50 pictures of 25 per second: the run ends near two seconds (B-frames move it by a picture or two).
                self.assertTrue(1_800_000_000 <= runs[0]['end'] <= 2_100_000_000, runs[0])
                self.assertEqual(runs[0]['crop'], {'left': 80, 'top': 0, 'right': 80, 'bottom': 0})
                self.assertFalse(result['sampled'])
                ds.make(1, (640, 360), result['runs'])

    # Scenario: a stream that already has access-unit delimiters (a transport stream, and anything made from one) is not counted twice:
    # 100 pictures, one AFD run over the first 60, in TS, MKV and MP4 alike; and a stream that starts at 3001 s is measured from 0.
    def test_streams_with_their_own_delimiters(self):
        codes = {i: fixtures.afd_sei('h264', 10) for i in range(60)}
        mp4 = fixtures.clip_with_afd(self.folder, 'h264', codes, name='six')
        if mp4 is None:
            self.skipTest('no h264 encoder')
        # 100 pictures in 4 seconds. The transport stream starts at 3001.32 s.
        ts = fixtures.copy_as(self.folder, mp4, '.ts', offset=3001.32, name='six-late')
        mkv = fixtures.copy_as(self.folder, ts, '.mkv', name='six-from-ts')
        back = fixtures.copy_as(self.folder, ts, '.mp4', name='six-from-ts')
        for path in (ts, mkv, back, mp4):
            with self.subTest(path.suffix):
                movie = probe(path)
                stream = sig._main_video(movie)
                entries, pictures, skipped = sig.afd_scan(path, stream, TOOLS)
                self.assertEqual((pictures, len(entries), skipped), (100, 60, 0))
                runs = [r for r in sig.read_signals(path, movie, TOOLS, 'full')['runs'] if r['source'] == 'afd']
                self.assertEqual(len(runs), 1, runs)
                # From the start of the file, not from 3001 seconds; 60 of 100 pictures at 25 a second end near 2.4 seconds.
                self.assertLess(runs[0]['start'], 200_000_000, runs[0])
                self.assertTrue(2_200_000_000 <= runs[0]['end'] <= 2_600_000_000, runs[0])
                times = sig.picture_times(path, stream, TOOLS)
                self.assertEqual(len(times), 100)
                self.assertLess(min(t for t in times if t is not None), 200_000_000)

    # Scenario: audio starts at 0 and the video track 0.92 s later (a television recording remuxed to MKV). Run starts and picture times are
    # measured from the start of the FILE, so the first picture is at 0.92 s and the run starts there, not at 0. Failing means every
    # saved run is pulled early by the gap.
    def test_times_are_from_the_start_of_the_file_when_audio_starts_first(self):
        codes = {i: fixtures.afd_sei('h264', 10) for i in range(60)}
        mp4 = fixtures.clip_with_afd(self.folder, 'h264', codes, name='late')
        if mp4 is None:
            self.skipTest('no h264 encoder')
        for suffix in ('.mkv', '.ts'):
            with self.subTest(suffix):
                path = fixtures.with_late_video(self.folder, mp4, suffix, 0.92, name='late-video')
                stream = sig._main_video(probe(path))
                # The true time of the first picture, read from the file itself (ffprobe, whole file timeline).
                shown = subprocess.run([TOOLS['ffprobe'], '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=start_time',
                                        '-of', 'csv=p=0', str(path)], capture_output=True, text=True).stdout.strip()
                audio = subprocess.run([TOOLS['ffprobe'], '-v', 'error', '-select_streams', 'a:0', '-show_entries', 'stream=start_time',
                                        '-of', 'csv=p=0', str(path)], capture_output=True, text=True).stdout.strip()
                # From the file's start: the video start minus the earliest start of the file (the audio's).
                expected = round((float(shown) - min(float(shown), float(audio))) * 1e9)
                self.assertGreater(expected, 700_000_000, (shown, audio))
                times = [t for t in sig.picture_times(path, stream, TOOLS) if t is not None]
                self.assertAlmostEqual(min(times), expected, delta=45_000_000)
                runs = [r for r in sig.read_signals(path, probe(path), TOOLS, 'full')['runs'] if r['source'] == 'afd']
                self.assertEqual(len(runs), 1, runs)
                self.assertAlmostEqual(runs[0]['start'], expected, delta=45_000_000)

    # Scenario: a malformed message is skipped and counted in a note, a changed code ends a run, and flag-off ends it too.
    def test_malformed_and_changing_messages(self):
        codes = {i: fixtures.afd_sei('h264', 10) for i in range(0, 20)}
        codes.update({i: fixtures.afd_sei('h264', 4) for i in range(20, 40)})
        codes[40] = fixtures.afd_sei('h264', 0, payload_override=bytes([0xB5, 0x00, 0x31]) + b'DTG1' + bytes([0x41]))
        path = fixtures.clip_with_afd(self.folder, 'h264', codes)
        if path is None:
            self.skipTest('no h264 encoder')
        result = sig.read_signals(path, probe(path), TOOLS, 'full')
        self.assertEqual([r['code'] for r in result['runs'] if r['source'] == 'afd'], [10, 4])
        self.assertTrue(any('malformed' in note for note in result['notes']), result['notes'])

    # Scenario: Dolby Vision Level 5 for the first half of an MKV is one run; without dovi_tool a plain note says so.
    def test_level5(self):
        path = fixtures.dolby_vision_clip(self.folder, top=40, bottom=40, split=50)
        if path is None:
            self.skipTest('libx265, mkvmerge or dovi_tool is missing')
        movie = probe(path)
        result = sig.read_signals(path, movie, dict(TOOLS, dovi_tool=fixtures.DOVI), 'full')
        runs = [r for r in result['runs'] if r['source'] == 'dolby-vision-level5']
        self.assertEqual(len(runs), 1, result)
        self.assertEqual((runs[0]['start'], runs[0]['crop']), (0, {'left': 0, 'top': 40, 'right': 0, 'bottom': 40}))
        self.assertTrue(1_800_000_000 <= runs[0]['end'] <= 2_100_000_000, runs[0])
        ds.make(1, (640, 360), result['runs'])
        # No dovi_tool anywhere: the note.
        with mock.patch.object(sig, 'find_dovi_tool', lambda tools: None):
            result = sig.read_signals(path, movie, TOOLS, 'full')
        self.assertEqual(result['notes'], ['Dolby Vision picture area not read: the dovi_tool program was not found.'])
        self.assertFalse([r for r in result['runs'] if r['source'] == 'dolby-vision-level5'])

    # Scenario: a long clip read in the sampled way finds a stretch inside a later window, says it was sampled, and stays quick.
    def test_sampled_windows(self):
        import time
        base = fixtures.base_clip(self.folder, 'libx264', seconds=100, name='long-base.mp4')
        if base is None:
            self.skipTest('no h264 encoder')
        shutil.copy(base, self.folder / 'base-libx264.mp4')
        path = fixtures.clip_with_afd(self.folder, 'h264', {i: fixtures.afd_sei('h264', 9) for i in range(1000, 1100)}, name='long')
        movie = probe(path)
        started = time.time()
        sampled = sig.read_signals(path, movie, TOOLS, 'sampled')
        took = time.time() - started
        self.assertTrue(sampled['sampled'])
        self.assertLess(took, 3, f'the sampled read took {took:.1f} seconds')
        self.assertEqual([(r['code'], r['start'] // 1_000_000_000) for r in sampled['runs']], [(9, 39)])
        started = time.time()
        full = sig.read_signals(path, movie, TOOLS, 'full')
        self.assertLess(time.time() - started, 10)
        self.assertFalse(full['sampled'])
        self.assertEqual([r['code'] for r in full['runs']], [9])

    # Scenario (#620): in a window that starts later, the AFD codes and the picture times cover the same pictures - checked against the
    # full read on a Matroska and a transport-stream copy of one H.264 clip with a different code on every picture.
    def test_window_codes_and_times_pair_up(self):
        base = fixtures.base_clip(self.folder, 'libx264', seconds=30, name='pair-base.mp4')
        if base is None:
            self.skipTest('no h264 encoder')
        shutil.copy(base, self.folder / 'base-libx264.mp4')
        mp4 = fixtures.clip_with_afd(self.folder, 'h264', {i: fixtures.afd_sei('h264', 2 + (i * 5) % 13) for i in range(750)}, name='pair')
        for suffix in ('.mkv', '.ts'):
            path = self.folder / f'pair{suffix}'
            subprocess.run([fixtures.FFMPEG, '-v', 'error', '-y', '-i', str(mp4), '-c', 'copy', str(path)], check=True)
            stream = probe(path)['streams'][0]
            whole_entries, _, _ = sig.afd_scan(path, stream, TOOLS)
            whole_codes = dict(whole_entries)
            whole_times = sig.picture_times(path, stream, TOOLS)
            for start in (5.0, 10.0):
                with self.subTest(suffix=suffix, start=start):
                    entries, pictures, _ = sig.afd_scan(path, stream, TOOLS, 100, start)
                    times = sig.picture_times(path, stream, TOOLS, 100, start)
                    self.assertEqual(len(times), pictures)
                    # Where the window begins in the whole file: the picture with the window's first time and code.
                    first = whole_times.index(times[0])
                    for number, code in entries:
                        self.assertEqual(whole_codes[first + number], code)
                        self.assertEqual(times[number], whole_times[first + number])


class _Worker:
    """A stand-in for the worker module: only `tool` is used."""

    # The tool paths.
    def tool(self, name):
        # The path.
        return {'ffmpeg': fixtures.FFMPEG, 'ffprobe': fixtures.FFPROBE}[name]


@unittest.skipUnless(HAVE_FFMPEG, 'FFmpeg and ffprobe are needed')
class PropertiesAndTheSetting(unittest.TestCase):
    """display_facts for Properties, and the Setting that copies signals into the output's .meedyameta file."""

    def setUp(self):
        # A fresh folder.
        self.folder = Path(tempfile.mkdtemp(prefix='display-prop-'))
        self.addCleanup(shutil.rmtree, self.folder, True)

    # Scenario: the rows for an MKV with a crop; and the black-bar row after a confirmed stretch is saved beside the file.
    def test_rows(self):
        path = fixtures.mkv_with_crop(self.folder)
        if path is None:
            self.skipTest('mkvmerge or libx264 is missing')
        movie = probe(path)
        rows = ours.display_facts(_Worker(), path, movie)
        facts = rows['streams'][str(movie['streams'][0]['index'])]
        self.assertEqual(facts['video.crop_mkv'], '40 pixels cut above and below, whole film')
        self.assertNotIn('video.display_notes', facts)
        run = {'start': 0, 'end': 1_000_000_000, 'crop': {'left': 0, 'top': 30, 'right': 0, 'bottom': 30}, 'source': 'detected', 'confirmed': True, 'confidence': 90}
        ds.save(path, [run], {'detected'}, TOOLS, movie)
        facts = ours.display_facts(_Worker(), path, movie)['streams']['0']
        self.assertEqual(facts['video.display_notes'], '1 confirmed stretch (0:00:00 to 0:00:01)')
        # A file with nothing to say gives no rows.
        plain = fixtures.base_clip(self.folder)
        self.assertEqual(ours.display_facts(_Worker(), plain, probe(plain)), {})
        # The rows are in the model's catalogue.
        import properties_model
        ids = {row[0] for row in properties_model.VIDEO_FACTS}
        for fact in ('video.crop_mkv', 'video.crop_mp4', 'video.afd', 'video.dolby_vision_level5', 'video.display_notes'):
            self.assertIn(fact, ids)

    def finish(self, source, output, setting):
        """Write the output's entry through a plan with the Setting `setting` ('1', '0' or None); returns the plan's sentence."""
        import meedyameta_sidecar
        # A plan the way the remux makes it.
        plan = meedyameta_sidecar.prepare(source, output.suffix, None, 'always', TOOLS)
        self.addCleanup(plan.close)
        # The Setting reaches the worker as an environment variable.
        env = {} if setting is None else {'MEEDYA_KEEP_DISPLAY_SIGNALS': setting}
        with mock.patch.dict(os.environ, env, clear=False):
            if setting is None:
                os.environ.pop('MEEDYA_KEEP_DISPLAY_SIGNALS', None)
            return plan.finish(output, lambda target: probe(target), TOOLS)

    # Scenario: with the Setting on, the output's signals are noted in its sidecar, naming their source; off, nothing is written; and a
    # confirmed stretch already there is kept when the signals are refreshed.
    def test_the_setting(self):
        source = fixtures.mkv_with_crop(self.folder)
        if source is None:
            self.skipTest('mkvmerge or libx264 is missing')
        import meedyameta_sidecar
        # Off (and unset): no section.
        for setting in (None, '0'):
            output = self.folder / f'off-{setting}.mkv'
            shutil.copy(source, output)
            self.finish(source, output, setting)
            self.assertIsNone(ds.existing_record(output, meedyameta_sidecar.identity_of(output, probe(output))))
        # On: the crop is noted.
        output = self.folder / 'on.mkv'
        shutil.copy(source, output)
        sentence = self.finish(source, output, '1')
        self.assertIn('picture-area signal', sentence)
        movie = probe(output)
        record = ds.existing_record(output, meedyameta_sidecar.identity_of(output, movie))
        self.assertEqual([(r['source'], r['confirmed']) for r in record['runs']], [('mkv-pixelcrop', False)])
        # A confirmed stretch added later survives a refresh of the signals.
        ds.save(output, [{'start': 0, 'end': 1_000_000_000, 'crop': {'left': 0, 'top': 30, 'right': 0, 'bottom': 30}, 'source': 'detected',
                          'confirmed': True, 'confidence': 90}], {'detected'}, TOOLS, movie)
        self.finish(source, output, '1')
        record = ds.existing_record(output, meedyameta_sidecar.identity_of(output, movie))
        self.assertEqual(sorted(r['source'] for r in record['runs']), ['detected', 'mkv-pixelcrop'])

    # Scenario (#620): an IndexError or AttributeError from the signal read, or a MetaRefused from the writer, after the media file is saved
    # becomes a plain sentence in the log; Plan.finish never raises.
    def test_finish_never_raises_for_unexpected_errors(self):
        source = fixtures.mkv_with_crop(self.folder)
        if source is None:
            self.skipTest('mkvmerge or libx264 is missing')
        import meedyameta
        for error in (IndexError('x'), AttributeError('x'), meedyameta.MetaRefused('bad-json')):
            output = self.folder / f'boom-{type(error).__name__}.mkv'
            shutil.copy(source, output)
            with mock.patch.object(ds, 'existing_record', side_effect=error), mock.patch.object(ds.display_signals if hasattr(ds, 'display_signals') else __import__('display_signals'), 'read_signals', side_effect=error):
                sentence = self.finish(source, output, '1')
            with self.subTest(error=type(error).__name__):
                self.assertIn('Picture-area signals could not be noted', sentence)
        # The black-bar carry too.
        import meedyameta_sidecar
        output = self.folder / 'boom-carry.mkv'
        shutil.copy(source, output)
        plan = meedyameta_sidecar.prepare(source, output.suffix, None, 'always', TOOLS)
        self.addCleanup(plan.close)
        plan.display = {'version': 1, 'runs': []}
        with mock.patch.object(ds, 'stored_size', side_effect=AttributeError('x')):
            sentence = plan.finish(output, lambda target: probe(target), TOOLS)
        self.assertTrue(sentence)


if __name__ == '__main__':
    unittest.main()
