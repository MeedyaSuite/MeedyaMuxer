# Optional trim in the Remux workflow (plan docs/plans/remux-trim.md, D-154 to D-157).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Generated clips only; real FFmpeg and MKVToolNix; nothing is played and no owner file is read.

Package T1: a one-clip join, made as a step of a larger job, says where the section really began and ended.
"""
import io
from fractions import Fraction
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import media_fixtures as media
import remux_helper as worker

READY = bool(media.FFMPEG and worker.shutil.which('mkvmerge') and media.has_encoder('libx264'))


def quietly(function, *arguments, **keywords):
    """Run a worker function with its log and its progress lines out of the way."""
    with patch.object(worker, 'start_run_log', return_value=(Path(tempfile.gettempdir()) / 'remux-trim-test-log', None)), \
            patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO) as printed:
        try:
            return function(*arguments, **keywords), printed
        except SystemExit:
            raise AssertionError(printed.getvalue()[-3000:])


@unittest.skipUnless(READY, 'FFmpeg with x264 and MKVToolNix are needed')
class CutFactsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)

    def one_clip(self, extension, name='cut'):
        clip = media.make_clip(self.folder / f'{name}-clip.{extension}', media.H264, 0)
        out = self.folder / f'{name}.{extension}'
        facts, printed = quietly(worker.run_join_job, {'sources': [str(clip)], 'destination': str(out),
                                                       'trims': [{'start': '1.2', 'end': '3'}]}, nested=True, staged=True)
        return out, facts, printed

    def test_a_one_clip_cut_says_where_it_began_and_ended_in_each_container(self):
        for extension in ('mkv', 'mp4', 'mov'):
            with self.subTest(extension):
                out, facts, printed = self.one_clip(extension)
                self.assertTrue(out.is_file())
                # 1.2 s is between keyframes (one a second), so the section begins at the keyframe before it.
                self.assertEqual(facts['sections'], [{'seen': Fraction(1), 'until': Fraction(3)}])
                self.assertEqual(facts['methods'], ['keyframe'])
                # A step of a larger job never reports the whole job as finished.
                self.assertNotIn('MEEDYA_PROGRESS=1.000', printed.getvalue())

    def test_a_staged_cut_is_not_made_fast_start(self):
        with patch.object(worker, 'optimise_layout') as optimise:
            self.one_clip('mp4', 'plain')
        # The export inside the join lays out its own intermediate file; the finished cut is not laid out again.
        self.assertNotIn('plain.mp4', [call.args[0].name for call in optimise.call_args_list])


if __name__ == '__main__':
    unittest.main()
