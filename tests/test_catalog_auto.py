# Checks the automatic catalog lookup (D-213 to D-217): the ': ' retry, sure and possible matches, the margin, the
# 'When a lookup is not sure' choices, a batch of several files, each file decided on its own (D-230), and "Always Use These".
# Copyright © 2026 MWBM Partners. All rights reserved.

"""No network and no dialogs. Provider replies are the hand-written samples in tests/catalog_responses (each in its
catalog's documented shape); `catalog_json` is replaced by a router that answers from them."""
import contextlib
import io
import json
from pathlib import Path
import re
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import catalog_lookup as rules
import library_metadata as library
import remux_helper as worker

RESPONSES = Path(__file__).resolve().parent / 'catalog_responses'


def stored(name):
    return json.loads((RESPONSES / f'{name}.json').read_text())


class Router:
    """Stands in for library.catalog_json and records every request."""
    def __init__(self):
        self.requests = []

    def __call__(self, root, route, params=None, payload=None, token=None):
        self.requests.append((root, route, dict(params or {})))
        params = params or {}
        if 'itunes' in root:
            if route == '/search' and params.get('entity') == 'tvSeason':
                term = rules.identity(params['term'])
                return stored('itunes_search_tvseason_chosen') if term == rules.identity('The Chosen') else {'results': []}
            if route == '/lookup':
                return stored('itunes_lookup_tvepisode_chosen')
            return {'results': []}
        if root == library.TMDB_API:
            if route == '/search/tv':
                query = rules.identity(params['query'])
                return stored('tmdb_search_tv_ghosts') if query == 'ghosts' else {'results': []}
            episode = re.fullmatch(r'/tv/(\d+)/season/(\d+)/episode/(\d+)', route)
            if episode:
                series, season, number = map(int, episode.groups())
                if (series, season, number) in ((100, 1, 1), (200, 1, 1)):
                    return stored(f'tmdb_episode_ghosts_{series}_s01e01')
                return {'id': series * 100 + number, 'show_id': series, 'season_number': season,
                        'episode_number': number, 'name': f'Episode {number}', 'air_date': '2021-10-14'}
            if route == '/search/movie':
                return (stored('tmdb_search_movie_example')
                        if rules.identity(params['query']) == rules.identity('Example Film') else {'results': []})
            if route == '/movie/28':
                return dict(stored('tmdb_search_movie_example')['results'][0], overview='A film.')
        if root == library.TVDB_API:
            if route == '/search' and params.get('type') == 'series':
                if rules.identity(params['query']) == rules.identity('The Chosen'):
                    return {'data': [{'tvdb_id': '555', 'name': 'The Chosen', 'year': '2019', 'aliases': []}]}
                if params['query'] == 'Law & Order: Special Victims Unit':   # the catalog's own spelling, exactly
                    return stored('tvdb_search_law_and_order_svu')
                return {'data': []}
            if route.endswith('/episodes/official'):
                return stored('tvdb_series_episode_official')
        raise AssertionError(f'unexpected request {root}{route} {params}')


class Base(unittest.TestCase):
    def setUp(self):
        self.router = Router()
        self.saved = (worker.tvdb_credentials, worker.tmdb_credential, worker.imdb_directory, worker.RUN_TOKEN,
                      dict(worker.catalog_settings), worker.catalog_skip_all)
        worker.tvdb_credentials, worker.tmdb_credential, worker.imdb_directory = ('', ''), '', '/nonexistent'
        worker.RUN_TOKEN, worker.catalog_skip_all = 'TOKEN', False
        worker.catalog_settings.update(rules.parse_settings(None))
        self.lines = []
        self.dialogs = []
        self.answer = lambda *args: None
        self.patches = [patch.object(library, 'catalog_json', self.router),
                        patch.object(library, 'tvdb_login', return_value='token'),
                        patch.object(worker, 'progress', self.lines.append),
                        patch.object(worker, 'dialog', self.dialog)]
        for item in self.patches:
            item.start()

    def tearDown(self):
        for item in self.patches:
            item.stop()
        (worker.tvdb_credentials, worker.tmdb_credential, worker.imdb_directory, worker.RUN_TOKEN, settings,
         worker.catalog_skip_all) = self.saved
        worker.catalog_settings.clear()
        worker.catalog_settings.update(settings)

    def dialog(self, script, *values):
        self.dialogs.append((script, values))
        return self.answer(script, *values)

    def episode(self, show, season, number):
        return {'type': 'episode', 'show': show, 'season': season, 'episode': number, 'title': 'x', 'ids': {}}

    def run_quiet(self, function, *args):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            result = function(*args)
        return result, output.getvalue()


class RulesTests(unittest.TestCase):
    def candidate(self, identifier, names=('Ghosts',), year='', title='Pilot', season=1, episode=1):
        return {'provider': 'tmdb', 'id': identifier, 'names': list(names), 'year': year, 'season': season,
                'episode': episode, 'title': title}

    def test_variants(self):
        self.assertEqual(rules.search_name_variants('Law & Order - Special Victims Unit'),
                         ['Law & Order - Special Victims Unit', 'Law & Order: Special Victims Unit'])
        self.assertEqual(rules.search_name_variants('Law & Order – SVU — Extra')[1], 'Law & Order: SVU: Extra')
        self.assertEqual(rules.search_name_variants('Spider-Man'), ['Spider-Man'])
        self.assertEqual(rules.search_name_variants('X-Men - Evolution')[1], 'X-Men: Evolution')
        self.assertEqual(rules.search_name_variants('Law & Order: SVU'), ['Law & Order: SVU'])   # never the reverse
        self.assertEqual(rules.search_name_variants(' - '), [' - '])
        self.assertEqual(rules.search_name_variants('Ghosts (US)'), ['Ghosts (US)', 'Ghosts'])

    def test_wrapper_stops_at_first_usable_and_only_retries_once_each(self):
        calls = []

        def search(name):
            calls.append(name)
            return ['hit'] if ':' in name else []
        found, used = rules.search_with_variants(search, 'A - B')
        self.assertEqual((found, used, calls), (['hit'], 'A: B', ['A - B', 'A: B']))
        calls.clear()
        found, used = rules.search_with_variants(lambda n: calls.append(n) or ['x'], 'Name - Two')
        self.assertEqual(calls, ['Name - Two'])      # found the first time: never retried
        calls.clear()
        found, used = rules.search_with_variants(lambda n: calls.append(n) or ['junk'], 'A - B',
                                                 usable=lambda rows: False)
        self.assertEqual((found, used), (['junk'], 'A - B'))      # nothing usable: the first results are kept
        self.assertEqual(calls, ['A - B', 'A: B'])

    def test_episode_levels(self):
        wanted = {'show': 'Ghosts', 'season': 1, 'episode': 1, 'title': None, 'year': ''}
        one = [self.candidate('1')]
        self.assertEqual(rules.decide('episode', wanted, one)[0], 'sure')
        self.assertEqual(rules.decide('episode', wanted, [self.candidate('1', season=2)])[0], 'none')
        self.assertEqual(rules.decide('episode', wanted, [self.candidate('1', names=('Ghosts (US)',))])[0], 'ask')
        self.assertEqual(rules.decide('episode', wanted, [self.candidate('1', names=('The Ghosts',))])[0], 'ask')
        self.assertEqual(rules.decide('episode', dict(wanted, title='Other'), one)[0], 'ask')
        self.assertEqual(rules.decide('episode', dict(wanted, year='2021'), [self.candidate('1', year='2019')])[0], 'ask')
        both = [self.candidate('1', year='2019'), self.candidate('2', year='2021')]
        status, _, options = rules.decide('episode', wanted, both)
        self.assertEqual((status, len(options)), ('ask', 2))
        status, chosen, _ = rules.decide('episode', dict(wanted, year='2021'), both)
        self.assertEqual((status, chosen['id']), ('sure', '2'))
        # an alias counts as the name; the same id twice is one entry
        self.assertEqual(rules.decide('episode', wanted, [self.candidate('1', names=('Spooks', 'Ghosts')),
                                                           self.candidate('1')])[0], 'sure')

    def test_film_levels(self):
        wanted = {'title': 'Example Film', 'year': '2022'}
        film = lambda year, title='Example Film', i='1': {'provider': 'tmdb', 'id': i, 'names': [title], 'year': year}  # noqa
        self.assertEqual(rules.decide('movie', wanted, [film('2022')])[0], 'sure')
        self.assertEqual(rules.decide('movie', wanted, [film('2021')])[0], 'ask')
        self.assertEqual(rules.decide('movie', wanted, [film('2019')])[0], 'none')
        self.assertEqual(rules.decide('movie', wanted, [film('2022', 'The Example Film')])[0], 'ask')
        self.assertEqual(rules.decide('movie', dict(wanted, year=''), [film('2022')])[0], 'ask')   # no year: never sure
        self.assertEqual(rules.decide('movie', wanted, [film('2022', i='1'), film('2022', i='2')])[0], 'ask')

    def test_margin_boundaries(self):
        wanted = {'show': 'Ghosts', 'season': 1, 'episode': 1, 'title': None, 'year': ''}
        primary = self.candidate('1')
        alias = self.candidate('2', names=('Spooks', 'Ghosts'))
        # equal names: the first result alone leads by SCORE_FIRST_RESULT, below MARGIN, so the person is asked
        self.assertEqual(rules.decide('episode', wanted, [self.candidate('1'), self.candidate('2')])[0], 'ask')
        # the entry called Ghosts, listed first, against an alias-only rival: leads by 10 + 15, above MARGIN
        self.assertEqual(rules.decide('episode', wanted, [primary, alias])[1]['id'], '1')
        # the same entries the other way round: the rival is listed first, the lead is 10 - 15, so ask
        self.assertEqual(rules.decide('episode', wanted, [alias, primary])[0], 'ask')
        # a lead of exactly MARGIN applies; one point less asks
        with patch.object(rules, 'SCORE_FIRST_RESULT', 20 - 10):
            self.assertEqual(rules.decide('episode', wanted, [primary, alias])[0], 'sure')
        with patch.object(rules, 'SCORE_FIRST_RESULT', 20 - 10 - 1):
            self.assertEqual(rules.decide('episode', wanted, [primary, alias])[0], 'ask')

    def test_music_uses_the_same_levels_and_the_same_ask_path(self):
        # Music (#391) shares sure / possible / no, the margin and decide(); the detailed cases are in test_music_matching.
        song = {'provider': 'musicbrainz', 'id': 'r1', 'names': ['Money'], 'artists': ['Pink Floyd'], 'year': '1973',
                'length_ms': 382000, 'releases': []}
        wanted = {'title': 'Money', 'artist': 'Pink Floyd', 'seconds': 382.0}
        self.assertEqual(rules.decide('track', wanted, [song])[0], 'sure')
        self.assertEqual(rules.decide('track', wanted, [dict(song, id='r2', length_ms=383000), song])[0], 'ask')
        self.assertEqual(rules.decide('track', dict(wanted, artist=''), [song])[0], 'none')

    def test_settings(self):
        self.assertEqual(rules.parse_settings(None), {'mode': 'automatic', 'uncertain': 'ask', 'episode': None, 'movie': None, 'music': None})
        parsed = rules.parse_settings({'mode': 'ask', 'uncertain': 'hold', 'episode': ['tmdb', 'apple', 'bogus'],
                                       'movie': []})
        self.assertEqual(parsed, {'mode': 'ask', 'uncertain': 'hold', 'episode': ['apple', 'tmdb'], 'movie': [], 'music': None})
        # Music has its own row of ticks (#391): only listed providers are kept, in the fixed order.
        self.assertEqual(rules.parse_settings({'music': ['musicbrainz', 'nope']})['music'], ['musicbrainz'])
        self.assertEqual(rules.parse_settings({'music': []})['music'], [])
        self.assertEqual(rules.parse_settings({'uncertain': 'whatever'})['uncertain'], 'ask')


class AutomaticTests(Base):
    def test_sure_episode_applies_with_no_dialog(self):
        record = self.episode('The Chosen', 6, 4)
        result, _ = self.run_quiet(worker.lookup_automatic, record, Path('The Chosen S06E04.mkv'),
                                   {'title': 'S06E04'})
        self.assertEqual(result, 'applied')
        self.assertEqual(record['ids']['apple'], '9004')
        self.assertEqual(record['title'], 'Thunder')
        self.assertEqual(self.dialogs, [])
        self.assertTrue(any('applied Apple TV 9004' in line for line in self.lines))

    def test_dash_retry_reaches_every_catalog_without_a_dialog(self):
        worker.tvdb_credentials = ('key', '')
        worker.catalog_settings['episode'] = ['tvdb']
        record = self.episode('Law & Order - Special Victims Unit', 6, 4)
        shows = [row for row in self.router.requests if row[1] == '/search']
        self.run_quiet(worker.lookup_automatic, record, Path('Law & Order - Special Victims Unit S06E04.mkv'), None)
        queries = [row[2]['query'] for row in self.router.requests if row[1] == '/search']
        self.assertEqual(queries, ['Law & Order - Special Victims Unit', 'Law & Order: Special Victims Unit'])
        self.assertEqual(self.dialogs, [])
        self.assertTrue(any("Searched 'Law & Order - Special Victims Unit' then 'Law & Order: Special Victims Unit'" in line
                            for line in self.lines))
        del shows

    def test_dash_retry_tmdb_and_apple(self):
        worker.tmdb_credential = 'token'
        with patch.object(library, 'search_apple_episode', side_effect=lambda n, s, e: []) as apple:
            self.run_quiet(worker.lookup_automatic, self.episode('Ghosts - US', 1, 1), Path('Ghosts - US S01E01.mkv'), None)
        self.assertEqual([call.args[0] for call in apple.call_args_list], ['Ghosts - US', 'Ghosts: US'])
        queries = [row[2]['query'] for row in self.router.requests if row[1] == '/search/tv']
        self.assertEqual(queries, ['Ghosts - US', 'Ghosts: US'])

    def test_two_ghosts_pause_and_ask_with_the_file_named(self):
        worker.tmdb_credential = 'token'
        worker.catalog_settings['episode'] = ['tmdb']
        self.answer = lambda script, prompt, ok, *rows: rows[0]
        record = self.episode('Ghosts', 1, 1)
        result, output = self.run_quiet(worker.lookup_automatic, record, Path('Ghosts S01E01.mkv'), None)
        self.assertEqual(result, 'applied')
        self.assertEqual(len(self.dialogs), 1)
        script, (prompt, ok, *rows) = self.dialogs[0]
        self.assertIn('Ghosts S01E01.mkv', prompt)
        self.assertIn('2 close matches', prompt)
        self.assertIn('default items {item 3 of argv}', script)
        self.assertEqual(len([row for row in rows if row[0].isdigit()]), 2)
        self.assertEqual(rows[-3:], [worker.NAME_ROW, worker.ID_ROW, worker.ALL_ROW])
        self.assertEqual(record['ids']['tmdb'], '5100')
        self.assertTrue(any('2 close matches: ' in line for line in self.lines))     # the Run Log says why it paused
        self.assertNotIn('MEEDYA_CATALOG_SHOW', output)      # no show is announced for other files (D-230)

    def test_each_file_of_the_same_show_is_matched_on_its_own_and_nothing_is_stored(self):
        worker.tmdb_credential = 'token'
        worker.catalog_settings['episode'] = ['tmdb']
        self.answer = lambda script, prompt, ok, *rows: rows[0]
        first = self.episode('Ghosts', 1, 1)
        _, output = self.run_quiet(worker.lookup_automatic, first, Path('Ghosts S01E01.mkv'), None)
        self.assertEqual(len(self.dialogs), 1)
        second = self.episode('Ghosts', 1, 2)
        result, output2 = self.run_quiet(worker.lookup_automatic, second, Path('Ghosts S01E02.mkv'), None)
        self.assertEqual(result, 'applied')
        self.assertEqual(len(self.dialogs), 2)      # the second file is asked about too: the first pick is not reused
        self.assertNotIn('MEEDYA_CATALOG_SHOW', output + output2)
        self.assertFalse(hasattr(worker, 'catalog_shows'))      # nothing is kept between files
        # the second file's own pick decides it: pick the other show this time
        self.dialogs.clear()
        self.answer = lambda script, prompt, ok, *rows: [r for r in rows if r[0].isdigit()][-1]
        third = self.episode('Ghosts', 1, 3)
        self.run_quiet(worker.lookup_automatic, third, Path('Ghosts S01E03.mkv'), None)
        self.assertEqual(len(self.dialogs), 1)
        self.assertNotEqual(third['ids'].get('tmdb_series'), second['ids'].get('tmdb_series'))

    def test_the_worker_ignores_a_remembered_show_sent_by_an_old_app(self):
        worker.tmdb_credential = 'token'
        worker.catalog_settings['episode'] = ['tmdb']
        record = self.episode('Ghosts', 1, 1)
        self.run_quiet(worker.lookup_automatic, record, Path('Ghosts S01E01.mkv'), None)
        self.assertEqual(len(self.dialogs), 1)      # still asks: two shows are called Ghosts

    def test_a_year_in_the_file_settles_it(self):
        worker.tmdb_credential = 'token'
        worker.catalog_settings['episode'] = ['tmdb']
        record = self.episode('Ghosts (2021)', 1, 1)
        result, _ = self.run_quiet(worker.lookup_automatic, record, Path('Ghosts (2021) S01E01.mkv'), None)
        self.assertEqual((result, record['ids']['tmdb_series'], self.dialogs), ('applied', '200', []))

    def test_film_with_a_year_is_silent_and_without_a_year_asks(self):
        worker.tmdb_credential = 'token'
        worker.catalog_settings['movie'] = ['tmdb']
        record = {'type': 'movie', 'title': 'Example Film', 'ids': {}}
        result, _ = self.run_quiet(worker.lookup_automatic, record, Path('Example Film (2022).mkv'), None)
        self.assertEqual((result, record['ids']['tmdb'], self.dialogs), ('applied', '28', []))
        record = {'type': 'movie', 'title': 'Example Film', 'ids': {}}
        result, _ = self.run_quiet(worker.lookup_automatic, record, Path('Example Film.mkv'), None)
        self.assertEqual(len(self.dialogs), 1)      # skipped by the default answer (None): nothing applied
        self.assertEqual((result, record['ids']), ('skipped', {}))

    def test_disagreeing_titles_leave_thetvdb_out_and_say_so(self):
        worker.tvdb_credentials = ('key', '')
        worker.catalog_settings['episode'] = ['apple', 'tvdb']
        record = self.episode('The Chosen', 6, 4)
        self.run_quiet(worker.lookup_automatic, record, Path('The Chosen S06E04.mkv'), {'title': 'S06E04'})
        self.assertEqual(record['ids'].get('apple'), '9004')
        self.assertNotIn('tvdb', record['ids'])
        self.assertTrue(any("episode title differs from Apple TV's" in line for line in self.lines))

    def test_unticked_catalog_is_not_searched(self):
        worker.tmdb_credential = 'token'
        worker.catalog_settings['episode'] = ['apple']
        self.run_quiet(worker.lookup_automatic, self.episode('Ghosts', 1, 1), Path('Ghosts S01E01.mkv'), None)
        self.assertFalse([row for row in self.router.requests if row[0] == library.TMDB_API])


class BatchTests(Base):
    FILES = (('The Chosen', 6, 4, 'The Chosen S06E04.mkv'), ('Ghosts', 1, 1, 'Ghosts S01E01.mkv'),
             ('Nobody Knows This', 1, 1, 'Nobody Knows This S01E01.mkv'))

    def run_batch(self):
        results, output = [], io.StringIO()
        with contextlib.redirect_stdout(output):
            for show, season, number, name in self.FILES:
                record = self.episode(show, season, number)
                hint = {'title': f'S{season:02}E{number:02}'}
                results.append(worker.lookup_for_job(record, Path(name), hint, Path('/out') / name, True))
        return results, output.getvalue()

    def setUp(self):
        super().setUp()
        worker.tmdb_credential = 'token'

    def test_default_pauses_only_for_the_two_unsure_files(self):
        self.answer = lambda script, prompt, ok, *rows: rows[0] if 'Ghosts' in prompt and rows[0][0].isdigit() else None
        results, _ = self.run_batch()
        self.assertEqual(results, ['applied', 'applied', 'skipped'])
        self.assertEqual(len(self.dialogs), 2)       # not one for the sure file
        prompts = [values[0] for _, values in self.dialogs]
        self.assertIn('Ghosts S01E01.mkv', prompts[0])
        self.assertIn('Nobody Knows This S01E01.mkv', prompts[1])
        self.assertNotIn('The Chosen', ' '.join(prompts))
        self.assertIn('nothing found', prompts[1])

    def test_hold_never_asks_and_lists_the_two_files(self):
        worker.catalog_settings['uncertain'] = 'hold'
        results, output = self.run_batch()
        self.assertEqual(results, ['applied', 'held', 'held'])
        self.assertEqual(self.dialogs, [])
        reviews = [json.loads(line.split(':', 1)[1]) for line in output.splitlines()
                   if line.startswith('MEEDYA_CATALOG_REVIEW=TOKEN:')]
        self.assertEqual([item['file'] for item in reviews], ['Ghosts S01E01.mkv', 'Nobody Knows This S01E01.mkv'])
        self.assertIn('close matches', reviews[0]['reason'])
        self.assertEqual(reviews[0]['path'], '/out/Ghosts S01E01.mkv')
        self.assertTrue(any('held for review at the end' in line for line in self.lines))

    def test_skip_option_never_asks_and_lists_nothing(self):
        worker.catalog_settings['uncertain'] = 'skip'
        results, output = self.run_batch()
        self.assertEqual(results, ['applied', 'skipped', 'skipped'])
        self.assertEqual(self.dialogs, [])
        self.assertNotIn('MEEDYA_CATALOG_REVIEW', output)

    def test_skip_all_stops_further_questions_and_tells_the_app(self):
        self.answer = lambda script, prompt, ok, *rows: worker.ALL_ROW
        results, output = self.run_batch()
        self.assertEqual(results, ['applied', 'skipped', 'skipped'])
        self.assertEqual(len(self.dialogs), 1)
        self.assertIn('MEEDYA_CATALOG_SKIP_ALL=TOKEN:true', output)

    def test_a_search_again_answer_is_ranked_against_the_new_name(self):
        replies = iter([{'action': 'name', 'text': 'Ghosts (2021)'}])
        self.answer = lambda *args: None
        with patch.object(worker, 'ask_uncertain', side_effect=lambda *a: next(replies, {'action': 'skip'})) as ask:
            record = self.episode('Ghosts', 1, 1)
            self.run_quiet(worker.lookup_automatic, record, Path('Ghosts S01E01.mkv'), None)
        self.assertEqual(ask.call_count, 2)       # the new name still leaves two close matches, so it asks again


class ReviewFixTests(Base):
    """The faults an independent review found (S1 to S4)."""
    def cand(self, provider, identifier, names, series, title='Pilot', year=''):
        return {'provider': provider, 'id': identifier, 'names': names, 'year': year, 'season': 2, 'episode': 1,
                'title': title, 'series': series}

    def fake(self, key, candidates, applied=None, fail=False):
        def apply(record, candidate):
            if fail:
                raise ValueError('details could not be fetched')
            record.setdefault('ids', {})[key] = candidate['id']
            (applied if applied is not None else []).append(candidate['id'])
        return rules.Provider(key, lambda name: candidates, apply)

    WANTED = {'show': 'The Office', 'season': 2, 'episode': 1, 'title': None, 'year': ''}

    def test_s1_a_sure_show_with_a_different_show_of_nearly_the_same_name_asks(self):
        uk = self.cand('tvdb', '1', ['The Office'], 'uk')
        us = self.cand('tvdb', '2', ['The Office (US)'], 'us')
        status, chosen, options = rules.decide('episode', self.WANTED, [uk, us])
        self.assertEqual((status, chosen, len(options)), ('ask', None, 2))
        # the same show written two ways is not a rival
        self.assertEqual(rules.decide('episode', self.WANTED, [uk, dict(uk, names=['The Office (UK)'])])[0], 'sure')

    def test_s1_another_catalog_unsure_between_shows_stops_a_silent_apply(self):
        record, applied, asked = {}, [], []
        providers = [self.fake('tvdb', [self.cand('tvdb', '1', ['The Office'], 'uk')], applied),
                     self.fake('tmdb', [self.cand('tmdb', '3', ['The Office (US)'], 'us'),
                                        self.cand('tmdb', '4', ['The Office (UK)'], 'uk2')], applied)]
        notes = []
        outcome = rules.resolve('episode', self.WANTED, providers, 'hold', None, notes.append, record)
        self.assertEqual((outcome.held is not None, applied, record), (True, [], {}))
        outcome = rules.resolve('episode', self.WANTED, providers, 'ask',
                                lambda options, why, tried: asked.append(options) or {'action': 'skip'}, notes.append, record)
        self.assertEqual(len(asked), 1)
        self.assertEqual(len(asked[0]), 3)       # the sure one and the two close ones are all shown
        self.assertEqual(applied, [])

    def test_s1_more_than_three_shows_do_not_hide_the_exact_one(self):
        rows = [{'name': f'Show {i} The Office'} for i in range(5)] + [{'name': 'The Office'}]
        picked = worker._nearest('The Office', rows, lambda r: [r['name']])
        self.assertEqual(picked[0], {'name': 'The Office'})
        self.assertEqual(len(picked), 6)

    def test_s2_skip_all_does_not_skip_a_sure_file_that_comes_later(self):
        worker.tmdb_credential = 'token'
        worker.catalog_settings['episode'] = ['tmdb', 'apple']
        self.answer = lambda script, prompt, ok, *rows: worker.ALL_ROW
        first, _ = self.run_quiet(worker.lookup_automatic, self.episode('Ghosts', 1, 1), Path('Ghosts S01E01.mkv'), None)
        self.assertEqual((first, worker.catalog_skip_all), ('skipped', True))
        record = self.episode('The Chosen', 6, 4)
        second, _ = self.run_quiet(worker.lookup_automatic, record, Path('The Chosen S06E04.mkv'), {'title': 'S06E04'})
        self.assertEqual((second, record['ids'].get('apple')), ('applied', '9004'))
        self.assertEqual(len(self.dialogs), 1)

    def test_s3_a_failed_apply_is_logged_and_does_not_raise(self):
        record, notes = {}, []
        providers = [self.fake('tmdb', [self.cand('tmdb', '3', ['The Office'], 'x')], fail=True)]
        outcome = rules.resolve('episode', self.WANTED, providers, 'hold', None, notes.append, record)
        self.assertEqual((outcome.applied, outcome.skipped is not None), ([], True))
        self.assertTrue(any('could not be applied' in note for note in notes))

    def test_s3_a_lookup_failure_never_fails_a_finished_remux_but_a_stop_passes(self):
        with patch.object(worker, 'lookup_for_job', side_effect=ValueError('boom')):
            self.assertIsNone(worker.lookup_for_job_safely({}, Path('a.mkv'), None, None, False))
        with patch.object(worker, 'lookup_for_job', side_effect=worker.job_control.Cancelled()):
            with self.assertRaises(worker.job_control.Cancelled):
                worker.lookup_for_job_safely({}, Path('a.mkv'), None, None, False)

    def test_s4_a_loose_catalog_name_is_never_made_sure_by_an_earlier_file(self):
        entry = self.cand('tmdb', '9', ['Ghosts (US)'], '200')
        wanted = dict(self.WANTED, show='Ghosts')
        self.assertEqual(rules.decide('episode', wanted, [entry])[0], 'ask')
        for _ in range(2):      # the same answer for every file: nothing carries over
            record, applied = {}, []
            outcome = rules.resolve('episode', wanted, [self.fake('tmdb', [entry], applied)], 'hold', None,
                                    lambda t: None, record)
            self.assertEqual((applied, outcome.held is not None), ([], True))
        self.assertFalse(hasattr(rules.Outcome(), 'remember'))
        self.assertNotIn('memory', rules.resolve.__code__.co_varnames[:rules.resolve.__code__.co_argcount])

    def test_s4_an_apple_episode_announces_no_show_to_remember(self):
        worker.catalog_settings['episode'] = ['apple']
        entry = dict(stored('itunes_lookup_tvepisode_chosen')['results'][1], artistId=777, showName='The Chosen',
                     season=6, episode=4)
        with patch.object(library, 'search_apple_episode', return_value=[entry]):
            record = self.episode('The Chosen', 6, 4)
            _, output = self.run_quiet(worker.lookup_automatic, record, Path('The Chosen S06E04.mkv'), {'title': 'S06E04'})
        self.assertNotIn('MEEDYA_CATALOG_SHOW', output)
        self.assertFalse(hasattr(worker, 'catalog_shows'))


class AlwaysUseTests(Base):
    def test_remember_message_carries_the_run_token_and_batches_never_ask_which_catalogs(self):
        worker.catalog_settings['mode'] = 'ask'
        self.answer = lambda script, *values: 'Always Use These' if 'Always Use' in script else ''
        with (patch.object(worker, 'choose_catalog_result', return_value=0) as chooser,
              patch.object(worker, 'catalog_search_phrase', return_value=''),
              patch.object(library, 'search_apple_episode', return_value=[])):
            _, output = self.run_quiet(worker.lookup_for_job, self.episode('The Chosen', 6, 4),
                                       Path('The Chosen S06E04.mkv'), None, Path('/out/x.mkv'), False)
        self.assertIn('MEEDYA_REMEMBER_CATALOGS=TOKEN:{"episode": ["apple"]}', output)
        self.assertTrue(chooser.called)
        with (patch.object(worker, 'choose_catalog_result') as chooser,
              patch.object(library, 'search_apple_episode', return_value=[])):
            self.run_quiet(worker.lookup_for_job, self.episode('The Chosen', 6, 4), Path('The Chosen S06E04.mkv'),
                           None, Path('/out/x.mkv'), True)
        chooser.assert_not_called()      # a queue or batch never shows the provider question

    def test_no_message_without_a_run_token(self):
        worker.RUN_TOKEN = None
        self.answer = lambda *args: 'Always Use These'
        _, output = self.run_quiet(worker.offer_always_use, 'episode', ['apple'])
        self.assertEqual((output, self.dialogs), ('', []))

    def test_the_app_reads_the_message_only_with_its_token(self):
        # The Swift rules are run for real in test_catalog_choices.py; here, that the app routes the lines through them.
        app = (Path(__file__).resolve().parents[1] / 'src' / 'MacRemuxHelperApp.swift').read_text()
        self.assertIn('CatalogChoices.remember(line: line, token: runToken', app)
        self.assertIn('CatalogChoices.held(from: line, token: runToken)', app)

if __name__ == '__main__':
    unittest.main()
