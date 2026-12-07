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
import fcntl
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

# The service address; every request goes here and only here.
API_ROOT = 'https://musicbrainz.org/ws/2/'
# The app name and the public organisation page of the header (D-244). Nothing personal belongs in either.
APP_NAME = 'MeedyaMuxer'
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
    if not isinstance(text, str):
        return UNKNOWN_VERSION
    # The first dotted number, with an optional "build N" after it.
    found = re.search(r'(\d+(?:\.\d+)+)(?:\D+build\s*(\d+))?', text)
    # Nothing that looks like a version: use the default.
    if not found:
        return UNKNOWN_VERSION
    # Version, plus the build number joined with "-build" when there is one (build numbers count up for ever, A18).
    return found.group(1) + ('-build' + found.group(2) if found.group(2) else '')


# The one User-Agent for every MusicBrainz request (D-244).
# user_agent(version_text=None): `version_text` defaults to the MEEDYA_APP_VERSION environment variable the app sets.
# Returns e.g. "MeedyaMuxer/0.24.1-build73 ( https://github.com/MeedyaSuite )".
def user_agent(version_text=None):
    # Read the app's version from the environment when the caller gave none.
    if version_text is None:
        # os.environ.get returns '' when the app did not set it.
        version_text = os.environ.get('MEEDYA_APP_VERSION', '')
    # Fill the single template so there is exactly one shape.
    return USER_AGENT_FORMAT.format(version=header_version(version_text))


# True when the text is a MusicBrainz ID (lowercase hyphenated UUID). Used before an ID is put in an address or a file.
def valid_mbid(value):
    # A non-text value is never an ID.
    return isinstance(value, str) and bool(MBID.match(value))


# Normalise an ISRC: letters and digits only, upper case. Returns the 12-character code or '' when it is not one.
def clean_isrc(value):
    # Dashes and spaces are common in tags; drop everything that is not a letter or a digit.
    code = re.sub(r'[^A-Za-z0-9]', '', value).upper() if isinstance(value, str) else ''
    # Only a well-formed code is returned.
    return code if ISRC.match(code) else ''


# ---------------------------------------------------------------- Lucene text

# Characters that are operators in a bare Lucene term (MeedyaSuite-core lucene.rs, tested there).
LUCENE_SPECIAL = set('+-!(){}[]^"~*?:\\/&|')


# Escape every Lucene operator character with a backslash, for a bare (unquoted) term.
def escape_lucene(value):
    # Walk the text once; a backslash goes before each special character.
    return ''.join('\\' + c if c in LUCENE_SPECIAL else c for c in value)


# Wrap a value as a Lucene phrase: "<value>" with only the backslash and the double quote escaped. The backslash is
# done first so the backslashes added for quotes are not escaped again. Inside a phrase ( ) : ? and the like are text.
def quote_phrase(value):
    # Backslash first, then the quote.
    return '"' + value.replace('\\', '\\\\').replace('"', '\\"') + '"'


# A complete field clause such as artist:"AC/DC". `field` is a literal from this file; only `value` is file-derived.
def phrase_clause(field, value):
    # Field name stays outside the quotes.
    return field + ':' + quote_phrase(value)


# Remove trailing "(...)" or "[...]" groups from a search term ("Song (2011 Remastered Version)" becomes "Song").
# A leading group is kept, an unbalanced one is left, and a term that would become empty is kept as it is. This can
# drop a bracket that is part of the real title; accepted for tagging, as in MeedyaSuite-core.
def strip_trailing_bracket_groups(term):
    # Work on the trimmed text.
    text = term.strip()
    # Keep removing while the text ends with a closing bracket.
    while text and text[-1] in ')]':
        # Pick the matching pair for the closer at the end.
        opener, closer = ('(', ')') if text[-1] == ')' else ('[', ']')
        # Count nesting from the end backwards to find the group's opener.
        depth, start = 0, None
        for index in range(len(text) - 1, -1, -1):
            # A closer deepens, an opener shallows; depth 0 again means the group started here.
            if text[index] == closer:
                depth += 1
            elif text[index] == opener:
                depth -= 1
                if depth == 0:
                    start = index
                    break
        # An unbalanced closer is left alone.
        if start is None:
            break
        # What is left once the group is cut off.
        rest = text[:start].strip()
        # Removing it would empty the term ("[Intro]"): keep the original.
        if not rest:
            break
        text = rest
    return text


# The search text for a recording (a single song), or None when there is nothing safe to search on.
# build_recording_query(title, artist, album='', isrc=''): an ISRC alone is enough (exact lookup form). Otherwise BOTH
# a title and an artist are needed: a title alone is too common (MeedyaConverter's rule, plan 4.2). Brackets at the end
# of title, artist and album are removed first. Returns the Lucene text, or None.
def build_recording_query(title, artist, album='', isrc=''):
    # An ISRC identifies one recording; search on it alone.
    code = clean_isrc(isrc)
    if code:
        return 'isrc:' + code
    # Strip version suffixes that MusicBrainz's own titles do not carry.
    title = strip_trailing_bracket_groups(title or '')
    artist = strip_trailing_bracket_groups(artist or '')
    album = strip_trailing_bracket_groups(album or '')
    # No artist (or no title) means no search at all.
    if not title or not artist:
        return None
    # The two required clauses, each quoted so a multi-word value stays one phrase.
    parts = [phrase_clause('recording', title), phrase_clause('artist', artist)]
    # An album narrows the search to recordings on a release with that title.
    if album:
        parts.append(phrase_clause('release', album))
    return ' AND '.join(parts)


# The search text for a release (an album, or a concert on one disc), or None when title or artist is missing.
def build_release_query(title, artist):
    # Strip version suffixes as for recordings.
    title = strip_trailing_bracket_groups(title or '')
    artist = strip_trailing_bracket_groups(artist or '')
    # Both are required: an album title alone is too common.
    if not title or not artist:
        return None
    return phrase_clause('release', title) + ' AND ' + phrase_clause('artist', artist)


# ---------------------------------------------------------------- one request a second, across processes

# Keeps requests at least `interval` seconds apart across every process that shares the lock file.
# RequestLimiter(path=None, interval=MIN_INTERVAL, clock=time.time, sleep=time.sleep): the clock and the sleep can be
# replaced in tests. The file holds the time the last request started; an exclusive flock is held while waiting, so
# two workers take turns.
class RequestLimiter:
    # Remember where the file is and how time is measured.
    def __init__(self, path=None, interval=MIN_INTERVAL, clock=time.time, sleep=time.sleep):
        # The default is the shared file in the user's Application Support folder.
        self.path = Path(path) if path else Path.home() / LIMITER_FILE
        # The gap, the clock and the sleep function.
        self.interval, self.clock, self.sleep = interval, clock, sleep
        # The last time seen by this process, used when the file cannot be used.
        self.local_last = 0.0

    # Wait until a request may be sent, then record that one starts now. Side effect: creates the lock file (mode 0600)
    # and its folder, may sleep. If the file cannot be used (a read-only disk) the gap is still kept within this process.
    def wait_turn(self):
        # Try the shared file first.
        try:
            # The folder is private to the user.
            self.path.parent.mkdir(parents=True, exist_ok=True)
            # Open (or create) the file for reading and writing.
            descriptor = os.open(str(self.path), os.O_RDWR | os.O_CREAT, 0o600)
        # A folder that cannot be made or a file that cannot be opened falls back to this process alone.
        except OSError:
            self.wait_local()
            return
        # Always close the descriptor, which also drops the lock.
        try:
            # Block until no other worker holds the lock: they queue here.
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            # Read the time of the last request, if any.
            last = self.read_time(descriptor)
            now = self.clock()
            # A time in the future means the clock was set back: do not wait longer than one interval.
            if last > now:
                last = now
            # How long until the gap is over.
            wait = last + self.interval - now
            # Sleep only when needed, then read the clock again.
            if wait > 0:
                self.sleep(wait)
                now = self.clock()
            # Record this request's start so the next worker measures from it.
            os.lseek(descriptor, 0, os.SEEK_SET)
            os.ftruncate(descriptor, 0)
            os.write(descriptor, repr(now).encode('ascii'))
        finally:
            os.close(descriptor)

    # Read the stored time from an open descriptor; 0.0 when the file is empty or unreadable text.
    def read_time(self, descriptor):
        # From the start of the file.
        os.lseek(descriptor, 0, os.SEEK_SET)
        # A time is a short decimal number.
        raw = os.read(descriptor, 64)
        # float() raises ValueError for anything else.
        try:
            return float(raw.decode('ascii').strip() or 0)
        except (ValueError, UnicodeDecodeError):
            return 0.0

    # The fallback when the shared file is not usable: keep the gap inside this process only.
    def wait_local(self):
        # Time since this process's last request.
        now = self.clock()
        wait = self.local_last + self.interval - now
        if wait > 0:
            self.sleep(wait)
            now = self.clock()
        self.local_last = now


# ---------------------------------------------------------------- the client

# Asks MusicBrainz and parses the answers. One MusicClient is made for one file (the request cap counts per client).
# MusicClient(opener=None, limiter=None, version_text=None, max_requests=MUSIC_REQUESTS_PER_FILE, sleep=time.sleep):
# the opener defaults to the shared catalog opener (HTTPS only, no redirect to another host); tests pass a fake.
class MusicClient:
    # Set up the collaborators and the counter.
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
    def get_opener(self):
        # Import here, not at the top: library_metadata is large and imports a great deal.
        if self.opener is None:
            import library_metadata
            self.opener = library_metadata.CATALOG_OPENER
        return self.opener

    # Send one GET and return the parsed JSON. `path` is relative to API_ROOT; `params` are query values.
    # Raises MusicLookupError: 'limit' when the per-file cap is reached, 'busy' after a second 503, 'failed' otherwise.
    def get(self, path, params=None):
        # Always ask for JSON, whatever else is wanted.
        query = dict(params or {})
        query['fmt'] = 'json'
        # The address is built from fixed parts plus encoded values; the root is HTTPS by construction.
        url = API_ROOT + path + '?' + urllib.parse.urlencode(query)
        # One automatic retry after a 503.
        for attempt in (1, 2):
            # Stop when the cap is reached: a bad name must not start a flood.
            if self.sent >= self.max_requests:
                raise MusicLookupError('Too many MusicBrainz requests for one file.', 'limit')
            # Never send a blank or library-default agent (MusicBrainz throttles those).
            if not self.agent or 'python' in self.agent.lower():
                raise MusicLookupError('No valid User-Agent.', 'failed')
            # Wait for the shared one-a-second turn, then count the request.
            self.limiter.wait_turn()
            self.sent += 1
            # Build the request with our header and a JSON Accept.
            request = urllib.request.Request(  # noqa: S310  # nosec B310 - API_ROOT is a fixed https address
                url, headers={'User-Agent': self.agent, 'Accept': 'application/json'})
            try:
                # Open with a timeout; the with-statement closes the connection.
                with self.get_opener().open(request, timeout=TIMEOUT) as response:  # noqa: S310  # nosec B310
                    # Read at most the cap plus one byte, so an oversized answer is noticed and refused.
                    body = response.read(MAX_ANSWER_BYTES + 1)
                # An answer that is too large is not parsed.
                if len(body) > MAX_ANSWER_BYTES:
                    raise MusicLookupError('MusicBrainz sent an answer that is too large.', 'failed')
                # Bytes to text to Python values.
                return json.loads(body.decode('utf-8'))
            # An HTTP status other than 200.
            except urllib.error.HTTPError as error:
                # 503 means "slow down": retry once after the time it names.
                if error.code == 503 and attempt == 1:
                    self.sleep(retry_after(error))
                    continue
                # A second 503 is "busy"; every other status is a plain failure.
                raise MusicLookupError('MusicBrainz answered HTTP %d.' % error.code,
                                       'busy' if error.code == 503 else 'failed')
            # No connection, a time-out, an answer that is not JSON or not UTF-8: all are a failed lookup.
            except (urllib.error.URLError, OSError, ValueError) as error:
                # MusicLookupError is a plain Exception, so one raised above is not caught here (it is not a ValueError).
                raise MusicLookupError('MusicBrainz lookup failed: %s' % error.__class__.__name__)

    # Search for recordings (single songs). Returns a list of parsed recordings, best first; [] when nothing fits.
    # Raises MusicLookupError('needs-artist') when there is no title and artist to search on and no ISRC.
    def search_recordings(self, title, artist, album='', isrc='', limit=SEARCH_LIMIT):
        # Build the Lucene text, or refuse.
        query = build_recording_query(title, artist, album, isrc)
        if query is None:
            raise MusicLookupError('A recording search needs both a title and an artist.', 'needs-artist')
        # Ask the recording index and parse its list.
        return parse_recordings(self.get('recording', {'query': query, 'limit': limit}))

    # Search for releases (albums, or a concert released as one). Same errors as search_recordings.
    def search_releases(self, title, artist, limit=SEARCH_LIMIT):
        query = build_release_query(title, artist)
        if query is None:
            raise MusicLookupError('A release search needs both a title and an artist.', 'needs-artist')
        return parse_releases(self.get('release', {'query': query, 'limit': limit}))

    # Look a release up by ID with its tracks, credits, labels, groups, discs, ISRCs and genres. Returns one parsed release.
    def lookup_release(self, mbid):
        # An ID that is not a lowercase UUID is never put in an address.
        if not valid_mbid(mbid):
            raise MusicLookupError('Not a MusicBrainz ID.', 'bad-id')
        return parse_release(self.get('release/' + mbid, {'inc': RELEASE_INC}))

    # Look a recording up by ID. Returns one parsed recording.
    def lookup_recording(self, mbid):
        if not valid_mbid(mbid):
            raise MusicLookupError('Not a MusicBrainz ID.', 'bad-id')
        return parse_recording(self.get('recording/' + mbid, {'inc': RECORDING_INC}))

    # Look the recordings with an ISRC up. Returns a list of parsed recordings (one ISRC can name several).
    def lookup_isrc(self, isrc):
        code = clean_isrc(isrc)
        if not code:
            raise MusicLookupError('Not an ISRC.', 'bad-id')
        return parse_recordings(self.get('isrc/' + code, {'inc': RECORDING_INC}))


# The seconds to wait after a 503: the Retry-After header as whole seconds, between 0 and RETRY_AFTER_MAX; a header that
# is missing or is a date gives RETRY_AFTER_DEFAULT.
def retry_after(error):
    # The header may be missing on a synthetic error object.
    headers = getattr(error, 'headers', None)
    raw = headers.get('Retry-After') if headers is not None else None
    # Only plain seconds are read; an HTTP date falls to the default.
    try:
        seconds = float(raw)
    except (TypeError, ValueError):
        seconds = RETRY_AFTER_DEFAULT
    # Never wait longer than the cap, never a negative time.
    return max(0.0, min(seconds, RETRY_AFTER_MAX))


# ---------------------------------------------------------------- reading the answers (Solr 9 and Solr 10 shapes)

# A whole number from a value that may be an int, a numeric string or missing. Returns None when it is not one.
def to_int(value):
    # bool is a kind of int in Python; a flag is not a number here.
    if isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


# The text of a value, or '' when it is not text.
def text(value):
    return value.strip() if isinstance(value, str) else ''


# A list from a value that may be a list or missing.
def as_list(value):
    return value if isinstance(value, list) else []


# The artists of an artist credit. `credit` is MusicBrainz's "artist-credit" list. Returns (credit text with the join
# phrases as printed, [{'id', 'name'}] for each artist). The credited name wins over the artist's own name.
def read_credit(credit):
    # The pieces of the printed credit and the artist list.
    printed, artists = [], []
    for item in as_list(credit):
        # Items that are not objects are skipped.
        if not isinstance(item, dict):
            continue
        # The artist object may be missing in a thin answer.
        artist = item.get('artist') if isinstance(item.get('artist'), dict) else {}
        # The name this release prints, else the artist's own name.
        name = text(item.get('name')) or text(artist.get('name'))
        if name:
            printed.append(name + (item.get('joinphrase') if isinstance(item.get('joinphrase'), str) else ''))
            artists.append({'id': text(artist.get('id')), 'name': name})
    return ''.join(printed).strip(), artists


# The names of the genres in a "genres" list (core data only; "tags" is never read, D-246), most voted first.
def read_genres(genres):
    # Keep objects with a name; the vote count only orders them.
    found = [(to_int(g.get('count')) or 0, text(g.get('name'))) for g in as_list(genres) if isinstance(g, dict)]
    # Highest count first; sorted is stable so equal counts keep MusicBrainz's order.
    return [name for count, name in sorted(found, key=lambda pair: -pair[0]) if name]


# The release group of a release as a plain dict. Accepts the object MusicBrainz sends; anything else gives {}.
def read_group(group):
    # A missing or odd value is an empty group.
    if not isinstance(group, dict):
        return {}
    return {'id': text(group.get('id')), 'title': text(group.get('title')),
            'primary_type': text(group.get('primary-type')),
            'secondary_types': [text(t) for t in as_list(group.get('secondary-types')) if text(t)],
            'first_release_date': text(group.get('first-release-date')),
            'genres': read_genres(group.get('genres'))}


# One recording from a search result or a lookup, as a plain dict:
# id, title, artist_credit (printed), artists [{id,name}], length_ms (None when unknown, e.g. a video), score (0-100 or
# None), isrcs, genres, video (bool), releases [{id, title, date, country, status, group, track_count, track_position}].
def parse_recording(data):
    # Not an object: nothing to read.
    if not isinstance(data, dict):
        return {}
    credit, artists = read_credit(data.get('artist-credit'))
    releases = []
    for release in as_list(data.get('releases')):
        if not isinstance(release, dict):
            continue
        # Search results list the media of each release: the track count and this recording's position are inside.
        media = [m for m in as_list(release.get('media')) if isinstance(m, dict)]
        releases.append({'id': text(release.get('id')), 'title': text(release.get('title')),
                         'date': text(release.get('date')), 'country': text(release.get('country')),
                         'status': text(release.get('status')),
                         'group': read_group(release.get('release-group')),
                         'track_count': sum(to_int(m.get('track-count')) or 0 for m in media) or None})
    return {'id': text(data.get('id')), 'title': text(data.get('title')), 'artist_credit': credit, 'artists': artists,
            'length_ms': to_int(data.get('length')), 'score': to_int(data.get('score')),
            'isrcs': [i for i in as_list(data.get('isrcs')) if isinstance(i, str)],
            'genres': read_genres(data.get('genres')), 'video': data.get('video') is True,
            'releases': releases}


# The recordings of a search or ISRC answer. The list sits under "recordings" in both shapes; a missing list is [].
def parse_recordings(data):
    # A non-object answer has no list.
    if not isinstance(data, dict):
        return []
    # Parse each and drop empties (an object with no id is not usable).
    return [item for item in (parse_recording(r) for r in as_list(data.get('recordings'))) if item.get('id')]


# One release (a search result, or a full lookup with media and tracks), as a plain dict: id, title, artist_credit,
# artists, date, country, status, barcode, labels [{name, catalog_number}], group, genres, score and media
# [{position, format, track_count, tracks [{id, position, number, title, length_ms, recording_id}]}].
# track_total is the track count of the whole release, from the media.
def parse_release(data):
    if not isinstance(data, dict):
        return {}
    credit, artists = read_credit(data.get('artist-credit'))
    media = []
    for medium in as_list(data.get('media')):
        if not isinstance(medium, dict):
            continue
        tracks = []
        for track in as_list(medium.get('tracks')):
            if not isinstance(track, dict):
                continue
            # The recording behind a track, when the lookup included recordings.
            recording = track.get('recording') if isinstance(track.get('recording'), dict) else {}
            tracks.append({'id': text(track.get('id')), 'position': to_int(track.get('position')),
                           'number': text(track.get('number')), 'title': text(track.get('title')),
                           # A track's own length, else its recording's.
                           'length_ms': to_int(track.get('length')) or to_int(recording.get('length')),
                           'recording_id': text(recording.get('id')),
                           'isrcs': [i for i in as_list(recording.get('isrcs')) if isinstance(i, str)],
                           'artist_credit': read_credit(track.get('artist-credit') or recording.get('artist-credit'))[0]})
        media.append({'position': to_int(medium.get('position')), 'format': text(medium.get('format')),
                      'track_count': to_int(medium.get('track-count')) if to_int(medium.get('track-count')) is not None
                      else len(tracks), 'tracks': tracks})
    labels = []
    for info in as_list(data.get('label-info')):
        if isinstance(info, dict):
            label = info.get('label') if isinstance(info.get('label'), dict) else {}
            labels.append({'name': text(label.get('name')), 'catalog_number': text(info.get('catalog-number'))})
    return {'id': text(data.get('id')), 'title': text(data.get('title')), 'artist_credit': credit, 'artists': artists,
            'date': text(data.get('date')), 'country': text(data.get('country')), 'status': text(data.get('status')),
            'barcode': text(data.get('barcode')), 'labels': labels, 'group': read_group(data.get('release-group')),
            'genres': read_genres(data.get('genres')), 'score': to_int(data.get('score')), 'media': media,
            'track_total': sum(m['track_count'] or 0 for m in media) or to_int(data.get('track-count'))}


# The releases of a release search. Same shape rules as parse_recordings.
def parse_releases(data):
    if not isinstance(data, dict):
        return []
    return [item for item in (parse_release(r) for r in as_list(data.get('releases'))) if item.get('id')]


# ---------------------------------------------------------------- cover art (Cover Art Archive; D-129 to D-131, D-246)

# The Cover Art Archive: no key, and "no rate limiting rules" on its own page; still at most COVER_REQUESTS requests a file.
COVER_ROOT = 'https://coverartarchive.org/'
COVER_REQUESTS = 4
# The listing of one release is small JSON; anything much larger is not read.
MAX_LISTING_BYTES = 2 * 1024 * 1024


# A request for an address with the one User-Agent (D-244) and an Accept header. This is the only place outside
# MusicClient that names the header, so the audit check (tools/audit-checks/check_user_agent.py) stays satisfied.
# make_request(url, accept='*/*', version_text=None): returns a urllib.request.Request.
def make_request(url, accept='*/*', version_text=None):
    # The header text, from the single builder; never blank and never the library default.
    agent = user_agent(version_text)
    # The address is checked by the caller (catalog_artwork allows only known HTTPS hosts).
    return urllib.request.Request(url, headers={'User-Agent': agent, 'Accept': accept})  # noqa: S310  # nosec B310


# Cover Art Archive addresses are listed as plain http in its answers; they are fetched as https.
# https_cover_url(url): returns the same address with https when it is an http address on coverartarchive.org or archive.org.
def https_cover_url(url):
    # Only a text address is changed.
    if isinstance(url, str) and url.startswith('http://'):
        # Read the host and let the allowed-host test decide.
        import library_metadata
        if library_metadata.cover_archive_host(urllib.parse.urlsplit(url).hostname):
            return 'https://' + url[len('http://'):]
    return url


# The pictures of a listing as (original address, 1200 pixel address) for the one marked "front", or (None, None).
# cover_front(listing): `listing` is the parsed JSON of coverartarchive.org/release/{id}/. The image with "front": true
# is preferred; else the first whose types include "Front". The 1200 pixel address is the listing's own thumbnail entry.
def cover_front(listing):
    # A listing is an object with an "images" list.
    images = listing.get('images') if isinstance(listing, dict) else None
    images = [i for i in images if isinstance(i, dict)] if isinstance(images, list) else []
    # The marked front picture, or the first typed Front.
    front = next((i for i in images if i.get('front') is True), None) or next(
        (i for i in images if 'Front' in (i.get('types') or [])), None)
    if not front:
        return None, None
    # The 1200 entry of the thumbnails, when it is there.
    thumbnails = front.get('thumbnails') if isinstance(front.get('thumbnails'), dict) else {}
    return https_cover_url(front.get('image')), https_cover_url(thumbnails.get('1200'))


# The front cover of a release, ready to embed: (bytes, [plain lines]) or (None, [plain lines]) when there is none or
# it could not be used. NEVER raises for a cover that cannot be had: a cover is an extra, so the tagging goes on without it.
# music_cover(release_id, opener=None, request=None, front_cover=None): reads the release's listing, takes the picture
# marked front, downloads the original (JPEG or PNG, at most 16 MB: catalog_artwork), and passes it through
# image_rules.front_cover (header first, at most 5000 pixels or the person's lower setting). When the original is
# refused or too big, the 1200 pixel version is tried once. Called only for a certain edition (D-246 rule 9).
# `opener` and `front_cover` are replaced in tests; a stop request (KeyboardInterrupt) is never caught.
def music_cover(release_id, opener=None, request=None, front_cover=None):
    # An ID that is not a MusicBrainz ID is never put in an address.
    if not valid_mbid(release_id):
        return None, ['Cover: not a MusicBrainz release ID.']
    # The helpers live in the large module and the picture module; both are imported only when a cover is wanted.
    import library_metadata
    import image_rules
    opener = opener or library_metadata.ARTWORK_OPENER
    request = request or make_request
    front_cover = front_cover or image_rules.front_cover
    # The listing.
    try:
        with opener.open(request(COVER_ROOT + 'release/' + release_id + '/', 'application/json'), timeout=TIMEOUT) as response:
            if not library_metadata.artwork_address_allowed(response.geturl()):
                return None, ['Cover: the Cover Art Archive redirected outside its servers; no cover was used.']
            body = response.read(MAX_LISTING_BYTES + 1)
        if len(body) > MAX_LISTING_BYTES:
            return None, ['Cover: the Cover Art Archive listing was too large; no cover was used.']
        listing = json.loads(body.decode('utf-8'))
    # No cover art for this release is an ordinary answer (HTTP 404).
    except urllib.error.HTTPError as error:
        return None, ['Cover: the Cover Art Archive has no cover for this release.' if error.code == 404 else
                      'Cover: the Cover Art Archive answered HTTP %d; no cover was used.' % error.code]
    except (urllib.error.URLError, OSError, ValueError):
        return None, ['Cover: the Cover Art Archive could not be reached; no cover was used.']
    # The front picture and its 1200 pixel version.
    original, smaller = cover_front(listing)
    if not original and not smaller:
        return None, ['Cover: the release has no picture marked as the front cover.']
    # The original first, then the smaller one once.
    reasons = []
    for label, address in (('original', original), ('1200 pixel', smaller)):
        if not address:
            continue
        try:
            ext, raw = library_metadata.catalog_artwork(address, opener=opener, request=request)
            data, lines = front_cover(raw)
            # The smaller picture after a refusal says why the original was not used.
            return data, [('Cover: the %s picture from the Cover Art Archive was used.' % label)] + [
                'Cover: ' + reason + '.' for reason in reasons] + list(lines)
        # Too big, not JPEG or PNG, refused by the picture rules, or a failed download: try the next size.
        except (ValueError, urllib.error.URLError, OSError, image_rules.PictureRefused) as error:
            reasons.append('the %s picture was not used (%s)' % (label, str(error).rstrip('.') or error.__class__.__name__))
    return None, ['Cover: ' + '; '.join(reasons) + '. No cover was written.']
