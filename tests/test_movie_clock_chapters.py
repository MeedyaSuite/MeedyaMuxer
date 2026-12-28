# MP4 chapters longer than FFmpeg's automatic movie clock can count (build 84 queue failures of 13 December 2026).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""FFmpeg 9.1 gives an MP4's chapter track the movie clock, which it sets to the least common multiple of the track clocks.
A subtitle track on millionths of a second, video on 1/16000 and sound on 1/48000 make 6,000,000 ticks a second, and a
chapter longer than about 358 seconds then overflows its 32-bit length: FFmpeg writes zero-length, misnamed chapters and the
remux's own check stops the job ('Chapter 9 should run ... but came out 659.909 to 659.909 (no length)). Generated clips
only; the real FFmpeg and FFprobe."""
# json copies the job's document; subprocess makes the pictures; sys extends the import path; tempfile makes scratch.
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

# src/ holds the product modules; tests/ holds the shared fixtures.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import chapter_files
import chapter_pictures as pictures
import chapters
import remux_helper as worker
import media_fixtures as media
from test_remux_trim import remux_job, run_job

# The source's chapters as (start s, end s, name): a fade-in of 1.6 s, then one chapter of 405 s, far past the 358 s limit.
CHAPTERS = [(0.0, 1.6, 'Chapter 1'), (1.6, 10.0, 'Chapter 2'), (10.0, 415.0, 'Chapter 3'), (415.0, 420.0, 'Chapter 4')]
# FFmpeg and FFprobe are needed.
HAVE = bool(media.FFMPEG)


# A probe of a movie with the owner's track clocks and the given chapters, as (start, end) seconds.
def probe_like(spans, subtitle='1/1000000', duration=1281.988, cover=False):
    streams = [{'index': 0, 'time_base': '1/16000'}, {'index': 1, 'time_base': '1/48000'},
               {'index': 2, 'time_base': subtitle}]
    # A cover picture's clock is not counted by FFmpeg.
    if cover:
        streams.append({'index': 3, 'time_base': '1/999999937', 'disposition': {'attached_pic': 1}})
    return {'streams': streams, 'format': {'duration': str(duration)},
            'chapters': [{'start_time': f'{start:.6f}', 'end_time': f'{end:.6f}'} for start, end in spans]}


class ClockArithmetic(unittest.TestCase):
    # Scenario: the owner's Georgie & Mandy episode (12 chapters, the longest 403 s, a subtitle on 1/1000000). Expects True:
    # 403 s at 6,000,000 ticks a second does not fit 32 bits. A failure means the job would still break its chapters.
    def test_the_owners_file_overflows(self):
        starts = [0, 1.626, 230.855, 285.785, 383.383, 540.665, 590.464, 627.919, 659.909, 744.035, 1147.104, 1275.899]
        spans = list(zip(starts, starts[1:] + [1281.988]))
        self.assertTrue(worker.chapter_clock_overflows(probe_like(spans)))

    # Scenario: the owner's Amazing Race episode passed the check: the longest chapter was 240.6 s. Expects False, so
    # nothing changes for a file that already worked.
    def test_short_chapters_keep_the_automatic_clock(self):
        self.assertFalse(worker.chapter_clock_overflows(probe_like([(0, 240.6), (240.6, 400.0)], duration=400.0)))

    # Scenario: the same chapters with a subtitle on thousandths of a second (48,000 ticks a second). Expects False.
    def test_a_coarse_clock_is_left_alone(self):
        self.assertFalse(worker.chapter_clock_overflows(probe_like([(0, 1000.0)], subtitle='1/1000', duration=1000.0)))

    # Scenario: the LAST chapter is the long one; its end is the movie's end. Expects True.
    def test_the_last_chapter_runs_to_the_end_of_the_movie(self):
        self.assertTrue(worker.chapter_clock_overflows(probe_like([(0, 5.0), (5.0, 5.0)], duration=600.0)))

    # Scenario: no chapters, and a cover picture with a strange clock. Expects False, and the cover does not count.
    def test_no_chapters_and_covers(self):
        self.assertFalse(worker.chapter_clock_overflows(probe_like([], duration=5000.0)))
        self.assertFalse(worker.chapter_clock_overflows(probe_like([(0, 240.0)], duration=240.0, cover=True)))


@unittest.skipUnless(HAVE, 'FFmpeg is needed')
class LongChaptersInAnMp4Remux(unittest.TestCase):
    # One source like the owner's: video 1/16000, sound 48 kHz, a mov_text subtitle on 1/1000000, and four chapters.
    @classmethod
    def setUpClass(cls):
        holder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(holder.cleanup)
        cls.root = Path(holder.name)
        # Two subtitle cues.
        srt = cls.root / 'cues.srt'
        srt.write_text('1\n00:00:00,500 --> 00:00:01,500\nHello\n\n2\n00:05:00,000 --> 00:05:01,000\nThere\n')
        # The chapters as an FFmpeg metadata file, in milliseconds.
        listing = cls.root / 'chapters.ffmeta'
        listing.write_text(';FFMETADATA1\n' + ''.join(
            f'[CHAPTER]\nTIMEBASE=1/1000\nSTART={int(start * 1000)}\nEND={int(end * 1000)}\ntitle={name}\n'
            for start, end, name in CHAPTERS))
        cls.source = cls.root / 'source.mp4'
        # A small, slow picture keeps the 7-minute clip quick to make. The movie clock is fixed at 1000 HERE so that
        # making the source does not itself break the chapters.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'color=c=gray:s=64x64:r=5:d=420',
                  '-f', 'lavfi', '-i', 'sine=d=420:sample_rate=48000', '-i', str(srt), '-f', 'ffmetadata', '-i', str(listing),
                  '-map', '0', '-map', '1', '-map', '2', '-map_chapters', '3', '-c:v', 'libx264', '-g', '5',
                  '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-c:s', 'mov_text', '-enc_time_base:s', '1/1000000',
                  '-video_track_timescale', '16000', '-movie_timescale', '1000', str(cls.source))
        cls.count = 0

    # A fresh folder for each test.
    def place(self):
        type(self).count += 1
        folder = self.root / f'case{self.count}'
        folder.mkdir()
        return folder

    # The source as the remux sees it is like the owner's file.
    def test_the_source_is_like_the_owners(self):
        movie = worker.probe(self.source)
        self.assertEqual([s['time_base'] for s in movie['streams']][:3], ['1/16000', '1/48000', '1/1000000'])
        self.assertEqual(len(movie['chapters']), 4)
        self.assertTrue(worker.chapter_clock_overflows(movie))

    # Scenario: a plain remux of the MP4 (no edited chapters). Expects success and the four chapters exactly as they were.
    # Before the fix: 'Chapter 3 should run ... but came out 0:10.000 to 0:10.000 (no length)'.
    def test_plain_remux_keeps_long_chapters(self):
        out = self.place() / 'out.mp4'
        printed, failed = run_job(remux_job(self.source, out, chapterPictures=False))
        self.assertFalse(failed, printed[-2000:])
        written = worker.probe(out)['chapters']
        self.assertEqual([(round(float(c['start_time']), 3), round(float(c['end_time']), 3), c['tags']['title'])
                          for c in written], [(s, e, n) for s, e, n in CHAPTERS])

    # Scenario: the owner's job. The chapter editor merged the first two chapters (the 1.6 s fade-in joins the next chapter,
    # names counted again), every chapter has a picture, and the list is one shorter than the file's. Expects success, and
    # exactly the edited chapters, names and pictures in the new file.
    def test_edited_list_one_shorter_with_pictures(self):
        folder = self.place()
        out = folder / 'out.mp4'
        # The editor's document, read from the source the way the app reads it.
        document, _ = chapter_files.read_mp4(str(self.source), str(folder / 'read'))
        edition = document['editions'][0]
        # Delete the first chapter: the next one starts at 0 and the generated names are counted again (D-346).
        edition['chapters'] = edition['chapters'][1:]
        edition['chapters'][0]['start'] = 0
        for number, chapter in enumerate(edition['chapters'], 1):
            chapter['names'] = [{'name': f'Chapter {number}', 'language': 'und'}]
            chapter['end'] = None
        # A picture for each chapter, as 'Use These Chapters' sends them: in their own folder named by the document.
        store = folder / 'pictures'
        store.mkdir()
        for number, chapter in enumerate(edition['chapters']):
            image = folder / f'picture{number}.jpg'
            subprocess.run([media.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i',
                            f'color=c=0x{40 * number + 20:02x}8040:s=1280x720', '-frames:v', '1', str(image)], check=True)
            # Stored as a picture taken from the player is ('frame', 'picture N').
            chapter['picture'] = pictures.store(store, image.read_bytes(), 'frame', f'picture {number * 100}')
        document['pictureFolder'] = str(store)
        printed, failed = run_job(remux_job(self.source, out, chapters=json.loads(json.dumps(document))))
        self.assertFalse(failed, printed[-2000:])
        self.assertIn('Wrote 3 edited chapters into the new file', printed)
        # Read back: three chapters, the edited starts and names, each with its picture.
        written, _ = chapter_files.read_mp4(str(out), str(folder / 'back'))
        back = chapters.plain_chapters(written)
        self.assertEqual([(c['start'], c['names'][0]['name']) for c in back],
                         [(0, 'Chapter 1'), (10_000_000_000, 'Chapter 2'), (415_000_000_000, 'Chapter 3')])
        self.assertEqual([c['picture']['sha256'] for c in back], [c['picture']['sha256'] for c in edition['chapters']])
        # FFprobe agrees, with the long chapter whole.
        self.assertEqual([(round(float(c['start_time']), 3), round(float(c['end_time']), 3))
                          for c in worker.probe(out)['chapters']], [(0.0, 10.0), (10.0, 415.0), (415.0, 420.0)])

    # A chapter list read back as (start, end, name), rounded to milliseconds.
    def spans(self, path):
        return [(round(float(c['start_time']), 3), round(float(c['end_time']), 3), c['tags']['title'])
                for c in worker.probe(path)['chapters']]

    # Scenario (#559 a): a trimmed job, 5 s to 417 s, so the 405 s chapter is still over 358 s. Expects success and the cut
    # chapters, the long one whole (0:05 to 410 s of the new file). A failure means a trim breaks long chapters.
    def test_trimmed_job_keeps_long_chapters(self):
        out = self.place() / 'trim.mp4'
        printed, failed = run_job(remux_job(self.source, out, chapterPictures=False, acceptDetailLoss=True, trim={'start': '5', 'end': '417'}))
        self.assertFalse(failed, printed[-2000:])
        found = self.spans(out)
        self.assertEqual([name for _, _, name in found], ['Chapter 2', 'Chapter 3', 'Chapter 4'])
        self.assertEqual(found[1][:2], (5.0, 410.0))

    # Scenario (#559 b): two copies of the source joined into an MP4. Expects success and eight chapters, each 405 s one whole.
    # A failure means a join to MP4 does not pass through the fixed chapter step.
    def test_join_to_mp4_keeps_long_chapters(self):
        out = self.place() / 'joined.mp4'
        # A second copy of the source, because the same file twice in a row is refused. The text subtitle's styling is agreed to be left out.
        copy = out.parent / 'second.mp4'
        out.parent.mkdir(exist_ok=True)
        shutil.copyfile(self.source, copy)
        job = {'sources': [str(self.source), str(copy)], 'destination': str(out), 'acceptDetailLoss': True}
        printed, failed = self.run_join(job)
        self.assertFalse(failed, printed[-2000:])
        found = self.spans(out)
        self.assertEqual(len(found), 8)
        self.assertTrue(any(end - start > 358 for start, end, _ in found))
        self.assertTrue(all(end > start for start, end, _ in found))

    # Scenario (#559 c): the plain remux to a MOV. Expects success and the four chapters as they were.
    # A failure means a MOV output breaks long chapters (FFmpeg 'file duration too long for timebase').
    def test_mov_output_keeps_long_chapters(self):
        out = self.place() / 'out.mov'
        printed, failed = run_job(remux_job(self.source, out, chapterPictures=False))
        self.assertFalse(failed, printed[-2000:])
        self.assertEqual(self.spans(out), [(s, e, n) for s, e, n in CHAPTERS])

    # Runs a join job in this process as run_job does a remux. Returns (printed text, whether it failed).
    def run_join(self, job):
        printed, failures = io.StringIO(), []
        with patch.object(worker, 'start_run_log', return_value=(self.root / 'join-log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', printed), \
                patch.object(worker, 'report_failure', lambda stage, error: failures.append(f'{stage}: {error}')):
            try:
                worker.run_join_job(job)
                return printed.getvalue(), False
            except SystemExit:
                return printed.getvalue() + '\n'.join(failures), True


# The plain-words message for a chapter that came out wrong (build 84).
class ChapterMismatchMessage(unittest.TestCase):
    # Scenario: a chapter that came out with no length. Expects the plain sentence with minutes and seconds.
    def test_no_length_message(self):
        source = {'start_time': '702.0', 'end_time': '1050.3', 'tags': {'title': 'Chapter 05'}}
        output = {'start_time': '702.0', 'end_time': '702.0', 'tags': {'title': 'Chapter 05'}}
        self.assertEqual(worker.chapter_mismatch_message(5, source, output),
                         "Chapter 5 'Chapter 05' should run 11:42.000 to 17:30.300 but came out 11:42.000 to 11:42.000 (no length).")

    # Scenario: hours show; a name change with the same times is described as a name change.
    def test_hours_and_name_change(self):
        self.assertEqual(worker.chapter_time_text(3725.5), '1:02:05.500')
        source = {'start_time': '0', 'end_time': '5', 'tags': {'title': 'A'}}
        output = {'start_time': '0', 'end_time': '5', 'tags': {'title': 'B'}}
        self.assertIn('name or details came out different', worker.chapter_mismatch_message(1, source, output))


# A Matroska chapter with sub-chapters runs on past the next chapter's start; an MP4 list is flat (build 85 fix).
class NestedChapterCheck(unittest.TestCase):
    @staticmethod
    def _file(name, chapters):
        return {'streams': [], 'format': {'format_name': name, 'tags': {}},
                'chapters': [{'start_time': str(a), 'end_time': str(b), 'tags': {'title': t}} for a, b, t in chapters]}

    # Scenario: the parent ends at 1304 in the source, and at the first sub-chapter's start (886.5) in the MP4. Expects it accepted.
    def test_parent_ends_where_the_next_chapter_starts_in_mp4(self):
        before = self._file('matroska,webm', [(0, 628, 'A'), (628, 1304.125, 'Golf'), (886.525, 1120.125, 'W'), (1120.125, 1304.125, 'B')])
        after = self._file('mov,mp4,m4a,3gp,3g2,mj2', [(0, 628, 'A'), (628, 886.525, 'Golf'), (886.525, 1120.125, 'W'), (1120.125, 1304.125, 'B')])
        worker.verify_metadata(before, after)

    # Scenario: a chapter that really moved still fails.
    def test_a_real_change_still_fails(self):
        before = self._file('matroska,webm', [(0, 628, 'A'), (628, 900, 'Golf')])
        after = self._file('mov,mp4,m4a,3gp,3g2,mj2', [(0, 628, 'A'), (628, 800, 'Golf')])
        with self.assertRaisesRegex(RuntimeError, 'Chapter 2'):
            worker.verify_metadata(before, after)


if __name__ == '__main__':
    unittest.main()
