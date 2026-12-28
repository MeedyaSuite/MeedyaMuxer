# Chapter pictures through the picture helper: every accepted format, the 2160 limit, the setting that lowers it, location
# removal, the size cap in the store, and the plain refusals (IL4; D-129 to D-132).
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html
"""Generated pictures only. Needs ImageMagick, the Swift compiler (for the helper) and FFmpeg."""
# hashlib computes the SHA-256 that identifies a stored picture.
import hashlib
# Path builds file paths.
from pathlib import Path
# shutil.which finds ffmpeg and exiftool on PATH.
import shutil
# subprocess runs exiftool to put and read picture metadata.
import subprocess
# sys extends the import path.
import sys
# tempfile makes scratch folders.
import tempfile
# unittest is the test framework.
import unittest
# mock.patch.dict sets environment variables for one block.
from unittest import mock

# The worker source folder is not a package, so add it to the import path first.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# The tests folder holds the shared fixture modules.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# The worker function behind the picture command (picture_job).
import chapter_files
# Fixture helpers (tool paths).
import chapter_fixtures as fx
# The picture store and the PNG helpers.
import chapter_pictures as pictures
# Makes generated test pictures in each format and finds ImageMagick and swiftc.
import picture_fixtures as pf

# The ffmpeg path, or None when missing.
FFMPEG = shutil.which('ffmpeg')


# Protects the chapter-picture import path: each accepted format becomes a JPEG, large pictures are scaled to the 2160-pixel limit
# (or a lower setting, never higher), location data is removed from JPEGs, and everything else is refused plainly (IL4; D-129 to D-132).
# A failure means a picture format stops working, a picture is stored too large, or private location data would be embedded in a file.
@unittest.skipUnless(pf.MAGICK and pf.SWIFTC and FFMPEG, 'ImageMagick, the Swift compiler and FFmpeg are needed')
class Formats(unittest.TestCase):
    # Builds the Swift picture helper once and makes a scratch folder for all tests.
    @classmethod
    def setUpClass(cls):
        # Compile (or find) the Swift helper that decodes pictures.
        pf.helper()
        # The scratch folder disappears when the class finishes.
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        # Keep the folder path.
        cls.root = Path(folder.name)
        # A counter that gives each test its own picture store.
        cls.number = 0

    # Gives each test its own empty picture store path (the folder is created by the store on first use).
    def setUp(self):
        # Increment the class-wide counter.
        Formats.number += 1
        # The store folder for this test.
        self.store = self.root / f'store{self.number}'

    # Runs the worker picture command on one image file and returns its reply dict.
    # Input: path, extra job fields. Raises ValueError when the picture is refused.
    def job(self, path, **more):
        # The job names the image, the store folder and that the file has video; extra fields override.
        return chapter_files.picture_job({'image': str(path), 'pictureFolder': str(self.store), 'hasVideo': True, **more},
                                         fx.TOOLS)

    # Scenario: PNG, JPEG, WebP, AVIF, HEIC and SVG files (and JPEG XL when the machine can make one) are imported.
    # A failure means a format is no longer accepted or is not converted to a JPEG.
    def test_each_accepted_format_becomes_a_jpeg_chapter_picture(self):
        # One sub-test per file name, so one failing format does not hide the others.
        for name in ('a.png', 'a.jpg', 'a.webp', 'a.avif', 'a.heic', 'a.svg'):
            # subTest labels a failure with the file name.
            with self.subTest(name):
                # Generate a 320x180 blue picture in that format.
                path = pf.make(name, '320x180', 'rgb(30,90,200)', folder=self.root)
                # Import it.
                reply = self.job(path)
                # The description of the stored picture.
                picture = reply['picture']
                # It is stored as JPEG.
                self.assertEqual(picture['format'], 'jpeg')
                # The stored bytes start with the JPEG marker FF D8 FF.
                self.assertEqual(pictures.load(self.store, picture)[:3], b'\xff\xd8\xff')
                # The reply explains what was done.
                self.assertIn('details', reply)
        # JPEG XL can only be tested when a sample can be made on this machine.
        jxl = pf.jxl_sample()
        # Skip when none exists.
        if jxl:
            # JPEG XL is converted to JPEG too.
            self.assertEqual(self.job(jxl)['picture']['format'], 'jpeg')

    # Scenario: a 4000x1000 PNG with transparency.
    # A failure means the person is not told the conversion, the scaling or the transparency fill.
    def test_the_details_say_what_was_done(self):
        # A wide picture with an alpha (transparency) channel.
        path = pf.make('wide.png', '4000x1000', 'rgb(1,2,3)', '-alpha', 'set', folder=self.root)
        # The explanation lines.
        lines = self.job(path)['details']
        # The format change is stated.
        self.assertIn('Converted from PNG to JPEG.', lines)
        # The scaling from 4000 x 1000 down to 2160 x 540 is stated.
        self.assertTrue(any(line.startswith('Scaled down from 4000 × 1000 to 2160 × 540 pixels') for line in lines), lines)
        # JPEG has no transparency, so the fill is stated.
        self.assertIn('Transparency filled with black.', lines)

    # Scenario: a 3840x2160 picture.
    # A failure means the longest side is not limited to 2160 or the shape changes (2160x1215 keeps 16:9).
    def test_a_wide_picture_is_at_most_2160_on_the_longest_side(self):
        # Import a UHD picture.
        picture = self.job(pf.make('uhd.png', '3840x2160', folder=self.root))['picture']
        # Longest side 2160, the other side scaled in proportion.
        self.assertEqual((picture['width'], picture['height']), (2160, 1215))

    # Scenario: a 16000x400 panorama (inside the 16384 input limit).
    # A failure means very wide pictures are refused or not shrunk.
    def test_a_16000_pixel_wide_panorama_is_read_and_made_small(self):
        # Import the panorama.
        picture = self.job(pf.make('pano.png', '16000x400', folder=self.root))['picture']
        # Shrunk to 2160 wide, 54 high.
        self.assertEqual((picture['width'], picture['height']), (2160, 54))

    # Scenario: the MEEDYA_CHAPTER_SIDE setting is 1280 (lowers the limit) and 9000 (tries to raise it).
    # A failure means the setting cannot lower the limit or can exceed the fixed 2160 maximum.
    def test_the_setting_lowers_the_size_and_cannot_pass_the_ceiling(self):
        # A 2000x1000 picture.
        path = pf.make('mid.png', '2000x1000', folder=self.root)
        # Set the limit to 1280 for this block only.
        with mock.patch.dict('os.environ', {'MEEDYA_CHAPTER_SIDE': '1280'}):
            # Import under the lower limit.
            picture = self.job(path)['picture']
        # Scaled to 1280 x 640.
        self.assertEqual((picture['width'], picture['height']), (1280, 640))
        # A 5000x1000 picture.
        big = pf.make('big.png', '5000x1000', folder=self.root)
        # Raise the limit to 4000 (allowed, D-377).
        with mock.patch.dict('os.environ', {'MEEDYA_CHAPTER_SIDE': '4000'}):
            # Import under the raised limit.
            picture = self.job(big)['picture']
        # The raised limit applies.
        self.assertEqual(picture['width'], 4000)
        # Try to raise the limit to 9000.
        with mock.patch.dict('os.environ', {'MEEDYA_CHAPTER_SIDE': '9000'}):
            # Import under the "higher" limit.
            picture = self.job(big)['picture']
        # The ceiling of 4320 applies.
        self.assertEqual(picture['width'], 4320)

    # Scenario: a 640x360 JPEG with no location data.
    # A failure means a good JPEG is re-encoded (quality loss) instead of being kept exactly.
    def test_a_jpeg_within_the_limits_is_kept_byte_for_byte_when_it_holds_no_location(self):
        # Generate the JPEG.
        path = pf.make('ok.jpg', '640x360', folder=self.root)
        # Import it.
        picture = self.job(path)['picture']
        # The stored picture hash equals the hash of the original bytes: kept byte for byte.
        self.assertEqual(picture['sha256'], hashlib.sha256(path.read_bytes()).hexdigest())

    # Needs exiftool to write the test metadata.
    @unittest.skipUnless(shutil.which('exiftool'), 'exiftool is needed to put a place in the picture')
    # Scenario: a JPEG with GPS position, a camera serial number and a maker name is imported, then imported again with MEEDYA_KEEP_LOCATION=1.
    # A failure means private location or serial data is embedded in the file, the harmless Make tag is lost, or the keep-it setting does not work.
    def test_a_chosen_jpeg_loses_its_place_and_serial_number_unless_the_setting_keeps_them(self):
        # Generate the JPEG.
        path = pf.make('gps.jpg', '640x360', folder=self.root)
        # Write GPS latitude 51.5 N, longitude 0.1 E, a serial number and a maker into the file (-overwrite_original: no backup copy).
        subprocess.run(['exiftool', '-q', '-overwrite_original', '-GPSLatitude=51.5', '-GPSLatitudeRef=N', '-GPSLongitude=0.1',
                        '-GPSLongitudeRef=E', '-SerialNumber=SN42', '-Make=Maker', str(path)], check=True)
        # Import with the default settings.
        reply = self.job(path)
        # The stored bytes.
        data = pictures.load(self.store, reply['picture'])
        # The picture was re-written, not kept as it was.
        self.assertNotEqual(data, path.read_bytes())
        # The serial number is not in the stored bytes.
        self.assertNotIn(b'SN42', data)
        # Ask exiftool to list every tag of the stored picture (read from standard input).
        tags = subprocess.run(['exiftool', '-a', '-G1', '-s', '-'], input=data, capture_output=True).stdout.decode()
        # No GPS tags remain.
        self.assertNotIn('GPS', tags)
        # Other tags such as the maker are kept.
        self.assertIn('Maker', tags)
        # The person is told what was removed.
        self.assertIn("The place this picture was taken and the camera's serial number were removed.", reply['details'])
        # The setting that keeps the location and serial number.
        with mock.patch.dict('os.environ', {'MEEDYA_KEEP_LOCATION': '1'}):
            # Import again with that setting.
            kept = self.job(path)
        # Now the stored bytes equal the original file exactly.
        self.assertEqual(pictures.load(self.store, kept['picture']), path.read_bytes())

    # Scenario: GIF, TIFF, BMP and PDF files are offered.
    # A failure means an unsupported format is accepted, the message does not list what is allowed, or a refused file leaves a store folder behind.
    def test_everything_else_is_refused_with_the_list_and_nothing_is_stored(self):
        # One sub-test per refused format.
        for name in ('a.gif', 'a.tif', 'a.bmp', 'a.pdf'):
            # subTest labels a failure with the file name.
            with self.subTest(name):
                # Generate a file in that format.
                path = pf.make(name, folder=self.root)
                # The import must raise ValueError.
                with self.assertRaises(ValueError) as caught:
                    # Try to import it.
                    self.job(path)
                # The message lists the accepted formats.
                self.assertIn('PNG, JPEG, SVG, AVIF, HEIC, JPEG XL and WebP', str(caught.exception))
        # No store folder was created for any refused file.
        self.assertFalse(self.store.exists())

    # Scenario: an SVG that loads an image from a web address.
    # A failure means a picture could make the app fetch from the internet or leak data, or the refusal does not name the address.
    def test_a_dangerous_svg_is_refused_with_the_reason(self):
        # Where the bad SVG goes.
        path = self.root / 'bad.svg'
        # Write an SVG with an <image> whose xlink:href points to http://example.com/a.png (an outside reference).
        path.write_text('<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink">'
                        '<image xlink:href="http://example.com/a.png"/></svg>')
        # The refusal must name the outside address (the dot is escaped in the pattern).
        with self.assertRaisesRegex(ValueError, r'http://example\.com/a\.png'):
            # Try to import it.
            self.job(path)

    # Scenario: a PNG 16385 pixels wide (one over the 16384 input limit) and 2 high.
    # A failure means huge pictures are decoded (memory use) before being refused, or the message does not give the size.
    def test_an_over_large_picture_is_refused_before_it_is_decoded(self):
        # Generate the over-wide picture.
        path = pf.make('toowide.png', '16385x2', folder=self.root)
        # The refusal gives the size in plain words.
        with self.assertRaisesRegex(ValueError, '16385 by 2 pixels'):
            # Try to import it.
            self.job(path)


# Protects the size cap inside the picture store itself (not only in the import command), so no code path can store an oversized new picture.
class StoreCap(unittest.TestCase):
    """The size cap lives in chapter_pictures (to_png, grab_frame, store)."""

    @unittest.skipUnless(pf.MAGICK, 'ImageMagick is needed')
    # Scenario: store a 2161x100 JPEG as a new file picture, then with the setting at 1000 store a 1200-wide frame, then store the big one as already kept.
    # A failure means a too-large new picture is stored, or an already-kept picture is changed (which would alter a person's existing file).
    def test_store_refuses_a_new_picture_over_the_cap_and_keeps_a_kept_one_as_it_is(self):
        # The scratch folder is removed when the test ends.
        folder = tempfile.TemporaryDirectory()
        # Register the removal.
        self.addCleanup(folder.cleanup)
        # The folder path.
        root = Path(folder.name)
        # A JPEG one pixel over the 2160 cap, as bytes.
        big = pf.make('big.jpg', '2161x100', folder=root).read_bytes()
        # A new picture over the cap is refused with the limit in the message.
        with self.assertRaisesRegex(ValueError, 'largest chapter picture is 2160 pixels'):
            # Store as a new picture from a file.
            pictures.store(root / 's', big, 'file')
        # Lower the cap to 1000 for this block.
        with mock.patch.dict('os.environ', {'MEEDYA_CHAPTER_SIDE': '1000'}):
            # A 1200-wide frame grab is over the lowered cap and is refused.
            with self.assertRaises(ValueError):
                # Store the 1200x100 frame.
                pictures.store(root / 's', pf.make('mid.jpg', '1200x100', folder=root).read_bytes(), 'frame')
        # A picture already in the file (kind kept) is stored as it is, even at 2161 wide.
        self.assertEqual(pictures.store(root / 's', big, 'kept')['width'], 2161)       # already in a file: never changed

    # Needs ImageMagick to make the picture and FFmpeg for the conversion.
    @unittest.skipUnless(pf.MAGICK and FFMPEG, 'ImageMagick and FFmpeg are needed')
    # Scenario: a 3000x200 JPEG is converted to PNG.
    # A failure means the conversion can produce a picture wider than the 2160 cap.
    def test_to_png_never_makes_a_picture_larger_than_the_cap(self):
        # Scratch folder.
        folder = tempfile.TemporaryDirectory()
        # Register the removal.
        self.addCleanup(folder.cleanup)
        # The folder path.
        root = Path(folder.name)
        # A wide JPEG as bytes.
        data = pf.make('wide.jpg', '3000x200', folder=root).read_bytes()
        # Convert to PNG with the helper tools.
        png = pictures.to_png(data, fx.TOOLS)
        # Width is capped at 2160.
        self.assertEqual(pictures.png_info(png)['width'], 2160)

    # Scenario: read chapter_pictures.py as text and look for the grab-size line.
    # A failure means a frame grab would ignore a lowered size setting. This pins source text, so a comment must not be placed inside that line.
    def test_the_grab_size_follows_a_lower_setting(self):
        # The worker source as text.
        source = (Path(__file__).resolve().parents[1] / 'src' / 'engine' / 'chapter_pictures.py').read_text()
        # The grab size is the chapter side limit itself (D-377); there is no fixed 1280 any more.
        self.assertIn("grab_side = image_rules.side_limit('chapter')", source)
        self.assertNotIn('GRAB_SIDE', source)

    # Scenario: names from the old sips-based code must no longer exist.
    # A failure means dead code or an old size rule has come back.
    def test_the_old_constants_are_gone(self):
        # Each removed name.
        for name in ('SIDE_VIDEO', 'SIDE_SOUND', 'MAX_SOURCE_SIDE', '_sips_facts', '_sips_jpeg', '_still_filter', 'SIPS'):
            # The module must not have it.
            self.assertFalse(hasattr(pictures, name), name)
        # The chapter side constant is 2160.
        self.assertEqual(pictures.CHAPTER_SIDE, 2160)


# Run the tests when the file is started directly.
if __name__ == '__main__':
    # unittest.main discovers and runs the classes above.
    unittest.main()
