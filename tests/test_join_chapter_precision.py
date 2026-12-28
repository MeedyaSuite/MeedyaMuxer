# Chapter times kept to the nanosecond through a join, and the Run Log note when FFmpeg rounds them (#390 WP5, WP6; D-235, D-236).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated clips and real FFmpeg. A chapter at 1.174000123 s is written to an MKV, probed the way a join probes it, and
the exact time must survive; the FFmpeg chapter list a join writes counts in nanoseconds; and a remux that rounds a chapter
time says so once, while whole-millisecond chapters give no line."""
# Fraction does exact arithmetic on times, so nanoseconds are never rounded by floating point.
from fractions import Fraction
# Path is the object-style file path; subprocess runs ffmpeg; sys sets the import path; tempfile makes scratch folders; unittest is the framework.
from pathlib import Path
# subprocess runs ffmpeg to make the test MKV files.
import subprocess
# sys.path is edited next.
import sys
# tempfile makes scratch folders.
import tempfile
# unittest supplies TestCase and the skip decorator.
import unittest

# Put the project src folder first so the code under test is imported.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Put the tests folder on the path so media_fixtures can be imported.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# media_fixtures holds the ffmpeg location shared by the tests.
import media_fixtures as media
# remux_helper is the worker program under test.
import remux_helper as worker


# Helper: write a 4 second silent MKV whose chapters are the given (start ns, end ns, title) triples and return its path.
def mkv_with_chapters(folder, name, chapters):
    """A short silent MKV whose chapters are (start ns, end ns, title)."""
    # Path of an FFmpeg metadata text file that describes the chapters.
    meta = folder / f'{name}.ffmeta'
    # Write the metadata header and one [CHAPTER] block per chapter with a nanosecond timebase (1/1000000000).
    meta.write_text(';FFMETADATA1\n' + ''.join(
        f'[CHAPTER]\nTIMEBASE=1/1000000000\nSTART={s}\nEND={e}\ntitle={t}\n' for s, e, t in chapters), encoding='utf-8')
    # Path of the MKV to create.
    path = folder / f'{name}.mkv'
    # Make silent mono FLAC audio and read the chapters from the metadata file (-map_chapters 1 takes them from the second input).
    subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'anullsrc=r=48000:cl=mono',
                    '-f', 'ffmetadata', '-i', str(meta), '-map', '0', '-map_chapters', '1', '-c:a', 'flac', '-t', '4',
                    str(path)], check=True)
    # Hand back the MKV path.
    return path


# Tests that chapter times keep their nanoseconds through a join (#390 WP5, D-235). A failure means joined chapters drift by fractions of a millisecond or the chapter list loses precision.
class JoinChapterPrecision(unittest.TestCase):
    # Scenario: the FFmpeg chapter list a join writes counts in nanoseconds with the 1/1000000000 timebase. A failure means times are rounded to milliseconds.
    def test_metadata_counts_in_nanoseconds(self):
        # A scratch folder.
        with tempfile.TemporaryDirectory() as tmp:
            # Where the chapter list will be written.
            target = Path(tmp) / 'c.ffmeta'
            # A chapter given by ffprobe-style text times with nanosecond digits.
            chapter = {'start_time': '1.174000123', 'end_time': '2.000000001', 'tags': {'title': 'A'}}
            # Write the list with the clip shifted by half a second.
            worker.write_chapter_metadata(target, [(chapter, Fraction(1, 2))])
            # Read the written text.
            text = target.read_text(encoding='utf-8')
            # The timebase is nanoseconds.
            self.assertIn('TIMEBASE=1/1000000000', text)
            # Start 1.174000123 s plus 0.5 s is 1674000123 ns.
            self.assertIn('START=1674000123', text)
            # End 2.000000001 s plus 0.5 s is 2500000001 ns.
            self.assertIn('END=2500000001', text)

    # Scenario: the time label shown for a clip keeps exactly the digits the person typed, with whole hours and at least milliseconds. A failure means labels show rounded or padded times.
    def test_clip_time_label_keeps_the_digits_a_person_typed(self):
        # Three decimals stay three.
        self.assertEqual(worker.clip_time_label(Fraction('1.174')), '0:00:01.174')
        # Nine decimals stay nine.
        self.assertEqual(worker.clip_time_label(Fraction('1.174000123')), '0:00:01.174000123')
        # One hour, two minutes, three and a half seconds, padded to milliseconds.
        self.assertEqual(worker.clip_time_label(Fraction('3723.5')), '1:02:03.500')

    # Skipped when ffmpeg is not installed because the test probes a real MKV.
    @unittest.skipUnless(media.FFMPEG, 'FFmpeg is needed')
    # Scenario: probing a real MKV the way a join does returns exact chapter times, and the join plan keeps them. A failure means probing rounds nanoseconds.
    def test_probe_for_a_join_gives_exact_chapter_times(self):
        # A scratch folder.
        with tempfile.TemporaryDirectory() as tmp:
            # An MKV with two chapters at nanosecond times.
            path = mkv_with_chapters(Path(tmp), 'a', [(1_174_000_123, 2_000_000_001, 'One'), (2_000_000_001, 3_999_999_999, 'Two')])
            # Probe it with the join's own probe.
            chapters = worker.join_probe(path)['chapters']
            # The first start time equals 1.174000123 s exactly.
            self.assertEqual(Fraction(chapters[0]['start_time']), Fraction(1_174_000_123, 10 ** 9))
            # The last end time equals 3.999999999 s exactly.
            self.assertEqual(Fraction(chapters[1]['end_time']), Fraction(3_999_999_999, 10 ** 9))
            # Build the join's chapter plan for this one clip with no offset and a 4 second kept range.
            plan = worker.join_chapter_plan([{'chapters': chapters}], [Fraction(0)], [(Fraction(0), Fraction(4))])
            # The first chapter starts after one second, so an Opening chapter comes first; the kept chapter is next.
            # A generated 'Opening' chapter fills the first second before the first real chapter.
            self.assertEqual(plan[0][0]['tags']['title'], 'Opening')
            # The kept chapter keeps its exact nanosecond start.
            self.assertEqual(Fraction(plan[1][0]['start_time']), Fraction(1_174_000_123, 10 ** 9))


# Tests for the Run Log note that is written when a remux rounds chapter times (#390 WP6, D-236). Skipped without ffmpeg.
# A failure means a rounding goes unreported, or a report appears when nothing was rounded.
@unittest.skipUnless(media.FFMPEG, 'FFmpeg is needed')
class RoundingNote(unittest.TestCase):
    # Helper: remux the source to a new file of that type with chapters kept, using plain ffmpeg; return the output path.
    def remux(self, folder, source, extension):
        # The output path.
        target = folder / f'out{extension}'
        # Copy all streams and chapters without re-encoding; for non-MP3 outputs set the movie timescale to 48000 ticks a second.
        subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', str(source), '-map', '0', '-map_chapters', '0',
                        '-c', 'copy', *(('-movie_timescale', '48000') if extension != '.mp3' else ()), str(target)],
                       check=True)
        # Hand back the output path.
        return target

    # Helper: run the worker's rounding report for the pair and return the lines it said.
    def lines(self, source, target):
        # Collect the lines.
        said = []
        # Compare chapter times of source and target and say a line for any that were rounded.
        worker.report_rounded_chapter_times(source, target, said.append)
        # Return the lines.
        return said

    # Scenario: chapters at nanosecond times remuxed to MP4 give exactly one rounding line that names MP4. A failure means rounding is silent or repeated per chapter.
    def test_a_rounded_chapter_gives_one_line(self):
        # A scratch folder.
        with tempfile.TemporaryDirectory() as tmp:
            # Path form of it.
            folder = Path(tmp)
            # An MKV with chapter times that are not whole milliseconds.
            source = mkv_with_chapters(folder, 'a', [(0, 1_174_000_123, 'One'), (1_174_000_123, 3_999_000_000, 'Two')])
            # Remux to MP4 and ask for the report.
            said = self.lines(source, self.remux(folder, source, '.mp4'))
            # Exactly one line.
            self.assertEqual(len(said), 1, said)
            # It says chapter times were rounded.
            self.assertIn('chapter time(s) were rounded', said[0])
            # It names the container.
            self.assertIn('MP4', said[0])

    # Scenario: chapters at whole milliseconds are not rounded by MP4, so no line is said. A failure means a false rounding report.
    def test_whole_millisecond_chapters_give_no_line(self):
        # A scratch folder.
        with tempfile.TemporaryDirectory() as tmp:
            # Path form of it.
            folder = Path(tmp)
            # An MKV whose chapter times are whole milliseconds.
            source = mkv_with_chapters(folder, 'b', [(0, 1_174_000_000, 'One'), (1_174_000_000, 3_999_000_000, 'Two')])
            # Remux to MP4; the report must be empty.
            self.assertEqual(self.lines(source, self.remux(folder, source, '.mp4')), [])


# Run the tests when the file is executed directly.
if __name__ == '__main__':
    # unittest.main discovers and runs the classes above.
    unittest.main()
