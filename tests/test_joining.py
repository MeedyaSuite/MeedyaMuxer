# Exercise clip trimming, audio matching and the other Joining rules.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Regression tests for clip sections and audio matching in Joining. No media tools needed."""
from fractions import Fraction
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import remux_helper as worker


def packet(pts, duration='0.04', key=False):
    return {'pts': Fraction(pts), 'duration': Fraction(duration), 'key': key, 'hash': str(pts)}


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
        ticked = audio('flac')
        ticked['auro'] = True
        self.assertEqual([o['reference'] for o in self.check(ticked, audio('ac3'))['options']],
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

    def test_never_offers_downmix_or_video_conversion(self):
        sources = [Path('a.mkv'), Path('b.mkv')]
        for movies in ([clip(audio('ac3', '5.1', 6)), clip(audio('pcm_s16le'))],
                       [clip(audio('ac3'), width=1920), clip(audio('pcm_s16le'))]):
            result = worker.check_join_clips(sources, movies, [Fraction(1), Fraction(2)])
            self.assertEqual(result['options'], [])
            self.assertTrue(result['differences'])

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

    def test_added_language_code_is_not_treated_as_a_change(self):
        parse = worker.ElementTree.fromstring
        intended = parse('<C><ChapterLanguage>eng</ChapterLanguage></C>')
        written = parse('<C><ChapterLanguage>eng</ChapterLanguage><ChapLanguageIETF>en</ChapLanguageIETF></C>')
        self.assertEqual(worker.chapter_text_values(written, intended),
                         worker.chapter_text_values(intended, intended))
        changed = parse('<C><ChapterLanguage>und</ChapterLanguage></C>')
        self.assertNotEqual(worker.chapter_text_values(changed, intended),
                            worker.chapter_text_values(intended, intended))

    def test_refuses_chapter_structures_it_would_flatten(self):
        parse = worker.ElementTree.fromstring
        plain = '<Chapters><EditionEntry><ChapterAtom/></EditionEntry></Chapters>'
        self.assertEqual(worker.unjoinable_chapters(parse(plain)), [])
        for document in (
                '<Chapters><EditionEntry/><EditionEntry/></Chapters>',
                '<Chapters><EditionEntry><ChapterAtom><ChapterAtom/></ChapterAtom></EditionEntry></Chapters>',
                '<Chapters><EditionEntry><EditionFlagOrdered>1</EditionFlagOrdered></EditionEntry></Chapters>',
                '<Chapters><EditionEntry><ChapterAtom><ChapterSegmentUID/></ChapterAtom></EditionEntry></Chapters>'):
            self.assertTrue(worker.unjoinable_chapters(parse(document)), document)

    def test_statistics_are_ignored_and_disc_identifier_kept(self):
        tags = worker.user_tags({'tags': {'BPS-eng': '1', 'DURATION-eng': '2', 'SOURCE_ID-eng': 'x', 'title': 't'}})
        self.assertEqual(tags, {'source_id': 'x', 'title': 't'})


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


if __name__ == '__main__':
    unittest.main()
