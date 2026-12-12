# The MusicBrainz client: asks the MusicBrainz web service about songs, albums and recordings (#391, D-242 to D-246).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""A small MusicBrainz client in standard-library Python 3.9, for the worker's music lookup.

What it does: builds search and lookup requests, sends them politely, and turns the answers into plain dicts that the
matching rules in `catalog_lookup.py` can compare. It decides nothing about what is a match (that is `catalog_lookup`)
and writes no tags (that is `library_metadata`).

The rules it keeps, all from MusicBrainz's own pages (see docs/code-reference-links.md):
  * Every request carries one User-Agent that names the app, its version and the public organisation page, and nothing
    personal (D-244). It is built in exactly one place, `user_agent()`. Python's own default agent is never used,
    because MusicBrainz throttles anonymous agents.
  * About one request a second for the whole Mac, not per process: the workers share a lock file that holds the time
    of the last request (`RequestLimiter`). MusicBrainz answers HTTP 503 above that rate.
  * A 503 is retried once after its Retry-After (at most 5 seconds); the second 503 is a failed lookup.
  * At most `MUSIC_REQUESTS_PER_FILE` requests for one file, so a bad name cannot start a flood.
  * HTTPS only, through the shared catalog opener that refuses a redirect to another host.
  * No background or scheduled calls: nothing here runs unless the worker calls it for a file.

Both shapes of search answer are read. MusicBrainz moved its search from Solr 9 to Solr 10 on 30 November 2026, in
stages, so two answers in a row can differ; the parsers read what they need and ignore the rest. A lookup by ID is
preferred over a search whenever an ID or an ISRC is known.

Only core MusicBrainz data is read (D-246): `genres` is read, the folksonomy `tags` and the ratings are never read,
because that data carries a non-commercial licence.

Entry points: `search_recordings`, `search_releases`, `lookup_release`, `lookup_recording`, `lookup_isrc` on
`MusicClient`; `user_agent`, `build_recording_query`, `build_release_query`, `valid_mbid` and the `parse_*` functions;
`music_cover` and `make_request` for the Cover Art Archive (cover pictures, D-129 to D-131).
Errors are `MusicLookupError`; a stop request (KeyboardInterrupt) is never caught.
"""
# fcntl.flock gives the cross-process lock that keeps the one-request-a-second gap (https://docs.python.org/3/library/fcntl.html).
import fcntl
# json.loads turns the answer text into Python values (https://docs.python.org/3/library/json.html).
import json
# os supplies the raw file calls for the lock file and the environment lookup (https://docs.python.org/3/library/os.html).
import os
# re holds the ID and ISRC patterns and the version finder (https://docs.python.org/3/library/re.html).
import re
# time.time and time.sleep are the default clock and pause of the request limiter.
import time
# urllib.error names the HTTP and network errors that mean a failed lookup.
import urllib.error
# urllib.parse.urlencode builds the query string with every value percent-encoded.
import urllib.parse
# urllib.request.Request carries the URL and headers (https://docs.python.org/3/library/urllib.request.html).
import urllib.request
# Path locates the shared limiter file (https://docs.python.org/3/library/pathlib.html).
from pathlib import Path

# The service address; every request goes here and only here.
API_ROOT = 'https://musicbrainz.org/ws/2/'
# The app name and the public organisation page of the header (D-244). Nothing personal belongs in either.
APP_NAME = 'MeedyaMuxer'
# The public organisation page named in the header; the audit check requires exactly this text.
CONTACT_URL = 'https://github.com/MeedyaSuite'
# The one shape of the header; the version is filled in by user_agent().
USER_AGENT_FORMAT = APP_NAME + '/{version} ( ' + CONTACT_URL + ' )'
# Used when the app did not pass its version, so the header is never blank.
UNKNOWN_VERSION = '0'
# Seconds between two requests across every worker on the Mac. MusicBrainz allows one a second on average; the
# extra margin keeps a slow clock from tipping a pair of requests under it.
MIN_INTERVAL = 1.05
# The most requests made for one file (plan 4.5).
MUSIC_REQUESTS_PER_FILE = 6
# Seconds before a request gives up.
TIMEOUT = 15
# The longest wait honoured after a 503, in seconds, and the wait used when the answer names none.
RETRY_AFTER_MAX = 5
# Wait used when a 503 names no usable Retry-After.
RETRY_AFTER_DEFAULT = 1
# The largest answer read, in bytes: a release with many tracks is a few hundred kilobytes.
MAX_ANSWER_BYTES = 16 * 1024 * 1024
# Search results asked for; MusicBrainz allows 1 to 100.
SEARCH_LIMIT = 10
# What a release lookup includes (plan 4.2): the tracks with their recordings, credits, labels, groups, discs, ISRCs, genres.
RELEASE_INC = 'recordings+artist-credits+labels+release-groups+media+isrcs+genres'
# What a recording lookup includes.
RECORDING_INC = 'artist-credits+releases+isrcs+genres'
# The lowercase hyphenated UUID of every MusicBrainz ID (MeedyaSuite-core identifier_types.toml, "musicbrainz-*").
MBID = re.compile(r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$')
# An ISRC is 12 letters and digits once the dashes are taken out.
ISRC = re.compile(r'^[A-Z]{2}[A-Z0-9]{3}[0-9]{7}$')
# The default place of the shared limiter file.
LIMITER_FILE = 'Library/Application Support/MacRemuxHelper/musicbrainz-requests.lock'


# A lookup that could not be done: the person is told the reason and the job carries on untagged (D-218).
# MusicLookupError(message, reason='failed'): `reason` is one of 'failed', 'limit' (request cap reached), 'busy' (503
# twice), 'needs-artist' (nothing to search on) or 'bad-id'.
# Signals a failed or refused lookup; the worker catches it, reports the reason and tags nothing.
class MusicLookupError(Exception):
    # Keep the plain message and a short machine-readable reason beside it.
    def __init__(self, message, reason='failed'):
        # Pass the message to Exception so str(error) shows it.
        super().__init__(message)
        # The reason the worker can test without parsing the message.
        self.reason = reason


# The version text for the header. The app passes MEEDYA_APP_VERSION like "v0.24.1 · build 73 (built ...)".
# header_version(text): returns "0.24.1-build73", "0.24.1" when no build number is there, or '0' when nothing in the
# text looks like a version. Only digits, dots and letters of the version survive, so nothing else (a path, a name)
# can reach the header through this value.
def header_version(text):
    # A missing or non-text value gives the safe default.
    # isinstance() test: the environment value or caller input may be None or another type.
    if not isinstance(text, str):
        # Safe default so the header always has a version part.
        return UNKNOWN_VERSION
    # The first dotted number, with an optional "build N" after it.
    found = re.search(r'(\d+(?:\.\d+)+)(?:\D+build\s*(\d+))?', text)
    # Nothing that looks like a version: use the default.
    # re.search returns None when no dotted number exists.
    if not found:
        # Same safe default.
        return UNKNOWN_VERSION
    # Version, plus the build number joined with "-build" when there is one (build numbers count up for ever, A18).
    # Conditional expression: append '-build' plus the number only if group 2 matched.
    return found.group(1) + ('-build' + found.group(2) if found.group(2) else '')


# The one User-Agent for every MusicBrainz request (D-244).
# user_agent(version_text=None): `version_text` defaults to the MEEDYA_APP_VERSION environment variable the app sets.
# Returns e.g. "MeedyaMuxer/0.24.1-build73 ( https://github.com/MeedyaSuite )".
def user_agent(version_text=None):
    # Read the app's version from the environment when the caller gave none.
    # None means the caller did not pass a version.
    if version_text is None:
        # os.environ.get returns '' when the app did not set it.
        version_text = os.environ.get('MEEDYA_APP_VERSION', '')
    # Fill the single template so there is exactly one shape.
    # str.format replaces {version} in the single template.
    return USER_AGENT_FORMAT.format(version=header_version(version_text))


# True when the text is a MusicBrainz ID (lowercase hyphenated UUID). Used before an ID is put in an address or a file.
# Input: any value. Output: True or False. Never raises.
def valid_mbid(value):
    # A non-text value is never an ID.
    # MBID.match anchors at the start (the pattern also anchors the end), bool() turns the match object into True or False.
    return isinstance(value, str) and bool(MBID.match(value))


# Normalise an ISRC: letters and digits only, upper case. Returns the 12-character code or '' when it is not one.
# Input: any value. Output: the 12-character upper-case code or an empty string. Never raises.
def clean_isrc(value):
    # Dashes and spaces are common in tags; drop everything that is not a letter or a digit.
    code = re.sub(r'[^A-Za-z0-9]', '', value).upper() if isinstance(value, str) else ''
    # Only a well-formed code is returned.
    # Conditional expression: a code that fails the pattern is discarded.
    return code if ISRC.match(code) else ''


# ---------------------------------------------------------------- Lucene text

# Characters that are operators in a bare Lucene term (MeedyaSuite-core lucene.rs, tested there).
# A set of the characters Lucene treats as operators; set() of a string makes one member per character; the backslash is doubled in the source literal.
LUCENE_SPECIAL = set('+-!(){}[]^"~*?:\\/&|')


# Escape every Lucene operator character with a backslash, for a bare (unquoted) term.
# Input: text. Output: the text with each operator character preceded by a backslash.
def escape_lucene(value):
    # Walk the text once; a backslash goes before each special character.
    # Generator expression inside str.join: prefix special characters, copy the rest.
    return ''.join('\\' + c if c in LUCENE_SPECIAL else c for c in value)


# Wrap a value as a Lucene phrase: "<value>" with only the backslash and the double quote escaped. The backslash is
# done first so the backslashes added for quotes are not escaped again. Inside a phrase ( ) : ? and the like are text.
# Input: text. Output: the text as a quoted Lucene phrase with backslash and quote escaped.
def quote_phrase(value):
    # Backslash first, then the quote.
    # str.replace twice: backslash first, then quote, so the added backslashes are not doubled.
    return '"' + value.replace('\\', '\\\\').replace('"', '\\"') + '"'


# A complete field clause such as artist:"AC/DC". `field` is a literal from this file; only `value` is file-derived.
# Input: a field name literal and a value. Output: text like artist:"AC/DC".
def phrase_clause(field, value):
    # Field name stays outside the quotes.
    # Join the field, a colon and the quoted phrase.
    return field + ':' + quote_phrase(value)


# Remove trailing "(...)" or "[...]" groups from a search term ("Song (2011 Remastered Version)" becomes "Song").
# A leading group is kept, an unbalanced one is left, and a term that would become empty is kept as it is. This can
# drop a bracket that is part of the real title; accepted for tagging, as in MeedyaSuite-core.
# Input: a search term. Output: the term without trailing bracket groups (see the block above for the exact rules).
def strip_trailing_bracket_groups(term):
    # Work on the trimmed text.
    # Remove leading and trailing spaces first so a closing bracket is really last.
    text = term.strip()
    # Keep removing while the text ends with a closing bracket.
    # Loop while the last character closes a group; an empty string stops the loop.
    while text and text[-1] in ')]':
        # Pick the matching pair for the closer at the end.
        # Tuple unpacking from a conditional expression: choose the pair that matches the closing bracket.
        opener, closer = ('(', ')') if text[-1] == ')' else ('[', ']')
        # Count nesting from the end backwards to find the group's opener.
        # depth counts open groups while scanning backwards; start will hold the opener's position.
        depth, start = 0, None
        # range with step -1 walks from the last character to the first.
        for index in range(len(text) - 1, -1, -1):
            # A closer deepens, an opener shallows; depth 0 again means the group started here.
            # A closer seen while walking backwards opens a nested level.
            if text[index] == closer:
                # One level deeper.
                depth += 1
            # An opener closes one level.
            elif text[index] == opener:
                # One level back out.
                depth -= 1
                # Back to zero: this opener matches the final closer.
                if depth == 0:
                    # Remember where the group starts.
                    start = index
                    # Stop scanning; the group is found.
                    break
        # An unbalanced closer is left alone.
        # No matching opener was found.
        if start is None:
            # Leave the while loop and keep the text as it is.
            break
        # What is left once the group is cut off.
        # The text before the group, trimmed.
        rest = text[:start].strip()
        # Removing it would empty the term ("[Intro]"): keep the original.
        # Nothing would remain.
        if not rest:
            # Keep the original so the term is not emptied.
            break
        # Continue with the shortened text; another trailing group may follow.
        text = rest
    # The term with trailing groups removed.
    return text


# The search text for a recording (a single song), or None when there is nothing safe to search on.
# build_recording_query(title, artist, album='', isrc=''): an ISRC alone is enough (exact lookup form). Otherwise BOTH
# a title and an artist are needed: a title alone is too common (MeedyaConverter's rule, plan 4.2). Brackets at the end
# of title, artist and album are removed first. Returns the Lucene text, or None.
def build_recording_query(title, artist, album='', isrc=''):
    # An ISRC identifies one recording; search on it alone.
    # Normalise the ISRC first.
    code = clean_isrc(isrc)
    # A valid ISRC was given.
    if code:
        # Lucene field query that matches exactly that code.
        return 'isrc:' + code
    # Strip version suffixes that MusicBrainz's own titles do not carry.
    # `or ''` turns None into an empty string so strip() is safe.
    title = strip_trailing_bracket_groups(title or '')
    # Same clean-up for the artist.
    artist = strip_trailing_bracket_groups(artist or '')
    # Same clean-up for the album.
    album = strip_trailing_bracket_groups(album or '')
    # No artist (or no title) means no search at all.
    # Either part missing means a search would be too vague.
    if not title or not artist:
        # No safe search exists.
        return None
    # The two required clauses, each quoted so a multi-word value stays one phrase.
    # Required clauses: recording title and artist name.
    parts = [phrase_clause('recording', title), phrase_clause('artist', artist)]
    # An album narrows the search to recordings on a release with that title.
    # An album is optional.
    if album:
        # Adds a release clause to narrow the match.
        parts.append(phrase_clause('release', album))
    # Lucene AND requires every clause to match.
    return ' AND '.join(parts)


# The search text for a release (an album, or a concert on one disc), or None when title or artist is missing.
# Inputs: album title and artist. Output: Lucene text or None.
def build_release_query(title, artist):
    # Strip version suffixes as for recordings.
    # Same clean-up as for recordings.
    title = strip_trailing_bracket_groups(title or '')
    # Same clean-up for the artist.
    artist = strip_trailing_bracket_groups(artist or '')
    # Both are required: an album title alone is too common.
    # Both are required for a release search.
    if not title or not artist:
        # Nothing safe to search on.
        return None
    # Release title AND artist, each as a quoted phrase.
    return phrase_clause('release', title) + ' AND ' + phrase_clause('artist', artist)


# ---------------------------------------------------------------- one request a second, across processes

# Keeps requests at least `interval` seconds apart across every process that shares the lock file.
# RequestLimiter(path=None, interval=MIN_INTERVAL, clock=time.time, sleep=time.sleep): the clock and the sleep can be
# replaced in tests. The file holds the time the last request started; an exclusive flock is held while waiting, so
# two workers take turns.
# See the block above: shared across processes through a lock file.
class RequestLimiter:
    # Remember where the file is and how time is measured.
    # Inputs: lock file path (default in Application Support), the gap in seconds, and replaceable clock and sleep functions for tests.
    def __init__(self, path=None, interval=MIN_INTERVAL, clock=time.time, sleep=time.sleep):
        # The default is the shared file in the user's Application Support folder.
        # Path.home() / name uses the / operator of pathlib to join.
        self.path = Path(path) if path else Path.home() / LIMITER_FILE
        # The gap, the clock and the sleep function.
        self.interval, self.clock, self.sleep = interval, clock, sleep
        # The last time seen by this process, used when the file cannot be used.
        self.local_last = 0.0

    # Wait until a request may be sent, then record that one starts now. Side effect: creates the lock file (mode 0600)
    # and its folder, may sleep. If the file cannot be used (a read-only disk) the gap is still kept within this process.
    # Called before each request. Blocks until the gap is kept; returns nothing.
    def wait_turn(self):
        # Try the shared file first.
        # OSError from the folder or the file falls to wait_local() below.
        try:
            # The folder is private to the user.
            # parents=True creates missing folders, exist_ok=True accepts an existing one.
            self.path.parent.mkdir(parents=True, exist_ok=True)
            # Open (or create) the file for reading and writing.
            # os.O_RDWR | os.O_CREAT opens for read and write, creating if absent; 0o600 is owner-only permission in octal.
            descriptor = os.open(str(self.path), os.O_RDWR | os.O_CREAT, 0o600)
        # A folder that cannot be made or a file that cannot be opened falls back to this process alone.
        except OSError:
            # Fall back to the in-process gap.
            self.wait_local()
            # Nothing more to do on the fallback path.
            return
        # Always close the descriptor, which also drops the lock.
        # The lock, the timing and the write sit inside try so finally always closes the descriptor.
        try:
            # Block until no other worker holds the lock: they queue here.
            # Exclusive lock: other workers wait here until this one closes the descriptor.
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            # Read the time of the last request, if any.
            # Time the previous request started, 0.0 if never.
            last = self.read_time(descriptor)
            # Current time from the injected clock.
            now = self.clock()
            # A time in the future means the clock was set back: do not wait longer than one interval.
            # The stored time is later than now.
            if last > now:
                # Treat it as now so the wait is at most one interval.
                last = now
            # How long until the gap is over.
            # Seconds still to wait; zero or negative means the gap is already over.
            wait = last + self.interval - now
            # Sleep only when needed, then read the clock again.
            # Sleep only when needed.
            if wait > 0:
                # Pause (an injected function in tests).
                self.sleep(wait)
                # Read the clock again after sleeping.
                now = self.clock()
            # Record this request's start so the next worker measures from it.
            # Move to the start of the file before overwriting.
            os.lseek(descriptor, 0, os.SEEK_SET)
            # Cut the file to zero length so no old digits remain.
            os.ftruncate(descriptor, 0)
            # Write the time as ASCII text; repr keeps full float precision.
            os.write(descriptor, repr(now).encode('ascii'))
        finally:
            # Closing releases the flock and frees the descriptor.
            os.close(descriptor)

    # Read the stored time from an open descriptor; 0.0 when the file is empty or unreadable text.
    # Input: an open file descriptor. Output: a float time. Never raises for bad content.
    def read_time(self, descriptor):
        # From the start of the file.
        # Go to the start to read the stored value.
        os.lseek(descriptor, 0, os.SEEK_SET)
        # A time is a short decimal number.
        # Read at most 64 bytes: a stored time is far shorter.
        raw = os.read(descriptor, 64)
        # float() raises ValueError for anything else.
        # float() raises ValueError on text that is not a number; handled by the except below.
        try:
            # Empty text becomes 0 so float() gets a number.
            return float(raw.decode('ascii').strip() or 0)
        # Not a number, or not ASCII.
        except (ValueError, UnicodeDecodeError):
            # Treat unreadable content as never.
            return 0.0

    # The fallback when the shared file is not usable: keep the gap inside this process only.
    # Used when the lock file cannot be opened; keeps the gap inside this process only.
    def wait_local(self):
        # Time since this process's last request.
        # Current time.
        now = self.clock()
        # Seconds until this process may send again.
        wait = self.local_last + self.interval - now
        # Sleep only if the gap is not over.
        if wait > 0:
            # Pause.
            self.sleep(wait)
            # Re-read the clock after sleeping.
            now = self.clock()
        # Remember when this process last sent.
        self.local_last = now


# ---------------------------------------------------------------- the client

# Asks MusicBrainz and parses the answers. One MusicClient is made for one file (the request cap counts per client).
# MusicClient(opener=None, limiter=None, version_text=None, max_requests=MUSIC_REQUESTS_PER_FILE, sleep=time.sleep):
# the opener defaults to the shared catalog opener (HTTPS only, no redirect to another host); tests pass a fake.
# One client per file; see the block above.
class MusicClient:
    # Set up the collaborators and the counter.
    # Inputs are described in the block above; all are replaceable in tests.
    def __init__(self, opener=None, limiter=None, version_text=None, max_requests=MUSIC_REQUESTS_PER_FILE,
                 sleep=time.sleep):
        # The opener is looked up late so importing this file does not load the large library module.
        self.opener = opener
        # The shared limiter, or a replacement in tests.
        self.limiter = limiter or RequestLimiter()
        # The header is fixed for the life of the client.
        self.agent = user_agent(version_text)
        # The cap and the number of requests sent so far.
        self.max_requests, self.sent = max_requests, 0
        # Used to wait out a Retry-After.
        self.sleep = sleep

    # The opener to use: the one given, or the shared catalog opener.
    # Returns the opener object (something with an open(request, timeout=) method), creating the shared one on first use.
    def get_opener(self):
        # Import here, not at the top: library_metadata is large and imports a great deal.
        # Not yet chosen.
        if self.opener is None:
            # Imported inside the function on purpose (see the comment above).
            import library_metadata
            # The shared opener that refuses redirects to other hosts.
            self.opener = library_metadata.CATALOG_OPENER
        # The opener in use.
        return self.opener

    # Send one GET and return the parsed JSON. `path` is relative to API_ROOT; `params` are query values.
    # Raises MusicLookupError: 'limit' when the per-file cap is reached, 'busy' after a second 503, 'failed' otherwise.
    # Returns the parsed JSON (dict or list) of one GET request.
    def get(self, path, params=None):
        # Always ask for JSON, whatever else is wanted.
        # Copy so the caller's dict is not changed.
        query = dict(params or {})
        # MusicBrainz returns XML unless fmt=json is asked for.
        query['fmt'] = 'json'
        # The address is built from fixed parts plus encoded values; the root is HTTPS by construction.
        # urllib.parse.urlencode percent-encodes each value.
        url = API_ROOT + path + '?' + urllib.parse.urlencode(query)
        # One automatic retry after a 503.
        # Two tries at most: the first, and one retry after a 503.
        for attempt in (1, 2):
            # Stop when the cap is reached: a bad name must not start a flood.
            # Count of requests already sent for this file.
            if self.sent >= self.max_requests:
                # 'limit' lets the worker report that the cap stopped the lookup.
                raise MusicLookupError('Too many MusicBrainz requests for one file.', 'limit')
            # Never send a blank or library-default agent (MusicBrainz throttles those).
            # Defence in depth: refuse a blank agent or one that looks like a library default.
            if not self.agent or 'python' in self.agent.lower():
                # Fail before any request is sent.
                raise MusicLookupError('No valid User-Agent.', 'failed')
            # Wait for the shared one-a-second turn, then count the request.
            # May sleep up to about a second.
            self.limiter.wait_turn()
            # Count it now, even if it later fails, so retries cannot exceed the cap.
            self.sent += 1
            # Build the request with our header and a JSON Accept.
            # The header dictionary carries our agent and a JSON Accept; noqa/nosec markers tell linters the fixed https root is safe.
            request = urllib.request.Request(  # noqa: S310  # nosec B310 - API_ROOT is a fixed https address
                url, headers={'User-Agent': self.agent, 'Accept': 'application/json'})
            # Network and HTTP failures are handled by the except clauses below.
            try:
                # Open with a timeout; the with-statement closes the connection.
                # response is closed on leaving the block.
                with self.get_opener().open(request, timeout=TIMEOUT) as response:  # noqa: S310  # nosec B310
                    # Read at most the cap plus one byte, so an oversized answer is noticed and refused.
                    # One byte over the cap shows the answer was too large.
                    body = response.read(MAX_ANSWER_BYTES + 1)
                # An answer that is too large is not parsed.
                # Oversized answers are refused unread.
                if len(body) > MAX_ANSWER_BYTES:
                    # 'failed' is the generic reason.
                    raise MusicLookupError('MusicBrainz sent an answer that is too large.', 'failed')
                # Bytes to text to Python values.
                # Decode bytes as UTF-8 then parse; a bad one raises ValueError, handled below.
                return json.loads(body.decode('utf-8'))
            # An HTTP status other than 200.
            # HTTPError is a subclass of URLError, so it must be listed first.
            except urllib.error.HTTPError as error:
                # 503 means "slow down": retry once after the time it names.
                # Only the first 503 is retried.
                if error.code == 503 and attempt == 1:
                    # Wait the time the server asked for, capped at 5 seconds.
                    self.sleep(retry_after(error))
                    # Go round the loop for the second attempt.
                    continue
                # A second 503 is "busy"; every other status is a plain failure.
                # String formatting with % puts the status code in the message.
                raise MusicLookupError('MusicBrainz answered HTTP %d.' % error.code,
                                       'busy' if error.code == 503 else 'failed')
            # No connection, a time-out, an answer that is not JSON or not UTF-8: all are a failed lookup.
            # ValueError covers bad JSON and bad UTF-8.
            except (urllib.error.URLError, OSError, ValueError) as error:
                # MusicLookupError is a plain Exception, so one raised above is not caught here (it is not a ValueError).
                # Only the class name goes in the message, not details that might hold addresses.
                raise MusicLookupError('MusicBrainz lookup failed: %s' % error.__class__.__name__)

    # Search for recordings (single songs). Returns a list of parsed recordings, best first; [] when nothing fits.
    # Raises MusicLookupError('needs-artist') when there is no title and artist to search on and no ISRC.
    # Inputs: title, artist, optional album and ISRC, and a result limit.
    def search_recordings(self, title, artist, album='', isrc='', limit=SEARCH_LIMIT):
        # Build the Lucene text, or refuse.
        # None when too little is known.
        query = build_recording_query(title, artist, album, isrc)
        # Refuse instead of sending a vague search.
        if query is None:
            # 'needs-artist' tells the worker to skip the lookup.
            raise MusicLookupError('A recording search needs both a title and an artist.', 'needs-artist')
        # Ask the recording index and parse its list.
        # GET recording?query=...&limit=... and parse the list.
        return parse_recordings(self.get('recording', {'query': query, 'limit': limit}))

    # Search for releases (albums, or a concert released as one). Same errors as search_recordings.
    # Inputs: title and artist plus a result limit.
    def search_releases(self, title, artist, limit=SEARCH_LIMIT):
        # None when title or artist is missing.
        query = build_release_query(title, artist)
        # Refuse a vague search.
        if query is None:
            # Same reason code as for recordings.
            raise MusicLookupError('A release search needs both a title and an artist.', 'needs-artist')
        # GET release?query=... and parse the list.
        return parse_releases(self.get('release', {'query': query, 'limit': limit}))

    # Look a release up by ID with its tracks, credits, labels, groups, discs, ISRCs and genres. Returns one parsed release.
    # Input: a MusicBrainz release ID. Output: a parsed release dict.
    def lookup_release(self, mbid):
        # An ID that is not a lowercase UUID is never put in an address.
        # Reject anything that is not a lowercase UUID.
        if not valid_mbid(mbid):
            # 'bad-id' lets the worker say the stored ID was unusable.
            raise MusicLookupError('Not a MusicBrainz ID.', 'bad-id')
        # inc= asks for the extra data listed in RELEASE_INC.
        return parse_release(self.get('release/' + mbid, {'inc': RELEASE_INC}))

    # Look a recording up by ID. Returns one parsed recording.
    # Input: a recording ID. Output: a parsed recording dict.
    def lookup_recording(self, mbid):
        # Reject anything that is not a lowercase UUID.
        if not valid_mbid(mbid):
            # Same refusal.
            raise MusicLookupError('Not a MusicBrainz ID.', 'bad-id')
        # inc= asks for the data in RECORDING_INC.
        return parse_recording(self.get('recording/' + mbid, {'inc': RECORDING_INC}))

    # Look the recordings with an ISRC up. Returns a list of parsed recordings (one ISRC can name several).
    # Input: an ISRC in any dash/case style. Output: list of parsed recordings.
    def lookup_isrc(self, isrc):
        # Normalise it.
        code = clean_isrc(isrc)
        # Not a valid ISRC.
        if not code:
            # 'bad-id' again.
            raise MusicLookupError('Not an ISRC.', 'bad-id')
        # Lookup by ISRC returns every recording that carries it.
        return parse_recordings(self.get('isrc/' + code, {'inc': RECORDING_INC}))


# The seconds to wait after a 503: the Retry-After header as whole seconds, between 0 and RETRY_AFTER_MAX; a header that
# is missing or is a date gives RETRY_AFTER_DEFAULT.
# Input: an HTTPError. Output: seconds (float) to wait.
def retry_after(error):
    # The header may be missing on a synthetic error object.
    # getattr with a default avoids AttributeError on error objects without headers.
    headers = getattr(error, 'headers', None)
    # The header text or None.
    raw = headers.get('Retry-After') if headers is not None else None
    # Only plain seconds are read; an HTTP date falls to the default.
    # float() raises on None (no header) or on an HTTP date; handled by the except below.
    try:
        # Plain seconds.
        seconds = float(raw)
    # Missing (None) or not numeric.
    except (TypeError, ValueError):
        # Use the default.
        seconds = RETRY_AFTER_DEFAULT
    # Never wait longer than the cap, never a negative time.
    # min caps the top, max stops negatives.
    return max(0.0, min(seconds, RETRY_AFTER_MAX))


# ---------------------------------------------------------------- reading the answers (Solr 9 and Solr 10 shapes)

# A whole number from a value that may be an int, a numeric string or missing. Returns None when it is not one.
# Input: any value. Output: an int or None.
def to_int(value):
    # bool is a kind of int in Python; a flag is not a number here.
    # True/False are ints in Python.
    if isinstance(value, bool):
        # A flag is not a number.
        return None
    try:
        # Converts ints, floats and numeric strings.
        return int(value)
    # None or text that is not a number.
    except (TypeError, ValueError):
        # Not a number.
        return None


# The text of a value, or '' when it is not text.
# Input: any value. Output: trimmed text or ''.
def text(value):
    # Non-text becomes an empty string.
    return value.strip() if isinstance(value, str) else ''


# A list from a value that may be a list or missing.
# Input: any value. Output: the list or [].
def as_list(value):
    # Guards loops against None and other types.
    return value if isinstance(value, list) else []


# The artists of an artist credit. `credit` is MusicBrainz's "artist-credit" list. Returns (credit text with the join
# phrases as printed, [{'id', 'name'}] for each artist). The credited name wins over the artist's own name.
# Input: the raw artist-credit list. Output: tuple (printed text, artists).
def read_credit(credit):
    # The pieces of the printed credit and the artist list.
    printed, artists = [], []
    # Loop over the credited artists in order.
    for item in as_list(credit):
        # Items that are not objects are skipped.
        # Ignore malformed entries.
        if not isinstance(item, dict):
            # Skip it.
            continue
        # The artist object may be missing in a thin answer.
        # Thin answers may lack the artist object.
        artist = item.get('artist') if isinstance(item.get('artist'), dict) else {}
        # The name this release prints, else the artist's own name.
        # The credited name, else the artist name.
        name = text(item.get('name')) or text(artist.get('name'))
        # Skip entries with no usable name.
        if name:
            # Append the name plus its join phrase such as ' & ' or ' feat. '.
            printed.append(name + (item.get('joinphrase') if isinstance(item.get('joinphrase'), str) else ''))
            # The structured list keeps the ID and name.
            artists.append({'id': text(artist.get('id')), 'name': name})
    # Return the printed credit and the artists.
    return ''.join(printed).strip(), artists


# The names of the genres in a "genres" list (core data only; "tags" is never read, D-246), most voted first.
# Input: raw genres list. Output: list of names, most voted first.
def read_genres(genres):
    # Keep objects with a name; the vote count only orders them.
    # List comprehension of (votes, name) pairs; to_int(...) or 0 treats a missing count as 0.
    found = [(to_int(g.get('count')) or 0, text(g.get('name'))) for g in as_list(genres) if isinstance(g, dict)]
    # Highest count first; sorted is stable so equal counts keep MusicBrainz's order.
    # sorted with key=-count puts higher counts first; names that are empty are dropped.
    return [name for count, name in sorted(found, key=lambda pair: -pair[0]) if name]


# The release group of a release as a plain dict. Accepts the object MusicBrainz sends; anything else gives {}.
# Input: release-group object. Output: dict with id, title, types, first date, genres.
def read_group(group):
    # A missing or odd value is an empty group.
    # Missing or malformed.
    if not isinstance(group, dict):
        # An empty group.
        return {}
    # A dict of cleaned text values; secondary types and genres are lists.
    return {'id': text(group.get('id')), 'title': text(group.get('title')),
            'primary_type': text(group.get('primary-type')),
            'secondary_types': [text(t) for t in as_list(group.get('secondary-types')) if text(t)],
            'first_release_date': text(group.get('first-release-date')),
            'genres': read_genres(group.get('genres'))}


# One recording from a search result or a lookup, as a plain dict:
# id, title, artist_credit (printed), artists [{id,name}], length_ms (None when unknown, e.g. a video), score (0-100 or
# None), isrcs, genres, video (bool), releases [{id, title, date, country, status, group, track_count, track_position}].
# Input: one recording object. Output: a dict (see block above), or {} when data is not an object.
def parse_recording(data):
    # Not an object: nothing to read.
    # Not an object.
    if not isinstance(data, dict):
        # Nothing to read.
        return {}
    # Printed credit and artist list.
    credit, artists = read_credit(data.get('artist-credit'))
    # Releases this recording appears on.
    releases = []
    # Walk the releases.
    for release in as_list(data.get('releases')):
        # Skip malformed entries.
        if not isinstance(release, dict):
            # Next release.
            continue
        # Search results list the media of each release: the track count and this recording's position are inside.
        media = [m for m in as_list(release.get('media')) if isinstance(m, dict)]
        # One dict per release; track_count sums the media counts or is None.
        releases.append({'id': text(release.get('id')), 'title': text(release.get('title')),
                         'date': text(release.get('date')), 'country': text(release.get('country')),
                         'status': text(release.get('status')),
                         'group': read_group(release.get('release-group')),
                         'track_count': sum(to_int(m.get('track-count')) or 0 for m in media) or None})
    # The recording as a plain dict; video is True only when MusicBrainz says exactly true.
    return {'id': text(data.get('id')), 'title': text(data.get('title')), 'artist_credit': credit, 'artists': artists,
            'length_ms': to_int(data.get('length')), 'score': to_int(data.get('score')),
            'isrcs': [i for i in as_list(data.get('isrcs')) if isinstance(i, str)],
            'genres': read_genres(data.get('genres')), 'video': data.get('video') is True,
            'releases': releases}


# The recordings of a search or ISRC answer. The list sits under "recordings" in both shapes; a missing list is [].
# Input: a search or ISRC answer. Output: list of recording dicts.
def parse_recordings(data):
    # A non-object answer has no list.
    # Not an object.
    if not isinstance(data, dict):
        # No list.
        return []
    # Parse each and drop empties (an object with no id is not usable).
    return [item for item in (parse_recording(r) for r in as_list(data.get('recordings'))) if item.get('id')]


# One release (a search result, or a full lookup with media and tracks), as a plain dict: id, title, artist_credit,
# artists, date, country, status, barcode, labels [{name, catalog_number}], group, genres, score and media
# [{position, format, track_count, tracks [{id, position, number, title, length_ms, recording_id}]}].
# track_total is the track count of the whole release, from the media.
# Input: one release object. Output: a dict (see block above) or {}.
def parse_release(data):
    # Not an object.
    if not isinstance(data, dict):
        # Nothing to read.
        return {}
    # Printed credit and artist list.
    credit, artists = read_credit(data.get('artist-credit'))
    # One entry per disc or medium.
    media = []
    # Walk the media.
    for medium in as_list(data.get('media')):
        # Skip malformed media.
        if not isinstance(medium, dict):
            # Next medium.
            continue
        # The tracks of this medium.
        tracks = []
        # Walk the tracks.
        for track in as_list(medium.get('tracks')):
            # Skip malformed tracks.
            if not isinstance(track, dict):
                # Next track.
                continue
            # The recording behind a track, when the lookup included recordings.
            recording = track.get('recording') if isinstance(track.get('recording'), dict) else {}
            # One dict per track; the credit comes from the track, else its recording.
            tracks.append({'id': text(track.get('id')), 'position': to_int(track.get('position')),
                           'number': text(track.get('number')), 'title': text(track.get('title')),
                           # A track's own length, else its recording's.
                           'length_ms': to_int(track.get('length')) or to_int(recording.get('length')),
                           'recording_id': text(recording.get('id')),
                           'isrcs': [i for i in as_list(recording.get('isrcs')) if isinstance(i, str)],
                           'artist_credit': read_credit(track.get('artist-credit') or recording.get('artist-credit'))[0]})
        # The medium dict; track_count falls back to the number of tracks read.
        media.append({'position': to_int(medium.get('position')), 'format': text(medium.get('format')),
                      'track_count': to_int(medium.get('track-count')) if to_int(medium.get('track-count')) is not None
                      else len(tracks), 'tracks': tracks})
    # Labels and catalogue numbers of the release.
    labels = []
    # Walk the label entries.
    for info in as_list(data.get('label-info')):
        # Ignore malformed entries.
        if isinstance(info, dict):
            # The label object may be missing.
            label = info.get('label') if isinstance(info.get('label'), dict) else {}
            # Name and catalogue number.
            labels.append({'name': text(label.get('name')), 'catalog_number': text(info.get('catalog-number'))})
    # The release as a plain dict; track_total sums the media counts, else uses the release's own count.
    return {'id': text(data.get('id')), 'title': text(data.get('title')), 'artist_credit': credit, 'artists': artists,
            'date': text(data.get('date')), 'country': text(data.get('country')), 'status': text(data.get('status')),
            'barcode': text(data.get('barcode')), 'labels': labels, 'group': read_group(data.get('release-group')),
            'genres': read_genres(data.get('genres')), 'score': to_int(data.get('score')), 'media': media,
            'track_total': sum(m['track_count'] or 0 for m in media) or to_int(data.get('track-count'))}


# The releases of a release search. Same shape rules as parse_recordings.
# Input: a release search answer. Output: list of release dicts.
def parse_releases(data):
    # Not an object.
    if not isinstance(data, dict):
        # No list.
        return []
    # Drop entries without an id.
    return [item for item in (parse_release(r) for r in as_list(data.get('releases'))) if item.get('id')]


# ---------------------------------------------------------------- cover art (Cover Art Archive; D-129 to D-131, D-246)

# The Cover Art Archive: no key, and "no rate limiting rules" on its own page; still at most COVER_REQUESTS requests a file.
# Cover Art Archive address.
COVER_ROOT = 'https://coverartarchive.org/'
# Cap on cover requests for one file.
COVER_REQUESTS = 4
# The listing of one release is small JSON; anything much larger is not read.
# Largest listing read, in bytes (2 MiB).
MAX_LISTING_BYTES = 2 * 1024 * 1024


# A request for an address with the one User-Agent (D-244) and an Accept header. This is the only place outside
# MusicClient that names the header, so the audit check (tools/audit-checks/check_user_agent.py) stays satisfied.
# make_request(url, accept='*/*', version_text=None): returns a urllib.request.Request.
# Builds a Request with the one agent.
def make_request(url, accept='*/*', version_text=None):
    # The header text, from the single builder; never blank and never the library default.
    # The agent text.
    agent = user_agent(version_text)
    # The address is checked by the caller (catalog_artwork allows only known HTTPS hosts).
    # The header names are set here only.
    return urllib.request.Request(url, headers={'User-Agent': agent, 'Accept': accept})  # noqa: S310  # nosec B310


# Cover Art Archive addresses are listed as plain http in its answers; they are fetched as https.
# https_cover_url(url): returns the same address with https when it is an http address on coverartarchive.org or archive.org.
# Input: any value. Output: an https address, or the value unchanged.
def https_cover_url(url):
    # Only a text address is changed.
    # Only plain http text addresses are candidates.
    if isinstance(url, str) and url.startswith('http://'):
        # Read the host and let the allowed-host test decide.
        # Imported late (large module).
        import library_metadata
        # Host allowed-list test.
        if library_metadata.cover_archive_host(urllib.parse.urlsplit(url).hostname):
            # Swap the scheme, keep the rest.
            return 'https://' + url[len('http://'):]
    # Not an http address, or not an allowed host: leave it unchanged.
    return url


# The pictures of a listing as (original address, 1200 pixel address) for the one marked "front", or (None, None).
# cover_front(listing): `listing` is the parsed JSON of coverartarchive.org/release/{id}/. The image with "front": true
# is preferred; else the first whose types include "Front". The 1200 pixel address is the listing's own thumbnail entry.
# Returns (original address, 1200 pixel address) or (None, None).
def cover_front(listing):
    # A listing is an object with an "images" list.
    # Take the images list from a dict listing, else None.
    images = listing.get('images') if isinstance(listing, dict) else None
    # Keep dict entries only; otherwise an empty list.
    images = [i for i in images if isinstance(i, dict)] if isinstance(images, list) else []
    # The marked front picture, or the first typed Front.
    # next() returns the first match or None; the second next() is the fallback.
    front = next((i for i in images if i.get('front') is True), None) or next(
        (i for i in images if 'Front' in (i.get('types') or [])), None)
    # No front picture.
    if not front:
        # Neither address.
        return None, None
    # The 1200 entry of the thumbnails, when it is there.
    # The thumbnails map, when present.
    thumbnails = front.get('thumbnails') if isinstance(front.get('thumbnails'), dict) else {}
    # Both addresses upgraded to https where allowed.
    return https_cover_url(front.get('image')), https_cover_url(thumbnails.get('1200'))


# The front cover of a release, ready to embed: (bytes, [plain lines]) or (None, [plain lines]) when there is none or
# it could not be used. NEVER raises for a cover that cannot be had: a cover is an extra, so the tagging goes on without it.
# music_cover(release_id, opener=None, request=None, front_cover=None): reads the release's listing, takes the picture
# marked front, downloads the original (JPEG or PNG, at most 16 MB: catalog_artwork), and passes it through
# image_rules.front_cover (header first, at most 5000 pixels or the person's lower setting). When the original is
# refused or too big, no cover is written: a 1200 pixel copy is never used (D-376). Called only for a certain edition (D-246 rule 9).
# `opener` and `front_cover` are replaced in tests; a stop request (KeyboardInterrupt) is never caught.
# See the block above.
def music_cover(release_id, opener=None, request=None, front_cover=None):
    # An ID that is not a MusicBrainz ID is never put in an address.
    # Never put an unchecked ID in an address.
    if not valid_mbid(release_id):
        # No cover and a plain line.
        return None, ['Cover: not a MusicBrainz release ID.']
    # The helpers live in the large module and the picture module; both are imported only when a cover is wanted.
    # Imported late (large module).
    import library_metadata
    # The picture rules, imported late too.
    import image_rules
    # Test opener or the shared artwork opener.
    opener = opener or library_metadata.ARTWORK_OPENER
    # Test request builder or the real one.
    request = request or make_request
    # Test hook or the real picture rules.
    front_cover = front_cover or image_rules.front_cover
    # The listing.
    # Fetching the listing can fail in many ways; each is turned into a plain 'no cover' line below.
    try:
        # Opens the release's listing with a JSON Accept.
        with opener.open(request(COVER_ROOT + 'release/' + release_id + '/', 'application/json'), timeout=TIMEOUT) as response:
            # Refuse a redirect off the allowed servers.
            if not library_metadata.artwork_address_allowed(response.geturl()):
                # No cover used.
                return None, ['Cover: the Cover Art Archive redirected outside its servers; no cover was used.']
            # One byte over detects an oversized listing.
            body = response.read(MAX_LISTING_BYTES + 1)
        # Too large.
        if len(body) > MAX_LISTING_BYTES:
            # No cover used.
            return None, ['Cover: the Cover Art Archive listing was too large; no cover was used.']
        # Parse the listing.
        listing = json.loads(body.decode('utf-8'))
    # No cover art for this release is an ordinary answer (HTTP 404).
    # HTTP status failures.
    except urllib.error.HTTPError as error:
        # 404 means no cover; other codes get their own line.
        return None, ['Cover: the Cover Art Archive has no cover for this release.' if error.code == 404 else
                      'Cover: the Cover Art Archive answered HTTP %d; no cover was used.' % error.code]
    # Network failure or bad JSON.
    except (urllib.error.URLError, OSError, ValueError):
        # No cover used.
        return None, ['Cover: the Cover Art Archive could not be reached; no cover was used.']
    # The front picture and its 1200 pixel version.
    # The two candidate addresses.
    original, smaller = cover_front(listing)
    # Nothing marked front.
    if not original and not smaller:
        # No cover.
        return None, ['Cover: the release has no picture marked as the front cover.']
    # Only a thumbnail is listed: a small copy is never used (D-376).
    if not original:
        # No cover and the reason.
        return None, ['Cover: the full-size front picture is not listed, and a small copy is never used; no cover was written.']
    # The original first, then the smaller one once.
    # Why earlier sizes were refused, for the report.
    reasons = []
    # Try the original, then the smaller one.
    for label, address in (('original', original),):
        # Skip a missing size.
        if not address:
            # Next size.
            continue
        # Download and check one size; any refusal moves on to the next.
        try:
            # Downloads the picture; ext is unused here.
            ext, raw = library_metadata.catalog_artwork(address, opener=opener, request=request)
            # Image rules: returns the picture bytes and report lines.
            data, lines = front_cover(raw)
            # The smaller picture after a refusal says why the original was not used.
            return data, [('Cover: the %s picture from the Cover Art Archive was used.' % label)] + [
                'Cover: ' + reason + '.' for reason in reasons] + list(lines)
        # Too big, not JPEG or PNG, refused by the picture rules, or a failed download: try the next size.
        # The listed failures move on to the next size.
        except (ValueError, urllib.error.URLError, OSError, image_rules.PictureRefused) as error:
            # Record why, without a trailing full stop.
            reasons.append('the %s picture was not used (%s)' % (label, str(error).rstrip('.') or error.__class__.__name__))
    # Both sizes failed.
    return None, ['Cover: ' + '; '.join(reasons) + '. No cover was written.']
