# What joins do with side-by-side stereo and spherical video, on generated Matroska clips (run plan P21, #74 point 3, #60).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Measured, not assumed. Real MV-HEVC (two views in one track) cannot be generated here, so that case is only checked
by described clips (tests/test_lesser_findings.py, SecondViewTests). Nothing is played."""
# Path: object-style file paths that work from any current folder.
from pathlib import Path
# subprocess runs mkvmerge to add the stereo and spherical settings.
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
# Helper that joins clips through the exact-section join path.
from test_exact_sections import sections_joined

# True only when ffmpeg, x264 and mkvmerge are all present (worker.shutil is the shutil module the worker imported).
READY = bool(media.FFMPEG) and media.has_encoder('libx264') and bool(worker.shutil.which('mkvmerge'))


# Protects what a join does with video that carries side-by-side stereo 3D or spherical (360 degree) settings: keep
# them where the output container can store them, and refuse with a reason where it cannot, so nothing is silently
# flattened. A failure means a join loses or misdescribes such video, or saves a file after it should have refused.
# Skipped without x264 and mkvmerge.
@unittest.skipUnless(READY, 'FFmpeg with x264 and MKVToolNix are needed')
class SpatialJoinTests(unittest.TestCase):
    # Make four Matroska clips once: two stereo, two spherical.
    @classmethod
    def setUpClass(cls):
        # Scratch folder object that cleans itself up.
        folder = tempfile.TemporaryDirectory()
        # Register the cleanup for when the class finishes.
        cls.addClassCleanup(folder.cleanup)
        # Path of the scratch folder.
        cls.folder = Path(folder.name)
        # Clips by label.
        cls.clips = {}
        # Two kinds: stereo mode 1 is side by side (left eye first); projection type 1 is equirectangular (360 degree
        # map) with a yaw (turn) pose of 20 degrees. The '0:' prefix means track 0.
        for label, options in (('stereo', ['--stereo-mode', '0:1']),
                               ('sphere', ['--projection-type', '0:1', '--projection-pose-yaw', '0:20'])):
            # Start the list for this kind.
            cls.clips[label] = []
            # Two clips of each kind.
            for number in range(2):
                # A plain 3 second H.264 clip.
                base = media.make_clip(cls.folder / f'{label}{number}.mp4', media.H264, number, seconds=3)
                # Where the Matroska version goes.
                clip = cls.folder / f'{label}{number}.mkv'
                # Re-wrap it as MKV, adding the stereo or projection flags.
                subprocess.run(['mkvmerge', '-q', '-o', str(clip), *options, str(base)], check=True)
                # Keep it.
                cls.clips[label].append(clip)

    # Join the two clips of one kind into the given container and return the first stream's probe record.
    # Acceptance of detail loss is set so only real refusals stop the join.
    def join(self, label, extension):
        # Output path.
        output = self.folder / f'{label}-joined.{extension}'
        # Join both whole clips (no start or end trims).
        sections_joined([(clip, None, None) for clip in self.clips[label]], output, job={'acceptDetailLoss': True})
        # The probe record of the joined file's first stream (the video).
        return worker.probe(output)['streams'][0]

    # Try a join that must be refused. Returns the refusal message; also checks that no output file was left.
    def refused(self, label, extension):
        # The test helper turns a refusal into an AssertionError.
        with self.assertRaises(AssertionError) as caught:
            self.join(label, extension)
        # Nothing was saved.
        self.assertFalse((self.folder / f'{label}-joined.{extension}').exists())
        # The message text, for the caller to check.
        return str(caught.exception)

    # Turn a stream's side data list into a dictionary keyed by the side data type name.
    def kinds(self, stream):
        return {item['side_data_type']: item for item in stream.get('side_data_list', [])}

    # Scenario: join the stereo clips into MKV, MP4 and MOV. Failure: MKV or MP4 lose the stereo marking, or MOV
    # (which cannot store it in the way used here) is saved without a refusal.
    def test_side_by_side_stereo_is_kept_in_mkv_and_mp4_and_refused_in_mov(self):
        # MKV keeps the layout, and ffprobe names it "side by side".
        self.assertEqual(self.kinds(self.join('stereo', 'mkv'))['Stereo 3D']['type'], 'side by side')
        # MP4 writes its own layout box (st3d), which the join's check reads; FFprobe shows it as unspecified.
        self.assertIn('Stereo 3D', self.kinds(self.join('stereo', 'mp4')))
        # MOV must be refused before the join starts, with the plain reason (it used to fail only after the copy, naming a lost box; #445).
        self.assertIn('cannot yet write and check the MOV layout box', self.refused('stereo', 'mov'))

    # Scenario: join the spherical clips into MKV, MP4 and MOV. Failure: MKV loses the projection or its 20 degree
    # yaw, or MP4/MOV are saved without telling the person to use MKV.
    def test_spherical_video_is_kept_in_mkv_and_refused_with_a_reason_in_mp4_and_mov(self):
        # MKV keeps the spherical mapping and the yaw of 20 degrees.
        self.assertEqual(self.kinds(self.join('sphere', 'mkv'))['Spherical Mapping']['yaw'], 20)
        # The two containers that cannot hold it.
        for extension in ('mp4', 'mov'):
            # Report each separately.
            with self.subTest(extension=extension):
                # The refusal must tell the person which container keeps the settings.
                self.assertIn('Use MKV to retain them', self.refused('sphere', extension))


# Run the tests when this file is started directly.
if __name__ == '__main__':
    # Hand over to unittest's runner.
    unittest.main()
