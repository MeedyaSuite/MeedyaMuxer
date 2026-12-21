# Test for the join check's one list of lost details: each detail (clip file and id) appears once however many offered answers list it
# (the agree dialog once showed 24 rows for 3 real details). A real pair of clips is checked.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html

"""Merged loss list of the join check has no repeated (file, id)."""
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(ROOT / 'tests'))
import remux_helper as worker
import test_join_per_track as per_track


@unittest.skipUnless(per_track.READY, 'FFmpeg with the needed encoders and mkvmerge are required')
class MergedLossesTests(unittest.TestCase):
    """The check's one list of lost details holds each (file, id) once, however many answers list it."""

    def test_the_merged_list_has_no_repeated_file_and_id(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            clips = [per_track.three_track_clip(folder / 'a.mkv', 2, 1, per_track.AC3_OPTIONS, per_track.AC3_OPTIONS),
                     per_track.three_track_clip(folder / 'b.mkv', 3, 2, per_track.DTS_OPTIONS, per_track.AAC_OPTIONS)]
            job = {'sources': [str(p) for p in clips], 'destination': str(folder / 'out.mkv')}
            with patch.object(worker, 'start_run_log', return_value=(folder / 'x.log', None)), patch.object(worker, 'close_run_log'), \
                    patch('sys.stdout', new_callable=io.StringIO) as printed:
                worker.run_join_check(job)
            line = next(line for line in printed.getvalue().splitlines() if line.startswith('MEEDYA_JOIN_CHECK='))
            result = json.loads(line.split('=', 1)[1])
        keys = [(item['file'], item['id']) for item in result['losses']]
        self.assertEqual(len(keys), len(set(keys)), keys)
        # Every detail any answer lists is in the merged list.
        offered = {(item['file'], item['id']) for option in [*result['options'], *(o for menu in result.get('tracks', []) for o in menu['options'])]
                   for item in option.get('losses', [])}
        self.assertTrue(offered <= set(keys))
        # The answers do share details (otherwise this proves nothing).
        total = sum(len(option.get('losses', [])) for option in [*result['options'], *(o for menu in result.get('tracks', []) for o in menu['options'])])
        self.assertGreater(total, len(offered))


if __name__ == '__main__':
    unittest.main()
