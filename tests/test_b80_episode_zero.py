# Episode 0 (a pilot numbered 0) must not stop a library package (build 80).
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'src' / 'engine'))
import library_metadata as lm  # noqa: E402


class EpisodeZero(unittest.TestCase):
    RECORD = {'type': 'episode', 'show': 'Home and Away', 'season': 1, 'episode': 0, 'title': 'Pilot'}

    def test_vsmeta_accepts_episode_zero(self):
        self.assertIsInstance(lm.vsmeta(dict(self.RECORD), {}), bytes)

    def test_vsmeta_still_refuses_negative(self):
        with self.assertRaises(ValueError):
            lm.vsmeta(dict(self.RECORD, episode=-1), {})

    def test_plex_hint_accepts_episode_zero(self):
        self.assertIn('ep: 0: x.mp4', lm.plex_hint(dict(self.RECORD), 'x.mp4'))


if __name__ == '__main__':
    unittest.main()
