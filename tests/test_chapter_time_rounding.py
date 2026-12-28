# Chapter time rounding in the worker: one rule for every writer and every display (D-235, #390 packages WP1).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Pure checks: no media files and no tools are needed. The shared cases in chapter_time_cases.json are also read by
the Swift editor checks later (package WP3)."""
# json reads the shared cases; random.Random(seed) gives repeatable pseudo-random times so a failure can be reproduced.
import json
# Path locates the shared case file and the src folder.
from pathlib import Path
# random.Random(seed) gives repeatable pseudo-random numbers.
import random
# sys.path is edited below so the imports can be found.
import sys
# unittest is the standard test framework.
import unittest

# src/ for the chapters module under test, tests/ for the shared case file's folder.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Put tests/ on the import path as well, so the case file's folder is known.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# The module under test: parsing, rounding, checking and exporting of chapter times.
import chapters

# Nanoseconds in one second (1,000,000,000), taken from the module so the tests use the same constant.
NS = chapters.NS
# The shared table of cases (typed text, nanoseconds, output, saved nanoseconds, shown text), also read by Swift checks.
CASES = json.loads((Path(__file__).resolve().parent / 'chapter_time_cases.json').read_text(encoding='utf-8'))['cases']


def document(*starts, ends=None):
    """A one-set document with a top-level chapter at each start (nanoseconds), named Chapter 1, 2 and so on."""
    # Each chapter gets a name so the messages can quote it.
    rows = [chapters.new_chapter(start, [{'name': f'Part {number}', 'language': 'en'}], uid=number,
                                 end=(ends[number - 1] if ends else None))
            for number, start in enumerate(starts, 1)]
    # A single Matroska-origin document with one default set holding all the chapters.
    return {'origin': 'mkv', 'editions': [chapters.new_edition(rows, default=True, uid=99)]}


# SharedCaseTests protects the one rounding rule that the worker and the Swift editor must agree on, by running every
# recorded case in tests/chapter_time_cases.json through the worker's parser, rounder and formatter.
class SharedCaseTests(unittest.TestCase):
    # Scenario: for each case, parse the typed text, round it for the output format, and format it for display. Failure
    # means the worker's reading, rounding or display of times has drifted from the recorded cases (and so from Swift).
    def test_every_shared_case_parses_rounds_and_shows_as_recorded(self):
        # Run every recorded case; each gets its own sub-test below.
        for case in CASES:
            # subTest names the failing case instead of stopping at the first.
            with self.subTest(case=case['name']):
                # The typed text means exactly the recorded nanoseconds.
                self.assertEqual(chapters.parse_time(case['input']), case['ns'])
                # The file holds the recorded time.
                # saved_time rounds a nanosecond value to what the output format can store.
                saved = chapters.saved_time(case['ns'], case['output'])
                # The saved nanoseconds must equal what the case file records for this output.
                self.assertEqual(saved, case['savedNs'])
                # The editor shows the saved time, or the exact one when the setting is on.
                # Number of decimal places the display uses for this output and setting.
                places = chapters.places_for(case['output'], case['alwaysNine'])
                # Text the editor would show: the exact time with the setting on, otherwise the saved time.
                shown = chapters.format_time(case['ns'] if case['alwaysNine'] else saved, places)
                # The display text must equal the recorded text, character for character.
                self.assertEqual(shown, case['shown'])


# RoundingTests protects the core arithmetic: round halves up (not to even), per-format places, no rounding for
# Matroska, and the guarantee that rounding never reorders or merges chapter times that are a whole unit apart.
class RoundingTests(unittest.TestCase):
    # Scenario: values exactly half way between two units. Failure means someone switched to Python's round() (banker's
    # rounding), which would merge neighbouring chapters and disagree with the Swift editor.
    def test_halves_go_to_the_later_unit_not_the_even_one(self):
        # 1.5 ms and 2.5 ms: Python's round() gives 2 and 2 (merging them); the shared rule gives 2 and 3.
        # 1.5 ms in units of 1/1000 s.
        self.assertEqual(chapters.units(1_500_000, 1000), 2)
        # 2.5 ms rounds up to 3, not down to 2.
        self.assertEqual(chapters.units(2_500_000, 1000), 3)
        # Zero stays zero.
        self.assertEqual(chapters.units(0, 1000), 0)
        # MP4: 50,000 ns is exactly 4.5 ticks of 1/90,000 s and gives 5; 55,556 ns gives 5.
        self.assertEqual(chapters.units(50_000, 90_000), 5)
        # 55,556 ns is just over 5 ticks, so it rounds to 5 as well.
        self.assertEqual(chapters.units(55_556, 90_000), 5)

    # Scenario: ask for decimal places by output name. Matroska and M4B keep nine, Ogg keeps three unless the nine-place
    # option is on, and an unknown output must raise ValueError. Failure means a format would round at the wrong precision.
    def test_the_output_names_and_unknown_ones(self):
        # Matroska stores full nanoseconds, so nine places are shown.
        self.assertEqual(chapters.places_for('mkv'), 9)
        # M4B (audiobook MP4) also keeps nine places.
        self.assertEqual(chapters.places_for('m4b'), 9)
        # Ogg chapter text holds thousandths, so three places.
        self.assertEqual(chapters.places_for('ogg'), 3)
        # With the always-nine setting on, Ogg is shown with nine places as well.
        self.assertEqual(chapters.places_for('ogg', always_nine=True), 9)
        # 'avi' is not a chapter output, so it must be refused rather than guessed.
        with self.assertRaises(ValueError):
            # Asking for the saved time in an unknown output must raise ValueError.
            chapters.saved_time(1, 'avi')

    # Scenario: 600 random times (seeded, so repeatable) saved for the three Matroska-family outputs must come back
    # unchanged, and the rounding note must be None. Failure means Matroska, which stores full nanoseconds, is being rounded.
    def test_nothing_is_rounded_for_matroska(self):
        # Fixed seed 390 (the work package number) makes the test repeatable.
        rng = random.Random(390)
        # Test each Matroska-family output type.
        for output in ('mkv', 'webm', 'mka'):
            # 200 random times per output type.
            for _ in range(200):
                # A random time up to 40,000 seconds, in nanoseconds.
                value = rng.randrange(0, 40_000 * NS)
                # The saved time must be exactly the input: Matroska never rounds.
                self.assertEqual(chapters.saved_time(value, output), value)
        # Nothing moves, so there is no note to show.
        self.assertIsNone(chapters.rounding_note([1, 2, 3], 'mkv'))

    # Scenario: property test with 18,000 random pairs of times across six rounding formats. Properties: order is
    # never reversed, times a whole unit or more apart never merge, and the saved time is within half a unit of the
    # original. Failure prints the output, time and gap, which reproduce it because the seed is fixed.
    def test_rounding_never_reorders_and_never_merges_times_one_unit_or_more_apart(self):
        # Fixed seed (7 December 2026) for repeatability.
        rng = random.Random(7_12_2026)
        # The six formats that do round, each with its own unit size.
        for output in ('mp3', 'flac', 'ogg', 'mp4', 'm4a', 'mov'):
            # How many units of this format fit in one second (1000 for MP3, 90,000 for MP4 and so on).
            per_sec = chapters.per_second(output)
            # 3000 random pairs per format.
            for _ in range(3000):
                # A random first time up to 20,000 seconds.
                first = rng.randrange(0, 20_000 * NS)
                # A gap chosen from: none, 1 ns, a few units, or up to a second, so edge cases are common.
                gap = rng.choice([0, 1, rng.randrange(0, 3 * NS // per_sec + 2), rng.randrange(0, NS)])
                # The later time of the pair.
                second = first + gap
                # A later time never saves as an earlier one.
                self.assertLessEqual(chapters.units(first, per_sec), chapters.units(second, per_sec))
                # Two times at least one whole unit apart (second - first >= NS / per_sec) stay different.
                if gap * per_sec >= NS:
                    # A whole unit or more apart: the units must differ; the tuple is the failure message.
                    self.assertLess(chapters.units(first, per_sec), chapters.units(second, per_sec), (output, first, gap))
                # The saved time is never further from the stored time than half a unit (plus 1 ns of conversion).
                self.assertLessEqual(abs(chapters.saved_time(first, output) - first) * per_sec * 2, NS + 2 * per_sec)

    # Scenario: build the note text for MP3 and MP4 lists, including singular wording and the no-change case. Failure
    # means the sentence shown to the user (count, unit, format name, largest change) has changed or is miscounted.
    def test_the_note_counts_what_moves_and_names_the_largest_change(self):
        # Three times: two move (0.4 ms and 0.5 ms; the half goes later), one is already a whole thousandth.
        note = chapters.rounding_note([1_000_000, 2_000_400, 3_500_000], 'mp3')
        # The exact sentence: two of three times move, the largest by half a millisecond.
        self.assertEqual(note, '2 chapter times are rounded to the nearest thousandth of a second, which is what MP3 '
                               'files keep (largest change 0.5 ms).')
        # One time that is already a whole thousandth: nothing moves, so no note.
        self.assertEqual(chapters.rounding_note([1_000_000], 'mp3'), None)
        # One time that moves in MP4 (ticks of 1/90,000 s): the singular wording and microseconds are used.
        one = chapters.rounding_note([50_000], 'mp4')
        # The singular wording is used for exactly one time, and the size is shown in microseconds.
        self.assertEqual(one, '1 chapter time is rounded to the nearest 1/90,000 of a second, which is what MP4 files '
                              'keep (largest change 5.6 microseconds).')


# CollisionTests protects the save check that blocks (or allows) a chapter list whose start times would become equal
# once rounded for the chosen output, which would give two chapters the same start in the file.
class CollisionTests(unittest.TestCase):
    # Helper (not a test): run the full document check for an output and keep only the rounding-collision problems.
    def codes(self, doc, output):
        # Keep only the problems that mean two starts collide after rounding.
        return [p for p in chapters.check(doc, output) if p['code'] == 'same-start-after-rounding']

    # Scenario: chapters at 41.174000 s and 41.174400 s collide at MP3's thousandth-of-a-second precision. Expect one
    # blocking error with the exact worded message, and no problem at all for MKV or MP4. Failure means a user could save
    # two chapters at the same start, or be blocked wrongly, or see a changed message.
    def test_two_starts_less_than_a_thousandth_apart_block_an_mp3_save_with_the_worded_message(self):
        # Three chapters; the first two are 0.4 ms apart.
        doc = document(41_174_000_000, 41_174_400_000, 60 * NS)
        # Collision problems reported for MP3.
        found = self.codes(doc, 'mp3')
        # One pair collides.
        self.assertEqual(len(found), 1)
        # It is an error (blocks saving), not a warning.
        self.assertEqual(found[0]['level'], 'error')
        # The user-facing text, word for word.
        self.assertEqual(found[0]['message'],
                         'Chapter 1 "Part 1" and chapter 2 "Part 2" would both start at 0:00:41.174 in MP3 files, which '
                         'keep thousandths of a second. Move one of them by at least a thousandth of a second.')
        # blocking() says the whole check result contains something that stops a save.
        self.assertTrue(chapters.blocking(chapters.check(doc, 'mp3')))
        # The same list is fine in MKV (nothing rounds) and in MP4 (they are 4 ticks apart).
        self.assertEqual(self.codes(doc, 'mkv'), [])
        # In MP4 the two starts are 4 ticks apart, so there is no collision.
        self.assertEqual(self.codes(doc, 'mp4'), [])

    # Scenario: two times exactly one thousandth apart are fine in MP3, and two identical times are reported only by
    # the older same-start check, not twice. Failure means a legal list is blocked or an exact duplicate is double-reported.
    def test_a_pair_one_unit_apart_is_fine_and_an_exact_duplicate_is_left_to_same_start(self):
        # 1 ms and 2 ms: different units, so no collision.
        self.assertEqual(self.codes(document(1_000_000, 2_000_000), 'mp3'), [])
        # Two chapters at exactly 5 s.
        both = chapters.check(document(5 * NS, 5 * NS), 'mp3')
        # Only the plain same-start code appears; the after-rounding code is not added for the same pair.
        self.assertEqual([p['code'] for p in both if p['code'].startswith('same-start')], ['same-start'])

    # Scenario: MP4 uses ticks of 1/90,000 s. Times 5 microseconds apart collide, and because the first chapter is
    # saved at 0 (D-090) a second chapter within half a tick of 0 collides with it. Failure means MP4 rounding collisions
    # are missed or the first-chapter rule is ignored.
    def test_mp4_compares_ticks_and_the_first_chapter_saves_at_zero(self):
        # 5 us is less than one tick (11.1 us): the two chapters would be one tick.
        self.assertEqual(len(self.codes(document(1 * NS, 10 * NS, 10 * NS + 5_000), 'mp4')), 1)
        # The first chapter starts at 0 in MP4 files (D-090), so a second one within half a tick of 0 collides with it.
        # Chapters at 0 and 2 microseconds: both save at tick 0.
        found = self.codes(document(0, 2_000), 'mp4')
        # Exactly one collision problem is reported for the pair.
        self.assertEqual(len(found), 1)
        # The message quotes the time at full nine-place precision.
        self.assertIn('0:00:00.000000000', found[0]['message'])

    # Scenario: a hidden chapter, a nested child chapter and a second chapter set are not written to the file, so
    # they must not trigger a collision; numbering in the message counts hidden chapters. Failure means false blocks
    # on chapters that would not be saved anyway, or confusing chapter numbers.
    def test_only_the_chapters_the_format_writes_are_compared(self):
        # Three chapters; the first two are 100 ns apart.
        doc = document(1 * NS, 1 * NS + 100, 9 * NS)
        # The hidden chapter is not written, so it cannot collide with the first.
        doc['editions'][0]['chapters'][1]['hidden'] = True
        # The hidden chapter is skipped, so no collision is reported.
        self.assertEqual(self.codes(doc, 'mp3'), [])
        # A second set and nested chapters are not written either.
        doc = document(1 * NS, 9 * NS)
        # Attach two children, 100 ns apart, to the first chapter.
        doc['editions'][0]['chapters'][0]['children'] = [chapters.new_chapter(5 * NS, [{'name': 'a', 'language': 'en'}], uid=7),
                                                        chapters.new_chapter(5 * NS + 100, [{'name': 'b', 'language': 'en'}], uid=8)]
        # Children are ignored, so no collision.
        self.assertEqual(self.codes(doc, 'mp3'), [])
        # The message numbers a chapter by its place in the set, counting a hidden one.
        doc = document(1 * NS, 2 * NS, 2 * NS + 100)
        # Hide chapter 1; chapters 2 and 3 are 100 ns apart and still collide.
        doc['editions'][0]['chapters'][0]['hidden'] = True
        # They are still numbered 2 and 3, counting the hidden first one.
        self.assertIn('Chapter 2 "Part 2" and chapter 3', self.codes(doc, 'mp3')[0]['message'])

    # Scenario: a chapter 0.4 ms long, whose end rounds onto its start in MP3. Failure means a zero-length saved chapter
    # would not be reported, or the message would not say start and end land on the same time.
    def test_an_mp3_end_that_rounds_onto_its_start_is_reported(self):
        # The chapter lasts 0.0004 s: too short for the 1 ms rule as well; both errors block, the new one names rounding.
        # One chapter from 1 s to 1.0004 s.
        doc = document(1 * NS, ends=[1 * NS + 400_000])
        # Exactly one rounding problem.
        self.assertEqual(len(self.codes(doc, 'mp3')), 1)
        # Its message says start and end are the same after rounding.
        self.assertIn('would start and end at 0:00:01.000 in MP3 files', self.codes(doc, 'mp3')[0]['message'])


# NoteAndExportTests protects the places where rounding is reported to the user or applied on export: the list of
# losses shown before saving, the time parser's error text, and the OGM and plain-text exports.
class NoteAndExportTests(unittest.TestCase):
    # Scenario: losses_for(doc, output) returns (phrases, notes); for MP3 it must add exactly one rounding note, for
    # MKV nothing, and for MP4 one note that does not count the first chapter (moved to 0 by its own note). Failure means
    # the user is not told about rounding, or is told twice.
    def test_losses_for_adds_one_rounding_line_for_mp3_and_none_for_mkv(self):
        # Three chapters; the second and third are not whole thousandths.
        doc = document(1_000_000, 2_000_500_000, 3_000_400_000)
        # Second element of the result (notes: Run Log lines), filtered below to rounding lines.
        notes = chapters.losses_for(doc, 'mp3')[1]
        # Keep only the rounding notes; other notes may be present.
        self.assertEqual([n for n in notes if 'rounded to the nearest' in n],
                         ['2 chapter times are rounded to the nearest thousandth of a second, which is what MP3 files '
                          'keep (largest change 0.5 ms).'])
        # Matroska keeps nanoseconds: no warnings and no notes.
        self.assertEqual(chapters.losses_for(doc, 'mkv'), ([], []))
        # MP4: the first chapter is at 0 (told by its own note) and is not counted here.
        # Rounding notes only, for an MP4 list where only the second time moves.
        mp4 = [n for n in chapters.losses_for(document(1_000_000, 2_000_000_050), 'mp4')[1] if 'rounded' in n]
        # Exactly one rounding note for MP4.
        self.assertEqual(len(mp4), 1)
        # The note uses the singular wording and the 1/90,000 unit.
        self.assertIn('1 chapter time is rounded to the nearest 1/90,000 of a second', mp4[0])

    # Scenario: parse text that is not a time. The ValueError text must tell the user nine decimal places are allowed.
    # Failure means the error message still describes the old three-place limit.
    def test_the_parser_error_names_nine_decimal_places(self):
        # 'soon' is not a time, so parse_time must raise.
        with self.assertRaises(ValueError) as caught:
            # Parsing 'soon' raises, which the with-block above expects.
            chapters.parse_time('soon')
        # The message must tell the user that nine decimal places are accepted.
        self.assertIn('up to nine decimal places', str(caught.exception))

    # Scenario: OGM chapter text files only hold thousandths. 1.1745 s must be written as 1.175 (half rounds up) and
    # export_notes must warn once; a list of whole seconds, or an XML export, needs no warning. Failure means the export
    # rounds wrongly or silently.
    def test_ogm_export_rounds_to_thousandths_and_tells_the_person(self):
        # Two chapters; the first is half way between two thousandths.
        doc = document(1_174_500_000, 2 * NS)
        # First line of the OGM text is the first chapter's time.
        self.assertEqual(chapters.export_ogm(doc).splitlines()[0], 'CHAPTER01=0:00:01.175')
        # Notes for an OGM export of this list.
        notes = chapters.export_notes(doc, 'ogm')
        # Exactly one rounding note.
        self.assertEqual(len(notes), 1)
        # A single whole-second chapter loses nothing.
        self.assertEqual(chapters.export_notes(document(NS), 'ogm'), [])
        # XML keeps full precision, so no note.
        self.assertEqual(chapters.export_notes(doc, 'xml'), [])

    # Scenario: the plain text export uses three decimal places only when every time is a whole thousandth, otherwise
    # nine, and what it wrote can be read back exactly. Failure means the plain export loses precision or does not
    # round-trip.
    def test_plain_export_uses_three_places_only_when_every_time_is_a_whole_thousandth(self):
        # Whole thousandths: short form.
        self.assertEqual(chapters.export_plain(document(1_500_000_000, 2 * NS)), '0:00:01.500 Part 1\n0:00:02.000 Part 2\n')
        # 123 ns beyond a thousandth forces the nine-place form for every line.
        text = chapters.export_plain(document(1_500_000_123, 2 * NS))
        # The nine-place form is used for every line and keeps the 123 ns.
        self.assertEqual(text, '0:00:01.500000123 Part 1\n0:00:02.000000000 Part 2\n')
        # What it wrote reads back exactly.
        # Parse the exported text back into a document.
        again = chapters.parse_plain(text)
        # Same start times as before the export.
        self.assertEqual([c['start'] for c in again['editions'][0]['chapters']], [1_500_000_123, 2 * NS])


# Lets the file be run directly with python3 as well as through unittest discovery.
if __name__ == '__main__':
    # Run the tests when the file is executed directly.
    unittest.main()
