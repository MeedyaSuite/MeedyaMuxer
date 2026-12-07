# Chapter time rounding in the worker: one rule for every writer and every display (D-235, #390 packages WP1).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Pure checks: no media files and no tools are needed. The shared cases in chapter_time_cases.json are also read by
the Swift editor checks later (package WP3)."""
import json
from pathlib import Path
import random
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import chapters

NS = chapters.NS
CASES = json.loads((Path(__file__).resolve().parent / 'chapter_time_cases.json').read_text(encoding='utf-8'))['cases']


def document(*starts, ends=None):
    """A one-set document with a top-level chapter at each start (nanoseconds), named Chapter 1, 2 and so on."""
    # Each chapter gets a name so the messages can quote it.
    rows = [chapters.new_chapter(start, [{'name': f'Part {number}', 'language': 'en'}], uid=number,
                                 end=(ends[number - 1] if ends else None))
            for number, start in enumerate(starts, 1)]
    return {'origin': 'mkv', 'editions': [chapters.new_edition(rows, default=True, uid=99)]}


class SharedCaseTests(unittest.TestCase):
    def test_every_shared_case_parses_rounds_and_shows_as_recorded(self):
        for case in CASES:
            with self.subTest(case=case['name']):
                # The typed text means exactly the recorded nanoseconds.
                self.assertEqual(chapters.parse_time(case['input']), case['ns'])
                # The file holds the recorded time.
                saved = chapters.saved_time(case['ns'], case['output'])
                self.assertEqual(saved, case['savedNs'])
                # The editor shows the saved time, or the exact one when the setting is on.
                places = chapters.places_for(case['output'], case['alwaysNine'])
                shown = chapters.format_time(case['ns'] if case['alwaysNine'] else saved, places)
                self.assertEqual(shown, case['shown'])


class RoundingTests(unittest.TestCase):
    def test_halves_go_to_the_later_unit_not_the_even_one(self):
        # 1.5 ms and 2.5 ms: Python's round() gives 2 and 2 (merging them); the shared rule gives 2 and 3.
        self.assertEqual(chapters.units(1_500_000, 1000), 2)
        self.assertEqual(chapters.units(2_500_000, 1000), 3)
        self.assertEqual(chapters.units(0, 1000), 0)
        # MP4: 50,000 ns is exactly 4.5 ticks of 1/90,000 s and gives 5; 55,556 ns gives 5.
        self.assertEqual(chapters.units(50_000, 90_000), 5)
        self.assertEqual(chapters.units(55_556, 90_000), 5)

    def test_the_output_names_and_unknown_ones(self):
        self.assertEqual(chapters.places_for('mkv'), 9)
        self.assertEqual(chapters.places_for('m4b'), 9)
        self.assertEqual(chapters.places_for('ogg'), 3)
        self.assertEqual(chapters.places_for('ogg', always_nine=True), 9)
        with self.assertRaises(ValueError):
            chapters.saved_time(1, 'avi')

    def test_nothing_is_rounded_for_matroska(self):
        rng = random.Random(390)
        for output in ('mkv', 'webm', 'mka'):
            for _ in range(200):
                value = rng.randrange(0, 40_000 * NS)
                self.assertEqual(chapters.saved_time(value, output), value)
        self.assertIsNone(chapters.rounding_note([1, 2, 3], 'mkv'))

    def test_rounding_never_reorders_and_never_merges_times_one_unit_or_more_apart(self):
        rng = random.Random(7_12_2026)
        for output in ('mp3', 'flac', 'ogg', 'mp4', 'm4a', 'mov'):
            per_sec = chapters.per_second(output)
            for _ in range(3000):
                first = rng.randrange(0, 20_000 * NS)
                gap = rng.choice([0, 1, rng.randrange(0, 3 * NS // per_sec + 2), rng.randrange(0, NS)])
                second = first + gap
                # A later time never saves as an earlier one.
                self.assertLessEqual(chapters.units(first, per_sec), chapters.units(second, per_sec))
                # Two times at least one whole unit apart (second - first >= NS / per_sec) stay different.
                if gap * per_sec >= NS:
                    self.assertLess(chapters.units(first, per_sec), chapters.units(second, per_sec), (output, first, gap))
                # The saved time is never further from the stored time than half a unit (plus 1 ns of conversion).
                self.assertLessEqual(abs(chapters.saved_time(first, output) - first) * per_sec * 2, NS + 2 * per_sec)

    def test_the_note_counts_what_moves_and_names_the_largest_change(self):
        # Three times: two move (0.4 ms and 0.5 ms; the half goes later), one is already a whole thousandth.
        note = chapters.rounding_note([1_000_000, 2_000_400, 3_500_000], 'mp3')
        self.assertEqual(note, '2 chapter times are rounded to the nearest thousandth of a second, which is what MP3 '
                               'files keep (largest change 0.5 ms).')
        self.assertEqual(chapters.rounding_note([1_000_000], 'mp3'), None)
        one = chapters.rounding_note([50_000], 'mp4')
        self.assertEqual(one, '1 chapter time is rounded to the nearest 1/90,000 of a second, which is what MP4 files '
                              'keep (largest change 5.6 microseconds).')


class CollisionTests(unittest.TestCase):
    def codes(self, doc, output):
        return [p for p in chapters.check(doc, output) if p['code'] == 'same-start-after-rounding']

    def test_two_starts_less_than_a_thousandth_apart_block_an_mp3_save_with_the_worded_message(self):
        doc = document(41_174_000_000, 41_174_400_000, 60 * NS)
        found = self.codes(doc, 'mp3')
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]['level'], 'error')
        self.assertEqual(found[0]['message'],
                         'Chapter 1 "Part 1" and chapter 2 "Part 2" would both start at 0:00:41.174 in MP3 files, which '
                         'keep thousandths of a second. Move one of them by at least a thousandth of a second.')
        self.assertTrue(chapters.blocking(chapters.check(doc, 'mp3')))
        # The same list is fine in MKV (nothing rounds) and in MP4 (they are 4 ticks apart).
        self.assertEqual(self.codes(doc, 'mkv'), [])
        self.assertEqual(self.codes(doc, 'mp4'), [])

    def test_a_pair_one_unit_apart_is_fine_and_an_exact_duplicate_is_left_to_same_start(self):
        self.assertEqual(self.codes(document(1_000_000, 2_000_000), 'mp3'), [])
        both = chapters.check(document(5 * NS, 5 * NS), 'mp3')
        self.assertEqual([p['code'] for p in both if p['code'].startswith('same-start')], ['same-start'])

    def test_mp4_compares_ticks_and_the_first_chapter_saves_at_zero(self):
        # 5 us is less than one tick (11.1 us): the two chapters would be one tick.
        self.assertEqual(len(self.codes(document(1 * NS, 10 * NS, 10 * NS + 5_000), 'mp4')), 1)
        # The first chapter starts at 0 in MP4 files (D-090), so a second one within half a tick of 0 collides with it.
        found = self.codes(document(0, 2_000), 'mp4')
        self.assertEqual(len(found), 1)
        self.assertIn('0:00:00.000000000', found[0]['message'])

    def test_only_the_chapters_the_format_writes_are_compared(self):
        doc = document(1 * NS, 1 * NS + 100, 9 * NS)
        # The hidden chapter is not written, so it cannot collide with the first.
        doc['editions'][0]['chapters'][1]['hidden'] = True
        self.assertEqual(self.codes(doc, 'mp3'), [])
        # A second set and nested chapters are not written either.
        doc = document(1 * NS, 9 * NS)
        doc['editions'][0]['chapters'][0]['children'] = [chapters.new_chapter(5 * NS, [{'name': 'a', 'language': 'en'}], uid=7),
                                                        chapters.new_chapter(5 * NS + 100, [{'name': 'b', 'language': 'en'}], uid=8)]
        self.assertEqual(self.codes(doc, 'mp3'), [])
        # The message numbers a chapter by its place in the set, counting a hidden one.
        doc = document(1 * NS, 2 * NS, 2 * NS + 100)
        doc['editions'][0]['chapters'][0]['hidden'] = True
        self.assertIn('Chapter 2 "Part 2" and chapter 3', self.codes(doc, 'mp3')[0]['message'])

    def test_an_mp3_end_that_rounds_onto_its_start_is_reported(self):
        # The chapter lasts 0.0004 s: too short for the 1 ms rule as well; both errors block, the new one names rounding.
        doc = document(1 * NS, ends=[1 * NS + 400_000])
        self.assertEqual(len(self.codes(doc, 'mp3')), 1)
        self.assertIn('would start and end at 0:00:01.000 in MP3 files', self.codes(doc, 'mp3')[0]['message'])


class NoteAndExportTests(unittest.TestCase):
    def test_losses_for_adds_one_rounding_line_for_mp3_and_none_for_mkv(self):
        doc = document(1_000_000, 2_000_500_000, 3_000_400_000)
        notes = chapters.losses_for(doc, 'mp3')[1]
        self.assertEqual([n for n in notes if 'rounded to the nearest' in n],
                         ['2 chapter times are rounded to the nearest thousandth of a second, which is what MP3 files '
                          'keep (largest change 0.5 ms).'])
        self.assertEqual(chapters.losses_for(doc, 'mkv'), ([], []))
        # MP4: the first chapter is at 0 (told by its own note) and is not counted here.
        mp4 = [n for n in chapters.losses_for(document(1_000_000, 2_000_000_050), 'mp4')[1] if 'rounded' in n]
        self.assertEqual(len(mp4), 1)
        self.assertIn('1 chapter time is rounded to the nearest 1/90,000 of a second', mp4[0])

    def test_the_parser_error_names_nine_decimal_places(self):
        with self.assertRaises(ValueError) as caught:
            chapters.parse_time('soon')
        self.assertIn('up to nine decimal places', str(caught.exception))

    def test_ogm_export_rounds_to_thousandths_and_tells_the_person(self):
        doc = document(1_174_500_000, 2 * NS)
        self.assertEqual(chapters.export_ogm(doc).splitlines()[0], 'CHAPTER01=0:00:01.175')
        notes = chapters.export_notes(doc, 'ogm')
        self.assertEqual(len(notes), 1)
        self.assertEqual(chapters.export_notes(document(NS), 'ogm'), [])
        self.assertEqual(chapters.export_notes(doc, 'xml'), [])

    def test_plain_export_uses_three_places_only_when_every_time_is_a_whole_thousandth(self):
        self.assertEqual(chapters.export_plain(document(1_500_000_000, 2 * NS)), '0:00:01.500 Part 1\n0:00:02.000 Part 2\n')
        text = chapters.export_plain(document(1_500_000_123, 2 * NS))
        self.assertEqual(text, '0:00:01.500000123 Part 1\n0:00:02.000000000 Part 2\n')
        # What it wrote reads back exactly.
        again = chapters.parse_plain(text)
        self.assertEqual([c['start'] for c in again['editions'][0]['chapters']], [1_500_000_123, 2 * NS])


if __name__ == '__main__':
    unittest.main()
