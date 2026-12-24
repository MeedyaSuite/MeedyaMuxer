# End to end: HDR10+ and Dolby Vision 8.1 made by measuring the pictures, on small real clips, in MP4 and MKV.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""What these tests prove, in plain words.

A small two-scene HDR10 clip (a detailed scene, then a flat grey one) is converted by the real worker with the real FFmpeg,
dovi_tool, hdr10plus_tool and the C measuring program (all needed; skipped when absent):
- HDR10 to HDR10+: every picture gets a message; the decoded pictures are identical to the source; hdr10plus_tool reads back two
  scenes with the right brightness; the Run Log says the numbers were measured by MeedyaMuxer.
- HDR10 without MaxCLL/MaxFALL to Dolby Vision 8.1 from measured data (refused by the instant route): the Level 1 numbers differ
  between the two scenes and the flat scene's numbers are the flat colour's.
- Both together, in one job.
- Dolby Vision 8.1 plus HDR10+ (scene changes taken from the 8.1 data when it has them), and profile 7 changed to 8.1 plus HDR10+.
- Stopping part way ends both programs and leaves no output."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import hdr_measure
import hdr_metadata as hdr
import job_control
import media_fixtures as media
import remux_helper as worker
from test_dv81_worker import FIXTURES, unit
from test_hdr_metadata import nal
from test_hdr_worker import first_video, picture_hash

REAL_DOVI = '/opt/homebrew/bin/dovi_tool'
REAL_PLUS = '/opt/homebrew/bin/hdr10plus_tool'
READY = bool(media.FFMPEG and media.has_encoder('libx265') and os.path.exists(REAL_DOVI) and os.path.exists(REAL_PLUS)
             and os.path.exists('/usr/bin/xcrun'))

MASTERING = 'master-display=G(13250,34500)B(7500,3000)R(34000,16000)WP(15635,16450)L(10000000,1)'


# A 4 second 320x180 HDR10 clip at 24 fps with B-frames: 2 seconds of detailed picture, then 2 seconds of flat grey (code about 3200 of 4095).
# `light` adds MaxCLL and MaxFALL. Output: the MP4 path.
def make_clip(folder, name='hdr10.mp4', light=True):
    path = Path(folder) / name
    params = 'log-level=none:keyint=24:bframes=3:' + MASTERING + (':max-cll=1000,400' if light else '')
    media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=24:d=2',
              '-f', 'lavfi', '-i', 'color=c=0xC8C8C8:s=320x180:r=24:d=2', '-filter_complex',
              '[0:v][1:v]concat=n=2:v=1:a=0,format=yuv420p10le,setparams=color_primaries=bt2020:color_trc=smpte2084:colorspace=bt2020nc:range=tv',
              '-c:v', 'libx265', '-tag:v', 'hvc1', '-x265-params', params, path)
    return path


# The raw HEVC stream of a file's first video (what the HDR tools read).
def raw_hevc(path, folder):
    out = Path(folder) / (Path(path).stem + '.hevc')
    media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', path, '-map', '0:v:0', '-c:v', 'copy', '-bsf:v', 'hevc_mp4toannexb', '-f', 'hevc', out)
    return out


# What hdr10plus_tool reads from a file: the SceneInfo list (one entry per picture, display order).
def plus_entries(path, folder):
    out = Path(folder) / (Path(path).stem + '.plus.json')
    media.run(REAL_PLUS, 'extract', '-i', raw_hevc(path, folder), '-o', out)
    return json.loads(out.read_text())['SceneInfo']


# The Dolby Vision Level 1 values dovi_tool reads from a file, one (min, max, avg) per picture in display order.
def level_one(path, folder):
    rpu, export = Path(folder) / (Path(path).stem + '.rpu'), Path(folder) / (Path(path).stem + '.all.json')
    media.run(REAL_DOVI, 'extract-rpu', '-i', raw_hevc(path, folder), '-o', rpu)
    media.run(REAL_DOVI, 'export', '-i', rpu, '-d', f'all={export}')
    values = []
    for entry in json.loads(export.read_text()):
        data = entry['vdr_dm_data']
        # Level 1 sits in the CM v2.9 block list (and again in the v4.0 one).
        blocks = data['cmv29_metadata']['ext_metadata_blocks'] + data['cmv40_metadata']['ext_metadata_blocks']
        block = next(b['Level1'] for b in blocks if 'Level1' in b)
        values.append((block['min_pq'], block['max_pq'], block['avg_pq']))
    return values


@unittest.skipUnless(READY, 'FFmpeg with x265, dovi_tool, hdr10plus_tool and Apple clang are needed')
class MeasuredWorker(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = tempfile.TemporaryDirectory()
        cls.addClassCleanup(scratch.cleanup)
        cls.scratch = Path(scratch.name)
        cls.source = make_clip(cls.scratch)
        cls.no_light = make_clip(cls.scratch, 'nolight.mp4', light=False)

    def setUp(self):
        self.out = Path(tempfile.mkdtemp(dir=self.scratch))
        self.lines = []

    # Run the worker on `source` with one conversion on video track 0.
    def convert(self, source, name, **choice):
        output = self.out / name
        with mock.patch.dict(os.environ, {'MEEDYA_DOVI_TOOL': REAL_DOVI, 'MEEDYA_HDR10PLUS_TOOL': REAL_PLUS}):
            worker.remux(source, output, self.lines.append, hdr_conversions={0: hdr.normalize_ops(choice)})
        return output

    # Two scenes: the numbers of the first picture and of the last differ, and each scene's numbers are shared by its pictures.
    def check_two_scenes(self, entries):
        self.assertEqual(len(entries), 96)
        first, last = entries[0]['LuminanceParameters'], entries[-1]['LuminanceParameters']
        self.assertNotEqual(first, last)
        self.assertEqual([e['SceneId'] for e in entries], [0] * 48 + [1] * 48)
        # The flat grey scene: every percentile, the average and the maximum are the grey (about 1000 units of 0.1 nit... within a few percent).
        flat = last['MaxScl'][0]
        self.assertEqual(last['MaxScl'], [flat] * 3)
        values = last['LuminanceDistributions']['DistributionValues']
        self.assertEqual((values[1], values[2]), (0, 255))
        for number in values[:1] + values[3:]:
            self.assertLessEqual(abs(number - flat), flat * 0.1 + 5)
        self.assertLessEqual(abs(last['AverageRGB'] - flat), flat * 0.1 + 5)

    # Scenario: HDR10 to HDR10+ in MP4 and MKV. The decoded pictures are identical, hdr10plus_tool reads two scenes, the Run Log says
    # who measured, and the Dolby Vision data is not touched (none is added).
    def test_hdr10_to_hdr10plus(self):
        wanted = picture_hash(self.source)
        for extension in ('mp4', 'mkv'):
            with self.subTest(extension=extension):
                output = self.convert(self.source, f'plus.{extension}', add_hdr10plus=True)
                self.assertEqual(picture_hash(output), wanted)
                self.check_two_scenes(plus_entries(output, self.out))
                self.assertIsNone(worker.dovi_side_data(first_video(output)))
        text = '\n'.join(self.lines)
        self.assertIn('Measured by MeedyaMuxer, not the film-maker', text)
        self.assertIn('96 pictures in 2 scenes', text)
        self.assertIn('found by comparing the pictures', text)
        # The Run Log's "HDR conversions" line names the change.
        self.assertIn('HDR10+ from measured scenes', text)

    # Scenario: an HDR10 file with no MaxCLL/MaxFALL: the instant route is refused, the measured route works, and the two scenes have
    # their own Level 1 numbers (the flat scene's are its colour).
    def test_hdr10_without_light_levels_to_dolby_vision_81(self):
        with self.assertRaises((ValueError, RuntimeError)):
            self.convert(self.no_light, 'refused.mp4', generate_dolby_vision='hdr10')
        for extension in ('mp4', 'mkv'):
            with self.subTest(extension=extension):
                output = self.convert(self.no_light, f'dv.{extension}', generate_dolby_vision='measured')
                self.assertEqual(picture_hash(output), picture_hash(self.no_light))
                record = worker.dovi_side_data(first_video(output))
                self.assertEqual((record['dv_profile'], record['dv_bl_signal_compatibility_id']), (8, 1))
                shots = level_one(output, self.out)
                self.assertEqual(len(shots), 96)
                self.assertEqual(len(set(shots[:48])), 1)
                self.assertEqual(len(set(shots[48:])), 1)
                low, high, average = shots[-1]
                # Flat light grey (about code 3200): maximum and average are that colour. dovi_tool keeps Level 1's minimum at 12 or
                # below, whatever is given, so the minimum is 12.
                self.assertTrue(3050 <= high <= 3350 and abs(average - high) <= 8 and low == 12, shots[-1])
                # The detailed scene reaches the top of the scale, and its numbers differ.
                self.assertGreater(shots[0][1], high)
                self.assertNotEqual(shots[0], shots[-1])

    # Scenario: both in one job: Dolby Vision 8.1 and HDR10+ from one measurement. The picture is identical; the measuring is run once.
    def test_both_together(self):
        with mock.patch.object(hdr_measure, 'measure', wraps=hdr_measure.measure) as measuring:
            output = self.convert(self.no_light, 'both.mp4', generate_dolby_vision='measured', add_hdr10plus=True)
        self.assertEqual(measuring.call_count, 1)
        self.assertEqual(picture_hash(output), picture_hash(self.no_light))
        self.check_two_scenes(plus_entries(output, self.out))
        record = worker.dovi_side_data(first_video(output))
        self.assertEqual((record['dv_profile'], record['dv_bl_signal_compatibility_id']), (8, 1))
        self.assertEqual(len(level_one(output, self.out)), 96)

    # Scenario: Dolby Vision 8.1 that has two scenes gets HDR10+, taking its scene changes from the 8.1 data; a single-scene 8.1 file
    # gets them by comparing pictures. The Dolby Vision data is carried over unchanged.
    def test_dolby_vision_81_gets_hdr10plus(self):
        measured_dv = self.convert(self.no_light, 'm81.mp4', generate_dolby_vision='measured')
        before = level_one(measured_dv, self.out)
        self.lines.clear()
        output = self.convert(measured_dv, 'm81-plus.mkv', add_hdr10plus=True)
        self.assertIn('taken from the Dolby Vision data already in the file', '\n'.join(self.lines))
        self.check_two_scenes(plus_entries(output, self.out))
        self.assertEqual(level_one(output, self.out), before)
        record = worker.dovi_side_data(first_video(output))
        self.assertEqual((record['dv_profile'], record['dv_bl_signal_compatibility_id']), (8, 1))
        # The instant route makes one scene: the cuts are then found by comparing the pictures.
        instant = self.convert(self.source, 'i81.mp4', generate_dolby_vision='hdr10')
        self.lines.clear()
        output = self.convert(instant, 'i81-plus.mp4', add_hdr10plus=True)
        self.assertIn('found by comparing the pictures', '\n'.join(self.lines))
        self.check_two_scenes(plus_entries(output, self.out))

    # Scenario: Dolby Vision profile 7 changed to 8.1 and given HDR10+ in one job; HDR10+ without the change is refused.
    def test_profile_7_to_81_with_hdr10plus(self):
        plain = self.out / 'p7.mp4'
        layout = hdr.read_video_track(self.source)
        size = layout['length_size']
        rpu, layer = unit('mel_orig.bin'), nal(63, b'\x01\x02\x03\x04')
        hdr.rewrite_mp4_samples(self.source, plain, lambda k, sample: hdr.join_nals(hdr.split_nals(sample, size) + [rpu, layer], size),
                                hdr.dovi_record(7, 5, 6, rpu=True, el=True, bl=True))
        with self.assertRaises((ValueError, RuntimeError)):
            self.convert(plain, 'refused7.mp4', add_hdr10plus=True)
        self.assertFalse((self.out / 'refused7.mp4').exists())
        output = self.convert(plain, 'p7-81-plus.mp4', add_hdr10plus=True, convert_dolby_vision_81=True)
        record = worker.dovi_side_data(first_video(output))
        self.assertEqual((record['dv_profile'], record['dv_bl_signal_compatibility_id'], record['el_present_flag']), (8, 1, 0))
        self.check_two_scenes(plus_entries(output, self.out))

    # Scenario: HDR10+ asked for twice (the file already has it), on an SDR file, or together with a removal is refused up front.
    def test_refusals(self):
        with_plus = self.convert(self.source, 'has-plus.mp4', add_hdr10plus=True)
        for source, choice in ((with_plus, {'add_hdr10plus': True}), (self.source, {'add_hdr10plus': True, 'strip_hdr10plus': True}),
                               (with_plus, {'generate_dolby_vision': 'measured'})):
            with self.subTest(choice=choice):
                with self.assertRaises((ValueError, RuntimeError)):
                    self.convert(source, 'refused.mp4', **choice)
                self.assertFalse((self.out / 'refused.mp4').exists())

    # Scenario: when Apple's hardware decoder fails the measuring is done again in software, says so, and the numbers are the same.
    def test_software_decoding_is_the_fallback(self):
        program = hdr_measure.compile_helper(Path(worker.__file__).with_name('hdr_measure.c'), self.out / 'hdr_measure')
        real = hdr_measure._pass

        def hardware_fails(helper, ffmpeg, source, width, height, limited, cuts_file, hardware, count, on_progress):
            if hardware:
                raise RuntimeError('no hardware here')
            return real(helper, ffmpeg, source, width, height, limited, cuts_file, hardware, count, on_progress)

        lines = []
        with mock.patch.object(hdr_measure, '_pass', hardware_fails):
            found = hdr_measure.measure(program, media.FFMPEG, self.source, 320, 180, 96, folder=self.out, report=lines.append)
        self.assertEqual(found['decode'], 'software')
        self.assertTrue(lines and 'software decoding' in lines[0], lines)
        normal = hdr_measure.measure(program, media.FFMPEG, self.source, 320, 180, 96, folder=self.out)
        self.assertEqual(found['stats'], normal['stats'])
        self.assertEqual(len(found['scenes']), 2)

    # Scenario: a wrong picture count (a decoder that drops pictures) is an error, not a silent shift of every scene.
    def test_a_wrong_picture_count_is_refused(self):
        program = hdr_measure.compile_helper(Path(worker.__file__).with_name('hdr_measure.c'), self.out / 'hdr_measure')
        with self.assertRaises(RuntimeError) as caught:
            hdr_measure.measure(program, media.FFMPEG, self.source, 320, 180, 95, folder=self.out)
        self.assertIn('96 pictures', str(caught.exception))

    # Scenario: no measuring program (it cannot be built): a plain refusal, nothing saved, no working folder left.
    def test_no_helper_means_a_plain_refusal(self):
        output = self.out / 'nohelper.mp4'
        with mock.patch.object(hdr_measure, 'compile_helper', side_effect=OSError('no compiler')):
            with self.assertRaises(RuntimeError) as caught:
                self.convert(self.source, 'nohelper.mp4', add_hdr10plus=True)
        self.assertIn('could not be built', str(caught.exception))
        self.assertFalse(output.exists())

    # Scenario: progress rises steadily, the measuring covers about 70 percent, and the stage ends at 1.
    def test_progress_runs_steadily_with_measuring_taking_most_of_it(self):
        movie = worker.probe(self.source)
        stream = next(s for s in movie['streams'] if s['codec_type'] == 'video')
        analysis = worker.analyze_movie_hdr(self.source, movie)[stream['index']]
        values, lines = [], []
        tools = {'dovi_tool': REAL_DOVI, 'hdr10plus_tool': REAL_PLUS}
        worker.stage_hdr_video(self.source, stream, analysis, hdr.normalize_ops({'add_hdr10plus': True}), self.out / 'stage', tools,
                               lines.append, values.append)
        self.assertEqual(values, sorted(values))
        self.assertEqual(values[-1], 1.0)
        # Measuring ran from 0.25 to 0.70 and the rewrite from 0.72 to 0.90.
        self.assertTrue(any(0.25 < v < 0.70 for v in values) or 0.70 in values)
        self.assertIn(0.70, values)
        self.assertTrue(any(abs(v - 0.90) < 1e-9 for v in values))

    # Scenario: stopping while the pictures are being measured ends FFmpeg and the measuring program, and nothing is saved.
    def test_stop_ends_both_programs(self):
        program = hdr_measure.compile_helper(Path(worker.__file__).with_name('hdr_measure.c'), self.out / 'hdr_measure')
        started = []
        real = subprocess.Popen

        def recording(*arguments, **keywords):
            process = real(*arguments, **keywords)
            started.append(process)
            return process

        def stop_at_once(value):
            raise job_control.Cancelled()

        with mock.patch.object(hdr_measure.subprocess, 'Popen', recording):
            with self.assertRaises(job_control.Cancelled):
                # A long enough video for progress to arrive before the end: the clip repeated.
                hdr_measure.measure(program, media.FFMPEG, self.source, 320, 180, 96, folder=self.out, on_progress=stop_at_once)
        self.assertEqual(len(started), 2)
        self.assertTrue(all(process.poll() is not None for process in started))
        # And through the whole job: stop from the progress callback.
        output = self.out / 'stopped.mp4'
        calls = []

        def stopping_report(line):
            calls.append(line)
            if 'Measuring the brightness' in line:
                raise job_control.Cancelled()

        with mock.patch.dict(os.environ, {'MEEDYA_DOVI_TOOL': REAL_DOVI, 'MEEDYA_HDR10PLUS_TOOL': REAL_PLUS}):
            with self.assertRaises(job_control.Cancelled):
                worker.remux(self.source, output, stopping_report, hdr_conversions={0: hdr.normalize_ops({'add_hdr10plus': True})})
        self.assertFalse(output.exists())
        self.assertEqual([p.name for p in self.scratch.iterdir() if p.name.startswith('.meedya-')], [])


if __name__ == '__main__':
    unittest.main()
