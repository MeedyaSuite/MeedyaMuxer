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

    def reel(self, path):
        """The reel name of a file: on the video (MKV) or on its time code track (MOV)."""
        movie = json.loads(subprocess.run(
            [media.FFMPEG.replace('ffmpeg', 'ffprobe'), '-v', 'error', '-show_streams', '-of', 'json', str(path)],
            capture_output=True, text=True, check=True).stdout)
        return [value for stream in movie['streams'] for key, value in stream.get('tags', {}).items()
                if key.lower() == 'reel_name']

    def test_a_reel_name_is_carried_or_named_as_a_loss(self):
        # #177 point 3: the track was dropped whenever its time code matched the video's, with the reel name.
        source = self.folder / 'reelsource.mov'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=25:d=2',
                  '-c:v', 'libx264', '-timecode', CODE, '-metadata:s:v:0', 'reel_name=A001C002', source)
        self.assertEqual(self.reel(source), ['A001C002'])
        for extension in ('mkv', 'mov'):
            with self.subTest(extension=extension):
                self.assertEqual(self.reel(self.remux(source, f'reel.{extension}')), ['A001C002'])
        with self.assertRaises(RuntimeError) as caught:
            self.remux(source, 'reel.mp4')
        self.assertIn('reel name (A001C002)', str(caught.exception))
        output = self.folder / 'reel-agreed.mp4'
        worker.detail_approval.update(accepted={'time code track 2: reel name (A001C002)'}, confirm=None)
        self.addCleanup(worker.detail_approval.update, accepted=set(), confirm=None)
        worker.remux(source, output, lambda _: None)
        self.assertEqual(code_of(output)[0], CODE)
        self.assertIn('time code track 2: reel name (A001C002)',
                      worker.predicted_detail_loss(source, {'MP4': {}})['MP4'])

    def test_an_unknown_tag_of_the_time_code_track_is_named(self):
        movie = {'streams': [{'index': 0, 'codec_type': 'video', 'tags': {'timecode': CODE}},
                             {'index': 1, 'codec_type': 'data', 'codec_tag_string': 'tmcd',
                              'tags': {'timecode': CODE, 'language': 'eng', 'handler_name': 'x', 'odd': '1'}}]}
        self.assertEqual(worker.timecode_losses(movie, '.mov'), ['time code track 2: odd'])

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
