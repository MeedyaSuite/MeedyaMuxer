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


def settings_by_file(table):
    """A replacement for join_track_settings that answers by file name, so the clip and the file being matched can differ."""
    return lambda path, track: table.get(Path(path).name, {})


def check_by_file(first, second, table, lengths=(5000, 35), container='.mkv', speakers='keep'):
    """check_join_clips with a different frame-settings answer for each file (a.mkv and b.mkv)."""
    with patch.object(worker, 'join_track_settings', side_effect=settings_by_file(table)), \
            patch.object(worker.reencode, 'first_settings', side_effect=lambda ffmpeg, ffprobe, path, index, codec:
                         table.get(Path(path).name, {})), \
            patch.object(worker.reencode, 'refused_settings', return_value=[]):
        return worker.check_join_clips([Path('a.mkv'), Path('b.mkv')], [clip(first), clip(second)],
                                       [Fraction(v) for v in lengths], speakers, container)


# A Dolby track's settings as the reader gives them: stereo (acmod 2) so the Dolby Surround mark counts.
PLAIN_STEREO = {'acmod': 2, 'dialnorm': -31}
MARKED_STEREO = {'acmod': 2, 'dialnorm': -31, 'dsur_mode': 2}
LEVEL_STEREO = {'acmod': 2, 'dialnorm': -27}


class DolbyTargetLabelTests(unittest.TestCase):
    """A Dolby target writes the settings of the file being matched, not the clip's own (review of stage 1 and 2)."""

    def test_a_dialogue_level_the_matched_file_does_not_have_is_a_listed_loss_for_a_shorter_clip(self):
        # The short E-AC-3 clip states level -27; the long AC-3 clip (the one to match) states the ordinary -31 (D-515).
        result = check_by_file(audio('ac3'), audio('eac3'), {'a.mkv': PLAIN_STEREO, 'b.mkv': LEVEL_STEREO})
        match = next(option for option in result['options'] if option['reference'] == 0)
        self.assertIn('audio track 2: dialogue level -27 dB label in clip 2', [item['id'] for item in match['losses']])
        # The lossless choices stay, with the level listed as a loss for this clip only.
        pcm = next(option for option in result['options'] if option['reference'] == worker.LOSSLESS_AUDIO)
        self.assertIn('audio track 2: dialogue level in clip 2', [item['id'] for item in pcm['losses']])

    def test_a_dialogue_level_on_the_longer_clip_still_refuses_the_match(self):
        # Reversed lengths: the clip that states -27 is the longer one, so it never loses a label.
        result = check_by_file(audio('ac3'), audio('eac3'), {'a.mkv': PLAIN_STEREO, 'b.mkv': LEVEL_STEREO}, lengths=(35, 5000))
        self.assertNotIn(0, [option['reference'] for option in result['options']], result['options'])
        self.assertTrue(any('dialogue level would be lost' in line for line in result['differences']), result['differences'])

    def test_the_dolby_surround_mark_the_matched_file_lacks_is_a_listed_loss_to_agree_to(self):
        result = check_by_file(audio('ac3'), audio('eac3'), {'a.mkv': PLAIN_STEREO, 'b.mkv': MARKED_STEREO})
        match = next(option for option in result['options'] if option['reference'] == 0)
        ids = [item['id'] for item in match['losses']]
        self.assertIn('audio track 2: dolby surround mark in clip 2', ids)
        # Night-mode values are listed for the same clip, as D-486 asks.
        self.assertIn('audio track 2: night-mode values (dynamic range) in clip 2', ids)

    def test_a_label_the_matched_file_also_has_is_not_a_loss(self):
        result = check_by_file(audio('ac3'), audio('eac3'), {'a.mkv': MARKED_STEREO, 'b.mkv': MARKED_STEREO})
        match = next(option for option in result['options'] if option['reference'] == 0)
        self.assertNotIn('dolby surround mark', ' '.join(item['id'] for item in match['losses']))

    def test_dts_es_going_to_ac3_is_refused_unless_the_matched_file_has_the_mark(self):
        dts = audio('dts', '5.1(side)', 6)
        result = check_by_file(audio('ac3', '5.1(side)', 6), dts,
                               {'a.mkv': {'acmod': 7, 'dialnorm': -31}, 'b.mkv': {'dialnorm': -31, 'es_matrix': True}})
        self.assertNotIn(0, [option['reference'] for option in result['options']])
        self.assertTrue(any('Surround EX / DTS-ES mark would be lost' in line for line in result['differences']),
                        result['differences'])

    def test_a_loss_agreed_for_one_clip_does_not_approve_the_same_loss_for_another(self):
        first = worker.join_label_phrases(Path('a.mkv'), audio('ac3'), audio('pcm_s24le'), 1)
        second = worker.join_label_phrases(Path('b.mkv'), audio('ac3'), audio('pcm_s24le'), 2)
        self.assertTrue(first and second)
        self.assertFalse(set(map(worker.loss_items.predicted_name, first)) & set(map(worker.loss_items.predicted_name, second)))

    def test_iamf_is_refused_through_the_stream_groups_because_ffprobe_does_not_name_it(self):
        movie = clip(audio('opus', '5.1(side)', 6))
        movie['stream_groups'] = [{'type': 'IAMF Audio Element', 'streams': [{'index': 1}]}]
        with patch.object(worker, 'join_track_settings', return_value={}):
            answer = worker.join_gate(Path('a.mkv'), movie['streams'][1], audio('ac3', '5.1(side)', 6), movie=movie)
        self.assertFalse(answer['allowed'])
        self.assertIn('spatial or object sound', ' '.join(answer['reasons']))


class OnlyANonMajorityMatchTests(unittest.TestCase):
    def test_a_match_that_is_not_the_majority_is_offered_instead_of_crashing(self):
        # Short Auro-3D PCM stereo clip (b), long AC-3 5.1 clip (a), speakers mixed: no lossless choice can be made (Auro-3D
        # survives only same-channel 24-bit PCM) and a.mkv cannot be matched, yet matching b.mkv is possible.
        auro = audio('pcm_s24le', 'stereo', 2, tags={'language': 'eng', 'title': 'Auro-3D 9.1'}, auro='detected')
        with patch.object(worker, 'join_track_settings', return_value={}):
            result = worker.check_join_clips([Path('a.mkv'), Path('b.mkv')],
                                             [clip(audio('ac3', '5.1(side)', 6)), clip(auro)],
                                             [Fraction(5000), Fraction(35)], 'mix')
        self.assertTrue(result['options'])
        self.assertEqual([option['recommended'] for option in result['options']].count(True), 1)


class FlacContainerTests(unittest.TestCase):
    def test_flac_is_not_offered_for_mov_or_mp4_and_the_reason_is_listed(self):
        for container in ('.mov', '.mp4'):
            with self.subTest(container):
                result = check(audio('aac'), audio('ac3'))
                self.assertIn(worker.LOSSLESS_FLAC, [option['reference'] for option in result['options']])
                with patch.object(worker, 'join_track_settings', return_value={}):
                    narrowed = worker.check_join_clips([Path('a.mkv'), Path('b.mkv')], [clip(audio('aac')), clip(audio('ac3'))],
                                                       [Fraction(35), Fraction(5000)], 'keep', container)
                self.assertNotIn(worker.LOSSLESS_FLAC, [option['reference'] for option in narrowed['options']])
                self.assertIn(worker.LOSSLESS_AUDIO, [option['reference'] for option in narrowed['options']])
                self.assertTrue(any(line.startswith('Not offered:') and 'FLAC' in line for line in narrowed['differences']),
                                narrowed['differences'])

    def test_matching_a_flac_clip_is_not_offered_for_mov(self):
        flac = audio('flac', bits_per_raw_sample='24')
        with patch.object(worker, 'join_track_settings', return_value={}):
            result = worker.check_join_clips([Path('a.mkv'), Path('b.mkv')], [clip(flac), clip(audio('ac3'))],
                                             [Fraction(5000), Fraction(35)], 'keep', '.mov')
        self.assertNotIn(0, [option['reference'] for option in result['options']])

    def test_silence_for_a_flac_track_is_not_made_as_flac(self):
        self.assertEqual(worker.silence_format(audio('flac'))['codec_name'], 'pcm_s24le')
        self.assertEqual(worker.silence_format(audio('ac3'))['codec_name'], 'ac3')

    def test_two_flac_tracks_of_different_encodes_have_the_same_join_signature(self):
        # STREAMINFO bytes 10 to 13: 48 kHz, 2 channels, 24 bits; the checksum and length differ.
        info = bytes(10) + ((48000 << 12) | (1 << 9) | (23 << 4)).to_bytes(4, 'big') + bytes(20)
        other = bytes(7) + b'\x09\x09\x09' + info[10:] [:-1] + b'\x07'
        self.assertEqual(worker.flac_setup_hash(info, {}), 'flac:48000:2:24')
        self.assertEqual(worker.flac_setup_hash(b'fLaC\x00\x00\x00\x22' + other, {}), 'flac:48000:2:24')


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
            output, result = worker.convert_join_audio(self.clip, movie, [(track, target)], self.clip, self.folder / name,
                                                       clip=2)
        return result, messages

    def test_a_dolby_track_is_converted_to_flac_and_checked_sample_by_sample(self):
        result, messages = self.convert('plain', ['audio track 2: night-mode values (dynamic range) in clip 2'])
        self.assertEqual(result['streams'][1]['codec_name'], 'flac')
        # FLAC keeps the sound exactly, so no second round of compression is claimed.
        self.assertTrue(any('to FLAC' in line for line in messages), messages)
        self.assertFalse(any('second round' in line for line in messages), messages)

    def test_a_label_flac_cannot_hold_stops_the_conversion_until_it_is_agreed(self):
        with self.assertRaises(worker.UnagreedLosses):
            self.convert('refused', ['audio track 2: night-mode values (dynamic range) in clip 2'], LABELLED)
        agreed = ['audio track 2: dialogue level in clip 2', 'audio track 2: dolby surround mark in clip 2',
                  'audio track 2: night-mode values (dynamic range) in clip 2']
        result, _ = self.convert('agreed', agreed, LABELLED)
        self.assertEqual(result['streams'][1]['codec_name'], 'flac')

class BothWaysLabelTests(unittest.TestCase):
    """Round 3 of the review: a label only the MATCHED file states must not be written onto the converted track silently."""

    LEVEL = {'acmod': 7, 'dialnorm': -27}

    def test_a_clip_that_states_nothing_matched_to_a_file_at_minus_27_is_refused(self):
        self.assertEqual(worker.reencode.dolby_copy_differences({}, self.LEVEL, 'ac3'), ['dialnorm'])
        # The clip's own ordinary level, stated, is the same case.
        self.assertEqual(worker.reencode.dolby_copy_differences({'acmod': 7, 'dialnorm': -31}, self.LEVEL, 'ac3'), ['dialnorm'])

    def test_the_same_stated_level_passes_and_so_do_two_ordinary_files(self):
        self.assertEqual(worker.reencode.dolby_copy_differences(self.LEVEL, self.LEVEL, 'ac3'), [])
        self.assertEqual(worker.reencode.dolby_copy_differences({}, {'acmod': 7, 'dialnorm': -31}, 'ac3'), [])

    def test_downmix_levels_only_the_matched_file_states_are_refused_too(self):
        reference = {'acmod': 7, 'dialnorm': -31, 'center_mixlev': '0.500000', 'surround_mixlev': '0.500000'}
        self.assertEqual(worker.reencode.dolby_copy_differences({}, reference, 'ac3'), ['downmix'])

    def test_a_surround_mark_only_the_matched_file_has_is_found(self):
        reference = {'acmod': 2, 'dialnorm': -31, 'dsur_mode': 2}
        self.assertEqual(worker.reencode.dolby_copy_differences({'acmod': 2, 'dialnorm': -31}, reference, 'ac3'), ['surround_mark'])

    def test_a_pcm_clip_matched_to_a_dolby_file_at_minus_27_is_not_offered_that_match(self):
        with patch.object(worker, 'join_track_settings', side_effect=lambda path, track: {'acmod': 7, 'dialnorm': -27} if Path(path).name == 'a.mkv' else {}), \
                patch.object(worker.reencode, 'first_settings', return_value={'acmod': 7, 'dialnorm': -27}), \
                patch.object(worker.reencode, 'refused_settings', return_value=[]):
            result = worker.check_join_clips([Path('a.mkv'), Path('b.mkv')],
                                             [clip(audio('ac3', '5.1(side)', 6)), clip(audio('pcm_s16le', '5.1(side)', 6))],
                                             [Fraction(5000), Fraction(35)])
        self.assertNotIn(0, [option['reference'] for option in result['options']])
        # The matched file (a.mkv) states the level and the PCM clip does not: worded for that direction, not as a loss of the track's own.
        self.assertTrue(any('The file being matched states its own dialogue level, which this track does not state' in line
                            for line in result['differences']), result['differences'])
        self.assertFalse(any('would be lost' in line and 'Not offered' in line for line in result['differences']), result['differences'])

    def test_the_flac_block_range_never_states_a_size_under_16(self):
        from flac_streaminfo import stated_block_range
        self.assertEqual(stated_block_range(3, 4096), (16, 4096))
        self.assertEqual(stated_block_range(4096, 4096), (4096, 4096))
        self.assertEqual(stated_block_range(5, 9), (16, 16))

    def test_a_flac_reason_is_listed_once_and_names_mkv_only(self):
        for container in ('.mov', '.mp4'):
            with patch.object(worker, 'join_track_settings', return_value={}):
                result = worker.check_join_clips([Path('a.mkv'), Path('b.mkv')], [clip(audio('flac', '5.1(side)', 6)), clip(audio('ac3', '5.1(side)', 6))],
                                                 [Fraction(5000), Fraction(35)], 'keep', container)
            lines = [line for line in result['differences'] if 'FLAC' in line and line.startswith('Not offered')]
            self.assertEqual(len(lines), len(set(line.split(': ', 2)[-1] for line in lines)), lines)
            self.assertFalse(any('Choose MP4 or MKV' in line for line in lines), lines)



if __name__ == '__main__':
    unittest.main()
