# ImagePrepare, the picture helper, and image_rules.prepare that drives it (IL2).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated pictures only. The helper is compiled from src/image_prepare.swift into a scratch folder. Peak memory is
measured with /usr/bin/time -l (maximum resident set size). Nothing is played; no app is launched."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import image_rules as rules
import picture_fixtures as fx

NEEDED = unittest.skipUnless(fx.MAGICK and fx.SWIFTC, 'ImageMagick and the Swift compiler are needed')


def facts(path):
    return rules._call({'command': 'inspect', 'path': str(path)})


def peak_megabytes(request):
    """(reply dict, peak resident memory in MB) of one run of the helper."""
    done = subprocess.run(['/usr/bin/time', '-l', str(fx.helper())], input=json.dumps(request).encode(), capture_output=True,
                          timeout=300)
    match = re.search(rb'(\d+)\s+maximum resident set size', done.stderr)
    return json.loads(done.stdout), int(match[1]) / 1e6


# The FFmpeg filter chain the app used before D-129 (chapter_pictures._still_filter, removed): scale, then flatten onto black.
OLD_FILTER = ("scale=w='min(2160,iw)':h='min(2160,ih)':force_original_aspect_ratio=decrease,"
              'format=rgba,split[a][b];[a]drawbox=c=black:t=fill[bg];[bg][b]overlay=format=auto,format=yuvj420p')


@NEEDED
class Helper(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fx.helper()
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)

    def make(self, name, *arguments, size='64x48', color='rgb(200,30,30)'):
        return fx.make(name, size, color, *arguments, folder=self.root)

    def test_formats_lists_the_seven_on_this_mac(self):
        found = rules.formats()
        for kind in ('png', 'jpeg', 'webp', 'jxl', 'avif', 'heic'):
            rules.check_readable(kind)   # raises when this Mac cannot read it
        self.assertTrue(found['svg'])
        self.assertRegex(found['macOS'], r'^\d+\.\d+\.\d+$')

    def test_each_format_is_decoded_to_a_jpeg_of_the_same_size(self):
        for name in ('a.png', 'a.jpg', 'a.webp', 'a.avif', 'a.heic'):
            with self.subTest(name):
                path = self.make(name)
                done = rules.prepare(path, 'chapter')
                self.assertEqual(done['data'][:3], b'\xff\xd8\xff')
                self.assertEqual((done['width'], done['height']), (64, 48))
        jxl = fx.jxl_sample()
        if jxl:
            done = rules.prepare(jxl, 'chapter')
            self.assertEqual(done['data'][:3], b'\xff\xd8\xff')

    def test_a_big_picture_is_scaled_to_the_longest_side_with_the_shape_kept(self):
        wide = self.make('wide.png', size='3840x2160')
        done = rules.prepare(wide, 'chapter')
        self.assertEqual((done['width'], done['height']), (2160, 1215))
        tall = self.make('tall.png', size='1000x3000')
        done = rules.prepare(tall, 'chapter')
        self.assertEqual((done['width'], done['height']), (720, 2160))
        done = rules.prepare(self.make('cover.png', size='6000x4000'), 'cover')
        self.assertEqual((done['width'], done['height']), (5000, 3333))
        self.assertTrue(any('Scaled down from 6000 × 4000 to 5000 × 3333' in line for line in done['details']))

    def test_a_small_picture_is_never_enlarged(self):
        done = rules.prepare(self.make('small.png', size='300x200'), 'cover')
        self.assertEqual((done['width'], done['height']), (300, 200))

    def test_a_lowered_setting_is_honoured(self):
        path = self.make('mid.png', size='2000x1000')
        with mock.patch.dict('os.environ', {'MEEDYA_CHAPTER_SIDE': '1280'}):
            done = rules.prepare(path, 'chapter')
        self.assertEqual((done['width'], done['height']), (1280, 640))

    def test_exif_turn_six_gives_900_by_1600(self):
        path = self.make('turn.jpg', size='1600x900')
        subprocess.run(['exiftool', '-q', '-overwrite_original', '-Orientation#=6', str(path)], check=True)
        done = rules.prepare(path, 'chapter')
        self.assertEqual((done['width'], done['height']), (900, 1600))
        self.assertIn('Turned as its camera said.', done['details'])

    def test_transparency_is_filled_with_black(self):
        path = self.make('clear.png', '-alpha', 'set', '-channel', 'A', '-evaluate', 'set', '0', color='white')
        done = rules.prepare(path, 'chapter')
        out = self.root / 'clear.jpg'
        out.write_bytes(done['data'])
        mean = subprocess.run(['magick', str(out), '-format', '%[fx:mean*255]', 'info:'], capture_output=True, text=True).stdout
        self.assertLess(float(mean), 8)
        self.assertIn('Transparency filled with black.', done['details'])

    def test_a_moving_picture_uses_its_first_frame_and_says_so(self):
        cases = {'anim.webp': ('magick', '-size', '64x48', 'xc:red', 'xc:blue', 'xc:green', '-set', 'delay', '10', '-loop', '0'),
                 'anim.avif': ('magick', '-size', '64x48', 'xc:red', 'xc:blue', 'xc:green', '-set', 'delay', '10')}
        for name, command in cases.items():
            with self.subTest(name):
                path = self.root / name
                subprocess.run([*command, str(path)], check=True, capture_output=True)
                done = rules.prepare(path, 'chapter')
                self.assertIn('This is a moving picture; only its first frame is used.', done['details'])
        apng = self.root / 'anim.png'
        subprocess.run([fx.shutil.which('ffmpeg'), '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=c=red:s=64x48:d=1:r=5',
                        '-plays', '0', '-f', 'apng', str(apng)], check=True)
        done = rules.prepare(apng, 'chapter')
        self.assertIn('This is a moving picture; only its first frame is used.', done['details'])
        self.assertEqual(done['data'][:3], b'\xff\xd8\xff')

    def test_a_heic_with_several_pictures_uses_its_main_one_and_says_so(self):
        path = self.root / 'multi.heic'
        subprocess.run(['magick', '-size', '64x48', 'xc:red', 'xc:blue', 'xc:green', str(path)], check=True, capture_output=True)
        done = rules.prepare(path, 'chapter')
        self.assertIn('This HEIC file holds 3 pictures; its main picture is used.', done['details'])

    def test_a_cmyk_jpeg_comes_out_as_srgb(self):
        path = self.root / 'cmyk.jpg'
        subprocess.run(['magick', '-size', '160x90', 'gradient:red-blue', '-colorspace', 'CMYK', str(path)], check=True)
        self.assertEqual(facts(path)['colorModel'], 'CMYK')
        done = rules.prepare(path, 'chapter')
        out = self.root / 'cmyk-out.jpg'
        out.write_bytes(done['data'])
        self.assertEqual(facts(out)['colorModel'], 'RGB')
        self.assertTrue(any('no colour profile' in line for line in done['details']))

    def test_the_result_carries_no_metadata(self):
        path = self.make('photo.jpg', size='400x300')
        subprocess.run(['exiftool', '-q', '-overwrite_original', '-GPSLatitude=51.5', '-GPSLatitudeRef=N', '-SerialNumber=SN1',
                        '-Make=Maker', str(path)], check=True)
        done = rules.prepare(path, 'chapter')
        out = self.root / 'photo-out.jpg'
        out.write_bytes(done['data'])
        tags = subprocess.run(['exiftool', '-a', '-G1', '-s', str(out)], capture_output=True, text=True).stdout
        for word in ('GPS', 'SN1', 'Maker', 'Make '):
            self.assertNotIn(word, tags)

    def test_a_picture_over_the_byte_limit_is_saved_smaller_or_refused(self):
        noise = self.root / 'noise.png'
        subprocess.run(['magick', '-size', '3000x3000', 'xc:gray50', '+noise', 'Random', str(noise)], check=True)
        done = rules.prepare(noise, 'chapter')
        self.assertLessEqual(len(done['data']), 2_000_000)
        with self.assertRaises(rules.PictureRefused) as caught:
            rules.prepare(noise, 'chapter', max_bytes=200)
        self.assertIn('cannot be made small enough', str(caught.exception))

    def test_the_picture_can_be_asked_for_as_png(self):
        done = rules.prepare(self.make('p.jpg'), 'chapter', fmt='png')
        self.assertEqual(done['data'][:8], b'\x89PNG\r\n\x1a\n')

    def test_a_picture_whose_content_is_not_its_name_is_refused_before_decoding(self):
        gif = self.root / 'fake.png'
        subprocess.run(['magick', '-size', '10x10', 'xc:red', f'gif:{gif}'], check=True)
        with self.assertRaises(rules.PictureRefused) as caught:
            rules.prepare(gif, 'chapter')
        self.assertIn('This picture is a GIF.', str(caught.exception))

    def test_a_truncated_picture_is_a_plain_refusal(self):
        path = self.make('full.jpg', size='800x600')
        cut = self.root / 'cut.jpg'
        cut.write_bytes(path.read_bytes()[:30])
        with self.assertRaises(rules.PictureRefused) as caught:
            rules.prepare(cut, 'chapter')
        self.assertTrue(str(caught.exception).endswith('Nothing was changed.'))

    def test_a_crash_or_a_hang_of_the_helper_is_the_plain_message(self):
        crash = self.root / 'crash.sh'
        crash.write_text('#!/bin/sh\nkill -SEGV $$\n')
        hang = self.root / 'hang.sh'
        hang.write_text('#!/bin/sh\nsleep 30\n')
        for script in (crash, hang):
            script.chmod(0o755)
        path = self.make('x.png')
        for script in (crash, hang):
            with self.subTest(script.name), mock.patch.dict('os.environ', {'MEEDYA_IMAGE_PREPARE': str(script)}), \
                    mock.patch.object(rules, 'TIMEOUT', 2), mock.patch.dict(rules._FORMATS, {str(script): {'read': ['public.png'], 'svg': True}}):
                with self.assertRaises(rules.PictureRefused) as caught:
                    rules.prepare(path, 'chapter')
                # a hang now says it took too long (the launcher's time limit); a crash is still the damaged-picture sentence
                self.assertEqual(str(caught.exception), rules.TOO_SLOW if script is hang else rules.DAMAGED)

    def test_an_over_large_header_is_refused_before_decoding(self):
        path = self.make('toowide.png', size='16385x2')   # cheap to make; a real picture, wider than the limit
        with self.assertRaises(rules.PictureRefused) as caught:
            rules.read_header(path)
        self.assertIn('16385 by 2 pixels', str(caught.exception))
        self.assertTrue(str(caught.exception).endswith('Nothing was changed.'))
        rules.read_header(self.make('justwide.png', size='16384x2'))

    def test_bars_are_found_on_a_letterbox_and_a_pillarbox_but_nothing_is_cropped_by_itself(self):
        letter = self.root / 'letter.png'
        subprocess.run(['magick', '-size', '640x360', 'xc:black', '(', '-size', '640x240', 'gradient:white-orange', ')',
                        '-geometry', '+0+60', '-composite', str(letter)], check=True)
        done = rules.prepare(letter, 'chapter', detect_bars=True)
        self.assertEqual((done['width'], done['height']), (640, 360))   # not cropped
        self.assertEqual(done['bars'], {'top': 60, 'bottom': 60, 'left': 0, 'right': 0})
        pillar = self.root / 'pillar.png'
        subprocess.run(['magick', '-size', '640x360', 'xc:black', '(', '-size', '400x360', 'gradient:white-orange', ')',
                        '-geometry', '+120+0', '-composite', str(pillar)], check=True)
        done = rules.prepare(pillar, 'chapter', detect_bars=True)
        self.assertEqual(done['bars'], {'top': 0, 'bottom': 0, 'left': 120, 'right': 120})

    def test_a_crop_is_applied_only_when_asked_for(self):
        letter = self.root / 'letter2.png'
        subprocess.run(['magick', '-size', '640x360', 'xc:black', '(', '-size', '640x240', 'gradient:white-orange', ')',
                        '-geometry', '+0+60', '-composite', str(letter)], check=True)
        done = rules.prepare(letter, 'chapter', crop={'x': 0, 'y': 60, 'w': 640, 'h': 240})
        self.assertEqual((done['width'], done['height']), (640, 240))
        # a crop that falls outside the picture is ignored rather than guessed at
        done = rules.prepare(letter, 'chapter', crop={'x': 0, 'y': 60, 'w': 640, 'h': 900})
        self.assertEqual((done['width'], done['height']), (640, 360))


@NEEDED
class Memory(unittest.TestCase):
    """The owner's case: a 16000 by 16000 transparent PNG used about 3.3 GB. Measured with /usr/bin/time -l."""

    @classmethod
    def setUpClass(cls):
        fx.helper()
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)
        cls.big = cls.root / 'big.png'
        subprocess.run(['magick', '-size', '16000x16000', 'xc:rgba(200,30,30,0.5)', '-depth', '8', '-define', 'png:color-type=6',
                        '-define', 'png:compression-level=1', str(cls.big)], check=True, timeout=300)

    def run_case(self, side):
        out = self.root / f'out{side}.jpg'
        reply, peak = peak_megabytes({'command': 'prepare', 'path': str(self.big), 'maxSide': side, 'format': 'jpeg',
                                      'out': str(out), 'maxBytes': 8_000_000})
        self.assertEqual((reply['width'], reply['height']), (side, side))
        return peak

    def test_16000_pixel_transparent_png_to_2160_stays_far_below_the_old_route(self):
        peak = self.run_case(2160)
        print(f'\n16000x16000 transparent PNG to 2160: peak {peak:.0f} MB (old FFmpeg route 1177 MB)', file=sys.stderr)
        self.assertLess(peak, 300)

    def test_16000_pixel_transparent_png_to_5000_stays_under_700_mb(self):
        peak = self.run_case(5000)
        print(f'\n16000x16000 transparent PNG to 5000: peak {peak:.0f} MB', file=sys.stderr)
        self.assertLess(peak, 700)

    def test_the_old_ffmpeg_route_fails_the_same_bound(self):
        """The route the app used before: FFmpeg scales and flattens the whole picture. Recorded here so that the bound is
        known to be one the old code did not meet."""
        ffmpeg = shutil.which('ffmpeg')
        if not ffmpeg:
            self.skipTest('FFmpeg is needed')
        out = self.root / 'old.jpg'
        command = ['/usr/bin/time', '-l', ffmpeg, '-v', 'error', '-nostdin', '-y', '-f', 'image2', '-pattern_type', 'none', '-i',
                   str(self.big), '-frames:v', '1', '-vf', OLD_FILTER, '-q:v', '3', str(out)]
        done = subprocess.run(command, capture_output=True, timeout=300)
        peak = int(re.search(rb'(\d+)\s+maximum resident set size', done.stderr)[1]) / 1e6
        print(f'\nold FFmpeg route to 2160: peak {peak:.0f} MB', file=sys.stderr)
        self.assertGreater(peak, 300)

    def test_a_palette_png_over_the_smaller_limit_is_refused_instead_of_opened_whole(self):
        palette = self.root / 'palette.png'
        subprocess.run(['magick', '-size', '9000x9000', 'xc:rgb(1,2,3)', '-define', 'png:color-type=3', str(palette)], check=True)
        with self.assertRaises(rules.PictureRefused) as caught:
            rules.read_header(palette)
        self.assertIn('palette', str(caught.exception))


class BuildScript(unittest.TestCase):
    BUILD = (Path(__file__).resolve().parents[1] / 'BuildApp.command').read_text()

    def test_the_helper_is_compiled_signed_and_its_worker_module_copied(self):
        self.assertRegex(self.BUILD, r'swiftc[^\n]*\\\n(?:[^\n]*\\\n)*\s*"\$sources/image_prepare\.swift" -o "\$bundle/Contents/MacOS/ImagePrepare"')
        self.assertIn('"${sign[@]}" --force "$bundle/Contents/MacOS/ImagePrepare"', self.BUILD)
        listed = re.search(r'cp "\$sources"/\{(.*?)\}', self.BUILD, re.S).group(1)
        self.assertIn('image_rules.py', listed)
        self.assertIn('svg_clean.py', listed)
        self.assertLess(self.BUILD.index('image_prepare.swift'), self.BUILD.index('"${sign[@]}" --force "$bundle/Contents/MacOS/ImagePrepare"'))

    def test_the_helper_finds_itself_beside_the_resources_folder(self):
        with mock.patch.dict('os.environ', {}, clear=False):
            import os
            os.environ.pop('MEEDYA_IMAGE_PREPARE', None)
            self.assertTrue(rules.helper_path().endswith('/MacOS/ImagePrepare'))


if __name__ == '__main__':
    unittest.main()
