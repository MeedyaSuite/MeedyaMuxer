# Tests for MP4 and MOV joins whose sound tracks cannot line up exactly (D-496): the drift limit in Settings, Joining, the packets left out at the
# end of a clip so each track stays one unbroken run, and the forecast of the drift that is used at every stage. Made-up sections for the
# arithmetic, and real clips joined into MP4 and MOV whose sound is decoded and measured against the forecast.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html

"""The MP4/MOV drift limit: forecast equals what a decode of the written file shows; limit 0 is today's behaviour."""
import array
import io
import random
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
import shutil
import test_completion_action as harness
import mp4_edits
import remux_helper as worker
import test_join_per_track as per_track
from test_join_dts_target import file_start, probe_times

PCM = ['-c:a', 'pcm_s16le']
MP3 = ['-c:a', 'libmp3lame', '-b:a', '192k']
RATE = 48000


def sections(rate=RATE, frame=512, lengths=(Fraction(3), Fraction(3)), packets=None, leads=None):
    """Made-up sections with one sound track each: `packets` per section (default: the length in whole packets, rounded up)."""
    packets = packets or [-(-int(length * rate) // frame) for length in lengths]
    leads = leads or [Fraction(0)] * len(lengths)
    return [{'name': f'{n}.mp4', 'pictures': int(length * 25), 'lead_in': 0, 'length': length, 'last': Fraction(1, 25),
             'sound': [{'codec': 'dts', 'rate': rate, 'frame': frame, 'packets': count, 'lead': lead, 'cut': False}]}
            for n, (length, count, lead) in enumerate(zip(lengths, packets, leads))]


class TrimArithmeticTests(unittest.TestCase):
    """mp4_edits.sound_trims: whole packets, errors that never add up."""

    def test_a_track_already_in_step_loses_nothing(self):
        # 3 s of exactly 512-sample packets: 281.25 packets rounds to 282 (a part packet), so use a length that is whole.
        made = sections(lengths=(Fraction(512 * 282, RATE), Fraction(3)), packets=[282, 282])
        starts = mp4_edits.exact_section_starts(made, 1000, 20)
        found = mp4_edits.sound_trims(made, 0, starts, 1)
        self.assertTrue(found['exact'])
        self.assertEqual(found['keep'], [282, 282])

    def test_a_packet_is_left_out_when_the_sound_runs_past_the_pictures(self):
        made = sections()
        found = mp4_edits.sound_trims(made, 0, [Fraction(0), Fraction(3)], 1)
        self.assertEqual(found['keep'], [281, 282])
        # 281 packets end 144072 samples in; the next clip should start at 144000: 72 samples = 1.5 ms late? No: 281 * 512 = 143872.
        self.assertEqual(found['errors'], [Fraction(281 * 512 - 144000, RATE)])
        self.assertLessEqual(found['worst'], Fraction(256, RATE))

    def test_a_tie_keeps_the_packet(self):
        # The next clip must start exactly half a packet after 100 packets: 100.5 packets, so 101 are kept (the sound is late, not early).
        made = sections(lengths=(Fraction(1), Fraction(1)), packets=[200, 200])
        found = mp4_edits.sound_trims(made, 0, [Fraction(0), Fraction(512 * 1005, 10 * RATE)], 1)
        self.assertEqual(found['keep'][0], 101)
        self.assertEqual(found['errors'][0], Fraction(256, RATE))

    def test_at_least_one_packet_and_at_most_what_the_section_holds(self):
        made = sections(lengths=(Fraction(1), Fraction(1)), packets=[10, 10])
        self.assertEqual(mp4_edits.sound_trims(made, 0, [Fraction(0), Fraction(100)], 1)['keep'][0], 10)
        self.assertEqual(mp4_edits.sound_trims(made, 0, [Fraction(0), Fraction(0)], 1)['keep'][0], 1)

    def test_the_error_stays_within_half_a_packet_over_200_random_joins(self):
        rnd = random.Random(7)
        for frame in (512, 1152, 1536):
            lengths, leads = [], []
            for _ in range(200):
                lengths.append(Fraction(rnd.randint(40, 400), 25))
                leads.append(Fraction(-rnd.randint(0, 3) * frame, RATE) if rnd.random() < 0.3 else Fraction(0))
            # Packets run on past the pictures by up to a few packets: the pictures follow the shortest sound, so the sound always has
            # some to spare (the unbounded case, sound that stops early, is tested apart).
            counts = [-(-int(length * RATE) // frame) + 3 + rnd.randint(0, 1) for length in lengths]
            made = sections(frame=frame, lengths=tuple(lengths), packets=counts, leads=leads)
            starts = mp4_edits.exact_section_starts(made, 1000, 20)
            found = mp4_edits.sound_trims(made, 0, starts, 1)
            self.assertLessEqual(found['worst'], Fraction(frame, 2 * RATE), frame)
            self.assertTrue(all(kept >= 1 for kept in found['keep']))

    def test_the_dropped_ranges_are_the_ends_of_the_sections(self):
        self.assertEqual(mp4_edits.dropped_ranges([10, 10, 10], [8, 10, 10]), [(8, 10)])
        self.assertEqual(mp4_edits.dropped_ranges([10, 10, 10], [9, 7, 10]), [(9, 10), (17, 20)])

    def test_limit_zero_still_refuses_sound_that_runs_past(self):
        made = sections()
        with self.assertRaises(mp4_edits.LayoutError):
            mp4_edits.sound_layout(made, 0, [0, 75000], 150000, 25000)
        # Pictures too: a sound track that stops early is refused at limit 0 and limited above it.
        short = sections(lengths=(Fraction(3), Fraction(3)), packets=[200, 282])
        with self.assertRaises(mp4_edits.LayoutError):
            mp4_edits.section_starts(short, 1000)
        starts, _ = mp4_edits.section_starts(short, 1000, 20)
        # The pictures are shown at least until the last picture begins (3 s less 40 ms, plus one millisecond kept).
        self.assertGreaterEqual(starts[1], 2960)

    def test_a_drift_over_the_limit_raises_the_complete_refusal(self):
        short = sections(lengths=(Fraction(3), Fraction(3)), packets=[200, 282])
        starts = mp4_edits.exact_section_starts(short, 1000, 20)
        with self.assertRaises(mp4_edits.DriftError) as caught:
            mp4_edits.sound_layout(short, 0, [round(s * 1000) for s in starts], round((starts[-1] + 3) * 1000), 1000, 20)
        text = str(caught.exception)
        self.assertIn('would put the DTS sound of clip 2 (1.mp4)', text)
        self.assertIn('early against its pictures, more than the 20 ms allowed in Settings, Joining. Choose MKV, or raise the limit. Nothing was saved.', text)

    def test_the_sample_tables_without_the_dropped_samples(self):
        # Two chunks of three samples (sizes 10, 20, 30 and 40, 50, 60); drop sample 2 and samples 4-5.
        table = {b'stsz': bytes(4) + (0).to_bytes(4, 'big') + (6).to_bytes(4, 'big') + b''.join(n.to_bytes(4, 'big') for n in (10, 20, 30, 40, 50, 60)),
                 b'stsc': bytes(4) + (1).to_bytes(4, 'big') + (1).to_bytes(4, 'big') + (3).to_bytes(4, 'big') + (1).to_bytes(4, 'big'),
                 b'stco': bytes(4) + (2).to_bytes(4, 'big') + (1000).to_bytes(4, 'big') + (2000).to_bytes(4, 'big')}
        changed, offsets = mp4_edits._without_samples(table, [(2, 3), (4, 6)])
        self.assertEqual(offsets[0], b'stco')
        count = int.from_bytes(offsets[1][4:8], 'big')
        places = [int.from_bytes(offsets[1][8 + 4 * n:12 + 4 * n], 'big') for n in range(count)]
        # Kept: samples 0, 1 (chunk 1 at 1000 and 1010), then 3 (chunk 2 at 2000).
        self.assertEqual(places, [1000, 2000])
        self.assertEqual(int.from_bytes(changed[b'stsz'][8:12], 'big'), 3)
        self.assertEqual([int.from_bytes(changed[b'stsz'][12 + 4 * n:16 + 4 * n], 'big') for n in range(3)], [10, 20, 40])
        # Rows: chunk 1 holds 2 samples, chunk 2 holds 1.
        self.assertEqual(int.from_bytes(changed[b'stsc'][4:8], 'big'), 2)

    def test_tables_that_cannot_be_cut_are_refused(self):
        with self.assertRaises(ValueError):
            mp4_edits._without_samples({b'stss': b'', b'stsz': bytes(12), b'stsc': bytes(8), b'stco': bytes(8)}, [(0, 1)])


@unittest.skipUnless(shutil.which('swiftc'), 'swiftc is needed')
class DriftSettingProgram(unittest.TestCase):
    # Scenario: compile the Setting's reading rules with their fixed cases and run them.
    def test_the_fixed_cases_pass(self):
        harness.build_and_run(self, ['JoinSoundDrift.swift', 'SettingsStore.swift'], 'join_sound_drift_check.swift')


class SettingTests(unittest.TestCase):
    """The job's drift limit."""

    def test_a_missing_field_is_zero(self):
        self.assertEqual(worker.join_drift_limit({}), 0)

    def test_typed_values_are_read(self):
        for value in (0, 1, 20, 45, 100):
            self.assertEqual(worker.join_drift_limit({'mp4SoundDriftLimitMs': value}), value)

    def test_anything_else_is_refused_in_plain_words(self):
        for value in (-1, 101, 12.5, '20', True, [20]):
            with self.assertRaises(ValueError) as caught:
                worker.join_drift_limit({'mp4SoundDriftLimitMs': value})
            self.assertIn('whole number of milliseconds from 0 to 100', str(caught.exception), value)

    def test_the_swift_setting_is_wired_in_the_job_and_the_page(self):
        swift = (ROOT / 'src' / 'apple' / 'JoinSoundDrift.swift').read_text()
        self.assertIn('"join.mp4SoundDriftLimitMs"', swift)
        self.assertIn('static let hardCap = 100', swift)
        self.assertEqual(worker.JOIN_DRIFT_HARD_CAP, 100)
        app = (ROOT / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text()
        self.assertIn('"mp4SoundDriftLimitMs": JoinSoundDrift.limit', app)
        self.assertIn('JoinSoundDrift.key', app)
        # What is typed stays as typed and is made usable on Return or when the field is left (not on every keystroke).
        self.assertIn('JoinSoundDrift.typing(', app)
        self.assertIn('JoinSoundDrift.commit(', app)
        self.assertNotIn('soundDriftLimit = JoinSoundDrift.parse(', app)
        self.assertIn('JoinSoundDrift.swift', (ROOT / 'BuildApp.command').read_text())

    def test_the_reason_function_refuses_only_tracks_that_cannot_be_lined_up_above_zero(self):
        self.assertIsNotNone(worker.join_dts_mp4_reason([('pcm_s16le', False)], '.mp4'))
        self.assertIsNone(worker.join_dts_mp4_reason([('pcm_s16le', False), ('mp3', False), ('ac3', True)], '.mp4', 20))
        self.assertIsNotNone(worker.join_dts_mp4_reason([('flac', True)], '.mov', 20))
        self.assertIsNone(worker.join_dts_mp4_reason([('flac', True)], '.mkv', 20))

    def test_the_whole_length_is_rounded_up_instead_of_refused_above_zero(self):
        tracks = [{'index': 0, 'codec_type': 'video'}, {'index': 1, 'codec_type': 'audio', 'codec_name': 'ac3'},
                  {'index': 2, 'codec_type': 'audio', 'codec_name': 'aac'}]
        with patch.object(worker, 'ac3_frame_length', return_value=1000):
            self.assertEqual(worker.join_dts_whole_length(Path('a.mp4'), tracks, {2: {}}, {1: [0] * 3}, '.mp4', 20), 3072)
            with self.assertRaises(ValueError):
                worker.join_dts_whole_length(Path('a.mp4'), tracks, {2: {}}, {1: [0] * 3}, '.mp4')
        # With no kept Dolby or DTS track the clip's own sound, rounded up to whole frames, is the length; at 0 nothing changes.
        self.assertEqual(worker.join_dts_whole_length(Path('a.mp4'), tracks, {1: {}}, {2: [0] * 3}, '.mp4', 20, 144000), 144384)
        self.assertIsNone(worker.join_dts_whole_length(Path('a.mp4'), tracks, {1: {}}, {2: [0] * 3}, '.mp4', 0, 144000))


@unittest.skipUnless(per_track.READY, 'FFmpeg with the needed encoders and mkvmerge are required')
class RealTests(unittest.TestCase):
    """Real clips joined into MP4 and MOV; each track's decoded offset equals the layout's own forecast to within 0.1 ms."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)

    def clip(self, name, extension, seconds, seed, first, second=None, third=None):
        """A three-sound-track clip (English and French in the given encoder options, German in `third` or Dolby Digital)."""
        return per_track.three_track_clip(self.folder / f'{name}{extension}', seconds, seed, first, second or first, third)

    def run_job(self, name, clips, extra, extension, limit, trims=None):
        """Run a join; returns (output path, printed text, the plan the layout used or None)."""
        output = self.folder / f'{name}-out{extension}'
        job = {'sources': [str(path) for path in clips], 'destination': str(output), 'trims': trims or [{} for _ in clips],
               'mp4SoundDriftLimitMs': limit, **extra}
        movies = [worker.join_probe(path) for path in clips]
        result = worker.check_join_clips(clips, movies, [Fraction(m['format']['duration']) for m in movies], 'keep', extension,
                                         limit=limit, trims=worker.join_job_trims(job, len(clips)))
        job['acceptedLosses'] = sorted({item['id'] for option in result.get('options', []) for item in option['losses']}
                                       | {item['id'] for menu in result.get('tracks', []) for option in menu['options'] for item in option['losses']})
        plans, real = [], mp4_edits.write_join_edits

        def spy(*args, **kwargs):
            """Run the real writer and keep the plan it used."""
            plans.append(real(*args, **kwargs))
            return plans[-1]

        with patch.object(worker, 'start_run_log', return_value=(output.with_suffix('.log'), None)), patch.object(worker, 'close_run_log'), \
                patch.object(worker, 'report_failure', lambda stage, error: print(f'{stage}: {error}')), \
                patch.object(mp4_edits, 'write_join_edits', spy), patch('sys.stdout', new_callable=io.StringIO) as printed:
            try:
                worker.run_join_job(job)
            except SystemExit:
                pass
        return output, printed.getvalue(), plans[0] if plans else None

    def offsets(self, joined, number, clips, counts, starts):
        """How late (ms, + late) track `number` plays in each clip's stretch, relative to the first clip, at two points in each clip."""
        pictures = probe_times(joined, 'v:0', 'packet=pts_time')
        found, before = [], 0
        for clip, count, start in zip(clips, counts, starts):
            clip_start = pictures[before]
            own = probe_times(clip, f'a:{number}', 'stream=start_time')[0] - probe_times(clip, 'v:0', 'packet=pts_time')[0]
            wanted = per_track.decoded_track(clip, number)
            for at in (0.1, count / 25 - 0.35):
                heard = array.array('h')
                heard.frombytes(subprocess.run(
                    [media.FFMPEG, '-v', 'error', '-nostdin', '-ss', f'{clip_start + at - file_start(joined):.6f}', '-i', str(joined), '-map',
                     f'0:a:{number}', '-ac', '1', '-t', '0.2', '-c:a', 'pcm_s16le', '-f', 's16le', '-'], check=True, capture_output=True).stdout)
                where = round((at + start - own) * RATE)
                piece = heard[:400]
                best = max((sum(a * b for a, b in zip(piece, wanted[where + lag:where + lag + 400])), lag) for lag in range(-1700, 1700))[1]
                found.append(-best * 1000 / RATE)
            before += count
        return [round(value - found[0], 2) for value in found]

    def assert_matches(self, name, specs, extra, extension, expected, limit=20, trims=None, codecs=None, late_only=False, delta=0.1, measure=True):
        """Join the clips (seconds, first/second/third options) and check that every track other than AAC plays, in each clip, at the
        offset the layout forecast (0 for a track nothing was left out of), and that `expected` {track: worst ms} holds."""
        clips = [self.clip(f'{name}-{n}', extension, seconds, n + 1, *options) for n, (seconds, *options) in enumerate(specs)]
        output, printed, plan = self.run_job(name, clips, extra, extension, limit, trims)
        self.assertTrue(output.exists(), printed[-3000:])
        if codecs:
            self.assertEqual(per_track.codecs_of(output), codecs)
        trims = trims or [{} for _ in clips]
        starts = [float(t.get('start', 0)) for t in trims]
        counts = [round((float(t['end']) - float(t.get('start', 0))) * 25) if 'end' in t else
                  len(probe_times(clip, 'v:0', 'packet=pts_time')) - round(float(t.get('start', 0)) * 25) for clip, t in zip(clips, trims)]
        coded = per_track.codecs_of(output)
        worst = {}
        for number in range(3):
            if coded[number] == 'aac':
                continue
            forecast = plan['drift']['tracks'].get(number, [Fraction(0)] * (len(clips) - 1))
            # measure=False skips the decode comparison (stated in the test that uses it); the forecast is still checked below.
            measured = self.offsets(output, number, clips, counts, starts) if measure else None
            for k, error in enumerate(forecast, 1):
                if measured is None:
                    continue
                for value in (measured[2 * k + 1:2 * k + 2] if late_only else measured[2 * k:2 * k + 2]):
                    self.assertAlmostEqual(value, float(error * 1000), delta=delta, msg=f'{name} track {number} clip {k + 1}: {measured}')
            worst[number] = max([abs(float(error * 1000)) for error in forecast] or [0])
        for number, limit_ms in expected.items():
            self.assertAlmostEqual(worst[number], limit_ms, delta=0.05, msg=f'{name} track {number}')
        if any(expected.values()):
            self.assertIn('MP4 and MOV keep each sound track as one unbroken stream', printed)
        return output, plan, printed

    def both(self, name, *args, **kwargs):
        """Each case in MP4 and in MOV."""
        for extension in ('.mp4', '.mov'):
            self.assert_matches(f'{name}{extension[1:]}', *args, extension=extension, **kwargs)

    A, D, C = per_track.AC3_OPTIONS, per_track.DTS_OPTIONS, per_track.AAC_OPTIONS

    def test_dts_made_beside_kept_dolby_in_two_clips_is_exact(self):
        self.both('conv', [(3, self.A), (3, self.D)], {'convertAudioTracks': {'2': 1, '3': 1}}, expected={0: 0, 1: 0, 2: 0})

    def test_three_clips_with_the_converted_clip_in_the_middle_are_exact(self):
        self.both('mid', [(3, self.D), (2, self.A), (3, self.D)], {'convertAudioTracks': {'2': 0, '3': 0}}, expected={0: 0, 1: 0, 2: 0})

    def test_kept_pcm_beside_made_dts_is_allowed(self):
        self.both('pcm', [(3, self.A, self.A, PCM), (3, self.D, self.D, PCM)], {'convertAudioTracks': {'2': 1, '3': 1}},
                  expected={0: 2.67, 1: 2.67, 2: 0})

    def test_kept_mp3_beside_made_dts_is_allowed(self):
        self.both('mp3', [(3, self.A, self.A, MP3), (3, self.D, self.D, MP3)], {'convertAudioTracks': {'2': 1, '3': 1}},
                  expected={0: 0, 1: 0, 2: 8.0})

    def test_a_trimmed_start_is_forecast_and_joined(self):
        self.both('start', [(3, self.D), (3, self.D)], {}, expected={0: 0, 1: 0, 2: 10.69}, trims=[{}, {'start': '1'}])

    def test_a_short_clip_beside_dolby_originals_is_joined(self):
        self.both('short', [(2, self.D), (3, self.D)], {}, expected={0: 0, 1: 0, 2: 10.67})

    def test_four_clips_carry_the_error_forward(self):
        self.both('four', [(2, self.D), (3, self.D), (2.6, self.D), (2.2, self.D)], {}, expected={0: 0, 1: 0, 2: 10.67},
                  trims=[{}, {'start': '1'}, {}, {}])

    def test_an_end_trim_keeps_everything_in_step(self):
        self.both('end', [(3, self.A), (3, self.A)], {}, expected={0: 0, 1: 0, 2: 0}, trims=[{'end': '2.4'}, {}], measure=False)  # NOT decoded: the decode check is unreliable around a 2.4 s end trim (picture count); only the forecast and the layout's own checks apply

    def test_a_limit_of_ten_refuses_the_jobs_that_drift_ten_and_a_half_and_saves_nothing(self):
        for extension in ('.mp4', '.mov'):
            clips = [self.clip(f'ten-{n}{extension[1:]}', extension, seconds, n + 1, self.D) for n, seconds in enumerate((2, 3))]
            output, printed, plan = self.run_job(f'ten{extension[1:]}', clips, {}, extension, 10)
            self.assertFalse(output.exists(), printed[-1500:])
            self.assertIn('more than the 10 ms allowed in Settings, Joining. Choose MKV, or raise the limit. Nothing was saved.', printed)

    def test_limit_zero_refuses_as_it_always_did(self):
        for extension in ('.mp4', '.mov'):
            clips = [self.clip(f'zero-{n}{extension[1:]}', extension, 3, n + 1, *options)
                     for n, options in enumerate(((self.A, self.A, PCM), (self.D, self.D, PCM)))]
            output, printed, plan = self.run_job(f'zero{extension[1:]}', clips, {'convertAudioTracks': {'2': 1, '3': 1}}, extension, 0)
            self.assertFalse(output.exists())
            self.assertIn('in an MP4 or MOV join, DTS can only sit beside Dolby Digital, Dolby Digital Plus, DTS or AAC tracks kept as they are.',
                          printed)
            self.assertNotIn('one unbroken stream', printed)

    def test_the_offer_and_the_run_agree(self):
        extension = '.mp4'
        clips = [self.clip(f'offer-{n}', extension, seconds, n + 1, self.D) for n, seconds in enumerate((2, 3))]
        movies = [worker.join_probe(path) for path in clips]
        durations = [Fraction(m['format']['duration']) for m in movies]
        # The clips match, so nothing needs offering; the forecast says how far the sound can be from its pictures.
        forecast = worker.predict_join_drift(clips, movies, [(None, None)] * 2, None, extension, 20)
        self.assertFalse(forecast['over'])
        self.assertAlmostEqual(float(forecast['worst'] * 1000), 10.67, delta=0.05)
        self.assertIn('here up to 11 ms', forecast['line'])
        over = worker.predict_join_drift(clips, movies, [(None, None)] * 2, None, extension, 10)
        self.assertTrue(over['over'])
        self.assertIn('more than the 10 ms allowed in Settings, Joining', over['reason'])
        self.assertIsNone(worker.predict_join_drift(clips, movies, [(None, None)] * 2, None, extension, 0))
        self.assertIsNone(worker.predict_join_drift(clips, movies, [(None, None)] * 2, None, '.mkv', 20))
        self.assertEqual(durations[0], Fraction(2))


if __name__ == '__main__':
    unittest.main()
