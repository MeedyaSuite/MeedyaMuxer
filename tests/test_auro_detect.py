# Exercise Auro-3D detection and what the app does with its result.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Most Auro-3D material here is synthetic (see auro_fixtures). Detection was also tried on one real Auro-3D film (2 December 2026), read-only; that sample is not in the repository.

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
                (track('dts', profile='DTS'), False), (track('eac3'), False), (track('aac'), False),
                # #161: a profile that begins DTS-HD MA is lossless whatever follows, and disc PCM counts when 24-bit.
                (track('dts', profile='DTS-HD MA + Auro-3D', bits_per_raw_sample='24'), True),
                (track('dts', profile='DTS-HD MA + DTS:X IMAX', bits_per_raw_sample='24'), True),
                (track('pcm_bluray', bits_per_raw_sample='24'), True), (track('pcm_bluray', bits_per_raw_sample='16'), False),
                (track('pcm_dvd', bits_per_raw_sample='24'), True), (track('pcm_dvd', bits_per_raw_sample='16'), False)):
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
        # The app examines neither. The detector itself refuses to call lossy sound clear.
        for name, sound, expected in (
                ('short.mkv', ('-c:a', 'flac', '-sample_fmt', 's16'), (detect.NOT_FOUND, None)),
                ('lossy.mkv', ('-c:a', 'ac3', '-b:a', '640k'), (detect.NOT_CHECKED, 'it was decoded as lossy sound'))):
            with self.subTest(name):
                path = self.make(name, self.carried, *sound)
                self.assertEqual(self.check(path), expected)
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

    def test_24_bit_blu_ray_pcm_in_an_m2ts_is_listed_protected_and_detected(self):
        # #161: pcm_bluray is a lossless source of 24-bit sound that may hold blocks.
        path = self.folder / 'disc.m2ts'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 's32le', '-ar', 48000, '-channel_layout', '5.1',
                  '-i', self.carried, '-c:a', 'pcm_bluray', '-f', 'mpegts', '-mpegts_m2ts_mode', '1', path)
        track = worker.probe(path)['streams'][0]
        self.assertEqual(track['codec_name'], 'pcm_bluray')
        self.assertTrue(worker.is_lossless_source(track))
        self.assertTrue(worker.may_carry_auro(track), track)
        self.assertEqual(worker.auro_candidate_format(track), 'PCM 24-bit')
        self.assertEqual(self.check(path), (detect.DETECTED, None))

    def test_a_file_that_will_not_list_in_time_ends_with_an_error(self):
        # #210: a stand-in FFprobe that never finishes. The app shows "not checked" when the worker ends with an error.
        slow = self.folder / 'slow-ffprobe'
        slow.write_text('#!/bin/sh\nexec /bin/sleep 30\n')
        slow.chmod(0o755)
        started = time.monotonic()
        with patch.object(worker, 'AURO_LIST_SECONDS', 1), patch.object(worker, 'tool', return_value=str(slow)):
            with self.assertRaisesRegex(RuntimeError, 'could not be listed within 1 seconds'):
                worker.auro_detection_list(self.folder / 'whatever.mkv')
        self.assertLess(time.monotonic() - started, 10)

    def test_the_track_list_and_the_inspection_also_end_when_a_file_will_not_list_in_time(self):  # #218 item 11
        slow = self.folder / 'slow-ffprobe-2'
        slow.write_text('#!/bin/sh\nexec /bin/sleep 30\n')
        slow.chmod(0o755)
        for option in ('--auro-tracks', '--inspect', '--queue-inspect'):
            started = time.monotonic()
            with self.subTest(option=option), patch.object(worker, 'AURO_LIST_SECONDS', 1), \
                    patch.object(worker, 'tool', return_value=str(slow)), \
                    patch.object(sys, 'argv', ['remux_helper.py', option, str(self.folder / 'whatever.mkv')]):
                with self.assertRaisesRegex(RuntimeError, 'could not be listed within 1 seconds'):
                    worker.dispatch()
            self.assertLess(time.monotonic() - started, 10)

    def test_lossless_sound_in_an_mp4_with_chapters_is_checked_and_a_dangling_chapter_link_does_not_spoil_it(self):
        chapters = self.folder / 'chapters.txt'
        chapters.write_text(';FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=4000\ntitle=One\n')
        for name, raw, expected in (('carried', self.carried, detect.DETECTED), ('plain', self.plain, detect.NOT_FOUND)):
            path = self.folder / f'{name}-chapters.m4a'
            media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 's32le', '-ar', 48000, '-channel_layout', '5.1',
                      '-i', raw, '-i', chapters, '-map_metadata', '1', '-map_chapters', '1', '-c:a', 'alac', path)
            self.assertEqual(self.check(path), (expected, None), name)
            # The same file with its chapter link pointing at a track that is not there.
            data = bytearray(path.read_bytes())
            at = data.find(b'chap')
            if at > 0:
                data[at + 4:at + 8] = (99).to_bytes(4, 'big')
                broken = self.folder / f'{name}-dangling.m4a'
                broken.write_bytes(bytes(data))
                self.assertEqual(self.check(broken), (expected, None), name + ' with a dangling link')

    def test_the_app_can_ask_what_a_file_holds(self):
        path = self.make('asked.mkv', self.carried, '-c:a', 'flac')
        before = sorted(self.folder.iterdir())
        result = subprocess.run((sys.executable, '-B', str(SOURCE / 'remux_helper.py'), '--auro-detect', str(path)),
                                capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(result.stdout), [{'index': 0, 'state': 'detected'}])
        self.assertEqual(sorted(self.folder.iterdir()), before)


def frame(fmt, samples=512):
    return (f'[Parsed_ashowinfo_0 @ 0x1] [info] n:0 pts:0 pts_time:0 fmt:{fmt} channels:6 chlayout:5.1 rate:48000 '
            f'nb_samples:{samples} checksum:0\n')


class DecodeLogTests(unittest.TestCase):
    """Reading FFmpeg's log. DTS-HD MA cannot be made here, so its fallback is shown with invented log lines."""

    def test_an_error_leaves_the_part_unchecked_whatever_was_decoded(self):
        for line in ('[truehd @ 0x1] [error] Substream 1 parity check failed.\n',
                     '[aist#0:1/alac @ 0x1] [dec:alac @ 0x2] [error] Error submitting packet to decoder: x\n',
                     '[in#0/matroska,webm @ 0x1] [error] File ended prematurely\n', '[fatal] stopped\n'):
            with self.subTest(line):
                self.assertIn('errors', detect._decode_problem([frame('s32'), line]))

    def test_the_message_ffmpeg_gives_of_healthy_truehd_is_ignored(self):
        line = '[in#0/matroska,webm @ 0x1] [error] File is broken, keyframes not correctly marked!\n'
        self.assertIsNone(detect._decode_problem([line, frame('s32')]))

    def test_a_dangling_chapter_reference_is_ignored(self):
        # #216: FFmpeg's message about an MP4 chapter track that is not there says nothing about the sound.
        log = [frame('s32'), '[in#0 @ 0x1] [error] Referenced QT chapter track not found']
        self.assertIsNone(detect._decode_problem(log))
        self.assertEqual(detect._decode_problem([frame('s32'), '[x @ 0x1] [error] Invalid data']),
                         'FFmpeg reported errors while decoding it')

    def test_lossy_sound_in_place_of_lossless_is_not_accepted(self):
        for fmt in ('s16', 's16p', 's32', 's32p'):
            self.assertIsNone(detect._decode_problem([frame(fmt)]))
        # The lossy core throughout, the core part way through, and more than a moment of it at the start.
        for log in ([frame('fltp')] * 3, [frame('s32p'), frame('fltp'), frame('s32p')],
                    [frame('fltp')] * 60 + [frame('s32p')]):
            self.assertIn('lossy', detect._decode_problem(log))
        # A decoder getting into step after a seek.
        self.assertIsNone(detect._decode_problem([frame('fltp')] * 3 + [frame('s32p')]))


@unittest.skipUnless(media.FFMPEG, 'FFmpeg is needed')
class DamagedAndShortTrackTests(unittest.TestCase):
    """A track that cannot be read properly is not checked, and a healthy one is not reported as damaged."""

    LOSSLESS = {'truehd': ('-c:a', 'truehd', '-strict', '-2'), 'flac': ('-c:a', 'flac', '-sample_fmt', 's32'),
                'alac': ('-c:a', 'alac', '-sample_fmt', 's32p'), 'pcm': ('-c:a', 'pcm_s24le')}

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)

    def make(self, name, kind, seconds=72, sound=None, late=None):
        """A file whose picture lasts the whole time and whose sound lasts as long as asked."""
        path = self.folder / name
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
                  f'color=s=64x36:r=25:d={seconds}', *(('-itsoffset', late) if late else ()), '-f', 'lavfi', '-i',
                  f'anoisesrc=r=48000:d={sound or seconds}:a=0.1,aformat=cl=5.1', '-map', '0', '-map', '1',
                  '-c:v', 'mpeg4', *self.LOSSLESS[kind], path)
        return path

    def check(self, path, index=1):
        movie = worker.probe(path)
        return detect.check_track(media.FFMPEG, path, index, float(movie['format'].get('duration') or 0))

    def test_healthy_files_are_checked(self):
        for name, kind in (('a.mkv', 'truehd'), ('b.mkv', 'flac'), ('c.mp4', 'alac'), ('d.mov', 'alac'),
                           ('e.mkv', 'pcm'), ('f.mov', 'pcm'), ('g.mp4', 'flac')):
            with self.subTest(name):
                self.assertEqual(self.check(self.make(name, kind, 72.34)), (detect.NOT_FOUND, None))

    def test_tracks_that_start_late_or_end_early_are_checked(self):
        for name, kind, extra in (('early.mkv', 'flac', {'sound': 22.2}), ('early.mp4', 'alac', {'sound': 22.2}),
                                  ('early-t.mkv', 'truehd', {'sound': 22.2}),
                                  ('late.mkv', 'flac', {'sound': 30.7, 'late': 7.3}),
                                  ('late.mov', 'alac', {'sound': 30.7, 'late': 7.3}),
                                  ('tiny.mkv', 'flac', {'sound': 0.8})):
            with self.subTest(name):
                self.assertEqual(self.check(self.make(name, kind, **extra)), (detect.NOT_FOUND, None))

    def test_a_trimmed_copy_is_checked(self):
        for name, kind in (('whole.mkv', 'truehd'), ('whole.mp4', 'alac'), ('whole-f.mkv', 'flac')):
            source = self.make(name, kind)
            cut = source.with_name('cut-' + name)
            media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-ss', 7.77, '-i', source, '-t', 33.3, '-map', 0,
                      '-c', 'copy', cut)
            with self.subTest(name):
                self.assertEqual(self.check(cut), (detect.NOT_FOUND, None))

    def damaged(self, source, name, change):
        data = bytearray(source.read_bytes())
        data = change(data) or data
        path = self.folder / name
        path.write_bytes(data)
        return path

    def test_damaged_and_cut_off_files_are_not_checked(self):
        def often(data):
            noise = random.Random(1)
            for place in range(65536, len(data) - 65536, 4096):
                data[place:place + 32] = noise.randbytes(32)

        def hole(data):
            middle = len(data) // 2
            data[middle:middle + 200000] = bytes(200000)

        def cut(data):
            return data[:len(data) * 55 // 100]

        for name, kind in (('h.mkv', 'truehd'), ('i.mkv', 'flac'), ('j.mp4', 'alac'), ('k.mkv', 'pcm')):
            source = self.make(name, kind)
            for label, change in (('often', often), ('hole', hole), ('cut', cut)):
                with self.subTest(name=name, damage=label):
                    # A cut MP4 may have lost its index, so the length is given here and not read from the file.
                    damaged = self.damaged(source, f'{label}-{name}', change)
                    state, reason = detect.check_track(media.FFMPEG, damaged, 1, 72)
                    self.assertEqual(state, detect.NOT_CHECKED, reason)

    def test_sound_missing_without_a_message_is_noticed(self):
        # FFmpeg reports nothing here: the part is made short after the decode, as a silent failure would.
        path = self.make('l.mkv', 'flac')
        real = detect.read_part

        def shortened(*arguments):
            samples, channels, rate, problem = real(*arguments)
            return samples[:len(samples) // 2], channels, rate, problem

        with patch.object(detect, 'read_part', shortened):
            self.assertEqual(self.check(path),
                             (detect.NOT_CHECKED, 'less sound was decoded than the file holds there'))
        with patch.object(detect, 'read_part', lambda *a: (b'', 6, 48000, None)):
            self.assertEqual(self.check(path)[0], detect.NOT_CHECKED)

    def test_the_lossy_core_of_dts_is_not_lossless_sound(self):
        path = self.folder / 'core.dts'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
                  'anoisesrc=r=48000:d=8:a=0.1,aformat=cl=5.1', '-c:a', 'dca', '-strict', '-2', path)
        self.assertEqual(self.check(path, 0), (detect.NOT_CHECKED, 'it was decoded as lossy sound'))

    def test_blocks_found_in_a_damaged_file_still_count(self):
        raw = self.folder / 'carried.raw'
        raw.write_bytes(auro.s32([auro.carrier(48000 * 20, 40), auro.dithered(48000 * 20, 41, 20)]))
        source = self.folder / 'carried.mkv'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 's32le', '-ar', 48000, '-ac', 2, '-i', raw,
                  '-c:a', 'flac', source)
        path = self.damaged(source, 'carried-cut.mkv', lambda data: data[:len(data) * 6 // 10])
        self.assertEqual(self.check(path, 0), (detect.DETECTED, None))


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

    def test_an_unchecked_track_is_protected_unless_the_setting_is_off(self):
        source = audio(2, 'flac', auro='unchecked')
        exact = {'depth': 24, 'rate': 48000, 'channels': 6}
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop('MEEDYA_PROTECT_UNCHECKED_AURO', None)
            self.assertIsNone(worker.auro_copy_blocker(source, 'alac', exact))
            why = worker.auro_copy_blocker(source, 'aac', exact)
            for words in ('Track 3 could not be checked', 'Keep the original track', worker.AURO_SETTING):
                self.assertIn(words, why)
            pcm = {'codec_name': 'pcm_s24le', 'channels': 6, 'sample_rate': '48000'}
            self.assertIsNone(worker.auro_blocker(Path('a.mkv'), source, pcm))
            for change in ({'codec_name': 'pcm_s16le'}, {'codec_name': 'ac3'}, {'channels': 2}):
                why = worker.auro_blocker(Path('a.mkv'), source, dict(pcm, **change))
                for words in ('a.mkv: track 3 could not be checked', 'Convert to PCM', worker.AURO_SETTING):
                    self.assertIn(words, why)
            said = []
            self.assertEqual(list(worker.queued_aac_companions({'streams': [dict(source)]}, {'5.1'}, True,
                                                                said.append)), [])
            self.assertIn(worker.AURO_SETTING, said[0])
        with patch.dict(os.environ, {'MEEDYA_PROTECT_UNCHECKED_AURO': '0'}):
            self.assertEqual(list(worker.queued_aac_companions({'streams': [dict(source)]}, {'5.1'}, True,
                                                                lambda line: None)), [0 + source['index']])
            self.assertIsNone(worker.auro_blocker(Path('a.mkv'), source, {'codec_name': 'ac3'}))
            self.assertFalse(worker.holds_auro(source))
            # Detected, named and chosen tracks do not depend on the setting.
            self.assertTrue(worker.holds_auro(audio(0, 'flac', auro=True)))

    def examined(self, state, shown=(), **tracks):
        movie = {'streams': [audio(1, 'flac')], 'format': {}}
        worker.note_shown_auro(Path('x.mkv'), *shown)
        self.addCleanup(worker._auro_shown.clear)
        with patch.object(worker, 'examine_auro_tracks',
                          return_value={1: (state, 'the time limit was reached' if state == detect.NOT_CHECKED
                                            else None)}):
            lines = worker.detect_auro('Clip 1', Path('x.mkv'), movie, movie['streams'], lambda line: None)
        return movie['streams'][0].get('auro'), lines

    def test_the_more_protective_of_the_list_and_the_job_counts(self):
        self.assertEqual(self.examined(detect.NOT_FOUND), (None, []))
        self.assertIs(self.examined(detect.NOT_FOUND, ([1],))[0], True)
        self.assertIs(self.examined(detect.NOT_CHECKED, ([1],))[0], True)
        for shown in (([], [1]), ([], [], True)):
            mark, lines = self.examined(detect.NOT_FOUND, shown)
            self.assertEqual(mark, 'unchecked')
            self.assertIn('track 2 was not checked', lines[0])
            self.assertIs(self.examined(detect.DETECTED, shown)[0], True)

    def test_a_track_not_checked_once_stays_so_for_the_run(self):
        movie = {'streams': [audio(0, 'flac')], 'format': {}}
        with tempfile.NamedTemporaryFile() as file, patch.dict(worker._auro_results, clear=True), \
                patch.object(worker, 'tool', return_value='ffmpeg'), patch.object(
                    detect, 'check_track', side_effect=[(detect.NOT_CHECKED, 'x'), (detect.NOT_FOUND, None)]):
            for _ in range(2):
                self.assertEqual(worker.examine_auro_tracks(Path(file.name), movie, movie['streams'])[0][0],
                                 detect.NOT_CHECKED)

    def test_a_join_keeps_what_the_list_showed(self):
        movies = [{'streams': [audio(1, 'flac'), audio(2, 'flac'), audio(3, 'flac', bits_per_raw_sample='16')]},
                  {'streams': [audio(1, 'flac')]}]
        worker.mark_found_auro({'auroDetected': [[1], []], 'auroUnchecked': [[1, 2, 3], []],
                                'auroUnexamined': [False, True]}, movies)
        self.assertEqual([t.get('auro') for movie in movies for t in movie['streams']],
                         [True, 'unchecked', None, 'unchecked'])
        self.assertEqual(worker.auro_marked(movies, True), [[1], []])
        self.assertEqual(worker.auro_marked(movies, 'unchecked'), [[2], [1]])

    def test_a_new_name_keeps_the_marker(self):
        named = audio(0, 'flac', tags={'language': 'eng', 'title': 'Auro 11.1'})
        self.assertTrue(worker.auto_track_title(named, named, None).endswith(' · Auro-3D'))
        self.assertTrue(worker.auto_track_title(named, named, 'alac').endswith(' · Auro-3D'))
        renamed = dict(named, tags={'language': 'eng', 'title': worker.auto_track_title(named, named, None)})
        self.assertEqual(worker.auto_track_title(renamed, renamed, None).count('Auro'), 1)
        # A lossy copy, which only a 16-bit track allows, does not carry the sound.
        shallow = dict(named, bits_per_raw_sample='16')
        self.assertNotIn('Auro', worker.auto_track_title(shallow, dict(shallow, codec_name='aac'), 'aac'))
        self.assertNotIn('Auro', worker.auto_track_title(audio(0, 'flac'), audio(0, 'flac'), None))

    def test_pairing_keeps_the_marker_without_protecting_other_clips_sound(self):
        video = {'index': 0, 'codec_type': 'video', 'codec_name': 'h264', 'disposition': {}}
        movies = [{'streams': [video, audio(1, 'ac3', tags={'language': 'eng', 'title': 'Main'})]},
                  {'streams': [video, audio(1, 'flac', tags={'language': 'eng', 'title': 'Auro-3D 9.1'})]}]
        for source, movie in zip((Path('a.mkv'), Path('b.mkv')), movies):
            worker.mark_auro_tracks(source, movie, [])
        rows = [{'type': 'audio', 'template': (0, 1), 'cells': [1, 1]}]
        first, second = (worker.planned_clip(movies, rows, number)['streams'][1] for number in (0, 1))
        self.assertEqual([first['tags']['title'], second['tags']['title']], ['Main · Auro-3D'] * 2)
        self.assertEqual([worker.auro_protection(first), worker.auro_protection(second)], [None, 'auro'])
        self.assertEqual((second['auro_number'], second['index']), (2, 1))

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
        self.assertEqual(movie['streams'][0].get('auro'), 'unchecked')
        self.assertFalse(movie['streams'][1].get('auro'))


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
        raw = cls.folder / 'plain.raw'
        raw.write_bytes(auro.s32([auro.noise(frames, 32, 1 << 20), auro.dithered(frames, 33, 20)]))
        ordinary = ('-f', 's32le', '-ar', 48000, '-ac', 2, '-i', raw)
        cls.plain = cls.make('plain.mkv', ordinary, '-c:a', 'flac', '-metadata:s:a:0', 'title=Main')
        cls.named = cls.make('named.mkv', ordinary, '-c:a', 'flac', '-metadata:s:a:0', 'title=Auro-3D 9.1')
        cls.ordinary_alac = cls.make('ordinary-alac.mkv', ordinary, '-c:a:0', 'alac', '-c:a:1', 'flac',
                                     extra=('-map', '1'))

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

    def unchecked_job(self, name, protect, **extra):
        output = self.folder / name
        job = {'sources': [str(self.plain), str(self.dolby)], 'destination': str(output), 'trims': [{}, {}],
               'convertAudioTo': 1, **extra}
        setting = {'MEEDYA_PROTECT_UNCHECKED_AURO': '1' if protect else '0'}
        with self.quiet(), patch.dict(os.environ, setting), patch('sys.stdout', new_callable=io.StringIO), \
                patch.object(worker, 'report_failure') as failed:
            try:
                worker.run_join_job(job)
            except SystemExit:
                return output, str(failed.call_args.args[1])
        return output, None

    def test_a_join_protects_a_track_the_list_showed_as_not_checked(self):
        # The job's own check reads the track and finds nothing. What the list showed still counts.
        output, why = self.unchecked_job('unchecked.mkv', True, auroUnchecked=[[1], []])
        for words in ('plain.mkv: track 2 could not be checked', worker.AURO_SETTING, 'Convert to PCM'):
            self.assertIn(words, why)
        self.assertFalse(output.exists())
        output, why = self.unchecked_job('allowed.mkv', False, auroUnchecked=[[1], []])
        self.assertIsNone(why)
        self.assertTrue(output.exists())

    def test_the_join_check_offers_only_lossless_conversion_for_an_unchecked_track(self):
        job = {'sources': [str(self.plain), str(self.dolby)]}
        not_checked = {1: (detect.NOT_CHECKED, 'the time limit was reached')}
        for protect, expected in (('1', [worker.LOSSLESS_AUDIO]), ('0', None)):
            with self.subTest(protect), self.quiet(), patch.dict(os.environ,
                                                                 {'MEEDYA_PROTECT_UNCHECKED_AURO': protect}), \
                    patch.object(worker, 'examine_auro_tracks', return_value=not_checked), \
                    patch('sys.stdout', new_callable=io.StringIO) as printed:
                worker.run_join_check(job)
                line = next(line for line in printed.getvalue().splitlines() if line.startswith('MEEDYA_JOIN_CHECK='))
                result = json.loads(line.split('=', 1)[1])
                offered = [option['reference'] for option in result['options']]
                self.assertEqual(result['auroUnchecked'], [[1], []])
                self.assertTrue(any(worker.AURO_SETTING in text for text in result['information']))
                if expected:
                    self.assertEqual(offered, expected)
                else:
                    self.assertIn(1, offered)

    def test_pairing_by_hand_writes_the_marker_into_the_joined_file(self):
        layout = [{'type': 'audio', 'template': [0, 1], 'cells': [1, 1]}]
        output = self.folder / 'paired.mkv'
        job = {'sources': [str(self.plain), str(self.named)], 'destination': str(output), 'trims': [{}, {}],
               'layout': layout, 'convertAudioTo': worker.LOSSLESS_AUDIO}
        with self.quiet(), patch('sys.stdout', new_callable=io.StringIO):
            worker.run_join_job(job)
        self.assertEqual(worker.probe(output)['streams'][1]['tags']['title'], 'Main · Auro-3D')

    def test_a_queued_job_skips_copies_from_a_track_the_list_showed_as_not_checked(self):
        for protect, expected in (('1', ['h264', 'flac']), ('0', ['h264', 'flac', 'aac'])):
            output = self.folder / f'queued-{protect}.mkv'
            job = {'source': str(self.plain), 'destination': str(output), 'subtitles': False, 'aac': True,
                   'audio_changes': True, 'titles': [], 'auro_unchecked': [1]}
            with self.subTest(protect), self.quiet(), patch.dict(os.environ,
                                                                 {'MEEDYA_PROTECT_UNCHECKED_AURO': protect}), \
                    patch('sys.stdout', new_callable=io.StringIO) as printed, \
                    patch.object(worker, 'check_dependencies', return_value=True):
                self.addCleanup(worker._auro_shown.clear)
                worker.run_native_job(job, batch=True)
                self.assertEqual([t['codec_name'] for t in worker.probe(output)['streams']], expected)
                self.assertIs('Skipping AAC for track 2' in printed.getvalue(), protect == '1')

    def test_a_remux_does_not_replace_an_unchecked_alac_track(self):
        worker.note_shown_auro(self.ordinary_alac, [], [1])
        self.addCleanup(worker._auro_shown.clear)
        output = self.folder / 'kept.mp4'
        why = 'Track 2 could not be checked.*cannot be replaced.*Choose not.*turn off'
        with patch.dict(os.environ, {'MEEDYA_PROTECT_UNCHECKED_AURO': '1'}), self.assertRaisesRegex(ValueError, why):
            worker.remux(self.ordinary_alac, output, lambda line: None, alac_replacements={1: 2})
        self.assertFalse(output.exists())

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
