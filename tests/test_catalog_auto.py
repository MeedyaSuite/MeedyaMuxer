# Checks the automatic catalog lookup (D-213 to D-217): the ': ' retry, sure and possible matches, the margin, the
# 'When a lookup is not sure' choices, a batch of several files, each file decided on its own (D-230), and "Always Use These".
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# Purpose: guards the automatic catalog lookup, the feature that fills in a
# film, episode or song's details (title, ids, year) from online catalogs
# (Apple TV/iTunes, TMDb, TheTVDB, MusicBrainz) while a job runs. The pure
# decision rules live in src/catalog_lookup.py; the worker glue (dialogs, run
# log, batch handling) lives in src/remux_helper.py. This file tests both,
# with every catalog reply faked, so it runs offline.

"""No network and no dialogs. Provider replies are the hand-written samples in tests/catalog_responses (each in its
catalog's documented shape); `catalog_json` is replaced by a router that answers from them."""
# contextlib.redirect_stdout captures what the worker prints.
import contextlib
# io.StringIO is the in-memory text buffer used for captured output.
import io
# json reads the stored sample replies and the review lines the worker prints.
import json
# Path for file locations and the file names handed to the lookup.
from pathlib import Path
# re.fullmatch recognises the TMDb episode route in the fake router.
import re
# sys.path is edited below so src/ modules import.
import sys
# Standard-library test runner.
import unittest
# patch/patch.object replace functions for the length of a test.
from unittest.mock import patch

# Repository src/ on the import path (parents[1] of tests/x.py is the repo root).
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
# The pure decision rules (scoring, sure/ask/none, settings).
import catalog_lookup as rules
# The catalog clients; its catalog_json function is what the tests replace.
import library_metadata as library
# The worker with the lookup glue.
import remux_helper as worker

# Folder of hand-written sample replies, one JSON file per catalog request shape.
RESPONSES = Path(__file__).resolve().parent / 'catalog_responses'


# Load one stored provider reply by file name (without .json). Raises
# FileNotFoundError if the sample does not exist.
def stored(name):
    # Read and decode the stored sample file; the name is relative to the samples folder so tests stay short.
    return json.loads((RESPONSES / f'{name}.json').read_text())


# Test double for the network: answers catalog requests from the stored samples
# and remembers every request so tests can check what was searched. Any request
# it does not know raises AssertionError, so an unexpected network call fails
# the test instead of being ignored.
class Router:
    """Stands in for library.catalog_json and records every request."""
    # Start with an empty request log.
    def __init__(self):
        # Empty list; every call appends (catalog root, route, query parameters) so tests can assert what was searched.
        self.requests = []

    # Called in place of library.catalog_json. 'root' is the catalog's base URL,
    # 'route' the path. Returns a sample reply (dict), or raises AssertionError
    # for a request no test expects.
    def __call__(self, root, route, params=None, payload=None, token=None):
        # Log (catalog, path, copy of the query parameters).
        self.requests.append((root, route, dict(params or {})))
        # Normalise None to an empty dict.
        params = params or {}
        # Apple's iTunes catalog.
        if 'itunes' in root:
            # Season search: only 'The Chosen' is known; rules.identity folds case and punctuation so spelling variants match.
            if route == '/search' and params.get('entity') == 'tvSeason':
                # Fold case and punctuation of the search text so spelling variants of the show name match.
                term = rules.identity(params['term'])
                # Only The Chosen is known; any other name gets an empty result list, like a real catalog with no hit.
                return stored('itunes_search_tvseason_chosen') if term == rules.identity('The Chosen') else {'results': []}
            # Episode lookup always answers with The Chosen's episodes.
            if route == '/lookup':
                # Every episode lookup is answered with the stored list of The Chosen's episodes.
                return stored('itunes_lookup_tvepisode_chosen')
            # Anything else on iTunes: no results.
            return {'results': []}
        # TMDb (The Movie Database).
        if root == library.TMDB_API:
            # Series search: only 'ghosts' is known, and its sample holds two different shows of that name.
            if route == '/search/tv':
                # Fold case and punctuation of the series search text.
                query = rules.identity(params['query'])
                # Only 'ghosts' is known; its sample has two different shows with that name, which is what makes the lookup ask.
                return stored('tmdb_search_tv_ghosts') if query == 'ghosts' else {'results': []}
            # Episode details route: /tv/<series id>/season/<n>/episode/<n>.
            episode = re.fullmatch(r'/tv/(\d+)/season/(\d+)/episode/(\d+)', route)
            # A regular-expression match object when the route is an episode route, otherwise None.
            if episode:
                # Capture groups as integers.
                series, season, number = map(int, episode.groups())
                # The two Ghosts series have stored replies; others get a generated generic episode below.
                if (series, season, number) in ((100, 1, 1), (200, 1, 1)):
                    # Return the stored reply for the first or second Ghosts series.
                    return stored(f'tmdb_episode_ghosts_{series}_s01e01')
                # Any other series or episode gets a generated generic episode, so later tests never fail on a missing sample.
                return {'id': series * 100 + number, 'show_id': series, 'season_number': season,
                        'episode_number': number, 'name': f'Episode {number}', 'air_date': '2021-10-14'}
            # Film search: only 'Example Film' is known.
            if route == '/search/movie':
                # The stored film search is returned only when the folded query equals 'Example Film'.
                return (stored('tmdb_search_movie_example')
                        if rules.identity(params['query']) == rules.identity('Example Film') else {'results': []})
            # Film details for TMDb id 28, with an overview added to the stored search hit.
            if route == '/movie/28':
                # Take the first stored film hit and add an overview, which only the details route returns.
                return dict(stored('tmdb_search_movie_example')['results'][0], overview='A film.')
        # TheTVDB.
        if root == library.TVDB_API:
            # Series search.
            if route == '/search' and params.get('type') == 'series':
                # Known show: The Chosen (id 555).
                if rules.identity(params['query']) == rules.identity('The Chosen'):
                    # Series search hit for The Chosen: id 555, year 2019, no aliases.
                    return {'data': [{'tvdb_id': '555', 'name': 'The Chosen', 'year': '2019', 'aliases': []}]}
                if params['query'] == 'Law & Order: Special Victims Unit':   # the catalog's own spelling, exactly
                    # The exact colon spelling the Law and Order test must reach is answered from the stored sample.
                    return stored('tvdb_search_law_and_order_svu')
                # Any other series search finds nothing.
                return {'data': []}
            # Episode list of a series in official order.
            if route.endswith('/episodes/official'):
                # Return the stored list of episodes in official order.
                return stored('tvdb_series_episode_official')
        # Fail loudly on anything unplanned.
        raise AssertionError(f'unexpected request {root}{route} {params}')


# Shared fixture for the tests that drive the worker: installs the fake network
# and fake dialogs, and restores the worker's global state afterwards so tests
# cannot affect each other. A failure to restore would show up as odd results
# in later tests.
class Base(unittest.TestCase):
    # Save the worker's module-level settings, then set a known clean state and start the patches.
    def setUp(self):
        # Fresh fake network per test.
        self.router = Router()
        # Everything setUp changes is saved here for tearDown.
        self.saved = (worker.tvdb_credentials, worker.tmdb_credential, worker.imdb_directory, worker.RUN_TOKEN,
                      dict(worker.catalog_settings), worker.catalog_skip_all)
        # No credentials and no IMDb data folder, so only the catalogs a test enables are available.
        worker.tvdb_credentials, worker.tmdb_credential, worker.imdb_directory = ('', ''), '', '/nonexistent'
        # RUN_TOKEN authenticates the machine-readable lines the app parses; 'TOKEN' is a test value. skip_all starts off.
        worker.RUN_TOKEN, worker.catalog_skip_all = 'TOKEN', False
        # Default settings (automatic mode, ask when unsure, all catalogs).
        worker.catalog_settings.update(rules.parse_settings(None))
        # Run Log lines the worker shows.
        self.lines = []
        # Every dialog the worker would show: (script, values).
        self.dialogs = []
        # What the fake dialog answers; None means 'skip / cancel'. Tests replace it.
        self.answer = lambda *args: None
        # Replace the network, the TVDB login, the run-log writer and the dialog function.
        self.patches = [patch.object(library, 'catalog_json', self.router),
                        patch.object(library, 'tvdb_login', return_value='token'),
                        patch.object(worker, 'progress', self.lines.append),
                        patch.object(worker, 'dialog', self.dialog)]
        # Activate each patch.
        for item in self.patches:
            # Start the patch: from now on the fake replaces the real function.
            item.start()

    # Undo the patches and put back the saved worker state.
    def tearDown(self):
        # Deactivate each patch.
        for item in self.patches:
            # Stop the patch so later tests see the real function again.
            item.stop()
        # Tuple unpacking restores each saved global in one statement.
        (worker.tvdb_credentials, worker.tmdb_credential, worker.imdb_directory, worker.RUN_TOKEN, settings,
         worker.catalog_skip_all) = self.saved
        # catalog_settings is a shared dict, so it is emptied and refilled in place.
        worker.catalog_settings.clear()
        # Update the shared settings dict in place (the worker holds a reference to it) with the saved values.
        worker.catalog_settings.update(settings)

    # Fake dialog: record the request, then return the scripted answer.
    def dialog(self, script, *values):
        # Remember the request: the AppleScript text and the values shown to the user.
        self.dialogs.append((script, values))
        # Return the scripted answer for this dialog.
        return self.answer(script, *values)

    # Build the minimal job record of a TV episode (title 'x' is a placeholder to be replaced by the lookup).
    def episode(self, show, season, number):
        # Minimal record: type, show, season, episode, placeholder title and no catalog ids yet.
        return {'type': 'episode', 'show': show, 'season': season, 'episode': number, 'title': 'x', 'ids': {}}

    # Call function(*args) with stdout captured. Returns (result, printed text).
    def run_quiet(self, function, *args):
        # Buffer that receives anything printed.
        output = io.StringIO()
        # Restores stdout at the end of the with-block even if the call raises.
        with contextlib.redirect_stdout(output):
            # Call the function while its printing goes into the buffer.
            result = function(*args)
        # Hand back the function's result and everything it printed.
        return result, output.getvalue()


# Protects the pure decision rules in catalog_lookup: name variants, scoring,
# the sure / ask / none outcome and the settings parser. No worker state is
# involved. A failure means files could be tagged from the wrong show or film,
# or the user asked when a match was clear (or not asked when it was not).
class RulesTests(unittest.TestCase):
    # Helper: a fake TV-episode candidate as a catalog search would return it.
    def candidate(self, identifier, names=('Ghosts',), year='', title='Pilot', season=1, episode=1):
        # Candidate dict as a TMDb search would give it: provider, id, names (a list), year, season, episode and title.
        return {'provider': 'tmdb', 'id': identifier, 'names': list(names), 'year': year, 'season': season,
                'episode': episode, 'title': title}

    # Scenario: search_name_variants turns ' - ' and dashes into the catalog's
    # ': ' spelling as a second try (never the reverse), leaves hyphens inside
    # words alone, and drops a trailing '(US)'-style note as another try. A
    # failure means shows named with a dash are not found in catalogs that use a colon.
    def test_variants(self):
        # A dash with spaces becomes the colon spelling as a second try; the original always comes first.
        self.assertEqual(rules.search_name_variants('Law & Order - Special Victims Unit'),
                         ['Law & Order - Special Victims Unit', 'Law & Order: Special Victims Unit'])
        # En dash and em dash are treated like a plain dash, each becoming a colon in the variant.
        self.assertEqual(rules.search_name_variants('Law & Order – SVU — Extra')[1], 'Law & Order: SVU: Extra')
        # A hyphen inside a word (Spider-Man) is not a separator, so there is only one try.
        self.assertEqual(rules.search_name_variants('Spider-Man'), ['Spider-Man'])
        # A hyphen with spaces around it, in a show name, is changed to a colon.
        self.assertEqual(rules.search_name_variants('X-Men - Evolution')[1], 'X-Men: Evolution')
        self.assertEqual(rules.search_name_variants('Law & Order: SVU'), ['Law & Order: SVU'])   # never the reverse
        # A lone separator has no show name around it, so there is nothing to retry.
        self.assertEqual(rules.search_name_variants(' - '), [' - '])
        # A trailing '(US)' style note is dropped as a second try.
        self.assertEqual(rules.search_name_variants('Ghosts (US)'), ['Ghosts (US)', 'Ghosts'])

    # Scenario: search_with_variants tries the name, then the variant only if
    # the first gave nothing usable; with nothing usable anywhere it keeps the
    # first results. A failure means wasted catalog requests or lost results.
    def test_wrapper_stops_at_first_usable_and_only_retries_once_each(self):
        # Names the fake search was called with.
        calls = []

        # Fake search: only the colon spelling 'finds' something.
        def search(name):
            # Record the name that was searched.
            calls.append(name)
            # Only names with a colon give a result, so the dash form fails first.
            return ['hit'] if ':' in name else []
        # Dash name fails, colon variant hits: both are tried, in that order.
        found, used = rules.search_with_variants(search, 'A - B')
        # Results, the spelling that worked, and both tries in order must all be as listed.
        self.assertEqual((found, used, calls), (['hit'], 'A: B', ['A - B', 'A: B']))
        # Reset the log for the next case.
        calls.clear()
        # 'append(...) or [...]' records the call then returns the list (append gives None).
        found, used = rules.search_with_variants(lambda n: calls.append(n) or ['x'], 'Name - Two')
        self.assertEqual(calls, ['Name - Two'])      # found the first time: never retried
        # Reset the log again.
        calls.clear()
        # Everything returned counts as unusable here, so the retry must still happen.
        found, used = rules.search_with_variants(lambda n: calls.append(n) or ['junk'], 'A - B',
                                                 usable=lambda rows: False)
        self.assertEqual((found, used), (['junk'], 'A - B'))      # nothing usable: the first results are kept
        # Both spellings were tried, original first.
        self.assertEqual(calls, ['A - B', 'A: B'])

    # Scenario: decide('episode', ...) on hand-made candidates covers each
    # outcome: sure (one clean match), none (wrong season), ask (name differs
    # slightly, title or year disagrees, several candidates), and that a year
    # picks between two shows, an alias counts as the name and the same id
    # listed twice is one entry. A failure means wrong auto-applied matches or
    # needless questions.
    def test_episode_levels(self):
        # What the file says: Ghosts S01E01, no title or year.
        wanted = {'show': 'Ghosts', 'season': 1, 'episode': 1, 'title': None, 'year': ''}
        # A single exact candidate.
        one = [self.candidate('1')]
        # One clean match: sure.
        self.assertEqual(rules.decide('episode', wanted, one)[0], 'sure')
        # A different season is no match at all.
        self.assertEqual(rules.decide('episode', wanted, [self.candidate('1', season=2)])[0], 'none')
        # The name Ghosts (US) is only a loose match, so ask.
        self.assertEqual(rules.decide('episode', wanted, [self.candidate('1', names=('Ghosts (US)',))])[0], 'ask')
        # 'The Ghosts' is a loose match too, so ask.
        self.assertEqual(rules.decide('episode', wanted, [self.candidate('1', names=('The Ghosts',))])[0], 'ask')
        # The file's title disagrees with the candidate's title, so ask.
        self.assertEqual(rules.decide('episode', dict(wanted, title='Other'), one)[0], 'ask')
        # The file's year 2021 disagrees with the candidate's 2019, so ask.
        self.assertEqual(rules.decide('episode', dict(wanted, year='2021'), [self.candidate('1', year='2019')])[0], 'ask')
        # Two shows of the same name, different years.
        both = [self.candidate('1', year='2019'), self.candidate('2', year='2021')]
        # Two same-named shows with no year to separate them.
        status, _, options = rules.decide('episode', wanted, both)
        # Ask, offering both.
        self.assertEqual((status, len(options)), ('ask', 2))
        # With the year 2021 in the file the second show is the clear winner.
        status, chosen, _ = rules.decide('episode', dict(wanted, year='2021'), both)
        # Sure, and the chosen one is id 2.
        self.assertEqual((status, chosen['id']), ('sure', '2'))
        # an alias counts as the name; the same id twice is one entry
        self.assertEqual(rules.decide('episode', wanted, [self.candidate('1', names=('Spooks', 'Ghosts')),
                                                           self.candidate('1')])[0], 'sure')

    # Scenario: the same levels for films: matching title and year is sure; a
    # year one off asks; three years off gives none; a different title asks; a
    # file with no year is never sure; two equal candidates ask. A failure means
    # films are matched to the wrong release.
    def test_film_levels(self):
        # The file says Example Film, 2022.
        wanted = {'title': 'Example Film', 'year': '2022'}
        # Builds a TMDb-style candidate; the trailing noqa tells the linter a lambda assignment is intended.
        film = lambda year, title='Example Film', i='1': {'provider': 'tmdb', 'id': i, 'names': [title], 'year': year}  # noqa
        # Exact title and year: sure.
        self.assertEqual(rules.decide('movie', wanted, [film('2022')])[0], 'sure')
        # Year off by one: ask.
        self.assertEqual(rules.decide('movie', wanted, [film('2021')])[0], 'ask')
        # Year three off: no match.
        self.assertEqual(rules.decide('movie', wanted, [film('2019')])[0], 'none')
        # A different title: ask.
        self.assertEqual(rules.decide('movie', wanted, [film('2022', 'The Example Film')])[0], 'ask')
        self.assertEqual(rules.decide('movie', dict(wanted, year=''), [film('2022')])[0], 'ask')   # no year: never sure
        # Two equal candidates cannot be told apart: ask.
        self.assertEqual(rules.decide('movie', wanted, [film('2022', i='1'), film('2022', i='2')])[0], 'ask')

    # Scenario: scoring margins. Equal names are decided only by list order and
    # that is below MARGIN, so ask; a primary-name entry listed first leads an
    # alias-only rival by 10 + 15 and is chosen; listed second it does not;
    # and the margin edge is exact (a lead of MARGIN applies, one point less asks).
    # A failure means the confidence threshold moved.
    def test_margin_boundaries(self):
        # S01E01 of Ghosts.
        wanted = {'show': 'Ghosts', 'season': 1, 'episode': 1, 'title': None, 'year': ''}
        # Entry whose own name is Ghosts.
        primary = self.candidate('1')
        # Entry that only has Ghosts as an alias.
        alias = self.candidate('2', names=('Spooks', 'Ghosts'))
        # equal names: the first result alone leads by SCORE_FIRST_RESULT, below MARGIN, so the person is asked
        self.assertEqual(rules.decide('episode', wanted, [self.candidate('1'), self.candidate('2')])[0], 'ask')
        # the entry called Ghosts, listed first, against an alias-only rival: leads by 10 + 15, above MARGIN
        self.assertEqual(rules.decide('episode', wanted, [primary, alias])[1]['id'], '1')
        # the same entries the other way round: the rival is listed first, the lead is 10 - 15, so ask
        self.assertEqual(rules.decide('episode', wanted, [alias, primary])[0], 'ask')
        # a lead of exactly MARGIN applies; one point less asks
        # MARGIN is 20 and the name lead is 10, so a first-result bonus of 10 gives a lead of exactly 20.
        with patch.object(rules, 'SCORE_FIRST_RESULT', 20 - 10):
            # With the first-result bonus raised to exactly the margin, the lead is enough.
            self.assertEqual(rules.decide('episode', wanted, [primary, alias])[0], 'sure')
        # One point less than that.
        with patch.object(rules, 'SCORE_FIRST_RESULT', 20 - 10 - 1):
            # Now the lead is one short of the margin, so the user is asked.
            self.assertEqual(rules.decide('episode', wanted, [primary, alias])[0], 'ask')

    # Scenario: a MusicBrainz-style song candidate. Title, artist and length
    # match: sure. A near-identical rival (1 s longer) makes it ask. A file with
    # no artist: none. A failure means music lookups use different rules from
    # video (#391).
    def test_music_uses_the_same_levels_and_the_same_ask_path(self):
        # Music (#391) shares sure / possible / no, the margin and decide(); the detailed cases are in test_music_matching.
        # A recording with no extra releases.
        song = {'provider': 'musicbrainz', 'id': 'r1', 'names': ['Money'], 'artists': ['Pink Floyd'], 'year': '1973',
                'length_ms': 382000, 'releases': []}
        # What the file says: title, artist and a length in seconds.
        wanted = {'title': 'Money', 'artist': 'Pink Floyd', 'seconds': 382.0}
        # Title, artist and length agree: sure.
        self.assertEqual(rules.decide('track', wanted, [song])[0], 'sure')
        # A second recording 1 second longer is a near-identical rival, so ask.
        self.assertEqual(rules.decide('track', wanted, [dict(song, id='r2', length_ms=383000), song])[0], 'ask')
        # With no artist in the file the song cannot be matched.
        self.assertEqual(rules.decide('track', dict(wanted, artist=''), [song])[0], 'none')

    # Scenario: parse_settings fills defaults for missing values, keeps only
    # known providers in the fixed catalog order, treats an empty list as 'no
    # catalog', and falls back to 'ask' for an unknown 'when not sure' value.
    # A failure means saved or malformed settings could enable the wrong catalogs.
    def test_settings(self):
        # No settings at all: automatic mode, ask when unsure, providers not restricted (None).
        self.assertEqual(rules.parse_settings(None), {'mode': 'automatic', 'uncertain': 'ask', 'episode': None, 'movie': None, 'music': None})
        # Explicit values; 'bogus' is dropped and the rest are reordered.
        parsed = rules.parse_settings({'mode': 'ask', 'uncertain': 'hold', 'episode': ['tmdb', 'apple', 'bogus'],
                                       'movie': []})
        # Unknown provider dropped, known ones put in the fixed catalog order; 'movie' as an empty list is kept as 'no catalogs'.
        self.assertEqual(parsed, {'mode': 'ask', 'uncertain': 'hold', 'episode': ['apple', 'tmdb'], 'movie': [], 'music': None})
        # Music has its own row of ticks (#391): only listed providers are kept, in the fixed order.
        self.assertEqual(rules.parse_settings({'music': ['musicbrainz', 'nope']})['music'], ['musicbrainz'])
        # An empty list for music means no music catalog, not the default.
        self.assertEqual(rules.parse_settings({'music': []})['music'], [])
        # An unknown 'when not sure' value falls back to ask.
        self.assertEqual(rules.parse_settings({'uncertain': 'whatever'})['uncertain'], 'ask')


# Protects lookup_automatic, the worker routine that searches the ticked
# catalogs for one file and applies, asks or skips. Uses the fake network and
# fake dialogs from Base. A failure means files are tagged wrongly, users are
# asked when they need not be, or questions are skipped when they are needed.
class AutomaticTests(Base):
    # Scenario: The Chosen S06E04 with Apple's catalog; one clear match. It must
    # be applied with no dialog, set the Apple id and the episode title, and log it.
    def test_sure_episode_applies_with_no_dialog(self):
        # Job record before lookup.
        record = self.episode('The Chosen', 6, 4)
        # Run the lookup with output captured; the last argument is the episode hint taken from the file name.
        result, _ = self.run_quiet(worker.lookup_automatic, record, Path('The Chosen S06E04.mkv'),
                                   {'title': 'S06E04'})
        # Outcome word.
        self.assertEqual(result, 'applied')
        # Apple episode id from the stored sample, and its episode title.
        self.assertEqual(record['ids']['apple'], '9004')
        # The episode title is taken from the catalog's stored sample.
        self.assertEqual(record['title'], 'Thunder')
        # No question was shown.
        self.assertEqual(self.dialogs, [])
        # The Run Log says what was applied.
        self.assertTrue(any('applied Apple TV 9004' in line for line in self.lines))

    # Scenario: a show named with ' - ' searched on TheTVDB. The dash name is
    # tried first, then the colon spelling the catalog uses; no dialog, and the
    # Run Log shows both searches. A failure means such shows are not found.
    def test_dash_retry_reaches_every_catalog_without_a_dialog(self):
        # A fake key makes TheTVDB usable; only it is ticked.
        worker.tvdb_credentials = ('key', '')
        # Only TheTVDB is ticked for TV episodes.
        worker.catalog_settings['episode'] = ['tvdb']
        # A show named with a dash, so the colon retry is needed.
        record = self.episode('Law & Order - Special Victims Unit', 6, 4)
        # NOTE: 'shows' is computed before the lookup runs (so always empty) and then deleted; dead code.
        shows = [row for row in self.router.requests if row[1] == '/search']
        # Run the lookup, ignoring its printed output.
        self.run_quiet(worker.lookup_automatic, record, Path('Law & Order - Special Victims Unit S06E04.mkv'), None)
        # Search texts actually sent, in order.
        queries = [row[2]['query'] for row in self.router.requests if row[1] == '/search']
        # The dash spelling was searched first, then the colon spelling.
        self.assertEqual(queries, ['Law & Order - Special Victims Unit', 'Law & Order: Special Victims Unit'])
        # The match was clear, so no question was shown.
        self.assertEqual(self.dialogs, [])
        # The Run Log must say that the second spelling was tried.
        self.assertTrue(any("Searched 'Law & Order - Special Victims Unit' then 'Law & Order: Special Victims Unit'" in line
                            for line in self.lines))
        # Silence the unused-variable warning for the dead assignment above.
        del shows

    # Scenario: 'Ghosts - US' with nothing found anywhere. Apple and TMDb must
    # each be searched with the dash name and then the colon name. A failure
    # means the retry is missing for those two catalogs.
    def test_dash_retry_tmdb_and_apple(self):
        # A fake token makes TMDb usable.
        worker.tmdb_credential = 'token'
        # Replace Apple's search with one that finds nothing, and keep the mock to inspect its calls.
        with patch.object(library, 'search_apple_episode', side_effect=lambda n, s, e: []) as apple:
            # Search a dash-named show; nothing is found, but the searches are what is being checked.
            self.run_quiet(worker.lookup_automatic, self.episode('Ghosts - US', 1, 1), Path('Ghosts - US S01E01.mkv'), None)
        # First positional argument of each Apple search is the show name.
        self.assertEqual([call.args[0] for call in apple.call_args_list], ['Ghosts - US', 'Ghosts: US'])
        # TMDb series searches.
        queries = [row[2]['query'] for row in self.router.requests if row[1] == '/search/tv']
        # TMDb was searched with the dash name and then the colon name.
        self.assertEqual(queries, ['Ghosts - US', 'Ghosts: US'])

    # Scenario: two different shows are called Ghosts. The lookup must pause
    # and ask once; the question names the file, says '2 close matches', has
    # the first option preselected and ends with the three standard rows
    # (search another name, enter an id, skip all). Picking the first option
    # applies it. A failure means the user cannot tell which file is being asked
    # about, or is not asked at all.
    def test_two_ghosts_pause_and_ask_with_the_file_named(self):
        # A fake token makes TMDb available.
        worker.tmdb_credential = 'token'
        # Only TMDb is ticked.
        worker.catalog_settings['episode'] = ['tmdb']
        # Pick the first listed option (rows[0]).
        self.answer = lambda script, prompt, ok, *rows: rows[0]
        # Ghosts matches two TMDb shows, so a question is expected.
        record = self.episode('Ghosts', 1, 1)
        # Run the lookup; the fake dialog picks the first option.
        result, output = self.run_quiet(worker.lookup_automatic, record, Path('Ghosts S01E01.mkv'), None)
        # The first option was applied.
        self.assertEqual(result, 'applied')
        # Exactly one question.
        self.assertEqual(len(self.dialogs), 1)
        # Split the recorded dialog into AppleScript text, prompt, OK label and option rows.
        script, (prompt, ok, *rows) = self.dialogs[0]
        # The question must name the file being asked about.
        self.assertIn('Ghosts S01E01.mkv', prompt)
        # It must also say how many close matches there are.
        self.assertIn('2 close matches', prompt)
        # The first option is preselected (AppleScript 'default items', argv item 3).
        self.assertIn('default items {item 3 of argv}', script)
        # Two real candidates (their row text starts with a number).
        self.assertEqual(len([row for row in rows if row[0].isdigit()]), 2)
        # The three fixed choices come last.
        self.assertEqual(rows[-3:], [worker.NAME_ROW, worker.ID_ROW, worker.ALL_ROW])
        # TMDb episode id 5100, from the stored sample for the first Ghosts series (id 100), which was the first option.
        self.assertEqual(record['ids']['tmdb'], '5100')
        self.assertTrue(any('2 close matches: ' in line for line in self.lines))     # the Run Log says why it paused
        self.assertNotIn('MEEDYA_CATALOG_SHOW', output)      # no show is announced for other files (D-230)

    # Scenario: three episodes of the same show asked in turn (D-230). Each file
    # is asked about separately, no 'remembered show' line is printed and the
    # worker keeps no per-show memory; the third answer (the other show) is
    # honoured. A failure means one answer silently decides later files.
    def test_each_file_of_the_same_show_is_matched_on_its_own_and_nothing_is_stored(self):
        # A fake token makes TMDb available.
        worker.tmdb_credential = 'token'
        # Only TMDb is ticked.
        worker.catalog_settings['episode'] = ['tmdb']
        # Always pick the first option.
        self.answer = lambda script, prompt, ok, *rows: rows[0]
        # First file of the show.
        first = self.episode('Ghosts', 1, 1)
        # The first file asks and is answered.
        _, output = self.run_quiet(worker.lookup_automatic, first, Path('Ghosts S01E01.mkv'), None)
        # One question so far.
        self.assertEqual(len(self.dialogs), 1)
        # Second file of the same show.
        second = self.episode('Ghosts', 1, 2)
        # Run it; if an earlier answer were remembered it would not ask.
        result, output2 = self.run_quiet(worker.lookup_automatic, second, Path('Ghosts S01E02.mkv'), None)
        # Applied after its own answer.
        self.assertEqual(result, 'applied')
        self.assertEqual(len(self.dialogs), 2)      # the second file is asked about too: the first pick is not reused
        # No remembered-show line was printed by either file.
        self.assertNotIn('MEEDYA_CATALOG_SHOW', output + output2)
        self.assertFalse(hasattr(worker, 'catalog_shows'))      # nothing is kept between files
        # the second file's own pick decides it: pick the other show this time
        self.dialogs.clear()
        # This time pick the last numbered option, the other show.
        self.answer = lambda script, prompt, ok, *rows: [r for r in rows if r[0].isdigit()][-1]
        # Third file of the show.
        third = self.episode('Ghosts', 1, 3)
        # Run it.
        self.run_quiet(worker.lookup_automatic, third, Path('Ghosts S01E03.mkv'), None)
        # It asked once, on its own.
        self.assertEqual(len(self.dialogs), 1)
        # It got a different series from the second file, so its own pick was honoured.
        self.assertNotEqual(third['ids'].get('tmdb_series'), second['ids'].get('tmdb_series'))

    # Scenario: look up Ghosts S01E01 with no show memory of any kind. It must
    # still ask, because two shows share the name. NOTE: despite the test name,
    # no remembered show from an old app is passed in, so it does not itself
    # exercise the old-app message. A failure means the worker answered for the user.
    def test_the_worker_ignores_a_remembered_show_sent_by_an_old_app(self):
        # A fake token makes TMDb available.
        worker.tmdb_credential = 'token'
        # Only TMDb is ticked.
        worker.catalog_settings['episode'] = ['tmdb']
        # A fresh record with no memory of any earlier show.
        record = self.episode('Ghosts', 1, 1)
        # Run the lookup; nothing is passed in that could pre-answer it.
        self.run_quiet(worker.lookup_automatic, record, Path('Ghosts S01E01.mkv'), None)
        self.assertEqual(len(self.dialogs), 1)      # still asks: two shows are called Ghosts

    # Scenario: the file name has '(2021)'. The year picks the 2021 Ghosts (TMDb
    # series 200) with no dialog. A failure means a year in the name stops being used.
    def test_a_year_in_the_file_settles_it(self):
        # A fake token makes TMDb available.
        worker.tmdb_credential = 'token'
        # Only TMDb is ticked.
        worker.catalog_settings['episode'] = ['tmdb']
        # The show name carries the year 2021, which separates the two Ghosts.
        record = self.episode('Ghosts (2021)', 1, 1)
        # Run the lookup.
        result, _ = self.run_quiet(worker.lookup_automatic, record, Path('Ghosts (2021) S01E01.mkv'), None)
        # Applied with TMDb series 200 and no dialog.
        self.assertEqual((result, record['ids']['tmdb_series'], self.dialogs), ('applied', '200', []))

    # Scenario: a film with a year in its name is applied silently (TMDb id 28);
    # the same film with no year is never sure, so it asks and, with the
    # default answer None, is skipped with nothing applied. A failure means
    # films without a year are tagged without confirmation.
    def test_film_with_a_year_is_silent_and_without_a_year_asks(self):
        # A fake token makes TMDb available.
        worker.tmdb_credential = 'token'
        # Only TMDb is ticked for films.
        worker.catalog_settings['movie'] = ['tmdb']
        # A film record with no ids yet.
        record = {'type': 'movie', 'title': 'Example Film', 'ids': {}}
        # The file name has the year, so the match is clear.
        result, _ = self.run_quiet(worker.lookup_automatic, record, Path('Example Film (2022).mkv'), None)
        # Applied with TMDb id 28, silently.
        self.assertEqual((result, record['ids']['tmdb'], self.dialogs), ('applied', '28', []))
        # A fresh record for the same film.
        record = {'type': 'movie', 'title': 'Example Film', 'ids': {}}
        # Run it with a file name that has no year.
        result, _ = self.run_quiet(worker.lookup_automatic, record, Path('Example Film.mkv'), None)
        self.assertEqual(len(self.dialogs), 1)      # skipped by the default answer (None): nothing applied
        # Nothing was applied, so the ids stay empty.
        self.assertEqual((result, record['ids']), ('skipped', {}))

    # Scenario: Apple finds the episode (title 'Thunder'); TheTVDB's episode
    # title differs. Apple's id is kept, TheTVDB's is left out, and the Run Log
    # says why. A failure means two catalogs that disagree are both merged
    # into the file.
    def test_disagreeing_titles_leave_thetvdb_out_and_say_so(self):
        # A fake key makes TheTVDB available.
        worker.tvdb_credentials = ('key', '')
        # Both Apple and TheTVDB are ticked, Apple first.
        worker.catalog_settings['episode'] = ['apple', 'tvdb']
        # An episode both catalogs can find.
        record = self.episode('The Chosen', 6, 4)
        # Run the lookup with the episode hint.
        self.run_quiet(worker.lookup_automatic, record, Path('The Chosen S06E04.mkv'), {'title': 'S06E04'})
        # Apple's id is applied.
        self.assertEqual(record['ids'].get('apple'), '9004')
        # TheTVDB's id is left out because its title disagrees.
        self.assertNotIn('tvdb', record['ids'])
        # The Run Log must give the reason.
        self.assertTrue(any("episode title differs from Apple TV's" in line for line in self.lines))

    # Scenario: only Apple is ticked while a TMDb token exists. No TMDb request
    # may be made. A failure means the user's catalog choices are ignored.
    def test_unticked_catalog_is_not_searched(self):
        # A fake token exists, but TMDb is not ticked.
        worker.tmdb_credential = 'token'
        # Only Apple is ticked.
        worker.catalog_settings['episode'] = ['apple']
        # Run the lookup.
        self.run_quiet(worker.lookup_automatic, self.episode('Ghosts', 1, 1), Path('Ghosts S01E01.mkv'), None)
        # No request went to TMDb.
        self.assertFalse([row for row in self.router.requests if row[0] == library.TMDB_API])


# Protects lookup_for_job over a batch of three files (one sure, one with two
# close matches, one unknown) under each 'When a lookup is not sure' choice
# (ask, hold, skip) and the 'skip all' answer. A failure means batch runs
# interrupt the user at the wrong files, lose files that need review, or keep
# asking after 'skip all'.
class BatchTests(Base):
    # The batch: (show, season, episode, file name).
    FILES = (('The Chosen', 6, 4, 'The Chosen S06E04.mkv'), ('Ghosts', 1, 1, 'Ghosts S01E01.mkv'),
             ('Nobody Knows This', 1, 1, 'Nobody Knows This S01E01.mkv'))

    # Helper: run lookup_for_job on every file in FILES as one batch. Returns (list of outcomes, printed text).
    def run_batch(self):
        # Outcomes collected so far, and a buffer for printed text.
        results, output = [], io.StringIO()
        # Capture what the worker prints.
        with contextlib.redirect_stdout(output):
            # Loop over the three files in order.
            for show, season, number, name in self.FILES:
                # A fresh job record for this file.
                record = self.episode(show, season, number)
                # Episode hint in S01E01 form, as the worker derives it from the file.
                hint = {'title': f'S{season:02}E{number:02}'}
                # Last argument True = batch mode (no provider question).
                results.append(worker.lookup_for_job(record, Path(name), hint, Path('/out') / name, True))
        # Return all outcomes and everything printed.
        return results, output.getvalue()

    # Base setUp plus a usable TMDb token for every test in this class.
    def setUp(self):
        # Run the shared setUp first (fake network, fake dialogs, saved state).
        super().setUp()
        # Make TMDb available for the Ghosts files.
        worker.tmdb_credential = 'token'

    # Scenario: default 'ask' setting. The sure file (The Chosen) is applied
    # silently, Ghosts pauses and is answered with its first option, the unknown
    # show pauses and is skipped (default None). Exactly two dialogs, naming
    # their files, the second saying 'nothing found'. A failure means a sure
    # file interrupts the user or an unsure one does not.
    def test_default_pauses_only_for_the_two_unsure_files(self):
        # Pick Ghosts' first real candidate; anything else gets None (skip).
        self.answer = lambda script, prompt, ok, *rows: rows[0] if 'Ghosts' in prompt and rows[0][0].isdigit() else None
        # Run the three-file batch.
        results, _ = self.run_batch()
        # One outcome per file, in order.
        self.assertEqual(results, ['applied', 'applied', 'skipped'])
        self.assertEqual(len(self.dialogs), 2)       # not one for the sure file
        # Prompt text of each dialog.
        prompts = [values[0] for _, values in self.dialogs]
        # The first question is about Ghosts.
        self.assertIn('Ghosts S01E01.mkv', prompts[0])
        # The second question is about the unknown show.
        self.assertIn('Nobody Knows This S01E01.mkv', prompts[1])
        # The sure file never produced a question.
        self.assertNotIn('The Chosen', ' '.join(prompts))
        # The unknown show's question says nothing was found.
        self.assertIn('nothing found', prompts[1])

    # Scenario: setting 'hold'. No dialog; the two unsure files come back as
    # 'held' and the worker prints one MEEDYA_CATALOG_REVIEW line each (JSON
    # after the run token) with file, reason and output path, and logs it.
    # A failure means held files would not reach the app's review list.
    def test_hold_never_asks_and_lists_the_two_files(self):
        # Unsure files are held for review instead of asked about.
        worker.catalog_settings['uncertain'] = 'hold'
        # Run the batch.
        results, output = self.run_batch()
        # Only the sure file is applied; the other two are held.
        self.assertEqual(results, ['applied', 'held', 'held'])
        # No question was shown.
        self.assertEqual(self.dialogs, [])
        # Parse the JSON part after the first ':' of each review line carrying our token.
        reviews = [json.loads(line.split(':', 1)[1]) for line in output.splitlines()
                   if line.startswith('MEEDYA_CATALOG_REVIEW=TOKEN:')]
        # Files appear in batch order.
        self.assertEqual([item['file'] for item in reviews], ['Ghosts S01E01.mkv', 'Nobody Knows This S01E01.mkv'])
        # The reason mentions the close matches.
        self.assertIn('close matches', reviews[0]['reason'])
        # The output path is the one given to the lookup.
        self.assertEqual(reviews[0]['path'], '/out/Ghosts S01E01.mkv')
        # The Run Log says the file is held for review at the end.
        self.assertTrue(any('held for review at the end' in line for line in self.lines))

    # Scenario: setting 'skip'. No dialog, the two unsure files are 'skipped'
    # and no review line is printed. A failure means skipped files would
    # still be queued for review or asked about.
    def test_skip_option_never_asks_and_lists_nothing(self):
        # Unsure files are skipped silently.
        worker.catalog_settings['uncertain'] = 'skip'
        # Run the batch.
        results, output = self.run_batch()
        # The two unsure files are skipped.
        self.assertEqual(results, ['applied', 'skipped', 'skipped'])
        # No question was shown.
        self.assertEqual(self.dialogs, [])
        # No review line was printed for skipped files.
        self.assertNotIn('MEEDYA_CATALOG_REVIEW', output)

    # Scenario: the user answers the first question with 'Skip all uncertain
    # files'. Only one dialog is shown, the other unsure file is skipped, and
    # MEEDYA_CATALOG_SKIP_ALL is printed so the app can stop asking for the
    # rest of the run. A failure means the user keeps getting questions.
    def test_skip_all_stops_further_questions_and_tells_the_app(self):
        # Answer every question with 'skip all uncertain files'.
        self.answer = lambda script, prompt, ok, *rows: worker.ALL_ROW
        # Run the batch.
        results, output = self.run_batch()
        # The first unsure file is skipped by the answer and the second by the flag.
        self.assertEqual(results, ['applied', 'skipped', 'skipped'])
        # Only one question was shown.
        self.assertEqual(len(self.dialogs), 1)
        # The line that tells the app to stop asking is printed with the run token.
        self.assertIn('MEEDYA_CATALOG_SKIP_ALL=TOKEN:true', output)

    # Scenario: the first answer is 'search another name' (Ghosts (2021)). The
    # new results are judged against that new name; two close matches remain,
    # so the user is asked again (two asks in total, the second reply being
    # skip). A failure means a re-search is auto-applied or loops wrongly.
    def test_a_search_again_answer_is_ranked_against_the_new_name(self):
        # Scripted replies: first 'search this name', then (default) skip.
        replies = iter([{'action': 'name', 'text': 'Ghosts (2021)'}])
        # The dialog is not used because ask_uncertain is replaced below.
        self.answer = lambda *args: None
        # next(replies, default) yields the scripted reply, then the default once the list is used up.
        with patch.object(worker, 'ask_uncertain', side_effect=lambda *a: next(replies, {'action': 'skip'})) as ask:
            # A Ghosts record that would normally ask.
            record = self.episode('Ghosts', 1, 1)
            # Run the lookup; ask_uncertain is replaced so the scripted replies are used.
            self.run_quiet(worker.lookup_automatic, record, Path('Ghosts S01E01.mkv'), None)
        self.assertEqual(ask.call_count, 2)       # the new name still leaves two close matches, so it asks again


# Regression tests for four faults an independent review found (S1 to S4):
# near-identical show names hiding a rival, another catalog's doubt stopping a
# silent apply, 'skip all' wrongly skipping a sure file, a failed apply
# crashing a finished remux, and an earlier file's answer carrying over.
# A failure means one of those fixed faults is back.
class ReviewFixTests(Base):
    """The faults an independent review found (S1 to S4)."""
    # Helper: a TV candidate with a provider, id, names and a series key (to tell shows apart).
    def cand(self, provider, identifier, names, series, title='Pilot', year=''):
        # TV candidate as a catalog search would return it, with a series key.
        return {'provider': provider, 'id': identifier, 'names': names, 'year': year, 'season': 2, 'episode': 1,
                'title': title, 'series': series}

    # Helper: build a fake provider that always returns 'candidates' from a search and whose apply step records the id in the job record and in 'applied' (or raises when fail=True).
    def fake(self, key, candidates, applied=None, fail=False):
        # What 'applying' a candidate does.
        def apply(record, candidate):
            # Simulates a catalog whose details cannot be fetched.
            if fail:
                # Raise the error a failing catalog would.
                raise ValueError('details could not be fetched')
            # Store the id under the provider's key.
            record.setdefault('ids', {})[key] = candidate['id']
            # Log the application (to a throw-away list when none is given).
            (applied if applied is not None else []).append(candidate['id'])
        # A provider with the given key, a search that always returns the candidates, and the apply step above.
        return rules.Provider(key, lambda name: candidates, apply)

    # What the file asks for in most tests here: The Office S02E01.
    WANTED = {'show': 'The Office', 'season': 2, 'episode': 1, 'title': None, 'year': ''}

    # Scenario (S1): 'The Office' and 'The Office (US)' are different shows with
    # nearly the same name; decide must ask and show both. The same show
    # written two ways (same series key) is not a rival and stays sure. A
    # failure means the wrong Office could be applied silently.
    def test_s1_a_sure_show_with_a_different_show_of_nearly_the_same_name_asks(self):
        # Two entries for different series ('uk' and 'us').
        uk = self.cand('tvdb', '1', ['The Office'], 'uk')
        # A different show whose name only contains the first one's.
        us = self.cand('tvdb', '2', ['The Office (US)'], 'us')
        # Returns (status, chosen entry or None, options to show).
        status, chosen, options = rules.decide('episode', self.WANTED, [uk, us])
        # Ask, no winner chosen, both shown.
        self.assertEqual((status, chosen, len(options)), ('ask', None, 2))
        # the same show written two ways is not a rival
        self.assertEqual(rules.decide('episode', self.WANTED, [uk, dict(uk, names=['The Office (UK)'])])[0], 'sure')

    # Scenario (S1): TheTVDB is sure (one 'The Office') but TMDb is unsure
    # between two other Offices. With 'hold' nothing is applied and the record
    # stays empty; with 'ask' one question lists all three options and a skip
    # answer applies nothing. A failure means a sure catalog overrides another
    # catalog's doubt.
    def test_s1_another_catalog_unsure_between_shows_stops_a_silent_apply(self):
        # record: job record; applied: ids applied; asked: option lists shown to the user.
        record, applied, asked = {}, [], []
        # Two fake catalogs sharing one 'applied' log.
        providers = [self.fake('tvdb', [self.cand('tvdb', '1', ['The Office'], 'uk')], applied),
                     self.fake('tmdb', [self.cand('tmdb', '3', ['The Office (US)'], 'us'),
                                        self.cand('tmdb', '4', ['The Office (UK)'], 'uk2')], applied)]
        # Run Log messages from resolve.
        notes = []
        # 'hold' mode: no question, nothing applied, outcome marked held.
        outcome = rules.resolve('episode', self.WANTED, providers, 'hold', None, notes.append, record)
        # Held, nothing applied and the record untouched.
        self.assertEqual((outcome.held is not None, applied, record), (True, [], {}))
        # 'ask' mode: the ask callback records the options and answers skip ('append(...) or {...}' returns the dict).
        outcome = rules.resolve('episode', self.WANTED, providers, 'ask',
                                lambda options, why, tried: asked.append(options) or {'action': 'skip'}, notes.append, record)
        # One question was asked.
        self.assertEqual(len(asked), 1)
        self.assertEqual(len(asked[0]), 3)       # the sure one and the two close ones are all shown
        # Skipping applied nothing.
        self.assertEqual(applied, [])

    # Scenario (S1): five shows whose names merely contain 'The Office' plus
    # the exact one at the end. _nearest must keep all six, exact one included
    # (it must not be cut off by a short list). A failure means the right
    # show can be missing from the choices.
    def test_s1_more_than_three_shows_do_not_hide_the_exact_one(self):
        # Five look-alikes then the exact title.
        rows = [{'name': f'Show {i} The Office'} for i in range(5)] + [{'name': 'The Office'}]
        # The names function tells _nearest which strings of a row to compare.
        picked = worker._nearest('The Office', rows, lambda r: [r['name']])
        # The exact title is kept and listed first.
        self.assertEqual(picked[0], {'name': 'The Office'})
        # All five look-alikes and the exact one are kept.
        self.assertEqual(len(picked), 6)

    # Scenario (S2): 'Skip all' answered for an unsure Ghosts file, then a sure
    # The Chosen file. The sure file must still be applied and asked nothing.
    # A failure means 'skip all' discards files that needed no question.
    def test_s2_skip_all_does_not_skip_a_sure_file_that_comes_later(self):
        # A fake token makes TMDb available.
        worker.tmdb_credential = 'token'
        # Both TMDb and Apple are ticked.
        worker.catalog_settings['episode'] = ['tmdb', 'apple']
        # Answer 'skip all' to the first question.
        self.answer = lambda script, prompt, ok, *rows: worker.ALL_ROW
        # The Ghosts file asks and is answered with skip all.
        first, _ = self.run_quiet(worker.lookup_automatic, self.episode('Ghosts', 1, 1), Path('Ghosts S01E01.mkv'), None)
        # First file skipped and the skip-all flag raised.
        self.assertEqual((first, worker.catalog_skip_all), ('skipped', True))
        # A sure file that comes later.
        record = self.episode('The Chosen', 6, 4)
        # Run it.
        second, _ = self.run_quiet(worker.lookup_automatic, record, Path('The Chosen S06E04.mkv'), {'title': 'S06E04'})
        # It was applied as normal.
        self.assertEqual((second, record['ids'].get('apple')), ('applied', '9004'))
        # Only the first file produced a dialog.
        self.assertEqual(len(self.dialogs), 1)

    # Scenario (S3): the only provider's apply step raises ValueError. resolve
    # must not raise; it reports the file as skipped, applies nothing and notes
    # 'could not be applied'. A failure means a catalog hiccup could crash a job.
    def test_s3_a_failed_apply_is_logged_and_does_not_raise(self):
        # The record and the Run Log notes.
        record, notes = {}, []
        # A single sure candidate whose apply step fails.
        providers = [self.fake('tmdb', [self.cand('tmdb', '3', ['The Office'], 'x')], fail=True)]
        # Resolve with hold mode so no question could interfere.
        outcome = rules.resolve('episode', self.WANTED, providers, 'hold', None, notes.append, record)
        # Nothing applied, and the outcome says skipped.
        self.assertEqual((outcome.applied, outcome.skipped is not None), ([], True))
        # The notes say the apply failed.
        self.assertTrue(any('could not be applied' in note for note in notes))

    # Scenario (S3): lookup_for_job_safely swallows an ordinary error (returns
    # None) but lets a user Cancel pass through. A failure means a catalog
    # error could fail an already finished remux, or Stop could be ignored.
    def test_s3_a_lookup_failure_never_fails_a_finished_remux_but_a_stop_passes(self):
        # An ordinary error is swallowed.
        with patch.object(worker, 'lookup_for_job', side_effect=ValueError('boom')):
            # The error was swallowed and None returned.
            self.assertIsNone(worker.lookup_for_job_safely({}, Path('a.mkv'), None, None, False))
        # A cancel request must propagate.
        with patch.object(worker, 'lookup_for_job', side_effect=worker.job_control.Cancelled()):
            # The user's stop must come out.
            with self.assertRaises(worker.job_control.Cancelled):
                # Call it; it must raise.
                worker.lookup_for_job_safely({}, Path('a.mkv'), None, None, False)

    # Scenario (S4): a catalog entry named 'Ghosts (US)' for a file saying
    # 'Ghosts' is only 'ask', and stays so for every file; Outcome has no
    # 'remember' attribute and resolve takes no memory argument. A failure
    # means answers carry over from one file to the next (against D-230).
    def test_s4_a_loose_catalog_name_is_never_made_sure_by_an_earlier_file(self):
        # Entry whose name only loosely matches.
        entry = self.cand('tmdb', '9', ['Ghosts (US)'], '200')
        # The file says plain 'Ghosts'.
        wanted = dict(self.WANTED, show='Ghosts')
        # The loose name only earns ask.
        self.assertEqual(rules.decide('episode', wanted, [entry])[0], 'ask')
        for _ in range(2):      # the same answer for every file: nothing carries over
            # A fresh record and a fresh applied list for each file.
            record, applied = {}, []
            # Resolve in hold mode with no memory of any earlier file.
            outcome = rules.resolve('episode', wanted, [self.fake('tmdb', [entry], applied)], 'hold', None,
                                    lambda t: None, record)
            # Every time: nothing applied and the file held.
            self.assertEqual((applied, outcome.held is not None), ([], True))
        # No memory feature exists on the result object.
        self.assertFalse(hasattr(rules.Outcome(), 'remember'))
        # And resolve has no parameter named like one (argcount limits the check to real parameters).
        self.assertNotIn('memory', rules.resolve.__code__.co_varnames[:rules.resolve.__code__.co_argcount])

    # Scenario (S4): an Apple episode lookup must print no MEEDYA_CATALOG_SHOW
    # line and leave no 'catalog_shows' memory on the worker. A failure means
    # the retired remember-the-show feature has come back.
    def test_s4_an_apple_episode_announces_no_show_to_remember(self):
        # Only Apple is ticked.
        worker.catalog_settings['episode'] = ['apple']
        # Second result of the stored lookup, with show details added.
        entry = dict(stored('itunes_lookup_tvepisode_chosen')['results'][1], artistId=777, showName='The Chosen',
                     season=6, episode=4)
        # Replace Apple's search with one that returns this entry.
        with patch.object(library, 'search_apple_episode', return_value=[entry]):
            # An Apple episode record.
            record = self.episode('The Chosen', 6, 4)
            # Run the lookup.
            _, output = self.run_quiet(worker.lookup_automatic, record, Path('The Chosen S06E04.mkv'), {'title': 'S06E04'})
        # No show line was announced.
        self.assertNotIn('MEEDYA_CATALOG_SHOW', output)
        # The worker has no remembered-show store.
        self.assertFalse(hasattr(worker, 'catalog_shows'))


# Protects the 'Always Use These' answer, which asks the app to remember the
# user's catalog choice: the worker's message carries the run token, is not
# printed without one, and the Swift app reads it only with its token. A
# failure means the choice is lost, forged, or asked in batches.
class AlwaysUseTests(Base):
    # Scenario: mode 'ask' and the user answers 'Always Use These'. The worker
    # prints MEEDYA_REMEMBER_CATALOGS=TOKEN:{...} and has shown the catalog
    # chooser; in a batch the chooser is never shown.
    def test_remember_message_carries_the_run_token_and_batches_never_ask_which_catalogs(self):
        # Ask mode, so the 'Always Use These' offer is made.
        worker.catalog_settings['mode'] = 'ask'
        # Answer the 'remember' dialog with Always Use These; everything else with ''.
        self.answer = lambda script, *values: 'Always Use These' if 'Always Use' in script else ''
        # Parenthesised multi-item with-statement: the chooser returns 0, the search phrase is empty and Apple finds nothing.
        with (patch.object(worker, 'choose_catalog_result', return_value=0) as chooser,
              patch.object(worker, 'catalog_search_phrase', return_value=''),
              patch.object(library, 'search_apple_episode', return_value=[])):
            # Run the lookup as a single job (the last argument False) with output captured.
            _, output = self.run_quiet(worker.lookup_for_job, self.episode('The Chosen', 6, 4),
                                       Path('The Chosen S06E04.mkv'), None, Path('/out/x.mkv'), False)
        # The machine line the app parses, with the token and the chosen catalogs.
        self.assertIn('MEEDYA_REMEMBER_CATALOGS=TOKEN:{"episode": ["apple"]}', output)
        # A single (non-batch) job did show the chooser.
        self.assertTrue(chooser.called)
        # Same lookup as part of a batch: the chooser must not be called.
        with (patch.object(worker, 'choose_catalog_result') as chooser,
              patch.object(library, 'search_apple_episode', return_value=[])):
            # Run the lookup as part of a batch (the last argument True).
            self.run_quiet(worker.lookup_for_job, self.episode('The Chosen', 6, 4), Path('The Chosen S06E04.mkv'),
                           None, Path('/out/x.mkv'), True)
        chooser.assert_not_called()      # a queue or batch never shows the provider question

    # Scenario: with no run token the offer prints nothing and shows no
    # dialog. A failure means unauthenticated lines could reach the app.
    def test_no_message_without_a_run_token(self):
        # No run token, so the app could not trust any line from the worker.
        worker.RUN_TOKEN = None
        # The scripted answer would remember the choice if it were asked.
        self.answer = lambda *args: 'Always Use These'
        # Run the offer directly.
        _, output = self.run_quiet(worker.offer_always_use, 'episode', ['apple'])
        # No output and no dialog.
        self.assertEqual((output, self.dialogs), ('', []))

    # Scenario: a source-text check (not a run): the Swift app must call
    # CatalogChoices.remember and .held with the run token. The pinned snippets
    # are single-line, so comments must not be placed inside those Swift calls.
    # A failure means the app was changed to accept these lines without a token.
    def test_the_app_reads_the_message_only_with_its_token(self):
        # The Swift rules are run for real in test_catalog_choices.py; here, that the app routes the lines through them.
        app = (Path(__file__).resolve().parents[1] / 'src' / 'MacRemuxHelperApp.swift').read_text()
        # The app must pass each remember line through CatalogChoices.remember with the run token.
        self.assertIn('CatalogChoices.remember(line: line, token: runToken', app)
        # It must do the same for held lines.
        self.assertIn('CatalogChoices.held(from: line, token: runToken)', app)

# Allow running this file directly.
if __name__ == '__main__':
    # Run this file's tests through unittest when started directly.
    unittest.main()
