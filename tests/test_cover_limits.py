# Cover art: the front cover of a library package is at most 5000 pixels, in JPEG or PNG; sidecar files stay as they are (IL5).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated files only. A real library package is written for each case, and the cover is read back with FFprobe and with
Apple's reader (tests/cover_check.swift, AVFoundation)."""
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import chapter_pictures
import image_rules as rules
import picture_fixtures as pf
import remux_helper as worker
import test_container_faults as base

COVER_CHECK = Path(__file__).resolve().parent / 'cover_check.swift'
_built = []


def apple_covers(path):
    """[(size, sha256)] of the artwork items Apple's reader finds in `path`."""
    if not _built:
        out = pf.scratch() / 'cover_check'
        done = subprocess.run(['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-O', '-module-cache-path',
                               str(pf.scratch() / 'module-cache'), str(COVER_CHECK), '-o', str(out)], capture_output=True)
        if done.returncode:
            raise RuntimeError(done.stderr.decode(errors='replace')[-1500:])
        _built.append(out)
    done = subprocess.run([str(_built[0]), str(path)], capture_output=True, text=True, timeout=120)
    return [(int(line.split()[1]), line.split()[2]) for line in done.stdout.splitlines() if line.startswith('ITEM')]


@unittest.skipUnless(base.FFMPEG and pf.MAGICK and pf.SWIFTC, 'FFmpeg, ImageMagick and the Swift compiler are needed')
class CoverLimits(base.GeneratedFileTests):
    source = base.CoverPackageTests.source
    covers = base.CoverPackageTests.covers

    @classmethod
    def setUpClass(cls):
        pf.helper()

    def package(self, source, extension, artwork=None):
        """The steps the queue takes for a library package (as CoverPackageTests.package), with the front cover prepared
        the way the queue prepares it before it is kept."""
        work = source.parent / f'{source.stem}-{extension[1:]}'
        work.mkdir()
        target = work / (source.stem + extension)
        worker.remux(source, target, lambda _: None, sort_tracks=True)
        record = worker.library.from_embedded(target, worker.probe, shutil.which('mkvextract'))
        folder = work / 'package'
        artwork = dict(artwork or {})
        worker.library.package(target, folder, record, worker.probe, artwork, faststart=worker.layout_step(True))
        packaged = folder / target.name
        poster = worker.library.embedded_cover(artwork.get('poster.jpg') or artwork.get('poster.png'))[0]
        worker.keep_recording_details(source, packaged, lambda _: None, title=worker.new_title(source, record), cover=poster)
        return packaged

    def packaged_front(self, artwork):
        source, _ = self.source(1)
        packaged = self.package(source, '.mp4', artwork)
        front = self.covers(packaged)[0][0]
        return packaged, front

    def test_a_6000_by_4000_jpeg_poster_becomes_a_5000_by_3333_cover_and_the_sidecar_stays_as_given(self):
        poster = pf.make('big.jpg', '6000x4000', 'rgb(200,60,20)', folder=self.folder).read_bytes()
        packaged, front = self.packaged_front({'poster.jpg': poster})
        info = chapter_pictures.jpeg_info(front)
        self.assertEqual((info['width'], info['height']), (5000, 3333))
        self.assertNotEqual(front, poster)
        self.assertEqual((packaged.parent / 'poster.jpg').read_bytes(), poster)     # sidecar: byte for byte
        # Apple's reader returns the front cover, the same bytes
        self.assertIn((len(front), hashlib.sha256(front).hexdigest()), apple_covers(packaged))

    def test_a_4000_pixel_png_within_the_limits_is_kept_byte_for_byte(self):
        poster = pf.make('wide.png', '4000x3000', 'rgb(20,60,200)', folder=self.folder).read_bytes()
        packaged, front = self.packaged_front({'poster.png': poster})
        self.assertEqual(front, poster)
        self.assertIn((len(front), hashlib.sha256(front).hexdigest()), apple_covers(packaged))

    def test_a_png_over_5000_pixels_becomes_a_jpeg_of_5000(self):
        poster = pf.make('huge.png', '7000x3500', folder=self.folder).read_bytes()
        _, front = self.packaged_front({'poster.png': poster})
        info = chapter_pictures.jpeg_info(front)
        self.assertEqual((info['width'], info['height']), (5000, 2500))

    def test_a_jpeg_within_the_limits_is_kept_byte_for_byte(self):
        poster = pf.make('ok.jpg', '1500x1000', folder=self.folder).read_bytes()
        _, front = self.packaged_front({'poster.jpg': poster})
        self.assertEqual(front, poster)

    def test_a_webp_poster_chosen_in_the_dialog_is_converted_to_a_jpeg_poster(self):
        webp = pf.make('poster.webp', '1200x1800', 'rgb(10,200,90)', folder=self.folder)
        extension, data, lines = worker.library.chosen_poster(webp)
        self.assertEqual((extension, data[:3]), ('.jpg', b'\xff\xd8\xff'))
        self.assertIn('Converted from WebP to JPEG.', lines)
        packaged, front = self.packaged_front({'poster' + extension: data})
        self.assertEqual(front, data)
        self.assertEqual((packaged.parent / 'poster.jpg').read_bytes(), data)

    def test_every_accepted_format_can_be_a_poster_and_jpeg_and_png_are_not_changed(self):
        for name in ('p.avif', 'p.heic', 'p.svg'):
            with self.subTest(name):
                extension, data, _ = worker.library.chosen_poster(pf.make(name, '300x450', folder=self.folder))
                self.assertEqual((extension, data[:3]), ('.jpg', b'\xff\xd8\xff'))
        jpeg = pf.make('keep.jpg', '3000x2000', folder=self.folder)
        png = pf.make('keep.png', '3000x2000', folder=self.folder)
        self.assertEqual(worker.library.chosen_poster(jpeg), ('.jpg', jpeg.read_bytes(), []))
        self.assertEqual(worker.library.chosen_poster(png), ('.png', png.read_bytes(), []))

    def test_a_gif_poster_is_refused_with_the_list(self):
        gif = pf.make('p.gif', folder=self.folder)
        with self.assertRaisesRegex(ValueError, 'This picture is a GIF. The app accepts PNG, JPEG, SVG, AVIF, HEIC, JPEG XL and WebP'):
            worker.library.chosen_poster(gif)
        source, _ = self.source(1)
        with self.assertRaisesRegex(ValueError, 'GIF'):
            self.package(source, '.mp4', {'poster.jpg': gif.read_bytes()})

    def test_a_lower_setting_lowers_the_cover(self):
        poster = pf.make('mid.jpg', '3000x2000', folder=self.folder).read_bytes()
        from unittest import mock
        with mock.patch.dict('os.environ', {'MEEDYA_COVER_SIDE': '1500'}):
            _, front = self.packaged_front({'poster.jpg': poster})
        info = chapter_pictures.jpeg_info(front)
        self.assertEqual((info['width'], info['height']), (1500, 1000))

    @unittest.skipUnless(shutil.which('exiftool'), 'exiftool is needed to put a place in the picture')
    def test_the_place_a_poster_was_taken_is_not_embedded_unless_the_setting_keeps_it(self):
        poster = pf.make('gps.jpg', '800x600', folder=self.folder)
        subprocess.run(['exiftool', '-q', '-overwrite_original', '-GPSLatitude=51.5', '-GPSLatitudeRef=N', '-GPSLongitude=0.1',
                        '-GPSLongitudeRef=E', '-SerialNumber=SN7', str(poster)], check=True)
        data = poster.read_bytes()
        _, front = self.packaged_front({'poster.jpg': data})
        tags = subprocess.run(['exiftool', '-a', '-G1', '-s', '-'], input=front, capture_output=True).stdout.decode()
        self.assertNotIn('GPS', tags)
        self.assertNotIn(b'SN7', front)
        self.assertEqual(chapter_pictures.jpeg_info(front)['width'], 800)


class CoverRules(unittest.TestCase):
    @unittest.skipUnless(pf.MAGICK, 'ImageMagick is needed')
    def test_png_location_chunk_is_removed_and_the_pixels_are_not_touched(self):
        import struct
        import zlib
        data = pf.make('a.png', '40x30', folder=pf.scratch()).read_bytes()
        body = b'MM\0*\0\0\0\x08\0\0\0\0\0\0'
        chunk = struct.pack('>I', len(body)) + b'eXIf' + body + struct.pack('>I', zlib.crc32(b'eXIf' + body))
        at = data.index(b'IDAT') - 4
        with_exif = data[:at] + chunk + data[at:]
        cleaned, removed = rules.strip_png_private(with_exif)
        self.assertTrue(removed)
        self.assertEqual(cleaned, data)
        self.assertEqual(rules.strip_png_private(data), (data, False))


if __name__ == '__main__':
    unittest.main()
