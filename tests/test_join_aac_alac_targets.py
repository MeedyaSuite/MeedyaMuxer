# Tests for AAC and ALAC as join audio targets (#661, D-492): offered when the clip to match has them, gated like the other targets,
# the setup data a join must continue, and real joins decoded to prove sync, length, channel order and (for ALAC) every sample.
# Check-level tests use made-up probe dicts; the end-to-end tests make real clips with FFmpeg and join them in MKV, MP4 and MOV.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html

"""AAC and ALAC join targets: offered, gated, and proved by real joins."""
import array
import math
import shutil
import subprocess
import sys
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(ROOT / 'tests'))
import media_fixtures as media
import remux_helper as worker
import audio_reencode as reencode
from test_joining import audio, clip
from test_join_dts_target import (AC3_OPTIONS, DTS_OPTIONS, decoded, frame_count, join_clips, picture_offset_ms,
                                  stream_facts)

AAC_5_1 = audio('aac', '5.1', 6, profile='LC', bit_rate='448000')
AAC_STEREO = audio('aac', 'stereo', 2, profile='LC', bit_rate='192000')
ALAC_5_1 = audio('alac', '5.1', 6, bits_per_raw_sample='24')
AC3_5_1 = audio('ac3', '5.1(side)', 6, bit_rate='448000')
AC3_STEREO = audio('ac3', 'stereo', 2, bit_rate='192000')
# The ordinary downmix levels (-3 dB), so only the formats and the labels under test are in question.
PLAIN = {'acmod': 7, 'dialnorm': -31, 'center_mixlev': '0.707106', 'surround_mixlev': '0.707106'}
NIGHT = 'audio track 2: night-mode values (dynamic range) in clip 2'


def check(first, second, lengths=(5000, 35), container='.mkv', settings=PLAIN):
    """check_join_clips on two made-up clips whose frame settings (what the reader finds) are `settings`."""
    with patch.object(worker, 'join_track_settings', return_value=settings):
        return worker.check_join_clips([Path('a.mkv'), Path('b.mkv')], [clip(first), clip(second)],
                                       [Fraction(v) for v in lengths], 'keep', container)


def references(result):
    """The clip numbers (and lossless choice numbers) the result offers, in order."""
    return [option['reference'] for option in result['options']]


class GateTableTests(unittest.TestCase):
    """The central table says what AAC and ALAC hold and what they carry."""

    def test_both_are_join_targets_with_their_names(self):
        self.assertEqual(worker.JOIN_AUDIO_TARGETS['aac'], 'AAC')
        self.assertEqual(worker.JOIN_AUDIO_TARGETS['alac'], 'ALAC')
        self.assertTrue(reencode.JOIN_TARGET_CARRIES['aac']['lossy'])
        self.assertFalse(reencode.JOIN_TARGET_CARRIES['alac']['lossy'])
        self.assertTrue(worker.is_lossless_target('alac'))
        self.assertFalse(worker.is_lossless_target('aac'))

    def test_neither_carries_a_dolby_label(self):
        for target in ('aac', 'alac'):
            carries = reencode.JOIN_TARGET_CARRIES[target]['carries']
            self.assertEqual([name for name, value in carries.items() if value is True], [], target)

    def test_spatial_sound_is_refused_for_both(self):
        for target in ('aac', 'alac'):
            answer = reencode.join_target_gate(dict(AC3_5_1, profile='Dolby Digital Plus + Dolby Atmos'), {}, target)
            self.assertFalse(answer['allowed'], target)
            self.assertIn('spatial or object sound', answer['reasons'][0])

    def test_a_labelled_source_is_refused_for_lossy_aac_and_listed_as_a_loss_for_lossless_alac(self):
        settings = dict(PLAIN, dialnorm=-27)
        aac = reencode.join_target_gate(dict(AC3_5_1, channel_layout='5.1'), settings, 'aac')
        self.assertFalse(aac['allowed'])
        self.assertIn('AAC cannot keep this track\'s dialogue level (-27 dB)', aac['reasons'][0])
        alac = reencode.join_target_gate(dict(AC3_5_1, channel_layout='5.1'), settings, 'alac')
        self.assertTrue(alac['allowed'])
        self.assertIn('Dialogue level', [item['heading'] for item in alac['losses']])
        # ALAC adds no second round of compression, AAC does (for Dolby sound).
        self.assertNotIn('Re-encoded', [item['heading'] for item in alac['losses']])
        self.assertIn('Re-encoded', [item['heading'] for item in reencode.join_target_gate(
            dict(AC3_5_1, channel_layout='5.1'), PLAIN, 'aac')['losses']])

    def test_the_encoders_default_downmix_levels_and_night_mode_are_listed_for_aac(self):
        settings = {'acmod': 7, 'dialnorm': -31, 'center_mixlev': '0.594603', 'surround_mixlev': '0.500000'}
        answer = reencode.join_target_gate(dict(AC3_5_1, channel_layout='5.1'), settings, 'aac')
        self.assertTrue(answer['allowed'])
        headings = [item['heading'] for item in answer['losses']]
        self.assertIn('Downmix levels (centre -4.5 dB, surround -6 dB)', headings)
        self.assertIn('Dynamic range compression values', headings)

    def test_the_speaker_arrangements_each_encoder_holds(self):
        for layout, channels in (('5.1', 6), ('stereo', 2), ('7.1', 8), ('mono', 1)):
            self.assertTrue(reencode.join_target_gate(dict(AC3_5_1, channel_layout=layout, channels=channels), PLAIN, 'aac')['allowed'], layout)
        # ALAC holds 7.1(wide), not the ordinary 7.1; AAC does not hold 5.1(side) under that name (it writes it as 5.1).
        self.assertFalse(reencode.join_target_gate(dict(AC3_5_1, channel_layout='7.1', channels=8), PLAIN, 'alac')['allowed'])
        self.assertTrue(reencode.join_target_gate(dict(AC3_5_1, channel_layout='7.1(wide)', channels=8), PLAIN, 'alac')['allowed'])
        self.assertFalse(reencode.join_target_gate(dict(AC3_5_1, channel_layout='5.1(side)'), PLAIN, 'aac')['allowed'])

    def test_aac_cannot_be_made_at_a_rate_it_does_not_hold(self):
        answer = reencode.join_target_gate(dict(AC3_5_1, channel_layout='5.1', sample_rate='192000'), PLAIN, 'aac')
        self.assertFalse(answer['allowed'])
        self.assertIn('cannot be made at 192000 Hz', answer['reasons'][0])


class BitRateTests(unittest.TestCase):
    def test_aac_is_made_at_a_rate_for_its_channel_count(self):
        self.assertEqual([worker.join_target_rate({'codec_name': 'aac', 'channels': n}) for n in (1, 2, 6, 8)],
                         [96000, 192000, 448000, 576000])
        self.assertIsNone(worker.join_target_rate({'codec_name': 'alac', 'channels': 6}))
        self.assertEqual(worker.join_target_rate({'codec_name': 'dts', 'channels': 6}), 1_509_000)


class SetupHashTests(unittest.TestCase):
    def test_the_no_sbr_note_of_ffmpegs_aac_encoder_is_ignored_and_nothing_else(self):
        plain = bytes.fromhex('11b0')
        self.assertEqual(worker.aac_setup_hash(plain), worker.aac_setup_hash(bytes.fromhex('11b056e500')))
        # Another note (SBR present) or a written-out speaker description keeps every byte.
        self.assertNotEqual(worker.aac_setup_hash(plain), worker.aac_setup_hash(bytes.fromhex('11b056e508')))
        self.assertNotEqual(worker.aac_setup_hash(bytes.fromhex('1180')), worker.aac_setup_hash(bytes.fromhex('118056e500')))
        self.assertIsNone(worker.aac_setup_hash(b''))

    def test_alac_leaves_out_the_frame_size_and_bit_rate_each_encode_states(self):
        def cookie(max_bytes, average):
            body = (b'\x00\x00\x10\x00\x00\x18\x28\x0a\x0e\x06\x00\xff' + max_bytes.to_bytes(4, 'big')
                    + average.to_bytes(4, 'big') + (48000).to_bytes(4, 'big'))
            return b'\x00\x00\x00\x24alac\x00\x00\x00\x00' + body
        self.assertEqual(worker.alac_setup_hash(cookie(70000, 6_000_000)), worker.alac_setup_hash(cookie(90000, 5_000_000)))
        self.assertIn('alac:4096:24:40:10:14:6:48000', worker.alac_setup_hash(cookie(1, 1)))
        self.assertIsNone(worker.alac_setup_hash(b'short'))


class OfferedTests(unittest.TestCase):
    def test_aac_is_offered_and_preselected_when_its_clip_is_the_longest(self):
        result = check(AAC_5_1, AC3_5_1)
        first = result['options'][0]
        self.assertEqual((first['reference'], first['recommended']), (0, True))
        self.assertIn('Dolby Digital 5.1(side) 448 kbit/s → AAC 5.1 448 kbit/s', first['detail'])
        self.assertIn('already compressed', first['detail'])
        self.assertIn(worker.LOSSLESS_FLAC, references(result))

    def test_the_single_longest_clips_format_is_preselected_even_when_two_shorter_clips_share_another(self):
        # D-492: 40 minutes of AAC beside two 30-minute Dolby clips. The two Dolby clips cover more time together; the longest
        # single clip is the AAC one, so it is pre-selected.
        names = [Path(n) for n in ('a.mkv', 'b.mkv', 'c.mkv')]
        movies = [clip(AAC_5_1), clip(AC3_5_1), clip(AC3_5_1)]
        with patch.object(worker, 'join_track_settings', return_value=PLAIN):
            result = worker.check_join_clips(names, movies, [Fraction(2400), Fraction(1800), Fraction(1800)], 'keep', '.mkv')
        recommended = next(option for option in result['options'] if option['recommended'])
        self.assertEqual(recommended['reference'], 0)
        # With the Dolby clips each a little longer than the AAC one the Dolby format is pre-selected.
        with patch.object(worker, 'join_track_settings', return_value=PLAIN):
            result = worker.check_join_clips(names, movies, [Fraction(1000), Fraction(1800), Fraction(1700)], 'keep', '.mkv')
        self.assertEqual(next(option for option in result['options'] if option['recommended'])['reference'], 1)

    def test_a_tie_in_length_takes_the_lowest_clip_number(self):
        self.assertEqual(worker.clips_by_longest(
            [clip(AC3_5_1), clip(AAC_5_1), clip(AC3_5_1)], [Fraction(5), Fraction(5), Fraction(4)]), [0, 1, 2])

    def test_aac_is_offered_in_each_container_that_holds_it_and_a_reason_is_given_for_another(self):
        for container in ('.mkv', '.mp4', '.mov'):
            self.assertEqual(references(check(AAC_5_1, AC3_5_1, container=container))[0], 0, container)
        result = check(AAC_5_1, AC3_5_1, container='.avi')
        self.assertNotIn(0, references(result))
        self.assertIn('Not offered: b.mkv audio differs, and AAC can only be written into MKV, MP4 or MOV files.', result['differences'])

    def test_other_kinds_of_aac_are_never_made(self):
        for profile in ('HE-AAC', 'HE-AACv2', 'xHE-AAC', 'LD', 'ELD'):
            result = check(dict(AAC_5_1, profile=profile), AC3_5_1)
            self.assertNotIn(0, references(result), profile)
            self.assertIn('only AAC-LC', ' '.join(result['differences']))

    def test_a_dialogue_level_on_a_shorter_clip_is_a_listed_loss_for_aac_but_blocks_when_not_shorter(self):
        # D-515: the Dolby clip (35 s) is shorter than the AAC clip being matched (5000 s).
        result = check(AAC_5_1, AC3_5_1, settings=dict(PLAIN, dialnorm=-27))
        first = result['options'][0]
        self.assertEqual(first['reference'], 0)
        self.assertIn('audio track 2: dialogue level -27 dB label in clip 2', [item['id'] for item in first['losses']])
        # Not shorter: the old refusal, and the lossless choices stay.
        result = check(AAC_5_1, AC3_5_1, lengths=(35, 5000), settings=dict(PLAIN, dialnorm=-27))
        self.assertNotIn(0, references(result))
        self.assertIn('AAC cannot keep this track\'s dialogue level (-27 dB)', ' '.join(result['differences']))
        self.assertIn(worker.LOSSLESS_FLAC, references(result))

    def test_night_mode_values_are_listed_as_an_agreed_loss_for_the_converted_clip(self):
        first = check(AAC_5_1, AC3_5_1)['options'][0]
        self.assertIn(NIGHT, [item['id'] for item in first['losses']])

    def test_a_speaker_arrangement_aac_would_reshuffle_is_refused(self):
        # A 7.1 clip made to match 7.1(wide) AAC would move sound between speakers (side to front-centre-left/right).
        result = check(audio('aac', '7.1(wide)', 8, profile='LC'), audio('ac3', '7.1', 8))
        self.assertNotIn(0, references(result))
        self.assertIn('would move sound between speakers', ' '.join(result['differences']))

    def test_five_one_by_side_and_by_back_are_the_same_speakers(self):
        self.assertTrue(worker.join_same_speakers('5.1', '5.1(side)'))
        self.assertTrue(worker.join_same_speakers('quad(side)', 'quad'))
        self.assertFalse(worker.join_same_speakers('quad', '4.0'))
        self.assertFalse(worker.join_same_speakers(None, None))

    def test_alac_is_offered_for_mkv_only_with_the_reason_for_the_others(self):
        self.assertEqual(references(check(ALAC_5_1, AC3_5_1))[0], 0)
        for container in ('.mp4', '.mov'):
            result = check(ALAC_5_1, AC3_5_1, container=container)
            self.assertNotIn(0, references(result), container)
            self.assertIn('Not offered: b.mkv audio differs, and ALAC sound cannot be lined up in an MP4 or MOV join yet.',
                          ' '.join(result['differences']))

    def test_alac_is_lossless_so_a_lossy_source_is_not_called_a_second_compression(self):
        first = check(ALAC_5_1, AC3_5_1)['options'][0]
        self.assertNotIn('⚠', first['detail'])
        self.assertNotIn('Convert anyway', first['label'])

    def test_alac_labels_it_cannot_hold_are_listed_for_agreement_not_refused(self):
        result = check(ALAC_5_1, AC3_5_1, settings=dict(PLAIN, dialnorm=-27))
        first = result['options'][0]
        self.assertEqual(first['reference'], 0)
        self.assertIn('audio track 2: dialogue level in clip 2', [item['id'] for item in first['losses']])

    def test_alac_at_a_depth_it_cannot_be_made_at_gives_a_reason(self):
        result = check(dict(ALAC_5_1, bits_per_raw_sample='20'), AC3_5_1)
        self.assertNotIn(0, references(result))
        self.assertIn('ALAC at 20 bits per sample cannot be made here', ' '.join(result['differences']))

    def test_atmos_beside_aac_is_never_converted(self):
        atmos = audio('eac3', '5.1(side)', 6, profile='Dolby Digital Plus + Dolby Atmos')
        result = check(AAC_5_1, atmos)
        self.assertNotIn(0, references(result))

    def test_silence_is_never_made_as_aac_or_alac(self):
        for codec in ('aac', 'alac'):
            self.assertEqual(worker.silence_format(audio(codec, '5.1', 6))['codec_name'], 'pcm_s24le')

    def test_the_label_names_the_new_formats(self):
        self.assertEqual(worker.join_audio_label(AAC_5_1), 'AAC 5.1 448 kbit/s')
        self.assertEqual(worker.join_audio_label(ALAC_5_1), 'ALAC 5.1')


READY = bool(media.FFMPEG and shutil.which('mkvmerge') and media.has_encoder('libx264') and media.has_encoder('aac')
             and media.has_encoder('alac'))
AAC_OPTIONS = ['-c:a', 'aac', '-b:a', '448k']
ALAC_OPTIONS = ['-c:a', 'alac']
# One tone for each speaker of a 5.1 clip; the bass-effects speaker only holds low sound, so its tone is low.
TONES = (440, 770, 1100, 60, 1760, 2090)


def start_offset_ms(joined, clip, rate=48000):
    """How many milliseconds LATE (negative: early) the FIRST clip's own sound plays in a joined file, read by decoding the joined
    file from its very start instead of seeking into it. (A seek into the start of a file whose sound begins with AAC start-up
    samples is itself about 12 ms off, so the picture-based measure is not used for the first clip; a join of plain AAC clips with
    nothing converted shows the same 12 ms, and the joined sound decodes exactly like the clip's own.)"""
    done = subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-i', str(joined), '-map', '0:a:0', '-t', '0.5', '-ac', '1',
                           '-c:a', 'pcm_s16le', '-f', 's16le', '-'], check=True, capture_output=True)
    heard = array.array('h')
    heard.frombytes(done.stdout[:len(done.stdout) // 2 * 2])
    wanted = decoded(clip)
    # 0.1 s into the sound (4800 samples at 48 kHz), 1500 samples long, searched 1500 samples each way.
    begin = round(rate / 10)
    piece = heard[begin:begin + 1500]
    best = max((sum(a * b for a, b in zip(piece, wanted[begin + lag:begin + lag + 1500])), lag) for lag in range(-1500, 1500))[1]
    return -best * 1000 / rate


def clip_offset_ms(joined, clips, number, frames_before, rate=48000):
    """The offset of clip `number` against its own pictures in the joined file, by the method that suits its place."""
    return (start_offset_ms(joined, clips[number], rate) if number == 0
            else picture_offset_ms(joined, clips[number], frames_before, rate))


def six_tone_clip(path, sound, seconds=3):
    """A clip whose six speakers each carry a tone of their own (the bass-effects speaker a low one), named as 5.1(side), so a
    reordered or mixed speaker shows as the wrong tone on a speaker."""
    sources = [f'sine=f={TONES[n]}:r=48000:d={seconds}' for n in range(6)]
    graph = ''.join(f'{source}[s{n}];' for n, source in enumerate(sources)) + (
        ''.join(f'[s{n}]' for n in range(6)) + 'amerge=inputs=6,channelmap=channel_layout=5.1(side),volume=0.25[a]')
    inputs = []
    for _ in range(1):
        inputs += ['-f', 'lavfi', '-i', f'testsrc2=s=320x240:r=25:d={seconds}']
    subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-y', *inputs, '-filter_complex', graph, '-map', '0:v', '-map', '[a]',
                    '-c:v', 'libx264', '-g', '25', '-pix_fmt', 'yuv420p', '-flags', '+cgop', *sound, str(path)],
                   check=True, capture_output=True)
    return path


def channel_tones(path, start=0.5, length=0.5):
    """For each of the six decoded speakers of the first sound track: the index (0 to 5) of the tone it carries most, found
    over `length` seconds from `start`. Uses the Goertzel measure, which needs no libraries."""
    done = subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-ss', str(start), '-i', str(path), '-map', '0:a:0', '-t', str(length),
                           '-c:a', 'pcm_s16le', '-f', 's16le', '-'], check=True, capture_output=True).stdout
    samples = array.array('h')
    samples.frombytes(done[:len(done) // 2 * 2])
    found = []
    for speaker in range(6):
        track = samples[speaker::6]
        powers = []
        for tone in range(6):
            omega = 2 * math.pi * TONES[tone] / 48000
            c, s1, s2 = 2 * math.cos(omega), 0.0, 0.0
            for value in track:
                s1, s2 = value + c * s1 - s2, s1
            powers.append(s1 * s1 + s2 * s2 - c * s1 * s2)
        found.append(max(range(6), key=powers.__getitem__))
    return found


@unittest.skipUnless(READY, 'FFmpeg with x264, AAC and ALAC, and MKVToolNix, are needed')
class AacAlacJoinEndToEndTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)

    def clip(self, name, options, seconds, seed, extension):
        from test_join_dts_target import five_one_clip
        return five_one_clip(self.folder / f'{name}{extension}', options, seconds, seed)

    def three_clips(self, name, extension, position, seconds=2.0, others=2.0, target_options=AAC_OPTIONS):
        """Three clips: the one at `position` is Dolby and `seconds` long, the rest are in the target format and `others` long;
        returns (clips, reference clip number)."""
        clips = [self.clip(f'{name}{number}', AC3_OPTIONS if number == position else target_options,
                           seconds if number == position else others, number + 1, extension) for number in range(3)]
        return clips, (position + 1) % 3

    def test_a_dolby_clip_joins_an_aac_clip_as_aac_in_sync_in_each_container_and_position(self):
        for extension in ('.mkv', '.mp4', '.mov'):
            for position in range(3):
                name = f'aac-{extension[1:]}-{position}'
                with self.subTest(extension=extension, position=position):
                    clips, reference = self.three_clips(name, extension, position)
                    output = join_clips(self.folder, name, clips, reference, extension)
                    self.assertEqual(stream_facts(output)[0], 'aac')
                    offset = clip_offset_ms(output, clips, position, 50 * position)
                    self.assertLessEqual(abs(offset), 2.0, f'{offset:+.2f} ms')
                    # The clips that were not converted stay exactly where they were.
                    for other in (n for n in range(3) if n != position):
                        self.assertLessEqual(abs(clip_offset_ms(output, clips, other, 50 * other)), 2.0)

    def test_clip_lengths_that_are_not_whole_frames_neither_overrun_nor_drift(self):
        # 3.0, 2.52, 3.04 and 0.5 s: before a fix for DTS the first two ran past their pictures in a first or middle clip.
        for extension in ('.mkv', '.mp4', '.mov'):
            for seconds in (3.0, 2.52, 3.04, 0.5):
                for position in (0, 1):
                    name = f'aac-tail-{extension[1:]}-{seconds}-{position}'
                    with self.subTest(extension=extension, seconds=seconds, position=position):
                        clips, reference = self.three_clips(name, extension, position, seconds, 3.04)
                        output = join_clips(self.folder, name, clips, reference, extension)
                        before = sum(frame_count(path) for path in clips[:position])
                        self.assertLessEqual(abs(clip_offset_ms(output, clips, position, before)), 2.0)
                        # The same three clips as plain AAC with nothing converted join to the same length, within 4 ms (192 samples):
                        # AAC joins keep each later clip's start-up sound (about 2000 to 3000 samples in all), converted or not.
                        plain = [self.clip(f'{name}-plain{number}', AAC_OPTIONS, seconds if number == position else 3.04, number + 1, extension)
                                 for number in range(3)]
                        baseline = join_clips(self.folder, f'{name}-plain', plain, None, extension)
                        change = len(decoded(output)) - sum(len(decoded(path)) for path in clips)
                        plain_change = len(decoded(baseline)) - sum(len(decoded(path)) for path in plain)
                        self.assertLessEqual(abs(change - plain_change), 192, f'{change} against {plain_change} samples')

    def test_each_speaker_keeps_its_own_tone_through_a_conversion_to_aac(self):
        for extension in ('.mkv', '.mp4'):
            with self.subTest(extension):
                # The target clip, and the clip to convert (AC-3 from the same six tones).
                target = six_tone_clip(self.folder / f'tone-aac{extension}', AAC_OPTIONS)
                source = six_tone_clip(self.folder / f'tone-ac3{extension}', AC3_OPTIONS)
                self.assertEqual(channel_tones(source), [0, 1, 2, 3, 4, 5])
                output = join_clips(self.folder, f'tone-out{extension}', [target, source], 0, extension)
                # The converted second clip plays from 3 s on.
                self.assertEqual(channel_tones(output, start=3.5), [0, 1, 2, 3, 4, 5])
                self.assertEqual(channel_tones(output, start=0.5), [0, 1, 2, 3, 4, 5])

    def test_a_dolby_clip_joins_an_alac_clip_as_alac_with_every_sample_exact(self):
        first = self.clip('alac-a', ALAC_OPTIONS, 4, 1, '.mkv')
        second = self.clip('alac-b', AC3_OPTIONS, 3, 2, '.mkv')
        movies = [worker.join_probe(first), worker.join_probe(second)]
        options = worker.check_join_clips([first, second], movies, [Fraction(4), Fraction(3)], 'keep', '.mkv')['options']
        self.assertEqual((options[0]['reference'], options[0]['recommended']), (0, True))
        output = join_clips(self.folder, 'alac-out', [first, second], 0, '.mkv')
        self.assertEqual(stream_facts(output)[0], 'alac')
        raw = lambda path: subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-i', str(path), '-map', '0:a:0', '-f', 's32le', '-'],
                                          check=True, capture_output=True).stdout
        joined = raw(output)
        # The clip that was already ALAC is untouched, to the sample; the converted clip follows with the Dolby clip's own decoded
        # sound (decoded at full range, 24 bits, as the conversion decodes it).
        self.assertTrue(joined.startswith(raw(first)))
        converted = subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-drc_scale', '0', '-i', str(second), '-map', '0:a:0',
                                    '-c:a', 'pcm_s24le', '-f', 's24le', '-'], check=True, capture_output=True).stdout
        decoded_out = subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-i', str(output), '-map', '0:a:0', '-ss', '4',
                                      '-c:a', 'pcm_s24le', '-f', 's24le', '-'], check=True, capture_output=True).stdout
        self.assertEqual(decoded_out[:len(converted)], converted)
        self.assertLessEqual(abs(picture_offset_ms(output, second, 100)), 2.0)

    def test_alac_is_refused_in_mp4_with_a_plain_reason_and_nothing_saved(self):
        first = self.clip('alac-mp4-a', ALAC_OPTIONS, 2, 1, '.mkv')
        second = self.clip('alac-mp4-b', AC3_OPTIONS, 2, 2, '.mkv')
        with self.assertRaises(AssertionError) as raised:
            join_clips(self.folder, 'alac-mp4-out', [first, second], 0, '.mp4')
        self.assertIn('ALAC sound cannot be lined up', str(raised.exception))

    def test_aac_from_apples_encoder_is_not_matched_by_this_ffmpeg_and_the_lossless_route_remains(self):
        # Apple's encoder starts its sound 2112 samples early and FFmpeg's 1024, so the two cannot be joined in step (measured 21 December
        # 2026, round 1 review): AAC is not offered to match an Apple-made clip, and the lossless choices are.
        if not media.has_encoder('aac_at'):
            self.skipTest('the Apple AAC encoder is not in this FFmpeg')
        first = self.clip('apple-a', ['-c:a', 'aac_at', '-b:a', '384k'], 3, 1, '.mkv')
        second = self.clip('apple-b', AC3_OPTIONS, 2, 2, '.mkv')
        movies = [worker.join_probe(first), worker.join_probe(second)]
        offered = references(worker.check_join_clips([first, second], movies, [Fraction(3), Fraction(2)], 'keep', '.mkv'))
        self.assertNotIn(0, offered)
        self.assertIn(worker.LOSSLESS_FLAC, offered)

    def layout_clip(self, name, layout, rate, options, seconds, seed, extension='.mkv'):
        """A tiny H.264 clip whose sound is noise in `layout` at `rate` Hz, written with the sound `options`."""
        path = self.folder / f'{name}{extension}'
        subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', f'testsrc2=s=320x240:r=25:d={seconds}',
                        '-f', 'lavfi', '-i', f'anoisesrc=r={rate}:a=0.3:seed={seed}:d={seconds},aformat=channel_layouts={layout}',
                        '-c:v', 'libx264', '-g', '25', '-pix_fmt', 'yuv420p', '-flags', '+cgop', *options, str(path)],
                       check=True, capture_output=True)
        return path

    def test_stereo_at_44_1_khz_is_made_as_aac_at_the_same_rate_and_in_sync(self):
        first = self.layout_clip('st-a', 'stereo', 44100, ['-c:a', 'aac', '-b:a', '192k'], 3, 1)
        second = self.layout_clip('st-b', 'stereo', 44100, ['-c:a', 'ac3', '-b:a', '192k'], 2, 2)
        output = join_clips(self.folder, 'st-out', [first, second], 0, '.mkv')
        self.assertEqual(stream_facts(output), ['aac', '44100', 'stereo'])
        self.assertLessEqual(abs(picture_offset_ms(output, second, 75, 44100)), 2.0)

    def test_seven_one_lossless_sound_is_made_as_seven_one_aac_without_a_second_compression(self):
        first = self.layout_clip('sv-a', '7.1', 48000, ['-c:a', 'aac', '-b:a', '576k'], 3, 1)
        second = self.layout_clip('sv-b', '7.1', 48000, ['-c:a', 'flac'], 2, 2)
        movies = [worker.join_probe(first), worker.join_probe(second)]
        options = worker.check_join_clips([first, second], movies, [Fraction(3), Fraction(2)], 'keep', '.mkv')['options']
        self.assertEqual((options[0]['reference'], options[0]['recommended']), (0, True))
        self.assertNotIn('already compressed', options[0]['detail'])
        output = join_clips(self.folder, 'sv-out', [first, second], 0, '.mkv')
        self.assertEqual(stream_facts(output), ['aac', '48000', '7.1'])
        self.assertLessEqual(abs(picture_offset_ms(output, second, 75)), 2.0)

    def test_a_16_bit_alac_clip_keeps_the_stream_at_16_bits_beside_16_bit_sound_and_is_not_offered_beside_lossy_sound(self):
        first = self.layout_clip('al16-a', 'stereo', 48000, ['-c:a', 'alac', '-sample_fmt', 's16p'], 3, 1)
        lossless = self.layout_clip('al16-b', 'stereo', 48000, ['-c:a', 'pcm_s16le'], 2, 2)
        output = join_clips(self.folder, 'al16-out', [first, lossless], 0, '.mkv')
        facts = lambda path: subprocess.run([shutil.which('ffprobe'), '-v', 'error', '-select_streams', 'a:0', '-show_entries',
                                             'stream=codec_name,bits_per_raw_sample', '-of', 'csv=p=0', str(path)],
                                            check=True, capture_output=True).stdout.decode().strip()
        self.assertEqual(facts(output), 'alac,16')
        raw = lambda path, skip=0: subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-i', str(path), '-map', '0:a:0', '-ss', str(skip),
                                                   '-f', 's16le', '-'], check=True, capture_output=True).stdout
        # Every sample of the converted clip is the clip's own, to the sample.
        self.assertEqual(raw(output, 3)[:len(raw(lossless))], raw(lossless))
        self.assertLessEqual(abs(picture_offset_ms(output, lossless, 75)), 2.0)
        # Beside Dolby sound the 16-bit ALAC match would round decoded lossy sound: not offered, with the reason.
        lossy = self.layout_clip('al16-c', 'stereo', 48000, ['-c:a', 'ac3', '-b:a', '192k'], 2, 3)
        movies = [worker.join_probe(first), worker.join_probe(lossy)]
        result = worker.check_join_clips([first, lossy], movies, [Fraction(3), Fraction(2)], 'keep', '.mkv')
        self.assertNotIn(0, references(result))
        self.assertIn('ALAC at 16 bits would round the sound', ' '.join(result['differences']))

    def test_aac_beside_a_layout_it_would_reshuffle_is_refused_and_nothing_is_saved(self):
        first = self.layout_clip('rs-a', '7.1(wide)', 48000, ['-c:a', 'aac', '-b:a', '576k'], 2, 1)
        second = self.layout_clip('rs-b', '7.1', 48000, ['-c:a', 'flac'], 2, 2)
        movies = [worker.join_probe(first), worker.join_probe(second)]
        result = worker.check_join_clips([first, second], movies, [Fraction(2), Fraction(2)], 'keep', '.mkv')
        self.assertNotIn(0, references(result))
        self.assertIn('would move sound between speakers', ' '.join(result['differences']))

    def test_the_run_log_names_the_format_the_rate_and_the_second_compression(self):
        clips, reference = self.three_clips('log', '.mkv', 1)
        output = self.folder / 'log-out.mkv'
        import io
        job = {'sources': [str(path) for path in clips], 'destination': str(output), 'trims': [{}, {}, {}],
               'convertAudioTo': reference, 'acceptedLosses': [
                   f'audio track {track}: night-mode values (dynamic range) in clip {number}' for track in (1, 2) for number in (1, 2, 3)]}
        with patch.object(worker, 'start_run_log', return_value=(output.with_suffix('.log'), None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO) as printed:
            worker.run_join_job(job)
        text = printed.getvalue()
        self.assertIn('from Dolby Digital 5.1(side) 448 kbit/s to AAC 5.1 448 kbit/s', text)
        self.assertIn('second round of lossy compression', text)
        self.assertIn('ms out (limit 2 ms)', text)

KINDS = {'flac': ['-c:a', 'flac'], 'ffmpeg': ['-c:a', 'aac'], 'apple': ['-c:a', 'aac_at'], 'dolby': ['-c:a', 'ac3', '-center_mixlev', '0.707106', '-surround_mixlev', '0.707106']}


@unittest.skipUnless(media.has_encoder('aac_at'), 'the Apple AAC encoder is not in this FFmpeg')
class AacMakersAndRatesTests(unittest.TestCase):
    """Round 1 review of D-492: AAC made by FFmpeg and by Apple start differently (1024 and 2112 samples of start-up), and AAC at 16 kHz
    and below is longer than 50 ms in one frame. Every option a check offers must join in sync, in every order and container."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)

    def made(self, name, kind, layout, rate, seed, extension, seconds=2):
        """A short clip whose sound is `kind` ('ffmpeg', 'apple', 'dolby' or 'flac') AAC, AC-3 or FLAC in `layout` at `rate` Hz."""
        rate_options = [] if kind == 'flac' else ['-b:a', '384k' if layout == '5.1' else '128k']
        return AacAlacJoinEndToEndTests.layout_clip(self, f'{name}{extension[1:]}', layout, rate, [*KINDS[kind], *rate_options],
                                                    seconds, seed, extension)

    def every_offer_joins_in_sync(self, name, kinds, layout, extension, rate=48000):
        """Join the clips in the given order once for each option the check offers; return the references offered."""
        clips = [self.made(f'{name}{number}', kind, layout, rate, number + 1, extension) for number, kind in enumerate(kinds)]
        movies = [worker.join_probe(path) for path in clips]
        lengths = [Fraction(movie['format']['duration']) for movie in movies]
        offered = references(worker.check_join_clips(clips, movies, lengths, 'keep', extension))
        # Lossless PCM in MP4 and MOV is refused for Apple-made AAC (a gap in its start), before and after this change: not judged here.
        for reference in (r for r in offered if r != worker.LOSSLESS_AUDIO):
            with self.subTest(name=name, offered=reference):
                output = join_clips(self.folder, f'{name}-{reference}', clips, reference, extension)
                for number in range(len(clips)):
                    self.assertLessEqual(abs(clip_offset_ms(output, clips, number, 50 * number, rate)), 2.0, f'clip {number + 1}')
        return offered

    def test_ffmpeg_and_apple_aac_are_different_kinds_and_every_offer_joins_in_sync_in_every_order_and_container(self):
        orders = (('ffmpeg', 'apple'), ('apple', 'ffmpeg'), ('dolby', 'apple'), ('apple', 'dolby'), ('dolby', 'ffmpeg'))
        for extension in ('.mkv', '.mp4', '.mov'):
            for layout in ('stereo', '5.1'):
                for number, kinds in enumerate(orders):
                    name = f'mk-{layout[0]}-{number}-'
                    offered = self.every_offer_joins_in_sync(name, kinds, layout, extension)
                    with self.subTest(extension=extension, layout=layout, kinds=kinds):
                        # A route always remains.
                        self.assertTrue(offered)

    def test_the_two_makers_have_different_setup_signatures_and_ffmpeg_with_ffmpeg_still_matches(self):
        for layout in ('stereo', '5.1'):
            tracks = {kind: worker.join_probe(self.made(f'sg-{layout[0]}', kind, layout, 48000, 1, '.mkv'))['streams'][1]
                      for kind in ('ffmpeg', 'apple')}
            # What decides whether AAC is offered tells them apart; the plain-join check keeps the raw bytes, as before AAC was a target.
            self.assertNotEqual(tracks['ffmpeg']['join_offer_hash'], tracks['apple']['join_offer_hash'])
            self.assertNotIn('join_setup_hash', tracks['ffmpeg'])
            self.assertNotEqual(worker.join_track_signature(tracks['ffmpeg'])['extradata_hash'],
                                worker.join_track_signature(tracks['apple'])['extradata_hash'])
        self.assertNotEqual(worker.aac_setup_hash(bytes.fromhex('1190'), 1024), worker.aac_setup_hash(bytes.fromhex('1190'), 2112))
        self.assertEqual(worker.aac_setup_hash(bytes.fromhex('119056e500'), 1024), worker.aac_setup_hash(bytes.fromhex('1190'), 1024))

    def test_aac_at_low_sample_rates_is_offered_only_when_it_joins_in_sync(self):
        for rate in (8000, 11025, 16000, 22050):
            for extension in ('.mkv', '.mp4'):
                with self.subTest(rate=rate, extension=extension):
                    self.every_offer_joins_in_sync(f'lr{rate}-', ('ffmpeg', 'flac'), 'stereo', extension, rate)
                    self.every_offer_joins_in_sync(f'ld{rate}-', ('flac', 'ffmpeg'), 'stereo', extension, rate)


@unittest.skipUnless(READY, 'FFmpeg with x264, AAC and ALAC, and MKVToolNix, are needed')
class AacPlainJoinAndShiftTests(unittest.TestCase):
    """Round 2 review of D-492: (S1) two clips from one encoder, one with an edit list and one without, are still joined as they were
    before AAC was a target (the start-up length only decides whether AAC is OFFERED); (S2) a converted AAC clip that sits even a
    little out of step is refused at every sample rate, and the low rates that really need a longer end allowance still pass."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)

    def made(self, name, kind, layout, rate, seed, extension):
        """A short clip: see AacMakersAndRatesTests.made."""
        return AacMakersAndRatesTests.made(self, name, kind, layout, rate, seed, extension)

    def without_edit_list(self, clip, name, extension):
        """A copy of `clip` whose sound has no edit list (its start-up length reads 0 in MP4 and MOV); an MKV is rewritten by
        MKVToolNix instead."""
        copy = self.folder / f'{name}{extension}'
        if extension == '.mkv':
            subprocess.run(['mkvmerge', '-o', str(copy), str(clip)], check=True, capture_output=True)
        else:
            subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', str(clip), '-c', 'copy', '-use_editlist', '0', str(copy)],
                           check=True)
        return copy

    def test_the_raw_setup_hash_ignores_the_start_up_length_and_the_offer_hash_does_not(self):
        plain, padded = worker.aac_setup_hash(bytes.fromhex('1190')), worker.aac_setup_hash(bytes.fromhex('1190'), 0)
        self.assertEqual(plain, worker.aac_setup_hash(bytes.fromhex('119056e500')))
        self.assertNotEqual(plain, padded)
        self.assertNotEqual(worker.aac_setup_hash(bytes.fromhex('1190'), 0), worker.aac_setup_hash(bytes.fromhex('1190'), 1024))

    def test_one_encoder_with_and_without_an_edit_list_joins_plain_in_sync_in_either_order(self):
        for extension in ('.mp4', '.mov', '.mkv'):
            for layout in ('stereo', '5.1'):
                name = f'ed-{layout[0]}-{extension[1:]}'
                with self.subTest(extension=extension, layout=layout):
                    edit = self.made(f'{name}a', 'ffmpeg', layout, 48000, 1, extension)
                    other = self.made(f'{name}b', 'ffmpeg', layout, 48000, 2, extension)
                    bare = self.without_edit_list(other, f'{name}n', extension)
                    for order in ((edit, bare), (bare, edit)):
                        movies = [worker.join_probe(path) for path in order]
                        lengths = [Fraction(movie['format']['duration']) for movie in movies]
                        result = worker.check_join_clips(list(order), movies, lengths, 'keep', extension)
                        # Nothing differs, so nothing is converted and no choice is asked for.
                        self.assertEqual(result.get('differences'), [])
                        self.assertEqual(references(result), [])
                        # In MP4 and MOV a clip WITHOUT an edit list first is refused at the boundary by the join itself, as before
                        # AAC was a target (an overlap, unrelated to the setup check): only the other order is joined here.
                        if extension != '.mkv' and order[0] is bare:
                            continue
                        output = join_clips(self.folder, f'{name}-{order[0].stem}', list(order), None, extension)
                        self.assertEqual(stream_facts(output)[0], 'aac')
                        self.assertLessEqual(abs(picture_offset_ms(output, order[1], 50)), 2.0)

    def test_a_shifted_conversion_is_refused_at_every_rate_and_an_unshifted_one_passes(self):
        real = worker.run
        shift = ['0']

        def shifted(*command, **kwargs):
            """worker.run, but the AAC conversion's sound is delayed by shift[0] seconds before it is encoded."""
            words = list(command)
            for position, word in enumerate(words):
                if word.startswith('-c:') and word[3:].isdigit() and words[position + 1] == 'aac' and float(shift[0]):
                    number = word[3:]
                    step = f'asetpts=PTS+{shift[0]}/TB'
                    if f'-filter:{number}' in words:
                        words[words.index(f'-filter:{number}') + 1] += ',' + step
                    else:
                        words[-1:-1] = [f'-filter:{number}', step]
                    break
            return real(*words, **kwargs)

        for rate in (48000, 44100, 16000):
            clips = [self.made(f'sh{rate}{n}', kind, 'stereo', rate, n + 1, '.mkv') for n, kind in enumerate(('ffmpeg', 'flac'))]
            for seconds in ('0', '0.030', '0.058', '0.063'):
                with self.subTest(rate=rate, shift=seconds), patch.object(worker, 'run', shifted):
                    shift[0] = seconds
                    if seconds == '0':
                        output = join_clips(self.folder, f'sh{rate}-ok', clips, 0, '.mkv')
                        self.assertLessEqual(abs(clip_offset_ms(output, clips, 1, 50, rate)), 2.0)
                    else:
                        with self.assertRaises(AssertionError) as raised:
                            join_clips(self.folder, f'sh{rate}-{seconds}', clips, 0, '.mkv')
                        self.assertIn('changed length or sync', str(raised.exception))


if __name__ == '__main__':
    unittest.main()
