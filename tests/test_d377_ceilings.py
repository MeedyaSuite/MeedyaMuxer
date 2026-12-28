# Picture ceilings, frame grabs that follow the chapter size setting, and format limits (build 84, D-377, issue #555).
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html
"""Generated pictures (ImageMagick) and generated clips (FFmpeg) only. The cover rules are called directly; the picture helper is
compiled from src/apple/image_prepare.swift. Skipped without ImageMagick, the Swift compiler or FFmpeg."""
# Path builds file paths.
from pathlib import Path
# subprocess runs FFmpeg.
import subprocess
# sys extends the import path.
import sys
# tempfile makes scratch folders.
import tempfile
# unittest is the test framework; mock changes the environment for one block.
import unittest
from unittest import mock

# The worker source folder is not a package, so add it to the import path first.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# The tests folder holds the shared fixture modules.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Tool paths.
import chapter_fixtures as fx
# The code under test.
import chapter_pictures as pictures
import image_rules as rules
# The worker, for the per-format cover limits.
import remux_helper as worker
# Shared media fixtures.
import media_fixtures as media
# Makes pictures and builds the helper.
import picture_fixtures as pf

# Everything needed.
NEEDED = unittest.skipUnless(pf.MAGICK and pf.SWIFTC, 'ImageMagick and the Swift compiler are needed')
# Cover side settings that raise the limit as far as the ceiling.
RAISED = {'MEEDYA_COVER_SIDE': '10000'}


# The width and height of a JPEG or PNG given as bytes.
def size_of(data):
    # A PNG starts with the PNG signature; anything else is read as a JPEG.
    info = pictures.png_info(data) if data[:8] == b'\x89PNG\r\n\x1a\n' else pictures.jpeg_info(data)
    # The pair.
    return info['width'], info['height']


@NEEDED
class Ceilings(unittest.TestCase):
    # Builds the helper and the big pictures once.
    @classmethod
    def setUpClass(cls):
        # The helper (also sets MEEDYA_IMAGE_PREPARE).
        pf.helper()
        # A scratch folder.
        holder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(holder.cleanup)
        # Its path.
        cls.root = Path(holder.name)
        # A smooth 9000 x 6000 JPEG (under 1 MB) and PNG, and a noisy 9000 x 6000 JPEG (about 34 MB, far over every format's byte limit).
        cls.smooth = pf.make('smooth.jpg', '9000x6000', 'rgb(30,60,200)', '-quality', '90', folder=cls.root).read_bytes()
        cls.smooth_png = pf.make('smooth.png', '9000x6000', 'rgb(30,60,200)', folder=cls.root).read_bytes()
        cls.noisy_path = cls.root / 'noisy.jpg'
        pf.magick('-size', '9000x6000', 'xc:gray', '+noise', 'Random', '-quality', '85', cls.noisy_path)
        cls.noisy = cls.noisy_path.read_bytes()

    # Scenario: the chapter picture ceiling is 4320 and the cover ceiling 10000; the defaults stay 2160 and 5000.
    def test_the_ceilings_and_defaults(self):
        self.assertEqual((rules.side_limit('chapter', {}), rules.side_limit('cover', {})), (2160, 5000))
        self.assertEqual(rules.side_limit('chapter', {'MEEDYA_CHAPTER_SIDE': '4320'}), 4320)
        self.assertEqual(rules.side_limit('chapter', {'MEEDYA_CHAPTER_SIDE': '4400'}), 4320)
        self.assertEqual(rules.side_limit('cover', {'MEEDYA_COVER_SIDE': '10000'}), 10000)
        self.assertEqual(rules.side_limit('cover', {'MEEDYA_COVER_SIDE': '10001'}), 10000)

    # Scenario: a chapter picture chosen from a file is accepted at 4320 and held to 4320 when the setting asks for more.
    def test_a_chapter_picture_is_accepted_at_4320_and_clamped_above(self):
        path = pf.make('wide.png', '6000x1000', folder=self.root)
        with mock.patch.dict('os.environ', {'MEEDYA_CHAPTER_SIDE': '4320'}):
            done = rules.prepare(path, 'chapter')
        self.assertEqual(done['width'], 4320)
        with mock.patch.dict('os.environ', {'MEEDYA_CHAPTER_SIDE': '4400'}):
            done = rules.prepare(path, 'chapter')
        self.assertEqual(done['width'], 4320)
        # By default it is 2160.
        self.assertEqual(rules.prepare(path, 'chapter')['width'], 2160)

    # Scenario: an MP4 or MOV cover (and the same function serves an MP3 cover) within the raised ceiling is kept as it is.
    def test_a_big_cover_within_the_raised_ceiling_is_kept_as_it_is(self):
        with mock.patch.dict('os.environ', RAISED):
            kept, _lines = rules.front_cover(self.smooth)
            kept_png, _ = rules.front_cover(self.smooth_png)
        self.assertEqual(size_of(kept), (9000, 6000))
        self.assertEqual(size_of(kept_png), (9000, 6000))
        # Without the setting the same cover is made smaller, as before.
        converted, _lines = rules.front_cover(self.smooth)
        self.assertEqual(max(size_of(converted)), 5000)

    # Scenario: FLAC holds a cover of at most 8 MB (the limit the code already has). A 34 MB 9000 x 6000 cover is lowered only as
    # far as that needs: it stays far above the person's default of 5000 when the setting is raised, and fits the limit.
    def test_a_flac_cover_is_lowered_only_as_far_as_needed(self):
        limit = worker.audio_cover_limit('.flac')
        with mock.patch.dict('os.environ', RAISED):
            done = rules.convert_carried_cover(self.noisy, max_bytes=limit)
            kind, before, after = worker.audio_cover_decision(self.noisy, {'codec_name': 'mjpeg', 'index': 1}, '.flac')
        self.assertLessEqual(len(done['data']), limit)
        # It was lowered (the original is far over the limit) and is still a good size, not the setting's lower number.
        self.assertLess(done['width'], 9000)
        self.assertGreater(done['width'], 3000)
        # The loss item lists it: the decision is 'convert', the phrase names the 8 MB limit and the sizes.
        self.assertEqual((kind, before), ('convert', (9000, 6000)))
        phrase = worker.audio_cover_phrase({'codec_name': 'mjpeg', 'index': 1}, '.flac', before, after)
        self.assertTrue(phrase.startswith('cover picture converted:'))
        self.assertIn('at most 8 MB', phrase)

    # Scenario: an OGG file holds a cover of at most 1 MB (the limit the code already has): the same rule at its own limit.
    def test_an_ogg_cover_is_lowered_only_as_far_as_needed(self):
        limit = worker.audio_cover_limit('.ogg')
        with mock.patch.dict('os.environ', RAISED):
            done = rules.convert_carried_cover(self.noisy, max_bytes=limit)
        self.assertLessEqual(len(done['data']), limit)
        self.assertLess(done['width'], 9000)

    # Scenario: a cover whose size already fits a format's limit is not touched by that limit (a 9000 x 6000 JPEG under 1 MB
    # stays at full size for FLAC and OGG, which hold JPEG).
    def test_a_cover_that_fits_the_format_limit_is_kept(self):
        for extension in ('.flac', '.ogg'):
            with mock.patch.dict('os.environ', RAISED):
                kind, info, _ = worker.audio_cover_decision(self.smooth, {'codec_name': 'mjpeg', 'index': 1}, extension)
            self.assertEqual((kind, (info['width'], info['height'])), ('keep', (9000, 6000)), extension)

    # Scenario: frame grabs follow the chapter size setting, and a typical 2160 frame of a 4K clip is measured.
    @unittest.skipUnless(media.FFMPEG and fx.TOOLS.get('ffprobe'), 'FFmpeg is needed')
    def test_frame_grabs_follow_the_chapter_size_setting(self):
        clip = self.root / '4k.mp4'
        done = subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=3840x2160:r=25:d=1',
                               '-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(clip)], capture_output=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        folder = self.root / 'grabs'
        # Default: 2160 on the longest side.
        picture = pictures.grab_frame(clip, 3, folder, fx.TOOLS)
        self.assertEqual((picture['width'], picture['height']), (2160, 1215))
        print(f'\n[size] a 2160 frame of a generated 4K clip is {picture["bytes"]} bytes', file=sys.stderr)
        self.assertLessEqual(picture['bytes'], pictures.MAX_BYTES)
        # Raised to 3000.
        with mock.patch.dict('os.environ', {'MEEDYA_CHAPTER_SIDE': '3000'}):
            picture = pictures.grab_frame(clip, 3, folder, fx.TOOLS)
        self.assertEqual(picture['width'], 3000)
        # Lowered to 1280.
        with mock.patch.dict('os.environ', {'MEEDYA_CHAPTER_SIDE': '1280'}):
            picture = pictures.grab_frame(clip, 3, folder, fx.TOOLS)
        self.assertEqual(picture['width'], 1280)


if __name__ == '__main__':
    unittest.main()
