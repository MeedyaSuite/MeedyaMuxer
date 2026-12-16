# Check time code tracks across remuxes (run plan P26: #77 F3).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Real FFmpeg on a generated MOV with a QuickTime time code track: to MKV, MP4 and MOV and back. The start time
is read back from the output. Nothing is played, and the time code's use by an editing program is not tested."""
# Standard-library imports used below: json parses ffprobe output, Path builds file
# names, subprocess runs ffprobe, sys sets the import path, tempfile makes a throwaway
# folder and unittest is the test framework.
import json
# Path gives object-style file names that work the same on every platform.
from pathlib import Path
# Used to run ffprobe and read its JSON report.
import subprocess
# Used only to extend sys.path so the project modules can be imported.
import sys
# Used to create a temporary folder that holds the generated test movies.
import tempfile
# The test framework: classes, assertions and skip decorators.
import unittest

# Put the project's src folder first on the import path so 'import remux_helper' finds the code under test.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Put the tests folder on the path so the shared media_fixtures helper can be imported.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Shared helpers: the FFmpeg path, encoder checks and a command runner.
import media_fixtures as media
# The code under test: the remux worker (remux, timecode_losses, predicted_detail_loss).
import remux_helper as worker

# The start time code written into the test movie: hours:minutes:seconds:frames.
CODE = '01:02:03:04'


# Helper: runs ffprobe on a file and reports where its time code lives.
# Input: a file path. Output: (time code tag on the video, number of 'tmcd' time code
# tracks, list of the time code tag on each such track). Raises CalledProcessError if
# ffprobe fails. Side effect: runs one ffprobe process.
def code_of(path):
    """(time code on the video, number of time code tracks) read from a file."""
    # Run ffprobe with JSON output and parse it; check=True turns a tool failure into an exception.
    movie = json.loads(subprocess.run(
        # ffprobe sits next to ffmpeg, so its path is derived by swapping the name; -show_streams lists every stream.
        [media.FFMPEG.replace('ffmpeg', 'ffprobe'), '-v', 'error', '-show_streams', '-of', 'json', str(path)],
        # Capture the output as text and keep only standard output (the JSON).
        capture_output=True, text=True, check=True).stdout)
    # Take the first video stream; the time code tag is stored on it. next() raises StopIteration if there is none, which would fail the test.
    video = next(s for s in movie['streams'] if s['codec_type'] == 'video')
    # 'tmcd' is the QuickTime time code track type; collect every such track.
    tracks = [s for s in movie['streams'] if s.get('codec_tag_string') == 'tmcd']
    # Lower-case the tag names, because containers differ in how they capitalise 'timecode'.
    tags = {key.lower(): value for key, value in video.get('tags', {}).items()}
    # Return the video's time code tag (or None), then the number of time code tracks,
    # then each track's own time code tag (lower-cased key lookup again).
    return tags.get('timecode'), len(tracks), [{k.lower(): v for k, v in t.get('tags', {}).items()}.get('timecode')
                                                for t in tracks]


# Protects: time code tracks and tags survive remuxing between MKV, MP4 and MOV, and that
# details that cannot be kept (a reel name in MP4) are named instead of dropped silently.
# Why: losing a start time code breaks editing software that conforms footage by it.
# The class is skipped when FFmpeg or the x264 encoder is missing, so a failure here
# is a real behaviour change, not a missing tool.
@unittest.skipUnless(media.FFMPEG and media.has_encoder('libx264'), 'FFmpeg with x264 is needed')
class TimecodeTests(unittest.TestCase):
    @classmethod
    # Runs once before the tests: builds the two source movies they share, to save encoding time.
    def setUpClass(cls):
        # Create a temporary folder object; it deletes itself when cleaned up.
        folder = tempfile.TemporaryDirectory()
        # Register deletion of the folder after the last test in the class, even if setup fails later.
        cls.addClassCleanup(folder.cleanup)
        # Keep the folder path on the class so every test can write outputs there.
        cls.folder = Path(folder.name)
        # Path of the main source: a MOV with video, audio, a title and a time code track.
        cls.mov = cls.folder / 'rich.mov'
        # Generate a 2-second 320x180, 25 fps test pattern as the video input (lavfi = FFmpeg's built-in generator); -y overwrites, -nostdin stops FFmpeg reading the terminal.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=25:d=2',
                  # Add a 2-second sine tone as audio, encode H.264 and AAC, and write CODE as the start time code (which makes a MOV time code track).
                  '-f', 'lavfi', '-i', 'sine=d=2', '-c:v', 'libx264', '-c:a', 'aac', '-timecode', CODE,
                  # Add a title tag, so the source has ordinary metadata too, and write to the output path.
                  '-metadata', 'title=TC', cls.mov)
        # No time code track, but the video states one.
        # Path of the second source: a tag on the video stream only, no time code track.
        cls.tagged = cls.folder / 'tagged.mov'
        # Same generated video as above, but no audio and no -timecode option.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=25:d=2',
                  # Set a 'timecode' tag directly on the first video stream (10:00:00:00) without creating a time code track.
                  '-c:v', 'libx264', '-metadata:s:v:0', 'timecode=10:00:00:00', cls.tagged)

    # Helper: lists every 'reel_name' tag in a file (on the video for MKV, on the time code track for MOV).
    # Input: a path. Output: a list of values, empty if none. Runs ffprobe.
    def reel(self, path):
        """The reel name of a file: on the video (MKV) or on its time code track (MOV)."""
        # Same ffprobe call as code_of: JSON report of every stream.
        movie = json.loads(subprocess.run(
            # Derive the ffprobe path from the ffmpeg path and ask for stream details as JSON.
            [media.FFMPEG.replace('ffmpeg', 'ffprobe'), '-v', 'error', '-show_streams', '-of', 'json', str(path)],
            # Capture standard output as text and raise if ffprobe fails.
            capture_output=True, text=True, check=True).stdout)
        # Walk every tag of every stream (nested list comprehension)...
        return [value for stream in movie['streams'] for key, value in stream.get('tags', {}).items()
                # ...and keep the values whose tag name is reel_name, ignoring case.
                if key.lower() == 'reel_name']

    # Scenario: a MOV whose time code track has a reel name (the camera tape/roll label).
    # MKV and MOV must keep it, MP4 must refuse and say the reel name would be lost, and
    # once the user agrees the remux must go ahead and still report the loss in its forecast.
    # A failure means a reel name could vanish silently, or a loss is not offered for approval.
    def test_a_reel_name_is_carried_or_named_as_a_loss(self):
        # Background from the issue: the track used to be dropped whenever its time code matched the video's, taking the reel name with it.
        # #177 point 3: the track was dropped whenever its time code matched the video's, with the reel name.
        # Path of the reel-name source file.
        source = self.folder / 'reelsource.mov'
        # Generate the same 2-second test video again.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=25:d=2',
                  # Encode H.264, set the time code, and put reel_name=A001C002 on the video stream (which FFmpeg writes to the time code track in MOV).
                  '-c:v', 'libx264', '-timecode', CODE, '-metadata:s:v:0', 'reel_name=A001C002', source)
        # Check the source really carries the reel name, so the later checks are meaningful.
        self.assertEqual(self.reel(source), ['A001C002'])
        # These two containers can hold a reel name, so the remux must keep it.
        for extension in ('mkv', 'mov'):
            # subTest reports each extension separately instead of stopping at the first failure.
            with self.subTest(extension=extension):
                # Remux to this container and read the reel name back; it must be unchanged.
                self.assertEqual(self.reel(self.remux(source, f'reel.{extension}')), ['A001C002'])
        # MP4 has nowhere to store a reel name, so remuxing without approval must raise.
        with self.assertRaises(RuntimeError) as caught:
            # Attempt the MP4 remux with no accepted losses.
            self.remux(source, 'reel.mp4')
        # The error must name the exact detail that would be lost, so the user can decide.
        self.assertIn('reel name (A001C002)', str(caught.exception))
        # Path for the second MP4 attempt, made after the loss is accepted.
        output = self.folder / 'reel-agreed.mp4'
        # Simulate the user accepting this exact loss (the worker's approval state is global).
        worker.detail_approval.update(accepted={'time code track 2: reel name (A001C002)'}, confirm=None)
        # Reset the global approval state after the test so it cannot leak into other tests.
        self.addCleanup(worker.detail_approval.update, accepted=set(), confirm=None)
        # Run the remux with a do-nothing progress callback; it must now succeed.
        worker.remux(source, output, lambda _: None)
        # Even with the reel name dropped by agreement, the start time code must survive.
        self.assertEqual(code_of(output)[0], CODE)
        # The loss forecast for MP4 must list the same loss string the user accepted...
        self.assertIn('time code track 2: reel name (A001C002)',
                      # ...as computed from the source file for an MP4 target with no options.
                      worker.predicted_detail_loss(source, {'MP4': {}})['MP4'])

    # Scenario: a time code track carries a tag the code has no rule for ('odd').
    # It must be named as a loss, not ignored. A failure means unknown data could be
    # dropped without the user being told. No FFmpeg is run: the stream list is hand-made.
    def test_an_unknown_tag_of_the_time_code_track_is_named(self):
        # A fake ffprobe report: stream 0 is the video with a time code tag...
        movie = {'streams': [{'index': 0, 'codec_type': 'video', 'tags': {'timecode': CODE}},
                             # ...and stream 1 is a time code track (type 'tmcd')...
                             {'index': 1, 'codec_type': 'data', 'codec_tag_string': 'tmcd',
                              # ...whose tags include the known ones (timecode, language, handler_name) and one unknown 'odd'.
                              'tags': {'timecode': CODE, 'language': 'eng', 'handler_name': 'x', 'odd': '1'}}]}
        # Only the unknown tag is reported, numbered by the track's 1-based position (stream 1 is 'track 2').
        self.assertEqual(worker.timecode_losses(movie, '.mov'), ['time code track 2: odd'])

    # Helper: remuxes a file into the class folder under the given name (the extension picks the container).
    # Returns the output path. Raises whatever the worker raises.
    def remux(self, source, name):
        # Build the output path inside the temporary folder.
        output = self.folder / name
        # Run the real remux; the lambda ignores progress messages.
        worker.remux(source, output, lambda _: None)
        # Hand the output path back so the caller can inspect it.
        return output

    # Scenario: look at the generated source itself. A failure means the fixture is wrong
    # (FFmpeg did not make a time code track), so every later test would be meaningless.
    def test_the_source_has_a_time_code_track(self):
        # Expect the video tag, exactly one time code track, and that track carrying the same code.
        self.assertEqual(code_of(self.mov), (CODE, 1, [CODE]))

    # Scenario: MOV to MKV, MP4 and MOV, then every result on to every container again.
    # Protects the time code through two hops. A failure means a conversion loses the start
    # time or makes or loses a time code track in the wrong container.
    def test_a_mov_with_a_time_code_track_goes_to_every_output_and_back(self):
        # First hop: dictionary comprehension that remuxes the source to each container.
        outputs = {extension: self.remux(self.mov, f'tc.{extension}') for extension in ('mkv', 'mp4', 'mov')}
        # Expectation: MKV has no time code track type, so the code lives only as a tag.
        # MKV holds the time code as a tag of the video. MP4 and MOV hold it as the track again.
        # MKV result: tag kept, zero time code tracks.
        self.assertEqual(code_of(outputs['mkv']), (CODE, 0, []))
        # The two QuickTime-family containers...
        for extension in ('mp4', 'mov'):
            # ...must rebuild the track with the same code; the extension is the failure message.
            self.assertEqual(code_of(outputs[extension]), (CODE, 1, [CODE]), extension)
        # Second hop: take each first-hop result...
        for first, path in outputs.items():
            # ...and convert it to every container again.
            for extension in ('mkv', 'mp4', 'mov'):
                # Report each of the nine routes separately.
                with self.subTest(first=first, then=extension):
                    # Do the second remux; the name is unique per route so files do not overwrite each other.
                    again = self.remux(path, f'back-{first}.{extension}')
                    # The video's time code tag must still equal the original.
                    self.assertEqual(code_of(again)[0], CODE)
                    # Track count must follow the container: none in MKV, one in MP4 and MOV.
                    self.assertEqual(code_of(again)[1], 0 if extension == 'mkv' else 1)

    # Scenario: the source has a time code tag on the video but no time code track.
    # A failure means such a tag is dropped by one of the three containers.
    def test_a_time_code_stated_only_by_the_video_is_kept(self):
        # Try every output container.
        for extension in ('mkv', 'mp4', 'mov'):
            # Report each container separately.
            with self.subTest(extension=extension):
                # Remux the tag-only source and check the tag value is unchanged.
                self.assertEqual(code_of(self.remux(self.tagged, f'tagged-out.{extension}'))[0], '10:00:00:00')


# Lets the file be run directly with python3 as well as through unittest discovery.
if __name__ == '__main__':
    unittest.main()
