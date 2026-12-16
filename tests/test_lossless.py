# Exercise the lossless re-compression of the pictures before a keyframe.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Tests for the lossless run. The media tests need FFmpeg with x265 and are skipped without it."""
# Fraction: exact times (frame numbers over 25) without floating-point error.
from fractions import Fraction
# Path: object-style file paths that work from any current folder.
from pathlib import Path
# shutil.which finds ffmpeg and ffprobe on PATH.
import shutil
# subprocess: runs FFmpeg and ffprobe.
import subprocess
# sys: edits the import search path.
import sys
# tempfile: scratch folders for generated clips.
import tempfile
# unittest: the standard test framework.
import unittest
# patch replaces functions with stand-ins for the length of a with-block.
from unittest.mock import patch

# Put src/ on the import path so the worker modules load without installing anything.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Rules that choose how a cut starts (copy, keyframe or recompress).
import exact_starts as rules
# The module under test: lossless re-compression of the pictures before a keyframe.
import lossless
# Reads the pixel-shape (sample aspect ratio) statements out of video headers.
import picture_shapes
# The main worker module.
import remux_helper as worker

# Full paths to ffmpeg and ffprobe, or None when not installed.
FFMPEG, FFPROBE = shutil.which('ffmpeg'), shutil.which('ffprobe')
# True only when ffmpeg exists and its encoder list includes libx265 (the spaces avoid matching longer names).
X265 = bool(FFMPEG) and ' libx265 ' in subprocess.run([FFMPEG, '-hide_banner', '-encoders'], capture_output=True,
                                                     text=True).stdout


# Protects the low-level reading of HEVC packets into NAL units (the small blocks a video stream is made of) and the
# detection of per-picture data that a re-compression would lose. A failure means units are cut wrongly, or lost
# data goes unreported.
class ParsingTests(unittest.TestCase):
    # Scenario: the same unit in two packet layouts (length-prefixed as in MP4/MKV, and start-code as in .ts). A
    # failure means one layout is mis-split.
    def test_both_packet_layouts_give_the_same_units(self):
        # A made-up HEVC unit: a two-byte header (type 39, a prefix SEI message) followed by payload bytes.
        unit = bytes([39 << 1, 1, 137, 1, 7, 0x80])
        # Four-byte big-endian length followed by the unit.
        self.assertEqual(lossless.nal_units(len(unit).to_bytes(4, 'big') + unit), [unit])
        # A 00 00 00 01 start code followed by the unit.
        self.assertEqual(lossless.nal_units(b'\x00\x00\x00\x01' + unit), [unit])

    # Scenario: a 300-byte unit whose length field is 0x0000012C. A failure means a length that happens to contain a
    # start-code-like pattern is mistaken for a start code and the unit is split wrongly.
    def test_a_length_that_looks_like_a_start_code_is_read_as_a_length(self):
        # A long unit (type 1) so its length has leading zero bytes.
        unit = bytes([1 << 1, 1]) + bytes([7]) * 300
        # It must come back whole.
        self.assertEqual(lossless.nal_units(len(unit).to_bytes(4, 'big') + unit), [unit])

    # Scenario: classify units by what a re-compression would carry over or lose. A failure means data that is copied
    # is reported as lost (or the reverse), so the owner is told something false.
    def test_per_picture_data_is_named_and_old_timing_hints_are_not(self):
        # A timing message (SEI payload type 1): old timing hints are not reported.
        timing = bytes([39 << 1, 1, 1, 1, 7, 0x80])
        # A light-level message (SEI payload type 144, HDR light levels).
        light = bytes([39 << 1, 1, 144, 1, 7, 0x80])
        # A Dolby Vision per-picture unit (type 62).
        dolby = bytes([62 << 1, 1, 0])
        # Timing hints alone: nothing to report.
        self.assertEqual(lossless.carried_data([timing]), set())
        # Messages and Dolby Vision per-picture units (type 62) are copied (P12, D-077); only a second layer (63) is not.
        self.assertEqual(lossless.carried_data([light, dolby]), set())
        # A Dolby Vision second layer (type 63) is not copied.
        self.assertEqual(lossless.carried_data([bytes([63 << 1, 1, 0])]), {'Dolby Vision data'})
        # Lasting data: HDR light levels are named with their message type.
        self.assertEqual(lossless.lasting_data([timing, light]), {'HDR light levels (message type 144)'})
        # A second layer, such as the other eye of spatial video, and a unit of no known kind are lost too.
        self.assertEqual(lossless.carried_data([bytes([1 << 1, 9, 0]), bytes([48 << 1, 1, 0])]),
                         {'a second video layer', 'data of an unknown kind (unit type 48)'})


# Protects the real lossless run on generated clips: the re-compressed pictures must be bit-identical to the
# originals. Skipped without FFmpeg with x265. A failure means a cut at a non-keyframe would show altered pictures.
@unittest.skipUnless(X265 and FFPROBE, 'FFmpeg with x265 is not installed')
class RunTests(unittest.TestCase):
    # Make a 4-second 320x180 HEVC clip with an open GOP (keyframe every second, B-frames) and return its path.
    # folder/name: where; pixels: pixel format; extra: more x265 options appended as ':key=value'.
    def source(self, folder, name, pixels='yuv420p', extra=''):
        # Output path.
        path = Path(folder, name)
        # Generate a test picture, encode as HEVC with the fixed keyframe pattern, raise on failure (check=True).
        subprocess.run([FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=25:d=4', '-c:v',
                        'libx265', '-x265-params', f'log-level=none:keyint=25:min-keyint=25:scenecut=0:bframes=3:'
                        f'open-gop=1{extra}', '-pix_fmt', pixels, str(path)], check=True, capture_output=True)
        # Hand back the file.
        return path

    # Produce the lossless run for a start at the given picture number. Returns (the plan, the run file path).
    def encode(self, folder, source, frame_number):
        # Probe the clip.
        movie = worker.probe(source)
        # The video stream.
        video = movie['streams'][0]
        # Per-picture packet information.
        packets = worker.read_clip_packets(source)
        # Start time in seconds (frame numbers count from 1, the clip runs at 25 a second).
        start = Fraction(frame_number - 1, 25)
        # Ask the rules how to start here.
        choice = rules.choose_start_method(video, '.mkv', packets[0], start, None)
        # A start between keyframes must need re-compression.
        self.assertEqual(choice['method'], 'recompress')
        # Plan which pictures are re-compressed.
        plan = worker.plan_exact_start(packets, 0, start, None, set(), choice)
        # A working folder for this source.
        work = Path(folder, f'work-{source.name}')
        # Create it.
        work.mkdir()
        # Encode the run: from the keyframe time plus the clip's earliest picture time.
        run = lossless.encode_lossless_run(FFMPEG, FFPROBE, worker.probe, source, video, plan, work, Fraction(1, 25),
                                           Fraction((frame_number - 1) // 25) + min(p['pts'] for p in packets[0]))
        # The plan and the encoded file.
        return plan, run

    # Return the list of per-picture hashes (framemd5) of a video file, in display order.
    def frames(self, path):
        # Decode every picture and print an MD5 for each; check=True raises on failure.
        output = subprocess.run([FFMPEG, '-v', 'error', '-i', str(path), '-f', 'framemd5', '-'],
                                capture_output=True, text=True, check=True).stdout
        # Keep only the digest of each picture.
        return [digest for _, digest in lossless.picture_hashes(output)]

    # Scenario: the same clip in MKV, MP4 (10-bit) and MPEG-TS. A failure means re-compressed pictures differ from
    # the originals for some container or bit depth.
    def test_runs_are_identical_from_several_containers(self):
        # Scratch folder.
        with tempfile.TemporaryDirectory() as folder:
            # Three containers with their pixel formats.
            for name, pixels in (('a.mkv', 'yuv420p'), ('b.mp4', 'yuv420p10le'), ('c.ts', 'yuv420p')):
                # Make the source.
                source = self.source(folder, name, pixels)
                # Re-compress from picture 33 (a few pictures after the keyframe at picture 26).
                plan, run = self.encode(folder, source, 33)
                # Original pictures from index 32 for as many as were re-compressed.
                expected = self.frames(source)[32:32 + len(plan['recompress'])]
                # The run must match them exactly; the name identifies the container on failure.
                self.assertEqual(self.frames(run), expected, name)
                # Guard: there must be pictures to compare.
                self.assertGreater(len(expected), 0)

    # Scenario: a video that states a 64:45 pixel shape inside its headers while the container says something else.
    # A failure means the new pictures state the container's shape (or none), not the video's own.
    def test_the_run_states_exactly_the_pixel_shape_the_video_states(self):  # #215 point 3
        # Scratch folder.
        with tempfile.TemporaryDirectory() as folder:
            # The final source path.
            path = Path(folder, 'sar.mkv')
            # Encode a clip whose video headers state sample aspect ratio 64:45.
            subprocess.run([FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=25:d=4', '-vf',
                            'setsar=64/45', '-c:v', 'libx265', '-x265-params', 'log-level=none:keyint=25:min-keyint=25:'
                            'scenecut=0:bframes=3:open-gop=1', '-pix_fmt', 'yuv420p', str(Path(folder, 'a.mkv'))],
                           check=True, capture_output=True)
            # The container is made to say 1:1 while the video keeps stating 64:45.
            subprocess.run([FFMPEG, '-v', 'error', '-y', '-i', str(Path(folder, 'a.mkv')), '-c', 'copy', '-aspect',
                            '16:9', str(path)], check=True, capture_output=True)
            # Confirm the container's value differs from the video's.
            self.assertNotEqual(worker.probe(path)['streams'][0]['sample_aspect_ratio'], '64:45')
            # Make the lossless run.
            plan, run = self.encode(folder, path, 33)
            # Read the pixel shape stated in the run's video headers (-of csv=p=0 prints bare values).
            stated = subprocess.run([FFPROBE, '-v', 'error', '-select_streams', 'v:0', '-show_entries',
                                     'stream=sample_aspect_ratio', '-of', 'csv=p=0', str(run)], capture_output=True,
                                    text=True).stdout.strip().strip(',')
            # It must be the video's own 64:45.
            self.assertEqual(stated, '64:45')

    # Scenario: sabotage the reference hashes so they never match. A failure means a mismatch is not caught and a
    # wrong picture could be accepted silently.
    def test_a_different_picture_is_caught(self):
        # Scratch folder.
        with tempfile.TemporaryDirectory() as folder:
            # A plain test clip.
            source = self.source(folder, 'd.mkv')
            # Save the real function to restore it.
            original = lossless.reference_hashes
            # Replace it with one that returns an all-zero hash for every picture.
            lossless.reference_hashes = lambda *a: ['0' * 32] * len(a[4])
            # Always restore the real function afterwards.
            try:
                # The comparison must fail with a "not identical" error.
                with self.assertRaisesRegex(ValueError, 'not identical'):
                    self.encode(folder, source, 33)
            # Restore even when the assertion fails.
            finally:
                lossless.reference_hashes = original


# Every kind of statement a source can make about its pixel shape: (name, x265 option, what the headers then say).
# The three numbers are (aspect_ratio_idc, sar_width, sar_height): idc 0 means unspecified, 1 to 16 select a table
# entry, and 255 means an explicit width and height pair follows.
STATEMENTS = (
    ('nothing', '', (0, 0, 0)),
    ('table entry 1', ':sar=1', (1, 0, 0)),
    ('table entry 13, 160:99', ':sar=13', (13, 0, 0)),
    ('table entry 14, 4:3', ':sar=14', (14, 0, 0)),
    ('pair 64:45', ':sar=64\\:45', (255, 64, 45)),
    ('pair 118:81', ':sar=118\\:81', (255, 118, 81)),
    ('pair 128:90, not reduced', ':sar=128\\:90', (255, 128, 90)),
    ('pair 4:3 written as a pair', ':sar=04\\:3', (255, 4, 3)),
    ('pair 34364:34627', ':sar=34364\\:34627', (255, 34364, 34627)),
    ('pair 5760:4739', ':sar=5760\\:4739', (255, 5760, 4739)),
)


# Protects the translation of a pixel-shape statement into the encoder's option text. A failure means the encoder
# is told the wrong shape, or an impossible statement is not refused.
class StatementTests(unittest.TestCase):
    # Scenario: convert statements and feed impossible ones. A failure means wrong option text, or a statement that
    # cannot be written is accepted.
    def test_what_the_encoder_is_told(self):
        # Unspecified gives no option.
        self.assertEqual(lossless.x265_aspect((0, 0, 0)), '')
        # A table entry gives its number.
        self.assertEqual(lossless.x265_aspect((13, 0, 0)), 'sar=13')
        # An explicit pair keeps leading zeros as written and escapes the colon.
        self.assertEqual(lossless.x265_aspect((255, 4, 3)), 'sar=04\\:3')
        # Large pair values are written unchanged.
        self.assertEqual(lossless.x265_aspect((255, 34364, 34627)), 'sar=34364\\:34627')
        # Zero width or height with idc 255, an unused table entry, and a number between are all unwritable.
        for statement in ((255, 0, 1), (255, 1, 0), (17, 0, 0), (254, 4, 3)):
            # The error text says the statement cannot be written.
            with self.assertRaisesRegex(ValueError, 'cannot be written'):
                lossless.x265_aspect(statement)


# Protects exact reproduction of pixel-shape statements in the re-compressed pictures (#309, D-144). Skipped without
# FFmpeg with x265. A failure means players could stretch the re-compressed pictures differently from the rest.
@unittest.skipUnless(X265 and FFPROBE, 'FFmpeg with x265 is not installed')
class PixelShapeTests(unittest.TestCase):  # #309, D-144
    # Reuse RunTests.encode as a method of this class (it only needs self.assertEqual).
    encode = RunTests.encode

    # Make a clip whose video headers state exactly what the x265 option says; optionally set a different shape in
    # the container. Returns the path of the file to use as the source.
    def stated(self, folder, name, option, container=None):
        # setsar=0: FFmpeg passes no shape of its own, so the headers state only what the option says.
        path = Path(folder, f'{name}-raw.mkv')
        # Encode with the option appended to the x265 parameters.
        subprocess.run([FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=25:d=4', '-vf',
                        'setsar=0', '-c:v', 'libx265', '-x265-params', 'log-level=none:keyint=25:min-keyint=25:'
                        f'scenecut=0:bframes=3:open-gop=1{option}', '-pix_fmt', 'yuv420p', str(path)], check=True,
                       capture_output=True)
        # No container shape wanted: use the file as it is.
        if not container:
            return path
        # Where the container-adjusted copy goes.
        shaped = Path(folder, f'{name}.mkv')
        # Copy the streams and set a display aspect ratio in the container only.
        subprocess.run([FFMPEG, '-v', 'error', '-y', '-i', str(path), '-c', 'copy', '-aspect', container, str(shaped)],
                       check=True, capture_output=True)
        # Use the copy.
        return shaped

    # Scenario: for every statement in the table, compare the headers before and after re-compression. A failure
    # means some statement is changed, normalised or lost.
    def test_every_statement_is_written_again_exactly(self):
        # Number each table row so file names are unique.
        for number, (name, option, statement) in enumerate(STATEMENTS):
            # One sub-result per row, each with its own scratch folder (two context managers in one with-statement).
            with self.subTest(name), tempfile.TemporaryDirectory() as folder:
                # Make the source with that statement.
                source = self.stated(folder, f's{number}', option)
                # The source must really state it (a set, because every keyframe repeats it).
                self.assertEqual(set(lossless.aspect_signals(FFMPEG, source, 0)), {statement})
                # Re-compress from picture 33.
                plan, run = self.encode(folder, source, 33)
                # The run must state the identical thing.
                self.assertEqual(set(lossless.aspect_signals(FFMPEG, run, 0)), {statement})

    # Scenario: a container that states a different shape than the video, for "nothing" and for "pair 118:81". A
    # failure means the container's value leaks into the re-compressed pictures.
    def test_the_containers_value_does_not_leak_into_the_new_pictures(self):
        # Two rows of the table: index 0 and index 5.
        for name, option, statement in (STATEMENTS[0], STATEMENTS[5]):
            # One sub-result per row with its own scratch folder.
            with self.subTest(name), tempfile.TemporaryDirectory() as folder:
                # Make the source with a 16:9 container shape.
                source = self.stated(folder, 'leak', option, container='16:9')
                # The container's value must differ from the video's pair (proves the setup is meaningful).
                self.assertNotEqual(worker.probe(source)['streams'][0].get('sample_aspect_ratio'),
                                    f'{statement[1]}:{statement[2]}')
                # Re-compress.
                plan, run = self.encode(folder, source, 33)
                # The run must state only the video's own statement.
                self.assertEqual(set(lossless.aspect_signals(FFMPEG, run, 0)), {statement})

    # Scenario: make the encoder be told a different shape than the source states. A failure means the mismatch
    # check does not run and the wrong shape could be saved.
    def test_another_statement_is_refused(self):
        # Scratch folder.
        with tempfile.TemporaryDirectory() as folder:
            # A source stating 118:81.
            source = self.stated(folder, 'control', ':sar=118\\:81')
            # Force the encoder option to a different shape (sar=1).
            with patch.object(lossless, 'x265_aspect', lambda statement: 'sar=1'):
                # The check after encoding must refuse the result.
                with self.assertRaisesRegex(ValueError, 'differ in sample aspect ratio'):
                    self.encode(folder, source, 33)

    # Scenario: make reading the whole file an error. A failure means the shape check reads the entire video instead
    # of just the keyframes' headers, which would be very slow on long files.
    def test_only_the_keyframes_headers_are_read_for_the_shape(self):
        # Scratch folder.
        with tempfile.TemporaryDirectory() as folder:
            # A source stating 118:81.
            source = self.stated(folder, 'quick', ':sar=118\\:81')
            # Make the whole-file reader raise if it is ever called.
            with patch.object(picture_shapes, 'runs_of', side_effect=AssertionError('the whole file was read')):
                # The run must still succeed.
                self.encode(folder, source, 33)

    # Scenario: the pre-check forecast for a normal source, then for one whose statement the encoder cannot write.
    # A failure means the owner is not asked before an unwritable shape forces a different start method.
    def test_the_check_predicts_what_cannot_be_written_and_asks(self):
        # Scratch folder.
        with tempfile.TemporaryDirectory() as folder:
            # A source stating table entry 1.
            source = self.stated(folder, 'reserved', ':sar=1')
            # Probe it.
            movie = worker.probe(source)
            # The video stream.
            video = movie['streams'][0]
            # Packet information for the first clip.
            packets = worker.read_clip_packets(source)[0]
            # Choose a start between keyframes (32/25 seconds).
            choice = rules.choose_start_method(video, '.mkv', packets, Fraction(32, 25), None)
            # Normally re-compression is forecast.
            self.assertEqual(worker.recompression_forecast(source, video, packets, choice, 0)['method'], 'recompress')
            # Pretend the source states table entry 200, which does not exist.
            with patch.object(lossless, 'aspect_signals', return_value=[(200, 0, 0)]):
                # Forecast again.
                changed = worker.recompression_forecast(source, video, packets, choice, 0)
            # The method falls back to keyframe and the owner is asked.
            self.assertEqual((changed['method'], changed['ask']), ('keyframe', True))
            # The message explains why.
            self.assertIn('a pixel shape statement the encoder cannot write', changed['message'])
            # A 16-bit 4:4:4 source cannot be written by the lossless encoder either.
            self.assertEqual(lossless.unwritable_setup(FFMPEG, source, 0, packets[0]['pts'], Fraction(0),
                                                       Fraction(1, 25), 'yuv444p16le'),
                             {'a pixel format the lossless encoder cannot write'})


# Protects the wording of the notices shown when an exact start fails its check (#169). A failure means the owner
# is not told that the start failed, how many frames repeat, or that the join would play pictures twice.
class FailureWordsTests(unittest.TestCase):
    # Scenario: build the per-clip notice and the whole-join summary. A failure means a warning word, the count of
    # repeated frames, or the "play twice" advice is missing or shown for the first clip where it cannot apply.
    def test_a_failed_start_says_so_and_how_much_repeats(self):
        # A start wanted at picture 40 that fell back to the keyframe at 12, i.e. 28 pictures early.
        choice = {'wanted': 40, 'first_key': 12, 'method': 'recompress'}
        # The notice for clip 2 (index 1).
        notice = worker.exact_start_notice(1, Path('b.mkv'), choice, 'The re-compressed pictures differ.')
        # These phrases must all appear.
        for words in ('checked and FAILED', 'starts 28 frame(s) early', 'play twice'):
            # Each is present.
            self.assertIn(words, notice)
        # The first clip (index 0) cannot play pictures twice, so that advice must not appear.
        self.assertNotIn('play twice', worker.exact_start_notice(0, Path('a.mkv'), choice, 'x'))
        # A summary over two clips where the second fell back.
        summary = worker.failed_starts_summary(['copy', 'recompress'], ['copy', 'keyframe'], [None, choice])
        # These phrases must all appear.
        for words in ('WARNING', 'FAILED', 'clip 2 starts 28 frame(s) early', 'repeat'):
            # Each is present.
            self.assertIn(words, summary)
        # When nothing fell back there is no summary.
        self.assertIsNone(worker.failed_starts_summary(['recompress'], ['recompress'], [choice]))


# Run the tests when this file is executed directly.
if __name__ == '__main__':
    # Start the unittest runner.
    unittest.main()
