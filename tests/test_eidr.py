# D-623: EIDR numbers are checked, written to MP4, MKV and .nfo, read back, and looked up in Wikidata.
# Run with: PYTHONPATH=src/engine:src/apple:tests /usr/bin/python3 -B -m unittest test_eidr
# Copyright © 2026 MWBM Partners. All rights reserved.
"""No network is used: the lookup is given a stand-in opener."""
import io
import json
import sys
import tempfile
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


def busy(code=429):
    return urllib.error.HTTPError('https://query.wikidata.org/sparql', code, 'busy', {'Retry-After': '60'}, None)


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
        self.assertEqual(self.slept, [eidr.RETRY_WAIT])
        self.assertIsNone(self.ask(busy(503), busy(503))[0])

    def test_every_failure_is_a_reason_not_an_error(self):
        for answer in (TimeoutError(), OSError('down'), busy(500), b'not json', b'{}', b'x' * (eidr.ANSWER_LIMIT + 1)):
            number, _item, reason = self.ask(answer)
            self.assertIsNone(number)
            self.assertIn('could not be asked', reason)


class FillingTests(unittest.TestCase):
    def fill(self, ids, before=None, typed=None, found=GOOD, on=True, kind='movie'):
        record = {'type': kind, 'title': 'F', 'ids': ids}
        answer = (found, 'Q1', '') if found else (None, None, 'Wikidata has no EIDR for it')
        with mock.patch.dict(worker.catalog_settings, {'wikidata': on}), mock.patch.object(worker, 'catalog_note'), \
                mock.patch.object(worker.eidr, 'lookup', return_value=answer) as asked:
            worker.fill_eidr(record, before or {}, typed)
        return record, asked.called

    def test_a_missing_number_is_filled_and_its_source_noted(self):
        record, asked = self.fill({'imdb': 'tt0111161'})
        self.assertEqual((record['ids']['eidr'], record['sources']['eidr'], asked), (GOOD, 'Q1', True))

    def test_nothing_is_sent_when_off_typed_known_cleared_or_music(self):
        for arguments in (dict(ids={'imdb': 'tt1'}, on=False), dict(ids={'eidr': GOOD}, typed=GOOD),
                          dict(ids={'imdb': 'tt1', 'eidr': GOOD}), dict(ids={'imdb': 'tt1', 'eidr': ''}),
                          dict(ids={'imdb': 'tt1'}, kind='music')):
            self.assertFalse(self.fill(**arguments)[1], arguments)

    def test_a_changed_title_drops_the_old_number(self):
        before = {'imdb': 'tt0000001', 'eidr': GOOD}
        for on, found, expected in ((True, WritingTests.OTHER, WritingTests.OTHER), (True, None, ''), (False, None, '')):
            record, _asked = self.fill({'imdb': 'tt0000002', 'eidr': GOOD}, before, found=found, on=on)
            self.assertEqual(record['ids']['eidr'], expected)

    def test_the_setting_is_only_on_when_the_app_says_so(self):
        self.assertTrue(catalog_lookup.parse_settings({'wikidata': True})['wikidata'])
        self.assertFalse(catalog_lookup.parse_settings(None)['wikidata'])


# Real files: the number is written to a generated MP4 and MKV, read back, and cleared.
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

    def test_mp4(self):
        source, _ = self.source(1)
        target = source.parent / 'The Film.mp4'
        worker.remux(source, target, lambda _: None, sort_tracks=True)
        self.check(target)

    def test_mkv(self):
        source, _ = self.source(1)
        target = source.parent / 'The Film.mkv'
        worker.remux(source, target, lambda _: None, sort_tracks=True)
        tools = worker.matroska_package_tools()
        written = self.check(target, tools)
        names = [simple.findtext('Name') for simple in library.matroska_tags(written, tools[1]).iter('Simple')]
        self.assertEqual([name for name in names if 'EIDR' in name.upper()], ['EIDR'])


if __name__ == '__main__':
    unittest.main()
