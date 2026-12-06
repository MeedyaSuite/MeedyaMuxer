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
sys.path.insert(0, str(Path(__file__).resolve().parent))
import library_metadata as library
import media_fixtures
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


def part(packets=189, lead=-1024, cut=False, name='b.mp4', codec='aac', frame=FRAME):
    """One section's sound. lead is given in samples from the first shown picture."""
    return {'codec': codec, 'rate': RATE, 'packets': packets, 'frame': frame, 'lead': Fraction(lead, RATE),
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
        edits, _, lap = self.place(part(190, -2112), part(190, -2112))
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


def section(*sounds, length=4, name='b.mp4'):
    """One section of 100 pictures lasting length seconds, holding these sound tracks."""
    return {'name': name, 'pictures': 100, 'lead_in': 0, 'length': Fraction(length), 'sound': list(sounds)}


class SectionStartTests(unittest.TestCase):
    """Sections placed where their own sound plays (docs/plans/exact-starts.md 4.12, test 1)."""

    def holds(self, *sections, scale=SCALE):
        starts, total = mp4_edits.section_starts(list(sections), scale)
        return [float((later - earlier) / Fraction(scale) - part['length']) * 1000
                for earlier, later, part in zip(starts, starts[1:], sections)]

    def test_the_hold_is_the_sound_that_runs_on(self):
        # Whole four-second clips: FFmpeg's AAC holds 32 ms, Apple's about 75 ms, AC-3 nothing.
        self.assertEqual(self.holds(*[section(part(189))] * 3), [32.0, 32.0])
        apple = self.holds(*[section(part(191, -2112))] * 3)
        self.assertEqual([round(hold) for hold in apple], [75, 75])
        ac3 = part(125, 0, codec='ac3', frame=1536)
        self.assertEqual(self.holds(*[section(ac3)] * 3), [0.0, 0.0])

    def test_a_cut_adds_the_sound_kept_before_it(self):
        # The later section's sound starts two packets before its picture, which the earlier picture covers.
        first, later = part(95, -1024), part(95, -2048, True)
        self.assertEqual(self.holds(section(first, length=2), section(later, length=2)), [48.0])

    def test_starts_are_rounded_once_from_the_exact_total(self):
        # 96 packets last 2.048 s: rounding each step to thirtieths would give 61 and 122, not 61 and 123.
        sections = [section(part(96, 0), length=2)] * 3
        self.assertEqual(mp4_edits.section_starts(sections, 30)[0], [0, 61, 123])
        starts, total = mp4_edits.section_starts(sections, SCALE)
        self.assertEqual((starts, total), ([0, 32768, 65536], 65536 + 32000))

    def test_the_hold_is_capped(self):
        self.assertEqual(self.holds(section(part(200)), section(part(189))), [100.0])

    def test_without_sound_each_section_lasts_its_own_length(self):
        self.assertEqual(mp4_edits.section_starts([section(), section(), section()], SCALE),
                         ([0, 64000, 128000], 192000))

    def test_a_gap_is_refused_by_name(self):
        # 180 packets reach 160 ms short of where the next section's sound belongs.
        with self.assertRaisesRegex(mp4_edits.LayoutError,
                                    r'the sound of clip 2 \(b.mp4\) stops 160 ms before its pictures do'):
            mp4_edits.section_starts([section(part(), name='a.mp4'), section(part(180)),
                                      section(part(), name='c.mp4')], SCALE)
        with self.assertRaisesRegex(mp4_edits.LayoutError,
                                    r'the sound of clip 2 \(b.mp4\) starts 29 ms after its pictures do'):
            mp4_edits.section_starts([section(part(), name='a.mp4'), section(part(lead=1920))], SCALE)

    def short(self, packets, last=Fraction(1001, 30000), **options):
        """AC-3 sections of 120 pictures at 29.97 a second, which last 4.004 s."""
        return dict(section(part(packets, 0, codec='ac3', frame=1536), length=Fraction(120 * 1001, 30000)),
                    last=last, **options)

    def test_sound_a_few_milliseconds_short_ends_the_last_picture_early(self):
        # D-064: 125 AC-3 frames last 4 s. Each section's pictures last exactly that, so nothing drifts.
        sections = [self.short(125) for _ in range(4)]
        starts, total = mp4_edits.section_starts(sections, 30000)
        self.assertEqual((starts, total), ([0, 120000, 240000, 360000], 480120))
        self.assertEqual(mp4_edits.shown_for(sections), [4, 4, 4, Fraction(120 * 1001, 30000)])
        self.assertTrue(mp4_edits.sound_layout(sections, 0, starts, total, 30000)['runs'])
        # The coarse clock of the check before the export agrees.
        self.assertEqual(mp4_edits.section_starts(sections, 1000)[0], [0, 4000, 8000, 12000])

    def test_a_picture_or_more_short_is_still_refused(self):
        # 124 frames end 36 ms early, and the picture lasts 33 ms.
        sections = [self.short(124, name='a.mp4'), self.short(125, name='b.mp4')]
        with self.assertRaisesRegex(mp4_edits.LayoutError, r'the sound of clip 1 \(a.mp4\) stops 36 ms before its '
                                    r'pictures do, longer than its last picture is shown \(33 ms\)'):
            mp4_edits.section_starts(sections, 30000)
        with self.assertRaisesRegex(ValueError, 'Section 1 would lose its last picture'):
            mp4_edits.shown_for(sections)
        # A shortfall of exactly the last picture would drop it.
        with self.assertRaises(mp4_edits.LayoutError):
            mp4_edits.section_starts([self.short(125, last=Fraction(4, 1000)), self.short(125)], 30000)

    def test_a_shortfall_with_two_causes_names_both(self):
        first = self.short(124, name='a.mp4')
        later = self.short(125, name='b.mp4')
        later['sound'][0]['lead'] = Fraction(10, 1000)
        with self.assertRaisesRegex(mp4_edits.LayoutError, r'the sound of clip 1 \(a.mp4\) stops 36 ms before its '
                                    r'pictures do and that of clip 2 \(b.mp4\) starts 10 ms after its own, 46 ms in '
                                    r'all'):
            mp4_edits.section_starts([first, later], 30000)

    def test_a_longer_track_beside_a_short_one_is_refused_with_the_real_cause(self):
        sections = [self.short(125, name=f'{n}.mp4') for n in range(2)]
        for item in sections:
            item['sound'].append(part(126, 0, codec='eac3', frame=1536))
        starts, total = mp4_edits.section_starts(sections, 30000)
        with self.assertRaisesRegex(mp4_edits.LayoutError, r'the E-AC-3 sound of clip 1 \(0.mp4\) runs 32 ms past '
                                    r'its pictures \(which end early because another of its sound tracks stops '
                                    r'first\)'):
            mp4_edits.sound_layout(sections, 1, starts, total, 30000)

    def test_pictures_follow_the_shorter_of_two_tracks(self):
        ac3 = part(125, 0, codec='ac3', frame=1536)
        aac = part(189)
        for tracks in ((ac3, aac), (aac, ac3)):
            with self.subTest(first=tracks[0]['codec']):
                sections = [section(*tracks) for _ in range(3)]
                starts, total = mp4_edits.section_starts(sections, SCALE)
                self.assertEqual((starts, total), ([0, 64000, 128000], 192000))
                laid = {tracks[number]['codec']: mp4_edits.sound_layout(sections, number, starts, total, SCALE)
                        for number in range(2)}
                self.assertEqual((laid['ac3']['runs'], laid['ac3']['edits']), (True, [(192000, 0)]))
                self.assertFalse(laid['aac']['runs'])
                self.assertEqual(len(laid['aac']['edits']), 3)
                self.assertEqual(laid['aac']['overrun'], Fraction(64, 1000))

    def test_other_sound_that_runs_past_the_pictures_is_refused(self):
        ac3 = part(125, 0, codec='ac3', frame=1536)
        mp3 = part(168, -1105, codec='mp3', frame=1152)
        sections = [section(ac3, mp3, name=f'{n}.mp4') for n in range(2)]
        starts, total = mp4_edits.section_starts(sections, SCALE)
        with self.assertRaisesRegex(mp4_edits.LayoutError, r'the MP3 sound of clip 1 \(0.mp4\) runs 32 ms past its '
                                                           'pictures, which this app cannot yet line up'):
            mp4_edits.sound_layout(sections, 1, starts, total, SCALE)

    def test_a_late_first_section_opens_with_the_one_empty_edit(self):
        sections = [section(part(189, 960)), section(part(189, 960))]
        starts, total = mp4_edits.section_starts(sections, SCALE)
        laid = mp4_edits.sound_layout(sections, 0, starts, total, SCALE)
        self.assertEqual((laid['runs'], laid['edits'][0], laid['edits'][1][1]), (True, (320, -1), 0))


def atom_header(kind, *values):
    return struct.pack(f'>{len(values)}I', *values)


def movie_of(parts, video_edits, sound_edits, runs=None, pictures=None):
    """The boxes of a file with 25 pictures a second and one sound track, as check 4 reads them."""
    def full(kind, *values):
        return library.box(kind, atom_header(kind, 0, *values))

    def trak(handler, scale, duration, runs, edits):
        stts = library.box(b'stts', struct.pack('>II', 0, len(runs)) + b''.join(struct.pack('>II', *r) for r in runs))
        media = library.box(b'mdia', full(b'mdhd', 0, 0, scale, duration, 0)
                            + library.box(b'hdlr', bytes(8) + handler + bytes(13))
                            + library.box(b'minf', library.box(b'stbl', stts)))
        return (b'trak', mp4_edits._edit_box(edits) + media)

    seconds = sum(duration for duration, _ in video_edits)
    pictures = pictures or [(len(parts) * 100, 640)]
    count = sum(number for number, _ in pictures)
    packets = sum(item['packets'] for item in parts)
    return [(b'mvhd', atom_header(b'mvhd', 0, 0, 0, SCALE, seconds) + bytes(80)),
            trak(b'vide', SCALE, sum(number * each for number, each in pictures), pictures, video_edits),
            trak(b'soun', RATE, packets * FRAME, runs or [(packets, FRAME)], sound_edits)]


class RunningSoundCheckTests(unittest.TestCase):
    """Check 4 on a track that plays as one run: sections 4.032 s apart, the last picture held for 32 ms."""

    def setUp(self):
        self.parts = [part(), part(), part()]
        self.sections = [section(item) for item in self.parts]
        starts, total = mp4_edits.section_starts(self.sections, SCALE)
        self.sound = mp4_edits.sound_layout(self.sections, 0, starts, total, SCALE)['edits']
        # As the layout writes it: one video edit, and the last picture of sections 1 and 2 stored longer.
        self.video = [(193024, 0)]
        self.pictures = [(99, 640), (1, 1152), (99, 640), (1, 1152), (100, 640)]
        self.assertEqual((starts, total), ([0, 64512, 129024], 193024))

    def check(self, message=None, sound=None, video=None, runs=None):
        movie = movie_of(self.parts, video or self.video, sound or self.sound, runs, self.pictures)
        if message is None:
            mp4_edits._check_sound(movie, self.sections)
        else:
            with self.assertRaisesRegex(ValueError, message):
                mp4_edits._check_sound(movie, self.sections)

    def test_one_edit_that_follows_the_pictures_passes(self):
        self.assertEqual(self.sound, [(193024, 1024)])
        self.check()

    def test_each_fault_is_caught(self):
        [(length, media)] = self.sound
        self.check('out of step', sound=[(length, media + 100)])
        self.check('before its sound can be used', sound=[(length, media - 2048)])
        self.check('longer than the video', sound=[(length + 2000, media)])
        self.check('before the video although sound is left', sound=[(length - 2000, media)])
        self.check('empty edit inside it', sound=[(1000, media), (100, -1), (length - 1100, media + 3300)])
        self.check('neither one edit', sound=[(1000, media), (length - 1000, media + 3000)])
        self.check('do not each last one sound frame', runs=[(566, FRAME), (1, FRAME * 2)])
        # Pictures moved without the sound: section 2 shown 200 ticks early.
        self.check('out of step', video=[(64312, 0), (64512, 64512), (64000, 129024)])
        # Section 2 shown before section 1 has ended, then section 1 held longer than allowed.
        self.check('not shown for the time its sound requires', video=[(63000, 0), (66024, 64512), (64000, 129024)])
        self.check('not shown for the time its sound requires',
                   video=[(64000, 0), (2000, 0), (63024, 64512), (64000, 129024)])


class ShortenedSectionCheckTests(unittest.TestCase):
    """Check 4 expects a section whose sound runs out first to be shown for exactly that long (D-064)."""

    def test_only_the_exact_shortened_time_passes(self):
        # 125 AC-3 packets last 4 s; the pictures last 4.025 s, the last of them for 65 ms.
        parts = [part(125, 0, codec='ac3', frame=1536) for _ in range(2)]
        sections = [dict(section(item, length=Fraction(161, 40)), last=Fraction(65, 1000)) for item in parts]
        starts, total = mp4_edits.section_starts(sections, SCALE)
        self.assertEqual(starts, [0, 64000])
        sound = mp4_edits.sound_layout(sections, 0, starts, total, SCALE)['edits']
        pictures = [(99, 640), (1, 640), (99, 640), (1, 1040)]
        mp4_edits._check_sound(movie_of(parts, [(total, 0)], sound, [(250, 1536)], pictures), sections)
        # Kept for its full length, section 1 would put the sound of section 2 early.
        for first in (64400, 64200, 63800):
            with self.subTest(first=first), self.assertRaisesRegex(ValueError, 'not shown for the time its sound'):
                movie = movie_of(parts, [(first, 0), (64400, 64000)], sound, [(250, 1536)], pictures)
                mp4_edits._check_sound(movie, sections)


class AlignedSoundCheckTests(unittest.TestCase):
    """Check 4 on an AAC track with one edit for each section."""

    def setUp(self):
        self.parts = [part(), part(), part()]
        self.sections = [section(item) for item in self.parts]
        self.video = [(64000, n * 64000) for n in range(3)]
        self.sound, _, _ = mp4_edits.place_sound(self.parts, [n * 64000 for n in range(3)], 192000, SCALE, RATE)

    def check(self, sound, message=None):
        movie = movie_of(self.parts, self.video, sound)
        if message is None:
            mp4_edits._check_sound(movie, self.sections)
        else:
            with self.assertRaisesRegex(ValueError, message):
                mp4_edits._check_sound(movie, self.sections)

    def changed(self, number, duration=0, media=0):
        edits = list(self.sound)
        edits[number] = edits[number][0] + duration, edits[number][1] + media
        return edits

    def test_the_planned_edits_pass(self):
        self.check(self.sound)

    def test_each_fault_is_caught(self):
        (first, one), (second, two), (third, three) = self.sound
        self.check([(first, one), (second - 160, two), (160, -1), (third, three)], 'empty edit inside it')
        self.check([(first + second, one), (third, three)], 'neither one edit')
        self.check(self.changed(1, media=1), 'whole sound frame')
        self.check(self.changed(1, media=-FRAME), 'out of step')
        self.check(self.changed(1, media=-2 * FRAME), 'another section')
        self.check(self.changed(0, duration=1000), 'another section')
        self.check(self.changed(2, duration=1), 'longer than the video')
        self.check(self.changed(2, duration=-1000), 'before the video although sound is left')

    def test_only_aac_may_have_one_edit_for_each_section(self):
        self.parts[:] = [part(codec='ac3') for _ in range(3)]
        self.sections = [section(item) for item in self.parts]
        self.check(self.sound, 'neither one edit')

    def test_the_decoder_start_up_packet_of_a_cut_may_not_play(self):
        self.parts[1] = part(195, -6 * FRAME, True)
        self.sections[1] = section(self.parts[1])
        self.sound, _, _ = mp4_edits.place_sound(self.parts, [n * 64000 for n in range(3)], 192000, SCALE, RATE)
        self.check(self.sound)
        ticks = 6 * FRAME * SCALE // RATE
        (first, one), (second, two), last = self.sound
        self.check([(first - ticks, one), (second + ticks, two - 6 * FRAME), last], 'before its sound can be used')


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
            # The second safety net: what FFmpeg plays. FFmpeg 9.0.x wrongly replayed the opening of the track in the
            # gap, so the planned sound did not match; FFmpeg 9.1 plays the gap correctly (e11ab82858), so it matches
            # and there is nothing to catch there (#362, group D). The first net above does not depend on FFmpeg.
            with patch.object(mp4_edits, '_check_sound'):
                if (media_fixtures.ffmpeg_version() or (9, 0)) < (9, 1):
                    with self.assertRaisesRegex(ValueError, 'planned sound'):
                        mp4_edits.verify_join_edits(source, bad, plan, sections, FFPROBE)
                else:
                    try:
                        mp4_edits.verify_join_edits(source, bad, plan, sections, FFPROBE)
                    except ValueError as error:
                        self.assertIn('planned sound', str(error))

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
            # Hidden pictures keep the sections' edits apart, as holds do in a join with sound.
            sections = self.sections((50, 0), (50, 7), (50, 13))
            output = Path(folder, 'fixed.mp4')
            self.write(source, output, sections)
            wanted = self.frames(clean)
            self.assertEqual(self.frames(output), wanted[:50] + wanted[57:100] + wanted[113:150])
            bad = Path(folder, 'bad.mp4')
            with patch.object(mp4_edits, 'decode_delay_tables', as_exported):
                plan = mp4_edits.write_join_edits(source, bad, sections)
                # Check 2 finds the unequal delays in the tables.
                with self.assertRaisesRegex(ValueError, 'same decode delay'):
                    mp4_edits.verify_join_edits(source, bad, plan, sections, FFPROBE)
                # Check 3 finds what FFmpeg then does: later sections are shown late.
                with patch.object(mp4_edits, '_check_decode_delay'), \
                        self.assertRaisesRegex(ValueError, r'would show section 2 -?\d+\.\d ms from'):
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
    SECTIONS = [(Fraction('0.05'), Fraction(0), Fraction(4), Fraction(0)),
                (Fraction('4.10'), Fraction(4), Fraction(4), Fraction(0))]

    def test_times_in_hidden_pictures_go_to_their_own_section(self):
        # Half a second is hidden before the second section, whose pictures start at 4.55 s before the edits.
        moved = mp4_edits.visible_map([self.SECTIONS[0], (Fraction('4.55'), Fraction('4.06'), Fraction(3),
                                                          Fraction('0.5'))])
        for old, new in (('4.03', '3.98'), ('4.05', '4.06'), ('4.07', '4.06'), ('4.55', '4.06'), ('5.55', '5.06')):
            self.assertEqual(moved(Fraction(old)), Fraction(new), old)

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
