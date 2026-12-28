# Joins refuse clips that mix flat and 3D, different 3D layouts, or different eye order (#446, plan P4, D-082).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Clips are generated here: a tiny H.264 clip re-wrapped as Matroska with a stereo mode set by mkvmerge. Nothing is
played. Real two-view (MV-HEVC) clips stay refused earlier and are not needed."""
# Path: object-style file paths that work from any current folder.
from pathlib import Path
# subprocess runs mkvmerge to set the stereo mode.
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
# The main worker module (probe and join).
import remux_helper as worker

# True only when ffmpeg, x264 and mkvmerge are all present.
READY = bool(media.FFMPEG) and media.has_encoder('libx264') and bool(worker.shutil.which('mkvmerge'))


# Protects joins from mixing 3D kinds. A failure means a join would accept clips whose 3D setting differs (so one clip
# would be shown wrongly), refuses clips that match, or refuses without a plain reason. Skipped without the tools.
@unittest.skipUnless(READY, 'FFmpeg with x264 and MKVToolNix are needed')
class MixedStereoJoinTests(unittest.TestCase):
    # Make the clips once: flat, side by side (left first), side by side (right first), top and bottom (left first).
    @classmethod
    def setUpClass(cls):
        # Scratch folder object that cleans itself up.
        folder = tempfile.TemporaryDirectory()
        # Register the cleanup for when the class finishes.
        cls.addClassCleanup(folder.cleanup)
        # Path of the scratch folder.
        cls.folder = Path(folder.name)
        # One plain 2 second clip to re-wrap.
        base = media.make_clip(cls.folder / 'base.mp4', media.H264, 0, seconds=2)
        # Clips by label; mkvmerge stereo mode numbers: 1 side by side left first, 11 side by side right first,
        # 3 top and bottom left first, none for a flat clip.
        cls.clips = {}
        # Make each clip as its own Matroska file.
        for label, mode in (('flat', None), ('sbs', '1'), ('sbs2', '1'), ('sbs_rl', '11'), ('tb', '3')):
            # Where this clip goes.
            clip = cls.folder / f'{label}.mkv'
            # Add the stereo option only when the clip is 3D.
            options = ['--stereo-mode', f'0:{mode}'] if mode else []
            # Re-wrap the base clip.
            subprocess.run(['mkvmerge', '-q', '-o', str(clip), *options, str(base)], check=True)
            # Keep it.
            cls.clips[label] = clip

    # Run the join's input check on the named clips; returns the probe results, or raises ValueError.
    def check(self, *labels):
        # Clip paths in the order given.
        return worker.read_join_inputs([self.clips[label] for label in labels])

    # Scenario: a flat clip with a 3D clip, either way round. Failure: the join accepts it.
    def test_flat_and_3d_are_refused(self):
        # Both orders.
        for labels in (('flat', 'sbs'), ('sbs', 'flat')):
            # Report each separately.
            with self.subTest(labels=labels):
                # Must refuse.
                with self.assertRaises(ValueError) as caught:
                    self.check(*labels)
                # The reason names the flat clip and the 3D layout in plain words.
                self.assertIn('flat (2D, one picture for both eyes)', str(caught.exception))
                self.assertIn('3D side by side', str(caught.exception))
                # And says nothing was joined.
                self.assertIn('nothing was joined', str(caught.exception))

    # Scenario: side by side with top and bottom. Failure: the join accepts it.
    def test_different_layouts_are_refused(self):
        # Must refuse.
        with self.assertRaises(ValueError) as caught:
            self.check('sbs', 'tb')
        # Both layouts are named.
        self.assertIn('3D side by side', str(caught.exception))
        self.assertIn('3D top and bottom', str(caught.exception))

    # Scenario: same layout, but left eye first against right eye first. Failure: the join accepts it.
    def test_different_eye_order_is_refused(self):
        # Must refuse.
        with self.assertRaises(ValueError) as caught:
            self.check('sbs', 'sbs_rl')
        # The message names the eye order of each clip.
        self.assertIn('with the left eye first', str(caught.exception))
        self.assertIn('with the right eye first', str(caught.exception))

    # Scenario: two clips with the same layout and eye order, and two flat clips. Failure: a matching join refused.
    def test_matching_clips_are_still_accepted(self):
        # Two side by side clips pass.
        self.assertEqual(len(self.check('sbs', 'sbs2')), 2)
        # Two flat clips pass.
        self.assertEqual(len(self.check('flat', 'flat')), 2)


# Run the tests when this file is started directly.
if __name__ == '__main__':
    # Hand over to unittest's runner.
    unittest.main()
