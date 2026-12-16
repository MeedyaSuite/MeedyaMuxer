# Season 0 (specials, sometimes a pilot) is offered as a possible match, never a sure one (D-304).
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'src' / 'engine'))
import catalog_lookup as cl  # noqa: E402


def candidate(season, episode, show='Home and Away'):
    return {'provider': 'tvdb', 'id': '1', 'names': [show], 'year': '1988', 'season': season, 'episode': episode,
            'title': 'Pilot', 'series': '77', 'raw': None}


class SeasonZero(unittest.TestCase):
    WANTED = {'show': 'Home and Away', 'season': 1, 'episode': 0, 'title': None, 'year': None}

    def level(self, wanted, cand):
        return cl.rank_candidates('episode', wanted, [cand])[0][1]

    def test_season_zero_same_number_is_possible(self):
        self.assertEqual(self.level(self.WANTED, candidate(0, 0)), cl.POSSIBLE)

    def test_exact_numbers_still_sure(self):
        self.assertEqual(self.level(self.WANTED, candidate(1, 0)), cl.SURE)

    def test_other_season_or_number_still_ruled_out(self):
        self.assertEqual(self.level(self.WANTED, candidate(2, 0)), cl.NO)
        self.assertEqual(self.level(self.WANTED, candidate(0, 3)), cl.NO)

    def test_different_show_ruled_out(self):
        self.assertEqual(self.level(self.WANTED, candidate(0, 0, show='Neighbours')), cl.NO)


if __name__ == '__main__':
    unittest.main()
