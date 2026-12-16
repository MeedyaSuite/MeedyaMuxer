# SVG pictures: the cleaner refuses what reaches outside and removes animation; the renderer fetches nothing (IL3).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated SVGs only. A web server on 127.0.0.1 logs every request, so a test can say that NOTHING was fetched, either by
the cleaner (which never fetches) or by AppKit's renderer inside the helper (measured before; measured again here with the
dangerous documents handed to it WITHOUT cleaning)."""
# base64 encodes pictures into data: addresses and decodes nothing else here.
import base64
# http.server provides the local logging web server that proves nothing is fetched.
import http.server
# Path: object-style file paths that work from any current folder.
from pathlib import Path
# subprocess runs ImageMagick to measure the colour of rendered pictures.
import subprocess
# sys: edits the import search path.
import sys
# tempfile: scratch folders.
import tempfile
# threading runs the web server in the background.
import threading
# unittest: the standard test framework.
import unittest

# Put src/ on the import path so the worker modules load without installing anything.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Put tests/ on the path for the shared picture fixtures.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# The picture rules module: prepare() cleans and renders; PictureRefused is its refusal error.
import image_rules as rules
# Test fixtures: make small pictures, find ImageMagick and swiftc, build the helper.
import picture_fixtures as fx
# The module under test: the SVG cleaner.
import svg_clean

# The two XML namespace declarations every generated SVG carries (SVG itself, and xlink for href links).
NS = 'xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"'


# A web server request handler that records the path of every request and always answers 404. If any test sees a
# path in `seen`, something tried to fetch from the network, which the cleaner and renderer must never do.
class Logging(http.server.BaseHTTPRequestHandler):
    # Shared list of request paths received (class attribute, so tests can read and reset it).
    seen = []

    # Handle a GET request: note the path, answer "not found" and finish the headers.
    def do_GET(self):
        # Record the requested path.
        Logging.seen.append(self.path)
        # Reply 404 Not Found.
        self.send_response(404)
        # End the headers (no body).
        self.end_headers()

    # Silence the server's usual per-request console log, so test output stays clean.
    def log_message(self, *_):
        pass


# Build a small SVG document as bytes. Inputs: the inner markup and the attributes of the svg element (default
# 100 by 80). The namespace declarations are added so the file is a valid SVG.
def svg(body, attributes='width="100" height="80"'):
    return f'<svg {NS} {attributes}>{body}</svg>'.encode()


# Protects svg_clean, the gatekeeper that decides which SVG files may be drawn: it must refuse anything that reaches
# outside the file (web addresses, neighbouring files, scripts, entities, embedded web content, loading CSS),
# anything abusive (too many elements, deep nesting, copy bombs, huge blurs), and must clean away animation, links
# and editor data while keeping the drawing. A failure means an unsafe SVG gets through, or a harmless one is refused.
class Cleaning(unittest.TestCase):
    # Start a local logging web server for the class, so each test can use its address as bait.
    @classmethod
    def setUpClass(cls):
        # Forget requests from any earlier class.
        Logging.seen = []
        # Port 0 asks the system for any free port; the server listens on this machine only.
        cls.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Logging)
        # The port actually chosen.
        cls.port = cls.server.server_address[1]
        # Serve in a background daemon thread so it never keeps the test process alive.
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        # Stop serving when the class finishes.
        cls.addClassCleanup(cls.server.shutdown)
        # Then close its socket.
        cls.addClassCleanup(cls.server.server_close)
        # The bait address used inside dangerous SVGs.
        cls.url = f'http://127.0.0.1:{cls.port}/x.png'

    # Assert that the cleaner refuses the document, that the message ends with "Nothing was changed." and that it
    # contains every given word. Returns the message text for extra checks.
    def refused(self, data, *words):
        # The cleaner must raise PictureRefused.
        with self.assertRaises(rules.PictureRefused) as caught:
            svg_clean.clean_bytes(data)
        # The message text.
        text = str(caught.exception)
        # Every refusal tells the person their file was left alone.
        self.assertTrue(text.endswith('Nothing was changed.'), text)
        # Each expected word must be named in the message.
        for word in words:
            self.assertIn(word, text)
        # Hand back the text.
        return text

    # Make a PNG of the given size (for example "10x10") and return it as a data: address ready to embed in an SVG.
    def png_data(self, size):
        # Scratch folder, deleted when the test ends.
        folder = tempfile.TemporaryDirectory()
        # Register that cleanup.
        self.addCleanup(folder.cleanup)
        # Generate a solid colour PNG of that size.
        path = fx.make('e.png', size, 'rgb(1,2,3)', folder=Path(folder.name))
        # data: URL with the picture bytes in base64.
        return 'data:image/png;base64,' + base64.b64encode(path.read_bytes()).decode()

    # ---- cleaned, not refused
    # Scenario: a rectangle and a circle. Failure: ordinary drawings are altered or produce notes.
    def test_plain_shapes_pass_through(self):
        # Clean a document with two plain shapes.
        cleaned, notes = svg_clean.clean_bytes(svg('<rect width="50" height="40" fill="red"/><circle cx="5" cy="5" r="3"/>'))
        # The shape is still there.
        self.assertIn(b'<rect', cleaned)
        # And no note was needed.
        self.assertEqual(notes, [])

    # Scenario: a rectangle with SMIL animation elements (animate, animateTransform). Failure: animation stays (it
    # could be used to swap in an address), the shape is lost, or the person gets no plain note.
    def test_smil_animation_is_removed_with_a_plain_note_and_the_shape_stays(self):
        # A blue rectangle that animates its fill and rotation.
        data = svg('<rect width="50" height="40" fill="blue"><animate attributeName="fill" from="blue" to="red" dur="2s" '
                   'fill="freeze"/><animateTransform attributeName="transform" type="rotate" to="90"/></rect>')
        # Clean it.
        cleaned, notes = svg_clean.clean_bytes(data)
        # No animation element remains.
        self.assertNotIn(b'animate', cleaned)
        # The rectangle remains.
        self.assertIn(b'<rect', cleaned)
        # Exactly one plain-English note says animation is not kept.
        self.assertEqual(notes, ['Animation in this SVG is not kept; the picture shows its starting state.'])

    # Scenario: a style sheet with @keyframes, animation and transition properties, mixed with ordinary colours.
    # Failure: CSS animation survives, ordinary properties are lost too, or the note differs from the SMIL case.
    def test_css_animation_is_removed_with_the_same_note(self):
        # Style sheet and an inline style, both carrying animation next to fill and stroke settings.
        data = svg('<style>@keyframes pulse{from{fill:blue}to{fill:red}} .a{animation:pulse 2s infinite;fill:blue;'
                   'transition:fill 1s}</style><rect class="a" width="50" height="40" style="animation: pulse 1s; stroke:red"/>')
        # Clean it.
        cleaned, notes = svg_clean.clean_bytes(data)
        # The keyframes rule is gone.
        self.assertNotIn(b'keyframes', cleaned)
        # The animation property is gone.
        self.assertNotIn(b'animation', cleaned)
        # The transition property is gone.
        self.assertNotIn(b'transition', cleaned)
        # The fill setting beside the animation is kept...
        self.assertIn(b'fill:blue', cleaned)
        # ...and so is the stroke in the inline style.
        self.assertIn(b'stroke:red', cleaned)
        # The same single note as for SMIL animation.
        self.assertEqual(notes, ['Animation in this SVG is not kept; the picture shows its starting state.'])

    # Scenario: a rectangle inside a link to a web address. Failure: the address stays in the output, the drawing is
    # lost, or the person is not told links are dropped.
    def test_a_link_keeps_its_picture_and_loses_its_address(self):
        # Clean a link wrapped around a rectangle.
        cleaned, notes = svg_clean.clean_bytes(svg('<a xlink:href="http://example.com/"><rect width="5" height="5"/></a>'))
        # The address is gone.
        self.assertNotIn(b'example.com', cleaned)
        # The rectangle remains.
        self.assertIn(b'<rect', cleaned)
        # A note says links are not kept.
        self.assertIn('Links in this SVG are not kept (a link draws nothing).', notes)

    # Scenario: Inkscape editor attributes, a sodipodi element and a metadata block. Failure: editor data leaks into
    # the output, or the person is bothered with a note about harmless data.
    def test_editor_data_and_metadata_are_dropped_quietly(self):
        # An SVG as Inkscape writes it: editor namespaces, a namedview, metadata, and a labelled shape.
        data = (f'<svg {NS} xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" '
                'xmlns:sodipodi="http://sodipodi.sourceforge.net/DTD/sodipodi-0.dtd" width="10" height="10">'
                '<sodipodi:namedview inkscape:zoom="2"/><metadata><x/></metadata>'
                '<rect inkscape:label="a" data-x="1" width="5" height="5"/></svg>').encode()
        # Clean it.
        cleaned, notes = svg_clean.clean_bytes(data)
        # No Inkscape names remain.
        self.assertNotIn(b'inkscape', cleaned)
        # The metadata block is gone.
        self.assertNotIn(b'metadata', cleaned)
        # No note: this removal is silent.
        self.assertEqual(notes, [])

    # Scenario: an svg element missing its xmlns. Failure: the output has no namespace and so draws nothing.
    def test_a_picture_without_the_svg_namespace_is_still_drawn(self):
        # Clean a document with no namespace declaration.
        cleaned, _ = svg_clean.clean_bytes(b'<svg width="10" height="10"><rect width="5" height="5"/></svg>')
        # The cleaner must have added the SVG namespace.
        self.assertIn(b'xmlns="http://www.w3.org/2000/svg"', cleaned)

    # Scenario: an embedded 10x10 PNG. Failure: small pictures built into an SVG are stripped.
    def test_an_embedded_png_within_the_limit_is_kept(self):
        # Embed the PNG as a data: address in an image element.
        cleaned, _ = svg_clean.clean_bytes(svg(f'<image width="10" height="10" xlink:href="{self.png_data("10x10")}"/>'))
        # The data address survives.
        self.assertIn(b'data:image/png;base64', cleaned)

    # Scenario: the standard SVG 1.1 DOCTYPE line with a public identifier but no internal declarations. Failure: such
    # common files from older editors are refused, or the DOCTYPE is left in.
    def test_a_document_type_with_no_declarations_is_accepted(self):
        # The usual header written by many editors.
        data = (b'<?xml version="1.0"?><!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN" '
                b'"http://www.w3.org/Graphics/SVG/1.1/DTD/svg11.dtd"><svg xmlns="http://www.w3.org/2000/svg"/>')
        # Clean it.
        cleaned, _ = svg_clean.clean_bytes(data)
        # The DOCTYPE is dropped from the output.
        self.assertNotIn(b'DOCTYPE', cleaned)

    # ---- refused
    # Scenario: image elements pointing at a web address, a neighbouring file, a file: address and a protocol-relative
    # address. Failure: any one is allowed through, or the message does not name it.
    def test_a_web_address_and_a_file_beside_the_svg_are_refused_by_name(self):
        # The web address case: message must name the address, say "web address" and suggest a fix.
        text = self.refused(svg(f'<image xlink:href="{self.url}" width="5" height="5"/>'), self.url, 'web address')
        # The advice to embed the picture or save as PNG.
        self.assertIn('Save the SVG with the picture built in, or as PNG', text)
        # A file next to the SVG.
        self.refused(svg('<image xlink:href="local.png" width="5" height="5"/>'), 'local.png')
        # A file: address that would read a system file.
        self.refused(svg('<image href="file:///etc/hosts"/>'), 'file:///etc/hosts')
        # An address starting // that inherits http(s).
        self.refused(svg('<image href="//example.com/a.png"/>'), '//example.com/a.png')

    # Scenario: script element, event handler attributes and javascript: links. Failure: any script route is
    # allowed, or its refusal does not say what it found.
    def test_scripts_and_event_handlers_are_refused(self):
        # A script element.
        self.refused(svg('<script>alert(1)</script>'), 'a script')
        # An onload handler that fetches.
        self.refused(svg('<rect width="5" height="5" onload="fetch(\'http://x\')"/>'), 'an event handler (onload)')
        # An onclick handler.
        self.refused(svg('<rect width="5" height="5" onclick="x()"/>'), 'onclick')
        # A javascript: link on an anchor.
        self.refused(svg('<a xlink:href="javascript:alert(1)"><rect width="5" height="5"/></a>'), 'javascript')
        # A javascript: link on a use element.
        self.refused(svg('<use xlink:href="javascript:alert(1)"/>'), 'javascript')

    # Scenario: an external entity that reads /etc/hosts, a nested entity expansion, and an xml-stylesheet instruction.
    # Failure: file reading or memory blow-up (XXE and billion laughs attacks) or a remote style sheet gets through.
    def test_entities_and_processing_instructions_are_refused(self):
        # An entity that would pull in a local file.
        evil = (b'<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY x SYSTEM "file:///etc/hosts">]>'
                b'<svg xmlns="http://www.w3.org/2000/svg"><text>&x;</text></svg>')
        # Refused, naming the declarations.
        self.refused(evil, 'its own declarations (entities)')
        # A small expansion chain (a to b) as in a billion laughs attack.
        self.refused(b'<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;">]>'
                     b'<svg xmlns="http://www.w3.org/2000/svg"><text>&b;</text></svg>', 'entities')
        # A processing instruction that links a remote style sheet.
        self.refused(b'<?xml-stylesheet href="http://127.0.0.1/s.css"?><svg xmlns="http://www.w3.org/2000/svg"/>',
                     'processing instruction')

    # Scenario: elements that embed web content (foreignObject, iframe, embed, object, video, audio, canvas).
    # Failure: any of them is allowed, since they can load pages or media.
    def test_embedded_web_content_is_refused(self):
        # Pairs of element name and the word the message must contain.
        for element, word in (('foreignObject', 'foreignObject'), ('iframe', 'iframe'), ('embed', 'embed'),
                              ('object', 'object'), ('video', 'video'), ('audio', 'audio'), ('canvas', 'canvas')):
            # Report each element separately.
            with self.subTest(element):
                # An empty element of that kind must be refused by name.
                self.refused(svg(f'<{element}/>'), word)

    # Scenario: style sheets and styles that load resources (@import, @font-face, url() to the web, data: images in
    # CSS, CSS escapes that hide url, expressions). Failure: any CSS route to the network gets through. The last
    # line checks a harmless local gradient reference still passes.
    def test_css_that_loads_something_is_refused(self):
        # @import with url().
        self.refused(svg(f'<style>@import url({self.url});</style>'), '@import')
        # @import with a bare string.
        self.refused(svg(f'<style>@import "{self.url}";</style>'), '@import')
        # A web font.
        self.refused(svg('<style>@font-face{font-family:x;src:url(http://127.0.0.1/f.woff)}</style>'), '@font-face')
        # A fill painted from a web address, in an inline style.
        self.refused(svg(f'<rect width="5" height="5" style="fill:url({self.url})"/>'), self.url)
        # The same as a presentation attribute.
        self.refused(svg(f'<rect width="5" height="5" fill="url({self.url})"/>'), self.url)
        # A data: picture used as a CSS background.
        self.refused(svg('<style>.a{background:url(data:image/png;base64,AAAA)}</style>'), 'data:image')
        # A CSS escape (\75 is "u") spelling url( to dodge a text search.
        self.refused(svg('<style>.a{fill:\\75rl(http://x/a)}</style>'), 'escape')
        # An old Internet Explorer style script hook.
        self.refused(svg('<style>.a{width:expression(alert(1))}</style>'), 'CSS expression')
        # A local #g gradient reference is fine and must not raise.
        svg_clean.clean_bytes(svg('<defs><linearGradient id="g"/></defs><rect width="5" height="5" fill="url(#g)"/>'))

    # Scenario: an animation "set" element that changes href to a web address at run time. Failure: the swap hides an
    # address the static check cannot see.
    def test_a_set_that_would_swap_in_an_address_is_refused(self):
        # A set on an image's href, swapping in the bait address.
        self.refused(svg(f'<image width="5" height="5" href="data:image/png;base64,{"A" * 20}"><set attributeName="href" '
                         f'to="{self.url}"/></image>'))
        # A set on a use element's xlink:href; the message must say "link address".
        self.refused(svg(f'<use id="u" xlink:href="#a"><set attributeName="xlink:href" to="{self.url}"/></use>'), 'link address')

    # Scenario: an feImage filter pointing at a web address, and a use element pointing at another file. Failure:
    # either reaches outside; the final line proves a use of a local #a still passes.
    def test_feimage_and_a_use_pointing_outside_are_refused(self):
        # feImage loads a picture into a filter.
        self.refused(svg(f'<filter id="f"><feImage xlink:href="{self.url}"/></filter>'), self.url)
        # use referencing a part of another file.
        self.refused(svg('<use xlink:href="other.svg#a"/>'), 'other.svg#a')
        # A same-file reference is fine.
        svg_clean.clean_bytes(svg('<defs><rect id="a" width="5" height="5"/></defs><use xlink:href="#a"/>'))

    # Scenario: embedded pictures of the wrong type, fake type, or too many pixels. Failure: an SVG inside an SVG, an
    # HTML data page, junk bytes, a huge picture, or a GIF labelled PNG gets through; or the legal maximum is refused.
    def test_only_png_and_jpeg_pictures_may_sit_inside_and_each_is_size_checked(self):
        # An SVG file encoded in base64, to be nested inside another SVG.
        inner = base64.b64encode(svg('<rect width="5" height="5"/>')).decode()
        # Nested SVG data is refused.
        self.refused(svg(f'<image href="data:image/svg+xml;base64,{inner}"/>'), 'data:image/svg+xml')
        # HTML data is refused with the allowed types named.
        self.refused(svg('<image href="data:text/html;base64,PGI+"/>'), 'data:text/html', 'Only PNG and JPEG')
        # Bytes that claim to be PNG but are not.
        self.refused(svg('<image href="data:image/png;base64,AAAAAAAAAAAAAAAAAAAAAAAA"/>'), 'not a PNG or JPEG')
        # 25 million pixels is over the limit.
        self.refused(svg(f'<image href="{self.png_data("5000x5000")}"/>'), '5000 by 5000')
        # 4000 x 5000 = 20,000,000 exactly is the largest allowed
        svg_clean.clean_bytes(svg(f'<image href="{self.png_data("4000x5000")}"/>'))
        # a GIF that says it is a PNG
        # Scratch folder for the GIF, deleted at the end.
        folder = tempfile.TemporaryDirectory()
        # Register that cleanup.
        self.addCleanup(folder.cleanup)
        # Make a GIF with default size and colour.
        gif = fx.make('a.gif', folder=Path(folder.name))
        # Label it image/png; the real signature check must catch it.
        self.refused(svg(f'<image href="data:image/png;base64,{base64.b64encode(gif.read_bytes()).decode()}"/>'), 'not a PNG or JPEG')

    # Scenario: documents at and past each resource limit: element count, nesting depth, a use-copy explosion, a use
    # loop, and a use chain. Failure: a limit is missed (the machine could be made to run out of time or memory) or
    # one is off by one (the boundary cases just under the limit must pass).
    def test_too_many_elements_too_deep_and_use_bombs_are_refused(self):
        # 10,000 groups plus the svg element makes 10,001: over the limit.
        self.refused(svg('<g/>' * 10_000), 'more than 10000 elements')    # 10,000 + the svg itself
        # 9,999 groups plus svg is exactly 10,000: allowed.
        svg_clean.clean_bytes(svg('<g/>' * 9_999))
        # 64 nested groups plus svg is 65 levels: too deep.
        self.refused(svg('<g>' * 64 + '</g>' * 64), 'nested more than 64 deep')
        # 62 nested groups is within the limit.
        svg_clean.clean_bytes(svg('<g>' * 62 + '</g>' * 62))
        # Seven levels where each group draws the previous one ten times: 10 to the 7th copies.
        bomb = '<defs><g id="a0"><rect width="1" height="1"/></g>' + ''.join(
            f'<g id="a{n}">' + f'<use xlink:href="#a{n - 1}"/>' * 10 + '</g>' for n in range(1, 8)) + '</defs><use xlink:href="#a7"/>'
        # Refused for too many copies.
        self.refused(svg(bomb), 'more than 10,000 copies')
        # Two groups that use each other.
        self.refused(svg('<defs><g id="a"><use xlink:href="#b"/></g><g id="b"><use xlink:href="#a"/></g></defs><use xlink:href="#a"/>'),
                     'refers back to itself')
        # A chain of 20 use elements each pointing at the one before.
        chain = '<defs><rect id="u0" width="1" height="1"/>' + ''.join(
            f'<use id="u{n}" xlink:href="#u{n - 1}"/>' for n in range(1, 20)) + '</defs><use xlink:href="#u19"/>'
        # Refused as nested too deep (limit 16).
        self.refused(svg(chain), 'nested more than 16 deep')

    # Scenario: a Gaussian blur radius of 500 against 100. Failure: a huge blur, which can freeze a renderer, is
    # allowed; or a large but reasonable one (100) is refused.
    def test_a_huge_blur_is_refused(self):
        # 500 is over the limit.
        self.refused(svg('<filter id="f"><feGaussianBlur stdDeviation="500"/></filter>'), 'blurs')
        # 100 is allowed.
        svg_clean.clean_bytes(svg('<filter id="f"><feGaussianBlur stdDeviation="100"/></filter>'))

    # Scenario: malformed XML (a rect never closed). Failure: a parse error escapes as a crash instead of a plain refusal.
    def test_a_file_that_is_not_xml_is_a_plain_refusal(self):
        # The refusal text must say the file is damaged.
        self.refused(b'<svg xmlns="http://www.w3.org/2000/svg"><rect></svg>', 'damaged')

    # Scenario: clean_file writes the cleaned copy to a named folder. Failure: other files appear next to it, or a
    # second run into a non-empty folder overwrites or mixes content.
    def test_the_cleaned_copy_sits_alone_in_an_empty_folder(self):
        # Scratch folder, deleted at the end.
        folder = tempfile.TemporaryDirectory()
        # Register that cleanup.
        self.addCleanup(folder.cleanup)
        # Source SVG inside it.
        source = Path(folder.name) / 'in.svg'
        # Write a simple rectangle.
        source.write_bytes(svg('<rect width="5" height="5"/>'))
        # Clean into a new folder called "clean".
        done = svg_clean.clean_file(source, Path(folder.name) / 'clean')
        # The only file in the output folder is clean.svg.
        self.assertEqual([p.name for p in done['path'].parent.iterdir()], ['clean.svg'])
        # A second run into the same (now used) folder must raise ValueError.
        with self.assertRaises(ValueError):
            svg_clean.clean_file(source, Path(folder.name) / 'clean')   # not empty any more


# Protects the real renderer end to end: a safe SVG becomes a correctly shaped JPEG; huge sizes are limited;
# animation shows its starting state; embedded pictures draw; refused files are never rendered; and the Apple
# renderer itself fetches nothing even if given dangerous files without cleaning (defence in depth). A failure means a
# wrong picture, or any network or file access during drawing. Skipped without ImageMagick and swiftc.
@unittest.skipUnless(fx.MAGICK and fx.SWIFTC, 'ImageMagick and the Swift compiler are needed')
class Rendering(unittest.TestCase):
    # Build the Swift helper, start the logging server and make a scratch folder, all once for the class.
    @classmethod
    def setUpClass(cls):
        # Compile the picture helper program.
        fx.helper()
        # Forget requests from any earlier class.
        Logging.seen = []
        # Local-only server on any free port.
        cls.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Logging)
        # The port actually chosen.
        cls.port = cls.server.server_address[1]
        # Serve in a background daemon thread.
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        # Stop serving when the class finishes.
        cls.addClassCleanup(cls.server.shutdown)
        # Then close its socket.
        cls.addClassCleanup(cls.server.server_close)
        # Scratch folder for the test pictures.
        folder = tempfile.TemporaryDirectory()
        # Remove it when the class finishes.
        cls.addClassCleanup(folder.cleanup)
        # Path of the scratch folder.
        cls.root = Path(folder.name)

    # Clear the request log before every test, so a test only sees its own requests.
    def setUp(self):
        Logging.seen.clear()

    # Scenario: a 100x80 red rectangle prepared as a chapter picture. Failure: the output is not JPEG, has the wrong
    # shape or size, is not marked converted, or is not red.
    def test_a_plain_svg_becomes_a_jpeg_of_the_right_shape(self):
        # Write the SVG.
        path = self.root / 'plain.svg'
        path.write_bytes(svg('<rect width="100" height="80" fill="red"/>'))
        # Clean, render and encode it as a chapter picture.
        done = rules.prepare(path, 'chapter')
        # JPEG files start with the bytes FF D8 FF.
        self.assertEqual(done['data'][:3], b'\xff\xd8\xff')
        # 100 over 80 is an aspect ratio of 1.25.
        self.assertEqual(round(done['width'] / done['height'], 2), 1.25)
        self.assertEqual(max(done['width'], done['height']), 1024)     # a small drawing is drawn at 1024, a vector loses nothing
        # The details list says the picture was converted.
        self.assertIn('Converted from SVG to JPEG.', done['details'])
        # Ask ImageMagick for the mean red and green values (0 to 255) of the JPEG read from standard input.
        mean = subprocess.run(['magick', 'jpeg:-', '-format', '%[fx:mean.r*255] %[fx:mean.g*255]', 'info:'], input=done['data'],
                              capture_output=True).stdout.split()
        # Red channel high...
        self.assertGreater(float(mean[0]), 200)
        # ...and green low, so the picture is red.
        self.assertLess(float(mean[1]), 40)

    # Scenario: an SVG declaring 100000 x 50000. Failure: the renderer attempts the full size (memory blow-up) or
    # ignores the per-use limits (chapter pictures 2160 wide, covers 5000 wide).
    def test_a_huge_declared_size_is_drawn_at_the_limit(self):
        # Write the huge SVG.
        path = self.root / 'huge.svg'
        path.write_bytes(svg('<rect width="100000" height="50000" fill="blue"/>', 'width="100000" height="50000"'))
        # As a chapter picture: limited to 2160 across, keeping the 2:1 shape.
        done = rules.prepare(path, 'chapter')
        self.assertEqual((done['width'], done['height']), (2160, 1080))
        # As a cover: limited to 5000 across.
        done = rules.prepare(path, 'cover')
        self.assertEqual((done['width'], done['height']), (5000, 2500))

    # Scenario: a blue rectangle that animates to red. Failure: the picture shows a later animation state (red), or
    # the note about animation does not reach the details shown to the person.
    def test_animation_leaves_the_starting_state_and_the_note_is_in_the_details(self):
        # Write the animated SVG.
        path = self.root / 'anim.svg'
        path.write_bytes(svg('<rect width="100" height="80" fill="blue"><animate attributeName="fill" from="blue" to="red" '
                             'dur="1s" fill="freeze"/></rect>'))
        # Render as a chapter picture.
        done = rules.prepare(path, 'chapter')
        # The animation note is included.
        self.assertIn('Animation in this SVG is not kept; the picture shows its starting state.', done['details'])
        # Mean red and blue channel values of the result.
        mean = subprocess.run(['magick', 'jpeg:-', '-format', '%[fx:mean.r*255] %[fx:mean.b*255]', 'info:'], input=done['data'],
                              capture_output=True).stdout.split()
        # Red low...
        self.assertLess(float(mean[0]), 60)
        # ...and blue high: still the starting colour.
        self.assertGreater(float(mean[1]), 200)

    # Scenario: a green PNG embedded in an SVG. Failure: the embedded picture is not drawn (the result is blank).
    def test_an_embedded_picture_is_drawn(self):
        # A 20x20 solid green PNG.
        inner = fx.make('inner.png', '20x20', 'rgb(0,255,0)', folder=self.root)
        # Its bytes as base64 text.
        data = base64.b64encode(inner.read_bytes()).decode()
        # An SVG whose only content is that picture stretched to 100x80 (preserveAspectRatio none fills the box).
        path = self.root / 'embedded.svg'
        path.write_bytes(svg(f'<image width="100" height="80" xlink:href="data:image/png;base64,{data}" preserveAspectRatio="none"/>'))
        # Render it.
        done = rules.prepare(path, 'chapter')
        # Mean green and red values.
        mean = subprocess.run(['magick', 'jpeg:-', '-format', '%[fx:mean.g*255] %[fx:mean.r*255]', 'info:'], input=done['data'],
                              capture_output=True).stdout.split()
        # Mostly green...
        self.assertGreater(float(mean[0]), 200)
        # ...with little red.
        self.assertLess(float(mean[1]), 60)

    # Scenario: five dangerous SVGs, each luring the renderer to the local server, are sent through the full pipeline.
    # Failure: any is rendered rather than refused, or any request reaches the server.
    def test_refused_svgs_are_never_rendered_and_nothing_reaches_the_server(self):
        # The bait address on the local server.
        url = f'http://127.0.0.1:{self.port}/x.png'
        # One dangerous SVG per route: image href, script, CSS import, CSS fill, filter image.
        bad = {
            'image-http': svg(f'<image xlink:href="{url}" width="50" height="50"/>'),
            'script': svg(f'<script>fetch("{url}")</script><rect width="5" height="5" onload="fetch(\'{url}\')"/>'),
            'import': svg(f'<style>@import url({url});</style><rect width="5" height="5"/>'),
            'fill': svg(f'<rect width="50" height="50" style="fill:url({url})"/>'),
            'feimage': svg(f'<filter id="f"><feImage xlink:href="{url}"/></filter><rect width="5" height="5" filter="url(#f)"/>'),
        }
        # Try each in turn.
        for name, data in bad.items():
            # Report each separately by name.
            with self.subTest(name):
                # Save it to a file.
                path = self.root / f'{name}.svg'
                path.write_bytes(data)
                # The pipeline must refuse it.
                with self.assertRaises(rules.PictureRefused):
                    rules.prepare(path, 'chapter')
        # And no request ever arrived.
        self.assertEqual(Logging.seen, [])

    # Scenario: skip the cleaner and give dangerous SVGs straight to the Swift helper. Failure: the Apple renderer
    # makes a network request or reads a neighbouring file; the cleaner would then be the only protection.
    def test_the_renderer_itself_fetches_nothing_even_for_an_uncleaned_dangerous_document(self):
        """Defence in depth: the same documents handed straight to the helper, skipping the cleaner. Measured: no request."""
        # The bait address on the local server.
        url = f'http://127.0.0.1:{self.port}/x.png'
        # Six dangerous documents: web image, neighbouring file, script request, CSS import, foreignObject image, and
        # an external entity.
        evil = {
            'image-http': svg(f'<image xlink:href="{url}" width="50" height="50"/>'),
            'image-local': svg('<image xlink:href="beside.png" width="50" height="50"/>'),
            'script': svg(f'<script>var x=new XMLHttpRequest();x.open("GET","{url}");x.send()</script>'
                          f'<rect width="5" height="5" onload="fetch(\'{url}\')"/>'),
            'import': svg(f'<style>@import url({url}); rect{{fill:url({url})}}</style><rect width="50" height="50"/>'),
            'foreign': svg(f'<foreignObject width="50" height="50"><img xmlns="http://www.w3.org/1999/xhtml" src="{url}"/></foreignObject>'),
            'entity': (f'<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY x SYSTEM "{url}">]>'
                       f'<svg {NS} width="10" height="10"><text>&x;</text></svg>').encode(),
        }
        # The neighbouring file the image-local case points to.
        fx.make('beside.png', '20x20', 'rgb(255,0,0)', folder=self.root)
        # Try each document.
        for name, data in evil.items():
            # Report each separately.
            with self.subTest(name):
                # Save it.
                path = self.root / f'{name}-raw.svg'
                path.write_bytes(data)
                # Where the helper should write its JPEG.
                out = self.root / f'{name}-raw.jpg'
                # The helper may draw it or refuse it.
                try:
                    # Call the helper's svg command directly (private rules._call), with a 256 pixel limit and a
                    # 2 MB output limit.
                    rules._call({'command': 'svg', 'path': str(path), 'maxSide': 256, 'format': 'jpeg', 'out': str(out),
                                 'maxBytes': 2_000_000})
                # A refusal is acceptable.
                except rules.PictureRefused:
                    pass   # not drawing it at all is fine too
        # Whatever happened, nothing reached the server.
        self.assertEqual(Logging.seen, [])


# Run the tests when this file is started directly.
if __name__ == '__main__':
    # Hand over to unittest's runner.
    unittest.main()
