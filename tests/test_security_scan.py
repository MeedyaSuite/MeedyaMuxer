# Checks for the faults the P40 security scans found (docs/plans/security-scan-report.md).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Small and fast: no media files, no network, nothing written outside a temporary folder."""
# Path: object-style file paths that work from any current folder.
from pathlib import Path  # object-style file paths
# sys: edits the import search path.
import sys
# ast parses Python source into a syntax tree, used to look for assert statements.
import ast
# tempfile: scratch folders that delete themselves.
import tempfile
# unittest: the standard test framework.
import unittest
# urllib.error provides HTTPError, which a refused redirect raises.
import urllib.error
# urllib.request builds the Request objects handed to the redirect handler.
import urllib.request
# ElementTree.ParseError is what a plainly malformed XML document must still raise.
from xml.etree import ElementTree

# Put src/ on the import path so the worker modules load without installing anything.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# The module under test for the FLAC check helper and the no-assert rule.
import flac_removal
# The module under test for catalog web requests and their redirect handler.
import library_metadata
# The module under test: an XML reader that refuses entity declarations.
import safe_xml

# A Matroska tags file as mkvmerge writes it, with its harmless DOCTYPE line pointing at a DTD file. The &amp; is a
# normal escaped ampersand and must come back as '&'.
TAGS = (b'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE Tags SYSTEM "matroskatags.dtd">\n'
        b'<Tags><Tag><Simple><Name>TITLE</Name><String>A &amp; B</String></Simple></Tag></Tags>')
# A "billion laughs" style document: entity b expands to eight copies of entity a, so nesting more levels would
# explode in memory. It must be refused, not expanded.
BOMB = (b'<?xml version="1.0"?><!DOCTYPE Tags [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;">]>'
        b'<Tags><Tag>&b;</Tag></Tags>')


# Protects the safe XML reader that every tags, chapters and catalog file goes through (P40 security scan): it must
# accept the harmless DOCTYPE line MKVToolNix writes but refuse entity declarations, which can be used to blow up
# memory. A failure means either good files are rejected or the reader is open to entity-expansion attacks.
class SafeXmlTests(unittest.TestCase):
    # Scenario: a real mkvmerge tags file with a DOCTYPE line. Failure: normal files stop loading, or the text is
    # not decoded properly.
    def test_mkvtoolnix_document_type_line_is_accepted(self):
        # Parse the bytes with the safe reader.
        root = safe_xml.fromstring(TAGS)
        # The path Tag/Simple/String must hold the unescaped text.
        self.assertEqual(root.findtext('Tag/Simple/String'), 'A & B')

    # Scenario: the reader gets a str rather than bytes. Failure: callers holding text would crash.
    def test_text_as_well_as_bytes(self):
        # A text document parses and the root element name is kept.
        self.assertEqual(safe_xml.fromstring('<Chapters/>').tag, 'Chapters')

    # Scenario: three documents that declare entities (a bomb, the same bomb as UTF-16, and a parameter entity).
    # Failure: an entity declaration gets through, so an attacker's file could expand without limit; the UTF-16 case
    # catches a check that only looks at plain ASCII bytes.
    def test_entity_declarations_are_refused(self):
        # The bomb as UTF-8, as UTF-16 (decode then re-encode), and a short parameter-entity declaration.
        for document in (BOMB, BOMB.decode().encode('utf-16'),
                         b'<!DOCTYPE a [<!ENTITY % p "q">]><a/>'):
            # Label each case by its first 20 bytes in the report.
            with self.subTest(document=document[:20]):
                # Each must raise ValueError.
                with self.assertRaises(ValueError):
                    # Parsing this hostile document must raise.
                    safe_xml.fromstring(document)

    # Scenario: the same two documents are read from files with parse(). Failure: the file path skips the safety
    # check that the in-memory path has.
    def test_a_file_is_read_the_same_way(self):
        # Scratch folder, removed at the end.
        with tempfile.TemporaryDirectory() as folder:
            # One good file and one bomb file in it.
            good, bad = Path(folder, 'good.xml'), Path(folder, 'bad.xml')
            # Write the good tags document.
            good.write_bytes(TAGS)
            # Write the bomb document.
            bad.write_bytes(BOMB)
            # The good file parses; getroot returns its top element.
            self.assertEqual(safe_xml.parse(good).getroot().tag, 'Tags')
            # The bomb file must be refused.
            with self.assertRaises(ValueError):
                # Parsing the bomb file must raise.
                safe_xml.parse(bad)

    # Scenario: truncated XML. Failure: callers that catch ParseError for broken files would miss the error because
    # the safe reader changed its type.
    def test_malformed_xml_still_reports_as_a_parse_error(self):
        # An unclosed element must raise the standard ParseError.
        with self.assertRaises(ElementTree.ParseError):
            # Parse the broken text; ParseError is expected.
            safe_xml.fromstring(b'<Tags><Tag>')


# Protects the redirect rule of the movie and television catalog requests: a redirect may only stay on the same
# secure (https) server, so the API key in the Authorization header is never sent to another host or in clear text.
# A failure means the key could leak through a redirect.
class CatalogRedirectTests(unittest.TestCase):
    # Ask the redirect handler what it would do, without any network use. Inputs: the first address and the address
    # the server redirects to. Returns the follow-up request, or raises HTTPError when the redirect is refused.
    def redirect(self, start, target):
        # The handler class from library_metadata that limits redirects.
        handler = library_metadata.StayOnServer()
        # A request carrying a secret header, as a real catalog call would.
        request = urllib.request.Request(  # noqa: S310 - never sent
            start, headers={'Authorization': 'Bearer secret'})
        # Simulate a 302 "Found" answer pointing at the target; the None is the unused response file object.
        return handler.redirect_request(request, None, 302, 'Found', {}, target)

    # Scenario: https redirect inside the same host. Failure: normal catalog redirects would break.
    def test_a_redirect_within_the_same_secure_server_is_followed(self):
        # Redirect between two paths of the same https host.
        follow = self.redirect('https://api.themoviedb.org/3/search', 'https://api.themoviedb.org/3/other')
        # The follow-up request must go to the new address.
        self.assertEqual(follow.full_url, 'https://api.themoviedb.org/3/other')

    # Scenario: redirect to another host. Failure: the Authorization key would be sent to a stranger.
    def test_a_redirect_to_another_server_is_refused(self):
        # Must raise HTTPError.
        with self.assertRaises(urllib.error.HTTPError):
            # Follow the redirect to another host; it must raise.
            self.redirect('https://api.themoviedb.org/3/search', 'https://example.org/collect')

    # Scenario: redirect from https to http on the same host. Failure: the key would travel unencrypted.
    def test_a_redirect_to_plain_http_is_refused(self):
        # Must raise HTTPError.
        with self.assertRaises(urllib.error.HTTPError):
            # Follow the redirect that downgrades to http; it must raise.
            self.redirect('https://api.themoviedb.org/3/search', 'http://api.themoviedb.org/3/search')

    # Scenario: the caller supplies an http root address. Failure: a request would be sent over plain http. The
    # ValueError must come before any network use, which is why no network is needed here.
    def test_a_request_to_a_plain_http_root_is_refused_before_anything_is_sent(self):
        # catalog_json must raise ValueError for a non-https root.
        with self.assertRaises(ValueError):
            # Ask for a plain-http root; the request must be refused before it is sent.
            library_metadata.catalog_json('http://itunes.apple.com', '/search')


# Protects the rule that the FLAC removal code uses explicit checks, not assert statements, because Python drops
# asserts when run with -O. A failure means a safety check could silently vanish in an optimised run.
class NoAssertAsCheckTests(unittest.TestCase):
    # Scenario: read flac_removal.py's own source and look for assert nodes. Failure: someone added an assert
    # again; the list of their line numbers shows where.
    def test_flac_removal_has_no_assert_statements(self):
        # Python drops asserts under -O; one of these carried the call that does the work (P40).
        tree = ast.parse(Path(flac_removal.__file__).read_text(encoding='utf-8'))
        # Walk every node of the tree and list the line numbers of Assert nodes; the list must be empty.
        self.assertEqual([node.lineno for node in ast.walk(tree) if isinstance(node, ast.Assert)], [])

    # Scenario: require() with a true and a false condition. Failure: a failed check does not stop the job, or its
    # message loses the plain "FLAC track stopped:" wording the user sees.
    def test_a_failed_check_stops_with_a_plain_message(self):
        # A true condition must pass silently.
        flac_removal.require(True, 'fine')
        # A false one must raise RuntimeError with the prefixed message.
        with self.assertRaisesRegex(RuntimeError, 'FLAC track stopped: the size is wrong'):
            # Call require with a false condition and the message.
            flac_removal.require(False, 'the size is wrong')


# Run the tests when this file is started directly.
if __name__ == '__main__':
    # Hand over to unittest's runner.
    unittest.main()
