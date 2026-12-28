# Review R19-A and #218 minors: join advice, MPEG-2 and wording that needed a test of its own.
# Copyright © 2026 MWBM Partners. All rights reserved.
# io.StringIO gives a throw-away stdout so the worker's progress prints stay out of test output.
import io
# Path builds file paths portably.
from pathlib import Path
# shutil.which finds a command on PATH (used to detect mkvmerge).
import shutil
# sys.path is edited below so project modules can be imported.
import sys
# tempfile gives each test a private scratch folder that is deleted afterwards.
import tempfile
# unittest is the standard test framework.
import unittest
# patch swaps real functions for stand-ins inside a with-block.
from unittest.mock import patch

# Put the project's src folder first on the import path so remux_helper is found.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Put the tests folder on the path so the shared media_fixtures helper is found.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Helper that finds FFmpeg and builds small generated clips for tests.
import media_fixtures as media
# The worker module under test: join jobs and single-file remuxes.
import remux_helper as worker

# True only when FFmpeg with x264 and aac_at, and mkvmerge, are all present; otherwise the join tests are skipped.
READY = bool(media.FFMPEG and media.has_encoder('libx264') and media.has_encoder('aac_at') and shutil.which('mkvmerge'))


# Protects the advice the app gives when an MP4 join would lose a detail (#218 item 1, review R19-A minors).
# Without it a user could be told to 'agree to go on without' details that a join cannot drop, and be left stuck.
# Skipped when the media tools are missing, because clips cannot then be generated.
@unittest.skipUnless(READY, 'FFmpeg with x264, aac_at and MKVToolNix are needed')
class JoinAdvice(unittest.TestCase):
    # Scenario: two generated MP4 clips are joined to MP4 while the inventory check is forced to report a lost chroma
    # location. Expectation: the refusal says only 'Choose MKV as the output'. A failure means the user is offered a
    # way forward that does not exist for joins, or an output file is left behind.
    def test_a_join_that_would_lose_a_detail_says_only_choose_mkv(self):  # #218 item 1
        # Private scratch folder, removed when the with-block ends.
        with tempfile.TemporaryDirectory() as name:
            # Turn the folder name string into a Path for the / operator.
            folder = Path(name)
            # Make two 3-second H.264 clips, numbered so their content differs.
            clips = [media.make_clip(folder / f'c{n}.mp4', media.H264, n, seconds=3) for n in range(2)]
            # Tuple assignment: the job (input clips and destination) the app would send, and failed=None until a failure is caught.
            job, failed = {'sources': [str(clip) for clip in clips], 'destination': str(folder / 'out.mp4')}, None
            # Stub the run log, stdout, the inventory check and report_failure so nothing touches disk or screen.
            # join_inventory_check is forced to claim a video chroma location would be lost; report_failure is kept as a mock
            # to capture the message. (Comment is above the statement because the with-line is backslash-continued.)
            with patch.object(worker, 'start_run_log', return_value=(folder / 'log', None)), \
                    patch.object(worker, 'close_run_log'), patch('sys.stdout', io.StringIO()), \
                    patch.object(worker, 'join_inventory_check', return_value=['video track 1: chroma location']), \
                    patch.object(worker, 'report_failure') as report:
                # run_join_job ends a refused job with SystemExit; catch it to read the reason.
                try:
                    # Run the real join, which should refuse.
                    worker.run_join_job(job)
                # The refusal happened as expected.
                except SystemExit:
                    # args[1] of the report_failure call is the human-readable reason.
                    failed = str(report.call_args.args[1])
            # The message must name the exact detail that would be lost.
            self.assertIn('would not keep: video track 1: chroma location', failed)
            # The only advice given is to choose MKV, which can keep every detail.
            self.assertIn('Choose MKV as the output', failed)
            # Joins must not offer 'agree to go on without them', which only suits single-file saves.
            self.assertNotIn('agree to go on without them', failed)
            # A refused join must not leave an output file.
            self.assertFalse((folder / 'out.mp4').exists())


# Protects the wording of single-file messages (#218 item 7). A MOV that already states its location twice
# must not be told 'Choose MOV', because that is the format it is already in. Skipped without FFmpeg and x264.
@unittest.skipUnless(media.FFMPEG and media.has_encoder('libx264'), 'FFmpeg with x264 is needed')
class SingleFileMessages(unittest.TestCase):
    # Scenario: a generated MOV carries a location in its metadata tags, and is remuxed to MOV again. Expectation: the
    # error says 'Choose MP4, or agree to leave these out.' A failure means the advice points at the wrong format.
    def test_a_mov_that_states_its_location_twice_is_not_told_to_choose_mov(self):  # #218 item 7
        # Private scratch folder for the second test.
        with tempfile.TemporaryDirectory() as name:
            # Path form of the scratch folder.
            folder = Path(name)
            # The input file to generate.
            source = folder / 'loc.mov'
            # Generate a 2-second test pattern with FFmpeg: lavfi is its built-in synthetic source; libx264 encodes it;
            # use_metadata_tags stores the location tag in the MOV the way Apple tools do (ISO 6709 text +lat-lon/).
            media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=160x120:r=25:d=2',
                      '-c:v', 'libx264', '-metadata', 'location=+51.5074-000.1278/', '-movflags', 'use_metadata_tags',
                      source)
            # The remux is expected to refuse with a RuntimeError; the with-block captures it in 'caught'.
            with self.assertRaises(RuntimeError) as caught:
                # Remux MOV to MOV; the no-op progress callback ignores output lines.
                worker.remux(source, folder / 'again.mov', lambda line: None)
            # Take the error text for the checks below.
            message = str(caught.exception)
            # The advice must point at MP4, which can hold the detail, or at leaving it out.
            self.assertIn('Choose MP4, or agree to leave these out.', message)
            # It must not tell the user to choose the format they are already using.
            self.assertNotIn('Choose MOV', message)


# Allow running this file directly.
if __name__ == '__main__':
    # Discover and run the tests in this module.
    unittest.main()
