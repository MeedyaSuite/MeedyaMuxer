# Checks the quick fixes of the metadata work: audio title wording, the TheTVDB credit, the pre-selected first result
# and the language check accepting a stored three-letter code (D-210, D-211, D-212).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""No network: provider replies are hand-written samples in each catalog's documented shape."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import library_metadata as library
import remux_helper as worker

RESPONSES = Path(__file__).resolve().parent / 'catalog_responses'


class AudioTitleTests(unittest.TestCase):
    def test_layout_words(self):
        for layout, channels, expected in (
                ('mono', 1, 'Mono'), ('stereo', 2, ''), ('5.0', 5, '5.0 Surround'), ('5.0(side)', 5, '5.0 Surround'),
                ('5.1', 6, '5.1 Surround'), ('5.1(side)', 6, '5.1 Surround'), ('7.1', 8, '7.1 Surround'),
                ('7.1(wide)', 8, '7.1 Surround (wide)'), ('7.1(top)', 8, '7.1 Surround (top)'),
                ('quad', 4, 'quad'), (None, 3, '3 channels')):
            with self.subTest(layout=layout):
                self.assertEqual(worker.audio_title_layout({'channel_layout': layout, 'channels': channels}), expected)

    def test_generated_title_has_no_side(self):
        source = {'codec_type': 'audio', 'codec_name': 'eac3', 'channels': 6, 'channel_layout': '5.1(side)',
                  'tags': {'language': 'eng'}, 'disposition': {}}
        title = worker.auto_track_title(source, source, None)
        self.assertEqual(title, 'English · Dolby Digital Plus 5.1 Surround')


class LanguageCheckTests(unittest.TestCase):
    def test_stored_three_letter_codes_are_valid(self):
        for code, name in (('eng', 'English'), ('spa', 'Spanish'), ('fre', 'French'), ('ENG', 'English')):
            with self.subTest(code=code):
                answer = worker.check_language_tag(code)
                self.assertTrue(answer['valid'], answer)
                self.assertEqual(answer['name'], name)
        self.assertTrue(worker.check_language_tag('und')['valid'])

    def test_checker_and_saver_agree(self):
        for text in ('eng', 'fre', 'en-GB', 'zh-Hant-TW', 'xx-bad-tag', 'english', ''):
            try:
                worker.editor_language(text)
                saves = True
            except ValueError:
                saves = False
            with self.subTest(text=text):
                self.assertEqual(worker.check_language_tag(text)['valid'], saves)


class TvdbCreditTests(unittest.TestCase):
    def sample(self):
        return json.loads((RESPONSES / 'tvdb_search_law_and_order_svu.json').read_text())

    def test_only_real_results_and_one_caption(self):
        with patch.object(library, 'catalog_json', return_value=self.sample()):
            series = library.tvdb_series('token', 'Law & Order: Special Victims Unit')
        self.assertEqual([row['tvdb_id'] for row in series], ['75692', '76111'])
        rows = [row['name'] for row in series]
        with (patch.object(worker, 'choose_catalog_result', return_value=0) as choose,
              patch.object(worker, 'run') as run):
            self.assertEqual(worker.choose_tvdb_result('Choose the show.', rows), 0)
        run.assert_not_called()
        self.assertEqual(choose.call_args.args[1], rows)
        self.assertEqual(choose.call_args.args[0].count('Metadata provided by TheTVDB'), 1)
        self.assertIn('https://thetvdb.com', choose.call_args.args[0])

    def test_record_credit_and_attribution_link(self):
        record = {'ids': {}}
        with patch.object(worker, 'progress'):
            worker.apply_tvdb_match(record, {'name': 'Example', 'tvdb_id': '1'}, {'name': 'Episode', 'id': 2})
        self.assertEqual(record['attributions']['tvdb']['url'], 'https://thetvdb.com/')
        self.assertEqual(record['sources']['tvdb'], 'https://thetvdb.com/dereferrer/episode/2')

    def test_metadata_tab_credit_flag(self):
        swift = (Path(__file__).resolve().parents[1] / 'src' / 'MacRemuxHelperApp.swift').read_text()
        self.assertIn('Link("Metadata provided by TheTVDB"', swift)
        self.assertIn('document.tvdbCredit == true', swift)


class PreselectTests(unittest.TestCase):
    def test_script_selects_first_row(self):
        with patch.object(worker, 'dialog', return_value='1. Only') as dialog:
            self.assertEqual(worker.choose_catalog_result('Pick', ['Only']), 0)
        self.assertIn('default items {item 3 of argv}', dialog.call_args.args[0])
        self.assertEqual(dialog.call_args.args[3], '1. Only')


if __name__ == '__main__':
    unittest.main()
