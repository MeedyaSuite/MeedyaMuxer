# The rules of Suggest Chapters on hand-made signal arrays, with no media at all (#294, package S3).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Every rule, the edges at exact thresholds, the caps, exact picture times, naming, the refusal of ordered and linked
sets, and adding rows as Keep or Replace. Pure functions only: nothing here opens a file or starts a program."""
# copy.deepcopy makes an independent copy of a document to prove a refused request changed nothing.
import copy
from srclayout import src_folder  # which src/ folder holds a file name (D-440)
import random
from bisect import bisect_left
# Path builds the repository root path used to find src/.
from pathlib import Path
# sys.path is edited below so the product modules import from src/.
import sys
# unittest supplies TestCase and the runner.
import unittest

# Repository root.
ROOT = Path(__file__).resolve().parents[1]
# src/ holds chapter_signals, chapter_suggest and chapters. No media or tools are needed for this file.
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
# The module that defines the Signals objects, which make() builds by hand.
import chapter_signals
# The module under test, imported as suggest.
import chapter_suggest as suggest
# The chapter document model, used by the add-to-document tests.
import chapters

# Nanoseconds per second.
NS = 1_000_000_000
# One picture at 25 pictures a second lasts 40 ms (40,000,000 ns); all the hand-made signals use it.
FRAME = 40_000_000


# Helper: build a hand-made Signals object (the same type the analysis stores) with no media involved, so each rule
# can be tested on exact numbers.
def make(pictures=0, scene=None, black=None, levels=None, signature=None, start=0, rate=0, partial=False,
         frame=FRAME, until=None, shift=True):
    """Signals with `pictures` pictures 40 ms apart (25 a second); `scene` and `black` are {picture: value};
    `levels` is a list of dB values, 10 ms each; `signature` is {picture: grey value} (a flat picture). Unless `shift`
    is off, the grey changes by 40 at every scene key, so that a scene change really looks like a cut."""
    # Picture time stamps in ns, evenly spaced from `start`.
    times = [start + index * frame for index in range(pictures)]
    # Scene score per picture: the value given for that picture, else 0.0.
    values = [(scene or {}).get(index, 0.0) for index in range(pictures)]
    # Black percentage per picture: the value given, else 0.
    blacks = [(black or {}).get(index, 0) for index in range(pictures)]
    # The picture signature: 144 bytes per picture, each picture one flat grey value.
    grey = bytearray()
    # The pictures that have a scene score, in order.
    cuts = sorted(scene or {})
    # For each picture decide its grey value.
    for index in range(pictures):
        # Base grey is 100 plus (40 x the number of scene keys at or before this picture) modulo 100, so each scene key steps the
        # grey and really looks like a cut; shift=False keeps the grey constant at 100.
        base = 100 + (40 * sum(1 for cut in cuts if cut <= index) if shift else 0) % 100
        # Use the explicit grey for this picture if given, repeated 144 times (one flat picture).
        grey += bytes([(signature or {}).get(index, base)]) * 144
    # Header fields the rules read: range start, picture spacing, whether pictures exist, total duration (the longer of the pictures and the 10 ms sound steps), sound rate and the partial flag.
    header = {'startNs': start, 'frameNs': frame if pictures else None, 'hasPictures': bool(pictures),
              'duration': start + max(pictures * frame, len(levels or []) * 10_000_000), 'soundRate': rate,
              'partial': partial}
    # Optionally record how far a partial analysis got, for pictures and for sound.
    if until is not None:
        # A partial analysis records how far pictures and sound got, as nanoseconds, so notes can say 'first 41 min'.
        header.update(pictureUntilNs=until, soundUntilNs=until)
    # The analysed range ends at the duration.
    header['endNs'] = header['duration']
    # Pack everything in the real Signals type; list() copies the levels.
    return chapter_signals.Signals(header, times, values, blacks, bytes(grey), list(levels or []))


# Helper: suggest() with the D-345 edge rule switched off unless a test sets it, because these hand-made files are seconds long and
# the older rules are tested on their own; the EdgeRule tests below call suggest.suggest directly with the real default.
def plain(signals, settings=None, existing=()):
    # The caller's settings win over the switched-off edge rule.
    return suggest.suggest(signals, dict({'edgeSeconds': 0}, **(settings or {})), existing)


# Helper: sound levels for `seconds` of near silence (-90 dB), one value per 10 ms.
def quiet(seconds, level=-90.0):
    # One level value per 10 ms (100 a second); round() avoids a float like 299.99999 giving a short list.
    return [level] * round(seconds * 100)


# Helper: sound levels for `seconds` of ordinary sound (-20 dB), one value per 10 ms.
def loud(seconds, level=-20.0):
    # Same shape as quiet(): one value per 10 ms, at the louder level.
    return [level] * round(seconds * 100)


# Helper: the suggested rows, optionally only those that came from one source (scene, black, silence, every, start).
def rows(result, source=None):
    # Keep every row, or only rows whose source list names the wanted source.
    return [row for row in result['rows'] if source is None or source in row['sources']]


# Helper: the start times (ns) of those rows, in row order.
def times(result, source=None):
    # Just the start times in nanoseconds, in row order, so tests can compare lists.
    return [row['ns'] for row in rows(result, source)]


# Setting that turns off the automatic first chapter at the start of the file. NOTE: not used in this file.
NO_START = {'startRow': False}


# SceneRule protects the picture-change rule: a score at the sensitivity is a suggestion, scores down to three quarters of
# it are weak, the time is the exact picture time, flashes are not cuts, the minimum gap keeps the strongest, and the
# caps keep the strongest and say so.
class SceneRule(unittest.TestCase):
    # Helper: 100 pictures with the given {picture: score}, scene source only, no minimum gap and no start row, plus any
    # setting overrides.
    def run_scene(self, scene, **settings):
        # Hand-made signals with 100 pictures and the given scene scores.
        signals = make(pictures=100, scene=scene)
        # Merge the defaults (scene only, no gap, no start row) with the caller's overrides; dict(base, **settings) lets settings win.
        return plain(signals, dict({'sources': ['scene'], 'gapSceneSeconds': 0, 'startRow': False}, **settings))

    # Scenario: scores 0.40 (equal to the default sensitivity), 0.39 and 0.30 (three quarters of it). Only 0.40 is shown; the
    # other two are counted as hidden weak and shown, as low confidence, with showWeak. Failure means the threshold edge moved.
    def test_a_score_at_the_sensitivity_is_a_suggestion_and_just_below_is_weak(self):
        # 0.40 sits exactly at the default sensitivity (counts as a suggestion), 0.39 just below, 0.30 is three quarters of it.
        found = self.run_scene({10: 0.40, 30: 0.39, 50: 0.30})
        # Only the 0.40 picture (picture 10) is shown.
        self.assertEqual(times(found), [10 * FRAME])
        # Two weak candidates were hidden and counted.
        self.assertEqual(found['counts']['hiddenWeak'], 2)
        # The same signals with weak rows shown.
        shown = self.run_scene({10: 0.40, 30: 0.39, 50: 0.30}, showWeak=True)
        # With weak rows shown, all three candidates appear in time order.
        self.assertEqual(times(shown), [10 * FRAME, 30 * FRAME, 50 * FRAME])
        # 0.40 is medium; the two weak ones are low.
        self.assertEqual([row['confidence'] for row in shown['rows']], ['medium', 'low', 'low'])

    # Scenario: a score of 0.2999 is under three quarters of 0.40, so it is not even a weak candidate. Failure means noise would
    # appear when weak rows are shown.
    def test_a_score_below_three_quarters_of_the_sensitivity_is_not_a_candidate(self):
        # Even with weak rows shown, 0.2999 is under 0.30 (three quarters of 0.40).
        shown = self.run_scene({10: 0.2999}, showWeak=True)
        # Below three quarters of the sensitivity there is no candidate at all, so nothing is listed.
        self.assertEqual(times(shown), [])

    # Scenario: 0.60 is high confidence and 0.59 is medium. Failure means the confidence bands moved.
    def test_confidence_bands_are_set_by_the_score(self):
        # Two scores either side of the high band edge.
        found = self.run_scene({10: 0.60, 20: 0.59}, showWeak=True)
        # 0.60 high, 0.59 medium.
        self.assertEqual([row['confidence'] for row in found['rows']], ['high', 'medium'])

    # Scenario: a strong score on picture 7 must be suggested at exactly picture 7's time with a reason that names the
    # strength and score. Failure means chapters would not sit on the picture where the cut happens.
    def test_the_time_is_the_exact_time_of_the_picture(self):
        # One strong score on picture 7.
        found = self.run_scene({7: 0.9})
        # The row time is picture 7's own time, 7 frames of 40 ms.
        self.assertEqual(times(found), [7 * FRAME])
        # The reason text names the strength and score.
        self.assertIn('Scene change, strong (0.90)', found['rows'][0]['reasons'])

    # Scenario: picture 10 is bright white (grey 250) between grey 100 pictures, a one-picture flash. It must not be
    # suggested normally; with showWeak it appears as low confidence, 'Possible flash', and is counted. Failure means camera
    # flashes become chapters.
    def test_a_flash_is_not_a_cut_and_is_low(self):
        # Picture 9 and picture 13 look the same (grey 100), picture 10 is white: a flash.
        # Scene score 1.0 at picture 10, grey 250 only there, and no automatic grey steps (shift=False).
        signals = make(pictures=40, scene={10: 1.0}, signature={10: 250}, shift=False)
        # Settings: scene source only, no gap, no start row.
        base = {'sources': ['scene'], 'gapSceneSeconds': 0, 'startRow': False}
        # By default a low-confidence row is hidden, so the list is empty.
        self.assertEqual(rows(plain(signals, base)), [])
        # The same signals with showWeak on, to reveal the hidden row.
        shown = plain(signals, dict(base, showWeak=True))
        # The shown row has low confidence, because it is a possible flash.
        self.assertEqual([row['confidence'] for row in shown['rows']], ['low'])
        # The reason says why confidence is low.
        self.assertIn('Possible flash', shown['rows'][0]['reasons'][0])
        # The flash is counted.
        self.assertEqual(shown['counts']['flashes'], 1)

    # Scenario: from picture 10 on every picture is a different grey (200), so the picture three later differs from the one
    # before the change; the change is a real cut and is suggested. Failure means real cuts are discarded as flashes.
    def test_a_real_cut_is_not_a_flash(self):
        # Everything from picture 10 on is a different grey, so the picture three later differs from the one before.
        # Pictures 10 to 39 all have grey 200.
        signature = {index: 200 for index in range(10, 40)}
        # A single cut at picture 10 followed by a lasting grey change; shift=False stops make() adding grey steps of its own.
        found = plain(make(pictures=40, scene={10: 0.9}, signature=signature, shift=False),
                                {'sources': ['scene'], 'gapSceneSeconds': 0, 'startRow': False})
        # Because the grey stays changed, this is a real cut and the row is kept at picture 10.
        self.assertEqual(times(found), [10 * FRAME])

    # Scenario: a change whose picture 13 differs from picture 9 by a mean of 9 grey levels is a flash; a difference of exactly
    # 10 is a real cut. Failure means the flash distance threshold moved by one.
    def test_the_flash_distance_edge(self):
        # Mean absolute difference between picture 9 (grey 100) and picture 13: exactly 10 is not under 10.
        # Settings: scene source only, no gap, no start row.
        base = {'sources': ['scene'], 'gapSceneSeconds': 0, 'startRow': False}
        # Pictures 10 to 13 are grey 109, so the difference from picture 9 (grey 100) is 9.
        under = make(pictures=40, scene={10: 0.9}, signature={13: 109, 10: 109, 11: 109, 12: 109}, shift=False)
        # Same with grey 110: a difference of exactly 10.
        edge = make(pictures=40, scene={10: 0.9}, signature={13: 110, 10: 110, 11: 110, 12: 110}, shift=False)
        # Difference 9: treated as a flash, nothing suggested.
        self.assertEqual(rows(plain(under, base)), [])
        # Difference 10: a real cut at picture 10.
        self.assertEqual(times(plain(edge, base)), [10 * FRAME])

    # Scenario: cuts at pictures 10, 20 and 60 with a 0.4 s minimum gap (10 pictures). Pictures 10 and 20 are exactly 0.4 s
    # apart so both stay; at 0.41 s the weaker of the two goes. Failure means the gap edge moved or the strongest is not kept.
    def test_the_minimum_gap_keeps_the_strongest_and_two_chapters_exactly_a_gap_apart_both_stay(self):
        # Scores for pictures 10, 20 and 60.
        # Scores for pictures 10, 20 and 60 (0.4 s, 0.8 s and 2.4 s).
        scene = {10: 0.7, 20: 0.9, 60: 0.8}
        # Cuts at pictures 10, 20 and 60 with a 0.4 s minimum gap.
        found = plain(make(pictures=100, scene=scene),
                                {'sources': ['scene'], 'gapSceneSeconds': 0.4, 'startRow': False})
        # 10 and 20 are 0.4 s apart: both stay. 60 is far.
        self.assertEqual(times(found), [10 * FRAME, 20 * FRAME, 60 * FRAME])
        # A slightly larger gap of 0.41 s: 10 and 20 now conflict.
        closer = plain(make(pictures=100, scene=scene),
                                 {'sources': ['scene'], 'gapSceneSeconds': 0.41, 'startRow': False})
        # The 0.41 s gap exceeds the 0.4 s between pictures 10 and 20, so only the stronger one (picture 20) stays.
        self.assertEqual(times(closer), [20 * FRAME, 60 * FRAME])

    # Scenario: a file with sound but no pictures, asked for scene and black rules. Only the start-of-file row exists and a note
    # says there are no pictures. Failure means the user would get silent emptiness with no explanation.
    def test_no_pictures_says_why(self):
        # Sound but no pictures, asked for the picture-based rules.
        found = plain(make(levels=loud(5)), {'sources': ['scene', 'black']})
        # The only row is the start-of-file row.
        self.assertEqual(found['rows'][0]['reasons'], ['Start of the file'])
        # A note explains the missing pictures.
        self.assertTrue(any('no pictures' in note for note in found['notes']))

    # Scenario: 39 candidates with increasing strength and maxCandidates 5. Only the five strongest (pictures 35 to 39) remain
    # and a note says so. Failure means huge files are not limited or the wrong candidates are dropped.
    def test_the_candidate_cap_keeps_the_strongest_and_says_so(self):
        # Scores rise from 0.501 to 0.539 with the picture number.
        scene = {index: 0.5 + index / 1000 for index in range(1, 40)}
        # Candidates that rise in strength with the picture number, capped at five.
        found = plain(make(pictures=60, scene=scene),
                                {'sources': ['scene'], 'gapSceneSeconds': 0, 'startRow': False, 'maxCandidates': 5})
        # Cap of five rows applied.
        self.assertEqual(len(found['rows']), 5)
        # The five strongest are the highest-numbered pictures 35 to 39.
        self.assertEqual(times(found), sorted(index * FRAME for index in range(35, 40)))
        # A note must tell the user that only the strongest were kept.
        self.assertTrue(any('only the strongest' in note for note in found['notes']))

    # Scenario: the same 39 candidates with maxRows 3. Exactly 3 rows remain and a note says only the strongest are shown.
    # Failure means the row limit is ignored or silent.
    def test_the_row_cap_keeps_the_strongest_and_says_so(self):
        # Same rising scores.
        scene = {index: 0.5 + index / 1000 for index in range(1, 40)}
        # The same rising candidates, now limited by maxRows rather than maxCandidates.
        found = plain(make(pictures=60, scene=scene),
                                {'sources': ['scene'], 'gapSceneSeconds': 0, 'startRow': False, 'maxRows': 3})
        # Cap of three rows applied.
        self.assertEqual(len(found['rows']), 3)
        # The cap is reported in the notes too.
        self.assertTrue(any('only the strongest' in note for note in found['notes']))


# BlackRule protects the black-picture rule: a chapter goes on the first picture after a black run (or at its start on
# request), the minimum length and black share thresholds are exact, black that runs to the end gives nothing, and silence
# alongside the black raises confidence.
class BlackRule(unittest.TestCase):
    # Helper: 100 pictures with the given {picture: black percent} (and optional sound levels), black source only.
    def run_black(self, black, levels=None, pictures=100, **settings):
        # Hand-made signals with the black-picture map and optional sound levels.
        signals = make(pictures=pictures, black=black, levels=levels)
        # Black source only, no gap, no start row, plus the caller's overrides.
        return plain(signals, dict({'sources': ['black'], 'gapSceneSeconds': 0, 'startRow': False}, **settings))

    # Helper: a black map saying pictures first..last are 100 percent black.
    def run_of(self, first, last):
        # Dictionary comprehension: every picture from first to last (inclusive, hence the +1) is 100 percent black.
        return {index: 100 for index in range(first, last + 1)}

    # Scenario: pictures 20 to 39 are black (0.8 s). The chapter is at picture 40, the reason is 'Black 0.8 s' and confidence
    # is medium. Failure means chapters land inside black or the reason text changes.
    def test_the_chapter_goes_on_the_first_picture_after_the_run(self):
        # Pictures 20 to 39 are black.
        found = self.run_black(self.run_of(20, 39))
        # The chapter is on the first picture after the run (picture 40).
        self.assertEqual(times(found), [40 * FRAME])
        # Twenty pictures of 40 ms is 0.8 s.
        self.assertEqual(found['rows'][0]['reasons'], ['Black 0.8 s'])
        # Black alone is medium confidence.
        self.assertEqual(found['rows'][0]['confidence'], 'medium')

    # Scenario: with blackAt='start' the chapter goes on picture 20, the first black picture. Failure means the setting is ignored.
    def test_at_the_start_of_the_black_on_request(self):
        # Ask for the chapter at the start of the black.
        found = self.run_black(self.run_of(20, 39), blackAt='start')
        # On the first black picture.
        self.assertEqual(times(found), [20 * FRAME])

    # Scenario: the default minimum black length is 0.3 s. Eight black pictures (0.32 s) count, seven (0.28 s) do not, and
    # lowering blackSeconds to 0.28 makes seven count. Failure means the length edge moved.
    def test_the_minimum_length_edge(self):
        # 0.3 s is 7.5 pictures at 40 ms; 8 pictures last 0.32 s, 7 last 0.28 s.
        # Eight black pictures (0.32 s): suggested at picture 28.
        self.assertEqual(times(self.run_black(self.run_of(20, 27))), [28 * FRAME])
        # Seven black pictures (0.28 s): too short.
        self.assertEqual(times(self.run_black(self.run_of(20, 26))), [])
        # Seven pictures with the minimum lowered to 0.28 s: suggested.
        self.assertEqual(times(self.run_black(self.run_of(20, 26), blackSeconds=0.28)), [27 * FRAME])

    # Scenario: pictures that are 97 percent black are not black enough by default (98) but are with blackPercent=97. Failure
    # means the share threshold or its setting is wrong.
    def test_the_black_share_edge(self):
        # Pictures 20 to 39 are 97 percent black.
        near = {index: 97 for index in range(20, 40)}
        # 97 percent is below the default 98.
        self.assertEqual(times(self.run_black(near)), [])
        # 97 percent passes when the setting is 97.
        self.assertEqual(times(self.run_black(near, blackPercent=97)), [40 * FRAME])

    # Scenario: the black run is the last 20 pictures, so there is no picture after it to put a chapter on. Nothing is
    # suggested. Failure means a chapter would be placed past the end of the file.
    def test_black_that_runs_to_the_end_has_nothing_after_it(self):
        # Black to the last picture: nothing after it.
        self.assertEqual(times(self.run_black(self.run_of(80, 99))), [])

    # Scenario: black pictures 20 to 39 (0.8 to 1.6 s) with sound silent from 0.7 s to 1.7 s. Confidence is high and the reason
    # says both. Failure means a black-plus-silence break is not rated as the strongest evidence.
    def test_black_with_silence_is_high(self):
        # The run is pictures 20 to 39 = 0.8 to 1.6 s; the sound is silent from 0.7 s to 1.7 s.
        # Sound: 0.7 s loud, 1.0 s silent, 2.3 s loud.
        levels = loud(0.7) + quiet(1.0) + loud(2.3)
        # Black run with the sound levels above.
        found = self.run_black(self.run_of(20, 39), levels=levels)
        # The start row is high confidence.
        self.assertEqual(found['rows'][0]['confidence'], 'high')
        # Both facts appear in the reason.
        self.assertEqual(found['rows'][0]['reasons'], ['Black 0.8 s and silence 0.8 s'])

    # Scenario: silence covering exactly half the black run counts (high); just under half (0.39 of 0.8 s) does not (medium).
    # Failure means the half-run edge moved.
    def test_silence_over_exactly_half_the_run_counts_and_just_under_does_not(self):
        # Run is 0.8 s long; 0.4 s of it silent is half.
        # 0.4 s silence inside the run (which starts at 0.8 s).
        half = loud(0.8) + quiet(0.4) + loud(2.8)
        # Silence of 0.39 s: just under half of 0.8 s.
        just_under = loud(0.8) + quiet(0.39) + loud(2.81)
        # Half is enough: high.
        self.assertEqual(self.run_black(self.run_of(20, 39), levels=half)['rows'][0]['confidence'], 'high')
        # Just under half is not: medium.
        self.assertEqual(self.run_black(self.run_of(20, 39), levels=just_under)['rows'][0]['confidence'], 'medium')


# SilenceRule protects the silence rule: a chapter goes at the end of a long enough quiet stretch less a lead-in, with
# exact length and level edges, the lead-in never more than half the silence, no suggestion when silence runs to the end,
# start offsets, confidence by length, whole-sample times for sound-only files and picture snapping.
class SilenceRule(unittest.TestCase):
    # Helper: build signals from sound levels (taking start and rate out of the settings for the signal itself) and run the
    # silence rule only with no minimum gap and no start row.
    def run_silence(self, levels, **settings):
        # Pull start and rate out of the settings (pop removes them) and give them to make(); the rest go to suggest().
        signals = make(levels=levels, **{key: settings.pop(key) for key in ('start', 'rate') if key in settings})
        # Silence source only, no gap, no start row, plus the remaining overrides.
        return plain(signals, dict({'sources': ['silence'], 'gapSilenceSeconds': 0, 'startRow': False}, **settings))

    # Scenario: 5 s loud, 3 s silent, 5 s loud. Silence ends at 8 s; with the 0.25 s lead-in the chapter is at 7.75 s and the
    # reason is 'Silence 3.0 s'. Failure means chapters land after the sound has already started.
    def test_the_chapter_goes_at_the_end_of_the_silence_less_the_lead_in(self):
        # 5 s of sound, 3 s of silence, 5 s of sound.
        found = self.run_silence(loud(5) + quiet(3) + loud(5))
        # 8.0 s silence end minus the 0.25 s lead-in.
        self.assertEqual(times(found), [round(7.75 * NS)])
        # The reason states the silence length.
        self.assertEqual(found['rows'][0]['reasons'], ['Silence 3.0 s'])

    # Scenario: the default minimum silence is 2.0 s. Exactly 2.0 s counts, 1.99 s does not, and lowering silenceSeconds to
    # 1.99 makes it count. Failure means the length edge moved.
    def test_the_minimum_length_edge(self):
        # Exactly 2.0 s (the default minimum) counts.
        self.assertEqual(len(times(self.run_silence(loud(5) + quiet(2.0) + loud(5)))), 1)
        # 1.99 s is too short.
        self.assertEqual(times(self.run_silence(loud(5) + quiet(1.99) + loud(5))), [])
        # Lowering the minimum to 1.99 s makes it count.
        self.assertEqual(len(times(self.run_silence(loud(5) + quiet(1.99) + loud(5), silenceSeconds=1.99))), 1)

    # Scenario: a level of exactly -50 dB is not silent (it must be strictly quieter), -50.1 is, and raising silenceDb to -49
    # makes -50 silent. Failure means the level threshold edge moved.
    def test_the_level_edge_is_strictly_quieter(self):
        # -50.0 is not strictly quieter than -50.
        self.assertEqual(times(self.run_silence(loud(5) + quiet(3, -50.0) + loud(5))), [])
        # -50.1 is quiet enough.
        self.assertEqual(len(times(self.run_silence(loud(5) + quiet(3, -50.1) + loud(5)))), 1)
        # With the limit raised to -49 dB, -50 is quiet enough.
        self.assertEqual(len(times(self.run_silence(loud(5) + quiet(3, -50.0) + loud(5), silenceDb=-49))), 1)

    # Scenario: a 0.4 s silence with a 10 s lead-in setting gives a chapter 0.2 s before its end (5.2 s), not before its
    # start; a lead-in of 0 puts it exactly at the silence end (8 s). Failure means chapters can be placed before the silence.
    def test_the_lead_in_is_never_more_than_half_the_silence(self):
        # Silence from 5.0 to 5.4 s with a huge lead-in.
        found = self.run_silence(loud(5) + quiet(0.4) + loud(5), silenceSeconds=0.4, leadInSeconds=10)
        # Half the 0.4 s silence before its end, not 10 s.
        self.assertEqual(times(found), [round(5.2 * NS)])
        # A lead-in of zero.
        none = self.run_silence(loud(5) + quiet(3) + loud(5), leadInSeconds=0)
        # Exactly at the end of the silence.
        self.assertEqual(times(none), [8 * NS])

    # Scenario: the file ends in silence, so no chapter follows it. Nothing is suggested.
    def test_a_silence_that_runs_to_the_end_has_nothing_after_it(self):
        # Ends in silence: nothing after it.
        self.assertEqual(times(self.run_silence(loud(5) + quiet(3))), [])

    # Scenario: the file starts with 3 s of silence; the chapter goes where sound begins, 0.25 s early (2.75 s). Failure means
    # intros after a quiet start are missed.
    def test_a_silence_at_the_start_marks_where_sound_begins(self):
        # Silence first, then sound.
        found = self.run_silence(quiet(3) + loud(5))
        # 3.0 s minus the 0.25 s lead-in.
        self.assertEqual(times(found), [round(2.75 * NS)])

    # Scenario: the same silence in an analysis that starts at 100 s; the time is 107.75 s. Failure means range offsets are lost.
    def test_a_range_that_does_not_start_at_zero_offsets_the_times(self):
        # Same sound, analysis range starting at 100 s.
        found = self.run_silence(loud(5) + quiet(3) + loud(5), start=100 * NS)
        # 100 s plus 7.75 s.
        self.assertEqual(times(found), [round(107.75 * NS)])

    # Scenario: a 4.0 s silence (twice the 2.0 s minimum) is high; a 3.9 s one is medium. Failure means the confidence edge moved.
    def test_confidence_is_high_when_twice_the_minimum(self):
        # A 4.0 s and a 3.9 s silence.
        found = self.run_silence(loud(5) + quiet(4.0) + loud(3) + quiet(3.9) + loud(3))
        # Twice the 2.0 s minimum is high; 3.9 s is medium.
        self.assertEqual([row['confidence'] for row in found['rows']], ['high', 'medium'])

    # Scenario: a sound-only file at 44,100 samples a second. The time must be a whole number of samples and within 30 us of
    # 7.75 s. Failure means chapter times in sound files could fall between samples.
    def test_a_sound_only_time_is_a_whole_sample(self):
        # Sound-only file with a 44,100 samples-a-second rate.
        found = self.run_silence(loud(5) + quiet(3) + loud(5), rate=44100)
        # The suggested time.
        ns = found['rows'][0]['ns']
        # ns x rate divided by one billion is a whole number of samples when the remainder is zero.
        self.assertEqual((ns * 44100) % NS, 0)
        # Close to 7.75 s (a sample is 22.7 us).
        self.assertAlmostEqual(ns / NS, 7.75, delta=0.00003)

    # Scenario: with pictures, the 7.75 s time is moved to the picture at or before it: picture 193 (7.72 s). Failure means
    # chapters would not be on a picture.
    def test_with_pictures_the_time_is_the_picture_at_or_before_it(self):
        # 400 pictures (16 s) and the same sound.
        signals = make(pictures=400, levels=loud(5) + quiet(3) + loud(5))
        # Silence rule only, so only the silence-based time is tested.
        found = plain(signals, {'sources': ['silence'], 'gapSilenceSeconds': 0, 'startRow': False})
        # 7.75 s is exactly picture 193.75: the picture at or before is 193 = 7.72 s.
        # Picture 193 is at 7.72 s.
        self.assertEqual(times(found), [193 * FRAME])

    # Scenario: pictures but no sound, silence requested: a note must say silence cannot be suggested. Failure means an empty
    # answer with no reason.
    def test_no_sound_says_why(self):
        # Ten pictures and no sound at all.
        found = plain(make(pictures=10), {'sources': ['silence']})
        # A note explains why nothing was suggested.
        self.assertTrue(any('silence cannot be suggested' in note for note in found['notes']))


# EveryRule protects the regular-interval rule (every N minutes, or in equal parts): times snap to pictures, and absurd
# steps are refused.
class EveryRule(unittest.TestCase):
    # Scenario: 1500 pictures (60 s), a mark every 0.5 minutes. Marks are at 0 and 30 s, both on picture boundaries.
    # Failure means interval marks fall between pictures.
    def test_every_n_minutes_on_pictures_snaps_to_pictures(self):
        # 1500 pictures of 40 ms is 60 seconds.
        signals = make(pictures=1500)
        # A mark every half minute.
        found = plain(signals, {'sources': ['every'], 'everyMinutes': 0.5, 'startRow': False})
        # Marks at 0 s and 30 s.
        self.assertEqual(times(found), [0, 30 * NS])
        # Every time is a whole number of pictures.
        self.assertTrue(all(ns % FRAME == 0 for ns in times(found)))

    # Scenario: three equal parts of 60 s give marks at 0, 20 and 40 s with the reason 'Every part 2' on the second. Failure means
    # the division or the reason text is wrong.
    def test_equal_parts(self):
        # Three equal parts of a 60 s file.
        found = plain(make(pictures=1500), {'sources': ['every'], 'everyParts': 3, 'startRow': False})
        # Part starts at 0, 20 and 40 s.
        self.assertEqual(times(found), [0, 20 * NS, 40 * NS])
        # The second part is named as such.
        self.assertEqual(found['rows'][1]['reasons'], ['Every part 2'])

    # Scenario: 10,000 equal parts must raise ValueError. Failure means a setting could produce an unusable number of chapters.
    def test_a_step_that_would_make_far_too_many_chapters_is_refused(self):
        # assertRaises passes only if the block raises ValueError.
        with self.assertRaises(ValueError):
            # Ask for 10,000 parts of a 10-picture file.
            suggest.every_candidates(make(pictures=10), suggest.settings_from({'everyParts': 10_000}), 0, NS)


# Merging protects how suggestions from different sources combine: close ones become one row naming both with a higher
# confidence, distant ones stay apart, 'about N' keeps the strongest that respect the gap, and every-N marks give way to a
# real cut.
class Merging(unittest.TestCase):
    # Scenario: a medium scene change at picture 100 (4.0 s) and a medium 3 s silence ending near it. They merge into one row
    # with both sources and two reasons, confidence rising to high. Failure means duplicates appear or agreement is not rewarded.
    def test_two_sources_close_together_become_one_row_naming_both_and_the_confidence_rises(self):
        # A medium scene change at picture 100 (4.0 s) and a medium silence ending at 4.25 s + lead-in.
        # Scene 0.5 at 4.0 s and sound silent from 1 s to 4 s.
        signals = make(pictures=300, scene={100: 0.5}, levels=loud(1) + quiet(3.0) + loud(8))
        # Scene and silence sources both on, with 2 s merge gaps.
        found = plain(signals, {'sources': ['scene', 'silence'], 'gapSceneSeconds': 2, 'gapSilenceSeconds': 2,
                                          'startRow': False, 'silenceSeconds': 2.0})
        # One merged row.
        self.assertEqual(len(found['rows']), 1)
        # The merged row.
        row = found['rows'][0]
        # It names both sources.
        self.assertEqual(row['sources'], ['scene', 'silence'])
        # And keeps both reasons.
        self.assertEqual(len(row['reasons']), 2)
        # Scene 0.5 is Medium, the 3 s silence is Medium (under twice the minimum): two sources raise it to High.
        self.assertEqual(row['confidence'], 'high')

    # Scenario: the scene change (4.0 s) and the silence (ending near 13 s) are further apart than the 2 s gap, so two
    # separate medium rows remain. Failure means distant events are wrongly merged.
    def test_sources_further_apart_than_the_gap_stay_separate(self):
        # A scene change at picture 100 (4.0 s) and silence from 10 s to 13 s, far apart.
        signals = make(pictures=600, scene={100: 0.5}, levels=loud(10) + quiet(3.0) + loud(8))
        # Same two sources and 2 s gaps; the events are 9 s apart, so they stay separate.
        found = plain(signals, {'sources': ['scene', 'silence'], 'gapSceneSeconds': 2, 'gapSilenceSeconds': 2,
                                          'startRow': False})
        # Two separate rows.
        self.assertEqual(len(found['rows']), 2)
        # Neither is boosted.
        self.assertEqual([row['confidence'] for row in found['rows']], ['medium', 'medium'])

    # Scenario: four candidates, aboutCount=2: the two strongest (pictures 30 and 50 with 0.9 and 0.7) remain. Failure means
    # the target count picks the wrong rows.
    def test_about_n_keeps_the_strongest_that_respect_the_gap(self):
        # Four candidates of different strength.
        scene = {10: 0.5, 30: 0.9, 50: 0.7, 70: 0.65}
        # Four candidates of different strength, asking for about two.
        found = plain(make(pictures=100, scene=scene),
                                {'sources': ['scene'], 'gapSceneSeconds': 0, 'startRow': False, 'aboutCount': 2})
        # The two strongest, in time order.
        self.assertEqual(times(found), [30 * FRAME, 50 * FRAME])

    # Scenario: an every-30-s mark at picture 750 and a real cut at picture 740 (0.4 s earlier). Only the cut is suggested.
    # Failure means artificial marks sit beside real cuts.
    def test_the_every_marks_give_way_to_a_real_cut_near_them(self):
        # A strong cut at picture 740 (29.6 s) in a 40 s file.
        signals = make(pictures=1000, scene={740: 0.9})
        # Scene and fixed-interval sources together, with a very wide scene gap.
        found = plain(signals, {'sources': ['scene', 'every'], 'everyMinutes': 0.5, 'gapSceneSeconds': 120,
                                          'startRow': False})
        # The 30 s mark (picture 750) is within the 7.5 s every-gap of the cut at picture 740 (29.6 s): one row.
        # The real cut stays.
        self.assertIn(740 * FRAME, times(found))
        # The 30 s mark nearby is dropped.
        self.assertNotIn(750 * FRAME, times(found))


# StartRowAndExisting protects the automatic first chapter at the start of the file, the marking of rows that land on
# chapters the file already has, and which rows are ticked by default.
class StartRowAndExisting(unittest.TestCase):
    # Scenario: a file whose first suggestion is at picture 50. A 'Start of the file' row at 0 is added with high confidence.
    # Failure means files would start with no chapter at 0.
    def test_a_first_chapter_at_the_start_is_added(self):
        # Default settings except the source and gap, so the start row is on.
        found = plain(make(pictures=100, scene={50: 0.9}), {'sources': ['scene'], 'gapSceneSeconds': 0})
        # A start row at 0 and the cut.
        self.assertEqual(times(found), [0, 50 * FRAME])
        # Reason of the start row.
        self.assertEqual(found['rows'][0]['reasons'], ['Start of the file'])
        # Black plus silence is high.
        self.assertEqual(found['rows'][0]['confidence'], 'high')

    # Scenario: an every-30-s suggestion already sits at 0, so no separate start row is added. Failure means a duplicate chapter
    # at 0.
    def test_not_added_when_a_suggestion_is_already_at_the_start(self):
        # Start row left on (the default).
        found = plain(make(pictures=1500), {'sources': ['every'], 'everyMinutes': 0.5})
        # No separate start row.
        self.assertEqual(rows(found, 'start'), [])
        # Only the interval marks.
        self.assertEqual(times(found), [0, 30 * NS])

    # Scenario: an analysis range starting at 10 s is not the start of the file, so no start row. Failure means a chapter at 0
    # would be suggested outside the analysed range.
    def test_not_added_for_a_range_that_does_not_start_the_file(self):
        # A range starting at 10 s.
        found = plain(make(pictures=100, scene={50: 0.9}, start=10 * NS),
                                {'sources': ['scene'], 'gapSceneSeconds': 0})
        # No start row, because the range does not begin at the start of the file.
        self.assertEqual(rows(found, 'start'), [])

    # Scenario: startRow=False removes the start row. Failure means the setting is ignored.
    def test_the_start_row_can_be_switched_off(self):
        # Start row switched off.
        found = plain(make(pictures=100, scene={50: 0.9}), {'sources': ['scene'], 'startRow': False})
        # startRow=False means no row from the start source.
        self.assertEqual(rows(found, 'start'), [])

    # Scenario: the file already has chapters one picture after the first row (inside tolerance) and one picture plus 1 ns
    # after the second (outside). The first row is marked as already a chapter and not ticked; the second is ticked. Failure
    # means users get duplicates or lose real suggestions.
    def test_a_row_near_an_existing_chapter_is_marked_and_not_ticked(self):
        # Two strong cuts at pictures 50 and 80.
        scene = {50: 0.9, 80: 0.9}
        # Two strong cuts; an existing chapter is passed in below.
        found = plain(make(pictures=100, scene=scene),
                                {'sources': ['scene'], 'gapSceneSeconds': 0, 'startRow': False},
                                # Existing chapters: one inside the tolerance of the first row and one just outside the second.
                                existing=[50 * FRAME + FRAME, 80 * FRAME + FRAME + 1])
        # First row marked and not ticked; second not marked and ticked.
        self.assertEqual([(row['alreadyChapter'], row['ticked']) for row in found['rows']], [(True, False), (False, True)])
        # One row is counted as already a chapter.
        self.assertEqual(found['counts']['alreadyChapters'], 1)

    # Scenario: with no pictures, an existing chapter exactly 10 ms away counts as the same place; 10 ms and 1 ns does not.
    # Failure means the sound-only tolerance edge moved.
    def test_without_pictures_ten_milliseconds_is_the_tolerance(self):
        # Sound only, no pictures: 5 s of sound, 3 s of silence, 5 s of sound.
        signals = make(levels=loud(5) + quiet(3) + loud(5))
        # Silence rule only, no start row, shared by the cases below.
        base = {'sources': ['silence'], 'gapSilenceSeconds': 0, 'startRow': False}
        # Existing chapter exactly 10 ms away.
        near = plain(signals, base, existing=[round(7.75 * NS) + 10_000_000])
        # Existing chapter 10 ms and 1 ns away.
        far = plain(signals, base, existing=[round(7.75 * NS) + 10_000_001])
        # Counts as the same place.
        self.assertTrue(near['rows'][0]['alreadyChapter'])
        # Does not.
        self.assertFalse(far['rows'][0]['alreadyChapter'])

    # Scenario: scores 0.40 (medium) and 0.35 (low, shown with showWeak). Only the medium row is ticked. Failure means weak
    # guesses get added by default.
    def test_only_high_and_medium_rows_are_ticked(self):
        # A medium score 0.40 and a low score 0.35, with weak rows shown.
        found = plain(make(pictures=100, scene={10: 0.40, 20: 0.35}),
                                {'sources': ['scene'], 'gapSceneSeconds': 0, 'startRow': False, 'showWeak': True})
        # Medium ticked, low not.
        self.assertEqual([row['ticked'] for row in found['rows']], [True, False])


# RangeAndPartial protects the limits of the analysed part: suggestions outside the chosen range are dropped, and a stopped
# analysis says how far it got.
class RangeAndPartial(unittest.TestCase):
    # Scenario: cuts at pictures 10, 50 and 90 with a range of pictures 20 to 60: only picture 50 remains. Failure means the
    # range is ignored.
    def test_suggestions_outside_the_range_are_left_out(self):
        # Three strong cuts and a range that covers only the middle one.
        found = plain(make(pictures=100, scene={10: 0.9, 50: 0.9, 90: 0.9}),
                                {'sources': ['scene'], 'gapSceneSeconds': 0, 'startRow': False,
                                 'rangeStartNs': 20 * FRAME, 'rangeEndNs': 60 * FRAME})
        # Only the cut inside the range.
        self.assertEqual(times(found), [50 * FRAME])

    # Scenario: a cut exactly at the range end (a parent's end). The range is half-open there, so the row is not suggested;
    # a sub-chapter starting where its parent ends would be outside the parent. Failure means Save would be blocked.
    def test_a_cut_exactly_at_the_range_end_is_left_out(self):
        # Cuts at pictures 10, 15 and 20 with a range of pictures 10 to 20.
        found = plain(make(pictures=100, scene={10: 0.9, 15: 0.9, 20: 0.9}),
                                {'sources': ['scene'], 'gapSceneSeconds': 0, 'startRow': False,
                                 'rangeStartNs': 10 * FRAME, 'rangeEndNs': 20 * FRAME})
        # The cut at the end is out; the cut at the start is in.
        self.assertEqual(times(found), [10 * FRAME, 15 * FRAME])

    # Scenario: add rows inside a parent 10-20 s with a row exactly at 20 s and a repeated time. The row at the end and
    # the repeat are skipped. Failure means an outside-parent error or a zero-length chapter.
    def test_adding_inside_a_parent_skips_rows_at_its_end_and_repeats(self):
        # A set with a parent chapter 10-20 s followed by 20-40 s.
        def chapter(uid, start, end):
            # A chapter in the document shape the worker uses.
            return suggest.chapters.new_chapter(start, [{'name': f'C{uid}', 'language': 'en'}], uid, end)
        # The edition holding both chapters.
        edition = suggest.chapters.new_edition([chapter(1, 10 * NS, 20 * NS), chapter(2, 20 * NS, 40 * NS)], True, 9)
        # The document.
        document = {'editions': [edition]}
        # Rows at 12 s (twice), 15 s and 20 s.
        skipped = []
        # Add them inside the first chapter, ending at its end.
        suggest.add_to_document(document, 0, [{'ns': 12 * NS, 'name': 'A'}, {'ns': 12 * NS, 'name': 'B'},
                                              {'ns': 15 * NS, 'name': 'C'}, {'ns': 20 * NS, 'name': 'D'}],
                                'keep', 'en', (0,), 20 * NS, None, skipped)
        # Two children only: 12 s and 15 s.
        children = document['editions'][0]['chapters'][0]['children']
        self.assertEqual([child['start'] for child in children], [12 * NS, 15 * NS])
        # The last child ends at the parent's end.
        self.assertEqual(children[-1]['end'], 20 * NS)
        # Two rows were skipped.
        self.assertEqual(len(skipped), 2)

    # Scenario: a scene cut at 8.56 s with no gap plus seven equal parts over 60 s: an equal-parts mark snaps back to the same
    # picture as the cut. Every row must have its own time. Failure means two chapters at one time.
    def test_two_rows_never_share_one_time(self):
        # 60 s of pictures at 25 a second and a cut at picture 214 (8.56 s).
        found = plain(make(pictures=1500, scene={214: 0.9}),
                                {'sources': ['scene', 'every'], 'gapSceneSeconds': 0, 'everyParts': 7, 'startRow': False})
        # Every row's time is different.
        stamps = times(found)
        self.assertEqual(len(stamps), len(set(stamps)))
        # The cut is still there, with both reasons kept.
        row = next(row for row in found['rows'] if row['ns'] == 214 * FRAME)
        self.assertGreaterEqual(len(row['reasons']), 1)

    # Scenario: a partial analysis that reached 41 minutes must produce a note containing 'first 41 min'. Failure means users
    # think a partial answer covers the whole file.
    def test_a_partial_result_is_named_in_the_notes(self):
        # A partial analysis that reached 41 minutes.
        found = plain(make(pictures=100, scene={10: 0.9}, partial=True, until=41 * 60 * NS),
                                {'sources': ['scene'], 'startRow': False})
        # The note says how far the analysis got.
        self.assertTrue(any('first 41 min' in note for note in found['notes']), found['notes'])


# SubChapterLimits protects the one general rule of sub-chapter mode: every final row starts at or after the parent's start and
# leaves at least one picture before the parent's end, whatever snapping and merging did. The two repros come from review.
class SubChapterLimits(unittest.TestCase):
    # Scenario: 23.976 fps, parent 1:00.000 to 2:00.000, four equal parts. The first mark used to snap back to 59.9766 s,
    # outside the parent. Failure means an outside-parent error.
    def test_marks_never_snap_to_before_the_parent_start(self):
        # One picture at 23.976 fps, in whole nanoseconds.
        frame = 41_708_333
        # 130 seconds of pictures.
        signals = make(pictures=3100, frame=frame)
        # Four equal parts of the parent's times.
        found = plain(signals, {'sources': ['every'], 'everyParts': 4, 'startRow': False,
                                          'rangeStartNs': 60 * NS, 'rangeEndNs': 120 * NS})
        # At least one mark.
        self.assertTrue(found['rows'])
        # Every mark is inside: not before the start, and one picture before the end at the latest.
        for row in found['rows']:
            self.assertTrue(60 * NS <= row['ns'] <= 120 * NS - frame, row['ns'])

    # Scenario: a cut one picture before a range end that is not on a picture. The row would leave less than one picture, so
    # suggest() drops it itself (not only the add step). Failure means a too-short last child.
    def test_suggest_leaves_one_picture_before_the_range_end(self):
        # Cuts at pictures 10 and 19; the range ends half a picture after picture 19.
        found = plain(make(pictures=100, scene={10: 0.9, 19: 0.9}),
                                {'sources': ['scene'], 'gapSceneSeconds': 0, 'startRow': False,
                                 'rangeStartNs': 5 * FRAME, 'rangeEndNs': 19 * FRAME + FRAME // 2})
        # Only the early cut stays.
        self.assertEqual(times(found), [10 * FRAME])

    # Scenario: a parent ending at 21.302 s (between pictures) and a silence row at 21.280 s. The last child used to be only
    # 22 ms long (too-short). Failure means the check would block Save.
    def test_a_row_too_close_to_the_parent_end_is_dropped(self):
        # Pictures 40 ms apart.
        document = {'editions': [suggest.chapters.new_edition([
            suggest.chapters.new_chapter(20 * NS, [{'name': 'P', 'language': 'en'}], 1, 21_302_000_000)], True, 9)]}
        # A row at 21.280 s and one at 20.5 s, added inside the parent with the 40 ms picture length.
        skipped = []
        suggest.add_to_document(document, 0, [{'ns': 21_280_000_000, 'name': 'late'}, {'ns': 20_500_000_000, 'name': 'ok'}],
                                'keep', 'en', (0,), 21_302_000_000, None, skipped, 40_000_000)
        # Only the early row was added.
        children = document['editions'][0]['chapters'][0]['children']
        self.assertEqual([child['start'] for child in children], [20_500_000_000])
        # And the late one was counted as skipped.
        self.assertEqual(len(skipped), 1)

    # Scenario: a few hundred random runs of suggest, add and check, with random cuts, gaps (including 0), regular marks,
    # silences, existing chapters, parents that are not on a picture and MKV or MP4 output. The rule: the check finds no error.
    def test_random_runs_never_produce_a_blocking_error(self):
        # A fixed seed keeps the runs the same every time.
        rng = random.Random(8300)
        # The runs.
        for run in range(300):
            # The picture length: 25 fps or 23.976 fps.
            frame = rng.choice([40_000_000, 41_708_333])
            # About a minute of pictures.
            count = 1500
            # Total length.
            duration = count * frame
            # Random strong cuts.
            cuts = {rng.randrange(5, count - 5): 0.9 for _ in range(rng.randrange(0, 8))}
            # Sound: mostly loud with a few silences of random length (10 ms bins).
            levels = [-20.0] * (duration // 10_000_000)
            # Silences.
            for _ in range(rng.randrange(0, 4)):
                # Where and how long (in bins).
                at, length = rng.randrange(0, len(levels) - 400), rng.randrange(200, 400)
                # Quiet bins.
                levels[at:at + length] = [-80.0] * length
            # The signals.
            signals = make(pictures=count, scene=cuts, levels=levels, rate=48000, frame=frame)
            # Random settings.
            sources = rng.sample(['scene', 'black', 'silence', 'every'], rng.randrange(1, 5))
            # The settings dictionary; gaps may be 0.
            settings = {'sources': sources, 'gapSceneSeconds': rng.choice([0, 1, 5, 30]),
                        'gapSilenceSeconds': rng.choice([0, 1, 5, 30]), 'startRow': rng.choice([True, False]),
                        'silenceSeconds': 2.0, 'edgeSeconds': rng.choice([0, 3, 10])}
            # Regular marks when that source is on.
            if 'every' in sources:
                # Either every N minutes or N equal parts.
                if rng.random() < 0.5:
                    settings['everyParts'] = rng.randrange(1, 9)
                else:
                    settings['everyMinutes'] = rng.choice([0.1, 0.25, 0.5])
            # Sub-chapter mode half the time.
            inside = rng.random() < 0.5
            # The output: MKV or MP4.
            output = rng.choice(['mkv', 'mp4'])
            # Existing chapters and the parent.
            if inside:
                # A parent that is not on a picture boundary, at least 3 s long.
                start = rng.randrange(0, duration // 2) + rng.randrange(0, frame)
                # Its end.
                end = min(start + rng.randrange(3 * NS, 30 * NS) + rng.randrange(0, frame), duration)
                # Skip a parent too short to hold anything.
                if end - start < 3 * NS:
                    continue
                # The sheet's range is the parent's times.
                settings['rangeStartNs'], settings['rangeEndNs'] = start, end
                # Existing children on pictures inside the parent, ending at the next start.
                existing = sorted({signals.times[min(bisect_left(signals.times, rng.randrange(start, end)), count - 1)]
                                   for _ in range(rng.randrange(0, 3))})
                # Keep only those that are inside and leave room.
                existing = [value for value in existing if start <= value <= end - 2 * frame]
            else:
                # Existing top-level chapters on pictures.
                existing = sorted({signals.times[rng.randrange(0, count)] for _ in range(rng.randrange(0, 3))})
                # No parent.
                start = end = None
            # What the sheet would send: the suggestions, all ticked.
            rows = plain(signals, settings, existing)['rows']
            # The rows as the add action takes them.
            chosen = [{'ns': row['ns'], 'name': row['name']} for row in rows]
            # Build the existing chapters (each ending at the next start, the last at the limit).
            def build(starts, limit):
                # New chapters with names.
                made = [suggest.chapters.new_chapter(value, [{'name': 'E', 'language': 'en'}], 100 + number)
                        for number, value in enumerate(starts)]
                # Each ends at the next start, the last at the limit.
                for number, chapter in enumerate(made):
                    # The end.
                    chapter['end'] = made[number + 1]['start'] if number + 1 < len(made) else limit
                # The chapters.
                return made
            # The document.
            if inside:
                # The parent holds the existing children.
                parent = suggest.chapters.new_chapter(start, [{'name': 'P', 'language': 'en'}], 1, end)
                # Its children.
                parent['children'] = build(existing, end)
                # A following chapter that starts where the parent ends, when there is room.
                tops = [parent] + ([suggest.chapters.new_chapter(end, [{'name': 'N', 'language': 'en'}], 2, duration)]
                                   if end < duration else [])
                # The edition.
                document = {'editions': [suggest.chapters.new_edition(tops, True, 9)]}
                # The add arguments for sub-chapters.
                args = ((0,), end)
            else:
                # Top-level existing chapters.
                document = {'editions': [suggest.chapters.new_edition(build(existing, duration), True, 9)]}
                # The add arguments for the set.
                args = ((), duration)
            # Add the rows (keep mode) with the picture length.
            suggest.add_to_document(document, 0, chosen, 'keep', 'en', args[0], args[1], None, None, frame)
            # The checks, as the editor runs them.
            problems = suggest.chapters.check(document, output, duration, frame, None)
            # No error may block Save.
            errors = [problem for problem in problems if problem['level'] == 'error' and problem['code'] != 'empty-edition']
            # Fail with the run's details.
            self.assertEqual(errors, [], f'run {run} {output} inside={inside} settings={settings} existing={existing}')


# EdgeRule protects D-345: no chapter that would leave the first or last chapter shorter than the setting (default 10 s).
class EdgeRule(unittest.TestCase):
    # Scenario: the owner's file. The start row sits on the first picture (0.083 s) and a black run ends at 1.626 s.
    def test_a_black_run_end_right_after_the_start_gives_no_chapter(self):
        # Pictures 0 to 40 black (about 1.6 s), then ordinary pictures; the black chapter would go at about 1.7 s.
        signals = make(pictures=2000, black={index: 100 for index in range(0, 41)})
        # The file starts at 0 but its first picture is at 0.083 s, as in the owner's file.
        signals.times[:] = [value + 83_000_000 for value in signals.times]
        found = suggest.suggest(signals, {'sources': ['black'], 'blackSeconds': 0.3})
        # Only the start row stays.
        self.assertEqual([row['sources'] for row in found['rows']], [['start']])
        # Switched off (0), the short chapter comes back, which shows the rule is what removed it.
        off = suggest.suggest(signals, {'sources': ['black'], 'blackSeconds': 0.3, 'edgeSeconds': 0})
        self.assertEqual(len(off['rows']), 2)

    # Scenario: a cut near the end gives no last chapter shorter than the setting.
    def test_a_fade_out_at_the_end_gives_no_chapter(self):
        # 40 s of pictures; cuts at 20 s and 38.8 s (1.2 s before the end).
        signals = make(pictures=1000, scene={970: 0.9, 500: 0.9})
        found = suggest.suggest(signals, {'sources': ['scene'], 'gapSceneSeconds': 0})
        self.assertEqual(times(found, 'scene'), [500 * FRAME])

    # Scenario: a first chapter longer than the setting is not touched, and a cut exactly at the setting stays.
    def test_a_long_first_chapter_is_unaffected_and_the_edge_is_inclusive(self):
        signals = make(pictures=2000, scene={300: 0.9, 250: 0.9})
        found = suggest.suggest(signals, {'sources': ['scene'], 'gapSceneSeconds': 0})
        # 250 pictures x 40 ms is exactly 10 s: kept.
        self.assertEqual(times(found, 'scene'), [250 * FRAME, 300 * FRAME])

    # Scenario (#534): cuts on neighbouring pictures with the gap set to 0 give ONE row, so no chapter is shorter than a picture.
    def test_cuts_on_neighbouring_pictures_become_one_row(self):
        # Scene cuts at pictures 100 and 101.
        signals = make(pictures=400, scene={100: 0.9, 101: 0.9})
        # Real picture times are rounded: picture 101 is 1 ns less than one picture after picture 100 (41,666,666 against 41,666,667).
        signals.times[101] -= 1
        # Gap 0 lets both through the gap rule.
        found = suggest.suggest(signals, {'sources': ['scene'], 'gapSceneSeconds': 0, 'edgeSeconds': 0})
        # One row only.
        self.assertEqual(len(times(found, 'scene')), 1)
        # Two pictures apart is still fine and gives two rows.
        signals = make(pictures=400, scene={100: 0.9, 102: 0.9})
        found = suggest.suggest(signals, {'sources': ['scene'], 'gapSceneSeconds': 0, 'edgeSeconds': 0})
        self.assertEqual(len(times(found, 'scene')), 2)

    # Scenario (#542 item 5): the first picture is at 0.083 s. A cut at picture 249 is 9.96 s after the first picture but 10.043 s
    # after the range start. The first chapter runs from the first picture, so it is under 10 s and the cut is dropped; picture 250
    # (exactly 10 s) stays. Failure means the length is taken from the range start.
    def test_the_first_chapter_is_measured_from_the_first_picture(self):
        # The whole list is shifted by 83 ms as in the owner's file.
        signals = make(pictures=2000, scene={249: 0.9, 250: 0.9})
        signals.times[:] = [value + 83_000_000 for value in signals.times]
        # Only the scene source, no gap.
        found = suggest.suggest(signals, {'sources': ['scene'], 'gapSceneSeconds': 0})
        # Picture 249 is too early, picture 250 is kept.
        self.assertEqual(times(found, 'scene'), [250 * FRAME + 83_000_000])

    # Scenario: in sub-chapter mode the edges are the parent's, not the file's.
    def test_sub_chapter_mode_measures_from_the_parent(self):
        signals = make(pictures=3000, scene={1000: 0.9, 1100: 0.9, 1250: 0.9, 1480: 0.9})
        # The parent runs from 40 s to 60 s (pictures 1000 to 1500).
        found = suggest.suggest(signals, {'sources': ['scene'], 'gapSceneSeconds': 0, 'rangeStartNs': 1000 * FRAME,
                                          'rangeEndNs': 1500 * FRAME})
        # 1100 is 4 s after the parent start and 1480 is 0.8 s before its end: both dropped.
        self.assertEqual(times(found, 'scene'), [1000 * FRAME, 1250 * FRAME])

    # Scenario: the setting is checked like every other one.
    def test_the_setting_has_a_default_and_limits(self):
        self.assertEqual(suggest.settings_from(None)['edgeSeconds'], 10.0)
        with self.assertRaises(ValueError):
            suggest.settings_from({'edgeSeconds': -1})
        with self.assertRaises(ValueError):
            suggest.settings_from({'edgeSeconds': 100000})


# Naming protects the chapter names generated for suggestions.
class Naming(unittest.TestCase):
    # Scenario: pattern 'Part {nn} of {nnn} ({n})' gives zero-padded and plain numbers in time order. Failure means the
    # placeholders are wrong.
    def test_patterns_and_numbers(self):
        # Two cuts, named with a pattern.
        found = plain(make(pictures=100, scene={10: 0.9, 20: 0.9}),
                                {'sources': ['scene'], 'gapSceneSeconds': 0, 'startRow': False,
                                 'pattern': 'Part {nn} of {nnn} ({n})'})
        # {nn} is two digits, {nnn} three, {n} plain.
        self.assertEqual([row['name'] for row in found['rows']], ['Part 01 of 001 (1)', 'Part 02 of 002 (2)'])

    # Scenario: rows given out of order are numbered by time (1, 3, 5 become C1, C2, C3). Failure means numbers follow the list
    # order instead of the time order.
    def test_numbers_follow_time_order_of_the_shown_rows(self):
        # Three rows in the wrong order.
        rows_ = [{'ns': 5}, {'ns': 1}, {'ns': 3}]
        # Name them with the pattern C{n}.
        suggest.name_rows(rows_, 'C{n}')
        # Numbers follow time, not list order.
        self.assertEqual({row['ns']: row['name'] for row in rows_}, {1: 'C1', 3: 'C2', 5: 'C3'})


# Settings protects the reading of the settings dictionary from the app: planned defaults, plain refusals for bad values,
# and tolerance of unknown names.
class Settings(unittest.TestCase):
    # Scenario: empty settings give sensitivity 0.40, scene gap 120 s, silence gap 30 s, -50 dB, 2.0 s, black 0.3 s, lead-in
    # 0.25 s and showWeak off. Failure means a default changed (that is a product decision, not a refactor).
    def test_defaults_are_the_planned_ones(self):
        # Settings from an empty dictionary.
        s = suggest.settings_from({})
        # Compare the tuple of default values with the planned ones in one assertion.
        self.assertEqual((s['sensitivity'], s['gapSceneSeconds'], s['gapSilenceSeconds'], s['silenceDb'],
                          s['silenceSeconds'], s['blackSeconds'], s['leadInSeconds'], s['showWeak']),
                         (0.40, 120.0, 30.0, -50.0, 2.0, 0.3, 0.25, False))

    # Scenario: seventeen bad settings (not-a-number, booleans, text for numbers, out of range, unknown sources, bad enum
    # values, wrong types, zero or negative counts) each raise ValueError. Failure means a bad setting is accepted.
    def test_bad_values_are_refused_with_a_sentence(self):
        # Each bad setting below must be refused.
        for bad in ({'sensitivity': float('nan')}, {'sensitivity': True}, {'sensitivity': '0.4'}, {'sensitivity': 5},
                    {'sensitivity': 0}, {'silenceDb': 3}, {'sources': ['scene', 'telepathy']}, {'sources': 'scene'},
                    {'blackAt': 'middle'}, {'aboutCount': 0}, {'aboutCount': 'x'},
                    {'rangeStartNs': -1}, {'pattern': 5}, {'maxRows': 0}, {'gapSceneSeconds': -1},
                    {'everyMinutes': 0}, {'blackPercent': 101}):
            # subTest names the failing value in the report and keeps going with the rest.
            with self.subTest(bad):
                # A bad value must raise ValueError, not be accepted or crash differently.
                with self.assertRaises(ValueError):
                    # Validate only; the return value does not matter if it raises.
                    suggest.settings_from(bad)

    # Scenario: unknown keys and None settings fall back to defaults. Failure means an app that sends extra keys breaks.
    def test_unknown_names_and_a_missing_dict_are_ignored(self):
        # An unknown key is ignored.
        self.assertEqual(suggest.settings_from({'nonsense': 1})['sensitivity'], 0.40)
        # None means all defaults.
        self.assertEqual(suggest.settings_from(None)['sensitivity'], 0.40)


# Helper: a chapter set with one chapter 'Old' at 0 (uid 11) in a default set with uid 5; `more` overrides set fields such as
# ordered or readOnly.
def edition(**more):
    # A set with one chapter, 'Old', uid 11, default flag on, set uid 5.
    one = chapters.new_edition([chapters.new_chapter(0, [{'name': 'Old', 'language': 'en'}], 11)], True, 5)
    # Apply overrides such as ordered=True.
    one.update(more)
    # Return the edited set.
    return one


# AddingRows protects add_to_document, which puts ticked rows into a chapter document: Keep and Replace, ends and uids,
# sub-chapters, refusal of ordered and linked sets, no change on refusal, and a result that passes the ordinary check.
class AddingRows(unittest.TestCase):
    # Helper: a document holding one set (see edition()).
    def document(self, **more):
        # A document holding that one set.
        return {'editions': [edition(**more)]}

    # Two rows, deliberately out of time order.
    ROWS = [{'ns': 20 * NS, 'name': 'Two'}, {'ns': 10 * NS, 'name': 'One'}]

    # Scenario: add the rows with 'keep'. They are sorted by time, each gets an end equal to the next start (the last the file
    # end of 60 s), the old chapter keeps its own end (None), uids are unique, positive integers and the old uid 11 is kept.
    # Failure means chapters are mis-ordered, overlap or clash in uid.
    def test_keep_adds_in_time_order_with_ends_and_fresh_uids(self):
        # A fresh document with one old chapter, so each test starts from the same state.
        document = self.document()
        # Add to set 0, keeping old chapters, language en, file end 60 s.
        replaced = suggest.add_to_document(document, 0, self.ROWS, 'keep', 'en', end_ns=60 * NS)
        # Keep removes nothing.
        self.assertEqual(replaced, 0)
        # The top-level chapters after the add.
        top = document['editions'][0]['chapters']
        # Old chapter first, then One and Two sorted by time.
        self.assertEqual([(c['start'], c['names'][0]['name']) for c in top], [(0, 'Old'), (10 * NS, 'One'), (20 * NS, 'Two')])
        # The old chapter was not touched.
        self.assertIsNone(top[0]['end'], 'a chapter that was there keeps its own end')
        # Each new chapter ends where the next begins; the last at the file end.
        self.assertEqual([c['end'] for c in top[1:]], [20 * NS, 60 * NS])
        # Every chapter's unique id.
        uids = [c['uid'] for c in top]
        # No duplicates.
        self.assertEqual(len(set(uids)), 3)
        # The old chapter kept its id.
        self.assertEqual(uids[0], 11)
        # All ids are positive integers.
        self.assertTrue(all(isinstance(uid, int) and uid > 0 for uid in uids))

    # Scenario: 'replace' deletes the old chapter, adds the new ones and reports 1 removed. Failure means Replace keeps old
    # chapters or miscounts.
    def test_replace_removes_the_old_ones_and_counts_them(self):
        # A fresh document with one old chapter.
        document = self.document()
        # Replace reports one old chapter removed.
        self.assertEqual(suggest.add_to_document(document, 0, self.ROWS, 'replace', 'en', end_ns=60 * NS), 1)
        # Only the new chapters remain, in order.
        self.assertEqual([c['names'][0]['name'] for c in document['editions'][0]['chapters']], ['One', 'Two'])

    # Scenario: parent_path [0] adds the rows as children of the first chapter; the last child ends where the parent ends (40 s).
    # Failure means sub-chapters are placed at the top or outlive the parent.
    def test_inside_a_chapter_as_sub_chapters(self):
        # A fresh document with one old chapter.
        document = self.document()
        # Give the parent chapter an end of 40 s.
        document['editions'][0]['chapters'][0]['end'] = 40 * NS
        # Add the rows inside the first chapter.
        suggest.add_to_document(document, 0, self.ROWS, 'keep', 'en', parent_path=[0])
        # The new sub-chapters.
        children = document['editions'][0]['chapters'][0]['children']
        # First child ends at the second's start; the last at the parent's end.
        self.assertEqual([(c['start'], c['end']) for c in children], [(10 * NS, 20 * NS), (20 * NS, 40 * NS)])

    # Scenario: an ordered set cannot take new chapters; ValueError names Generate Edition from Chapter Filter. Failure means
    # ordered sets are edited or the message loses its advice.
    def test_an_ordered_set_is_refused_with_the_reason(self):
        # The refusal must be a ValueError; its message is checked after the block.
        with self.assertRaises(ValueError) as error:
            # An ordered set.
            suggest.add_to_document(self.document(ordered=True), 0, self.ROWS)
        # The message gives the way forward.
        self.assertIn('Generate Edition from Chapter Filter', str(error.exception))

    # Scenario: a read-only (linked) set is refused with exactly the shared read-only reason text. Failure means linked sets
    # are edited or the wording drifts from the editor's.
    def test_a_linked_set_is_refused_with_the_read_only_reason(self):
        # The refusal must be a ValueError; its message is checked after the block.
        with self.assertRaises(ValueError) as error:
            # A linked (read-only) set.
            suggest.add_to_document(self.document(readOnly=True), 0, self.ROWS)
        # The exact shared wording.
        self.assertEqual(str(error.exception), chapters.READ_ONLY_REASON)

    # Scenario: seven bad requests (bad set number, unknown action, bad parent path, boolean time, negative time, non-text name,
    # boolean set number). Each raises ValueError and the document equals its deep copy afterwards. Failure means a refused
    # request can leave a half-edited document.
    def test_nothing_changes_when_a_request_is_refused(self):
        # A fresh document that every refused call must leave untouched.
        document = self.document()
        # Independent copy to compare with afterwards.
        before = copy.deepcopy(document)
        # Each lambda is one bad call, run later in the loop.
        for call in (lambda: suggest.add_to_document(document, 5, self.ROWS),
                     lambda: suggest.add_to_document(document, 0, self.ROWS, 'merge'),
                     lambda: suggest.add_to_document(document, 0, self.ROWS, parent_path=[9]),
                     lambda: suggest.add_to_document(document, 0, [{'ns': True, 'name': 'x'}]),
                     lambda: suggest.add_to_document(document, 0, [{'ns': -1, 'name': 'x'}]),
                     lambda: suggest.add_to_document(document, 0, [{'ns': 1, 'name': 5}]),
                     lambda: suggest.add_to_document(document, True, self.ROWS)):
            # Every one of these calls must be refused.
            with self.assertRaises(ValueError):
                # Make the refused call (the lambda defers it until here).
                call()
        # The document is unchanged.
        self.assertEqual(document, before)

    # Scenario: suggest on 500 pictures, add the rows, then run the normal chapter check for MKV with real picture times: no
    # errors and no 'not-on-a-frame' problem. Failure means suggestions produce chapters the editor itself would refuse.
    def test_the_result_passes_the_ordinary_check(self):
        # An empty document with one empty set.
        document = {'editions': [chapters.new_edition([], True, 5)]}
        # Two cuts in a 20 s file.
        found = plain(make(pictures=500, scene={100: 0.9, 300: 0.9}),
                                {'sources': ['scene'], 'gapSceneSeconds': 0})
        # Add them, with the file end at the last picture.
        suggest.add_to_document(document, 0, found['rows'], 'keep', 'en', end_ns=500 * FRAME)
        # Run the editor's own check for an MKV output with real picture times.
        problems = chapters.check(document, 'mkv', duration=500 * FRAME, frame_ns=FRAME,
                                  frame_times=[index * FRAME for index in range(500)])
        # No blocking errors.
        self.assertEqual([p for p in problems if p['level'] == 'error'], [])
        # Every chapter lies on a picture.
        self.assertNotIn('not-on-a-frame', [p['code'] for p in problems])


# JobAndLimits protects the worker-facing job (bad input, missing store), a speed limit and compatibility with Python 3.9.
class JobAndLimits(unittest.TestCase):
    # Scenario: jobs that are a list, text, empty, or have a key with a slash or the wrong type each raise ValueError. Failure
    # means a bad job reaches the file system (a slash in the key could escape the cache).
    def test_a_job_that_is_not_an_object_or_has_no_key_is_refused(self):
        # Six bad jobs.
        for job in ([], 'x', {}, {'cache': '/x', 'key': 'a/b'}, {'cache': '/x', 'key': 5}, {'cache': 5, 'key': 'ab'}):
            # A bad job must be refused before any file is touched.
            with self.assertRaises(ValueError):
                # Call with the bad job; the call is expected to raise.
                suggest.suggest_job(job)

    # Scenario: 'existing' must be a list of whole numbers (not text, booleans, words or floats). Failure means bad times from
    # the app are accepted.
    def test_bad_existing_times_are_refused(self):
        # Four bad forms of the existing-times list.
        for existing in ('x', [True], ['a'], [1.5]):
            # A bad list of existing chapter times must be refused.
            with self.assertRaises(ValueError):
                # A key and cache that look fine, so only the existing-times value is wrong.
                suggest.suggest_job({'cache': '/nowhere', 'key': 'abc', 'existing': existing})

    # Scenario: a key with no stored analysis gives ValueError advising to analyse the file again. Failure means a confusing
    # error.
    def test_a_missing_store_gets_a_plain_sentence(self):
        # The refusal must be a ValueError; its message is checked after the block.
        with self.assertRaises(ValueError) as error:
            # No stored analysis exists for this key.
            suggest.suggest_job({'cache': '/nowhere', 'key': 'abc'})
        # The message tells the user what to do.
        self.assertIn('Analyse the file again', str(error.exception))

    # Scenario: 180,000 pictures (2 hours at 25 per second) and 7200 s of sound, all three rules. It must finish in under 5 s
    # and return over 50 rows. Failure means the rules are too slow for long films (timing test: may fail on a very loaded machine).
    def test_a_two_hour_film_is_fast(self):
        # time is imported here, inside the test.
        import time
        # Two hours at 25 pictures a second.
        pictures = 180_000
        # A medium scene change every 1500 pictures (one minute).
        scene = {index: 0.5 for index in range(1000, pictures, 1500)}
        # Pictures plus two hours of sound.
        signals = make(pictures=pictures, scene=scene, levels=loud(7200))
        # Clock start.
        started = time.monotonic()
        # Run all three rules.
        found = plain(signals, {'sources': ['scene', 'black', 'silence'], 'gapSceneSeconds': 5})
        # Under five seconds.
        self.assertLess(time.monotonic() - started, 5)
        # And it still produced a real list.
        self.assertGreater(len(found['rows']), 50)

    # Scenario: parse both Suggest Chapters modules as Python 3.9 syntax, the oldest Python the app's system interpreter may
    # be. Failure means newer syntax was used that /usr/bin/python3 cannot run.
    def test_the_module_is_python_3_9_syntax(self):
        # ast is imported here, inside the test.
        import ast
        # Both modules.
        for name in ('chapter_signals.py', 'chapter_suggest.py'):
            # Parsing with feature_version (3, 9) rejects newer syntax.
            ast.parse((ROOT / 'src' / src_folder(name) / name).read_text(encoding='utf-8'), feature_version=(3, 9))


# Lets the file be run directly with python3 as well as through unittest discovery.
if __name__ == '__main__':
    # Run the tests in this file when it is started directly.
    unittest.main()
