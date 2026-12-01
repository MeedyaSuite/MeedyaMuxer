# Exercise Auro-3D detection and what the app does with its result.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""All Auro-3D material here is synthetic (see auro_fixtures). Detection of real material is not verified.

The media tests use small generated files and are skipped without FFmpeg.
"""
from array import array
import io
import json
import os
from pathlib import Path
import random
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import auro_detect as detect
import auro_fixtures as auro
import media_fixtures as media
import remux_helper as worker

SOURCE = Path(__file__).resolve().parents[1] / 'src'


def found(*channels, **options):
    return detect.samples_have_blocks(auro.interleaved(channels), len(channels), **options)


class BlockFormatTests(unittest.TestCase):
    def test_header_and_checksum_bits_read_as_the_upstream_code_reads_them(self):
        # The two expressions below are copied from cinema-ONE/auro3d-detector (MIT), commit 426600c, which ports
        # them from almirus/Orua-D3 (MIT). Licences: third_party/auro3d/NOTICE.txt. The detector writes the same
        # reading another way.
        def upstream_length(w):
            a = (w[0] & 4) | ((w[1] >> 1) & 3)
            b = ((4 * a) & 0xF8) | (w[2] & 4) | ((w[3] >> 1) & 3)
            c = ((4 * b) & 0x78) | (w[4] & 4) | ((w[5] >> 1) & 2) | (1 if (w[6] & 4) else 0)
            raw = ((4 * w[7]) & 0x10) | (32 * c)
            setting = 0
            for sample in w[12:16]:
                setting = setting << 1 | (1 if sample & 4 else 0)
            length = 1000 if raw == 0x3D0 else raw + 16
            return None if setting + 13 >= 0x19 or length < 64 else length

        def upstream_checksum(x):
            v = []
            for w in x:
                v.append(w & 0xFFFF)
                v.append((w >> 16) & 0xFFFF)
            b4 = lambda i: (2 * (v[i] & 0xFF)) & 4
            v22 = (((2 * v[0]) & 0xFFFFFFFC) | (v[2] & 3)) >> 1
            a = ((((2 * v[4]) & 4) | (8 * (v22 & 3)) | ((v[6] & 0xFF) & 3)) >> 1) & 0xF
            b = (((2 * v[8]) & 4) | (8 * a) | (v[10] & 3)) >> 1
            c = (b4(12) | (8 * b) | (v[14] & 3)) >> 1
            d = (b4(16) | (8 * c) | (v[18] & 3)) >> 1
            e = (b4(20) | (8 * d) | (v[22] & 3)) >> 1
            f = b4(24) | (8 * e) | (v[26] & 3)
            return (((2 * f) & 0xFFFFFFFC) | (v[28] & 2) | ((v[30] >> 1) & 1)) & 0xFFFF

        source = random.Random(5)
        for _ in range(20000):
            words = [source.getrandbits(24) | 1 for _ in range(16)]
            low = bytes(word & 0xFF for word in words)
            self.assertEqual(detect.block_length(low), upstream_length(words))
            self.assertEqual(detect.claimed_checksum(low), upstream_checksum(words))

    def test_the_checksum_matches_one_worked_a_bit_at_a_time(self):
        data = bytearray(random.Random(2).randbytes(3000))
        cleared = bytearray(data)
        for sample in range(16):
            cleared[3 * sample] &= 0xFD
        self.assertEqual(detect.block_checksum(data), auro.checksum(cleared))


class SyntheticBlockTests(unittest.TestCase):
    def test_blocks_of_each_length_are_found_in_any_channel(self):
        for length in (*auro.LENGTHS, 64, 4080):
            frames = max(8192, 4 * length)
            quiet, carried = auro.dithered(frames, 3), auro.carrier(frames, 4, length)
            with self.subTest(length):
                self.assertTrue(found(carried, quiet))
                self.assertTrue(found(quiet, quiet, carried))

    def test_blocks_are_found_when_the_part_starts_in_the_middle_of_one(self):
        self.assertTrue(found(auro.carrier(8000, 7, 1000, first=337)))

    def test_a_block_following_sound_that_ends_in_ones_is_found(self):
        samples = auro.noise(5000, 8)
        starts = (100, 1124, 2148)
        for start in starts:
            samples[start - 3:start] = [value | 1 for value in samples[start - 3:start]]
        for start in starts:
            auro.put_block(samples, start, 1024)
        self.assertTrue(found(samples))

    def test_one_or_two_blocks_are_not_enough(self):
        for count, expected in ((1, False), (2, False), (3, True)):
            with self.subTest(count):
                self.assertIs(found(auro.carrier(6000, 9, count=count)), expected)

    def test_a_repeated_block_counts_once(self):
        block = auro.carrier(1024, 10, count=1)
        self.assertFalse(found(block * 20))

    def test_blocks_must_be_whole_lengths_apart_and_of_one_length(self):
        apart = auro.noise(9000, 11)
        for start in (0, 1500, 3100):
            auro.put_block(apart, start, 1024)
        self.assertFalse(found(apart))
        mixed = auro.noise(9000, 12)
        for start, length in ((0, 800), (1600, 960), (3840, 1024)):
            auro.put_block(mixed, start, length)
        self.assertFalse(found(mixed))

    def test_blocks_with_gaps_between_them_are_found(self):
        samples = auro.noise(20000, 13)
        for start in (0, 5 * 1024, 12 * 1024):
            auro.put_block(samples, start, 1024)
        self.assertTrue(found(samples))

    def test_one_changed_bit_fails_the_checksum(self):
        for bit in (1, 5, 23):
            samples = auro.carrier(3 * 1024, 14)
            for start in range(0, 3 * 1024, 1024):
                samples[start + 700] ^= 1 << bit
            with self.subTest(bit):
                self.assertFalse(found(samples))

    def test_changed_lowest_bits_as_dither_or_gain_would_make_them_are_not_detected(self):
        samples = auro.carrier(8 * 1024, 15)
        source = random.Random(15)
        self.assertTrue(found(samples))
        self.assertFalse(found([value + source.randint(-1, 1) for value in samples]))
        self.assertFalse(found([value * 99 // 100 for value in samples]))
        self.assertFalse(found([value >> 8 << 8 for value in samples]))


class FalsePositiveTests(unittest.TestCase):
    def test_noise_and_dithered_sound_are_not_detected(self):
        frames = 48000 * 4
        for name, channels in (('noise', [auro.noise(frames, n) for n in range(2)]),
                               ('dither', [auro.dithered(frames, n, level) for n, level in enumerate((1, 40))])):
            with self.subTest(name):
                self.assertFalse(found(*channels))

    def test_many_block_headers_without_a_checksum_are_not_detected(self):
        samples = auro.noise(400 * 1024, 16)
        for start in range(0, len(samples), 1024):
            auro.put_block(samples, start, 1024)
            samples[start + 500] ^= 8
        self.assertFalse(found(samples))

    def test_constant_samples_are_not_detected(self):
        for value in (0, -1, 1, 7):
            with self.subTest(value):
                self.assertFalse(found([value] * 20000))

    def test_too_many_candidates_leave_the_track_unchecked(self):
        samples = auro.noise(40 * 1024, 17)
        for start in range(0, len(samples), 1024):
            auro.put_block(samples, start, 1024)
            samples[start + 500] ^= 8
        with patch.object(detect, 'CHECKSUMS_PER_CHANNEL', 10), self.assertRaises(detect.Incomplete):
            found(samples)

    def test_a_passed_deadline_leaves_the_track_unchecked(self):
        with self.assertRaises(detect.Incomplete):
            found(auro.noise(4000, 18), deadline=time.monotonic() - 1)


class PartTests(unittest.TestCase):
    def test_a_short_track_is_read_whole_and_a_long_one_in_parts(self):
        self.assertEqual(detect.part_starts(12.5), [0, 5, 10])
        self.assertEqual(detect.part_starts(30), [0, 5, 10, 15, 20, 25])
        self.assertEqual(detect.part_starts(7200), [0, 20, 1800, 3600, 5400])
        self.assertEqual(detect.part_starts(40), [0, 10, 20, 30])
        self.assertEqual(detect.part_starts(0), [0, 20])

    def test_how_deep_a_track_must_be(self):
        def track(codec, **extra):
            return {'codec_type': 'audio', 'codec_name': codec, 'index': 0, **extra}

        for value, expected in (
                (track('flac', bits_per_raw_sample='24'), True), (track('flac', bits_per_raw_sample='16'), False),
                (track('alac', bits_per_raw_sample='20'), False), (track('pcm_s24le', bits_per_sample=24), True),
                (track('pcm_s16le', bits_per_sample=16), False), (track('pcm_f32le', bits_per_sample=32), False),
                (track('truehd'), True), (track('dts', profile='DTS-HD MA', bits_per_raw_sample='24'), True),
                (track('dts', profile='DTS'), False), (track('eac3'), False), (track('aac'), False)):
            with self.subTest(value):
                self.assertIs(worker.may_carry_auro(value), expected)


@unittest.skipUnless(media.FFMPEG, 'FFmpeg is needed')
class DecodedTrackTests(unittest.TestCase):
    """Blocks survive each lossless format and are lost in a lossy one."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        frames = 48000 * 8
        quiet = [auro.dithered(frames, n, 30) for n in range(5)]
        cls.carried = cls.folder / 'carried.raw'
        cls.carried.write_bytes(auro.s32([auro.carrier(frames, 20, 1000), *quiet]))
        cls.plain = cls.folder / 'plain.raw'
        cls.plain.write_bytes(auro.s32([auro.noise(frames, 21, 1 << 20), *quiet]))

    def make(self, name, raw, *sound):
        path = self.folder / name
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 's32le', '-ar', 48000, '-channel_layout',
                  '5.1', '-i', raw, *sound, path)
        return path

    def check(self, path, **options):
        movie = worker.probe(path)
        return detect.check_track(media.FFMPEG, path, 0, float(movie['format'].get('duration') or 0), **options)

    def test_detects_blocks_in_each_lossless_format(self):
        cases = {'flac.mkv': ('-c:a', 'flac'), 'alac.m4a': ('-c:a', 'alac'), 'pcm.mov': ('-c:a', 'pcm_s24le'),
                 'pcm.mkv': ('-c:a', 'pcm_s24le'), 'truehd.mkv': ('-c:a', 'truehd', '-strict', '-2')}
        for name, sound in cases.items():
            with self.subTest(name):
                path = self.make(name, self.carried, *sound)
                self.assertEqual(self.check(path), (detect.DETECTED, None))
                self.assertTrue(worker.may_carry_auro(worker.probe(path)['streams'][0]))
                plain = self.make('plain-' + name, self.plain, *sound)
                self.assertEqual(self.check(plain), (detect.NOT_FOUND, None))

    def test_later_parts_are_read_when_the_start_has_no_blocks(self):
        frames = 48000 * 100
        samples = auro.dithered(frames, 22, 3)
        for start in range(48000 * 50, 48000 * 55, 1024):
            auro.put_block(samples, start, 1024)
        path = self.folder / 'later.wav'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 's32le', '-ar', 48000, '-ac', 1, '-i',
                  self.raw('later.raw', [samples]), '-c:a', 'pcm_s24le', path)
        self.assertEqual(self.check(path), (detect.DETECTED, None))

    def raw(self, name, channels):
        path = self.folder / name
        path.write_bytes(auro.s32(channels))
        return path

    def test_conversion_to_16_bits_or_a_lossy_format_loses_the_blocks(self):
        for name, sound in (('short.mkv', ('-c:a', 'flac', '-sample_fmt', 's16')),
                            ('lossy.mkv', ('-c:a', 'ac3', '-b:a', '640k'))):
            with self.subTest(name):
                path = self.make(name, self.carried, *sound)
                self.assertEqual(self.check(path), (detect.NOT_FOUND, None))
                self.assertFalse(worker.may_carry_auro(worker.probe(path)['streams'][0]))

    def test_silence_a_damaged_file_and_no_time_are_not_checked(self):
        silent = self.folder / 'silent.mkv'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
                  'anullsrc=r=48000:cl=stereo:d=3', '-c:a', 'flac', '-sample_fmt', 's32', silent)
        self.assertEqual(self.check(silent)[0], detect.NOT_CHECKED)
        damaged = self.folder / 'damaged.mkv'
        damaged.write_bytes(b'not a media file' * 100)
        self.assertEqual(detect.check_track(media.FFMPEG, damaged, 0, 10)[0], detect.NOT_CHECKED)
        self.assertEqual(self.check(self.make('late.mkv', self.plain, '-c:a', 'flac'),
                                    deadline=time.monotonic() - 1), (detect.NOT_CHECKED, 'the time limit was reached'))

    def test_the_app_can_ask_what_a_file_holds(self):
        path = self.make('asked.mkv', self.carried, '-c:a', 'flac')
        before = sorted(self.folder.iterdir())
        result = subprocess.run((sys.executable, '-B', str(SOURCE / 'remux_helper.py'), '--auro-detect', str(path)),
                                capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(result.stdout), [{'index': 0, 'state': 'detected'}])
        self.assertEqual(sorted(self.folder.iterdir()), before)


class StopTests(unittest.TestCase):
    """The media tool is ended when its time runs out or the job is stopped. A script that only waits stands in."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.note = self.folder / 'tool.pid'
        self.tool = self.folder / 'waiting-tool'
        self.tool.write_text(f'#!/bin/sh\necho $$ > "{self.note}"\nexec /bin/sleep 60\n')
        self.tool.chmod(0o755)

    def gone(self):
        pid = int(self.note.read_text())
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        return False

    def test_the_time_limit_ends_the_tool(self):
        started = time.monotonic()
        with self.assertRaisesRegex(detect.Incomplete, 'time limit'):
            detect.read_part(str(self.tool), self.folder / 'x.mkv', 0, 0, started + 1)
        self.assertLess(time.monotonic() - started, 10)
        self.assertTrue(self.gone())

    def test_stop_ends_the_tool(self):
        program = ('import sys, time; sys.path.insert(0, sys.argv[1]); import auro_detect, job_control\n'
                   'job_control.enable()\n'
                   'try:\n'
                   '    auro_detect.check_track(sys.argv[2], sys.argv[3], 0, 100)\n'
                   'except job_control.Cancelled:\n'
                   '    job_control.finish(); raise SystemExit(job_control.STOPPED)\n')
        child = subprocess.Popen((sys.executable, '-B', '-c', program, str(SOURCE), str(self.tool), 'x.mkv'),
                                 stdout=subprocess.DEVNULL)
        self.addCleanup(lambda: child.poll() is None and child.kill())
        deadline = time.monotonic() + 20
        while not (self.note.exists() and self.note.read_text().strip()) and time.monotonic() < deadline:
            time.sleep(0.05)
        child.send_signal(signal.SIGTERM)
        self.assertEqual(child.wait(timeout=20), 130)
        self.assertTrue(self.gone())


def audio(index, codec, **extra):
    return {'index': index, 'codec_type': 'audio', 'codec_name': codec, 'channels': 6, 'channel_layout': '5.1',
            'sample_rate': '48000', 'bits_per_raw_sample': '24', 'tags': {'language': 'eng'}, **extra}


class ProtectionTests(unittest.TestCase):
    def test_only_a_24_bit_lossless_copy_may_be_made_from_a_protected_track(self):
        source = audio(0, 'flac')
        exact = {'depth': 24, 'rate': 48000, 'channels': 6}
        self.assertIsNone(worker.auro_copy_blocker(source, 'alac', exact))
        self.assertIsNone(worker.auro_copy_blocker(source, 'flac', exact))
        for codec, change in (('aac', {}), ('ac3', {}), ('alac', {'depth': 20}), ('alac', {'rate': 44100}),
                              ('flac', {'channels': 2})):
            with self.subTest(codec=codec, change=change):
                self.assertIn('Auro-3D', worker.auro_copy_blocker(source, codec, dict(exact, **change)))

    def test_queued_aac_copies_skip_a_protected_track(self):
        movie = {'streams': [audio(0, 'flac', auro=True), audio(1, 'flac', channels=2, channel_layout='stereo')]}
        said = []
        selected = worker.queued_aac_companions(movie, {'stereo', '5.1'}, True, said.append)
        self.assertEqual(list(selected), [1])
        self.assertTrue(any('track 1. It has Auro-3D' in line for line in said))

    def test_what_the_app_found_stays_protected(self):
        movies = [{'streams': [audio(1, 'flac'), audio(2, 'flac')]}, {'streams': [audio(1, 'flac')]}]
        worker.mark_found_auro({'auroDetected': [[2, 9], []]}, movies)
        self.assertEqual([bool(t.get('auro')) for movie in movies for t in movie['streams']], [False, True, False])
        for unusable in (None, [[1]], 'x'):
            worker.mark_found_auro({'auroDetected': unusable}, movies)
        self.assertFalse(movies[0]['streams'][0].get('auro'))

    def test_an_unchecked_track_is_reported_and_never_called_clear(self):
        movie = {'streams': [audio(1, 'flac'), audio(2, 'flac', bits_per_raw_sample='16')], 'format': {}}
        said = []
        with patch.object(worker, 'examine_auro_tracks',
                          return_value={1: (detect.NOT_CHECKED, 'the time limit was reached')}):
            lines = worker.detect_auro('Clip 1', Path('x.mkv'), movie, movie['streams'], said.append)
        self.assertEqual(len(lines), 1)
        self.assertIn('track 2 was not checked for Auro-3D (the time limit was reached)', lines[0])
        self.assertFalse(movie['streams'][0].get('auro'))


@unittest.skipUnless(media.has_encoder('libx264') and shutil.which('mkvmerge'),
                     'FFmpeg with x264, and MKVToolNix, are needed')
class DetectedTrackJobTests(unittest.TestCase):
    """A detected track keeps its protection in joins and remuxes without any choice or label."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        frames = 48000 * 3
        raw = cls.folder / 'carried.raw'
        raw.write_bytes(auro.s32([auro.carrier(frames, 30), auro.dithered(frames, 31, 20)]))
        carried = ('-f', 's32le', '-ar', 48000, '-ac', 2, '-i', raw)
        cls.carried = cls.make('carried.mkv', carried, '-c:a', 'flac')
        cls.alac = cls.make('replace.mkv', carried, '-c:a:0', 'alac', '-c:a:1', 'flac', extra=('-map', '1'))
        cls.dolby = cls.make('dolby.mkv', ('-f', 'lavfi', '-i', 'sine=sample_rate=48000:duration=3'),
                             '-ac', 2, '-c:a', 'ac3', '-b:a', '192k')

    @classmethod
    def make(cls, name, source, *sound, extra=()):
        path = cls.folder / name
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
                  'testsrc2=s=160x90:r=25:d=3', *source, '-map', '0', '-map', '1', *extra, '-c:v', 'libx264',
                  '-bf', 0, '-g', 25, '-pix_fmt', 'yuv420p', *sound, '-metadata:s:a', 'language=eng', path)
        return path

    def quiet(self):
        return patch.multiple(worker, start_run_log=unittest.mock.Mock(return_value=(self.folder / 'log', None)),
                              close_run_log=unittest.mock.Mock())

    def checked(self, **extra):
        job = {'sources': [str(self.carried), str(self.dolby)], **extra}
        with self.quiet(), patch('sys.stdout', new_callable=io.StringIO) as printed:
            worker.run_join_check(job)
        line = next(line for line in printed.getvalue().splitlines() if line.startswith('MEEDYA_JOIN_CHECK='))
        return json.loads(line.split('=', 1)[1])

    def test_the_join_check_detects_and_offers_only_lossless_conversion(self):
        result = self.checked()
        self.assertEqual([option['reference'] for option in result['options']], [worker.LOSSLESS_AUDIO])
        self.assertIn('Clip 1 (carried.mkv): Auro-3D detected on track 2. It is protected.', result['information'])

    def test_the_join_refuses_a_lossy_conversion(self):
        output = self.folder / 'refused.mkv'
        job = {'sources': [str(self.carried), str(self.dolby)], 'destination': str(output), 'trims': [{}, {}],
               'convertAudioTo': 1}
        with self.quiet(), patch('sys.stdout', new_callable=io.StringIO), \
                patch.object(worker, 'report_failure') as failed, self.assertRaises(SystemExit):
            worker.run_join_job(job)
        self.assertIn('carried.mkv has Auro-3D audio', str(failed.call_args.args[1]))
        self.assertFalse(output.exists())

    def test_a_lossless_join_keeps_the_blocks(self):
        output = self.folder / 'lossless.mkv'
        job = {'sources': [str(self.carried), str(self.dolby)], 'destination': str(output), 'trims': [{}, {}],
               'convertAudioTo': worker.LOSSLESS_AUDIO}
        with self.quiet(), patch('sys.stdout', new_callable=io.StringIO):
            worker.run_join_job(job)
        self.assertEqual(detect.check_track(media.FFMPEG, output, 1, 6), (detect.DETECTED, None))

    def refused(self, source, name, **options):
        output = self.folder / name
        said = []
        with self.assertRaisesRegex(ValueError, 'Auro-3D'):
            worker.remux(source, output, said.append, **options)
        self.assertFalse(output.exists())
        self.assertTrue(any('Auro-3D detected' in line for line in said))

    def test_a_remux_makes_no_lossy_copy_from_a_detected_track(self):
        self.refused(self.carried, 'aac.mp4', aac_actions={1: 'add'})

    def test_a_remux_does_not_replace_a_detected_alac_track(self):
        self.refused(self.alac, 'replaced.mp4', alac_replacements={1: 2})


if __name__ == '__main__':
    unittest.main()
