# Picture-shape signals inside MKV, MP4 and MOV sources (#215, D-105): found from the raw stream, kept in MP4 and MOV.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated H.264 that goes 4:3, 16:9, 4:3 inside the video itself, wrapped in MKV with FFmpeg. FFprobe shows the
container's one value for every picture of such a file, so the shapes are read from the raw stream. Nothing is played."""
from fractions import Fraction
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import media_fixtures as media
import picture_shapes
import remux_helper as worker
from test_picture_shapes import video_table

READY = bool(media.FFMPEG and media.has_encoder('libx264') and shutil.which('mkvmerge'))


@unittest.skipUnless(READY, 'FFmpeg with x264 and MKVToolNix are needed')
class ShapesInsideAContainer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        parts = []
        for number, sar in enumerate(('1/1', '4/3', '1/1')):
            part = cls.folder / f'seg{number}.h264'
            media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
                      'testsrc2=size=320x180:rate=25:duration=2', '-vf', f'format=yuv420p,setsar={sar}', '-c:v',
                      'libx264', '-g', '25', '-bf', '2', '-x264-params', 'keyint=25:open-gop=0:log-level=error', part)
            parts.append(part.read_bytes())
        cls.raw = cls.folder / 'sw.h264'
        cls.raw.write_bytes(b''.join(parts))
        cls.mkv = cls.folder / 'sw.mkv'
        subprocess.run(['mkvmerge', '-q', '-o', str(cls.mkv), '--default-duration', '0:25fps', str(cls.raw)], check=True)

    def test_ffprobe_alone_shows_the_containers_one_shape_and_the_raw_read_shows_three(self):
        movie = worker.probe(self.mkv)
        end = Fraction(movie['format'].get('duration') or 0)
        plain = picture_shapes.runs_of('ffprobe', self.mkv, 0, end)
        self.assertEqual(len(plain), 1)
        raw = picture_shapes.runs_of('ffprobe', self.mkv, 0, end, raw=(media.FFMPEG, 'h264'))
        self.assertEqual([run['shape'][2] for run in raw], [Fraction(1), Fraction(4, 3), Fraction(1)])
        self.assertEqual(len(picture_shapes.distinct(raw)), 2)

    def test_remux_of_such_an_mkv_into_mp4_and_mov_writes_one_description_per_shape(self):
        for extension in ('.mp4', '.mov'):
            with self.subTest(extension=extension):
                lines = []
                output = self.folder / f'shapes-out{extension}'
                worker.remux(self.mkv, output, lines.append)
                _, _, described, entries = video_table(output)
                self.assertEqual(sorted(set(described)), [1, 2])
                self.assertEqual(len(entries), 2)
                self.assertTrue([line for line in lines if 'changes picture shape' in line], lines)

    def test_saving_a_file_with_several_descriptions_again_is_refused_for_mp4_and_mov(self):  # R19-A S3, D-105
        first = self.folder / 'two-descriptions.mp4'
        worker.remux(self.mkv, first, lambda line: None)
        for extension in ('.mov', '.mp4'):
            target = self.folder / f'again{extension}'
            with self.assertRaises(ValueError) as caught:
                worker.remux(first, target, lambda line: None)
            self.assertIn('holds 2 picture shapes as separate descriptions', str(caught.exception))
            self.assertIn('Save it as MKV, or keep the original file.', str(caught.exception))
            self.assertFalse(target.exists())
            self.assertEqual([path.name for path in self.folder.iterdir() if path.name.startswith('.')], [])

    def test_saving_a_file_with_several_descriptions_as_mkv_still_says_so(self):  # #215 point 2
        first = self.folder / 'two-descriptions-mkv.mp4'
        worker.remux(self.mkv, first, lambda line: None)
        lines = []
        try:
            worker.remux(first, self.folder / 'again.mkv', lines.append)
        except (RuntimeError, ValueError):
            pass  # the inventory check may refuse H.264 setup data it cannot carry across; the note comes first
        self.assertTrue([line for line in lines if 'holds 2 picture descriptions' in line], lines)
        quiet = []
        worker.remux(self.mkv, self.folder / 'plain-again.mkv', quiet.append)
        self.assertFalse([line for line in quiet if 'picture descriptions' in line])

    def test_the_options_sheet_lists_the_shapes_of_an_mkv(self):
        shapes = worker.inspection_shapes(worker.probe(self.mkv), self.mkv)
        self.assertEqual(len(shapes), 2)


class NoticeWording(unittest.TestCase):
    def test_the_mkv_notice_says_the_video_still_carries_the_change(self):  # #215 point 6
        runs = [{'shape': (720, 576, Fraction(16, 15)), 'start': Fraction(0), 'end': Fraction(3)},
                {'shape': (720, 576, Fraction(64, 45)), 'start': Fraction(3), 'end': Fraction(8)}]
        text = picture_shapes.notice(picture_shapes.distinct(runs), 1)
        self.assertIn('The video itself still carries the change, so players that follow the picture\'s own signals show '
                      'each part in its own shape; most players show the declared shape.', text)
        self.assertNotIn('will show it in the declared shape', text)


if __name__ == '__main__':
    unittest.main()
