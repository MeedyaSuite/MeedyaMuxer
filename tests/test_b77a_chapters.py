# Build 77 package A: chapter set name check, snap_to_frame, Generate Sub-chapters on pictures, #439 items 1, 2 and 7.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Pure model tests (no media files, no network): each one fails without its fix."""
# Path builds the src folder path.
from pathlib import Path
# random makes the inputs for the old-versus-new snap comparison (seeded, so repeatable).
import random
# sys.path is extended so the product modules import.
import sys
# unittest supplies TestCase and the runner.
import unittest
# Fraction gives exact picture times.
from fractions import Fraction

# src/ holds the product modules under test.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# The tests folder too, for the shared media helpers.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# The chapter document model.
import chapters
# The worker's chapter file code (the generate action).
import chapter_files
# Generated clips and the tool paths.
import media_fixtures as media
# shutil.which finds ffprobe for the job's tool list.
import shutil
# tempfile gives a scratch folder for the clip.
import tempfile

# Nanoseconds per second.
NS = chapters.NS


# One chapter with a name, at a start in nanoseconds.
def chapter(start, name='A', end=None):
    # The model's own constructor, with one name.
    return chapters.new_chapter(start, [{'name': name, 'language': 'und'}], 0, end)


# A document with the given sets.
def document(*editions):
    # The same shape the app sends.
    return {'editions': list(editions)}


# The old linear snap, kept here as the reference the new one must agree with.
def old_snap(times, time):
    # Nearest so far, and its gap.
    best, distance = None, None
    # Walk the sorted list.
    for candidate in times:
        # Gap to the wanted time.
        gap = abs(candidate - time)
        # Strictly nearer wins, so a tie keeps the earlier.
        if distance is None or gap < distance:
            best, distance = candidate, gap
        # Growing gap after the time: stop.
        elif candidate > time:
            break
    # The time itself when there were no pictures.
    return best if best is not None else time


# Tests for #263.
class SetNameCheck(unittest.TestCase):
    # A set name with a line break is an error.
    def test_set_name_line_break(self):
        # One set whose name has a line break.
        edition = chapters.new_edition([chapter(0)])
        edition['names'] = [{'name': 'One\nTwo', 'language': 'en'}]
        # Run the checks.
        problems = chapters.check(document(edition))
        # A bad-name error against set 0.
        self.assertTrue([p for p in problems if p['code'] == 'bad-name' and p['edition'] == 0 and p['level'] == 'error'])

    # A clean set name is not flagged.
    def test_clean_set_name(self):
        # One set with a plain name.
        edition = chapters.new_edition([chapter(0)])
        edition['names'] = [{'name': 'Main', 'language': 'en'}]
        # No bad-name problem.
        self.assertFalse([p for p in chapters.check(document(edition)) if p['code'] == 'bad-name'])


# Tests for #427 and #426.
class Snapping(unittest.TestCase):
    # The binary search agrees with the old scan on random inputs.
    def test_agrees_with_old(self):
        # Seeded random numbers.
        rng = random.Random(7)
        # Many trials, with ties and duplicates likely (small number range).
        for _ in range(3000):
            # A sorted list that may be empty.
            times = sorted(rng.randrange(0, 60) for _ in range(rng.randrange(0, 12)))
            # A wanted time that may be outside the list.
            wanted = rng.randrange(-5, 70)
            # Same answer.
            self.assertEqual(chapters.snap_to_frame(times, wanted), old_snap(times, wanted), (times, wanted))

    # 25 fps, 7 equal parts: no chapter is off a picture.
    def test_generate_parts_on_pictures(self):
        # 10 seconds of 25 fps pictures, as nanoseconds.
        grid = [round(Fraction(n, 25) * NS) for n in range(250)]
        # A parent covering the clip.
        parent = chapter(0, 'P', 10 * NS)
        # Seven parts, snapped.
        chapters.generate_sub_chapters(parent, parts=7, frame_times_ns=grid)
        # Every child start is a picture time.
        self.assertEqual(len(parent['children']), 7)
        for child in parent['children']:
            self.assertIn(child['start'], grid)
        # The editor's own check raises no not-on-a-frame warning.
        edition = chapters.new_edition([parent])
        problems = chapters.check(document(edition), frame_times=grid)
        self.assertFalse([p for p in problems if p['code'] == 'not-on-a-frame' and p['path'] != [0]])

    # Without picture times the old rounding is kept (and the same job is off the grid).
    def test_generate_without_pictures_unchanged(self):
        # No picture times given.
        parent = chapter(0, 'P', 10 * NS)
        chapters.generate_sub_chapters(parent, parts=7)
        # The second start is 10/7 s rounded to a nanosecond, not on a 25 fps picture.
        self.assertEqual(parent['children'][1]['start'], round(Fraction(10 * NS, 7)))


# Tests for #439.
class Followups(unittest.TestCase):
    # Item 1: with a play-order first set, the collision error points at the written set.
    def test_collision_points_at_written_set(self):
        # An ordered first set and a plain second set with two starts 0.4 ms apart.
        first = chapters.new_edition([chapter(0)])
        first['ordered'] = True
        second = chapters.new_edition([chapter(0, 'A'), chapter(400_000, 'B')])
        # Check as MP3 (thousandths).
        problems = [p for p in chapters.check(document(first, second), output='mp3')
                    if p['code'] == 'same-start-after-rounding']
        # One error, against set 1 (the second set).
        self.assertEqual([p['edition'] for p in problems], [1])

    # Item 2: OGM export refuses two starts under 1 ms apart, naming both.
    def test_ogm_export_refuses_collision(self):
        # Two chapters 0.4 ms apart.
        edition = chapters.new_edition([chapter(0, 'Intro'), chapter(400_000, 'Next')])
        # Export raises, and the message names both chapters.
        with self.assertRaises(ValueError) as caught:
            chapters.export_ogm(document(edition))
        self.assertIn('Intro', str(caught.exception))
        self.assertIn('Next', str(caught.exception))

    # Item 2: a normal list still exports.
    def test_ogm_export_normal(self):
        # Two chapters a second apart.
        edition = chapters.new_edition([chapter(0, 'Intro'), chapter(NS, 'Next')])
        # Exports.
        self.assertIn('CHAPTER02=0:00:01.000', chapters.export_ogm(document(edition)))

    # Item 7: Arabic-Indic digits are not a time.
    def test_parse_time_ascii_only(self):
        # ASCII works.
        self.assertEqual(chapters.parse_time('0:01.5'), NS + NS // 2)
        # The same time in Arabic-Indic digits is refused.
        with self.assertRaises(ValueError):
            chapters.parse_time('٠:٠١.٥')


# The worker's generate action with a real 25 fps clip (needs FFmpeg).
@unittest.skipUnless(media.FFMPEG, 'FFmpeg is needed')
class GenerateWithClip(unittest.TestCase):
    # The job names the clip, so the new chapters land on pictures; without it they do not.
    def test_job_snaps_to_pictures(self):
        # A 4 second 25 fps clip in a scratch folder.
        with tempfile.TemporaryDirectory() as folder:
            clip = media.make_clip(Path(folder) / 'c.mp4', media.H264, 0, seconds=4, sound=False, picture_rate=Fraction(25))
            # The tools the job passes in.
            tools = {'ffmpeg': media.FFMPEG, 'ffprobe': shutil.which('ffprobe') or str(Path(media.FFMPEG).with_name('ffprobe'))}
            # A parent over the whole clip, split into 7 parts.
            parent = chapter(0, 'P', 4 * NS)
            job = {'document': document(chapters.new_edition([parent])), 'action': 'generate', 'edition': 0, 'path': [0],
                   'parts': 7, 'source': str(clip), 'tools': tools}
            # Run the action.
            result = chapter_files.modify_job(job)['document']
            # Every new start is a multiple of 40 ms.
            starts = [c['start'] for c in result['editions'][0]['chapters'][0]['children']]
            self.assertEqual(len(starts), 7)
            self.assertTrue(all(start % 40_000_000 == 0 for start in starts), starts)


if __name__ == '__main__':
    unittest.main()
