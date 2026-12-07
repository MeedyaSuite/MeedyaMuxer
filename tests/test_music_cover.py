# Checks the Cover Art Archive step of the music lookup (#391, D-129 to D-131, D-246): which picture, which hosts, which limits.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Recorded (hand-written) answers and a fake opener: no test calls the network (a guard makes any real connection fail)."""
import io
import json
import socket
import subprocess
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'tests'))
import image_rules
import library_metadata as library
import media_fixtures as media
import music_catalog as mb

RELEASE = '00000302-0000-4000-8000-000000000302'
BASE = 'https://coverartarchive.org/release/' + RELEASE + '/'
LISTING = json.loads((ROOT / 'tests' / 'catalog_responses' / 'musicbrainz_cover_listing.json').read_text(encoding='utf-8'))


class Answer(io.BytesIO):
    def __init__(self, body, final):
        super().__init__(body)
        self.final = final

    def geturl(self):
        return self.final

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class FakeOpener:
    """Answers by address: bytes (or (bytes, final address) to pretend a redirect) or an HTTP status number."""
    def __init__(self, answers):
        self.answers, self.requests = answers, []

    def open(self, request, timeout=None):
        self.requests.append(request)
        url = request.full_url
        answer = self.answers[url]
        if isinstance(answer, int):
            raise urllib.error.HTTPError(url, answer, 'status', {}, None)
        body, final = answer if isinstance(answer, tuple) else (answer, url)
        return Answer(body, final)


class NoNetwork(unittest.TestCase):
    def setUp(self):
        def refuse(*args, **kwargs):
            raise AssertionError('a test tried to open a real network connection')
        patcher = patch.object(socket.socket, 'connect', refuse)
        patcher.start()
        self.addCleanup(patcher.stop)


class HostTests(NoNetwork):
    def test_hosts(self):
        for host in ('coverartarchive.org', 'archive.org', 'ia800000.us.archive.org', 's3.us.archive.org'):
            self.assertTrue(library.cover_archive_host(host), host)
        for host in ('evilarchive.org', 'archive.org.evil.example', 'coverartarchive.org.evil.example', '', None, 'notarchive.org'):
            self.assertFalse(library.cover_archive_host(host), host)

    def test_addresses(self):
        allowed = library.artwork_address_allowed
        self.assertTrue(allowed('https://coverartarchive.org/release/x/front'))
        self.assertTrue(allowed('https://ia800000.us.archive.org/1/items/mbid-x/mbid-x-1.jpg'))
        self.assertTrue(allowed('https://image.tmdb.org/t/p/w1280/a.jpg'))
        self.assertFalse(allowed('http://coverartarchive.org/x'))
        self.assertFalse(allowed('https://user:pass@archive.org/x'))
        self.assertFalse(allowed('https://archive.org:8443/x'))
        self.assertFalse(allowed('https://evilarchive.org/x'))

    def test_redirect_hops_are_checked(self):
        handler = library.StayOnArtworkHosts()
        request = urllib.request.Request(BASE + 'front')
        follow = lambda url: handler.redirect_request(request, io.BytesIO(), 307, 'Temporary Redirect', {}, url)
        # The documented chain: the archive, then the Internet Archive, then one of its servers.
        self.assertEqual(follow('https://archive.org/download/mbid-x/a.jpg').full_url, 'https://archive.org/download/mbid-x/a.jpg')
        self.assertEqual(follow('https://ia800000.us.archive.org/x.jpg').full_url, 'https://ia800000.us.archive.org/x.jpg')
        # The documentation shows plain http for its own hosts: followed as https.
        self.assertEqual(follow('http://archive.org/download/mbid-x/a.jpg').full_url, 'https://archive.org/download/mbid-x/a.jpg')
        for bad in ('https://evil.example/a.jpg', 'http://evil.example/a.jpg', 'https://evilarchive.org/a.jpg',
                    'https://user@archive.org/a.jpg', 'ftp://archive.org/a.jpg'):
            with self.assertRaises(urllib.error.HTTPError, msg=bad):
                follow(bad)


class FrontTests(NoNetwork):
    def test_the_front_is_chosen_and_addresses_become_https(self):
        original, smaller = mb.cover_front(LISTING)
        self.assertEqual(original, BASE + '111.jpg')
        self.assertEqual(smaller, BASE + '111-1200.jpg')

    def test_a_listing_with_no_front_gives_nothing(self):
        self.assertEqual(mb.cover_front({'images': [{'front': False, 'types': ['Back'], 'image': 'x'}]}), (None, None))
        self.assertEqual(mb.cover_front({'images': 'oops'}), (None, None))
        self.assertEqual(mb.cover_front([]), (None, None))

    def test_a_front_typed_but_not_marked_is_used(self):
        listing = {'images': [{'front': False, 'types': ['Front'], 'image': 'http://coverartarchive.org/a.jpg'}]}
        self.assertEqual(mb.cover_front(listing)[0], 'https://coverartarchive.org/a.jpg')


@unittest.skipUnless(media.FFMPEG, 'FFmpeg is needed to make the pictures')
class CoverTests(NoNetwork):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        path = Path(cls.folder.name) / 'c.jpg'
        subprocess.run([media.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=c=red:s=64x48', '-frames:v', '1', str(path)],
                       check=True)
        cls.small = path.read_bytes()

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def answers(self, **more):
        base = {BASE: json.dumps(LISTING).encode(), BASE + '111.jpg': self.small, BASE + '111-1200.jpg': self.small}
        base.update(more)
        return base

    def test_the_original_is_used_and_the_header_names_the_app(self):
        opener = FakeOpener(self.answers())
        data, lines = mb.music_cover(RELEASE, opener=opener)
        self.assertEqual(data[:2], b'\xff\xd8')
        self.assertIn('original', lines[0])
        self.assertEqual([r.full_url for r in opener.requests], [BASE, BASE + '111.jpg'])
        for request in opener.requests:
            self.assertEqual(request.get_header('User-agent'), mb.user_agent())

    def test_an_oversized_original_falls_back_once_to_1200(self):
        big = b'\xff\xd8\xff' + b'0' * (16 * 1024 * 1024 + 10)
        opener = FakeOpener(self.answers(**{BASE + '111.jpg': big}))
        data, lines = mb.music_cover(RELEASE, opener=opener)
        self.assertIsNotNone(data)
        self.assertIn('1200 pixel', lines[0])
        self.assertTrue(any('the original picture was not used (The catalog artwork is too large' in line for line in lines), lines)
        self.assertEqual([r.full_url for r in opener.requests][-1], BASE + '111-1200.jpg')

    def test_a_picture_the_rules_refuse_falls_back_once(self):
        calls = []

        def front_cover(raw):
            calls.append(raw)
            if len(calls) == 1:
                raise image_rules.PictureRefused('This picture is 6000 pixels wide.')
            return raw, ['kept']
        opener = FakeOpener(self.answers())
        data, lines = mb.music_cover(RELEASE, opener=opener, front_cover=front_cover)
        self.assertEqual(len(calls), 2)
        self.assertIsNotNone(data)
        self.assertIn('1200 pixel', lines[0])

    def test_both_refused_means_no_cover_and_no_error(self):
        def front_cover(raw):
            raise image_rules.PictureRefused('Too big.')
        data, lines = mb.music_cover(RELEASE, opener=FakeOpener(self.answers()), front_cover=front_cover)
        self.assertIsNone(data)
        self.assertIn('No cover was written', lines[0])

    def test_a_redirect_to_another_host_is_refused(self):
        evil = 'https://evil.example/111.jpg'
        opener = FakeOpener(self.answers(**{BASE + '111.jpg': (self.small, evil), BASE + '111-1200.jpg': (self.small, evil)}))
        data, lines = mb.music_cover(RELEASE, opener=opener)
        self.assertIsNone(data)
        self.assertIn('redirected outside', lines[0])

    def test_a_listing_redirected_elsewhere_is_refused(self):
        opener = FakeOpener({BASE: (json.dumps(LISTING).encode(), 'https://evil.example/index.json')})
        data, lines = mb.music_cover(RELEASE, opener=opener)
        self.assertIsNone(data)
        self.assertIn('redirected outside', lines[0])

    def test_no_cover_art_is_an_ordinary_answer(self):
        data, lines = mb.music_cover(RELEASE, opener=FakeOpener({BASE: 404}))
        self.assertEqual((data, lines), (None, ['Cover: the Cover Art Archive has no cover for this release.']))

    def test_a_server_error_or_bad_json_never_raises(self):
        self.assertIsNone(mb.music_cover(RELEASE, opener=FakeOpener({BASE: 503}))[0])
        self.assertIsNone(mb.music_cover(RELEASE, opener=FakeOpener({BASE: b'not json'}))[0])

    def test_a_bad_release_id_is_never_put_in_an_address(self):
        opener = FakeOpener({})
        self.assertIsNone(mb.music_cover('../../etc', opener=opener)[0])
        self.assertEqual(opener.requests, [])

    def test_a_download_that_is_not_a_picture_is_refused(self):
        opener = FakeOpener(self.answers(**{BASE + '111.jpg': b'<html>nope</html>', BASE + '111-1200.jpg': b'<html>nope</html>'}))
        data, lines = mb.music_cover(RELEASE, opener=opener)
        self.assertIsNone(data)
        self.assertIn('JPEG or PNG', lines[0])


if __name__ == '__main__':
    unittest.main()
