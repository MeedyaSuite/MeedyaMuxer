# Chapter pictures through the picture helper: every accepted format, the 2160 limit, the setting that lowers it, location
# removal, the size cap in the store, and the plain refusals (IL4; D-129 to D-132).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated pictures only. Needs ImageMagick, the Swift compiler (for the helper) and FFmpeg."""
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import chapter_files
import chapter_fixtures as fx
import chapter_pictures as pictures
import image_rules as rules
import picture_fixtures as pf

FFMPEG = shutil.which('ffmpeg')


@unittest.skipUnless(pf.MAGICK and pf.SWIFTC and FFMPEG, 'ImageMagick, the Swift compiler and FFmpeg are needed')
class Formats(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pf.helper()
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)
        cls.number = 0

    def setUp(self):
        Formats.number += 1
        self.store = self.root / f'store{self.number}'

    def job(self, path, **more):
        return chapter_files.picture_job({'image': str(path), 'pictureFolder': str(self.store), 'hasVideo': True, **more},
                                         fx.TOOLS)

    def test_each_accepted_format_becomes_a_jpeg_chapter_picture(self):
        for name in ('a.png', 'a.jpg', 'a.webp', 'a.avif', 'a.heic', 'a.svg'):
            with self.subTest(name):
                path = pf.make(name, '320x180', 'rgb(30,90,200)', folder=self.root)
                reply = self.job(path)
                picture = reply['picture']
                self.assertEqual(picture['format'], 'jpeg')
                self.assertEqual(pictures.load(self.store, picture)[:3], b'\xff\xd8\xff')
                self.assertIn('details', reply)
        jxl = pf.jxl_sample()
        if jxl:
            self.assertEqual(self.job(jxl)['picture']['format'], 'jpeg')

    def test_the_details_say_what_was_done(self):
        path = pf.make('wide.png', '4000x1000', 'rgb(1,2,3)', '-alpha', 'set', folder=self.root)
        lines = self.job(path)['details']
        self.assertIn('Converted from PNG to JPEG.', lines)
        self.assertTrue(any(line.startswith('Scaled down from 4000 × 1000 to 2160 × 540 pixels') for line in lines), lines)
        self.assertIn('Transparency filled with black.', lines)

    def test_a_wide_picture_is_at_most_2160_on_the_longest_side(self):
        picture = self.job(pf.make('uhd.png', '3840x2160', folder=self.root))['picture']
        self.assertEqual((picture['width'], picture['height']), (2160, 1215))

    def test_a_16000_pixel_wide_panorama_is_read_and_made_small(self):
        picture = self.job(pf.make('pano.png', '16000x400', folder=self.root))['picture']
        self.assertEqual((picture['width'], picture['height']), (2160, 54))

    def test_the_setting_lowers_the_size_and_cannot_raise_it(self):
        path = pf.make('mid.png', '2000x1000', folder=self.root)
        with mock.patch.dict('os.environ', {'MEEDYA_CHAPTER_SIDE': '1280'}):
            picture = self.job(path)['picture']
        self.assertEqual((picture['width'], picture['height']), (1280, 640))
        big = pf.make('big.png', '4000x1000', folder=self.root)
        with mock.patch.dict('os.environ', {'MEEDYA_CHAPTER_SIDE': '9000'}):
            picture = self.job(big)['picture']
        self.assertEqual(picture['width'], 2160)

    def test_a_jpeg_within_the_limits_is_kept_byte_for_byte_when_it_holds_no_location(self):
        path = pf.make('ok.jpg', '640x360', folder=self.root)
        picture = self.job(path)['picture']
        self.assertEqual(picture['sha256'], hashlib.sha256(path.read_bytes()).hexdigest())

    @unittest.skipUnless(shutil.which('exiftool'), 'exiftool is needed to put a place in the picture')
    def test_a_chosen_jpeg_loses_its_place_and_serial_number_unless_the_setting_keeps_them(self):
        path = pf.make('gps.jpg', '640x360', folder=self.root)
        subprocess.run(['exiftool', '-q', '-overwrite_original', '-GPSLatitude=51.5', '-GPSLatitudeRef=N', '-GPSLongitude=0.1',
                        '-GPSLongitudeRef=E', '-SerialNumber=SN42', '-Make=Maker', str(path)], check=True)
        reply = self.job(path)
        data = pictures.load(self.store, reply['picture'])
        self.assertNotEqual(data, path.read_bytes())
        self.assertNotIn(b'SN42', data)
        tags = subprocess.run(['exiftool', '-a', '-G1', '-s', '-'], input=data, capture_output=True).stdout.decode()
        self.assertNotIn('GPS', tags)
        self.assertIn('Maker', tags)
        self.assertIn("The place this picture was taken and the camera's serial number were removed.", reply['details'])
        with mock.patch.dict('os.environ', {'MEEDYA_KEEP_LOCATION': '1'}):
            kept = self.job(path)
        self.assertEqual(pictures.load(self.store, kept['picture']), path.read_bytes())

    def test_everything_else_is_refused_with_the_list_and_nothing_is_stored(self):
        for name in ('a.gif', 'a.tif', 'a.bmp', 'a.pdf'):
            with self.subTest(name):
                path = pf.make(name, folder=self.root)
                with self.assertRaises(ValueError) as caught:
                    self.job(path)
                self.assertIn('PNG, JPEG, SVG, AVIF, HEIC, JPEG XL and WebP', str(caught.exception))
        self.assertFalse(self.store.exists())

    def test_a_dangerous_svg_is_refused_with_the_reason(self):
        path = self.root / 'bad.svg'
        path.write_text('<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink">'
                        '<image xlink:href="http://example.com/a.png"/></svg>')
        with self.assertRaisesRegex(ValueError, r'http://example\.com/a\.png'):
            self.job(path)

    def test_an_over_large_picture_is_refused_before_it_is_decoded(self):
        path = pf.make('toowide.png', '16385x2', folder=self.root)
        with self.assertRaisesRegex(ValueError, '16385 by 2 pixels'):
            self.job(path)


class StoreCap(unittest.TestCase):
    """The size cap lives in chapter_pictures (to_png, grab_frame, store)."""

    @unittest.skipUnless(pf.MAGICK, 'ImageMagick is needed')
    def test_store_refuses_a_new_picture_over_the_cap_and_keeps_a_kept_one_as_it_is(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        big = pf.make('big.jpg', '2161x100', folder=root).read_bytes()
        with self.assertRaisesRegex(ValueError, 'largest chapter picture is 2160 pixels'):
            pictures.store(root / 's', big, 'file')
        with mock.patch.dict('os.environ', {'MEEDYA_CHAPTER_SIDE': '1000'}):
            with self.assertRaises(ValueError):
                pictures.store(root / 's', pf.make('mid.jpg', '1200x100', folder=root).read_bytes(), 'frame')
        self.assertEqual(pictures.store(root / 's', big, 'kept')['width'], 2161)       # already in a file: never changed

    @unittest.skipUnless(pf.MAGICK and FFMPEG, 'ImageMagick and FFmpeg are needed')
    def test_to_png_never_makes_a_picture_larger_than_the_cap(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        data = pf.make('wide.jpg', '3000x200', folder=root).read_bytes()
        png = pictures.to_png(data, fx.TOOLS)
        self.assertEqual(pictures.png_info(png)['width'], 2160)

    def test_the_grab_size_follows_a_lower_setting(self):
        source = (Path(__file__).resolve().parents[1] / 'src' / 'chapter_pictures.py').read_text()
        self.assertIn("grab_side = min(GRAB_SIDE, image_rules.side_limit('chapter'))", source)

    def test_the_old_constants_are_gone(self):
        for name in ('SIDE_VIDEO', 'SIDE_SOUND', 'MAX_SOURCE_SIDE', '_sips_facts', '_sips_jpeg', '_still_filter', 'SIPS'):
            self.assertFalse(hasattr(pictures, name), name)
        self.assertEqual(pictures.CHAPTER_SIDE, 2160)


if __name__ == '__main__':
    unittest.main()
