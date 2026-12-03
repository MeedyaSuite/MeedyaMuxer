# Review R19-A, M5: a shape join of open-GOP H.264 says plainly why it cannot give each clip its own description.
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
class OpenGopShapeJoin(unittest.TestCase):
    def test_the_refusal_names_open_gop_and_not_just_a_missing_picture(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            clips = [media.make_clip(folder / f'og{n}.mp4', media.H264, n, seconds=3, sar=sar, open_gop=True)
                     for n, sar in enumerate(('16/15', '64/45'))]
            job = {'sources': [str(clip) for clip in clips], 'destination': str(folder / 'joined.mp4')}
            failed = None
            with patch.object(worker, 'start_run_log', return_value=(folder / 'log', None)), \
                    patch.object(worker, 'close_run_log'), patch('sys.stdout', io.StringIO()), \
                    patch.object(worker, 'report_failure') as report:
                try:
                    worker.run_join_job(job)
                except SystemExit:
                    failed = str(report.call_args.args[1])
            if failed is None:
                self.skipTest('this FFmpeg joined the open-GOP clips, so there is no refusal to word')
            self.assertIn('open GOP', failed)
            self.assertFalse((folder / 'joined.mp4').exists())


if __name__ == '__main__':
    unittest.main()
