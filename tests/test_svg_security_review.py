# SVG security review fixes: xml:id, one work budget, total picture pixels, slow text, text joined after removal, refused parts.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated SVGs only. Every test here failed on the cleaner and launcher as they were before the fixes (measured against
a scratch copy of the old source) and passes now. Nothing is drawn except by the ImagePrepare helper built from
src/image_prepare.swift into a scratch folder; no app is launched."""
import base64
import os
from pathlib import Path
import stat
import struct
import sys
import tempfile
import time
import unittest
from unittest import mock
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import image_rules as rules
import picture_fixtures as fx
import svg_clean

NS = 'xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"'
HELPER = unittest.skipUnless(fx.SWIFTC, 'the Swift compiler is needed')


def svg(body, attributes='width="100" height="80"'):
    return f'<svg {NS} {attributes}>{body}</svg>'.encode()


def grey_png(side):
    """A real PNG of `side` x `side` grey pixels (a few kilobytes: every row is the same)."""
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data) & 0xffffffff)
    row = b'\0' + bytes(side)
    squeezed = zlib.compressobj(9)
    body = b''.join(squeezed.compress(row) for _ in range(side)) + squeezed.flush()
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', side, side, 8, 0, 0, 0, 0))
            + chunk(b'IDAT', body) + chunk(b'IEND', b''))


class Refusals(unittest.TestCase):
    def refused(self, data, *words):
        with self.assertRaises(rules.PictureRefused) as caught:
            svg_clean.clean_bytes(data)
        text = str(caught.exception)
        self.assertTrue(text.endswith('Nothing was changed.'), text)
        for word in words:
            self.assertIn(word, text)
        return text

    # ---- 1. xml:id, xml:href, xml:base
    def test_only_xml_space_and_xml_lang_are_kept(self):
        data = svg('<g xml:id="a" xml:base="http://x/" xml:space="preserve" xml:lang="en">'
                   '<rect xml:id="b" width="5" height="5"/><image xml:href="http://x/y.png" width="5" height="5"/></g>')
        cleaned, _ = svg_clean.clean_bytes(data)
        self.assertNotIn(b'xml:id', cleaned)
        self.assertNotIn(b'xml:href', cleaned)
        self.assertNotIn(b'xml:base', cleaned)
        self.assertNotIn(b'http://x', cleaned)
        self.assertIn(b'xml:space="preserve"', cleaned)
        self.assertIn(b'xml:lang="en"', cleaned)

    def test_a_nest_of_repeated_parts_named_with_xml_id_does_not_reach_the_renderer(self):
        parts = ['<path xml:id="x0" d="M0 0L9 9"/>']
        for level in range(1, 8):
            parts.append(f'<g xml:id="x{level}">' + f'<use href="#x{level - 1}"/>' * 10 + '</g>')
        cleaned, _ = svg_clean.clean_bytes(svg('<defs>' + ''.join(parts) + '</defs><use href="#x7"/>'))
        self.assertNotIn(b'xml:id', cleaned)

    # ---- 1. one work budget for use, mask, pattern, clip path, marker, filter and feImage together
    def test_a_mask_of_masks_is_refused(self):
        parts = ['<mask id="m0"><rect width="9" height="9" fill="white"/></mask>']
        for level in range(1, 6):
            parts.append(f'<mask id="m{level}">' + f'<rect width="9" height="9" fill="white" mask="url(#m{level - 1})"/>' * 10
                         + '</mask>')
        self.refused(svg('<defs>' + ''.join(parts) + '</defs><rect width="9" height="9" mask="url(#m5)"/>'), 'too complicated')

    def test_a_pattern_of_patterns_is_refused(self):
        parts = ['<pattern id="p0" width="9" height="9"><rect width="9" height="9"/></pattern>']
        for level in range(1, 6):
            parts.append(f'<pattern id="p{level}" width="9" height="9">'
                         + f'<rect width="9" height="9" fill="url(#p{level - 1})"/>' * 10 + '</pattern>')
        self.refused(svg('<defs>' + ''.join(parts) + '</defs><rect width="9" height="9" fill="url(#p5)"/>'), 'too complicated')

    def test_use_mask_and_pattern_count_together(self):
        """Chained, `use` and mask references alternate, so neither kind alone ever reaches 10,000 (the old count followed
        `use` only); together they are 20 x 20 x 20 x 20."""
        parts = ['<g id="g0"><rect width="9" height="9"/></g>']
        for level in range(1, 5):
            below = f'g{level - 1}'
            inside = (f'<use href="#{below}"/>' if level % 2 else f'<rect width="9" height="9" fill="url(#{below})"/>') * 20
            parts.append(f'<pattern id="g{level}" width="9" height="9">{inside}</pattern>' if level % 2 == 0
                         else f'<g id="g{level}">{inside}</g>')
        self.refused(svg('<defs>' + ''.join(parts) + '</defs><use href="#g4"/>'), 'too complicated')

    def test_a_ordinary_small_use_of_a_mask_and_a_pattern_is_still_cleaned(self):
        data = svg('<defs><mask id="m"><rect width="9" height="9" fill="white"/></mask>'
                   '<pattern id="p" width="3" height="3"><rect width="1" height="1"/></pattern></defs>'
                   '<rect width="9" height="9" mask="url(#m)" fill="url(#p)"/><use href="#m"/>')
        cleaned, _ = svg_clean.clean_bytes(data)
        self.assertIn(b'mask="url(#m)"', cleaned)

    # ---- 2. total pixels of embedded pictures
    def test_embedded_pictures_are_capped_together_in_pixels(self):
        picture = 'data:image/png;base64,' + base64.b64encode(grey_png(4000)).decode()
        one = svg(f'<image xlink:href="{picture}" width="9" height="9"/>')
        svg_clean.clean_bytes(one)   # a single 16 million pixel picture is fine
        many = svg(''.join(f'<image xlink:href="{picture}" width="9" height="9"/>' for _ in range(6)))
        self.refused(many, 'million pixels')

    # ---- 3. slow text
    def style(self, css):
        return svg(f'<style>{css}</style><rect width="5" height="5"/>')

    def timed(self, data, limit=5.0):
        started = time.monotonic()
        try:
            svg_clean.clean_bytes(data)
        except rules.PictureRefused:
            pass
        taken = time.monotonic() - started
        self.assertLess(taken, limit, f'took {taken:.1f} s')

    def test_a_long_run_of_open_url_is_quick(self):
        self.timed(self.style('url(' * 40_000))      # 160 KB took 55 s before

    def test_a_long_run_of_open_quoted_url_is_quick(self):
        self.timed(self.style('url("' * 300_000))

    def test_a_long_run_of_keyframes_is_quick(self):
        self.timed(self.style('@keyframes a{}' * 140_000), 1.0)   # under the value limit; the quadratic version took several seconds

    def test_a_long_run_of_comment_openers_is_quick(self):
        self.timed(self.style('/*' * 990_000), 1.0)

    def test_a_value_that_is_far_too_long_is_refused_plainly(self):
        self.refused(self.style('a' * 2_500_000), 'too long')

    def test_the_cleaner_gives_up_after_its_time_limit(self):
        many = svg('<g>' * 40 + '<rect width="1" height="1"/>' * 3000 + '</g>' * 40)
        with mock.patch.object(svg_clean, 'CLEAN_SECONDS', -1.0):
            self.refused(many, 'takes too long')

    # ---- 4. text joined by a removal is checked again
    def test_text_joined_by_taking_out_keyframes_is_checked_again(self):
        for css in ('rect{fill:u@keyframes k{}rl(http://x.example/a.png)}',
                    '@imp@keyframes k{}ort "http://x.example/a.css";',
                    'rect{fill:u@-webkit-keyframes k{a{b:c}}rl(file:///etc/hosts)}'):
            with self.subTest(css):
                self.refused(self.style(css))

    def test_text_joined_by_taking_out_animation_is_checked_again(self):
        self.refused(self.style('@animation:x;import "http://x.example/a.css";'))

    def test_keyframes_built_from_pieces_are_refused_not_left_in(self):
        self.refused(self.style('@key@keyframes a{}frames k{}'))

    def test_ordinary_keyframes_are_still_removed(self):
        cleaned, notes = svg_clean.clean_bytes(self.style('@keyframes a{0%{fill:red}100%{fill:blue}} rect{fill:green}'))
        self.assertNotIn(b'keyframes', cleaned)
        self.assertIn(b'fill:green', cleaned)
        self.assertEqual(len(notes), 1)

    def test_css_picture_functions_with_a_plain_address_are_refused(self):
        self.refused(self.style('svg{background-image:image-set("http://x.example/a.png" 1x)}'))

    def test_parts_that_name_another_file_are_refused_not_dropped(self):
        for body in ('<tref xlink:href="#t"/>', '<cursor xlink:href="http://x.example/c.png"/>',
                     '<font-face><font-face-src><font-face-uri xlink:href="http://x.example/f"/></font-face-src></font-face>',
                     '<color-profile xlink:href="http://x.example/p.icc"/>', '<handler type="x">y</handler>'):
            with self.subTest(body):
                self.refused(svg(body))

    def test_a_doctype_that_only_names_an_outside_file_is_refused(self):
        outside = (b'<?xml version="1.0"?><!DOCTYPE svg SYSTEM "http://x.example/a.dtd">'
                   b'<svg xmlns="http://www.w3.org/2000/svg" width="5" height="5"/>')
        self.refused(outside)
        public = outside.replace(b'SYSTEM', b'PUBLIC "-//X//EN"')
        self.refused(public)

    def test_the_standard_w3c_svg_doctype_is_cleaned_and_dropped(self):
        standard = (b'<?xml version="1.0"?><!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN" '
                    b'"http://www.w3.org/Graphics/SVG/1.1/DTD/svg11.dtd">'
                    b'<svg xmlns="http://www.w3.org/2000/svg" width="5" height="5"/>')
        cleaned, _ = svg_clean.clean_bytes(standard)
        self.assertNotIn(b'DOCTYPE', cleaned)

    # ---- smaller: encodings and sizes
    def test_an_encoding_expat_cannot_read_gives_the_plain_refusal(self):
        for label in ('UTF-7', 'x-no-such-encoding'):
            with self.subTest(label):
                data = f'<?xml version="1.0" encoding="{label}"?><svg xmlns="http://www.w3.org/2000/svg"/>'.encode()
                with self.assertRaises(rules.PictureRefused) as caught:
                    svg_clean.clean_bytes(data)
                self.assertEqual(str(caught.exception), rules.DAMAGED)
                with tempfile.TemporaryDirectory() as folder:
                    path = Path(folder) / 'a.svg'
                    path.write_bytes(data)
                    with self.assertRaises(rules.PictureRefused):
                        svg_clean.clean_file(path, Path(folder) / 'out')

    def test_absurd_sizes_are_refused_plainly(self):
        for attributes in ('width="1e38" height="10"', 'width="1e308" height="1e308"', 'width="10" height="5e9"',
                           'width="10" height="10" viewBox="0 0 1e30 1e30"', 'width="10" height="10" viewBox="0 0 1e-300 1e-300"'):
            with self.subTest(attributes):
                self.refused(svg('<rect width="1" height="1"/>', attributes))

    def test_an_ordinary_size_and_view_box_are_kept(self):
        cleaned, _ = svg_clean.clean_bytes(svg('<rect width="1" height="1"/>', 'width="640" height="480" viewBox="0 0 64 48"'))
        self.assertIn(b'viewBox="0 0 64 48"', cleaned)


class Launcher(unittest.TestCase):
    """The helper is held to a memory ceiling and a time limit, by itself and from outside."""

    def fake(self, body):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / 'fake-helper'
        path.write_text(f'#!{sys.executable}\nimport sys, time, json\nrequest = json.loads(sys.stdin.read())\n{body}\n')
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
        patcher = mock.patch.dict(os.environ, {'MEEDYA_IMAGE_PREPARE': str(path)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_helper_that_grows_past_the_ceiling_is_stopped_from_outside(self):
        self.fake('big = bytearray(700 * 1024 * 1024)\nfor at in range(0, len(big), 4096):\n    big[at] = 1\ntime.sleep(30)')
        started = time.monotonic()
        with mock.patch.object(rules, 'HELPER_MEMORY_MB', 100):
            with self.assertRaises(rules.PictureRefused) as caught:
                rules._call({'command': 'inspect', 'path': '/nonexistent'})
        self.assertIn('more memory', str(caught.exception))
        self.assertLess(time.monotonic() - started, 15)

    def test_an_svg_drawing_has_a_shorter_time_limit(self):
        self.fake('time.sleep(30)')
        started = time.monotonic()
        with mock.patch.object(rules, 'SVG_TIMEOUT', 1):
            with self.assertRaises(rules.PictureRefused) as caught:
                rules._call({'command': 'svg', 'path': '/nonexistent'})
        self.assertIn('too long', str(caught.exception))
        self.assertLess(time.monotonic() - started, 10)
        self.assertEqual(rules.TIMEOUT, 60)
        self.assertLess(rules.SVG_TIMEOUT, rules.TIMEOUT)

    def test_the_request_carries_the_ceiling(self):
        self.fake('print(json.dumps({"memory": request.get("memoryMB")}))')
        self.assertEqual(rules._call({'command': 'inspect', 'path': 'x'}), {'memory': rules.HELPER_MEMORY_MB})
        self.assertEqual(rules._call({'command': 'svg', 'path': 'x'}), {'memory': rules.SVG_MEMORY_MB})
        self.assertLess(rules.SVG_MEMORY_MB, rules.HELPER_MEMORY_MB)


@HELPER
class Helper(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fx.helper()
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)

    def draw(self, name, data, side=256):
        path = self.root / name
        path.write_bytes(data)
        return rules._call({'command': 'svg', 'path': str(path), 'maxSide': side, 'format': 'jpeg',
                            'out': str(self.root / (name + '.jpg')), 'maxBytes': 2_000_000})

    def test_absurd_sizes_given_straight_to_the_helper_are_refused_not_crashed(self):
        for attributes in ('width="1e38" height="1e38"', 'width="1e308" height="10"', 'width="10" height="10" viewBox="0 0 1e38 1e38"',
                           'width="10" height="10" viewBox="0 0 1e-308 1e-308"'):
            with self.subTest(attributes):
                try:
                    self.draw('size.svg', svg('<rect width="5" height="5"/>', attributes))
                except rules.PictureRefused as caught:
                    self.assertNotEqual(str(caught), rules.DAMAGED, 'the helper crashed instead of refusing plainly')

    def test_the_helper_ends_itself_above_its_memory_ceiling(self):
        data = svg('<rect width="5" height="5" fill="red"/>', 'width="5000" height="5000"')
        path = self.root / 'big.svg'
        path.write_bytes(data)
        request = {'command': 'svg', 'path': str(path), 'maxSide': 5000, 'format': 'jpeg', 'out': str(self.root / 'big.jpg'),
                   'maxBytes': 8_000_000, 'memoryMB': 60}
        import json
        import subprocess
        done = subprocess.run([str(fx.helper())], input=json.dumps(request).encode(), capture_output=True, timeout=120)
        self.assertEqual(done.returncode, 2)
        self.assertIn(b'more memory', done.stdout)

    def test_a_normal_drawing_still_works_under_the_ceiling(self):
        reply = self.draw('ok.svg', svg('<rect width="50" height="40" fill="red"/>'))
        self.assertEqual(reply['bytes'] > 0, True)


if __name__ == '__main__':
    unittest.main()
