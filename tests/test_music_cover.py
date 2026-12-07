# Checks the Cover Art Archive step of the music lookup (#391, D-129 to D-131, D-246): which picture, which hosts, which limits.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Recorded (hand-written) answers and a fake opener: no test calls the network (a guard makes any real connection fail)."""
# Standard library: BytesIO gives the fake HTTP answer a file-like body.
import io
# json builds and parses the recorded cover listing.
import json
# socket is patched so any real connection attempt fails the test.
import socket
# subprocess runs FFmpeg once to make a tiny real JPEG.
import subprocess
# sys.path is edited below so the project's own modules can be imported.
import sys
# tempfile holds the generated JPEG in a throwaway folder.
import tempfile
# unittest is the test framework (run with python3 -m unittest).
import unittest
# urllib.error supplies HTTPError, which the fake opener raises for status numbers.
import urllib.error
# urllib.request supplies Request objects and the redirect handler base class.
import urllib.request
# Path is used to find the repository root and the recorded files.
from pathlib import Path
# patch swaps socket.socket.connect for a refusing function during each test.
from unittest.mock import patch

# The repository root: this file is tests/<name>.py, so parents[1] is the folder above tests.
ROOT = Path(__file__).resolve().parents[1]
# Put src first on the import path so the real modules under test are found.
sys.path.insert(0, str(ROOT / 'src'))
# Put tests on the path too, for the shared media_fixtures helper.
sys.path.insert(0, str(ROOT / 'tests'))
# Picture rules: PictureRefused and front_cover, the size and format checks for a cover.
import image_rules
# library_metadata holds the allowed-host checks and the redirect handler for artwork.
import library_metadata as library
# media_fixtures finds FFmpeg (media.FFMPEG is None when it is missing).
import media_fixtures as media
# music_catalog is the module under test: cover_front and music_cover.
import music_catalog as mb

# A made-up MusicBrainz release ID in the valid UUID shape (all digits, so it is obviously not real).
RELEASE = '00000302-0000-4000-8000-000000000302'
# The address the lookup must request first: the release's listing on the Cover Art Archive (trailing slash included).
BASE = 'https://coverartarchive.org/release/' + RELEASE + '/'
# A hand-written copy of a Cover Art Archive listing, read once at import time (no network).
LISTING = json.loads((ROOT / 'tests' / 'catalog_responses' / 'musicbrainz_cover_listing.json').read_text(encoding='utf-8'))


# A fake HTTP response: bytes you can read, plus a final address (what a redirect ended at) and with-statement support.
# It exists because music_cover reads the body and checks geturl() to detect redirects off the allowed hosts.
class Answer(io.BytesIO):
    # Takes the body bytes and the address the fake request ended on.
    def __init__(self, body, final):
        # BytesIO stores the body so read() behaves like a real response.
        super().__init__(body)
        # Keep the final address for geturl() to report.
        self.final = final

    # urllib responses report where they ended up; music_cover compares this against the allowed hosts.
    def geturl(self):
        # Return the pretend final address.
        return self.final

    # Real responses are used in with-statements; return self so the body stays readable.
    def __enter__(self):
        # Hand back the same object.
        return self

    # Leaving the with-block: return False so no exception is swallowed.
    def __exit__(self, *args):
        # False means errors inside the block still propagate.
        return False


# A fake URL opener. Each test lists answers by address, so the code under test never touches the network,
# and every request it made is kept in .requests so tests can check the order and the headers.
class FakeOpener:
    """Answers by address: bytes (or (bytes, final address) to pretend a redirect) or an HTTP status number."""
    # answers maps address to bytes, (bytes, final address), or an HTTP status number.
    def __init__(self, answers):
        # Store the answers and start an empty list of the requests seen.
        self.answers, self.requests = answers, []

    # Same signature as urllib's opener.open, so music_cover can use it unchanged.
    def open(self, request, timeout=None):
        # Remember the request for later assertions.
        self.requests.append(request)
        # The address asked for, as a string.
        url = request.full_url
        # Look the address up; a KeyError here means the code asked for an address the test did not expect.
        answer = self.answers[url]
        # A bare number stands for an HTTP error status.
        if isinstance(answer, int):
            # Raise the same error urllib raises for a 404, 503 and so on.
            raise urllib.error.HTTPError(url, answer, 'status', {}, None)
        # A tuple means (body, final address) to pretend a redirect; otherwise the final address is the one asked for.
        body, final = answer if isinstance(answer, tuple) else (answer, url)
        # Return the fake response.
        return Answer(body, final)


# Base class for every test here: it makes any real network connection fail loudly, so a mistake can never reach the internet.
class NoNetwork(unittest.TestCase):
    # Runs before each test.
    def setUp(self):
        # The replacement for socket connect.
        def refuse(*args, **kwargs):
            # Fail the test with a clear message if anything tries to open a real connection.
            raise AssertionError('a test tried to open a real network connection')
        # Swap socket.socket.connect for the refusing function.
        patcher = patch.object(socket.socket, 'connect', refuse)
        # Start the patch now.
        patcher.start()
        # addCleanup undoes the patch after the test even if it fails.
        self.addCleanup(patcher.stop)


# Protects the rule that only Cover Art Archive and Internet Archive hosts, over HTTPS, are ever fetched or followed.
# Without it a crafted listing or redirect could make the app fetch from, or send the app's requests to, any other server.
class HostTests(NoNetwork):
    # Scenario: check the host-name test with good and look-alike names. A failure means a look-alike host (evilarchive.org) would be trusted.
    def test_hosts(self):
        # The archive itself, the Internet Archive and its numbered servers must all be accepted.
        for host in ('coverartarchive.org', 'archive.org', 'ia800000.us.archive.org', 's3.us.archive.org'):
            # Each good host must be accepted; the host name is the failure message.
            self.assertTrue(library.cover_archive_host(host), host)
        # Look-alikes (suffix tricks, the real name as a prefix of an evil domain), an empty name and None must all be rejected.
        for host in ('evilarchive.org', 'archive.org.evil.example', 'coverartarchive.org.evil.example', '', None, 'notarchive.org'):
            # Each bad host must be rejected.
            self.assertFalse(library.cover_archive_host(host), host)

    # Scenario: whole addresses, not just host names. A failure means a plain-http, credentialed or odd-port address would be fetched.
    def test_addresses(self):
        # Short alias for the function under test.
        allowed = library.artwork_address_allowed
        # A Cover Art Archive HTTPS address is allowed.
        self.assertTrue(allowed('https://coverartarchive.org/release/x/front'))
        # A numbered Internet Archive server is allowed (the archive redirects there).
        self.assertTrue(allowed('https://ia800000.us.archive.org/1/items/mbid-x/mbid-x-1.jpg'))
        # The film-artwork host is allowed by the same function (shared with other lookups).
        self.assertTrue(allowed('https://image.tmdb.org/t/p/w1280/a.jpg'))
        # Plain http is refused.
        self.assertFalse(allowed('http://coverartarchive.org/x'))
        # An address with a user name and password is refused.
        self.assertFalse(allowed('https://user:pass@archive.org/x'))
        # A non-standard port is refused.
        self.assertFalse(allowed('https://archive.org:8443/x'))
        # A look-alike host is refused.
        self.assertFalse(allowed('https://evilarchive.org/x'))

    # Scenario: feed the redirect handler a series of next addresses. A failure means a redirect could carry the download off the allowed hosts.
    def test_redirect_hops_are_checked(self):
        # Create the redirect handler used for artwork downloads.
        handler = library.StayOnArtworkHosts()
        # The original request the redirect pretends to follow.
        request = urllib.request.Request(BASE + 'front')
        # A helper that asks the handler where a 307 redirect to the given address would go; it returns the new request or raises HTTPError.
        follow = lambda url: handler.redirect_request(request, io.BytesIO(), 307, 'Temporary Redirect', {}, url)
        # The documented chain: the archive, then the Internet Archive, then one of its servers.
        # The archive is allowed.
        self.assertEqual(follow('https://archive.org/download/mbid-x/a.jpg').full_url, 'https://archive.org/download/mbid-x/a.jpg')
        # One of the Internet Archive's own servers is allowed.
        self.assertEqual(follow('https://ia800000.us.archive.org/x.jpg').full_url, 'https://ia800000.us.archive.org/x.jpg')
        # The documentation shows plain http for its own hosts: followed as https.
        # Plain http on an allowed host is upgraded to https, not refused.
        self.assertEqual(follow('http://archive.org/download/mbid-x/a.jpg').full_url, 'https://archive.org/download/mbid-x/a.jpg')
        # These must all be refused: another site, plain http elsewhere, a look-alike, an address with a user name, and a non-http scheme.
        for bad in ('https://evil.example/a.jpg', 'http://evil.example/a.jpg', 'https://evilarchive.org/a.jpg',
                    'https://user@archive.org/a.jpg', 'ftp://archive.org/a.jpg'):
            # Each one must raise HTTPError; msg names the address if it does not.
            with self.assertRaises(urllib.error.HTTPError, msg=bad):
                # Ask the handler to follow it.
                follow(bad)


# Protects front-picture selection: which image in a listing is taken and that its addresses are made https.
# A failure would mean a back cover or a plain-http address is used.
class FrontTests(NoNetwork):
    # Scenario: the recorded listing; the marked front must give the original and the 1200 pixel address, both https.
    def test_the_front_is_chosen_and_addresses_become_https(self):
        # Ask for the front pair (original, smaller).
        original, smaller = mb.cover_front(LISTING)
        # The original must be the front image's address.
        self.assertEqual(original, BASE + '111.jpg')
        # The smaller one must come from the 1200 entry of the thumbnails.
        self.assertEqual(smaller, BASE + '111-1200.jpg')

    # Scenario: a listing with no front, a damaged one, and a list instead of an object. A failure means the code would crash or invent a cover.
    def test_a_listing_with_no_front_gives_nothing(self):
        # A back cover that is not marked front gives nothing.
        self.assertEqual(mb.cover_front({'images': [{'front': False, 'types': ['Back'], 'image': 'x'}]}), (None, None))
        # Images that are not a list gives nothing, without raising.
        self.assertEqual(mb.cover_front({'images': 'oops'}), (None, None))
        # A listing that is not an object gives nothing, without raising.
        self.assertEqual(mb.cover_front([]), (None, None))

    # Scenario: the image is typed Front but not marked as front, and its address is plain http. A failure means such a cover would be ignored or fetched over http.
    def test_a_front_typed_but_not_marked_is_used(self):
        # Build the small listing inline.
        listing = {'images': [{'front': False, 'types': ['Front'], 'image': 'http://coverartarchive.org/a.jpg'}]}
        # The http address must be turned into https.
        self.assertEqual(mb.cover_front(listing)[0], 'https://coverartarchive.org/a.jpg')


# Protects the whole cover download: size limits, the one fallback to the 1200 pixel copy, refusal of outside redirects, and that no problem ever raises.
# All of it with a fake opener, so nothing is fetched.
# Skip these tests when FFmpeg is not installed, because they need a real picture to pass the picture rules.
@unittest.skipUnless(media.FFMPEG, 'FFmpeg is needed to make the pictures')
class CoverTests(NoNetwork):
    # Runs once for the class.
    @classmethod
    # Build the shared picture once, because making it with FFmpeg is slow.
    def setUpClass(cls):
        # A throwaway folder that lives as long as the class.
        cls.folder = tempfile.TemporaryDirectory()
        # Where the picture file goes.
        path = Path(cls.folder.name) / 'c.jpg'
        # Ask FFmpeg for one frame of solid red, 64 by 48 pixels, as a JPEG (lavfi color source).
        subprocess.run([media.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=c=red:s=64x48', '-frames:v', '1', str(path)],
                       # check=True raises if FFmpeg fails, so a broken setup is not hidden.
                       check=True)
        # Keep the JPEG bytes for the fake answers.
        cls.small = path.read_bytes()

    # Runs once after the class.
    @classmethod
    # Runs once after the last test.
    def tearDownClass(cls):
        # Delete the throwaway folder.
        cls.folder.cleanup()

    # Build the fake answers a normal release would get; tests override single entries.
    def answers(self, **more):
        # The listing, the original and the 1200 pixel copy, each answered with the small picture.
        base = {BASE: json.dumps(LISTING).encode(), BASE + '111.jpg': self.small, BASE + '111-1200.jpg': self.small}
        # Replace or add the entries a test wants to change.
        base.update(more)
        # Hand the finished table back.
        return base

    # Scenario: normal run. The original is downloaded, the result is a JPEG, and every request names the app in its User-Agent header.
    # A failure means the wrong picture or an unidentified client.
    def test_the_original_is_used_and_the_header_names_the_app(self):
        # Fake opener with the normal answers.
        opener = FakeOpener(self.answers())
        # Run the real lookup with the fake opener.
        data, lines = mb.music_cover(RELEASE, opener=opener)
        # A JPEG starts with the bytes FF D8.
        self.assertEqual(data[:2], b'\xff\xd8')
        # The first report line says the original was used.
        self.assertIn('original', lines[0])
        # Exactly two requests: the listing, then the original (no needless fallback).
        self.assertEqual([r.full_url for r in opener.requests], [BASE, BASE + '111.jpg'])
        # Check every request.
        for request in opener.requests:
            # Each carries the app's User-Agent (so the service can tell which app is calling).
            self.assertEqual(request.get_header('User-agent'), mb.user_agent())

    # Scenario: the original is over the 16 MiB limit. A failure means a huge download would be used or the fallback would not happen.
    def test_an_oversized_original_falls_back_once_to_1200(self):
        # A fake body just over 16 MiB that starts like a JPEG.
        big = b'\xff\xd8\xff' + b'0' * (16 * 1024 * 1024 + 10)
        # Answer the original with the oversized body.
        opener = FakeOpener(self.answers(**{BASE + '111.jpg': big}))
        # Run the lookup.
        data, lines = mb.music_cover(RELEASE, opener=opener)
        # A cover must still come back (from the fallback).
        self.assertIsNotNone(data)
        # The report says the 1200 pixel copy was used.
        self.assertIn('1200 pixel', lines[0])
        # The report also explains why the original was skipped.
        self.assertTrue(any('the original picture was not used (The catalog artwork is too large' in line for line in lines), lines)
        # The last request must be the 1200 pixel copy: one fallback, not more.
        self.assertEqual([r.full_url for r in opener.requests][-1], BASE + '111-1200.jpg')

    # Scenario: the picture rules refuse the original (6000 pixels wide) but accept the second try. A failure means no fallback, or more than one.
    def test_a_picture_the_rules_refuse_falls_back_once(self):
        # Record every picture handed to the rules.
        calls = []

        # A stand-in for the picture rules.
        def front_cover(raw):
            # Note the picture it was asked about.
            calls.append(raw)
            # Only the first call refuses.
            if len(calls) == 1:
                # Raise the refusal the real rules raise.
                raise image_rules.PictureRefused('This picture is 6000 pixels wide.')
            # Later calls accept, returning the bytes and a report line.
            return raw, ['kept']
        # Fake opener with the normal answers.
        opener = FakeOpener(self.answers())
        # Pass the stand-in as front_cover so the real rules are bypassed.
        data, lines = mb.music_cover(RELEASE, opener=opener, front_cover=front_cover)
        # Exactly two pictures were judged: original, then the 1200 pixel copy.
        self.assertEqual(len(calls), 2)
        # A cover came back.
        self.assertIsNotNone(data)
        # The report says the smaller copy was used.
        self.assertIn('1200 pixel', lines[0])

    # Scenario: the rules refuse both pictures. The expected result is no cover and a plain message, not an exception.
    def test_both_refused_means_no_cover_and_no_error(self):
        # A stand-in that always refuses.
        def front_cover(raw):
            # Raise the refusal error.
            raise image_rules.PictureRefused('Too big.')
        # Run the lookup with the always-refusing rules.
        data, lines = mb.music_cover(RELEASE, opener=FakeOpener(self.answers()), front_cover=front_cover)
        # No cover bytes.
        self.assertIsNone(data)
        # The report says no cover was written.
        self.assertIn('No cover was written', lines[0])

    # Scenario: the picture download ends on a different host. A failure means a hijacked redirect could supply the cover.
    def test_a_redirect_to_another_host_is_refused(self):
        # The foreign address the fake redirect ends at.
        evil = 'https://evil.example/111.jpg'
        # Both the original and the smaller copy appear to redirect there.
        opener = FakeOpener(self.answers(**{BASE + '111.jpg': (self.small, evil), BASE + '111-1200.jpg': (self.small, evil)}))
        # Run the lookup.
        data, lines = mb.music_cover(RELEASE, opener=opener)
        # Nothing is used.
        self.assertIsNone(data)
        # The report names the redirect as the reason.
        self.assertIn('redirected outside', lines[0])

    # Scenario: even the listing is redirected off-site. A failure means a bad listing would be trusted.
    def test_a_listing_redirected_elsewhere_is_refused(self):
        # Only the listing is answered, with a foreign final address.
        opener = FakeOpener({BASE: (json.dumps(LISTING).encode(), 'https://evil.example/index.json')})
        # Run the lookup.
        data, lines = mb.music_cover(RELEASE, opener=opener)
        # No cover.
        self.assertIsNone(data)
        # The report names the redirect.
        self.assertIn('redirected outside', lines[0])

    # Scenario: the archive answers 404. That is a normal case (many releases have no art), so the answer is exact and quiet.
    def test_no_cover_art_is_an_ordinary_answer(self):
        # Run the lookup against a 404 listing.
        data, lines = mb.music_cover(RELEASE, opener=FakeOpener({BASE: 404}))
        # No data, and exactly this one report line.
        self.assertEqual((data, lines), (None, ['Cover: the Cover Art Archive has no cover for this release.']))

    # Scenario: a 503 and a body that is not JSON. A failure means one bad server answer would crash the lookup.
    def test_a_server_error_or_bad_json_never_raises(self):
        # A 503 gives no cover and no exception.
        self.assertIsNone(mb.music_cover(RELEASE, opener=FakeOpener({BASE: 503}))[0])
        # Bad JSON gives no cover and no exception.
        self.assertIsNone(mb.music_cover(RELEASE, opener=FakeOpener({BASE: b'not json'}))[0])

    # Scenario: a release ID that is a path trick. A failure means untrusted text could be built into a web address.
    def test_a_bad_release_id_is_never_put_in_an_address(self):
        # An opener with no answers, so any request would raise KeyError.
        opener = FakeOpener({})
        # The lookup returns no cover for a path-like ID.
        self.assertIsNone(mb.music_cover('../../etc', opener=opener)[0])
        # No request was made at all.
        self.assertEqual(opener.requests, [])

    # Scenario: both downloads are HTML, not a picture. A failure means a web page could be stored as the cover.
    def test_a_download_that_is_not_a_picture_is_refused(self):
        # Answer both picture addresses with a short HTML page.
        opener = FakeOpener(self.answers(**{BASE + '111.jpg': b'<html>nope</html>', BASE + '111-1200.jpg': b'<html>nope</html>'}))
        # Run the lookup.
        data, lines = mb.music_cover(RELEASE, opener=opener)
        # No cover.
        self.assertIsNone(data)
        # The report says only JPEG or PNG is accepted.
        self.assertIn('JPEG or PNG', lines[0])


# Run the tests when this file is executed directly.
if __name__ == '__main__':
    # unittest.main discovers and runs the classes above.
    unittest.main()
