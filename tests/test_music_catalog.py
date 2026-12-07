# Checks for the MusicBrainz client: header, one request a second, retry, request cap, query text and answer parsing.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Tests for src/music_catalog.py. Everything runs against hand-written answers in tests/catalog_responses and a fake
opener: no test calls the network (a guard makes any real connection fail the test)."""
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'tools' / 'audit-checks'))
import music_catalog as mb
import check_user_agent

RESPONSES = ROOT / 'tests' / 'catalog_responses'


# One recorded (hand-written) answer, read from disk.
def sample(name):
    return json.loads((RESPONSES / ('musicbrainz_' + name + '.json')).read_text(encoding='utf-8'))


# A stand-in for the address opener: answers from a list and keeps every request it was given.
class FakeOpener:
    def __init__(self, answers):
        # Each answer is a dict (sent as JSON), bytes, or an exception to raise.
        self.answers, self.requests, self.timeouts = list(answers), [], []

    # Same call shape as OpenerDirector.open.
    def open(self, request, timeout=None):
        self.requests.append(request)
        self.timeouts.append(timeout)
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        body = answer if isinstance(answer, bytes) else json.dumps(answer).encode('utf-8')
        return Response(body)


# A response that works in a with-statement and reads like a socket.
class Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


# A limiter that never waits, for tests that are not about timing.
class NoWait:
    def __init__(self):
        self.turns = 0

    def wait_turn(self):
        self.turns += 1


# An HTTP error with a Retry-After header, as the opener raises it.
def http_error(code, retry_after=None):
    headers = {'Retry-After': retry_after} if retry_after is not None else {}
    return urllib.error.HTTPError('https://musicbrainz.org/ws/2/x', code, 'x', headers, io.BytesIO(b''))


# A client with a fake opener, no waiting and a sleep that records its argument.
def client(answers, **options):
    opener = FakeOpener(answers)
    slept = []
    made = mb.MusicClient(opener=opener, limiter=NoWait(), version_text='v0.24.1 · build 73',
                          sleep=slept.append, **options)
    return made, opener, slept


class NoNetwork(unittest.TestCase):
    # Any real connection attempt fails the test, so no test can reach MusicBrainz by accident.
    def setUp(self):
        def refuse(*args, **kwargs):
            raise AssertionError('a test tried to open a real network connection')
        patcher = patch.object(socket.socket, 'connect', refuse)
        patcher.start()
        self.addCleanup(patcher.stop)


class HeaderTests(NoNetwork):
    def test_version_text_becomes_version_and_build(self):
        self.assertEqual(mb.header_version('v0.24.1 · build 73 (built 2026-12-07)'), '0.24.1-build73')
        self.assertEqual(mb.header_version('v0.24.1'), '0.24.1')
        self.assertEqual(mb.header_version(''), '0')
        self.assertEqual(mb.header_version(None), '0')
        # Nothing but the version can reach the header.
        self.assertEqual(mb.header_version('/Users/someone/Music 1.2 build 4'), '1.2-build4')

    def test_user_agent_is_exact(self):
        self.assertEqual(mb.user_agent('v0.24.1 · build 73'),
                         'MeedyaMuxer/0.24.1-build73 ( https://github.com/MeedyaSuite )')
        with patch.dict(os.environ, {'MEEDYA_APP_VERSION': 'v1.2.3 · build 9'}):
            self.assertEqual(mb.user_agent(), 'MeedyaMuxer/1.2.3-build9 ( https://github.com/MeedyaSuite )')
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop('MEEDYA_APP_VERSION', None)
            self.assertEqual(mb.user_agent(), 'MeedyaMuxer/0 ( https://github.com/MeedyaSuite )')

    def test_every_request_carries_exactly_that_agent_and_no_default(self):
        made, opener, _ = client([{'recordings': []}, {'releases': []}, sample('release_lookup')])
        made.search_recordings('Song', 'Artist')
        made.search_releases('Album', 'Artist')
        made.lookup_release('00000302-0000-4000-8000-000000000302')
        self.assertEqual(len(opener.requests), 3)
        for request in opener.requests:
            agent = request.get_header('User-agent')
            self.assertEqual(agent, 'MeedyaMuxer/0.24.1-build73 ( https://github.com/MeedyaSuite )')
            self.assertNotIn('Python', agent)
            self.assertEqual(request.get_header('Accept'), 'application/json')
            self.assertTrue(request.full_url.startswith('https://musicbrainz.org/ws/2/'))
            self.assertIn('fmt=json', request.full_url)
            self.assertEqual(opener.timeouts, [15, 15, 15])

    def test_no_personal_text_in_the_header(self):
        agent = mb.user_agent('v0.24.1')
        self.assertNotIn('@', agent)
        self.assertNotIn(os.path.expanduser('~'), agent)

    def test_audit_passes_on_the_repository_and_catches_a_typed_agent(self):
        self.assertEqual(check_user_agent.scan_repo(ROOT), [])
        typed = "headers = {'User-Agent': 'MeedyaMuxer/1.0 ( https://github.com/MeedyaSuite )'}\n"
        self.assertTrue(check_user_agent.scan_text('src/other.py', typed))
        self.assertTrue(check_user_agent.scan_text('src/Other.swift',
                                                   'r.setValue("x", forHTTPHeaderField: "User-Agent")\n'))
        self.assertTrue(check_user_agent.scan_text('src/music_catalog.py', "h = {'User-Agent': 'x'}\n"))
        self.assertTrue(check_user_agent.scan_text('src/music_catalog.py', "CONTACT_URL = 'mailto:a@b.c'\n"))
        self.assertEqual(check_user_agent.scan_text('src/other.py', '# User-Agent in a comment\n"""User-Agent"""\n'), [])


class LuceneTests(unittest.TestCase):
    # These cases are the ones MeedyaSuite-core's lucene.rs and musicbrainz.rs test, turned into Python.
    def test_escape_bare_terms(self):
        self.assertEqual(mb.escape_lucene('Comfortably Numb'), 'Comfortably Numb')
        self.assertEqual(mb.escape_lucene('(a) [b] {c}'), '\\(a\\) \\[b\\] \\{c\\}')
        self.assertEqual(mb.escape_lucene('+ - ! ^ ~ * ? :'), '\\+ \\- \\! \\^ \\~ \\* \\? \\:')
        self.assertEqual(mb.escape_lucene('say "hi" \\ AC/DC'), 'say \\"hi\\" \\\\ AC\\/DC')
        self.assertEqual(mb.escape_lucene('Rock && Roll'), 'Rock \\&\\& Roll')
        self.assertEqual(mb.escape_lucene('A || B'), 'A \\|\\| B')
        self.assertEqual(mb.escape_lucene(''), '')

    def test_quote_phrase(self):
        self.assertEqual(mb.quote_phrase('Back in Black'), '"Back in Black"')
        self.assertEqual(mb.quote_phrase('Say "Hello"'), '"Say \\"Hello\\""')
        self.assertEqual(mb.quote_phrase('back\\slash'), '"back\\\\slash"')
        self.assertEqual(mb.quote_phrase('end\\"'), '"end\\\\\\""')
        self.assertEqual(mb.quote_phrase(''), '""')
        self.assertEqual(mb.quote_phrase("What's Up? (Remix)"), '"What\'s Up? (Remix)"')
        self.assertEqual(mb.quote_phrase('cats && dogs'), '"cats && dogs"')

    def test_phrase_clause(self):
        self.assertEqual(mb.phrase_clause('recording', 'Bohemian Rhapsody'), 'recording:"Bohemian Rhapsody"')
        self.assertEqual(mb.phrase_clause('artist', 'AC/DC'), 'artist:"AC/DC"')
        self.assertEqual(mb.phrase_clause('recording', ''), 'recording:""')

    def test_strip_trailing_bracket_groups(self):
        strip = mb.strip_trailing_bracket_groups
        self.assertEqual(strip('Comfortably Numb (2011 Remastered Version)'), 'Comfortably Numb')
        self.assertEqual(strip('Song [Live]'), 'Song')
        self.assertEqual(strip('Song (Live) (Remastered)'), 'Song')
        self.assertEqual(strip('Song (Live (Acoustic))'), 'Song')
        self.assertEqual(strip("(I Can't Get No) Satisfaction"), "(I Can't Get No) Satisfaction")
        self.assertEqual(strip('[Intro]'), '[Intro]')
        self.assertEqual(strip('(Reprise)'), '(Reprise)')
        self.assertEqual(strip('Song (Live'), 'Song (Live')
        self.assertEqual(strip('Plain'), 'Plain')

    def test_recording_query(self):
        build = mb.build_recording_query
        self.assertEqual(build('Back in Black', 'AC/DC'), 'recording:"Back in Black" AND artist:"AC/DC"')
        self.assertEqual(build('Where Is My Mind?', 'Pixies'), 'recording:"Where Is My Mind?" AND artist:"Pixies"')
        self.assertEqual(build('[Intro]', 'Band'), 'recording:"[Intro]" AND artist:"Band"')
        self.assertEqual(build('Song (Live)', 'Band', 'Album [Deluxe]'),
                         'recording:"Song" AND artist:"Band" AND release:"Album"')
        # An ISRC alone is enough, with dashes and lower case tidied.
        self.assertEqual(build('', '', isrc='gb-aye-79-00498'), 'isrc:GBAYE7900498')
        # No artist means no search: a title alone is too common.
        self.assertIsNone(build('Comfortably Numb', ''))
        self.assertIsNone(build('', 'Pink Floyd'))
        self.assertIsNone(build('Comfortably Numb', None))
        # A bad ISRC is not used.
        self.assertIsNone(build('', '', isrc='12345'))

    def test_release_query(self):
        self.assertEqual(mb.build_release_query('The Wall', 'Pink Floyd'), 'release:"The Wall" AND artist:"Pink Floyd"')
        self.assertIsNone(mb.build_release_query('The Wall', ''))
        self.assertIsNone(mb.build_release_query('', 'Pink Floyd'))

    def test_ids(self):
        self.assertTrue(mb.valid_mbid('b1a9c0e9-d987-4042-ae91-78d6a3267d69'))
        self.assertFalse(mb.valid_mbid('B1A9C0E9-D987-4042-AE91-78D6A3267D69'))
        self.assertFalse(mb.valid_mbid('b1a9c0e9d9874042ae9178d6a3267d69'))
        self.assertFalse(mb.valid_mbid(None))
        self.assertEqual(mb.clean_isrc('GB-AYE-79-00498'), 'GBAYE7900498')
        self.assertEqual(mb.clean_isrc('nope'), '')


class LimiterTests(NoNetwork):
    # A clock the test moves by hand, and a sleep that moves it.
    def make(self, directory):
        self.now = [1000.0]
        self.slept = []

        def sleep(seconds):
            self.slept.append(seconds)
            self.now[0] += seconds
        return mb.RequestLimiter(path=Path(directory) / 'sub' / 'limit.lock', clock=lambda: self.now[0], sleep=sleep)

    def test_second_request_waits_out_the_gap(self):
        with tempfile.TemporaryDirectory() as directory:
            limiter = self.make(directory)
            limiter.wait_turn()
            self.assertEqual(self.slept, [])
            self.now[0] += 0.4
            limiter.wait_turn()
            self.assertEqual(len(self.slept), 1)
            self.assertAlmostEqual(self.slept[0], mb.MIN_INTERVAL - 0.4)
            # A pause longer than the gap needs no wait.
            self.now[0] += 5
            limiter.wait_turn()
            self.assertEqual(len(self.slept), 1)

    def test_clock_set_back_waits_at_most_one_gap(self):
        with tempfile.TemporaryDirectory() as directory:
            limiter = self.make(directory)
            limiter.wait_turn()
            self.now[0] -= 3600
            limiter.wait_turn()
            self.assertEqual(len(self.slept), 1)
            self.assertAlmostEqual(self.slept[0], mb.MIN_INTERVAL)

    def test_unusable_file_still_keeps_the_gap_inside_the_process(self):
        with tempfile.TemporaryDirectory() as directory:
            blocker = Path(directory) / 'file'
            blocker.write_text('x')
            # The folder part is a file, so the lock file cannot be made.
            limiter = mb.RequestLimiter(path=blocker / 'sub' / 'limit.lock', clock=lambda: self.now[0],
                                        sleep=lambda s: self.now.__setitem__(0, self.now[0] + s))
            self.now = [50.0]
            limiter.wait_turn()
            self.now[0] += 0.2
            before = self.now[0]
            limiter.wait_turn()
            self.assertAlmostEqual(self.now[0] - before, mb.MIN_INTERVAL - 0.2)

    def test_two_processes_are_spaced_by_at_least_a_second(self):
        script = ('import sys, time\nsys.path.insert(0, %r)\nimport music_catalog as mb\n'
                  'limiter = mb.RequestLimiter(path=sys.argv[1])\n'
                  'for _ in range(2):\n    limiter.wait_turn()\n    print(repr(time.time()), flush=True)\n') % str(ROOT / 'src')
        with tempfile.TemporaryDirectory() as directory:
            lock = str(Path(directory) / 'shared.lock')
            processes = [subprocess.Popen(['/usr/bin/python3', '-c', script, lock], stdout=subprocess.PIPE, text=True)
                         for _ in range(2)]
            times = sorted(float(line) for p in processes for line in p.communicate(timeout=30)[0].split())
            self.assertEqual(len(times), 4)
            for earlier, later in zip(times, times[1:]):
                self.assertGreaterEqual(later - earlier, 1.0)


class ClientTests(NoNetwork):
    def test_503_is_retried_once_after_retry_after_capped_at_five(self):
        made, opener, slept = client([http_error(503, '30'), {'recordings': []}])
        self.assertEqual(made.search_recordings('Song', 'Artist'), [])
        self.assertEqual(len(opener.requests), 2)
        self.assertEqual(slept, [5])

    def test_503_without_a_usable_header_waits_the_default(self):
        made, opener, slept = client([http_error(503), {'recordings': []}])
        made.search_recordings('Song', 'Artist')
        self.assertEqual(slept, [mb.RETRY_AFTER_DEFAULT])
        made, opener, slept = client([http_error(503, 'Wed, 21 Oct 2026 07:28:00 GMT'), {'recordings': []}])
        made.search_recordings('Song', 'Artist')
        self.assertEqual(slept, [mb.RETRY_AFTER_DEFAULT])

    def test_second_503_is_busy_and_there_is_no_third_try(self):
        made, opener, slept = client([http_error(503, '2'), http_error(503, '2'), {'recordings': []}])
        with self.assertRaises(mb.MusicLookupError) as caught:
            made.search_recordings('Song', 'Artist')
        self.assertEqual(caught.exception.reason, 'busy')
        self.assertEqual(len(opener.requests), 2)

    def test_other_failures_are_failed_lookups_and_not_retried(self):
        for error in (http_error(400), http_error(404), urllib.error.URLError('down'), TimeoutError('slow')):
            made, opener, _ = client([error, {'recordings': []}])
            with self.assertRaises(mb.MusicLookupError) as caught:
                made.search_recordings('Song', 'Artist')
            self.assertEqual(caught.exception.reason, 'failed')
            self.assertEqual(len(opener.requests), 1)

    def test_a_stop_request_is_not_swallowed(self):
        made, _, _ = client([KeyboardInterrupt()])
        with self.assertRaises(KeyboardInterrupt):
            made.search_recordings('Song', 'Artist')

    def test_answer_that_is_not_json_or_too_large_fails(self):
        made, _, _ = client([b'<html>not json</html>'])
        with self.assertRaises(mb.MusicLookupError):
            made.search_recordings('Song', 'Artist')
        with patch.object(mb, 'MAX_ANSWER_BYTES', 10):
            made, _, _ = client([b'{"recordings": []}'])
            with self.assertRaises(mb.MusicLookupError):
                made.search_recordings('Song', 'Artist')

    def test_request_cap_per_file(self):
        made, opener, _ = client([{'recordings': []}] * 8)
        for _ in range(mb.MUSIC_REQUESTS_PER_FILE):
            made.search_recordings('Song', 'Artist')
        with self.assertRaises(mb.MusicLookupError) as caught:
            made.search_recordings('Song', 'Artist')
        self.assertEqual(caught.exception.reason, 'limit')
        self.assertEqual(len(opener.requests), mb.MUSIC_REQUESTS_PER_FILE)

    def test_a_retry_counts_against_the_cap(self):
        made, opener, _ = client([http_error(503, '1'), {'recordings': []}], max_requests=1)
        with self.assertRaises(mb.MusicLookupError) as caught:
            made.search_recordings('Song', 'Artist')
        self.assertEqual(caught.exception.reason, 'limit')
        self.assertEqual(len(opener.requests), 1)

    def test_every_request_waits_for_its_turn(self):
        opener = FakeOpener([{'recordings': []}, http_error(503, '0'), {'releases': []}])
        limiter = NoWait()
        made = mb.MusicClient(opener=opener, limiter=limiter, version_text='v1.0', sleep=lambda s: None)
        made.search_recordings('Song', 'Artist')
        made.search_releases('Album', 'Artist')
        self.assertEqual(limiter.turns, 3)

    def test_no_artist_means_no_request(self):
        made, opener, _ = client([])
        with self.assertRaises(mb.MusicLookupError) as caught:
            made.search_recordings('Comfortably Numb', '')
        self.assertEqual(caught.exception.reason, 'needs-artist')
        with self.assertRaises(mb.MusicLookupError):
            made.search_releases('', 'Pink Floyd')
        self.assertEqual(opener.requests, [])

    def test_bad_ids_never_reach_an_address(self):
        made, opener, _ = client([])
        for call in (lambda: made.lookup_release('../../etc'), lambda: made.lookup_recording('ABC'),
                     lambda: made.lookup_isrc('x')):
            with self.assertRaises(mb.MusicLookupError) as caught:
                call()
            self.assertEqual(caught.exception.reason, 'bad-id')
        self.assertEqual(opener.requests, [])

    def test_addresses_and_parameters(self):
        made, opener, _ = client([{'recordings': []}, sample('release_lookup'), sample('isrc_lookup')])
        made.search_recordings('Back in Black', 'AC/DC', limit=5)
        made.lookup_release('00000302-0000-4000-8000-000000000302')
        made.lookup_isrc('GB-AYE-79-00498')
        search, release, isrc = (r.full_url for r in opener.requests)
        self.assertIn('/ws/2/recording?', search)
        self.assertIn('limit=5', search)
        self.assertIn('query=recording%3A%22Back+in+Black%22+AND+artist%3A%22AC%2FDC%22', search)
        self.assertIn('/ws/2/release/00000302-0000-4000-8000-000000000302?', release)
        self.assertIn('inc=recordings%2Bartist-credits%2Blabels%2Brelease-groups%2Bmedia%2Bisrcs%2Bgenres', release)
        self.assertIn('/ws/2/isrc/GBAYE7900498?', isrc)

    def test_default_opener_is_the_shared_https_opener(self):
        import library_metadata
        self.assertIs(mb.MusicClient(limiter=NoWait()).get_opener(), library_metadata.CATALOG_OPENER)


class ParsingTests(NoNetwork):
    def test_solr9_recording_search(self):
        found = mb.parse_recordings(sample('recording_search_solr9'))
        self.assertEqual([r['title'] for r in found], ['Comfortably Numb', 'Comfortably Numb (live)'])
        first = found[0]
        self.assertEqual(first['artist_credit'], 'Pink Floyd')
        self.assertEqual(first['length_ms'], 382000)
        self.assertEqual(first['score'], 100)
        self.assertEqual(first['isrcs'], ['GBAYE7900498'])
        self.assertEqual(len(first['releases']), 2)
        self.assertEqual(first['releases'][0]['group']['primary_type'], 'Album')
        self.assertEqual(first['releases'][0]['track_count'], 13)
        self.assertEqual(first['releases'][1]['country'], 'XE')
        # Join phrases are kept as printed, and a video is flagged.
        second = found[1]
        self.assertEqual(second['artist_credit'], 'Roger Waters feat. Van Morrison')
        self.assertEqual([a['name'] for a in second['artists']], ['Roger Waters', 'Van Morrison'])
        self.assertTrue(second['video'])

    def test_solr10_shape_gives_the_same_facts(self):
        nine = mb.parse_recordings(sample('recording_search_solr9'))[0]
        ten = mb.parse_recordings(sample('recording_search_solr10'))[0]
        for key in ('id', 'title', 'artist_credit', 'length_ms', 'score'):
            self.assertEqual(nine[key], ten[key])
        # Numbers sent as text are read, and the extra relations are ignored.
        self.assertEqual(ten['genres'], ['progressive rock', 'rock'])
        self.assertEqual(ten['releases'][0]['group']['genres'], ['rock opera'])

    def test_folksonomy_tags_are_never_read(self):
        raw = sample('recording_search_solr9')
        self.assertIn('tags', raw['recordings'][0])
        parsed = mb.parse_recordings(raw)[0]
        self.assertNotIn('seen live', json.dumps(parsed))
        self.assertNotIn('tags', parsed)
        lookup = mb.parse_release(sample('release_lookup'))
        self.assertNotIn('folksonomy', json.dumps(lookup))

    def test_release_search(self):
        found = mb.parse_releases(sample('release_search'))
        self.assertEqual(len(found), 2)
        self.assertEqual(found[1]['barcode'], '5099902988320')
        self.assertEqual(found[1]['track_total'], 26)
        self.assertEqual(found[1]['group']['id'], found[0]['group']['id'])

    def test_release_lookup(self):
        release = mb.parse_release(sample('release_lookup'))
        self.assertEqual(release['labels'], [{'name': 'Pink Floyd Records', 'catalog_number': 'PFRD 25'}])
        self.assertEqual(release['group']['secondary_types'], ['Live'])
        self.assertEqual(release['genres'], ['psychedelic rock', 'rock'])
        self.assertEqual(release['track_total'], 3)
        tracks = release['media'][0]['tracks']
        self.assertEqual([t['title'] for t in tracks], ['Intro', 'Money', 'Time'])
        self.assertEqual(tracks[1]['length_ms'], 382000)
        self.assertEqual(tracks[1]['recording_id'], '00000112-0000-4000-8000-000000000112')
        self.assertEqual(tracks[1]['isrcs'], ['GBAYE7900112'])

    def test_isrc_lookup(self):
        found = mb.parse_recordings(sample('isrc_lookup'))
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]['title'], 'Comfortably Numb')

    def test_odd_answers_give_empty_results_not_errors(self):
        for odd in (None, [], 'x', {}, {'recordings': None}, {'recordings': [None, 5, {}]}, {'releases': 'no'}):
            self.assertEqual(mb.parse_recordings(odd), [])
            self.assertEqual(mb.parse_releases(odd), [])
        self.assertEqual(mb.parse_release(None), {})
        self.assertEqual(mb.parse_recording('x'), {})
        # A recording without a length (a video) has no length rather than zero.
        self.assertIsNone(mb.parse_recording({'id': 'a', 'title': 'T'})['length_ms'])


if __name__ == '__main__':
    unittest.main()
