# EIDR, the Entertainment Identifier Registry number for films and television (D-623, #788).
# Copyright © 2026 MWBM Partners. All rights reserved.

# How it fits: the number is checked here wherever a person types it or a file or database gives it, and lookup() asks Wikidata
# for it from the other catalog numbers a record already holds. The paid EIDR registry is never used. The tag names are
# defined for every MeedyaSuite app in MeedyaSuite-specs, standards/metadata/IDENTIFIER-TAGS.md.
"""Format checks and the free Wikidata lookup for EIDR numbers."""
import http.client
import json
import logging
from pathlib import Path
# re: the shape of a number (https://docs.python.org/3/library/re.html).
import re
import time
import urllib.error
import urllib.parse

import music_catalog

# The free public query service: https://www.wikidata.org/wiki/Wikidata:SPARQL_query_service
ENDPOINT = 'https://query.wikidata.org/sparql'
TIMEOUT = 15
ANSWER_LIMIT = 1024 * 1024
# A busy answer (429 or 503) is tried once more, after at most this many seconds.
RETRY_WAIT = 5
# Asked to wait longer than that, the app asks nothing for at least this long (seconds): a whole batch.
BATCH_PAUSE = 3600
# And never longer than a day, whatever it says.
PAUSE_LIMIT = 86400
# Where this query's own "last request" time is kept (music_catalog.RequestLimiter).
LIMITER_FILE = Path('Library/Application Support/MeedyaMuxer/wikidata.lock')
LOG = logging.getLogger('MacRemuxHelper')
# The record's ID, the Wikidata property that holds it for a film, the one for an episode, and the shape the value must have
# before it may go into a query. P345 IMDb, P4947 and P12559 TMDB, P12196 and P7043 TheTVDB, P6398 iTunes, P9586 Apple TV.
SOURCES = (('imdb', 'P345', 'P345', r'tt[0-9]{5,10}'), ('tmdb', 'P4947', 'P12559', r'[0-9]{1,12}'),
           ('tvdb', 'P12196', 'P7043', r'[0-9]{1,12}'), ('apple', 'P6398', None, r'[0-9]{1,15}'),
           ('apple_tv', 'P9586', None, r'umc\.cmc\.[a-z0-9]{1,40}'))
# Wikidata classes: television episode, television series, season of a television series.
EPISODE, SERIES, SEASON = 'Q21191270', 'Q5398426', 'Q3464665'

# The registry's DOI prefix, five groups of four hexadecimal digits, then one check character. The same expression as
# MeedyaSuite-core's identifier_types.toml. https://www.eidr.org/documents/EIDR_ID_Format_v1.6.pdf
SHAPE = re.compile(r'10\.5240/([0-9A-F]{4})-([0-9A-F]{4})-([0-9A-F]{4})-([0-9A-F]{4})-([0-9A-F]{4})-([0-9A-Z])')
# What a person may type: the number, or a doi.org link to it, in either letter case. The window checks against this too.
TYPED_PATTERN = r'(?i)(https?://(dx\.)?doi\.org/)?10\.5240/([0-9A-F]{4}-){5}[0-9A-Z]'
# The 36 characters a check character can be, in value order.
ALPHABET = '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ'


# The check character for the 20 hexadecimal digits (ISO/IEC 7064, MOD 37,36, https://www.iso.org/standard/31531.html).
def check_character(digits):
    product = 36
    for char in digits:
        total = (product + ALPHABET.index(char)) % 36 or 36
        product = total * 2 % 37
    return ALPHABET[(37 - product) % 36]


# The number in its stored form (upper case, no link), or None when the text is not a valid EIDR.
def normalise(text):
    if not isinstance(text, str):
        return None
    value = re.sub(r'(?i)^https?://(dx\.)?doi\.org/', '', text.strip()).upper()
    found = SHAPE.fullmatch(value)
    if not found or check_character(''.join(found.groups()[:5])) != found[6]:
        return None
    return value


# The query for one title, or None when the record holds no ID Wikidata knows. kind is 'movie' or 'episode'.
def build_query(kind, ids):
    branches = []
    for key, film, episode, shape in SOURCES:
        value, prop = str(ids.get(key) or ''), episode if kind == 'episode' else film
        # A value that is not exactly of its shape never enters the query.
        if prop and re.fullmatch(shape, value):
            branches.append(f'{{ ?item wdt:{prop} "{value}" . BIND("{key}" AS ?key) }}')
    if not branches:
        return None
    kinds = ' '.join(f'BIND(EXISTS {{ ?item wdt:P31/wdt:P279* wd:{number} }} AS ?{name})'
                     for name, number in (('episode', EPISODE), ('series', SERIES), ('season', SEASON)))
    return ('SELECT ?key ?item ?eidr ?episode ?series ?season WHERE { ' + ' UNION '.join(branches) +
            ' OPTIONAL { ?item wdt:P2704 ?eidr } ' + kinds + ' } LIMIT 20')


# Takes a number only when there is no doubt. rows: the query's result rows. Returns (number, item address, reason); number
# is None with a plain reason otherwise. An episode must be an episode item (its IDs are sometimes the series'), a film must
# not be an episode, series or season, exactly one item must remain, and it must state exactly one valid EIDR.
def choose(kind, rows):
    def said(row, name):
        return row.get(name, {}).get('value', '')

    def fits(row):
        if kind == 'episode':
            return said(row, 'episode') == 'true'
        return 'true' not in (said(row, 'episode'), said(row, 'series'), said(row, 'season'))

    rows = [row for row in rows if fits(row)]
    items = {said(row, 'item') for row in rows}
    if not items:
        return None, None, 'Wikidata has no matching entry'
    if len(items) > 1:
        return None, None, 'the IDs point to different Wikidata entries'
    numbers = {said(row, 'eidr') for row in rows} - {''}
    if not numbers:
        return None, None, 'Wikidata has no EIDR for it'
    number = normalise(next(iter(numbers))) if len(numbers) == 1 else None
    if not number:
        return None, None, 'Wikidata has no single valid EIDR for it'
    return number, items.pop(), ''


# Asks Wikidata. Returns what choose() returns. Sends only the IDs in the query and the app's name and version. Every network
# or reading failure is a reason, never an error: a job goes on without the number. A stop request is not caught.
def lookup(kind, ids, opener, limiter=None, sleep=time.sleep):
    query = build_query(kind, ids)
    if not query:
        return None, None, 'there is no ID to search with'
    request = music_catalog.make_request(ENDPOINT + '?' + urllib.parse.urlencode({'query': query}),
                                         accept='application/sparql-results+json')
    limiter = limiter or music_catalog.RequestLimiter(Path.home() / LIMITER_FILE)
    # A long wait the service asked for is noted beside the limiter's file, so every job of the batch honours it.
    pause = limiter.path.with_suffix('.wait')
    try:
        # Only a time within the limit is believed, so a huge or damaged saved value cannot switch the lookup off for good.
        if 0 < float(pause.read_text()) - time.time() <= PAUSE_LIMIT:
            return None, None, 'Wikidata asked the app to wait, so it was not asked'
    except (OSError, ValueError):
        pass
    try:
        for attempt in (1, 2):
            limiter.wait_turn()
            try:
                with opener.open(request, timeout=TIMEOUT) as answer:
                    data = answer.read(ANSWER_LIMIT + 1)
                break
            except urllib.error.HTTPError as error:
                if error.code not in (429, 503):
                    raise
                asked = str((error.headers or {}).get('Retry-After') or '').strip()
                # A date or a number of seconds above the limit: do not ask again for the rest of the batch.
                # Only plain digits are read as seconds, and no more than nine of them.
                waited = int(asked[:9]) if re.fullmatch(r'[0-9]+', asked) else None
                if asked and (waited is None or waited > RETRY_WAIT):
                    seconds = min(max(waited or 0, BATCH_PAUSE), PAUSE_LIMIT)
                    try:
                        pause.parent.mkdir(parents=True, exist_ok=True)
                        pause.write_text(str(time.time() + seconds))
                    except OSError:
                        LOG.warning('The wait Wikidata asked for could not be noted', exc_info=True)
                    raise
                if attempt == 2:
                    raise
                sleep(waited if asked else RETRY_WAIT)
        if len(data) > ANSWER_LIMIT:
            raise ValueError('the answer is too large')
        rows = json.loads(data)['results']['bindings']
        return choose(kind, rows)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, http.client.HTTPException) as error:
        LOG.warning('Wikidata could not be asked', exc_info=True)
        return None, None, f'Wikidata could not be asked ({type(error).__name__})'
