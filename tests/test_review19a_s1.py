# Review R19-A, S1: an MP4 or MOV whose one description hides picture-shape changes saves to MP4 and MOV again.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated H.264 that goes 4:3, 16:9, 4:3 inside the video itself, wrapped in MP4 with ONE description (as FFmpeg
writes it). Saving it to MP4 or MOV writes one description per shape; the stereo-box check must not call that a change."""
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import media_fixtures as media
import remux_helper as worker
from test_picture_shapes import video_table

READY = bool(media.FFMPEG and media.has_encoder('libx264'))


def three_shape_h264(folder, codec='libx264', bframes=0):
    parts = []
    for number, sar in enumerate(('1/1', '4/3', '1/1')):
        part = folder / f'seg{number}.h264'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
                  'testsrc2=size=320x180:rate=25:duration=2', '-vf', f'format=yuv420p,setsar={sar}', '-c:v', codec,
                  '-g', '25', '-bf', str(bframes), '-x264-params', 'keyint=25:open-gop=0:log-level=error', part)
        parts.append(part.read_bytes())
    raw = folder / 'sw.h264'
    raw.write_bytes(b''.join(parts))
    return raw


@unittest.skipUnless(READY, 'FFmpeg with x264 is needed')
class OneDescriptionThatChangesShape(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        raw = three_shape_h264(cls.folder)
        cls.source = cls.folder / 'one-description.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-r', '25', '-f', 'h264', '-i', raw, '-c', 'copy',
                  cls.source)

    def test_saving_to_mp4_and_mov_writes_one_description_per_shape(self):
        _, _, described, entries = video_table(self.source)
        self.assertEqual(len(entries), 1)
        for extension in ('.mp4', '.mov'):
            with self.subTest(extension=extension):
                output = self.folder / f'saved{extension}'
                worker.remux(self.source, output, lambda line: None)
                _, _, described, entries = video_table(output)
                self.assertEqual(len(entries), 2)
                self.assertEqual(sorted(set(described)), [1, 2])


@unittest.skipUnless(READY, 'FFmpeg with x264 is needed')
class KeyPicturesThatCannotBeMatched(unittest.TestCase):
    def test_a_file_saved_as_before_says_so_to_the_user(self):  # R19-A M6
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            raw = three_shape_h264(folder, bframes=2)
            source = folder / 'hidden-first-key.mp4'
            media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-r', '25', '-f', 'h264', '-i', raw, '-c', 'copy',
                      source)
            lines = []
            worker.remux(source, folder / 'saved.mov', lines.append)
            self.assertTrue([line for line in lines if 'saved as before' in line and 'Video track 1' in line], lines)


if __name__ == '__main__':
    unittest.main()
