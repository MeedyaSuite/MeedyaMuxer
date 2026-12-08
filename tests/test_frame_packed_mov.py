# Tests for frame-packed 3D layout (side by side, top and bottom) written into MOV (issues #445 and #462, work package P5).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Proves that an MKV with a left-eye-first side by side or top and bottom layout saved as MOV carries the layout in the way
macOS reads it (a 'pack' box inside the picture description's 'vexu' box, plus the 'st3d' box), that the app's own box reader
and FFprobe agree, that AVFoundation (through tools/stereocheck.swift) reports SideBySide or OverUnder where this Mac can,
and that the job is refused with a reason when the box cannot be read back. The clips are made with FFmpeg and mkvmerge."""
# Why this test exists: build 74 refused every such MKV into MOV because no layout box was known to work. A measurement on
# 8 December 2026 showed the 'pack' box does (decision 290), so the refusal was lifted and these tests keep it honest.
# shutil finds the tools; subprocess runs them; sys sets the import path; unittest is the framework; Path builds paths.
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
# The worker and the stereo helper module.
import remux_helper as worker  # noqa: E402
import video_preservation as stereo_video  # noqa: E402

# The tool path, or None.
FFPROBE = shutil.which('ffprobe')
# Layout name -> (st3d mode byte, pack word the file must carry, word AVFoundation prints, FFprobe's 'Stereo 3D' type).
LAYOUTS = {'left_right': (2, b'side', 'SideBySide', 'side by side'), 'top_bottom': (1, b'over', 'OverUnder', 'top and bottom')}
# The bare eyes box payload (left and right eye marker) the pack box follows.
EYES = b'\x00\x00\x00\x15eyes\x00\x00\x00\rstri\x00\x00\x00\x00\x03'


# Protects the guarantee that a left-first frame-packed MKV saved as MOV keeps its layout in a box macOS reads. Failure means the layout is lost, written in a form Macs ignore, or the app claims success without checking.
@unittest.skipUnless(base.FFMPEG and FFPROBE and base.MKVMERGE, 'ffmpeg, ffprobe and mkvmerge are needed')
class FramePackedMovTests(base.Refusals):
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
        # Matroska StereoMode numbers by the name FFprobe gives them (the right-first and checkerboard ones must stay refused).
        modes = {'left_right': 1, 'bottom_top': 2, 'top_bottom': 3, 'checkerboard_rl': 4, 'right_left': 11}
        # The clips by layout name.
        cls.clips = {}
        # Each layout.
        for name, number in modes.items():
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

    # Scenario: left-first side by side and top and bottom go into MOV. The picture description holds st3d, then vexu with eyes and pack. Failure means MOV is still refused or the boxes are missing or wrong.
    def test_left_first_layouts_into_mov_carry_the_pack_box(self):
        # Both layouts.
        for name, (mode, word, _, _) in LAYOUTS.items():
            # Name the layout in a failure.
            with self.subTest(layout=name):
                # Save it.
                message, output, _ = self.attempt(self.clips[name], 'mov')
                # It must be saved.
                self.assertIsNone(message)
                # The app's own box reader: the first video track's boxes and references.
                entries, references = next(iter(stereo_video.mp4_video_signals(output).values()))
                # One description, with its stereo boxes in order: st3d before vexu.
                self.assertEqual([[key for key, _ in entry] for entry in entries], [[b'st3d', b'vexu']])
                # st3d holds the layout code.
                self.assertIn((b'st3d', bytes([0, 0, 0, 0, mode])), entries[0])
                # vexu holds eyes then the 24-byte pack box with the full-box word and the layout word.
                self.assertIn((b'vexu', EYES + b'\x00\x00\x00\x18pack\x00\x00\x00\x10pkin\x00\x00\x00\x00' + word), entries[0])
                # No track references appear.
                self.assertEqual(references, ())

    # Scenario: AVFoundation reads the layout from the written MOV. Failure means the box is in a form macOS ignores. Skipped where there is no Swift compiler or macOS is older than 15.
    def test_macos_reports_the_layout_of_the_mov(self):
        # Both layouts.
        for name, (_, _, mac, _) in LAYOUTS.items():
            # Name the layout in a failure.
            with self.subTest(layout=name):
                # Save it.
                message, output, _ = self.attempt(self.clips[name], 'mov')
                # It must be saved.
                self.assertIsNone(message)
                # The Mac names the layout.
                self.assertEqual(self.mac_packing(output), [mac])

    # Scenario: FFprobe reads the written MOV as the same layout, the MOV copied to MOV keeps it, and the MOV saved to MKV gives the same StereoMode back. Failure means the layout changes on a later copy.
    def test_layout_survives_ffprobe_mov_copy_and_mkv_round_trip(self):
        # Both layouts.
        for name, (_, _, _, ffprobe_type) in LAYOUTS.items():
            # Name the layout in a failure.
            with self.subTest(layout=name):
                # Save it as MOV.
                message, mov, _ = self.attempt(self.clips[name], 'mov')
                # It must be saved.
                self.assertIsNone(message)
                # FFprobe's reading of the stereo side data.
                shown = subprocess.run([FFPROBE, '-v', 'error', '-select_streams', 'v', '-show_entries', 'stream_side_data=type', '-of', 'csv=p=0', str(mov)],
                                       capture_output=True, text=True).stdout
                # It names the layout.
                self.assertIn(ffprobe_type, shown)
                # Copy the MOV to another MOV; the boxes must be identical.
                message, copy, _ = self.attempt(mov, 'mov')
                # It must be saved.
                self.assertIsNone(message)
                # The stereo boxes are the same as the first MOV's.
                self.assertEqual(list(stereo_video.mp4_video_signals(copy).values()), list(stereo_video.mp4_video_signals(mov).values()))
                # Save the MOV as MKV.
                message, mkv, _ = self.attempt(mov, 'mkv')
                # It must be saved.
                self.assertIsNone(message)
                # The StereoMode tag as FFprobe names it.
                tag = subprocess.run([FFPROBE, '-v', 'error', '-select_streams', 'v', '-show_entries', 'stream_tags=stereo_mode', '-of', 'csv=p=0', str(mkv)],
                                     capture_output=True, text=True).stdout.strip()
                # The layout comes back.
                self.assertEqual(tag, name)

    # Scenario: the box cannot be written (simulated). The job is refused with a plain reason and nothing is left. Failure means a MOV without the layout is saved as if it were fine.
    def test_refused_when_the_pack_box_is_not_there_afterwards(self):
        # Pretend the writer did nothing.
        with patch.object(stereo_video, 'add_frame_packing', lambda *args, **kwargs: None, create=True):
            # Try a side by side clip.
            result = self.attempt(self.clips['left_right'], 'mov')
        # Split the result.
        message, output, left = result
        # The reason says the layout box is missing (this check runs after the copy, so it has no 'Nothing was saved' ending).
        self.assertIn('lost its MP4 stereo layout box', message or '')
        # Nothing was saved and no staging folder is left.
        self.assertFalse(output.exists())
        # The folder is empty.
        self.assertEqual(left, [])

    # Scenario: the other refusals still hold into MOV (right eye first, checkerboard). Failure means the lifting went too far.
    def test_other_layouts_into_mov_are_still_refused(self):
        # Right eye first and a layout with no box.
        for name, words in (('right_left', 'right eye first'), ('bottom_top', 'right eye first'), ('checkerboard_rl', 'checkerboard')):
            # Name the case in a failure.
            with self.subTest(layout=name):
                # Try it.
                self.assert_refused(self.attempt(self.clips[name], 'mov'), (words, 'Keep it as MKV'))

    # Scenario: the queue no longer greys MOV out for a left-first side by side clip. Failure means the screen hides a format that works.
    def test_queue_offers_mov_for_side_by_side(self):
        # What the app is sent when the file joins the queue.
        info = worker.queue_inspection(worker.probe(self.clips['left_right']), str(self.clips['left_right']))
        # MOV has no reason.
        self.assertEqual(info['formatErrors']['MOV'], {})


# Protects the reader that decides whether a picture description is a plain layout. Failure means a pack box that disagrees with st3d, or extra boxes, would be treated as plain.
class PlainModeTests(unittest.TestCase):
    # Build one description's stereo boxes: st3d with a mode, and a vexu holding eyes then optional extras.
    @staticmethod
    def entry(mode, tail=b''):
        # The st3d payload and the vexu payload.
        return ((b'st3d', bytes([0, 0, 0, 0, mode])), (b'vexu', EYES + tail))

    # Scenario: eyes plus a pack box that agrees with st3d is plain; one that disagrees, or holds anything else, is not. Failure means the check is too wide or too narrow.
    def test_pack_after_eyes_is_accepted_only_when_it_agrees(self):
        # The pack boxes.
        side = b'\x00\x00\x00\x18pack\x00\x00\x00\x10pkin\x00\x00\x00\x00side'
        # The top and bottom word in the same shape.
        over = side[:-4] + b'over'
        # Agreeing: side with mode 2, over with mode 1.
        self.assertEqual(stereo_video.plain_mp4_stereo_mode(([self.entry(2, side)], ())), 'left_right')
        # Top and bottom agrees with st3d mode 1.
        self.assertEqual(stereo_video.plain_mp4_stereo_mode(([self.entry(1, over)], ())), 'top_bottom')
        # Disagreeing, an unknown word, a missing full-box word, and an extra box all fail.
        self.assertIsNone(stereo_video.plain_mp4_stereo_mode(([self.entry(2, over)], ())))
        # An unknown word is not plain.
        self.assertIsNone(stereo_video.plain_mp4_stereo_mode(([self.entry(2, side[:-4] + b'xxxx')], ())))
        # A pack box with no version and flags word is not plain.
        self.assertIsNone(stereo_video.plain_mp4_stereo_mode(([self.entry(2, b'\x00\x00\x00\x14pack\x00\x00\x00\x0cpkin' + b'side')], ())))
        # An extra box after pack is not plain.
        self.assertIsNone(stereo_video.plain_mp4_stereo_mode(([self.entry(2, side + b'\x00\x00\x00\x08extr')], ())))
        # The bare form still works as before.
        self.assertEqual(stereo_video.plain_mp4_stereo_mode(([self.entry(2)], ())), 'left_right')


if __name__ == '__main__':
    # Run the tests when the file is started directly.
    unittest.main()
