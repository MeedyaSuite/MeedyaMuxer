# Checks for the MusicBrainz client: header, one request a second, retry, request cap, query text and answer parsing.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Tests for src/engine/music_catalog.py. Everything runs against hand-written answers in tests/catalog_responses and a fake
opener: no test calls the network (a guard makes any real connection fail the test)."""
# io.BytesIO is the base for the fake HTTP response and the empty body of an error.
import io
# json reads the recorded answers and builds the fake ones.
import json
# os gives access to the environment variables the User-Agent reads and to the home folder path.
import os
# socket is patched so a real connection fails the test.
import socket
# subprocess starts two real Python processes in the two-process spacing test.
import subprocess
# sys.path is edited below so the project's own modules can be imported.
import sys
# tempfile supplies throwaway folders for the lock file.
import tempfile
# unittest is the test framework.
import unittest
# urllib.error supplies HTTPError and URLError, the errors a real opener raises.
import urllib.error
# Path is used for the repository root and the lock file location.
from pathlib import Path
# patch swaps values (socket connect, environment, constants) for one test only.
from unittest.mock import patch

# The repository root: this file is tests/<name>.py, so parents[1] is the folder above tests.
ROOT = Path(__file__).resolve().parents[1]
# Put src on the import path so the real client is imported.
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
# Put the audit-checks tools on the path so the User-Agent audit script can be tested too.
sys.path.insert(0, str(ROOT / 'tools' / 'audit-checks'))
# music_catalog is the module under test: the MusicBrainz client.
import music_catalog as mb
# check_user_agent is the repository scan that makes sure the header is built in one place only.
import check_user_agent

# The folder of recorded (hand-written) MusicBrainz answers.
RESPONSES = ROOT / 'tests' / 'catalog_responses'


# One recorded (hand-written) answer, read from disk.
# Read the recorded answer musicbrainz_<name>.json as UTF-8 and parse it.
def sample(name):
    return json.loads((RESPONSES / ('musicbrainz_' + name + '.json')).read_text(encoding='utf-8'))


# A stand-in for the address opener: answers from a list and keeps every request it was given.
class FakeOpener:
    # Takes a list of answers to hand out, one per request, in order.
    def __init__(self, answers):
        # Each answer is a dict (sent as JSON), bytes, or an exception to raise.
        self.answers, self.requests, self.timeouts = list(answers), [], []

    # Same call shape as OpenerDirector.open.
    def open(self, request, timeout=None):
        # Keep the request so a test can check its address and headers.
        self.requests.append(request)
        # Keep the timeout the client asked for.
        self.timeouts.append(timeout)
        # Take the next answer; running out of answers raises IndexError, which would show the client asked more than expected.
        answer = self.answers.pop(0)
        # An exception object in the list is raised instead of returned, to simulate a failure.
        if isinstance(answer, BaseException):
            # Raise it as the real opener would.
            raise answer
        # Bytes are sent as they are; anything else is turned into JSON text.
        body = answer if isinstance(answer, bytes) else json.dumps(answer).encode('utf-8')
        # Hand back a response object the client can read.
        return Response(body)


# A response that works in a with-statement and reads like a socket.
class Response(io.BytesIO):
    # with-statement entry: return the response itself.
    def __enter__(self):
        # The caller reads from this same object.
        return self

    # with-statement exit: nothing to clean up here.
    def __exit__(self, *exc):
        # False means an exception inside the block is not swallowed.
        return False


# A limiter that never waits, for tests that are not about timing.
class NoWait:
    # Start counting turns at zero.
    def __init__(self):
        # Counter of how many times the client asked for its turn.
        self.turns = 0

    # Called by the client before each request; here it only counts.
    def wait_turn(self):
        # Count the turn without any delay.
        self.turns += 1


# An HTTP error with a Retry-After header, as the opener raises it.
def http_error(code, retry_after=None):
    # Only add the header when a value was given.
    headers = {'Retry-After': retry_after} if retry_after is not None else {}
    # Build the same error type the real opener raises: address, status code, text, headers and an empty body.
    return urllib.error.HTTPError('https://musicbrainz.org/ws/2/x', code, 'x', headers, io.BytesIO(b''))


# A client with a fake opener, no waiting and a sleep that records its argument.
def client(answers, **options):
    # A fake opener holding the given answers.
    opener = FakeOpener(answers)
    # A list that records each sleep the client asks for (instead of really sleeping).
    slept = []
    # The client under test gets the fake opener, a limiter that never waits and a known version text (note the middle dot).
    made = mb.MusicClient(opener=opener, limiter=NoWait(), version_text='v0.24.1 · build 73',
                          # sleep.append records the wait; extra options (such as a request cap) pass straight through.
                          sleep=slept.append, **options)
    # Return the client plus the objects tests inspect afterwards.
    return made, opener, slept


# Base class that stops any real network use during the test.
class NoNetwork(unittest.TestCase):
    # Any real connection attempt fails the test, so no test can reach MusicBrainz by accident.
    # Runs before each test.
    def setUp(self):
        # The replacement for socket connect.
        def refuse(*args, **kwargs):
            # Fail the test with a clear message if a real connection is tried.
            raise AssertionError('a test tried to open a real network connection')
        # Swap socket.socket.connect for the refusing function.
        patcher = patch.object(socket.socket, 'connect', refuse)
        # Start the patch.
        patcher.start()
        # addCleanup removes the patch after the test, pass or fail.
        self.addCleanup(patcher.stop)


# Protects the User-Agent header sent to MusicBrainz: it must be exactly one fixed text built from the app version, contain nothing personal and be on every request.
# MusicBrainz throttles unidentified clients, so a wrong or missing header would risk the app being blocked (D-244, #391).
class HeaderTests(NoNetwork):
    # Scenario: several version strings, including junk. A failure means odd text could reach the header.
    def test_version_text_becomes_version_and_build(self):
        # A full version text keeps only the number and build, joined with '-build'.
        self.assertEqual(mb.header_version('v0.24.1 · build 73 (built 2026-12-07)'), '0.24.1-build73')
        # A version with no build stays just the number.
        self.assertEqual(mb.header_version('v0.24.1'), '0.24.1')
        # An empty text gives '0'.
        self.assertEqual(mb.header_version(''), '0')
        # None gives '0'.
        self.assertEqual(mb.header_version(None), '0')
        # Nothing but the version can reach the header.
        # A path in the text is reduced to the version it contains, so no folder name (and so no user name) can leak.
        self.assertEqual(mb.header_version('/Users/someone/Music 1.2 build 4'), '1.2-build4')

    # Scenario: the exact header text, with an argument, from the environment and with neither. A failure means the header is not the one the owner decided on.
    def test_user_agent_is_exact(self):
        # Explicit version text gives the exact header.
        self.assertEqual(mb.user_agent('v0.24.1 · build 73'),
                         'MeedyaMuxer/0.24.1-build73 ( https://github.com/MeedyaSuite )')
        # Temporarily set the MEEDYA_APP_VERSION environment variable, which user_agent() reads when no text is passed.
        with patch.dict(os.environ, {'MEEDYA_APP_VERSION': 'v1.2.3 · build 9'}):
            # With no argument the environment value is used.
            self.assertEqual(mb.user_agent(), 'MeedyaMuxer/1.2.3-build9 ( https://github.com/MeedyaSuite )')
        # Start from the current environment (clear=False keeps it).
        with patch.dict(os.environ, {}, clear=False):
            # Remove the variable, if set, for this test.
            os.environ.pop('MEEDYA_APP_VERSION', None)
            # With no version anywhere the version is '0'.
            self.assertEqual(mb.user_agent(), 'MeedyaMuxer/0 ( https://github.com/MeedyaSuite )')

    # Scenario: make a search, a release search and a lookup, then read each request. A failure means a request is missing the header, uses Python's default, or goes to the wrong place.
    def test_every_request_carries_exactly_that_agent_and_no_default(self):
        # A client with three answers ready for the three calls.
        made, opener, _ = client([{'recordings': []}, {'releases': []}, sample('release_lookup')])
        # A song search.
        made.search_recordings('Song', 'Artist')
        # An album search.
        made.search_releases('Album', 'Artist')
        # A lookup of one release by its ID.
        made.lookup_release('00000302-0000-4000-8000-000000000302')
        # Exactly three requests were made.
        self.assertEqual(len(opener.requests), 3)
        # Check every request.
        for request in opener.requests:
            # urllib stores header names as 'User-agent'.
            agent = request.get_header('User-agent')
            # It is the exact agreed text.
            self.assertEqual(agent, 'MeedyaMuxer/0.24.1-build73 ( https://github.com/MeedyaSuite )')
            # Python's default agent text must not appear.
            self.assertNotIn('Python', agent)
            # The client asks for JSON.
            self.assertEqual(request.get_header('Accept'), 'application/json')
            # All requests go to MusicBrainz's web service over https.
            self.assertTrue(request.full_url.startswith('https://musicbrainz.org/ws/2/'))
            # The format flag asks for JSON output.
            self.assertIn('fmt=json', request.full_url)
            # Every request used the 15 second timeout.
            self.assertEqual(opener.timeouts, [15, 15, 15])

    # Scenario: build the header with the standard version. A failure means an e-mail address or a home folder name could be sent.
    def test_no_personal_text_in_the_header(self):
        # Build the header.
        agent = mb.user_agent('v0.24.1')
        # No e-mail address (no '@').
        self.assertNotIn('@', agent)
        # The user's home folder path is not in it.
        self.assertNotIn(os.path.expanduser('~'), agent)

    # Scenario: run the repository scan and feed it deliberately bad snippets. A failure means a hand-typed User-Agent could appear somewhere without being noticed.
    def test_audit_passes_on_the_repository_and_catches_a_typed_agent(self):
        # The real source tree has no finding.
        self.assertEqual(check_user_agent.scan_repo(ROOT), [])
        # A hand-typed agent as it would look in a Python file.
        typed = "headers = {'User-Agent': 'MeedyaMuxer/1.0 ( https://github.com/MeedyaSuite )'}\n"
        # In another Python file it must be reported.
        self.assertTrue(check_user_agent.scan_text('src/other.py', typed))
        # A Swift file setting the header must be reported.
        self.assertTrue(check_user_agent.scan_text('src/Other.swift',
                                                   'r.setValue("x", forHTTPHeaderField: "User-Agent")\n'))
        # Even in music_catalog.py the header value must not be a text literal.
        self.assertTrue(check_user_agent.scan_text('src/engine/music_catalog.py', "h = {'User-Agent': 'x'}\n"))
        # A mail address as the contact is reported (only the GitHub address is allowed).
        self.assertTrue(check_user_agent.scan_text('src/engine/music_catalog.py', "CONTACT_URL = 'mailto:a@b.c'\n"))
        # Comments and docstrings are not code: no finding.
        self.assertEqual(check_user_agent.scan_text('src/other.py', '# User-Agent in a comment\n"""User-Agent"""\n'), [])


# Protects the search text builders: escaping, quoting and building MusicBrainz's search syntax (Lucene). A wrong escape would turn a song title into a different search, or break it.
class LuceneTests(unittest.TestCase):
    # These cases are the ones MeedyaSuite-core's lucene.rs and musicbrainz.rs test, turned into Python.
    # Scenario: every special character must get a backslash; ordinary words are unchanged.
    def test_escape_bare_terms(self):
        # Plain words are unchanged.
        self.assertEqual(mb.escape_lucene('Comfortably Numb'), 'Comfortably Numb')
        # Brackets are escaped.
        self.assertEqual(mb.escape_lucene('(a) [b] {c}'), '\\(a\\) \\[b\\] \\{c\\}')
        # The single-character operators are escaped.
        self.assertEqual(mb.escape_lucene('+ - ! ^ ~ * ? :'), '\\+ \\- \\! \\^ \\~ \\* \\? \\:')
        # Quotes, backslash and slash are escaped.
        self.assertEqual(mb.escape_lucene('say "hi" \\ AC/DC'), 'say \\"hi\\" \\\\ AC\\/DC')
        # && is escaped character by character.
        self.assertEqual(mb.escape_lucene('Rock && Roll'), 'Rock \\&\\& Roll')
        # || is escaped character by character.
        self.assertEqual(mb.escape_lucene('A || B'), 'A \\|\\| B')
        # Empty stays empty.
        self.assertEqual(mb.escape_lucene(''), '')

    # Scenario: wrap in quotes for an exact phrase. Only quote and backslash need a backslash inside quotes.
    def test_quote_phrase(self):
        # Plain text gets quotes.
        self.assertEqual(mb.quote_phrase('Back in Black'), '"Back in Black"')
        # A quote inside gets a backslash.
        self.assertEqual(mb.quote_phrase('Say "Hello"'), '"Say \\"Hello\\""')
        # A backslash is doubled.
        self.assertEqual(mb.quote_phrase('back\\slash'), '"back\\\\slash"')
        # A backslash then a quote: both are escaped in order.
        self.assertEqual(mb.quote_phrase('end\\"'), '"end\\\\\\""')
        # Empty gives two quotes.
        self.assertEqual(mb.quote_phrase(''), '""')
        # Question marks, brackets and apostrophes are fine inside quotes.
        self.assertEqual(mb.quote_phrase("What's Up? (Remix)"), '"What\'s Up? (Remix)"')
        # Operators inside quotes are left alone.
        self.assertEqual(mb.quote_phrase('cats && dogs'), '"cats && dogs"')

    # Scenario: field:'phrase' clauses. A failure means the field and quoting are joined wrongly.
    def test_phrase_clause(self):
        # A recording clause.
        self.assertEqual(mb.phrase_clause('recording', 'Bohemian Rhapsody'), 'recording:"Bohemian Rhapsody"')
        # An artist clause; the slash stays.
        self.assertEqual(mb.phrase_clause('artist', 'AC/DC'), 'artist:"AC/DC"')
        # An empty value still makes a clause.
        self.assertEqual(mb.phrase_clause('recording', ''), 'recording:""')

    # Scenario: remove bracketed endings like (Remastered) from titles. A failure means searches contain edition noise, or a title that is only a bracket is emptied.
    def test_strip_trailing_bracket_groups(self):
        # Short name for the function.
        strip = mb.strip_trailing_bracket_groups
        # A parenthesised remaster note is removed.
        self.assertEqual(strip('Comfortably Numb (2011 Remastered Version)'), 'Comfortably Numb')
        # Square brackets are removed too.
        self.assertEqual(strip('Song [Live]'), 'Song')
        # Several endings are removed.
        self.assertEqual(strip('Song (Live) (Remastered)'), 'Song')
        # A nested group is removed whole.
        self.assertEqual(strip('Song (Live (Acoustic))'), 'Song')
        # A leading bracket is part of the title and stays.
        self.assertEqual(strip("(I Can't Get No) Satisfaction"), "(I Can't Get No) Satisfaction")
        # A title that is only a bracket is kept.
        self.assertEqual(strip('[Intro]'), '[Intro]')
        # Same for parentheses.
        self.assertEqual(strip('(Reprise)'), '(Reprise)')
        # An unclosed bracket is left alone.
        self.assertEqual(strip('Song (Live'), 'Song (Live')
        # Text without brackets is unchanged.
        self.assertEqual(strip('Plain'), 'Plain')

    # Scenario: the recording search text. A failure means the wrong text is searched, or a risky search is made with too little information.
    def test_recording_query(self):
        # Short name for the function.
        build = mb.build_recording_query
        # Title and artist.
        self.assertEqual(build('Back in Black', 'AC/DC'), 'recording:"Back in Black" AND artist:"AC/DC"')
        # A question mark in the title is kept inside the quotes.
        self.assertEqual(build('Where Is My Mind?', 'Pixies'), 'recording:"Where Is My Mind?" AND artist:"Pixies"')
        # A bracket-only title is kept.
        self.assertEqual(build('[Intro]', 'Band'), 'recording:"[Intro]" AND artist:"Band"')
        # Edition notes are stripped from the title and the album.
        self.assertEqual(build('Song (Live)', 'Band', 'Album [Deluxe]'),
                         'recording:"Song" AND artist:"Band" AND release:"Album"')
        # An ISRC alone is enough, with dashes and lower case tidied.
        # An ISRC (a recording code) alone is enough; dashes and case are tidied.
        self.assertEqual(build('', '', isrc='gb-aye-79-00498'), 'isrc:GBAYE7900498')
        # No artist means no search: a title alone is too common.
        # No artist means no search.
        self.assertIsNone(build('Comfortably Numb', ''))
        # No title and no ISRC means no search.
        self.assertIsNone(build('', 'Pink Floyd'))
        # An artist of None means no search.
        self.assertIsNone(build('Comfortably Numb', None))
        # A bad ISRC is not used.
        # An invalid ISRC is not used.
        self.assertIsNone(build('', '', isrc='12345'))

    # Scenario: the album search text. It needs both title and artist.
    def test_release_query(self):
        # Both given: the exact text.
        self.assertEqual(mb.build_release_query('The Wall', 'Pink Floyd'), 'release:"The Wall" AND artist:"Pink Floyd"')
        # No artist: no search.
        self.assertIsNone(mb.build_release_query('The Wall', ''))
        # No title: no search.
        self.assertIsNone(mb.build_release_query('', 'Pink Floyd'))

    # Scenario: ID and ISRC checks. A failure means a bad ID could be placed in a web address.
    def test_ids(self):
        # A correct lower-case UUID is valid.
        self.assertTrue(mb.valid_mbid('b1a9c0e9-d987-4042-ae91-78d6a3267d69'))
        # Upper case is rejected.
        self.assertFalse(mb.valid_mbid('B1A9C0E9-D987-4042-AE91-78D6A3267D69'))
        # A UUID without hyphens is rejected.
        self.assertFalse(mb.valid_mbid('b1a9c0e9d9874042ae9178d6a3267d69'))
        # None is rejected.
        self.assertFalse(mb.valid_mbid(None))
        # An ISRC is cleaned of hyphens and put in upper case.
        self.assertEqual(mb.clean_isrc('GB-AYE-79-00498'), 'GBAYE7900498')
        # Text that is not an ISRC gives an empty string.
        self.assertEqual(mb.clean_isrc('nope'), '')


# Protects the one-request-a-second rule of MusicBrainz, shared by every running process through a lock file. It uses a clock and a sleep that tests move by hand, so no test really waits.
class LimiterTests(NoNetwork):
    # A clock the test moves by hand, and a sleep that moves it.
    # Build a limiter with a fake clock and a fake sleep.
    def make(self, directory):
        # The fake clock, in a list so inner functions can change it.
        self.now = [1000.0]
        # The waits the limiter asked for.
        self.slept = []

        # The stand-in for time.sleep.
        def sleep(seconds):
            # Remember the wait.
            self.slept.append(seconds)
            # Move the fake clock on by that wait.
            self.now[0] += seconds
        # A limiter whose lock file is in a folder that does not yet exist, so it must make it.
        return mb.RequestLimiter(path=Path(directory) / 'sub' / 'limit.lock', clock=lambda: self.now[0], sleep=sleep)

    # Scenario: two turns 0.4 seconds apart must be spaced out to the minimum gap; a long pause needs no wait. A failure means requests could come too fast.
    def test_second_request_waits_out_the_gap(self):
        # A throwaway folder for the lock file.
        with tempfile.TemporaryDirectory() as directory:
            # Make the limiter.
            limiter = self.make(directory)
            # First turn: no wait is needed.
            limiter.wait_turn()
            # Nothing slept.
            self.assertEqual(self.slept, [])
            # 0.4 seconds pass.
            self.now[0] += 0.4
            # Second turn: it must wait the rest of the gap.
            limiter.wait_turn()
            # One sleep happened.
            self.assertEqual(len(self.slept), 1)
            # It slept for the minimum gap minus 0.4 seconds.
            self.assertAlmostEqual(self.slept[0], mb.MIN_INTERVAL - 0.4)
            # A pause longer than the gap needs no wait.
            # Five seconds pass.
            self.now[0] += 5
            # Third turn.
            limiter.wait_turn()
            # No new sleep.
            self.assertEqual(len(self.slept), 1)

    # Scenario: the clock is put back an hour. The limiter must not wait an hour; at most one gap. A failure means a clock change could freeze the app.
    def test_clock_set_back_waits_at_most_one_gap(self):
        # A throwaway folder for the lock file.
        with tempfile.TemporaryDirectory() as directory:
            # Make the limiter.
            limiter = self.make(directory)
            # First turn.
            limiter.wait_turn()
            # Move the clock back by an hour.
            self.now[0] -= 3600
            # Second turn.
            limiter.wait_turn()
            # Exactly one sleep.
            self.assertEqual(len(self.slept), 1)
            # It lasted only one gap.
            self.assertAlmostEqual(self.slept[0], mb.MIN_INTERVAL)

    # Scenario: the lock file cannot be created. The gap must still be kept inside this process. A failure means a read-only or odd folder removes the limit.
    def test_unusable_file_still_keeps_the_gap_inside_the_process(self):
        # A throwaway folder.
        with tempfile.TemporaryDirectory() as directory:
            # A plain file where a folder is needed.
            blocker = Path(directory) / 'file'
            # Write something into it.
            blocker.write_text('x')
            # The folder part is a file, so the lock file cannot be made.
            # A limiter whose lock path goes through that file, so creating the lock file must fail.
            limiter = mb.RequestLimiter(path=blocker / 'sub' / 'limit.lock', clock=lambda: self.now[0],
                                        # The sleep moves the fake clock (using __setitem__ because a lambda cannot assign).
                                        sleep=lambda s: self.now.__setitem__(0, self.now[0] + s))
            # Start the fake clock at 50 seconds.
            self.now = [50.0]
            # First turn.
            limiter.wait_turn()
            # 0.2 seconds pass.
            self.now[0] += 0.2
            # Note the time before the second turn.
            before = self.now[0]
            # Second turn.
            limiter.wait_turn()
            # The clock moved on by the rest of the gap.
            self.assertAlmostEqual(self.now[0] - before, mb.MIN_INTERVAL - 0.2)

    # Scenario: two real processes share one lock file and each takes two turns. All four timestamps must be at least a second apart. A failure means the lock file does not coordinate processes.
    def test_two_processes_are_spaced_by_at_least_a_second(self):
        # A small program: add src to the path, import the client module.
        script = ('import sys, time\nsys.path.insert(0, %r)\nimport music_catalog as mb\n'
                  # Make a limiter on the lock path given as the first argument.
                  'limiter = mb.RequestLimiter(path=sys.argv[1])\n'
                  # Take two turns and print the time after each; %r is filled with the src path.
                  'for _ in range(2):\n    limiter.wait_turn()\n    print(repr(time.time()), flush=True)\n') % str(ROOT / 'src' / 'engine')
        with tempfile.TemporaryDirectory() as directory:
            # The lock file shared by both processes.
            lock = str(Path(directory) / 'shared.lock')
            # Start two Python processes at once, capturing what they print.
            processes = [subprocess.Popen(['/usr/bin/python3', '-c', script, lock], stdout=subprocess.PIPE, text=True)
                         for _ in range(2)]
            # Collect and sort all four printed times.
            times = sorted(float(line) for p in processes for line in p.communicate(timeout=30)[0].split())
            # Four times were printed.
            self.assertEqual(len(times), 4)
            # Compare each time with the next one.
            for earlier, later in zip(times, times[1:]):
                # Each gap is at least a second.
                self.assertGreaterEqual(later - earlier, 1.0)


# Protects the client's behaviour on errors: retry once after a 503, never retry other failures, count every request against the cap, and never put bad text in an address.
# A failure means hammering the service, hiding failures, or sending unsafe addresses.
class ClientTests(NoNetwork):
    # Scenario: a 503 with Retry-After of 30 seconds. The client waits at most 5 seconds and tries once more.
    def test_503_is_retried_once_after_retry_after_capped_at_five(self):
        # First answer is the 503, second is a good answer.
        made, opener, slept = client([http_error(503, '30'), {'recordings': []}])
        # The search succeeds with no results.
        self.assertEqual(made.search_recordings('Song', 'Artist'), [])
        # Two requests were made.
        self.assertEqual(len(opener.requests), 2)
        # It slept 5 seconds, not 30.
        self.assertEqual(slept, [5])

    # Scenario: a 503 without a header, and with a date-style header the client does not read. It waits the default.
    def test_503_without_a_usable_header_waits_the_default(self):
        # 503 with no Retry-After, then a good answer.
        made, opener, slept = client([http_error(503), {'recordings': []}])
        # Search.
        made.search_recordings('Song', 'Artist')
        # It waited the default.
        self.assertEqual(slept, [mb.RETRY_AFTER_DEFAULT])
        # 503 with an HTTP-date Retry-After, which is not a number.
        made, opener, slept = client([http_error(503, 'Wed, 21 Oct 2026 07:28:00 GMT'), {'recordings': []}])
        # Search.
        made.search_recordings('Song', 'Artist')
        # It waited the default.
        self.assertEqual(slept, [mb.RETRY_AFTER_DEFAULT])

    # Scenario: two 503s in a row. The client gives up with reason 'busy' and makes no third request.
    def test_second_503_is_busy_and_there_is_no_third_try(self):
        # Two 503s, then an answer that must never be used.
        made, opener, slept = client([http_error(503, '2'), http_error(503, '2'), {'recordings': []}])
        # Expect a lookup error.
        with self.assertRaises(mb.MusicLookupError) as caught:
            # Search.
            made.search_recordings('Song', 'Artist')
        # The reason is 'busy'.
        self.assertEqual(caught.exception.reason, 'busy')
        # Only two requests were made.
        self.assertEqual(len(opener.requests), 2)

    # Scenario: 400, 404, no connection and timeout. Each is a plain failure, tried once.
    def test_other_failures_are_failed_lookups_and_not_retried(self):
        # Four kinds of failure.
        for error in (http_error(400), http_error(404), urllib.error.URLError('down'), TimeoutError('slow')):
            # The failure first, then a good answer that must not be reached.
            made, opener, _ = client([error, {'recordings': []}])
            # Expect a lookup error.
            with self.assertRaises(mb.MusicLookupError) as caught:
                # Search.
                made.search_recordings('Song', 'Artist')
            # The reason is 'failed'.
            self.assertEqual(caught.exception.reason, 'failed')
            # One request only: no retry.
            self.assertEqual(len(opener.requests), 1)

    # Scenario: the user stops the run (KeyboardInterrupt). The client must let it through. A failure means Stop would be swallowed.
    def test_a_stop_request_is_not_swallowed(self):
        # A client whose first answer is a stop signal.
        made, _, _ = client([KeyboardInterrupt()])
        # The stop passes through.
        with self.assertRaises(KeyboardInterrupt):
            # Search.
            made.search_recordings('Song', 'Artist')

    # Scenario: an answer that is not JSON, and one over the size limit. Both must fail cleanly.
    def test_answer_that_is_not_json_or_too_large_fails(self):
        # An HTML page.
        made, _, _ = client([b'<html>not json</html>'])
        # Expect a lookup error.
        with self.assertRaises(mb.MusicLookupError):
            # Search.
            made.search_recordings('Song', 'Artist')
        # Lower the size limit to 10 bytes.
        with patch.object(mb, 'MAX_ANSWER_BYTES', 10):
            # A small, valid answer that is now too large.
            made, _, _ = client([b'{"recordings": []}'])
            # Expect a lookup error.
            with self.assertRaises(mb.MusicLookupError):
                # Search.
                made.search_recordings('Song', 'Artist')

    # Scenario: more requests than the per-file limit (6). A failure means one file could make unlimited requests.
    def test_request_cap_per_file(self):
        # Eight answers ready.
        made, opener, _ = client([{'recordings': []}] * 8)
        # Use up the limit.
        for _ in range(mb.MUSIC_REQUESTS_PER_FILE):
            # Each search is fine.
            made.search_recordings('Song', 'Artist')
        # One more must fail.
        with self.assertRaises(mb.MusicLookupError) as caught:
            # Search.
            made.search_recordings('Song', 'Artist')
        # The reason is 'limit'.
        self.assertEqual(caught.exception.reason, 'limit')
        # Only the limit's worth of requests were made.
        self.assertEqual(len(opener.requests), mb.MUSIC_REQUESTS_PER_FILE)

    # Scenario: a retry after a 503 uses a request of the allowance. A failure means a retry could go over the cap.
    def test_a_retry_counts_against_the_cap(self):
        # Cap of one request, with a 503 then a good answer.
        made, opener, _ = client([http_error(503, '1'), {'recordings': []}], max_requests=1)
        # Expect a lookup error.
        with self.assertRaises(mb.MusicLookupError) as caught:
            # Search.
            made.search_recordings('Song', 'Artist')
        # The reason is 'limit'.
        self.assertEqual(caught.exception.reason, 'limit')
        # Only one request was made.
        self.assertEqual(len(opener.requests), 1)

    # Scenario: every request, including the retry, asks the limiter for a turn. A failure means a request could skip the one-per-second rule.
    def test_every_request_waits_for_its_turn(self):
        # Three answers: good, a 503 with a zero wait, then good.
        opener = FakeOpener([{'recordings': []}, http_error(503, '0'), {'releases': []}])
        # A limiter that counts turns.
        limiter = NoWait()
        # A client using it, with a sleep that does nothing.
        made = mb.MusicClient(opener=opener, limiter=limiter, version_text='v1.0', sleep=lambda s: None)
        # Search (one turn).
        made.search_recordings('Song', 'Artist')
        # Release search, 503 then retry (two turns).
        made.search_releases('Album', 'Artist')
        # Three turns in total.
        self.assertEqual(limiter.turns, 3)

    # Scenario: a search with no artist. It must fail before any request. A failure means a weak search could be sent.
    def test_no_artist_means_no_request(self):
        # A client with no answers at all.
        made, opener, _ = client([])
        # Expect a lookup error.
        with self.assertRaises(mb.MusicLookupError) as caught:
            # Song search with no artist.
            made.search_recordings('Comfortably Numb', '')
        # The reason is 'needs-artist'.
        self.assertEqual(caught.exception.reason, 'needs-artist')
        # Same for an album search.
        with self.assertRaises(mb.MusicLookupError):
            # Album search with no artist.
            made.search_releases('', 'Pink Floyd')
        # No request was made.
        self.assertEqual(opener.requests, [])

    # Scenario: IDs that are not valid. A failure means untrusted text is built into an address.
    def test_bad_ids_never_reach_an_address(self):
        # A client with no answers.
        made, opener, _ = client([])
        # Three lookups with bad IDs: a path trick, an upper-case UUID and a short text.
        for call in (lambda: made.lookup_release('../../etc'), lambda: made.lookup_recording('ABC'),
                     lambda: made.lookup_isrc('x')):
            # Each must raise.
            with self.assertRaises(mb.MusicLookupError) as caught:
                # Call it.
                call()
            # The reason is 'bad-id'.
            self.assertEqual(caught.exception.reason, 'bad-id')
        # No request was made.
        self.assertEqual(opener.requests, [])

    # Scenario: check the exact addresses and parameters for three kinds of call. A failure means the service would get a wrong or expensive query.
    def test_addresses_and_parameters(self):
        # Answers for a search, a release lookup and an ISRC lookup.
        made, opener, _ = client([{'recordings': []}, sample('release_lookup'), sample('isrc_lookup')])
        # Search with a limit of 5.
        made.search_recordings('Back in Black', 'AC/DC', limit=5)
        # Look up a release.
        made.lookup_release('00000302-0000-4000-8000-000000000302')
        # Look up an ISRC with hyphens.
        made.lookup_isrc('GB-AYE-79-00498')
        # Pick out the three addresses.
        search, release, isrc = (r.full_url for r in opener.requests)
        # The search goes to the recording endpoint.
        self.assertIn('/ws/2/recording?', search)
        # The limit is passed.
        self.assertIn('limit=5', search)
        # The query is the escaped search text, URL-encoded.
        self.assertIn('query=recording%3A%22Back+in+Black%22+AND+artist%3A%22AC%2FDC%22', search)
        # The release ID is in the path.
        self.assertIn('/ws/2/release/00000302-0000-4000-8000-000000000302?', release)
        # The release lookup asks for tracks, artists, labels, groups, media, ISRCs and genres.
        self.assertIn('inc=recordings%2Bartist-credits%2Blabels%2Brelease-groups%2Bmedia%2Bisrcs%2Bgenres', release)
        # The ISRC is cleaned in the path.
        self.assertIn('/ws/2/isrc/GBAYE7900498?', isrc)

    # Scenario: a client with no opener given uses the app's shared https opener. A failure means the client would use some other opener.
    def test_default_opener_is_the_shared_https_opener(self):
        # Imported inside the test so only this test loads that module.
        import library_metadata
        # The client's opener is the shared catalog opener.
        self.assertIs(mb.MusicClient(limiter=NoWait()).get_opener(), library_metadata.CATALOG_OPENER)


# Protects reading MusicBrainz answers into plain records, with real-shaped recorded answers, including two versions of the search format and odd input.
# A failure means fields are lost or an odd answer crashes a lookup.
class ParsingTests(NoNetwork):
    # Scenario: the recorded search answer (older search format).
    def test_solr9_recording_search(self):
        # Parse it.
        found = mb.parse_recordings(sample('recording_search_solr9'))
        # Both recordings come out in order.
        self.assertEqual([r['title'] for r in found], ['Comfortably Numb', 'Comfortably Numb (live)'])
        # The first recording.
        first = found[0]
        # The artist credit is joined as printed.
        self.assertEqual(first['artist_credit'], 'Pink Floyd')
        # Length in milliseconds.
        self.assertEqual(first['length_ms'], 382000)
        # The search score.
        self.assertEqual(first['score'], 100)
        # ISRC codes.
        self.assertEqual(first['isrcs'], ['GBAYE7900498'])
        # Two releases are listed.
        self.assertEqual(len(first['releases']), 2)
        # The first release's group is an Album.
        self.assertEqual(first['releases'][0]['group']['primary_type'], 'Album')
        # Its track count.
        self.assertEqual(first['releases'][0]['track_count'], 13)
        # The second release's country.
        self.assertEqual(first['releases'][1]['country'], 'XE')
        # Join phrases are kept as printed, and a video is flagged.
        # The second recording.
        second = found[1]
        # The join phrase 'feat.' is kept as printed.
        self.assertEqual(second['artist_credit'], 'Roger Waters feat. Van Morrison')
        # Both artists are listed separately.
        self.assertEqual([a['name'] for a in second['artists']], ['Roger Waters', 'Van Morrison'])
        # It is marked as a video.
        self.assertTrue(second['video'])

    # Scenario: the newer search format must give the same facts. A failure means an upgrade of MusicBrainz's search would break the app.
    def test_solr10_shape_gives_the_same_facts(self):
        # First recording from the older format.
        nine = mb.parse_recordings(sample('recording_search_solr9'))[0]
        # First recording from the newer format.
        ten = mb.parse_recordings(sample('recording_search_solr10'))[0]
        # These fields must be equal.
        for key in ('id', 'title', 'artist_credit', 'length_ms', 'score'):
            # Compare each.
            self.assertEqual(nine[key], ten[key])
        # Numbers sent as text are read, and the extra relations are ignored.
        # Genres are read from the newer answer.
        self.assertEqual(ten['genres'], ['progressive rock', 'rock'])
        # A release group's genres are read too.
        self.assertEqual(ten['releases'][0]['group']['genres'], ['rock opera'])

    # Scenario: user-submitted tags are never taken over. A failure means unreliable crowd tags could reach the library.
    def test_folksonomy_tags_are_never_read(self):
        # The recorded answer.
        raw = sample('recording_search_solr9')
        # It does contain tags.
        self.assertIn('tags', raw['recordings'][0])
        # Parse it.
        parsed = mb.parse_recordings(raw)[0]
        # The tag text is not in the result.
        self.assertNotIn('seen live', json.dumps(parsed))
        # No tags key either.
        self.assertNotIn('tags', parsed)
        # Parse the release lookup too.
        lookup = mb.parse_release(sample('release_lookup'))
        # No folksonomy data in it.
        self.assertNotIn('folksonomy', json.dumps(lookup))

    # Scenario: the recorded release search. A failure means barcodes, totals or groups are lost.
    def test_release_search(self):
        # Parse it.
        found = mb.parse_releases(sample('release_search'))
        # Two releases.
        self.assertEqual(len(found), 2)
        # The second one's barcode.
        self.assertEqual(found[1]['barcode'], '5099902988320')
        # The second one's track total.
        self.assertEqual(found[1]['track_total'], 26)
        # Both belong to one group.
        self.assertEqual(found[1]['group']['id'], found[0]['group']['id'])

    # Scenario: the recorded release lookup with three tracks.
    def test_release_lookup(self):
        # Parse it.
        release = mb.parse_release(sample('release_lookup'))
        # Label and catalogue number.
        self.assertEqual(release['labels'], [{'name': 'Pink Floyd Records', 'catalog_number': 'PFRD 25'}])
        # The group is marked Live.
        self.assertEqual(release['group']['secondary_types'], ['Live'])
        # Genres.
        self.assertEqual(release['genres'], ['psychedelic rock', 'rock'])
        # Three tracks.
        self.assertEqual(release['track_total'], 3)
        # The tracks of the first disc.
        tracks = release['media'][0]['tracks']
        # Track titles in order.
        self.assertEqual([t['title'] for t in tracks], ['Intro', 'Money', 'Time'])
        # A track's length.
        self.assertEqual(tracks[1]['length_ms'], 382000)
        # A track's recording ID.
        self.assertEqual(tracks[1]['recording_id'], '00000112-0000-4000-8000-000000000112')
        # A track's ISRCs.
        self.assertEqual(tracks[1]['isrcs'], ['GBAYE7900112'])

    # Scenario: the answer for an ISRC lookup is read like a recording search.
    def test_isrc_lookup(self):
        # Parse it.
        found = mb.parse_recordings(sample('isrc_lookup'))
        # One recording.
        self.assertEqual(len(found), 1)
        # Its title.
        self.assertEqual(found[0]['title'], 'Comfortably Numb')

    # Scenario: wrong shapes of answer. A failure means a bad server answer would raise instead of returning nothing.
    def test_odd_answers_give_empty_results_not_errors(self):
        # Several odd inputs: nothing, a list, text, an empty object, wrong types.
        for odd in (None, [], 'x', {}, {'recordings': None}, {'recordings': [None, 5, {}]}, {'releases': 'no'}):
            # Parsing recordings gives an empty list.
            self.assertEqual(mb.parse_recordings(odd), [])
            # Parsing releases gives an empty list.
            self.assertEqual(mb.parse_releases(odd), [])
        # A release from None is an empty record.
        self.assertEqual(mb.parse_release(None), {})
        # A recording from text is an empty record.
        self.assertEqual(mb.parse_recording('x'), {})
        # A recording without a length (a video) has no length rather than zero.
        # The length is None.
        self.assertIsNone(mb.parse_recording({'id': 'a', 'title': 'T'})['length_ms'])


# Run the tests when this file is executed directly.
if __name__ == '__main__':
    # unittest.main discovers and runs the classes above.
    unittest.main()
