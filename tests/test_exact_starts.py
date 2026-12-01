# Exercise the rules that choose how a section starts.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Regression tests for exact-start rules. No media tools needed."""
from fractions import Fraction
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import exact_starts as rules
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

    def test_h264_with_b_frames_starts_at_the_keyframe_in_mp4_and_mov(self):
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
        # HEVC with B-frames, and a start on a keyframe, are not affected.
        self.assertEqual(choose(dict(HEVC, has_b_frames=2), '.mp4', 17)['method'], 'lead-in')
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
        # Sound from the keyframe, subtitles from the first picture seen.
        self.assertEqual(self.SOUND[plan['kept'][1][0]]['pts'], Fraction(3, 2))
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
