# Tests for stage 5a of the join audio match (#661, D-488, D-494): a matrix-encoded stereo track (Dolby Surround / Pro Logic, DTS
# Lt/Rt, another matrix system) that a join widens to more speakers is labelled "Approximate surround upmix (not Dolby Pro Logic)",
# its lost matrix mark is a loss the person must agree to (never a refusal), and spatial sound, headphone sound and stereo-to-stereo
# conversions stay refused. The check-level tests use made-up probe dicts; the end-to-end tests make real clips with FFmpeg, join
# them, decode the result, and pin the MEASURED behaviour of FFmpeg's upmix with loose limits (so an FFmpeg change is noticed).
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html

"""Matrix-encoded stereo widened in a join: label, agreed loss, gate, speaker question, and the measured sound."""
import io
import re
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
from test_joining import audio, clip
from test_join_dts_target import DTS_OPTIONS, decoded, picture_offset_ms

reencode = worker.reencode
LABEL = 'Approximate surround upmix (not Dolby Pro Logic)'
# The same words inside a sentence.
LABEL_LOWER = LABEL[0].lower() + LABEL[1:]
AC3_5_1 = audio('ac3', '5.1(side)', 6, bit_rate='448000')
DTS_5_1 = audio('dts', '5.1(side)', 6, profile='DTS', bit_rate='768000')
AAC_5_1 = audio('aac', '5.1', 6, profile='LC')
AC3_STEREO = audio('ac3', 'stereo', 2, bit_rate='192000')
PCM_STEREO = audio('pcm_s16le', 'stereo', 2)
# The ordinary downmix levels (-3 dB), so the only difference the join sees is the stereo track's own mark.
PLAIN = {'acmod': 7, 'dialnorm': -31, 'center_mixlev': '0.707106', 'surround_mixlev': '0.707106'}
MARKED = {'acmod': 2, 'dialnorm': -31, 'dsur_mode': 2}
SURROUND_FINDING = [('dolby_surround', 'sound')]
NAME_FINDING = [('dolby_surround', 'name')]
MARK_ID = 'audio track 2: dolby surround mark in clip 2'


def settings_by_track(stereo_settings):
    """A stand-in for join_track_settings: the stereo track states `stereo_settings`, the 5.1 tracks state PLAIN."""
    return lambda path, track: stereo_settings if track.get('channels') == 2 else PLAIN


def check(long_track, stereo_track, speakers='mix', stereo_settings=MARKED, findings=SURROUND_FINDING, container='.mkv'):
    """check_join_clips on a long 5.1 clip (a.mkv) and a short stereo clip (b.mkv) whose stereo track states `stereo_settings`."""
    with patch.object(worker, 'join_track_settings', settings_by_track(stereo_settings)), \
            patch.object(worker, 'stereo_findings', return_value=findings):
        return worker.check_join_clips([Path('a.mkv'), Path('b.mkv')], [clip(long_track), clip(stereo_track)],
                                       [Fraction(5000), Fraction(35)], speakers, container)


def option_for(result, reference):
    """The option that matches clip number `reference`, or None."""
    return next((option for option in result['options'] if option['reference'] == reference), None)


class GateTests(unittest.TestCase):
    """join_target_gate: the matrix mark is a listed loss when the track is widened, and a refusal when it is not (D-486, D-488)."""

    @staticmethod
    def track(**extra):
        return dict(AC3_5_1, **extra)

    def test_a_widened_track_loses_the_mark_as_an_agreed_loss_for_every_target_that_cannot_carry_it(self):
        for target, entry in reencode.JOIN_TARGET_CARRIES.items():
            if entry['carries']['surround_mark'] is True:
                continue
            for speakers in ('keep', 'mix'):
                with self.subTest(target=target, speakers=speakers):
                    answer = reencode.join_target_gate(self.track(channel_layout='5.1'), {'dsur_mode': 2}, target,
                                                       shape=False, widened=True, speakers=speakers)
                    self.assertTrue(answer['allowed'], answer['reasons'])
                    marks = [item for item in answer['losses'] if item.get('widened')]
                    self.assertEqual([item['heading'] for item in marks], ['Dolby Surround mark'])
                    self.assertIn('estimated' if speakers == 'mix' else 'nothing unfolds it', marks[0]['effect'])
                    self.assertEqual(LABEL_LOWER in marks[0]['effect'], speakers == 'mix')

    def test_a_track_that_is_not_widened_still_refuses_the_mark_for_dts_and_aac(self):
        for target in ('dts', 'aac'):
            answer = reencode.join_target_gate(audio('ac3', 'stereo', 2), {'dsur_mode': 2}, target)
            self.assertFalse(answer['allowed'], target)
            self.assertIn('cannot keep', ' '.join(answer['reasons']))

    def test_a_dts_lt_rt_mark_is_worded_for_dts(self):
        answer = reencode.join_target_gate(dict(DTS_5_1, channel_layout='5.1(side)'), {'lt_rt': True}, 'flac', widened=True)
        self.assertEqual([item['heading'] for item in answer['losses'] if item.get('widened')], ['DTS Lt/Rt matrix mark'])

    def test_a_headphone_mark_is_never_made_a_loss_by_widening_for_a_lossy_target(self):
        answer = reencode.join_target_gate(self.track(), {'dheadphone_mode': 2}, 'dts', shape=False, widened=True)
        self.assertFalse(answer['allowed'])
        self.assertIn('Headphone', ' '.join(answer['reasons']))

    def test_spatial_sound_is_still_refused_when_widened(self):
        answer = reencode.join_target_gate(self.track(profile='Dolby Digital Plus + Dolby Atmos'), {'dsur_mode': 2}, 'ac3',
                                           shape=False, widened=True)
        self.assertFalse(answer['allowed'])


class MatrixKindTests(unittest.TestCase):
    def test_a_stereo_track_whose_sound_says_so_is_stated(self):
        with patch.object(worker, 'stereo_findings', return_value=SURROUND_FINDING):
            found = worker.join_matrix_kind({}, AC3_STEREO)
        self.assertEqual(found, {'kind': 'dolby_surround', 'name': 'Dolby Surround / Pro Logic', 'stated': True})

    def test_a_title_alone_is_a_hint_not_stated(self):
        with patch.object(worker, 'stereo_findings', return_value=NAME_FINDING):
            self.assertFalse(worker.join_matrix_kind({}, PCM_STEREO)['stated'])

    def test_the_strongest_finding_wins(self):
        with patch.object(worker, 'stereo_findings', return_value=[('dolby_surround', 'name'), ('dolby_surround', 'sound')]):
            self.assertTrue(worker.join_matrix_kind({}, AC3_STEREO)['stated'])

    def test_ordinary_stereo_and_surround_tracks_are_not_matrix_tracks(self):
        with patch.object(worker, 'stereo_findings', return_value=[('stereo', 'sound')]):
            self.assertIsNone(worker.join_matrix_kind({}, AC3_STEREO))
        with patch.object(worker, 'stereo_findings', return_value=SURROUND_FINDING):
            self.assertIsNone(worker.join_matrix_kind({}, AC3_5_1))

    def test_a_widened_matrix_is_only_found_when_the_target_has_more_speakers(self):
        with patch.object(worker, 'stereo_findings', return_value=SURROUND_FINDING):
            self.assertIsNotNone(worker.join_widened_matrix({}, AC3_STEREO, AC3_5_1))
            self.assertIsNone(worker.join_widened_matrix({}, AC3_STEREO, AC3_STEREO))

    def test_speaker_note_names_the_upmix_or_says_nothing_is_unfolded(self):
        matrix = {'kind': 'dolby_surround', 'name': 'x', 'stated': True}
        self.assertIn(LABEL_LOWER, worker.speaker_note(AC3_STEREO, AC3_5_1, 'mix', matrix))
        self.assertIn('not unfolded', worker.speaker_note(AC3_STEREO, AC3_5_1, 'keep', matrix))
        self.assertEqual(worker.speaker_note(AC3_STEREO, AC3_5_1, 'mix'), ', upmixed')
        self.assertEqual(worker.speaker_note(AC3_STEREO, AC3_STEREO, 'mix', matrix), '')


class CheckTests(unittest.TestCase):
    def test_mix_mode_labels_the_upmix_and_lists_the_lost_mark_for_a_dolby_target(self):
        result = check(AC3_5_1, AC3_STEREO, 'mix')
        option = option_for(result, 0)
        self.assertIsNotNone(option, result['differences'])
        self.assertIn(LABEL + ': the centre, surround and bass channels are estimated, not decoded.', option['detail'])
        self.assertIn(MARK_ID, [item['id'] for item in option['losses']])
        self.assertEqual(result['matrixStereo'], ['b.mkv, audio track 2: Dolby Surround / Pro Logic'])

    def test_keep_mode_lists_the_same_loss_without_the_label(self):
        option = option_for(check(AC3_5_1, AC3_STEREO, 'keep'), 0)
        self.assertIn(MARK_ID, [item['id'] for item in option['losses']])
        self.assertNotIn(LABEL, option['detail'])
        self.assertIn('not unfolded', option['detail'])

    def test_dts_and_aac_targets_are_offered_with_the_mark_as_a_loss_in_both_modes(self):
        for long_track in (DTS_5_1, AAC_5_1):
            for speakers in ('keep', 'mix'):
                with self.subTest(target=long_track['codec_name'], speakers=speakers):
                    result = check(long_track, AC3_STEREO, speakers)
                    option = option_for(result, 0)
                    self.assertIsNotNone(option, result['differences'])
                    self.assertIn(MARK_ID, [item['id'] for item in option['losses']])
                    self.assertTrue(result['matrixStereo'])

    def test_the_lossless_choices_carry_the_loss_and_follow_the_owners_order_flac_then_pcm(self):
        result = check(AC3_5_1, AC3_STEREO, 'mix')
        lossless = [option for option in result['options'] if option['reference'] < 0]
        self.assertEqual([option['reference'] for option in lossless], [worker.LOSSLESS_ALAC, worker.LOSSLESS_FLAC, worker.LOSSLESS_AUDIO])
        for option in lossless:
            self.assertIn(MARK_ID, [item['id'] for item in option['losses']])
            self.assertIn(LABEL, option['detail'])

    def test_a_title_alone_gives_the_label_but_no_loss_item(self):
        result = check(AC3_5_1, PCM_STEREO, 'mix', stereo_settings={}, findings=NAME_FINDING)
        option = option_for(result, 0)
        self.assertIsNotNone(option, result['differences'])
        self.assertIn(LABEL, option['detail'])
        self.assertFalse([item for item in option['losses'] if 'surround mark' in item['id']])
        self.assertEqual(result['matrixStereo'], ['b.mkv, audio track 2: Dolby Surround / Pro Logic'])

    def test_ordinary_stereo_gets_no_label_and_no_matrix_line(self):
        result = check(AC3_5_1, AC3_STEREO, 'mix', stereo_settings={'acmod': 2, 'dialnorm': -31}, findings=[('stereo', 'sound')])
        self.assertEqual(result['matrixStereo'], [])
        self.assertNotIn(LABEL, ' '.join(option['detail'] for option in result['options']))

    def test_stereo_to_stereo_dts_is_still_refused_for_a_marked_track(self):
        stereo_dts = audio('dts', 'stereo', 2, profile='DTS')
        with patch.object(worker, 'join_track_settings', return_value=MARKED), \
                patch.object(worker, 'stereo_findings', return_value=SURROUND_FINDING):
            result = worker.check_join_clips([Path('a.mkv'), Path('b.mkv')], [clip(stereo_dts), clip(AC3_STEREO)],
                                             [Fraction(5000), Fraction(35)], 'keep', '.mkv')
        self.assertIsNone(option_for(result, 0))
        self.assertIn('cannot keep', ' '.join(result['differences']))

    def test_a_headphone_marked_stereo_track_is_still_refused_for_dts(self):
        result = check(DTS_5_1, AC3_STEREO, 'mix', stereo_settings={'acmod': 2, 'dialnorm': -31, 'dheadphone_mode': 2},
                       findings=[('dolby_headphone', 'sound')])
        self.assertIsNone(option_for(result, 0))
        self.assertIn('Headphone', ' '.join(result['differences']))

    def test_spatial_stereo_is_still_refused(self):
        atmos = dict(AC3_STEREO, profile='Dolby Digital Plus + Dolby Atmos')
        result = check(AC3_5_1, atmos, 'mix')
        self.assertIsNone(option_for(result, 0))

    def test_flac_is_listed_before_pcm_even_when_no_clip_format_can_be_matched_and_pcm_is_the_recommended_one(self):
        real = worker.compare_join_clip

        def refuse_every_match(source, movie, reference, *args, **kwargs):
            """compare_join_clip, except that any clip that would need converting is refused (so no match is offered)."""
            conversions, blocking = real(source, movie, reference, *args, **kwargs)
            return ([], ['blocked for this test']) if conversions else (conversions, blocking)

        with patch.object(worker, 'join_track_settings', return_value=PLAIN), patch.object(worker, 'compare_join_clip', refuse_every_match):
            result = worker.check_join_clips([Path('a.mkv'), Path('b.mkv')], [clip(AC3_5_1), clip(DTS_5_1)],
                                             [Fraction(5000), Fraction(35)], 'keep', '.mkv')
        self.assertEqual([option['reference'] for option in result['options']], [worker.LOSSLESS_ALAC, worker.LOSSLESS_FLAC, worker.LOSSLESS_AUDIO])
        self.assertEqual([option['recommended'] for option in result['options']], [False, False, True])

    def test_the_lossless_choices_are_offered_flac_before_pcm_for_plain_clips_too(self):
        with patch.object(worker, 'join_track_settings', return_value=PLAIN):
            result = worker.check_join_clips([Path('a.mkv'), Path('b.mkv')], [clip(AC3_5_1), clip(DTS_5_1)],
                                             [Fraction(5000), Fraction(35)], 'keep', '.mkv')
        self.assertEqual([option['reference'] for option in result['options'] if option['reference'] < 0],
                         [worker.LOSSLESS_ALAC, worker.LOSSLESS_FLAC, worker.LOSSLESS_AUDIO])


EAC3_5_1 = audio('eac3', '5.1(side)', 6, bit_rate='640000')
FLAC_5_1 = audio('flac', '5.1(side)', 6)
DTS_STEREO = audio('dts', 'stereo', 2, profile='DTS', bit_rate='768000')
# A DTS stereo track whose frames say nothing about Lt/Rt (only its DTS-HD field or its ddts box does).
DTS_QUIET = {'acmod': 2, 'dialnorm': -31, 'lt_rt': False}


class StatedMarkTests(unittest.TestCase):
    """A mark stated by the sound or the MP4 box (not by the frame settings) is listed exactly once for every target (D-488)."""

    def test_every_target_in_both_speaker_modes_lists_a_dts_lt_rt_mark_stated_by_the_sound_or_the_box_exactly_once(self):
        for long in (AC3_5_1, EAC3_5_1, DTS_5_1, FLAC_5_1):
            for source in ('sound', 'box'):
                for speakers in ('keep', 'mix'):
                    with self.subTest(long=long['codec_name'], source=source, speakers=speakers):
                        result = check(long, DTS_STEREO, speakers, DTS_QUIET, [('dts_ltrt', source)])
                        option = option_for(result, 0)
                        self.assertIsNotNone(option, result['differences'])
                        marks = [item['id'] for item in option['losses'] if 'lt/rt matrix mark' in item['id']]
                        self.assertEqual(len(marks), 1, option['losses'])

    def test_a_dolby_surround_mark_in_the_frame_settings_is_still_listed_once_for_a_dolby_target(self):
        for speakers in ('keep', 'mix'):
            with self.subTest(speakers=speakers):
                option = option_for(check(AC3_5_1, AC3_STEREO, speakers), 0)
                self.assertEqual([item['id'] for item in option['losses']].count(MARK_ID), 1, option['losses'])


READY = bool(media.FFMPEG and shutil.which('mkvmerge') and media.has_encoder('libx264') and media.has_encoder('ac3'))
AC3_PLAIN = ['-c:a', 'ac3', '-b:a', '448k', '-center_mixlev', '0.707106', '-surround_mixlev', '0.707106']
# Noise placed in one speaker of a 5.1(side) signal, folded to Lt/Rt the way Dolby Surround is made.
POSITIONS = {'centre': 'FC=c0', 'surround': 'SL=c0|SR=c0'}


def stereo_matrix_clip(path, position, seconds):
    """A tiny H.264 clip whose sound is `position` noise folded to Dolby Surround Lt/Rt and written as AC-3 2.0 with the mark."""
    subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', f'testsrc2=s=320x240:r=25:d={seconds}',
                    '-f', 'lavfi', '-i', f'anoisesrc=c=pink:r=48000:a=0.3:seed=5:d={seconds},pan=5.1(side)|{POSITIONS[position]}',
                    '-af', 'aresample=ochl=stereo:matrix_encoding=dolby', '-c:v', 'libx264', '-g', '25', '-pix_fmt', 'yuv420p',
                    '-flags', '+cgop', '-c:a', 'ac3', '-b:a', '192k', '-dsur_mode', 'on', str(path)], check=True, capture_output=True)
    return path


def five_one_clip(path, seconds, back=False):
    """A tiny H.264 clip with plain 5.1(side) AC-3 noise, or (back=True) 5.1 FLAC noise whose rear speakers are the BACK pair."""
    subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', f'testsrc2=s=320x240:r=25:d={seconds}',
                    '-f', 'lavfi', '-i', f'anoisesrc=r=48000:a=0.3:seed=2:d={seconds},pan=5.1(side)|c0=c0|c1=0.5*c0|c2=0.3*c0'
                    '|c3=0.2*c0|c4=0.7*c0|c5=0.4*c0' + (',aformat=channel_layouts=5.1' if back else ''),
                    '-c:v', 'libx264', '-g', '25', '-pix_fmt', 'yuv420p', '-flags', '+cgop',
                    *(['-c:a', 'flac'] if back else AC3_PLAIN), str(path)], check=True, capture_output=True)
    return path


def channel_levels(path, start, end):
    """The RMS level (dB) of each channel of the first sound track between `start` and `end` seconds, in channel order."""
    text = subprocess.run([media.FFMPEG, '-hide_banner', '-nostats', '-i', str(path), '-map', '0:a:0', '-af',
                           f'atrim=start={start}:end={end},astats=measure_perchannel=RMS_level:measure_overall=none',
                           '-f', 'null', '-'], check=True, capture_output=True).stderr.decode()
    return [float(value) for value in re.findall(r'RMS level dB: (-?[\d.]+|-inf)', text)]


@unittest.skipUnless(READY, 'FFmpeg with x264 and the AC-3 encoder, and MKVToolNix, are needed')
class JoinEndToEndTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)

    def join(self, name, stereo, long, speakers='mix', agree=True):
        """Join the stereo clip then the 5.1 clip, matching the 5.1 clip; returns (output, printed text, agreed ids)."""
        sources = [stereo, long]
        movies = [worker.join_probe(path) for path in sources]
        result = worker.check_join_clips(sources, movies, [Fraction(2), Fraction(4)], speakers, '.mkv')
        option = option_for(result, 1)
        self.assertIsNotNone(option, result['differences'])
        output = self.folder / f'{name}.mkv'
        job = {'sources': [str(path) for path in sources], 'destination': str(output), 'trims': [{}, {}], 'convertAudioTo': 1,
               'speakers': speakers, 'acceptedLosses': [item['id'] for item in option['losses']] if agree else []}
        with patch.object(worker, 'start_run_log', return_value=(output.with_suffix('.log'), None)), \
                patch.object(worker, 'close_run_log'), \
                patch.object(worker, 'report_failure', lambda stage, error: print(f'{stage}: {error}')), \
                patch('sys.stdout', new_callable=io.StringIO) as printed:
            try:
                worker.run_join_job(job)
            except SystemExit:
                if agree:
                    raise AssertionError(printed.getvalue()[-3000:]) from None
        return output, printed.getvalue(), option

    def test_a_centre_only_dolby_surround_clip_upmixed_plays_equally_from_left_centre_and_right_in_sync(self):
        stereo, long = stereo_matrix_clip(self.folder / 'c-a.mkv', 'centre', 2), five_one_clip(self.folder / 'c-b.mkv', 4)
        output, printed, option = self.join('centre', stereo, long)
        self.assertIn(MARK_ID.replace('in clip 2', 'in clip 1'), [item['id'] for item in option['losses']])
        left, right, centre, bass, surround_left, surround_right = channel_levels(output, 0.5, 1.8)
        # Measured 21 December 2026: -39.3 dB in all three, the surrounds silent. Loose limits so an FFmpeg change is noticed.
        self.assertLessEqual(max(left, right, centre) - min(left, right, centre), 1.0, (left, right, centre))
        self.assertLess(max(surround_left, surround_right), min(left, right, centre) - 20)
        # The Run Log says what was done and what was not.
        self.assertIn(LABEL_LOWER, printed)
        self.assertIn('not a Dolby Pro Logic decoder', printed)
        # Sound and pictures stay together to within 2 ms, as in the other join tests.
        self.assertLessEqual(abs(picture_offset_ms(output, stereo, 0)), 2.0)

    def test_a_surround_only_clip_comes_out_louder_behind_than_in_front_and_quieter_than_the_lt_rt_with_side_speakers(self):
        stereo, long = stereo_matrix_clip(self.folder / 's-a.mkv', 'surround', 2), five_one_clip(self.folder / 's-b.mkv', 4)
        output, _, _ = self.join('surround', stereo, long)
        left, right, centre, bass, surround_left, surround_right = channel_levels(output, 0.5, 1.8)
        # Re-measured 21 December 2026 (side layouts, FFmpeg 9.1): the surrounds 3.0 dB above the fronts and 15 dB below the
        # Lt/Rt (about -25 dB) they came from. Loose limits so an FFmpeg change is noticed.
        self.assertTrue(1.0 <= surround_left - left <= 5.0 and 1.0 <= surround_right - right <= 5.0,
                        (left, right, surround_left, surround_right))
        self.assertLess(surround_left, -35)

    def test_a_surround_only_clip_comes_out_much_louder_behind_than_in_front_with_back_speakers(self):
        stereo, long = stereo_matrix_clip(self.folder / 'b-a.mkv', 'surround', 2), five_one_clip(self.folder / 'b-b.mkv', 4, back=True)
        output, _, _ = self.join('back', stereo, long)
        left, right, centre, bass, surround_left, surround_right = channel_levels(output, 0.5, 1.8)
        # Re-measured 21 December 2026 (back layouts such as AAC, ALAC and many FLAC and PCM 5.1): the back channels about 15 dB
        # ABOVE the fronts and only about 3 dB below the Lt/Rt.
        self.assertTrue(11.0 <= surround_left - left <= 19.0 and 11.0 <= surround_right - right <= 19.0,
                        (left, right, surround_left, surround_right))

    def test_the_guide_figures_match_the_measured_levels_for_noise_in_both_layout_families(self):
        # Measured with FFmpeg's own matrix encoder and the app's own upmix filter chain (no join): the fronts at about -43 dB in
        # both, the surrounds -40 dB (side) or -28 dB (back).
        for layout, low, high in (('5.1(side)', 1.0, 5.0), ('5.1', 11.0, 19.0), ('5.0', 11.0, 19.0), ('quad(side)', 1.0, 5.0)):
            with self.subTest(layout=layout):
                text = subprocess.run([media.FFMPEG, '-hide_banner', '-nostats', '-f', 'lavfi', '-i',
                                       'anoisesrc=c=pink:r=48000:a=0.3:seed=5:d=3,pan=5.1(side)|SL=c0|SR=c0,'
                                       'aresample=ochl=stereo:matrix_encoding=dolby,apad=pad_len=4096,'
                                       f'surround=chl_in=stereo:chl_out={layout}:win_size=4096,atrim=start_sample=4096,'
                                       'astats=measure_perchannel=RMS_level:measure_overall=none', '-f', 'null', '-'],
                                      capture_output=True).stderr.decode()
                levels = [float(v) for v in re.findall(r'RMS level dB: (-?[\d.]+)', text)]
                self.assertTrue(low <= levels[-1] - levels[0] <= high, (layout, levels))

    def test_keep_speakers_places_the_stereo_in_front_and_says_nothing_is_unfolded(self):
        stereo, long = stereo_matrix_clip(self.folder / 'k-a.mkv', 'surround', 2), five_one_clip(self.folder / 'k-b.mkv', 4)
        output, printed, _ = self.join('keep', stereo, long, 'keep')
        left, right, centre, bass, surround_left, surround_right = channel_levels(output, 0.5, 1.8)
        self.assertGreater(left, -45)
        self.assertLess(max(centre, surround_left, surround_right), -100)  # silent (digital silence reads about -125 dB)
        self.assertIn('the folded-in surround is not unfolded', printed)
        self.assertNotIn('not a Dolby Pro Logic decoder', printed)

    def test_with_every_loss_agreed_except_the_mark_nothing_is_written(self):
        stereo, long = stereo_matrix_clip(self.folder / 'x-a.mkv', 'centre', 2), five_one_clip(self.folder / 'x-b.mkv', 4)
        sources = [stereo, long]
        result = worker.check_join_clips(sources, [worker.join_probe(path) for path in sources], [Fraction(2), Fraction(4)], 'mix', '.mkv')
        ids = [item['id'] for item in option_for(result, 1)['losses']]
        others = [item for item in ids if 'surround mark' not in item]
        self.assertTrue(others and len(others) < len(ids), ids)
        output = self.folder / 'except-mark.mkv'
        job = {'sources': [str(path) for path in sources], 'destination': str(output), 'trims': [{}, {}], 'convertAudioTo': 1,
               'speakers': 'mix', 'acceptedLosses': others}
        with patch.object(worker, 'start_run_log', return_value=(output.with_suffix('.log'), None)), \
                patch.object(worker, 'close_run_log'), patch.object(worker, 'report_failure', lambda stage, error: None), \
                patch('sys.stdout', new_callable=io.StringIO) as printed, self.assertRaises(SystemExit):
            worker.run_join_job(job)
        self.assertFalse(output.exists(), printed.getvalue()[-1500:])

    def test_without_agreement_the_join_is_refused_and_nothing_is_saved(self):
        stereo, long = stereo_matrix_clip(self.folder / 'n-a.mkv', 'centre', 2), five_one_clip(self.folder / 'n-b.mkv', 4)
        output, printed, _ = self.join('refused', stereo, long, agree=False)
        self.assertFalse(output.exists(), printed[-1500:])
        self.assertIn('agree', printed.lower())


HEADPHONE_FINDINGS = {'binaural tagged': [('binaural', 'tag')], 'dolby headphone': [('dolby_headphone', 'sound')],
                      'dts headphone box': [('dts_headphone', 'box')], 'dts headphone sound': [('dts_headphone', 'sound')],
                      'dts-uhd binaural': [('dtsuhd_binaural', 'sound')], 'headphone processed tag': [('headphone_processed', 'tag')],
                      'binaural and dolby surround': [('binaural', 'tag'), ('dolby_surround', 'sound')]}


class HeadphoneRefusalTests(unittest.TestCase):
    """Binaural and headphone-processed stereo is never widened or converted to a surround format in a join (D-495)."""

    def test_no_kind_is_widened_for_any_target_in_either_speaker_mode_and_a_plain_reason_is_given(self):
        for long in (AC3_5_1, EAC3_5_1, DTS_5_1, FLAC_5_1, AAC_5_1):
            for name, findings in HEADPHONE_FINDINGS.items():
                for speakers in ('keep', 'mix'):
                    with self.subTest(long=long['codec_name'], kind=name, speakers=speakers):
                        result = check(long, AC3_STEREO, speakers, MARKED, findings)
                        # Matching the surround clip (clip 1 = index 0) would widen the stereo track: not offered at all.
                        self.assertIsNone(option_for(result, 0), result['options'])
                        self.assertTrue(all(option['reference'] != 0 for option in result['options']))
                        self.assertIn('headphone effect', ' '.join(result['differences']))

    def test_the_gate_refuses_each_kind_for_every_target_and_still_allows_stereo_to_stereo(self):
        for name, findings in HEADPHONE_FINDINGS.items():
            for codec in ('ac3', 'eac3', 'dts', 'flac', 'pcm_s24le', 'aac', 'alac'):
                with self.subTest(kind=name, target=codec), patch.object(worker, 'stereo_findings', return_value=findings):
                    wide = worker.join_gate(Path('b.mkv'), AC3_STEREO, audio(codec, '5.1(side)', 6), movie=clip(AC3_STEREO))
                    self.assertFalse(wide['allowed'])
                    self.assertEqual(wide['losses'], [])
                    self.assertIn('headphone effect', wide['reasons'][0])
                    same = worker.join_gate(Path('b.mkv'), AC3_STEREO, audio(codec, 'stereo', 2), movie=clip(AC3_STEREO))
                    self.assertNotIn('headphone effect', ' '.join(same['reasons']))

    def test_a_title_alone_does_not_refuse(self):
        with patch.object(worker, 'stereo_findings', return_value=[('binaural', 'name')]):
            self.assertIsNone(worker.join_headphone_kind(clip(AC3_STEREO), AC3_STEREO))

    def test_the_surround_clips_can_still_be_converted_down_to_the_stereo_track(self):
        result = check(AC3_5_1, AC3_STEREO, 'mix', MARKED, [('binaural', 'tag')])
        self.assertIsNotNone(option_for(result, 1), result['differences'])

    def test_the_run_refuses_a_lossless_widening_even_if_the_check_was_skipped(self):
        stereo = dict(AC3_STEREO, index=1)
        target = dict(FLAC_5_1, sample_rate='48000')
        with patch.object(worker, 'stereo_findings', return_value=[('binaural', 'tag')]):
            answer = worker.join_gate(Path('b.mkv'), stereo, target, movie=clip(stereo))
        self.assertFalse(answer['allowed'])


if __name__ == '__main__':
    unittest.main()
