# Tests for stage 2 of the join audio match (#661, D-485 to D-489): the gate wired into the join checks, the FLAC choice
# beside PCM, the majority-format pre-selection, labels listed as losses, and a real FLAC conversion.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html

"""Check-level tests use made-up probe dicts and a patched settings reader (no media); one class converts a real clip."""
from fractions import Fraction
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(ROOT / 'tests'))
import media_fixtures as media
import remux_helper as worker
from test_joining import audio, clip

# Frame settings of a Dolby track that states a dialogue level and a Dolby Surround mark.
LABELLED = {'dialnorm': -27, 'dsur_mode': 2, 'center_mixlev': '0.707106', 'surround_mixlev': '0.707106'}


def check(first, second, lengths=(35, 5000), settings=None):
    """Run check_join_clips on two made-up clips; `settings` is what the frame reader says for every Dolby or DTS track."""
    with patch.object(worker, 'join_track_settings', return_value=settings or {}):
        return worker.check_join_clips([Path('a.mkv'), Path('b.mkv')], [clip(first), clip(second)],
                                       [Fraction(v) for v in lengths])


class OfferedChoicesTests(unittest.TestCase):
    def test_flac_is_offered_beside_pcm(self):
        result = check(audio('aac'), audio('ac3'))
        references = [option['reference'] for option in result['options']]
        self.assertIn(worker.LOSSLESS_AUDIO, references)
        self.assertIn(worker.LOSSLESS_FLAC, references)
        flac = next(option for option in result['options'] if option['reference'] == worker.LOSSLESS_FLAC)
        self.assertIn('FLAC', flac['title'])
        self.assertFalse(flac['recommended'])

    def test_the_format_of_most_of_the_running_time_is_preselected_even_when_it_costs_a_second_compression(self):
        result = check(audio('aac'), audio('ac3'))
        first = result['options'][0]
        self.assertEqual(first['reference'], 1)
        self.assertTrue(first['recommended'])
        self.assertTrue(first['label'].startswith('Convert anyway'))
        self.assertIn('lowers its quality again', first['detail'])
        self.assertEqual([option['recommended'] for option in result['options']].count(True), 1)

    def test_labels_a_lossless_choice_cannot_hold_are_listed_losses_but_dolby_keeps_them(self):
        result = check(audio('ac3', '5.1(side)', 6), audio('aac', '5.1(side)', 6), lengths=(5000, 35), settings=LABELLED)
        by_reference = {option['reference']: option for option in result['options']}
        for reference in (worker.LOSSLESS_AUDIO, worker.LOSSLESS_FLAC):
            option = by_reference[reference]
            names = ' '.join(item['id'] for item in option['losses'])
            self.assertIn('dialogue level', names)
            self.assertIn('dolby surround mark', names)
            self.assertIn('Not kept', option['detail'])
        self.assertNotIn('dialogue level', ' '.join(item['id'] for item in by_reference[0]['losses']))

    def test_spatial_sound_the_old_checks_did_not_name_is_refused_with_a_reason(self):
        result = check(audio('dts', '5.1(side)', 6, profile='DTS-UHD P2'), audio('ac3', '5.1(side)', 6))
        self.assertEqual(result['options'], [])
        self.assertIn('spatial or object sound', ' '.join(result['differences']))

    def test_reasons_for_choices_left_out_are_listed(self):
        # A layout the Dolby encoders cannot hold: the Dolby match is left out, the lossless choices stay, and the reason shows.
        result = check(audio('ac3', '5.1(side)', 6), audio('eac3', '7.1', 8), lengths=(5000, 35))
        self.assertTrue(result['options'])
        self.assertTrue(any(line.startswith('Not offered:') for line in result['differences']), result['differences'])


@unittest.skipUnless(media.has_encoder('libx264') and shutil.which('mkvmerge'), 'FFmpeg with x264, and MKVToolNix, are needed')
class FlacConversionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.clip = cls.folder / 'dolby.mkv'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=160x90:r=25:d=3',
                  '-f', 'lavfi', '-i', 'sine=frequency=300:sample_rate=48000:duration=3', '-map', '0', '-map', '1',
                  '-c:v', 'libx264', '-bf', 0, '-g', 25, '-pix_fmt', 'yuv420p', '-c:a', 'ac3', '-b:a', '192k', '-ac', 2,
                  cls.clip)

    def convert(self, name, accepted, settings=None):
        movie = worker.join_probe(self.clip)
        track = movie['streams'][1]
        target = dict(track, codec_name='flac', profile=None, extradata_hash=None, bits_per_raw_sample=None, bit_rate=None)
        messages = []
        with patch.object(worker, 'join_track_settings', return_value=settings or {}), \
                patch.dict(worker.detail_approval, {'accepted': set(accepted), 'confirm': None}), \
                patch.object(worker, 'progress', messages.append):
            output, result = worker.convert_join_audio(self.clip, movie, [(track, target)], self.clip, self.folder / name)
        return result, messages

    def test_a_dolby_track_is_converted_to_flac_and_checked_sample_by_sample(self):
        result, messages = self.convert('plain', [])
        self.assertEqual(result['streams'][1]['codec_name'], 'flac')
        # FLAC keeps the sound exactly, so no second round of compression is claimed.
        self.assertTrue(any('to FLAC' in line for line in messages), messages)
        self.assertFalse(any('second round' in line for line in messages), messages)

    def test_a_label_flac_cannot_hold_stops_the_conversion_until_it_is_agreed(self):
        with self.assertRaises(worker.UnagreedLosses):
            self.convert('refused', [], LABELLED)
        agreed = ['audio track 2: dialogue level', 'audio track 2: dolby surround mark']
        result, _ = self.convert('agreed', agreed, LABELLED)
        self.assertEqual(result['streams'][1]['codec_name'], 'flac')


if __name__ == '__main__':
    unittest.main()
