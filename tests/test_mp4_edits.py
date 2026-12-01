# Exercise hiding lead-in pictures with edit lists.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Tests for the edit writer. The media tests need FFmpeg and are skipped without it.

The lead-in tests use video alone; joins with sound are measured in test_joining.py.
"""
import copy
from fractions import Fraction
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import library_metadata as library
import mp4_edits

FFMPEG, FFPROBE = shutil.which('ffmpeg'), shutil.which('ffprobe')


class OffsetTests(unittest.TestCase):
    def table(self, *offsets):
        stco = library.box(b'stco', bytes(4) + struct.pack(f'>I{len(offsets)}I', len(offsets), *offsets))
        return library.box(b'trak', library.box(b'mdia', library.box(b'minf', library.box(b'stbl', stco))))

    def test_offsets_past_four_gigabytes_become_wide(self):
        far = 0xFFFFFFFF - 10
        index = mp4_edits.new_index([(b'trak', self.table(1000, far)[8:])], 500, len(self.table(1, 2)) - 20)
        self.assertIn(b'co64', index)
        at = index.index(b'co64') + 4
        count = struct.unpack_from('>I', index, at + 4)[0]
        first, second = struct.unpack_from(f'>{count}Q', index, at + 8)
        grown = len(index) - (len(self.table(1, 2)) - 20)
        self.assertEqual((first, second), (1000 + grown, far + grown))

    def test_offsets_before_the_index_stay(self):
        index = mp4_edits.new_index([(b'trak', self.table(100, 200)[8:])], 10_000, 50)
        self.assertEqual(struct.unpack_from('>2I', index, index.index(b'stco') + 12), (100, 200))


RATE, FRAME, SCALE = 48000, 1024, 16000


def part(packets=189, lead=-1024, cut=False, skip=1024, name='b.mp4'):
    """One section's AAC sound. lead is given in samples from the first shown picture."""
    return {'rate': RATE, 'packets': packets, 'frame': FRAME, 'skip': skip, 'padding': 0, 'lead': Fraction(lead, RATE),
            'cut': cut, 'name': name}


class PlannerTests(unittest.TestCase):
    """Where the sound switches from one section to the next (docs/plans/exact-starts.md 4.10.5)."""

    def place(self, *parts, seconds=4):
        length = seconds * SCALE
        return mp4_edits.place_sound(list(parts), [n * length for n in range(len(parts))], len(parts) * length,
                                     SCALE, RATE)

    def test_whole_clips_switch_exactly_where_the_picture_does(self):
        edits, rounding, lap = self.place(part(), part(), part())
        self.assertEqual(edits, [(64000, 1024), (64000, 189 * 1024 + 1024), (64000, 378 * 1024 + 1024)])
        self.assertEqual((rounding, lap), (0, 0))

    def test_apples_start_skip_switches_64_samples_early(self):
        edits, _, lap = self.place(part(190, -2112, skip=2112), part(190, -2112, skip=2112))
        self.assertEqual(edits[1][1], 190 * 1024 + 2048)
        self.assertEqual(lap, Fraction(round(Fraction(64, RATE) * SCALE), SCALE))
        self.assertEqual(edits[0][0], 64000 - round(Fraction(64, RATE) * SCALE))

    def test_a_time_rounded_to_the_millisecond_still_switches_on_the_picture(self):
        # Matroska gives a 1024-sample skip as 21 ms. Without the tolerance the switch would be a frame early.
        edits, _, _ = self.place(part(lead=-1008), part(lead=-1008))
        self.assertEqual(edits[1][1], 189 * 1024 + 1024)

    def test_a_trimmed_section_switches_at_the_latest_boundary_before_its_picture(self):
        # The picture is 2.5 packets into the later section's sound, which begins with a cut.
        edits, _, lap = self.place(part(99, -2048, True), part(99, -2560, True), seconds=2)
        self.assertEqual(edits[0], (edits[0][0], 2048))
        self.assertEqual(edits[1][1], 99 * 1024 + 2048)
        self.assertAlmostEqual(float(lap), 512 / RATE, delta=1 / SCALE)

    def test_the_packet_that_only_starts_the_decoder_is_never_used(self):
        # The picture is half a packet into the section: the only boundary allowed is after it.
        edits, _, lap = self.place(part(99, -2048, True), part(99, -1536, True), seconds=2)
        self.assertEqual(edits[1][1], 99 * 1024 + 1024)
        self.assertGreater(lap, 0)

    def test_a_section_a_few_milliseconds_short_is_covered_by_its_own_coded_sound(self):
        # Audible sound ends 4 ms early, but the end padding in the last packet reaches past the pictures.
        edits, _, lap = self.place(part(189, -1024), part())
        self.assertEqual((edits[1][1], lap), (189 * FRAME + 1024, 0))
        # With one packet fewer the coded sound ends early, so the switch moves a frame earlier.
        edits, _, lap = self.place(part(188, -832), part())
        self.assertEqual(edits[1][1], 188 * FRAME)
        self.assertGreater(lap, 0)

    def test_a_gap_the_earlier_sound_cannot_cover_is_refused_in_plain_words(self):
        with self.assertRaisesRegex(ValueError, r'the sound of clip 2 \(b.mp4\) stops 1\d\d ms before its pictures do'):
            self.place(part(name='a.mp4'), part(180), part(name='c.mp4'))

    def test_sound_that_starts_late_is_refused_in_plain_words(self):
        with self.assertRaisesRegex(ValueError, r'clip 2 \(b.mp4\) starts 40 ms after its pictures do'):
            self.place(part(), part(lead=1920))

    def test_sound_less_than_a_frame_late_lets_the_earlier_sound_run_on(self):
        edits, _, lap = self.place(part(200), part(lead=480))
        self.assertEqual(edits[1], (edits[1][0], 200 * 1024))
        self.assertEqual(edits[0][0], 64000 + 160)
        self.assertEqual(lap, 0)

    def test_only_the_first_section_may_open_with_an_empty_edit(self):
        edits, _, _ = self.place(part(lead=480), part())
        self.assertEqual(edits[:2], [(160, -1), (64000 - 160, 0)])
        self.assertEqual([media for _, media in edits].count(-1), 1)

    def test_the_last_sound_may_end_before_the_video(self):
        edits, _, _ = self.place(part(), part(95))
        self.assertEqual(edits[1], ((95 * 1024 - 1024) // 3, 189 * 1024 + 1024))


def atom_header(kind, *values):
    return struct.pack(f'>{len(values)}I', *values)


def movie_of(parts, video_edits, sound_edits):
    """The boxes of a file with 25 pictures a second and one AAC track, as check 3a reads them."""
    def full(kind, *values):
        return library.box(kind, atom_header(kind, 0, *values))

    def trak(handler, scale, duration, runs, edits):
        stts = library.box(b'stts', struct.pack('>II', 0, len(runs)) + b''.join(struct.pack('>II', *r) for r in runs))
        media = library.box(b'mdia', full(b'mdhd', 0, 0, scale, duration, 0)
                            + library.box(b'hdlr', bytes(8) + handler + bytes(13))
                            + library.box(b'minf', library.box(b'stbl', stts)))
        return (b'trak', mp4_edits._edit_box(edits) + media)

    seconds = sum(duration for duration, _ in video_edits)
    pictures = len(video_edits) * 100
    packets = sum(section['packets'] for section in parts)
    return [(b'mvhd', atom_header(b'mvhd', 0, 0, 0, SCALE, seconds) + bytes(80)),
            trak(b'vide', SCALE, pictures * 640, [(pictures, 640)], video_edits),
            trak(b'soun', RATE, packets * FRAME, [(packets, FRAME)], sound_edits)]


class PlacementCheckTests(unittest.TestCase):
    """Check 3a reads the written tables alone. It must catch each way of putting the sound wrong."""

    def setUp(self):
        self.parts = [part(), part(), part()]
        self.sections = [{'pictures': 100, 'lead_in': 0, 'length': Fraction(4), 'sound': [section]}
                         for section in self.parts]
        self.video = [(64000, n * 64000) for n in range(3)]
        self.sound, _, _ = mp4_edits.place_sound(self.parts, [n * 64000 for n in range(3)], 192000, SCALE, RATE)

    def check(self, sound, message=None):
        movie = movie_of(self.parts, self.video, sound)
        if message is None:
            mp4_edits._check_placement(movie, self.sections)
        else:
            with self.assertRaisesRegex(ValueError, message):
                mp4_edits._check_placement(movie, self.sections)

    def changed(self, number, duration=0, media=0):
        edits = list(self.sound)
        edits[number] = edits[number][0] + duration, edits[number][1] + media
        return edits

    def test_the_planned_edits_pass(self):
        self.check(self.sound)

    def test_each_fault_is_caught(self):
        (first, one), (second, two), (third, three) = self.sound
        self.check([(first, one), (second - 160, two), (160, -1), (third, three)], 'empty edit inside it')
        self.check([(first + second, one), (third, three)], 'one sound edit for each section')
        self.check(self.changed(1, media=1), 'whole sound frame')
        self.check(self.changed(1, media=-FRAME), 'out of step')
        self.check(self.changed(1, media=-2 * FRAME), 'another section')
        self.check(self.changed(0, duration=1000), 'another section')
        self.check(self.changed(2, duration=1), 'longer than the video')
        self.check(self.changed(2, duration=-1000), 'before the video although sound is left')

    def cut_second_section(self):
        """The second section starts with six packets from before its cut."""
        self.parts[1] = part(195, -6 * FRAME, True)
        self.sections[1]['sound'] = [self.parts[1]]
        self.sound, _, _ = mp4_edits.place_sound(self.parts, [n * 64000 for n in range(3)], 192000, SCALE, RATE)
        self.check(self.sound)

    def moved(self, frames):
        """The switch into the second section moved earlier by whole frames, keeping the sound in step."""
        ticks = frames * FRAME * SCALE // RATE
        (first, one), (second, two), last = self.sound
        return [(first - ticks, one), (second + ticks, two - frames * FRAME), last]

    def test_a_switch_too_far_before_its_picture_is_caught(self):
        self.cut_second_section()
        self.check(self.moved(3), 'too far from its first picture')

    def test_the_decoder_start_up_packet_of_a_cut_may_not_play(self):
        self.cut_second_section()
        self.check(self.moved(6), 'before its sound can be used')

    def test_a_wrong_sample_duration_is_caught(self):
        movie = movie_of(self.parts, self.video, self.sound)
        self.parts[0] = part()
        self.sections[0]['sound'] = [dict(self.parts[0], frame=2048)]
        with self.assertRaisesRegex(ValueError, 'does not last one sound frame'):
            mp4_edits._check_placement(movie, self.sections)

    def test_a_long_late_start_of_the_first_section_is_not_accepted_by_the_check(self):
        # The planner writes the one empty edit the design allows, but check 3a bounds every switch to one frame
        # or the start skip from its picture, so a start this late goes to the drift decision instead.
        self.parts[0] = part(lead=1920)
        self.sections[0]['sound'] = [self.parts[0]]
        sound, _, _ = mp4_edits.place_sound(self.parts, [n * 64000 for n in range(3)], 192000, SCALE, RATE)
        self.assertEqual(sound[0], (640, -1))
        self.check(sound, 'too far from its first picture')


def as_exported(times, parts):
    """The tables a file already has, in the form decode_delay_tables returns them: nothing is rebuilt."""
    decode, clock = [], 0
    for _, duration in times:
        decode.append(clock)
        clock += duration
    return {'stts': mp4_edits._merged((1, duration) for _, duration in times),
            'offsets': [shown - at for (shown, _), at in zip(times, decode)],
            'media': [media for _, media, _ in parts], 'duration': clock, 'delay': None}


class DecodeDelayTests(unittest.TestCase):
    """The decode-delay rule (docs/plans/exact-starts.md 4.12, E17 a)."""

    # Two sections of six pictures, 10 ticks each, in stored order I P B B P B with two ticks of delay: pictures
    # are shown 20 ticks after the start of their section's decoding. The second section's export gave it 15 ticks
    # more delay, and it hides its first two shown pictures.
    SHOWN = (0, 30, 10, 20, 50, 40)

    def times(self, extra=15):
        result = [(20 + shown, 10) for shown in self.SHOWN]
        result[-1] = result[-1][0], 10 + extra
        return result + [(80 + shown + extra, 10) for shown in self.SHOWN]

    def rebuilt(self, hidden=2, extra=15):
        second = sorted(time for time, _ in self.times(extra)[6:])[hidden]
        return mp4_edits.decode_delay_tables(self.times(extra), [(6, 20, 60), (6, second, 60 - 10 * hidden)])

    def check(self, tables, hidden):
        """Every edit's delay is the same, no offset is negative and decode times increase."""
        decode, clock = [], 0
        for count, duration in tables['stts']:
            for _ in range(count):
                self.assertGreater(duration, 0)
                decode.append(clock)
                clock += duration
        shown = [at + offset for at, offset in zip(decode, tables['offsets'])]
        self.assertTrue(all(offset >= 0 for offset in tables['offsets']))
        delays = {media - next(at for at, time in zip(decode, shown) if time >= media) for media in tables['media']}
        self.assertEqual(delays, {tables['delay']})
        # Display times inside each section keep their spacing.
        for first in (0, 6):
            self.assertEqual([time - shown[first] for time in shown[first:first + 6]], list(self.SHOWN))
        return shown

    def test_a_lead_in_section_gets_the_same_delay_as_a_whole_one(self):
        tables = self.rebuilt()
        # Section 2's first stored picture that is shown is its second, 10 ticks before the edit starts in order of
        # display (eps), and a picture is shown at most 10 ticks before the one stored in its place (r).
        self.assertEqual(tables['delay'], 20)
        shown = self.check(tables, 2)
        # Section 1 starts at the decode delay. Section 2's hidden pictures follow the end of section 1's edit.
        self.assertEqual(tables['media'], [20, 80 + 20])
        self.assertEqual(min(shown[6:]), 80)
        self.assertEqual(tables['stts'][-1][1], 10)

    def test_whole_sections_continue_in_the_media_so_that_their_edits_can_be_one(self):
        tables = self.rebuilt(hidden=0)
        self.assertEqual(tables['delay'], 10)
        self.assertEqual(tables['media'], [10, 70])
        self.check(tables, 0)

    def test_a_longer_edit_holds_the_last_picture(self):
        tables = mp4_edits.decode_delay_tables(self.times(0), [(6, 20, 75), (6, 80, 60)])
        self.assertEqual(tables['media'], [10, 85])
        durations = [each for count, each in tables['stts'] for _ in range(count)]
        # The picture stored last in section 1 carries the hold of 15 ticks.
        self.assertEqual((durations[5], durations[4], durations[11]), (25, 10, 10))

    def test_unreadable_sections_are_refused(self):
        with self.assertRaisesRegex(ValueError, 'first shown picture'):
            mp4_edits.decode_delay_tables(self.times(), [(6, 21, 60), (6, 95, 60)])
        with self.assertRaisesRegex(ValueError, 'expected number'):
            mp4_edits.decode_delay_tables(self.times(), [(6, 20, 60)])


@unittest.skipUnless(FFMPEG and FFPROBE, 'FFmpeg is not installed')
class MediaTests(unittest.TestCase):
    def make(self, folder, name, video=('-c:v', 'libx264', '-bf', '3'), extra=(), rotate=False):
        path = Path(folder, name)
        command = [FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=25:d=6', *video,
                   '-g', '25', '-keyint_min', '25', '-sc_threshold', '0', '-pix_fmt', 'yuv420p', *extra, str(path)]
        subprocess.run(command, check=True, capture_output=True)
        if rotate:
            turned = Path(folder, 'turned-' + name)
            subprocess.run([FFMPEG, '-v', 'error', '-y', '-display_rotation', '90', '-i', str(path), '-c', 'copy',
                            str(turned)], check=True)
            return turned
        return path

    def frames(self, path):
        output = subprocess.run([FFMPEG, '-v', 'error', '-noautorotate', '-i', str(path), '-map', '0:v', '-f',
                                 'framemd5', '-'], capture_output=True, text=True, check=True).stdout
        return [line.split(',')[-1].strip() for line in output.splitlines() if not line.startswith('#')]

    def sections(self, *counts):
        return [{'pictures': count, 'lead_in': hidden, 'length': Fraction(count - hidden, 25), 'sound': []}
                for count, hidden in counts]

    def write(self, source, output, sections):
        plan = mp4_edits.write_join_edits(source, output, sections)
        mp4_edits.verify_join_edits(source, output, plan, sections, FFPROBE)
        return plan

    def check(self, source):
        # Three sections of two seconds, hiding 0, 7 and 13 pictures.
        sections = self.sections((50, 0), (50, 7), (50, 13))
        output = source.with_name('hidden-' + source.name)
        self.write(source, output, sections)
        original = self.frames(source)
        self.assertEqual(self.frames(output), original[:50] + original[57:100] + original[113:150])
        return output

    def test_h264_with_reordered_pictures_in_mp4_and_mov(self):
        with tempfile.TemporaryDirectory() as folder:
            for name, extra in (('a.mp4', ()), ('b.mov', ()), ('c.mp4', ('-movflags', '+faststart'))):
                self.check(self.make(folder, name, extra=extra))

    def test_a_turned_picture_stays_turned(self):
        with tempfile.TemporaryDirectory() as folder:
            source = self.make(folder, 'r.mp4', rotate=True)
            output = self.check(source)
            def turned(path):
                return json.loads(subprocess.run([FFPROBE, '-v', 'error', '-select_streams', 'v', '-show_entries',
                                                  'stream_side_data', '-of', 'json', str(path)],
                                                 capture_output=True, text=True, check=True).stdout)
            self.assertEqual(turned(source), turned(output))

    def test_hevc_with_open_groups(self):
        encoders = subprocess.run([FFMPEG, '-hide_banner', '-encoders'], capture_output=True, text=True).stdout
        if ' libx265 ' not in encoders:
            self.skipTest('x265 is not available')
        with tempfile.TemporaryDirectory() as folder:
            source = self.make(folder, 'h.mp4', video=('-c:v', 'libx265', '-x265-params',
                                                       'log-level=none:bframes=3:open-gop=1', '-tag:v', 'hvc1'))
            output = source.with_name('hidden-h.mp4')
            self.write(source, output, self.sections((150, 9)))
            self.assertEqual(self.frames(output), self.frames(source)[9:])

    def test_a_wrong_plan_is_caught(self):
        with tempfile.TemporaryDirectory() as folder:
            source = self.make(folder, 'w.mp4')
            output = source.with_name('hidden-w.mp4')
            sections = self.sections((150, 9))
            plan = self.write(source, output, sections)
            position = next(p for p in plan['visible'])
            plan['visible'][position] = plan['visible'][position][1:]
            with self.assertRaisesRegex(ValueError, 'planned pictures'):
                mp4_edits.verify_join_edits(source, output, plan, sections, FFPROBE)

    def test_an_empty_edit_inside_the_sound_is_caught_by_what_ffmpeg_plays(self):
        # The fault of the earlier writer (E16 c): FFmpeg plays the opening of the track in such a gap.
        with tempfile.TemporaryDirectory() as folder:
            source = self.make(folder, 'g.mp4', extra=('-c:a', 'aac', '-shortest'),
                               video=('-f', 'lavfi', '-i', 'anoisesrc=r=48000:a=0.3:d=6', '-c:v', 'libx264'))
            output = source.with_name('gap.mp4')
            packets = sum(1 for p in mp4_edits._packets(FFPROBE, source, True) if p['stream_index'] == 1)
            sections = [{'pictures': 150, 'lead_in': 0, 'length': Fraction(6), 'sound': [
                part(packets, name='g.mp4')]}]
            plan = mp4_edits.write_join_edits(source, output, sections)
            mp4_edits.verify_join_edits(source, output, plan, sections, FFPROBE)
            position = next(p for p in plan['timing'])
            [(duration, media)] = plan['edits'][position]
            half = duration // 2
            rate_per_tick = Fraction(RATE, plan['scale'])
            plan['edits'][position] = [(half, media), (plan['scale'] // 5, -1),
                                       (duration - half - plan['scale'] // 5,
                                        media + round((half + plan['scale'] // 5) * rate_per_tick))]
            bad = source.with_name('bad.mp4')
            with patch.object(mp4_edits, 'plan_join_edits', return_value=plan):
                mp4_edits.write_join_edits(source, bad, sections)
            with self.assertRaisesRegex(ValueError, 'empty edit inside it'):
                mp4_edits.verify_join_edits(source, bad, plan, sections, FFPROBE)
            with patch.object(mp4_edits, '_check_placement'), \
                    self.assertRaisesRegex(ValueError, 'planned sound'):
                mp4_edits.verify_join_edits(source, bad, plan, sections, FFPROBE)

    def late_second_section(self, source, output, first=50, ticks_ms=21):
        """A copy of source whose pictures from number first on are decoded earlier, with the same display times, so
        that they have a longer decode delay, as an export that gives each section its own delay does (R2)."""
        with source.open('rb') as file:
            movie = library.mp4_movie_index(file)[2]
        position, video, scale = mp4_edits._video(movie)
        times = mp4_edits.sample_times(video)
        bump = scale * ticks_ms // 1000
        durations = [duration for _, duration in times]
        decode = [sum(durations[:number]) for number in range(len(durations))]
        offsets = [shown - at for (shown, _), at in zip(times, decode)]
        durations[first - 1] -= bump
        self.assertGreater(durations[first - 1], 0)
        offsets = [offset + (bump if number >= first else 0) for number, offset in enumerate(offsets)]
        tables = {'stts': mp4_edits._merged((1, each) for each in durations), 'offsets': offsets,
                  'duration': sum(durations)}
        plan = {'scale': scale, 'total': round(len(times) / 25 * scale), 'video': {position: tables},
                'edits': {position: mp4_edits._edits(video)}}
        with source.open('rb') as file:
            size = file.seek(0, 2)
            _, start, length, _ = next(e for e in library.find_boxes(file, 0, size) if e[0] == b'moov')
            index = mp4_edits.new_index(mp4_edits.apply_edits(movie, plan), start + length, length)
            file.seek(0)
            head = file.read(start)
            file.seek(start + length)
            output.write_bytes(head + index + file.read())
        return output

    def test_unequal_decode_delays_are_rebuilt_and_the_checks_catch_them(self):
        """R2: an export that gives later sections their own decode delay (docs/plans/exact-starts.md 4.12, test 6)."""
        with tempfile.TemporaryDirectory() as folder:
            clean = self.make(folder, 'u.mp4')
            source = self.late_second_section(clean, Path(folder, 'late.mp4'))
            sections = self.sections((50, 0), (50, 0), (50, 0))
            output = Path(folder, 'fixed.mp4')
            self.write(source, output, sections)
            self.assertEqual(self.frames(output), self.frames(clean))
            bad = Path(folder, 'bad.mp4')
            with patch.object(mp4_edits, 'decode_delay_tables', as_exported):
                plan = mp4_edits.write_join_edits(source, bad, sections)
                # Check 2 finds the unequal delays in the tables.
                with self.assertRaisesRegex(ValueError, 'same decode delay'):
                    mp4_edits.verify_join_edits(source, bad, plan, sections, FFPROBE)
                # Check 3 finds what FFmpeg then does: later sections are shown late.
                with patch.object(mp4_edits, '_check_decode_delay'), \
                        self.assertRaisesRegex(ValueError, r'would show section 2 2[01]\.\d ms from'):
                    mp4_edits.verify_join_edits(source, bad, plan, sections, FFPROBE)

    def test_a_negative_composition_offset_is_caught(self):
        with tempfile.TemporaryDirectory() as folder:
            source = self.make(folder, 'n.mp4')
            output = Path(folder, 'o.mp4')
            sections = self.sections((150, 0))
            self.write(source, output, sections)
            data = bytearray(output.read_bytes())
            at = data.index(b'ctts', data.index(b'moov')) + 4
            data[at] = 1
            struct.pack_into('>i', data, at + 12, -1)
            output.write_bytes(data)
            with output.open('rb') as file:
                movie = library.mp4_movie_index(file)[2]
            with self.assertRaisesRegex(ValueError, 'negative composition offset'):
                mp4_edits._check_decode_delay(movie)

    def test_subtitles_move_with_the_pictures(self):
        with tempfile.TemporaryDirectory() as folder:
            source = self.make(folder, 't.mp4')
            cues = Path(folder, 'c.srt')
            cues.write_text('1\n00:00:01,000 --> 00:00:02,000\nWords\n\n2\n00:00:03,000 --> 00:00:04,000\nMore\n',
                            encoding='utf-8')
            titled = Path(folder, 'titled.mp4')
            subprocess.run([FFMPEG, '-v', 'error', '-i', str(source), '-i', str(cues), '-map', '0', '-map', '1',
                            '-c', 'copy', '-c:s', 'mov_text', str(titled)], check=True)
            sections = self.sections((150, 0))
            output = Path(folder, 'o.mp4')
            plan = mp4_edits.write_join_edits(titled, output, sections)
            mp4_edits.verify_join_edits(titled, output, plan, sections, FFPROBE)
            # A written file whose subtitle times are not the pictures' is refused.
            moved = copy.deepcopy(plan)
            timing = next(iter(moved['text'].values()))
            durations = [each for count, each in timing['runs'] for _ in range(count)]
            shift = timing['rate'] // 100
            durations[0] += shift
            durations[1] -= shift
            timing['runs'] = [(1, each) for each in durations]
            bad = Path(folder, 'bad.mp4')
            with patch.object(mp4_edits, 'plan_join_edits', return_value=moved):
                mp4_edits.write_join_edits(titled, bad, sections)
            with self.assertRaisesRegex(ValueError, 'subtitles are not where'):
                mp4_edits.verify_join_edits(titled, bad, moved, sections, FFPROBE)

    def test_a_track_that_cannot_be_retimed_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            source = self.make(folder, 't.mp4')
            timed = Path(folder, 'timed.mov')
            subprocess.run([FFMPEG, '-v', 'error', '-i', str(source), '-c', 'copy', '-timecode', '01:00:00:00',
                            str(timed)], check=True)
            with self.assertRaisesRegex(ValueError, 'a track that cannot be re-timed'):
                mp4_edits.write_join_edits(timed, Path(folder, 'o.mov'), self.sections((150, 0)))


class RetimeTests(unittest.TestCase):
    # Two sections of 4 s whose pictures start at 0.05 s and 4.10 s before the edits.
    SECTIONS = [(Fraction('0.05'), Fraction(0), Fraction(4)), (Fraction('4.10'), Fraction(4), Fraction(4))]

    def test_times_follow_their_section_and_hidden_ones_go_to_the_next(self):
        moved = mp4_edits.visible_map(self.SECTIONS)
        for old, new in (('0', '0'), ('0.05', '0'), ('1.05', '1'), ('4.05', '4'), ('4.075', '4'), ('4.10', '4'),
                         ('5.10', '5'), ('8.10', '8'), ('9', '8')):
            self.assertEqual(moved(Fraction(old)), Fraction(new), old)

    def test_the_chapter_list_is_moved_and_the_later_of_two_stays(self):
        def listed(*entries):
            return (bytes([1, 0, 0, 0, 0, 0, 0, 0, len(entries)])
                    + b''.join(struct.pack('>QB', start, len(title)) + title for start, title in entries))

        box = listed((500_000, b'one'), (40_600_000, b'hidden'), (41_000_000, b'two'), (51_000_000, b'three'))
        moved = mp4_edits.retime_nero(box, mp4_edits.visible_map(self.SECTIONS))
        self.assertEqual(moved, listed((0, b'one'), (40_000_000, b'two'), (50_000_000, b'three')))
        with self.assertRaisesRegex(ValueError, 'cannot be read'):
            mp4_edits.nero_chapters(box + b'x')


if __name__ == '__main__':
    unittest.main()
