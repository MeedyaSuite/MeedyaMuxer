# The by-hand Look Up & Tag as data: a read-only search, a detail step, a picture preview and one save with all the answers (D-537, #493, J16).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""No network and no dialogs: the catalog replies are the hand-written samples that test_catalog_auto.py serves. Generated files only."""
# contextlib captures what the worker prints.
import contextlib
# io holds the captured output.
import io
# json reads the lines the worker prints.
import json
# re finds function bodies in the source pin.
import re
# struct and zlib build a tiny PNG.
import struct
import zlib
# sys puts the sibling modules on the path.
import sys
# tempfile makes a folder per test.
import tempfile
# unittest is the test framework.
import unittest
from unittest import mock
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(ROOT / 'tests'))

import remux_helper as worker  # noqa: E402
import test_catalog_auto as auto  # noqa: E402

# The functions of the new path; none may ask a question through a system dialog.
NEW_FUNCTIONS = ('catalog_request', 'catalog_source', 'catalog_read', 'catalog_settle_episode', 'catalog_readiness', 'catalog_wanted',
                 'candidate_picture', 'candidate_row', 'catalog_flac_offer', 'catalog_search_data', 'write_preview',
                 'catalog_picture_data', 'catalog_detail_data', 'run_catalog_read', 'run_catalog_search', 'run_catalog_detail',
                 'run_catalog_picture', 'catalog_local_picture', 'run_catalog_save')
SOURCE = (ROOT / 'src' / 'engine' / 'remux_helper.py').read_text(encoding='utf-8')


# A one-pixel PNG, as bytes.
def tiny_png(width=2, height=2):
    # One chunk: length, type, data, checksum.
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    rows = b''.join(b'\x00' + b'\xff\x00\x00' * width for _ in range(height))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(rows)) + chunk(b'IEND', b''))


# Shared set-up: a generated file named like the sample film, the reading of its tags and the probe replaced.
class Case(auto.Base):
    def setUp(self):
        super().setUp()
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.base = Path(holder.name).resolve()
        self.source = self.base / 'Example Film (2022).mp4'
        self.source.write_bytes(b'not a real film')
        self.folder = self.base / 'out'
        self.folder.mkdir()
        self.record = {'type': 'movie', 'title': 'Example Film', 'ids': {}}
        self.hint = None
        self.flac = None
        self.packages = []
        worker.tmdb_credential = 'token'
        for item in (patch.object(worker, 'probe', return_value={'streams': [], 'format': {}}),
                     patch.object(worker.library, 'from_embedded', side_effect=lambda *a: json.loads(json.dumps(self.record))),
                     patch.object(worker.library, 'episode_from_filename', side_effect=lambda *a: self.hint),
                     patch.object(worker.library, 'local_artwork', return_value={'poster.jpg': b'local'}),
                     patch.object(worker.library, 'movie_layout', return_value={'fast_start': False}),
                     patch.object(worker, 'catalog_flac_offer', side_effect=lambda source: self.flac),
                     patch.object(worker, 'layout_step', return_value=None),
                     patch.object(worker, 'start_run_log', return_value=(self.base / 'log.txt', None)),
                     patch.object(worker, 'close_run_log'),
                     patch.object(worker.library, 'package', side_effect=self.package)):
            item.start()
            self.addCleanup(item.stop)

    # A stand-in packager: records its inputs and makes the folder.
    def package(self, source, output, record, probe, artwork, preview, faststart, transform, **named):
        self.packages.append({'record': record, 'artwork': dict(artwork), 'preview': preview, 'transform': transform})
        Path(output).mkdir()
        return {'quality': 'SD', 'width': 1, 'height': 1}

    # Runs one command function; returns (exit code or None, standard output, standard error).
    def invoke(self, function, text):
        out, err, code = io.StringIO(), io.StringIO(), None
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                function(text)
            except SystemExit as stop:
                code = stop.code
        return code, out.getvalue(), err.getvalue()

    # The payload of the one NAME=TOKEN:json line in the output.
    def payload(self, name, out):
        line = next(line for line in out.splitlines() if line.startswith(name + '='))
        self.assertTrue(line.startswith(f'{name}=TOKEN:'), line)
        return json.loads(line.split(':', 1)[1])

    # A search request for the sample film.
    def search(self, **more):
        code, out, err = self.invoke(worker.run_catalog_search, json.dumps({'source': str(self.source), **more}))
        self.assertIsNone(code, err)
        return self.payload('MEEDYA_CATALOG_SEARCH', out)

    # A save job for the sample film.
    def job(self, **more):
        return json.dumps({'source': str(self.source), 'destination': str(self.folder), **more})


# The search: data in, nothing asked, nothing written.
class SearchIsData(Case):
    # Scenario: a film search returns the TMDB candidate with its label, ids and the whole candidate for the save. A failure
    # means the window would have nothing to choose from.
    def test_candidates_come_back_as_data(self):
        data = self.search()
        self.assertEqual(data['kind'], 'movie')
        tmdb = [row for row in data['candidates'] if row['provider'] == 'tmdb']
        self.assertEqual(len(tmdb), 1)
        self.assertEqual((tmdb[0]['id'], tmdb[0]['year'], tmdb[0]['catalog']), ('28', '2022', 'TMDB'))
        self.assertEqual(tmdb[0]['candidate']['raw']['id'], 28)
        self.assertIn(tmdb[0]['level'], ('sure', 'possible', None))
        self.assertEqual(data['read']['title'], 'Example Film')

    # Scenario: a catalog that needs a key or token that is not set is listed as unavailable with what it needs, and not searched.
    def test_unavailable_catalogs_say_what_they_need(self):
        data = self.search()
        by_key = {row['key']: row for row in data['providers']}
        self.assertTrue(by_key['apple']['available'])
        self.assertEqual((by_key['tvdb']['available'], by_key['tvdb']['needs']), (False, 'key'))
        self.assertEqual((by_key['imdb']['available'], by_key['imdb']['needs']), (False, 'dataset'))
        self.assertFalse(by_key['tvdb']['searched'])

    # Scenario: asking for only some catalogs searches only those. A failure means a ticked-off catalog is still queried.
    def test_only_the_asked_catalogs_are_searched(self):
        self.search(providers=['tmdb'])
        self.assertTrue(all('itunes' not in root for root, _, _ in self.router.requests))

    # Scenario: every question of the old flow is present as data. A failure means a question was lost in the split.
    def test_every_old_question_is_in_the_data(self):
        self.flac = {'track': 2, 'offered': True, 'reason': None, 'tools_ready': True}
        data = self.search()
        for key in ('providers', 'candidates', 'typed_ids', 'local_artwork', 'artwork_roles', 'flac', 'previews_offered',
                    'default_destination', 'package_name', 'filename_episode', 'remember_offer', 'tvdb_credit'):
            self.assertIn(key, data)
        self.assertEqual([item['provider'] for item in data['typed_ids']], ['tmdb', 'imdb', 'eidr'])
        self.assertEqual([item['pattern'] for item in data['typed_ids']], ['[0-9]+', 'tt[0-9]+', worker.eidr.TYPED_PATTERN])
        self.assertEqual([item['role'] for item in data['artwork_roles']], ['poster', 'fanart', 'landscape', 'clearlogo'])
        self.assertEqual(data['local_artwork'], ['poster.jpg'])
        self.assertEqual(data['flac']['track'], 2)
        self.assertTrue(data['previews_offered'])
        self.assertEqual(data['default_destination'], str(self.base))
        self.assertEqual(data['package_name'], 'Example Film (2022) - library package')

    # Scenario: a movie whose file name says episode raises the "use the episode?" question as data; answering it changes the kind.
    def test_filename_episode_question(self):
        self.hint = {'type': 'episode', 'show': 'Some Show', 'season': 1, 'episode': 2, 'title': 'Pilot'}
        asked = self.search()
        self.assertEqual(asked['filename_episode']['show'], 'Some Show')
        self.assertEqual(asked['kind'], 'movie')
        answered = self.search(use_filename_episode=True)
        self.assertEqual(answered['kind'], 'episode')
        self.assertEqual(answered['read']['season'], 1)
        self.assertEqual([item['provider'] for item in answered['typed_ids']], ['tvdb', 'eidr'])
        self.assertEqual(answered['artwork_roles'][-1]['role'], 'season01-poster')

    # Scenario: metadata-only searches do not offer the FLAC or seek-preview questions.
    def test_metadata_only_drops_flac_and_previews(self):
        self.flac = {'track': 1, 'offered': True, 'reason': None, 'tools_ready': True}
        data = self.search(metadata_only=True)
        self.assertIsNone(data['flac'])
        self.assertFalse(data['previews_offered'])

    # Scenario: a search writes nothing, shows no dialog and never touches the packager.
    def test_search_writes_and_asks_nothing(self):
        self.search()
        self.assertEqual(self.dialogs, [])
        self.assertEqual(self.packages, [])
        self.assertEqual(list(self.folder.iterdir()), [])

    # Scenario: a catalog that fails is reported against that catalog and the others still answer.
    def test_a_failing_catalog_does_not_stop_the_others(self):
        with patch.object(worker.library, 'search_apple', side_effect=OSError('offline')):
            data = self.search()
        by_key = {row['key']: row for row in data['providers']}
        self.assertEqual(by_key['apple']['error'], 'OSError')
        self.assertEqual(by_key['tmdb']['count'], 1)

    # Scenario: bad requests and missing files are refused with one failure line.
    def test_bad_requests_are_refused(self):
        for text in ('not json', '[]', '{}', json.dumps({'source': str(self.source), 'extra': 1}),
                     json.dumps({'source': str(self.base / 'missing.mkv')})):
            with self.subTest(text=text):
                code, out, err = self.invoke(worker.run_catalog_search, text)
                self.assertEqual(code, 1)
                self.assertIn(' failed: ', err)

    # Scenario: the message line carries the run token, so a file's own text cannot forge it.
    def test_the_line_carries_the_run_token(self):
        _code, out, _err = self.invoke(worker.run_catalog_search, json.dumps({'source': str(self.source)}))
        self.assertTrue(out.startswith('MEEDYA_CATALOG_SEARCH=TOKEN:{'))


# The detail step.
class DetailStep(Case):
    # Scenario: a chosen TMDB film shows what it would write, without writing anything.
    def test_detail_lists_ids_and_fields(self):
        data = self.search(providers=['tmdb'])
        candidate = next(row['candidate'] for row in data['candidates'] if row['provider'] == 'tmdb')
        code, out, err = self.invoke(worker.run_catalog_detail, json.dumps({'source': str(self.source), 'candidate': candidate}))
        self.assertIsNone(code, err)
        detail = self.payload('MEEDYA_CATALOG_DETAIL', out)
        self.assertEqual(detail['provider'], 'tmdb')
        self.assertEqual(detail['ids'].get('tmdb'), '28')
        self.assertIsInstance(detail['ratings'], list)
        self.assertEqual(self.packages, [])

    # Scenario: a candidate that is not a dictionary of a known catalog is refused.
    def test_unreadable_candidate_is_refused(self):
        code, _out, err = self.invoke(worker.run_catalog_detail, json.dumps({'source': str(self.source), 'candidate': {'provider': 'nope'}}))
        self.assertEqual(code, 1)


# The picture preview.
class PictureStep(Case):
    # Scenario: an address off the allowed image servers is refused before any fetch.
    def test_unsupported_address_is_refused(self):
        with patch.object(worker.library, 'catalog_artwork_full') as fetch:
            code, _out, err = self.invoke(worker.run_catalog_picture, 'https://evil.example/poster.jpg')
        self.assertEqual(code, 1)
        fetch.assert_not_called()

    # Scenario: an allowed picture goes through the full-size fetch and comes back as a small preview file with its facts.
    def test_preview_comes_back_with_facts(self):
        png = tiny_png(8, 4)
        with patch.object(worker.library, 'catalog_artwork_full', return_value=('.png', png, 'Poster: used the small one')) as fetch:
            code, out, err = self.invoke(worker.run_catalog_picture, 'https://image.tmdb.org/t/p/original/x.png')
        self.assertIsNone(code, err)
        fetch.assert_called_once()
        data = self.payload('MEEDYA_CATALOG_PICTURE', out)
        self.addCleanup(lambda: __import__('shutil').rmtree(data['folder'], ignore_errors=True))
        self.assertEqual((data['width'], data['height'], data['type']), (8, 4, 'png'))
        self.assertTrue(Path(data['path']).is_file())
        self.assertEqual(data['note'], 'Poster: used the small one')


# The save: every answer at once.
class SaveStep(Case):
    # A TMDB pick, as the search returned it.
    def pick(self):
        data = self.search(providers=['tmdb'])
        return {'provider': 'tmdb', 'candidate': next(row['candidate'] for row in data['candidates'] if row['provider'] == 'tmdb')}

    # Scenario: a pick, typed ids and a chosen picture are written together into one package folder.
    def test_all_answers_are_applied_in_one_save(self):
        poster = self.base / 'mine.png'
        poster.write_bytes(tiny_png())
        code, out, err = self.invoke(worker.run_catalog_save, self.job(
            picks=[self.pick()], ids={'imdb': 'tt1234567'}, local_artwork={'poster': str(poster)}, previews=True,
            remember_catalogs=True))
        self.assertIsNone(code, err)
        made = self.packages[0]
        self.assertEqual(made['record']['ids']['tmdb'], '28')
        self.assertEqual(made['record']['ids']['imdb'], 'tt1234567')
        self.assertEqual(made['artwork']['poster.png'], poster.read_bytes())
        self.assertNotIn('poster.jpg', made['artwork'])
        self.assertIs(made['preview'], worker.generate_preview)
        self.assertTrue((self.folder / 'Example Film (2022) - library package').is_dir())
        self.assertIn('MEEDYA_SAVED=TOKEN:', out)
        self.assertIn('MEEDYA_REMEMBER_CATALOGS=TOKEN:{"movie": ["tmdb"]}', out)

    # Scenario: a typed EIDR link is stored as the plain number; a wrong check character stops the save (D-623).
    def test_a_typed_eidr_is_tidied_and_checked(self):
        number = '10.5240/7791-8534-2C23-9030-8610-5'
        code, _out, err = self.invoke(worker.run_catalog_save, self.job(ids={'eidr': 'https://doi.org/' + number.lower()}))
        self.assertIsNone(code, err)
        self.assertEqual(self.packages[0]['record']['ids']['eidr'], number)
        code, _out, _err = self.invoke(worker.run_catalog_save, self.job(ids={'eidr': number[:-1] + '6'}))
        self.assertIsNotNone(code)
        self.assertEqual(len(self.packages), 1)

    # Scenario: with no picks the file's own metadata is kept (the old "Skip"), and no preview unless asked.
    def test_an_unreadable_choice_for_an_old_eidr_stops_the_save(self):
        code, _out, err = self.invoke(worker.run_catalog_save, self.job(eidr_change='delete'))
        self.assertNotEqual(code, 0)
        self.assertIn('old EIDR', err)

    def test_the_jobs_choice_for_an_old_eidr_is_passed_on(self):
        with mock.patch.object(worker, 'fill_eidr') as filled:
            self.invoke(worker.run_catalog_save, self.job(eidr_change='keep'))
        self.assertEqual(filled.call_args[0][3], 'keep')

    def test_no_picks_saves_with_the_existing_metadata(self):
        code, _out, err = self.invoke(worker.run_catalog_save, self.job())
        self.assertIsNone(code, err)
        self.assertEqual(self.packages[0]['record']['title'], 'Example Film')
        self.assertIsNone(self.packages[0]['preview'])

    # Scenario: catalog pictures are downloaded only when asked, and only for the chosen roles.
    def test_catalog_pictures_only_when_asked(self):
        def apply_with_art(record, candidate):
            record['catalog_artwork'] = {'poster': 'https://image.tmdb.org/t/p/original/p.jpg', 'fanart': 'https://image.tmdb.org/t/p/original/f.jpg'}
        calls = []
        pick = self.pick()
        with patch.object(worker, 'apply_tmdb_movie', side_effect=apply_with_art), \
                patch.object(worker.library, 'catalog_artwork_full', side_effect=lambda url: calls.append(url) or ('.jpg', b'x' + url.encode(), None)):
            self.invoke(worker.run_catalog_save, self.job(picks=[pick]))
            self.assertEqual(calls, [])
            shutil_folder = self.folder / 'Example Film (2022) - library package'
            shutil_folder.rmdir()
            code, _out, err = self.invoke(worker.run_catalog_save, self.job(picks=[pick], download_catalog_artwork=True, artwork_roles=['poster']))
        self.assertIsNone(code, err)
        self.assertEqual(calls, ['https://image.tmdb.org/t/p/original/p.jpg'])
        self.assertEqual(sorted(self.packages[-1]['artwork']), ['poster.jpg'])

    # Scenario: a typed id that does not match its pattern, a refused picture or a clashing folder stop the save before anything is
    # written. A failure means a bad answer could leave half a package.
    def test_bad_answers_stop_before_anything_is_written(self):
        cases = {'bad tmdb id': {'ids': {'tmdb': '12ab'}}, 'bad imdb id': {'ids': {'imdb': '123'}},
                 'id not for movies': {'ids': {'tvdb': '1'}}, 'missing picture': {'local_artwork': {'poster': str(self.base / 'no.png')}},
                 'fanart png': {'local_artwork': {'fanart': str(self.base / 'f.png')}}, 'unknown key': {'extra': 1},
                 'bad pick': {'picks': [{'provider': 'tmdb', 'candidate': {'provider': 'apple'}}]},
                 'missing folder': {'destination': str(self.base / 'nowhere')}}
        (self.base / 'f.png').write_bytes(tiny_png())
        for name, more in cases.items():
            with self.subTest(name):
                code, _out, err = self.invoke(worker.run_catalog_save, self.job(**more))
                self.assertEqual(code, 1, name)
                self.assertIn(' failed: ', err)
        self.assertEqual(self.packages, [])
        self.assertEqual(list(self.folder.iterdir()), [])

    # Scenario: a package folder that already exists is never replaced.
    def test_existing_package_is_refused(self):
        (self.folder / 'Example Film (2022) - library package').mkdir()
        code, _out, err = self.invoke(worker.run_catalog_save, self.job())
        self.assertEqual(code, 1)
        self.assertEqual(self.packages, [])

    # Scenario: removing the FLAC track is allowed only when the question would have offered it.
    def test_flac_removal_follows_the_offer(self):
        self.flac = {'track': 2, 'offered': False, 'reason': 'There is no matching ALAC track, so the FLAC track is kept.', 'tools_ready': True}
        code, _out, err = self.invoke(worker.run_catalog_save, self.job(remove_flac=True))
        self.assertEqual(code, 1)
        self.assertIn('no matching ALAC', err)
        self.flac = {'track': 2, 'offered': True, 'reason': None, 'tools_ready': True}
        with patch.object(worker, 'probe', return_value={'streams': [{'codec_name': 'flac', 'id': 7, 'index': 1}], 'format': {}}):
            code, _out, err = self.invoke(worker.run_catalog_save, self.job(remove_flac=True))
        self.assertIsNone(code, err)
        self.assertIsNotNone(self.packages[0]['transform'])


# Review round fixes: ids are never lost or carried to the wrong kind (probe cases fail_pick.py and ep_film.py).
class IdsSurviveReview(Case):
    # The first TMDB candidate a film search returns.
    def tmdb_pick(self):
        data = self.search(kind='movie', providers=['tmdb'])
        candidate = [r['candidate'] for r in data['candidates'] if r['provider'] == 'tmdb'][0]
        return [{'provider': 'tmdb', 'candidate': candidate}]

    # The saved record of the one package written.
    def saved_record(self):
        return self.packages[-1]['record']

    # Scenario: TMDB cannot be reached when saving a pick for a different film; the file's own IMDb number is kept.
    def test_imdb_number_is_kept_when_the_tmdb_fetch_fails(self):
        picks = self.tmdb_pick()
        self.record = {'type': 'movie', 'title': 'Old', 'ids': {'tmdb': '999', 'imdb': 'tt999'}}
        with patch.object(worker.library, 'tmdb_movie_details', side_effect=OSError('offline')):
            code, _out, err = self.invoke(worker.run_catalog_save, self.job(kind='movie', picks=picks))
        self.assertIsNone(code, err)
        self.assertEqual(self.saved_record()['ids'].get('imdb'), 'tt999')

    # Scenario: an episode saved as a film carries none of the episode's own numbers, with or without a pick.
    def test_episode_saved_as_film_drops_the_episode_numbers(self):
        full = {'tmdb': '62085', 'tmdb_series': '1396', 'imdb': 'tt0959621', 'imdb_series': 'tt0903747',
                'tvdb': '349232', 'tvdb_series': '81189'}
        for picks_wanted in (False, True):
            with self.subTest(picks=picks_wanted):
                picks = self.tmdb_pick() if picks_wanted else []
                self.record = {'type': 'episode', 'show': 'Some Show', 'season': 1, 'episode': 2, 'title': 'Pilot', 'ids': dict(full)}
                self.packages.clear()
                for old in self.folder.iterdir():
                    import shutil
                    shutil.rmtree(old)
                code, _out, err = self.invoke(worker.run_catalog_save, self.job(kind='movie', picks=picks))
                self.assertIsNone(code, err)
                record = self.saved_record()
                self.assertEqual(record['type'], 'movie')
                for name in ('tvdb', 'imdb_series', 'tmdb_series', 'tvdb_series', 'imdb'):
                    self.assertNotIn(name, record['ids'], name)
                if not picks_wanted:
                    self.assertNotIn('tmdb', record['ids'])

    # Scenario: a number typed for the film is kept when the episode is saved as a film.
    def test_typed_film_numbers_survive_the_kind_change(self):
        self.record = {'type': 'episode', 'show': 'Some Show', 'season': 1, 'episode': 2, 'title': 'Pilot',
                       'ids': {'tmdb': '62085', 'imdb': 'tt0959621'}}
        code, _out, err = self.invoke(worker.run_catalog_save, self.job(kind='movie', ids={'tmdb': '28', 'imdb': 'tt0000028'}))
        self.assertIsNone(code, err)
        self.assertEqual(self.saved_record()['ids'], {'tmdb': '28', 'imdb': 'tt0000028'})


# The new path never asks through a system dialog.
class NoDialogs(unittest.TestCase):
    # Scenario: none of the new functions calls dialog(. A failure means a question went back into a pop-up.
    def test_new_functions_never_call_dialog(self):
        for name in NEW_FUNCTIONS:
            with self.subTest(name):
                match = re.search(rf'^def {name}\(.*?(?=^def |^class |^# [-=]{{10}})', SOURCE, re.S | re.M)
                self.assertIsNotNone(match, name)
                self.assertNotIn('dialog(', match.group(0))
                self.assertNotIn('choose_catalog_result(', match.group(0))

    # Scenario: the four commands are wired and the stoppable ones listed.
    def test_commands_are_wired(self):
        for command in ('--catalog-search', '--catalog-detail', '--catalog-picture', '--catalog-save'):
            self.assertIn(f"['{command}']", SOURCE)
            self.assertIn(command, SOURCE)


if __name__ == '__main__':
    unittest.main()
