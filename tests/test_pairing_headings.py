# Tests that each row of the pairing table carries plain headings (output number, source track, language in full, marks, count, a check sentence),
# using the nine rows of the owner's Lion King join as made-up probe facts (D-562, build 110 step W4).
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html

"""pairing_table keeps its old fields and adds headings that tell the nine rows apart; only the Hebrew sound row needs a check."""
import sys
import unittest
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(ROOT / 'tests'))
import remux_helper as worker
import test_join_per_track as per_track

AC3 = dict(bit_rate='448000')


def subtitle(number, language, frames=None, **disposition):
    """A made-up picture subtitle track."""
    tags = {'language': language}
    if frames:
        tags['NUMBER_OF_FRAMES'] = str(frames)
    return {'index': number, 'codec_type': 'subtitle', 'codec_name': 'dvd_subtitle', 'tags': tags, 'disposition': disposition}


def lion_king():
    """Clip 3 has four sound tracks (English DTS, English, Hebrew, English mono) and five subtitles; clips 1 and 2 have one English sound track."""
    short = lambda: per_track.movie(per_track.track('ac3', 1, 'eng', **AC3))
    long = per_track.movie(per_track.track('dts', 1, 'eng', **per_track.DTS), per_track.track('ac3', 2, 'eng', **AC3),
                           per_track.track('ac3', 3, 'heb', **AC3), per_track.track('ac3', 4, 'eng', layout='mono', channels=1, **AC3),
                           subtitle(5, 'eng', 1420), subtitle(6, 'eng', 380, forced=1), subtitle(7, 'heb'), subtitle(8, 'eng', 22), subtitle(9, 'heb'))
    return [short(), short(), long]


class PairingHeadingTests(unittest.TestCase):
    """pairing_table on the Lion King facts."""

    @classmethod
    def setUpClass(cls):
        cls.movies = lion_king()
        cls.sources = [Path('TB1_t02.mkv'), Path('UB2_t04.mkv'), Path('UB2_t103.mkv')]
        rows = worker.suggest_layout(cls.movies, [Fraction(5000), Fraction(35), Fraction(35)])
        cls.table = worker.pairing_table(cls.sources, cls.movies, rows)['rows']

    def test_there_are_nine_rows_each_with_its_own_numbers(self):
        self.assertEqual(len(self.table), 9)
        self.assertEqual([row['outputNumber'] for row in self.table], list(range(2, 11)))
        self.assertEqual({row['outputCount'] for row in self.table}, {10})
        self.assertEqual(len({(row['kind'], row['sourceTrack']) for row in self.table}), 9)

    def test_the_old_fields_stay(self):
        for row in self.table:
            for key in ('type', 'label', 'template', 'cells'):
                self.assertIn(key, row)

    def test_languages_are_in_full_and_marks_and_counts_come_from_the_file(self):
        sound = [row for row in self.table if row['kind'] == 'Sound']
        self.assertEqual([row['languageName'] for row in sound], ['English', 'English', 'Hebrew', 'English'])
        subs = [row for row in self.table if row['kind'] == 'Subtitles']
        self.assertEqual([row['subtitleCount'] for row in subs], [1420, 380, None, 22, None])
        self.assertEqual([row['isForced'] for row in subs], [False, True, False, False, False])

    def test_only_the_hebrew_sound_row_has_a_check_sentence(self):
        checked = [row for row in self.table if row['check']]
        self.assertEqual(len(checked), 1)
        self.assertEqual((checked[0]['kind'], checked[0]['languageName']), ('Sound', 'Hebrew'))
        self.assertEqual(checked[0]['check'], 'Clips 1 and 2 have no Hebrew sound, so their English sound is used.')

    def test_every_row_and_every_real_choice_carries_its_roles(self):
        """D-573: the app compares roles, so the worker sends them (none for the 'no track' choice)."""
        for row in self.table:
            self.assertIsInstance(row['roles'], list)
            for cell in row['cells']:
                for choice in cell['choices']:
                    self.assertEqual('roles' in choice, choice['index'] >= 0, choice)

    def test_a_clip_that_supplies_the_language_for_another_purpose_gets_the_worker_sentence_and_roles_that_show_it(self):
        main = per_track.track('ac3', 1, 'eng', **AC3)
        commentary = dict(per_track.track('ac3', 2, 'eng', **AC3), disposition={'comment': 1})
        movies = [per_track.movie(main, commentary), per_track.movie(per_track.track('ac3', 1, 'eng', **AC3))]
        rows = worker.suggest_layout(movies, [Fraction(5000), Fraction(35)])
        table = worker.pairing_table([Path('film.mkv'), Path('trailer.mkv')], movies, rows)['rows']
        row = next(row for row in table if row['roles'] == ['comment'])
        self.assertEqual(row['check'], 'Clip 2 uses English sound with a different purpose (none marked).')
        self.assertEqual(row['cells'][1]['choices'][-1]['roles'], [])


if __name__ == '__main__':
    unittest.main()
