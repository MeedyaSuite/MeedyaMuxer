# What joins do with side-by-side stereo and spherical video, on generated Matroska clips (run plan P21, #74 point 3, #60).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Measured, not assumed. Real MV-HEVC (two views in one track) cannot be generated here, so that case is only checked
by described clips (tests/test_lesser_findings.py, SecondViewTests). Nothing is played."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import media_fixtures as media
import remux_helper as worker
from test_exact_sections import sections_joined

READY = bool(media.FFMPEG) and media.has_encoder('libx264') and bool(worker.shutil.which('mkvmerge'))


@unittest.skipUnless(READY, 'FFmpeg with x264 and MKVToolNix are needed')
class SpatialJoinTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.clips = {}
        for label, options in (('stereo', ['--stereo-mode', '0:1']),
                               ('sphere', ['--projection-type', '0:1', '--projection-pose-yaw', '0:20'])):
            cls.clips[label] = []
            for number in range(2):
                base = media.make_clip(cls.folder / f'{label}{number}.mp4', media.H264, number, seconds=3)
                clip = cls.folder / f'{label}{number}.mkv'
                subprocess.run(['mkvmerge', '-q', '-o', str(clip), *options, str(base)], check=True)
                cls.clips[label].append(clip)

    def join(self, label, extension):
        output = self.folder / f'{label}-joined.{extension}'
        sections_joined([(clip, None, None) for clip in self.clips[label]], output, job={'acceptDetailLoss': True})
        return worker.probe(output)['streams'][0]

    def refused(self, label, extension):
        with self.assertRaises(AssertionError) as caught:
            self.join(label, extension)
        self.assertFalse((self.folder / f'{label}-joined.{extension}').exists())
        return str(caught.exception)

    def kinds(self, stream):
        return {item['side_data_type']: item for item in stream.get('side_data_list', [])}

    def test_side_by_side_stereo_is_kept_in_mkv_and_mp4_and_refused_in_mov(self):
        self.assertEqual(self.kinds(self.join('stereo', 'mkv'))['Stereo 3D']['type'], 'side by side')
        # MP4 writes its own layout box (st3d), which the join's check reads; FFprobe shows it as unspecified.
        self.assertIn('Stereo 3D', self.kinds(self.join('stereo', 'mp4')))
        self.assertIn('lost its MP4 stereo layout box', self.refused('stereo', 'mov'))

    def test_spherical_video_is_kept_in_mkv_and_refused_with_a_reason_in_mp4_and_mov(self):
        self.assertEqual(self.kinds(self.join('sphere', 'mkv'))['Spherical Mapping']['yaw'], 20)
        for extension in ('mp4', 'mov'):
            with self.subTest(extension=extension):
                self.assertIn('Use MKV to retain them', self.refused('sphere', extension))


if __name__ == '__main__':
    unittest.main()
