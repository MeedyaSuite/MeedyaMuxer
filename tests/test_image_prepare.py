# ImagePrepare, the picture helper, and image_rules.prepare that drives it (IL2).
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# What this file is for: chapter pictures and cover art chosen by the user can be any size or format. The
# Swift helper ImagePrepare (src/apple/image_prepare.swift) decodes them with Apple's image frameworks, scales,
# flattens transparency, strips metadata and writes a JPEG or PNG. src/engine/image_rules.py is the Python side that
# starts the helper and turns its replies and failures into plain messages. These tests pin the picture
# rules (size limits, orientation, colour, refusal messages), the memory ceiling that motivated the helper,
# and the build script's wiring of the helper.
"""Generated pictures only. The helper is compiled from src/apple/image_prepare.swift into a scratch folder. Peak memory is
measured with /usr/bin/time -l (maximum resident set size). Nothing is played; no app is launched."""
# Standard-library imports: JSON replies, paths, regex, tool lookup, subprocesses, temp folders, unittest, mock.
import json
# Path gives object-style file paths.
from pathlib import Path
# Regular expressions, used to read the memory figure from time's output and to search the build script.
import re
# shutil.which finds programs on PATH.
import shutil
# Runs ImageMagick, exiftool, FFmpeg and the helper as child processes.
import subprocess
# sys.path and sys.stderr.
import sys
# Scratch folders that are deleted afterwards.
import tempfile
# Python's built-in test framework.
import unittest
# mock.patch swaps environment variables and module values for one test.
from unittest import mock

# Make the project's src/ folder and this tests/ folder importable without installing anything.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Also make this tests/ folder importable (for picture_fixtures).
sys.path.insert(0, str(Path(__file__).resolve().parent))
# rules = Python side of the picture helper (module under test); fx = helpers that build sample pictures.
import image_rules as rules
# Helpers that build sample pictures and compile the Swift helper.
import picture_fixtures as fx

# Decorator that skips a test class unless ImageMagick (makes pictures) and the Swift compiler (builds the
# helper) are both present.
NEEDED = unittest.skipUnless(fx.MAGICK and fx.SWIFTC, 'ImageMagick and the Swift compiler are needed')


# Asks the helper to describe a picture (size, colour model, ...) without converting it.
def facts(path):
    # _call sends one JSON request to the helper and returns its parsed reply.
    return rules._call({'command': 'inspect', 'path': str(path)})


# Runs the helper once under /usr/bin/time -l and returns its reply plus its peak memory in megabytes.
def peak_megabytes(request):
    """(reply dict, peak resident memory in MB) of one run of the helper."""
    # time -l prints resource use on stderr; the request is passed to the helper as JSON on stdin.
    done = subprocess.run(['/usr/bin/time', '-l', str(fx.helper())], input=json.dumps(request).encode(), capture_output=True,
                          timeout=300)
    # macOS reports "<bytes> maximum resident set size" (bytes, not kilobytes).
    match = re.search(rb'(\d+)\s+maximum resident set size', done.stderr)
    # stdout is the helper's JSON reply; bytes / 1e6 gives megabytes.
    return json.loads(done.stdout), int(match[1]) / 1e6


# The FFmpeg filter chain the app used before D-129 (chapter_pictures._still_filter, removed): scale, then flatten onto black.
OLD_FILTER = ("scale=w='min(2160,iw)':h='min(2160,ih)':force_original_aspect_ratio=decrease,"
              'format=rgba,split[a][b];[a]drawbox=c=black:t=fill[bg];[bg][b]overlay=format=auto,format=yuvj420p')


# Protects the helper's picture rules through image_rules.prepare: format decoding, scaling limits, EXIF
# turning, transparency, animation, colour model, metadata stripping, byte limits and the plain refusal
# messages. A regression would give users oversized, rotated, tinted or metadata-leaking chapter pictures,
# or confusing error text.
@NEEDED
class Helper(unittest.TestCase):
    # Builds the helper binary (cached by fx.helper) and a scratch folder for generated pictures.
    @classmethod
    def setUpClass(cls):
        # Compile the Swift helper if needed.
        fx.helper()
        # Temp folder deleted automatically at class end.
        folder = tempfile.TemporaryDirectory()
        # Register the folder's deletion to run when the class finishes.
        cls.addClassCleanup(folder.cleanup)
        # Keep the folder path for the tests.
        cls.root = Path(folder.name)

    # Helper: makes a solid-colour test picture (default 64x48 red) in the scratch folder; extra ImageMagick
    # arguments are passed through to fx.make.
    def make(self, name, *arguments, size='64x48', color='rgb(200,30,30)'):
        # Delegate to the fixture that runs ImageMagick and returns the new file's path.
        return fx.make(name, size, color, *arguments, folder=self.root)

    # Scenario: ask which formats this Mac can read. Failure means the format list is missing entries or the
    # macOS version string is malformed, so the app could offer pictures it cannot open.
    def test_formats_lists_the_seven_on_this_mac(self):
        # Ask the helper which image types the system can decode.
        found = rules.formats()
        # Every named format must be readable on this Mac.
        for kind in ('png', 'jpeg', 'webp', 'jxl', 'avif', 'heic'):
            rules.check_readable(kind)   # raises when this Mac cannot read it
        # SVG is handled by the project's own cleaner/renderer, so it must be reported as available.
        self.assertTrue(found['svg'])
        # macOS version must look like 14.5.0 (three numbers).
        self.assertRegex(found['macOS'], r'^\d+\.\d+\.\d+$')

    # Scenario: feed PNG, JPEG, WebP, AVIF and HEIC (and JPEG XL if a sample exists). Failure means a
    # format cannot be decoded, comes out as something other than JPEG, or changes size.
    def test_each_format_is_decoded_to_a_jpeg_of_the_same_size(self):
        # One file name per input format.
        for name in ('a.png', 'a.jpg', 'a.webp', 'a.avif', 'a.heic'):
            # Report each format separately.
            with self.subTest(name):
                # Generate a picture in this format.
                path = self.make(name)
                # Run the real prepare pipeline (decode, scale, flatten, encode) for chapter use.
                done = rules.prepare(path, 'chapter')
                # JPEG files always start with the bytes FF D8 FF.
                self.assertEqual(done['data'][:3], b'\xff\xd8\xff')
                # Small pictures keep their size (64x48).
                self.assertEqual((done['width'], done['height']), (64, 48))
        # JPEG XL needs a prebuilt sample because ImageMagick may not write it; None when unavailable.
        jxl = fx.jxl_sample()
        # Only test JPEG XL when a sample file could be produced.
        if jxl:
            # Prepare the JPEG XL sample.
            done = rules.prepare(jxl, 'chapter')
            # The result must start with the JPEG signature.
            self.assertEqual(done['data'][:3], b'\xff\xd8\xff')

    # Scenario: pictures larger than the longest-side limit (2160 for chapter pictures, 5000 for covers).
    # Failure means large pictures are not shrunk, are distorted, or the user is not told.
    def test_a_big_picture_is_scaled_to_the_longest_side_with_the_shape_kept(self):
        # Landscape 4K: width is the longest side, so it becomes 2160 and height scales to 1215.
        wide = self.make('wide.png', size='3840x2160')
        # Prepare the landscape picture.
        done = rules.prepare(wide, 'chapter')
        # Longest side 2160, shape kept (3840:2160 = 2160:1215).
        self.assertEqual((done['width'], done['height']), (2160, 1215))
        # Portrait: height is the longest side, so 3000 -> 2160 and width 1000 -> 720.
        tall = self.make('tall.png', size='1000x3000')
        # Prepare the portrait picture.
        done = rules.prepare(tall, 'chapter')
        # Longest side 2160, shape kept (1000:3000 = 720:2160).
        self.assertEqual((done['width'], done['height']), (720, 2160))
        # Cover art allows 5000 on the longest side (6000x4000 -> 5000x3333).
        done = rules.prepare(self.make('cover.png', size='6000x4000'), 'cover')
        # Cover limit 5000 on the longest side, shape kept (6000:4000).
        self.assertEqual((done['width'], done['height']), (5000, 3333))
        # The result must say what happened, in the app's wording.
        self.assertTrue(any('Scaled down from 6000 × 4000 to 5000 × 3333' in line for line in done['details']))

    # Scenario: a picture below the limit. Failure means small pictures are blurred by enlarging.
    def test_a_small_picture_is_never_enlarged(self):
        # Prepare a 300x200 picture for cover use.
        done = rules.prepare(self.make('small.png', size='300x200'), 'cover')
        # Size unchanged: small pictures are never enlarged.
        self.assertEqual((done['width'], done['height']), (300, 200))

    # Scenario: the user lowers the chapter picture limit with the MEEDYA_CHAPTER_SIDE setting. Failure means
    # the setting is ignored.
    def test_a_lowered_setting_is_honoured(self):
        # Make a 2000x1000 picture.
        path = self.make('mid.png', size='2000x1000')
        # Temporarily set the environment variable (mock.patch.dict restores it afterwards).
        with mock.patch.dict('os.environ', {'MEEDYA_CHAPTER_SIDE': '1280'}):
            # Run the real prepare pipeline (decode, scale, flatten, encode) for chapter use.
            done = rules.prepare(path, 'chapter')
        # 2000x1000 limited to 1280 on the long side gives 1280x640.
        self.assertEqual((done['width'], done['height']), (1280, 640))

    # Scenario: a camera JPEG with EXIF orientation 6 (rotate 90 degrees). Failure means phone photos come
    # out sideways, or the user is not told they were turned.
    def test_exif_turn_six_gives_900_by_1600(self):
        # Stored as 1600 wide by 900 high.
        path = self.make('turn.jpg', size='1600x900')
        # exiftool writes Orientation=6 numerically (the # suffix), editing the file in place without a backup.
        subprocess.run(['exiftool', '-q', '-overwrite_original', '-Orientation#=6', str(path)], check=True)
        # Run the real prepare pipeline (decode, scale, flatten, encode) for chapter use.
        done = rules.prepare(path, 'chapter')
        # After turning, it is 900 wide by 1600 high.
        self.assertEqual((done['width'], done['height']), (900, 1600))
        # The details list must mention the turn.
        self.assertIn('Turned as its camera said.', done['details'])

    # Scenario: a fully transparent white PNG. Failure means transparent pixels turn white (or garbage)
    # instead of black, which would show as a bright flash in chapter thumbnails.
    def test_transparency_is_filled_with_black(self):
        # ImageMagick: add an alpha channel and set it to 0 (fully transparent) on a white picture.
        path = self.make('clear.png', '-alpha', 'set', '-channel', 'A', '-evaluate', 'set', '0', color='white')
        # Run the real prepare pipeline (decode, scale, flatten, encode) for chapter use.
        done = rules.prepare(path, 'chapter')
        # Save the JPEG bytes so ImageMagick can measure them.
        out = self.root / 'clear.jpg'
        # Save the result bytes to a file so other tools can inspect them.
        out.write_bytes(done['data'])
        # Average brightness 0-255 of the result.
        mean = subprocess.run(['magick', str(out), '-format', '%[fx:mean*255]', 'info:'], capture_output=True, text=True).stdout
        # Nearly black (JPEG noise allows a small margin).
        self.assertLess(float(mean), 8)
        # The details list must mention the black fill.
        self.assertIn('Transparency filled with black.', done['details'])

    # Scenario: animated WebP, AVIF and APNG. Failure means an animation is mishandled or the user is not
    # told only the first frame is used.
    def test_a_moving_picture_uses_its_first_frame_and_says_so(self):
        # ImageMagick commands that build 3-frame animations (the output path is appended in the loop).
        cases = {'anim.webp': ('magick', '-size', '64x48', 'xc:red', 'xc:blue', 'xc:green', '-set', 'delay', '10', '-loop', '0'),
                 'anim.avif': ('magick', '-size', '64x48', 'xc:red', 'xc:blue', 'xc:green', '-set', 'delay', '10')}
        # Test each animated format.
        for name, command in cases.items():
            # Report each case separately.
            with self.subTest(name):
                # Where the animation will be written.
                path = self.root / name
                # Star-unpack the command and add the target path.
                subprocess.run([*command, str(path)], check=True, capture_output=True)
                # Run the real prepare pipeline (decode, scale, flatten, encode) for chapter use.
                done = rules.prepare(path, 'chapter')
                # The details list must say only the first frame is used.
                self.assertIn('This is a moving picture; only its first frame is used.', done['details'])
        # APNG (animated PNG) is made with FFmpeg because ImageMagick cannot write it.
        apng = self.root / 'anim.png'
        # A one-second red clip at 5 fps; -plays 0 loops forever; -f apng forces the animated PNG format.
        subprocess.run([fx.shutil.which('ffmpeg'), '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=c=red:s=64x48:d=1:r=5',
                        '-plays', '0', '-f', 'apng', str(apng)], check=True)
        # Prepare the animated PNG.
        done = rules.prepare(apng, 'chapter')
        # The details list must say only the first frame is used.
        self.assertIn('This is a moving picture; only its first frame is used.', done['details'])
        # Still a JPEG at the end.
        self.assertEqual(done['data'][:3], b'\xff\xd8\xff')

    # Scenario: a HEIC file holding three images. Failure means the wrong image is chosen or the user is
    # not told that several exist.
    def test_a_heic_with_several_pictures_uses_its_main_one_and_says_so(self):
        # Where the multi-picture HEIC will be written.
        path = self.root / 'multi.heic'
        # Three coloured frames written to one HEIC container.
        subprocess.run(['magick', '-size', '64x48', 'xc:red', 'xc:blue', 'xc:green', str(path)], check=True, capture_output=True)
        # Run the real prepare pipeline (decode, scale, flatten, encode) for chapter use.
        done = rules.prepare(path, 'chapter')
        # The details list must say how many pictures the file holds.
        self.assertIn('This HEIC file holds 3 pictures; its main picture is used.', done['details'])

    # Scenario: a CMYK JPEG (print colour model). Failure means CMYK pictures show wrong colours or the
    # output is still CMYK, which many players cannot display.
    def test_a_cmyk_jpeg_comes_out_as_srgb(self):
        # Where the CMYK JPEG will be written.
        path = self.root / 'cmyk.jpg'
        # A red-to-blue gradient converted to CMYK, with no embedded colour profile.
        subprocess.run(['magick', '-size', '160x90', 'gradient:red-blue', '-colorspace', 'CMYK', str(path)], check=True)
        # Precondition: the fixture really is CMYK.
        self.assertEqual(facts(path)['colorModel'], 'CMYK')
        # Run the real prepare pipeline (decode, scale, flatten, encode) for chapter use.
        done = rules.prepare(path, 'chapter')
        # Where the result is saved for inspection.
        out = self.root / 'cmyk-out.jpg'
        # Save the result bytes to a file so other tools can inspect them.
        out.write_bytes(done['data'])
        # The result must be plain RGB.
        self.assertEqual(facts(out)['colorModel'], 'RGB')
        # And the user is told a guess was needed because the file had no profile.
        self.assertTrue(any('no colour profile' in line for line in done['details']))

    # Scenario: a JPEG with GPS position, serial number and maker tags. Failure means private camera data
    # (privacy leak) survives into the picture embedded in the user's file.
    def test_the_result_carries_no_metadata(self):
        # Make a plain 400x300 JPEG.
        path = self.make('photo.jpg', size='400x300')
        # Write four sensitive EXIF tags into the source.
        subprocess.run(['exiftool', '-q', '-overwrite_original', '-GPSLatitude=51.5', '-GPSLatitudeRef=N', '-SerialNumber=SN1',
                        '-Make=Maker', str(path)], check=True)
        # Run the real prepare pipeline (decode, scale, flatten, encode) for chapter use.
        done = rules.prepare(path, 'chapter')
        # Where the result is saved for inspection.
        out = self.root / 'photo-out.jpg'
        # Save the result bytes to a file so other tools can inspect them.
        out.write_bytes(done['data'])
        # List every tag in the result: -a all duplicates, -G1 group names, -s short tag names.
        tags = subprocess.run(['exiftool', '-a', '-G1', '-s', str(out)], capture_output=True, text=True).stdout
        # None of the sensitive words may appear ('Make ' with a space avoids matching other tags).
        for word in ('GPS', 'SN1', 'Maker', 'Make '):
            # The sensitive word must not appear anywhere in the result's tags.
            self.assertNotIn(word, tags)

    # Scenario: random-noise picture (does not compress) with a normal and a tiny byte limit. Failure means
    # a result bigger than the 2 MB default is returned, or an impossible limit does not give a clear refusal.
    def test_a_picture_over_the_byte_limit_is_saved_smaller_or_refused(self):
        # Where the noise picture will be written.
        noise = self.root / 'noise.png'
        # Random-noise grey picture: the worst case for JPEG size.
        subprocess.run(['magick', '-size', '3000x3000', 'xc:gray50', '+noise', 'Random', str(noise)], check=True)
        # Prepare with the default 2,000,000-byte limit.
        done = rules.prepare(noise, 'chapter')
        # The helper lowers quality or size until the result fits 2,000,000 bytes.
        self.assertLessEqual(len(done['data']), 2_000_000)
        # With a 200-byte limit nothing can fit: a plain refusal must be raised.
        with self.assertRaises(rules.PictureRefused) as caught:
            # Ask for a result of at most 200 bytes, which is impossible.
            rules.prepare(noise, 'chapter', max_bytes=200)
        # The refusal must say why.
        self.assertIn('cannot be made small enough', str(caught.exception))

    # Scenario: ask for PNG output. Failure means the requested format is ignored.
    def test_the_picture_can_be_asked_for_as_png(self):
        # Prepare a JPEG but ask for PNG output.
        done = rules.prepare(self.make('p.jpg'), 'chapter', fmt='png')
        # The 8-byte PNG signature.
        self.assertEqual(done['data'][:8], b'\x89PNG\r\n\x1a\n')

    # Scenario: a GIF saved with a .png name. Failure means a mislabelled file is decoded by name or
    # extension instead of by content, hiding what the user really supplied.
    def test_a_picture_whose_content_is_not_its_name_is_refused_before_decoding(self):
        # Where the mislabelled file will be written.
        gif = self.root / 'fake.png'
        # The "gif:" prefix forces ImageMagick to write GIF data into the .png-named file.
        subprocess.run(['magick', '-size', '10x10', 'xc:red', f'gif:{gif}'], check=True)
        # The call inside must be refused.
        with self.assertRaises(rules.PictureRefused) as caught:
            # Preparing it must be refused.
            rules.prepare(gif, 'chapter')
        # The refusal must name the real format.
        self.assertIn('This picture is a GIF.', str(caught.exception))

    # Scenario: a JPEG cut off after 30 bytes. Failure means a damaged file crashes the app or produces a
    # technical error instead of the plain refusal that says nothing was changed.
    def test_a_truncated_picture_is_a_plain_refusal(self):
        # Make a complete 800x600 JPEG.
        path = self.make('full.jpg', size='800x600')
        # Where the truncated copy will be written.
        cut = self.root / 'cut.jpg'
        # Keep only the first 30 bytes: just the start of the JPEG header.
        cut.write_bytes(path.read_bytes()[:30])
        # The call inside must be refused.
        with self.assertRaises(rules.PictureRefused) as caught:
            # Preparing it must be refused.
            rules.prepare(cut, 'chapter')
        # The plain refusal ends by reassuring the user.
        self.assertTrue(str(caught.exception).endswith('Nothing was changed.'))

    # Scenario: replace the helper with a script that segfaults, and with one that sleeps past the time
    # limit. Failure means a helper crash or hang freezes the app or shows a raw error.
    def test_a_crash_or_a_hang_of_the_helper_is_the_plain_message(self):
        # Shell script that kills itself with a segmentation-fault signal.
        crash = self.root / 'crash.sh'
        # Script body: send itself SIGSEGV.
        crash.write_text('#!/bin/sh\nkill -SEGV $$\n')
        # Shell script that sleeps 30 s (longer than the 2 s limit used below).
        hang = self.root / 'hang.sh'
        # Script body: sleep 30 seconds.
        hang.write_text('#!/bin/sh\nsleep 30\n')
        # Make both executable (0o755 = owner rwx, others rx).
        for script in (crash, hang):
            # Mark it executable.
            script.chmod(0o755)
        # A normal picture to send through the fake helper.
        path = self.make('x.png')
        # Test each fake helper.
        for script in (crash, hang):
            # Point the worker at the fake helper, shorten the time limit to 2 s, and register the fake as a
            # known helper so format lookup does not try to run it for real.
            with self.subTest(script.name), mock.patch.dict('os.environ', {'MEEDYA_IMAGE_PREPARE': str(script)}), \
                    mock.patch.object(rules, 'TIMEOUT', 2), mock.patch.dict(rules._FORMATS, {str(script): {'read': ['public.png'], 'svg': True}}):
                # The call inside must be refused.
                with self.assertRaises(rules.PictureRefused) as caught:
                    # Prepare the picture.
                    rules.prepare(path, 'chapter')
                # a hang now says it took too long (the launcher's time limit); a crash is still the damaged-picture sentence
                self.assertEqual(str(caught.exception), rules.TOO_SLOW if script is hang else rules.DAMAGED)

    # Scenario: pictures one pixel over and exactly at the 16384-pixel header limit. Failure means huge
    # pictures reach the decoder (memory blow-up) or the limit is off by one.
    def test_an_over_large_header_is_refused_before_decoding(self):
        path = self.make('toowide.png', size='16385x2')   # cheap to make; a real picture, wider than the limit
        # Only the header is read, so no big decode happens.
        with self.assertRaises(rules.PictureRefused) as caught:
            # Read only the header: the size check happens here.
            rules.read_header(path)
        # The refusal must state the real size.
        self.assertIn('16385 by 2 pixels', str(caught.exception))
        # The plain refusal ends by reassuring the user.
        self.assertTrue(str(caught.exception).endswith('Nothing was changed.'))
        # Exactly 16384 wide is allowed: no exception.
        rules.read_header(self.make('justwide.png', size='16384x2'))

    # Scenario: a letterboxed picture (black bars top and bottom) and a pillarboxed one (bars at the sides).
    # Failure means bars go undetected, or the picture is cropped without the user asking.
    def test_bars_are_found_on_a_letterbox_and_a_pillarbox_but_nothing_is_cropped_by_itself(self):
        # Where the letterboxed picture will be written.
        letter = self.root / 'letter.png'
        # 640x360 black canvas with a 640x240 gradient placed 60 px down: 60 px bars above and below.
        subprocess.run(['magick', '-size', '640x360', 'xc:black', '(', '-size', '640x240', 'gradient:white-orange', ')',
                        '-geometry', '+0+60', '-composite', str(letter)], check=True)
        # Prepare it with bar detection switched on.
        done = rules.prepare(letter, 'chapter', detect_bars=True)
        self.assertEqual((done['width'], done['height']), (640, 360))   # not cropped
        # Bars are reported in pixels per side.
        self.assertEqual(done['bars'], {'top': 60, 'bottom': 60, 'left': 0, 'right': 0})
        # Where the pillarboxed picture will be written.
        pillar = self.root / 'pillar.png'
        # 400-wide gradient placed 120 px in: 120 px bars on the left and right.
        subprocess.run(['magick', '-size', '640x360', 'xc:black', '(', '-size', '400x360', 'gradient:white-orange', ')',
                        '-geometry', '+120+0', '-composite', str(pillar)], check=True)
        # Prepare it with bar detection switched on.
        done = rules.prepare(pillar, 'chapter', detect_bars=True)
        # Bars reported in pixels per side.
        self.assertEqual(done['bars'], {'top': 0, 'bottom': 0, 'left': 120, 'right': 120})

    # Scenario: a valid crop rectangle and one that runs off the bottom. Failure means a wanted crop is
    # skipped, or an invalid one is applied and produces a damaged picture.
    def test_a_crop_is_applied_only_when_asked_for(self):
        # Where the letterboxed picture will be written.
        letter = self.root / 'letter2.png'
        # Same letterboxed picture as above.
        subprocess.run(['magick', '-size', '640x360', 'xc:black', '(', '-size', '640x240', 'gradient:white-orange', ')',
                        '-geometry', '+0+60', '-composite', str(letter)], check=True)
        # Crop away the bars (x, y, width, height): 640x240 remains.
        done = rules.prepare(letter, 'chapter', crop={'x': 0, 'y': 60, 'w': 640, 'h': 240})
        # Cropped to the picture area.
        self.assertEqual((done['width'], done['height']), (640, 240))
        # a crop that falls outside the picture is ignored rather than guessed at
        done = rules.prepare(letter, 'chapter', crop={'x': 0, 'y': 60, 'w': 640, 'h': 900})
        # Full size: the invalid crop was ignored.
        self.assertEqual((done['width'], done['height']), (640, 360))


# Protects the memory ceiling that was the reason for the Swift helper. A regression would let a huge
# transparent PNG use gigabytes of RAM again and crash or freeze the app.
@NEEDED
class Memory(unittest.TestCase):
    """The owner's case: a 16000 by 16000 transparent PNG used about 3.3 GB. Measured with /usr/bin/time -l."""

    # Builds the helper and one very large transparent PNG shared by all tests in the class.
    @classmethod
    def setUpClass(cls):
        # Compile the Swift helper if needed.
        fx.helper()
        # Scratch folder for the big picture.
        folder = tempfile.TemporaryDirectory()
        # Register the folder's deletion to run when the class finishes.
        cls.addClassCleanup(folder.cleanup)
        # Keep the folder path for the tests.
        cls.root = Path(folder.name)
        # Path of the large test picture.
        cls.big = cls.root / 'big.png'
        # 16000x16000 half-transparent red, forced to 8-bit RGBA (color-type 6) with fast compression so
        # creating it is quick; the 300 s cap stops a stuck ImageMagick from hanging the run.
        subprocess.run(['magick', '-size', '16000x16000', 'xc:rgba(200,30,30,0.5)', '-depth', '8', '-define', 'png:color-type=6',
                        '-define', 'png:compression-level=1', str(cls.big)], check=True, timeout=300)

    # Helper: prepares the big picture at the given longest side and returns the helper's peak memory (MB).
    def run_case(self, side):
        # Where the helper writes its result.
        out = self.root / f'out{side}.jpg'
        # Ask the helper directly (not through rules) so memory is measured for exactly one process.
        reply, peak = peak_megabytes({'command': 'prepare', 'path': str(self.big), 'maxSide': side, 'format': 'jpeg',
                                      'out': str(out), 'maxBytes': 8_000_000})
        # The picture is square, so both sides equal the limit.
        self.assertEqual((reply['width'], reply['height']), (side, side))
        # Give the measurement to the test.
        return peak

    # Scenario: shrink the huge PNG to 2160. Failure means the helper's memory use grew past 300 MB (the
    # old FFmpeg route used 1177 MB).
    def test_16000_pixel_transparent_png_to_2160_stays_far_below_the_old_route(self):
        # Measure peak memory for this size.
        peak = self.run_case(2160)
        # Print the measurement to stderr so a run log records it.
        print(f'\n16000x16000 transparent PNG to 2160: peak {peak:.0f} MB (old FFmpeg route 1177 MB)', file=sys.stderr)
        # Peak memory must stay under the bound (MB).
        self.assertLess(peak, 300)

    # Scenario: shrink to 5000 (cover limit). Failure means memory exceeded 700 MB.
    def test_16000_pixel_transparent_png_to_5000_stays_under_700_mb(self):
        # Measure peak memory for this size.
        peak = self.run_case(5000)
        # Print the measurement to stderr so a run log records it.
        print(f'\n16000x16000 transparent PNG to 5000: peak {peak:.0f} MB', file=sys.stderr)
        # Peak memory must stay under the bound (MB).
        self.assertLess(peak, 700)

    # Scenario: run the old FFmpeg route on the same PNG. Passing documents that the 300 MB bound would have
    # failed before; if FFmpeg gets cheaper the bound stops proving anything.
    def test_the_old_ffmpeg_route_fails_the_same_bound(self):
        """The route the app used before: FFmpeg scales and flattens the whole picture. Recorded here so that the bound is
        known to be one the old code did not meet."""
        # Look for FFmpeg.
        ffmpeg = shutil.which('ffmpeg')
        # Skip rather than fail when FFmpeg is absent.
        if not ffmpeg:
            # Skip when FFmpeg is missing.
            self.skipTest('FFmpeg is needed')
        # Where FFmpeg writes its result.
        out = self.root / 'old.jpg'
        # time -l wraps ffmpeg to measure memory; image2 with pattern_type none reads exactly one file.
        command = ['/usr/bin/time', '-l', ffmpeg, '-v', 'error', '-nostdin', '-y', '-f', 'image2', '-pattern_type', 'none', '-i',
                   str(self.big), '-frames:v', '1', '-vf', OLD_FILTER, '-q:v', '3', str(out)]
        # Run the old route under time -l with a 300 second cap.
        done = subprocess.run(command, capture_output=True, timeout=300)
        # Parse the peak resident memory from time's stderr and convert bytes to MB.
        peak = int(re.search(rb'(\d+)\s+maximum resident set size', done.stderr)[1]) / 1e6
        # Print the measurement to stderr so a run log records it.
        print(f'\nold FFmpeg route to 2160: peak {peak:.0f} MB', file=sys.stderr)
        # The old route must exceed the bound the new helper meets.
        self.assertGreater(peak, 300)

    # Scenario: a 9000x9000 palette (indexed-colour) PNG. Failure means such a picture is opened whole,
    # which expands to a huge RGBA bitmap, instead of being refused by the smaller palette limit.
    def test_a_palette_png_over_the_smaller_limit_is_refused_instead_of_opened_whole(self):
        # Where the indexed-colour picture will be written.
        palette = self.root / 'palette.png'
        # png:color-type=3 writes an indexed-colour PNG.
        subprocess.run(['magick', '-size', '9000x9000', 'xc:rgb(1,2,3)', '-define', 'png:color-type=3', str(palette)], check=True)
        # The call inside must be refused.
        with self.assertRaises(rules.PictureRefused) as caught:
            # Reading its header must be refused.
            rules.read_header(palette)
        # The message names the palette cause.
        self.assertIn('palette', str(caught.exception))


# Protects the build script's wiring: the helper must be compiled, signed, and its Python module copied
# into the app. A regression would ship an app whose picture helper is missing, unsigned or unfindable.
class BuildScript(unittest.TestCase):
    # The text of BuildApp.command, read once when the class is defined.
    BUILD = (Path(__file__).resolve().parents[1] / 'BuildApp.command').read_text()

    # Scenario: pin source text in BuildApp.command. Failure means the compile line, the signing line, the
    # copied-module list or their order was changed so the helper would be built wrong or signed too early.
    def test_the_helper_is_compiled_signed_and_its_worker_module_copied(self):
        # A swiftc command (possibly continued over several lines with trailing backslashes) that names
        # image_prepare.swift and outputs ImagePrepare in the bundle's MacOS folder.
        self.assertRegex(self.BUILD, r'swiftc[^\n]*\\\n(?:[^\n]*\\\n)*\s*"\$apple_src/image_prepare\.swift" -o "\$bundle/Contents/MacOS/ImagePrepare"')
        # The helper binary is code-signed (--force replaces any earlier signature).
        self.assertIn('"${sign[@]}" --force "$bundle/Contents/MacOS/ImagePrepare"', self.BUILD)
        # Extract the brace list in the cp command that copies Python modules (re.S lets . match newlines).
        listed = re.search(r'cp "\$engine_src"/\{(.*?)\}', self.BUILD, re.S).group(1)
        # The picture rules module and the SVG cleaner must be in that list.
        self.assertIn('image_rules.py', listed)
        # The SVG cleaner must be copied too.
        self.assertIn('svg_clean.py', listed)
        # Signing must come after compilation (position of the compile text is before the sign line).
        self.assertLess(self.BUILD.index('image_prepare.swift'), self.BUILD.index('"${sign[@]}" --force "$bundle/Contents/MacOS/ImagePrepare"'))

    # Scenario: with the override variable removed, the default helper path is computed. Failure means the
    # installed app cannot find its own helper.
    def test_the_helper_finds_itself_beside_the_resources_folder(self):
        # clear=False keeps the rest of the environment; the next lines remove just the override.
        with mock.patch.dict('os.environ', {}, clear=False):
            # os.environ is used on the next line.
            import os
            # pop with a default never raises; the patch restores the environment on exit.
            os.environ.pop('MEEDYA_IMAGE_PREPARE', None)
            # The default path must end in the app bundle's MacOS/ImagePrepare.
            self.assertTrue(rules.helper_path().endswith('/MacOS/ImagePrepare'))


# Allows running this file directly with python3.
if __name__ == '__main__':
    # Run every test in this file.
    unittest.main()
