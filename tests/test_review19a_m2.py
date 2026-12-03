# Review R19-A, M2 and M3: the MPEG-2 join check runs, and a join refusal names the clip and the true reason.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated clips whose file wrapper states a pixel shape that the video itself does not state the same way."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import media_fixtures as media
import remux_helper as worker

READY = bool(media.FFMPEG and media.has_encoder('libx264') and media.has_encoder('mpeg2video'))


@unittest.skipUnless(READY, 'FFmpeg with x264 is needed')
class WrapperAndVideoDisagree(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        source = ('-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=size=720x576:rate=25', '-t', '1')
        media.run(media.FFMPEG, *source, '-vf', 'format=yuv420p,setsar=16/15', '-c:v', 'mpeg2video',
                  cls.folder / 'inside.mpg')
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', cls.folder / 'inside.mpg', '-c', 'copy',
                  '-aspect', '16:9', cls.folder / 'mpeg2.mov')
        # H.264 that states a pixel shape inside, and one that states none.
        media.run(media.FFMPEG, *source, '-vf', 'format=yuv420p,setsar=16/15', '-c:v', 'libx264', cls.folder / 'in.mp4')
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', cls.folder / 'in.mp4', '-c', 'copy', '-aspect',
                  '16:9', cls.folder / 'h264-differs.mov')
        media.run(media.FFMPEG, *source, '-vf', 'format=yuv420p', '-c:v', 'libx264', cls.folder / 'none.mp4')
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', cls.folder / 'none.mp4', '-c', 'copy',
                  '-aspect', '16:9', cls.folder / 'h264-none.mov')

    def test_ntsc_widescreen_in_mkv_is_the_same_shape_in_the_wrapper_and_the_video(self):  # R20 fix 1
        # mkvmerge stores NTSC 16:9 (720x480) as the display size 853x480: the wrapper says 853:720 and the video
        # 32:27, the same shape to within 0.04 percent. Valid DVD rips look like this.
        if not shutil.which('mkvmerge'):
            self.skipTest('MKVToolNix is needed')
        source = ('-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=size=720x480:rate=30000/1001', '-t', '1')
        for name, aspect in (('w', '16:9'), ('n', '4:3')):
            media.run(media.FFMPEG, *source, '-vf', 'format=yuv420p', '-aspect', aspect, '-c:v', 'mpeg2video',
                      self.folder / f'{name}.mpg')
            media.run('mkvmerge', '-q', '-o', self.folder / f'{name}.mkv', self.folder / f'{name}.mpg')
        for name in ('w', 'n'):
            clip = self.folder / f'{name}.mkv'
            worker.refuse_container_only_shapes([clip], [worker.probe(clip)])

    def refusal(self, name, position=1):
        clips = [self.folder / 'in.mp4'] * (position - 1) + [self.folder / name]
        with self.assertRaises(ValueError) as caught:
            worker.refuse_container_only_shapes(clips, [worker.probe(clip) for clip in clips])
        return str(caught.exception)

    def test_an_mpeg2_clip_whose_wrapper_and_video_disagree_is_refused(self):  # M2
        self.assertIn('mpeg2.mov', self.refusal('mpeg2.mov'))

    def test_the_wrapper_only_reason_names_the_clip_and_its_shape(self):  # M3
        real = subprocess.run

        def video_says_nothing(command, *args, **kwargs):
            # The raw video read of the video itself: FFprobe finds no pixel shape inside it.
            if kwargs.get('input') is not None:
                return subprocess.CompletedProcess(command, 0, stdout=b'N/A\n', stderr=b'')
            return real(command, *args, **kwargs)

        with mock.patch.object(worker.subprocess, 'run', video_says_nothing):
            text = self.refusal('h264-none.mov')
        self.assertIn('Clip 1 (h264-none.mov) states its picture shape only in its file wrapper (64:45)', text)

    def test_two_different_statements_are_not_called_wrapper_only(self):  # M3
        text = self.refusal('h264-differs.mov', position=2)
        self.assertIn('Clip 2 (h264-differs.mov) states one picture shape in its file wrapper (64:45) and a different '
                      'one inside the video (16:15)', text)
        self.assertNotIn('only in its file wrapper', text)


if __name__ == '__main__':
    unittest.main()
