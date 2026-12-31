# D-623: EIDR numbers are checked, written to MP4, MKV and .nfo, read back, and looked up in Wikidata.
# Run with: PYTHONPATH=src/engine:src/apple:tests /usr/bin/python3 -B -m unittest test_eidr
# Copyright © 2026 MWBM Partners. All rights reserved.
"""No network is used: the lookup is given a stand-in opener."""
import copy
import io
import json
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.parse
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
import eidr
import library_metadata as library
import catalog_lookup
import music_catalog
import meedyameta_fields
import picture_fixtures as pf
import test_container_faults as base
import remux_helper as worker

# A real, valid number (Wikidata, for a well-known film's record) and a second one made with the same rule.
GOOD = '10.5240/7791-8534-2C23-9030-8610-5'


class FormatTests(unittest.TestCase):
    def test_a_valid_number_is_kept(self):
        self.assertEqual(eidr.normalise(GOOD), GOOD)

    def test_lower_case_spaces_and_a_doi_link_are_accepted(self):
        for typed in (GOOD.lower(), f'  {GOOD} ', 'https://doi.org/' + GOOD, 'http://dx.doi.org/' + GOOD.lower()):
            self.assertEqual(eidr.normalise(typed), GOOD)

    def test_a_wrong_check_character_prefix_or_shape_is_refused(self):
        for typed in (GOOD[:-1] + '6', GOOD.replace('10.5240', '10.5239'), GOOD[:-2], GOOD + ',', 'urn:eidr:' + GOOD, '', None, 5):
            self.assertIsNone(eidr.normalise(typed))

# What MP4 tags the writer would hold for a record, given the file's current items.
def mp4_tags(current, ids):
    record = {'type': 'movie', 'title': 'F', 'ids': ids}
    return library.packaged_items(current, record, {'quality': next(iter(library.QUALITY_CODES))})


def freeform_values(items, name):
    found = []
    for key, payload in items:
        if key == b'----':
            parts = list(library.atoms(payload))
            if dict(parts).get(b'name') == bytes(4) + name.encode():
                found += [value[8:].decode() for kind, value in parts if kind == b'data']
    return found


class WritingTests(unittest.TestCase):
    OTHER = '10.5240/EA73-79D7-1B2B-B378-3A73-' + eidr.check_character('EA7379D71B2BB3783A73')

    def test_mp4_writes_keeps_changes_and_clears(self):
        written = mp4_tags([], {'eidr': GOOD})
        self.assertEqual(freeform_values(written, 'EIDRId'), [GOOD])
        self.assertEqual(freeform_values(mp4_tags(written, {}), 'EIDRId'), [GOOD])
        changed = mp4_tags(written, {'eidr': self.OTHER})
        self.assertEqual(freeform_values(changed, 'EIDRId'), [self.OTHER])
        self.assertEqual(freeform_values(changed, 'EIDRFormerIds'), [GOOD])
        cleared = mp4_tags(written, {'eidr': ''})
        self.assertEqual(freeform_values(cleared, 'EIDRId'), [])
        self.assertEqual(freeform_values(cleared, 'EIDRFormerIds'), [])

    def test_nfo_has_it_and_it_is_never_the_default(self):
        data = library.nfo({'type': 'movie', 'title': 'F', 'ids': {'eidr': GOOD}}).decode()
        self.assertIn(f'<uniqueid type="eidr" default="false">{GOOD}</uniqueid>', data)
        self.assertNotIn('eidr', library.nfo({'type': 'movie', 'title': 'F', 'ids': {'eidr': ''}}).decode())

    def test_the_editor_field_checks_and_tidies_the_value(self):
        item = meedyameta_fields.BY_ID['EIDRId']
        self.assertEqual(meedyameta_fields.clean(item, 'https://doi.org/' + GOOD.lower()), GOOD)
        self.assertEqual(meedyameta_fields.clean(item, ''), '')
        with self.assertRaises(ValueError):
            meedyameta_fields.clean(item, GOOD[:-1] + '6')

    def test_matroska_has_one_name_for_it(self):
        self.assertEqual(meedyameta_fields._spellings(meedyameta_fields.BY_ID['EIDRId'], {}, True), [])

def row(item='Q1', number=GOOD, episode='false', series='false', season='false'):
    values = {'item': item, 'episode': episode, 'series': series, 'season': season}
    if number:
        values['eidr'] = number
    return {key: {'value': value} for key, value in values.items()}


# An opener that answers each call with the next thing in the list, and remembers the requests.
class Opener:
    def __init__(self, *answers):
        self.answers, self.requests = list(answers), []

    def open(self, request, timeout):
        self.requests.append((request, timeout))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return io.BytesIO(answer if isinstance(answer, bytes) else json.dumps({'results': {'bindings': answer}}).encode())


def busy(code=429, wait='2'):
    headers = {'Retry-After': wait} if wait else {}
    return urllib.error.HTTPError('https://query.wikidata.org/sparql', code, 'busy', headers, None)


class QueryTests(unittest.TestCase):
    def test_a_film_and_an_episode_use_their_own_properties(self):
        film = eidr.build_query('movie', {'imdb': 'tt0111161', 'tmdb': '278', 'apple_tv': 'umc.cmc.abc123'})
        for part in ('wdt:P345 "tt0111161"', 'wdt:P4947 "278"', 'wdt:P9586 "umc.cmc.abc123"', 'wdt:P2704'):
            self.assertIn(part, film)
        episode = eidr.build_query('episode', {'tmdb': '62085', 'tvdb': '349232', 'apple': '1'})
        for part in ('wdt:P12559 "62085"', 'wdt:P7043 "349232"'):
            self.assertIn(part, episode)
        self.assertNotIn('P6398', episode)

    def test_an_id_that_is_not_its_shape_never_enters_the_query(self):
        self.assertIsNone(eidr.build_query('movie', {'imdb': 'tt1" } ?s ?p ?o {', 'tmdb': 'x', 'apple_tv': '"'}))
        self.assertIsNone(eidr.build_query('movie', {}))


class ChoosingTests(unittest.TestCase):
    def test_one_sure_answer_is_taken(self):
        self.assertEqual(eidr.choose('movie', [row(), row()])[:2], (GOOD, 'Q1'))
        self.assertEqual(eidr.choose('episode', [row(episode='true')])[0], GOOD)

    def test_any_doubt_takes_nothing(self):
        for kind, rows in (('episode', [row(series='true')]), ('movie', [row(episode='true')]), ('movie', [row(season='true')]),
                           ('movie', [row('Q1'), row('Q2')]), ('movie', [row(), row(number=WritingTests.OTHER)]),
                           ('movie', [row(number=None)]), ('movie', [row(number=GOOD + ',')]), ('movie', [])):
            number, _item, reason = eidr.choose(kind, rows)
            self.assertIsNone(number, rows)
            self.assertTrue(reason)


class LookupTests(unittest.TestCase):
    def ask(self, *answers):
        self.opener, self.slept = Opener(*answers), []
        with tempfile.TemporaryDirectory() as folder:
            limiter = music_catalog.RequestLimiter(Path(folder, 'lock'), interval=0)
            return eidr.lookup('movie', {'imdb': 'tt0111161'}, self.opener, limiter, self.slept.append)

    def test_the_request_names_the_app_and_sends_only_the_id(self):
        self.assertEqual(self.ask([row()])[0], GOOD)
        request, timeout = self.opener.requests[0]
        self.assertEqual(timeout, eidr.TIMEOUT)
        self.assertTrue(request.get_header('User-agent').startswith('MeedyaMuxer/'))
        self.assertEqual(request.get_header('Accept'), 'application/sparql-results+json')
        self.assertEqual(list(urllib.parse.parse_qs(urllib.parse.urlsplit(request.full_url).query)), ['query'])

    def test_a_busy_answer_is_tried_once_more_after_a_short_wait(self):
        self.assertEqual(self.ask(busy(), [row()])[0], GOOD)
        self.assertEqual(self.slept, [2])
        self.assertEqual(self.ask(busy(wait=''), [row()])[0], GOOD)
        self.assertEqual(self.slept, [eidr.RETRY_WAIT])
        self.assertIsNone(self.ask(busy(503), busy(503))[0])

    def test_a_long_wait_stops_the_questions_for_the_rest_of_the_batch(self):
        with tempfile.TemporaryDirectory() as folder:
            limiter = music_catalog.RequestLimiter(Path(folder, 'lock'), interval=0)
            opener, slept = Opener(busy(wait='600'), [row()]), []
            for _job in (1, 2):
                number, _item, reason = eidr.lookup('movie', {'imdb': 'tt0111161'}, opener, limiter, slept.append)
                self.assertIsNone(number)
                self.assertTrue(reason)
            self.assertEqual((len(opener.requests), slept), (1, []))

    def test_every_failure_is_a_reason_not_an_error(self):
        for answer in (TimeoutError(), OSError('down'), busy(500), b'not json', b'{}', b'x' * (eidr.ANSWER_LIMIT + 1)):
            number, _item, reason = self.ask(answer)
            self.assertIsNone(number)
            self.assertIn('could not be asked', reason)


OLD = '10.5240/31CA-F962-3A40-18BD-BFA5-7'


class FillingTests(unittest.TestCase):
    def setUp(self):
        self.notes, self.asked = [], []

    # A record read from a file, then what a lookup or the person writes into its IDs, then fill_eidr.
    def fill(self, file_ids, written=(), popped=(), typed=None, found=GOOD, on=True, kind='movie', meant=None,
             change='replace', answer_ask=None):
        record = {'type': kind, 'title': 'F', 'ids': dict(file_ids)}
        if meant is not None:
            record['eidr_for'] = [file_ids['eidr'], meant]
        before = dict(record['ids'])
        worker.track_ids(record)
        for key in popped:
            record['ids'].pop(key)
        for key, value in dict(written).items():
            record.setdefault('ids', {})[key] = value
        answer = (found, 'Q1', '') if found else (None, None, 'Wikidata has no EIDR for it')

        def lookup(asked_kind, ids, opener):
            self.asked.append(dict(ids))
            return answer if eidr.build_query(asked_kind, ids) else (None, None, 'there is no ID to search with')

        with mock.patch.dict(worker.catalog_settings, {'wikidata': on, 'eidr_change': change}), \
                mock.patch.object(worker, 'catalog_note', self.notes.append), mock.patch.object(worker, 'progress', self.notes.append), \
                mock.patch.object(worker, 'ask_eidr', return_value=answer_ask) as self.question, \
                mock.patch.object(worker.eidr, 'lookup', lookup):
            worker.fill_eidr(record, before, typed)
        return record

    def test_a_missing_number_is_filled_and_its_source_noted(self):
        record = self.fill({}, {'imdb': 'tt0111161'})
        self.assertEqual((record['ids']['eidr'], record['sources']['eidr']), (GOOD, 'Q1'))

    def test_only_numbers_this_lookup_or_the_person_set_are_sent(self):
        self.fill({'imdb': 'tt0000001', 'tvdb': '5'}, {'tvdb': '7'}, kind='episode')
        self.assertEqual(self.asked, [{'tvdb': '7'}])
        self.asked.clear()
        # A number the provider only offered as a fallback, differing from the file's, is not confirmed.
        record = {'type': 'movie', 'ids': {'imdb': 'tt0000001'}}
        worker.track_ids(record)
        record['ids'].setdefault('imdb', 'tt0000002')
        self.assertEqual(record['ids'].written, set())
        record['ids'].setdefault('imdb', 'tt0000001')
        self.assertEqual(record['ids'].written, {'imdb'})

    def test_a_restored_copy_keeps_the_record_of_what_was_set(self):
        record = {'type': 'movie', 'ids': {'imdb': 'tt0000001'}}
        worker.track_ids(record)
        record['ids']['tmdb'] = '3'
        self.assertEqual(copy.deepcopy(record)['ids'].written, {'tmdb'})

    def test_nothing_set_or_confirmed_sends_nothing(self):
        record = self.fill({'imdb': 'tt0000001'})
        self.assertNotIn('eidr', record['ids'])
        self.assertFalse(any(eidr.build_query('movie', ids) for ids in self.asked))

    def test_nothing_is_sent_when_off_typed_known_cleared_or_music(self):
        for arguments in (dict(file_ids={}, written={'imdb': 'tt0000001'}, on=False),
                          dict(file_ids={'eidr': GOOD}, typed=GOOD), dict(file_ids={'eidr': GOOD}, written={'imdb': 'tt0000001'}),
                          dict(file_ids={'eidr': ''}, written={'imdb': 'tt0000001'}),
                          dict(file_ids={}, written={'imdb': 'tt0000001'}, kind='music')):
            self.fill(**arguments)
        self.assertEqual(self.asked, [])

    def test_the_same_film_keeps_its_number(self):
        file_ids = {'imdb': 'tt0000001', 'apple': '1', 'eidr': OLD}
        for arguments in (dict(written={'apple': '2'}), dict(written={'apple_tv': 'umc.cmc.x'}), dict(popped=('imdb',)),
                          dict(written={'tmdb': '9'}), dict(written={'imdb': 'tt0000001'})):
            record = self.fill(file_ids, **arguments)
            self.assertEqual(record['ids']['eidr'], OLD, arguments)
            self.assertNotIn('eidr_dropped', record)

    def test_a_typed_number_is_never_dropped(self):
        record = self.fill({'imdb': 'tt0000001', 'eidr': OLD}, {'imdb': 'tt0000002', 'eidr': GOOD}, typed=GOOD)
        self.assertEqual(record['ids']['eidr'], GOOD)

    # A lookup that matches the file to another film: its IMDb number changes.
    def retitled(self, **named):
        return self.fill({'imdb': 'tt0000001', 'eidr': OLD}, {'imdb': 'tt0000002'}, **named)

    def warned(self):
        return [note for note in self.notes if note.startswith('Metadata warning: EIDR') and OLD in note]

    def test_every_setting_when_a_new_number_is_found(self):
        for change, answer in (('replace', None), ('remove', None), ('ask', True)):
            record = self.retitled(change=change, answer_ask=answer)
            self.assertEqual((record['ids']['eidr'], record['eidr_dropped'], record['eidr_for']), (GOOD, OLD, [GOOD, 'movie']), change)
        record = self.retitled(change='ask', answer_ask=False)
        self.assertEqual((record['ids']['eidr'], record['eidr_for']), (OLD, [OLD, 'movie']))
        self.assertNotIn('eidr_dropped', record)
        # Cannot ask: the old one stays, both numbers are named, and a later lookup asks again.
        self.notes.clear()
        record = self.retitled(change='ask', answer_ask=None)
        self.assertEqual((record['ids']['eidr'], record['eidr_for']), (OLD, [OLD, 'other']))
        self.assertTrue(any(GOOD in note for note in self.warned()), self.notes)

    def test_keep_asks_nothing_and_warns(self):
        record = self.retitled(change='keep')
        self.assertEqual((record['ids']['eidr'], record['eidr_for']), (OLD, [OLD, 'other']))
        self.assertEqual(self.asked, [])
        self.assertTrue(self.warned())

    def test_every_setting_when_nothing_is_found(self):
        for change in ('replace', 'ask', 'remove'):
            for on, found in ((True, None), (False, None)):
                self.notes.clear()
                record = self.retitled(change=change, found=found, on=on)
                if change == 'remove':
                    self.assertNotIn('eidr', record['ids'])
                    self.assertEqual(record['eidr_dropped'], OLD)
                    self.assertTrue(any(OLD in note for note in self.notes), self.notes)
                else:
                    self.assertEqual((record['ids']['eidr'], record['eidr_for']), (OLD, [OLD, 'other']), change)
                    self.assertNotIn('eidr_dropped', record)
                    self.assertTrue(self.warned())
                self.question.assert_not_called()

    def test_the_same_number_found_again_drops_nothing(self):
        record = self.retitled(found=OLD)
        self.assertEqual((record['ids']['eidr'], record['eidr_for']), (OLD, [OLD, 'movie']))
        self.assertNotIn('eidr_dropped', record)

    def test_a_number_kept_once_is_looked_up_again_with_the_same_ids(self):
        record = self.fill({'imdb': 'tt0000002', 'eidr': OLD}, {'imdb': 'tt0000002'}, meant='other')
        self.assertEqual((record['ids']['eidr'], record['eidr_dropped']), (GOOD, OLD))

    def test_another_kind_of_title_is_a_change_and_not_known_is_not(self):
        record = self.fill({'eidr': OLD}, {'tvdb': '7'}, kind='episode', meant='movie')
        self.assertEqual((record['ids']['eidr'], record['eidr_dropped']), (GOOD, OLD))
        for change in ('replace', 'keep', 'remove', 'ask'):
            record = self.fill({'eidr': OLD}, {'tvdb': '7'}, kind='episode', meant='', change=change)
            self.assertEqual(record['ids']['eidr'], OLD, change)

    def test_nothing_confirmed_keeps_it_and_warns_for_another_kind(self):
        record = self.fill({'eidr': OLD}, kind='episode', meant='movie', change='remove')
        self.assertEqual(record['ids']['eidr'], OLD)
        self.assertEqual(self.asked, [])
        self.assertTrue(self.warned())

    def test_typed_wins_under_every_setting(self):
        for change in ('replace', 'keep', 'remove', 'ask'):
            record = self.fill({'imdb': 'tt0000001', 'eidr': OLD}, {'imdb': 'tt0000002', 'eidr': GOOD}, typed=GOOD, change=change)
            self.assertEqual((record['ids']['eidr'], record['eidr_for']), (GOOD, [GOOD, 'movie']), change)

    def test_what_to_do_on_a_change_is_read_from_the_settings(self):
        self.assertEqual(catalog_lookup.parse_settings(None)['eidr_change'], 'replace')
        self.assertEqual(catalog_lookup.parse_settings({'eidrChange': 'nonsense'})['eidr_change'], 'replace')
        self.assertEqual(catalog_lookup.parse_settings({'eidrChange': 'ask'})['eidr_change'], 'ask')

    def test_the_question_is_only_put_when_someone_can_answer(self):
        asked = []

        def dialog(script, *values):
            asked.append(values[0])
            return replies.pop(0)

        replies = ['Use the New Number', 'Keep the Old Number', None]
        with mock.patch.object(worker, 'dialog', dialog), mock.patch.object(worker, 'dialogs_allowed', return_value=True):
            self.assertEqual([worker.ask_eidr(OLD, GOOD) for _ in range(3)], [True, False, False])
            self.assertIn(OLD, asked[0])
            self.assertIn(GOOD, asked[0])
            with mock.patch.object(worker, 'QUEUE_RUN', True):
                self.assertIsNone(worker.ask_eidr(OLD, GOOD))
        with mock.patch.object(worker, 'dialog', side_effect=AssertionError), \
                mock.patch.object(worker, 'dialogs_allowed', return_value=False):
            self.assertIsNone(worker.ask_eidr(OLD, GOOD))
        with mock.patch.object(worker, 'dialog', side_effect=RuntimeError('x')), \
                mock.patch.object(worker, 'dialogs_allowed', return_value=True):
            self.assertIsNone(worker.ask_eidr(OLD, GOOD))

    def test_the_setting_is_only_on_when_the_app_says_so(self):
        self.assertTrue(catalog_lookup.parse_settings({'wikidata': True})['wikidata'])
        self.assertFalse(catalog_lookup.parse_settings(None)['wikidata'])

    # A film's file saved as an episode: the change is seen by both lookup routes, with no kind handed to them (D-628).
    def test_a_films_number_on_an_episode_is_replaced_by_both_lookup_routes(self):
        def resolve(kind, wanted, providers, uncertain, ask, note, record):
            record['ids']['tvdb'] = '7'
            return mock.Mock(applied=[('tvdb', {'id': '7'})], skip_all=False, held=None, skipped=None)

        def provider(record, **_named):
            record['ids']['tvdb'] = '7'
            return True

        for mode in ('automatic', 'ask'):
            record = {'type': 'episode', 'title': 'F', 'show': 'S', 'season': 1, 'episode': 2, 'ids': {'eidr': OLD},
                      'eidr_for': [OLD, 'movie']}
            with mock.patch.dict(worker.catalog_settings, {'wikidata': True, 'mode': mode, 'eidr_change': 'replace'}), \
                    mock.patch.object(worker.catalog_lookup, 'resolve', resolve), \
                    mock.patch.object(worker, 'lookup_library_metadata', provider), \
                    mock.patch.object(worker, 'ticked_providers', return_value=[]), \
                    mock.patch.object(worker, 'episode_providers', return_value=[]), \
                    mock.patch.object(worker.eidr, 'lookup', return_value=(GOOD, 'Q1', '')):
                worker.lookup_for_job(record, Path('S S01E02.mp4'), None, None, False)
            self.assertEqual((record['ids']['eidr'], record['eidr_dropped']), (GOOD, OLD), mode)

    def test_skip_in_ask_mode_sends_nothing(self):
        record = {'type': 'movie', 'title': 'F', 'ids': {'imdb': 'tt0000001'}}
        with mock.patch.dict(worker.catalog_settings, {'wikidata': True, 'mode': 'ask'}), \
                mock.patch.object(worker, 'lookup_library_metadata', return_value=None), \
                mock.patch.object(worker.eidr, 'lookup', return_value=(None, None, 'x')) as asked:
            worker.lookup_for_job(record, Path('F.mp4'), None, None, False)
        for call in asked.call_args_list:
            self.assertIsNone(eidr.build_query(call[0][0], call[0][1]))

    def test_an_unchanged_typed_box_in_the_old_dialog_confirms_nothing(self):
        record = {'type': 'movie', 'ids': {'imdb': 'tt0000001'}}
        worker.track_ids(record)
        with mock.patch.object(worker, 'dialog', return_value='tt0000001'):
            worker.enter_catalog_id(record, 'imdb', 'tt[0-9]+')
        self.assertEqual(record['ids'].written, set())


# What a file says its number belongs to, noted as the file is read (D-628).
class BelongingTests(unittest.TestCase):
    def note(self, kind, stored=None, film=False, held=None):
        record = {'type': kind, 'ids': {'eidr': GOOD}}
        if held:
            record['eidr_for'] = held
        library.note_eidr_for(record, stored, film)
        return record.get('eidr_for')

    def test_only_what_the_file_states_counts(self):
        self.assertEqual(self.note('movie'), [GOOD, ''])
        self.assertEqual(self.note('movie', film=True), [GOOD, 'movie'])
        self.assertEqual(self.note('episode'), [GOOD, 'episode'])
        # This app's own stored record may hold a guess, so it is not proof of a film.
        self.assertEqual(self.note('movie', stored={'type': 'movie'}, film=True), [GOOD, ''])
        self.assertEqual(self.note('episode', stored={'type': 'episode'}, held=[GOOD, 'movie']), [GOOD, 'movie'])
        self.assertEqual(self.note('movie', stored={'type': 'movie'}, held=[OLD, 'episode']), [GOOD, ''])
        record = {'type': 'movie', 'ids': {}, 'eidr_for': [GOOD, 'movie']}
        library.note_eidr_for(record, None, True)
        self.assertNotIn('eidr_for', record)


class LongWaitTests(unittest.TestCase):
    def test_any_wait_header_pauses_for_a_day_at_most_without_an_error(self):
        for wait in ('1' + '0' * 400, '9' * 5000, 'Wed, 21 Oct 2026 07:28:00 GMT', '\u00b2'):
            with tempfile.TemporaryDirectory() as folder:
                limiter = music_catalog.RequestLimiter(Path(folder, 'lock'), interval=0)
                number, _item, reason = eidr.lookup('movie', {'imdb': 'tt0111161'}, Opener(busy(wait=wait)), limiter, lambda _: None)
                self.assertIsNone(number)
                left = float(Path(folder, 'lock').with_suffix('.wait').read_text()) - time.time()
                self.assertTrue(0 < left <= eidr.PAUSE_LIMIT + 1, (wait[:20], left))

    def test_an_impossible_saved_wait_is_ignored(self):
        for saved in ('inf', '1e30', 'nan', 'junk'):
            with tempfile.TemporaryDirectory() as folder:
                limiter = music_catalog.RequestLimiter(Path(folder, 'lock'), interval=0)
                Path(folder, 'lock').with_suffix('.wait').write_text(saved)
                self.assertEqual(eidr.lookup('movie', {'imdb': 'tt0111161'}, Opener([row()]), limiter, lambda _: None)[0], GOOD, saved)


class DroppedWritingTests(unittest.TestCase):
    def test_mp4_removes_it_and_keeps_it_as_former(self):
        written = mp4_tags([], {'eidr': OLD})
        record = {'type': 'movie', 'title': 'F', 'ids': {}, 'eidr_dropped': OLD}
        items = library.packaged_items(written, record, {'quality': next(iter(library.QUALITY_CODES))})
        self.assertEqual(freeform_values(items, 'EIDRId'), [])
        self.assertEqual(freeform_values(items, 'EIDRFormerIds'), [OLD])


# Real files: the number is written to a generated MP4 and MKV, read back, and cleared.
class QueueFlagTests(unittest.TestCase):
    # The real entry point must set the module's flag, or a queued job could open a dialog and wait on it (D-628).
    def test_batch_sets_the_flag_the_ask_step_reads(self):
        seen = []
        with mock.patch.object(worker.sys, 'argv', ['worker', '--batch', '--leftovers']), \
                mock.patch.object(worker.leftovers, 'at_start', lambda _: seen.append(worker.QUEUE_RUN)), \
                mock.patch.object(worker, 'QUEUE_RUN', False):
            worker.dispatch()
        self.assertEqual(seen, [True])


class RoundTripTests(base.GeneratedFileTests):
    source = base.CoverPackageTests.source

    @classmethod
    def setUpClass(cls):
        pf.helper()

    def saved(self, source, ids, name, tools=None):
        record = library.from_embedded(source, worker.probe, tools[1] if tools else None)
        record.update(type='movie', title='The Film')
        record.setdefault('ids', {}).update(ids)
        folder = source.parent / name
        library.package(source, folder, record, worker.probe, None, matroska_tools=tools, flat=True)
        return next(path for path in folder.iterdir() if path.suffix == source.suffix)

    def read(self, path, tools=None):
        return library.from_embedded(path, worker.probe, tools[1] if tools else None)['ids'].get('eidr', '')

    def check(self, source, tools=None):
        written = self.saved(source, {'eidr': GOOD}, 'one', tools)
        self.assertEqual(self.read(written, tools), GOOD)
        self.assertIn(GOOD, (written.parent / (written.stem + '.nfo')).read_text())
        changed = self.saved(written, {'eidr': WritingTests.OTHER}, 'two', tools)
        self.assertEqual(self.read(changed, tools), WritingTests.OTHER)
        cleared = self.saved(changed, {'eidr': ''}, 'three', tools)
        self.assertEqual(self.read(cleared, tools), '')
        return written

    def test_a_valid_lower_case_number_already_there_is_tidied_and_not_called_former(self):
        source, _ = self.source(1)
        target = source.parent / 'Low.mp4'
        worker.remux(source, target, lambda _: None, sort_tracks=True)
        target = self.saved(target, {'eidr': GOOD.lower()}, 'low')
        self.assertEqual(library.read_apple_tags(target).get('MeedyaMeta:EIDRId'), GOOD.lower())
        self.assertEqual(self.read(target), GOOD)
        written = self.saved(target, {}, 'tidy')
        self.assertEqual(library.read_apple_tags(written).get('MeedyaMeta:EIDRId'), GOOD)
        self.assertNotIn('MeedyaMeta:EIDRFormerIds', library.read_apple_tags(written))

    def test_mp4(self):
        source, _ = self.source(1)
        target = source.parent / 'The Film.mp4'
        worker.remux(source, target, lambda _: None, sort_tracks=True)
        self.check(target)

    # A file with no type tag, saved in the Metadata tab, still does not claim to be a film.
    def test_a_guessed_film_is_not_proof_after_a_save(self):
        source, _ = self.source(1)
        target = source.parent / 'Plain.mp4'
        worker.remux(source, target, lambda _: None, sort_tracks=True)
        record = library.from_embedded(target, worker.probe, None)
        record.setdefault('ids', {})['eidr'] = GOOD
        folder = target.parent / 'plain-saved'
        library.package(target, folder, record, worker.probe, None, flat=True)
        again = library.from_embedded(next(folder.glob('*.mp4')), worker.probe, None)
        self.assertEqual(again['eidr_for'], [GOOD, ''])
        # A stated film stays known as one, even when saved as an episode with no match.
        stated = self.saved(target, {'eidr': GOOD}, 'stated')
        record = library.from_embedded(stated, worker.probe, None)
        record.update(eidr_for=[GOOD, 'movie'], type='episode', show='S', season=1, episode=2)
        folder = target.parent / 'held'
        library.package(stated, folder, record, worker.probe, None, flat=True)
        self.assertEqual(library.from_embedded(next(folder.glob('*.mp4')), worker.probe, None)['eidr_for'], [GOOD, 'movie'])

    def test_mkv(self):
        source, _ = self.source(1)
        target = source.parent / 'The Film.mkv'
        worker.remux(source, target, lambda _: None, sort_tracks=True)
        tools = worker.matroska_package_tools()
        written = self.check(target, tools)
        names = [simple.findtext('Name') for simple in library.matroska_tags(written, tools[1]).iter('Simple')]
        self.assertEqual([name for name in names if 'EIDR' in name.upper()], ['EIDR'])
        # A dropped number leaves the EIDR tag and stays as a former one.
        record = library.from_embedded(written, worker.probe, tools[1])
        record.update(type='movie', title='The Film', eidr_dropped=record['ids'].pop('eidr'))
        folder = written.parent / 'dropped'
        library.package(written, folder, record, worker.probe, None, matroska_tools=tools, flat=True)
        held = {simple.findtext('Name').upper(): simple.findtext('String')
                for simple in library.matroska_tags(next(folder.glob('*.mkv')), tools[1]).iter('Simple')}
        self.assertNotIn('EIDR', held)
        self.assertEqual(held.get('MEEDYAMETA:EIDRFORMERIDS'), GOOD)


if __name__ == '__main__':
    unittest.main()
