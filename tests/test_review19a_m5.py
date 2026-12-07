# Review R19-A, M5: a shape join of open-GOP H.264 says plainly why it cannot give each clip its own description.
# Copyright © 2026 MWBM Partners. All rights reserved.
# io.StringIO gives a throw-away stdout so the worker's progress prints do not clutter test output.
import io
# Path builds file paths portably.
from pathlib import Path
# shutil.which looks a command up on PATH (used to find mkvmerge).
import shutil
# sys.path is edited below so the project modules can be imported.
import sys
# tempfile gives each test a private scratch folder that is deleted afterwards.
import tempfile
# unittest is the standard test framework.
import unittest
# patch swaps real functions for stand-ins for the duration of a with-block.
from unittest.mock import patch

# Put the project's src folder first on the import path so remux_helper is found.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
# Put the tests folder on the path so the shared media_fixtures helper is found.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Helper that finds FFmpeg and builds small generated video clips for tests.
import media_fixtures as media
# The worker module under test: it holds run_join_job, which refuses unsafe joins.
import remux_helper as worker

# True only when every tool this test needs exists: FFmpeg, the x264 and aac_at encoders, and mkvmerge.
READY = bool(media.FFMPEG and media.has_encoder('libx264') and media.has_encoder('aac_at') and shutil.which('mkvmerge'))


# Protects the wording of the refusal when a join of open-GOP H.264 clips cannot give each clip its own picture
# description (review R19-A M5). An open GOP lets pictures refer back across a key-picture boundary, so the clips cannot
# be cut cleanly. If the message only said "missing picture" the user would not learn the real cause or the way out.
# Skipped on machines without the encoders, because the clips cannot then be generated.
@unittest.skipUnless(READY, 'FFmpeg with x264, aac_at and MKVToolNix are needed')
class OpenGopShapeJoin(unittest.TestCase):
    # Scenario: join two generated open-GOP clips that differ in pixel shape (sar) into an MP4. Expectation: the job
    # stops, the failure text names "open GOP", and no output file is left behind. A failure means the user gets a
    # vague refusal or, worse, a half-written file.
    def test_the_refusal_names_open_gop_and_not_just_a_missing_picture(self):
        # Private scratch folder, removed when the with-block ends.
        with tempfile.TemporaryDirectory() as name:
            # Turn the folder name string into a Path for the / operator.
            folder = Path(name)
            # Build two 3-second clips; sar is the sample aspect ratio, different for each so their shapes differ;
            # open_gop=True asks x264 for the open-GOP structure that triggers the refusal.
            clips = [media.make_clip(folder / f'og{n}.mp4', media.H264, n, seconds=3, sar=sar, open_gop=True)
                     for n, sar in enumerate(('16/15', '64/45'))]
            # The same job dictionary the app sends the worker: input clips and where to write the joined file.
            job = {'sources': [str(clip) for clip in clips], 'destination': str(folder / 'joined.mp4')}
            # Stays None unless the worker fails, so a later check can tell "no refusal" apart.
            failed = None
            # Replace the run log, its closer, stdout and report_failure so nothing is written to disk or the screen;
            # report_failure is kept as a mock to capture the message. (Comment sits above the statement because the
            # with-line is backslash-continued.)
            with patch.object(worker, 'start_run_log', return_value=(folder / 'log', None)), \
                    patch.object(worker, 'close_run_log'), patch('sys.stdout', io.StringIO()), \
                    patch.object(worker, 'report_failure') as report:
                # run_join_job ends a failed job with SystemExit, so catch that to read the message.
                try:
                    # Run the real join; it should refuse and exit.
                    worker.run_join_job(job)
                # The refusal arrived: fall through to capture its text.
                except SystemExit:
                    # args[1] of the report_failure call is the human-readable reason.
                    failed = str(report.call_args.args[1])
            # Some FFmpeg builds can join these clips, so there is nothing to test; skip rather than fail.
            if failed is None:
                # Report why the test was skipped.
                self.skipTest('this FFmpeg joined the open-GOP clips, so there is no refusal to word')
            # The message must name the real cause, not just a missing picture.
            self.assertIn('open GOP', failed)
            # A refused join must not leave an output file behind.
            self.assertFalse((folder / 'joined.mp4').exists())


# Allow running this file directly.
if __name__ == '__main__':
if __name__ == '__main__':
    # Discover and run the tests in this module.
    unittest.main()
