# Typed TheTVDB links and Apple TV id lookups (build 80).
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'src' / 'engine'))
import library_metadata as lm  # noqa: E402
import remux_helper as rh  # noqa: E402

LINK = 'https://thetvdb.com/series/home-and-away/episodes/5252671'


class TvdbLink(unittest.TestCase):
    def test_plain_link_and_number(self):
        self.assertEqual(lm.tvdb_link_episode_id(LINK), 5252671)
        self.assertEqual(lm.tvdb_link_episode_id('5252671'), 5252671)
        self.assertEqual(lm.tvdb_link_episode_id('https://thetvdb.com/dereferrer/episode/5252671'), 5252671)

    def test_doubled_paste_uses_last_copy(self):
        self.assertEqual(lm.tvdb_link_episode_id(LINK.rsplit('/', 1)[0] + '/' + LINK), 5252671)

    def test_other_text_is_none(self):
        for text in ('Home and Away', 'https://example.com/episodes/5', 'https://thetvdb.com/series/home-and-away', ''):
            self.assertIsNone(lm.tvdb_link_episode_id(text))

    def test_episode_by_id_builds_row_and_entry(self):
        replies = {'/episodes/5252671/extended': {'data': {'id': 5252671, 'seriesId': 77, 'name': 'Pilot',
                                                            'seasonNumber': 0, 'number': 0}},
                   '/series/77': {'data': {'name': 'Home and Away', 'year': '1988', 'aliases': [{'name': 'H&A'}]}}}
        with mock.patch.object(lm, 'catalog_json', side_effect=lambda base, path, params, token=None: replies[path]):
            row, entry = lm.tvdb_episode_by_id('t', 5252671)
        self.assertEqual((row['tvdb_id'], row['name'], entry['seasonNumber'], entry['number']), ('77', 'Home and Away', 0, 0))

    def test_apple_id_ignores_a_tvdb_link(self):
        providers = rh.episode_providers('Home and Away', 1, 0)
        apple = next(p for p in providers if p.key == 'apple')
        self.assertEqual(apple.find_id(LINK), [])


if __name__ == '__main__':
    unittest.main()
