# MP2 sound into MP4 is refused at the start (#203); clips that differ only in setup data are not a picture-shape
# change (#204).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Real FFmpeg and MKVToolNix runs on generated clips."""
# Standard library imports: io.StringIO captures printed text, Path for file paths, shutil.which finds mkvmerge, subprocess runs ffmpeg,
# sys sets the import path, tempfile makes scratch folders, unittest is the framework and patch replaces functions during a call.
import io
# Path is the object-style file path.
from pathlib import Path
# shutil.which looks for the mkvmerge program.
import shutil
# subprocess runs ffmpeg to make the test clips.
import subprocess
# sys.path is edited next.
import sys
# tempfile makes the scratch folder.
import tempfile
# unittest supplies TestCase and the skip decorator.
import unittest
# patch swaps a function for a fake during one with-block.
from unittest.mock import patch

# Put the project src folder first so the code under test is imported.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Put the tests folder on the path so media_fixtures can be imported.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# media_fixtures holds shared helpers: where ffmpeg is and whether an encoder exists.
import media_fixtures as media
# remux_helper is the worker program that checks and joins clips.
import remux_helper as worker

# READY is true only when ffmpeg has the x264, x265 and MP2 encoders and MKVToolNix is installed; otherwise the class is skipped.
READY = bool(media.FFMPEG and media.has_encoder('libx265') and media.has_encoder('libx264')
             and media.has_encoder('mp2') and shutil.which('mkvmerge'))
# x265 settings that write HDR10 setup data (master display colours and light levels) into the video's setup data.
# A clip made with them has different setup data from a plain one although the picture shape is the same (#204).
HDR_PARAMETERS = ('log-level=none:keyint=24:hdr10=1:master-display=G(13250,34500)B(7500,3000)R(34000,16000)'
                  'WP(15635,16450)L(10000000,1):max-cll=1000,400:repeat-headers=0')


# Helper: write a 2 second 320x240 test clip with the given video and audio encoder arguments; raises if ffmpeg fails.
def make(path, video, audio):
    # Quiet ffmpeg with a test-pattern video and a 440 Hz sine tone, then the encoder options, then the output path.
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-nostdin', '-f', 'lavfi', '-i', 'testsrc=s=320x240:r=25:d=2',
                    '-f', 'lavfi', '-i', 'sine=f=440:d=2:r=48000', *video, *audio, str(path)], check=True)


# Tests for two join rules: MP2 sound cannot go into MP4 (#203) and clips that differ only in setup data are refused in plain words (#204).
# A failure means a join fails late with a raw FFmpeg message, leaves half-written files, or describes a setup-data difference wrongly.
@unittest.skipUnless(READY, 'FFmpeg with x264, x265 and MP2, and MKVToolNix, are needed')
class SetupAndSoundRefusalTests(unittest.TestCase):
    # Make the sample clips once for the whole class because encoding is slow.
    @classmethod
    def setUpClass(cls):
        # A scratch folder object, kept so tearDownClass can delete it.
        cls.holder = tempfile.TemporaryDirectory()
        # Keep its path.
        cls.folder = Path(cls.holder.name)
        # Two clips that both carry MP2 sound.
        for name in ('mp2a', 'mp2b'):
            # Write H.264 video with MP2 audio in an MKV.
            make(cls.folder / f'{name}.mkv', ('-c:v', 'libx264'), ('-c:a', 'mp2'))
        # A 10-bit x265 clip with ordinary setup data and AAC audio.
        make(cls.folder / 'plain.mkv', ('-c:v', 'libx265', '-x265-params', 'log-level=none:keyint=24',
                                        '-pix_fmt', 'yuv420p10le'), ('-c:a', 'aac'))
        # The same kind of clip with HDR10 setup data added, so only the setup data differs.
        make(cls.folder / 'marked.mkv', ('-c:v', 'libx265', '-x265-params', HDR_PARAMETERS,
                                         '-pix_fmt', 'yuv420p10le'), ('-c:a', 'aac'))

    # Runs once after all tests of the class.
    @classmethod
    def tearDownClass(cls):
        # Delete the scratch folder and the clips.
        cls.holder.cleanup()

    # Helper: run a join function (check or job) over the named clips into a new name; return (printed text, failure text or None).
    def job(self, function, clips, name):
        # The job dictionary as the app sends it: full paths of the clips and the destination.
        job = {'sources': [str(self.folder / clip) for clip in clips], 'destination': str(self.folder / name)}
        # A buffer for printed text and a placeholder for a failure.
        out, failed = io.StringIO(), None
        # Replace the run log and failure reporter with fakes and capture printed text so no real log is written.
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', out), \
                patch.object(worker, 'report_failure') as report:
            try:
                # Run the join function.
                function(job)
            # A failed job ends with SystemExit.
            except SystemExit:
                # Take the text handed to the failure reporter as the failure message.
                failed = str(report.call_args.args[1])
        # Return what was printed and the failure (None on success).
        return out.getvalue(), failed

    # Helper: list leftover staging files (names starting '.meedya') in the folder, which a failed job must not leave.
    def leftovers(self):
        # List the names that start with '.meedya'.
        return [path.name for path in self.folder.iterdir() if path.name.startswith('.meedya')]

    # Scenario: joining MP2 sound into MP4 is refused up front, by both the check and the job, in plain words, with nothing written. A failure means a late raw error or leftover files.
    def test_mp2_into_mp4_is_refused_before_anything_is_written(self):
        # Both the dry check and the real job must refuse.
        for function in (worker.run_join_check, worker.run_join_job):
            # Report each separately by function name.
            with self.subTest(function=function.__name__):
                # Ask for an MP4 from the two MP2 clips.
                text, failed = self.job(function, ['mp2a.mkv', 'mp2b.mkv'], 'mp2.mp4')
                # The message names the cause.
                self.assertIn('MP2 sound, which MP4 cannot keep as it is', failed)
                # And tells the user what to choose instead.
                self.assertIn('Choose MKV or MOV', failed)
                # No raw FFmpeg wording (a codec name error) may leak out.
                self.assertNotIn('codec name', failed)
                # No output file may exist.
                self.assertFalse((self.folder / 'mp2.mp4').exists())
                # No staging file may remain.
                self.assertEqual(self.leftovers(), [])

    # Scenario: the MP2 clips still join into MKV and MOV, which can hold MP2. A failure means the new refusal is too broad.
    def test_mp2_still_joins_into_mkv_and_mov(self):
        # The two containers that keep MP2.
        for extension in ('.mkv', '.mov'):
            # Report each separately.
            with self.subTest(extension=extension):
                # Run the real join.
                text, failed = self.job(worker.run_join_job, ['mp2a.mkv', 'mp2b.mkv'], f'mp2{extension}')
                # No failure; the printed text is shown if one occurs.
                self.assertIsNone(failed, text)
                # The joined file must exist.
                self.assertTrue((self.folder / f'mp2{extension}').exists())

    # Scenario: clips that differ only in setup data (extradata) are not reported as a picture shape change (#204). A failure means a harmless difference is called a shape change.
    def test_clips_that_differ_only_in_setup_data_are_not_a_shape_change(self):
        # Probe both clips the way a join does.
        movies = worker.read_join_inputs([self.folder / 'plain.mkv', self.folder / 'marked.mkv'])
        # Sanity check: the setup-data hashes of the two clips really differ.
        self.assertNotEqual(worker.join_track_signature(movies[0]['streams'][0])['extradata_hash'],
                            worker.join_track_signature(movies[1]['streams'][0])['extradata_hash'])
        # Yet no picture shape difference is found (None).
        self.assertIsNone(worker.shape_only_differences(movies))

    # Scenario: the same two clips are refused in every output with a message about setup data, not picture shape, and nothing is left behind. A failure means a wrong or confusing message.
    def test_such_clips_are_refused_in_plain_words_in_every_output(self):
        # These two state different HDR details, so MP4 and MOV refuse them too (other setup differences are joined there, D-629).
        # All three outputs.
        for extension in ('.mkv', '.mp4', '.mov'):
            # Report each separately.
            with self.subTest(extension=extension):
                # Try to join the plain and the marked clip.
                text, failed = self.job(worker.run_join_job, ['plain.mkv', 'marked.mkv'], f'setup{extension}')
                # The message names the setup data.
                self.assertIn('setup data', failed)
                # It must not say picture shape.
                self.assertNotIn('picture shape', failed)
                # No output file exists.
                self.assertFalse((self.folder / f'setup{extension}').exists())
                # No staging file remains.
                self.assertEqual(self.leftovers(), [])


# Run the tests when the file is executed directly.
if __name__ == '__main__':
    # unittest.main discovers and runs the classes above.
    unittest.main()
