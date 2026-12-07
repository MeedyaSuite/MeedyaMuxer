# Check filename-derived searches, provider identities and batch catalog fallback.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Checks for filename-first Apple catalog lookup."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import library_metadata as library
import remux_helper as worker


# Regression coverage for catalog matching with stable local responses.
class CatalogSearchTests(unittest.TestCase):
    def test_filename_terms(self):
        self.assertEqual(library.movie_search_terms('The Matrix (1999) - BDrip-2160p'), ('The Matrix', '1999'))
        self.assertEqual(library.movie_search_terms('The.Matrix.1999.2160p.WEB-DL'), ('The Matrix', '1999'))
        self.assertEqual(library.movie_search_terms('Blade Runner 2049'), ('Blade Runner 2049', ''))
        self.assertEqual(library.movie_search_terms('1917'), ('1917', ''))
        for filename in ('The Chosen s06e04 hdr 2160p web h265-cakes.mkv', 'The.Chosen.S06.E04.2160p.mkv'):
            self.assertEqual(library.episode_from_filename(Path(filename)),
                             {'type': 'episode', 'show': 'The Chosen', 'season': 6, 'episode': 4, 'title': 'S06E04'})
        self.assertIsNone(library.episode_from_filename(Path('The.Chosen.S06E04.E05.2160p.mkv')))
        self.assertIsNone(library.episode_from_filename(Path('The.Chosen.S06E04.S06E05.2160p.mkv')))

    def test_movie_uses_filename_and_preserves_confirmation(self):
        record = {'type': 'movie', 'title': 'Untitled', 'ids': {}}
        entries = [{'trackName': 'The Matrix', 'releaseDate': '2003-01-01', 'trackId': 1},
                   {'trackName': 'The Matrix', 'releaseDate': '1999-01-01', 'trackId': 2}]
        with (patch.object(library, 'search_apple', return_value=entries) as search,
              patch.object(worker, 'choose_catalog_result', side_effect=[0, 0]) as pick,
              patch.object(worker, 'catalog_search_phrase') as text_entry,
              patch.object(worker, 'dialog', return_value='Done')):
            worker.lookup_library_metadata(record, source=Path('The Matrix (1999) - 2160p.mkv'))
        search.assert_called_once_with('The Matrix', by_title=True)
        text_entry.assert_not_called()
        self.assertEqual(len(pick.call_args.args[1]), 1)
        self.assertEqual(record['ids']['apple'], '2')

    def test_numeric_title_uses_search_instead_of_id_lookup(self):
        with patch.object(library, 'catalog_json', return_value={'results': []}) as request:
            worker.apple_movie_results('1917', by_title=True)
        self.assertEqual(request.call_args.args[1], '/search')
        self.assertEqual(request.call_args.args[2]['term'], '1917')

    def test_episode_searches_before_prompt_and_can_retry_with_link(self):
        entry = {'showName': 'The Chosen', 'season': 6, 'episode': 4, 'trackName': 'Example', 'trackId': 2}
        link = 'https://tv.apple.com/us/episode/example/umc.cmc.example'
        for retry in (False, True):
            record = library.episode_from_filename(Path('The.Chosen.S06E04.2160p.mkv'))
            replies = [[], [entry]] if retry else [[entry]]
            with (patch.object(library, 'search_apple_episode', side_effect=replies) as search,
                  patch.object(worker, 'tvdb_credentials', ('', '')),
                  patch.object(worker, 'choose_catalog_result', side_effect=[0, 0]),
                  patch.object(worker, 'catalog_search_phrase', return_value=link) as text_entry):
                worker.lookup_episode_metadata(record, False)
            self.assertEqual(search.call_args_list[0].args, ('The Chosen', 6, 4))
            self.assertEqual(text_entry.call_count, int(retry))
            self.assertEqual(record['ids']['apple'], '2')

    def test_direct_episode_fallback_still_requires_show_and_both_numbers(self):
        episode = {'showName': 'The Chosen', 'season': 6, 'episode': 4, 'trackName': 'Example', 'trackId': 2}
        with (patch.object(library, 'catalog_json', return_value={'results': []}),
              patch.object(library, 'search_apple', return_value=[
                  dict(episode, showName='Another Show'), dict(episode, episode=5), episode])):
            self.assertEqual(library.search_apple_episode('The Chosen S06E04', 6, 4), [episode])

    def test_imdb_episode_join_keeps_different_series_separate(self):
        with tempfile.TemporaryDirectory() as folder:
            basics = Path(folder) / 'title.basics.tsv'
            episodes = Path(folder) / 'title.episode.tsv'
            basics.write_text(
                'tconst\ttitleType\tprimaryTitle\toriginalTitle\tstartYear\n'
                'tt10\ttvSeries\tExample\tExample\t2020\n'
                'tt11\ttvSeries\tAnother Show\tAnother Show\t2019\n'
                'tt20\ttvEpisode\tCorrect\tCorrect\t2021\n'
                'tt21\ttvEpisode\tWrong season\tWrong season\t2021\n'
                'tt22\ttvEpisode\tWrong show\tWrong show\t2021\n', encoding='utf-8')
            episodes.write_text(
                'tconst\tparentTconst\tseasonNumber\tepisodeNumber\n'
                'tt20\ttt10\t2\t3\n'
                'tt21\ttt10\t1\t3\n'
                'tt22\ttt11\t2\t3\n', encoding='utf-8')
            results = library.imdb_episodes(basics, episodes, 'Example', 2, 3)
        self.assertEqual([(row['id'], row['series_id'], row['name']) for row in results],
                         [('tt20', 'tt10', 'Correct')])

    def test_tmdb_episode_checks_series_season_and_number(self):
        episode = {'id': 91, 'name': 'Example', 'season_number': 2, 'episode_number': 3, 'show_id': 90}
        with patch.object(library, 'catalog_json', return_value=episode) as request:
            self.assertEqual(library.tmdb_episode('fixture', 90, 2, 3), episode)
            self.assertEqual(request.call_args.args[1], '/tv/90/season/2/episode/3')
            for series, season, number in ((92, 2, 3), (90, 1, 3), (90, 2, 4)):
                with self.assertRaisesRegex(ValueError, 'different episode'):
                    library.tmdb_episode('fixture', series, season, number)

    def test_tvdb_attribution_is_recorded_and_not_a_list_row(self):
        # The old pseudo-result row is gone (D-212); the credit is a caption and a link (see test_lookup_quick_fixes).
        record = {'ids': {}}
        with (patch.object(worker, 'choose_catalog_result', return_value=0) as choose,
              patch.object(worker, 'run') as run, patch.object(worker, 'progress')):
            self.assertEqual(worker.choose_tvdb_result('Pick a match.', ['Result']), 0)
            worker.apply_tvdb_match(record, {'name': 'Example', 'tvdb_id': '1'}, {'name': 'Episode', 'id': 2})
        run.assert_not_called()
        self.assertEqual(choose.call_args.args[1], ['Result'])
        self.assertEqual(record['attributions']['tvdb']['url'], 'https://thetvdb.com/')
        self.assertEqual(record['sources']['tvdb'], 'https://thetvdb.com/dereferrer/episode/2')

    def test_batch_uses_tmdb_movie_when_apple_has_no_match(self):
        record = {'type': 'movie', 'title': 'Example', 'ids': {}}
        movie = {'id': 28, 'title': 'Example', 'release_date': '2022-01-01',
                 'external_ids': {'imdb_id': 'tt42'}}
        with (patch.object(library, 'search_apple', return_value=[]),
              patch.object(worker, 'tmdb_token', return_value='fixture'),
              patch.object(library, 'tmdb_movies', return_value=[movie]),
              patch.object(library, 'tmdb_movie_details', return_value=movie),
              patch.object(worker, 'progress')):
            worker.lookup_batch_metadata(record, Path('Example (2022).mkv'), None)
        self.assertEqual(record['ids'], {'tmdb': '28', 'imdb': 'tt42'})
