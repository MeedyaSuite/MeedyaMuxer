# Review R19-A, M2 and M3: the MPEG-2 join check runs, and a join refusal names the clip and the true reason.
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# Purpose: protects refuse_container_only_shapes in the worker. A pixel shape (sample aspect ratio, the width-to-height
# of one pixel) can be written in the file wrapper (the .mov or .mp4 container) and also inside the video itself. A
# join across different shapes lifts the shape from the video, so a clip whose shape exists only in the wrapper, or
# whose two statements disagree, must be refused early with a message that names the clip and tells the truth.

"""Generated clips whose file wrapper states a pixel shape that the video itself does not state the same way."""
# Path gives object-style file paths.
from pathlib import Path
# shutil.which finds mkvmerge on PATH.
import shutil
# subprocess is faked in one test and used to run FFmpeg through the fixtures.
import subprocess
# sys is used to extend the import path.
import sys
# tempfile gives a throw-away folder for the clips.
import tempfile
# unittest is the standard test framework.
import unittest
# mock replaces a subprocess call with a fake in one test.
from unittest import mock

# Put src/ first so the repository's worker imports.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Put tests/ on the path so media_fixtures imports by name.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Helpers for running FFmpeg and checking encoders.
import media_fixtures as media
# The worker module under test.
import remux_helper as worker

# True when FFmpeg has the H.264 and MPEG-2 encoders needed to make the clips; otherwise the class is skipped.
READY = bool(media.FFMPEG and media.has_encoder('libx264') and media.has_encoder('mpeg2video'))


# Class: builds clips where the wrapper and the video state different pixel shapes, and checks the refusal rules. If
# these fail, a join could silently use the wrong shape (stretched pictures) or refuse with a misleading reason.
@unittest.skipUnless(READY, 'FFmpeg with x264 is needed')
class WrapperAndVideoDisagree(unittest.TestCase):
    # Runs once: makes three pairs of clips. Each pair is a source clip with a shape stated inside the video and a
    # remuxed copy whose wrapper says 16:9 instead.
    @classmethod
    def setUpClass(cls):
        # Temporary folder object.
        folder = tempfile.TemporaryDirectory()
        # Cleanup runs even if the setup fails later.
        cls.addClassCleanup(folder.cleanup)
        # Keep the path.
        cls.folder = Path(folder.name)
        # Shared FFmpeg arguments: a 1 s 720x576 test pattern at 25 pictures a second (PAL size).
        source = ('-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=size=720x576:rate=25', '-t', '1')
        # MPEG-2 video with a pixel shape of 16/15 stated inside the video stream.
        media.run(media.FFMPEG, *source, '-vf', 'format=yuv420p,setsar=16/15', '-c:v', 'mpeg2video',
                  cls.folder / 'inside.mpg')
        # Copy it into a MOV with -aspect 16:9, which makes the wrapper state a different shape from the video.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', cls.folder / 'inside.mpg', '-c', 'copy',
                  '-aspect', '16:9', cls.folder / 'mpeg2.mov')
        # H.264 that states a pixel shape inside, and one that states none.
        media.run(media.FFMPEG, *source, '-vf', 'format=yuv420p,setsar=16/15', '-c:v', 'libx264', cls.folder / 'in.mp4')
        # The MOV copy whose wrapper disagrees with the video's 16/15.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', cls.folder / 'in.mp4', '-c', 'copy', '-aspect',
                  '16:9', cls.folder / 'h264-differs.mov')
        # H.264 with no shape stated inside the video.
        media.run(media.FFMPEG, *source, '-vf', 'format=yuv420p', '-c:v', 'libx264', cls.folder / 'none.mp4')
        # The MOV copy whose wrapper states a shape although the video states none.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', cls.folder / 'none.mp4', '-c', 'copy',
                  '-aspect', '16:9', cls.folder / 'h264-none.mov')

    # Scenario: NTSC DVD-style MPEG-2 in MKV, in 16:9 and 4:3. Expects the refusal check to accept them, because the
    # wrapper and the video state the same shape to within a tiny rounding. A failure means valid DVD rips in MKV
    # would be wrongly refused.
    def test_ntsc_widescreen_in_mkv_is_the_same_shape_in_the_wrapper_and_the_video(self):  # R20 fix 1
        # mkvmerge stores NTSC 16:9 (720x480) as the display size 853x480: the wrapper says 853:720 and the video
        # 32:27, the same shape to within 0.04 percent. Valid DVD rips look like this.
        if not shutil.which('mkvmerge'):
            # Skip rather than fail when the tool is missing.
            self.skipTest('MKVToolNix is needed')
        # Shared FFmpeg arguments: a 1 s 720x480 pattern at 30000/1001 (NTSC) frames a second.
        source = ('-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=size=720x480:rate=30000/1001', '-t', '1')
        # A wide (16:9) and a narrow (4:3) variant.
        for name, aspect in (('w', '16:9'), ('n', '4:3')):
            # Encode MPEG-2 with the stated display aspect.
            media.run(media.FFMPEG, *source, '-vf', 'format=yuv420p', '-aspect', aspect, '-c:v', 'mpeg2video',
                      self.folder / f'{name}.mpg')
            # Wrap it in MKV with mkvmerge (-q is quiet).
            media.run('mkvmerge', '-q', '-o', self.folder / f'{name}.mkv', self.folder / f'{name}.mpg')
        # Check both variants.
        for name in ('w', 'n'):
            # The MKV file.
            clip = self.folder / f'{name}.mkv'
            # No exception means accepted.
            worker.refuse_container_only_shapes([clip], [worker.probe(clip)])

    # Helper: runs the refusal check on a list of clips whose last one is the named file (earlier ones are in.mp4,
    # so `position` sets which clip number the named file is). Expects a ValueError and returns its text.
    def refusal(self, name, position=1):
        # Fill earlier positions with in.mp4, then the clip under test.
        clips = [self.folder / 'in.mp4'] * (position - 1) + [self.folder / name]
        # The check must raise.
        with self.assertRaises(ValueError) as caught:
            # Probe every clip and run the check.
            worker.refuse_container_only_shapes(clips, [worker.probe(clip) for clip in clips])
        # Hand back the message.
        return str(caught.exception)

    # Scenario: the MPEG-2 clip whose wrapper (16:9) disagrees with the video. Expects a refusal naming mpeg2.mov. A
    # failure means the MPEG-2 check does not run (the bug M2 fixed).
    def test_an_mpeg2_clip_whose_wrapper_and_video_disagree_is_refused(self):  # M2
        # The clip's name must appear in the message.
        self.assertIn('mpeg2.mov', self.refusal('mpeg2.mov'))

    # Scenario: H.264 whose video states no shape (faked: the raw video read answers N/A) but whose wrapper does.
    # Expects the text to name clip 1, the file and the wrapper's shape (64:45). A failure means the refusal gives a
    # vague or wrong reason (the bug M3 fixed).
    def test_the_wrapper_only_reason_names_the_clip_and_its_shape(self):  # M3
        # Keep the real subprocess.run for every other call.
        real = subprocess.run

        # Fake run: answers only the raw-video read (the one given input data) with "N/A"; everything else is real.
        def video_says_nothing(command, *args, **kwargs):
            # The raw video read of the video itself: FFprobe finds no pixel shape inside it.
            if kwargs.get('input') is not None:
                # N/A is what ffprobe prints for a value it does not have.
                return subprocess.CompletedProcess(command, 0, stdout=b'N/A\n', stderr=b'')
            # Any other command runs for real.
            return real(command, *args, **kwargs)

        # Install the fake for the worker's subprocess calls.
        with mock.patch.object(worker.subprocess, 'run', video_says_nothing):
            # Run the refusal under the fake and take the text.
            text = self.refusal('h264-none.mov')
        # The exact sentence names the clip number, file and wrapper shape.
        self.assertIn('Clip 1 (h264-none.mov) states its picture shape only in its file wrapper (64:45)', text)

    # Scenario: H.264 whose wrapper (64:45) and video (16:15) both state a shape but different ones, as clip 2. Expects
    # the message to say it states one shape in the wrapper and a different one inside, and NOT to say "only in its
    # file wrapper". A failure means two statements are called wrapper-only, which is untrue.
    def test_two_different_statements_are_not_called_wrapper_only(self):  # M3
        # Clip 2 is the one under test.
        text = self.refusal('h264-differs.mov', position=2)
        # The full sentence with both shapes; the two literals are joined by implicit concatenation.
        self.assertIn('Clip 2 (h264-differs.mov) states one picture shape in its file wrapper (64:45) and a different '
                      'one inside the video (16:15)', text)
        # The wrapper-only wording must not appear.
        self.assertNotIn('only in its file wrapper', text)


# Standard idiom: running this file directly runs its tests.
if __name__ == '__main__':
    # Start the unittest runner.
    unittest.main()
