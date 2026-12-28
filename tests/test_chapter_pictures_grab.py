# Chapter pictures: frame grabs, picture files and the store (CP1, D-125, D-126).
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html
"""Generated clips and generated pictures only; the real FFmpeg, FFprobe and sips. Nothing is played."""
# hashlib computes SHA-256 hashes to compare stored pictures with the originals.
import hashlib
# Path builds file paths.
from pathlib import Path
# struct.pack builds the binary EXIF block for the rotation test.
import struct
# subprocess runs ffmpeg.
import subprocess
# sys extends the import path.
import sys
# tempfile makes scratch folders.
import tempfile
# unittest is the test framework.
import unittest
# unittest.mock.patch.object swaps a function for a fake during one test.
import unittest.mock

# The worker source folder is not a package, so add it to the import path first.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# The tests folder holds the shared fixture modules.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Fixture helpers (tool paths).
import chapter_fixtures as fx
# The module under test: frame grabs, picture conversion and the picture store.
import chapter_pictures as pictures
# Shared media fixtures (FFMPEG path).
import media_fixtures as media
# Makes test pictures and finds ImageMagick and the Swift compiler.
import picture_fixtures

# The tool paths (ffmpeg, ffprobe and others) the picture code needs.
TOOLS = fx.TOOLS
# True only when both ffmpeg and ffprobe are available; tests that need them are skipped otherwise.
HAVE = bool(media.FFMPEG and TOOLS.get('ffprobe'))


# Runs ffmpeg quietly with the given arguments (errors only, no stdin, overwrite outputs).
# Raises RuntimeError with ffmpeg's error text when it fails.
def ffmpeg(*arguments):
    # Run it; every argument is turned to text so Path objects work; output is captured.
    done = subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-y', *map(str, arguments)], capture_output=True)
    # A non-zero exit means ffmpeg failed.
    if done.returncode:
        # Show ffmpeg's own message (errors="replace" avoids decode errors on odd bytes).
        raise RuntimeError(done.stderr.decode(errors='replace'))


# Returns the mean grey level (0 to 255) of a picture, used to tell frames apart.
# Input: a file path or raw bytes, and a scratch folder for the bytes case.
def luma(path_or_bytes, folder):
    """The mean grey level (0 to 255) of a picture, read back by FFmpeg."""
    # The scratch file used when bytes are given.
    path = Path(folder) / 'probe.jpg'
    # Bytes (or bytearray) must be written to a file for ffmpeg to read.
    if isinstance(path_or_bytes, (bytes, bytearray)):
        # Write them.
        path.write_bytes(path_or_bytes)
    # Otherwise the argument is already a path.
    else:
        # Use it directly.
        path = Path(path_or_bytes)
    # Decode, scale to one pixel (the mean colour), convert to gray and write the raw byte to standard output (-).
    done = subprocess.run([media.FFMPEG, '-v', 'error', '-i', str(path), '-vf', 'scale=1:1,format=gray', '-f', 'rawvideo',
                           '-'], capture_output=True)
    # The first (only) output byte is the grey level.
    return done.stdout[0]


# Returns the grey level of picture number `number` as a plain decode from the start of the file gives it.
# This is the ground truth a frame grab is compared with.
def reference(clip, number):
    """The grey level of picture `number` as an ordinary decode from the start of the file gives it."""
    # Decode, select the frame whose number n equals the wanted one (the comma is escaped inside the filter), scale to 1x1, gray, one frame, raw output.
    done = subprocess.run([media.FFMPEG, '-v', 'error', '-i', str(clip), '-vf', f'select=eq(n\\,{number}),scale=1:1,format=gray',
                           '-frames:v', '1', '-f', 'rawvideo', '-'], capture_output=True)
    # The grey level byte.
    return done.stdout[0]


# Returns (width, height) of a JPEG given as bytes. Not used in this file (see NOTE list).
def size_of(data):
    # Read the JPEG header.
    info = pictures.jpeg_info(data)
    # The pair.
    return info['width'], info['height']


# Protects exact frame grabs for chapter pictures: the picture taken for "picture N" must be the same picture an ordinary decode gives for N,
# even with B-frames (frames stored out of display order) and variable frame rate; square pixels, rotation, size limits, HDR refusal and plain errors are covered too.
# A failure means a chapter would get the picture of a neighbouring frame, or a wrong shape.
@unittest.skipUnless(HAVE, 'FFmpeg is needed')
class FrameGrabs(unittest.TestCase):
    # Makes a scratch folder and two test clips: one with B-frames and one with variable frame rate.
    @classmethod
    def setUpClass(cls):
        # The scratch folder disappears when the class finishes.
        holder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(holder.cleanup)
        # Keep the folder path.
        cls.root = Path(holder.name)
        # Every picture has its own grey level, so a grab is checked against what an ordinary decode gives for its number.
        # The lavfi (generated) source: 2 seconds, 25 fps, 320x180, with the grey level of frame N set to mod(N*13,200)+20 so every frame differs.
        source = "color=c=black:s=320x180:r=25:d=2,geq=lum='mod(N*13,200)+20':cb=128:cr=128"
        # Where the B-frame clip goes.
        cls.h264 = cls.root / 'bframes.mp4'
        # libx264 with 3 B-frames, a key frame every 10 frames, and a pixel format players accept.
        ffmpeg('-f', 'lavfi', '-i', source, '-c:v', 'libx264', '-bf', '3', '-g', '10', '-pix_fmt', 'yuv420p', cls.h264)
        # Where the variable-rate clip goes.
        cls.vfr = cls.root / 'vfr.mp4'
        # Keep every third frame (select) and write variable-rate timestamps (-fps_mode vfr), with 2 B-frames.
        ffmpeg('-f', 'lavfi', '-i', source, '-vf', "select='not(mod(n,3))'", '-fps_mode', 'vfr', '-c:v', 'libx264',
               '-bf', '2', '-pix_fmt', 'yuv420p', cls.vfr)
        # A counter that gives each test its own picture store.
        cls.number = 0

    # Gives each test its own picture store path.
    def setUp(self):
        # Increment the class-wide counter.
        FrameGrabs.number += 1
        # The store folder for this test.
        self.folder = self.root / f'store{self.number}'

    # Scenario: grab several pictures from the B-frame clip and from the variable-rate clip and compare each with a plain decode.
    # A failure means a grab returns the wrong frame, wrong labels or wrong size.
    def test_a_grab_is_the_exact_picture_with_b_frames_and_in_a_variable_rate_clip(self):
        # Frame numbers chosen to include the first frame and some after key frames.
        for frame in (0, 1, 7, 13, 29, 40):
            # subTest labels a failure with the clip and frame.
            with self.subTest(clip='bframes', frame=frame):
                # Grab the frame; the reply describes the stored picture.
                picture = pictures.grab_frame(self.h264, frame, self.folder, TOOLS)
                # Read the stored JPEG bytes back.
                data = pictures.load(self.folder, picture)
                # Grey level of the grab equals the reference within 5 (JPEG compression changes it a little).
                self.assertAlmostEqual(luma(data, self.root), reference(self.h264, frame), delta=5)
                # The picture is marked as a frame grab with the label "picture N".
                self.assertEqual((picture['origin'], picture['label']), ('frame', f'picture {frame}'))
                # Full size of the clip.
                self.assertEqual((picture['width'], picture['height']), (320, 180))
        for frame in (0, 2, 5, 11):   # the variable-rate clip keeps every third picture
            # subTest labels a failure with the clip and frame.
            with self.subTest(clip='vfr', frame=frame):
                # Grab the frame from the variable-rate clip.
                picture = pictures.grab_frame(self.vfr, frame, self.folder, TOOLS)
                # Same comparison with a plain decode.
                self.assertAlmostEqual(luma(pictures.load(self.folder, picture), self.root), reference(self.vfr, frame),
                                       delta=5)

    # Scenario: ask for picture 9999 (past the end), for a picture of a sound-only file, and for picture -1.
    # A failure means a bad request returns a wrong picture or crashes instead of a plain refusal.
    def test_a_grab_past_the_end_or_from_a_sound_file_is_refused(self):
        # A number past the end is refused with the number in the message.
        with self.assertRaisesRegex(ValueError, 'no picture number 9999'):
            # Try it.
            pictures.grab_frame(self.h264, 9999, self.folder, TOOLS)
        # Where the sound file goes.
        sound = self.root / 'tone.m4a'
        # A one-second sine tone encoded as AAC.
        ffmpeg('-f', 'lavfi', '-i', 'sine=d=1', '-c:a', 'aac', sound)
        # A file with no video has no pictures.
        with self.assertRaisesRegex(ValueError, 'no pictures'):
            # Try it.
            pictures.grab_frame(sound, 0, self.folder, TOOLS)
        # A negative number is refused.
        with self.assertRaises(ValueError):
            # Try it.
            pictures.grab_frame(self.h264, -1, self.folder, TOOLS)

    # Scenario: a clip with 2:1 pixel shape and a clip marked as rotated 90 degrees.
    # A failure means pictures come out squeezed or sideways.
    def test_non_square_pixels_become_square_and_a_rotated_clip_is_turned(self):
        # Where the non-square clip goes.
        wide = self.root / 'sar.mp4'
        # 160x180 stored pixels with a sample aspect ratio of 2/1 (setsar) means they display at 320x180.
        ffmpeg('-f', 'lavfi', '-i', 'color=c=gray:s=160x180:r=25:d=1', '-vf', 'setsar=2/1', '-c:v', 'libx264', wide)
        # Grab a frame.
        picture = pictures.grab_frame(wide, 3, self.folder, TOOLS)
        # The grab is made square: 320 wide, not 160.
        self.assertEqual((picture['width'], picture['height']), (320, 180))
        # Where the rotated clip goes.
        turned = self.root / 'rot.mp4'
        # A 320x180 clip with a 90 degree display rotation tag (input option, so it applies to the lavfi input).
        ffmpeg('-display_rotation', '90', '-f', 'lavfi', '-i', 'color=c=gray:s=320x180:r=25:d=1', '-c:v', 'libx264',
               turned)
        # Grab a frame.
        picture = pictures.grab_frame(turned, 3, self.folder, TOOLS)
        # The grab is turned upright: 180 wide, 320 high.
        self.assertEqual((picture['width'], picture['height']), (180, 320))

    # Scenario: a 2560x1440 clip and the small 320x180 clip.
    # A failure means large grabs do not follow the chapter picture size setting (2160 by default, D-377) or small ones are enlarged.
    def test_a_large_frame_follows_the_chapter_picture_size_and_is_never_enlarged(self):
        # Where the large clip goes.
        big = self.root / 'big.mp4'
        # A one-second 2560x1440 clip at 5 fps.
        ffmpeg('-f', 'lavfi', '-i', 'color=c=gray:s=2560x1440:r=5:d=1', '-c:v', 'libx264', big)
        # Grab a frame.
        picture = pictures.grab_frame(big, 1, self.folder, TOOLS)
        # Scaled to 2160 on the longest side (the setting's default).
        self.assertEqual((picture['width'], picture['height']), (2160, 1215))
        # With the setting at 1280 the grab follows it.
        with unittest.mock.patch.dict('os.environ', {'MEEDYA_CHAPTER_SIDE': '1280'}):
            # Grab again.
            lower = pictures.grab_frame(big, 1, self.folder, TOOLS)
        # Scaled to 1280.
        self.assertEqual((lower['width'], lower['height']), (1280, 720))
        # Grab from the small clip.
        small = pictures.grab_frame(self.h264, 1, self.folder, TOOLS)
        # Not enlarged.
        self.assertEqual((small['width'], small['height']), (320, 180))

    # Scenario: a clip tagged as HDR (BT.2020 primaries, PQ transfer) is grabbed on an FFmpeg without tone mapping.
    # A failure means HDR is refused again (D-368), or the picture is not marked approximate. Skipped when this FFmpeg can tone map.
    def test_hdr_gives_an_approximate_picture_unless_this_ffmpeg_can_tone_map(self):
        # Skip when the exact chain is used; that path is not tested here.
        if pictures.tonemapping_available(TOOLS):
            # Report the skip and its reason.
            self.skipTest('this FFmpeg has zscale, so HDR grabs are exact (not tested here)')
        # Where the HDR clip goes.
        hdr = self.root / 'hdr.mp4'
        # Write H.264 colour metadata (primaries 9 = BT.2020, transfer 16 = PQ, matrix 9) with the h264_metadata bitstream filter.
        ffmpeg('-f', 'lavfi', '-i', 'color=c=gray:s=320x180:r=25:d=1', '-c:v', 'libx264', '-pix_fmt', 'yuv420p',
               '-bsf:v', 'h264_metadata=colour_primaries=9:transfer_characteristics=16:matrix_coefficients=9', hdr)
        # The grab works and says its colours are approximate.
        picture = pictures.grab_frame(hdr, 1, self.folder, TOOLS)
        # Marked, stored and valid.
        self.assertTrue(picture['approximate'])
        pictures.check_picture(picture)
        # An ordinary clip is not marked.
        self.assertNotIn('approximate', pictures.grab_frame(self.h264, 1, self.folder, TOOLS))


# Protects exact grabs when a file's timeline does not start at zero (review problem 4): FFmpeg adds the start time to a seek,
# so a grab must compensate. A failure means pictures are taken from the wrong moment in files with a late start.
@unittest.skipUnless(HAVE, 'FFmpeg is needed')
class FramesOnATimelineThatDoesNotStartAtZero(unittest.TestCase):
    """FFmpeg adds the file's start time to a seek: a grab must still be the picture asked for (review problem 4)."""

    # Makes a scratch folder and three clips whose timeline starts late.
    @classmethod
    def setUpClass(cls):
        # The scratch folder disappears when the class finishes.
        holder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(holder.cleanup)
        # Keep the folder path.
        cls.root = Path(holder.name)
        # Same generated source as before: every frame has its own grey level.
        source = "color=c=black:s=320x180:r=25:d=2,geq=lum='mod(N*13,200)+20':cb=128:cr=128"
        # Clip description -> ffmpeg arguments ending with the file name: B-frames with no edit list, MKV offset 1.5 s, MP4 offset 1.5 s.
        cls.clips = {
            'B-frames, start 0.08 s': ['-c:v', 'libx264', '-bf', '3', '-g', '10', '-use_editlist', '0', 'noedit.mp4'],
            'MKV, start 1.5 s': ['-c:v', 'libx264', '-bf', '3', '-g', '10', '-output_ts_offset', '1.5', 'offset.mkv'],
            'MP4, start 1.5 s': ['-c:v', 'libx264', '-bf', '0', '-g', '10', '-output_ts_offset', '1.5', 'offset.mp4'],
        }
        # Make each clip.
        for name, arguments in cls.clips.items():
            # All arguments except the last go to ffmpeg; the last is the file name inside the scratch folder.
            ffmpeg('-f', 'lavfi', '-i', source, *arguments[:-1], cls.root / arguments[-1])
        # A counter that gives each grab its own store.
        cls.number = 0

    # Scenario: grab frames 0, 1, 2, 5, 20 and 49 from each late-start clip.
    # A failure means a grab shows the wrong frame when the file's start time is not zero.
    def test_every_grab_is_the_exact_picture_when_the_timeline_starts_late(self):
        # Each clip.
        for name, arguments in self.clips.items():
            # Its path.
            clip = self.root / arguments[-1]
            # Frames near the start and near the end.
            for frame in (0, 1, 2, 5, 20, 49):
                # subTest labels a failure with the clip and frame.
                with self.subTest(clip=name, frame=frame):
                    # Increment the class-wide counter.
                    FramesOnATimelineThatDoesNotStartAtZero.number += 1
                    # A new store for this grab.
                    folder = self.root / f'store{self.number}'
                    # Grab the frame.
                    picture = pictures.grab_frame(clip, frame, folder, TOOLS)
                    # Compare with a plain decode.
                    self.assertAlmostEqual(luma(pictures.load(folder, picture), self.root), reference(clip, frame), delta=5)

    # Scenario: pretend the container start time is -0.5 s so the first seek lands past the wanted frame. The grab retries from 10 seconds
    # earlier (#618 review: a transport stream's seek lands on the keyframe after the picture), and the exact-time check still decides, so
    # the picture stored is the right one, never a neighbour.
    # A failure means a wrong picture is saved silently, or the retry is not made.
    def test_a_wrong_start_is_retried_and_the_picture_is_still_the_exact_one(self):
        # The B-frame clip with no edit list.
        clip = self.root / 'noedit.mp4'
        # A new store for this grab.
        folder = self.root / 'storeX'
        # Replace the start-time function with a wrong value for this block (create=True lets it be added if the module has no such name).
        with unittest.mock.patch.object(pictures, '_container_start', return_value=-0.5, create=True):   # a wrong start: seeks past it
            # Try it.
            picture = pictures.grab_frame(clip, 5, folder, TOOLS)
        # The picture is the one asked for.
        self.assertAlmostEqual(luma(pictures.load(folder, picture), self.root), reference(clip, 5), delta=5)

    # Scenario: a start so wrong that even the retry cannot reach the picture (the seek is past the end of the clip) fails with a plain
    # sentence naming the picture and its time, and stores nothing.
    def test_a_failed_grab_says_why(self):
        # The B-frame clip with no edit list.
        clip = self.root / 'noedit.mp4'
        # A start 100 seconds early puts both seeks past the end of the clip.
        with unittest.mock.patch.object(pictures, '_container_start', return_value=-100.0, create=True):
            # The grab must fail with ValueError.
            with self.assertRaises(ValueError) as caught:
                # Try it.
                pictures.grab_frame(clip, 5, self.root / 'storeY', TOOLS)
        # The message names picture 5 and its time.
        self.assertRegex(str(caught.exception), r'Picture 5 \(at [0-9.]+ seconds\) could not be taken')


# Protects importing a chosen picture file: size limit 2160, no enlarging, transparency flattened on black, EXIF rotation, HEIC, and plain refusals (D-125, D-126, D-129).
# A failure means a picture is stored too large, with a wrong shape or colour, or a bad file is accepted.
@unittest.skipUnless(HAVE and picture_fixtures.MAGICK and picture_fixtures.SWIFTC, 'FFmpeg, ImageMagick and the Swift compiler are needed')
class PictureFiles(unittest.TestCase):
    # Builds the picture helper and a scratch folder.
    @classmethod
    def setUpClass(cls):
        # Compile (or find) the Swift helper that decodes pictures.
        picture_fixtures.helper()
        # The scratch folder disappears when the class finishes.
        holder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(holder.cleanup)
        # Keep the folder path.
        cls.root = Path(holder.name)
        # A counter that gives each test its own store.
        cls.number = 0

    # Gives each test its own picture store path.
    def setUp(self):
        # Increment the class-wide counter.
        PictureFiles.number += 1
        # The store folder for this test.
        self.folder = self.root / f'store{self.number}'

    # Makes a one-frame JPEG with ffmpeg and returns its path.
    # Input: file name, size text, colour name, quality (ffmpeg -q:v, lower is better).
    def jpeg(self, name, size='640x360', colour='gray', quality=3):
        # Where the file goes.
        path = self.root / name
        # One frame of a single colour; -q:v sets the JPEG quality.
        ffmpeg('-f', 'lavfi', '-i', f'color=c={colour}:s={size}', '-frames:v', '1', '-q:v', quality, path)
        # Hand the path back.
        return path

    # Scenario: a 640x360 JPEG is imported.
    # A failure means a good JPEG is changed instead of kept byte for byte, or its label and hash are wrong.
    def test_a_jpeg_within_the_limits_is_stored_byte_for_byte(self):
        # Make the JPEG.
        path = self.jpeg('ok.jpg')
        # Import it (True means the file has video).
        picture = pictures.convert_image(path, self.folder, True, TOOLS)
        # The stored bytes equal the file.
        self.assertEqual(pictures.load(self.folder, picture), path.read_bytes())
        # The hash recorded is the SHA-256 of the file.
        self.assertEqual(picture['sha256'], hashlib.sha256(path.read_bytes()).hexdigest())
        # It is marked as coming from a file, labelled with the file name.
        self.assertEqual((picture['origin'], picture['label']), ('file', 'ok.jpg'))

    # Scenario: a 3000x2000 JPEG is imported for a file with video and for one without, and a 2160x1215 JPEG is imported.
    # A failure means the limit differs by file type, the shape changes, or a picture within the limit is re-encoded.
    def test_a_jpeg_over_the_side_limit_is_scaled_down_to_2160_for_every_file(self):
        """D-129 replaces D-127's 1920 (video) and 3000 (sound) with 2160 for every file."""
        # A large JPEG.
        path = self.jpeg('wide.jpg', size='3000x2000')
        # Import for a file with video.
        video = pictures.convert_image(path, self.folder, True, TOOLS)
        # Scaled to 2160 on the longest side.
        self.assertEqual((video['width'], video['height']), (2160, 1440))
        self.assertEqual(round(video['width'] / video['height'], 2), 1.5)   # never cropped or stretched
        # Import for a sound-only file.
        sound = pictures.convert_image(path, self.folder, False, TOOLS)
        # Same limit.
        self.assertEqual((sound['width'], sound['height']), (2160, 1440))
        # A JPEG exactly within the limit.
        within = self.jpeg('within.jpg', size='2160x1215')
        # Import it.
        kept = pictures.convert_image(within, self.folder, True, TOOLS)
        self.assertEqual(kept['sha256'], hashlib.sha256(within.read_bytes()).hexdigest())   # within the limit: byte for byte

    # Scenario: a 64x48 PNG is imported.
    # A failure means small pictures are enlarged.
    def test_a_small_picture_is_never_enlarged(self):
        # Where the PNG goes.
        png = self.root / 'tiny.png'
        # One blue frame as PNG.
        ffmpeg('-f', 'lavfi', '-i', 'color=c=blue:s=64x48', '-frames:v', '1', png)
        # Import it.
        picture = pictures.convert_image(png, self.folder, True, TOOLS)
        # Size unchanged.
        self.assertEqual((picture['width'], picture['height']), (64, 48))

    # Scenario: a fully transparent white PNG is imported.
    # A failure means transparency becomes white (or garbage) instead of black.
    def test_png_with_transparency_is_flattened_onto_black(self):
        # Where the PNG goes.
        png = self.root / 'alpha.png'
        # White at zero opacity in an RGBA format (with an alpha channel).
        ffmpeg('-f', 'lavfi', '-i', 'color=c=white@0.0:s=200x100,format=rgba', '-frames:v', '1', png)
        # Import it.
        picture = pictures.convert_image(png, self.folder, True, TOOLS)
        self.assertLess(luma(pictures.load(self.folder, picture), self.root), 20)   # sips alone would give white

    # Scenario: a JPEG with an EXIF orientation tag of 6 (rotate 90 degrees) is imported.
    # A failure means the picture stays sideways (640 wide instead of 360).
    def test_an_exif_turn_is_applied(self):
        # A plain 640x360 JPEG as bytes.
        data = self.jpeg('plain.jpg', size='640x360').read_bytes()
        # A minimal big-endian TIFF block with one entry: tag 0x0112 (orientation), value 6.
        tiff = b'MM\x00*\x00\x00\x00\x08\x00\x01\x01\x12\x00\x03\x00\x00\x00\x01\x00\x06\x00\x00\x00\x00\x00\x00'
        # The EXIF marker text followed by the TIFF block.
        exif = b'Exif\0\0' + tiff
        # Insert an APP1 segment (FF E1, length including its own two bytes, then the EXIF data) right after the two-byte start-of-image marker.
        turned = data[:2] + b'\xff\xe1' + struct.pack('>H', len(exif) + 2) + exif + data[2:]
        # Where the file goes.
        path = self.root / 'turned.jpg'
        # Write it.
        path.write_bytes(turned)
        # The reader sees orientation 6.
        self.assertEqual(pictures.jpeg_info(turned)['orientation'], 6)
        # Import it.
        picture = pictures.convert_image(path, self.folder, True, TOOLS)
        # The stored picture is turned upright: 360 wide, 640 high.
        self.assertEqual((picture['width'], picture['height']), (360, 640))

    # Scenario: import the macOS system desktop picture in HEIC format.
    # A failure means HEIC cannot be read through the helper or the result is not limited to 2160 and the byte cap. Skipped when the picture does not exist.
    def test_heic_is_read_through_the_picture_helper_when_the_system_has_one(self):
        # A HEIC picture that ships with macOS.
        heic = Path('/System/Library/Desktop Pictures/Mac Blue.heic')
        # Skip when this system does not have it.
        if not heic.exists():
            # Report the reason.
            self.skipTest('no system HEIC picture')
        # Import it.
        picture = pictures.convert_image(heic, self.folder, True, TOOLS)
        # The longest side is exactly 2160.
        self.assertEqual(max(picture['width'], picture['height']), 2160)
        # The stored size is within the byte cap.
        self.assertLessEqual(picture['bytes'], pictures.MAX_BYTES)

    # Scenario: a text file named .png, a sparse file just over the size limit, and a file that does not exist.
    # A failure means a bad file is accepted or the message does not say why.
    def test_refusals(self):
        # Where the junk file goes.
        junk = self.root / 'junk.png'
        # Text that is not a picture.
        junk.write_bytes(b'this is not a picture at all')
        # The refusal lists the accepted formats.
        with self.assertRaisesRegex(ValueError, 'accepts PNG, JPEG, SVG, AVIF, HEIC, JPEG XL and WebP'):
            # Try it.
            pictures.convert_image(junk, self.folder, True, TOOLS)
        # Where the huge file goes.
        huge = self.root / 'huge.png'
        # Open for binary writing; the with-statement closes it.
        with open(huge, 'wb') as file:
            # Write the PNG signature so the file looks like a PNG.
            file.write(b'\x89PNG\r\n\x1a\n')
            # Extend the file with zeros to one byte over the limit (a sparse file, so little disk is used).
            file.truncate(pictures.MAX_SOURCE_BYTES + 1)
        # The refusal states the limit.
        with self.assertRaisesRegex(ValueError, 'largest accepted is 50 MB'):
            # Try it.
            pictures.convert_image(huge, self.folder, True, TOOLS)
        # A missing file is refused plainly.
        with self.assertRaisesRegex(ValueError, 'does not exist'):
            # Try it.
            pictures.convert_image(self.root / 'nothing.jpg', self.folder, True, TOOLS)


# Protects the picture store: pictures are saved under their SHA-256, loaded back with a check, and the description of a picture is validated.
# A failure means a changed or missing picture file is not noticed or a bad description is accepted.
class Store(unittest.TestCase):
    # A scratch store folder and a tiny valid JPEG (a 32x16 header) for each test.
    def setUp(self):
        # The scratch folder is removed after each test.
        holder = tempfile.TemporaryDirectory()
        # Register the removal.
        self.addCleanup(holder.cleanup)
        # The store folder (not created yet).
        self.folder = Path(holder.name) / 'pictures'
        # A minimal JPEG: start of image, a frame header giving height 16 and width 32, end of image.
        self.jpeg = (b'\xff\xd8\xff\xc0\x00\x11\x08\x00\x10\x00\x20\x03\x01\x22\x00\x02\x11\x01\x03\x11\x01\xff\xd9')

    # Scenario: store a JPEG, load it, then change the stored file, then delete it, then load with no folder.
    # A failure means tampering or loss goes unnoticed.
    def test_store_and_load_round_trip_and_a_changed_or_missing_file_is_caught(self):
        # Store it as a file picture labelled a.jpg.
        picture = pictures.store(self.folder, self.jpeg, 'file', 'a.jpg')
        # Width 32, height 16 and the byte count are read from the data.
        self.assertEqual((picture['width'], picture['height'], picture['bytes']), (32, 16, len(self.jpeg)))
        # Loading gives back the same bytes.
        self.assertEqual(pictures.load(self.folder, picture), self.jpeg)
        # Corrupt the stored file by adding a byte.
        pictures.store_path(self.folder, picture['sha256']).write_bytes(self.jpeg + b'x')
        # The hash no longer matches, so loading is refused.
        with self.assertRaisesRegex(ValueError, 'changed since'):
            # Try it.
            pictures.load(self.folder, picture)
        # Delete the stored file.
        pictures.store_path(self.folder, picture['sha256']).unlink()
        # Loading is refused as missing.
        with self.assertRaisesRegex(ValueError, 'missing'):
            # Try it.
            pictures.load(self.folder, picture)
        # An empty folder name is refused.
        with self.assertRaisesRegex(ValueError, 'no picture folder'):
            # Try it.
            pictures.load('', picture)

    # Scenario: store GIF bytes, read a cut-off JPEG header, then feed bad picture descriptions to the validator.
    # A failure means a non-JPEG is stored, a damaged header is accepted, or an invalid description passes.
    def test_only_a_jpeg_is_stored_and_the_shape_is_checked(self):
        # GIF data is refused.
        with self.assertRaisesRegex(ValueError, 'not a JPEG'):
            # Try it.
            pictures.store(self.folder, b'GIF89a....', 'file')
        # A JPEG cut off inside a segment is called damaged.
        with self.assertRaisesRegex(ValueError, 'damaged'):
            # Try it.
            pictures.jpeg_info(b'\xff\xd8\xff\xe0\x00\x02')
        # A valid stored picture to copy and break.
        picture = pictures.store(self.folder, self.jpeg, 'file')
        # Seven bad descriptions: none, empty, bad hash, zero width, unknown origin, too-long label, and a boolean for the byte count.
        for bad in (None, {}, dict(picture, sha256='xyz'), dict(picture, width=0), dict(picture, origin='other'),
                    dict(picture, label='x' * 400), dict(picture, bytes=True)):
            # Each must be refused.
            with self.assertRaises(ValueError):
                # Validate it.
                pictures.check_picture(bad)
        # The good description passes without an error.
        pictures.check_picture(picture)


# Run the tests when the file is started directly.
if __name__ == '__main__':
    # unittest.main discovers and runs the classes above.
    unittest.main()
