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
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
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

    # D-398 (a): the source's last chapter runs 20 ms past the end of the movie: the chapter writer cuts it there, the job is
    # accepted with IAMF and the Run Log says so once.
    def test_last_chapter_a_little_past_the_end_is_accepted(self):
        source = self.chaptered('past.mkv', [(0, 1000, 'One'), (1000, 2020, 'Two')])
        code, text = self.run_job(self.job_for(source, 'past.mp4', iamfInMovie={'agreed': True}))
        target = self.folder / 'past.mp4'
        self.assert_iamf(code, text, target)
        self.assertEqual(text.count('was cut at the end of the movie'), 1, text[-1500:])
        self.assertEqual(len(self.listed(target)), 2)
        self.assertNotIn('IAMF sound not added', text)

    # D-398 (a): far past the end (here 150 ms) is still not accepted: the normal MP4 is made and the Run Log says why.
    def test_last_chapter_far_past_the_end_still_falls_back(self):
        source = self.chaptered('far.mkv', [(0, 1000, 'One'), (1000, 2150, 'Two')])
        code, text = self.run_job(self.job_for(source, 'far.mp4', iamfInMovie={'agreed': True}))
        self.assertIsNone(code, text[-1500:])
        self.assertIn('IAMF sound not added', text)
        self.assertNotIn('was cut at the end of the movie', text)
        self.assertEqual(self.read(self.folder / 'far.mp4').get('stream_groups', []), [])

    # The rule on its own: only a cut of more than 2 ms and at most 20 ms is accepted, and the wanted list then expects the
    # written end.
    def test_accept_last_chapter_cut_rule(self):
        def chapter(end):
            return {'start_time': '1.000000', 'end_time': end}
        for past, accepted in (('2.001', False), ('2.003', True), ('2.020', True), ('2.021', False)):
            with self.subTest(end=past):
                wanted = [chapter(past)]
                line = worker.accept_last_chapter_cut(wanted, [chapter('2.000')])
                self.assertEqual(line is not None, accepted)
                self.assertEqual(wanted[0]['end_time'], '2.000' if accepted else past)
        self.assertIsNone(worker.accept_last_chapter_cut([], []))
        self.assertIsNone(worker.accept_last_chapter_cut([chapter('2.010')], []))

    # D-398 (b): a refusal that has nothing to do with IAMF fails at once with its own message: no second run without IAMF.
    def test_chapter_refusals_fail_at_once_without_a_second_run(self):
        source = self.chaptered('refuse.mkv', [(0, 1000, 'One'), (1000, 2000, 'Two')])
        for number, error in enumerate((chapter_files.ChapterRefused('Some chapters have a picture you chose.'),
                                        chapter_files.TooManyPictures('The media file has too many pictures.'))):
            with self.subTest(error=type(error).__name__):
                # The person's own edited list (so the refusal is theirs, not the source's).
                document = {'origin': 'mp4', 'editions': [chapter_model.new_edition([
                    chapter_model.new_chapter(0, [{'name': 'First', 'language': 'en'}])], default=True)]}
                with mock.patch.object(chapter_save, 'apply_to_output', side_effect=error):
                    code, text = self.run_job(self.job_for(source, f'refuse{number}.mp4', iamfInMovie={'agreed': True},
                                                           chapters=document, chapterPictures=False))
                self.assertIsNotNone(code, text[-1500:])
                self.assertIn(str(error), text)
                self.assertNotIn('IAMF sound not added', text)
                self.assertEqual(text.count('adding IAMF sound made from'), 1, text[-1500:])
                self.assertFalse((self.folder / f'refuse{number}.mp4').exists())

    # D-398 (b): a real bad edited list (a chapter far past the end of the movie) fails at once the same way.
    def test_bad_edited_list_fails_at_once(self):
        source = self.chaptered('bad.mkv', [(0, 1000, 'One'), (1000, 2000, 'Two')])
        document = {'origin': 'mp4', 'editions': [chapter_model.new_edition([
            chapter_model.new_chapter(0, [{'name': 'First', 'language': 'en'}]),
            chapter_model.new_chapter(900_000_000_000, [{'name': 'Late', 'language': 'en'}])], default=True)]}
        code, text = self.run_job(self.job_for(source, 'bad.mp4', iamfInMovie={'agreed': True}, chapters=document,
                                               chapterPictures=False))
        self.assertIsNotNone(code, text[-1500:])
        self.assertIn('The edited chapters have a problem', text)
        self.assertNotIn('IAMF sound not added', text)
        self.assertEqual(text.count('adding IAMF sound made from'), 1, text[-1500:])

    # D-398 (review): the SOURCE's own chapters fail the writer's checks (a chapter at 2.5 s in a 2 s movie): the person edited
    # nothing, so the normal MP4 is saved without IAMF, as before, and the Run Log says the source's chapters had the problem.
    def test_source_chapters_that_fail_the_checks_fall_back(self):
        source = self.chaptered('late.mkv', [(0, 1000, 'One'), (1000, 2000, 'Two'), (2500, 3000, 'Three')])
        code, text = self.run_job(self.job_for(source, 'late.mp4', iamfInMovie={'agreed': True}, chapterPictures=False))
        self.assertIsNone(code, text[-1500:])
        self.assertIn('IAMF sound not added', text)
        self.assertIn("The source's chapters have a problem", text)
        self.assertNotIn('The edited chapters have a problem', text)
        target = self.folder / 'late.mp4'
        self.assertTrue(target.exists())
        self.assertEqual(self.read(target).get('stream_groups', []), [])

    # D-398 (c): overlapping chapters going into an MP4 get a Run Log line, with or without IAMF.
    def test_overlapping_chapters_are_named_in_the_run_log(self):
        source = self.chaptered('overlap.mkv', [(0, 1500, 'One'), (1000, 2000, 'Two')])
        for name, changes in (('overlap_plain.mp4', {}), ('overlap_iamf.mp4', {'iamfInMovie': {'agreed': True}})):
            with self.subTest(name=name):
                code, text = self.run_job(self.job_for(source, name, **changes))
                self.assertIsNone(code, text[-1500:])
                self.assertIn('MP4 cannot hold chapters that overlap, so 1 chapter(s) now end where the next one starts: '
                              'chapter 1 “One” (an overlap of 0.500 s cut)', text)
                self.assertNotIn('IAMF sound not added', text)
        # A source with no overlap says nothing.
        clean = self.chaptered('clean.mkv', [(0, 1000, 'One'), (1000, 2000, 'Two')])
        code, text = self.run_job(self.job_for(clean, 'clean.mp4', iamfInMovie={'agreed': True}))
        self.assertNotIn('chapters that overlap', text)
        # The rule on its own.
        self.assertEqual(worker.chapter_overlaps([{'start_time': '0', 'end_time': '1.5'}, {'start_time': '1.0', 'end_time': '2'}]),
                         [(1, '', worker.Fraction(1, 2))])

    # D-398 (#570 point 5): edited chapters that hold no chapters at all, with IAMF: the movie has the IAMF sound and no chapters.
    def test_zero_edited_chapters_with_iamf(self):
        source = self.chaptered('zero.mkv', [(0, 1000, 'One'), (1000, 2000, 'Two')])
        document = {'origin': 'mp4', 'editions': []}
        code, text = self.run_job(self.job_for(source, 'zero_iamf.mp4', iamfInMovie={'agreed': True}, chapters=document,
                                               chapterPictures=False))
        target = self.folder / 'zero_iamf.mp4'
        self.assert_iamf(code, text, target)
        self.assertEqual(self.listed(target), [])
        self.assertNotIn('IAMF sound not added', text)

    # D-398 (e): a missing MediaInfo does not fail the job: the dialogue level is simply not copied and the Run Log says so.
    def test_missing_mediainfo_does_not_fail_the_job(self):
        source = self.chaptered('nomi.mkv', [(0, 1000, 'One'), (1000, 2000, 'Two')])
        real = worker.tool
        def without_mediainfo(name, needs=()):
            if name == 'mediainfo':
                raise RuntimeError('mediainfo was not found.')
            return real(name, needs)
        with mock.patch.object(worker, 'tool', without_mediainfo):
            code, text = self.run_job(self.job_for(source, 'nomi.mp4', iamfInMovie={'agreed': True}))
        self.assert_iamf(code, text, self.folder / 'nomi.mp4')
        self.assertIn('no dialogue level was copied (MediaInfo is not available)', text)

    # D-398 (d): the chapter track is linked from every track of the movie, as FFmpeg links its own (measured on 14 December 2026),
    # and the IAMF checks, FFprobe and this app's reader still read it correctly. A plain job without IAMF keeps FFmpeg's own links.
    def test_chapter_track_is_linked_from_every_track(self):
        source = self.chaptered('link.mkv', [(0, 1000, 'One'), (1000, 2000, 'Two')])
        code, text = self.run_job(self.job_for(source, 'link_iamf.mp4', iamfInMovie={'agreed': True}, chapterPictures=False))
        target = self.folder / 'link_iamf.mp4'
        self.assert_iamf(code, text, target)
        code, text = self.run_job(self.job_for(source, 'link_plain.mp4', chapterPictures=False))
        self.assertIsNone(code, text[-1500:])
        plain = self.folder / 'link_plain.mp4'
        # FFmpeg's own file links its three tracks; ours links those three and the IAMF sound track as well.
        self.assertEqual(plain.read_bytes().count(b'chap'), 3)
        self.assertEqual(target.read_bytes().count(b'chap'), 4)
        self.assertEqual(self.listed(target), self.listed(plain))
        self.assertEqual(self.rows(target), self.rows(plain))


# The inherited tests of the base class are not run again here (only the ones this class does not define itself).
for _name in [n for n in vars(Base) if n.startswith('test_') and n not in vars(ChapterIamfTests)]:
    # None is not collected as a test.
    setattr(ChapterIamfTests, _name, None)
# The base class is removed from this module's names, so the test runner does not run it a second time here.
del Base

if __name__ == '__main__':
    unittest.main()
