# Tests for D-515: a clip strictly shorter than the one being matched may lose sound labels (dialogue level, service type, mixing
# level, room type, copyright mark) a target cannot store, when the person agrees. The longest clip never loses one, and marks,
# deliberate downmix levels and spatial sound still refuse. Check-level tests use made-up probe dicts; one test joins real clips.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html

"""The gate, the join check, agreement at run time, the Run Log lines and one real FFmpeg join."""
import io
import shutil
import sys
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(ROOT / 'tests'))
import audio_reencode as reencode
import media_fixtures as media
import remux_helper as worker
from test_joining import audio, clip
from test_join_audio_match import check_by_file
import test_join_dts_target as dts_tests

DTS_5_1 = audio('dts', '5.1(side)', 6, profile='DTS', bit_rate='768000')
AC3_5_1 = audio('ac3', '5.1(side)', 6, bit_rate='448000')
PLAIN = {'acmod': 7, 'dialnorm': -31, 'center_mixlev': '0.707106', 'surround_mixlev': '0.707106'}
LEVEL = 'audio track 2: dialogue level -27 dB label in clip 2'


def check(first, second, lengths, settings, container='.mkv'):
    """check_join_clips on two made-up clips whose frame settings are `settings`."""
    with patch.object(worker, 'join_track_settings', return_value=settings):
        return worker.check_join_clips([Path('a.mkv'), Path('b.mkv')], [clip(first), clip(second)],
                                       [Fraction(v) for v in lengths], 'keep', container)


def ids(option):
    """The loss ids of an option."""
    return [item['id'] for item in option['losses']]


class GateTests(unittest.TestCase):
    def gate(self, settings, target='dts', shorter=True, track=None):
        return reencode.join_target_gate(track or AC3_5_1, settings, target, shape=False, shorter=shorter)

    def test_a_dialogue_level_is_a_listed_loss_for_a_shorter_clip_in_dts_and_aac(self):
        for target in ('dts', 'aac'):
            answer = self.gate(dict(PLAIN, dialnorm=-27), target)
            self.assertTrue(answer['allowed'], target)
            self.assertIn('dialogue level -27 dB', [item['heading'] for item in answer['losses']])
            self.assertTrue(all(item.get('label') for item in answer['losses'] if item['heading'].startswith('dialogue')))

    def test_the_old_refusal_text_is_unchanged_when_the_clip_is_not_shorter(self):
        answer = self.gate(dict(PLAIN, dialnorm=-27), shorter=False)
        self.assertFalse(answer['allowed'])
        self.assertIn('DTS cannot keep this track\'s dialogue level (-27 dB)', ' '.join(answer['reasons']))

    def test_service_type_mixing_level_room_type_and_copyright_are_listed_the_same_way(self):
        for key, value, heading in (('audio_service_type', 3, 'service type 3'), ('mixing_level', 105, 'mixing level 105 dB'),
                                    ('room_type', 1, 'room type 1 (large room)'), ('copyright', 1, 'copyright flag on')):
            answer = self.gate(dict(PLAIN, **{key: value}))
            self.assertTrue(answer['allowed'], key)
            self.assertIn(heading, [item['heading'] for item in answer['losses']], key)
            self.assertFalse(self.gate(dict(PLAIN, **{key: value}), shorter=False)['allowed'], key)

    def test_marks_and_deliberate_downmix_levels_still_refuse_for_a_shorter_clip(self):
        for settings in (dict(PLAIN, dsurex_mode=2), dict(PLAIN, dheadphone_mode=2), dict(PLAIN, center_mixlev='0.500000')):
            self.assertFalse(self.gate(settings)['allowed'], settings)
        self.assertFalse(self.gate(dict(PLAIN, dialnorm=-27), track=dict(AC3_5_1, profile='Dolby Digital Plus + Dolby Atmos'))['allowed'])

    def test_a_label_value_is_part_of_the_loss_so_agreeing_to_one_value_never_approves_another(self):
        self.assertEqual(reencode.label_values(dict(room_type=2), 'details'), [('room_type', '2 (small room)')])


class CheckTests(unittest.TestCase):
    def test_a_dts_film_matches_a_shorter_ac3_clip_when_its_dialogue_level_is_agreed(self):
        result = check(DTS_5_1, AC3_5_1, (5000, 35), dict(PLAIN, dialnorm=-27))
        match = result['options'][0]
        self.assertEqual(match['reference'], 0)
        self.assertIn(LEVEL, ids(match))
        self.assertIn('Labels not kept, for the shorter clips only', match['detail'])
        self.assertIn('b.mkv (35 s): dialogue level -27 dB', match['detail'])
        self.assertIn('That is 35 s of sound in all; a.mkv keeps its own labels.', match['detail'])

    def test_a_longer_clip_never_loses_a_label_and_equal_lengths_block(self):
        for lengths in ((35, 5000), (100, 100)):
            result = check(DTS_5_1, AC3_5_1, lengths, dict(PLAIN, dialnorm=-27))
            self.assertNotIn(0, [option['reference'] for option in result['options']], lengths)
            self.assertIn('DTS cannot keep this track\'s dialogue level (-27 dB)', ' '.join(result['differences']))

    def test_the_lion_king_mono_row_room_type_two_against_room_type_one(self):
        # The film's mono track states room type 2; the intro's mono AC-3 states room type 1 and dialogue level -27 (speakers mix).
        mono = audio('ac3', 'mono', 1)
        table = {'a.mkv': {'acmod': 1, 'dialnorm': -31, 'room_type': 2}, 'b.mkv': {'acmod': 1, 'dialnorm': -27, 'room_type': 1}}
        result = check_by_file(mono, mono_e := audio('eac3', 'mono', 1), table, speakers='mix')
        match = next(option for option in result['options'] if option['reference'] == 0)
        self.assertIn('audio track 2: dialogue level -27 dB label in clip 2', ids(match))
        self.assertIn('audio track 2: room type 1 (large room) label in clip 2', ids(match))
        # The Dolby copy does not carry the matched mono track's room type, so the clip's one is simply not kept.
        self.assertIn('b.mkv (35 s): dialogue level -27 dB; room type 1 (large room)', match['detail'])
        self.assertIsNotNone(mono_e)
        # The same, with the lengths reversed: the film's own track never loses a label, so the match is not offered.
        result = check_by_file(mono, audio('eac3', 'mono', 1), table, lengths=(35, 5000), speakers='mix')
        self.assertNotIn(0, [option['reference'] for option in result['options']])

    def test_the_note_words_a_different_value_and_a_value_the_matched_file_gives(self):
        phrases = ["audio track 1: room type 1 (large room) label in clip 2 (replaced by the matched file's room type 2)",
                   "audio track 1: no copyright flag label in clip 2 (given the matched file's copyright flag on)"]
        note = worker.join_label_loss_note(phrases, [Path('a.mkv'), Path('b.mkv')], [Fraction(100), Fraction(8)], 'a.mkv')
        self.assertIn("room type 1 (large room) becomes a.mkv's room type 2", note)
        self.assertIn("a.mkv's copyright flag on is added", note)

    def test_a_dialogue_level_only_the_matched_file_states_is_given_to_a_shorter_clip_and_listed(self):
        # The owner decided on 27 December 2026 (D-567): the converted clip carries the film's number, and the person is told.
        table = {'a.mkv': {'acmod': 7, 'dialnorm': -27}, 'b.mkv': {'acmod': 7, 'dialnorm': -31}}
        result = check_by_file(AC3_5_1, audio('eac3', '5.1(side)', 6), table)
        self.assertIn(0, [option['reference'] for option in result['options']])

    def test_shorter_clip_numbers(self):
        durations = [Fraction(5000), Fraction(35), Fraction(0), Fraction(5000)]
        self.assertEqual(worker.join_shorter_clips(durations, 0), {1})
        self.assertEqual(worker.join_shorter_clips([Fraction(5)], 0), set())


class AgreementTests(unittest.TestCase):
    def target(self):
        return dict(DTS_5_1, join_shorter=True)

    def test_the_run_stops_without_the_id_and_goes_on_with_it(self):
        settings = dict(PLAIN, dialnorm=-27)
        with patch.object(worker, 'join_track_settings', return_value=settings):
            phrases = worker.join_label_phrases(Path('b.mkv'), AC3_5_1, self.target(), 2)
        self.assertIn('audio track 2: dialogue level -27 dB label in clip 2 (DTS cannot hold it)', phrases)
        item = worker.loss_items.make_item(phrases[0], None, 'MKV', 'b.mkv')
        self.assertFalse(worker.loss_items.never_approved(phrases[0]))
        self.assertEqual(item['id'], 'audio track 2: dialogue level -27 dB label in clip 2')
        with patch.dict(worker.detail_approval, {'accepted': set(), 'confirm': None}):
            with self.assertRaises(worker.UnagreedLosses):
                worker.agree_to_losses(phrases, lambda line: None, worker.JOIN_SOUND_ADVICE)
        said = []
        with patch.dict(worker.detail_approval, {'accepted': {item['id'], 'audio track 2: night-mode values (dynamic range) in clip 2'},
                                                 'confirm': None}):
            worker.agree_to_losses(phrases, said.append, worker.JOIN_SOUND_ADVICE)
        self.assertTrue(any('Not kept, as agreed' in line for line in said), said)
        # A different value is not approved by that id.
        with patch.object(worker, 'join_track_settings', return_value=dict(PLAIN, dialnorm=-24)), \
                patch.dict(worker.detail_approval, {'accepted': {item['id']}, 'confirm': None}):
            with self.assertRaises(worker.UnagreedLosses):
                worker.agree_to_losses(worker.join_label_phrases(Path('b.mkv'), AC3_5_1, self.target(), 2),
                                       lambda line: None, worker.JOIN_SOUND_ADVICE)

    def test_the_run_log_says_which_labels_a_clip_did_not_keep(self):
        said = []
        worker.report_label_loss(Path('b.mkv'), self.target(), ['audio track 1: dialogue level -27 dB label in clip 2 (x)'],
                                 Fraction(17), said.append)
        self.assertEqual(said, ['b.mkv (17 s): dialogue level -27 dB not kept for this clip, as agreed; the clip being matched keeps its own.'])
        said.clear()
        worker.report_label_loss(Path('b.mkv'), DTS_5_1, ['audio track 1: dialogue level -27 dB label in clip 2 (x)'], 17, said.append)
        self.assertEqual(said, [])

    def test_the_choices_block_lists_the_labels_agreed_to(self):
        sources = [Path('a.mkv'), Path('b.mkv')]
        movies = [clip(DTS_5_1), clip(AC3_5_1)]
        for accepted, wanted in (([LEVEL], f'Sound labels agreed to lose: {LEVEL}'), ([], 'Sound labels agreed to lose: none')):
            lines = worker.join_choices_lines({'destination': 'x.mkv', 'acceptedLosses': accepted}, sources, movies)
            self.assertTrue(any(wanted in line for line in lines), lines)


@unittest.skipUnless(media.has_encoder('libx264') and shutil.which('mkvmerge') and media.has_encoder('dca'),
                     'FFmpeg with x264 and the DTS encoder, and MKVToolNix, are needed')
class RealJoinTests(unittest.TestCase):
    def test_a_dts_film_and_a_shorter_ac3_intro_with_a_dialogue_level_join_when_the_level_is_agreed(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        folder = Path(folder.name)
        film = dts_tests.five_one_clip(folder / 'a.mkv', dts_tests.DTS_OPTIONS, 4, 1)
        intro = dts_tests.five_one_clip(folder / 'b.mkv', dts_tests.AC3_OPTIONS + ['-dialnorm', '-27'], 2, 2)
        movies = [worker.join_probe(film), worker.join_probe(intro)]
        match = worker.check_join_clips([film, intro], movies, [Fraction(4), Fraction(2)], 'keep', '.mkv')['options'][0]
        self.assertEqual(match['reference'], 0)
        self.assertIn(LEVEL, ids(match))
        output = folder / 'out.mkv'
        job = {'sources': [str(film), str(intro)], 'destination': str(output), 'trims': [{}, {}], 'convertAudioTo': 0,
               'acceptedLosses': [item['id'] for item in match['losses']]}
        with patch.object(worker, 'start_run_log', return_value=(output.with_suffix('.log'), None)), \
                patch.object(worker, 'close_run_log'), \
                patch.object(worker, 'report_failure', lambda stage, error: print(f'{stage}: {error}')), \
                patch('sys.stdout', new_callable=io.StringIO) as printed:
            try:
                worker.run_join_job(job)
            except SystemExit:
                raise AssertionError(printed.getvalue()[-3000:]) from None
        self.assertTrue(output.exists(), printed.getvalue()[-3000:])
        self.assertIn('dialogue level -27 dB not kept for this clip, as agreed', printed.getvalue())
        self.assertEqual(dts_tests.stream_facts(output)[0], 'dts')


if __name__ == '__main__':
    unittest.main()
