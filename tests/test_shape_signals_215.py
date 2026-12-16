# Picture-shape signals inside MKV, MP4 and MOV sources (#215, D-105): found from the raw stream, kept in MP4 and MOV.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated H.264 that goes 4:3, 16:9, 4:3 inside the video itself, wrapped in MKV with FFmpeg. FFprobe shows the
container's one value for every picture of such a file, so the shapes are read from the raw stream. Nothing is played."""
# Fraction: exact rational numbers, so aspect ratios such as 4/3 compare without rounding error.
from fractions import Fraction
# Path: object-style file paths that work from any current folder.
from pathlib import Path
# shutil.which finds mkvmerge on the search path.
import shutil
# subprocess runs mkvmerge.
import subprocess
# sys: edits the import search path.
import sys
# tempfile: scratch folders that delete themselves.
import tempfile
# unittest: the standard test framework.
import unittest

# Put src/ on the import path so the worker modules load without installing anything.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Put tests/ on the path for the shared fixtures.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Test fixtures: tool paths and generators of small clips.
import media_fixtures as media
# The module under test: finds and describes picture shape changes.
import picture_shapes
# The main worker module (probe and remux).
import remux_helper as worker
# Helper that reads an MP4's video sample table.
from test_picture_shapes import video_table

# True only when FFmpeg with x264 and mkvmerge are all present.
READY = bool(media.FFMPEG and media.has_encoder('libx264') and shutil.which('mkvmerge'))


# Protects the reading of picture shapes that change inside the video stream itself (#215, D-105): the MKV wrapper
# declares one shape, the raw H.264 carries three. A failure means such changes go unnoticed, or are lost, or are not
# explained when saving again. Skipped without x264 and MKVToolNix.
@unittest.skipUnless(READY, 'FFmpeg with x264 and MKVToolNix are needed')
class ShapesInsideAContainer(unittest.TestCase):
    # Build one MKV whose video changes shape twice, for the whole class.
    @classmethod
    def setUpClass(cls):
        # Scratch folder object that cleans itself up.
        folder = tempfile.TemporaryDirectory()
        # Register the cleanup for when the class finishes.
        cls.addClassCleanup(folder.cleanup)
        # Path of the scratch folder.
        cls.folder = Path(folder.name)
        # Raw bytes of each of the three segments.
        parts = []
        # Three segments with sample aspect ratios 1:1, 4:3 and 1:1.
        for number, sar in enumerate(('1/1', '4/3', '1/1')):
            # Raw H.264 file for this segment.
            part = cls.folder / f'seg{number}.h264'
            # Encode 2 seconds at 320x180 with a keyframe every 25 pictures, two B-pictures, and closed groups
            # (open-gop=0) so segments can be glued without references across the join.
            media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
                      'testsrc2=size=320x180:rate=25:duration=2', '-vf', f'format=yuv420p,setsar={sar}', '-c:v',
                      'libx264', '-g', '25', '-bf', '2', '-x264-params', 'keyint=25:open-gop=0:log-level=error', part)
            # Keep its bytes.
            parts.append(part.read_bytes())
        # Path of the glued raw stream.
        cls.raw = cls.folder / 'sw.h264'
        # Raw H.264 can simply be concatenated: each segment brings its own parameter sets with the new shape.
        cls.raw.write_bytes(b''.join(parts))
        # Path of the MKV wrapper.
        cls.mkv = cls.folder / 'sw.mkv'
        # Wrap it, giving the raw stream a 25 fps default duration since raw H.264 has no timing.
        subprocess.run(['mkvmerge', '-q', '-o', str(cls.mkv), '--default-duration', '0:25fps', str(cls.raw)], check=True)

    # Scenario: ask for the shapes with and without reading the raw stream. Failure: the container's single value is
    # trusted and the two in-stream changes are missed, or the raw reader invents or loses a shape.
    def test_ffprobe_alone_shows_the_containers_one_shape_and_the_raw_read_shows_three(self):
        # Probe the MKV.
        movie = worker.probe(self.mkv)
        # Duration as an exact Fraction (0 if missing).
        end = Fraction(movie['format'].get('duration') or 0)
        # Without raw reading: one run covering the whole file.
        plain = picture_shapes.runs_of('ffprobe', self.mkv, 0, end)
        # ffprobe sees only the wrapper's value.
        self.assertEqual(len(plain), 1)
        # With raw reading of the H.264 stream through FFmpeg.
        raw = picture_shapes.runs_of('ffprobe', self.mkv, 0, end, raw=(media.FFMPEG, 'h264'))
        # The third item of each shape is its sample aspect ratio: 1, 4/3, 1.
        self.assertEqual([run['shape'][2] for run in raw], [Fraction(1), Fraction(4, 3), Fraction(1)])
        # Only two different shapes among the three runs.
        self.assertEqual(len(picture_shapes.distinct(raw)), 2)

    # Scenario: remux the MKV to MP4 and to MOV. Failure: the shape changes collapse into one description (a player
    # would stretch pictures), or the person is not told that the file changes shape.
    def test_remux_of_such_an_mkv_into_mp4_and_mov_writes_one_description_per_shape(self):
        # Both Apple-friendly containers.
        for extension in ('.mp4', '.mov'):
            # Report each separately.
            with self.subTest(extension=extension):
                # Collects the progress lines remux prints.
                lines = []
                # Output file for this container.
                output = self.folder / f'shapes-out{extension}'
                # Remux, sending messages to the list.
                worker.remux(self.mkv, output, lines.append)
                # Read the video table of the result.
                _, _, described, entries = video_table(output)
                # Descriptions 1 and 2 are both used.
                self.assertEqual(sorted(set(described)), [1, 2])
                # Exactly two descriptions exist.
                self.assertEqual(len(entries), 2)
                # A message about the shape change was printed.
                self.assertTrue([line for line in lines if 'changes picture shape' in line], lines)

    # Scenario: an MP4 that already holds two shape descriptions is remuxed again to MOV and MP4. Failure: the second
    # save silently flattens the shapes, or leaves partial files, or the message does not say what to do instead.
    def test_saving_a_file_with_several_descriptions_again_is_refused_for_mp4_and_mov(self):  # R19-A S3, D-105
        # First save: makes an MP4 with two descriptions.
        first = self.folder / 'two-descriptions.mp4'
        # Remux, ignoring progress messages.
        worker.remux(self.mkv, first, lambda line: None)
        # Try both destinations.
        for extension in ('.mov', '.mp4'):
            # Where the second save would go.
            target = self.folder / f'again{extension}'
            # It must raise ValueError; keep the error to read its text.
            with self.assertRaises(ValueError) as caught:
                worker.remux(first, target, lambda line: None)
            # The message names the count.
            self.assertIn('holds 2 picture shapes as separate descriptions', str(caught.exception))
            # And gives the way out.
            self.assertIn('Save it as MKV, or keep the original file.', str(caught.exception))
            # No target file was left.
            self.assertFalse(target.exists())
            # No hidden working files (names starting with a dot) remain either.
            self.assertEqual([path.name for path in self.folder.iterdir() if path.name.startswith('.')], [])

    # Scenario: save a two-description MP4 as MKV. Failure: the person is not warned that the descriptions become one
    # (#215 point 2); or an ordinary file triggers the warning wrongly.
    def test_saving_a_file_with_several_descriptions_as_mkv_still_says_so(self):  # #215 point 2
        # First save: an MP4 with two descriptions.
        first = self.folder / 'two-descriptions-mkv.mp4'
        # Remux quietly.
        worker.remux(self.mkv, first, lambda line: None)
        # Collects the messages of the second save.
        lines = []
        # The second save may fail late, which is fine here; only the early message matters.
        try:
            worker.remux(first, self.folder / 'again.mkv', lines.append)
        # Either error type is acceptable.
        except (RuntimeError, ValueError):
            pass  # the inventory check may refuse H.264 setup data it cannot carry across; the note comes first
        # The warning must have been printed before any failure.
        self.assertTrue([line for line in lines if 'holds 2 picture descriptions' in line], lines)
        # Messages for a plain save of the original MKV.
        quiet = []
        # Remux it again to MKV.
        worker.remux(self.mkv, self.folder / 'plain-again.mkv', quiet.append)
        # No description warning for an ordinary file.
        self.assertFalse([line for line in quiet if 'picture descriptions' in line])

    # Scenario: ask which shapes the options sheet would list for the MKV. Failure: the sheet shows one shape for a
    # file that has two.
    def test_the_options_sheet_lists_the_shapes_of_an_mkv(self):
        # Gather the shapes from the probe and file.
        shapes = worker.inspection_shapes(worker.probe(self.mkv), self.mkv)
        # Two distinct shapes expected.
        self.assertEqual(len(shapes), 2)


# Protects the wording of the notice shown for a file whose shape changes but whose container can declare only one
# (#215 point 6): it must not promise that players show the declared shape. A failure means the message misleads.
class NoticeWording(unittest.TestCase):
    # Scenario: two runs of different shape (16:15 then 64:45) in an MKV notice. Failure: the old, wrong sentence
    # returns or the new one is reworded.
    def test_the_mkv_notice_says_the_video_still_carries_the_change(self):  # #215 point 6
        # Two runs: 720x576 at 16:15 from 0 to 3 s, then 64:45 from 3 to 8 s.
        runs = [{'shape': (720, 576, Fraction(16, 15)), 'start': Fraction(0), 'end': Fraction(3)},
                {'shape': (720, 576, Fraction(64, 45)), 'start': Fraction(3), 'end': Fraction(8)}]
        # Build the notice for the two distinct shapes; the 1 is the number of the sample table here.
        text = picture_shapes.notice(picture_shapes.distinct(runs), 1)
        # The new wording must appear exactly.
        self.assertIn('The video itself still carries the change, so players that follow the picture\'s own signals show '
                      'each part in its own shape; most players show the declared shape.', text)
        # The old claim must be gone.
        self.assertNotIn('will show it in the declared shape', text)


# Run the tests when this file is started directly.
if __name__ == '__main__':
    # Hand over to unittest's runner.
    unittest.main()
