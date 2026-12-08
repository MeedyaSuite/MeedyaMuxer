# Tests for frame-packed 3D layout (side by side, top and bottom) written into MP4 as well as MOV (issue #471, D-294).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Proves that an MKV with a left-eye-first side by side or top and bottom layout saved as MP4 carries the same 'pack' box
inside the picture description's 'vexu' box as a MOV does, that the app's own box reader, FFprobe and AVFoundation (through
tools/stereocheck.swift, where this Mac can) agree, that MP4 round trips keep it, that the job is refused when the box cannot
be read back, and that a join of two such MKVs into MP4 carries it. The clips are made with FFmpeg and mkvmerge."""
# io captures job output; shutil finds the tools; subprocess runs them; sys sets the import path; unittest is the framework.
import io
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
# patch replaces one function for one test.
from unittest.mock import patch

# The tests folder holds the shared fixtures; make it importable.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_refusals_3d as base  # noqa: E402
import two_view_fixtures as fixtures  # noqa: E402
import remux_helper as worker  # noqa: E402
import video_preservation as stereo_video  # noqa: E402

# The tool path, or None.
FFPROBE = shutil.which('ffprobe')
# Layout name -> (st3d mode byte, pack word the file must carry, word AVFoundation prints, FFprobe's 'Stereo 3D' type).
LAYOUTS = {'left_right': (2, b'side', 'SideBySide', 'side by side'), 'top_bottom': (1, b'over', 'OverUnder', 'top and bottom')}
# The bare eyes box payload (left and right eye marker) the pack box follows.
EYES = b'\x00\x00\x00\x15eyes\x00\x00\x00\rstri\x00\x00\x00\x00\x03'


# Protects the guarantee that a left-first frame-packed MKV saved as MP4 keeps its layout in a box macOS reads. Failure means the layout is lost, written in a form Macs ignore, or the app claims success without checking.
@unittest.skipUnless(base.FFMPEG and FFPROBE and base.MKVMERGE, 'ffmpeg, ffprobe and mkvmerge are needed')
class FramePackedMp4Tests(base.Refusals):
    @classmethod
    # Makes one MKV per layout with mkvmerge --stereo-mode, once.
    def setUpClass(cls):
        # The scratch folder.
        super().setUpClass()
        # A short clip with picture and sound.
        source = cls.folder / 'base.mkv'
        # FFmpeg makes it from test sources.
        subprocess.run([base.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc=size=320x240:rate=24:duration=1',
                        '-f', 'lavfi', '-i', 'sine=d=1', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(source)], check=True)
        # The clips by layout name (StereoMode 1 is left-right, 3 is top-bottom, both left eye first).
        cls.clips = {}
        # Each layout.
        for name, number in (('left_right', 1), ('top_bottom', 3)):
            # The file for this layout.
            clip = cls.folder / f'{name}.mkv'
            # mkvmerge writes the StereoMode element.
            subprocess.run([base.MKVMERGE, '-q', '-o', str(clip), '--stereo-mode', f'0:{number}', str(source)], check=True)
            # Keep it.
            cls.clips[name] = clip

    # Read the pack word AVFoundation reports for a file; skip the test with the reason when this Mac cannot say.
    def mac_packing(self, path):
        # Build the checker once per class (skips when there is no compiler).
        if not hasattr(type(self), 'checker'):
            # Build it and remember it on the class.
            type(self).checker = fixtures.build_stereocheck(self.folder)
        # Its lines.
        lines = subprocess.run([str(self.checker), str(path)], capture_output=True, text=True).stdout.splitlines()
        # The packing line, such as 'packing 1 SideBySide'.
        words = [line.split()[2] for line in lines if line.startswith('packing ')]
        # An older macOS cannot say; skip rather than guess.
        if words == ['unavailable']:
            # Skip with the reason instead of passing without having looked.
            self.skipTest('this macOS is older than 15 and cannot report the frame-packing kind')
        # The word for the one description.
        return words

    # The stereo boxes of the first video track of a file, as (descriptions, references).
    def boxes_of(self, path):
        # The app's own reader.
        return next(iter(stereo_video.mp4_video_signals(path).values()))

    # Scenario: left-first layouts go into MP4. The description holds st3d, then vexu with eyes and pack. Failure means MP4 lacks the box macOS reads.
    def test_left_first_layouts_into_mp4_carry_the_pack_box(self):
        # Both layouts.
        for name, (mode, word, _, _) in LAYOUTS.items():
            # Name the layout in a failure.
            with self.subTest(layout=name):
                # Save it.
                message, output, _ = self.attempt(self.clips[name], 'mp4')
                # It must be saved.
                self.assertIsNone(message)
                # The boxes and references.
                entries, references = self.boxes_of(output)
                # One description, st3d before vexu.
                self.assertEqual([[key for key, _ in entry] for entry in entries], [[b'st3d', b'vexu']])
                # st3d holds the layout code.
                self.assertIn((b'st3d', bytes([0, 0, 0, 0, mode])), entries[0])
                # vexu holds eyes then the 24-byte pack box.
                self.assertIn((b'vexu', EYES + b'\x00\x00\x00\x18pack\x00\x00\x00\x10pkin\x00\x00\x00\x00' + word), entries[0])
                # No track references appear.
                self.assertEqual(references, ())

    # Scenario: AVFoundation reads the layout from the written MP4. Skipped where there is no Swift compiler or macOS is older than 15.
    def test_macos_reports_the_layout_of_the_mp4(self):
        # Both layouts.
        for name, (_, _, mac, _) in LAYOUTS.items():
            # Name the layout in a failure.
            with self.subTest(layout=name):
                # Save it.
                message, output, _ = self.attempt(self.clips[name], 'mp4')
                # It must be saved.
                self.assertIsNone(message)
                # The Mac names the layout.
                self.assertEqual(self.mac_packing(output), [mac])

    # Scenario: FFprobe names the layout, and the MP4 copied to MP4, MOV and MKV keeps it. Failure means the layout changes on a later copy.
    def test_layout_survives_ffprobe_and_mp4_round_trips(self):
        # Both layouts.
        for name, (_, _, _, ffprobe_type) in LAYOUTS.items():
            # Name the layout in a failure.
            with self.subTest(layout=name):
                # Save it as MP4.
                message, mp4, _ = self.attempt(self.clips[name], 'mp4')
                # It must be saved.
                self.assertIsNone(message)
                # FFprobe's reading of the stereo side data.
                shown = subprocess.run([FFPROBE, '-v', 'error', '-select_streams', 'v', '-show_entries', 'stream_side_data=type', '-of', 'csv=p=0', str(mp4)],
                                       capture_output=True, text=True).stdout
                # It names the layout.
                self.assertIn(ffprobe_type, shown)
                # MP4 to MP4: the stereo boxes are the same.
                message, copy, _ = self.attempt(mp4, 'mp4')
                # It must be saved.
                self.assertIsNone(message)
                # Same boxes.
                self.assertEqual(self.boxes_of(copy), self.boxes_of(mp4))
                # MP4 to MOV: the boxes are the same.
                message, mov, _ = self.attempt(mp4, 'mov')
                # It must be saved.
                self.assertIsNone(message)
                # Same boxes.
                self.assertEqual(self.boxes_of(mov), self.boxes_of(mp4))
                # MP4 to MKV: the StereoMode comes back.
                message, mkv, _ = self.attempt(mp4, 'mkv')
                # It must be saved.
                self.assertIsNone(message)
                # The StereoMode tag as FFprobe names it.
                tag = subprocess.run([FFPROBE, '-v', 'error', '-select_streams', 'v', '-show_entries', 'stream_tags=stereo_mode', '-of', 'csv=p=0', str(mkv)],
                                     capture_output=True, text=True).stdout.strip()
                # The layout comes back.
                self.assertEqual(tag, name)

    # Scenario: the box cannot be written (simulated). The job is refused with a plain reason and nothing is left. Failure means an MP4 without the layout is saved as if it were fine.
    def test_refused_when_the_pack_box_is_not_there_afterwards(self):
        # Pretend the writer did nothing.
        with patch.object(stereo_video, 'add_frame_packing', lambda *args, **kwargs: None, create=True):
            # Try a side by side clip.
            message, output, left = self.attempt(self.clips['left_right'], 'mp4')
        # The reason says the layout box is missing.
        self.assertIn('lost its MP4 stereo layout box', message or '')
        # Nothing was saved and no staging folder is left.
        self.assertFalse(output.exists())
        # The folder is empty.
        self.assertEqual(left, [])

    # Scenario: two left-first side by side MKVs are joined into MP4. The joined file carries the pack box. Failure means a join drops the layout macOS reads.
    def test_a_join_of_two_side_by_side_mkvs_into_mp4_carries_the_pack_box(self):
        # The destination.
        output = self.folder / 'joined.mp4'
        # A second, separate copy of the clip (the same file twice in a row is refused).
        second = self.folder / 'left_right_2.mkv'
        shutil.copy(self.clips['left_right'], second)
        # The job.
        job = {'sources': [str(self.clips['left_right']), str(second)], 'destination': str(output)}
        # Stub the run log, silence stdout and read the failure reason.
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO), \
                patch.object(worker, 'report_failure') as failed:
            # A failure ends with SystemExit.
            try:
                # Run the join.
                worker.run_join_job(job)
            # Keep the reason for the assertion message.
            except SystemExit:
                # Fail with it.
                self.fail(str(failed.call_args))
        # The joined file exists.
        self.assertTrue(output.exists())
        # Its description carries st3d and the pack box.
        entries, _ = self.boxes_of(output)
        # Every description.
        for entry in entries:
            # The layout box.
            self.assertIn((b'st3d', bytes([0, 0, 0, 0, 2])), entry)
            # The eyes marker and the pack box.
            self.assertIn((b'vexu', EYES + b'\x00\x00\x00\x18pack\x00\x00\x00\x10pkin\x00\x00\x00\x00side'), entry)


if __name__ == '__main__':
    # Run the tests when the file is started directly.
    unittest.main()
