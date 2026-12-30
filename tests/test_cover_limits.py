# Cover art: the front cover of a library package is at most 5000 pixels, in JPEG or PNG; sidecar files stay as they are (IL5).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated files only. A real library package is written for each case, and the cover is read back with FFprobe and with
Apple's reader (tests/cover_check.swift, AVFoundation)."""
# hashlib gives SHA-256 so cover bytes can be compared with what Apple's reader finds.
import hashlib
# Path handles file locations portably.
from pathlib import Path
# shutil.which finds optional tools (mkvextract, exiftool) on the PATH.
import shutil
# subprocess runs the Swift compiler, the Apple reader program and exiftool.
import subprocess
# sys lets us extend the import path.
import sys
# unittest is the standard test framework.
import unittest

# Make the application source importable.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Make the tests folder importable for the shared fixture modules.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# JPEG header reader used to measure a cover's width and height.
import chapter_pictures
# The app's picture rules (here: removing private data from PNG files).
import image_rules as rules
# Fixtures that make test pictures and compile the picture helper.
import picture_fixtures as pf
# The worker module under test.
import remux_helper as worker
# Shared base classes that make generated media files and library packages.
import test_container_faults as base

# Swift program that asks AVFoundation (Apple's media framework) for the cover artwork in a file.
COVER_CHECK = Path(__file__).resolve().parent / 'cover_check.swift'
# Cache of the compiled reader (a list, so the module-level name can be filled without 'global').
_built = []


# Returns [(size, sha256)] for every artwork item Apple's reader finds in the file at path.
# Compiles the Swift reader on first use (side effect: a build in the scratch folder) and raises RuntimeError with the
# compiler's last 1500 characters if that fails.
def apple_covers(path):
    """[(size, sha256)] of the artwork items Apple's reader finds in `path`."""
    # Compile only once per test run.
    if not _built:
        # Where the compiled reader will be written.
        out = pf.scratch() / 'cover_check'
        # Run the Swift compiler through xcrun with optimisation, capturing its output.
        done = subprocess.run(['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-O', '-module-cache-path',
                               str(pf.scratch() / 'module-cache'), str(COVER_CHECK), '-o', str(out)], capture_output=True)
        # A non-zero exit status means the compile failed.
        if done.returncode:
            # Show the end of the compiler's error text.
            raise RuntimeError(done.stderr.decode(errors='replace')[-1500:])
        # Remember the built program for later calls.
        _built.append(out)
    # Run the reader on the file with a 120 second cap.
    done = subprocess.run([str(_built[0]), str(path)], capture_output=True, text=True, timeout=120)
    # Each output line starting with ITEM holds a byte count and a SHA-256; return them as (int, text) pairs.
    return [(int(line.split()[1]), line.split()[2]) for line in done.stdout.splitlines() if line.startswith('ITEM')]


# Skip these tests unless FFmpeg, ImageMagick and the Swift compiler exist.
@unittest.skipUnless(base.FFMPEG and pf.MAGICK and pf.SWIFTC, 'FFmpeg, ImageMagick and the Swift compiler are needed')
# Protects the cover-art rules for a library package (IL5): the cover inside the file is at most 5000 pixels, JPEG or PNG,
# while the poster file beside it stays exactly as given. Failure means covers could be too big for players, altered when fine, or sidecars rewritten.
class CoverLimits(base.GeneratedFileTests):
    # Reuse the base class's method that makes a source recording.
    source = base.CoverPackageTests.source
    # Reuse the base class's method that reads covers from a package.
    covers = base.CoverPackageTests.covers

    # Runs once before the tests of this class.
    @classmethod
    def setUpClass(cls):
        # Compile the picture helper once.
        pf.helper()

    # Builds a library package the way the queue does and returns the packaged file.
    # source is the media file, extension the output type, artwork a dict of poster file name to bytes.
    def package(self, source, extension, artwork=None):
        """The steps the queue takes for a library package (as CoverPackageTests.package), with the front cover prepared
        the way the queue prepares it before it is kept."""
        # A working folder named after the source and the extension.
        work = source.parent / f'{source.stem}-{extension[1:]}'
        # Create it; fails if it already exists, so tests do not share state.
        work.mkdir()
        # Path of the remuxed output.
        target = work / (source.stem + extension)
        # Remux with sorted tracks, ignoring progress messages.
        worker.remux(source, target, lambda _: None, sort_tracks=True)
        # Read the recording's details (title and so on) back out of the remuxed file.
        record = worker.library.from_embedded(target, worker.probe, shutil.which('mkvextract'))
        # The folder the package is built in.
        folder = work / 'package'
        # Copy the artwork dict so the caller's is not changed.
        artwork = dict(artwork or {})
        # Build the package: sidecar posters, with the MP4 laid out for fast start.
        worker.library.package(target, folder, record, worker.probe, artwork, faststart=worker.layout_step(True))
        # Path of the packaged media file.
        packaged = folder / target.name
        # Prepare the front cover (resized or converted if needed) from the poster file.
        poster = worker.library.embedded_cover(artwork.get('poster.jpg') or artwork.get('poster.png'))[0]
        # Write the title and cover into the packaged file.
        worker.keep_recording_details(source, packaged, lambda _: None, title=worker.new_title(source, record), cover=poster)
        # Return the packaged file for inspection.
        return packaged

    # Packages a source with the given poster and returns (packaged file, cover bytes of the front picture).
    def packaged_front(self, artwork):
        # Make a one-clip source recording.
        source, _ = self.source(1)
        # Package it as MP4.
        packaged = self.package(source, '.mp4', artwork)
        # The first cover found in the package.
        front = self.covers(packaged)[0][0]
        # Return both.
        return packaged, front

    # Scenario: a 6000x4000 JPEG poster. The embedded cover must shrink to 5000x3333, but the poster file beside it must be unchanged. Failure means oversize covers or a rewritten poster.
    def test_a_6000_by_4000_jpeg_poster_becomes_a_5000_by_3333_cover_and_the_sidecar_stays_as_given(self):
        # Make the big JPEG and read its bytes.
        poster = pf.make('big.jpg', '6000x4000', 'rgb(200,60,20)', folder=self.folder).read_bytes()
        # Package it.
        packaged, front = self.packaged_front({'poster.jpg': poster})
        # Read the embedded cover's size.
        info = chapter_pictures.jpeg_info(front)
        # 5000 wide and 3333 high: scaled so the long side is 5000 and the shape is kept.
        self.assertEqual((info['width'], info['height']), (5000, 3333))
        # It is not the original bytes, so it really was re-encoded.
        self.assertNotEqual(front, poster)
        self.assertEqual((packaged.parent / f'{packaged.stem}-poster.jpg').read_bytes(), poster)     # sidecar: byte for byte
        # Apple's reader returns the front cover, the same bytes
        # The same size and SHA-256 must be reported by Apple's reader.
        self.assertIn((len(front), hashlib.sha256(front).hexdigest()), apple_covers(packaged))

    # Scenario: a 4000x3000 PNG is within the limit. Failure means a valid cover was needlessly re-encoded.
    def test_a_4000_pixel_png_within_the_limits_is_kept_byte_for_byte(self):
        # Make the PNG and read its bytes.
        poster = pf.make('wide.png', '4000x3000', 'rgb(20,60,200)', folder=self.folder).read_bytes()
        # Package it.
        packaged, front = self.packaged_front({'poster.png': poster})
        # The embedded cover is the original bytes.
        self.assertEqual(front, poster)
        # Apple's reader sees the same bytes.
        self.assertIn((len(front), hashlib.sha256(front).hexdigest()), apple_covers(packaged))

    # Scenario: a 7000x3500 PNG exceeds 5000, so it becomes a 5000x2500 JPEG. Failure means oversize covers or the wrong shape.
    def test_a_png_over_5000_pixels_becomes_a_jpeg_of_5000(self):
        # Make the large PNG.
        poster = pf.make('huge.png', '7000x3500', folder=self.folder).read_bytes()
        # Package it; only the cover matters here.
        _, front = self.packaged_front({'poster.png': poster})
        # Read the JPEG size.
        info = chapter_pictures.jpeg_info(front)
        # 5000 by 2500 keeps the 2:1 shape.
        self.assertEqual((info['width'], info['height']), (5000, 2500))

    # Scenario: a small JPEG is left alone. Failure means needless re-encoding.
    def test_a_jpeg_within_the_limits_is_kept_byte_for_byte(self):
        # Make the 1500x1000 JPEG.
        poster = pf.make('ok.jpg', '1500x1000', folder=self.folder).read_bytes()
        # Package it.
        _, front = self.packaged_front({'poster.jpg': poster})
        # The cover bytes equal the poster bytes.
        self.assertEqual(front, poster)

    # Scenario: a WebP chosen in the app's picture dialog is converted to a JPEG poster. Failure means WebP posters would not work or the person would not be told.
    def test_a_webp_poster_chosen_in_the_dialog_is_converted_to_a_jpeg_poster(self):
        # Make a WebP picture.
        webp = pf.make('poster.webp', '1200x1800', 'rgb(10,200,90)', folder=self.folder)
        # Ask the library code what poster it would save: extension, bytes and messages.
        extension, data, lines = worker.library.chosen_poster(webp)
        # It becomes a JPEG (starts FF D8 FF).
        self.assertEqual((extension, data[:3]), ('.jpg', b'\xff\xd8\xff'))
        # The messages tell the person about the conversion.
        self.assertIn('Converted from WebP to JPEG.', lines)
        # Package using the converted poster.
        packaged, front = self.packaged_front({'poster' + extension: data})
        # The embedded cover is the converted bytes.
        self.assertEqual(front, data)
        # The poster file saved beside the media is the same JPEG.
        self.assertEqual((packaged.parent / f'{packaged.stem}-poster.jpg').read_bytes(), data)

    # Scenario: every accepted format can be a poster; JPEG and PNG pass through unchanged. Failure means a supported format is rejected or good files are altered.
    def test_every_accepted_format_can_be_a_poster_and_jpeg_and_png_are_not_changed(self):
        # AVIF, HEIC and SVG are converted.
        for name in ('p.avif', 'p.heic', 'p.svg'):
            # Name the failing case in the report.
            with self.subTest(name):
                # Choose the poster; ignore the messages.
                extension, data, _ = worker.library.chosen_poster(pf.make(name, '300x450', folder=self.folder))
                # Each becomes a JPEG.
                self.assertEqual((extension, data[:3]), ('.jpg', b'\xff\xd8\xff'))
        # Make a JPEG that should pass through.
        jpeg = pf.make('keep.jpg', '3000x2000', folder=self.folder)
        # Make a PNG that should pass through.
        png = pf.make('keep.png', '3000x2000', folder=self.folder)
        # JPEG stays JPEG, same bytes, no messages.
        self.assertEqual(worker.library.chosen_poster(jpeg), ('.jpg', jpeg.read_bytes(), []))
        # PNG stays PNG, same bytes, no messages.
        self.assertEqual(worker.library.chosen_poster(png), ('.png', png.read_bytes(), []))

    # Scenario: a GIF poster is refused with a clear list of accepted formats. Failure means a GIF would be accepted or the message be unhelpful.
    def test_a_gif_poster_is_refused_with_the_list(self):
        # Make a GIF.
        gif = pf.make('p.gif', folder=self.folder)
        # The error must be a ValueError listing the accepted formats.
        with self.assertRaisesRegex(ValueError, 'This picture is a GIF. The app accepts PNG, JPEG, SVG, AVIF, HEIC, JPEG XL and WebP'):
            # Choosing the GIF raises it.
            worker.library.chosen_poster(gif)
        # Make a source.
        source, _ = self.source(1)
        # Packaging a GIF disguised as poster.jpg must also fail.
        with self.assertRaisesRegex(ValueError, 'GIF'):
            # Run the packaging; it must raise.
            self.package(source, '.mp4', {'poster.jpg': gif.read_bytes()})

    # Scenario: the environment setting MEEDYA_COVER_SIDE lowers the limit. Failure means the user's setting is ignored.
    def test_a_lower_setting_lowers_the_cover(self):
        # Make a 3000x2000 JPEG.
        poster = pf.make('mid.jpg', '3000x2000', folder=self.folder).read_bytes()
        # Import mock locally (only this test needs it).
        from unittest import mock
        # Set the environment variable to 1500 for the duration of the block only.
        with mock.patch.dict('os.environ', {'MEEDYA_COVER_SIDE': '1500'}):
            # Package under that setting.
            _, front = self.packaged_front({'poster.jpg': poster})
        # Read the cover size.
        info = chapter_pictures.jpeg_info(front)
        # 1500 by 1000: the long side is the setting.
        self.assertEqual((info['width'], info['height']), (1500, 1000))

    # Skip without exiftool, which writes the location tags used here.
    @unittest.skipUnless(shutil.which('exiftool'), 'exiftool is needed to put a place in the picture')
    # Scenario: a photo's GPS position and serial number must not be embedded in the cover by default (privacy). Failure means a person's location could be published.
    def test_the_place_a_poster_was_taken_is_not_embedded_unless_the_setting_keeps_it(self):
        # Make an 800x600 JPEG.
        poster = pf.make('gps.jpg', '800x600', folder=self.folder)
        # Write GPS latitude and longitude and a camera serial number into it; check=True raises if exiftool fails.
        subprocess.run(['exiftool', '-q', '-overwrite_original', '-GPSLatitude=51.5', '-GPSLatitudeRef=N', '-GPSLongitude=0.1',
                        '-GPSLongitudeRef=E', '-SerialNumber=SN7', str(poster)], check=True)
        # Read the tagged bytes.
        data = poster.read_bytes()
        # Package it.
        _, front = self.packaged_front({'poster.jpg': data})
        # Ask exiftool to list the tags found in the embedded cover (read from standard input).
        tags = subprocess.run(['exiftool', '-a', '-G1', '-s', '-'], input=front, capture_output=True).stdout.decode()
        # No GPS tag may remain.
        self.assertNotIn('GPS', tags)
        # The serial number text may not appear anywhere in the bytes.
        self.assertNotIn(b'SN7', front)
        # The picture itself is still 800 wide, so only the metadata was removed.
        self.assertEqual(chapter_pictures.jpeg_info(front)['width'], 800)


# Protects the PNG privacy rule on its own: removing a location chunk must leave the picture data byte for byte unchanged.
class CoverRules(unittest.TestCase):
    # Skip without ImageMagick, which makes the PNG.
    @unittest.skipUnless(pf.MAGICK, 'ImageMagick is needed')
    # Scenario: add an eXIf chunk to a PNG, then strip it. Failure means private data stays or the picture changes.
    def test_png_location_chunk_is_removed_and_the_pixels_are_not_touched(self):
        # struct packs numbers into bytes.
        import struct
        # zlib.crc32 computes the checksum PNG requires on every chunk.
        import zlib
        # A small clean PNG.
        data = pf.make('a.png', '40x30', folder=pf.scratch()).read_bytes()
        # A tiny made-up EXIF block (the TIFF header 'MM' then zeros).
        body = b'MM\0*\0\0\0\x08\0\0\0\0\0\0'
        # Build the chunk: 4-byte big-endian length, name 'eXIf', body, then a CRC-32 over name and body.
        chunk = struct.pack('>I', len(body)) + b'eXIf' + body + struct.pack('>I', zlib.crc32(b'eXIf' + body))
        # Find where pixel data (IDAT) starts; 4 bytes earlier is its length field, which is where a chunk can be inserted.
        at = data.index(b'IDAT') - 4
        # Insert the chunk before the pixel data.
        with_exif = data[:at] + chunk + data[at:]
        # Strip private chunks; returns the cleaned bytes and whether anything was removed.
        cleaned, removed = rules.strip_png_private(with_exif)
        # Something was removed.
        self.assertTrue(removed)
        # Cleaned bytes equal the original clean PNG.
        self.assertEqual(cleaned, data)
        # A PNG with nothing private is returned unchanged with removed=False.
        self.assertEqual(rules.strip_png_private(data), (data, False))


# Allow running this file directly.
if __name__ == '__main__':
    # Run every test in this module.
    unittest.main()
