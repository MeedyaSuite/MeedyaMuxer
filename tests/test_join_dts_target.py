# Tests for stage 3 of the join audio match (#661, D-485, D-486): DTS as a join target, the encoder start-up delay removed so
# converted sound stays in sync, and the decoded-sync check. The check-level tests use made-up probe dicts; the end-to-end tests
# make real 5.1 clips with FFmpeg, join them in MKV, MP4 and MOV, decode the result and line the sound up sample by sample.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html

"""DTS join target: offered, pre-selected, gated; real joins decoded and lined up to within 2 ms."""
import array
import io
import random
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

DTS_5_1 = audio('dts', '5.1(side)', 6, profile='DTS', bit_rate='768000')
AC3_5_1 = audio('ac3', '5.1(side)', 6, bit_rate='448000')
# The ordinary downmix levels (-3 dB), so only the dialogue level and the track's format are in question.
PLAIN = {'acmod': 7, 'dialnorm': -31, 'center_mixlev': '0.707106', 'surround_mixlev': '0.707106'}
NIGHT = 'audio track 2: night-mode values (dynamic range) in clip 2'


def check(first, second, lengths=(5000, 35), container='.mkv', settings=PLAIN):
    """check_join_clips on two made-up clips whose frame settings (what the reader finds) are `settings`."""
    with patch.object(worker, 'join_track_settings', return_value=settings):
        return worker.check_join_clips([Path('a.mkv'), Path('b.mkv')], [clip(first), clip(second)],
                                       [Fraction(v) for v in lengths], 'keep', container)


class OfferedTests(unittest.TestCase):
    def test_dts_is_offered_and_preselected_when_it_covers_most_of_the_running_time(self):
        result = check(DTS_5_1, AC3_5_1)
        first = result['options'][0]
        self.assertEqual(first['reference'], 0)
        self.assertTrue(first['recommended'])
        self.assertIn('DTS', first['title'])
        self.assertIn('DTS 5.1(side) 1509 kbit/s', first['detail'])
        self.assertIn('experimental', first['detail'])
        # FLAC stays one click away beside it.
        self.assertIn(worker.LOSSLESS_FLAC, [option['reference'] for option in result['options']])

    def test_night_mode_values_are_listed_as_an_agreed_loss_for_the_converted_clip(self):
        first = check(DTS_5_1, AC3_5_1)['options'][0]
        self.assertIn(NIGHT, [item['id'] for item in first['losses']])

    def test_dts_is_not_preselected_when_the_dolby_clip_covers_more_time(self):
        result = check(DTS_5_1, AC3_5_1, lengths=(35, 5000))
        self.assertEqual(result['options'][0]['reference'], 1)

    def test_each_output_container_that_holds_dts_offers_it_and_another_gives_a_reason(self):
        for container in ('.mkv', '.mp4', '.mov'):
            self.assertEqual(check(DTS_5_1, AC3_5_1, container=container)['options'][0]['reference'], 0, container)
        result = check(DTS_5_1, AC3_5_1, container='.avi')
        self.assertNotIn(0, [option['reference'] for option in result['options']])
        self.assertIn('Not offered: b.mkv audio differs, and DTS can only be written into MKV, MP4 or MOV files.',
                      result['differences'])

    def test_a_speaker_arrangement_the_dts_encoder_cannot_hold_gives_a_reason(self):
        for layout, channels in (('5.1', 6), ('6.1', 7), ('7.1', 8)):
            result = check(audio('dts', layout, channels, profile='DTS'), audio('ac3', layout, channels))
            self.assertNotIn(0, [option['reference'] for option in result['options']], layout)

    def test_a_sample_rate_above_48_khz_gives_a_reason(self):
        result = check(dict(DTS_5_1, sample_rate='96000'), dict(AC3_5_1, sample_rate='96000'))
        self.assertNotIn(0, [option['reference'] for option in result['options']])
        self.assertIn('cannot be made at 96000 Hz', ' '.join(result['differences']))

    def test_dts_formats_other_than_plain_dts_are_never_made(self):
        for profile in ('DTS-ES', 'DTS-HD MA', 'DTS 96/24', 'DTS Express'):
            result = check(dict(DTS_5_1, profile=profile), AC3_5_1)
            self.assertNotIn(0, [option['reference'] for option in result['options']], profile)
            self.assertIn('only plain DTS', ' '.join(result['differences']))

    def test_a_dialogue_level_other_than_the_ordinary_one_blocks_dts_with_a_plain_reason(self):
        result = check(DTS_5_1, AC3_5_1, settings=dict(PLAIN, dialnorm=-27))
        self.assertNotIn(0, [option['reference'] for option in result['options']])
        self.assertIn('DTS cannot keep this track\'s dialogue level (-27 dB)', ' '.join(result['differences']))
        # The lossless choices stay, with the level listed as a loss to agree to.
        self.assertIn(worker.LOSSLESS_FLAC, [option['reference'] for option in result['options']])

    def test_dolby_surround_mark_blocks_dts(self):
        result = check(DTS_5_1, AC3_5_1, settings=dict(PLAIN, dsur_mode=2))
        self.assertNotIn(0, [option['reference'] for option in result['options']])

    def test_dts_sound_can_be_matched_to_dolby_and_the_label_names_both(self):
        # The other way round: the DTS clip is converted to match a Dolby majority.
        result = check(AC3_5_1, DTS_5_1)
        first = result['options'][0]
        self.assertEqual(first['reference'], 0)
        self.assertIn('DTS 5.1(side) 768 kbit/s → Dolby Digital 5.1(side) 640 kbit/s', first['detail'])


class LagTests(unittest.TestCase):
    """join_sound_lag lines two stretches of sound up, whichever is later."""

    @staticmethod
    def noise(length, seed=3):
        random.seed(seed)
        return array.array('h', (random.randint(-6000, 6000) for _ in range(length)))

    def test_it_finds_a_delay_of_any_size_in_range_and_its_direction(self):
        first = self.noise(9000)
        for shift in (-512, -256, 0, 37, 256, 512):
            # Later: silence in front; earlier: the start cut off.
            second = array.array('h', [0] * shift) + first if shift >= 0 else first[-shift:]
            lag, likeness = worker.join_sound_lag(first, second, 1200)
            self.assertEqual(lag, shift)
            self.assertGreater(likeness, 0.95)

    def test_silence_is_not_measured(self):
        self.assertIsNone(worker.join_sound_lag(array.array('h', [0] * 9000), array.array('h', [0] * 9000), 1200))


READY = bool(media.FFMPEG and shutil.which('mkvmerge') and media.has_encoder('libx264') and media.has_encoder('dca'))
# FFmpeg writes a -4.5 dB centre level into AC-3 by itself, which is a label of its own; the ordinary -3 dB is set here so the
# only differences the join sees are the formats.
AC3_OPTIONS = ['-c:a', 'ac3', '-b:a', '448k', '-center_mixlev', '0.707106', '-surround_mixlev', '0.707106']
DTS_OPTIONS = ['-c:a', 'dca', '-strict', '-2', '-b:a', '768k']


def five_one_clip(path, sound, seconds, seed):
    """A tiny H.264 clip with 5.1(side) noise sound in the given encoder options."""
    subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
                    f'testsrc2=s=320x240:r=25:d={seconds}', '-f', 'lavfi', '-i',
                    f'anoisesrc=r=48000:a=0.3:seed={seed}:d={seconds},pan=5.1(side)|c0=c0|c1=0.5*c0|c2=0.3*c0|c3=0.2*c0'
                    '|c4=0.7*c0|c5=0.4*c0', '-c:v', 'libx264', '-g', '25', '-pix_fmt', 'yuv420p', '-flags', '+cgop', *sound,
                    str(path)], check=True, capture_output=True)
    return path


def decoded(path):
    """The first sound track as mono 16-bit samples."""
    done = subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-i', str(path), '-map', '0:a:0', '-ac', '1',
                           '-c:a', 'pcm_s16le', '-f', 's16le', '-'], check=True, capture_output=True)
    samples = array.array('h')
    samples.frombytes(done.stdout)
    return samples


def stream_facts(path):
    """codec, layout, bit rate and sample rate of the first sound track."""
    text = subprocess.run([shutil.which('ffprobe'), '-v', 'error', '-select_streams', 'a:0', '-show_entries',
                           'stream=codec_name,channel_layout,sample_rate', '-of', 'csv=p=0', str(path)],
                          check=True, capture_output=True).stdout.decode().strip()
    return text.split(',')


@unittest.skipUnless(READY, 'FFmpeg with x264 and the DTS encoder, and MKVToolNix, are needed')
class DtsJoinEndToEndTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)

    def join(self, name, first, second, reference, extension='.mkv'):
        """Join two clips converting sound as `reference` says; returns (output path, printed text)."""
        output = self.folder / f'{name}{extension}'
        job = {'sources': [str(first), str(second)], 'destination': str(output), 'trims': [{}, {}],
               'convertAudioTo': reference, 'acceptedLosses': [NIGHT, NIGHT.replace('track 2', 'track 1')]}
        with patch.object(worker, 'start_run_log', return_value=(output.with_suffix('.log'), None)), \
                patch.object(worker, 'close_run_log'), \
                patch.object(worker, 'report_failure', lambda stage, error: print(f'{stage}: {error}')), \
                patch('sys.stdout', new_callable=io.StringIO) as printed:
            try:
                worker.run_join_job(job)
            except SystemExit:
                raise AssertionError(printed.getvalue()[-3000:]) from None
        self.assertTrue(output.exists(), printed.getvalue()[-3000:])
        return output, printed.getvalue()

    def lag_of(self, short, joined, offset):
        """Where the decoded short clip sits in the joined sound, as samples after `offset` (0 means in sync)."""
        wanted, whole = decoded(short), decoded(joined)
        piece = wanted[5000:8000]
        return max((sum(a * b for a, b in zip(piece, whole[offset + 5000 + lag:offset + 8000 + lag])), lag)
                   for lag in range(-1500, 1500))[1]

    def test_a_dolby_clip_joins_a_dts_clip_as_dts_in_sync_in_each_container(self):
        for extension in ('.mkv', '.mp4', '.mov'):
            with self.subTest(extension):
                first = five_one_clip(self.folder / f'a{extension}', DTS_OPTIONS, 4, 1)
                second = five_one_clip(self.folder / f'b{extension}', AC3_OPTIONS, 3, 2)
                movies = [worker.join_probe(first), worker.join_probe(second)]
                options = worker.check_join_clips([first, second], movies, [Fraction(4), Fraction(3)], 'keep', extension)['options']
                # DTS is offered and is the recommended choice, as the format of most of the running time.
                self.assertEqual((options[0]['reference'], options[0]['recommended']), (0, True))
                output, printed = self.join(f'dts{extension[1:]}', first, second, options[0]['reference'], extension)
                self.assertEqual(stream_facts(output), ['dts', '48000', '5.1(side)'])
                joined = decoded(output)
                # Length: the clip lengths added, to within 2 ms (96 samples), so nothing was lost or added at either end.
                self.assertLessEqual(abs(len(joined) - (len(decoded(first)) + len(decoded(second)))), 96)
                # The first clip's sound is the original; the converted clip's sound is in sync with its pictures.
                self.assertEqual(joined[:20000], decoded(first)[:20000])
                self.assertLessEqual(abs(self.lag_of(second, output, len(decoded(first)))), 96)
                # The Run Log names the lossy-to-lossy step, the format, the delay removal and the measured sync.
                self.assertIn('second round of lossy compression', printed)
                self.assertIn('from Dolby Digital 5.1(side) 448 kbit/s to DTS 5.1(side) 1509 kbit/s', printed)
                self.assertIn('samples of start-up delay, which are removed', printed)
                self.assertIn('ms out (limit 2 ms)', printed)

    def test_a_dts_clip_joins_a_dolby_clip_as_dolby_in_sync_and_unchanged_length(self):
        # Today's Dolby conversions were 256 samples (5.3 ms) late before the delay was removed.
        first = five_one_clip(self.folder / 'dolby-a.mkv', AC3_OPTIONS, 4, 1)
        second = five_one_clip(self.folder / 'dolby-b.mkv', DTS_OPTIONS, 3, 2)
        output, _ = self.join('dolby', first, second, 0)
        self.assertEqual(stream_facts(output)[0], 'ac3')
        self.assertLessEqual(abs(self.lag_of(second, output, len(decoded(first)))), 96)
        self.assertLessEqual(abs(len(decoded(output)) - (len(decoded(first)) + len(decoded(second)))), 96)

    def test_the_sync_check_refuses_sound_that_is_late(self):
        # Convert without removing the delay: the check must see the 512 samples (10.7 ms) and refuse.
        source = five_one_clip(self.folder / 'late-source.mkv', AC3_OPTIONS, 3, 5)
        movie = worker.join_probe(source)
        track = next(t for t in movie['streams'] if t['codec_type'] == 'audio')
        late = self.folder / 'late.mkv'
        subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', str(source), '-map', '0:a:0', *DTS_OPTIONS,
                        '-b:a', '1509k', str(late)], check=True, capture_output=True)
        written = next(t for t in worker.join_probe(late)['streams'] if t['codec_type'] == 'audio')
        work = self.folder / 'late-work'
        work.mkdir()
        with self.assertRaisesRegex(ValueError, r'10\.\d ms late'):
            worker.verify_decoded_sync(source, track, None, late, written['index'], written, work)

    def test_the_sync_check_passes_sound_converted_the_way_a_join_converts_it(self):
        source = five_one_clip(self.folder / 'good-source.mkv', AC3_OPTIONS, 3, 5)
        movie = worker.join_probe(source)
        track = next(t for t in movie['streams'] if t['codec_type'] == 'audio')
        good = self.folder / 'good.mkv'
        subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', str(source), '-map', '0:a:0',
                        '-af', 'atrim=start_sample=512,asetpts=PTS-512/48000/TB,apad=pad_len=512', *DTS_OPTIONS,
                        '-b:a', '1509k', str(good)], check=True, capture_output=True)
        written = next(t for t in worker.join_probe(good)['streams'] if t['codec_type'] == 'audio')
        work = self.folder / 'good-work'
        work.mkdir()
        self.assertIn('0.0 ms out', worker.verify_decoded_sync(source, track, None, good, written['index'], written, work))


if __name__ == '__main__':
    unittest.main()
