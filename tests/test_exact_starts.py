# Exercise the rules that choose how a section starts.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Regression tests for exact-start rules. Most need no media tools; the join check tests use generated clips and
are skipped without FFmpeg with x265.
"""
from fractions import Fraction
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import exact_starts as rules
import media_fixtures as media
import remux_helper as worker

# Forty pictures at 25 a second with a keyframe every tenth, shown in stored order.
PACKETS = [{'pts': Fraction(n, 25) + 1, 'duration': Fraction(1, 25), 'key': n % 10 == 0} for n in range(40)]
HEVC = {'codec_name': 'hevc', 'pix_fmt': 'yuv420p10le', 'field_order': 'progressive'}
H264 = {'codec_name': 'h264', 'pix_fmt': 'yuv420p'}


def choose(video, extension, frame, end=None, **tools):
    start = None if frame is None else Fraction(frame - 1, 25)
    return rules.choose_start_method(video, extension, PACKETS, start, end, **tools)


class MethodTests(unittest.TestCase):
    def test_no_start_or_a_keyframe_is_copied(self):
        for extension in ('.mkv', '.mp4', '.mov'):
            for frame in (None, 1, 11, 31):
                self.assertEqual(choose(HEVC, extension, frame)['method'], 'copy', (extension, frame))
        self.assertEqual(choose({'codec_name': 'mpeg2video'}, '.mkv', 21)['method'], 'copy')

    def test_mp4_and_mov_hide_a_lead_in(self):
        for video in (H264, HEVC, dict(HEVC, pix_fmt='yuv422p10le')):
            for extension in ('.mp4', '.mov'):
                choice = choose(video, extension, 17)
                self.assertEqual((choice['method'], choice['frames']), ('lead-in', 6))
                self.assertEqual((choice['wanted'], choice['first_key'], choice['next_key']), (16, 10, 20))

    def test_video_with_b_frames_starts_at_the_keyframe_in_mp4_and_mov(self):
        # Until a person has watched such joins in QuickTime Player (notice K, E17 h).
        reordered = [dict(entry) for entry in PACKETS]
        reordered[2]['pts'], reordered[3]['pts'] = reordered[3]['pts'], reordered[2]['pts']
        cases = ((dict(H264, has_b_frames=2), PACKETS), (H264, reordered))
        for video, packets in cases:
            for extension in ('.mp4', '.mov'):
                choice = rules.choose_start_method(video, extension, packets, Fraction(16, 25), None)
                self.assertEqual((choice['method'], choice['frames']), ('keyframe', 6))
                self.assertEqual(choice['message'], 'Frame 17 is not a keyframe. Exact starts for H.264 video with '
                                 'B-frames in MP4 or MOV are not yet confirmed to play smoothly in Apple\'s players, '
                                 'so this section starts 6 frame(s) early, at keyframe 11.')
        # HEVC with B-frames is held back too; a start on a keyframe is not affected.
        choice = choose(dict(HEVC, has_b_frames=2), '.mp4', 17)
        self.assertEqual((choice['method'], choice['notice']), ('keyframe', 'K'))
        self.assertIn('Exact starts for HEVC video with B-frames', choice['message'])
        self.assertEqual(choose(dict(H264, has_b_frames=2), '.mp4', 21)['method'], 'copy')

    def test_mkv_hevc_recompresses_up_to_the_next_keyframe(self):
        choice = choose(HEVC, '.mkv', 17)
        self.assertEqual((choice['method'], choice['frames']), ('recompress', 4))

    def test_pairing_order_does_not_stop_a_lead_in(self):
        self.assertEqual(choose(HEVC, '.mp4', 17, reordered=True)['method'], 'lead-in')

    def test_everything_else_starts_early_and_says_why(self):
        cases = (
            (choose(H264, '.mkv', 17), 'players decode wrongly'),
            (choose({'codec_name': 'mpeg2video'}, '.mp4', 17), 'H.264 and HEVC'),
            (choose(dict(HEVC, pix_fmt='yuv420p12le'), '.mkv', 17), 'is 12-bit'),
            (choose(dict(HEVC, pix_fmt='yuv444p'), '.mkv', 17), '4:4:4'),
            (choose(dict(HEVC, field_order='tt'), '.mkv', 17), 'is interlaced'),
            (choose(HEVC, '.mkv', 17, dolby={'dv_profile': 8}), '(#74)'),
            (choose(HEVC, '.mp4', 17, dolby={'dv_profile': 8}), '(#74)'),
            (choose(dict(HEVC, side_data_list=[{'side_data_type': 'DOVI configuration record'}]), '.mov', 17), '(#74)'),
            (choose(HEVC, '.mkv', 17, reordered=True), 'paired in a different order'),
            (choose(HEVC, '.mkv', 37), 'ends before its next keyframe'),
            (choose(HEVC, '.mkv', 17, end=Fraction(18, 25)), 'ends before its next keyframe'),
            (choose(HEVC, '.mkv', 17, encoder=False), 'x265'),
            (choose(HEVC, '.mkv', 17, appender=False), 'MKVToolNix'),
        )
        for choice, words in cases:
            self.assertEqual(choice['method'], 'keyframe', words)
            self.assertIn(words, choice['message'])
            self.assertIn('early', choice['message'])

    def test_a_video_without_keyframes_is_refused(self):
        with self.assertRaises(ValueError):
            rules.choose_start_method(HEVC, '.mkv', [dict(p, key=False) for p in PACKETS], 1, None)


# How a start at frame 17 begins, in the rules' own terms (docs/plans/exact-starts.md 4.1). The app's Swift copy of
# the rules is checked against these rows. Each is (codec, pixel format, output, flags, method).
EXACT_START_CASES = (
    ('h264', 'yuv420p', '.mp4', {}, 'lead-in'),
    ('h264', 'yuv420p', '.mov', {}, 'lead-in'),
    ('h264', 'yuv420p', '.mp4', {'has_b_frames': 2}, 'keyframe'),
    ('h264', 'yuv420p', '.mkv', {}, 'keyframe'),
    ('hevc', 'yuv420p', '.mp4', {'has_b_frames': 2}, 'keyframe'),
    ('hevc', 'yuv420p', '.mp4', {}, 'lead-in'),
    ('hevc', 'yuv422p10le', '.mov', {}, 'lead-in'),
    ('hevc', 'yuv420p', '.mkv', {}, 'recompress'),
    ('hevc', 'yuv420p10le', '.mkv', {}, 'recompress'),
    ('hevc', 'yuv420p12le', '.mkv', {}, 'keyframe'),
    ('hevc', 'yuv420p', '.mkv', {'field_order': 'tt'}, 'keyframe'),
    ('hevc', 'yuv420p', '.mkv', {'reordered': True}, 'keyframe'),
    ('hevc', 'yuv420p', '.mp4', {'reordered': True}, 'lead-in'),
    ('hevc', 'yuv420p', '.mkv', {'encoder': False}, 'keyframe'),
    ('hevc', 'yuv420p', '.mkv', {'appender': False}, 'keyframe'),
    ('hevc', 'yuv420p', '.mkv', {'dolby': {'dv_profile': 8}}, 'keyframe'),
    ('hevc', 'yuv420p', '.mp4', {'dolby': {'dv_profile': 8}}, 'keyframe'),
    ('mpeg2video', 'yuv420p', '.mp4', {}, 'keyframe'),
    ('mpeg2video', 'yuv420p', '.mkv', {}, 'keyframe'),
)


class TableTests(unittest.TestCase):
    def test_every_row_of_the_method_table(self):
        job = {'reordered', 'encoder', 'appender', 'dolby'}
        for codec, pixels, extension, flags, method in EXACT_START_CASES:
            with self.subTest(codec=codec, pixels=pixels, extension=extension, flags=flags):
                video = {'codec_name': codec, 'pix_fmt': pixels,
                         **{key: value for key, value in flags.items() if key not in job}}
                choice = choose(video, extension, 17, **{key: value for key, value in flags.items() if key in job})
                self.assertEqual(choice['method'], method)

    def test_every_row_as_built_hides_a_lead_in_or_starts_at_the_keyframe_and_says_so(self):
        self.assertEqual(rules.BUILT, frozenset({'lead-in'}))
        for codec, pixels, extension, flags, method in EXACT_START_CASES:
            with self.subTest(codec=codec, extension=extension, flags=flags):
                job = {key: value for key, value in flags.items()
                       if key in {'reordered', 'encoder', 'appender', 'dolby'}}
                video = {'codec_name': codec, 'pix_fmt': pixels,
                         **{key: value for key, value in flags.items() if key not in job}}
                made = rules.as_built(choose(video, extension, 17, **job))
                self.assertEqual((made['method'], made['frames']),
                                 ('lead-in' if method == 'lead-in' else 'keyframe', 6))
                self.assertNotIn('Set Up Tools', made['message'])
                if method == 'lead-in':
                    self.assertIn('starts exactly at frame 17', made['message'])
                else:
                    self.assertIn('6 frame(s) early, at keyframe 11.', made['message'])
                # MP4 or MOV is suggested only where it would start the section exactly.
                suggested = 'Choose MP4 or MOV for an exact start.' in made['message']
                self.assertEqual(suggested, extension == '.mkv' and codec in {'hevc', 'h264'}
                                 and 'dolby' not in flags and 'has_b_frames' not in flags, made['message'])

    def test_mp4_is_not_suggested_for_video_with_b_frames(self):
        for video, notice in ((H264, 'C'), (HEVC, None)):
            made = rules.as_built(choose(dict(video, has_b_frames=2), '.mkv', 17))
            self.assertEqual(made['notice'] if notice else None, notice)
            self.assertNotIn('Choose MP4', made['message'])

    def test_an_obstacle_keeps_the_keyframe_start_and_says_why(self):
        made = rules.as_built(choose(HEVC, '.mp4', 17, obstacle='this join converts sound'))
        self.assertEqual((made['method'], made['notice']), ('keyframe', 'L'))
        self.assertIn('because this join converts sound, so it starts 6 frame(s) early', made['message'])
        self.assertNotIn('Choose MP4', rules.as_built(choose(HEVC, '.mkv', 17, obstacle='x'))['message'])

    def test_reasons_that_still_hold_are_kept(self):
        made = rules.as_built(choose(HEVC, '.mkv', 17, reordered=True))
        self.assertEqual(made['notice'], 'G')
        self.assertIn('paired in a different order', made['message'])
        made = rules.as_built(choose(HEVC, '.mkv', 17))
        self.assertEqual(made['message'], 'Frame 17 is not a keyframe, so this section starts 6 frame(s) early, at '
                         'keyframe 11. Exact starts in MKV are not available yet. Choose MP4 or MOV for an exact '
                         'start.')

    def test_a_start_on_a_keyframe_stays_a_copy(self):
        self.assertEqual(rules.as_built(choose(HEVC, '.mp4', 21))['method'], 'copy')

    def test_a_part_of_a_table_is_numbered_from_the_whole_video(self):
        choice = choose(HEVC, '.mp4', 17, first_frame=100)
        self.assertEqual((choice['wanted'], choice['first_key']), (16, 10))
        self.assertIn('starts exactly at frame 117', rules.as_built(choice, 100)['message'])
        held = rules.as_built(choose(HEVC, '.mkv', 17, first_frame=100), 100)['message']
        self.assertIn('at keyframe 111.', held)
        self.assertIn('Frame 117', choose(H264, '.mkv', 17, first_frame=100)['message'])


class GuardTests(unittest.TestCase):
    def test_ffmpeg_never_joins_a_recompressed_start(self):
        worker.refuse_ffmpeg_join(['keyframe', 'copy', 'lead-in'])
        with self.assertRaisesRegex(worker.ExactJoinFailed, 'cannot be joined by FFmpeg'):
            worker.refuse_ffmpeg_join(['keyframe', 'recompress'])

    def movies(self, second):
        def movie(codecs):
            return {'streams': [{'index': index, 'codec_type': 'video' if codec == 'hevc' else 'audio',
                                 'codec_name': codec} for index, codec in enumerate(codecs)]}
        return [movie(['hevc', 'aac', 'ac3']), movie(second)], [Path('a.mkv'), Path('b.mkv')]

    def test_the_forecast_finds_tracks_that_pairing_will_reorder(self):
        movies, sources = self.movies(['hevc', 'ac3', 'aac'])
        before = [track['index'] for track in movies[1]['streams']]
        self.assertTrue(worker.forecast_reordered(movies, sources))
        self.assertEqual([track['index'] for track in movies[1]['streams']], before)
        # A pairing the user chose is written into the staged files in order.
        self.assertFalse(worker.forecast_reordered(movies, sources, layout=[]))

    def test_the_forecast_is_no_when_order_matches_or_tracks_cannot_be_matched(self):
        for second in (['hevc', 'aac', 'ac3'], ['hevc', 'aac', 'dts'], ['hevc', 'aac']):
            with self.subTest(second=second):
                self.assertFalse(worker.forecast_reordered(*self.movies(second)))


@unittest.skipUnless(media.has_encoder('libx265') and media.FFMPEG, 'needs FFmpeg with x265')
class JoinCheckStartTests(unittest.TestCase):
    """The join check says where each start will fall, reading only the pictures around it."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        # A hundred seconds with a keyframe every two, and ninety with one every forty.
        cls.often = cls.make('often.mp4', 100, 20)
        cls.seldom = cls.make('seldom.mp4', 90, 400)

    @classmethod
    def make(cls, name, seconds, gop):
        path = cls.folder / name
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
                  f'testsrc2=s=160x90:r=10:d={seconds}', '-c:v', 'libx264', '-bf', 0, '-g', gop, '-keyint_min', gop,
                  '-sc_threshold', 0, '-pix_fmt', 'yuv420p', path)
        return path

    def check(self, trims, sources=None):
        sources = sources or [self.often, self.seldom]
        job = {'sources': list(map(str, sources)), 'destination': str(self.folder / 'out.mp4'), 'trims': trims}
        real, commands = worker.run, []

        def seen(*command):
            commands.append(command)
            return real(*command)

        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch.object(worker, 'run', seen), \
                patch.object(worker, 'read_clip_packets', side_effect=AssertionError('the whole file was read')), \
                patch.object(worker, 'scan_join_packets', side_effect=AssertionError('the whole file was read')), \
                patch('sys.stdout', new_callable=io.StringIO) as printed:
            worker.run_join_check(job)
        line = next(line for line in printed.getvalue().splitlines() if line.startswith('MEEDYA_JOIN_CHECK='))
        reads = [command for command in commands if any('packet=' in str(part) for part in command)]
        return json.loads(line.split('=', 1)[1])['starts'], reads

    def intervals(self, reads, source):
        self.assertTrue(all('-read_intervals' in command for command in reads), reads)
        return [command[command.index('-read_intervals') + 1] for command in reads if command[-1] == str(source)]

    def test_only_the_window_around_each_start_is_read(self):
        starts, reads = self.check([{'start': '71.5', 'end': '80'}, {}])
        message = starts[0].pop('message')
        self.assertEqual(starts, [{'clip': 0, 'frame': 716, 'method': 'lead-in', 'frames': 15, 'extraBytes': 0}])
        self.assertTrue(message.startswith('About frame 716 is not a keyframe. The join keeps the 15 frame(s) before '
                                           'it hidden, so this section starts exactly at frame 716.'), message)
        first, window = self.intervals(reads, self.often.resolve())
        self.assertEqual((first, window), ('%+#64', '41.500000%101.500000'))
        self.assertEqual(self.intervals(reads, self.seldom.resolve()), [])
        # The window held fewer pictures than the clip.
        self.assertLess(len(worker.window_packets(self.often, 0, window)), 700)

    def test_the_window_widens_once_when_no_keyframe_follows(self):
        starts, reads = self.check([{}, {'start': '451', 'unit': 'frames'}])
        self.assertEqual((starts[0]['clip'], starts[0]['frame'], starts[0]['frames']), (1, 451, 50))
        self.assertEqual(self.intervals(reads, self.seldom.resolve()),
                         ['%+#64', '15.000000%75.000000', '0.000000%165.000000'])

    def test_a_start_on_a_keyframe_is_a_copy_without_a_message(self):
        starts, _ = self.check([{'start': '70'}, {}])
        self.assertEqual((starts[0]['method'], starts[0]['frames'], starts[0]['message']), ('copy', 0, ''))

    def test_a_start_past_the_end_does_not_stop_the_check(self):
        starts, _ = self.check([{'start': '500'}, {}])
        self.assertIsNone(starts[0]['method'])
        self.assertIn('could not be read in advance', starts[0]['message'])


class EarlyStartLineTests(unittest.TestCase):
    """The join's own words, from every picture of the clip."""

    def test_says_how_early_a_section_starts(self):
        self.assertEqual(worker.early_start_line(PACKETS, Fraction(16, 25), Fraction(2, 5)),
                         'frame 17 is not a keyframe, so this section starts 6 frame(s) early, at keyframe 11.')

    def test_says_nothing_when_it_starts_where_asked(self):
        for start, begins in ((None, 0), (Fraction(2, 5), Fraction(2, 5))):
            self.assertIsNone(worker.early_start_line(PACKETS, start, begins))


class PlanTests(unittest.TestCase):
    # Sound in eighth-of-a-second pieces and one subtitle clear of every cut.
    SOUND = [{'pts': Fraction(n, 8) + 1, 'duration': Fraction(1, 8), 'key': True} for n in range(13)]
    TEXT = [{'pts': Fraction(1) + Fraction(7, 10), 'duration': Fraction(1, 10), 'key': True}]

    def plan(self, video, extension, frame, text=None):
        start = Fraction(frame - 1, 25)
        packets = {0: PACKETS, 1: self.SOUND, 2: self.TEXT if text is None else text}
        choice = rules.choose_start_method(video, extension, PACKETS, start, None)
        return worker.plan_exact_start(packets, 0, start, None, {2}, choice)

    def test_a_lead_in_copies_from_the_keyframe_and_hides_the_rest(self):
        plan = self.plan(HEVC, '.mp4', 17)
        self.assertEqual(plan['kept'][0][0], 10)
        self.assertEqual((plan['from_time'], plan['shown_from'], plan['lead_in']),
                         (Fraction(2, 5), Fraction(16, 25), Fraction(6, 25)))
        # Sound and subtitles from the first picture seen.
        self.assertEqual(self.SOUND[plan['kept'][1][0]]['pts'], Fraction(7, 4))
        self.assertEqual(plan['kept'][2], [0])

    def test_recompression_copies_from_the_next_keyframe(self):
        plan = self.plan(HEVC, '.mkv', 17)
        self.assertEqual(plan['kept'][0][0], 20)
        self.assertEqual(plan['recompress'], [PACKETS[n]['pts'] for n in range(16, 20)])
        self.assertEqual((plan['from_time'], plan['key_pts']), (Fraction(16, 25), PACKETS[20]['pts']))
        self.assertGreaterEqual(self.SOUND[plan['kept'][1][0]]['pts'], PACKETS[16]['pts'])

    def test_a_keyframe_start_is_planned_as_before(self):
        plan = self.plan(H264, '.mkv', 17)
        self.assertEqual(plan['kept'][0][0], 10)
        self.assertEqual(plan['from_time'], plan['shown_from'])

    def test_a_subtitle_across_the_chosen_start_is_refused(self):
        across = [{'pts': Fraction(1) + Fraction(6, 10), 'duration': Fraction(1, 10), 'key': True}]
        with self.assertRaisesRegex(ValueError, 'subtitle is on screen'):
            self.plan(HEVC, '.mp4', 17, across)


if __name__ == '__main__':
    unittest.main()
