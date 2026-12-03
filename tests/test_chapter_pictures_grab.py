# Chapter pictures: frame grabs, picture files and the store (CP1, D-125, D-126).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated clips and generated pictures only; the real FFmpeg, FFprobe and sips. Nothing is played."""
import hashlib
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import chapter_fixtures as fx
import chapter_pictures as pictures
import media_fixtures as media
import picture_fixtures

TOOLS = fx.TOOLS
HAVE = bool(media.FFMPEG and TOOLS.get('ffprobe'))


def ffmpeg(*arguments):
    done = subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-y', *map(str, arguments)], capture_output=True)
    if done.returncode:
        raise RuntimeError(done.stderr.decode(errors='replace'))


def luma(path_or_bytes, folder):
    """The mean grey level (0 to 255) of a picture, read back by FFmpeg."""
    path = Path(folder) / 'probe.jpg'
    if isinstance(path_or_bytes, (bytes, bytearray)):
        path.write_bytes(path_or_bytes)
    else:
        path = Path(path_or_bytes)
    done = subprocess.run([media.FFMPEG, '-v', 'error', '-i', str(path), '-vf', 'scale=1:1,format=gray', '-f', 'rawvideo',
                           '-'], capture_output=True)
    return done.stdout[0]


def reference(clip, number):
    """The grey level of picture `number` as an ordinary decode from the start of the file gives it."""
    done = subprocess.run([media.FFMPEG, '-v', 'error', '-i', str(clip), '-vf', f'select=eq(n\\,{number}),scale=1:1,format=gray',
                           '-frames:v', '1', '-f', 'rawvideo', '-'], capture_output=True)
    return done.stdout[0]


def size_of(data):
    info = pictures.jpeg_info(data)
    return info['width'], info['height']


@unittest.skipUnless(HAVE, 'FFmpeg is needed')
class FrameGrabs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        holder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(holder.cleanup)
        cls.root = Path(holder.name)
        # Every picture has its own grey level, so a grab is checked against what an ordinary decode gives for its number.
        source = "color=c=black:s=320x180:r=25:d=2,geq=lum='mod(N*13,200)+20':cb=128:cr=128"
        cls.h264 = cls.root / 'bframes.mp4'
        ffmpeg('-f', 'lavfi', '-i', source, '-c:v', 'libx264', '-bf', '3', '-g', '10', '-pix_fmt', 'yuv420p', cls.h264)
        cls.vfr = cls.root / 'vfr.mp4'
        ffmpeg('-f', 'lavfi', '-i', source, '-vf', "select='not(mod(n,3))'", '-fps_mode', 'vfr', '-c:v', 'libx264',
               '-bf', '2', '-pix_fmt', 'yuv420p', cls.vfr)
        cls.number = 0

    def setUp(self):
        FrameGrabs.number += 1
        self.folder = self.root / f'store{self.number}'

    def test_a_grab_is_the_exact_picture_with_b_frames_and_in_a_variable_rate_clip(self):
        for frame in (0, 1, 7, 13, 29, 40):
            with self.subTest(clip='bframes', frame=frame):
                picture = pictures.grab_frame(self.h264, frame, self.folder, TOOLS)
                data = pictures.load(self.folder, picture)
                self.assertAlmostEqual(luma(data, self.root), reference(self.h264, frame), delta=5)
                self.assertEqual((picture['origin'], picture['label']), ('frame', f'picture {frame}'))
                self.assertEqual((picture['width'], picture['height']), (320, 180))
        for frame in (0, 2, 5, 11):   # the variable-rate clip keeps every third picture
            with self.subTest(clip='vfr', frame=frame):
                picture = pictures.grab_frame(self.vfr, frame, self.folder, TOOLS)
                self.assertAlmostEqual(luma(pictures.load(self.folder, picture), self.root), reference(self.vfr, frame),
                                       delta=5)

    def test_a_grab_past_the_end_or_from_a_sound_file_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'no picture number 9999'):
            pictures.grab_frame(self.h264, 9999, self.folder, TOOLS)
        sound = self.root / 'tone.m4a'
        ffmpeg('-f', 'lavfi', '-i', 'sine=d=1', '-c:a', 'aac', sound)
        with self.assertRaisesRegex(ValueError, 'no pictures'):
            pictures.grab_frame(sound, 0, self.folder, TOOLS)
        with self.assertRaises(ValueError):
            pictures.grab_frame(self.h264, -1, self.folder, TOOLS)

    def test_non_square_pixels_become_square_and_a_rotated_clip_is_turned(self):
        wide = self.root / 'sar.mp4'
        ffmpeg('-f', 'lavfi', '-i', 'color=c=gray:s=160x180:r=25:d=1', '-vf', 'setsar=2/1', '-c:v', 'libx264', wide)
        picture = pictures.grab_frame(wide, 3, self.folder, TOOLS)
        self.assertEqual((picture['width'], picture['height']), (320, 180))
        turned = self.root / 'rot.mp4'
        ffmpeg('-display_rotation', '90', '-f', 'lavfi', '-i', 'color=c=gray:s=320x180:r=25:d=1', '-c:v', 'libx264',
               turned)
        picture = pictures.grab_frame(turned, 3, self.folder, TOOLS)
        self.assertEqual((picture['width'], picture['height']), (180, 320))

    def test_a_large_frame_is_scaled_down_to_1280_and_never_enlarged(self):
        big = self.root / 'big.mp4'
        ffmpeg('-f', 'lavfi', '-i', 'color=c=gray:s=2560x1440:r=5:d=1', '-c:v', 'libx264', big)
        picture = pictures.grab_frame(big, 1, self.folder, TOOLS)
        self.assertEqual((picture['width'], picture['height']), (1280, 720))
        small = pictures.grab_frame(self.h264, 1, self.folder, TOOLS)
        self.assertEqual((small['width'], small['height']), (320, 180))

    def test_hdr_is_refused_with_the_reason_unless_this_ffmpeg_can_tone_map(self):
        if pictures.tonemapping_available(TOOLS):
            self.skipTest('this FFmpeg has zscale, so HDR grabs are allowed (not tested here)')
        hdr = self.root / 'hdr.mp4'
        ffmpeg('-f', 'lavfi', '-i', 'color=c=gray:s=320x180:r=25:d=1', '-c:v', 'libx264', '-pix_fmt', 'yuv420p',
               '-bsf:v', 'h264_metadata=colour_primaries=9:transfer_characteristics=16:matrix_coefficients=9', hdr)
        with self.assertRaisesRegex(ValueError, 'HDR'):
            pictures.grab_frame(hdr, 1, self.folder, TOOLS)


@unittest.skipUnless(HAVE, 'FFmpeg is needed')
class FramesOnATimelineThatDoesNotStartAtZero(unittest.TestCase):
    """FFmpeg adds the file's start time to a seek: a grab must still be the picture asked for (review problem 4)."""

    @classmethod
    def setUpClass(cls):
        holder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(holder.cleanup)
        cls.root = Path(holder.name)
        source = "color=c=black:s=320x180:r=25:d=2,geq=lum='mod(N*13,200)+20':cb=128:cr=128"
        cls.clips = {
            'B-frames, start 0.08 s': ['-c:v', 'libx264', '-bf', '3', '-g', '10', '-use_editlist', '0', 'noedit.mp4'],
            'MKV, start 1.5 s': ['-c:v', 'libx264', '-bf', '3', '-g', '10', '-output_ts_offset', '1.5', 'offset.mkv'],
            'MP4, start 1.5 s': ['-c:v', 'libx264', '-bf', '0', '-g', '10', '-output_ts_offset', '1.5', 'offset.mp4'],
        }
        for name, arguments in cls.clips.items():
            ffmpeg('-f', 'lavfi', '-i', source, *arguments[:-1], cls.root / arguments[-1])
        cls.number = 0

    def test_every_grab_is_the_exact_picture_when_the_timeline_starts_late(self):
        for name, arguments in self.clips.items():
            clip = self.root / arguments[-1]
            for frame in (0, 1, 2, 5, 20, 49):
                with self.subTest(clip=name, frame=frame):
                    FramesOnATimelineThatDoesNotStartAtZero.number += 1
                    folder = self.root / f'store{self.number}'
                    picture = pictures.grab_frame(clip, frame, folder, TOOLS)
                    self.assertAlmostEqual(luma(pictures.load(folder, picture), self.root), reference(clip, frame), delta=5)

    def test_a_failed_grab_says_why(self):
        clip = self.root / 'noedit.mp4'
        with unittest.mock.patch.object(pictures, '_container_start', return_value=-0.5, create=True):   # a wrong start: seeks past it
            with self.assertRaises(ValueError) as caught:
                pictures.grab_frame(clip, 5, self.root / 'storeX', TOOLS)
        self.assertRegex(str(caught.exception), r'Picture 5 \(at [0-9.]+ seconds\) could not be taken exactly')


@unittest.skipUnless(HAVE and picture_fixtures.MAGICK and picture_fixtures.SWIFTC, 'FFmpeg, ImageMagick and the Swift compiler are needed')
class PictureFiles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        picture_fixtures.helper()
        holder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(holder.cleanup)
        cls.root = Path(holder.name)
        cls.number = 0

    def setUp(self):
        PictureFiles.number += 1
        self.folder = self.root / f'store{self.number}'

    def jpeg(self, name, size='640x360', colour='gray', quality=3):
        path = self.root / name
        ffmpeg('-f', 'lavfi', '-i', f'color=c={colour}:s={size}', '-frames:v', '1', '-q:v', quality, path)
        return path

    def test_a_jpeg_within_the_limits_is_stored_byte_for_byte(self):
        path = self.jpeg('ok.jpg')
        picture = pictures.convert_image(path, self.folder, True, TOOLS)
        self.assertEqual(pictures.load(self.folder, picture), path.read_bytes())
        self.assertEqual(picture['sha256'], hashlib.sha256(path.read_bytes()).hexdigest())
        self.assertEqual((picture['origin'], picture['label']), ('file', 'ok.jpg'))

    def test_a_jpeg_over_the_side_limit_is_scaled_down_to_2160_for_every_file(self):
        """D-129 replaces D-127's 1920 (video) and 3000 (sound) with 2160 for every file."""
        path = self.jpeg('wide.jpg', size='3000x2000')
        video = pictures.convert_image(path, self.folder, True, TOOLS)
        self.assertEqual((video['width'], video['height']), (2160, 1440))
        self.assertEqual(round(video['width'] / video['height'], 2), 1.5)   # never cropped or stretched
        sound = pictures.convert_image(path, self.folder, False, TOOLS)
        self.assertEqual((sound['width'], sound['height']), (2160, 1440))
        within = self.jpeg('within.jpg', size='2160x1215')
        kept = pictures.convert_image(within, self.folder, True, TOOLS)
        self.assertEqual(kept['sha256'], hashlib.sha256(within.read_bytes()).hexdigest())   # within the limit: byte for byte

    def test_a_small_picture_is_never_enlarged(self):
        png = self.root / 'tiny.png'
        ffmpeg('-f', 'lavfi', '-i', 'color=c=blue:s=64x48', '-frames:v', '1', png)
        picture = pictures.convert_image(png, self.folder, True, TOOLS)
        self.assertEqual((picture['width'], picture['height']), (64, 48))

    def test_png_with_transparency_is_flattened_onto_black(self):
        png = self.root / 'alpha.png'
        ffmpeg('-f', 'lavfi', '-i', 'color=c=white@0.0:s=200x100,format=rgba', '-frames:v', '1', png)
        picture = pictures.convert_image(png, self.folder, True, TOOLS)
        self.assertLess(luma(pictures.load(self.folder, picture), self.root), 20)   # sips alone would give white

    def test_an_exif_turn_is_applied(self):
        data = self.jpeg('plain.jpg', size='640x360').read_bytes()
        tiff = b'MM\x00*\x00\x00\x00\x08\x00\x01\x01\x12\x00\x03\x00\x00\x00\x01\x00\x06\x00\x00\x00\x00\x00\x00'
        exif = b'Exif\0\0' + tiff
        turned = data[:2] + b'\xff\xe1' + struct.pack('>H', len(exif) + 2) + exif + data[2:]
        path = self.root / 'turned.jpg'
        path.write_bytes(turned)
        self.assertEqual(pictures.jpeg_info(turned)['orientation'], 6)
        picture = pictures.convert_image(path, self.folder, True, TOOLS)
        self.assertEqual((picture['width'], picture['height']), (360, 640))

    def test_heic_is_read_through_the_picture_helper_when_the_system_has_one(self):
        heic = Path('/System/Library/Desktop Pictures/Mac Blue.heic')
        if not heic.exists():
            self.skipTest('no system HEIC picture')
        picture = pictures.convert_image(heic, self.folder, True, TOOLS)
        self.assertEqual(max(picture['width'], picture['height']), 2160)
        self.assertLessEqual(picture['bytes'], pictures.MAX_BYTES)

    def test_refusals(self):
        junk = self.root / 'junk.png'
        junk.write_bytes(b'this is not a picture at all')
        with self.assertRaisesRegex(ValueError, 'accepts PNG, JPEG, SVG, AVIF, HEIC, JPEG XL and WebP'):
            pictures.convert_image(junk, self.folder, True, TOOLS)
        huge = self.root / 'huge.png'
        with open(huge, 'wb') as file:
            file.write(b'\x89PNG\r\n\x1a\n')
            file.truncate(pictures.MAX_SOURCE_BYTES + 1)
        with self.assertRaisesRegex(ValueError, 'largest accepted is 50 MB'):
            pictures.convert_image(huge, self.folder, True, TOOLS)
        with self.assertRaisesRegex(ValueError, 'does not exist'):
            pictures.convert_image(self.root / 'nothing.jpg', self.folder, True, TOOLS)


class Store(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.folder = Path(holder.name) / 'pictures'
        self.jpeg = (b'\xff\xd8\xff\xc0\x00\x11\x08\x00\x10\x00\x20\x03\x01\x22\x00\x02\x11\x01\x03\x11\x01\xff\xd9')

    def test_store_and_load_round_trip_and_a_changed_or_missing_file_is_caught(self):
        picture = pictures.store(self.folder, self.jpeg, 'file', 'a.jpg')
        self.assertEqual((picture['width'], picture['height'], picture['bytes']), (32, 16, len(self.jpeg)))
        self.assertEqual(pictures.load(self.folder, picture), self.jpeg)
        pictures.store_path(self.folder, picture['sha256']).write_bytes(self.jpeg + b'x')
        with self.assertRaisesRegex(ValueError, 'changed since'):
            pictures.load(self.folder, picture)
        pictures.store_path(self.folder, picture['sha256']).unlink()
        with self.assertRaisesRegex(ValueError, 'missing'):
            pictures.load(self.folder, picture)
        with self.assertRaisesRegex(ValueError, 'no picture folder'):
            pictures.load('', picture)

    def test_only_a_jpeg_is_stored_and_the_shape_is_checked(self):
        with self.assertRaisesRegex(ValueError, 'not a JPEG'):
            pictures.store(self.folder, b'GIF89a....', 'file')
        with self.assertRaisesRegex(ValueError, 'damaged'):
            pictures.jpeg_info(b'\xff\xd8\xff\xe0\x00\x02')
        picture = pictures.store(self.folder, self.jpeg, 'file')
        for bad in (None, {}, dict(picture, sha256='xyz'), dict(picture, width=0), dict(picture, origin='other'),
                    dict(picture, label='x' * 400), dict(picture, bytes=True)):
            with self.assertRaises(ValueError):
                pictures.check_picture(bad)
        pictures.check_picture(picture)


if __name__ == '__main__':
    unittest.main()
