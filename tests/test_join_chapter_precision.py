# Chapter times kept to the nanosecond through a join, and the Run Log note when FFmpeg rounds them (#390 WP5, WP6; D-235, D-236).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated clips and real FFmpeg. A chapter at 1.174000123 s is written to an MKV, probed the way a join probes it, and
the exact time must survive; the FFmpeg chapter list a join writes counts in nanoseconds; and a remux that rounds a chapter
time says so once, while whole-millisecond chapters give no line."""
from fractions import Fraction
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import media_fixtures as media
import remux_helper as worker


def mkv_with_chapters(folder, name, chapters):
    """A short silent MKV whose chapters are (start ns, end ns, title)."""
    meta = folder / f'{name}.ffmeta'
    meta.write_text(';FFMETADATA1\n' + ''.join(
        f'[CHAPTER]\nTIMEBASE=1/1000000000\nSTART={s}\nEND={e}\ntitle={t}\n' for s, e, t in chapters), encoding='utf-8')
    path = folder / f'{name}.mkv'
    subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'anullsrc=r=48000:cl=mono',
                    '-f', 'ffmetadata', '-i', str(meta), '-map', '0', '-map_chapters', '1', '-c:a', 'flac', '-t', '4',
                    str(path)], check=True)
    return path


class JoinChapterPrecision(unittest.TestCase):
    def test_metadata_counts_in_nanoseconds(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'c.ffmeta'
            chapter = {'start_time': '1.174000123', 'end_time': '2.000000001', 'tags': {'title': 'A'}}
            worker.write_chapter_metadata(target, [(chapter, Fraction(1, 2))])
            text = target.read_text(encoding='utf-8')
            self.assertIn('TIMEBASE=1/1000000000', text)
            self.assertIn('START=1674000123', text)
            self.assertIn('END=2500000001', text)

    def test_clip_time_label_keeps_the_digits_a_person_typed(self):
        self.assertEqual(worker.clip_time_label(Fraction('1.174')), '0:00:01.174')
        self.assertEqual(worker.clip_time_label(Fraction('1.174000123')), '0:00:01.174000123')
        self.assertEqual(worker.clip_time_label(Fraction('3723.5')), '1:02:03.500')

    @unittest.skipUnless(media.FFMPEG, 'FFmpeg is needed')
    def test_probe_for_a_join_gives_exact_chapter_times(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = mkv_with_chapters(Path(tmp), 'a', [(1_174_000_123, 2_000_000_001, 'One'), (2_000_000_001, 3_999_999_999, 'Two')])
            chapters = worker.join_probe(path)['chapters']
            self.assertEqual(Fraction(chapters[0]['start_time']), Fraction(1_174_000_123, 10 ** 9))
            self.assertEqual(Fraction(chapters[1]['end_time']), Fraction(3_999_999_999, 10 ** 9))
            plan = worker.join_chapter_plan([{'chapters': chapters}], [Fraction(0)], [(Fraction(0), Fraction(4))])
            # The first chapter starts after one second, so an Opening chapter comes first; the kept chapter is next.
            self.assertEqual(plan[0][0]['tags']['title'], 'Opening')
            self.assertEqual(Fraction(plan[1][0]['start_time']), Fraction(1_174_000_123, 10 ** 9))


@unittest.skipUnless(media.FFMPEG, 'FFmpeg is needed')
class RoundingNote(unittest.TestCase):
    def remux(self, folder, source, extension):
        target = folder / f'out{extension}'
        subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', str(source), '-map', '0', '-map_chapters', '0',
                        '-c', 'copy', *(('-movie_timescale', '48000') if extension != '.mp3' else ()), str(target)],
                       check=True)
        return target

    def lines(self, source, target):
        said = []
        worker.report_rounded_chapter_times(source, target, said.append)
        return said

    def test_a_rounded_chapter_gives_one_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            source = mkv_with_chapters(folder, 'a', [(0, 1_174_000_123, 'One'), (1_174_000_123, 3_999_000_000, 'Two')])
            said = self.lines(source, self.remux(folder, source, '.mp4'))
            self.assertEqual(len(said), 1, said)
            self.assertIn('chapter time(s) were rounded', said[0])
            self.assertIn('MP4', said[0])

    def test_whole_millisecond_chapters_give_no_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            source = mkv_with_chapters(folder, 'b', [(0, 1_174_000_000, 'One'), (1_174_000_000, 3_999_000_000, 'Two')])
            self.assertEqual(self.lines(source, self.remux(folder, source, '.mp4')), [])


if __name__ == '__main__':
    unittest.main()
