# Check time code tracks across remuxes (run plan P26: #77 F3).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Real FFmpeg on a generated MOV with a QuickTime time code track: to MKV, MP4 and MOV and back. The start time
is read back from the output. Nothing is played, and the time code's use by an editing program is not tested."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import media_fixtures as media
import remux_helper as worker

CODE = '01:02:03:04'


def code_of(path):
    """(time code on the video, number of time code tracks) read from a file."""
    movie = json.loads(subprocess.run(
        [media.FFMPEG.replace('ffmpeg', 'ffprobe'), '-v', 'error', '-show_streams', '-of', 'json', str(path)],
        capture_output=True, text=True, check=True).stdout)
    video = next(s for s in movie['streams'] if s['codec_type'] == 'video')
    tracks = [s for s in movie['streams'] if s.get('codec_tag_string') == 'tmcd']
    tags = {key.lower(): value for key, value in video.get('tags', {}).items()}
    return tags.get('timecode'), len(tracks), [{k.lower(): v for k, v in t.get('tags', {}).items()}.get('timecode')
                                                for t in tracks]


@unittest.skipUnless(media.FFMPEG and media.has_encoder('libx264'), 'FFmpeg with x264 is needed')
class TimecodeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.mov = cls.folder / 'rich.mov'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=25:d=2',
                  '-f', 'lavfi', '-i', 'sine=d=2', '-c:v', 'libx264', '-c:a', 'aac', '-timecode', CODE,
                  '-metadata', 'title=TC', cls.mov)
        # No time code track, but the video states one.
        cls.tagged = cls.folder / 'tagged.mov'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=25:d=2',
                  '-c:v', 'libx264', '-metadata:s:v:0', 'timecode=10:00:00:00', cls.tagged)

    def remux(self, source, name):
        output = self.folder / name
        worker.remux(source, output, lambda _: None)
        return output

    def test_the_source_has_a_time_code_track(self):
        self.assertEqual(code_of(self.mov), (CODE, 1, [CODE]))

    def test_a_mov_with_a_time_code_track_goes_to_every_output_and_back(self):
        outputs = {extension: self.remux(self.mov, f'tc.{extension}') for extension in ('mkv', 'mp4', 'mov')}
        # MKV holds the time code as a tag of the video. MP4 and MOV hold it as the track again.
        self.assertEqual(code_of(outputs['mkv']), (CODE, 0, []))
        for extension in ('mp4', 'mov'):
            self.assertEqual(code_of(outputs[extension]), (CODE, 1, [CODE]), extension)
        for first, path in outputs.items():
            for extension in ('mkv', 'mp4', 'mov'):
                with self.subTest(first=first, then=extension):
                    again = self.remux(path, f'back-{first}.{extension}')
                    self.assertEqual(code_of(again)[0], CODE)
                    self.assertEqual(code_of(again)[1], 0 if extension == 'mkv' else 1)

    def test_a_time_code_stated_only_by_the_video_is_kept(self):
        for extension in ('mkv', 'mp4', 'mov'):
            with self.subTest(extension=extension):
                self.assertEqual(code_of(self.remux(self.tagged, f'tagged-out.{extension}'))[0], '10:00:00:00')


if __name__ == '__main__':
    unittest.main()
