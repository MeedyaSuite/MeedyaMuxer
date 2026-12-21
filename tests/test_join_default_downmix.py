# Tests for D-491: the encoder's default downmix levels (centre -4.5 dB, surround -6 dB) are an agreed loss in a join audio
# conversion, and any other levels still refuse (#661).
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html

"""Gate-level, check-level and end-to-end tests (the end-to-end ones need the media tools and skip without them)."""
import io
import sys
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(ROOT / 'tests'))
import remux_helper as worker
from test_joining import audio, clip
from test_join_audio_match import check_by_file

reencode = worker.reencode
# What FFmpeg's and HandBrake's Dolby Digital encoders write by default (measured: FFmpeg writes exactly these).
DEFAULT = {'acmod': 7, 'dialnorm': -31, 'center_mixlev': '0.594603', 'surround_mixlev': '0.500000', 'copyright': 0}
PLAIN = {'acmod': 7, 'dialnorm': -31, 'center_mixlev': '0.707106', 'surround_mixlev': '0.707106', 'copyright': 0}
UNUSUAL = dict(DEFAULT, surround_mixlev='0.000000')
TEXT = 'downmix levels (centre -4.5 dB, surround -6 dB)'
ID = f'audio track 2: {TEXT} in clip 2'
AC3 = audio('ac3', '5.1(side)', 6)
DTS = audio('dts', '5.1(side)', 6, profile='DTS')


def track():
    return {'codec_name': 'ac3', 'channels': 6, 'channel_layout': '5.1(side)', 'sample_rate': '48000'}


class GateTests(unittest.TestCase):
    def test_the_exact_default_pair_is_recognised_and_nothing_else(self):
        self.assertTrue(reencode.is_default_downmix(DEFAULT))
        self.assertFalse(reencode.is_default_downmix(PLAIN))
        self.assertFalse(reencode.is_default_downmix(UNUSUAL))
        self.assertFalse(reencode.is_default_downmix(dict(DEFAULT, surround_mixlev='0.707106')))
        self.assertFalse(reencode.is_default_downmix(dict(DEFAULT, dmix_mode=1)))
        self.assertFalse(reencode.is_default_downmix(dict(DEFAULT, ltrt_cmixlev='0.707106')))
        self.assertTrue(reencode.is_default_downmix(dict(DEFAULT, ltrt_cmixlev='0.594603', ltrt_surmixlev='0.500000')))

    def test_converting_from_the_default_pair_to_dts_pcm_or_flac_is_allowed_with_the_loss_listed(self):
        for target in ('dts', 'pcm_s24le', 'flac'):
            result = reencode.join_target_gate(track(), DEFAULT, target)
            self.assertTrue(result['allowed'], (target, result['reasons']))
            self.assertIn(TEXT, ' '.join(item['heading'].lower() for item in result['losses']).replace(' db', ' dB'), target)

    def test_other_levels_still_refuse_for_dts_and_stay_a_label_loss_for_pcm(self):
        self.assertFalse(reencode.join_target_gate(track(), UNUSUAL, 'dts')['allowed'])
        self.assertTrue(reencode.join_target_gate(track(), UNUSUAL, 'pcm_s24le')['allowed'])

    def test_dolby_copy_difference_kind(self):
        self.assertTrue(reencode.downmix_difference_is_default({}, DEFAULT, 'ac3'))
        self.assertTrue(reencode.downmix_difference_is_default(DEFAULT, PLAIN, 'ac3'))
        self.assertFalse(reencode.downmix_difference_is_default({}, UNUSUAL, 'ac3'))
        self.assertFalse(reencode.downmix_difference_is_default(UNUSUAL, DEFAULT, 'ac3'))


class CheckTests(unittest.TestCase):
    def test_a_dts_clip_matched_to_default_ac3_files_is_offered_with_the_loss_to_agree(self):
        # a.mkv is the long AC-3 file with the default levels; b.mkv is a DTS clip with no readable downmix.
        result = check_by_file(AC3, DTS, {'a.mkv': DEFAULT, 'b.mkv': {'dialnorm': -31}}, lengths=(5000, 35))
        match = next(option for option in result['options'] if option['reference'] == 0)
        self.assertIn(ID, [item['id'] for item in match['losses']])

    def test_a_dolby_clip_with_default_levels_made_dts_lists_the_loss(self):
        result = check_by_file(DTS, AC3, {'a.mkv': {'dialnorm': -31}, 'b.mkv': DEFAULT}, lengths=(5000, 35))
        match = next(option for option in result['options'] if option['reference'] == 0)
        self.assertIn(ID, [item['id'] for item in match['losses']])

    def test_deliberate_levels_in_the_matched_ac3_file_still_refuse_the_match(self):
        result = check_by_file(AC3, DTS, {'a.mkv': UNUSUAL, 'b.mkv': {'dialnorm': -31}}, lengths=(5000, 35))
        self.assertNotIn(0, [option['reference'] for option in result['options']])
        # The match is refused with a plain reason naming the file's own downmix levels (D-491); the
        # 'listed to agree to' line belongs to the separate PCM fallback, not to this match.
        self.assertTrue(any(line.startswith('Not offered: a.mkv') or 'states its own downmix levels' in line
                            for line in result['differences']), result['differences'])
        self.assertTrue(any('states its own downmix levels' in line for line in result['differences']), result['differences'])

    def test_deliberate_levels_in_a_clip_still_refuse_dts(self):
        result = check_by_file(DTS, AC3, {'a.mkv': {'dialnorm': -31}, 'b.mkv': UNUSUAL}, lengths=(5000, 35))
        self.assertNotIn(0, [option['reference'] for option in result['options']])

    def test_two_default_ac3_files_match_without_any_loss_of_levels(self):
        result = check_by_file(AC3, audio('eac3', '5.1(side)', 6), {'a.mkv': DEFAULT, 'b.mkv': DEFAULT}, lengths=(5000, 35))
        match = next(option for option in result['options'] if option['reference'] == 0)
        self.assertNotIn(TEXT, ' '.join(item['id'] for item in match['losses']))


class PhraseTests(unittest.TestCase):
    def test_the_phrase_for_a_converted_track_is_the_id_the_box_shows(self):
        target = audio('dts', '5.1(side)', 6, profile='DTS')
        with patch.object(worker, 'join_track_settings', return_value=DEFAULT):
            phrases = worker.join_label_phrases(Path('b.mkv'), AC3, target, 2)
        self.assertTrue(any(p.startswith(ID) for p in phrases), phrases)


from test_join_dts_target import READY, DTS_OPTIONS, five_one_clip, stream_facts, NIGHT


@unittest.skipUnless(READY, 'FFmpeg with x264 and the DTS encoder, and MKVToolNix, are needed')
class EndToEndTests(unittest.TestCase):
    """A real FFmpeg Dolby Digital clip (its own default downmix levels, nothing pinned) joined with a DTS clip."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.dolby = five_one_clip(cls.folder / 'a.mkv', ['-c:a', 'ac3', '-b:a', '448k'], 4, 1)
        cls.dts = five_one_clip(cls.folder / 'b.mkv', DTS_OPTIONS, 3, 2)

    def run_join(self, name, accepted):
        output = self.folder / f'{name}.mkv'
        job = {'sources': [str(self.dolby), str(self.dts)], 'destination': str(output), 'trims': [{}, {}],
               'convertAudioTo': 1, 'acceptedLosses': accepted}
        with patch.object(worker, 'start_run_log', return_value=(output.with_suffix('.log'), None)), \
                patch.object(worker, 'close_run_log'), \
                patch.object(worker, 'report_failure', lambda stage, error: print(f'{stage}: {error}')), \
                patch('sys.stdout', new_callable=io.StringIO) as printed:
            try:
                worker.run_join_job(job)
            except SystemExit:
                pass
        return output, printed.getvalue()

    def test_the_default_levels_are_listed_and_the_join_makes_dts_once_they_are_agreed(self):
        movies = [worker.join_probe(self.dolby), worker.join_probe(self.dts)]
        options = worker.check_join_clips([self.dolby, self.dts], movies, [Fraction(4), Fraction(3)], 'keep', '.mkv')['options']
        dts_option = next(option for option in options if option['reference'] == 1)
        ids = [item['id'] for item in dts_option['losses']]
        self.assertIn('audio track 2: downmix levels (centre -4.5 dB, surround -6 dB) in clip 1', ids)
        # The reference in the job is the DTS clip's number (1); it converts clip 1 (Dolby) to DTS.
        output, printed = self.run_join('agreed', ids + [NIGHT.replace('clip 2', 'clip 1')])
        self.assertTrue(output.exists(), printed[-3000:])
        self.assertEqual(stream_facts(output)[0], 'dts')

    def test_without_the_agreement_nothing_is_written(self):
        output, printed = self.run_join('refused', [NIGHT.replace('clip 2', 'clip 1')])
        self.assertFalse(output.exists(), printed[-2000:])


if __name__ == '__main__':
    unittest.main()
