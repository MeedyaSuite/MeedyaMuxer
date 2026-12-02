# Fixes found by the triage of the open fault issues (docs/plans/triage-fixes.md). One test group per issue.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Real FFmpeg and MKVToolNix on small generated clips, in a temporary folder. Nothing is played."""
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import media_fixtures as media
import remux_helper as worker

READY = bool(media.FFMPEG) and media.has_encoder('libx264') and bool(worker.shutil.which('mkvmerge'))


@unittest.skipUnless(READY, 'FFmpeg with x264 and MKVToolNix are needed')
class TriageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.base = media.make_clip(cls.folder / 'base.mp4', media.H264, 0, seconds=4)

    def test_127_a_first_chapter_a_second_or_more_in_is_moved_to_the_start_and_said(self):
        source = media.add_text(self.base, self.folder / 'late.mkv',
                                chapters=[(1500, 3000, 'One'), (3000, 4000, 'Two')])
        for extension in ('mp4', 'mov'):
            with self.subTest(extension=extension):
                output, log = self.folder / f'late.{extension}', []
                worker.remux(source, output, log.append)
                chapters = worker.probe(output)['chapters']
                self.assertEqual([worker.user_tags(c).get('title') for c in chapters], ['One', 'Two'])
                self.assertEqual(float(chapters[0]['start_time']), 0.0)
                self.assertTrue(any('first chapter' in line and '1.500' in line for line in log), log)


if __name__ == '__main__':
    unittest.main()
