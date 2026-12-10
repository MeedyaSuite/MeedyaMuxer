# A join reads its files fewer times (#519) and still checks every packet of the joined file.
# Copyright © 2026 MWBM Partners. All rights reserved.

# How this file fits: these tests cover the work of #519, which removes repeated reads of large files from a join without
# loosening any check, and the optional quick check of D-330. They run the real worker on small generated clips. The
# clips are made by FFmpeg test sources, never a recording of the owner's.
"""Fewer passes over the data in a join, with the same checks. Generated clips only."""
# hashlib is not needed here; io and contextlib capture what a join prints.
import contextlib
import io
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import media_fixtures as media
import remux_helper as worker

FFMPEG = media.FFMPEG
HEVC_READY = bool(FFMPEG) and media.has_encoder('libx265')


def make_hevc(path, number=0, seconds=4, sound=True, extra=''):
    """A small HEVC clip with a keyframe each second whose setup data is only in the file header."""
    command = [FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
               f'testsrc2=s=320x180:r=25:d={seconds},hue=h={number * 67 % 360}']
    if sound:
        command += ['-f', 'lavfi', '-i', f'anoisesrc=r=48000:a=0.3:seed={number + 3}:d={seconds}']
    command += ['-c:v', 'libx265', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', '-x265-params',
                'keyint=25:min-keyint=25:scenecut=0:log-level=error' + extra]
    if sound:
        command += ['-c:a', 'ac3', '-b:a', '96k']
    media.run(*command, path)
    return path


def single_view(path, filters, muxer, keyframes=True):
    """The reference: one view read on its own, as it was before the views were joined into one read."""
    chain = ','.join(part for part in ('noise=drop=not(key)' if keyframes else '', filters) if part)
    return media.run(FFMPEG, '-v', 'error', '-nostdin', '-i', path, '-map', '0:0', '-c', 'copy',
                     *(('-bsf:v', chain) if chain else ()), *muxer, '-')


@unittest.skipUnless(HEVC_READY, 'needs FFmpeg with x265')
class ViewTests(unittest.TestCase):
    """Item 1: several views of a file from one read are the same as one read each."""

    @classmethod
    def setUpClass(cls):
        cls.holder = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.holder.name)
        cls.clip = make_hevc(cls.folder / 'a.mkv', sound=False)
        cls.complete = worker.add_inband_setup(cls.clip, cls.folder / 'inband', 0)

    @classmethod
    def tearDownClass(cls):
        cls.holder.cleanup()

    def test_each_view_equals_its_own_read(self):
        asked = [(True, '', worker.FRAMEHASH), (True, 'filter_units=pass_types=33', worker.FRAMEHASH),
                 (True, 'filter_units=remove_types=32|33|34', worker.FRAMEHASH),
                 (True, 'filter_units=pass_types=39', worker.RAW_VIDEO),
                 (False, 'filter_units=pass_types=39', worker.FRAMEHASH)]
        for path in (self.clip, self.complete):
            together = worker.filtered_views(path, 0, asked)
            for (keyframes, filters, muxer), found in zip(asked, together):
                alone = single_view(path, filters, muxer, keyframes)
                if muxer == worker.RAW_VIDEO:
                    self.assertEqual(found, alone)
                else:
                    self.assertEqual(worker.framehash_column(found.decode()), worker.framehash_column(alone.decode()))

    def test_coverage_is_one_read_and_still_tells_complete_from_incomplete(self):
        calls = []
        real = worker.run
        with patch.object(worker, 'run', side_effect=lambda *a: calls.append(a) or real(*a)):
            before = worker.setup_coverage(self.clip, 0)
        self.assertEqual(sum(str(call[0]).endswith('ffmpeg') for call in calls), 1)
        self.assertFalse(worker.setup_is_complete(before))
        self.assertTrue(worker.setup_is_complete(worker.setup_coverage(self.complete, 0)))
        coverage, sei = worker.setup_coverage_and_sei(self.complete, 0)
        self.assertEqual(coverage, worker.setup_coverage(self.complete, 0))
        self.assertEqual(sei, worker.sei_packet_count(self.complete, 0))

    def test_a_changed_picture_is_still_refused(self):
        other = worker.add_inband_setup(make_hevc(self.folder / 'b.mkv', 1, sound=False), self.folder / 'other', 0)
        with self.assertRaisesRegex(ValueError, 'changed'):
            worker.verify_inband_setup(self.clip, other, 0)


if __name__ == '__main__':
    unittest.main()
