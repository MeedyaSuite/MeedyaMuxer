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

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import exact_starts as rules
import lossless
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

    def test_the_run_keeps_the_pixel_shape_the_video_states_not_the_containers(self):  # #215 point 3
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


if __name__ == '__main__':
    unittest.main()
