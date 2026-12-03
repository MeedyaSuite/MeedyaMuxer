# SVG pictures: the cleaner refuses what reaches outside and removes animation; the renderer fetches nothing (IL3).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated SVGs only. A web server on 127.0.0.1 logs every request, so a test can say that NOTHING was fetched, either by
the cleaner (which never fetches) or by AppKit's renderer inside the helper (measured before; measured again here with the
dangerous documents handed to it WITHOUT cleaning)."""
import base64
import http.server
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import image_rules as rules
import picture_fixtures as fx
import svg_clean

NS = 'xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"'


class Logging(http.server.BaseHTTPRequestHandler):
    seen = []

    def do_GET(self):
        Logging.seen.append(self.path)
        self.send_response(404)
        self.end_headers()

    def log_message(self, *_):
        pass


def svg(body, attributes='width="100" height="80"'):
    return f'<svg {NS} {attributes}>{body}</svg>'.encode()


class Cleaning(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        Logging.seen = []
        cls.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Logging)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.addClassCleanup(cls.server.shutdown)
        cls.addClassCleanup(cls.server.server_close)
        cls.url = f'http://127.0.0.1:{cls.port}/x.png'

    def refused(self, data, *words):
        with self.assertRaises(rules.PictureRefused) as caught:
            svg_clean.clean_bytes(data)
        text = str(caught.exception)
        self.assertTrue(text.endswith('Nothing was changed.'), text)
        for word in words:
            self.assertIn(word, text)
        return text

    def png_data(self, size):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = fx.make('e.png', size, 'rgb(1,2,3)', folder=Path(folder.name))
        return 'data:image/png;base64,' + base64.b64encode(path.read_bytes()).decode()

    # ---- cleaned, not refused
    def test_plain_shapes_pass_through(self):
        cleaned, notes = svg_clean.clean_bytes(svg('<rect width="50" height="40" fill="red"/><circle cx="5" cy="5" r="3"/>'))
        self.assertIn(b'<rect', cleaned)
        self.assertEqual(notes, [])

    def test_smil_animation_is_removed_with_a_plain_note_and_the_shape_stays(self):
        data = svg('<rect width="50" height="40" fill="blue"><animate attributeName="fill" from="blue" to="red" dur="2s" '
                   'fill="freeze"/><animateTransform attributeName="transform" type="rotate" to="90"/></rect>')
        cleaned, notes = svg_clean.clean_bytes(data)
        self.assertNotIn(b'animate', cleaned)
        self.assertIn(b'<rect', cleaned)
        self.assertEqual(notes, ['Animation in this SVG is not kept; the picture shows its starting state.'])

    def test_css_animation_is_removed_with_the_same_note(self):
        data = svg('<style>@keyframes pulse{from{fill:blue}to{fill:red}} .a{animation:pulse 2s infinite;fill:blue;'
                   'transition:fill 1s}</style><rect class="a" width="50" height="40" style="animation: pulse 1s; stroke:red"/>')
        cleaned, notes = svg_clean.clean_bytes(data)
        self.assertNotIn(b'keyframes', cleaned)
        self.assertNotIn(b'animation', cleaned)
        self.assertNotIn(b'transition', cleaned)
        self.assertIn(b'fill:blue', cleaned)
        self.assertIn(b'stroke:red', cleaned)
        self.assertEqual(notes, ['Animation in this SVG is not kept; the picture shows its starting state.'])

    def test_a_link_keeps_its_picture_and_loses_its_address(self):
        cleaned, notes = svg_clean.clean_bytes(svg('<a xlink:href="http://example.com/"><rect width="5" height="5"/></a>'))
        self.assertNotIn(b'example.com', cleaned)
        self.assertIn(b'<rect', cleaned)
        self.assertIn('Links in this SVG are not kept (a link draws nothing).', notes)

    def test_editor_data_and_metadata_are_dropped_quietly(self):
        data = (f'<svg {NS} xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" '
                'xmlns:sodipodi="http://sodipodi.sourceforge.net/DTD/sodipodi-0.dtd" width="10" height="10">'
                '<sodipodi:namedview inkscape:zoom="2"/><metadata><x/></metadata>'
                '<rect inkscape:label="a" data-x="1" width="5" height="5"/></svg>').encode()
        cleaned, notes = svg_clean.clean_bytes(data)
        self.assertNotIn(b'inkscape', cleaned)
        self.assertNotIn(b'metadata', cleaned)
        self.assertEqual(notes, [])

    def test_a_picture_without_the_svg_namespace_is_still_drawn(self):
        cleaned, _ = svg_clean.clean_bytes(b'<svg width="10" height="10"><rect width="5" height="5"/></svg>')
        self.assertIn(b'xmlns="http://www.w3.org/2000/svg"', cleaned)

    def test_an_embedded_png_within_the_limit_is_kept(self):
        cleaned, _ = svg_clean.clean_bytes(svg(f'<image width="10" height="10" xlink:href="{self.png_data("10x10")}"/>'))
        self.assertIn(b'data:image/png;base64', cleaned)

    def test_a_document_type_with_no_declarations_is_accepted(self):
        data = (b'<?xml version="1.0"?><!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN" '
                b'"http://www.w3.org/Graphics/SVG/1.1/DTD/svg11.dtd"><svg xmlns="http://www.w3.org/2000/svg"/>')
        cleaned, _ = svg_clean.clean_bytes(data)
        self.assertNotIn(b'DOCTYPE', cleaned)

    # ---- refused
    def test_a_web_address_and_a_file_beside_the_svg_are_refused_by_name(self):
        text = self.refused(svg(f'<image xlink:href="{self.url}" width="5" height="5"/>'), self.url, 'web address')
        self.assertIn('Save the SVG with the picture built in, or as PNG', text)
        self.refused(svg('<image xlink:href="local.png" width="5" height="5"/>'), 'local.png')
        self.refused(svg('<image href="file:///etc/hosts"/>'), 'file:///etc/hosts')
        self.refused(svg('<image href="//example.com/a.png"/>'), '//example.com/a.png')

    def test_scripts_and_event_handlers_are_refused(self):
        self.refused(svg('<script>alert(1)</script>'), 'a script')
        self.refused(svg('<rect width="5" height="5" onload="fetch(\'http://x\')"/>'), 'an event handler (onload)')
        self.refused(svg('<rect width="5" height="5" onclick="x()"/>'), 'onclick')
        self.refused(svg('<a xlink:href="javascript:alert(1)"><rect width="5" height="5"/></a>'), 'javascript')
        self.refused(svg('<use xlink:href="javascript:alert(1)"/>'), 'javascript')

    def test_entities_and_processing_instructions_are_refused(self):
        evil = (b'<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY x SYSTEM "file:///etc/hosts">]>'
                b'<svg xmlns="http://www.w3.org/2000/svg"><text>&x;</text></svg>')
        self.refused(evil, 'its own declarations (entities)')
        self.refused(b'<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;">]>'
                     b'<svg xmlns="http://www.w3.org/2000/svg"><text>&b;</text></svg>', 'entities')
        self.refused(b'<?xml-stylesheet href="http://127.0.0.1/s.css"?><svg xmlns="http://www.w3.org/2000/svg"/>',
                     'processing instruction')

    def test_embedded_web_content_is_refused(self):
        for element, word in (('foreignObject', 'foreignObject'), ('iframe', 'iframe'), ('embed', 'embed'),
                              ('object', 'object'), ('video', 'video'), ('audio', 'audio'), ('canvas', 'canvas')):
            with self.subTest(element):
                self.refused(svg(f'<{element}/>'), word)

    def test_css_that_loads_something_is_refused(self):
        self.refused(svg(f'<style>@import url({self.url});</style>'), '@import')
        self.refused(svg(f'<style>@import "{self.url}";</style>'), '@import')
        self.refused(svg('<style>@font-face{font-family:x;src:url(http://127.0.0.1/f.woff)}</style>'), '@font-face')
        self.refused(svg(f'<rect width="5" height="5" style="fill:url({self.url})"/>'), self.url)
        self.refused(svg(f'<rect width="5" height="5" fill="url({self.url})"/>'), self.url)
        self.refused(svg('<style>.a{background:url(data:image/png;base64,AAAA)}</style>'), 'data:image')
        self.refused(svg('<style>.a{fill:\\75rl(http://x/a)}</style>'), 'escape')
        self.refused(svg('<style>.a{width:expression(alert(1))}</style>'), 'CSS expression')
        svg_clean.clean_bytes(svg('<defs><linearGradient id="g"/></defs><rect width="5" height="5" fill="url(#g)"/>'))

    def test_a_set_that_would_swap_in_an_address_is_refused(self):
        self.refused(svg(f'<image width="5" height="5" href="data:image/png;base64,{"A" * 20}"><set attributeName="href" '
                         f'to="{self.url}"/></image>'))
        self.refused(svg(f'<use id="u" xlink:href="#a"><set attributeName="xlink:href" to="{self.url}"/></use>'), 'link address')

    def test_feimage_and_a_use_pointing_outside_are_refused(self):
        self.refused(svg(f'<filter id="f"><feImage xlink:href="{self.url}"/></filter>'), self.url)
        self.refused(svg('<use xlink:href="other.svg#a"/>'), 'other.svg#a')
        svg_clean.clean_bytes(svg('<defs><rect id="a" width="5" height="5"/></defs><use xlink:href="#a"/>'))

    def test_only_png_and_jpeg_pictures_may_sit_inside_and_each_is_size_checked(self):
        inner = base64.b64encode(svg('<rect width="5" height="5"/>')).decode()
        self.refused(svg(f'<image href="data:image/svg+xml;base64,{inner}"/>'), 'data:image/svg+xml')
        self.refused(svg('<image href="data:text/html;base64,PGI+"/>'), 'data:text/html', 'Only PNG and JPEG')
        self.refused(svg('<image href="data:image/png;base64,AAAAAAAAAAAAAAAAAAAAAAAA"/>'), 'not a PNG or JPEG')
        self.refused(svg(f'<image href="{self.png_data("5000x5000")}"/>'), '5000 by 5000')
        # 4000 x 5000 = 20,000,000 exactly is the largest allowed
        svg_clean.clean_bytes(svg(f'<image href="{self.png_data("4000x5000")}"/>'))
        # a GIF that says it is a PNG
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        gif = fx.make('a.gif', folder=Path(folder.name))
        self.refused(svg(f'<image href="data:image/png;base64,{base64.b64encode(gif.read_bytes()).decode()}"/>'), 'not a PNG or JPEG')

    def test_too_many_elements_too_deep_and_use_bombs_are_refused(self):
        self.refused(svg('<g/>' * 10_000), 'more than 10000 elements')    # 10,000 + the svg itself
        svg_clean.clean_bytes(svg('<g/>' * 9_999))
        self.refused(svg('<g>' * 64 + '</g>' * 64), 'nested more than 64 deep')
        svg_clean.clean_bytes(svg('<g>' * 62 + '</g>' * 62))
        bomb = '<defs><g id="a0"><rect width="1" height="1"/></g>' + ''.join(
            f'<g id="a{n}">' + f'<use xlink:href="#a{n - 1}"/>' * 10 + '</g>' for n in range(1, 8)) + '</defs><use xlink:href="#a7"/>'
        self.refused(svg(bomb), 'more than 10,000 copies')
        self.refused(svg('<defs><g id="a"><use xlink:href="#b"/></g><g id="b"><use xlink:href="#a"/></g></defs><use xlink:href="#a"/>'),
                     'refers back to itself')
        chain = '<defs><rect id="u0" width="1" height="1"/>' + ''.join(
            f'<use id="u{n}" xlink:href="#u{n - 1}"/>' for n in range(1, 20)) + '</defs><use xlink:href="#u19"/>'
        self.refused(svg(chain), 'nested more than 16 deep')

    def test_a_huge_blur_is_refused(self):
        self.refused(svg('<filter id="f"><feGaussianBlur stdDeviation="500"/></filter>'), 'blurs')
        svg_clean.clean_bytes(svg('<filter id="f"><feGaussianBlur stdDeviation="100"/></filter>'))

    def test_a_file_that_is_not_xml_is_a_plain_refusal(self):
        self.refused(b'<svg xmlns="http://www.w3.org/2000/svg"><rect></svg>', 'damaged')

    def test_the_cleaned_copy_sits_alone_in_an_empty_folder(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        source = Path(folder.name) / 'in.svg'
        source.write_bytes(svg('<rect width="5" height="5"/>'))
        done = svg_clean.clean_file(source, Path(folder.name) / 'clean')
        self.assertEqual([p.name for p in done['path'].parent.iterdir()], ['clean.svg'])
        with self.assertRaises(ValueError):
            svg_clean.clean_file(source, Path(folder.name) / 'clean')   # not empty any more


@unittest.skipUnless(fx.MAGICK and fx.SWIFTC, 'ImageMagick and the Swift compiler are needed')
class Rendering(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fx.helper()
        Logging.seen = []
        cls.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Logging)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.addClassCleanup(cls.server.shutdown)
        cls.addClassCleanup(cls.server.server_close)
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)

    def setUp(self):
        Logging.seen.clear()

    def test_a_plain_svg_becomes_a_jpeg_of_the_right_shape(self):
        path = self.root / 'plain.svg'
        path.write_bytes(svg('<rect width="100" height="80" fill="red"/>'))
        done = rules.prepare(path, 'chapter')
        self.assertEqual(done['data'][:3], b'\xff\xd8\xff')
        self.assertEqual(round(done['width'] / done['height'], 2), 1.25)
        self.assertEqual(max(done['width'], done['height']), 1024)     # a small drawing is drawn at 1024, a vector loses nothing
        self.assertIn('Converted from SVG to JPEG.', done['details'])
        mean = subprocess.run(['magick', 'jpeg:-', '-format', '%[fx:mean.r*255] %[fx:mean.g*255]', 'info:'], input=done['data'],
                              capture_output=True).stdout.split()
        self.assertGreater(float(mean[0]), 200)
        self.assertLess(float(mean[1]), 40)

    def test_a_huge_declared_size_is_drawn_at_the_limit(self):
        path = self.root / 'huge.svg'
        path.write_bytes(svg('<rect width="100000" height="50000" fill="blue"/>', 'width="100000" height="50000"'))
        done = rules.prepare(path, 'chapter')
        self.assertEqual((done['width'], done['height']), (2160, 1080))
        done = rules.prepare(path, 'cover')
        self.assertEqual((done['width'], done['height']), (5000, 2500))

    def test_animation_leaves_the_starting_state_and_the_note_is_in_the_details(self):
        path = self.root / 'anim.svg'
        path.write_bytes(svg('<rect width="100" height="80" fill="blue"><animate attributeName="fill" from="blue" to="red" '
                             'dur="1s" fill="freeze"/></rect>'))
        done = rules.prepare(path, 'chapter')
        self.assertIn('Animation in this SVG is not kept; the picture shows its starting state.', done['details'])
        mean = subprocess.run(['magick', 'jpeg:-', '-format', '%[fx:mean.r*255] %[fx:mean.b*255]', 'info:'], input=done['data'],
                              capture_output=True).stdout.split()
        self.assertLess(float(mean[0]), 60)
        self.assertGreater(float(mean[1]), 200)

    def test_an_embedded_picture_is_drawn(self):
        inner = fx.make('inner.png', '20x20', 'rgb(0,255,0)', folder=self.root)
        data = base64.b64encode(inner.read_bytes()).decode()
        path = self.root / 'embedded.svg'
        path.write_bytes(svg(f'<image width="100" height="80" xlink:href="data:image/png;base64,{data}" preserveAspectRatio="none"/>'))
        done = rules.prepare(path, 'chapter')
        mean = subprocess.run(['magick', 'jpeg:-', '-format', '%[fx:mean.g*255] %[fx:mean.r*255]', 'info:'], input=done['data'],
                              capture_output=True).stdout.split()
        self.assertGreater(float(mean[0]), 200)
        self.assertLess(float(mean[1]), 60)

    def test_refused_svgs_are_never_rendered_and_nothing_reaches_the_server(self):
        url = f'http://127.0.0.1:{self.port}/x.png'
        bad = {
            'image-http': svg(f'<image xlink:href="{url}" width="50" height="50"/>'),
            'script': svg(f'<script>fetch("{url}")</script><rect width="5" height="5" onload="fetch(\'{url}\')"/>'),
            'import': svg(f'<style>@import url({url});</style><rect width="5" height="5"/>'),
            'fill': svg(f'<rect width="50" height="50" style="fill:url({url})"/>'),
            'feimage': svg(f'<filter id="f"><feImage xlink:href="{url}"/></filter><rect width="5" height="5" filter="url(#f)"/>'),
        }
        for name, data in bad.items():
            with self.subTest(name):
                path = self.root / f'{name}.svg'
                path.write_bytes(data)
                with self.assertRaises(rules.PictureRefused):
                    rules.prepare(path, 'chapter')
        self.assertEqual(Logging.seen, [])

    def test_the_renderer_itself_fetches_nothing_even_for_an_uncleaned_dangerous_document(self):
        """Defence in depth: the same documents handed straight to the helper, skipping the cleaner. Measured: no request."""
        url = f'http://127.0.0.1:{self.port}/x.png'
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
        fx.make('beside.png', '20x20', 'rgb(255,0,0)', folder=self.root)
        for name, data in evil.items():
            with self.subTest(name):
                path = self.root / f'{name}-raw.svg'
                path.write_bytes(data)
                out = self.root / f'{name}-raw.jpg'
                try:
                    rules._call({'command': 'svg', 'path': str(path), 'maxSide': 256, 'format': 'jpeg', 'out': str(out),
                                 'maxBytes': 2_000_000})
                except rules.PictureRefused:
                    pass   # not drawing it at all is fine too
        self.assertEqual(Logging.seen, [])


if __name__ == '__main__':
    unittest.main()
