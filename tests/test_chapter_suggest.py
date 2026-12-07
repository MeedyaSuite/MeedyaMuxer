# The rules of Suggest Chapters on hand-made signal arrays, with no media at all (#294, package S3).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Every rule, the edges at exact thresholds, the caps, exact picture times, naming, the refusal of ordered and linked
sets, and adding rows as Keep or Replace. Pure functions only: nothing here opens a file or starts a program."""
import copy
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
import chapter_signals
import chapter_suggest as suggest
import chapters

NS = 1_000_000_000
FRAME = 40_000_000


def make(pictures=0, scene=None, black=None, levels=None, signature=None, start=0, rate=0, partial=False,
         frame=FRAME, until=None, shift=True):
    """Signals with `pictures` pictures 40 ms apart (25 a second); `scene` and `black` are {picture: value};
    `levels` is a list of dB values, 10 ms each; `signature` is {picture: grey value} (a flat picture). Unless `shift`
    is off, the grey changes by 40 at every scene key, so that a scene change really looks like a cut."""
    times = [start + index * frame for index in range(pictures)]
    values = [(scene or {}).get(index, 0.0) for index in range(pictures)]
    blacks = [(black or {}).get(index, 0) for index in range(pictures)]
    grey = bytearray()
    cuts = sorted(scene or {})
    for index in range(pictures):
        base = 100 + (40 * sum(1 for cut in cuts if cut <= index) if shift else 0) % 100
        grey += bytes([(signature or {}).get(index, base)]) * 144
    header = {'startNs': start, 'frameNs': frame if pictures else None, 'hasPictures': bool(pictures),
              'duration': start + max(pictures * frame, len(levels or []) * 10_000_000), 'soundRate': rate,
              'partial': partial}
    if until is not None:
        header.update(pictureUntilNs=until, soundUntilNs=until)
    header['endNs'] = header['duration']
    return chapter_signals.Signals(header, times, values, blacks, bytes(grey), list(levels or []))


def quiet(seconds, level=-90.0):
    return [level] * round(seconds * 100)


def loud(seconds, level=-20.0):
    return [level] * round(seconds * 100)


def rows(result, source=None):
    return [row for row in result['rows'] if source is None or source in row['sources']]


def times(result, source=None):
    return [row['ns'] for row in rows(result, source)]


NO_START = {'startRow': False}


class SceneRule(unittest.TestCase):
    def run_scene(self, scene, **settings):
        signals = make(pictures=100, scene=scene)
        return suggest.suggest(signals, dict({'sources': ['scene'], 'gapSceneSeconds': 0, 'startRow': False}, **settings))

    def test_a_score_at_the_sensitivity_is_a_suggestion_and_just_below_is_weak(self):
        found = self.run_scene({10: 0.40, 30: 0.39, 50: 0.30})
        self.assertEqual(times(found), [10 * FRAME])
        self.assertEqual(found['counts']['hiddenWeak'], 2)
        shown = self.run_scene({10: 0.40, 30: 0.39, 50: 0.30}, showWeak=True)
        self.assertEqual(times(shown), [10 * FRAME, 30 * FRAME, 50 * FRAME])
        self.assertEqual([row['confidence'] for row in shown['rows']], ['medium', 'low', 'low'])

    def test_a_score_below_three_quarters_of_the_sensitivity_is_not_a_candidate(self):
        shown = self.run_scene({10: 0.2999}, showWeak=True)
        self.assertEqual(times(shown), [])

    def test_confidence_bands_are_set_by_the_score(self):
        found = self.run_scene({10: 0.60, 20: 0.59}, showWeak=True)
        self.assertEqual([row['confidence'] for row in found['rows']], ['high', 'medium'])

    def test_the_time_is_the_exact_time_of_the_picture(self):
        found = self.run_scene({7: 0.9})
        self.assertEqual(times(found), [7 * FRAME])
        self.assertIn('Scene change, strong (0.90)', found['rows'][0]['reasons'])

    def test_a_flash_is_not_a_cut_and_is_low(self):
        # Picture 9 and picture 13 look the same (grey 100), picture 10 is white: a flash.
        signals = make(pictures=40, scene={10: 1.0}, signature={10: 250}, shift=False)
        base = {'sources': ['scene'], 'gapSceneSeconds': 0, 'startRow': False}
        self.assertEqual(rows(suggest.suggest(signals, base)), [])
        shown = suggest.suggest(signals, dict(base, showWeak=True))
        self.assertEqual([row['confidence'] for row in shown['rows']], ['low'])
        self.assertIn('Possible flash', shown['rows'][0]['reasons'][0])
        self.assertEqual(shown['counts']['flashes'], 1)

    def test_a_real_cut_is_not_a_flash(self):
        # Everything from picture 10 on is a different grey, so the picture three later differs from the one before.
        signature = {index: 200 for index in range(10, 40)}
        found = suggest.suggest(make(pictures=40, scene={10: 0.9}, signature=signature, shift=False),
                                {'sources': ['scene'], 'gapSceneSeconds': 0, 'startRow': False})
        self.assertEqual(times(found), [10 * FRAME])

    def test_the_flash_distance_edge(self):
        # Mean absolute difference between picture 9 (grey 100) and picture 13: exactly 10 is not under 10.
        base = {'sources': ['scene'], 'gapSceneSeconds': 0, 'startRow': False}
        under = make(pictures=40, scene={10: 0.9}, signature={13: 109, 10: 109, 11: 109, 12: 109}, shift=False)
        edge = make(pictures=40, scene={10: 0.9}, signature={13: 110, 10: 110, 11: 110, 12: 110}, shift=False)
        self.assertEqual(rows(suggest.suggest(under, base)), [])
        self.assertEqual(times(suggest.suggest(edge, base)), [10 * FRAME])

    def test_the_minimum_gap_keeps_the_strongest_and_two_chapters_exactly_a_gap_apart_both_stay(self):
        scene = {10: 0.7, 20: 0.9, 60: 0.8}
        found = suggest.suggest(make(pictures=100, scene=scene),
                                {'sources': ['scene'], 'gapSceneSeconds': 0.4, 'startRow': False})
        # 10 and 20 are 0.4 s apart: both stay. 60 is far.
        self.assertEqual(times(found), [10 * FRAME, 20 * FRAME, 60 * FRAME])
        closer = suggest.suggest(make(pictures=100, scene=scene),
                                 {'sources': ['scene'], 'gapSceneSeconds': 0.41, 'startRow': False})
        self.assertEqual(times(closer), [20 * FRAME, 60 * FRAME])

    def test_no_pictures_says_why(self):
        found = suggest.suggest(make(levels=loud(5)), {'sources': ['scene', 'black']})
        self.assertEqual(found['rows'][0]['reasons'], ['Start of the file'])
        self.assertTrue(any('no pictures' in note for note in found['notes']))

    def test_the_candidate_cap_keeps_the_strongest_and_says_so(self):
        scene = {index: 0.5 + index / 1000 for index in range(1, 40)}
        found = suggest.suggest(make(pictures=60, scene=scene),
                                {'sources': ['scene'], 'gapSceneSeconds': 0, 'startRow': False, 'maxCandidates': 5})
        self.assertEqual(len(found['rows']), 5)
        self.assertEqual(times(found), sorted(index * FRAME for index in range(35, 40)))
        self.assertTrue(any('only the strongest' in note for note in found['notes']))

    def test_the_row_cap_keeps_the_strongest_and_says_so(self):
        scene = {index: 0.5 + index / 1000 for index in range(1, 40)}
        found = suggest.suggest(make(pictures=60, scene=scene),
                                {'sources': ['scene'], 'gapSceneSeconds': 0, 'startRow': False, 'maxRows': 3})
        self.assertEqual(len(found['rows']), 3)
        self.assertTrue(any('only the strongest' in note for note in found['notes']))


class BlackRule(unittest.TestCase):
    def run_black(self, black, levels=None, pictures=100, **settings):
        signals = make(pictures=pictures, black=black, levels=levels)
        return suggest.suggest(signals, dict({'sources': ['black'], 'gapSceneSeconds': 0, 'startRow': False}, **settings))

    def run_of(self, first, last):
        return {index: 100 for index in range(first, last + 1)}

    def test_the_chapter_goes_on_the_first_picture_after_the_run(self):
        found = self.run_black(self.run_of(20, 39))
        self.assertEqual(times(found), [40 * FRAME])
        self.assertEqual(found['rows'][0]['reasons'], ['Black 0.8 s'])
        self.assertEqual(found['rows'][0]['confidence'], 'medium')

    def test_at_the_start_of_the_black_on_request(self):
        found = self.run_black(self.run_of(20, 39), blackAt='start')
        self.assertEqual(times(found), [20 * FRAME])

    def test_the_minimum_length_edge(self):
        # 0.3 s is 7.5 pictures at 40 ms; 8 pictures last 0.32 s, 7 last 0.28 s.
        self.assertEqual(times(self.run_black(self.run_of(20, 27))), [28 * FRAME])
        self.assertEqual(times(self.run_black(self.run_of(20, 26))), [])
        self.assertEqual(times(self.run_black(self.run_of(20, 26), blackSeconds=0.28)), [27 * FRAME])

    def test_the_black_share_edge(self):
        near = {index: 97 for index in range(20, 40)}
        self.assertEqual(times(self.run_black(near)), [])
        self.assertEqual(times(self.run_black(near, blackPercent=97)), [40 * FRAME])

    def test_black_that_runs_to_the_end_has_nothing_after_it(self):
        self.assertEqual(times(self.run_black(self.run_of(80, 99))), [])

    def test_black_with_silence_is_high(self):
        # The run is pictures 20 to 39 = 0.8 to 1.6 s; the sound is silent from 0.7 s to 1.7 s.
        levels = loud(0.7) + quiet(1.0) + loud(2.3)
        found = self.run_black(self.run_of(20, 39), levels=levels)
        self.assertEqual(found['rows'][0]['confidence'], 'high')
        self.assertEqual(found['rows'][0]['reasons'], ['Black 0.8 s and silence 0.8 s'])

    def test_silence_over_exactly_half_the_run_counts_and_just_under_does_not(self):
        # Run is 0.8 s long; 0.4 s of it silent is half.
        half = loud(0.8) + quiet(0.4) + loud(2.8)
        just_under = loud(0.8) + quiet(0.39) + loud(2.81)
        self.assertEqual(self.run_black(self.run_of(20, 39), levels=half)['rows'][0]['confidence'], 'high')
        self.assertEqual(self.run_black(self.run_of(20, 39), levels=just_under)['rows'][0]['confidence'], 'medium')


class SilenceRule(unittest.TestCase):
    def run_silence(self, levels, **settings):
        signals = make(levels=levels, **{key: settings.pop(key) for key in ('start', 'rate') if key in settings})
        return suggest.suggest(signals, dict({'sources': ['silence'], 'gapSilenceSeconds': 0, 'startRow': False}, **settings))

    def test_the_chapter_goes_at_the_end_of_the_silence_less_the_lead_in(self):
        found = self.run_silence(loud(5) + quiet(3) + loud(5))
        self.assertEqual(times(found), [round(7.75 * NS)])
        self.assertEqual(found['rows'][0]['reasons'], ['Silence 3.0 s'])

    def test_the_minimum_length_edge(self):
        self.assertEqual(len(times(self.run_silence(loud(5) + quiet(2.0) + loud(5)))), 1)
        self.assertEqual(times(self.run_silence(loud(5) + quiet(1.99) + loud(5))), [])
        self.assertEqual(len(times(self.run_silence(loud(5) + quiet(1.99) + loud(5), silenceSeconds=1.99))), 1)

    def test_the_level_edge_is_strictly_quieter(self):
        self.assertEqual(times(self.run_silence(loud(5) + quiet(3, -50.0) + loud(5))), [])
        self.assertEqual(len(times(self.run_silence(loud(5) + quiet(3, -50.1) + loud(5)))), 1)
        self.assertEqual(len(times(self.run_silence(loud(5) + quiet(3, -50.0) + loud(5), silenceDb=-49))), 1)

    def test_the_lead_in_is_never_more_than_half_the_silence(self):
        found = self.run_silence(loud(5) + quiet(0.4) + loud(5), silenceSeconds=0.4, leadInSeconds=10)
        self.assertEqual(times(found), [round(5.2 * NS)])
        none = self.run_silence(loud(5) + quiet(3) + loud(5), leadInSeconds=0)
        self.assertEqual(times(none), [8 * NS])

    def test_a_silence_that_runs_to_the_end_has_nothing_after_it(self):
        self.assertEqual(times(self.run_silence(loud(5) + quiet(3))), [])

    def test_a_silence_at_the_start_marks_where_sound_begins(self):
        found = self.run_silence(quiet(3) + loud(5))
        self.assertEqual(times(found), [round(2.75 * NS)])

    def test_a_range_that_does_not_start_at_zero_offsets_the_times(self):
        found = self.run_silence(loud(5) + quiet(3) + loud(5), start=100 * NS)
        self.assertEqual(times(found), [round(107.75 * NS)])

    def test_confidence_is_high_when_twice_the_minimum(self):
        found = self.run_silence(loud(5) + quiet(4.0) + loud(3) + quiet(3.9) + loud(3))
        self.assertEqual([row['confidence'] for row in found['rows']], ['high', 'medium'])

    def test_a_sound_only_time_is_a_whole_sample(self):
        found = self.run_silence(loud(5) + quiet(3) + loud(5), rate=44100)
        ns = found['rows'][0]['ns']
        self.assertEqual((ns * 44100) % NS, 0)
        self.assertAlmostEqual(ns / NS, 7.75, delta=0.00003)

    def test_with_pictures_the_time_is_the_picture_at_or_before_it(self):
        signals = make(pictures=400, levels=loud(5) + quiet(3) + loud(5))
        found = suggest.suggest(signals, {'sources': ['silence'], 'gapSilenceSeconds': 0, 'startRow': False})
        # 7.75 s is exactly picture 193.75: the picture at or before is 193 = 7.72 s.
        self.assertEqual(times(found), [193 * FRAME])

    def test_no_sound_says_why(self):
        found = suggest.suggest(make(pictures=10), {'sources': ['silence']})
        self.assertTrue(any('silence cannot be suggested' in note for note in found['notes']))


class EveryRule(unittest.TestCase):
    def test_every_n_minutes_on_pictures_snaps_to_pictures(self):
        signals = make(pictures=1500)
        found = suggest.suggest(signals, {'sources': ['every'], 'everyMinutes': 0.5, 'startRow': False})
        self.assertEqual(times(found), [0, 30 * NS])
        self.assertTrue(all(ns % FRAME == 0 for ns in times(found)))

    def test_equal_parts(self):
        found = suggest.suggest(make(pictures=1500), {'sources': ['every'], 'everyParts': 3, 'startRow': False})
        self.assertEqual(times(found), [0, 20 * NS, 40 * NS])
        self.assertEqual(found['rows'][1]['reasons'], ['Every part 2'])

    def test_a_step_that_would_make_far_too_many_chapters_is_refused(self):
        with self.assertRaises(ValueError):
            suggest.every_candidates(make(pictures=10), suggest.settings_from({'everyParts': 10_000}), 0, NS)


class Merging(unittest.TestCase):
    def test_two_sources_close_together_become_one_row_naming_both_and_the_confidence_rises(self):
        # A medium scene change at picture 100 (4.0 s) and a medium silence ending at 4.25 s + lead-in.
        signals = make(pictures=300, scene={100: 0.5}, levels=loud(1) + quiet(3.0) + loud(8))
        found = suggest.suggest(signals, {'sources': ['scene', 'silence'], 'gapSceneSeconds': 2, 'gapSilenceSeconds': 2,
                                          'startRow': False, 'silenceSeconds': 2.0})
        self.assertEqual(len(found['rows']), 1)
        row = found['rows'][0]
        self.assertEqual(row['sources'], ['scene', 'silence'])
        self.assertEqual(len(row['reasons']), 2)
        # Scene 0.5 is Medium, the 3 s silence is Medium (under twice the minimum): two sources raise it to High.
        self.assertEqual(row['confidence'], 'high')

    def test_sources_further_apart_than_the_gap_stay_separate(self):
        signals = make(pictures=600, scene={100: 0.5}, levels=loud(10) + quiet(3.0) + loud(8))
        found = suggest.suggest(signals, {'sources': ['scene', 'silence'], 'gapSceneSeconds': 2, 'gapSilenceSeconds': 2,
                                          'startRow': False})
        self.assertEqual(len(found['rows']), 2)
        self.assertEqual([row['confidence'] for row in found['rows']], ['medium', 'medium'])

    def test_about_n_keeps_the_strongest_that_respect_the_gap(self):
        scene = {10: 0.5, 30: 0.9, 50: 0.7, 70: 0.65}
        found = suggest.suggest(make(pictures=100, scene=scene),
                                {'sources': ['scene'], 'gapSceneSeconds': 0, 'startRow': False, 'aboutCount': 2})
        self.assertEqual(times(found), [30 * FRAME, 50 * FRAME])

    def test_the_every_marks_give_way_to_a_real_cut_near_them(self):
        signals = make(pictures=1000, scene={740: 0.9})
        found = suggest.suggest(signals, {'sources': ['scene', 'every'], 'everyMinutes': 0.5, 'gapSceneSeconds': 120,
                                          'startRow': False})
        # The 30 s mark (picture 750) is within the 7.5 s every-gap of the cut at picture 740 (29.6 s): one row.
        self.assertIn(740 * FRAME, times(found))
        self.assertNotIn(750 * FRAME, times(found))


class StartRowAndExisting(unittest.TestCase):
    def test_a_first_chapter_at_the_start_is_added(self):
        found = suggest.suggest(make(pictures=100, scene={50: 0.9}), {'sources': ['scene'], 'gapSceneSeconds': 0})
        self.assertEqual(times(found), [0, 50 * FRAME])
        self.assertEqual(found['rows'][0]['reasons'], ['Start of the file'])
        self.assertEqual(found['rows'][0]['confidence'], 'high')

    def test_not_added_when_a_suggestion_is_already_at_the_start(self):
        found = suggest.suggest(make(pictures=1500), {'sources': ['every'], 'everyMinutes': 0.5})
        self.assertEqual(rows(found, 'start'), [])
        self.assertEqual(times(found), [0, 30 * NS])

    def test_not_added_for_a_range_that_does_not_start_the_file(self):
        found = suggest.suggest(make(pictures=100, scene={50: 0.9}, start=10 * NS),
                                {'sources': ['scene'], 'gapSceneSeconds': 0})
        self.assertEqual(rows(found, 'start'), [])

    def test_the_start_row_can_be_switched_off(self):
        found = suggest.suggest(make(pictures=100, scene={50: 0.9}), {'sources': ['scene'], 'startRow': False})
        self.assertEqual(rows(found, 'start'), [])

    def test_a_row_near_an_existing_chapter_is_marked_and_not_ticked(self):
        scene = {50: 0.9, 80: 0.9}
        found = suggest.suggest(make(pictures=100, scene=scene),
                                {'sources': ['scene'], 'gapSceneSeconds': 0, 'startRow': False},
                                existing=[50 * FRAME + FRAME, 80 * FRAME + FRAME + 1])
        self.assertEqual([(row['alreadyChapter'], row['ticked']) for row in found['rows']], [(True, False), (False, True)])
        self.assertEqual(found['counts']['alreadyChapters'], 1)

    def test_without_pictures_ten_milliseconds_is_the_tolerance(self):
        signals = make(levels=loud(5) + quiet(3) + loud(5))
        base = {'sources': ['silence'], 'gapSilenceSeconds': 0, 'startRow': False}
        near = suggest.suggest(signals, base, existing=[round(7.75 * NS) + 10_000_000])
        far = suggest.suggest(signals, base, existing=[round(7.75 * NS) + 10_000_001])
        self.assertTrue(near['rows'][0]['alreadyChapter'])
        self.assertFalse(far['rows'][0]['alreadyChapter'])

    def test_only_high_and_medium_rows_are_ticked(self):
        found = suggest.suggest(make(pictures=100, scene={10: 0.40, 20: 0.35}),
                                {'sources': ['scene'], 'gapSceneSeconds': 0, 'startRow': False, 'showWeak': True})
        self.assertEqual([row['ticked'] for row in found['rows']], [True, False])


class RangeAndPartial(unittest.TestCase):
    def test_suggestions_outside_the_range_are_left_out(self):
        found = suggest.suggest(make(pictures=100, scene={10: 0.9, 50: 0.9, 90: 0.9}),
                                {'sources': ['scene'], 'gapSceneSeconds': 0, 'startRow': False,
                                 'rangeStartNs': 20 * FRAME, 'rangeEndNs': 60 * FRAME})
        self.assertEqual(times(found), [50 * FRAME])

    def test_a_partial_result_is_named_in_the_notes(self):
        found = suggest.suggest(make(pictures=100, scene={10: 0.9}, partial=True, until=41 * 60 * NS),
                                {'sources': ['scene'], 'startRow': False})
        self.assertTrue(any('first 41 min' in note for note in found['notes']), found['notes'])


class Naming(unittest.TestCase):
    def test_patterns_and_numbers(self):
        found = suggest.suggest(make(pictures=100, scene={10: 0.9, 20: 0.9}),
                                {'sources': ['scene'], 'gapSceneSeconds': 0, 'startRow': False,
                                 'pattern': 'Part {nn} of {nnn} ({n})'})
        self.assertEqual([row['name'] for row in found['rows']], ['Part 01 of 001 (1)', 'Part 02 of 002 (2)'])

    def test_numbers_follow_time_order_of_the_shown_rows(self):
        rows_ = [{'ns': 5}, {'ns': 1}, {'ns': 3}]
        suggest.name_rows(rows_, 'C{n}')
        self.assertEqual({row['ns']: row['name'] for row in rows_}, {1: 'C1', 3: 'C2', 5: 'C3'})


class Settings(unittest.TestCase):
    def test_defaults_are_the_planned_ones(self):
        s = suggest.settings_from({})
        self.assertEqual((s['sensitivity'], s['gapSceneSeconds'], s['gapSilenceSeconds'], s['silenceDb'],
                          s['silenceSeconds'], s['blackSeconds'], s['leadInSeconds'], s['showWeak']),
                         (0.40, 120.0, 30.0, -50.0, 2.0, 0.3, 0.25, False))

    def test_bad_values_are_refused_with_a_sentence(self):
        for bad in ({'sensitivity': float('nan')}, {'sensitivity': True}, {'sensitivity': '0.4'}, {'sensitivity': 5},
                    {'sensitivity': 0}, {'silenceDb': 3}, {'sources': ['scene', 'telepathy']}, {'sources': 'scene'},
                    {'blackAt': 'middle'}, {'aboutCount': 0}, {'aboutCount': 'x'},
                    {'rangeStartNs': -1}, {'pattern': 5}, {'maxRows': 0}, {'gapSceneSeconds': -1},
                    {'everyMinutes': 0}, {'blackPercent': 101}):
            with self.subTest(bad):
                with self.assertRaises(ValueError):
                    suggest.settings_from(bad)

    def test_unknown_names_and_a_missing_dict_are_ignored(self):
        self.assertEqual(suggest.settings_from({'nonsense': 1})['sensitivity'], 0.40)
        self.assertEqual(suggest.settings_from(None)['sensitivity'], 0.40)


def edition(**more):
    one = chapters.new_edition([chapters.new_chapter(0, [{'name': 'Old', 'language': 'en'}], 11)], True, 5)
    one.update(more)
    return one


class AddingRows(unittest.TestCase):
    def document(self, **more):
        return {'editions': [edition(**more)]}

    ROWS = [{'ns': 20 * NS, 'name': 'Two'}, {'ns': 10 * NS, 'name': 'One'}]

    def test_keep_adds_in_time_order_with_ends_and_fresh_uids(self):
        document = self.document()
        replaced = suggest.add_to_document(document, 0, self.ROWS, 'keep', 'en', end_ns=60 * NS)
        self.assertEqual(replaced, 0)
        top = document['editions'][0]['chapters']
        self.assertEqual([(c['start'], c['names'][0]['name']) for c in top], [(0, 'Old'), (10 * NS, 'One'), (20 * NS, 'Two')])
        self.assertIsNone(top[0]['end'], 'a chapter that was there keeps its own end')
        self.assertEqual([c['end'] for c in top[1:]], [20 * NS, 60 * NS])
        uids = [c['uid'] for c in top]
        self.assertEqual(len(set(uids)), 3)
        self.assertEqual(uids[0], 11)
        self.assertTrue(all(isinstance(uid, int) and uid > 0 for uid in uids))

    def test_replace_removes_the_old_ones_and_counts_them(self):
        document = self.document()
        self.assertEqual(suggest.add_to_document(document, 0, self.ROWS, 'replace', 'en', end_ns=60 * NS), 1)
        self.assertEqual([c['names'][0]['name'] for c in document['editions'][0]['chapters']], ['One', 'Two'])

    def test_inside_a_chapter_as_sub_chapters(self):
        document = self.document()
        document['editions'][0]['chapters'][0]['end'] = 40 * NS
        suggest.add_to_document(document, 0, self.ROWS, 'keep', 'en', parent_path=[0])
        children = document['editions'][0]['chapters'][0]['children']
        self.assertEqual([(c['start'], c['end']) for c in children], [(10 * NS, 20 * NS), (20 * NS, 40 * NS)])

    def test_an_ordered_set_is_refused_with_the_reason(self):
        with self.assertRaises(ValueError) as error:
            suggest.add_to_document(self.document(ordered=True), 0, self.ROWS)
        self.assertIn('Generate Edition from Chapter Filter', str(error.exception))

    def test_a_linked_set_is_refused_with_the_read_only_reason(self):
        with self.assertRaises(ValueError) as error:
            suggest.add_to_document(self.document(readOnly=True), 0, self.ROWS)
        self.assertEqual(str(error.exception), chapters.READ_ONLY_REASON)

    def test_nothing_changes_when_a_request_is_refused(self):
        document = self.document()
        before = copy.deepcopy(document)
        for call in (lambda: suggest.add_to_document(document, 5, self.ROWS),
                     lambda: suggest.add_to_document(document, 0, self.ROWS, 'merge'),
                     lambda: suggest.add_to_document(document, 0, self.ROWS, parent_path=[9]),
                     lambda: suggest.add_to_document(document, 0, [{'ns': True, 'name': 'x'}]),
                     lambda: suggest.add_to_document(document, 0, [{'ns': -1, 'name': 'x'}]),
                     lambda: suggest.add_to_document(document, 0, [{'ns': 1, 'name': 5}]),
                     lambda: suggest.add_to_document(document, True, self.ROWS)):
            with self.assertRaises(ValueError):
                call()
        self.assertEqual(document, before)

    def test_the_result_passes_the_ordinary_check(self):
        document = {'editions': [chapters.new_edition([], True, 5)]}
        found = suggest.suggest(make(pictures=500, scene={100: 0.9, 300: 0.9}),
                                {'sources': ['scene'], 'gapSceneSeconds': 0})
        suggest.add_to_document(document, 0, found['rows'], 'keep', 'en', end_ns=500 * FRAME)
        problems = chapters.check(document, 'mkv', duration=500 * FRAME, frame_ns=FRAME,
                                  frame_times=[index * FRAME for index in range(500)])
        self.assertEqual([p for p in problems if p['level'] == 'error'], [])
        self.assertNotIn('not-on-a-frame', [p['code'] for p in problems])


class JobAndLimits(unittest.TestCase):
    def test_a_job_that_is_not_an_object_or_has_no_key_is_refused(self):
        for job in ([], 'x', {}, {'cache': '/x', 'key': 'a/b'}, {'cache': '/x', 'key': 5}, {'cache': 5, 'key': 'ab'}):
            with self.assertRaises(ValueError):
                suggest.suggest_job(job)

    def test_bad_existing_times_are_refused(self):
        for existing in ('x', [True], ['a'], [1.5]):
            with self.assertRaises(ValueError):
                suggest.suggest_job({'cache': '/nowhere', 'key': 'abc', 'existing': existing})

    def test_a_missing_store_gets_a_plain_sentence(self):
        with self.assertRaises(ValueError) as error:
            suggest.suggest_job({'cache': '/nowhere', 'key': 'abc'})
        self.assertIn('Analyse the file again', str(error.exception))

    def test_a_two_hour_film_is_fast(self):
        import time
        pictures = 180_000
        scene = {index: 0.5 for index in range(1000, pictures, 1500)}
        signals = make(pictures=pictures, scene=scene, levels=loud(7200))
        started = time.monotonic()
        found = suggest.suggest(signals, {'sources': ['scene', 'black', 'silence'], 'gapSceneSeconds': 5})
        self.assertLess(time.monotonic() - started, 5)
        self.assertGreater(len(found['rows']), 50)

    def test_the_module_is_python_3_9_syntax(self):
        import ast
        for name in ('chapter_signals.py', 'chapter_suggest.py'):
            ast.parse((ROOT / 'src' / name).read_text(encoding='utf-8'), feature_version=(3, 9))


if __name__ == '__main__':
    unittest.main()
