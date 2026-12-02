# Fixes for the serious findings of the review of P1-A and P2-A (#220: S1, S2, S3 and minors).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""HOME and TMPDIR must be scratch folders when this runs."""
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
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


if __name__ == '__main__':
    unittest.main()
