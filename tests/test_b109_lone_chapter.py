# A lone chapter that starts late must cover the whole movie in MP4 and MOV (D-558).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated clips only; real FFmpeg and MKVToolNix. Nothing is played."""
# json decodes FFprobe output.
import json
# Path: file paths for the scratch folder and the src/ lookup.
from pathlib import Path
# subprocess runs FFprobe and mkvmerge.
import subprocess
# sys extends the import path.
import sys
# tempfile gives scratch folders removed after the tests.
import tempfile
# unittest is the test framework.
import unittest

# The product modules and the shared test helpers.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Builds real clips and finds the tools.
import chapter_fixtures as fx
# Finds FFmpeg.
import media_fixtures as media
# The worker whose remux() is under test.
import remux_helper as worker


# Helper: the chapters of a file as FFprobe reads them, as (title, start, end) in seconds.
def ffprobe_chapters(path):
    # FFprobe prints the chapters as JSON.
    data = json.loads(subprocess.run([fx.TOOLS['ffprobe'], '-v', 'error', '-show_chapters', '-of', 'json', str(path)],
                                     capture_output=True, text=True).stdout)
    # One tuple per chapter.
    return [(c['tags'].get('title'), float(c['start_time']), float(c['end_time'])) for c in data.get('chapters', [])]


# Helper: Matroska chapter XML for the given (start, end, title) rows, in seconds.
def chapter_xml(rows):
    # Header, then one atom per row.
    body = ''.join(
        f'<ChapterAtom><ChapterTimeStart>{start}</ChapterTimeStart><ChapterTimeEnd>{end}</ChapterTimeEnd>'
        f'<ChapterDisplay><ChapterString>{title}</ChapterString><ChapterLanguage>eng</ChapterLanguage></ChapterDisplay>'
        '</ChapterAtom>' for start, end, title in rows)
    # The whole document.
    return f'<?xml version="1.0" encoding="UTF-8"?><Chapters><EditionEntry>{body}</EditionEntry></Chapters>'


# Class: remuxes an MKV whose only chapter starts late into MP4 and MOV. The chapter must run from 0 to the end of the
# movie (D-558), the job must not fail its chapter check, and a chapter list with a following chapter is unchanged.
@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
class LoneLateChapterTests(unittest.TestCase):
    # Once per class: a scratch folder and one 8-second source clip.
    @classmethod
    def setUpClass(cls):
        # Scratch folder, removed at the end.
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)
        # The generated clip every MKV here is built from.
        cls.base = fx.clip(cls.root, 'base.mp4', seconds=8)

    # Helper: an MKV from the base clip with the given chapter rows.
    def mkv(self, name, rows):
        # mkvmerge builds it with these chapters.
        return fx.with_xml(self.root, chapter_xml(rows), name, source=self.base)

    # Scenario: one chapter "Credits" from 5 s to the end of the movie. MP4 and MOV must hold it from 0 to the movie's end.
    def test_a_lone_late_chapter_covers_the_whole_movie(self):
        # The source: one chapter starting at 5 s.
        source = self.mkv('lone.mkv', [('00:00:05.000', '00:00:08.000', 'Credits')])
        # Both container families.
        for extension in ('mp4', 'mov'):
            with self.subTest(extension=extension):
                # Remux; a failed chapter check would raise here.
                output = self.root / f'lone.{extension}'
                worker.remux(source, output, lambda _: None)
                # What the file holds.
                found = ffprobe_chapters(output)
                self.assertEqual(len(found), 1)
                title, start, end = found[0]
                self.assertEqual(title, 'Credits')
                self.assertAlmostEqual(start, 0.0, delta=0.002)
                # The end is the source chapter's end (the movie's end), not the chapter's own 3 s length.
                self.assertAlmostEqual(end, 8.0, delta=0.05)

    # Scenario: a late first chapter with another after it is unchanged: the first runs to the next start.
    def test_a_late_first_chapter_with_another_after_it_is_unchanged(self):
        # Two chapters, the first starting at 2 s.
        source = self.mkv('two.mkv', [('00:00:02.000', '00:00:05.000', 'One'), ('00:00:05.000', '00:00:08.000', 'Two')])
        output = self.root / 'two.mp4'
        worker.remux(source, output, lambda _: None)
        found = ffprobe_chapters(output)
        self.assertEqual([c[0] for c in found], ['One', 'Two'])
        self.assertAlmostEqual(found[0][1], 0.0, delta=0.002)
        self.assertAlmostEqual(found[0][2], 5.0, delta=0.002)


if __name__ == '__main__':
    unittest.main()
