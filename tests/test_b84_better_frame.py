# The smarter automatic chapter picture (build 84, D-366, D-374, issue #547).
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html
"""Generated clips only (FFmpeg lavfi sources and one generated title picture); the owner's film is never touched. The text
check needs the bundled picture helper, which is compiled from src/apple/image_prepare.swift; the tests skip when it cannot be built."""
# Path builds file paths.
from pathlib import Path
# subprocess runs FFmpeg to make the clips.
import subprocess
# sys extends the import path.
import sys
# tempfile makes scratch folders.
import tempfile
# time measures the timing test.
import time
# unittest is the test framework; mock swaps a function for a fake during one test.
import unittest
from unittest import mock

# The worker source folder is not a package, so add it to the import path first.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# The tests folder holds the shared fixture modules.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Tool paths (ffmpeg, ffprobe).
import chapter_fixtures as fx
# The code under test.
import chapter_pictures as pictures
# The picture helper's Python side.
import image_rules
# Shared media fixtures (FFMPEG path).
import media_fixtures as media
# Builds the picture helper.
import picture_fixtures

# The tool paths the picture code needs.
TOOLS = fx.TOOLS
# True only when both programs exist.
HAVE = bool(media.FFMPEG and TOOLS.get('ffprobe'))
# One second in nanoseconds.
S = 1_000_000_000
# A title card: white words on black, drawn by the helper's own SVG command (this FFmpeg has no drawtext).
TITLE_SVG = ('<svg xmlns="http://www.w3.org/2000/svg" width="640" height="360"><rect width="640" height="360" fill="black"/>'
             '<text x="320" y="200" font-size="80" font-family="Helvetica" fill="white" text-anchor="middle">TITLE CARD</text></svg>')


# Runs ffmpeg quietly; RuntimeError with its message when it fails.
def ffmpeg(*arguments):
    # Run it with every argument as text.
    done = subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-y', *map(str, arguments)], capture_output=True)
    # A non-zero exit means failure.
    if done.returncode:
        # Show FFmpeg's own message.
        raise RuntimeError(done.stderr.decode(errors='replace'))


# Joins two lavfi sources (the first, then the second) into one H.264 MP4 of 640 by 360 pictures at 25 a second.
def join(path, first, second, extra=()):
    # Both parts are made square and 4:2:0 so they can be joined.
    ffmpeg('-f', 'lavfi', '-i', first, '-f', 'lavfi', '-i', second, '-filter_complex',
           '[0:v]format=yuv420p,setsar=1[a];[1:v]format=yuv420p,setsar=1[b];[a][b]concat=n=2:v=1[v]', '-map', '[v]',
           '-c:v', 'libx264', '-g', '25', '-pix_fmt', 'yuv420p', *extra, path)


# The time in seconds of the picture a choice gave.
def seconds_of(source, number):
    # The source holds every picture time.
    return source['seconds'][number]


@unittest.skipUnless(HAVE and picture_fixtures.SWIFTC, 'FFmpeg and the Swift compiler are needed')
class BetterFrame(unittest.TestCase):
    # Builds the picture helper and the generated clips once.
    @classmethod
    def setUpClass(cls):
        # The helper (also sets MEEDYA_IMAGE_PREPARE).
        picture_fixtures.helper()
        # The scratch folder.
        holder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(holder.cleanup)
        # Keep its path.
        cls.root = Path(holder.name)
        # The title card picture, drawn by the helper.
        svg = cls.root / 'title.svg'
        svg.write_text(TITLE_SVG)
        # As a PNG.
        cls.title = cls.root / 'title.png'
        cls.title.write_bytes(image_rules.prepare(svg, 'chapter', fmt='png')['data'])
        # A title card shown for a number of seconds, as a lavfi-friendly movie source.
        cls.card = f'movie={cls.title},loop=loop=-1:size=1,scale=640:360,fps=25,trim=duration=%s'
        # Pictures with plenty of detail and no text (colour bars).
        cls.bars = 'smptebars=s=640x360:r=25:d=%s'
        # A moving test picture with no text.
        cls.busy = 'rgbtestsrc=s=640x360:r=25:d=%s'

    # A fresh scratch folder for pictures in each test.
    def setUp(self):
        # Each test gets its own folder name.
        self.folder = self.root / f'pictures-{self._testMethodName}'

    # The source and the choice for a chapter starting at `start` seconds.
    def choose(self, clip, start=0.0, limit=None, look=5):
        # Read the file once.
        source = pictures.frame_source(clip, TOOLS, look=look)
        # The choice.
        number, why = pictures.choose_frame(source, start, limit)
        # All three.
        return source, number, why

    # Scenario: two seconds of black, then colour bars. The black pictures are blank, so the choice is the first picture of the
    # bars, which is about two seconds in. A failure means a blank opening is still being used as the chapter picture.
    def test_black_then_bars_chooses_the_first_bars_picture(self):
        clip = self.root / 'black-bars.mp4'
        join(clip, 'color=c=black:s=640x360:r=25:d=2', self.bars % 3)
        source, number, why = self.choose(clip)
        self.assertAlmostEqual(seconds_of(source, number), 2.0, delta=0.05)
        self.assertEqual(why, 'first clear picture')

    # Scenario: two seconds of plain red, then a busy picture. A flat colour counts as blank.
    def test_a_flat_colour_is_blank(self):
        clip = self.root / 'red-busy.mp4'
        join(clip, 'color=c=red:s=640x360:r=25:d=2', self.busy % 3)
        source, number, why = self.choose(clip)
        self.assertAlmostEqual(seconds_of(source, number), 2.0, delta=0.05)

    # Scenario: a busy picture that fades in over 1.5 seconds. A picture still fading in is skipped, so the choice comes after
    # the fade. A failure means a half-faded picture is used.
    def test_a_fade_in_is_skipped(self):
        clip = self.root / 'fade.mp4'
        ffmpeg('-f', 'lavfi', '-i', self.busy % 6 + ',fade=in:d=1.5', '-c:v', 'libx264', '-g', '25', '-pix_fmt', 'yuv420p', clip)
        source, number, why = self.choose(clip)
        self.assertGreaterEqual(seconds_of(source, number), 1.45)

    # Scenario: two seconds of a title card with text, then bars. The text pictures are passed over.
    def test_text_is_passed_over(self):
        clip = self.root / 'text-bars.mp4'
        join(clip, self.card % 2, self.bars % 3)
        source, number, why = self.choose(clip)
        self.assertAlmostEqual(seconds_of(source, number), 2.0, delta=0.05)
        self.assertEqual(why, 'first clear picture')

    # Scenario: every candidate has text. The one with the least text is chosen, and nothing fails.
    def test_when_every_picture_has_text_the_least_text_is_chosen(self):
        clip = self.root / 'text-only.mp4'
        ffmpeg('-loop', '1', '-framerate', '25', '-i', self.title, '-t', '8', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', clip)
        source, number, why = self.choose(clip)
        self.assertEqual(why, 'least text')
        self.assertLess(number, len(source['seconds']))

    # Scenario: the chapter is only 0.8 seconds long and the picture after it is bars. The choice stays inside the chapter.
    def test_a_short_chapter_stays_before_the_next_chapter(self):
        clip = self.root / 'short.mp4'
        join(clip, 'color=c=black:s=640x360:r=25:d=3', self.bars % 3)
        source, number, why = self.choose(clip, 0.0, limit=0.8)
        self.assertLess(seconds_of(source, number), 0.8)
        self.assertEqual(why, 'start picture')
        # Without the limit the same file gives the bars at three seconds.
        source, number, _ = self.choose(clip)
        self.assertAlmostEqual(seconds_of(source, number), 3.0, delta=0.05)

    # Scenario: the same file asked twice gives the same picture numbers.
    def test_the_same_file_gives_the_same_pictures(self):
        clip = self.root / 'twice.mp4'
        join(clip, self.card % 1, self.bars % 4)
        first = self.choose(clip)[1:]
        second = self.choose(clip)[1:]
        self.assertEqual(first, second)

    # Scenario: a clip whose first picture is not blank has its exact start picture chosen, for a chapter that starts on a picture.
    def test_a_good_start_picture_is_the_exact_start_picture(self):
        clip = self.root / 'busy.mp4'
        ffmpeg('-f', 'lavfi', '-i', self.busy % 6, '-c:v', 'libx264', '-g', '25', '-pix_fmt', 'yuv420p', clip)
        source, number, why = self.choose(clip, 2.0)
        self.assertEqual(number, 50)
        self.assertEqual(why, 'first clear picture')

    # Scenario: the whole path through grab_frames stores a picture for each chapter and labels it, and never goes past the
    # next chapter's start.
    def test_grab_frames_uses_the_choice_for_every_chapter(self):
        clip = self.root / 'two-chapters.mp4'
        join(clip, 'color=c=black:s=640x360:r=25:d=2', self.bars % 6)
        first = {'start': 0, 'end': None, 'names': [{'name': 'One', 'language': 'eng'}]}
        second = {'start': 5 * S, 'end': None, 'names': [{'name': 'Two', 'language': 'eng'}]}
        added, failed, reason = pictures.grab_frames([first, second], clip, self.folder, TOOLS)
        self.assertEqual((added, failed, reason), (2, [], None))
        self.assertIn('picture 50', first['picture']['label'])
        self.assertIn('picture 125', second['picture']['label'])

    # Scenario: a sound-only file and Dolby Vision profile 5 are still refused, in the same words as before.
    def test_the_refusals_are_unchanged(self):
        sound = self.root / 'tone.m4a'
        ffmpeg('-f', 'lavfi', '-i', 'sine=d=2', '-c:a', 'aac', sound)
        chapter = {'start': 0, 'names': []}
        self.assertEqual(pictures.grab_frames([chapter], sound, self.folder, TOOLS)[2],
                         'This file has no pictures, so no frame can be used as a chapter picture.')
        clip = self.root / 'dv.mp4'
        ffmpeg('-f', 'lavfi', '-i', self.busy % 2, '-c:v', 'libx264', '-pix_fmt', 'yuv420p', clip)
        facts = {'transfer': '', 'profiles': [5], 'matrix': 'bt709', 'range': 'tv', 'primaries': 'bt709', 'peak': 1000.0}
        with mock.patch.object(pictures, '_video_facts', return_value=facts):
            self.assertEqual(pictures.grab_frames([chapter], clip, self.folder, TOOLS)[2], pictures.AUTOMATIC_DV5)

    # Scenario: when the text check cannot run, the first picture that is not blank is used and nothing fails.
    def test_without_the_text_check_the_first_non_blank_picture_is_used(self):
        clip = self.root / 'notext.mp4'
        join(clip, self.card % 2, self.bars % 3)
        with mock.patch.object(image_rules, 'text_check', side_effect=image_rules.PictureRefused('none')):
            source, number, why = self.choose(clip)
        self.assertEqual(why, 'first picture that is not blank')
        self.assertLess(seconds_of(source, number), 0.1)

    # Scenario: the setting is held between 1 and 15 seconds, and the candidate moments follow it.
    def test_the_look_setting_and_the_candidate_moments(self):
        self.assertEqual(pictures.look_seconds({}), 5)
        self.assertEqual(pictures.look_seconds({'MEEDYA_CHAPTER_LOOK': '99'}), 15)
        self.assertEqual(pictures.look_seconds({'MEEDYA_CHAPTER_LOOK': '0'}), 1)
        self.assertEqual(pictures.look_seconds({'MEEDYA_CHAPTER_LOOK': 'x'}), 5)
        self.assertEqual(pictures.candidate_offsets(5), [0.0, 0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 5.0])
        self.assertEqual(pictures.candidate_offsets(1), [0.0, 0.5, 1.0])

    # Scenario: HDR (PQ) without the exact colour filter gives a marked, non-blank picture. Needs an x265 encoder.
    def test_hdr_pq_gives_an_approximate_non_blank_picture(self):
        if 'libx265' not in subprocess.run([media.FFMPEG, '-hide_banner', '-encoders'], capture_output=True).stdout.decode():
            self.skipTest('this FFmpeg has no libx265 to make a PQ clip')
        clip = self.root / 'pq.mp4'
        ffmpeg('-f', 'lavfi', '-i', self.bars % 3 + ',format=yuv420p10le', '-c:v', 'libx265', '-x265-params',
               'log-level=error:colorprim=bt2020:transfer=smpte2084:colormatrix=bt2020nc:range=limited', '-tag:v', 'hvc1', clip)
        chapter = {'start': 0, 'names': []}
        with mock.patch.object(pictures, 'tonemapping_available', return_value=False):
            source = pictures.frame_source(clip, TOOLS)
            number, why = pictures.choose_frame(source, 0.0, None)
            added, failed, reason = pictures.grab_frames([chapter], clip, self.folder, TOOLS)
        self.assertTrue(source['approximate'])
        self.assertEqual(why, 'first clear picture')
        self.assertEqual((added, failed), (1, []))
        self.assertTrue(chapter['picture'].get('approximate'))

    # Scenario: the time one chapter takes on a 4K HEVC 10-bit clip is measured and printed (not a pass or fail limit beyond 60 s).
    def test_timing_on_a_4k_hevc_clip(self):
        if 'libx265' not in subprocess.run([media.FFMPEG, '-hide_banner', '-encoders'], capture_output=True).stdout.decode():
            self.skipTest('this FFmpeg has no libx265')
        clip = self.root / '4k.mp4'
        join(clip, 'color=c=black:s=3840x2160:r=25:d=2', 'rgbtestsrc=s=3840x2160:r=25:d=4',
             ('-c:v', 'libx265', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p10le', '-tag:v', 'hvc1', '-x265-params', 'log-level=error'))
        source = pictures.frame_source(clip, TOOLS)
        began = time.monotonic()
        number, why = pictures.choose_frame(source, 0.0, None)
        took = time.monotonic() - began
        print(f'\n[timing] choice for one chapter on a 4K HEVC 10-bit clip: {took:.2f} s ({why}, at {seconds_of(source, number):.2f} s)',
              file=sys.stderr)
        self.assertLess(took, 60)
        self.assertAlmostEqual(seconds_of(source, number), 2.0, delta=0.05)


if __name__ == '__main__':
    unittest.main()
