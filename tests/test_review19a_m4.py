# Review R19-A, M4: a join output named like the shape step's work file no longer crashes it.
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# Purpose: protects the join across different picture shapes. That step uses a temporary work file called
# '.meedya-shape-work.mp4' (and variants). Before the fix, a user whose OUTPUT had exactly that name made the step
# overwrite or delete its own result. This test names the output that way and checks the join still succeeds.
# io.StringIO captures printed text so the test run stays quiet.
import io
# Path gives object-style file paths.
from pathlib import Path
# shutil.which finds mkvmerge on PATH.
import shutil
# sys is used to extend the import path.
import sys
# tempfile gives a throw-away folder for the clips.
import tempfile
# unittest is the standard test framework.
import unittest
# patch temporarily replaces worker functions with test doubles.
from unittest.mock import patch

# Put src/ first so the repository's worker imports.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Put tests/ on the path so sibling test modules import by name.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Helpers for making clips with FFmpeg.
import media_fixtures as media
# The worker module under test.
import remux_helper as worker
# video_table reads the picture sample table of a file's first track; what its fourth item holds is defined in picture_shapes.sample_table.
from test_picture_shapes import video_table

# True when FFmpeg has x264 and AAC (the Apple AudioToolbox encoder aac_at) and mkvmerge exists; else the class is skipped.
READY = bool(media.FFMPEG and media.has_encoder('libx264') and media.has_encoder('aac_at') and shutil.which('mkvmerge'))


# Class: the one scenario for R19-A M4. It protects that a user-chosen output name equal to the shape step's work file
# name does not crash the join or lose the result.
@unittest.skipUnless(READY, 'FFmpeg with x264, aac_at and MKVToolNix are needed')
class OutputNamedLikeTheWorkFile(unittest.TestCase):
    # Scenario: two 3 s clips with different pixel shapes (16/15 and 64/45) joined into '.meedya-shape-work.mp4'.
    # Expects no failure report, two pictures-runs in the result, and no stray '.meedya-shape-work-*' files left in the
    # folder. A failure means the join crashes on this name, or leaves work files behind.
    def test_a_shape_join_into_that_name_is_made(self):
        # A scratch folder removed afterwards.
        with tempfile.TemporaryDirectory() as name:
            # As a Path.
            folder = Path(name)
            # Two H.264 clips; the second argument is the picture-shape (sample aspect ratio) of each.
            clips = [media.make_clip(folder / f'c{n}.mp4', media.H264, n, seconds=3, sar=sar)
                     for n, sar in enumerate(('16/15', '64/45'))]
            # The output name equals the shape step's work file name.
            output = folder / '.meedya-shape-work.mp4'
            # The job, and a slot for a failure message.
            job, failed = {'sources': [str(clip) for clip in clips], 'destination': str(output)}, None
            # Silence the run log and stdout, and capture a failure report. The backslash lines need the comment above.
            with patch.object(worker, 'start_run_log', return_value=(folder / 'log', None)), \
                    patch.object(worker, 'close_run_log'), patch('sys.stdout', io.StringIO()), \
                    patch.object(worker, 'report_failure') as report:
                # The worker exits the process on failure.
                try:
                    # Run the join.
                    worker.run_join_job(job)
                # Turn the exit into a stored message.
                except SystemExit:
                    # The second argument of report_failure is the error; keep its text.
                    failed = str(report.call_args.args[1])
            # No failure.
            self.assertIsNone(failed)
            # The test expects two entries in item 3 of the table, one for each joined clip (see picture_shapes.sample_table for what an entry is).
            self.assertEqual(len(video_table(output)[3]), 2)
            # No leftover work files with the longer 'shape-work-' prefix.
            self.assertEqual([p.name for p in folder.iterdir() if p.name.startswith('.meedya-shape-work-')], [])


# Standard idiom: running this file directly runs its tests.
if __name__ == '__main__':
    # Start the unittest runner.
    unittest.main()
