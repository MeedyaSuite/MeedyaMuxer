# Joining clips of different picture shapes into MP4 and MOV (P38, E.1 step 14, D-049, D-087).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Real FFmpeg and MKVToolNix runs on generated clips. Apple's reader is asked when swiftc is there."""
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import broadcast_fixtures as fixtures
import library_metadata as library
import picture_shapes
import remux_helper as worker
from test_picture_shapes import CHECKER, SWIFTC, packet_count, video_table

FFMPEG = shutil.which('ffmpeg') and shutil.which('ffprobe') and shutil.which('mkvmerge')


def make_clip(path, aspect, codec):
    video = ('-c:v', 'mpeg2video', '-b:v', '2M', '-aspect', aspect) if codec == 'mpeg2video' else (
        '-c:v', 'libx264', '-vf', 'setsar=' + ('16/15' if aspect == '4:3' else '64/45'))
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-nostdin', '-f', 'lavfi', '-i', 'testsrc=s=720x576:r=25:d=2',
                    '-f', 'lavfi', '-i', 'sine=f=440:d=2:r=48000', *video, '-c:a', 'ac3', str(path)], check=True)


@unittest.skipUnless(FFMPEG, 'FFmpeg and MKVToolNix are needed')
class ShapeJoinTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.holder = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.holder.name)
        for codec in ('mpeg2video', 'h264'):
            for aspect in ('4:3', '16:9'):
                make_clip(cls.folder / f'{codec}-{"43" if aspect == "4:3" else "16"}.mkv', aspect, codec)
        fixtures.make_recording(cls.folder / 'a43.ts', seconds=2, aspect='4:3')
        fixtures.make_recording(cls.folder / 'b169.ts', seconds=2, aspect='16:9')
        cls.tool = None
        if SWIFTC:
            cls.tool = cls.folder / 'shapecheck'
            built = subprocess.run([SWIFTC, '-O', '-module-cache-path', str(cls.folder / 'cache'), str(CHECKER), '-o',
                                    str(cls.tool)], capture_output=True, text=True)
            if built.returncode:
                cls.tool = None

    @classmethod
    def tearDownClass(cls):
        cls.holder.cleanup()

    def job(self, function, clips, name, trims=None):
        job = {'sources': [str(self.folder / clip) for clip in clips], 'destination': str(self.folder / name)}
        if trims:
            job['trims'] = trims
        out = io.StringIO()
        failed = None
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', out), \
                patch.object(worker, 'report_failure') as report:
            try:
                function(job)
            except SystemExit:
                failed = str(report.call_args.args[1])
        return out.getvalue(), failed

    def check_shapes(self, output, first, second):
        _, sizes, described, entries = video_table(output)
        self.assertEqual(len(entries), 2)
        self.assertEqual(sorted(set(described)), [1, 2])
        self.assertEqual(described[0], 1)
        self.assertEqual(described[-1], 2)
        self.assertEqual(len(sizes), first + second)
        pasp = [dict(library.atoms(payload[picture_shapes.PAYLOAD_HEAD:])).get(b'pasp') for _, payload in entries]
        import struct
        self.assertEqual([struct.unpack('>II', box) for box in pasp], [(16, 15), (64, 45)])

    def test_each_clips_shape_is_kept_in_mp4_and_mov(self):
        for codec in ('mpeg2video', 'h264'):
            for extension in ('.mp4', '.mov'):
                with self.subTest(codec=codec, extension=extension):
                    text, failed = self.job(worker.run_join_job, [f'{codec}-43.mkv', f'{codec}-16.mkv'],
                                            f'{codec}-joined{extension}')
                    self.assertIsNone(failed, text)
                    self.assertIn('Joined and verified 2 clip(s)', text)
                    self.check_shapes(self.folder / f'{codec}-joined{extension}',
                                      packet_count(self.folder / f'{codec}-43.mkv'),
                                      packet_count(self.folder / f'{codec}-16.mkv'))
        self.assertEqual([path.name for path in self.folder.iterdir() if path.name.startswith('.meedya')], [])

    def test_apple_follows_the_change_in_a_join(self):
        if self.tool is None:
            self.skipTest('swiftc is not installed')
        for codec in ('mpeg2video', 'h264'):
            out = self.folder / f'{codec}-apple.mov'
            self.job(worker.run_join_job, [f'{codec}-43.mkv', f'{codec}-16.mkv'], out.name)
            text = subprocess.run([str(self.tool), str(out)], capture_output=True, text=True, timeout=120).stdout
            descriptions, decoded = text.split('passthrough:')[1].split('decoded:')
            self.assertIn('error=nil', decoded.splitlines()[0])
            shapes = [(int(h), int(v)) for h, v in re.findall(r'HorizontalSpacing = (\d+);\s+VerticalSpacing = (\d+)',
                                                              descriptions)]
            self.assertEqual(shapes, [(16, 15), (64, 45)])

    def test_television_recordings_of_two_shapes_join_to_mov(self):
        text, failed = self.job(worker.run_join_job, ['a43.ts', 'b169.ts'], 'tv-joined.mov')
        self.assertIsNone(failed, text)
        self.check_shapes(self.folder / 'tv-joined.mov', packet_count(self.folder / 'a43.ts'),
                          packet_count(self.folder / 'b169.ts'))

    def test_mkv_is_refused_with_the_reason_and_nothing_is_saved(self):
        text, failed = self.job(worker.run_join_job, ['mpeg2video-43.mkv', 'mpeg2video-16.mkv'], 'refused.mkv')
        self.assertIn('MKV can declare only one picture shape', failed)
        self.assertFalse((self.folder / 'refused.mkv').exists())

    def test_start_and_end_times_are_carried_across_a_change_of_shape(self):
        for codec in ('mpeg2video', 'h264'):
            with self.subTest(codec=codec):
                text, failed = self.job(worker.run_join_job, [f'{codec}-43.mkv', f'{codec}-16.mkv'],
                                        f'{codec}-trimmed.mp4', [{'start': '0.5'}, {'end': '1.5'}])
                self.assertIsNone(failed, text)
                output = self.folder / f'{codec}-trimmed.mp4'
                _, sizes, described, entries = video_table(output)
                self.assertEqual(sorted(set(described)), [1, 2])
                self.assertLess(len(sizes), packet_count(self.folder / f'{codec}-43.mkv')
                                + packet_count(self.folder / f'{codec}-16.mkv'))
        self.assertEqual([path.name for path in self.folder.iterdir() if path.name.startswith('.meedya')], [])

    def test_the_join_check_is_ready_for_mp4_and_says_why_not_for_mkv(self):
        text, failed = self.job(worker.run_join_check, ['mpeg2video-43.mkv', 'mpeg2video-16.mkv'], 'x.mp4')
        self.assertIsNone(failed, text)
        line = next(line for line in text.splitlines() if line.startswith('MEEDYA_JOIN_CHECK='))
        self.assertTrue(json.loads(line.split('=', 1)[1])['ready'])
        text, failed = self.job(worker.run_join_check, ['mpeg2video-43.mkv', 'mpeg2video-16.mkv'], 'x.mkv')
        self.assertIn('MKV can declare only one picture shape', failed)

    def test_clips_that_differ_in_more_than_shape_are_still_refused(self):
        make_clip(self.folder / 'other.mkv', '16:9', 'h264')
        text, failed = self.job(worker.run_join_job, ['mpeg2video-43.mkv', 'other.mkv'], 'other.mp4')
        self.assertTrue(failed)
        self.assertFalse((self.folder / 'other.mp4').exists())


if __name__ == '__main__':
    unittest.main()
