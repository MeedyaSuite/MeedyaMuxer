# Exercise the rules that choose how a section starts.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Regression tests for exact-start rules. Most need no media tools; the join check tests use generated clips and
are skipped without FFmpeg with x265.
"""
# Fraction gives exact times; io.StringIO captures printed output; json parses the join check's report line.
from fractions import Fraction
import io  # io.StringIO captures printed output.
# json parses the join check's report.
import json
# Path builds file paths.
from pathlib import Path
# sys gives access to the import path.
import sys
# tempfile makes private working folders.
import tempfile
# unittest is the test framework.
import unittest
# patch replaces a function for one block.
from unittest.mock import patch

# Make src/ and tests/ importable without installing anything.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Put tests/ on the import path for the fixture helpers.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# exact_starts holds the decision rules (imported as "rules"); media_fixtures makes clips; remux_helper is the worker.
import exact_starts as rules
# The clip-making fixtures.
import media_fixtures as media
# The worker whose join and forecast code is tested.
import remux_helper as worker

# Forty pictures at 25 a second with a keyframe every tenth, shown in stored order.
# Times start at 1 second (+ 1) as real files often do; n % 10 == 0 marks the keyframes (pictures 1, 11, 21, 31).
PACKETS = [{'pts': Fraction(n, 25) + 1, 'duration': Fraction(1, 25), 'key': n % 10 == 0} for n in range(40)]
# Stand-in ffprobe descriptions of an HEVC video (10-bit, progressive) and an H.264 video (8-bit).
HEVC = {'codec_name': 'hevc', 'pix_fmt': 'yuv420p10le', 'field_order': 'progressive'}
# H.264 description: 8-bit 4:2:0.
H264 = {'codec_name': 'h264', 'pix_fmt': 'yuv420p'}


# Asks the rules how a section starting at the given one-based picture number should begin, using the PACKETS table.
# Inputs: the video description, the output extension, the picture number (None means no start), an optional end time,
# and extra keyword settings for the rules (tools available, preferences). Output: the rules' answer dict.
def choose(video, extension, frame, end=None, **tools):
    # Picture n begins at (n - 1) / 25 s from the first picture; None stays None.
    start = None if frame is None else Fraction(frame - 1, 25)
    # Delegate to the rules with the packet table, the start and any end.
    return rules.choose_start_method(video, extension, PACKETS, start, end, **tools)


# Protects the central decision (D-050, plan 4.1 and 4.11): for a start that is not on a keyframe, pick copy, a hidden
# lead-in, lossless re-compression or an early keyframe start, and say why. A failure means a person gets a start that is
# not what the app promised, or a message that does not explain what happened.
class MethodTests(unittest.TestCase):
    # Scenario: no start, or starts on keyframes (pictures 1, 11, 31), in every container. Failure means needless re-encoding.
    def test_no_start_or_a_keyframe_is_copied(self):
        # Every container the app can write.
        for extension in ('.mkv', '.mp4', '.mov'):
            # None is "no start"; 1, 11 and 31 are keyframes in PACKETS.
            for frame in (None, 1, 11, 31):
                # Every container and start must give a plain copy.
                self.assertEqual(choose(HEVC, extension, frame)['method'], 'copy', (extension, frame))
        # Even an unsupported codec is simply copied when it starts on a keyframe (picture 21).
        self.assertEqual(choose({'codec_name': 'mpeg2video'}, '.mkv', 21)['method'], 'copy')

    # Scenario: start at picture 17 (6 pictures after keyframe 11) in MP4/MOV. Failure means the lead-in length or the
    # re-compression versus lead-in order of preference is wrong.
    def test_mp4_and_mov_hide_a_lead_in(self):
        # H.264, and 4:2:2 HEVC (not re-compressible), both get a lead-in.
        for video in (H264, dict(HEVC, pix_fmt='yuv422p10le')):
            # Try both Apple-family containers.
            for extension in ('.mp4', '.mov'):
                # Ask for picture 17 (6 pictures after keyframe 11).
                choice = choose(video, extension, 17)
                # 6 hidden frames: pictures 11 to 16.
                self.assertEqual((choice['method'], choice['frames']), ('lead-in', 6))
                # Wanted index 16, previous keyframe 10, next keyframe 20 (zero-based).
                self.assertEqual((choice['wanted'], choice['first_key'], choice['next_key']), (16, 10, 20))
        # HEVC that can be re-compressed is, and a lead-in is asked for or is the fall-back (4.11, D-050).
        for extension in ('.mp4', '.mov'):
            # Ask for picture 17.
            choice = choose(HEVC, extension, 17)
            # Re-compression covers pictures 17 to 20 (4 frames); the lead-in (6) is kept as the alternative.
            self.assertEqual((choice['method'], choice['frames']), ('recompress', 4))
            # The lead-in is the fall-back alternative: 6 frames.
            self.assertEqual((choice['alternative']['method'], choice['alternative']['frames']), ('lead-in', 6))
            # The message names the hidden lead-in length.
            self.assertIn('hidden lead-in of 6 frame(s)', choice['message'])
            # Asking for a lead-in gives one, with no alternative.
            asked = choose(HEVC, extension, 17, prefer=rules.LEAD_IN)
            # With a lead-in asked for, it is chosen and no alternative is offered.
            self.assertEqual((asked['method'], asked['alternative']), ('lead-in', None))
            # Asking for a keyframe start gives that.
            self.assertEqual(choose(HEVC, extension, 17, prefer=rules.KEYFRAME)['method'], 'keyframe')

    # Scenario: a 4K clip with 200-picture groups, and a clip with 300-picture groups. Failure means a very long or
    # very large re-compression is chosen silently, using too much time, space or memory.
    def test_a_long_or_big_run_is_hidden_in_a_lead_in_unless_asked_for(self):
        # A 3840x2160 variant of the HEVC description.
        big = dict(HEVC, width=3840, height=2160)
        # 400 pictures, a keyframe every 200: re-compressing up to 199 pictures of 4K would need over 2 GB.
        some = [{'pts': Fraction(n, 25) + 1, 'duration': Fraction(1, 25), 'key': n % 200 == 0} for n in range(400)]
        # Ask for picture 17 of the 4K clip as MP4.
        choice = rules.choose_start_method(big, '.mp4', some, Fraction(16, 25), None)
        # It gets a lead-in rather than a long, large re-compression.
        self.assertEqual(choice['method'], 'lead-in')
        # The reason names the 2 GB limit.
        self.assertIn('more than 2 GB', choice['passed_over'])
        # Explicitly asking for re-compression overrides the size limit.
        asked = rules.choose_start_method(big, '.mp4', some, Fraction(16, 25), None, prefer=rules.RECOMPRESS)
        # Asked for explicitly, re-compression is used.
        self.assertEqual(asked['method'], 'recompress')
        # 600 pictures with a keyframe every 300: a run of 299 is over the limit of 250 pictures.
        many = [{'pts': Fraction(n, 25) + 1, 'duration': Fraction(1, 25), 'key': n % 300 == 0} for n in range(600)]
        # Ask for picture 17 of the clip with 300-picture groups, as MOV.
        choice = rules.choose_start_method(HEVC, '.mov', many, Fraction(16, 25), None)
        # Too long a run: lead-in.
        self.assertEqual(choice['method'], 'lead-in')
        # The reason names the limit of 250 pictures.
        self.assertIn('at most 250', choice['passed_over'])
        # MKV has no lead-in to fall back to, so it has no limit.
        self.assertEqual(rules.choose_start_method(big, '.mkv', many, Fraction(16, 25), None)['method'], 'recompress')

    # Scenario: preferences that cannot be honoured. Failure means the person asks for something and gets another
    # result without being told, or is told about a preference that was met.
    def test_a_preference_that_cannot_be_used_says_why(self):
        # Prefer re-compression for H.264: it gets a lead-in, and says why.
        chosen = choose(H264, '.mp4', 17, prefer=rules.RECOMPRESS)
        # It falls back to a lead-in.
        self.assertEqual(chosen['method'], 'lead-in')
        # And the preference note says why.
        self.assertIn('H.264 cannot be re-compressed', chosen['preference_note'])
        # Prefer a lead-in for HEVC with B-frames: it is re-compressed, and says why.
        packets = [{'pts': Fraction(n, 25) + 1, 'duration': Fraction(1, 25), 'key': n % 10 == 0} for n in range(40)]
        # HEVC description with B-frames.
        video = dict(HEVC, has_b_frames=2)
        # Force the "pictures are stored out of order" test to say yes without needing a real file.
        with patch.object(rules, 'reordered_pictures', return_value=True):
            # The rules ask for the lead-in but get re-compression.
            held = rules.choose_start_method(video, '.mp4', packets, Fraction(16, 25), None, prefer=rules.LEAD_IN)
        # Re-compression was used.
        self.assertEqual(held['method'], 'recompress')
        # The note says the lead-in was asked for but not used.
        self.assertIn('hidden lead-in was asked for but not used', held['preference_note'])
        # Nothing to say when the preference is met.
        self.assertIsNone(choose(HEVC, '.mp4', 17, prefer=rules.LEAD_IN)['preference_note'])

    # Scenario: a long run of 299 pictures that the person explicitly asked to re-compress. Failure means the cost is
    # hidden from the person, or leaks into the main message that is shown when nothing was overridden.
    def test_a_long_run_asked_for_says_what_it_costs(self):
        # 600 pictures with a keyframe every 300.
        many = [{'pts': Fraction(n, 25) + 1, 'duration': Fraction(1, 25), 'key': n % 300 == 0} for n in range(600)]
        # Ask for re-compression explicitly.
        asked = rules.choose_start_method(HEVC, '.mov', many, Fraction(16, 25), None, prefer=rules.RECOMPRESS)
        # It is granted.
        self.assertEqual(asked['method'], 'recompress')
        # The note carries the cost warning; the main message does not.
        self.assertIn('this run is long', asked['preference_note'])
        # The main message stays free of the cost warning.
        self.assertNotIn('run is long', asked['message'])

    # Scenario: each missing tool or obstacle in turn (no encoder, no appender, reordered tracks, PCM sound). Failure
    # means MP4 or MOV tries a re-compression that cannot work, instead of falling back to the lead-in.
    def test_what_stops_re_compression_in_mp4_leaves_the_lead_in(self):
        # Each of these four obstacles on its own.
        for tools in ({'encoder': False}, {'appender': False}, {'reordered': True},
                      {'append_obstacle': 'MKVToolNix cannot append the PCM sound in this join'}):
            # Ask for picture 17 as MP4 with that obstacle.
            choice = choose(HEVC, '.mp4', 17, **tools)
            # The lead-in is the fall-back, with a recorded reason it passed over re-compression.
            self.assertEqual(choice['method'], 'lead-in', tools)
            # There is a recorded reason that re-compression was passed over.
            self.assertTrue(choice['passed_over'], tools)
        # A lead-in's own obstacle holds back re-compression too: both rely on the join's sound layout.
        self.assertEqual(choose(HEVC, '.mp4', 17, obstacle='this join converts sound')['notice'], 'L')

    # Scenario: video with B-frames (pictures stored out of display order) starting at picture 17 in MP4/MOV. Failure
    # means exact starts are promised for a case not yet confirmed to play smoothly in Apple's players.
    def test_video_with_b_frames_starts_at_the_keyframe_in_mp4_and_mov(self):
        # Until a person has watched such joins in QuickTime Player (notice K, E17 h).
        # Copy the packet table and swap two display times, which is what a stream with B-frames looks like.
        reordered = [dict(entry) for entry in PACKETS]
        # Swap two picture times, which makes the stream order differ from the shown order.
        reordered[2]['pts'], reordered[3]['pts'] = reordered[3]['pts'], reordered[2]['pts']
        # Two ways to detect B-frames: the header says so (has_b_frames), or the packet times are out of order.
        cases = ((dict(H264, has_b_frames=2), PACKETS), (H264, reordered))
        # Both detection routes.
        for video, packets in cases:
            # Both Apple-family containers.
            for extension in ('.mp4', '.mov'):
                # Ask for picture 17.
                choice = rules.choose_start_method(video, extension, packets, Fraction(16, 25), None)
                # Starts at keyframe 11, 6 pictures early.
                self.assertEqual((choice['method'], choice['frames']), ('keyframe', 6))
                # The exact wording shown to the person.
                self.assertEqual(choice['message'], 'Frame 17 is not a keyframe. Exact starts for H.264 video with '
                                 'B-frames in MP4 or MOV are not yet confirmed to play smoothly in Apple\'s players, '
                                 'so this section starts 6 frame(s) early, at keyframe 11.')
        # HEVC with B-frames is held back too, as a lead-in; a re-compressed start hides nothing. A start on a
        # keyframe is not affected.
        choice = choose(dict(HEVC, has_b_frames=2, pix_fmt='yuv422p10le'), '.mp4', 17)
        # A keyframe start with notice K.
        self.assertEqual((choice['method'], choice['notice']), ('keyframe', 'K'))
        # Re-compressible HEVC with B-frames is still re-compressed, as that hides nothing.
        self.assertEqual(choose(dict(HEVC, has_b_frames=2), '.mp4', 17)['method'], 'recompress')
        # And the message names HEVC.
        self.assertIn('Exact starts for HEVC video with B-frames', choice['message'])
        # And a start on a keyframe (picture 21) is a plain copy even with B-frames.
        self.assertEqual(choose(dict(H264, has_b_frames=2), '.mp4', 21)['method'], 'copy')

    # Scenario: HEVC to MKV at picture 17. Failure means MKV loses its exact start (4 pictures up to the next keyframe).
    def test_mkv_hevc_recompresses_up_to_the_next_keyframe(self):
        # MKV, picture 17.
        choice = choose(HEVC, '.mkv', 17)
        # Re-compression of 4 pictures.
        self.assertEqual((choice['method'], choice['frames']), ('recompress', 4))

    # Scenario: the track pairing order is different (reordered=True) for an MP4. Failure means a lead-in is refused
    # for a reason that only matters for MKV appends.
    def test_pairing_order_does_not_stop_a_lead_in(self):
        # A different track pairing order does not matter for a lead-in.
        self.assertEqual(choose(HEVC, '.mp4', 17, reordered=True)['method'], 'lead-in')

    # Scenario: ten situations where no exact start is possible. Failure means the early start comes without its
    # reason, or with the wrong reason, so the person cannot fix the cause (for example by choosing MP4).
    def test_everything_else_starts_early_and_says_why(self):
        # Each pair is the rules' answer and a phrase that its message must contain.
        cases = (
            (choose(H264, '.mkv', 17), 'players decode wrongly'),
            (choose({'codec_name': 'mpeg2video'}, '.mp4', 17), 'H.264 and HEVC'),
            (choose(dict(HEVC, pix_fmt='yuv420p12le'), '.mkv', 17), 'is 12-bit'),
            (choose(dict(HEVC, pix_fmt='yuv444p'), '.mkv', 17), '4:4:4'),
            (choose(dict(HEVC, field_order='tt'), '.mkv', 17), 'is interlaced'),
            (choose(HEVC, '.mkv', 17, reordered=True), 'paired in a different order'),
            # Picture 37 is after the last keyframe, so there is no next keyframe to re-compress up to.
            (choose(HEVC, '.mkv', 37), 'ends before its next keyframe'),
            # An end at picture 18 comes before the next keyframe too.
            (choose(HEVC, '.mkv', 17, end=Fraction(18, 25)), 'ends before its next keyframe'),
            (choose(HEVC, '.mkv', 17, encoder=False), 'x265'),
            (choose(HEVC, '.mkv', 17, appender=False), 'MKVToolNix'),
        )
        # Check each case.
        for choice, words in cases:
            # Every case falls back to the keyframe, names its reason and says the start is early.
            self.assertEqual(choice['method'], 'keyframe', words)
            # The expected reason words appear.
            self.assertIn(words, choice['message'])
            # And the message says the start is early.
            self.assertIn('early', choice['message'])

    # Scenario: a table where no packet is a keyframe. Failure means the rules loop or guess instead of refusing.
    def test_a_video_without_keyframes_is_refused(self):
        # The rules must refuse with ValueError.
        with self.assertRaises(ValueError):
            # Same table but with no keyframe flags at all.
            rules.choose_start_method(HEVC, '.mkv', [dict(p, key=False) for p in PACKETS], 1, None)


# How a start at frame 17 begins, in the rules' own terms (docs/plans/exact-starts.md 4.1). The app's Swift copy of
# the rules is checked against these rows. Each is (codec, pixel format, output, flags, method).
EXACT_START_CASES = (
    ('h264', 'yuv420p', '.mp4', {}, 'lead-in'),
    ('h264', 'yuv420p', '.mov', {}, 'lead-in'),
    ('h264', 'yuv420p', '.mp4', {'has_b_frames': 2}, 'keyframe'),
    ('h264', 'yuv420p', '.mkv', {}, 'keyframe'),
    ('hevc', 'yuv420p', '.mp4', {'has_b_frames': 2}, 'recompress'),
    ('hevc', 'yuv420p', '.mp4', {}, 'recompress'),
    ('hevc', 'yuv422p10le', '.mov', {}, 'lead-in'),
    ('hevc', 'yuv420p', '.mp4', {'prefer': 'lead-in'}, 'lead-in'),
    ('hevc', 'yuv420p', '.mp4', {'prefer': 'recompress'}, 'recompress'),
    ('hevc', 'yuv420p', '.mp4', {'prefer': 'keyframe'}, 'keyframe'),
    ('hevc', 'yuv420p', '.mov', {'width': 100000, 'height': 100000}, 'lead-in'),
    ('hevc', 'yuv420p', '.mov', {'width': 100000, 'height': 100000, 'prefer': 'recompress'}, 'recompress'),
    ('hevc', 'yuv420p', '.mp4', {'has_b_frames': 2, 'prefer': 'lead-in'}, 'recompress'),
    ('hevc', 'yuv422p10le', '.mp4', {'has_b_frames': 2}, 'keyframe'),
    ('hevc', 'yuv420p', '.mkv', {'prefer': 'keyframe'}, 'keyframe'),
    ('hevc', 'yuv420p', '.mkv', {'prefer': 'lead-in'}, 'recompress'),
    ('hevc', 'yuv420p', '.mkv', {}, 'recompress'),
    ('hevc', 'yuv420p10le', '.mkv', {}, 'recompress'),
    ('hevc', 'yuv420p12le', '.mkv', {}, 'keyframe'),
    ('hevc', 'yuv420p', '.mkv', {'field_order': 'tt'}, 'keyframe'),
    ('hevc', 'yuv420p', '.mkv', {'reordered': True}, 'keyframe'),
    ('hevc', 'yuv420p', '.mp4', {'reordered': True}, 'lead-in'),
    ('hevc', 'yuv420p', '.mkv', {'encoder': False}, 'keyframe'),
    ('hevc', 'yuv420p', '.mkv', {'appender': False}, 'keyframe'),
    # Dolby Vision is no longer a row of its own (#74): its video starts as any other HEVC does.
    ('hevc', 'yuv420p', '.mkv', {'side_data_list': [{'side_data_type': 'DOVI configuration record'}]}, 'recompress'),
    ('hevc', 'yuv420p', '.mp4', {'side_data_list': [{'side_data_type': 'DOVI configuration record'}]}, 'recompress'),
    ('mpeg2video', 'yuv420p', '.mp4', {}, 'keyframe'),
    ('mpeg2video', 'yuv420p', '.mkv', {}, 'keyframe'),
)


# Protects the whole decision table row by row, and the wording of the messages for each outcome. The same rows are used
# to check the app's Swift copy of the rules, so a failure here means the Python rules and the written table disagree.
class TableTests(unittest.TestCase):
    # Scenario: each table row run through choose(). Failure names the row (subTest) whose method differs.
    def test_every_row_of_the_method_table(self):
        # Flag names that are settings for the rules; every other flag is part of the video description.
        job = {'reordered', 'encoder', 'appender', 'prefer'}
        # Each row of the table.
        for codec, pixels, extension, flags, method in EXACT_START_CASES:
            # Name the row in a failure.
            with self.subTest(codec=codec, pixels=pixels, extension=extension, flags=flags):
                # Build the video description from the row, adding the flags that describe the video.
                video = {'codec_name': codec, 'pix_fmt': pixels,
                         **{key: value for key, value in flags.items() if key not in job}}
                # Ask the rules with the flags that are settings.
                choice = choose(video, extension, 17, **{key: value for key, value in flags.items() if key in job})
                # The method must match the table.
                self.assertEqual(choice['method'], method)

    # Scenario: the same rows, but checking the number of frames and the message text. Failure means the person is told
    # something that is not what the join will do.
    def test_every_row_says_what_the_join_will_do(self):
        # Same split of flags into video description and settings as above.
        job = {'reordered', 'encoder', 'appender', 'prefer'}
        # Each row of the table.
        for codec, pixels, extension, flags, method in EXACT_START_CASES:
            # Name the row in a failure.
            with self.subTest(codec=codec, extension=extension, flags=flags):
                # Build the video description as in the test above.
                video = {'codec_name': codec, 'pix_fmt': pixels,
                         **{key: value for key, value in flags.items() if key not in job}}
                # Ask for picture 17 with the settings from the row.
                made = choose(video, extension, 17, **{key: value for key, value in flags.items() if key in job})
                # Re-compression covers 4 pictures (17 to 20); every other method reports 6 (the run from keyframe 11).
                self.assertEqual(made['frames'], 4 if method == 'recompress' else 6)
                # A lead-in says the start is exact.
                if method == 'lead-in':
                    # Wording for a lead-in.
                    self.assertIn('starts exactly at frame 17', made['message'])
                # Re-compression has its own wording.
                elif method == 'recompress':
                    # It says which frames are re-compressed and that quality is not lost.
                    self.assertIn('re-compresses frames 17 to 20 (4 frame(s)) without any loss of quality',
                                  made['message'])
                    # What happens if re-compression fails depends on the container and on B-frames.
                    self.assertIn('it starts at keyframe 11 instead' if extension == '.mkv'
                                  else 'keyframe 11 instead and says so' if 'has_b_frames' in flags
                                  else 'hidden lead-in of 6 frame(s) instead', made['message'])
                # Any other outcome is an early start, except notice D (which has its own wording).
                elif made['notice'] != 'D':
                    # Other outcomes say the start is 6 frames early.
                    self.assertIn('6 frame(s) early, at keyframe 11.', made['message'])
                # MP4 or MOV is suggested only where it would start the section exactly.
                if 'Choose MP4 or MOV for an exact start.' in made['message']:
                    # The suggestion is only valid for MKV with H.264 or HEVC without B-frames.
                    self.assertTrue(extension == '.mkv' and codec in {'hevc', 'h264'}
                                    and 'has_b_frames' not in flags, made['message'])

    # Scenario: H.264 with B-frames to MKV. Failure means the app advises MP4, which would not start exactly either.
    def test_mp4_is_not_suggested_for_video_with_b_frames(self):
        # H.264 with B-frames to MKV.
        made = choose(dict(H264, has_b_frames=2), '.mkv', 17)
        # Notice C: not possible in MKV.
        self.assertEqual(made['notice'], 'C')
        # MP4 is not offered, as it would not help.
        self.assertNotIn('Choose MP4', made['message'])

    # Scenario: an "obstacle" text (for example converted sound) given for an MP4 start. Failure means the obstacle is
    # ignored, or wrongly blocks MKV re-compression.
    def test_an_obstacle_keeps_the_keyframe_start_and_says_why(self):
        # MP4 start with an obstacle.
        made = choose(HEVC, '.mp4', 17, obstacle='this join converts sound')
        # It becomes a keyframe start with notice L.
        self.assertEqual((made['method'], made['notice']), ('keyframe', 'L'))
        # The obstacle is quoted in the message.
        self.assertIn('because this join converts sound, so it starts 6 frame(s) early', made['message'])
        # An obstacle to hidden pictures does not stop an MKV re-compression.
        self.assertEqual(choose(HEVC, '.mkv', 17, obstacle='x')['method'], 'recompress')

    # Scenario: tracks paired in another order, and no appender. Failure means those notices (G and D) are lost.
    def test_reasons_that_still_hold_are_kept(self):
        # MKV start with reordered tracks.
        made = choose(HEVC, '.mkv', 17, reordered=True)
        # Notice G.
        self.assertEqual(made['notice'], 'G')
        # The reason is quoted.
        self.assertIn('paired in a different order', made['message'])
        # No appender gives notice D.
        self.assertEqual(choose(HEVC, '.mkv', 17, appender=False)['notice'], 'D')

    # Scenario: picture 21 is a keyframe. Failure means a start on a keyframe is re-encoded for no reason.
    def test_a_start_on_a_keyframe_stays_a_copy(self):
        # Picture 21 is a keyframe, so a copy.
        self.assertEqual(choose(HEVC, '.mp4', 21)['method'], 'copy')

    # Scenario: the packet table is a part of a longer video starting at picture 100. Failure means messages show
    # picture numbers relative to the part instead of the whole video.
    def test_a_part_of_a_table_is_numbered_from_the_whole_video(self):
        # Ask with a table that starts at picture 100 of the video.
        choice = choose(HEVC, '.mp4', 17, first_frame=100)
        # Internal indexes stay relative to the part.
        self.assertEqual((choice['wanted'], choice['first_key']), (16, 10))
        # Shown numbers are 100 higher.
        self.assertIn('starts exactly at frame 117', choice['message'])
        # The MKV message.
        held = choose(HEVC, '.mkv', 17, first_frame=100)['message']
        # Numbers are the whole video's: 117 to 120.
        self.assertIn('re-compresses frames 117 to 120', held)
        # The keyframe is shown as 111.
        self.assertIn('at keyframe 111 instead', held)
        # Even the keyframe-start wording uses the whole-video number.
        self.assertIn('Frame 117', choose(H264, '.mkv', 17, first_frame=100)['message'])


# Protects two safety checks in the worker: FFmpeg must never be given a join that needs lossless re-compression (only
# MKVToolNix can append it), and the forecast must know when track pairing will reorder tracks. A failure means a wrong
# join path is chosen, or the early forecast disagrees with what the join then does.
class GuardTests(unittest.TestCase):
    # Scenario: a method list with, and without, 'recompress'. Failure means FFmpeg could silently join a section it cannot join.
    def test_ffmpeg_never_joins_a_recompressed_start(self):
        # Without re-compression this passes silently.
        worker.refuse_ffmpeg_join(['keyframe', 'copy', 'lead-in'])
        # With it, ExactJoinFailed is raised with a clear message.
        with self.assertRaisesRegex(worker.ExactJoinFailed, 'cannot be joined by FFmpeg'):
            # A recompress step in the list is refused.
            worker.refuse_ffmpeg_join(['keyframe', 'recompress'])

    # Test helper: builds two fake probe results, the first video + two sounds (aac, ac3), the second as given, and
    # two file paths. Each codec name becomes one stream; 'hevc' is video and anything else is audio.
    def movies(self, second):
        # Inner helper that makes one probe result from a list of codec names.
        def movie(codecs):
            # One stream per codec name: video for hevc, otherwise audio.
            return {'streams': [{'index': index, 'codec_type': 'video' if codec == 'hevc' else 'audio',
                                 'codec_name': codec} for index, codec in enumerate(codecs)]}
        # First movie has hevc, aac and ac3; second movie as given.
        return [movie(['hevc', 'aac', 'ac3']), movie(second)], [Path('a.mkv'), Path('b.mkv')]

    # Scenario: the second file has its sounds as ac3, aac (swapped). Failure means the forecast misses a reorder, or
    # the forecast itself changes the stream order it only looked at.
    def test_the_forecast_finds_tracks_that_pairing_will_reorder(self):
        # Second file lists ac3 before aac.
        movies, sources = self.movies(['hevc', 'ac3', 'aac'])
        # Remember the order before the forecast.
        before = [track['index'] for track in movies[1]['streams']]
        # The forecast says the order will change.
        self.assertTrue(worker.forecast_reordered(movies, sources))
        # The forecast must not reorder the caller's data.
        self.assertEqual([track['index'] for track in movies[1]['streams']], before)
        # A pairing the user chose is written into the staged files in order.
        self.assertFalse(worker.forecast_reordered(movies, sources, layout=[]))

    # Scenario: matching order, a different codec (dts), and a missing track. Failure means false alarms.
    def test_the_forecast_is_no_when_order_matches_or_tracks_cannot_be_matched(self):
        # Three second-file layouts that need no reordering.
        for second in (['hevc', 'aac', 'ac3'], ['hevc', 'aac', 'dts'], ['hevc', 'aac']):
            # Name the layout in a failure.
            with self.subTest(second=second):
                # The forecast must say no.
                self.assertFalse(worker.forecast_reordered(*self.movies(second)))


# Protects the join check (the app's preview of where each start will fall) with real small H.264 files: it must read
# only the pictures around each start, never the whole file, and still report the right method and frame counts. A
# failure means the check is slow on long films, or reports a different start than the join will make. Skipped without x265.
@unittest.skipUnless(media.has_encoder('libx265') and media.FFMPEG, 'needs FFmpeg with x265')
class JoinCheckStartTests(unittest.TestCase):
    """The join check says where each start will fall, reading only the pictures around it."""

    # Builds the two shared clips once for all tests in the class, in a temporary folder removed at the end.
    @classmethod
    def setUpClass(cls):
        # Temporary folder.
        folder = tempfile.TemporaryDirectory()
        # Register the cleanup so it runs after the class.
        cls.addClassCleanup(folder.cleanup)
        # Keep the path.
        cls.folder = Path(folder.name)
        # A hundred seconds with a keyframe every two, and ninety with one every forty.
        cls.often = cls.make('often.mp4', 100, 20)
        # Second clip with a keyframe every 40 seconds (400 pictures at 10 per second).
        cls.seldom = cls.make('seldom.mp4', 90, 400)

    # Makes one small 10 pictures-a-second H.264 clip with fixed keyframe spacing (gop pictures) and no B-frames.
    @classmethod
    def make(cls, name, seconds, gop):
        # Output path.
        path = cls.folder / name
        # -bf 0 no B-frames; -g and -keyint_min fix the group size; -sc_threshold 0 stops scene-cut keyframes.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
                  f'testsrc2=s=160x90:r=10:d={seconds}', '-c:v', 'libx264', '-bf', 0, '-g', gop, '-keyint_min', gop,
                  '-sc_threshold', 0, '-pix_fmt', 'yuv420p', path)
        # Give back the path.
        return path

    # Test helper: runs the worker's join check for the given trims and returns the reported "starts" list and the
    # list of FFprobe packet reads it made. Fails if the check reads whole files (read_clip_packets and scan_join_packets are trapped).
    def check(self, trims, sources=None):
        # Default sources: both clips.
        sources = sources or [self.often, self.seldom]
        # The job as the app sends it.
        job = {'sources': list(map(str, sources)), 'destination': str(self.folder / 'out.mp4'), 'trims': trims}
        # Keep the real command runner but record every command, so the read ranges can be inspected afterwards.
        real, commands = worker.run, []

        # Recording wrapper around worker.run.
        def seen(*command):
            # Record the command.
            commands.append(command)
            # Run it for real.
            return real(*command)

        # Patch the run log, the runner and the two whole-file readers (which must not be called at all).
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch.object(worker, 'run', seen), \
                patch.object(worker, 'read_clip_packets', side_effect=AssertionError('the whole file was read')), \
                patch.object(worker, 'scan_join_packets', side_effect=AssertionError('the whole file was read')), \
                patch('sys.stdout', new_callable=io.StringIO) as printed:
            # Run the join check with the patches active.
            worker.run_join_check(job)
        # The check prints one line MEEDYA_JOIN_CHECK=<json>; find it.
        line = next(line for line in printed.getvalue().splitlines() if line.startswith('MEEDYA_JOIN_CHECK='))
        # Commands that read packets at all.
        reads = [command for command in commands if any('packet=' in str(part) for part in command)]
        # The space estimate reads the sizes of the packets in each section's own stretch (D-153): never the whole file.
        sizes = [command for command in reads if 'packet=stream_index,size,pts_time,flags' in command]
        # Each size read.
        for command in sizes:
            # A read interval is "begin%end" in seconds; each must be shorter than 120 s.
            begin, end = command[command.index('-read_intervals') + 1].split('%')
            # The interval must be shorter than 120 seconds.
            self.assertLess(float(end) - float(begin), 120, command)
        # What remains are the reads that look for keyframes around the starts.
        reads = [command for command in reads if command not in sizes]
        # The JSON report's starts list, and the other reads.
        return json.loads(line.split('=', 1)[1])['starts'], reads

    # Test helper: the -read_intervals values used for one source file (the source path is each command's last word).
    def intervals(self, reads, source):
        # Every read must have limited itself to an interval.
        self.assertTrue(all('-read_intervals' in command for command in reads), reads)
        # The interval of each read for the given source.
        # The frame rate notice (#791) reads the first four seconds of every clip; it is not part of looking for a start.
        return [interval for command in reads if command[-1] == str(source)
                for interval in [command[command.index('-read_intervals') + 1]] if interval != '%+4']

    # Scenario: a start at 71.5 s of the 100 s clip. Failure means the check reads far more than the window around it.
    def test_only_the_window_around_each_start_is_read(self):
        # Start at 71.5 s, end at 80 s, and an unchanged second clip.
        starts, reads = self.check([{'start': '71.5', 'end': '80'}, {}])
        # Take the message out so the rest can be compared whole.
        message = starts[0].pop('message')
        # Only the starts list is compared, with the message removed.
        self.assertEqual(starts, [{'clip': 0, 'frame': 716, 'method': 'lead-in', 'frames': 15, 'extraBytes': 0}])
        # The message wording for a lead-in.
        self.assertTrue(message.startswith('About frame 716 is not a keyframe. The join keeps the 15 frame(s) before '
                                           'it hidden, so this section starts exactly at frame 716.'), message)
        # First read is the first 64 packets (how the clip begins); second is the window around the start.
        first, window = self.intervals(reads, self.often.resolve())
        # The read intervals: the first picture packets, then a window from 41.5 s to 101.5 s.
        self.assertEqual((first, window), ('%+#64', '41.500000%101.500000'))
        # A clip with no start is looked at only for how it begins, in its first 120 packets (#166).
        self.assertEqual(self.intervals(reads, self.seldom.resolve()), ['%+#120'])
        # The window held fewer pictures than the clip.
        self.assertLess(len(worker.window_packets(self.often, 0, window)), 700)

    # Scenario: a start at picture 451 of a clip with keyframes 40 s apart. Failure means the check never widens its
    # window, or widens more than once, when no keyframe follows.
    def test_the_window_widens_once_when_no_keyframe_follows(self):
        # Start at picture 451 of the second clip.
        starts, reads = self.check([{}, {'start': '451', 'unit': 'frames'}])
        # Clip 1, picture 451, 50 frames.
        self.assertEqual((starts[0]['clip'], starts[0]['frame'], starts[0]['frames']), (1, 451, 50))
        # Three reads: the start of the file, a first window, and a wider second window.
        self.assertEqual(self.intervals(reads, self.seldom.resolve()),
                         ['%+#64', '15.000000%75.000000', '0.000000%165.000000'])

    # Scenario: a start at 70 s, which is a keyframe. Failure means the check reports work where there is none.
    def test_a_start_on_a_keyframe_is_a_copy_without_a_message(self):
        # Start at 70 s, on a keyframe.
        starts, _ = self.check([{'start': '70'}, {}])
        # A copy, no frames and no message.
        self.assertEqual((starts[0]['method'], starts[0]['frames'], starts[0]['message']), ('copy', 0, ''))

    # Scenario: a start 500 s into a 100 s clip. Failure means one bad start makes the whole check raise.
    def test_a_start_past_the_end_does_not_stop_the_check(self):
        # Start at 500 s, past the end.
        starts, _ = self.check([{'start': '500'}, {}])
        # The method is None (unknown).
        self.assertIsNone(starts[0]['method'])
        # The message says it could not be read.
        self.assertIn('could not be read in advance', starts[0]['message'])


# Protects the single sentence the join prints when a section starts early. A failure means the log line is wrong.
class EarlyStartLineTests(unittest.TestCase):
    """The join's own words, from every picture of the clip."""

    # Scenario: wanted 0.64 s, keyframe at 0.4 s. Failure means the wording or the frame counts are wrong.
    def test_says_how_early_a_section_starts(self):
        # Wanted 0.64 s with the keyframe at 0.4 s gives 6 early frames.
        self.assertEqual(worker.early_start_line(PACKETS, Fraction(16, 25), Fraction(2, 5)),
                         'frame 17 is not a keyframe, so this section starts 6 frame(s) early, at keyframe 11.')

    # Scenario: no start, or a start that begins exactly where asked. Failure means a needless line is printed.
    def test_says_nothing_when_it_starts_where_asked(self):
        # Two cases where nothing starts early.
        for start, begins in ((None, 0), (Fraction(2, 5), Fraction(2, 5))):
            # Each gives None.
            self.assertIsNone(worker.early_start_line(PACKETS, start, begins))


# Protects plan_exact_start: which packets of each track are kept, and the timing values, for a lead-in, a re-compression
# and a keyframe start, plus the refusal of a subtitle that spans the start. A failure means sound or subtitles start at
# the wrong place, or a cut subtitle is shown wrongly.
class PlanTests(unittest.TestCase):
    # Sound in eighth-of-a-second pieces and one subtitle clear of every cut.
    SOUND = [{'pts': Fraction(n, 8) + 1, 'duration': Fraction(1, 8), 'key': True} for n in range(13)]
    # One subtitle at 1.7 s for 0.1 s.
    TEXT = [{'pts': Fraction(1) + Fraction(7, 10), 'duration': Fraction(1, 10), 'key': True}]

    # Test helper: chooses a method with the rules, then builds the plan for it. Track 0 is video, 1 sound, 2 subtitles.
    def plan(self, video, extension, frame, text=None, **ask):
        # The start time of the wanted picture.
        start = Fraction(frame - 1, 25)
        # Packets by track number; text overrides the default subtitle table when given.
        packets = {0: PACKETS, 1: self.SOUND, 2: self.TEXT if text is None else text}
        # The rules' choice for that start.
        choice = rules.choose_start_method(video, extension, PACKETS, start, None, **ask)
        # Track 2 is the one text (subtitle) track.
        return worker.plan_exact_start(packets, 0, start, None, {2}, choice)

    # Scenario: HEVC to MP4 with a lead-in asked for. Failure means the copy does not start at the keyframe, or the
    # shown start and hidden length are wrong, or sound/subtitles do not follow the first picture seen.
    def test_a_lead_in_copies_from_the_keyframe_and_hides_the_rest(self):
        # Plan the lead-in case.
        plan = self.plan(HEVC, '.mp4', 17, prefer=rules.LEAD_IN)
        # Copying begins at the keyframe, packet index 10.
        self.assertEqual(plan['kept'][0][0], 10)
        # Copy from 0.4 s, show from 0.64 s, hide 0.24 s.
        self.assertEqual((plan['from_time'], plan['shown_from'], plan['lead_in']),
                         (Fraction(2, 5), Fraction(16, 25), Fraction(6, 25)))
        # Sound and subtitles from the first picture seen.
        self.assertEqual(self.SOUND[plan['kept'][1][0]]['pts'], Fraction(7, 4))
        # The subtitle at index 0 is kept.
        self.assertEqual(plan['kept'][2], [0])

    # Scenario: HEVC to MKV at picture 17. Failure means the plan does not copy from the next keyframe, or loses the
    # list of pictures to re-compress.
    def test_recompression_copies_from_the_next_keyframe(self):
        # Plan the re-compression case.
        plan = self.plan(HEVC, '.mkv', 17)
        # Copying resumes at the next keyframe (index 20).
        self.assertEqual(plan['kept'][0][0], 20)
        # The pictures to re-compress are 17 to 20 (indexes 16 to 19), listed by their times.
        self.assertEqual(plan['recompress'], [PACKETS[n]['pts'] for n in range(16, 20)])
        # Re-compression starts at picture 17 and copying resumes at the next keyframe's time.
        self.assertEqual((plan['from_time'], plan['key_pts']), (Fraction(16, 25), PACKETS[20]['pts']))
        # The first kept sound packet must not begin before the first wanted picture.
        self.assertGreaterEqual(self.SOUND[plan['kept'][1][0]]['pts'], PACKETS[16]['pts'])

    # Scenario: H.264 to MKV, which is started at the keyframe. Failure means the old keyframe plan changed.
    def test_a_keyframe_start_is_planned_as_before(self):
        # Plan the keyframe case.
        plan = self.plan(H264, '.mkv', 17)
        # Copying begins at the keyframe, index 10.
        self.assertEqual(plan['kept'][0][0], 10)
        # Starting at the keyframe: nothing is hidden, so the copy time equals the shown time.
        self.assertEqual(plan['from_time'], plan['shown_from'])

    # Scenario: a subtitle that begins before the start and ends after it. Failure means half a subtitle is silently
    # kept or dropped instead of refusing the cut.
    def test_a_subtitle_across_the_chosen_start_is_refused(self):
        # A subtitle from 1.6 s to 1.7 s, across the start of picture 17 at 1.64 s.
        across = [{'pts': Fraction(1) + Fraction(6, 10), 'duration': Fraction(1, 10), 'key': True}]
        # The plan must refuse.
        with self.assertRaisesRegex(ValueError, 'subtitle is on screen'):
            # Plan with the subtitle that spans the start.
            self.plan(HEVC, '.mp4', 17, across)


# Run the tests when this file is executed directly.
if __name__ == '__main__':
    # unittest.main discovers and runs the tests of this file.
    unittest.main()
