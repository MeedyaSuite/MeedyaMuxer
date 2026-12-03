# Checks for the faults the P40 security scans found (docs/plans/security-scan-report.md).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Small and fast: no media files, no network, nothing written outside a temporary folder."""
from pathlib import Path
import sys
import ast
import tempfile
import unittest
import urllib.error
import urllib.request
from xml.etree import ElementTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import flac_removal
import library_metadata
import safe_xml

TAGS = (b'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE Tags SYSTEM "matroskatags.dtd">\n'
        b'<Tags><Tag><Simple><Name>TITLE</Name><String>A &amp; B</String></Simple></Tag></Tags>')
BOMB = (b'<?xml version="1.0"?><!DOCTYPE Tags [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;">]>'
        b'<Tags><Tag>&b;</Tag></Tags>')


class SafeXmlTests(unittest.TestCase):
    def test_mkvtoolnix_document_type_line_is_accepted(self):
        root = safe_xml.fromstring(TAGS)
        self.assertEqual(root.findtext('Tag/Simple/String'), 'A & B')

    def test_text_as_well_as_bytes(self):
        self.assertEqual(safe_xml.fromstring('<Chapters/>').tag, 'Chapters')

    def test_entity_declarations_are_refused(self):
        for document in (BOMB, BOMB.decode().encode('utf-16'),
                         b'<!DOCTYPE a [<!ENTITY % p "q">]><a/>'):
            with self.subTest(document=document[:20]):
                with self.assertRaises(ValueError):
                    safe_xml.fromstring(document)

    def test_a_file_is_read_the_same_way(self):
        with tempfile.TemporaryDirectory() as folder:
            good, bad = Path(folder, 'good.xml'), Path(folder, 'bad.xml')
            good.write_bytes(TAGS)
            bad.write_bytes(BOMB)
            self.assertEqual(safe_xml.parse(good).getroot().tag, 'Tags')
            with self.assertRaises(ValueError):
                safe_xml.parse(bad)

    def test_malformed_xml_still_reports_as_a_parse_error(self):
        with self.assertRaises(ElementTree.ParseError):
            safe_xml.fromstring(b'<Tags><Tag>')


class CatalogRedirectTests(unittest.TestCase):
    def redirect(self, start, target):
        handler = library_metadata.StayOnServer()
        request = urllib.request.Request(  # noqa: S310 - never sent
            start, headers={'Authorization': 'Bearer secret'})
        return handler.redirect_request(request, None, 302, 'Found', {}, target)

    def test_a_redirect_within_the_same_secure_server_is_followed(self):
        follow = self.redirect('https://api.themoviedb.org/3/search', 'https://api.themoviedb.org/3/other')
        self.assertEqual(follow.full_url, 'https://api.themoviedb.org/3/other')

    def test_a_redirect_to_another_server_is_refused(self):
        with self.assertRaises(urllib.error.HTTPError):
            self.redirect('https://api.themoviedb.org/3/search', 'https://example.org/collect')

    def test_a_redirect_to_plain_http_is_refused(self):
        with self.assertRaises(urllib.error.HTTPError):
            self.redirect('https://api.themoviedb.org/3/search', 'http://api.themoviedb.org/3/search')

    def test_a_request_to_a_plain_http_root_is_refused_before_anything_is_sent(self):
        with self.assertRaises(ValueError):
            library_metadata.catalog_json('http://itunes.apple.com', '/search')


class NoAssertAsCheckTests(unittest.TestCase):
    def test_flac_removal_has_no_assert_statements(self):
        # Python drops asserts under -O; one of these carried the call that does the work (P40).
        tree = ast.parse(Path(flac_removal.__file__).read_text(encoding='utf-8'))
        self.assertEqual([node.lineno for node in ast.walk(tree) if isinstance(node, ast.Assert)], [])

    def test_a_failed_check_stops_with_a_plain_message(self):
        flac_removal.require(True, 'fine')
        with self.assertRaisesRegex(RuntimeError, 'FLAC track stopped: the size is wrong'):
            flac_removal.require(False, 'the size is wrong')


if __name__ == '__main__':
    unittest.main()
