# Review R19-A and #218 minors: join advice, MPEG-2 and wording that needed a test of its own.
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

READY = bool(media.FFMPEG and media.has_encoder('libx264') and media.has_encoder('aac_at') and shutil.which('mkvmerge'))


@unittest.skipUnless(READY, 'FFmpeg with x264, aac_at and MKVToolNix are needed')
class JoinAdvice(unittest.TestCase):
    def test_a_join_that_would_lose_a_detail_says_only_choose_mkv(self):  # #218 item 1
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            clips = [media.make_clip(folder / f'c{n}.mp4', media.H264, n, seconds=3) for n in range(2)]
            job, failed = {'sources': [str(clip) for clip in clips], 'destination': str(folder / 'out.mp4')}, None
            with patch.object(worker, 'start_run_log', return_value=(folder / 'log', None)), \
                    patch.object(worker, 'close_run_log'), patch('sys.stdout', io.StringIO()), \
                    patch.object(worker, 'join_inventory_check', return_value=['video track 1: chroma location']), \
                    patch.object(worker, 'report_failure') as report:
                try:
                    worker.run_join_job(job)
                except SystemExit:
                    failed = str(report.call_args.args[1])
            self.assertIn('would not keep: video track 1: chroma location', failed)
            self.assertIn('Choose MKV as the output', failed)
            self.assertNotIn('agree to go on without them', failed)
            self.assertFalse((folder / 'out.mp4').exists())


if __name__ == '__main__':
    unittest.main()
