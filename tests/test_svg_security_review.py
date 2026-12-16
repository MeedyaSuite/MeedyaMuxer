# SVG security review fixes: xml:id, one work budget, total picture pixels, slow text, text joined after removal, refused parts.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated SVGs only. Every test here failed on the cleaner and launcher as they were before the fixes (measured against
a scratch copy of the old source) and passes now. Nothing is drawn except by the ImagePrepare helper built from
src/apple/image_prepare.swift into a scratch folder; no app is launched."""
# base64 encodes the generated PNG into a data: address.
import base64
# os is used to patch the environment variable that names the helper program.
import os
# Path: object-style file paths that work from any current folder.
from pathlib import Path
# stat provides the "owner may execute" permission bit for the fake helper script.
import stat
# struct.pack builds the binary fields of a PNG file.
import struct
# sys: edits the import search path and names the running Python for the fake helper.
import sys
# tempfile: scratch folders.
import tempfile
# time measures how long cleaning takes and lets the fake helper sleep.
import time
# unittest: the standard test framework.
import unittest
# mock replaces module values and environment variables for the length of a test.
from unittest import mock
# zlib compresses PNG image data and computes the CRC-32 each PNG chunk carries.
import zlib

# Put src/ on the import path so the worker modules load without installing anything.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Put tests/ on the path for the shared picture fixtures.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# The picture rules module: PictureRefused, DAMAGED, limits and the helper launcher (_call).
import image_rules as rules
# Test fixtures: swiftc path and a function that builds the Swift helper.
import picture_fixtures as fx
# The module under test: the SVG cleaner.
import svg_clean

# The two XML namespace declarations every generated SVG carries (SVG itself, and xlink for href links).
NS = 'xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"'
# Class decorator that skips a test class when the Swift compiler is missing.
HELPER = unittest.skipUnless(fx.SWIFTC, 'the Swift compiler is needed')


# Build a small SVG document as bytes. Inputs: the inner markup and the attributes of the svg element (default
# 100 by 80). The namespace declarations are added so the file is a valid SVG.
def svg(body, attributes='width="100" height="80"'):
    # Wrap the markup in an svg element and encode it as UTF-8 bytes, which is what the cleaner takes.
    return f'<svg {NS} {attributes}>{body}</svg>'.encode()


def grey_png(side):
    """A real PNG of `side` x `side` grey pixels (a few kilobytes: every row is the same)."""
    # Build one PNG chunk: 4-byte big-endian length, 4-byte type, data, then a CRC-32 of type plus data.
    def chunk(kind, data):
        # & 0xffffffff keeps the checksum an unsigned 32-bit number on every Python version.
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data) & 0xffffffff)
    # One scanline: filter byte 0 (no filter) followed by `side` zero bytes (black-to-grey, 8-bit greyscale).
    row = b'\0' + bytes(side)
    # A streaming zlib compressor at the highest level, so repeated rows shrink to almost nothing.
    squeezed = zlib.compressobj(9)
    # Feed the same row `side` times, then flush the final bytes.
    body = b''.join(squeezed.compress(row) for _ in range(side)) + squeezed.flush()
    # PNG signature, then IHDR (width, height, bit depth 8, colour type 0 = greyscale, no interlace), IDAT, IEND.
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', side, side, 8, 0, 0, 0, 0))
            + chunk(b'IDAT', body) + chunk(b'IEND', b''))


# Protects the fixes made after a security review of the SVG cleaner: xml:* attributes, one shared work budget for all
# reference kinds, a total pixel cap for embedded pictures, fast handling of text built to be slow, text re-checked after
# parts are removed, refused (not silently dropped) parts, and plain refusals for odd encodings and sizes. A failure
# means a past weakness is open again, or a normal file is refused.
class Refusals(unittest.TestCase):
    # Assert that the cleaner refuses the document, that the message ends with "Nothing was changed." and that it
    # contains every given word. Returns the message text.
    def refused(self, data, *words):
        # The cleaner must raise PictureRefused.
        with self.assertRaises(rules.PictureRefused) as caught:
            # Run the cleaner; it is expected to raise.
            svg_clean.clean_bytes(data)
        # The message text.
        text = str(caught.exception)
        # Every refusal tells the person their file was left alone.
        self.assertTrue(text.endswith('Nothing was changed.'), text)
        # Each expected word must be named in the message.
        for word in words:
            # Each word is checked separately so a failure shows which word is missing.
            self.assertIn(word, text)
        # Hand back the text.
        return text

    # ---- 1. xml:id, xml:href, xml:base
    # Scenario: xml:id, xml:base and xml:href attributes next to the safe xml:space and xml:lang. Failure: an xml:*
    # attribute that names an id or an address survives; or the two harmless ones are lost.
    def test_only_xml_space_and_xml_lang_are_kept(self):
        # A group and shapes carrying all five xml: attributes, including an outside address in xml:href.
        data = svg('<g xml:id="a" xml:base="http://x/" xml:space="preserve" xml:lang="en">'
                   '<rect xml:id="b" width="5" height="5"/><image xml:href="http://x/y.png" width="5" height="5"/></g>')
        # Clean it.
        cleaned, _ = svg_clean.clean_bytes(data)
        # None of the id, href or base attributes remain...
        self.assertNotIn(b'xml:id', cleaned)
        # No xml:href may remain.
        self.assertNotIn(b'xml:href', cleaned)
        # No xml:base may remain.
        self.assertNotIn(b'xml:base', cleaned)
        # ...nor the outside address.
        self.assertNotIn(b'http://x', cleaned)
        # The two harmless attributes are kept.
        self.assertIn(b'xml:space="preserve"', cleaned)
        # xml:lang is harmless and stays.
        self.assertIn(b'xml:lang="en"', cleaned)

    # Scenario: a copy-bomb of use elements whose parts are named with xml:id instead of id. Failure: the xml:id names
    # are honoured by the renderer but not counted by the cleaner, so the bomb reaches the renderer.
    def test_a_nest_of_repeated_parts_named_with_xml_id_does_not_reach_the_renderer(self):
        # The innermost part.
        parts = ['<path xml:id="x0" d="M0 0L9 9"/>']
        # Seven more levels, each repeating the previous part ten times.
        for level in range(1, 8):
            # Each level wraps ten references to the level below, so the expansion grows tenfold per level.
            parts.append(f'<g xml:id="x{level}">' + f'<use href="#x{level - 1}"/>' * 10 + '</g>')
        # Clean; it may refuse or pass, but the xml:id names must be gone either way.
        cleaned, _ = svg_clean.clean_bytes(svg('<defs>' + ''.join(parts) + '</defs><use href="#x7"/>'))
        # With the names removed the references point nowhere, so nothing can expand.
        self.assertNotIn(b'xml:id', cleaned)

    # ---- 1. one work budget for use, mask, pattern, clip path, marker, filter and feImage together
    # Scenario: six levels of masks, each applying the one below to ten rectangles. Failure: a nest of masks is
    # allowed to cost millions of drawing steps.
    def test_a_mask_of_masks_is_refused(self):
        # The innermost mask.
        parts = ['<mask id="m0"><rect width="9" height="9" fill="white"/></mask>']
        # Five more levels.
        for level in range(1, 6):
            # Each mask uses ten rectangles that all refer to the mask below, so the work multiplies per level.
            parts.append(f'<mask id="m{level}">' + f'<rect width="9" height="9" fill="white" mask="url(#m{level - 1})"/>' * 10
                         + '</mask>')
        # Use the top mask once; the message says the picture is "too complicated".
        self.refused(svg('<defs>' + ''.join(parts) + '</defs><rect width="9" height="9" mask="url(#m5)"/>'), 'too complicated')

    # Scenario: the same bomb built from patterns used as fills. Failure: the budget counts masks but not patterns.
    def test_a_pattern_of_patterns_is_refused(self):
        # The innermost pattern.
        parts = ['<pattern id="p0" width="9" height="9"><rect width="9" height="9"/></pattern>']
        # Five more levels.
        for level in range(1, 6):
            # Each pattern fills ten rectangles from the pattern below, so the work multiplies per level.
            parts.append(f'<pattern id="p{level}" width="9" height="9">'
                         + f'<rect width="9" height="9" fill="url(#p{level - 1})"/>' * 10 + '</pattern>')
        # Fill one rectangle with the top pattern.
        self.refused(svg('<defs>' + ''.join(parts) + '</defs><rect width="9" height="9" fill="url(#p5)"/>'), 'too complicated')

    # Scenario: use elements and patterns alternate in a chain, twenty copies per level. Failure: each kind is counted
    # separately, so neither reaches the limit alone although together they multiply to 20 x 20 x 20 x 20.
    def test_use_mask_and_pattern_count_together(self):
        """Chained, `use` and mask references alternate, so neither kind alone ever reaches 10,000 (the old count followed
        `use` only); together they are 20 x 20 x 20 x 20."""
        # The innermost group.
        parts = ['<g id="g0"><rect width="9" height="9"/></g>']
        # Four levels above it.
        for level in range(1, 5):
            # The name of the level below.
            below = f'g{level - 1}'
            # Twenty copies: use elements on odd levels, rectangles filled with the pattern below on even levels.
            inside = (f'<use href="#{below}"/>' if level % 2 else f'<rect width="9" height="9" fill="url(#{below})"/>') * 20
            # Even levels are patterns; odd levels are plain groups.
            parts.append(f'<pattern id="g{level}" width="9" height="9">{inside}</pattern>' if level % 2 == 0
                         else f'<g id="g{level}">{inside}</g>')
        # Use the top level once.
        self.refused(svg('<defs>' + ''.join(parts) + '</defs><use href="#g4"/>'), 'too complicated')

    # Scenario: one small mask, one small pattern, one use. Failure: the work budget is so tight that ordinary files
    # are refused.
    def test_a_ordinary_small_use_of_a_mask_and_a_pattern_is_still_cleaned(self):
        # A mask, a pattern, a rectangle using both, and a use of the mask element.
        data = svg('<defs><mask id="m"><rect width="9" height="9" fill="white"/></mask>'
                   '<pattern id="p" width="3" height="3"><rect width="1" height="1"/></pattern></defs>'
                   '<rect width="9" height="9" mask="url(#m)" fill="url(#p)"/><use href="#m"/>')
        # Clean it.
        cleaned, _ = svg_clean.clean_bytes(data)
        # The mask reference is kept.
        self.assertIn(b'mask="url(#m)"', cleaned)

    # ---- 2. total pixels of embedded pictures
    # Scenario: one 4000x4000 PNG (16 million pixels) against six of them in one SVG. Failure: only each picture is
    # checked, so many pictures together exhaust memory.
    def test_embedded_pictures_are_capped_together_in_pixels(self):
        # The PNG as a data: address.
        picture = 'data:image/png;base64,' + base64.b64encode(grey_png(4000)).decode()
        # An SVG with one copy.
        one = svg(f'<image xlink:href="{picture}" width="9" height="9"/>')
        svg_clean.clean_bytes(one)   # a single 16 million pixel picture is fine
        # An SVG with six copies, 96 million pixels in all.
        many = svg(''.join(f'<image xlink:href="{picture}" width="9" height="9"/>' for _ in range(6)))
        # Refused, naming the total in "million pixels".
        self.refused(many, 'million pixels')

    # ---- 3. slow text
    # Build an SVG with the given CSS in a style element and one rectangle.
    def style(self, css):
        # Wrap the CSS in a style element beside one small rectangle.
        return svg(f'<style>{css}</style><rect width="5" height="5"/>')

    # Clean a document (a refusal is fine) and fail if it took longer than `limit` seconds, because a pattern that
    # makes a text scan slow can freeze the app. time.monotonic is a clock that never jumps backwards.
    def timed(self, data, limit=5.0):
        # Start time.
        started = time.monotonic()
        # Run the cleaner.
        try:
            # Run the cleaner; only the time it takes matters.
            svg_clean.clean_bytes(data)
        # Refusal is an acceptable outcome; only the time matters here.
        except rules.PictureRefused:
            # Ignore the refusal.
            pass
        # Seconds spent.
        taken = time.monotonic() - started
        # Must be under the limit; the time is in the failure message.
        self.assertLess(taken, limit, f'took {taken:.1f} s')

    # Scenario: forty thousand unclosed "url(" openers. Failure: a quadratic scan makes the cleaner run very long.
    def test_a_long_run_of_open_url_is_quick(self):
        self.timed(self.style('url(' * 40_000))      # 160 KB took 55 s before

    # Scenario: three hundred thousand unclosed 'url("' openers. Failure: the quoted form has a slow path.
    def test_a_long_run_of_open_quoted_url_is_quick(self):
        # Time the cleaner on the long run of unclosed quoted url( openers.
        self.timed(self.style('url("' * 300_000))

    # Scenario: 140 thousand empty @keyframes rules, limit 1 second. Failure: removing them one at a time is slow.
    def test_a_long_run_of_keyframes_is_quick(self):
        self.timed(self.style('@keyframes a{}' * 140_000), 1.0)   # under the value limit; the quadratic version took several seconds

    # Scenario: 990 thousand "/*" comment openers with no closer, limit 1 second. Failure: hunting for the comment
    # end from each opener is slow.
    def test_a_long_run_of_comment_openers_is_quick(self):
        # Time the cleaner on the long run of comment openers, with a limit of one second.
        self.timed(self.style('/*' * 990_000), 1.0)

    # Scenario: a 2.5 million character CSS value. Failure: the cleaner tries to process it, or the refusal is not
    # plain ("too long").
    def test_a_value_that_is_far_too_long_is_refused_plainly(self):
        # The 2.5 million character value must be refused with the word 'too long'.
        self.refused(self.style('a' * 2_500_000), 'too long')

    # Scenario: a drawing with 3000 rectangles in 40 nested groups, and the time limit set to a negative number so it
    # has already passed. Failure: the cleaner has no overall time limit and could run for ever.
    def test_the_cleaner_gives_up_after_its_time_limit(self):
        # 40 groups deep with 3000 shapes at the bottom.
        many = svg('<g>' * 40 + '<rect width="1" height="1"/>' * 3000 + '</g>' * 40)
        # Set the module's time limit (seconds) to -1 for this block only.
        with mock.patch.object(svg_clean, 'CLEAN_SECONDS', -1.0):
            # It must refuse with "takes too long".
            self.refused(many, 'takes too long')

    # ---- 4. text joined by a removal is checked again
    # Scenario: CSS that only spells a dangerous word (url(, @import, file: address) once an @keyframes block in the
    # middle is taken out. Failure: the cleaner removes the block and leaves the now-joined dangerous text unchecked.
    def test_text_joined_by_taking_out_keyframes_is_checked_again(self):
        # Three disguised forms, one with a vendor-prefixed keyframes block.
        for css in ('rect{fill:u@keyframes k{}rl(http://x.example/a.png)}',
                    '@imp@keyframes k{}ort "http://x.example/a.css";',
                    'rect{fill:u@-webkit-keyframes k{a{b:c}}rl(file:///etc/hosts)}'):
            # Report each separately.
            with self.subTest(css):
                # Must be refused.
                self.refused(self.style(css))

    # Scenario: the same trick using an animation declaration removed from the middle of "import". Failure: removal
    # of animation properties joins text that is not re-checked.
    def test_text_joined_by_taking_out_animation_is_checked_again(self):
        # The joined text must be refused, not cleaned and kept.
        self.refused(self.style('@animation:x;import "http://x.example/a.css";'))

    # Scenario: "@key@keyframes a{}frames k{}", which becomes "@keyframes k{}" after one removal. Failure: a second
    # keyframes block survives the cleaning.
    def test_keyframes_built_from_pieces_are_refused_not_left_in(self):
        # The piece-built keyframes block must be refused.
        self.refused(self.style('@key@keyframes a{}frames k{}'))

    # Scenario: an ordinary keyframes rule next to a normal rule. Failure: the extra checks refuse normal animations
    # instead of cleaning them, or remove the unrelated rule.
    def test_ordinary_keyframes_are_still_removed(self):
        # Clean it.
        cleaned, notes = svg_clean.clean_bytes(self.style('@keyframes a{0%{fill:red}100%{fill:blue}} rect{fill:green}'))
        # The keyframes rule is gone.
        self.assertNotIn(b'keyframes', cleaned)
        # The ordinary rule stays.
        self.assertIn(b'fill:green', cleaned)
        # Exactly one note is given.
        self.assertEqual(len(notes), 1)

    # Scenario: CSS image-set() with a plain quoted web address. Failure: the web address is missed because it has no
    # url() wrapper.
    def test_css_picture_functions_with_a_plain_address_are_refused(self):
        # The plain quoted web address in image-set must be refused.
        self.refused(self.style('svg{background-image:image-set("http://x.example/a.png" 1x)}'))

    # Scenario: old SVG elements that name another file (tref, cursor, font-face-uri, color-profile) or hold script
    # (handler). Failure: they are quietly dropped, so a renderer that does support them is not protected, or the person
    # is not told.
    def test_parts_that_name_another_file_are_refused_not_dropped(self):
        # One snippet per element.
        for body in ('<tref xlink:href="#t"/>', '<cursor xlink:href="http://x.example/c.png"/>',
                     '<font-face><font-face-src><font-face-uri xlink:href="http://x.example/f"/></font-face-src></font-face>',
                     '<color-profile xlink:href="http://x.example/p.icc"/>', '<handler type="x">y</handler>'):
            # Report each separately.
            with self.subTest(body):
                # Must be refused.
                self.refused(svg(body))

    # Scenario: a DOCTYPE with SYSTEM or PUBLIC pointing at an unknown outside DTD file. Failure: an outside DTD
    # reference is accepted.
    def test_a_doctype_that_only_names_an_outside_file_is_refused(self):
        # SYSTEM form.
        outside = (b'<?xml version="1.0"?><!DOCTYPE svg SYSTEM "http://x.example/a.dtd">'
                   b'<svg xmlns="http://www.w3.org/2000/svg" width="5" height="5"/>')
        # Refused.
        self.refused(outside)
        # PUBLIC form with a made-up identifier.
        public = outside.replace(b'SYSTEM', b'PUBLIC "-//X//EN"')
        # Refused.
        self.refused(public)

    # Scenario: the exact standard W3C SVG 1.1 DOCTYPE. Failure: the common genuine header is refused or kept.
    def test_the_standard_w3c_svg_doctype_is_cleaned_and_dropped(self):
        # The standard header.
        standard = (b'<?xml version="1.0"?><!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN" '
                    b'"http://www.w3.org/Graphics/SVG/1.1/DTD/svg11.dtd">'
                    b'<svg xmlns="http://www.w3.org/2000/svg" width="5" height="5"/>')
        # Clean it.
        cleaned, _ = svg_clean.clean_bytes(standard)
        # The DOCTYPE is dropped.
        self.assertNotIn(b'DOCTYPE', cleaned)

    # ---- smaller: encodings and sizes
    # Scenario: XML that declares an encoding the XML reader (expat) cannot read. Failure: the cleaner crashes or
    # gives an odd message, instead of the plain "damaged" refusal; the check is made for bytes and for files.
    def test_an_encoding_expat_cannot_read_gives_the_plain_refusal(self):
        # One real but unsupported encoding and one that does not exist.
        for label in ('UTF-7', 'x-no-such-encoding'):
            # Report each separately.
            with self.subTest(label):
                # A tiny SVG declaring that encoding.
                data = f'<?xml version="1.0" encoding="{label}"?><svg xmlns="http://www.w3.org/2000/svg"/>'.encode()
                # Cleaning bytes must refuse.
                with self.assertRaises(rules.PictureRefused) as caught:
                    # Cleaning the bytes must raise PictureRefused.
                    svg_clean.clean_bytes(data)
                # With the standard "damaged" wording.
                self.assertEqual(str(caught.exception), rules.DAMAGED)
                # Scratch folder for the file route.
                with tempfile.TemporaryDirectory() as folder:
                    # Save the same bytes as a file.
                    path = Path(folder) / 'a.svg'
                    # Write the bytes to disk.
                    path.write_bytes(data)
                    # Cleaning the file must refuse too.
                    with self.assertRaises(rules.PictureRefused):
                        # Cleaning the file must raise too.
                        svg_clean.clean_file(path, Path(folder) / 'out')

    # Scenario: sizes written as astronomically large or small numbers. Failure: they pass through and later cause an
    # overflow or a huge drawing instead of a plain refusal.
    def test_absurd_sizes_are_refused_plainly(self):
        # Five bad size or view box declarations.
        for attributes in ('width="1e38" height="10"', 'width="1e308" height="1e308"', 'width="10" height="5e9"',
                           'width="10" height="10" viewBox="0 0 1e30 1e30"', 'width="10" height="10" viewBox="0 0 1e-300 1e-300"'):
            # Report each separately.
            with self.subTest(attributes):
                # Must be refused.
                self.refused(svg('<rect width="1" height="1"/>', attributes))

    # Scenario: a normal size and view box. Failure: the size checks reject or rewrite a normal file.
    def test_an_ordinary_size_and_view_box_are_kept(self):
        # Clean a 640x480 drawing with a 64x48 view box.
        cleaned, _ = svg_clean.clean_bytes(svg('<rect width="1" height="1"/>', 'width="640" height="480" viewBox="0 0 64 48"'))
        # The view box is unchanged.
        self.assertIn(b'viewBox="0 0 64 48"', cleaned)


# Protects the launcher that starts the Swift drawing helper: it must stop the helper from outside when it uses too
# much memory, give SVG drawing a shorter time limit than other helper jobs, and pass the memory ceiling in the
# request. Fake helper scripts stand in for the real one. A failure means a runaway helper could take over the machine.
class Launcher(unittest.TestCase):
    """The helper is held to a memory ceiling and a time limit, by itself and from outside."""

    # Install a fake helper: write a small Python script that reads the JSON request from standard input, then runs
    # `body`; and point MEEDYA_IMAGE_PREPARE (the variable that names the helper program) at it for this test.
    def fake(self, body):
        # Scratch folder, deleted when the test ends.
        folder = tempfile.TemporaryDirectory()
        # Register that cleanup.
        self.addCleanup(folder.cleanup)
        # Path of the script.
        path = Path(folder.name) / 'fake-helper'
        # A shebang line naming this Python, the imports, the request reading, then the test's own lines.
        path.write_text(f'#!{sys.executable}\nimport sys, time, json\nrequest = json.loads(sys.stdin.read())\n{body}\n')
        # Add the owner-execute permission so it can be started as a program.
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
        # Set the environment variable (patch.dict restores the old environment when stopped).
        patcher = mock.patch.dict(os.environ, {'MEEDYA_IMAGE_PREPARE': str(path)})
        # Start the patch.
        patcher.start()
        # Stop it when the test ends.
        self.addCleanup(patcher.stop)

    # Scenario: the fake helper fills 700 MB then sleeps, with the ceiling set to 100 MB. Failure: the launcher does
    # not stop it, so it keeps its memory for the whole sleep, or the person gets no "more memory" explanation.
    def test_a_helper_that_grows_past_the_ceiling_is_stopped_from_outside(self):
        # Allocate 700 MB and write one byte in every 4096-byte page so the memory is really used, then sleep 30 s.
        self.fake('big = bytearray(700 * 1024 * 1024)\nfor at in range(0, len(big), 4096):\n    big[at] = 1\ntime.sleep(30)')
        # Start time.
        started = time.monotonic()
        # Lower the ceiling to 100 MB for this block.
        with mock.patch.object(rules, 'HELPER_MEMORY_MB', 100):
            # The launcher must raise a refusal.
            with self.assertRaises(rules.PictureRefused) as caught:
                # Call the launcher with a path that need not exist; the memory limit trips first.
                rules._call({'command': 'inspect', 'path': '/nonexistent'})
        # The message mentions memory.
        self.assertIn('more memory', str(caught.exception))
        # And it took well under the 30 s sleep, so the helper was killed early.
        self.assertLess(time.monotonic() - started, 15)

    # Scenario: the fake helper sleeps 30 s while the SVG time limit is 1 s. Failure: SVG drawing has no separate
    # shorter limit, or the limits are the wrong way round (SVG limit 60 s or longer).
    def test_an_svg_drawing_has_a_shorter_time_limit(self):
        # A helper that only sleeps.
        self.fake('time.sleep(30)')
        # Start time.
        started = time.monotonic()
        # Set the SVG time limit to 1 s for this block.
        with mock.patch.object(rules, 'SVG_TIMEOUT', 1):
            # The launcher must give up with a refusal.
            with self.assertRaises(rules.PictureRefused) as caught:
                # Call the launcher; the one-second limit trips.
                rules._call({'command': 'svg', 'path': '/nonexistent'})
        # The message says it took too long.
        self.assertIn('too long', str(caught.exception))
        # It gave up in under 10 s.
        self.assertLess(time.monotonic() - started, 10)
        # The general limit is 60 s...
        self.assertEqual(rules.TIMEOUT, 60)
        # ...and the SVG limit is shorter.
        self.assertLess(rules.SVG_TIMEOUT, rules.TIMEOUT)

    # Scenario: the fake helper echoes back the memory limit it was sent. Failure: the ceiling is not passed to the
    # helper, so the helper cannot limit itself, or the SVG ceiling is not lower than the general one.
    def test_the_request_carries_the_ceiling(self):
        # Print the request's memoryMB value as JSON, which the launcher reads as the reply.
        self.fake('print(json.dumps({"memory": request.get("memoryMB")}))')
        # A non-SVG request gets the general ceiling.
        self.assertEqual(rules._call({'command': 'inspect', 'path': 'x'}), {'memory': rules.HELPER_MEMORY_MB})
        # An SVG request gets the SVG ceiling.
        self.assertEqual(rules._call({'command': 'svg', 'path': 'x'}), {'memory': rules.SVG_MEMORY_MB})
        # The SVG ceiling is the lower of the two.
        self.assertLess(rules.SVG_MEMORY_MB, rules.HELPER_MEMORY_MB)


# Protects the real Swift helper's own behaviour for SVG: it must refuse absurd sizes plainly instead of crashing, end
# itself above its memory ceiling, and still draw normal files. Skipped without swiftc. A failure means the helper
# crashes on hostile input or ignores its limit.
@HELPER
class Helper(unittest.TestCase):
    # Build the helper once and make a scratch folder.
    @classmethod
    def setUpClass(cls):
        # Compile the helper program.
        fx.helper()
        # Scratch folder object that cleans itself up.
        folder = tempfile.TemporaryDirectory()
        # Remove it when the class finishes.
        cls.addClassCleanup(folder.cleanup)
        # Path of the scratch folder.
        cls.root = Path(folder.name)

    # Ask the real helper to draw the given SVG bytes into a JPEG (at most `side` pixels on the longest side).
    # Returns the helper's reply dictionary.
    def draw(self, name, data, side=256):
        # Save the SVG.
        path = self.root / name
        # Write the SVG to disk for the helper.
        path.write_bytes(data)
        # Send an svg command with a 2 MB output limit.
        return rules._call({'command': 'svg', 'path': str(path), 'maxSide': side, 'format': 'jpeg',
                            'out': str(self.root / (name + '.jpg')), 'maxBytes': 2_000_000})

    # Scenario: huge or tiny sizes sent straight to the helper, skipping the cleaner. Failure: the helper crashes (which
    # shows as the generic "damaged" message) instead of refusing plainly.
    def test_absurd_sizes_given_straight_to_the_helper_are_refused_not_crashed(self):
        # Four extreme size declarations.
        for attributes in ('width="1e38" height="1e38"', 'width="1e308" height="10"', 'width="10" height="10" viewBox="0 0 1e38 1e38"',
                           'width="10" height="10" viewBox="0 0 1e-308 1e-308"'):
            # Report each separately.
            with self.subTest(attributes):
                # A plain refusal or a successful drawing are both fine; the generic "damaged" text is not.
                try:
                    # Try drawing an SVG with this attribute set.
                    self.draw('size.svg', svg('<rect width="5" height="5"/>', attributes))
                # A plain refusal is allowed.
                except rules.PictureRefused as caught:
                    # But it must not be the generic damaged text.
                    self.assertNotEqual(str(caught), rules.DAMAGED, 'the helper crashed instead of refusing plainly')

    # Scenario: ask for a 5000x5000 drawing with the helper's own memory limit set to 60 MB, calling the helper
    # directly. Failure: the helper does not stop itself, so only the outside limit protects the machine. Exit code 2
    # is the helper's "too much memory" code.
    def test_the_helper_ends_itself_above_its_memory_ceiling(self):
        # A 5000x5000 red square.
        data = svg('<rect width="5" height="5" fill="red"/>', 'width="5000" height="5000"')
        # Save it.
        path = self.root / 'big.svg'
        # Write the large SVG to disk.
        path.write_bytes(data)
        # The request, with a 60 MB ceiling.
        request = {'command': 'svg', 'path': str(path), 'maxSide': 5000, 'format': 'jpeg', 'out': str(self.root / 'big.jpg'),
                   'maxBytes': 8_000_000, 'memoryMB': 60}
        # json encodes the request; subprocess runs the helper directly, bypassing the launcher.
        import json
        # subprocess runs the helper program.
        import subprocess
        # Run the helper with the request on standard input; allow 2 minutes.
        done = subprocess.run([str(fx.helper())], input=json.dumps(request).encode(), capture_output=True, timeout=120)
        # Exit code 2 means "stopped for memory".
        self.assertEqual(done.returncode, 2)
        # And it said so on standard output.
        self.assertIn(b'more memory', done.stdout)

    # Scenario: a small red rectangle with the normal ceiling. Failure: the memory limit also breaks normal drawing.
    def test_a_normal_drawing_still_works_under_the_ceiling(self):
        # Draw it.
        reply = self.draw('ok.svg', svg('<rect width="50" height="40" fill="red"/>'))
        # The reply reports a non-empty output (the comparison to True is how the original test is written).
        self.assertEqual(reply['bytes'] > 0, True)


# Run the tests when this file is started directly.
if __name__ == '__main__':
    # Hand over to unittest's runner.
    unittest.main()
