# Harder cases for the movie-clock chapter overflow of FFmpeg 9.1 (issue #559, build 85).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Build 84 fixed the plain MP4 remux and showed that a trim, a two-clip join and a MOV output of one 405 s chapter pass.
These cases are harder: three clips, MKV clips joined to MOV and MP4, a trim that starts inside a long chapter, edited
chapters with pictures going MP4 to MOV, M4V and back, and clips whose video clocks differ. Generated clips
only; the real FFmpeg and FFprobe."""
# io and patch run the join job in this process; json copies documents; subprocess makes pictures.
import io
import json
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
import remux_helper as worker
import media_fixtures as media
from test_remux_trim import remux_job, run_job

# FFmpeg and FFprobe are needed.
HAVE = bool(media.FFMPEG)
# Three chapters of one clip: 5 s, then 405 s (far past the 358 s limit), then 10 s; the clip is 420 s long.
LONG = [(0.0, 5.0, 'Chapter 1'), (5.0, 410.0, 'Chapter 2'), (410.0, 420.0, 'Chapter 3')]
# A clip whose long chapter is the first one.
LONG_FIRST = [(0.0, 400.0, 'Opening part'), (400.0, 420.0, 'Closing part')]


@unittest.skipUnless(HAVE, 'FFmpeg is needed')
class HardCases(unittest.TestCase):
    # Makes the scratch folder and the shared clips once.
    @classmethod
    def setUpClass(cls):
        holder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(holder.cleanup)
        cls.root = Path(holder.name)
        cls.count = 0
        # Two subtitle cues, the second after the first 300 s.
        cls.srt = cls.root / 'cues.srt'
        cls.srt.write_text('1\n00:00:00,500 --> 00:00:01,500\nHello\n\n2\n00:05:00,000 --> 00:05:01,000\nThere\n')
        # The owner's MP4 clip: video 1/16000, sound 48 kHz, mov_text on 1/1000000.
        cls.mp4 = cls.make('clip.mp4', LONG, 16000, 48000)
        # Two more MP4 clips with other names (the same file twice in a row is refused).
        cls.mp4b = cls.make('clipb.mp4', LONG_FIRST, 16000, 48000)
        cls.mp4c = cls.make('clipc.mp4', LONG, 16000, 48000)
        # MKV clips with chapters over 358 s and a text subtitle.
        cls.mkv1 = cls.make('one.mkv', LONG_FIRST, 16000, 48000)
        cls.mkv2 = cls.make('two.mkv', LONG, 16000, 48000)
        # A clip with a different video clock: 1/12800 (the product refuses to join different sound rates).
        cls.odd = cls.make('odd.mp4', LONG, 12800, 48000)

    # Makes one 420 s clip with the given chapters, video clock and sound rate; the container follows the extension.
    @classmethod
    def make(cls, name, spans, video_clock, rate):
        listing = cls.root / f'{name}.ffmeta'
        listing.write_text(';FFMETADATA1\n' + ''.join(
            f'[CHAPTER]\nTIMEBASE=1/1000\nSTART={int(start * 1000)}\nEND={int(end * 1000)}\ntitle={title}\n'
            for start, end, title in spans))
        out = cls.root / name
        # MP4 gets a subtitle on millionths of a second and a fixed movie clock so making it does not break chapters.
        text = ('-c:s', 'mov_text', '-enc_time_base:s', '1/1000000') if out.suffix == '.mp4' else ('-c:s', 'srt')
        extra = ('-video_track_timescale', str(video_clock), '-movie_timescale', '1000') if out.suffix == '.mp4' else ()
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'color=c=gray:s=64x64:r=5:d=420',
                  '-f', 'lavfi', '-i', f'sine=d=420:sample_rate={rate}', '-i', str(cls.srt), '-f', 'ffmetadata',
                  '-i', str(listing), '-map', '0', '-map', '1', '-map', '2', '-map_chapters', '3', '-c:v', 'libx264',
                  '-g', '5', '-pix_fmt', 'yuv420p', '-c:a', 'aac', *text, *extra, str(out))
        return out

    # A fresh folder for each test.
    def place(self):
        type(self).count += 1
        folder = self.root / f'case{self.count}'
        folder.mkdir()
        return folder

    # A chapter list read back as (start, end, name), rounded to milliseconds.
    def spans(self, path):
        return [(round(float(c['start_time']), 3), round(float(c['end_time']), 3), c['tags']['title'])
                for c in worker.probe(path)['chapters']]

    # Runs a join job in this process. Returns (printed text, whether it failed).
    def run_join(self, sources, out):
        job = {'sources': [str(s) for s in sources], 'destination': str(out), 'acceptDetailLoss': True}
        printed, failures = io.StringIO(), []
        with patch.object(worker, 'start_run_log', return_value=(self.root / 'join-log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', printed), \
                patch.object(worker, 'report_failure', lambda stage, error: failures.append(f'{stage}: {error}')):
            try:
                worker.run_join_job(job)
                return printed.getvalue(), False
            except SystemExit:
                return printed.getvalue() + '\n'.join(failures), True

    # Every chapter has a length, there are the expected number of them, and enough are longer than 358 s.
    def assert_long_whole(self, path, expected_long, expected_count):
        found = self.spans(path)
        self.assertEqual(len(found), expected_count, found)
        self.assertTrue(all(end > start for start, end, _ in found), found)
        self.assertGreaterEqual(sum(1 for start, end, _ in found if end - start > 358), expected_long, found)
        return found

    # (1) Three clips, the long chapter in the first, middle and last clips, joined to MP4.
    def test_three_clip_join_to_mp4(self):
        out = self.place() / 'three.mp4'
        printed, failed = self.run_join([self.mp4b, self.mp4, self.mp4c], out)
        self.assertFalse(failed, printed[-2500:])
        self.assert_long_whole(out, 3, 8)

    # (1) The same three clips joined to MOV.
    def test_three_clip_join_to_mov(self):
        out = self.place() / 'three.mov'
        printed, failed = self.run_join([self.mp4b, self.mp4, self.mp4c], out)
        self.assertFalse(failed, printed[-2500:])
        self.assert_long_whole(out, 3, 8)

    # (2) Two MKV clips with long chapters joined to MOV.
    def test_mkv_join_to_mov(self):
        out = self.place() / 'mkv.mov'
        printed, failed = self.run_join([self.mkv1, self.mkv2], out)
        self.assertFalse(failed, printed[-2500:])
        self.assert_long_whole(out, 2, 5)

    # (2) Two MKV clips with long chapters joined to MP4.
    def test_mkv_join_to_mp4(self):
        out = self.place() / 'mkv.mp4'
        printed, failed = self.run_join([self.mkv1, self.mkv2], out)
        self.assertFalse(failed, printed[-2500:])
        self.assert_long_whole(out, 2, 5)

    # (3) A trim that starts inside the long chapter (60 s, inside Chapter 2) to MP4 and MOV.
    def test_trim_mid_chapter_to_mp4_and_mov(self):
        for suffix in ('.mp4', '.mov'):
            with self.subTest(suffix=suffix):
                out = self.place() / f'trim{suffix}'
                printed, failed = run_job(remux_job(self.mp4, out, chapterPictures=False, acceptDetailLoss=True,
                                                    trim={'start': '60', 'end': '419'}))
                self.assertFalse(failed, printed[-2500:])
                found = self.assert_long_whole(out, 0, 2)
                self.assertEqual([name for _, _, name in found], ['Chapter 2', 'Chapter 3'])
                self.assertEqual(found[0][:2], (0.0, 350.0))

    # The edited chapters document used by the picture cases: first chapter removed, names counted again, a picture each.
    def edited_document(self, source, folder, drop_first=True):
        document, _ = chapter_files.read_mp4(str(source), str(folder / 'read'))
        edition = document['editions'][0]
        # Dropping the first chapter makes the next one start at 0; the MOV's second generation keeps both chapters.
        if drop_first:
            edition['chapters'] = edition['chapters'][1:]
            edition['chapters'][0]['start'] = 0
        store = folder / 'pictures'
        store.mkdir()
        for number, chapter in enumerate(edition['chapters']):
            chapter['names'] = [{'name': f'Part {number + 1}', 'language': 'und'}]
            chapter['end'] = None
            image = folder / f'picture{number}.jpg'
            subprocess.run([media.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i',
                            f'color=c=0x{40 * number + 20:02x}8040:s=1280x720', '-frames:v', '1', str(image)], check=True)
            chapter['picture'] = pictures.store(store, image.read_bytes(), 'frame', f'picture {number * 100}')
        document['pictureFolder'] = str(store)
        return json.loads(json.dumps(document))

    # (4) MP4 to MOV with edited chapters over 358 s and pictures; then that MOV back to MP4. (M4V is not an output the
    # product offers: it says 'Choose an .mkv, .mp4 or .mov destination', so there is nothing to guard there.)
    def test_edited_chapters_with_pictures_between_containers(self):
        folder = self.place()
        document = self.edited_document(self.mp4, folder)
        made = {}
        for suffix in ('.mov',):
            with self.subTest(suffix=suffix):
                out = folder / f'edited{suffix}'
                printed, failed = run_job(remux_job(self.mp4, out, chapters=document))
                self.assertFalse(failed, printed[-2500:])
                self.assertIn('Wrote 2 edited chapters into the new file', printed)
                self.assertEqual([(s, e) for s, e, _ in self.spans(out)], [(0.0, 410.0), (410.0, 420.0)])
                made[suffix] = out
        # MOV back to MP4 with the chapters read from the MOV and edited again.
        again = self.place()
        out = again / 'back.mp4'
        printed, failed = run_job(remux_job(made['.mov'], out, chapters=self.edited_document(made['.mov'], again, drop_first=False)))
        self.assertFalse(failed, printed[-2500:])
        self.assertEqual([(s, e) for s, e, _ in self.spans(out)], [(0.0, 410.0), (410.0, 420.0)])

    # (6) A join whose clips have different video clocks (1/16000, then 1/12800); the sound rate must match for a join.
    def test_join_with_different_clocks(self):
        for suffix in ('.mp4', '.mov'):
            with self.subTest(suffix=suffix):
                out = self.place() / f'odd{suffix}'
                printed, failed = self.run_join([self.mp4, self.odd], out)
                self.assertFalse(failed, printed[-2500:])
                self.assert_long_whole(out, 2, 6)


if __name__ == '__main__':
    unittest.main()
