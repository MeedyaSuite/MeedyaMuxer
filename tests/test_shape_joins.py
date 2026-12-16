# Joining clips of different picture shapes into MP4 and MOV (P38, E.1 step 14, D-049, D-087).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Real FFmpeg and MKVToolNix runs on generated clips. Apple's reader is asked when swiftc is there."""
# io.StringIO captures what the join job prints.
import io
# json decodes the MEEDYA_JOIN_CHECK result line.
import json
# Path: object-style file paths that work from any current folder.
from pathlib import Path
# re pulls the pixel-shape numbers out of Apple's text report.
import re
# shutil.which finds the media tools on the search path.
import shutil
# subprocess runs ffmpeg and the Apple checker.
import subprocess
# sys: edits the import search path and replaces standard output.
import sys
# tempfile: scratch folder for the generated clips.
import tempfile
# unittest: the standard test framework.
import unittest
# patch replaces functions with stand-ins for the length of a with-block.
from unittest.mock import patch

# Put src/ on the import path so the worker modules load without installing anything.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Put tests/ on the path for the shared fixtures.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Fixtures that make television-style transport stream recordings.
import broadcast_fixtures as fixtures
# Library code with the MP4 atom reader used to examine the output.
import library_metadata as library
# The module that decides and writes picture shape (aspect ratio) data.
import picture_shapes
# The main worker module containing the join job functions.
import remux_helper as worker
# Shared helpers from the picture shape tests: the Swift checker source, swiftc path, and MP4 table readers.
from test_picture_shapes import CHECKER, SWIFTC, packet_count, video_table

# Truthy only when ffmpeg, ffprobe and mkvmerge are all installed (a and b and c gives the last one's value).
FFMPEG = shutil.which('ffmpeg') and shutil.which('ffprobe') and shutil.which('mkvmerge')


# Make a 2 second clip of 720x576 test picture plus a sine tone, in the given aspect and video codec, and save it to
# path. Inputs: output path, '4:3' or '16:9', and 'mpeg2video' or anything else (treated as H.264). Raises
# CalledProcessError if ffmpeg fails.
def make_clip(path, aspect, codec):
    # MPEG-2 declares the display aspect directly; H.264 uses a sample aspect ratio (SAR) filter instead:
    # 16/15 gives 4:3 and 64/45 gives 16:9 on a 720x576 picture.
    video = ('-c:v', 'mpeg2video', '-b:v', '2M', '-aspect', aspect) if codec == 'mpeg2video' else (
        '-c:v', 'libx264', '-vf', 'setsar=' + ('16/15' if aspect == '4:3' else '64/45'))
    # Generate picture and sound from ffmpeg's built-in sources, encode the sound as AC-3, write to the path.
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-nostdin', '-f', 'lavfi', '-i', 'testsrc=s=720x576:r=25:d=2',
                    '-f', 'lavfi', '-i', 'sine=f=440:d=2:r=48000', *video, '-c:a', 'ac3', str(path)], check=True)


# Protects joining clips whose pictures have different shapes (4:3 and 16:9) into MP4 and MOV: each clip must keep its
# own shape through a second sample description, MKV must be refused because it can declare only one shape, and trims
# must still work (P38, D-049, D-087). A failure means pictures are stretched, or a bad join is saved. Skipped without
# FFmpeg and MKVToolNix.
@unittest.skipUnless(FFMPEG, 'FFmpeg and MKVToolNix are needed')
class ShapeJoinTests(unittest.TestCase):
    # Make every clip once for the whole class, since encoding is slow.
    @classmethod
    def setUpClass(cls):
        # Scratch folder object that cleans itself up.
        cls.holder = tempfile.TemporaryDirectory()
        # Path of the scratch folder.
        cls.folder = Path(cls.holder.name)
        # Two codecs...
        for codec in ('mpeg2video', 'h264'):
            # ...times two shapes gives four clips.
            for aspect in ('4:3', '16:9'):
                # Name them like mpeg2video-43.mkv and h264-16.mkv.
                make_clip(cls.folder / f'{codec}-{"43" if aspect == "4:3" else "16"}.mkv', aspect, codec)
        # Two television-style recordings of different shapes for the transport stream case.
        fixtures.make_recording(cls.folder / 'a43.ts', seconds=2, aspect='4:3')
        fixtures.make_recording(cls.folder / 'b169.ts', seconds=2, aspect='16:9')
        # No Apple checker unless the build below succeeds.
        cls.tool = None
        # Only try when swiftc exists.
        if SWIFTC:
            # Where the compiled checker goes.
            cls.tool = cls.folder / 'shapecheck'
            # Compile Apple's-reader checker with optimisation and a scratch module cache.
            built = subprocess.run([SWIFTC, '-O', '-module-cache-path', str(cls.folder / 'cache'), str(CHECKER), '-o',
                                    str(cls.tool)], capture_output=True, text=True)
            # A failed build just disables the Apple test; it must not fail the class.
            if built.returncode:
                cls.tool = None

    # Remove the scratch folder after the last test.
    @classmethod
    def tearDownClass(cls):
        cls.holder.cleanup()

    # Run one worker job function on named clips with its logging and failure reporting stubbed out. Inputs: the
    # function (run_join_job or run_join_check), clip file names inside the scratch folder, the output name, and
    # optional per-clip trims. Returns (text printed, failure message or None).
    def job(self, function, clips, name, trims=None):
        # The job description the worker normally reads from its caller: full source paths and the destination.
        job = {'sources': [str(self.folder / clip) for clip in clips], 'destination': str(self.folder / name)}
        # Add trims only when given.
        if trims:
            job['trims'] = trims
        # Buffer that captures everything the job prints.
        out = io.StringIO()
        # Stays None unless the job exits through report_failure.
        failed = None
        # Stub the run log (so none is written outside the scratch folder), its closer, standard output, and the
        # failure reporter, whose call is inspected below.
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', out), \
                patch.object(worker, 'report_failure') as report:
            # A failing job calls report_failure and then raises SystemExit.
            try:
                function(job)
            except SystemExit:
                # The failure text is the second argument of the reporter call.
                failed = str(report.call_args.args[1])
        # Hand back what was printed and any failure text.
        return out.getvalue(), failed

    # Check an output file's video track holds two sample descriptions with the right shapes. Inputs: the file, and
    # how many pictures the first and second clip contributed. Fails the test if the structure is wrong.
    def check_shapes(self, output, first, second):
        # Read the MP4's video sample table: sizes of each picture, which description each uses, and the entries.
        _, sizes, described, entries = video_table(output)
        # Exactly two sample descriptions (one per shape).
        self.assertEqual(len(entries), 2)
        # Pictures use descriptions 1 and 2 only.
        self.assertEqual(sorted(set(described)), [1, 2])
        # The first picture uses description 1 (first clip's shape)...
        self.assertEqual(described[0], 1)
        # ...and the last uses description 2 (second clip's shape).
        self.assertEqual(described[-1], 2)
        # No picture was lost or added by the join.
        self.assertEqual(len(sizes), first + second)
        # For each description, skip its fixed header and pull out the pasp (pixel aspect ratio) box.
        pasp = [dict(library.atoms(payload[picture_shapes.PAYLOAD_HEAD:])).get(b'pasp') for _, payload in entries]
        # struct is imported here because only this check needs it.
        import struct
        # Each pasp holds two big-endian 32-bit numbers: 16/15 for the 4:3 clip and 64/45 for the 16:9 clip.
        self.assertEqual([struct.unpack('>II', box) for box in pasp], [(16, 15), (64, 45)])

    # Scenario: join a 4:3 and a 16:9 clip into MP4 and MOV for both codecs. Failure: a shape is lost or stretched,
    # the join does not verify, or temporary .meedya files are left behind.
    def test_each_clips_shape_is_kept_in_mp4_and_mov(self):
        # Both codecs...
        for codec in ('mpeg2video', 'h264'):
            # ...and both Apple-friendly containers.
            for extension in ('.mp4', '.mov'):
                # Report each combination separately.
                with self.subTest(codec=codec, extension=extension):
                    # Run the real join job.
                    text, failed = self.job(worker.run_join_job, [f'{codec}-43.mkv', f'{codec}-16.mkv'],
                                            f'{codec}-joined{extension}')
                    # No failure; the printed text is shown if there is one.
                    self.assertIsNone(failed, text)
                    # The job's own success line.
                    self.assertIn('Joined and verified 2 clip(s)', text)
                    # The output must show both shapes, with picture counts equal to the two inputs.
                    self.check_shapes(self.folder / f'{codec}-joined{extension}',
                                      packet_count(self.folder / f'{codec}-43.mkv'),
                                      packet_count(self.folder / f'{codec}-16.mkv'))
        # No hidden working files (names starting .meedya) may remain in the folder.
        self.assertEqual([path.name for path in self.folder.iterdir() if path.name.startswith('.meedya')], [])

    # Scenario: ask Apple's own media reader (through the compiled Swift checker) what shape each part of a joined MOV
    # has. Failure: the file passes our own checks but Apple's players would show the wrong shape or fail to decode.
    def test_apple_follows_the_change_in_a_join(self):
        # Skip when the checker could not be built.
        if self.tool is None:
            self.skipTest('swiftc is not installed')
        # Both codecs.
        for codec in ('mpeg2video', 'h264'):
            # Output file for this codec.
            out = self.folder / f'{codec}-apple.mov'
            # Join the two clips (failures show up in the checks below).
            self.job(worker.run_join_job, [f'{codec}-43.mkv', f'{codec}-16.mkv'], out.name)
            # Run the checker on the file; allow 2 minutes.
            text = subprocess.run([str(self.tool), str(out)], capture_output=True, text=True, timeout=120).stdout
            # Its report has a "passthrough:" part (descriptions) and a "decoded:" part (decode result).
            descriptions, decoded = text.split('passthrough:')[1].split('decoded:')
            # The first decoded line must say error=nil, meaning Apple decoded without error.
            self.assertIn('error=nil', decoded.splitlines()[0])
            # Collect the (horizontal, vertical) pixel spacing numbers from the descriptions.
            shapes = [(int(h), int(v)) for h, v in re.findall(r'HorizontalSpacing = (\d+);\s+VerticalSpacing = (\d+)',
                                                              descriptions)]
            # Apple must see 16:15 then 64:45, the same two shapes.
            self.assertEqual(shapes, [(16, 15), (64, 45)])

    # Scenario: two television transport stream recordings of different shapes join into MOV. Failure: broadcast
    # recordings (which store shape differently from MKV clips) lose a shape.
    def test_television_recordings_of_two_shapes_join_to_mov(self):
        # Run the join.
        text, failed = self.job(worker.run_join_job, ['a43.ts', 'b169.ts'], 'tv-joined.mov')
        # It must succeed.
        self.assertIsNone(failed, text)
        # Both shapes must be present, with the right picture counts.
        self.check_shapes(self.folder / 'tv-joined.mov', packet_count(self.folder / 'a43.ts'),
                          packet_count(self.folder / 'b169.ts'))

    # Scenario: the same two-shape join asked for as MKV. Failure: a file that would show one shape wrongly is
    # saved, or the person is not told why it was refused.
    def test_mkv_is_refused_with_the_reason_and_nothing_is_saved(self):
        # Run the join with an MKV destination.
        text, failed = self.job(worker.run_join_job, ['mpeg2video-43.mkv', 'mpeg2video-16.mkv'], 'refused.mkv')
        # The failure text must give the reason.
        self.assertIn('MKV can declare only one picture shape', failed)
        # And no output file may exist.
        self.assertFalse((self.folder / 'refused.mkv').exists())

    # Scenario: join with the first clip trimmed to start at 0.5 s and the second to end at 1.5 s. Failure: trims
    # are ignored or break the second sample description.
    def test_start_and_end_times_are_carried_across_a_change_of_shape(self):
        # Both codecs.
        for codec in ('mpeg2video', 'h264'):
            # Report each separately.
            with self.subTest(codec=codec):
                # Run the join with one trim entry per clip.
                text, failed = self.job(worker.run_join_job, [f'{codec}-43.mkv', f'{codec}-16.mkv'],
                                        f'{codec}-trimmed.mp4', [{'start': '0.5'}, {'end': '1.5'}])
                # It must succeed.
                self.assertIsNone(failed, text)
                # Output file of this run.
                output = self.folder / f'{codec}-trimmed.mp4'
                # Read its video table.
                _, sizes, described, entries = video_table(output)
                # Both shape descriptions are still used.
                self.assertEqual(sorted(set(described)), [1, 2])
                # Trimming removed pictures, so there are fewer than the two full clips hold.
                self.assertLess(len(sizes), packet_count(self.folder / f'{codec}-43.mkv')
                                + packet_count(self.folder / f'{codec}-16.mkv'))
        # No working files left behind.
        self.assertEqual([path.name for path in self.folder.iterdir() if path.name.startswith('.meedya')], [])

    # Scenario: run the dry-run check for MP4 (should be ready) and MKV (should say why not). Failure: the app's
    # Join window would show the wrong ready state before the person starts.
    def test_the_join_check_is_ready_for_mp4_and_says_why_not_for_mkv(self):
        # Check a join to MP4.
        text, failed = self.job(worker.run_join_check, ['mpeg2video-43.mkv', 'mpeg2video-16.mkv'], 'x.mp4')
        # No failure.
        self.assertIsNone(failed, text)
        # Find the result line the app reads.
        line = next(line for line in text.splitlines() if line.startswith('MEEDYA_JOIN_CHECK='))
        # Its JSON part (after the first '=') must say ready.
        self.assertTrue(json.loads(line.split('=', 1)[1])['ready'])
        # Check the same join to MKV.
        text, failed = self.job(worker.run_join_check, ['mpeg2video-43.mkv', 'mpeg2video-16.mkv'], 'x.mkv')
        # It must fail with the one-shape reason.
        self.assertIn('MKV can declare only one picture shape', failed)

    # Scenario: a clip that differs in more than shape (here a different codec from the first clip) is added.
    # Failure: the shape-join allowance is too loose and unrelated clips are glued together.
    def test_clips_that_differ_in_more_than_shape_are_still_refused(self):
        # Make an H.264 16:9 clip to pair with the MPEG-2 4:3 clip.
        make_clip(self.folder / 'other.mkv', '16:9', 'h264')
        # Try to join them into MP4.
        text, failed = self.job(worker.run_join_job, ['mpeg2video-43.mkv', 'other.mkv'], 'other.mp4')
        # Some failure text must be reported.
        self.assertTrue(failed)
        # And nothing may be saved.
        self.assertFalse((self.folder / 'other.mp4').exists())


# Run the tests when this file is started directly.
if __name__ == '__main__':
    # Hand over to unittest's runner.
    unittest.main()
