# Review R19-A, M4: a join output named like the shape step's work file no longer crashes it.
# Copyright © 2026 MWBM Partners. All rights reserved.
import io
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import media_fixtures as media
import remux_helper as worker
from test_picture_shapes import video_table

READY = bool(media.FFMPEG and media.has_encoder('libx264') and media.has_encoder('aac_at') and shutil.which('mkvmerge'))


@unittest.skipUnless(READY, 'FFmpeg with x264, aac_at and MKVToolNix are needed')
class OutputNamedLikeTheWorkFile(unittest.TestCase):
    def test_a_shape_join_into_that_name_is_made(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            clips = [media.make_clip(folder / f'c{n}.mp4', media.H264, n, seconds=3, sar=sar)
                     for n, sar in enumerate(('16/15', '64/45'))]
            output = folder / '.meedya-shape-work.mp4'
            job, failed = {'sources': [str(clip) for clip in clips], 'destination': str(output)}, None
            with patch.object(worker, 'start_run_log', return_value=(folder / 'log', None)), \
                    patch.object(worker, 'close_run_log'), patch('sys.stdout', io.StringIO()), \
                    patch.object(worker, 'report_failure') as report:
                try:
                    worker.run_join_job(job)
                except SystemExit:
                    failed = str(report.call_args.args[1])
            self.assertIsNone(failed)
            self.assertEqual(len(video_table(output)[3]), 2)
            self.assertEqual([p.name for p in folder.iterdir() if p.name.startswith('.meedya-shape-work-')], [])


if __name__ == '__main__':
    unittest.main()
