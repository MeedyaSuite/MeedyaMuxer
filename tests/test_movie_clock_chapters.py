# MP4 chapters longer than FFmpeg's automatic movie clock can count (build 84 queue failures of 13 December 2026).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""FFmpeg 9.1 gives an MP4's chapter track the movie clock, which it sets to the least common multiple of the track clocks.
A subtitle track on millionths of a second, video on 1/16000 and sound on 1/48000 make 6,000,000 ticks a second, and a
chapter longer than about 358 seconds then overflows its 32-bit length: FFmpeg writes zero-length, misnamed chapters and the
remux's own check stops the job ('Chapter 9 timing or metadata changed ... found 659.909000–659.909000 s'). Generated clips
only; the real FFmpeg and FFprobe."""
# json copies the job's document; subprocess makes the pictures; sys extends the import path; tempfile makes scratch.
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

# src/ holds the product modules; tests/ holds the shared fixtures.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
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
    # Before the fix: 'Chapter 3 timing or metadata changed ... found 10.000000–10.000000 s'.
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


if __name__ == '__main__':
    unittest.main()
