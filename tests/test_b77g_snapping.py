# Build 77 package G: sub-chapter snapping never gives an invalid sub-chapter (#474), the fallback catches more errors, and listing pictures is bounded.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""No network. ffprobe is stood in for; the chapter tests use plain numbers."""
# sys sets the import path; tempfile makes scratch folders; unittest is the framework; Path builds paths.
import sys
import tempfile
import unittest
from pathlib import Path
# patch replaces functions for one test.
from unittest.mock import patch

# Put src/ on the import path.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'src' / 'engine'))
import chapter_files  # noqa: E402
import chapters  # noqa: E402

# Nanoseconds per millisecond.
MS = 1_000_000


# A parent chapter from start to end (nanoseconds).
def parent_of(start, end):
    # A chapter with no children.
    return chapters.new_chapter(start, [{'name': 'P', 'language': 'und'}], 0, end)


# The (start, end) pairs of a parent's children.
def pairs(parent):
    # In stored order.
    return [(c['start'], c['end']) for c in parent['children']]


# Asserts the children are valid: start before end, starts rising, inside the parent.
class Valid(unittest.TestCase):
    # Check a parent's children.
    def assert_valid(self, parent):
        # The previous start.
        last = None
        for start, end in pairs(parent):
            self.assertLess(start, end)
            self.assertGreaterEqual(start, parent['start'])
            self.assertLessEqual(end, parent['end'])
            if last is not None:
                self.assertGreater(start, last)
            last = start


# Protects #474: every snapping case that would be invalid falls back to rounded times for the whole run.
class SnappingFallbackTests(Valid):
    # Scenario: uneven picture spacing (0, 10, 100, 110 ms), parent 30-110 ms, step 20 ms. Failure means an end before a start.
    def test_variable_frame_rate_gap_falls_back(self):
        # The parent.
        parent = parent_of(30 * MS, 110 * MS)
        # Generate.
        notice = chapters.generate_sub_chapters(parent, step=20 * MS, frame_times_ns=[0, 10 * MS, 100 * MS, 110 * MS])
        # Rounded times for the whole run.
        self.assertEqual(pairs(parent), [(30 * MS, 50 * MS), (50 * MS, 70 * MS), (70 * MS, 90 * MS), (90 * MS, 110 * MS)])
        # Said so.
        self.assertIn('rounded', notice)
        self.assert_valid(parent)

    # Scenario: the parent starts off a picture with a one-picture step. Failure means a zero-length first child.
    def test_parent_off_a_picture_with_a_one_picture_step_falls_back(self):
        # 25 fps pictures.
        grid = [n * 40 * MS for n in range(50)]
        # Parent starts 10 ms after a picture.
        parent = parent_of(410 * MS, 810 * MS)
        # One-picture step.
        notice = chapters.generate_sub_chapters(parent, step=40 * MS, frame_times_ns=grid)
        # Valid either way, and the fallback was reported when snapping would have been invalid.
        self.assert_valid(parent)
        self.assertEqual(parent['children'][0]['start'], 410 * MS)
        self.assertIsNotNone(notice)

    # Scenario: the parent lies past the last picture. Failure means an end before the start.
    def test_parent_past_the_last_picture_falls_back(self):
        # Pictures end at 1 s.
        grid = [n * 40 * MS for n in range(26)]
        # The parent starts at 2 s.
        parent = parent_of(2_000 * MS, 4_000 * MS)
        # Two parts.
        notice = chapters.generate_sub_chapters(parent, parts=2, frame_times_ns=grid)
        # Rounded.
        self.assertEqual(pairs(parent), [(2_000 * MS, 3_000 * MS), (3_000 * MS, 4_000 * MS)])
        self.assertIsNotNone(notice)
        self.assert_valid(parent)

    # Scenario: ordinary pictures. Failure means a notice when nothing was wrong.
    def test_good_snapping_gives_no_notice(self):
        # 25 fps pictures for 10 s.
        grid = [n * 40 * MS for n in range(250)]
        # Parent on pictures.
        parent = parent_of(0, 5_000 * MS)
        # Four parts.
        self.assertIsNone(chapters.generate_sub_chapters(parent, parts=4, frame_times_ns=grid))
        self.assert_valid(parent)


# A job for the worker's generate action; the tools are never run.
def job_for(clip, parent):
    # The document, the chapter and the file.
    return {'document': {'editions': [chapters.new_edition([parent])]}, 'action': 'generate', 'edition': 0, 'path': [0],
            'parts': 4, 'source': str(clip), 'tools': {'ffmpeg': 'ffmpeg', 'ffprobe': 'ffprobe'}}


# Protects #474: the worker's fallback and its bounds.
class WorkerFallbackTests(unittest.TestCase):
    # Run a job with a real file and a stand-in probe; return the answer.
    def run_with(self, probe, times=None):
        # A scratch folder with any file.
        with tempfile.TemporaryDirectory() as folder:
            # The file.
            clip = Path(folder) / 'c.mp4'
            clip.write_bytes(b'x')
            # The job.
            job = job_for(clip, parent_of(0, 4_000 * MS))
            # Stand in for the probe and the picture list.
            with patch.object(chapter_files, 'probe_summary', side_effect=probe if isinstance(probe, Exception) else None,
                              return_value=None if isinstance(probe, Exception) else probe), \
                    patch.object(chapter_files, 'frame_times', side_effect=times):
                # Run.
                return chapter_files.modify_job(job)

    # Scenario: a probe that raises ZeroDivisionError or TypeError (a bad frame rate). Failure means a crash.
    def test_zero_division_and_type_errors_fall_back(self):
        # Each error.
        for error in (ZeroDivisionError('x'), TypeError('x')):
            with self.subTest(error=type(error).__name__):
                # Answer with rounded times and a notice.
                result = self.run_with(error)
                self.assertIn('rounded', result['notice'])
                self.assertEqual(len(result['document']['editions'][0]['chapters'][0]['children']), 4)

    # Scenario: too many pictures. Failure means a very long listing or no notice.
    def test_too_many_pictures_is_refused_with_a_notice(self):
        # The listing says it is too long.
        result = self.run_with({'hasVideo': True, 'videoIndex': 0}, times=chapter_files.TooManyPictures('many'))
        self.assertIn('too many pictures', result['notice'])
        self.assertEqual(len(result['document']['editions'][0]['chapters'][0]['children']), 4)

    # Scenario: the cap covers a 3-hour 60 fps film (about 650,000 pictures) and the time limit is set.
    def test_the_cap_fits_a_long_film(self):
        # 3 hours at 60 fps.
        self.assertGreater(chapter_files.SNAP_MAX_PICTURES, 3 * 3600 * 60)
        # A limit exists.
        self.assertGreater(chapter_files.SNAP_LIMIT_SECONDS, 0)

    # Scenario: frame_times with a cap refuses a longer list and asks ffprobe for compact packet pts only.
    def test_frame_times_cap_and_command(self):
        # Fake ffprobe output: 5 packets.
        output = b'{"streams":[{"time_base":"1/1000"}],"packets":[{"pts":"0"},{"pts":"40"},{"pts":"80"},{"pts":"120"},{"pts":"160"}]}'
        # The command is captured.
        with patch.object(chapter_files, '_run', return_value=output) as run:
            # Within the cap: all times.
            self.assertEqual(len(chapter_files.frame_times('f', {'ffprobe': 'ffprobe'}, 0, 5)), 5)
            # Over the cap: refused.
            with self.assertRaises(chapter_files.TooManyPictures):
                chapter_files.frame_times('f', {'ffprobe': 'ffprobe'}, 0, 4)
        # Only the time base and packet pts are asked for.
        self.assertIn('stream=time_base:packet=pts', run.call_args[0][0])


# Protects #474: the app sends the media file for Generate and shows the helper's notice (the GUI itself cannot be clicked in a test).
class AppWiringTests(unittest.TestCase):
    # Scenario: the Swift source. Failure means the app never sends the file or drops the notice.
    def test_swift_sends_source_and_reads_notice(self):
        # The editor source.
        text = (Path(__file__).resolve().parent.parent / 'src' / 'apple' / 'ChapterEditor.swift').read_text(encoding='utf-8')
        # The reply carries the notice.
        self.assertIn('var notice: String?', text)
        # The notice reaches the status line.
        self.assertIn('if let notice = reply.notice', text)
        # Generate sends the source only with a video file.
        self.assertIn('if session.hasVideo { job.source = session.source.path }', text)


if __name__ == '__main__':
    unittest.main()
