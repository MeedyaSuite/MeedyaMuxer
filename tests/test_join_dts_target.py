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
import time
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

    def test_a_dialogue_level_other_than_the_ordinary_one_on_a_shorter_clip_is_a_listed_loss_to_agree_to(self):
        # D-515: the Dolby clip (35 s) is shorter than the DTS clip being matched (5000 s), so its level is listed, not refused.
        result = check(DTS_5_1, AC3_5_1, settings=dict(PLAIN, dialnorm=-27))
        first = result['options'][0]
        self.assertEqual(first['reference'], 0)
        self.assertIn('audio track 2: dialogue level -27 dB label in clip 2', [item['id'] for item in first['losses']])
        self.assertIn('Labels not kept, for the shorter clips only', first['detail'])
        self.assertIn('keeps its own labels', first['detail'])
        self.assertIn(worker.LOSSLESS_FLAC, [option['reference'] for option in result['options']])

    def test_a_dialogue_level_on_a_clip_that_is_not_shorter_still_blocks_dts_with_the_old_reason(self):
        # Reversed lengths: the Dolby clip is the longer one, so it never loses a label, and DTS is not offered.
        result = check(DTS_5_1, AC3_5_1, lengths=(35, 5000), settings=dict(PLAIN, dialnorm=-27))
        self.assertNotIn(0, [option['reference'] for option in result['options']])
        self.assertIn('DTS cannot keep this track\'s dialogue level (-27 dB)', ' '.join(result['differences']))
        # Equal lengths are not "shorter" either.
        result = check(DTS_5_1, AC3_5_1, lengths=(100, 100), settings=dict(PLAIN, dialnorm=-27))
        self.assertNotIn(0, [option['reference'] for option in result['options']])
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

    def test_a_steady_tone_is_settled_towards_the_lag_that_was_expected(self):
        # A pure tone of 256/4 = 64 samples a wave lines up at every whole wave, so +256 and -64 look the same; the lag the
        # encoder is known to record decides (a Dolby conversion is expected 256 late).
        import math
        tone = array.array('h', (round(8000 * math.sin(2 * math.pi * i / 64)) for i in range(12000)))
        later = array.array('h', [0] * 256) + tone
        self.assertEqual(worker.join_sound_lag(tone, later, 1200)[0], 0)
        self.assertEqual(worker.join_sound_lag(tone, later, 1200, 256)[0], 256)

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


def probe_times(path, select, entry):
    """ffprobe `entry` values (seconds) of the first stream picked by `select` ('v:0', 'a:0'), sorted, as floats."""
    text = subprocess.run([shutil.which('ffprobe'), '-v', 'error', '-select_streams', select, '-show_entries', entry,
                           '-of', 'csv=p=0', str(path)], check=True, capture_output=True).stdout.decode().split()
    return sorted(float(item.strip(',')) for item in text if item.strip(',') not in ('', 'N/A'))


def sound_start(path):
    """The time (seconds) the first sound sample plays at, as the file states it."""
    return probe_times(path, 'a:0', 'stream=start_time')[0]


def file_start(path):
    """The time (seconds) a file's own start is counted from: an input seek (-ss) counts from here, not from zero."""
    text = subprocess.run([shutil.which('ffprobe'), '-v', 'error', '-show_entries', 'format=start_time', '-of', 'csv=p=0',
                           str(path)], check=True, capture_output=True).stdout.decode().strip()
    return float(text or 0)


def frame_count(path):
    """How many pictures the first video track holds."""
    return len(probe_times(path, 'v:0', 'packet=pts_time'))


def picture_offset_ms(joined, clip, frames_before, rate=48000):
    """How many milliseconds LATE (negative: early) a clip's own sound plays against that clip's own pictures in a joined file.

    The joined file's sound is read AT THE TIME the clip's pictures play (an input seek, which uses the packets' own times and
    so does not depend on how long earlier clips' sound was), 0.1 s into the clip, and lined up against the clip's own decoded
    sound at the place it would be if it sat with its pictures exactly as it does in the clip itself. `frames_before` is how many
    pictures come before this clip in the joined file. This is the check the first version of these tests lacked: it looks at
    where the pictures sit, not only at where the sound sits among the joined sound.
    """
    pictures = probe_times(joined, 'v:0', 'packet=pts_time')
    # Where this clip's first picture plays in the joined file, and where its own sound sits against its own pictures.
    clip_start = pictures[frames_before]
    own = sound_start(clip) - probe_times(clip, 'v:0', 'packet=pts_time')[0]
    # 1500 samples of the joined sound from 0.1 s into the clip.
    done = subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-ss', f'{clip_start + 0.1 - file_start(joined):.6f}', '-i', str(joined), '-map',
                           '0:a:0', '-ac', '1', '-t', '0.2', '-c:a', 'pcm_s16le', '-f', 's16le', '-'],
                          check=True, capture_output=True)
    heard = array.array('h')
    heard.frombytes(done.stdout)
    piece = heard[:1500]
    # The clip's own sound at the same moment of the clip (its own start sits `own` after its first picture).
    wanted = decoded(clip)
    where = round((0.1 - own) * rate)
    best = max((sum(a * b for a, b in zip(piece, wanted[where + lag:where + lag + 1500])), lag) for lag in range(-1500, 1500))[1]
    # Content found `best` samples further on than expected means the sound plays that much EARLIER.
    return -best * 1000 / rate


def join_clips(folder, name, clips, reference, extension):
    """Join `clips` (paths), converting sound to match clip number `reference`; returns the output path. Raises on failure."""
    output = folder / f'{name}{extension}'
    losses = [f'audio track {track}: night-mode values (dynamic range) in clip {clip}'
              for track in (1, 2) for clip in range(1, len(clips) + 1)]
    job = {'sources': [str(path) for path in clips], 'destination': str(output), 'trims': [{} for _ in clips],
           'convertAudioTo': reference, 'acceptedLosses': losses}
    with patch.object(worker, 'start_run_log', return_value=(output.with_suffix('.log'), None)), \
            patch.object(worker, 'close_run_log'), \
            patch.object(worker, 'report_failure', lambda stage, error: print(f'{stage}: {error}')), \
            patch('sys.stdout', new_callable=io.StringIO) as printed:
        try:
            worker.run_join_job(job)
        except SystemExit:
            raise AssertionError(printed.getvalue()[-3000:]) from None
    return output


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
                # (DTS frames are whole, so the converted clip may end up to 319 samples early or 192 late.)
                self.assertTrue(-330 <= len(joined) - (len(decoded(first)) + len(decoded(second))) <= 96)
                # The first clip's sound is the original; the converted clip's sound is in sync with ITS OWN pictures.
                self.assertEqual(joined[:20000], decoded(first)[:20000])
                self.assertLessEqual(abs(picture_offset_ms(output, second, 100)), 2.0)
                # The Run Log names the lossy-to-lossy step, the format, the delay removal and the measured sync.
                self.assertIn('second round of lossy compression', printed)
                self.assertIn('from Dolby Digital 5.1(side) 448 kbit/s to DTS 5.1(side) 1509 kbit/s', printed)
                self.assertIn('samples of start-up delay, which are removed', printed)
                self.assertIn('ms out (limit 2 ms)', printed)

    def test_a_dts_clip_joins_a_dolby_clip_as_dolby_in_sync_and_unchanged_length(self):
        first = five_one_clip(self.folder / 'dolby-a.mkv', AC3_OPTIONS, 4, 1)
        second = five_one_clip(self.folder / 'dolby-b.mkv', DTS_OPTIONS, 3, 2)
        output, _ = self.join('dolby', first, second, 0)
        self.assertEqual(stream_facts(output)[0], 'ac3')
        # Measured against the converted clip's own pictures (it was 5 ms early when the start-up delay was removed twice).
        self.assertLessEqual(abs(picture_offset_ms(output, second, 100)), 2.0)
        # The Dolby encoder's recorded 256-sample start-up delay is part of the converted clip's sound now (the pictures of the
        # clip sit as much later, which the check above proves), so the sound is up to 256 samples longer than the two clips.
        self.assertTrue(-96 <= len(decoded(output)) - (len(decoded(first)) + len(decoded(second))) <= 260)

    # ---- sound against its own pictures, whichever clip is converted, in each container and for each target ----

    def three_clips(self, name, extension, target, position, seconds=2.0, others=2.0):
        """Three clips: the one at `position` (0 first, 1 middle, 2 last) is in the other format and `seconds` long, the rest
        `others` long; returns (clips, reference)."""
        target_options, other_options = (DTS_OPTIONS, AC3_OPTIONS) if target == 'dts' else (AC3_OPTIONS, DTS_OPTIONS)
        clips = [five_one_clip(self.folder / f'{name}{number}{extension}', other_options if number == position else target_options,
                               seconds if number == position else others, number + 1) for number in range(3)]
        # The clip to match is any other one.
        return clips, (position + 1) % 3

    def test_converted_sound_plays_with_its_own_pictures_first_middle_or_last_for_each_target_and_container(self):
        for extension in ('.mkv', '.mp4', '.mov'):
            for target in ('dts', 'ac3'):
                for position in range(3):
                    name = f'sync-{extension[1:]}-{target}-{position}'
                    with self.subTest(extension=extension, target=target, position=position):
                        clips, reference = self.three_clips(name, extension, target, position)
                        output = join_clips(self.folder, name, clips, reference, extension)
                        # 2 s at 25 pictures a second is 50 pictures a clip.
                        offset = picture_offset_ms(output, clips[position], 50 * position)
                        # Within 2 ms; the measured value before the fix was -5.0 ms for each converted Dolby clip.
                        self.assertLessEqual(abs(offset), 2.0, f'{offset:+.2f} ms')
                        # The clips that were not converted are untouched, so they stay exactly where they were.
                        for other in (n for n in range(3) if n != position):
                            self.assertLessEqual(abs(picture_offset_ms(output, clips[other], 50 * other)), 2.0)

    def test_a_clip_that_is_not_the_last_never_runs_past_its_boundary_when_converted_to_dts(self):
        # Lengths whose sound is not a whole number of 512-sample DTS frames: before the fix a first or middle clip at 3.0 s and
        # 2.52 s (and others) ran 8 ms past its pictures and the join refused ("Video or audio overlaps at the boundary").
        for extension in ('.mkv', '.mp4', '.mov'):
            for seconds in (3.0, 2.52, 3.04, 0.5):
                for position in (0, 1):
                    name = f'tail-{extension[1:]}-{seconds}-{position}'
                    with self.subTest(extension=extension, seconds=seconds, position=position):
                        # The other clips are a whole number of DTS frames long (3.04 s), so only the converted clip can overrun.
                        clips, reference = self.three_clips(name, extension, 'dts', position, seconds, 3.04)
                        # Raises (with the Run Log text) when the join refuses.
                        output = join_clips(self.folder, name, clips, reference, extension)
                        # The converted clip still plays with its own pictures.
                        before = sum(frame_count(path) for path in clips[:position])
                        self.assertLessEqual(abs(picture_offset_ms(output, clips[position], before)), 2.0)
                        # Not more than 319 samples of sound were cut and not more than 192 added at the end of the clip.
                        change = len(decoded(output)) - sum(len(decoded(path)) for path in clips)
                        self.assertTrue(-330 <= change <= 200, f'{change} samples')

    def test_the_end_cut_keeps_whole_dts_frames_inside_the_clip(self):
        # 3.0 s = 144000 samples = 281.25 frames: cut to 281 frames. 3.04 s = 145920 = 285 frames: nothing to cut.
        self.assertEqual(worker.join_dts_end_cut(144000), 281 * 512)
        self.assertIsNone(worker.join_dts_end_cut(145920))
        # Up to 192 samples past the end is allowed (no cut), more is cut.
        self.assertIsNone(worker.join_dts_end_cut(145920 - 192))
        self.assertEqual(worker.join_dts_end_cut(145920 - 193), 284 * 512)
        # Very short sound is left as it is.
        self.assertIsNone(worker.join_dts_end_cut(200))
        # The length is counted by decoding: the packets of an AC-3 clip in MKV said 143856 samples for sound of 144000.
        clip = five_one_clip(self.folder / 'count.mkv', AC3_OPTIONS, 3, 1)
        self.assertEqual(worker.join_decoded_sample_count(clip, 1), 144000)

    def test_a_dts_track_that_names_no_profile_is_not_offered(self):
        self.assertIn('could not be told', worker.join_dts_reason({'codec_name': 'dts'}))
        self.assertIsNone(worker.join_dts_reason({'codec_name': 'dts', 'profile': 'DTS'}))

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

    def convert_for_check(self, name, options, filters, source_options=AC3_OPTIONS, seconds=3):
        """A clip, its sound converted with `options` and the audio filter `filters`; returns what verify_decoded_sync takes."""
        source = five_one_clip(self.folder / f'{name}-source.mkv', source_options, seconds, 5)
        track = next(t for t in worker.join_probe(source)['streams'] if t['codec_type'] == 'audio')
        made = self.folder / f'{name}.mkv'
        subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', str(source), '-map', '0:a:0',
                        *(['-af', filters] if filters else []), *options, str(made)], check=True, capture_output=True)
        written = next(t for t in worker.join_probe(made)['streams'] if t['codec_type'] == 'audio')
        work = self.folder / f'{name}-work'
        work.mkdir()
        return source, track, made, written, work

    def test_the_sync_check_accepts_dolby_sound_made_without_an_extra_trim_and_refuses_it_with_one(self):
        # FFmpeg's Dolby encoder records its 256-sample delay, so no trim is right; trimming again plays the sound 5.3 ms early.
        dolby = ['-c:a', 'ac3', '-b:a', '640k']
        source, track, made, written, work = self.convert_for_check('dolby-plain', dolby, None, DTS_OPTIONS)
        self.assertIn('0.0 ms out', worker.verify_decoded_sync(source, track, None, made, written['index'], written, work))
        source, track, made, written, work = self.convert_for_check('dolby-trimmed', dolby, 'atrim=start_sample=256,asetpts=PTS-256/48000/TB', DTS_OPTIONS)
        with self.assertRaisesRegex(ValueError, r'5\.\d ms early'):
            worker.verify_decoded_sync(source, track, None, made, written['index'], written, work)
        # No work file is left behind either way.
        self.assertEqual(list(work.glob('sync-*')), [])

    def test_the_sync_check_also_measures_the_end_of_long_sound(self):
        source, track, made, written, work = self.convert_for_check('long', ['-c:a', 'ac3', '-b:a', '640k'], None, DTS_OPTIONS, 12)
        note = worker.verify_decoded_sync(source, track, None, made, written['index'], written, work, 12)
        self.assertIn('2 stretches', note)

    def test_the_sync_check_leaves_no_work_file_when_the_copy_fails(self):
        source, track, made, written, work = self.convert_for_check('copyfail', ['-c:a', 'ac3', '-b:a', '640k'], None, DTS_OPTIONS)
        with patch.object(worker, 'run', side_effect=ValueError('copy failed')):
            with self.assertRaises(ValueError):
                worker.verify_decoded_sync(source, track, None, made, written['index'], written, work)
        self.assertEqual(list(work.glob('sync-*')), [])

    def test_the_sync_check_refuses_sound_early_by_more_than_the_close_search_reaches(self):
        # 600 and 1100 samples are inside the close search; 1300, 2000 and 9600 used to pass as "not measured".
        for early in (600, 1100, 1300, 2000, 9600):
            with self.subTest(early=early):
                filters = f'atrim=start_sample={512 + early},asetpts=PTS-{512 + early}/48000/TB,apad=pad_len={512 + early}'
                source, track, made, written, work = self.convert_for_check(f'far{early}', DTS_OPTIONS + ['-b:a', '1509k'], filters)
                with self.assertRaisesRegex(ValueError, r'early|out of step'):
                    worker.verify_decoded_sync(source, track, None, made, written['index'], written, work)
                self.assertEqual(list(work.glob('sync-*')), [])

    def test_the_wide_search_names_the_size_of_a_large_shift(self):
        filters = 'atrim=start_sample=2512,asetpts=PTS-2512/48000/TB,apad=pad_len=2512'
        source, track, made, written, work = self.convert_for_check('farsize', DTS_OPTIONS + ['-b:a', '1509k'], filters)
        with self.assertRaisesRegex(ValueError, r'4\d ms out of step \(early\)'):
            worker.verify_decoded_sync(source, track, None, made, written['index'], written, work)

    def test_near_silent_sound_is_not_measured_rather_than_refused(self):
        source = self.folder / 'quiet-source.mkv'
        subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x240:r=25:d=6',
                        '-f', 'lavfi', '-i', 'anoisesrc=r=48000:a=0.0003:seed=3:d=6,pan=stereo|c0=c0|c1=c0',
                        '-c:v', 'libx264', '-c:a', 'ac3', '-b:a', '192k', str(source)], check=True, capture_output=True)
        track = next(t for t in worker.join_probe(source)['streams'] if t['codec_type'] == 'audio')
        made = self.folder / 'quiet.mkv'
        subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', str(source), '-map', '0:a:0', '-c:a', 'eac3',
                        '-b:a', '192k', str(made)], check=True, capture_output=True)
        written = next(t for t in worker.join_probe(made)['streams'] if t['codec_type'] == 'audio')
        work = self.folder / 'quiet-work'
        work.mkdir()
        self.assertIn('not measured', worker.verify_decoded_sync(source, track, None, made, written['index'], written, work))

    def test_the_wide_search_speed_on_a_short_and_a_long_clip(self):
        for seconds in (6, 60):
            source, track, made, written, work = self.convert_for_check(
                f'speed{seconds}', DTS_OPTIONS + ['-b:a', '1509k'], 'atrim=start_sample=512,asetpts=PTS-512/48000/TB,apad=pad_len=512',
                seconds=seconds)
            began = time.time()
            self.assertIn('0.0 ms out', worker.verify_decoded_sync(source, track, None, made, written['index'], written, work, seconds))
            print(f'sync check {seconds} s clip: {time.time() - began:.2f} s')

    def test_mostly_out_of_phase_sound_is_not_refused_as_unlike_the_original(self):
        # Left and right nearly cancel when mixed to mono, so a mono comparison is mostly coding noise; the check must still
        # line the sound up (on one channel) instead of refusing a conversion that is in sync.
        source = self.folder / 'phase-source.mkv'
        subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x240:r=25:d=3',
                        '-f', 'lavfi', '-i', 'anoisesrc=r=48000:a=0.3:seed=7:d=3,pan=stereo|c0=c0|c1=-0.98*c0',
                        '-c:v', 'libx264', '-c:a', 'ac3', '-b:a', '192k', str(source)], check=True, capture_output=True)
        track = next(t for t in worker.join_probe(source)['streams'] if t['codec_type'] == 'audio')
        made = self.folder / 'phase.mkv'
        subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', str(source), '-map', '0:a:0', '-c:a', 'eac3',
                        '-b:a', '192k', str(made)], check=True, capture_output=True)
        written = next(t for t in worker.join_probe(made)['streams'] if t['codec_type'] == 'audio')
        work = self.folder / 'phase-work'
        work.mkdir()
        note = worker.verify_decoded_sync(source, track, None, made, written['index'], written, work)
        self.assertNotIn('Nothing was saved', note)


if __name__ == '__main__':
    unittest.main()
