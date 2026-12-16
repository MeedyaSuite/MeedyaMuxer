# Check filename-derived searches, provider identities and batch catalog fallback.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html

"""Checks for filename-first Apple catalog lookup."""
# Path builds file paths without string joining.
from pathlib import Path
# sys is used to extend the import path.
import sys
# tempfile makes a scratch folder that is deleted afterwards.
import tempfile
# unittest is the test framework.
import unittest
# patch swaps real network and dialog functions for fakes during one test.
from unittest.mock import patch

# The worker's source folder is not a package, so put it on the import path first.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# library_metadata holds the search and parsing helpers for movie, episode and provider data.
import library_metadata as library
# remux_helper is the worker; it wires the helpers to dialogs and progress output.
import remux_helper as worker


# Regression coverage for catalog matching with stable local responses.
# It protects the rule that a file name is searched first and the user is asked only when that fails (D-216),
# and that records from different providers and different series are never mixed up.
# No test touches the network: every lookup function is replaced with a fake.
class CatalogSearchTests(unittest.TestCase):
    # Scenario: feed typical release file names to the parser.
    # A failure means titles, years or season/episode numbers are read wrongly, so searches would find the wrong item.
    def test_filename_terms(self):
        # Year in brackets with release junk after it: junk is dropped, title and year are kept.
        self.assertEqual(library.movie_search_terms('The Matrix (1999) - BDrip-2160p'), ('The Matrix', '1999'))
        # Dotted scene-style name: dots become spaces.
        self.assertEqual(library.movie_search_terms('The.Matrix.1999.2160p.WEB-DL'), ('The Matrix', '1999'))
        # A number that is part of the title (2049) must not be taken as the year.
        self.assertEqual(library.movie_search_terms('Blade Runner 2049'), ('Blade Runner 2049', ''))
        # A name that is only a number is still a title, not a year.
        self.assertEqual(library.movie_search_terms('1917'), ('1917', ''))
        # Two spellings of the same episode marker (s06e04 and S06.E04) must give the same record.
        for filename in ('The Chosen s06e04 hdr 2160p web h265-cakes.mkv', 'The.Chosen.S06.E04.2160p.mkv'):
            # The expected record has show name, numbers as integers, and a default S06E04 title.
            self.assertEqual(library.episode_from_filename(Path(filename)),
                             {'type': 'episode', 'show': 'The Chosen', 'season': 6, 'episode': 4, 'title': 'S06E04'})
        # A double episode (E04.E05) is ambiguous, so no record is made.
        self.assertIsNone(library.episode_from_filename(Path('The.Chosen.S06E04.E05.2160p.mkv')))
        # Two full markers in one name are ambiguous too.
        self.assertIsNone(library.episode_from_filename(Path('The.Chosen.S06E04.S06E05.2160p.mkv')))

    # Scenario: the file name gives title and year; Apple returns a 2003 and a 1999 "The Matrix".
    # A failure means the year in the file name is ignored, the user gets asked for text unnecessarily,
    # or the confirmation list is not narrowed to the matching year.
    def test_movie_uses_filename_and_preserves_confirmation(self):
        # The record starts with a placeholder title and no ids.
        record = {'type': 'movie', 'title': 'Untitled', 'ids': {}}
        # Two catalog entries with the same name; only the 1999 one (id 2) is right.
        entries = [{'trackName': 'The Matrix', 'releaseDate': '2003-01-01', 'trackId': 1},
                   {'trackName': 'The Matrix', 'releaseDate': '1999-01-01', 'trackId': 2}]
        # A parenthesised with-statement patches four names at once and restores them on exit.
        with (patch.object(library, 'search_apple', return_value=entries) as search,
              # Picking index 0 of the (filtered) list simulates the user confirming the first row.
              patch.object(worker, 'choose_catalog_result', side_effect=[0, 0]) as pick,
              # The free-text prompt must never run; it is replaced so a call can be detected.
              patch.object(worker, 'catalog_search_phrase') as text_entry,
              # Any final dialog is answered with 'Done' so nothing blocks.
              patch.object(worker, 'dialog', return_value='Done')):
            # Run the real lookup with a file name that carries the title and the year.
            worker.lookup_library_metadata(record, source=Path('The Matrix (1999) - 2160p.mkv'))
        # Apple was searched once, by title only, using the title taken from the file name.
        search.assert_called_once_with('The Matrix', by_title=True)
        # The user was never asked to type a search phrase.
        text_entry.assert_not_called()
        # Only one row (the 1999 film) was offered for confirmation.
        self.assertEqual(len(pick.call_args.args[1]), 1)
        # The stored Apple id is that of the 1999 film.
        self.assertEqual(record['ids']['apple'], '2')

    # Scenario: a title that is all digits ("1917") could be mistaken for an Apple id lookup.
    # A failure means it would be looked up as an id and return nothing or the wrong film.
    def test_numeric_title_uses_search_instead_of_id_lookup(self):
        # catalog_json is faked to return an empty result list and record the call.
        with patch.object(library, 'catalog_json', return_value={'results': []}) as request:
            # by_title=True says the text is a title, not an id.
            worker.apple_movie_results('1917', by_title=True)
        # The request went to the /search endpoint, not an id lookup.
        self.assertEqual(request.call_args.args[1], '/search')
        # The search term is the title text.
        self.assertEqual(request.call_args.args[2]['term'], '1917')

    # Scenario: an episode is searched from its file name first; on the second pass the first search finds nothing
    # and the user pastes a link instead.
    # A failure means the prompt appears before the automatic search, or the link retry does not happen.
    def test_episode_searches_before_prompt_and_can_retry_with_link(self):
        # A catalog entry that matches show, season and episode.
        entry = {'showName': 'The Chosen', 'season': 6, 'episode': 4, 'trackName': 'Example', 'trackId': 2}
        # The link the user would paste in the retry case.
        link = 'https://tv.apple.com/us/episode/example/umc.cmc.example'
        # Run once without a retry and once with one.
        for retry in (False, True):
            # A fresh record from the file name each time, because the lookup fills it in.
            record = library.episode_from_filename(Path('The.Chosen.S06E04.2160p.mkv'))
            # With a retry the first search returns nothing and the second returns the entry.
            replies = [[], [entry]] if retry else [[entry]]
            # Fake the search, the TVDB login (empty means no TVDB), the list picker and the text prompt.
            with (patch.object(library, 'search_apple_episode', side_effect=replies) as search,
                  patch.object(worker, 'tvdb_credentials', ('', '')),
                  patch.object(worker, 'choose_catalog_result', side_effect=[0, 0]),
                  patch.object(worker, 'catalog_search_phrase', return_value=link) as text_entry):
                # The second argument False means the lookup is not a batch run.
                worker.lookup_episode_metadata(record, False)
            # The first search always uses the show, season and episode from the file name.
            self.assertEqual(search.call_args_list[0].args, ('The Chosen', 6, 4))
            # The prompt is used exactly once on retry and never otherwise (int(True) is 1).
            self.assertEqual(text_entry.call_count, int(retry))
            # Either way the Apple id ends up on the record.
            self.assertEqual(record['ids']['apple'], '2')

    # Scenario: the direct search returns an entry for another show and one for another episode number.
    # A failure means the fallback would accept a wrong show or episode.
    def test_direct_episode_fallback_still_requires_show_and_both_numbers(self):
        # The one correct entry.
        episode = {'showName': 'The Chosen', 'season': 6, 'episode': 4, 'trackName': 'Example', 'trackId': 2}
        # The first catalog_json call returns nothing, forcing the fallback; search_apple then returns three rows.
        with (patch.object(library, 'catalog_json', return_value={'results': []}),
              # dict(episode, key=value) copies the entry with one field changed: wrong show, wrong episode, right one.
              patch.object(library, 'search_apple', return_value=[
                  dict(episode, showName='Another Show'), dict(episode, episode=5), episode])):
            # Only the correct row survives the filter.
            self.assertEqual(library.search_apple_episode('The Chosen S06E04', 6, 4), [episode])

    # Scenario: build tiny IMDb dump files holding two series, with episodes that differ by season and by show.
    # A failure means an episode of the wrong series or season is returned for the requested one.
    def test_imdb_episode_join_keeps_different_series_separate(self):
        # The scratch folder disappears when the with-block ends.
        with tempfile.TemporaryDirectory() as folder:
            # IMDb's title.basics file: one row per title.
            basics = Path(folder) / 'title.basics.tsv'
            # IMDb's title.episode file: links an episode to its series with season and episode numbers.
            episodes = Path(folder) / 'title.episode.tsv'
            # Tab-separated basics: two series (tt10, tt11) and three episodes.
            basics.write_text(
                'tconst\ttitleType\tprimaryTitle\toriginalTitle\tstartYear\n'
                'tt10\ttvSeries\tExample\tExample\t2020\n'
                'tt11\ttvSeries\tAnother Show\tAnother Show\t2019\n'
                'tt20\ttvEpisode\tCorrect\tCorrect\t2021\n'
                'tt21\ttvEpisode\tWrong season\tWrong season\t2021\n'
                'tt22\ttvEpisode\tWrong show\tWrong show\t2021\n', encoding='utf-8')
            # Episode links: tt20 is S2E3 of tt10; tt21 is S1E3 of tt10; tt22 is S2E3 of the other series tt11.
            episodes.write_text(
                'tconst\tparentTconst\tseasonNumber\tepisodeNumber\n'
                'tt20\ttt10\t2\t3\n'
                'tt21\ttt10\t1\t3\n'
                'tt22\ttt11\t2\t3\n', encoding='utf-8')
            # Ask for series "Example", season 2, episode 3.
            results = library.imdb_episodes(basics, episodes, 'Example', 2, 3)
        # Only tt20 matches: right series, right season, right number.
        self.assertEqual([(row['id'], row['series_id'], row['name']) for row in results],
                         [('tt20', 'tt10', 'Correct')])

    # Scenario: the TMDB episode lookup gets a reply for series 90, season 2, episode 3, then is asked for others.
    # A failure means a reply for a different series, season or number would be accepted.
    def test_tmdb_episode_checks_series_season_and_number(self):
        # A TMDB-style reply for show 90, season 2, episode 3.
        episode = {'id': 91, 'name': 'Example', 'season_number': 2, 'episode_number': 3, 'show_id': 90}
        # Every request returns this same reply, so only the checks in tmdb_episode can reject it.
        with patch.object(library, 'catalog_json', return_value=episode) as request:
            # The matching request returns the reply unchanged.
            self.assertEqual(library.tmdb_episode('fixture', 90, 2, 3), episode)
            # The URL path is built from series, season and episode.
            self.assertEqual(request.call_args.args[1], '/tv/90/season/2/episode/3')
            # Each tuple differs in exactly one of series, season, number.
            for series, season, number in ((92, 2, 3), (90, 1, 3), (90, 2, 4)):
                # A mismatch must raise ValueError with "different episode" in the message.
                with self.assertRaisesRegex(ValueError, 'different episode'):
                    library.tmdb_episode('fixture', series, season, number)

    # Scenario: pick a TVDB result and apply a TVDB match.
    # A failure means a fake "credit" row has crept back into the list, or the attribution and source link
    # are not stored on the record (the licence asks for the credit and a link).
    def test_tvdb_attribution_is_recorded_and_not_a_list_row(self):
        # The old pseudo-result row is gone (D-212); the credit is a caption and a link (see test_lookup_quick_fixes).
        record = {'ids': {}}
        # run (external commands) is faked so any call can be detected; progress output is silenced.
        with (patch.object(worker, 'choose_catalog_result', return_value=0) as choose,
              patch.object(worker, 'run') as run, patch.object(worker, 'progress')):
            # The picker must return 0, the first real result.
            self.assertEqual(worker.choose_tvdb_result('Pick a match.', ['Result']), 0)
            # Apply a show and an episode to the record.
            worker.apply_tvdb_match(record, {'name': 'Example', 'tvdb_id': '1'}, {'name': 'Episode', 'id': 2})
        # No external program ran.
        run.assert_not_called()
        # The list shown to the user is exactly the real results, with no extra credit row.
        self.assertEqual(choose.call_args.args[1], ['Result'])
        # The attribution entry points at TheTVDB's home page.
        self.assertEqual(record['attributions']['tvdb']['url'], 'https://thetvdb.com/')
        # The source link points at the episode's TheTVDB page.
        self.assertEqual(record['sources']['tvdb'], 'https://thetvdb.com/dereferrer/episode/2')

    # Scenario: Apple finds nothing for a batch item, TMDB finds the movie.
    # A failure means batch mode gives up (or loses the IMDb id) instead of falling back to TMDB.
    def test_batch_uses_tmdb_movie_when_apple_has_no_match(self):
        # A movie record with a title and no ids yet.
        record = {'type': 'movie', 'title': 'Example', 'ids': {}}
        # The TMDB reply, including the IMDb id that must be copied across.
        movie = {'id': 28, 'title': 'Example', 'release_date': '2022-01-01',
                 'external_ids': {'imdb_id': 'tt42'}}
        # Apple returns no rows; TMDB returns the movie; a token is supplied; progress output is silenced.
        with (patch.object(library, 'search_apple', return_value=[]),
              patch.object(worker, 'tmdb_token', return_value='fixture'),
              patch.object(library, 'tmdb_movies', return_value=[movie]),
              patch.object(library, 'tmdb_movie_details', return_value=movie),
              patch.object(worker, 'progress')):
            # None as the last argument means no user is present to confirm.
            worker.lookup_batch_metadata(record, Path('Example (2022).mkv'), None)
        # Both the TMDB id and the IMDb id were stored, and no Apple id was.
        self.assertEqual(record['ids'], {'tmdb': '28', 'imdb': 'tt42'})
