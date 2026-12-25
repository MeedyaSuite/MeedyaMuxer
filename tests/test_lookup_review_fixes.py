# Look Up & Tag review fixes (b102 review, S-1 to S-4, M-1 to M-7): the worker side. Generated files only; no network, no dialogs.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""S-2: one shared "settle the kind" step used by the search, the detail and the save, so a Film/Episode switch never saves the
wrong kind; the sentence for an ID of the wrong kind reads properly. M-2: the Settings ticks reach the search."""
# json builds the requests.
import json
# sys puts the sibling modules on the path.
import sys
# unittest is the test framework.
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_catalog_search_save as base  # noqa: E402

worker = base.worker
# The episode details a file NAME can give.
HINT = {'type': 'episode', 'show': 'Some Show', 'season': 1, 'episode': 2, 'title': 'Pilot'}
BaseCase = base.Case
del base


# Switching Film/Episode in the window must change what the worker saves, searches and shows (S-2).
class SettleKind(BaseCase):
    # The first TMDB entry of a search, as the save wants it.
    def first_pick(self, **more):
        data = self.search(providers=['tmdb'], **more)
        return {'provider': 'tmdb', 'candidate': next(row['candidate'] for row in data['candidates'] if row['provider'] == 'tmdb')}

    # Scenario: a film file whose name says episode, switched to Episode with no further answer, reaches the catalogue step in
    # the detail. A failure means "Episode lookup needs a show name…" appears after the switch.
    def test_detail_uses_the_file_name_after_a_switch_to_episode(self):
        self.hint = dict(HINT)
        candidate = {'provider': 'tmdb', 'id': 1, 'raw': {'id': 1}}
        _code, _out, err = self.invoke(worker.run_catalog_detail, json.dumps({'source': str(self.source), 'kind': 'episode', 'candidate': candidate}))
        self.assertNotIn('Episode lookup needs', err)

    # Scenario: an ID-only save switched to Episode is written as an episode, not as a film carrying an episode ID.
    def test_id_only_save_after_a_switch_is_an_episode(self):
        self.hint = dict(HINT)
        code, _out, err = self.invoke(worker.run_catalog_save, self.job(kind='episode', ids={'tvdb': '5'}))
        self.assertIsNone(code, err)
        record = self.packages[0]['record']
        self.assertEqual((record['type'], record.get('show'), record['ids'].get('tvdb')), ('episode', 'Some Show', '5'))

    # Scenario: a file read as an episode, switched to Film, is saved as a film and carries no episode numbers.
    def test_switch_to_film_saves_a_film(self):
        self.record = {'type': 'episode', 'show': 'S', 'season': 1, 'episode': 2, 'title': 'Example Film', 'ids': {}}
        code, _out, err = self.invoke(worker.run_catalog_save, self.job(kind='movie', ids={'imdb': 'tt1'}))
        self.assertIsNone(code, err)
        record = self.packages[0]['record']
        self.assertEqual(record['type'], 'movie')
        for key in ('show', 'season', 'episode'):
            self.assertNotIn(key, record)

    # Scenario: the search for a film on a file read as an episode answers for a film.
    def test_search_as_film_on_an_episode_file(self):
        self.record = {'type': 'episode', 'show': 'S', 'season': 1, 'episode': 2, 'title': 'Example Film', 'ids': {}}
        self.assertEqual(self.search(kind='movie', providers=['tmdb'])['kind'], 'movie')

    # Scenario: the sentence for an ID of the wrong kind reads properly ("A TVDB ID", never "An tvdb ID").
    def test_wrong_kind_id_sentence(self):
        code, _out, err = self.invoke(worker.run_catalog_save, self.job(kind='movie', ids={'tvdb': '1'}))
        self.assertEqual(code, 1)
        self.assertNotIn('An tvdb', err)
        self.assertIn('TVDB ID is not used for this kind of file', err)

    # Scenario: with no file-name details a switch to Episode is refused in plain words, nothing is written.
    def test_switch_without_a_hint_is_refused(self):
        code, _out, err = self.invoke(worker.run_catalog_save, self.job(kind='episode', ids={'tvdb': '5'}))
        self.assertEqual(code, 1)
        self.assertEqual(self.packages, [])


# The Settings, Catalogs ticks apply to the Look Up window too (M-2).
class SettingsTicks(BaseCase):
    # Runs the search with the given Settings ticks in force, then puts the old settings back.
    def searched_with(self, ticks, **more):
        saved = worker.catalog_settings
        worker.catalog_settings = worker.catalog_lookup.parse_settings(ticks)
        self.addCleanup(setattr, worker, 'catalog_settings', saved)
        return self.search(**more)

    # Scenario: only TMDB ticked in Settings. A failure means a title still goes to a service the person turned off.
    def test_unticked_catalogs_are_not_searched_or_offered(self):
        data = self.searched_with({'movie': ['tmdb'], 'episode': ['tmdb']})
        self.assertEqual([row['key'] for row in data['providers']], ['tmdb'])
        self.assertTrue(all('itunes' not in root for root, _, _ in self.router.requests))

    # Scenario: asking for a catalog that Settings turned off still does not search it.
    def test_asking_cannot_override_settings(self):
        data = self.searched_with({'movie': ['tmdb']}, providers=['apple', 'tmdb'])
        self.assertEqual([row['key'] for row in data['providers'] if row['searched']], ['tmdb'])

    # Scenario: Settings never chosen: every catalog is offered as before.
    def test_no_choice_offers_every_catalog(self):
        data = self.searched_with(None)
        self.assertEqual(len(data['providers']), 4)


APPLE = Path(__file__).resolve().parents[1] / 'src' / 'apple'
SESSION = (APPLE / 'LookUpSession.swift').read_text()
WINDOW = (APPLE / 'LookUpWindow.swift').read_text()
JOINCHECK = (APPLE / 'JoinChecking.swift').read_text()


# The window's wiring, read as text because nothing here opens a window (S-2, M-4 and the smaller Look Up items).
class LookUpWiring(unittest.TestCase):
    # Scenario: a new search keeps only the IDs the new kind has a box for.
    def test_a_search_drops_ids_with_no_box(self):
        self.assertIn('LookUpRules.typedIDsAfterSearch(choices.typedIDs, reply: found)', SESSION)

    # Scenario: the file-name question stays reachable in Episode mode (it was hidden unless the kind was Film).
    def test_the_file_name_question_is_not_hidden_in_episode_mode(self):
        self.assertNotIn('reply.kind == "movie" {', WINDOW.split('private func filenameQuestion')[1].split('}')[0])
        self.assertIn('session.choices.useFilenameEpisode == nil', WINDOW)

    # Scenario: the finished-package line is looked for before the stopped flag (M-4).
    def test_the_saved_line_is_looked_for_first(self):
        save = SESSION.split('func save()')[1].split('// MARK: Stopping')[0]
        self.assertIn('result.stopped && EngineCall.answer("MEEDYA_SAVED"', save)

    # Scenario: "Use none" is remembered, so Search Again does not pick the sure entry again.
    def test_use_none_is_remembered(self):
        self.assertIn('choices.declined.insert(provider)', SESSION)
        self.assertIn('!choices.declined.contains(provider)', SESSION)

    # Scenario: Stop is guarded by a lock, because the button and the worker's thread both use it.
    def test_the_stop_hold_has_a_lock(self):
        stop = JOINCHECK.split('final class SeparateStop')[1].split('// MARK:')[0]
        self.assertIn('NSLock()', stop)


if __name__ == '__main__':
    unittest.main()
