# Exercise clip trimming, audio matching and the other Joining rules.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Regression tests for clip sections and audio matching in Joining.

Most need no media tools. The join tests at the end use small generated clips and are skipped without
FFmpeg with x265 and MKVToolNix.
"""
from array import array
import contextlib
from collections import Counter
from fractions import Fraction
import io
import json
import math
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import apple_check
import media_fixtures as media
import remux_helper as worker


def packet(pts, duration='0.04', key=False):
    return {'pts': Fraction(pts), 'duration': Fraction(duration), 'key': key, 'hash': str(pts)}


class SpatialAudioGuardTests(unittest.TestCase):
    def test_apac_is_never_rewritten(self):
        movie = {'streams': [{'index': 0, 'codec_type': 'video'},
                             {'index': 1, 'codec_type': 'audio', 'codec_tag_string': 'apac'}]}
        for extension in ('.mkv', '.mp4', '.mov'):
            with self.assertRaisesRegex(RuntimeError, 'Track 2 is Apple spatial audio'):
                worker.check_mux_compatibility(movie, extension)


class QuickTimeBoxTests(unittest.TestCase):
    def test_zero_terminator_after_boxes_is_accepted(self):
        data = worker.library.box(b'colr', b'abcd')
        self.assertEqual(list(worker.library.atoms(data + bytes(4))), [(b'colr', b'abcd')])
        with self.assertRaises(Exception):
            list(worker.library.atoms(data + b'xyz1'))


class PublishTests(unittest.TestCase):
    def test_publishes_without_hard_links_and_never_overwrites(self):
        import errno, os, tempfile
        refuse = OSError(errno.ENOTSUP, 'no hard links')
        with tempfile.TemporaryDirectory() as folder:
            staged, destination = Path(folder, 'staged'), Path(folder, 'final')
            staged.write_bytes(b'new')
            with patch.object(worker.library.os, 'link', side_effect=refuse):
                worker.library.publish_file(staged, destination)
                self.assertEqual(destination.read_bytes(), b'new')
                staged.write_bytes(b'other')
                with self.assertRaises(FileExistsError):
                    worker.library.publish_file(staged, destination)
                self.assertEqual((destination.read_bytes(), staged.read_bytes()), (b'new', b'other'))
                backup = Path(folder, 'backup')
                worker.library.keep_copy(destination, backup)
                self.assertEqual((backup.read_bytes(), destination.read_bytes()), (b'new', b'new'))


class RepeatedClipTests(unittest.TestCase):
    def test_space_follows_the_chosen_section(self):
        class File:
            def stat(self):
                return type('S', (), {'st_size': 1000})

        movie = {'format': {'duration': '1000'}, 'streams': []}
        self.assertEqual(worker.section_bytes(File(), movie, (None, None)), 1000)
        # The kept share, two seconds for where the end falls, and a tenth for a busy stretch.
        self.assertEqual(worker.section_bytes(File(), movie, (Fraction(100), Fraction(180))), 90)
        self.assertEqual(worker.section_bytes(File(), movie, (None, Fraction(2000))), 1000)

    def test_a_file_may_repeat_but_not_in_a_row(self):
        worker.check_clip_order([Path('a'), Path('b'), Path('a')])
        with self.assertRaisesRegex(ValueError, 'Clips 2 and 3'):
            worker.check_clip_order([Path('b'), Path('a'), Path('a')])


def video():
    """An open-GOP layout in decode order: each later keyframe is followed by an earlier picture."""
    order = ((0, True), (2, False), (1, False), (4, True), (3, False), (6, False), (5, False),
             (8, True), (7, False), (9, False))
    return [packet(Fraction(frame, 25), key=key) for frame, key in order]


def setup(bit_rate, matrix=0x10):
    """A minimal MPEG-2 sequence header and sequence extension."""
    header = (720 << 52 | 576 << 40 | 2 << 36 | 3 << 32 | bit_rate << 14 | 1 << 13 | 112 << 3 | 1).to_bytes(8, 'big')
    return b'\x00\x00\x01\xb3' + header + bytes([matrix]) * 4 + b'\x00\x00\x01\xb5\x14\x82\x00\x01\x00\x00'


def audio(codec, layout='stereo', channels=2, **extra):
    return {'index': 1, 'codec_type': 'audio', 'codec_name': codec, 'channels': channels,
            'channel_layout': layout, 'sample_rate': '48000', 'disposition': {},
            'tags': {'language': 'eng'}, **extra}


def clip(sound, **picture):
    return {'streams': [{'index': 0, 'codec_type': 'video', 'codec_name': 'mpeg2video', 'width': 720,
                         'disposition': {}, **picture}, sound]}


class AuroChoiceTests(unittest.TestCase):
    """Auro-3D is chosen for each audio track (D-052)."""

    def movie(self, *sounds):
        return {'streams': [{'index': 0, 'codec_type': 'video', 'codec_name': 'mpeg2video', 'disposition': {}},
                            *(dict(sound, index=number) for number, sound in enumerate(sounds, 1))]}

    def marked(self, chosen, *movies):
        names = [Path(f'{number}.mkv') for number in range(len(movies))]
        with patch('sys.stdout', new_callable=io.StringIO):
            worker.mark_auro_clips({} if chosen is None else {'auro': chosen}, names, list(movies))
        return [[track['index'] for track in movie['streams'] if track.get('auro')] for movie in movies]

    def test_only_the_named_tracks_are_protected(self):
        movies = [self.movie(audio('flac'), audio('flac'), audio('truehd')), self.movie(audio('flac'))]
        self.assertEqual(self.marked([[2], []], *movies), [[2], []])

    def test_tracks_named_as_auro_are_protected_without_a_choice(self):
        titled = audio('flac', tags={'language': 'eng', 'title': 'Auro-3D 11.1'})
        for chosen in (None, [[]], [False]):
            with self.subTest(chosen):
                self.assertEqual(self.marked(chosen, self.movie(audio('flac'), dict(titled))), [[2]])

    def test_the_older_yes_or_no_still_protects_what_it_did(self):
        movies = [self.movie(audio('flac'), audio('ac3', '5.1', 6), audio('aac', 'mono', 1)),
                  self.movie(audio('flac'))]
        self.assertEqual(self.marked([True, False], *movies), [[1, 2], []])

    def test_an_unclear_choice_stops_the_job(self):
        cases = {'no such track': [[5]], 'the video track': [[0]], 'a yes among numbers': [[True]],
                 'text': [['1']], 'nothing': [None], 'one clip too many': [[], []], 'not a list': True}
        for name, chosen in cases.items():
            with self.subTest(name), self.assertRaisesRegex(ValueError, 'Auro-3D choice'):
                self.marked(chosen, self.movie(audio('flac')))

    def test_a_protected_track_stays_protected_under_another_title(self):
        # Pairing gives a track the output track's title, which must not remove the protection its own name gave.
        movies = [self.movie(audio('flac', tags={'language': 'eng', 'title': 'Main'})),
                  self.movie(audio('flac', tags={'language': 'eng', 'title': 'Auro-3D 9.1'}))]
        self.marked(None, *movies)
        rows = [{'type': 'audio', 'template': (0, 1), 'cells': [1, 1]}]
        self.assertEqual([bool(worker.planned_clip(movies, rows, number)['streams'][1].get('auro'))
                          for number in (0, 1)], [False, True])

    def test_lists_lossless_tracks_and_those_named_as_auro(self):
        movie = self.movie(
            audio('truehd'), audio('dts', '5.1', 6, profile='DTS-HD MA'), audio('dts', profile='DTS'),
            audio('flac'), audio('alac'), audio('pcm_s24le'), audio('pcm_s16le'),
            audio('pcm_bluray', bits_per_raw_sample='24'), audio('aac'),
            audio('ac3', tags={'language': 'eng', 'title': 'Auro-3D downmix'}))
        listed = worker.auro_track_list(movie)
        self.assertEqual([(entry['index'], entry['selectable'], entry['named']) for entry in listed],
                         [(1, True, False), (2, True, False), (4, True, False), (5, True, False), (6, True, False),
                          (8, True, False), (10, False, True)])
        self.assertEqual(listed[1]['label'], 'Track 3 · eng · DTS-HD MA 5.1')


@unittest.skipUnless(media.has_encoder('libx264') and shutil.which('mkvmerge'),
                     'FFmpeg with x264, and MKVToolNix, are needed')
class AuroTrackJoinTests(unittest.TestCase):
    """A chosen track stays protected through listing, cutting, pairing, staging and conversion."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.lossless = cls.make('lossless.mkv', ('-c:a', 'flac', '-sample_fmt', 's32'))
        cls.dolby = cls.make('dolby.mkv', ('-c:a', 'ac3', '-b:a', '192k'))

    @classmethod
    def make(cls, name, sound):
        path = cls.folder / name
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y',
                  '-f', 'lavfi', '-i', 'testsrc2=s=160x90:r=25:d=3',
                  '-f', 'lavfi', '-i', 'sine=frequency=300:sample_rate=48000:duration=3',
                  '-f', 'lavfi', '-i', 'sine=frequency=500:sample_rate=48000:duration=3',
                  '-map', '0', '-map', '1', '-map', '2', '-c:v', 'libx264', '-bf', 0, '-g', 25, '-pix_fmt', 'yuv420p',
                  *sound, '-ac', 2, '-metadata:s:a:0', 'language=eng', '-metadata:s:a:1', 'language=fre', path)
        return path

    def protected(self, movie):
        return [position for position, track in enumerate(movie['streams']) if track.get('auro')]

    def test_the_mark_follows_the_track_through_every_new_file(self):
        movie = worker.join_probe(self.lossless)
        scratch = self.folder / 'steps'
        scratch.mkdir()
        with patch('sys.stdout', new_callable=io.StringIO):
            worker.mark_auro_clips({'auro': [[2]]}, [self.lossless], [movie])
            staged, movie = worker.trim_join_clip(self.lossless, movie, Fraction(1), None, scratch / 'cut')
            self.assertEqual(self.protected(movie), [2])
            # The pairing puts the French track first.
            rows = [{'type': 'audio', 'template': (0, index), 'cells': [index]} for index in (2, 1)]
            staged, movie = worker.arrange_join_clip(0, [self.lossless], [staged], [movie], rows, scratch / 'tracks')
            self.assertEqual(self.protected(movie), [1])
            target = dict(movie['streams'][2], codec_name='pcm_s24le', profile=None, extradata_hash=None,
                          bits_per_raw_sample=None, bit_rate=None)
            conversions = [(movie['streams'][2], target)]
            staged, movie = worker.convert_join_audio(staged, movie, conversions, staged, scratch / 'audio')
            self.assertEqual(self.protected(movie), [1])
            parts, movies = worker.stage_for_append([self.lossless], [staged], [movie], scratch)
        self.assertEqual(self.protected(movies[0]), [1])

    def join(self, name, auro):
        output = self.folder / name
        job = {'sources': [str(self.lossless), str(self.dolby)], 'destination': str(output), 'auro': auro,
               'trims': [{'start': '1'}, {}], 'convertAudioTo': 1}
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO), \
                patch.object(worker, 'report_failure') as failed:
            try:
                worker.run_join_job(job)
            except SystemExit:
                return output, str(failed.call_args.args[1])
        return output, None

    def test_a_chosen_track_is_refused_a_lossy_conversion(self):
        output, why = self.join('chosen.mkv', [[2], []])
        self.assertIn('lossless.mkv has Auro-3D audio', why)
        self.assertFalse(output.exists())

    def test_tracks_not_chosen_convert_as_before(self):
        output, why = self.join('free.mkv', [[], []])
        self.assertIsNone(why)
        self.assertEqual([track['codec_name'] for track in worker.join_probe(output)['streams']],
                         ['h264', 'ac3', 'ac3'])

    def test_the_join_check_offers_only_lossless_conversion_for_a_chosen_track(self):
        def offered(auro):
            job = {'sources': [str(self.lossless), str(self.dolby)], 'auro': auro}
            with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                    patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO) as printed:
                worker.run_join_check(job)
            line = next(line for line in printed.getvalue().splitlines() if line.startswith('MEEDYA_JOIN_CHECK='))
            return [option['reference'] for option in json.loads(line.split('=', 1)[1])['options']]

        self.assertIn(1, offered([[], []]))
        self.assertEqual(offered([[1], []]), [worker.LOSSLESS_AUDIO])

    def test_the_app_can_ask_for_a_clips_tracks(self):
        script = Path(worker.__file__)
        result = subprocess.run((sys.executable, '-B', str(script), '--auro-tracks', str(self.lossless)),
                                capture_output=True, text=True, check=True)
        self.assertEqual([(entry['index'], entry['selectable']) for entry in json.loads(result.stdout)],
                         [(1, True), (2, True)])


class TimeTests(unittest.TestCase):
    def test_accepts_seconds_and_clock_forms(self):
        self.assertEqual(worker.parse_clip_time('90.5'), Fraction('90.5'))
        self.assertEqual(worker.parse_clip_time('1:30.5'), Fraction('90.5'))
        self.assertEqual(worker.parse_clip_time('1:00:01'), 3601)
        self.assertIsNone(worker.parse_clip_time('  '))

    def test_rejects_unreadable_times(self):
        for text in ('abc', '-5', '1:75', '1::2', '1e3'):
            with self.assertRaises(ValueError, msg=text):
                worker.parse_clip_time(text)

    def test_job_times_must_match_clip_list(self):
        with self.assertRaises(ValueError):
            worker.join_job_trims({'trims': [{}]}, 2)
        self.assertEqual(worker.join_job_trims({}, 2), [(None, None)] * 2)


class TrimTests(unittest.TestCase):
    def packets(self):
        return {0: video(), 1: [packet(Fraction(i, 50), '0.02') for i in range(20)]}

    def test_blank_times_keep_everything(self):
        kept, start, end = worker.plan_clip_trim(self.packets(), 0, None, None)
        self.assertEqual((kept[0], kept[1]), (list(range(10)), list(range(20))))
        self.assertEqual((start, end), (0, Fraction(2, 5)))

    def test_cuts_move_outwards_and_drop_orphaned_pictures(self):
        kept, start, end = worker.plan_clip_trim(self.packets(), 0, Fraction('0.2'), Fraction('0.25'))
        # Keyframe at frame 4. Frame 3 follows it in decode order but needs removed frames.
        self.assertEqual(kept[0], [3, 5, 6])
        self.assertEqual((start, end), (Fraction(4, 25), Fraction(7, 25)))
        self.assertEqual(kept[1], list(range(8, 14)))

    def test_rejects_empty_or_outside_ranges(self):
        for start, end in ((Fraction(1), None), (Fraction('0.2'), Fraction('0.1'))):
            with self.assertRaises(ValueError):
                worker.plan_clip_trim(self.packets(), 0, start, end)

    def test_end_cut_still_contains_the_requested_pictures(self):
        # Frame 7 is stored after the keyframe at frame 8, so stopping there would lose it.
        kept, _, end = worker.plan_clip_trim(self.packets(), 0, None, Fraction('0.3'))
        self.assertGreaterEqual(end, Fraction('0.3'))
        self.assertIn(8, kept[0])

    def test_end_is_exact_without_reordered_pictures(self):
        pictures = [packet(Fraction(n, 25), key=n % 5 == 0) for n in range(15)]
        kept, start, end = worker.plan_clip_trim({0: pictures}, 0, Fraction(5, 25), Fraction(8, 25))
        self.assertEqual((kept[0], start, end), ([5, 6, 7], Fraction(5, 25), Fraction(8, 25)))

    def test_refuses_to_cut_through_a_subtitle(self):
        packets = dict(self.packets(), **{})
        packets[2] = [packet('0.1', '0.1')]
        with self.assertRaises(ValueError):
            worker.plan_clip_trim(packets, 0, Fraction('0.2'), None, {2})
        packets[2] = [packet('0.2', '0.04')]
        kept, _, _ = worker.plan_clip_trim(packets, 0, Fraction('0.2'), None, {2})
        self.assertEqual(kept[2], [0])

    def test_pcm_fill_ignores_where_the_clip_starts(self):
        for offset in (0, 10):
            pictures = [dict(p, pts=p['pts'] + offset) for p in video()]
            lead, chain = worker.pcm_fill_plan(pictures, offset + Fraction('0.1'), 48000)
            self.assertEqual(lead, 4800)
            self.assertIn('apad=whole_len=19200', chain)

    def test_filled_samples_must_be_source_plus_silence(self):
        check = worker.verify_filled_samples
        check([b'abcd'], [b'\0\0ab', b'cd\0'], 2)
        for written in ([b'\0\0abc'], [b'\0\0abcX\0'], [b'\0Xabcd'], [b'\0\0abcdX'], [b'cd\0\0']):
            with self.assertRaises(ValueError, msg=written):
                check([b'abcd'], written, 2)

    def test_drop_expression_names_gaps(self):
        self.assertEqual(worker.packet_drop_expression([]), '1')
        self.assertEqual(worker.packet_drop_expression([3, 5, 6]),
                         'lt(n\\,3)+gt(n\\,6)+eq(n\\,4)')


class MatchingTests(unittest.TestCase):
    def test_mpeg2_bit_rate_alone_is_ignored(self):
        blank = worker.mpeg2_setup_without_bit_rate
        self.assertEqual(blank(setup(15000)), blank(setup(18750)))
        self.assertNotEqual(blank(setup(15000)), blank(setup(15000, matrix=0x11)))
        self.assertIsNone(blank(b'not a header'))

    def test_unknown_stereo_layout_matches_stereo(self):
        self.assertEqual(worker.join_track_signature(audio('ac3', None)),
                         worker.join_track_signature(audio('ac3')))

    def check(self, first, second, lengths=(35, 5000), names=('a.mkv', 'b.mkv')):
        return worker.check_join_clips([Path(n) for n in names], [clip(first), clip(second)],
                                       [Fraction(v) for v in lengths])

    def test_recommends_the_majority_format_for_a_lossless_clip(self):
        result = self.check(audio('pcm_s16le', None), audio('ac3', bit_rate='224000'))
        self.assertEqual([option['reference'] for option in result['options']][0], 1)
        self.assertEqual([option['recommended'] for option in result['options']], [True, False])
        self.assertIn('640 kbit/s', result['options'][0]['detail'])

    def test_lossy_conversion_is_offered_only_as_convert_anyway(self):
        result = self.check(audio('aac'), audio('ac3'))
        self.assertEqual(result['options'][0]['reference'], worker.LOSSLESS_AUDIO)
        self.assertTrue(result['options'][0]['recommended'])
        self.assertIn('Convert anyway: match b.mkv', [option['label'] for option in result['options']])

    def test_unproducible_majority_defaults_to_pcm_and_offers_the_other_clip(self):
        result = self.check(audio('ac3'), audio('truehd'))
        self.assertEqual([option['reference'] for option in result['options']], [worker.LOSSLESS_AUDIO, 0])

    def test_majority_counts_all_clips_in_a_format(self):
        names = [Path(n) for n in ('a.mkv', 'b.mkv', 'c.mkv')]
        movies = [clip(audio('pcm_s24le')), clip(audio('ac3')), clip(audio('pcm_s24le'))]
        result = worker.check_join_clips(names, movies, [Fraction(60), Fraction(100), Fraction(60)])
        self.assertIn(result['options'][0]['reference'], (0, 2))

    def test_auro_audio_only_becomes_24_bit_pcm(self):
        marked = audio('flac', tags={'language': 'eng', 'title': 'Auro-3D 9.1'})
        marked['tags'] = {'language': 'eng', 'title': 'Auro-3D 9.1'}
        result = self.check(marked, audio('ac3'))
        self.assertEqual([option['reference'] for option in result['options']], [worker.LOSSLESS_AUDIO])
        chosen = audio('flac')
        chosen['auro'] = True
        self.assertEqual([o['reference'] for o in self.check(chosen, audio('ac3'))['options']],
                         [worker.LOSSLESS_AUDIO])

    def test_lossless_plan_keeps_lossy_decodes_in_24_bits(self):
        sources = [Path('a.mkv'), Path('b.mkv')]
        movies = [clip(audio('pcm_s16le', None)), clip(audio('ac3'))]
        plans, blocked = worker.plan_lossless_audio(sources, movies, 1)
        self.assertEqual(blocked, [])
        self.assertEqual([[target['codec_name'] for _, target in plan] for plan in plans],
                         [['pcm_s24le'], ['pcm_s24le']])

    def test_matching_tracks_are_never_converted(self):
        sources = [Path('a.mkv'), Path('b.mkv')]
        movies = [clip(audio('ac3', bit_rate='224000')), clip(audio('ac3', bit_rate='448000'))]
        self.assertTrue(worker.check_join_clips(sources, movies, [Fraction(1), Fraction(2)])['ready'])
        # Even if a conversion were requested, matching tracks are left alone.
        self.assertEqual(worker.compare_join_clip(sources[0], movies[0], movies[1]), ([], []))
        self.assertEqual(worker.plan_lossless_audio(sources, movies, 1), ([[], []], []))

    def test_never_resamples(self):
        sources = [Path('a.mkv'), Path('b.mkv')]
        movies = [clip(audio('ac3', sample_rate='44100')), clip(audio('pcm_s16le'))]
        self.assertEqual(worker.check_join_clips(sources, movies, [Fraction(1), Fraction(2)])['options'], [])

    def test_object_audio_is_never_converted(self):
        sources = [Path('a.mkv'), Path('b.mkv')]
        movies = [clip(audio('eac3', profile='Dolby Digital Plus + Dolby Atmos')), clip(audio('ac3'))]
        self.assertEqual(worker.check_join_clips(sources, movies, [Fraction(1), Fraction(2)])['options'], [])

    def test_file_names_do_not_unlock_a_conversion(self):
        sources = [Path('My audio clip.mkv'), Path('b.mkv')]
        movies = [clip(audio('pcm_s16le'), width=1920), clip(audio('ac3'))]
        self.assertEqual(worker.check_join_clips(sources, movies, [Fraction(1), Fraction(2)])['options'], [])

    def test_never_offers_a_video_conversion(self):
        sources = [Path('a.mkv'), Path('b.mkv')]
        movies = [clip(audio('ac3'), width=1920), clip(audio('pcm_s16le'))]
        result = worker.check_join_clips(sources, movies, [Fraction(1), Fraction(2)])
        self.assertEqual(result['options'], [])
        self.assertTrue(result['differences'])

    def test_surround_is_squeezed_only_when_mixing_is_chosen(self):
        sources = [Path('a.mkv'), Path('b.mkv')]
        movies = [clip(audio('ac3', '5.1', 6)), clip(audio('ac3'))]
        durations = [Fraction(1), Fraction(2)]
        kept = worker.check_join_clips(sources, movies, durations)
        # Keeping speakers can only enlarge: the stereo clip goes into 5.1, never the reverse.
        self.assertEqual([option['reference'] for option in kept['options'] if option['reference'] >= 0], [0])
        self.assertTrue(kept['askSpeakers'])
        mixed = worker.check_join_clips(sources, movies, durations, 'mix')
        self.assertIn(1, [option['reference'] for option in mixed['options']])

    def test_speaker_filters(self):
        mono, stereo, surround = audio('ac3', 'mono', 1), audio('ac3'), audio('ac3', '5.1', 6)
        self.assertIsNone(worker.speaker_filter(stereo, audio('pcm_s16le'), 'keep'))
        self.assertEqual(worker.speaker_filter(stereo, surround, 'keep'), 'pan=5.1|FL=FL|FR=FR')
        self.assertEqual(worker.speaker_filter(mono, surround, 'keep'), 'pan=5.1|FC=c0')
        self.assertEqual(worker.speaker_filter(mono, stereo, 'keep'), 'pan=stereo|FL=c0|FR=c0')
        with self.assertRaises(ValueError):
            worker.speaker_filter(surround, stereo, 'keep')
        self.assertIn('aresample=ochl=stereo', worker.speaker_filter(surround, stereo, 'mix'))
        self.assertIn('atrim=start_sample=2048', worker.speaker_filter(stereo, surround, 'mix'))

    def test_reads_fixed_dolby_settings(self):
        # AC-3, stereo: sync, CRC, rate, bsid 8, bsmod 0, acmod 2, dsurmod 0, lfe 0, dialnorm 27.
        bits = '0000101101110111' + '0' * 16 + '00010100' + '01000' + '000' + '010' + '00' + '0' + '11011'
        frame = int(bits.ljust(64, '0'), 2).to_bytes(8, 'big')
        self.assertEqual(worker.dolby_settings(frame + bytes(8), 'ac3')['dialnorm'], -27)
        full = ('0000101101110111' + '0' * 16 + '00010100' + '01000' + '000' + '010' + '00' + '0' + '11011'
                + '0' + '0' + '1' + '11001' + '10' + '0' + '1')
        found = worker.dolby_settings(int(full.ljust(128, '0'), 2).to_bytes(16, 'big'), 'ac3')
        self.assertEqual(found, {'dsur_mode': 0, 'dialnorm': -27, 'mixing_level': 105, 'room_type': 2,
                                 'copyright': 0, 'original': 1})
        self.assertEqual(worker.dolby_settings(b'\x00' * 16, 'ac3'), {})


class PairingTests(unittest.TestCase):
    def movie(self, *tracks):
        streams = [{'index': 0, 'codec_type': 'video', 'codec_name': 'mpeg2video', 'disposition': {}}]
        for number, (kind, language, roles) in enumerate(tracks, 1):
            track = audio('ac3') if kind == 'audio' else {'codec_type': 'subtitle', 'codec_name': 'subrip'}
            streams.append(dict(track, index=number, tags={'language': language},
                                disposition={role: 1 for role in roles}))
        return {'streams': streams}

    def test_matching_clips_need_no_pairing(self):
        one = self.movie(('audio', 'eng', ()), ('audio', 'fre', ()))
        other = self.movie(('audio', 'fre', ()), ('audio', 'eng', ()))
        self.assertFalse(worker.needs_pairing([one, other]))

    def test_missing_tracks_copy_same_language_and_leave_subtitles_empty(self):
        short = self.movie(('audio', 'eng', ('default',)))
        full = self.movie(('audio', 'eng', ('default',)), ('audio', 'eng', ('comment',)),
                          ('audio', 'fre', ()), ('subtitle', 'eng', ()))
        movies = [short, full]
        self.assertTrue(worker.needs_pairing(movies))
        rows = worker.suggest_layout(movies, [Fraction(1), Fraction(9)])
        self.assertEqual([row['cells'] for row in rows], [[1, 1], [1, 2], [1, 3], [None, 4]])
        planned = worker.planned_clip(movies, rows, 0)['streams']
        self.assertEqual([t['tags']['language'] for t in planned[1:]], ['eng', 'eng', 'fre', 'eng'])
        self.assertTrue(planned[2]['disposition'].get('comment'))
        self.assertTrue(planned[4]['generated'])
        self.assertEqual(worker.unpaired_tracks([Path('a'), Path('b')], movies, rows), [])

    def test_a_track_only_the_short_clip_has_is_kept(self):
        short = self.movie(('audio', 'ger', ()))
        full = self.movie(('audio', 'eng', ('default',)), ('audio', 'fre', ()))
        rows = worker.suggest_layout([short, full], [Fraction(1), Fraction(9)])
        self.assertEqual([row['cells'] for row in rows], [[1, 1], [1, 2], [1, 1]])

    def test_unnamed_surround_pcm_counts_as_the_standard_layout(self):
        surround = audio('pcm_s24le', 'unknown', 6)
        self.assertEqual(worker.speaker_filter(audio('pcm_s16le'), surround, 'keep'), 'pan=5.1|FL=FL|FR=FR')
        self.assertIn('channelmap=channel_layout=5.1', worker.speaker_filter(surround, audio('ac3'), 'mix'))

    def test_swapped_titles_ask_for_pairing(self):
        def movie(*titles):
            result = self.movie(*[('audio', 'eng', ())] * len(titles))
            for track, title in zip(result['streams'][1:], titles):
                track['tags']['title'] = title
            return result
        movies = [movie('Main', 'Alternate'), movie('Alternate', 'Main')]
        self.assertTrue(worker.needs_pairing(movies))
        rows = worker.suggest_layout(movies, [Fraction(9), Fraction(1)])
        self.assertEqual([row['cells'] for row in rows], [[1, 2], [2, 1]])

    def test_each_clips_main_chapter_set_joins_the_main_set(self):
        parse = worker.ElementTree.fromstring
        def tree(default):
            return parse('<Chapters>' + ''.join(
                f'<EditionEntry><EditionFlagDefault>{int(name == default)}</EditionFlagDefault><ChapterAtom>'
                '<ChapterTimeStart>00:00:00</ChapterTimeStart><ChapterTimeEnd>00:00:04</ChapterTimeEnd>'
                f'<ChapterDisplay><ChapterString>{name}</ChapterString></ChapterDisplay></ChapterAtom></EditionEntry>'
                for name in ('A', 'B')) + '</Chapters>')
        document = worker.joined_edition_document(
            [tree('A'), tree('B')], [(Fraction(0), None)] * 2, [Fraction(0), Fraction(4)],
            [(Fraction(0), Fraction(4)), (Fraction(4), Fraction(8))])
        main = worker.plain_chapter_document(document)
        self.assertEqual([node.text for node in main.iter('ChapterString')], ['A', 'B'])

    def test_silence_is_not_a_second_lossy_round(self):
        silent = dict(audio('ac3'), generated=True)
        self.assertFalse(worker.adds_second_loss(silent, audio('ac3')))
        self.assertEqual(worker.silence_format(audio('dts'))['codec_name'], 'pcm_s24le')

    def test_rejects_a_pairing_that_names_a_missing_track(self):
        movies = [self.movie(('audio', 'eng', ())), self.movie(('audio', 'eng', ()))]
        for layout in ([{'type': 'audio', 'template': [0, 1], 'cells': [1, 7]}],
                       [{'type': 'audio', 'template': [0, 1], 'cells': [-1, -1]}],
                       [{'type': 'audio', 'template': [0, 1], 'cells': [1]}]):
            with self.assertRaises(ValueError):
                worker.read_layout(layout, movies)


class FrameTests(unittest.TestCase):
    def test_frame_numbers_count_displayed_pictures_from_one(self):
        start, end = worker.frame_range_times(video(), worker.FrameNumber(5), worker.FrameNumber(7))
        self.assertEqual((start, end), (Fraction(4, 25), Fraction(7, 25)))
        self.assertEqual(worker.frame_range_times(video(), None, worker.FrameNumber(10)), (None, None))
        with self.assertRaises(ValueError):
            worker.frame_range_times(video(), None, worker.FrameNumber(11))

    def test_job_reads_frames_and_rejects_zero(self):
        [(start, end)] = worker.join_job_trims({'trims': [{'unit': 'frames', 'start': '1', 'end': '9'}]}, 1)
        self.assertEqual((start, end), (None, 9))
        with self.assertRaises(ValueError):
            worker.join_job_trims({'trims': [{'unit': 'frames', 'start': '0'}]}, 1)


class OutputTests(unittest.TestCase):
    def test_clips_without_chapters_are_named_by_position(self):
        chaptered = {'chapters': [{'start_time': '0', 'end_time': '10', 'tags': {'title': 'One'}}]}
        movies = [{}, chaptered, {}, {}]
        shifts = {0: Fraction(0), 1: Fraction(5), 2: Fraction(15), 3: Fraction(20)}
        bounds = {i: (shifts[i], shifts[i] + size) for i, size in enumerate((5, 10, 5, 5))}
        plan = worker.join_chapter_plan(movies, shifts, bounds)
        self.assertEqual([c['tags']['title'] for c, _ in plan], ['Opening', 'One', 'Part 3', 'Closing'])
        self.assertEqual(worker.join_chapter_plan([{}, {}], shifts, bounds), [])

    def test_no_chapter_is_planned_before_the_file_starts(self):
        movies = [{'chapters': [{'start_time': '0', 'end_time': '2', 'tags': {'title': 'One'}}]}] * 2
        shifts = {0: Fraction(-21, 1000), 1: Fraction(2)}
        plan = worker.join_chapter_plan(movies, shifts, {})
        self.assertEqual([(Fraction(chapter['start_time']) + shift, Fraction(chapter['end_time']) + shift)
                          for chapter, shift in plan],
                         [(0, Fraction(1979, 1000)), (2, 4)])
        # The clip's own chapter list is not changed.
        self.assertEqual(movies[0]['chapters'][0]['start_time'], '0')

    def test_added_language_code_is_not_treated_as_a_change(self):
        parse = worker.ElementTree.fromstring
        intended = parse('<C><ChapterLanguage>eng</ChapterLanguage></C>')
        written = parse('<C><ChapterLanguage>eng</ChapterLanguage><ChapLanguageIETF>en</ChapLanguageIETF></C>')
        self.assertEqual(worker.chapter_text_values(written, intended),
                         worker.chapter_text_values(intended, intended))
        changed = parse('<C><ChapterLanguage>und</ChapterLanguage></C>')
        self.assertNotEqual(worker.chapter_text_values(changed, intended),
                            worker.chapter_text_values(intended, intended))

    def test_refuses_only_chapters_tied_to_one_file(self):
        parse = worker.ElementTree.fromstring
        for document in (
                '<Chapters><EditionEntry/><EditionEntry/></Chapters>',
                '<Chapters><EditionEntry><ChapterAtom><ChapterAtom/></ChapterAtom></EditionEntry></Chapters>'):
            self.assertEqual(worker.unjoinable_chapters(parse(document)), [])
            self.assertTrue(worker.has_chapter_structure(parse(document)))
            self.assertTrue(worker.left_out_of_plain_list(parse(document)))
        for document in (
                '<Chapters><EditionEntry><EditionFlagOrdered>1</EditionFlagOrdered></EditionEntry></Chapters>',
                '<Chapters><EditionEntry><ChapterAtom><ChapterSegmentUID/></ChapterAtom></EditionEntry></Chapters>'):
            self.assertTrue(worker.unjoinable_chapters(parse(document)), document)

    def test_chapter_sets_combine_by_position_with_the_main_set_as_fallback(self):
        def atom(uid, start, end, inner=''):
            return (f'<ChapterAtom><ChapterUID>{uid}</ChapterUID><ChapterTimeStart>00:00:{start:02}</ChapterTimeStart>'
                    f'<ChapterTimeEnd>00:00:{end:02}</ChapterTimeEnd>{inner}</ChapterAtom>')
        parse = worker.ElementTree.fromstring
        two = parse('<Chapters><EditionEntry><EditionUID>1</EditionUID><EditionFlagDefault>1</EditionFlagDefault>'
                    + atom(10, 0, 8, atom(11, 2, 6)) + '</EditionEntry><EditionEntry><EditionUID>2</EditionUID>'
                    + atom(20, 0, 8) + '</EditionEntry></Chapters>')
        one = parse('<Chapters><EditionEntry><EditionUID>1</EditionUID>' + atom(10, 0, 8) + '</EditionEntry></Chapters>')
        document = worker.joined_edition_document(
            [two, one, None], [(Fraction(0), None), (Fraction(4), Fraction(4)), (Fraction(0), None)],
            [Fraction(0), Fraction(8), Fraction(12)],
            [(Fraction(0), Fraction(8)), (Fraction(8), Fraction(12)), (Fraction(12), Fraction(15))])
        editions = document.findall('EditionEntry')
        self.assertEqual(len(editions), 2)
        for edition in editions:
            times = [(a.findtext('ChapterTimeStart')[6:8], a.findtext('ChapterTimeEnd')[6:8])
                     for a in edition.findall('ChapterAtom')]
            self.assertEqual(times, [('00', '08'), ('08', '12'), ('12', '15')])
        nested = editions[0].find('ChapterAtom/ChapterAtom')
        self.assertEqual(nested.findtext('ChapterTimeStart')[6:8], '02')
        identifiers = [node.text for node in document.iter('ChapterUID')]
        self.assertEqual(len(identifiers), len(set(identifiers)))
        plain = worker.plain_chapter_document(document)
        self.assertEqual(len(plain.findall('EditionEntry')), 1)
        self.assertIsNone(plain.find('EditionEntry/ChapterAtom/ChapterAtom'))

    def test_a_chapter_set_does_not_start_before_the_file(self):
        tree = worker.ElementTree.fromstring(
            '<Chapters><EditionEntry><ChapterAtom><ChapterTimeStart>00:00:00</ChapterTimeStart>'
            '<ChapterTimeEnd>00:00:02</ChapterTimeEnd></ChapterAtom></EditionEntry></Chapters>')
        document = worker.joined_edition_document([tree], [(Fraction(0), Fraction(2))], {0: Fraction(-21, 1000)},
                                                  {0: (0, 2)})
        atom = document.find('EditionEntry/ChapterAtom')
        self.assertEqual([worker.chapter_seconds(atom.findtext(tag))
                          for tag in ('ChapterTimeStart', 'ChapterTimeEnd')], [0, Fraction(1979, 1000)])

    def test_statistics_are_ignored_and_disc_identifier_kept(self):
        tags = worker.user_tags({'tags': {'BPS-eng': '1', 'DURATION-eng': '2', 'SOURCE_ID-eng': 'x', 'title': 't'}})
        self.assertEqual(tags, {'source_id': 'x', 'title': 't'})


class DolbyLeadInTests(unittest.TestCase):
    def found(self, start, pts, skip):
        reply = {'packets': [{'pts_time': pts, 'side_data_list': [{'skip_samples': skip}] if skip else []}]}
        with patch.object(worker, 'tool', return_value='ffprobe'), \
                patch.object(worker, 'run', return_value=worker.json.dumps(reply)):
            return worker.delayed_dolby_start(Path('a.mkv'), {'index': 1, 'start_time': start, 'sample_rate': '48000'})

    def test_only_an_offset_explained_by_the_lead_in_is_repaired(self):
        self.assertEqual(self.found('0.005000', '0.000', 256), (Fraction('0.005'), Fraction(256, 48000)))
        self.assertIsNone(self.found('0.000000', '0.000', 256))
        self.assertIsNone(self.found('0.500000', '0.000', 256))
        self.assertIsNone(self.found('0.005000', '0.000', 0))


class StartOffsetTests(unittest.TestCase):
    def check(self, earliest):
        source = {'index': 0, 'codec_type': 'video', 'start_time': '0.040000', 'time_base': '1/1000'}
        output = dict(source, start_time='0.000000', time_base='1/90000')
        with patch.object(worker, 'earliest_presentation_time', side_effect=earliest):
            worker.verify_video_offset('in.mkv', source, 'out.mp4', output)

    def test_accepts_same_earliest_picture(self):
        self.check(['0.000000', '0.000000'])

    def test_rejects_a_real_shift(self):
        with self.assertRaises(RuntimeError):
            self.check(['0.040000', '0.000000'])


class HevcSetupTests(unittest.TestCase):
    def setup_data(self, mark, parameter=b'abc'):
        header = bytes([1]) + bytes(21) + bytes([1])
        return header + bytes([mark | 32]) + b'\x00\x01' + len(parameter).to_bytes(2, 'big') + parameter

    def test_completeness_mark_does_not_count(self):
        clean = worker.hevc_setup_without_completeness
        self.assertEqual(clean(self.setup_data(0x80)), clean(self.setup_data(0)))
        self.assertNotEqual(clean(self.setup_data(0)), clean(self.setup_data(0, b'abd')))

    def test_unreadable_setup_data_is_left_to_the_exact_comparison(self):
        self.assertIsNone(worker.hevc_setup_without_completeness(self.setup_data(0)[:-1]))
        self.assertIsNone(worker.hevc_setup_without_completeness(b''))


class OrientationTests(unittest.TestCase):
    def track(self, *turn):
        rows = (turn[:2] + (0,), turn[2:] + (0,))
        text = ''.join(f'\n0000000{n}: ' + ' '.join(str(round(v * 65536)) for v in row) for n, row in enumerate(rows))
        text += '\n00000002: 0 0 1073741824\n'
        return {'codec_type': 'video', 'side_data_list': [{'side_data_type': 'Display Matrix', 'displaymatrix': text}]}

    def test_turned_clips_do_not_match_upright_ones(self):
        upright = worker.join_track_signature({'codec_type': 'video'})
        turned = worker.join_track_signature(self.track(0, -1, 1, 0))
        self.assertEqual(upright['orientation'], 'upright')
        self.assertEqual(turned['orientation'], 'turned 90° anticlockwise')
        self.assertEqual(upright, worker.join_track_signature(self.track(1, 0, 0, 1)))
        self.assertNotEqual(upright, turned)

    def test_a_slight_tilt_is_not_upright(self):
        self.assertNotEqual(worker.video_orientation(self.track(0.98, -0.174, 0.174, 0.98)), 'upright')

    def test_only_plain_turning_projections_may_leave_matroska(self):
        part = lambda kind, value: kind.to_bytes(2, 'big') + bytes([0x80 | len(value)]) + value
        angle = lambda degrees: struct.pack('>d', degrees)
        allowed = worker.stereo_video.only_orientation
        self.assertTrue(allowed(part(0x7671, b'\x00') + part(0x7675, angle(90))))
        self.assertTrue(allowed(part(0x7673, angle(180))))
        self.assertFalse(allowed(part(0x7671, b'\x01')))
        self.assertFalse(allowed(part(0x7673, angle(30))))
        self.assertFalse(allowed(part(0x7672, b'\x00')))
        self.assertFalse(allowed(b'\x76'))


class AppleHevcNameTests(unittest.TestCase):
    def test_remux_names_hevc_for_apple_unless_the_source_is_already_quicktime(self):
        source = (Path(__file__).resolve().parents[1] / 'src' / 'remux_helper.py').read_text()
        self.assertIn("if apple_hevc or 'mp4' not in before['format']['format_name'].split(','):", source)

    def test_joined_hevc_gets_the_name_apple_players_need(self):
        self.assertEqual(worker.apple_hevc_tag({'codec_type': 'video', 'codec_name': 'hevc'}), 'hvc1')
        self.assertIsNone(worker.apple_hevc_tag({'codec_type': 'video', 'codec_name': 'h264'}))
        five = {'codec_type': 'video', 'codec_name': 'hevc',
                'side_data_list': [{'side_data_type': 'DOVI configuration record', 'dv_profile': 5}]}
        self.assertIsNone(worker.apple_hevc_tag(five))


class TrackFlagTests(unittest.TestCase):
    def movie(self, **flags):
        return {'streams': [{'index': 0, 'codec_type': 'audio', 'codec_name': 'ac3', 'disposition': flags}]}

    def test_flags_that_did_not_arrive_are_named(self):
        lost = worker.plain_copy.lost_roles
        before = self.movie(visual_impaired=1, descriptions=1, default=0)
        self.assertEqual(lost(before, self.movie(visual_impaired=1), '.mkv'), [])
        self.assertEqual(lost(before, self.movie(), '.mkv'), ['visual impaired flag on track 1'])

    def test_every_track_has_its_flags_stated(self):
        command = worker.plain_copy.command('ffmpeg', 'in.ts', 'out.mkv', self.movie(), '.mkv')
        self.assertEqual(command[command.index('-disposition:0') + 1], '0')
        self.assertIn('passthrough', command)


class PrimingTests(unittest.TestCase):
    def test_both_names_of_priming_and_end_padding_are_read(self):
        new = ('packet|stream_index=1|pts_time=-0.021333|side_datum/skip_samples:skip_samples=1024|'
               'side_datum/skip_samples:discard_padding=512')
        old = 'stream_index=1|pts_time=-0.021333|skip_samples=1024|discard_padding=512'
        for line in (new, old):
            fields = worker.packet_fields(line)
            self.assertEqual((fields['skip_samples'], fields['discard_padding']), ('1024', '512'), line)

    def check(self, written, lined_up=()):
        """Join two sections of one sound track, each of two packets with priming and end padding."""
        def row(pts, digest, skip=0, padding=0):
            fields = {'pts_time': str(pts), 'duration_time': '0.02', 'data_hash': digest, 'flags': 'K'}
            if skip:
                fields['skip_samples'] = str(skip)
            if padding:
                fields['discard_padding'] = str(padding)
            return fields

        parts = {'a': [row(0, 'a1', 1024), row(0.02, 'a2', padding=512)],
                 'b': [row(0, 'b1', 1024), row(0.02, 'b2', padding=512)]}
        joined = [dict(entry, pts_time=str(round(float(entry['pts_time']) + offset, 3)))
                  for name, offset in (('a', 0), ('b', 0.04)) for entry in parts[name]]
        for number, changes in written.items():
            joined[number].update(changes)
        movie = {'streams': [{'index': 0, 'codec_type': 'audio'}]}

        def scan(path, consume):
            for entry in parts.get(path.name, joined):
                consume(0, entry)

        primed = {}
        with tempfile.TemporaryDirectory() as folder, patch.object(worker, 'scan_join_packets', side_effect=scan), \
                patch.object(worker, 'probe', return_value=movie):
            worker.verify_join_packets([Path('a'), Path('b')], Path('joined'), [movie, movie], Path(folder), primed,
                                       lined_up=lined_up)
        return primed

    def test_unchanged_priming_and_padding_pass(self):
        self.assertEqual(self.check({}), {})

    def test_only_a_later_sections_first_packet_may_lose_its_skip(self):
        self.assertEqual(self.check({2: {'skip_samples': '0'}}), {(1, 0): 1024})

    def test_every_other_change_fails(self):
        cases = {'the first section lost its priming': {0: {'skip_samples': '0'}},
                 'a later skip changed to another value': {2: {'skip_samples': '512'}},
                 'a later packet gained a skip': {3: {'skip_samples': '1024'}},
                 'a later first packet gained end padding': {2: {'discard_padding': '1'}},
                 'the first section lost its end padding': {1: {'discard_padding': '0'}},
                 'a later section changed its end padding': {3: {'discard_padding': '100'}},
                 'a later section lost its end padding': {3: {'discard_padding': '0'}}}
        for name, written in cases.items():
            with self.subTest(name), self.assertRaisesRegex(ValueError, 'priming or end padding'):
                self.check(written)

    def test_a_lined_up_track_may_lose_priming_and_padding_on_any_section(self):
        # In MP4 and MOV joins the layout places such tracks from the sources' own facts (4.12).
        self.assertEqual(self.check({0: {'skip_samples': '0'}, 1: {'discard_padding': '0'},
                                     2: {'skip_samples': '0'}, 3: {'discard_padding': '0'}}, lined_up={0}),
                         {(0, 0): 1024, (1, 0): 1024})
        cases = {'a skip changed to another value': {0: {'skip_samples': '512'}},
                 'a later packet gained a skip': {3: {'skip_samples': '1024'}},
                 'a section changed its end padding': {3: {'discard_padding': '100'}},
                 'a packet gained end padding': {2: {'discard_padding': '1'}}}
        for name, written in cases.items():
            with self.subTest(name), self.assertRaisesRegex(ValueError, 'priming or end padding'):
                self.check(written, lined_up={0})

    def test_mp4_and_mov_joins_keep_more_sound_before_a_cut_for_every_lined_up_codec(self):
        self.assertEqual([worker.join_priming(codec) for codec in ('aac', 'ac3', 'eac3', 'pcm_s16le', 'mp3')],
                         [2, 2, 2, 2, 3])
        for codec in ('aac', 'mp3', 'mp2', 'ac3', 'eac3', 'dts', 'pcm_s24le'):
            self.assertTrue(worker.can_line_up(codec), codec)
        for codec in ('alac', 'flac', 'opus', 'vorbis', 'truehd', None):
            self.assertFalse(worker.can_line_up(codec), codec)

    def test_an_aac_cut_keeps_one_packet_more(self):
        packets = {0: video(), 1: [packet(Fraction(i, 50), '0.02') for i in range(20)]}
        kept, *_ = worker.plan_clip_trim(packets, 0, Fraction('0.2'), Fraction('0.25'), primed={1})
        self.assertEqual(kept[1], list(range(7, 14)))
        whole, *_ = worker.plan_clip_trim(packets, 0, None, Fraction('0.25'), primed={1})
        self.assertEqual(whole[1][0], 0)
        self.assertEqual(len(whole[1]), len(set(whole[1])))

    def test_exact_starts_keep_it_too(self):
        packets = {0: [packet(Fraction(i, 25), key=i % 5 == 0) for i in range(15)],
                   1: [packet(Fraction(i, 50), '0.02') for i in range(30)]}
        # Either way the sound starts at the chosen picture, with its priming packet before that.
        for method, first in (('lead-in', 13), ('recompress', 13)):
            choice = {'method': method, 'wanted': 7, 'first_key': 5, 'next_key': 10}
            plan = worker.plan_exact_start(packets, 0, Fraction(7, 25), None, set(), choice, primed={1})
            self.assertEqual(plan['kept'][1][0], first, method)

    def test_the_packets_kept_before_an_aac_cut_depend_on_output_and_place(self):
        packets = {0: video(), 1: [packet(Fraction(i, 50), '0.02') for i in range(20)]}
        # The section's first picture is the keyframe at 0.16 s, where sound packet 8 starts.
        for needed, quicktime, first, before in ((1, False, True, 1), (3, False, True, 3), (3, False, False, 1),
                                                 (1, True, False, 2), (1, True, True, 2), (3, True, False, 3),
                                                 (30, True, False, 8)):
            kept, *_ = worker.plan_clip_trim(packets, 0, Fraction('0.2'), Fraction('0.25'), primed={1: needed},
                                             aac={1}, quicktime=quicktime, first_section=first)
            self.assertEqual(kept[1][0], 8 - before, (needed, quicktime, first))

    def test_mp4_and_mov_keep_every_aac_packet_that_starts_before_the_pictures_end(self):
        # The pictures end at 0.28 s, plus the reordering rule. Packets start 5 ms after each 20 ms step.
        packets = {0: video(), 1: [packet(Fraction(4 * i + 1, 200), '0.02') for i in range(20)],
                   2: [packet(Fraction(4 * i + 3, 200), '0.02') for i in range(20)]}
        for quicktime, aac, last in ((False, {1}, '0.265'), (True, {1}, '0.265'), (True, set(), '0.265')):
            kept, _, until = worker.plan_clip_trim(packets, 0, None, Fraction('0.28'), aac=aac, quicktime=quicktime)
            self.assertEqual(packets[1][kept[1][-1]]['pts'], Fraction(last), (quicktime, aac))
        # A packet whose middle is after the end is kept only for AAC into MP4 or MOV.
        whole = {}
        for quicktime, aac in ((False, {2}), (True, set()), (True, {2})):
            kept, _, until = worker.plan_clip_trim(packets, 0, None, Fraction('0.28'), aac=aac, quicktime=quicktime)
            whole[quicktime, bool(aac)] = packets[2][kept[2][-1]]['pts']
        self.assertEqual(until, Fraction('0.28'))
        self.assertEqual(whole, {(False, True): Fraction('0.255'), (True, False): Fraction('0.255'),
                                 (True, True): Fraction('0.275')})

    def lengthen(self, written, codec='aac'):
        """Two sections of AAC whose last packet is stored short, as FFmpeg writes end padding in Matroska."""
        def row(pts, digest, duration='0.021'):
            return {'pts_time': str(pts), 'duration_time': duration, 'data_hash': digest, 'flags': 'K'}

        parts = {'a': [row('0', 'a1'), row('0.021', 'a2', '0.011')], 'b': [row('0', 'b1'), row('0.021', 'b2', '0.011')]}
        joined = [row('0', 'a1'), row('0.021', 'a2', '0.021'), row('0.043', 'b1'), row('0.064', 'b2', '0.021')]
        for number, duration in written.items():
            joined[number]['duration_time'] = duration
        movie = {'streams': [{'index': 0, 'codec_type': 'audio', 'codec_name': codec, 'sample_rate': '48000'}]}

        def scan(path, consume):
            for entry in parts.get(path.name, joined):
                consume(0, entry)

        ended = {}
        with tempfile.TemporaryDirectory() as folder, patch.object(worker, 'scan_join_packets', side_effect=scan), \
                patch.object(worker, 'probe', return_value=movie), \
                patch.object(worker, 'sound_frame_length', return_value=1024):
            worker.verify_join_packets([Path('a'), Path('b')], Path('joined'), [movie, movie], Path(folder),
                                       ended=ended)
        return ended

    def test_a_sections_last_packet_may_become_one_full_frame(self):
        self.assertEqual(self.lengthen({}), {(0, 0): 1024 - 528, (1, 0): 1024 - 528})
        self.assertEqual(self.lengthen({1: '0.011', 3: '0.011'}), {})

    def test_every_other_duration_change_fails(self):
        cases = {'lengthened short of a frame': ({1: '0.016'}, 'aac'),
                 'lengthened past a frame': ({1: '0.032'}, 'aac'), 'shortened': ({1: '0.005'}, 'aac'),
                 'a first packet changed': ({0: '0.030'}, 'aac'), 'a later first packet changed': ({2: '0.011'}, 'aac'),
                 'not AAC': ({}, 'ac3')}
        for name, (written, codec) in cases.items():
            with self.subTest(name), self.assertRaisesRegex(ValueError, 'packet duration'):
                self.lengthen(written, codec)

    def test_the_declared_skip_comes_from_the_packet_or_the_track(self):
        self.assertEqual(worker.declared_skip({}, [{'skip': 1024}]), 1024)
        self.assertEqual(worker.declared_skip({'initial_padding': 312}, [{'skip': 0}]), 312)
        self.assertEqual(worker.declared_skip({}, []), 0)

    def test_stored_setup_units_are_listed_in_order(self):
        def entry(kind, *units):
            body = b''.join(len(unit).to_bytes(2, 'big') + unit for unit in units)
            return bytes([0x80 | kind]) + len(units).to_bytes(2, 'big') + body

        data = bytes([1]) + bytes(21) + bytes([2]) + entry(32, b'vps') + entry(33, b'sps', b'two')
        self.assertEqual(worker.hvcc_units(data), [(32, b'vps'), (33, b'sps'), (33, b'two')])
        self.assertEqual(worker.hvcc_units(b'\0\0\0\x01'), [])
        with self.assertRaises(ValueError):
            worker.hvcc_units(data[:-1])


@unittest.skipUnless(media.has_encoder('libx265') and media.has_encoder('libx264') and shutil.which('mkvmerge'),
                     'FFmpeg with x264 and x265, and MKVToolNix, are needed')
class GeneratedJoinTests(unittest.TestCase):
    """The checks of docs/plans/exact-starts.md 4.10. Sound position is measured in SoundPositionTests."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.clips = {kind: [media.make_clip(cls.folder / f'{kind}-{n}{extension}', kind, n) for n in range(4)]
                     for kind, extension in ((media.H264, '.mp4'), (media.HEVC, '.mov'))}
        cls.sound = {kind: [media.timed_sound(clip, media.KINDS[kind][1]) for clip in clips]
                     for kind, clips in cls.clips.items()}

    def refused(self, clips, name, trims=None):
        """A join that must stop with notice I and save nothing. Returns why it stopped."""
        output = self.folder / name
        job = {'sources': list(map(str, clips)), 'destination': str(output)}
        if trims:
            job['trims'] = trims
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO), \
                patch.object(worker, 'report_failure') as failed, self.assertRaises(SystemExit):
            worker.run_join_job(job)
        self.assertFalse(output.exists())
        stage, error = failed.call_args.args
        self.assertEqual(stage, 'Lining up the sound at each join point')
        self.assertTrue(str(error).startswith('Joining into MP4 or MOV would put the sound out of step, because '),
                        str(error))
        self.assertIn('Choose MKV, which keeps it in step. Nothing was saved.', str(error))
        return str(error)

    def check_apple(self, output, clips, sections, offsets):
        """AVFoundation decodes every chosen picture, and every section's sound lands within two samples."""
        rate = media.KINDS[media.H264][1]
        pictures, sound = apple_check.decode(output, rate)
        wanted, starts, source, total = [], [], [], 0
        for number, first, count in sections:
            wanted += [whole for _, whole, _ in apple_check.decode(clips[number])[0]][first:first + count]
            starts.append(total / 30)
            self.assertAlmostEqual(pictures[total][0], total / 30, places=3)
            total += count
            source.append((self.sound[media.H264][number], round(first / 30 * rate)))
        self.assertEqual([whole for _, whole, _ in pictures], wanted)
        for number, row in enumerate(media.sound_lags(source, sound, rate, starts, offsets), 1):
            for offset, lag, _ in row:
                self.assertLessEqual(abs(lag) * rate / 1000, 2, f'section {number} at {offset} s: {lag:.3f} ms')

    def join(self, clips, name, trims=None):
        output = self.folder / name
        job = {'sources': list(map(str, clips)), 'destination': str(output)}
        if trims:
            job['trims'] = trims
        real = worker.mp4_edits.write_join_edits

        def written(*arguments):
            self.plan = real(*arguments)
            return self.plan

        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch.object(worker.mp4_edits, 'write_join_edits', written), \
                patch('sys.stdout', new_callable=io.StringIO) as printed:
            try:
                worker.run_join_job(job)
            except SystemExit:
                self.fail(printed.getvalue()[-3000:])
        text = printed.getvalue()
        self.assertIn('Appending with MKVToolNix', text)
        self.assertNotIn('FFmpeg stream copy', text)
        return output, text

    def check_mkv(self, kind, output, sections, offsets):
        """sections: for each, its clip number, first picture and number of pictures."""
        rate = media.KINDS[kind][1]
        clips = self.clips[kind]
        wanted = [digest for number, first, count in sections
                  for digest in media.picture_hashes(clips[number])[first:first + count]]
        self.assertEqual(media.picture_hashes(output), wanted)
        shown = sorted(packet['pts'] for packet in worker.read_clip_packets(output)[0])
        starts, total, source = [], 0, []
        for number, first, count in sections:
            starts.append(shown[total])
            total += count
            source.append((self.sound[kind][number], round(first / media.KINDS[kind][0] * rate)))
        lags = media.sound_lags(source, media.timed_sound(output, rate), rate, starts, offsets)
        for number, row in enumerate(lags, 1):
            for offset, lag, _ in row:
                self.assertLessEqual(abs(lag), 2, f'section {number} at {offset} s: {lag:.2f} ms ({lags})')

    def test_whole_clips_join_with_mkvtoolnix_into_every_output(self):
        for kind, clips in self.clips.items():
            for extension in ('.mkv', '.mp4', '.mov'):
                with self.subTest(kind=kind, extension=extension):
                    output, text = self.join(clips, f'whole-{kind}{extension}')
                    if extension != '.mkv':
                        self.assertIn('Sound and pictures are lined up and checked at the start of each of 4', text)
                    self.assertEqual('MKV keeps sound priming only at the very start' in text, extension == '.mkv')
                    self.assertEqual('setup data inside the video' in text, kind == media.HEVC)
                    if extension == '.mkv':
                        count = len(media.picture_hashes(clips[0]))
                        self.check_mkv(kind, output, [(number, 0, count) for number in range(4)], (0.5, 2.0, 3.5))
                    elif kind == media.HEVC:
                        self.check_own_packets(output, clips)

    def stored_video(self, path):
        """The hash of every video packet as stored, with no filter and without applying edit lists."""
        packets = worker.mp4_edits._packets(worker.tool('ffprobe'), path, True)
        return [packet['data_hash'] for packet in packets if packet['stream_index'] == 0]

    def check_own_packets(self, output, clips):
        """The output holds the sources' own video packets, hashed without any filter, and no added setup data."""
        coverage = worker.setup_coverage(output, 0)
        self.assertEqual((coverage['vps'], coverage['sps'], coverage['pps'], worker.sei_packet_count(output, 0)),
                         (0, 0, 0, 0))
        self.assertEqual(self.stored_video(output), [d for clip in clips for d in self.stored_video(clip)])
        # The messages stay in the setup data of the sample description.
        units = lambda path: worker.hvcc_units(worker.video_extradata(path, 0))
        self.assertIn(worker.HEVC_SEI_UNIT, [kind for kind, _ in units(output)])
        self.assertEqual(units(output), units(clips[0]))

    def test_trimmed_sections_keep_their_priming_and_stay_in_step(self):
        trims = [{'start': '1', 'end': '3'}] * 3
        for kind, clips in self.clips.items():
            sections = []
            for number, clip in enumerate(clips[:3]):
                table = worker.read_clip_packets(clip)
                shown = sorted(packet['pts'] for packet in table[0])
                for quicktime, first, before in ((False, True, 1), (False, False, 1), (True, True, 2),
                                                 (True, False, 2)):
                    staged, _ = worker.trim_join_clip(
                        clip, worker.join_probe(clip), Fraction(1), Fraction(3),
                        self.folder / f'section-{kind}-{number}-{quicktime}-{first}', quicktime=quicktime,
                        first_section=first)
                    self.check_cut_sound(clip, staged, quicktime, before)
                kept, start, _ = worker.plan_clip_trim(table, 0, Fraction(1), Fraction(3))
                sections.append((number, shown.index(start + shown[0]), len(kept[0])))
            for extension in ('.mkv', '.mp4', '.mov'):
                with self.subTest(kind=kind, extension=extension):
                    output, text = self.join(clips[:3], f'trim-{kind}{extension}', trims)
                    if extension == '.mkv':
                        self.check_mkv(kind, output, sections, (0.2, 1.0, 1.7))
                    else:
                        self.assertIn('lined up and checked at the start of each of 3 section(s)', text)
                        self.assertRegex(text, r'At each join the last picture of the section before stays on screen '
                                               r'for up to \d+ ms')

    def check_cut_sound(self, clip, staged, quicktime, before):
        source, part = worker.read_clip_packets(clip), worker.read_clip_packets(staged)
        picture = min(packet['pts'] for packet in part[0])
        self.assertEqual(sum(packet['pts'] < picture for packet in part[1]), before)
        self.assertEqual(part[1][0]['skip'], 1024)
        hashes = [packet['hash'] for packet in source[1]]
        last = hashes.index(part[1][-1]['hash'])
        ends = max(packet['pts'] + packet['duration'] for packet in part[0])
        shift = source[1][last]['pts'] - part[1][-1]['pts']
        if quicktime:
            # The last packet starts before the pictures end, and the next one would not.
            self.assertLess(part[1][-1]['pts'], ends)
            self.assertGreaterEqual(source[1][last + 1]['pts'] - shift, ends - Fraction(1, 1000))

    @unittest.skipUnless(media.has_encoder('aac_at'), 'The Apple AAC encoder is not available')
    def test_a_long_start_skip_loses_nothing_at_a_cut_into_mkv(self):
        clips = [media.make_clip(self.folder / f'apple-aac-{n}.mp4', media.H264, n, codec='aac_at')
                 for n in range(3)]
        for number, first, before in ((0, True, 3), (1, False, 1)):
            staged, _ = worker.trim_join_clip(clips[number], worker.join_probe(clips[number]), Fraction(1),
                                              Fraction(3), self.folder / f'long-{number}', first_section=first)
            part = worker.read_clip_packets(staged)
            self.assertEqual(sum(p['pts'] < min(v['pts'] for v in part[0]) for p in part[1]), before)
            self.assertEqual(part[1][0]['skip'], 2112)
        staged, _ = worker.trim_join_clip(clips[1], worker.join_probe(clips[1]), Fraction(1), Fraction(3),
                                          self.folder / 'long-quicktime', quicktime=True)
        part = worker.read_clip_packets(staged)
        self.assertEqual(sum(p['pts'] < min(v['pts'] for v in part[0]) for p in part[1]), 3)
        output, text = self.join(clips, 'long-priming.mkv', [{'start': '1', 'end': '3'}] * 3)
        self.assertNotIn('missing', text)
        rate = 48000
        source = media.timed_sound(clips[0], rate)
        # Section 1 starts the file. Its sound is the source's from half a millisecond on.
        first = min(v['pts'] for v in worker.read_clip_packets(output)[0])
        [row] = media.sound_lags([(source, rate)], media.timed_sound(output, rate), rate, [first],
                                 (0.0005, 0.003, 0.03, 0.5))
        for offset, lag, difference in row:
            self.assertLessEqual(abs(lag), 2, f'at {offset} s: {lag:.3f} ms, difference {difference}')

    @unittest.skipUnless(apple_check.SWIFTC, 'swiftc is not installed')
    def test_apple_finds_every_section_of_an_mp4_or_mov_join_in_place(self):
        clips = self.clips[media.H264]
        for extension in ('.mp4', '.mov'):
            with self.subTest(extension=extension):
                output, text = self.join(clips[:1], f'apple-one{extension}', [{'start': '1', 'end': '3'}])
                self.assertIn('at the start of each of 1 section', text)
                self.check_apple(output, clips, [(0, 30, 60)], (0.2, 1.0, 1.7))

    def test_a_join_that_fails_a_check_publishes_nothing(self):
        clips = self.clips[media.H264]
        with patch.object(worker.mp4_edits, 'verify_join_edits', side_effect=ValueError('A test failure')):
            reason = self.refused(clips[:2], 'two-unchecked.mp4')
            self.assertIn('because the new file could not be written and checked (a test failure).', reason)
            # A single section has no join: its export is kept when its sound is within half a picture.
            output, text = self.join(clips[:1], 'one-unchecked.mp4')
            self.assertIn('The sound is kept where the export placed it (a test failure). It is within 1 ms', text)
            self.assertEqual(media.picture_hashes(output), media.picture_hashes(clips[0]))
        self.assertEqual(list(self.folder.glob('.meedya-join-*')), [])

    def test_each_check_catches_a_bad_written_file(self):
        """4.12 checks 1, 4 and 3, on a real join whose written file is then damaged."""
        clips = self.clips[media.H264][:3]
        real = worker.mp4_edits.write_join_edits

        def damaged(change):
            def write(source, destination, sections):
                plan = real(source, destination, sections)
                data = bytearray(destination.read_bytes())
                change(data, data.index(b'moov'))
                destination.write_bytes(data)
                return plan

            return write

        def sample(data, movie):
            data[data.index(b'mdat') + 4000] ^= 1

        def roll(data, movie):
            at = data.index(b'sbgp', movie)
            count = int.from_bytes(data[at + 16:at + 20], 'big')
            data[at + 16:at + 20] = (count - 1).to_bytes(4, 'big')

        def sound_edit(data, movie):
            # The second edit list is the sound's: version 1, one entry of duration, media time and rate.
            at = data.index(b'elst', data.index(b'elst', movie) + 4)
            media_time = int.from_bytes(data[at + 20:at + 28], 'big')
            data[at + 20:at + 28] = (media_time + 480).to_bytes(8, 'big')

        for change, message in ((sample, 'changed a packet'), (roll, 'roll group does not cover'),
                                (sound_edit, 'would be -10.0 ms out of step')):
            with self.subTest(change=change.__name__), \
                    patch.object(worker.mp4_edits, 'write_join_edits', damaged(change)):
                # The edit lists are also read back against the plan, which is switched off to reach later checks.
                with patch.object(worker.mp4_edits, '_edits_match', return_value=True), \
                        patch.object(worker.mp4_edits, '_unchanged_parts', return_value=[]) if change is roll \
                        else contextlib.nullcontext():
                    self.assertIn(message, self.refused(clips, f'bad-{change.__name__}.mp4'))
        self.assertEqual(list(self.folder.glob('.meedya-join-*')), [])

    def test_unequal_decode_delays_stop_a_join_before_it_is_published(self):
        """R2 (4.12, test 6): without the rebuild, the checks refuse the file the export gives."""
        def kept(times, parts):
            decode, clock = [], 0
            for _, duration in times:
                decode.append(clock)
                clock += duration
            # The export's own tables, with the edits on its own picture times.
            return {'stts': worker.mp4_edits._merged((1, duration) for _, duration in times),
                    'offsets': [shown - at for (shown, _), at in zip(times, decode)],
                    'media': [media_time for _, media_time, _ in parts], 'duration': clock, 'delay': None}

        trims = [{'start': '1', 'end': '3'}] * 3
        clips = self.clips[media.H264][:3]
        with patch.object(worker.mp4_edits, 'decode_delay_tables', kept):
            self.assertIn('do not all have the same decode delay', self.refused(clips, 'r2.mp4', trims))
            with patch.object(worker.mp4_edits, '_check_decode_delay'):
                self.assertRegex(self.refused(clips, 'r2-shown.mp4', trims),
                                 r'FFmpeg-based players would show section \d -?\d+\.\d ms from')
        self.join(clips, 'r2-rebuilt.mp4', trims)

    def test_a_clip_whose_sound_stops_early_is_refused_by_name_before_the_export(self):
        clips = list(self.clips[media.H264])
        clips[1] = media.make_clip(self.folder / 'short-sound.mp4', media.H264, 1, sound_seconds=3.8)
        for extension in ('.mp4', '.mov'):
            with self.subTest(extension=extension), patch.object(worker, 'remux') as export:
                reason = self.refused(clips, f'short{extension}')
                self.assertRegex(reason, r'because the sound of clip 2 \(short-sound\.mp4\) stops 1[56]\d ms before '
                                         r'its pictures do, longer than its last picture is shown \(33 ms\)\.')
                export.assert_not_called()
        self.assertEqual(list(self.folder.glob('.meedya-join-*')), [])

    def ac3_clips(self):
        return [media.make_clip(self.folder / f'ac3-{n}.mp4', media.H264, n, codec='ac3') for n in range(4)]

    CUES = ((0, 800), (1200, 1900), (2100, 2700), (3300, 4000))

    def check_text(self, output, cues, chapters):
        """Subtitles and chapters, in seconds, and the movie's own chapter list, as the plan wants them."""
        found = json.loads(media.run(worker.tool('ffprobe'), '-v', 'error', '-show_chapters', '-select_streams', 's',
                                     '-show_packets', '-show_entries', 'packet=pts_time,duration_time,size', '-of',
                                     'json', output))
        shown = [(float(p['pts_time']), float(p['duration_time'])) for p in found.get('packets', [])
                 if int(p['size']) > 2]
        self.assertEqual(len(shown), len(cues), shown)
        for (start, length), (begin, end) in zip(shown, cues):
            self.assertAlmostEqual(start, begin, delta=0.001, msg=shown)
            self.assertAlmostEqual(start + length, end, delta=0.001, msg=shown)
        held = [(c['tags']['title'], float(c['start_time']), float(c['end_time'])) for c in found['chapters']]
        self.assertEqual([title for title, _, _ in held], [title for title, _, _ in chapters])
        for (_, start, end), (_, begin, finish) in zip(held, chapters):
            self.assertAlmostEqual(start, begin, delta=0.001, msg=held)
            self.assertAlmostEqual(end, finish, delta=0.001, msg=held)
        with Path(output).open('rb') as file:
            movie = dict(worker.library.mp4_movie_index(file)[2])
        listed = dict(worker.library.atoms(movie.get(b'udta', b''))).get(b'chpl')
        if chapters and output.suffix == '.mp4':
            self.assertIsNotNone(listed)
        if listed is not None:
            starts = [start / 10_000_000 for start, _ in worker.mp4_edits.nero_chapters(listed)[1]]
            self.assertEqual(len(starts), len(chapters))
            for start, (_, begin, _) in zip(starts, chapters):
                self.assertAlmostEqual(start, begin, delta=0.001)

    def text_clips(self, name, kind, sound, last_chapter_end):
        clips = []
        for number in range(3):
            base = media.make_clip(self.folder / f'{name}-base-{number}.mp4', kind, number, sound=sound)
            chapters = [(0, 1500, f'C{number}.0'), (1500, 2500, f'C{number}.1'),
                        (2500, last_chapter_end, f'C{number}.2')] if last_chapter_end else []
            cues = [(start, end, f'cue {number}.{i}') for i, (start, end) in enumerate(self.CUES)]
            clips.append(media.add_text(base, self.folder / f'{name}-{number}.mkv', cues, chapters))
        return clips

    def check_apple_chapters(self, output, chapters):
        found = apple_check.chapters(output)
        self.assertEqual([name for _, _, name in found], [name for name, _, _ in chapters])
        for (start, end, _), (_, begin, finish) in zip(found, chapters):
            self.assertAlmostEqual(start, begin, delta=0.001)
            self.assertAlmostEqual(end, finish, delta=0.001)

    def test_subtitles_and_chapters_follow_their_pictures_in_whole_clips(self):
        # Each clip's sound leaves a gap of about 20 ms between its last chapter and the next clip's first (#81).
        clips = self.text_clips('text', media.H264, True, 4000)
        # Each later section starts 32 ms after the pictures before it end, while that sound ends.
        starts = (0, 4.032, 8.064)
        cues = [(at + start / 1000, at + end / 1000) for at in starts for start, end in self.CUES]
        chapters = [(f'C{n}.{i}', starts[n] + start, starts[n + 1] if end == 4 and n < 2 else starts[n] + end)
                    for n in range(3) for i, (start, end) in enumerate(((0, 1.5), (1.5, 2.5), (2.5, 4)))]
        for extension in ('.mp4', '.mov'):
            with self.subTest(extension=extension):
                output, text = self.join(clips, f'text-whole{extension}')
                self.assertIn('lined up and checked at the start of each of 3 section(s)', text)
                self.assertIn(f'{extension[1:].upper()} cannot hold a gap between chapters, so 2 chapter(s) now end '
                              'where the next one starts: chapter 3 “C0.2” (a gap of 0.021 s closed); chapter 6 '
                              '“C1.2” (a gap of 0.021 s closed).', text)
                self.check_text(output, cues, chapters)
                self.check_apple_chapters(output, chapters)

    def test_subtitles_and_chapters_follow_their_pictures_in_trimmed_clips(self):
        # With sound, a trimmed join needs both #125 (no chapter before its picture) and #81.
        for sound in (True, False):
            clips = self.text_clips(f'trimmed-{sound}', media.H264, sound, 4000)
            for extension in ('.mp4', '.mov'):
                with self.subTest(sound=sound, extension=extension):
                    output, text = self.join(clips, f'text-trim-{sound}{extension}',
                                             [{'start': '1', 'end': '3'}] * 3)
                    self.assertIn('lined up and checked at the start of each of 3 section(s)', text)
                    self.assertEqual('cannot hold a gap between chapters' in text, sound)
                    starts = [float(start) for start in self.plan['starts']]
                    self.assertEqual(starts, [0, 2.048, 4.096] if sound else [0, 2, 4])
                    cues = [(at + start, at + end) for at in starts for start, end in ((0.2, 0.9), (1.1, 1.7))]
                    chapters = [(f'C{n}.{i}', starts[n] + start,
                                 starts[n + 1] if end == 2 and n < 2 else starts[n] + end)
                                for n in range(3)
                                for i, (start, end) in enumerate(((0, 0.5), (0.5, 1.5), (1.5, 2)))]
                    self.check_text(output, cues, chapters)
                    self.check_apple_chapters(output, chapters)

    def test_a_wrong_time_in_the_chapter_track_stops_the_join(self):
        clips = self.text_clips('wrong-track', media.H264, True, 4000)
        for number, clip in enumerate(clips):
            # Without subtitles, the only text track in the export is the chapter track.
            clips[number] = media.add_text(clip.with_name(f'wrong-track-base-{number}.mp4'),
                                           clip.with_name(f'wrong-chapters-{number}.mkv'),
                                           chapters=[(0, 1500, 'a'), (1500, 4000, 'b')])
        real = worker.mp4_edits.retime_text_track

        def late(*arguments):
            timing = real(*arguments)
            durations = [each for count, each in timing['runs'] for _ in range(count)]
            shift = timing['rate'] // 100
            durations[0] += shift
            durations[1] -= shift
            return dict(timing, runs=[(1, each) for each in durations])

        with patch.object(worker.mp4_edits, 'retime_text_track', side_effect=late):
            reason = self.refused(clips, 'wrong-track.mp4')
        self.assertIn('the chapters are not where the pictures moved them', reason)

    def test_subtitles_follow_trimmed_hevc_sections_with_sound(self):
        clips = self.text_clips('hevc-text', media.HEVC, True, None)
        output, text = self.join(clips, 'text-hevc.mp4', [{'start': '1', 'end': '3'}] * 3)
        self.assertIn('lined up and checked at the start of each of 3 section(s)', text)
        starts = [float(start) for start in self.plan['starts']]
        tables = [worker.read_clip_packets(clip) for clip in clips]
        cues = []
        for start, table in zip(starts, tables):
            _, begin, _ = worker.plan_clip_trim(table, 0, Fraction(1), Fraction(3), quicktime=True)
            cues += [(start + cue / 1000 - float(begin), start + end / 1000 - float(begin))
                     for cue, end in self.CUES if cue / 1000 >= float(begin) and end / 1000 <= 3]
        self.check_text(output, cues, [])

    def test_a_cut_places_its_chapters_on_its_pictures(self):
        """#125: sound kept from before the cut comes first, so the first picture is not at 0."""
        clips = self.text_clips('placed', media.H264, True, 4000)
        for quicktime in (True, False):
            with self.subTest(quicktime=quicktime), tempfile.TemporaryDirectory(dir=self.folder) as folder:
                parts, movies = [], []
                for number, clip in enumerate(clips):
                    with patch('sys.stdout', new_callable=io.StringIO):
                        part, movie = worker.trim_join_clip(
                            clip, worker.join_probe(clip), Fraction(1), Fraction(3), Path(folder, str(number)),
                            quicktime=quicktime, first_section=number == 0)
                    parts.append(part)
                    movies.append(movie)
                    # Chapters do not move the part's timeline: its first picture stays at 0.
                    first = media.first_picture_time(part)
                    self.assertAlmostEqual(float(first), 0, delta=0.001)
                    starts = [Fraction(chapter['start_time']) for chapter in worker.join_probe(part)['chapters']]
                    for found, wanted in zip(starts, (0, Fraction(1, 2), Fraction(3, 2))):
                        self.assertAlmostEqual(float(found - first), float(wanted), delta=0.001)
                output = Path(folder, 'joined.mkv')
                baseline = [worker.join_track_signature(track) for track in movies[0]['streams']]
                with patch('sys.stdout', new_callable=io.StringIO):
                    worker.append_join_clips(parts, output, None, movies, None)
                    plan = worker.verify_join_output(parts, output, movies, baseline, Path(folder),
                                                     restore_chapters=2)
                self.assertEqual(len(plan), 9)
                self.assertGreaterEqual(Fraction(worker.join_probe(output)['chapters'][0]['start_time']), 0)

    def test_chapters_that_cannot_be_checked_fall_back_to_the_plain_export(self):
        clips = self.text_clips('refused', media.H264, True, 4000)
        with patch.object(worker.mp4_edits, 'retime_nero', side_effect=lambda box, moved: box):
            reason = self.refused(clips, 'refused.mp4')
        self.assertRegex(reason, 'the chapters? (list in the movie is not where the pictures moved it|'
                                 'are not where the pictures moved them)')

    def test_other_sound_across_a_join_point_is_still_refused(self):
        clips = [media.make_clip(self.folder / f'alac-{n}.mp4', media.H264, n, codec='alac') for n in range(2)]
        with patch.object(worker, 'remux') as export:
            reason = self.refused(clips, 'alac.mp4')
        export.assert_not_called()
        self.assertIn('because clip 1 (alac-0.mp4) has ALAC sound, which this app cannot yet line up in MP4 or '
                      'MOV.', reason)

    def test_ac3_packets_must_each_hold_one_frame(self):
        clip = self.ac3_clips()[0]
        track = worker.probe(clip)['streams'][1]
        self.assertEqual(worker.ac3_frame_length(clip, track), 1536)
        for told in ('stream|nb_read_packets=2\nframe|nb_samples=1536\n',
                     'frame|nb_samples=1536\nframe|nb_samples=256\nstream|nb_read_packets=2\n', ''):
            with self.subTest(told=told), patch.object(worker, 'run', return_value=told), \
                    self.assertRaisesRegex(ValueError, 'do not each hold 1536 samples'):
                worker.ac3_frame_length(clip, track)

    def test_messages_in_the_videos_own_packets_are_kept(self):
        clips = []
        for number in range(2):
            path = self.folder / f'messages-{number}.mp4'
            # A decoder buffer model makes x265 write a timing message with every picture.
            media.run(media.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i',
                      f'testsrc2=s=320x180:r=30:d=2,hue=h={number * 67}', '-vf',
                      'setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709,format=yuv420p',
                      '-c:v', 'libx265', '-tag:v', 'hvc1', '-x265-params',
                      'log-level=none:keyint=30:min-keyint=30:scenecut=0:hrd=1:vbv-maxrate=2000:vbv-bufsize=2000',
                      path)
            self.assertGreater(worker.sei_packet_count(path, 0), 0)
            clips.append(path)
        output, text = self.join(clips, 'messages.mp4')
        self.assertIn('also carries messages of its own', text)
        coverage = worker.setup_coverage(output, 0)
        self.assertEqual((coverage['vps'], coverage['sps'], coverage['pps']), (0, 0, 0))
        # Apart from SEI, every packet's units are the source's.
        def bare(path):
            return set(worker.packet_framehashes(path, 0, worker.HEVC_SETUP_AND_SEI_REMOVAL))

        self.assertEqual(bare(output), bare(clips[0]) | bare(clips[1]))
        # Only keyframes gained anything (the copied setup-data messages): every other packet, with its own
        # messages, is stored exactly as in its source.
        keyframes = sum(worker.setup_coverage(clip, 0)['keyframes'] for clip in clips)
        stored = set(self.stored_video(output))
        had = [digest for clip in clips for digest in self.stored_video(clip)]
        self.assertLessEqual(sum(digest not in stored for digest in had), keyframes)

    def test_an_export_that_keeps_copied_messages_is_refused(self):
        clips = self.clips[media.HEVC][:2]
        with patch.object(worker, 'HEVC_SETUP_AND_SEI_REMOVAL', worker.HEVC_SETUP_REMOVAL), \
                patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO), \
                patch.object(worker, 'report_failure') as failed, self.assertRaises(SystemExit):
            worker.run_join_job({'sources': list(map(str, clips)), 'destination': str(self.folder / 'sei.mp4')})
        self.assertIn('still carries the messages', str(failed.call_args.args[1]))
        self.assertFalse((self.folder / 'sei.mp4').exists())

    def test_hevc_without_sound_keeps_the_sources_own_packets(self):
        clips = []
        for number in range(3):
            path = self.folder / f'quiet-{number}.mov'
            media.run(media.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i',
                      f'testsrc2=s=320x180:r=30:d=2,hue=h={number * 67}', '-vf',
                      'setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709,format=yuv420p',
                      '-c:v', 'libx265', '-tag:v', 'hvc1', '-x265-params',
                      'log-level=none:keyint=30:min-keyint=30:scenecut=0:info=0', path)
            clips.append(path)

        def packets(path):
            return [p['data_hash'] for p in worker.mp4_edits._packets(worker.tool('ffprobe'), path, True)]

        for extension in ('.mp4', '.mov'):
            with self.subTest(extension=extension):
                output, text = self.join(clips, f'quiet{extension}')
                self.assertIn('setup data inside the video', text)
                coverage = worker.setup_coverage(output, 0)
                self.assertEqual((coverage['vps'], coverage['sps'], coverage['pps']), (0, 0, 0))
                self.assertEqual(packets(output), [digest for clip in clips for digest in packets(clip)])

    def test_a_joined_file_with_changed_end_padding_is_refused(self):
        clips = self.clips[media.H264][:2]
        parts, movies = worker.stage_for_append(clips, list(clips), [worker.join_probe(c) for c in clips],
                                                Path(tempfile.mkdtemp(dir=self.folder)))
        output = self.folder / 'padding.mkv'
        worker.append_join_clips(parts, output, shutil.which('mkvmerge'), movies)
        check = Path(tempfile.mkdtemp(dir=self.folder))
        primed = {}
        worker.verify_join_packets(parts, output, movies, check, primed)
        # The second section arrived without its start skip, which is allowed and reported.
        self.assertEqual(primed, {(1, 1): 1024})
        data = bytearray(output.read_bytes())
        # Matroska's DiscardPadding element holds the end padding in nanoseconds. Halve the last one.
        at = data.rfind(b'\x75\xa2')
        length = data[at + 2] & 0x7f
        value = int.from_bytes(data[at + 3:at + 3 + length], 'big')
        self.assertGreater(value, 0)
        data[at + 3:at + 3 + length] = (value // 2).to_bytes(length, 'big')
        bad = self.folder / 'padding-changed.mkv'
        bad.write_bytes(data)
        with self.assertRaisesRegex(ValueError, 'priming or end padding'):
            worker.verify_join_packets(parts, bad, movies, check)

    def test_added_setup_data_is_checked_against_the_source(self):
        clip = self.clips[media.HEVC][0]
        self.assertFalse(worker.setup_is_complete(worker.setup_coverage(clip, 0)))
        after = worker.add_inband_setup(clip, self.folder / 'inband', 0)
        self.assertTrue(worker.setup_is_complete(worker.setup_coverage(after, 0)))
        # A copy that gained nothing is refused.
        plain = self.folder / 'plain.mkv'
        media.run(media.FFMPEG, '-v', 'error', '-i', clip, '-c', 'copy', plain)
        with self.assertRaisesRegex(ValueError, 'lack their setup data'):
            worker.verify_inband_setup(clip, plain, 0)
        # So is another clip's video.
        other = worker.add_inband_setup(self.clips[media.HEVC][1], self.folder / 'other', 0)
        with self.assertRaisesRegex(ValueError, 'Adding setup data'):
            worker.verify_inband_setup(clip, other, 0)
        # And setup data that is not the one the source holds.
        stored = bytearray(worker.video_extradata(clip, 0))
        units = worker.hvcc_units(bytes(stored))
        last = next(unit for kind, unit in units if kind == 34)
        stored[stored.index(last) + len(last) - 1] ^= 1
        with patch.object(worker, 'video_extradata', return_value=bytes(stored)), \
                self.assertRaisesRegex(ValueError, 'the source does not hold'):
            worker.verify_inband_setup(clip, after, 0)


@unittest.skipUnless(media.has_encoder('libx265') and media.has_encoder('libx264') and shutil.which('mkvmerge'),
                     'needs FFmpeg with x264 and x265, and MKVToolNix')
class FallbackTests(unittest.TestCase):
    """Fallback levels 1 and 2 (docs/plans/exact-starts.md 4.4), with injected failures. The method is set here, on
    clips of either kind, and for level 2 the cut itself is made at the keyframe. test_exact_sections.py makes real
    re-compressed starts.
    """

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.clips = {kind: [media.make_clip(cls.folder / f'{kind}-{n}{extension}', kind, n, seconds=2)
                            for n in range(2)]
                     for kind, extension in ((media.H264, '.mp4'), (media.HEVC, '.mov'))}

    def join(self, clips, name, patches=(), cuts=True, recompress=True, fails=False):
        """Join the clips, the second starting between keyframes. cuts says the re-compressed cut succeeds.
        Returns what was printed and, for each attempt, its folder, its methods and the folders then there.
        """
        output = self.folder / name
        job = {'sources': list(map(str, clips)), 'destination': str(output),
               'trims': [{}, {'start': '1.2'}]}
        choice = {'method': 'recompress', 'wanted': 36, 'first_key': 30, 'frames': 24}
        real_trim, real_build, attempts = worker.trim_join_clip, worker.build_join, []

        def trim(*arguments, **named):
            if cuts and named.get('method') == 'recompress':
                named['method'] = 'keyframe'
            return real_trim(*arguments, **named)

        def build(sources, movies, trims, methods, folder, plan, early):
            attempts.append((folder.name, list(methods), sorted(path.name for path in folder.parent.iterdir())))
            return real_build(sources, movies, trims, methods, folder, plan, early)

        patches = [patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)),
                   patch.object(worker, 'close_run_log'), patch.object(worker, 'build_join', build),
                   patch.object(worker, 'trim_join_clip', trim), patch.object(worker, 'report_failure'), *patches]
        if recompress:
            patches.append(patch.object(worker, 'join_start_choices', return_value=[None, choice]))
        for each in patches:
            each.start()
        with patch('sys.stdout', new_callable=io.StringIO) as printed:
            try:
                worker.run_join_job(job)
            except SystemExit:
                if not fails:
                    self.fail(printed.getvalue()[-3000:])
            else:
                self.assertFalse(fails, 'the join was saved')
            finally:
                for each in reversed(patches):
                    each.stop()
        self.assertEqual(output.exists(), not fails)
        self.assertEqual(list(self.folder.glob('.meedya-join-*')), [])
        return printed.getvalue(), attempts

    def once(self, name, error):
        """A patch that makes the named function fail the first time it is called, and then work as usual."""
        real, calls = getattr(worker, name), []

        def failing(*arguments, **named):
            calls.append(arguments)
            if len(calls) == 1:
                raise error
            return real(*arguments, **named)

        return patch.object(worker, name, failing)

    def notice(self, reason, clip='h264-1.mp4'):
        return (f'Clip 2 ({clip}): this section starts 6 frame(s) early, at keyframe 31. The join with exact starts '
                f'was checked and FAILED ({reason}), so every such section starts at its keyframe.'
                + worker.early_frames_note(1, 6) + ' The cause may lie elsewhere in the join.')

    def check_second_attempt(self, text, attempts, reason, clip='h264-1.mp4'):
        self.assertEqual([(name, methods) for name, methods, _ in attempts],
                         [('attempt-1', ['keyframe', 'recompress']), ('attempt-2', ['keyframe', 'keyframe'])])
        # The first attempt's files are gone before the second begins.
        self.assertNotIn('attempt-1', attempts[1][2])
        # The notice is given when it happens and again with the completion message.
        self.assertEqual(text.count(self.notice(reason, clip)), 2, text[-3000:])
        self.assertLess(text.index('Joined and verified'), text.rindex(self.notice(reason, clip)))

    def test_a_failed_append_makes_the_join_again(self):
        text, attempts = self.join(self.clips[media.H264], 'append.mkv',
                                   [self.once('append_join_clips', RuntimeError('injected append failure.'))])
        self.check_second_attempt(text, attempts, 'injected append failure')
        self.assertNotIn('FFmpeg stream copy', text)

    def test_a_failed_check_makes_the_join_again(self):
        for extension in ('.mkv', '.mp4'):
            with self.subTest(extension=extension):
                text, attempts = self.join(self.clips[media.H264], f'checked{extension}',
                                           [self.once('verify_join_output', ValueError('injected check failure'))])
                self.check_second_attempt(text, attempts, 'injected check failure')
                self.assertNotIn('FFmpeg stream copy', text)

    def test_failed_setup_data_makes_the_join_again_and_is_staged_again(self):
        real, folders = worker.add_inband_setup, []

        def failing(before, folder, video_index):
            folders.append(folder)
            if len(folders) == 1:
                raise ValueError('injected setup failure')
            return real(before, folder, video_index)

        text, attempts = self.join(self.clips[media.HEVC], 'setup.mkv', [patch.object(worker, 'add_inband_setup',
                                                                                      failing)])
        self.check_second_attempt(text, attempts, 'injected setup failure', 'hevc-1.mov')
        self.assertNotIn('FFmpeg stream copy', text)
        self.assertEqual({folder.parent.name for folder in folders}, {'attempt-1', 'attempt-2'})

    def test_a_reorder_the_forecast_missed_never_reaches_ffmpeg_with_a_recompressed_start(self):
        first, second = self.clips[media.H264]
        turned = self.folder / 'turned.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', second, '-map', '0:a', '-map', '0:v', '-c',
                  'copy', '-fflags', '+bitexact', turned)
        used, real = [], worker.append_join_clips

        def appended(sources, output, mkvmerge, *others):
            used.append((output.parent.name, bool(mkvmerge)))
            return real(sources, output, mkvmerge, *others)

        text, attempts = self.join([first, turned], 'turned.mkv', [patch.object(worker, 'append_join_clips',
                                                                                appended),
                                                                   patch.object(worker, 'forecast_reordered',
                                                                                return_value=False)])
        self.assertEqual(used, [('attempt-2', False)])
        self.check_second_attempt(text, attempts, 'A section that starts with re-compressed pictures cannot be '
                                  'joined by FFmpeg (docs/plans/exact-starts.md 4.3.6)', 'turned.mp4')

    def test_a_cut_that_fails_falls_back_on_its_own(self):
        real, folders = worker.trim_join_clip, []

        def seen(source, movie, start, end, folder, *others, **named):
            folders.append((folder.name, named['method']))
            return real(source, movie, start, end, folder, *others, **named)

        def failing(*arguments, **named):
            if named['method'] == 'recompress':
                seen_only(*arguments, **named)
                raise ValueError('injected cut failure')
            return seen(*arguments, **named)

        def seen_only(source, movie, start, end, folder, *others, **named):
            folders.append((folder.name, named['method']))

        with patch.object(worker, 'trim_join_clip', failing):
            text, attempts = self.join(self.clips[media.H264], 'level-1.mkv', cuts=False)
        self.assertEqual(folders, [('cut-1', 'recompress'), ('cut-1-keyframe', 'keyframe')])
        self.assertEqual([name for name, _, _ in attempts], ['attempt-1'])
        # Here the clip's own cut failed, so the notice is about that clip.
        self.assertEqual(text.count('Clip 2 (h264-1.mp4): the exact start was checked and FAILED (injected cut failure), '
                                    'so it starts 6 frame(s) early, at keyframe 31.' + worker.early_frames_note(1, 6)
                                    + ' The rest of the join was checked as usual.'), 2)

    def test_a_second_failure_publishes_nothing(self):
        text, attempts = self.join(
            self.clips[media.H264], 'twice.mkv',
            [patch.object(worker, 'verify_join_output', side_effect=ValueError('always'))], fails=True)
        self.assertEqual([name for name, _, _ in attempts], ['attempt-1', 'attempt-2'])
        # The second attempt has no re-compressed start, so FFmpeg's joining is allowed there.
        self.assertEqual(text.count('Appending with FFmpeg stream copy'), 1)

    def test_without_a_recompressed_start_a_failure_ends_the_join_as_before(self):
        text, attempts = self.join(
            self.clips[media.H264], 'plain.mkv',
            [patch.object(worker, 'verify_join_output', side_effect=ValueError('always'))], recompress=False,
            fails=True)
        self.assertEqual([name for name, _, _ in attempts], ['attempt-1'])
        self.assertEqual(text.count('Appending with FFmpeg stream copy'), 1)
        self.assertNotIn('exact start', text)

    def test_stop_is_never_caught(self):
        for name in ('trim_join_clip', 'stage_for_append', 'append_join_clips', 'verify_join_output'):
            with self.subTest(stopped_in=name):
                stopped = patch.object(worker, name, side_effect=worker.job_control.Cancelled())
                real_build, attempts = worker.build_join, []

                def build(*arguments):
                    attempts.append(arguments[4].name)
                    return real_build(*arguments)

                job = {'sources': list(map(str, self.clips[media.H264])),
                       'destination': str(self.folder / f'stop-{name}.mkv'), 'trims': [{}, {'start': '1.2'}]}
                choice = {'method': 'recompress', 'wanted': 36, 'first_key': 30, 'frames': 24}
                with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                        patch.object(worker, 'close_run_log'), patch.object(worker, 'build_join', build), \
                        patch.object(worker, 'join_start_choices', return_value=[None, choice]), stopped, \
                        patch('sys.stdout', new_callable=io.StringIO), \
                        self.assertRaises(worker.job_control.Cancelled):
                    # The cut is real for the later stages, so it is asked for the keyframe.
                    if name == 'trim_join_clip':
                        worker.run_join_job(job)
                    else:
                        real = worker.trim_join_clip
                        with patch.object(worker, 'trim_join_clip',
                                          lambda *a, **k: real(*a, **dict(k, method='keyframe'))):
                            worker.run_join_job(job)
                self.assertEqual(attempts, ['attempt-1'])
                self.assertFalse((self.folder / f'stop-{name}.mkv').exists())
                self.assertEqual(list(self.folder.glob('.meedya-join-*')), [])


@unittest.skipUnless(media.has_encoder('libx265') and media.has_encoder('libx264') and shutil.which('mkvmerge')
                     and media.has_encoder('aac_at') and apple_check.SWIFTC,
                     'FFmpeg with x264, x265 and Apple AAC, MKVToolNix and swiftc are needed')
class SoundPositionTests(unittest.TestCase):
    """Where each section's pictures and sound are in MP4 and MOV joins (docs/plans/exact-starts.md 4.12, test 2).

    Three readings: AVFoundation, FFmpeg by timestamps, and FFmpeg's sound decoded as one run. In each, every
    section's first picture must be where the layout planned it, and every burst of sound must sit against that
    picture as it does in the source, read the same way.
    """

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.made = {}

    def clips(self, container, kind, codec):
        key = container, kind, codec
        if key not in self.made:
            extension = 'mov' if codec == 'pcm' else 'mp4'
            clips = [media.make_clip(self.folder / f'{kind}-{codec}-{n}.{extension}', kind, n, codec=codec,
                                     bursts=True) for n in range(3)]
            if container == '.mkv':
                copies = [clip.with_name(f'{clip.stem}-copy.mkv') for clip in clips]
                for clip, copy in zip(clips, copies):
                    media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', clip, '-c', 'copy', copy)
                self.made[key] = copies, clips
            else:
                self.made[key] = clips, clips
        return self.made[key]

    def join(self, clips, name, trim):
        output = self.folder / name
        job = {'sources': list(map(str, clips)), 'destination': str(output)}
        if trim:
            job['trims'] = trim if isinstance(trim, list) else [{'start': '1', 'end': '3'}] * len(clips)
        real, planned = worker.mp4_edits.write_join_edits, {}

        def written(*arguments):
            planned.update(real(*arguments))
            return planned

        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch.object(worker.mp4_edits, 'write_join_edits', written), \
                patch('sys.stdout', new_callable=io.StringIO) as printed:
            try:
                worker.run_join_job(job)
            except SystemExit:
                self.fail(printed.getvalue()[-3000:])
        text = printed.getvalue()
        self.assertIn(f'lined up and checked at the start of each of {len(clips)} section(s)', text)
        return output, planned, text

    def readings(self, path, rate, apple):
        """{reading: (picture hashes, picture times, [(time, level)] of the bursts)}."""
        result = {}
        times = media.picture_times(path)
        hashes = media.picture_hashes(path)
        result['by time'] = hashes, times, media.burst_places(media.timed_sound(path, rate), rate)
        samples, start = media.one_run_sound(path, rate)
        result['one run'] = hashes, times, media.burst_places(samples, rate, start)
        if apple:
            pictures, samples = apple_check.decode(path, rate)
            result['Apple'] = ([whole for _, whole, _ in pictures], [time for time, _, _ in pictures],
                               media.burst_places(samples, rate))
        return result

    def check(self, clips, references, output, planned, rate, trim, apple=True, tracks=('Apple', 'by time', 'one run'),
              rounded=False, sections=None, joined=()):
        # sections gives each section's first picture and number of pictures, where they are not those of a cut at
        # 1 to 3 s. joined names the readings whose sound is not checked within 30 ms after a join (see below).
        # rounded: the sources are Matroska, which keeps their times to the millisecond only (E16 g).
        found = self.readings(output, rate, apple)
        wanted = {reading: [] for reading in found}
        total, worst = 0, {}
        sources = []
        for number, (clip, reference) in enumerate(zip(clips, references)):
            table = worker.read_clip_packets(clip)
            video = next(t['index'] for t in worker.join_probe(clip)['streams'] if t['codec_type'] == 'video')
            shown = sorted(packet['pts'] for packet in table[video])
            first, count = 0, len(shown)
            if sections:
                first, count = sections[number]
            elif trim:
                kept, begin, _ = worker.plan_clip_trim(table, video, Fraction(1), Fraction(3), quicktime=True)
                first, count = shown.index(begin + shown[0]), len(kept[video])
            sources.append((self.readings(reference, rate, apple), first, count))
        for number, ((source, first, count), start) in enumerate(zip(sources, planned['starts']), 1):
            for reading, (hashes, times, bursts) in found.items():
                original_hashes, original_times, original = source[reading]
                wanted[reading] += original_hashes[first:first + count]
                self.assertAlmostEqual(times[total], float(start), delta=0.001,
                                       msg=f'{reading}: section {number} pictures')
                if reading not in tracks:
                    continue
                begins, ends = original_times[first], original_times[first] + count * float(
                    (original_times[-1] - original_times[0]) / (len(original_times) - 1))
                expected = [(float(start) + time - begins, level) for time, level in original
                            if begins <= time < ends - 0.002]
                self.assertGreater(len(expected), 5)
                for time, level in expected:
                    if reading in joined and number > 1 and time - float(start) < 0.03:
                        continue
                    near = min(bursts, key=lambda burst: abs(burst[0] - time))
                    lag = near[0] - time
                    self.assertLessEqual(abs(near[1] - level), 1, f'{reading}: section {number} sound damaged')
                    limit = 2 / rate + 1e-6 if reading == 'Apple' and not rounded else 0.001
                    self.assertLessEqual(abs(lag), limit,
                                         f'{reading}: section {number} sound {lag * 1000:.3f} ms at {time:.3f} s')
                    worst[reading] = max(worst.get(reading, 0), abs(lag))
            total += count
        for reading, (hashes, _, _) in found.items():
            self.assertEqual(hashes, wanted[reading], f'{reading}: pictures')
        return worst

    # (container of the sources, video, sound, trimmed, outputs)
    CASES = (('.mp4', media.H264, 'aac', False, ('.mp4', '.mov')),
             ('.mp4', media.H264, 'aac', True, ('.mp4', '.mov')),
             ('.mp4', media.HEVC, 'aac', False, ('.mov',)),
             ('.mp4', media.HEVC, 'aac', True, ('.mov',)),
             ('.mp4', media.H264, 'aac_at', False, ('.mp4',)),
             ('.mp4', media.H264, 'ac3', False, ('.mp4', '.mov')),
             ('.mp4', media.H264, 'ac3', True, ('.mp4', '.mov')),
             ('.mp4', media.H264, 'eac3', False, ('.mp4',)),
             ('.mp4', media.H264, 'eac3', True, ('.mp4',)),
             ('.mp4', media.H264, 'pcm', False, ('.mov',)),
             ('.mp4', media.H264, 'pcm', True, ('.mov',)),
             # AVFoundation lists no sound track in these MP3 files, the sources included (E17 i), so MP3 sound is
             # measured in FFmpeg only. Whole clips are #129.
             ('.mp4', media.H264, 'mp3', False, ('.mp4', '.mov')),
             ('.mp4', media.H264, 'mp3', True, ('.mp4', '.mov')),
             ('.mkv', media.H264, 'aac', False, ('.mp4',)),
             ('.mkv', media.H264, 'aac', True, ('.mp4',)))

    def test_every_section_is_in_step_in_all_three_readings(self):
        for container, kind, codec, trim, outputs in self.CASES:
            clips, references = self.clips(container, kind, codec)
            for extension in outputs:
                with self.subTest(source=container, kind=kind, sound=codec, trim=trim, output=extension):
                    output, planned, text = self.join(clips, f'{container[1:]}-{kind}-{codec}-{trim}{extension}', trim)
                    self.assertNotIn('start offset changed', text)
                    self.assertNotIn('runs longer than the others', text)
                    tracks = ('by time', 'one run') if codec == 'mp3' else ('Apple', 'by time', 'one run')
                    worst = self.check(clips, references, output, planned, media.KINDS[kind][1], trim,
                                       rounded=container == '.mkv', tracks=tracks)
                    self.assertEqual(set(worst), set(tracks))

    def test_sound_ending_before_the_last_picture_does_ends_that_picture_early(self):
        """D-064: four seconds of sound beside 4.004 s of pictures, as at 29.97, 23.976 and 59.94 a second."""
        cases = ((Fraction(30000, 1001), 'ac3', ('.mp4', '.mov')), (Fraction(24000, 1001), 'eac3', ('.mp4',)),
                 (Fraction(60000, 1001), 'dts', ('.mp4',)))
        for rate, codec, outputs in cases:
            # D-064 is about a section whose sound packets end before its pictures do. FFmpeg 9.1 writes 4 s of AC-3 as
            # 126 packets, the last of them mostly end padding, so the sound is made 3.99 s here: 125 whole packets
            # (4.000 s), the same on 9.0.x and 9.1. The 9.1 form is tested apart, below (#362, groups A8 and B).
            clips = [media.make_clip(self.folder / f'short-{codec}-{n}.mp4', media.H264, n, codec=codec,
                                     bursts=True, picture_rate=rate,
                                     sound_seconds=media.SHORT_AC3_SECONDS if codec in ('ac3', 'eac3') else None)
                     for n in range(3)]
            count = len(media.picture_times(clips[0]))
            for output_type in outputs:
                with self.subTest(rate=rate, sound=codec, output=output_type):
                    output, planned, text = self.join(clips, f'short-{codec}-end{output_type}', False)
                    # Four seconds of sound end this long before the pictures do.
                    short = count / rate - 4
                    self.assertEqual(short, Fraction(4, 1000))
                    for number in (1, 2):
                        self.assertIn(f'The last picture of clip {number} (short-{codec}-{number - 1}.mp4) '
                                      f'ends {math.ceil(short * 1000)} ms early', text)
                    self.assertNotIn('stays on screen', text)
                    for hold in planned['holds']:
                        self.assertAlmostEqual(float(hold), -float(short), delta=2 / planned['scale'])
                    tracks = ('Apple', 'by time', 'one run') if codec != 'dts' else ('by time', 'one run')
                    worst = self.check(clips, clips, output, planned, 48000, False, tracks=tracks,
                                       sections=[(0, count)] * 3)
                    self.assertEqual(set(worst), set(tracks))

    def test_end_padding_that_the_encoder_marks_is_counted_as_sound_and_said(self):
        """#362 group A8, as it is today: a join into MP4 or MOV places a section's sound by its whole packets, so the
        end padding that FFmpeg 9.1 marks on a track's last AC-3 packet (1,280 samples for 4 s) is played at each join
        and the last picture stays on screen that long. Sound and pictures stay in step, and the Run Log says so. Where
        the clips carry no end padding (FFmpeg 9.0.x), D-064's "ends 4 ms early" is said instead. Playing the padding
        is not hidden by this test: the behaviour is the open issue it names, and this pins what is true now."""
        rate = Fraction(30000, 1001)
        clips = [media.make_clip(self.folder / f'padded-{n}.mp4', media.H264, n, codec='ac3', bursts=True,
                                 picture_rate=rate) for n in range(3)]
        padding = worker.last_end_padding(clips[0], 1)[1]
        count = len(media.picture_times(clips[0]))
        output, planned, text = self.join(clips, 'padded-end.mp4', False)
        if padding > 1000:
            self.assertRegex(text, r'stays on screen for up to \d+ ms while its sound ends')
            self.assertNotIn('ends 4 ms early', text)
        else:
            self.assertIn('ends 4 ms early', text)
        worst = self.check(clips, clips, output, planned, 48000, False, tracks=('Apple', 'by time', 'one run'),
                           sections=[(0, count)] * 3)
        self.assertEqual(set(worst), {'Apple', 'by time', 'one run'})

    def test_a_join_made_by_ffmpeg_is_in_step_too(self):
        """#108 and #117: without MKVToolNix, AAC joins from MKV sources now reach MP4."""
        real = worker.find_tool
        clips, references = self.clips('.mkv', media.H264, 'aac')
        with patch.object(worker, 'find_tool',
                          side_effect=lambda name, where: None if name == 'mkvmerge' else real(name, where)):
            output, planned, text = self.join(clips, 'ffmpeg-path.mp4', False)
        self.assertIn('Appending with FFmpeg stream copy', text)
        self.check(clips, references, output, planned, 48000, False, rounded=True)

    def test_a_longer_aac_track_gets_its_own_edits_beside_ac3(self):
        """4.12, test 3, with the tracks in both orders."""
        aac, _ = self.clips('.mp4', media.H264, 'aac')
        # The AC-3 sound is made shorter than the AAC on purpose: FFmpeg 9.0.x did it by losing the end of the sound.
        ac3 = [media.make_clip(self.folder / f'short-ac3-{n}.mp4', media.H264, n, codec='ac3', bursts=True,
                               sound_seconds=media.SHORT_AC3_SECONDS) for n in range(3)]
        for first, second, name in ((aac, ac3, 'aac'), (ac3, aac, 'ac3')):
            clips = [media.add_sound(one, other, self.folder / f'two-{name}-{n}.mp4')
                     for n, (one, other) in enumerate(zip(first, second))]
            with self.subTest(first=name):
                output, planned, text = self.join(clips, f'two-{name}.mp4', False)
                self.assertIn('In this join the AAC sound track runs longer than the others, so it is lined up with '
                              'edit lists.', text)
                self.assertIn('drift up to about 64 ms late by the end', text)
                # #139: the lost first frame is named in the Run Log, as the guide does.
                self.assertIn('can lose about the first fiftieth of a second of that track after each join', text)
                self.assertEqual([number for number, _ in planned['aligned']], [0 if name == 'aac' else 1])
                # Only the first track is measured. Where that is the AAC one, FFmpeg gets the first frame after each
                # join wrong (E17 e), and a player that runs the sound together hears it drift (notice J).
                self.check(clips, clips, output, planned, 48000, False, sections=[(0, 120)] * 3,
                           tracks=('Apple', 'by time') if name == 'aac' else ('Apple', 'by time', 'one run'),
                           joined=('by time',) if name == 'aac' else ())

    def lead_in_join(self, clips, name, hidden=11):
        """Sections 2 and 3 start 11 pictures after a keyframe, which a join hides (4.12, test 7)."""
        rate = media.KINDS[clips[0][1]][0]
        start = f'{float((round(rate) + hidden) / rate):.6f}'
        return self.join([clip for clip, _ in clips], name, [{}] + [{'start': start, 'end': '3'}] * 2)

    def test_lead_ins_show_exactly_the_chosen_pictures(self):
        """4.12, test 7."""
        for kind, b_frames, extension in ((media.HEVC, 0, '.mp4'), (media.HEVC, 3, '.mov'),
                                          (media.H264, 0, '.mp4'), (media.H264, 0, '.mov')):
            with self.subTest(kind=kind, b_frames=b_frames, output=extension):
                clips = [media.make_clip(self.folder / f'lead-{kind}-{b_frames}-{n}.mp4', kind, n, bursts=True,
                                         b_frames=b_frames) for n in range(3)]
                # B-frame video is not hidden automatically (notice K), so those joins choose it here.
                with patch.object(worker.exact_starts, 'reordered_pictures', return_value=False) if b_frames \
                        else contextlib.nullcontext():
                    output, planned, _ = self.lead_in_join([(clip, kind) for clip in clips],
                                                           f'lead-{kind}-{b_frames}{extension}')
                total = len(media.picture_times(clips[0]))
                sections = [(0, total)]
                for clip in clips[1:]:
                    shown = sorted(packet['pts'] for packet in worker.read_clip_packets(clip)[0])
                    kept, begin, _ = worker.plan_clip_trim(worker.read_clip_packets(clip), 0, Fraction(1),
                                                           Fraction(3))
                    sections.append((shown.index(begin + shown[0]) + 11, len(kept[0]) - 11))
                # Equal picture hashes: no hidden picture is presented, by FFmpeg or by AVFoundation. Apple's reader
                # stalls on some decodes where B-frames are hidden (E17 h), so those are read by FFmpeg only.
                apple = not b_frames
                self.check(clips, clips, output, planned, media.KINDS[kind][1], False, sections=sections,
                           apple=apple, tracks=('Apple', 'by time', 'one run') if apple else ('by time', 'one run'))


@unittest.skipUnless(media.has_encoder('libx265') and media.has_encoder('libx264') and shutil.which('mkvmerge')
                     and apple_check.SWIFTC, 'FFmpeg with x264 and x265, MKVToolNix and swiftc are needed')
class LeadInTests(unittest.TestCase):
    """Starting a section of an MP4 or MOV on a frame between keyframes, by hiding the pictures before it
    (docs/plans/exact-starts.md 4.5 and 4.12; section 5, test 2). The app's own Apple check is built and used.
    """

    # The checks of pictures and sound that SoundPositionTests uses.
    readings = SoundPositionTests.readings
    check = SoundPositionTests.check

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.helper = cls.folder / 'AppleDecodeCheck'
        subprocess.run((apple_check.SWIFTC, '-parse-as-library', '-suppress-warnings', '-module-cache-path',
                        str(cls.folder / 'cache'), str(Path(worker.__file__).with_name('apple_decode_check.swift')),
                        '-o', str(cls.helper)), check=True, capture_output=True)

    def clips(self, name, kind=media.HEVC, count=3, container='.mp4', b_frames=0, **options):
        options['b_frames'] = b_frames
        return [media.make_clip(self.folder / f'{name}-{n}{container}', kind, n, bursts=True, **options)
                for n in range(count)]

    def join(self, clips, name, trims, patches=(), helper=None, fails=False):
        """Run a join. Returns the output, the layout plan of the last attempt and what was printed."""
        output = self.folder / name
        # These tests are of hidden lead-ins, which HEVC would otherwise skip for re-compression (P11b).
        job = {'sources': list(map(str, clips)), 'destination': str(output), 'trims': trims,
               'exactStarts': {'mp4': 'lead-in'}}
        real, planned = worker.mp4_edits.write_join_edits, {}

        def written(*arguments):
            planned.clear()
            planned.update(real(*arguments))
            return planned

        patches = [patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)),
                   patch.object(worker, 'close_run_log'), patch.object(worker.mp4_edits, 'write_join_edits', written),
                   patch.object(worker, 'report_failure'),
                   patch.dict(os.environ, {'MEEDYA_APPLE_DECODE': str(helper or self.helper)}), *patches]
        for each in patches:
            each.start()
        try:
            with patch('sys.stdout', new_callable=io.StringIO) as printed:
                try:
                    worker.run_join_job(job)
                except SystemExit:
                    if not fails:
                        self.fail(printed.getvalue()[-3000:])
        finally:
            for each in reversed(patches):
                each.stop()
        self.assertEqual(output.exists(), not fails, printed.getvalue()[-3000:])
        self.assertEqual(list(self.folder.glob('.meedya-join-*')), [])
        return output, planned, printed.getvalue()

    def section(self, clip, start, end=None):
        """(first picture, pictures) a viewer should see of a section asked to start and end at these times."""
        table = worker.read_clip_packets(clip)
        shown = sorted(packet['pts'] for packet in table[0])
        if start is None:
            first, kept = 0, worker.plan_clip_trim(table, 0, None, end)[0]
        else:
            first = max(n for n, time in enumerate(shown) if time <= shown[0] + start + Fraction(1, 1000))
            kept = worker.plan_clip_trim(table, 0, start, end, quicktime=True)[0]
        return first, sum(table[0][i]['pts'] >= shown[first] for i in kept[0])

    def exact(self, clips, name, times, kind=media.HEVC, references=None, **checks):
        """Join sections that start at the given times (None: whole clip) and end at 3 s, and check every shown
        picture and the sound, in AVFoundation and FFmpeg.
        """
        trims = [{} if start is None else {'start': str(float(start)), 'end': '3'} for start in times]
        output, planned, text = self.join(clips, name, trims)
        sections = [self.section(clip, start, None if start is None else Fraction(3))
                    for clip, start in zip(clips, times)]
        for number, start in enumerate(times, 1):
            if start is not None:
                self.assertIn(f'starting exactly at frame {sections[number - 1][0] + 1} by hiding', text)
        self.assertIn('FFmpeg and Apple\'s decoder show the planned pictures', text, text[-3000:])
        self.assertNotIn('could not be checked', text)
        self.check(clips, references or clips, output, planned, media.KINDS[kind][1], False, sections=sections,
                   **checks)
        return output, planned, text

    def at(self, kind, pictures=11):
        """The time of the picture this many after the second keyframe (they are a second of pictures apart)."""
        rate = media.KINDS[kind][0]
        return Fraction(f'{float((round(rate) + pictures) / rate):.6f}')

    def hidden_start(self, kind, pictures=11):
        return float(self.at(kind, pictures))

    def test_a_lead_in_in_every_section_the_first_included(self):
        for kind, extension in ((media.HEVC, '.mov'), (media.H264, '.mp4')):
            with self.subTest(kind=kind, output=extension):
                clips = self.clips(f'every-{kind}', kind)
                self.exact(clips, f'every-{kind}{extension}', [self.at(kind, 5), self.at(kind, 9), self.at(kind, 1)],
                           kind)

    def test_one_section_alone_starts_exactly(self):
        for codec, extension in (('aac', '.mp4'), ('ac3', '.mov'), ('eac3', '.mp4')):
            with self.subTest(sound=codec):
                clips = self.clips(f'alone-{codec}', count=1, codec=codec)
                _, _, text = self.exact(clips, f'alone-{codec}{extension}', [self.at(media.HEVC)])
                self.assertNotIn('At each join', text)

    def test_an_open_gop_hevc_lead_in_with_b_frames(self):
        """Not chosen automatically (notice K); the rest of the path is the same when it is. FFmpeg reads the result:
        Apple's reader stalls on some decodes where B-frames are hidden.
        """
        clips = self.clips('open', b_frames=3, open_gop=True)
        table = worker.read_clip_packets(clips[0])[0]
        key = next(i for i, packet in enumerate(table) if packet['key'] and i)
        # The fixture really is open: pictures stored after a keyframe are shown before it.
        self.assertTrue(any(packet['pts'] < table[key]['pts'] for packet in table[key + 1:]))
        start = table[key]['pts'] - min(p['pts'] for p in table) + Fraction(11) / media.KINDS[media.HEVC][0]
        start = f'{float(start):.6f}'
        output, planned, text = self.join(
            clips, 'open.mp4', [{}] + [{'start': start, 'end': '3'}] * 2, helper=self.folder / 'no-apple-here',
            patches=[patch.object(worker.exact_starts, 'reordered_pictures', return_value=False)])
        self.assertNotIn('could not be checked', text)
        sections = [self.section(clips[0], None)] + [self.section(clip, Fraction(start), Fraction(3))
                                                     for clip in clips[1:]]
        self.check(clips, clips, output, planned, media.KINDS[media.HEVC][1], False, sections=sections, apple=False,
                   tracks=('by time', 'one run'))

    def test_a_rotated_and_mirrored_copy_keeps_its_orientation(self):
        plain = self.clips('upright')
        turned = []
        for number, clip in enumerate(plain):
            copy = self.folder / f'turned-{number}.mp4'
            media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-display_rotation', '90', '-display_hflip',
                      '-i', clip, '-c', 'copy', '-fflags', '+bitexact', copy)
            turned.append(copy)
        wanted = worker.video_orientation(worker.probe(turned[0])['streams'][0])
        self.assertNotEqual(wanted, 'upright')
        output, _, _ = self.exact(turned, 'turned.mp4', [None, self.at(media.HEVC), self.at(media.HEVC)])
        self.assertEqual(worker.video_orientation(worker.probe(output)['streams'][0]), wanted)

    def test_a_lead_in_moves_subtitles_and_chapters_to_the_pictures_seen(self):
        sources = []
        for number, clip in enumerate(self.clips('text', media.H264)):
            sources.append(media.add_text(
                clip, self.folder / f'text-{number}.mkv', cues=((2000, 2500, f'cue {number}'),),
                chapters=((0, 1700, f'first {number}'), (1700, 4000, f'second {number}'))))
        start = self.at(media.H264)
        trims = [{'start': str(float(start)), 'end': '3'}] * 3
        output, planned, text = self.join(sources, 'chosen.mp4', trims)
        self.assertNotIn('could not be checked', text)
        sections = [self.section(self.folder / f'text-{n}.mp4', start, Fraction(3)) for n in range(3)]
        references = [self.folder / f'text-{n}.mp4' for n in range(3)]
        self.check(sources, references, output, planned, 48000, False, sections=sections, rounded=True)
        listed = json.loads(media.run(shutil.which('ffprobe'), '-v', 'error', '-show_chapters', '-of', 'json',
                                      output))['chapters']
        starts = [float(value) for value in planned['starts']]
        # Each section's first chapter starts where the section is first seen, and the next keeps its own place.
        wanted = [(starts[n] + offset, f'{title} {n}') for n in range(3)
                  for offset, title in ((0, 'first'), (1.7 - float(start), 'second'))]
        self.assertEqual([chapter['tags']['title'] for chapter in listed], [title for _, title in wanted])
        for chapter, (time, title) in zip(listed, wanted):
            self.assertAlmostEqual(float(chapter['start_time']), time, delta=0.002, msg=title)
        self.assertEqual([name for _, _, name in apple_check.chapters(output)], [title for _, title in wanted])
        cues = [line.split(',') for line in media.run(
            shutil.which('ffprobe'), '-v', 'error', '-select_streams', 's:0', '-show_entries',
            'packet=pts_time,size', '-of', 'csv=p=0', output).decode().split()]
        # Empty samples, which fill the time between cues, hold two bytes.
        shown = [float(line[0]) for line in cues if int(line[1]) > 2]
        for time, start_of_section in zip(shown, starts):
            self.assertAlmostEqual(time, start_of_section + 2 - float(start), delta=0.002)
        self.assertEqual(len(shown), 3)

    def check_keyframe_start_instead(self, text, reason, clips=('retry-1.mp4', 'retry-2.mp4')):
        for number, clip in enumerate(clips, 2):
            notice = (f'Clip {number} ({clip}): this section starts 11 frame(s) early, at keyframe 25. The join '
                      f'with exact starts was checked and FAILED ({reason}), so every such section starts at '
                      'its keyframe.' + worker.early_frames_note(number - 1, 11) + ' The cause may lie elsewhere in the '
                      'join.')
            self.assertEqual(text.count(notice), 2, text[-4000:])
        self.assertIn('Joining again with those sections starting at their keyframes', text)
        self.assertNotIn('by hiding', text.split('Joining again')[1])

    def retried(self, name, patches=(), helper=None):
        clips = self.clips('retry')
        start = self.hidden_start(media.HEVC)
        trims = [{}] + [{'start': str(start), 'end': '3'}] * 2
        output, planned, text = self.join(clips, name, trims, patches=patches, helper=helper)
        # What was saved is the keyframe join.
        sections = [(0, 96)] + [(24, 48)] * 2
        self.assertEqual(media.picture_hashes(output),
                         [each for clip, (first, count) in zip(clips, sections)
                          for each in media.picture_hashes(clip)[first:first + count]])
        return text

    def once(self, module, name, error, times=1):
        real, calls = getattr(module, name), []

        def failing(*arguments, **named):
            calls.append(arguments)
            if len(calls) <= times:
                raise error
            return real(*arguments, **named)

        return patch.object(module, name, failing)

    def test_a_failed_check_joins_again_from_the_keyframes(self):
        cases = ((worker.lead_in_checks, 'check_seams', worker.lead_in_checks.CheckFailed('injected seam failure'),
                  'injected seam failure'),
                 (worker.mp4_edits, '_check_shown', ValueError('Injected: not shown'), None),
                 (worker, 'verify_join_output', ValueError('injected join failure'), 'injected join failure'),
                 (worker, 'remux', RuntimeError('injected export failure'), 'injected export failure'))
        for module, name, error, reason in cases:
            with self.subTest(failed=name):
                # A join that MKVToolNix made is tried once more with FFmpeg's joining before it is given up.
                times = 2 if name == 'verify_join_output' else 1
                text = self.retried(f'retry-{name}.mp4', [self.once(module, name, error, times)])
                self.check_keyframe_start_instead(
                    text, reason or 'the new file could not be written and checked (injected: not shown)')

    def test_apple_showing_other_pictures_joins_again(self):
        wrong = self.folder / 'wrong-apple'
        wrong.write_text('#!/bin/sh\necho "0.000000 0"\n')
        wrong.chmod(0o755)
        text = self.retried('retry-wrong.mp4', helper=wrong)
        self.check_keyframe_start_instead(
            text, 'Apple\'s decoder shows other pictures than planned where section 2 starts')

    def test_apple_gets_longer_for_a_longer_run(self):
        from lead_in_checks import apple_limit, APPLE_LIMIT, APPLE_PICTURES
        self.assertEqual(apple_limit(APPLE_PICTURES), APPLE_LIMIT)
        self.assertGreater(apple_limit(APPLE_PICTURES + 400), APPLE_LIMIT + 90)

    def test_apple_time_has_a_ceiling(self):
        from lead_in_checks import apple_limit, APPLE_CEILING, APPLE_PICTURES
        self.assertEqual(apple_limit(APPLE_PICTURES + 1_000_000), APPLE_CEILING)

    def test_apple_stalling_joins_again(self):
        stalled = self.folder / 'stalled-apple'
        stalled.write_text('#!/bin/sh\nexec /bin/sleep 30\n')
        stalled.chmod(0o755)
        text = self.retried('retry-stalled.mp4', [patch.object(worker.lead_in_checks, 'APPLE_LIMIT', 1)],
                            helper=stalled)
        self.check_keyframe_start_instead(text, 'Apple\'s decoder did not finish within 1 seconds')

    def test_without_the_apple_helper_the_log_says_it_was_skipped(self):
        clips = self.clips('skipped', count=1)
        _, _, text = self.join(clips, 'skipped.mp4', [{'start': str(self.hidden_start(media.HEVC))}],
                               helper=self.folder / 'no-such-helper')
        self.assertIn('The check with Apple\'s decoder was skipped', text)

    def test_a_lead_in_cut_that_fails_starts_that_clip_at_the_keyframe(self):
        clips = self.clips('retry')
        trims = [{}] + [{'start': str(self.hidden_start(media.HEVC)), 'end': '3'}] * 2
        _, _, text = self.join(clips, 'retry-cut.mp4', trims,
                               patches=[self.once(worker, 'plan_exact_start', ValueError('injected cut'))])
        self.assertEqual(text.count('retry-2.mp4: starting exactly at frame 36'), 1)
        self.assertEqual(text.count('Clip 2 (retry-1.mp4): the exact start was checked and FAILED (injected cut)'), 2)
        self.assertNotIn('Joining again', text)

    def test_a_second_failure_publishes_nothing(self):
        clips = self.clips('retry')
        trims = [{}] + [{'start': str(self.hidden_start(media.HEVC)), 'end': '3'}] * 2
        _, _, text = self.join(clips, 'twice.mp4', trims, fails=True,
                               patches=[patch.object(worker, 'verify_join_output', side_effect=ValueError('always'))])
        self.assertEqual(text.count('Joining again'), 1)

    def test_stop_during_the_checks_is_not_retried(self):
        clips = self.clips('retry')
        trims = [{}] + [{'start': str(self.hidden_start(media.HEVC)), 'end': '3'}] * 2
        job = {'sources': list(map(str, clips)), 'destination': str(self.folder / 'stopped.mp4'), 'trims': trims}
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO) as printed, \
                patch.object(worker.lead_in_checks, 'check_seams', side_effect=worker.job_control.Cancelled()), \
                self.assertRaises(worker.job_control.Cancelled):
            worker.run_join_job(job)
        self.assertNotIn('Joining again', printed.getvalue())
        self.assertFalse((self.folder / 'stopped.mp4').exists())
        self.assertEqual(list(self.folder.glob('.meedya-join-*')), [])

    def test_what_stops_a_lead_in_is_said(self):
        movie = {'streams': [{'codec_type': 'video'}, {'codec_type': 'audio', 'codec_name': 'aac'}]}
        rows = [{'type': 'audio', 'cells': [1, None]}]
        self.assertIsNone(worker.lead_in_obstacle(movie, 0, rows, False))
        self.assertIn('silent sound track', worker.lead_in_obstacle(movie, 1, rows, False))
        self.assertIn('converts sound', worker.lead_in_obstacle(movie, 0, None, True))
        movie['streams'][1]['codec_name'] = 'alac'
        self.assertIn('ALAC sound cannot be lined up', worker.lead_in_obstacle(movie, 0, None, False))
        # PCM sound can be placed around hidden pictures in a first section only (#152).
        movie['streams'][1]['codec_name'] = 'pcm_s16le'
        self.assertIsNone(worker.lead_in_obstacle(movie, 0, None, False))
        self.assertIn('in a section after the first', worker.lead_in_obstacle(movie, 1, None, False))
        pcm = self.clips('pcm-two', count=2, codec='pcm', container='.mov')
        start = self.hidden_start(media.HEVC)
        choices = worker.join_start_choices(pcm, [worker.join_probe(clip) for clip in pcm],
                                            [(Fraction(str(start)), None)] * 2, '.mov', False)
        self.assertEqual([choice['method'] for choice in choices], ['lead-in', 'keyframe'])
        clips = self.clips('alac', count=1, codec='alac')
        choice = worker.join_start_choices(clips, [worker.join_probe(clips[0])],
                                           [(self.at(media.HEVC), None)], '.mp4', False)[0]
        self.assertEqual((choice['method'], choice['notice']), ('keyframe', 'L'))


if __name__ == '__main__':
    unittest.main()
