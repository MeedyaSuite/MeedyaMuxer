# Exercise the lossless re-compression of the pictures before a keyframe.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Tests for the lossless run. The media tests need FFmpeg with x265 and are skipped without it."""
from fractions import Fraction
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import exact_starts as rules
import lossless
import picture_shapes
import remux_helper as worker

FFMPEG, FFPROBE = shutil.which('ffmpeg'), shutil.which('ffprobe')
X265 = bool(FFMPEG) and ' libx265 ' in subprocess.run([FFMPEG, '-hide_banner', '-encoders'], capture_output=True,
                                                     text=True).stdout


class ParsingTests(unittest.TestCase):
    def test_both_packet_layouts_give_the_same_units(self):
        unit = bytes([39 << 1, 1, 137, 1, 7, 0x80])
        self.assertEqual(lossless.nal_units(len(unit).to_bytes(4, 'big') + unit), [unit])
        self.assertEqual(lossless.nal_units(b'\x00\x00\x00\x01' + unit), [unit])

    def test_a_length_that_looks_like_a_start_code_is_read_as_a_length(self):
        unit = bytes([1 << 1, 1]) + bytes([7]) * 300
        self.assertEqual(lossless.nal_units(len(unit).to_bytes(4, 'big') + unit), [unit])

    def test_per_picture_data_is_named_and_old_timing_hints_are_not(self):
        timing = bytes([39 << 1, 1, 1, 1, 7, 0x80])
        light = bytes([39 << 1, 1, 144, 1, 7, 0x80])
        dolby = bytes([62 << 1, 1, 0])
        self.assertEqual(lossless.carried_data([timing]), set())
        # Messages and Dolby Vision per-picture units (type 62) are copied (P12, D-077); only a second layer (63) is not.
        self.assertEqual(lossless.carried_data([light, dolby]), set())
        self.assertEqual(lossless.carried_data([bytes([63 << 1, 1, 0])]), {'Dolby Vision data'})
        self.assertEqual(lossless.lasting_data([timing, light]), {'HDR light levels (message type 144)'})
        # A second layer, such as the other eye of spatial video, and a unit of no known kind are lost too.
        self.assertEqual(lossless.carried_data([bytes([1 << 1, 9, 0]), bytes([48 << 1, 1, 0])]),
                         {'a second video layer', 'data of an unknown kind (unit type 48)'})


@unittest.skipUnless(X265 and FFPROBE, 'FFmpeg with x265 is not installed')
class RunTests(unittest.TestCase):
    def source(self, folder, name, pixels='yuv420p', extra=''):
        path = Path(folder, name)
        subprocess.run([FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=25:d=4', '-c:v',
                        'libx265', '-x265-params', f'log-level=none:keyint=25:min-keyint=25:scenecut=0:bframes=3:'
                        f'open-gop=1{extra}', '-pix_fmt', pixels, str(path)], check=True, capture_output=True)
        return path

    def encode(self, folder, source, frame_number):
        movie = worker.probe(source)
        video = movie['streams'][0]
        packets = worker.read_clip_packets(source)
        start = Fraction(frame_number - 1, 25)
        choice = rules.choose_start_method(video, '.mkv', packets[0], start, None)
        self.assertEqual(choice['method'], 'recompress')
        plan = worker.plan_exact_start(packets, 0, start, None, set(), choice)
        work = Path(folder, f'work-{source.name}')
        work.mkdir()
        run = lossless.encode_lossless_run(FFMPEG, FFPROBE, worker.probe, source, video, plan, work, Fraction(1, 25),
                                           Fraction((frame_number - 1) // 25) + min(p['pts'] for p in packets[0]))
        return plan, run

    def frames(self, path):
        output = subprocess.run([FFMPEG, '-v', 'error', '-i', str(path), '-f', 'framemd5', '-'],
                                capture_output=True, text=True, check=True).stdout
        return [digest for _, digest in lossless.picture_hashes(output)]

    def test_runs_are_identical_from_several_containers(self):
        with tempfile.TemporaryDirectory() as folder:
            for name, pixels in (('a.mkv', 'yuv420p'), ('b.mp4', 'yuv420p10le'), ('c.ts', 'yuv420p')):
                source = self.source(folder, name, pixels)
                plan, run = self.encode(folder, source, 33)
                expected = self.frames(source)[32:32 + len(plan['recompress'])]
                self.assertEqual(self.frames(run), expected, name)
                self.assertGreater(len(expected), 0)

    def test_the_run_states_exactly_the_pixel_shape_the_video_states(self):  # #215 point 3
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, 'sar.mkv')
            subprocess.run([FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=25:d=4', '-vf',
                            'setsar=64/45', '-c:v', 'libx265', '-x265-params', 'log-level=none:keyint=25:min-keyint=25:'
                            'scenecut=0:bframes=3:open-gop=1', '-pix_fmt', 'yuv420p', str(Path(folder, 'a.mkv'))],
                           check=True, capture_output=True)
            # The container is made to say 1:1 while the video keeps stating 64:45.
            subprocess.run([FFMPEG, '-v', 'error', '-y', '-i', str(Path(folder, 'a.mkv')), '-c', 'copy', '-aspect',
                            '16:9', str(path)], check=True, capture_output=True)
            self.assertNotEqual(worker.probe(path)['streams'][0]['sample_aspect_ratio'], '64:45')
            plan, run = self.encode(folder, path, 33)
            stated = subprocess.run([FFPROBE, '-v', 'error', '-select_streams', 'v:0', '-show_entries',
                                     'stream=sample_aspect_ratio', '-of', 'csv=p=0', str(run)], capture_output=True,
                                    text=True).stdout.strip().strip(',')
            self.assertEqual(stated, '64:45')

    def test_a_different_picture_is_caught(self):
        with tempfile.TemporaryDirectory() as folder:
            source = self.source(folder, 'd.mkv')
            original = lossless.reference_hashes
            lossless.reference_hashes = lambda *a: ['0' * 32] * len(a[4])
            try:
                with self.assertRaisesRegex(ValueError, 'not identical'):
                    self.encode(folder, source, 33)
            finally:
                lossless.reference_hashes = original


# Every kind of statement a source can make about its pixel shape: (name, x265 option, what the headers then say).
STATEMENTS = (
    ('nothing', '', (0, 0, 0)),
    ('table entry 1', ':sar=1', (1, 0, 0)),
    ('table entry 13, 160:99', ':sar=13', (13, 0, 0)),
    ('table entry 14, 4:3', ':sar=14', (14, 0, 0)),
    ('pair 64:45', ':sar=64\\:45', (255, 64, 45)),
    ('pair 118:81', ':sar=118\\:81', (255, 118, 81)),
    ('pair 128:90, not reduced', ':sar=128\\:90', (255, 128, 90)),
    ('pair 4:3 written as a pair', ':sar=04\\:3', (255, 4, 3)),
    ('pair 34364:34627', ':sar=34364\\:34627', (255, 34364, 34627)),
    ('pair 5760:4739', ':sar=5760\\:4739', (255, 5760, 4739)),
)


class StatementTests(unittest.TestCase):
    def test_what_the_encoder_is_told(self):
        self.assertEqual(lossless.x265_aspect((0, 0, 0)), '')
        self.assertEqual(lossless.x265_aspect((13, 0, 0)), 'sar=13')
        self.assertEqual(lossless.x265_aspect((255, 4, 3)), 'sar=04\\:3')
        self.assertEqual(lossless.x265_aspect((255, 34364, 34627)), 'sar=34364\\:34627')
        for statement in ((255, 0, 1), (255, 1, 0), (17, 0, 0), (254, 4, 3)):
            with self.assertRaisesRegex(ValueError, 'cannot be written'):
                lossless.x265_aspect(statement)


@unittest.skipUnless(X265 and FFPROBE, 'FFmpeg with x265 is not installed')
class PixelShapeTests(unittest.TestCase):  # #309, D-144
    encode = RunTests.encode

    def stated(self, folder, name, option, container=None):
        # setsar=0: FFmpeg passes no shape of its own, so the headers state only what the option says.
        path = Path(folder, f'{name}-raw.mkv')
        subprocess.run([FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=25:d=4', '-vf',
                        'setsar=0', '-c:v', 'libx265', '-x265-params', 'log-level=none:keyint=25:min-keyint=25:'
                        f'scenecut=0:bframes=3:open-gop=1{option}', '-pix_fmt', 'yuv420p', str(path)], check=True,
                       capture_output=True)
        if not container:
            return path
        shaped = Path(folder, f'{name}.mkv')
        subprocess.run([FFMPEG, '-v', 'error', '-y', '-i', str(path), '-c', 'copy', '-aspect', container, str(shaped)],
                       check=True, capture_output=True)
        return shaped

    def test_every_statement_is_written_again_exactly(self):
        for number, (name, option, statement) in enumerate(STATEMENTS):
            with self.subTest(name), tempfile.TemporaryDirectory() as folder:
                source = self.stated(folder, f's{number}', option)
                self.assertEqual(set(lossless.aspect_signals(FFMPEG, source, 0)), {statement})
                plan, run = self.encode(folder, source, 33)
                self.assertEqual(set(lossless.aspect_signals(FFMPEG, run, 0)), {statement})

    def test_the_containers_value_does_not_leak_into_the_new_pictures(self):
        for name, option, statement in (STATEMENTS[0], STATEMENTS[5]):
            with self.subTest(name), tempfile.TemporaryDirectory() as folder:
                source = self.stated(folder, 'leak', option, container='16:9')
                self.assertNotEqual(worker.probe(source)['streams'][0].get('sample_aspect_ratio'),
                                    f'{statement[1]}:{statement[2]}')
                plan, run = self.encode(folder, source, 33)
                self.assertEqual(set(lossless.aspect_signals(FFMPEG, run, 0)), {statement})

    def test_another_statement_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            source = self.stated(folder, 'control', ':sar=118\\:81')
            with patch.object(lossless, 'x265_aspect', lambda statement: 'sar=1'):
                with self.assertRaisesRegex(ValueError, 'differ in sample aspect ratio'):
                    self.encode(folder, source, 33)

    def test_only_the_keyframes_headers_are_read_for_the_shape(self):
        with tempfile.TemporaryDirectory() as folder:
            source = self.stated(folder, 'quick', ':sar=118\\:81')
            with patch.object(picture_shapes, 'runs_of', side_effect=AssertionError('the whole file was read')):
                self.encode(folder, source, 33)

    def test_the_check_predicts_what_cannot_be_written_and_asks(self):
        with tempfile.TemporaryDirectory() as folder:
            source = self.stated(folder, 'reserved', ':sar=1')
            movie = worker.probe(source)
            video = movie['streams'][0]
            packets = worker.read_clip_packets(source)[0]
            choice = rules.choose_start_method(video, '.mkv', packets, Fraction(32, 25), None)
            self.assertEqual(worker.recompression_forecast(source, video, packets, choice, 0)['method'], 'recompress')
            with patch.object(lossless, 'aspect_signals', return_value=[(200, 0, 0)]):
                changed = worker.recompression_forecast(source, video, packets, choice, 0)
            self.assertEqual((changed['method'], changed['ask']), ('keyframe', True))
            self.assertIn('a pixel shape statement the encoder cannot write', changed['message'])
            self.assertEqual(lossless.unwritable_setup(FFMPEG, source, 0, packets[0]['pts'], Fraction(0),
                                                       Fraction(1, 25), 'yuv444p16le'),
                             {'a pixel format the lossless encoder cannot write'})


class FailureWordsTests(unittest.TestCase):
    def test_a_failed_start_says_so_and_how_much_repeats(self):
        choice = {'wanted': 40, 'first_key': 12, 'method': 'recompress'}
        notice = worker.exact_start_notice(1, Path('b.mkv'), choice, 'The re-compressed pictures differ.')
        for words in ('checked and FAILED', 'starts 28 frame(s) early', 'play twice'):
            self.assertIn(words, notice)
        self.assertNotIn('play twice', worker.exact_start_notice(0, Path('a.mkv'), choice, 'x'))
        summary = worker.failed_starts_summary(['copy', 'recompress'], ['copy', 'keyframe'], [None, choice])
        for words in ('WARNING', 'FAILED', 'clip 2 starts 28 frame(s) early', 'repeat'):
            self.assertIn(words, summary)
        self.assertIsNone(worker.failed_starts_summary(['recompress'], ['recompress'], [choice]))


if __name__ == '__main__':
    unittest.main()
