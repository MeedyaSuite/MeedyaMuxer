# Tests for build 85: a movie WITH CHAPTERS gets the IAMF sound inside it too (D-397, supersedes D-396 point 2).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Real FFmpeg and generated sources, run through run_native_job (the entry point the app uses), as in test_b84_iamf_in_movie.
What is NOT tested here: playback on a real IAMF device."""
# json reads ffprobe.
import json
# Path for folders.
from pathlib import Path
# subprocess makes sources and reads results.
import subprocess
# sys edits the import path.
import sys
# tempfile makes scratch folders.
import tempfile
# unittest is the runner; mock forces the failures.
import unittest
from unittest import mock

# The project folder, then src/ and tests/ on the import path.
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'tests'))
import remux_helper as worker
import iamf_create
import chapter_files
import chapter_save
import chapters as chapter_model
from test_iamf_create import FFMPEG
import test_b84_iamf_in_movie as b84
# The movie, job and read helpers of the build 84 tests (kept off this module's own names so they are not run again).
Base = b84.MovieJobTests


# The ffmetadata text for a list of (start ms, end ms, title or None).
def meta_text(items):
    text = ';FFMETADATA1\n'
    for start, end, title in items:
        text += f'[CHAPTER]\nTIMEBASE=1/1000\nSTART={start}\nEND={end}\n' + (f'title={title}\n' if title is not None else '')
    return text


# One test class; the sources are made per test from the base class's movie.
class ChapterIamfTests(Base):
    # Makes an MKV with the base movie's tracks and these chapters.
    def chaptered(self, name, items, seconds=None):
        meta = self.folder / (name + '.txt')
        meta.write_text(meta_text(items))
        path = self.folder / name
        subprocess.run([FFMPEG, '-v', 'error', '-y', '-i', str(self.source), '-i', str(meta), '-map', '0', '-map_chapters', '1',
                        '-c', 'copy', str(path)], check=True)
        return path

    # A job on a given source.
    def job_for(self, source, name, **changes):
        job = self.job(name, **changes)
        job['source'] = str(source)
        return job

    # The chapters as a list of (start, end, title) the way ffprobe lists them.
    @staticmethod
    def listed(path):
        return [(c['start_time'], c['end_time'], c.get('tags', {}).get('title')) for c in worker.probe(path)['chapters']]

    # The mp4 chapter document as (start ns, name, language) rows.
    @staticmethod
    def rows(path):
        document, _ = chapter_files.read_mp4(path, None)
        return [(c['start'], c['names'][0]['name'], c['names'][0]['language']) for c in chapter_model.plain_chapters(document)]

    # Checks one finished job: no failure, groups present, the IAMF check said so.
    def assert_iamf(self, code, text, target):
        self.assertIsNone(code, text[-1500:])
        self.assertIn('IAMF: checked', text)
        movie = self.read(target)
        self.assertEqual(sorted(g['type'] for g in movie['stream_groups']), ['IAMF Audio Element', 'IAMF Mix Presentation'])
        # The chapter pictures (MJPEG, if any) are not a track of the movie itself.
        self.assertEqual([s['codec_name'] for s in movie['streams'] if s['codec_type'] in ('video', 'audio') and s['codec_name'] != 'mjpeg'],
                         ['h264', 'ac3', 'aac'] + ['opus'] * 4)
        return movie

    # Scenario 1: two chapters, one MP4 with normal tracks, chapters and IAMF; the chapters equal those of the same job without IAMF.
    def test_two_chapters_and_iamf_in_one_mp4(self):
        source = self.chaptered('two.mkv', [(0, 1000, 'One'), (1000, 2000, 'Two')])
        code, text = self.run_job(self.job_for(source, 'two_iamf.mp4', iamfInMovie={'agreed': True}))
        target = self.folder / 'two_iamf.mp4'
        self.assert_iamf(code, text, target)
        code, text = self.run_job(self.job_for(source, 'two_plain.mp4'))
        self.assertIsNone(code, text[-1500:])
        plain = self.folder / 'two_plain.mp4'
        self.assertEqual(self.listed(target), self.listed(plain))
        self.assertEqual(len(self.listed(target)), 2)
        self.assertEqual(self.rows(target), self.rows(plain))
        self.assertEqual([p.name for p in self.folder.iterdir() if p.name.startswith('.')], [])

    # Scenario 2: many chapters, the first after 0, one with no title, one gap (like Prince of Egypt).
    def test_many_chapters_first_late_untitled_and_a_gap(self):
        items = []
        for number in range(28):
            start = 500 + number * 50
            # A gap of 10 ms after chapter 11 (the source is 2 seconds long).
            if number > 10:
                start += 10
            end = start + 50
            items.append((start, end, '00:00:00.750' if number == 5 else f'Chapter {number + 1}'))
        source = self.chaptered('many.mkv', items)
        code, text = self.run_job(self.job_for(source, 'many_iamf.mp4', iamfInMovie={'agreed': True}))
        target = self.folder / 'many_iamf.mp4'
        self.assert_iamf(code, text, target)
        listed = self.listed(target)
        self.assertEqual(len(listed), 28)
        self.assertEqual(float(listed[0][0]), 0.0)
        self.assertEqual(listed[5][2], 'Chapter 06')
        code, text = self.run_job(self.job_for(source, 'many_plain.mp4'))
        self.assertIsNone(code, text[-1500:])
        self.assertEqual(listed, self.listed(self.folder / 'many_plain.mp4'))
        self.assertIn(b'chpl', target.read_bytes())

    # Scenario 3: edited chapters (3 renamed, 1 removed) with IAMF: the edited names come out.
    def test_edited_chapters_with_iamf(self):
        source = self.chaptered('edit.mkv', [(0, 500, 'A'), (500, 1000, 'B'), (1000, 1500, 'C'), (1500, 2000, 'D')])
        document = {'origin': 'mp4', 'editions': [chapter_model.new_edition([
            chapter_model.new_chapter(0, [{'name': 'First', 'language': 'en'}]),
            chapter_model.new_chapter(500_000_000, [{'name': 'Second', 'language': 'en'}]),
            chapter_model.new_chapter(1_000_000_000, [{'name': 'Third', 'language': 'en'}])], default=True)]}
        code, text = self.run_job(self.job_for(source, 'edit_iamf.mp4', iamfInMovie={'agreed': True}, chapters=document,
                                               chapterPictures=False))
        target = self.folder / 'edit_iamf.mp4'
        self.assert_iamf(code, text, target)
        self.assertEqual([row[1] for row in self.rows(target)], ['First', 'Second', 'Third'])

    # Scenario 4: an MKV source with chapter pictures on gets them made; an MP4 source that already has chapter pictures keeps them.
    def test_chapter_pictures_carried_and_made(self):
        source = self.chaptered('pics.mkv', [(0, 1000, 'One'), (1000, 2000, 'Two')])
        code, text = self.run_job(self.job_for(source, 'pics_made.mp4', iamfInMovie={'agreed': True}, chapterPictures=True))
        made = self.folder / 'pics_made.mp4'
        self.assert_iamf(code, text, made)
        document, _ = chapter_files.read_mp4(made, self.folder / 'pics_out')
        self.assertTrue(all(c.get('picture') for c in chapter_model.plain_chapters(document)))
        # A normal MP4 with chapter pictures (no IAMF) becomes the source of an IAMF job: its pictures must be carried.
        code, text = self.run_job(self.job_for(source, 'pics_plain.mp4', chapterPictures=True))
        self.assertIsNone(code, text[-1500:])
        code, text = self.run_job(self.job_for(self.folder / 'pics_plain.mp4', 'pics_carried.mp4', iamfInMovie={'agreed': True},
                                               chapterPictures=False))
        carried = self.folder / 'pics_carried.mp4'
        self.assert_iamf(code, text, carried)
        self.assertIn('Carried 2 chapter picture(s)', text)
        document, _ = chapter_files.read_mp4(carried, self.folder / 'pics_out2')
        self.assertEqual(len(chapter_model.plain_chapters(document)), 2)
        self.assertTrue(all(c.get('picture') for c in chapter_model.plain_chapters(document)))

    # Scenario 5a: the chapter writer fails only while IAMF is on: the normal MP4 with chapters is made and the Run Log says why.
    def test_chapter_writer_failure_gives_the_normal_mp4(self):
        source = self.chaptered('fail.mkv', [(0, 1000, 'One'), (1000, 2000, 'Two')])
        real = chapter_save.apply_to_output
        # Fails only for a file that holds IAMF streams.
        def stumble(partial, *args, **kwargs):
            if self.read(partial).get('stream_groups'):
                raise RuntimeError('forced failure')
            return real(partial, *args, **kwargs)
        with mock.patch.object(chapter_save, 'apply_to_output', stumble):
            code, text = self.run_job(self.job_for(source, 'fail.mp4', iamfInMovie={'agreed': True}))
        self.assertIsNone(code, text[-1500:])
        self.assertIn('IAMF sound not added: the chapters could not be written beside the IAMF sound', text)
        target = self.folder / 'fail.mp4'
        self.assertEqual(self.read(target).get('stream_groups', []), [])
        self.assertEqual(len(self.listed(target)), 2)
        self.assertEqual([p.name for p in self.folder.iterdir() if p.name.startswith('.')], [])

    # Scenario 5b: the IAMF read-back fails on a chaptered source: the same fallback.
    def test_failed_iamf_check_with_chapters_gives_the_normal_mp4(self):
        source = self.chaptered('fail2.mkv', [(0, 1000, 'One'), (1000, 2000, 'Two')])
        with mock.patch.object(iamf_create, 'verify_file', return_value={'ok': False, 'problems': ['forced'], 'method': 'x',
                                                                         'lines': []}):
            code, text = self.run_job(self.job_for(source, 'fail2.mp4', iamfInMovie={'agreed': True}))
        self.assertIsNone(code, text[-1500:])
        self.assertIn('IAMF sound not added: forced', text)
        target = self.folder / 'fail2.mp4'
        self.assertEqual(self.read(target).get('stream_groups', []), [])
        self.assertEqual(len(self.listed(target)), 2)

    # Scenario 6: package: True with chapters: index in front, chapters and groups present.
    def test_package_with_chapters_and_iamf(self):
        source = self.chaptered('pack.mkv', [(0, 1000, 'One'), (1000, 2000, 'Two')])
        code, text = self.run_job(self.job_for(source, 'pack_iamf.mp4', iamfInMovie={'agreed': True}, package=True))
        target = self.folder / 'pack_iamf.mp4'
        self.assertIsNone(code, text[-1500:])
        self.assertEqual(len(self.listed(target)), 2)
        self.assertEqual(sorted(g['type'] for g in self.read(target)['stream_groups']),
                         ['IAMF Audio Element', 'IAMF Mix Presentation'])
        data = target.read_bytes()
        self.assertLess(data.find(b'moov'), data.find(b'mdat'))


# The inherited tests of the base class are not run again here (only the ones this class does not define itself).
for _name in [n for n in vars(Base) if n.startswith('test_') and n not in vars(ChapterIamfTests)]:
    # None is not collected as a test.
    setattr(ChapterIamfTests, _name, None)
# The base class is removed from this module's names, so the test runner does not run it a second time here.
del Base

if __name__ == '__main__':
    unittest.main()
