# Exercise hiding lead-in pictures with edit lists.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Tests for the lead-in writer. The media tests need FFmpeg and are skipped without it."""
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import library_metadata as library
import mp4_edits

FFMPEG, FFPROBE = shutil.which('ffmpeg'), shutil.which('ffprobe')


class OffsetTests(unittest.TestCase):
    def table(self, *offsets):
        stco = library.box(b'stco', bytes(4) + struct.pack(f'>I{len(offsets)}I', len(offsets), *offsets))
        return library.box(b'trak', library.box(b'mdia', library.box(b'minf', library.box(b'stbl', stco))))

    def test_offsets_past_four_gigabytes_become_wide(self):
        far = 0xFFFFFFFF - 10
        index = mp4_edits.new_index([(b'trak', self.table(1000, far)[8:])], 500, len(self.table(1, 2)) - 20)
        self.assertIn(b'co64', index)
        at = index.index(b'co64') + 4
        count = struct.unpack_from('>I', index, at + 4)[0]
        first, second = struct.unpack_from(f'>{count}Q', index, at + 8)
        grown = len(index) - (len(self.table(1, 2)) - 20)
        self.assertEqual((first, second), (1000 + grown, far + grown))

    def test_offsets_before_the_index_stay(self):
        index = mp4_edits.new_index([(b'trak', self.table(100, 200)[8:])], 10_000, 50)
        self.assertEqual(struct.unpack_from('>2I', index, index.index(b'stco') + 12), (100, 200))


@unittest.skipUnless(FFMPEG and FFPROBE, 'FFmpeg is not installed')
class MediaTests(unittest.TestCase):
    def make(self, folder, name, video=('-c:v', 'libx264', '-bf', '3'), extra=(), rotate=False):
        path = Path(folder, name)
        command = [FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=25:d=6', '-f', 'lavfi',
                   '-i', 'sine=f=700:r=48000:d=6', *video, '-g', '25', '-keyint_min', '25', '-sc_threshold', '0',
                   '-pix_fmt', 'yuv420p', '-c:a', 'aac', *extra, str(path)]
        subprocess.run(command, check=True, capture_output=True)
        if rotate:
            turned = Path(folder, 'turned-' + name)
            subprocess.run([FFMPEG, '-v', 'error', '-y', '-display_rotation', '90', '-i', str(path), '-c', 'copy',
                            str(turned)], check=True)
            return turned
        return path

    def frames(self, path):
        output = subprocess.run([FFMPEG, '-v', 'error', '-noautorotate', '-i', str(path), '-map', '0:v', '-f',
                                 'framemd5', '-'], capture_output=True, text=True, check=True).stdout
        return [line.split(',')[-1].strip() for line in output.splitlines() if not line.startswith('#')]

    def check(self, source):
        # Three sections of two seconds, hiding 0, 7 and 13 pictures.
        sections = [(50, 0), (50, 7), (50, 13)]
        output = source.with_name('hidden-' + source.name)
        plan = mp4_edits.write_with_lead_ins(source, output, sections)
        mp4_edits.verify_hidden_lead_ins(source, output, plan, FFPROBE)
        original = self.frames(source)
        self.assertEqual(self.frames(output), original[:50] + original[57:100] + original[113:150])
        return output

    def test_h264_with_reordered_pictures_in_mp4_and_mov(self):
        with tempfile.TemporaryDirectory() as folder:
            for name, extra in (('a.mp4', ()), ('b.mov', ()), ('c.mp4', ('-movflags', '+faststart'))):
                self.check(self.make(folder, name, extra=extra))

    def test_a_turned_picture_stays_turned(self):
        with tempfile.TemporaryDirectory() as folder:
            source = self.make(folder, 'r.mp4', rotate=True)
            output = self.check(source)
            def turned(path):
                return json.loads(subprocess.run([FFPROBE, '-v', 'error', '-select_streams', 'v', '-show_entries',
                                                  'stream_side_data', '-of', 'json', str(path)],
                                                 capture_output=True, text=True, check=True).stdout)
            self.assertEqual(turned(source), turned(output))

    def test_hevc_with_open_groups(self):
        encoders = subprocess.run([FFMPEG, '-hide_banner', '-encoders'], capture_output=True, text=True).stdout
        if ' libx265 ' not in encoders:
            self.skipTest('x265 is not available')
        with tempfile.TemporaryDirectory() as folder:
            source = self.make(folder, 'h.mp4', video=('-c:v', 'libx265', '-x265-params',
                                                       'log-level=none:bframes=3:open-gop=1', '-tag:v', 'hvc1'))
            sections = [(150, 9)]
            output = source.with_name('hidden-h.mp4')
            plan = mp4_edits.write_with_lead_ins(source, output, sections)
            mp4_edits.verify_hidden_lead_ins(source, output, plan, FFPROBE)
            self.assertEqual(self.frames(output), self.frames(source)[9:])

    def test_a_wrong_plan_is_caught(self):
        with tempfile.TemporaryDirectory() as folder:
            source = self.make(folder, 'w.mp4')
            output = source.with_name('hidden-w.mp4')
            plan = mp4_edits.write_with_lead_ins(source, output, [(150, 9)])
            position = next(p for p in plan['visible'])
            plan['visible'][position] = plan['visible'][position][1:]
            with self.assertRaisesRegex(ValueError, 'planned pictures'):
                mp4_edits.verify_hidden_lead_ins(source, output, plan, FFPROBE)


if __name__ == '__main__':
    unittest.main()
