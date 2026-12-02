# Fixes for the serious findings of the review of P1-A and P2-A (#220: S1, S2, S3 and minors).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""HOME and TMPDIR must be scratch folders when this runs."""
import io
import json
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

PARAMETER_SETS = 'video track 1: 2 parameter set(s) inside the video'
TRACK_COUNT = '2 video track(s) of the first clip became 1 in the joined file'


class NeverApproved(unittest.TestCase):
    """S1: the two refusals without a bracket at their end have the whole phrase as their id."""

    def agree(self, phrase, accepted):
        worker.detail_approval.update(accepted=set(accepted), confirm=None, predicted=None, shown=True, named=False,
                                      movie=None, container='MP4')
        with patch.object(worker, 'LOG', worker.LOG):
            worker.agree_to_losses([phrase], lambda text: None, 'Choose MKV.')

    def test_a_loss_of_parameter_sets_is_not_approved_by_its_own_id(self):
        for accepted in ([PARAMETER_SETS], [worker.predicted_name(PARAMETER_SETS)]):
            with self.assertRaises(worker.UnagreedLosses):
                self.agree(PARAMETER_SETS, accepted)

    def test_a_change_in_the_number_of_video_tracks_is_not_approved_by_its_own_id(self):
        with self.assertRaises(worker.UnagreedLosses):
            self.agree(TRACK_COUNT, [TRACK_COUNT])

    def test_an_ordinary_detail_is_still_approved_by_its_id(self):
        self.agree('video track 1: field order (top first became progressive)', ['video track 1: field order'])

    def test_the_stopped_job_marks_them_as_not_approvable(self):
        printed = io.StringIO()
        worker.detail_approval.update(movie=None, container='MP4')
        error = worker.UnagreedLosses('x', [PARAMETER_SETS, 'video track 1: field order'])
        with patch('sys.stdout', printed), patch('sys.stderr', io.StringIO()):
            worker.report_failure('Copying', error)
        line = next(line for line in printed.getvalue().splitlines() if line.startswith('MEEDYA_UNAGREED_LOSSES='))
        found = {item['id']: item['approvable'] for item in json.loads(line.split('=', 1)[1])}
        self.assertEqual(found, {PARAMETER_SETS: False, 'video track 1: field order': True})


@unittest.skipUnless(media.has_encoder('libvpx-vp9') and shutil.which('mkvmerge'),
                     'FFmpeg with VP9 and MKVToolNix are needed')
class OtherCodecsChroma(unittest.TestCase):
    """S3: a VP9 MKV whose wrapper says "left" is saved as MP4 with "unspecified", so it is a loss to predict."""

    @classmethod
    def setUpClass(cls):
        holder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(holder.cleanup)
        cls.folder = Path(holder.name).resolve()
        cls.clip = cls.folder / 'v.mkv'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x240:r=25:d=2',
                  '-c:v', 'libvpx-vp9', '-pix_fmt', 'yuv420p', '-vf', 'setparams=chroma_location=left', cls.clip)
        cls.second = cls.folder / 'v2.mkv'
        cls.second.write_bytes(cls.clip.read_bytes())

    def test_the_wrapper_saying_left_is_predicted_for_mp4_and_can_be_approved(self):
        info = worker.queue_inspection(worker.probe(self.clip), str(self.clip))
        ids = [item['id'] for item in info['lossItems']['MP4']]
        self.assertEqual(ids, ['video track 1: chroma location'])
        output = self.folder / 'out.mp4'
        job = {'source': str(self.clip), 'destination': str(output), 'subtitles': True, 'aac': False,
               'audio_changes': False, 'titles': [], 'accept_metadata_loss': ids}
        printed, status = io.StringIO(), 0
        with patch('sys.stdout', printed), patch('sys.stderr', printed), \
                patch.object(worker, 'check_dependencies', return_value=True):
            try:
                worker.run_native_job(job, batch=True)
            except SystemExit as stopped:
                status = stopped.code
        self.assertFalse(status, printed.getvalue()[-1500:])
        self.assertTrue(output.exists())

    def test_a_join_lists_it_too(self):
        job = {'sources': [str(self.clip), str(self.second)], 'destination': str(self.folder / 'x.mp4')}
        printed = io.StringIO()
        with patch('sys.stdout', printed), patch('sys.stderr', io.StringIO()), \
                patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'):
            worker.run_join_check(job)
        line = next(line for line in printed.getvalue().splitlines() if line.startswith('MEEDYA_JOIN_CHECK='))
        found = json.loads(line.split('=', 1)[1])
        self.assertIn('video track 1: chroma location', [item['id'] for item in found['losses']])


if __name__ == '__main__':
    unittest.main()
