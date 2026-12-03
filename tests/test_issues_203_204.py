# MP2 sound into MP4 is refused at the start (#203); clips that differ only in setup data are not a picture-shape
# change (#204).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Real FFmpeg and MKVToolNix runs on generated clips."""
import io
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import media_fixtures as media
import remux_helper as worker

READY = bool(media.FFMPEG and media.has_encoder('libx265') and media.has_encoder('libx264')
             and media.has_encoder('mp2') and shutil.which('mkvmerge'))
HDR_PARAMETERS = ('log-level=none:keyint=24:hdr10=1:master-display=G(13250,34500)B(7500,3000)R(34000,16000)'
                  'WP(15635,16450)L(10000000,1):max-cll=1000,400:repeat-headers=0')


def make(path, video, audio):
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-nostdin', '-f', 'lavfi', '-i', 'testsrc=s=320x240:r=25:d=2',
                    '-f', 'lavfi', '-i', 'sine=f=440:d=2:r=48000', *video, *audio, str(path)], check=True)


@unittest.skipUnless(READY, 'FFmpeg with x264, x265 and MP2, and MKVToolNix, are needed')
class SetupAndSoundRefusalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.holder = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.holder.name)
        for name in ('mp2a', 'mp2b'):
            make(cls.folder / f'{name}.mkv', ('-c:v', 'libx264'), ('-c:a', 'mp2'))
        make(cls.folder / 'plain.mkv', ('-c:v', 'libx265', '-x265-params', 'log-level=none:keyint=24',
                                        '-pix_fmt', 'yuv420p10le'), ('-c:a', 'aac'))
        make(cls.folder / 'marked.mkv', ('-c:v', 'libx265', '-x265-params', HDR_PARAMETERS,
                                         '-pix_fmt', 'yuv420p10le'), ('-c:a', 'aac'))

    @classmethod
    def tearDownClass(cls):
        cls.holder.cleanup()

    def job(self, function, clips, name):
        job = {'sources': [str(self.folder / clip) for clip in clips], 'destination': str(self.folder / name)}
        out, failed = io.StringIO(), None
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', out), \
                patch.object(worker, 'report_failure') as report:
            try:
                function(job)
            except SystemExit:
                failed = str(report.call_args.args[1])
        return out.getvalue(), failed

    def leftovers(self):
        return [path.name for path in self.folder.iterdir() if path.name.startswith('.meedya')]

    def test_mp2_into_mp4_is_refused_before_anything_is_written(self):
        for function in (worker.run_join_check, worker.run_join_job):
            with self.subTest(function=function.__name__):
                text, failed = self.job(function, ['mp2a.mkv', 'mp2b.mkv'], 'mp2.mp4')
                self.assertIn('MP2 sound, which MP4 cannot keep as it is', failed)
                self.assertIn('Choose MKV or MOV', failed)
                self.assertNotIn('codec name', failed)
                self.assertFalse((self.folder / 'mp2.mp4').exists())
                self.assertEqual(self.leftovers(), [])

    def test_mp2_still_joins_into_mkv_and_mov(self):
        for extension in ('.mkv', '.mov'):
            with self.subTest(extension=extension):
                text, failed = self.job(worker.run_join_job, ['mp2a.mkv', 'mp2b.mkv'], f'mp2{extension}')
                self.assertIsNone(failed, text)
                self.assertTrue((self.folder / f'mp2{extension}').exists())

    def test_clips_that_differ_only_in_setup_data_are_not_a_shape_change(self):
        movies = worker.read_join_inputs([self.folder / 'plain.mkv', self.folder / 'marked.mkv'])
        self.assertNotEqual(worker.join_track_signature(movies[0]['streams'][0])['extradata_hash'],
                            worker.join_track_signature(movies[1]['streams'][0])['extradata_hash'])
        self.assertIsNone(worker.shape_only_differences(movies))

    def test_such_clips_are_refused_in_plain_words_in_every_output(self):
        for extension in ('.mkv', '.mp4', '.mov'):
            with self.subTest(extension=extension):
                text, failed = self.job(worker.run_join_job, ['plain.mkv', 'marked.mkv'], f'setup{extension}')
                self.assertIn('setup data', failed)
                self.assertNotIn('picture shape', failed)
                self.assertFalse((self.folder / f'setup{extension}').exists())
                self.assertEqual(self.leftovers(), [])


if __name__ == '__main__':
    unittest.main()
