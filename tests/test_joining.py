# Exercise clip trimming, audio matching and the other Joining rules.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Regression tests for clip sections and audio matching in Joining.

Most need no media tools. The join tests at the end use small generated clips and are skipped without
FFmpeg with x265 and MKVToolNix.
"""
from fractions import Fraction
import io
from pathlib import Path
import shutil
import struct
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
        self.assertEqual(worker.section_bytes(File(), movie, (Fraction(100), Fraction(180))), 100)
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

    def check(self, written):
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
            worker.verify_join_packets([Path('a'), Path('b')], Path('joined'), [movie, movie], Path(folder), primed)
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
        for method, first in (('lead-in', 9), ('recompress', 13)):
            choice = {'method': method, 'wanted': 7, 'first_key': 5, 'next_key': 10}
            plan = worker.plan_exact_start(packets, 0, Fraction(7, 25), None, set(), choice, primed={1})
            self.assertEqual(plan['kept'][1][0], first, method)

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
    """The checks of docs/plans/exact-starts.md 4.10.

    MP4 and MOV joins whose sound needs a gap inside the file (these HEVC clips, and trimmed sections) are
    refused for now: FFmpeg plays an extra packet at such a gap, which the edit check rejects (#111).
    """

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
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO) as printed:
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
                    if kind == media.HEVC and extension != '.mkv':
                        self.refused(clips, f'whole-{kind}{extension}')
                        continue
                    output, text = self.join(clips, f'whole-{kind}{extension}')
                    if extension != '.mkv':
                        self.assertIn('Sound and pictures are lined up and checked at the start of each of 4', text)
                    self.assertIn('MKV keeps sound priming only at the very start', text)
                    self.assertEqual('setup data inside the video' in text, kind == media.HEVC)
                    if extension == '.mkv':
                        count = len(media.picture_hashes(clips[0]))
                        self.check_mkv(kind, output, [(number, 0, count) for number in range(4)], (0.5, 2.0, 3.5))

    def test_trimmed_sections_keep_their_priming_and_stay_in_step(self):
        trims = [{'start': '1', 'end': '3'}] * 3
        for kind, clips in self.clips.items():
            sections = []
            for number, clip in enumerate(clips[:3]):
                movie = worker.join_probe(clip)
                staged, _ = worker.trim_join_clip(clip, movie, Fraction(1), Fraction(3),
                                                  self.folder / f'section-{kind}-{number}')
                self.assertEqual(worker.read_clip_packets(staged)[1][0]['skip'], 1024)
                table = worker.read_clip_packets(clip)
                kept, start, _ = worker.plan_clip_trim(table, 0, Fraction(1), Fraction(3))
                shown = sorted(packet['pts'] for packet in table[0])
                sections.append((number, shown.index(start + shown[0]), len(kept[0])))
            for extension in ('.mkv', '.mp4', '.mov'):
                with self.subTest(kind=kind, extension=extension):
                    if extension != '.mkv':
                        self.refused(clips[:3], f'trim-{kind}{extension}', trims)
                        continue
                    output, _ = self.join(clips[:3], f'trim-{kind}{extension}', trims)
                    if extension == '.mkv':
                        self.check_mkv(kind, output, sections, (0.2, 1.0, 1.7))

    @unittest.skipUnless(apple_check.SWIFTC, 'swiftc is not installed')
    def test_apple_finds_every_section_of_an_mp4_or_mov_join_in_place(self):
        clips = self.clips[media.H264]
        for extension in ('.mp4', '.mov'):
            with self.subTest(extension=extension):
                output, _ = self.join(clips, f'apple{extension}')
                self.check_apple(output, clips, [(number, 0, 120) for number in range(4)], (0.5, 2.0, 3.5))
                output, text = self.join(clips[:1], f'apple-one{extension}', [{'start': '1', 'end': '3'}])
                self.assertIn('at the start of each of 1 section', text)
                self.check_apple(output, clips, [(0, 30, 60)], (0.2, 1.0, 1.7))

    def test_edits_that_cannot_be_checked_are_published_only_when_drift_is_small(self):
        clips = self.clips[media.H264]
        with patch.object(worker.mp4_edits, 'verify_join_edits', side_effect=ValueError('A test failure')):
            output, text = self.join(clips[:1], 'one-unchecked.mp4')
            self.assertIn('The sound could not be lined up exactly at each join in this MP4 (a test failure). '
                          'It may be up to 0 ms out of step by the end', text)
            self.assertEqual(media.picture_hashes(output), media.picture_hashes(clips[0]))
            self.assertIn('because a test failure.', self.refused(clips, 'four-unchecked.mp4'))
        self.assertEqual(list(self.folder.glob('.meedya-join-*')), [])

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

    def test_the_join_check_says_what_other_players_may_do(self):
        job = {'sources': list(map(str, self.clips[media.H264][:3])), 'destination': str(self.folder / 'n.mp4')}
        movies = [worker.join_probe(clip) for clip in self.clips[media.H264][:3]]
        [notice] = worker.join_sound_notice(job, self.clips[media.H264][:3], movies)
        self.assertIn('about 43 ms late', notice)
        self.assertEqual(worker.join_sound_notice(dict(job, destination='a.mkv'), self.clips[media.H264][:3], movies), [])

    @unittest.skipUnless(media.has_encoder('aac_at'), 'The Apple AAC encoder is not available')
    def test_sound_lost_to_a_long_start_skip_is_named_in_the_log(self):
        clip = self.folder / 'long-priming.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-y', '-i', self.clips[media.H264][0], '-c:v', 'copy', '-c:a',
                  'aac_at', clip)
        movie = worker.join_probe(clip)
        _, staged = worker.trim_join_clip(clip, movie, Fraction(1), Fraction(3), self.folder / 'long-cut')
        self.assertEqual(staged['sound_lost'], [(1, 2112 - 1024, 48000)])
        with patch('sys.stdout', new_callable=io.StringIO) as printed:
            worker.report_lost_cut_sound([clip, clip], [staged, staged], every_section=False)
        self.assertEqual(printed.getvalue().count('about 23 ms of sound is missing'), 1)
        _, whole_start = worker.trim_join_clip(clip, movie, None, Fraction(2), self.folder / 'long-first')
        self.assertEqual(whole_start['sound_lost'], [])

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


if __name__ == '__main__':
    unittest.main()
