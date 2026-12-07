# Review R19-A, S1: an MP4 or MOV whose one description hides picture-shape changes saves to MP4 and MOV again.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated H.264 that goes 4:3, 16:9, 4:3 inside the video itself, wrapped in MP4 with ONE description (as FFmpeg
writes it). Saving it to MP4 or MOV writes one description per shape; the stereo-box check must not call that a change."""
# Path builds file paths portably.
from pathlib import Path
# Imported but not used in this file.
import shutil
# sys.path is edited below so project modules can be imported.
import sys
# tempfile gives scratch folders that are deleted afterwards.
import tempfile
# unittest is the standard test framework.
import unittest

# Put the project's src folder first on the import path.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
# Put the tests folder on the path so the shared helpers are found.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Helper that finds FFmpeg and builds generated clips.
import media_fixtures as media
# Worker module under test: remux() converts between MP4 and MOV.
import remux_helper as worker
# Reuse another test's reader that returns the video sample-entry table (the stsd descriptions) of an MP4/MOV.
from test_picture_shapes import video_table

# True only when FFmpeg with the x264 encoder is available; otherwise the tests are skipped.
READY = bool(media.FFMPEG and media.has_encoder('libx264'))


# Test helper. Builds a raw H.264 stream of three 2-second segments whose pixel shape goes 1:1, 4:3, 1:1 inside the
# video itself. Takes the scratch folder, the encoder name and the number of B-frames (pictures that depend on later
# ones; 0 means none). Returns the path of the joined raw .h264 file. It writes files into the folder.
def three_shape_h264(folder, codec='libx264', bframes=0):
    # Collects the bytes of each encoded segment.
    parts = []
    # One pass per segment; sar is the sample aspect ratio (pixel shape) to stamp on it.
    for number, sar in enumerate(('1/1', '4/3', '1/1')):
        # File name for this segment.
        part = folder / f'seg{number}.h264'
        # Encode a 2-second 320x180 test pattern: setsar stamps the shape, -g 25 puts a key picture every 25 frames, -bf sets
        # B-frames, and open-gop=0 keeps every group closed so the segments can be joined by plain byte concatenation.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
                  'testsrc2=size=320x180:rate=25:duration=2', '-vf', f'format=yuv420p,setsar={sar}', '-c:v', codec,
                  '-g', '25', '-bf', str(bframes), '-x264-params', 'keyint=25:open-gop=0:log-level=error', part)
        # Keep this segment's bytes for joining.
        parts.append(part.read_bytes())
    # Path for the combined raw stream.
    raw = folder / 'sw.h264'
    # Concatenate the segments; raw H.264 streams can be joined end to end.
    raw.write_bytes(b''.join(parts))
    # Give the caller the combined file.
    return raw


# Protects review R19-A S1: an MP4 or MOV whose single description hides picture-shape changes must save to MP4
# and MOV again with one description per shape. Without that, the stereo-box check would call the change a loss
# and refuse an ordinary save. Skipped when FFmpeg or x264 is missing.
@unittest.skipUnless(READY, 'FFmpeg with x264 is needed')
class OneDescriptionThatChangesShape(unittest.TestCase):
    # Runs once per class so the clip is generated only once.
    @classmethod
    # Builds the shared source file with ONE description covering three shapes, as FFmpeg writes it.
    def setUpClass(cls):
        # Scratch folder shared by the tests in this class.
        folder = tempfile.TemporaryDirectory()
        # Delete it when the class finishes.
        cls.addClassCleanup(folder.cleanup)
        # Remember the folder path.
        cls.folder = Path(folder.name)
        # Generate the raw three-shape stream.
        raw = three_shape_h264(cls.folder)
        # Path of the MP4 to be created.
        cls.source = cls.folder / 'one-description.mp4'
        # Wrap the raw stream into MP4 with stream copy (-c copy, no re-encoding); -r 25 supplies the frame rate
        # because raw H.264 carries none.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-r', '25', '-f', 'h264', '-i', raw, '-c', 'copy',
                  cls.source)

    # Scenario: save the one-description source to .mp4 and .mov. Expectation: the source has 1 description, each saved
    # file has 2 (the 1:1 and 4:3 shapes), and pictures refer to descriptions 1 and 2 only. A failure means shape changes
    # are lost or the check falsely refuses the save.
    def test_saving_to_mp4_and_mov_writes_one_description_per_shape(self):
        # Read the source's description table; only the entry list is used here.
        _, _, described, entries = video_table(self.source)
        # The source really has a single description, which is the premise.
        self.assertEqual(len(entries), 1)
        # Try both target container formats.
        for extension in ('.mp4', '.mov'):
            # Report each format separately.
            with self.subTest(extension=extension):
                # Where the saved copy goes.
                output = self.folder / f'saved{extension}'
                # Run the real remux; the callback ignores progress lines.
                worker.remux(self.source, output, lambda line: None)
                # Read the saved file's table.
                _, _, described, entries = video_table(output)
                # The 1:1 and 4:3 shapes need two descriptions (the third repeats the first).
                self.assertEqual(len(entries), 2)
                # Pictures point at description 1 and 2 only, so none is orphaned.
                self.assertEqual(sorted(set(described)), [1, 2])


# Protects the user message when key pictures cannot be matched to descriptions: the file is saved as before and
# saying so tells the user nothing was changed (review R19-A M6). Skipped when FFmpeg or x264 is missing.
@unittest.skipUnless(READY, 'FFmpeg with x264 is needed')
class KeyPicturesThatCannotBeMatched(unittest.TestCase):
    # Scenario: B-frames hide the first key picture, so shapes cannot be matched; remux to MOV. Expectation: a progress
    # line says 'saved as before' for Video track 1. A failure means the user gets no explanation.
    def test_a_file_saved_as_before_says_so_to_the_user(self):  # R19-A M6
        # Private scratch folder.
        with tempfile.TemporaryDirectory() as name:
            # Path form of the folder.
            folder = Path(name)
            # Make the stream with 2 B-frames so the first key picture is hidden.
            raw = three_shape_h264(folder, bframes=2)
            # Path for the source MP4.
            source = folder / 'hidden-first-key.mp4'
            # Wrap the raw stream into MP4 without re-encoding.
            media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-r', '25', '-f', 'h264', '-i', raw, '-c', 'copy',
                      source)
            # List that collects the worker's progress lines.
            lines = []
            # Remux to MOV; lines.append receives each progress line.
            worker.remux(source, folder / 'saved.mov', lines.append)
            # At least one line must contain both phrases; 'lines' is the failure message so the actual output is shown.
            self.assertTrue([line for line in lines if 'saved as before' in line and 'Video track 1' in line], lines)


# Allow running this file directly.
if __name__ == '__main__':
    # Discover and run the tests in this module.
    unittest.main()
