# Tests for D-567: a clip converted to match the film's Dolby sound carries the dialogue level of the longest input file (the film).
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html

"""Made-up probes and a patched settings reader; no media is read."""
from fractions import Fraction
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(ROOT / 'tests'))
import remux_helper as worker
from test_joining import audio, clip

FILM = {'acmod': 7, 'dialnorm': -27}
UNSTATED = {'acmod': 7, 'dialnorm': -31}


def settings_for(film, short):
    """A settings reader that answers for the film (a.mkv) and for the short clip (b.mkv)."""
    return lambda path, track: dict(film if Path(path).name == 'a.mkv' else short)


def run_check(film, short, codec='pcm_s16le'):
    """check_join_clips for a film (5000 s) and a short clip (35 s) whose sound is `codec`."""
    with patch.object(worker, 'join_track_settings', side_effect=settings_for(film, short)), \
            patch.object(worker.reencode, 'first_settings', return_value=dict(film)), \
            patch.object(worker.reencode, 'refused_settings', return_value=[]):
        return worker.check_join_clips([Path('a.mkv'), Path('b.mkv')],
                                       [clip(audio('ac3', '5.1(side)', 6)), clip(audio(codec, '5.1(side)', 6))],
                                       [Fraction(5000), Fraction(35)])


class GivenDialogueLevelTests(unittest.TestCase):
    """The converted clip carries the film's dialogue level, or 'play as it is' when the film states none."""

    def test_the_gate_allows_a_clip_with_no_level_beside_a_film_that_states_one(self):
        film_track, short_track = audio('ac3', '5.1(side)', 6), audio('pcm_s16le', '5.1(side)', 6)
        with patch.object(worker, 'join_track_settings', side_effect=settings_for(FILM, {})):
            answer = worker.join_gate(Path('b.mkv'), short_track, film_track, Path('a.mkv'), film_track, clip(short_track), shorter=False)
        self.assertTrue(answer['allowed'], answer)
        self.assertFalse(any('states its own dialogue level' in reason for reason in answer['reasons']))

    def test_the_person_is_told_the_clip_is_given_the_films_number(self):
        film_track, short_track = audio('ac3', '5.1(side)', 6), audio('pcm_s16le', '5.1(side)', 6)
        with patch.object(worker, 'join_track_settings', side_effect=settings_for(FILM, {})):
            answer = worker.join_gate(Path('b.mkv'), short_track, film_track, Path('a.mkv'), film_track, clip(short_track), shorter=False)
        text = ' '.join(item['effect'] for item in answer['losses'])
        self.assertIn('-27', text)
        self.assertIn('given', text)

    def test_the_film_is_offered_for_aac_mp2_pcm_and_dolby_digital_plus_clips(self):
        for codec in ('aac', 'mp2', 'pcm_s16le', 'eac3'):
            with self.subTest(codec=codec):
                result = run_check(FILM, {}, codec)
                self.assertIn(0, [option['reference'] for option in result['options']], result['differences'])

    def test_a_film_with_no_level_leaves_the_clip_unmarked_so_it_plays_as_it_is(self):
        film_track, short_track = audio('ac3', '5.1(side)', 6), audio('pcm_s16le', '5.1(side)', 6)
        with patch.object(worker, 'join_track_settings', side_effect=settings_for(UNSTATED, {})):
            answer = worker.join_gate(Path('b.mkv'), short_track, film_track, Path('a.mkv'), film_track, clip(short_track), shorter=False)
        self.assertTrue(answer['allowed'], answer)
        self.assertFalse(any('dialogue level' in item['heading'] for item in answer['losses']))
        # The encoder is given no level, so the written number is the ordinary -31 ('play as it is').
        self.assertNotIn('dialnorm', worker.reencode.carried(UNSTATED, 'ac3') if UNSTATED.get('dialnorm') != -31 else {})

    def test_a_clip_whose_own_level_would_be_lost_is_still_refused(self):
        film_track, short_track = audio('ac3', '5.1(side)', 6), audio('ac3', '5.1(side)', 6)
        with patch.object(worker, 'join_track_settings', side_effect=settings_for(UNSTATED, {'acmod': 7, 'dialnorm': -24})):
            answer = worker.join_gate(Path('b.mkv'), short_track, film_track, Path('a.mkv'), film_track, clip(short_track), shorter=False)
        self.assertFalse(answer['allowed'])
        self.assertTrue(any('would be lost' in reason for reason in answer['reasons']), answer['reasons'])

    def test_the_level_is_given_only_when_the_matched_clip_is_the_longest(self):
        """D-572: a 5000 s AAC film with no level and a 35 s Dolby Digital trailer at -27. Matching the trailer would mark the whole film -27."""
        def run(film_codec, trailer_codec, film_settings, trailer_settings):
            with patch.object(worker, 'join_track_settings', side_effect=settings_for(film_settings, trailer_settings)), \
                    patch.object(worker.reencode, 'first_settings', return_value=dict(trailer_settings)), \
                    patch.object(worker.reencode, 'refused_settings', return_value=[]):
                return worker.check_join_clips([Path('a.mkv'), Path('b.mkv')],
                                               [clip(audio(film_codec, '5.1(side)', 6)), clip(audio(trailer_codec, '5.1(side)', 6))],
                                               [Fraction(5000), Fraction(35)])
        # The trailer is matched (clip 1 of 0, 1): not offered, as before the rule.
        result = run('aac', 'ac3', {}, FILM)
        self.assertNotIn(1, [option['reference'] for option in result['options']], result['differences'])
        # The film in Dolby Digital with no level, matched: the trailer is converted and given the film's number (offered, the new rule).
        result = run('ac3', 'aac', UNSTATED, {})
        self.assertIn(0, [option['reference'] for option in result['options']], result['differences'])

    def test_the_gate_refuses_when_told_the_matched_clip_is_not_the_longest(self):
        film_track, short_track = audio('ac3', '5.1(side)', 6), audio('aac', '5.1(side)', 6)
        with patch.object(worker, 'join_track_settings', side_effect=settings_for(FILM, {})):
            answer = worker.join_gate(Path('b.mkv'), short_track, film_track, Path('a.mkv'), film_track, clip(short_track),
                                      shorter=False, matched_longest=False)
        self.assertFalse(answer['allowed'])
        self.assertTrue(worker.join_matched_is_longest([Fraction(5000), Fraction(35)], 0))
        self.assertFalse(worker.join_matched_is_longest([Fraction(5000), Fraction(35)], 1))
        self.assertTrue(worker.join_matched_is_longest([Fraction(35), Fraction(35)], 0))

    def test_the_agreement_text_says_the_clip_is_given_the_films_level_not_that_it_cannot_be_recovered(self):
        """Smaller 1: the item the person reads for a clip given the film's level."""
        import loss_items
        film_track, short_track = audio('ac3', '5.1(side)', 6), audio('pcm_s16le', '5.1(side)', 6)
        with patch.object(worker, 'join_track_settings', side_effect=settings_for(FILM, {})):
            answer = worker.join_gate(Path('b.mkv'), short_track, film_track, Path('a.mkv'), film_track, clip(short_track), shorter=False)
            phrases = worker.join_label_phrases(Path('b.mkv'), short_track, film_track, 2, Path('a.mkv'), film_track, movie=clip(short_track), speakers='keep')
        given = [phrase for phrase in phrases if 'no dialogue level label' in phrase]
        self.assertTrue(given, phrases)
        text = loss_items.make_item(given[0])['text']
        self.assertIn("given the matched file's dialogue level -27", text)
        self.assertIn('longest input file', text)
        self.assertIn('plays as it is', text)
        self.assertNotIn('Only the original keeps it', text)
        self.assertNotIn('Cannot be recovered', text)

    def test_the_option_note_for_a_given_level_does_not_say_labels_are_not_kept(self):
        """D-580: the note under the option agrees with the agreement item: a given label is worded as given."""
        note = worker.join_label_loss_note(["audio track 1: dialogue level -24 dB label in clip 2 (given the matched file's dialogue level -24)"],
                                           [Path('a.mkv'), Path('b.mkv')], [Fraction(4), Fraction(4)], 'a.mkv')
        self.assertIn('given', note.lower())
        self.assertNotIn('not kept', note)
        # A label that is really lost keeps the older wording.
        lost = worker.join_label_loss_note(["audio track 1: dialogue level -24 dB label in clip 2 (Dolby Digital cannot carry it)"],
                                           [Path('a.mkv'), Path('b.mkv')], [Fraction(4), Fraction(3)], 'a.mkv')
        self.assertIn('Labels not kept', lost)


if __name__ == '__main__':
    unittest.main()
