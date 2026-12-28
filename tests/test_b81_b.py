# B81-b: when a library package follows a remux, the remux does not rewrite the whole file to put the index in front,
# because the package's last step does it once and checks every sample (D-116, D-146, D-275). Generated clips only.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Tests for writing the whole file once (B81-b) and for the Run Log line that says why a rewrite happens."""
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(ROOT / 'tests'))
import media_fixtures as media  # noqa: E402
import mp4_edits  # noqa: E402
import remux_helper as worker  # noqa: E402
import web_optimised  # noqa: E402

library = worker.library
READY = bool(media.FFMPEG) and media.has_encoder('libx264') and bool(shutil.which('mkvmerge'))


# The top-level box names of a file, in order.
def top(path):
    with open(path, 'rb') as file:
        return [item[0] for item in library.find_boxes(file, 0, file.seek(0, 2))]


@unittest.skipUnless(READY, 'FFmpeg with x264 and MKVToolNix are needed')
class WriteOnceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        base = media.make_clip(cls.folder / 'base.mp4', media.H264, 0, seconds=3)
        cls.mkv = cls.folder / 'clip.mkv'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', base, '-map', '0', '-c', 'copy', cls.mkv)

    def remux_once(self, name, **named):
        """Run one remux to an MP4 and return (output path, the Run Log lines, the layout step's calls)."""
        output = self.folder / name
        said, calls = [], []
        real = worker.optimise_layout

        def counting(path, report, update_progress=None):
            calls.append(path)
            return real(path, report, update_progress)
        with patch.dict(os.environ, {'MEEDYA_WEB_OPTIMISED': '1'}), patch.object(worker, 'optimise_layout', counting):
            worker.remux(self.mkv, output, said.append, **named)
        return output, said, calls

    # No package follows: the remux still moves the index in front itself, exactly as before.
    def test_without_a_package_the_remux_still_sets_the_layout(self):
        output, said, calls = self.remux_once('plain.mp4')
        self.assertEqual(len(calls), 1)
        kinds = top(output)
        self.assertLess(kinds.index(b'moov'), kinds.index(b'mdat'))
        self.assertFalse(any('library package that follows' in line for line in said), said)

    # A package follows: the remux's own rewrite is skipped, the Run Log says so, and the working copy keeps its layout.
    def test_with_a_package_following_the_first_rewrite_is_skipped(self):
        output, said, calls = self.remux_once('followed.mp4', package_follows=True)
        self.assertEqual(calls, [])
        self.assertTrue(any('library package that follows' in line for line in said), said)
        kinds = top(output)
        self.assertGreater(kinds.index(b'moov'), kinds.index(b'mdat'), 'the index should still be at the end')

    # With the setting off nothing would be rewritten anyway, so no line claims the package will do it.
    def test_with_the_setting_off_no_claim_is_made(self):
        said = []
        output = self.folder / 'off.mp4'
        with patch.dict(os.environ, {'MEEDYA_WEB_OPTIMISED': '0'}):
            worker.remux(self.mkv, output, said.append, package_follows=True)
        self.assertFalse(any('library package that follows' in line for line in said), said)

    # The whole chain: skipped remux, then the package. The final file has the index in front plus the reserve, every
    # sample is the same as in the working copy, and the package's layout step ran exactly once.
    def test_the_package_makes_the_final_layout_and_checks_every_sample(self):
        working, _, calls = self.remux_once('chain.mp4', package_follows=True)
        self.assertEqual(calls, [])
        record = library.from_embedded(working, worker.probe, None)
        record['title'] = 'Changed for the package'
        folder = self.folder / 'chain-package'
        steps = []
        real = web_optimised.optimise

        def watching(path, *arguments, **named):
            steps.append(path)
            return real(path, *arguments, **named)
        with patch.dict(os.environ, {'MEEDYA_WEB_OPTIMISED': '1'}), patch.object(web_optimised, 'optimise', watching):
            library.package(working, folder, record, worker.probe, faststart=worker.layout_step())
        packaged = folder / working.name
        self.assertEqual(len(steps), 1)
        kinds = top(packaged)
        self.assertLess(kinds.index(b'moov'), kinds.index(b'mdat'))
        self.assertEqual(kinds[kinds.index(b'moov') + 1], b'free')
        self.assertGreaterEqual(mp4_edits.reserve_after_index(packaged), mp4_edits.RESERVE_VIDEO)
        # Every sample of every track is unchanged (the same fingerprints the layout step itself checks).
        self.assertEqual(mp4_edits._digest_tracks(working), mp4_edits._digest_tracks(packaged))

    # The job passes the flag only for a package of an MP4 or MOV output.
    def test_run_native_job_passes_the_flag_for_a_package(self):
        text = (ROOT / 'src' / 'engine' / 'remux_helper.py').read_text(encoding='utf-8')
        self.assertIn('package_follows=bool(package and quicktime)', text)


class ReasonTests(unittest.TestCase):
    # The reason names the size and the cause for an index at the end.
    def test_the_reason_for_an_index_at_the_end(self):
        with patch.object(mp4_edits, 'index_place', return_value='end'), \
                patch.object(mp4_edits, 'reserve_after_index', return_value=0):
            line = web_optimised.rewrite_reason('x.mp4', 256 * 1024, 4_200_000_000)
        self.assertIn('about 4.2 GB', line)
        self.assertIn('did not fit in the space after the index', line)
        self.assertIn('with the index first', line)

    # The reason for an index in front with too little spare room gives both sizes.
    def test_the_reason_for_too_little_spare_room(self):
        with patch.object(mp4_edits, 'index_place', return_value='front'), \
                patch.object(mp4_edits, 'reserve_after_index', return_value=16 * 1024):
            line = web_optimised.rewrite_reason('x.mp4', 256 * 1024, 1_000_000_000)
        self.assertIn('only 16 KB', line)
        self.assertIn('256 KB is kept', line)

    # An unreadable file gives the general sentence and never raises.
    def test_an_unreadable_file_gives_the_general_reason(self):
        with patch.object(mp4_edits, 'index_place', side_effect=OSError('x')):
            line = web_optimised.rewrite_reason('x.mp4', 256 * 1024, 1_000_000_000)
        self.assertIn('Rewriting the whole file', line)

    # optimise() says the reason once before it rewrites, and says nothing when the file is already fine.
    @unittest.skipUnless(READY, 'FFmpeg is needed')
    def test_optimise_says_why_before_rewriting(self):
        with tempfile.TemporaryDirectory() as folder:
            tail = Path(folder) / 'tail.mp4'
            base = media.make_clip(Path(folder) / 'base.mp4', media.H264, 0, seconds=2)
            media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', base, '-c', 'copy', tail)
            said = []
            self.assertEqual(web_optimised.optimise(tail, said.append, setting=True), 'done')
            self.assertEqual(len([line for line in said if line.startswith('Rewriting the whole file')]), 1, said)
            said.clear()
            self.assertEqual(web_optimised.optimise(tail, said.append, setting=True), 'already')
            self.assertEqual(said, [])


if __name__ == '__main__':
    unittest.main()
