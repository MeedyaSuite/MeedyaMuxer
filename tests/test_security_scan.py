# Checks for the faults the P40 security scans found (docs/plans/security-scan-report.md).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Small and fast: no media files, no network, nothing written outside a temporary folder."""
from pathlib import Path
import sys
import tempfile
import unittest
from xml.etree import ElementTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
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


if __name__ == '__main__':
    unittest.main()
