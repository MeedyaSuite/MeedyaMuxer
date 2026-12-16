# Exercise hiding lead-in pictures with edit lists.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Tests for the edit writer. The media tests need FFmpeg and are skipped without it.

The lead-in tests use video alone; joins with sound are measured in test_joining.py.
"""
# copy.deepcopy gives one test a private copy of a plan it then damages on purpose.
import copy
# Fraction does exact arithmetic on times, so no rounding error can hide a one-tick fault.
from fractions import Fraction
# json parses FFprobe's output in the rotation test.
import json
# Path builds file locations in the throwaway folder.
from pathlib import Path
# shutil.which finds ffmpeg and ffprobe on the PATH.
import shutil
# struct builds and edits the raw MP4 box bytes the tests need.
import struct
# subprocess runs FFmpeg to make and inspect real files.
import subprocess
# sys.path is edited below so the project's own modules can be imported.
import sys
# tempfile gives each media test a throwaway folder.
import tempfile
# unittest is the test framework.
import unittest
# patch swaps a function for one test, to force a deliberately bad plan.
from unittest.mock import patch

# Put src on the import path so the real modules under test are found.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Put this tests folder on the path for the shared media_fixtures helper.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# library_metadata supplies the MP4 box reader and writer helpers (box, find_boxes, mp4_movie_index).
import library_metadata as library
# media_fixtures reports the installed FFmpeg version.
import media_fixtures
# mp4_edits is the module under test: it writes the edit lists that hide lead-in pictures when MP4 clips are joined.
import mp4_edits

# Paths of ffmpeg and ffprobe, or None when absent; the media tests skip when either is missing.
FFMPEG, FFPROBE = shutil.which('ffmpeg'), shutil.which('ffprobe')


# Protects the rule that chunk offsets in the rewritten index stay correct: when the movie index grows, every offset after it moves, and an offset past 4 GiB needs the wide co64 box.
# A failure would make a joined file point at the wrong bytes.
class OffsetTests(unittest.TestCase):
    # Build a minimal trak box tree holding one stco (chunk offset) table with the given offsets.
    def table(self, *offsets):
        # stco body: 4 bytes of version and flags, then the entry count and the offsets as 32-bit big-endian numbers.
        stco = library.box(b'stco', bytes(4) + struct.pack(f'>I{len(offsets)}I', len(offsets), *offsets))
        # Wrap it in stbl, minf, mdia and trak, the nesting a real file uses (see ISO 14496-12).
        return library.box(b'trak', library.box(b'mdia', library.box(b'minf', library.box(b'stbl', stco))))

    # Scenario: an offset near the 4 GiB limit that will be pushed over it once the index grows. A failure means offsets would wrap around and point at the wrong bytes.
    def test_offsets_past_four_gigabytes_become_wide(self):
        # An offset 10 bytes below the largest 32-bit number.
        far = 0xFFFFFFFF - 10
        # Build the new index; the last numbers are the old index position (500) and its old size.
        index = mp4_edits.new_index([(b'trak', self.table(1000, far)[8:])], 500, len(self.table(1, 2)) - 20)
        # The table was converted to the wide form (co64).
        self.assertIn(b'co64', index)
        # Find where the co64 box type sits, and step past it.
        at = index.index(b'co64') + 4
        # Read the entry count (a big-endian 32-bit number) after the version and flags.
        count = struct.unpack_from('>I', index, at + 4)[0]
        # Read the two 64-bit offsets.
        first, second = struct.unpack_from(f'>{count}Q', index, at + 8)
        # How much the index grew by.
        grown = len(index) - (len(self.table(1, 2)) - 20)
        # Both offsets must have moved by exactly the growth.
        self.assertEqual((first, second), (1000 + grown, far + grown))

    # Scenario: offsets that come before the index are not moved. A failure means data in front of the index would be mis-pointed.
    def test_offsets_before_the_index_stay(self):
        # Build the index with the media data at 100 and 200, before the index at 10,000.
        index = mp4_edits.new_index([(b'trak', self.table(100, 200)[8:])], 10_000, 50)
        # The table is unchanged (still stco, same values).
        self.assertEqual(struct.unpack_from('>2I', index, index.index(b'stco') + 12), (100, 200))


# Shared numbers for the planner tests: sound sample rate, samples per AAC packet, and the movie time scale (ticks per second).
RATE, FRAME, SCALE = 48000, 1024, 16000


# Build the description of one section's sound track, in the form the planner reads.
def part(packets=189, lead=-1024, cut=False, name='b.mp4', codec='aac', frame=FRAME):
    """One section's sound. lead is given in samples from the first shown picture."""
    # codec, sample rate, packet count, packet size, and the lead as an exact time in seconds.
    return {'codec': codec, 'rate': RATE, 'packets': packets, 'frame': frame, 'lead': Fraction(lead, RATE),
            'cut': cut, 'name': name}


# Protects the sound planner (place_sound): where the sound of each joined clip starts and stops, so that sound changes exactly when the picture does.
# A failure would mean audible gaps, repeats or sound out of step with the pictures.
class PlannerTests(unittest.TestCase):
    """Where the sound switches from one section to the next (docs/plans/exact-starts.md 4.10.5)."""

    # Plan three sections of the given length in seconds.
    def place(self, *parts, seconds=4):
        # A section length in movie ticks.
        length = seconds * SCALE
        # Call the planner with the parts, the section start ticks, the total length, the time scale and the sample rate.
        return mp4_edits.place_sound(list(parts), [n * length for n in range(len(parts))], len(parts) * length,
                                     SCALE, RATE)

    # Scenario: three normal AAC clips of 189 packets. The sound switches exactly at each picture boundary. A failure means a switch is early or late.
    def test_whole_clips_switch_exactly_where_the_picture_does(self):
        # Plan three identical sections.
        edits, rounding, lap = self.place(part(), part(), part())
        # Each edit lasts one section (64000 ticks, 4 s); media start 1024 samples in for the first, then further each time.
        self.assertEqual(edits, [(64000, 1024), (64000, 189 * 1024 + 1024), (64000, 378 * 1024 + 1024)])
        # No rounding error and no overlap.
        self.assertEqual((rounding, lap), (0, 0))

    # Scenario: sound with a lead of 2112 samples (the way Apple's encoder starts). The sound switches 64 samples early. A failure means a small overlap becomes audible or is mis-sized.
    def test_apples_start_skip_switches_64_samples_early(self):
        # Plan two sections of 190 packets, lead -2112.
        edits, _, lap = self.place(part(190, -2112), part(190, -2112))
        # The second section starts 2048 samples in.
        self.assertEqual(edits[1][1], 190 * 1024 + 2048)
        # The overlap is 64 samples, in ticks.
        self.assertEqual(lap, Fraction(round(Fraction(64, RATE) * SCALE), SCALE))
        # The first edit is shortened by the same amount.
        self.assertEqual(edits[0][0], 64000 - round(Fraction(64, RATE) * SCALE))

    # Scenario: lead given as a rounded 21 ms rather than 1008 samples. A failure means the switch lands a frame early.
    def test_a_time_rounded_to_the_millisecond_still_switches_on_the_picture(self):
        # Matroska gives a 1024-sample skip as 21 ms. Without the tolerance the switch would be a frame early.
        # A lead of -1008 samples, as Matroska's rounded time would give.
        edits, _, _ = self.place(part(lead=-1008), part(lead=-1008))
        # The second section still starts 1024 samples in.
        self.assertEqual(edits[1][1], 189 * 1024 + 1024)

    # Scenario: sections that start with a cut. A failure means the switch lands on the wrong packet.
    def test_a_trimmed_section_switches_at_the_latest_boundary_before_its_picture(self):
        # The picture is 2.5 packets into the later section's sound, which begins with a cut.
        # Two cut sections of 99 packets; the second one's picture is 2.5 packets into its sound.
        edits, _, lap = self.place(part(99, -2048, True), part(99, -2560, True), seconds=2)
        # The first edit starts at the first section's own start, 2048 samples in.
        self.assertEqual(edits[0], (edits[0][0], 2048))
        # The second starts 2048 samples in after 99 packets.
        self.assertEqual(edits[1][1], 99 * 1024 + 2048)
        # The overlap is 512 samples, within one tick.
        self.assertAlmostEqual(float(lap), 512 / RATE, delta=1 / SCALE)

    # Scenario: the picture is half a packet in. The packet that only primes the decoder must be skipped. A failure means silence or a click at the start.
    def test_the_packet_that_only_starts_the_decoder_is_never_used(self):
        # The picture is half a packet into the section: the only boundary allowed is after it.
        # Two cut sections; the second picture is 1.5 packets into its sound.
        edits, _, lap = self.place(part(99, -2048, True), part(99, -1536, True), seconds=2)
        # The edit starts after the priming packet.
        self.assertEqual(edits[1][1], 99 * 1024 + 1024)
        # An overlap is expected.
        self.assertGreater(lap, 0)

    # Scenario: sound that is a few milliseconds short. The padding in the last packet covers the pictures; with one packet fewer, the switch moves a frame earlier. A failure means short sound is wrongly accepted or refused.
    def test_a_section_a_few_milliseconds_short_is_covered_by_its_own_coded_sound(self):
        # Audible sound ends 4 ms early, but the end padding in the last packet reaches past the pictures.
        # 189 packets then a normal section.
        edits, _, lap = self.place(part(189, -1024), part())
        # The switch is at the normal place with no overlap.
        self.assertEqual((edits[1][1], lap), (189 * FRAME + 1024, 0))
        # With one packet fewer the coded sound ends early, so the switch moves a frame earlier.
        # 188 packets: sound ends early.
        edits, _, lap = self.place(part(188, -832), part())
        # The switch moves one packet earlier.
        self.assertEqual(edits[1][1], 188 * FRAME)
        # An overlap appears.
        self.assertGreater(lap, 0)

    # Scenario: sound that is far too short to cover the gap. The planner must refuse, naming the clip and the gap in ms. A failure means a gap in the sound would be written silently.
    def test_a_gap_the_earlier_sound_cannot_cover_is_refused_in_plain_words(self):
        # Expect a ValueError naming clip 2 and a gap of about 100 to 199 ms.
        with self.assertRaisesRegex(ValueError, r'the sound of clip 2 \(b.mp4\) stops 1\d\d ms before its pictures do'):
            # Clip 2 has only 180 packets.
            self.place(part(name='a.mp4'), part(180), part(name='c.mp4'))

    # Scenario: sound that starts 40 ms after its picture. It must be refused in plain words.
    def test_sound_that_starts_late_is_refused_in_plain_words(self):
        # Expect a ValueError naming clip 2 and 40 ms.
        with self.assertRaisesRegex(ValueError, r'clip 2 \(b.mp4\) starts 40 ms after its pictures do'):
            # A later lead of +1920 samples (40 ms).
            self.place(part(), part(lead=1920))

    # Scenario: sound under a frame late. The earlier sound plays on to cover it. A failure means a gap or a click would result.
    def test_sound_less_than_a_frame_late_lets_the_earlier_sound_run_on(self):
        # Plan 200 packets, then a lead of +480 samples.
        edits, _, lap = self.place(part(200), part(lead=480))
        # The second edit starts at the end of the first section's sound.
        self.assertEqual(edits[1], (edits[1][0], 200 * 1024))
        # The first edit is lengthened by the late amount.
        self.assertEqual(edits[0][0], 64000 + 160)
        # No overlap.
        self.assertEqual(lap, 0)

    # Scenario: only the very first section may start with an empty edit (silence). A failure means silence in the middle of the sound.
    def test_only_the_first_section_may_open_with_an_empty_edit(self):
        # A first section whose sound starts 480 samples late.
        edits, _, _ = self.place(part(lead=480), part())
        # An empty edit (-1) of 160 ticks, then the sound.
        self.assertEqual(edits[:2], [(160, -1), (64000 - 160, 0)])
        # Exactly one empty edit exists.
        self.assertEqual([media for _, media in edits].count(-1), 1)

    # Scenario: the last section's sound is shorter than the video. That is allowed. A failure means short last sound would be refused.
    def test_the_last_sound_may_end_before_the_video(self):
        # The last section has only 95 packets.
        edits, _, _ = self.place(part(), part(95))
        # Its edit has the length left of its sound.
        self.assertEqual(edits[1], ((95 * 1024 - 1024) // 3, 189 * 1024 + 1024))


# Build the description of one section: 100 pictures, no lead-in, a length in seconds and its sound tracks.
def section(*sounds, length=4, name='b.mp4'):
    """One section of 100 pictures lasting length seconds, holding these sound tracks."""
    # Return the section dictionary.
    return {'name': name, 'pictures': 100, 'lead_in': 0, 'length': Fraction(length), 'sound': list(sounds)}


# Protects where each section is placed on the timeline so that its own sound plays in the right place: the 'hold' (the sound that runs on past the pictures) and the refusals when sound is missing or late.
class SectionStartTests(unittest.TestCase):
    """Sections placed where their own sound plays (docs/plans/exact-starts.md 4.12, test 1)."""

    # Helper: place sections and return, in milliseconds, how long each section is held beyond its nominal length.
    def holds(self, *sections, scale=SCALE):
        # Compute the start of each section and the total.
        starts, total = mp4_edits.section_starts(list(sections), scale)
        # For each pair of neighbouring sections, subtract the nominal length from the start-to-start distance and convert to ms.
        return [float((later - earlier) / Fraction(scale) - part['length']) * 1000
                for earlier, later, part in zip(starts, starts[1:], sections)]

    # Scenario: whole four-second clips with different codecs. A failure means the timing of sections moves.
    def test_the_hold_is_the_sound_that_runs_on(self):
        # Whole four-second clips: FFmpeg's AAC holds 32 ms, Apple's about 75 ms, AC-3 nothing.
        # Three AAC sections: two holds of 32 ms.
        self.assertEqual(self.holds(*[section(part(189))] * 3), [32.0, 32.0])
        # Three Apple-style sections.
        apple = self.holds(*[section(part(191, -2112))] * 3)
        # Holds of about 75 ms.
        self.assertEqual([round(hold) for hold in apple], [75, 75])
        # An AC-3 part: 125 packets of 1536 samples, exactly 4 seconds.
        ac3 = part(125, 0, codec='ac3', frame=1536)
        # Three AC-3 sections: no hold.
        self.assertEqual(self.holds(*[section(ac3)] * 3), [0.0, 0.0])

    # Scenario: a cut adds sound that is kept before it to the hold. A failure means the second section would start in the wrong place.
    def test_a_cut_adds_the_sound_kept_before_it(self):
        # The later section's sound starts two packets before its picture, which the earlier picture covers.
        # An uncut first part and a cut second part that starts two packets early.
        first, later = part(95, -1024), part(95, -2048, True)
        # The hold is 48 ms.
        self.assertEqual(self.holds(section(first, length=2), section(later, length=2)), [48.0])

    # Scenario: starts are rounded once from the exact total, not step by step. A failure means a one-tick drift builds up over many sections.
    def test_starts_are_rounded_once_from_the_exact_total(self):
        # 96 packets last 2.048 s: rounding each step to thirtieths would give 61 and 122, not 61 and 123.
        # Three sections of 96 packets lasting 2 s.
        sections = [section(part(96, 0), length=2)] * 3
        # At 30 ticks per second the starts are 0, 61 and 123.
        self.assertEqual(mp4_edits.section_starts(sections, 30)[0], [0, 61, 123])
        # At the 16000 scale compute again.
        starts, total = mp4_edits.section_starts(sections, SCALE)
        # Starts 0, 32768, 65536 and a total that includes 32000 for the last section.
        self.assertEqual((starts, total), ([0, 32768, 65536], 65536 + 32000))

    # Scenario: a very long hold is capped at 100 ms. A failure means a long hold would be allowed.
    def test_the_hold_is_capped(self):
        # 200 packets, then a normal section: hold is 100 ms.
        self.assertEqual(self.holds(section(part(200)), section(part(189))), [100.0])

    # Scenario: no sound at all. Each section lasts its own length.
    def test_without_sound_each_section_lasts_its_own_length(self):
        # Three silent sections.
        self.assertEqual(mp4_edits.section_starts([section(), section(), section()], SCALE),
                         ([0, 64000, 128000], 192000))

    # Scenario: missing and late sound are refused with the clip named. A failure means silent gaps.
    def test_a_gap_is_refused_by_name(self):
        # 180 packets reach 160 ms short of where the next section's sound belongs.
        # Expect LayoutError with the clip name and 160 ms.
        with self.assertRaisesRegex(mp4_edits.LayoutError,
                                    r'the sound of clip 2 \(b.mp4\) stops 160 ms before its pictures do'):
            # Three clips, the middle one short.
            mp4_edits.section_starts([section(part(), name='a.mp4'), section(part(180)),
                                      section(part(), name='c.mp4')], SCALE)
        # Expect LayoutError for sound that starts late.
        with self.assertRaisesRegex(mp4_edits.LayoutError,
                                    r'the sound of clip 2 \(b.mp4\) starts 29 ms after its pictures do'):
            # Two clips, the second with a late start.
            mp4_edits.section_starts([section(part(), name='a.mp4'), section(part(lead=1920))], SCALE)

    # Build an AC-3 section whose pictures last 4.004 s (120 pictures at 29.97 a second).
    def short(self, packets, last=Fraction(1001, 30000), **options):
        """AC-3 sections of 120 pictures at 29.97 a second, which last 4.004 s."""
        # The section, with the length of its last picture and any extra options.
        return dict(section(part(packets, 0, codec='ac3', frame=1536), length=Fraction(120 * 1001, 30000)),
                    last=last, **options)

    # Scenario: sound a few milliseconds short ends the last picture early. A failure means drift at every join, or a section wrongly refused (D-064).
    def test_sound_a_few_milliseconds_short_ends_the_last_picture_early(self):
        # D-064: 125 AC-3 frames last 4 s. Each section's pictures last exactly that, so nothing drifts.
        # Four sections of 125 AC-3 packets.
        sections = [self.short(125) for _ in range(4)]
        # Place them at 30000 ticks per second.
        starts, total = mp4_edits.section_starts(sections, 30000)
        # Starts every 120000 ticks; total 480120.
        self.assertEqual((starts, total), ([0, 120000, 240000, 360000], 480120))
        # The last picture of the final section is not shortened; the other three are shown for 4 s.
        self.assertEqual(mp4_edits.shown_for(sections), [4, 4, 4, Fraction(120 * 1001, 30000)])
        # The sound can run as one unbroken run.
        self.assertTrue(mp4_edits.sound_layout(sections, 0, starts, total, 30000)['runs'])
        # The coarse clock of the check before the export agrees.
        self.assertEqual(mp4_edits.section_starts(sections, 1000)[0], [0, 4000, 8000, 12000])

    # Scenario: a shortfall of a whole picture or more is refused. A failure means a lost picture goes unnoticed.
    def test_a_picture_or_more_short_is_still_refused(self):
        # 124 frames end 36 ms early, and the picture lasts 33 ms.
        # Two sections: the first short by a packet.
        sections = [self.short(124, name='a.mp4'), self.short(125, name='b.mp4')]
        # Expect LayoutError naming the 36 ms and the 33 ms picture.
        with self.assertRaisesRegex(mp4_edits.LayoutError, r'the sound of clip 1 \(a.mp4\) stops 36 ms before its '
                                    r'pictures do, longer than its last picture is shown \(33 ms\)'):
            # Place the sections.
            mp4_edits.section_starts(sections, 30000)
        # shown_for must refuse too: section 1 would lose its last picture.
        with self.assertRaisesRegex(ValueError, 'Section 1 would lose its last picture'):
            # Ask for the shown times.
            mp4_edits.shown_for(sections)
        # A shortfall of exactly the last picture would drop it.
        # Expect LayoutError.
        with self.assertRaises(mp4_edits.LayoutError):
            # A last picture of 4 ms with exactly that shortfall.
            mp4_edits.section_starts([self.short(125, last=Fraction(4, 1000)), self.short(125)], 30000)

    # Scenario: sound short and late at once. The message names both causes and the total. A failure means the person is told only half the problem.
    def test_a_shortfall_with_two_causes_names_both(self):
        # Clip 1 is short.
        first = self.short(124, name='a.mp4')
        # Clip 2 is fine in length.
        later = self.short(125, name='b.mp4')
        # Make clip 2's sound start 10 ms late.
        later['sound'][0]['lead'] = Fraction(10, 1000)
        # Expect LayoutError naming both and 46 ms in all.
        with self.assertRaisesRegex(mp4_edits.LayoutError, r'the sound of clip 1 \(a.mp4\) stops 36 ms before its '
                                    r'pictures do and that of clip 2 \(b.mp4\) starts 10 ms after its own, 46 ms in '
                                    r'all'):
            # Place the sections.
            mp4_edits.section_starts([first, later], 30000)

    # Scenario: a long E-AC-3 track beside a short AC-3 one. The message must give the real cause. A failure means a confusing message.
    def test_a_longer_track_beside_a_short_one_is_refused_with_the_real_cause(self):
        # Two sections of the short kind.
        sections = [self.short(125, name=f'{n}.mp4') for n in range(2)]
        # Add a second, longer sound track to each.
        for item in sections:
            # 126 E-AC-3 packets.
            item['sound'].append(part(126, 0, codec='eac3', frame=1536))
        # Place the sections.
        starts, total = mp4_edits.section_starts(sections, 30000)
        # Expect LayoutError naming the E-AC-3 sound and 32 ms.
        with self.assertRaisesRegex(mp4_edits.LayoutError, r'the E-AC-3 sound of clip 1 \(0.mp4\) runs 32 ms past '
                                    r'its pictures \(which end early because another of its sound tracks stops '
                                    r'first\)'):
            # Lay out sound track 1.
            mp4_edits.sound_layout(sections, 1, starts, total, 30000)

    # Scenario: the pictures follow the shorter of two sound tracks, in either order. A failure means order of tracks changes the result.
    def test_pictures_follow_the_shorter_of_two_tracks(self):
        # An AC-3 track of exactly 4 s.
        ac3 = part(125, 0, codec='ac3', frame=1536)
        # An AAC track of 189 packets (4.032 s).
        aac = part(189)
        # Try both orders.
        for tracks in ((ac3, aac), (aac, ac3)):
            # subTest reports which order failed.
            with self.subTest(first=tracks[0]['codec']):
                # Three sections with both tracks.
                sections = [section(*tracks) for _ in range(3)]
                # Place them.
                starts, total = mp4_edits.section_starts(sections, SCALE)
                # Starts every 4 s; total 12 s.
                self.assertEqual((starts, total), ([0, 64000, 128000], 192000))
                # Lay out each track by codec.
                laid = {tracks[number]['codec']: mp4_edits.sound_layout(sections, number, starts, total, SCALE)
                        for number in range(2)}
                # The AC-3 plays as one run of 192000 ticks.
                self.assertEqual((laid['ac3']['runs'], laid['ac3']['edits']), (True, [(192000, 0)]))
                # The AAC does not.
                self.assertFalse(laid['aac']['runs'])
                # AAC has one edit per section.
                self.assertEqual(len(laid['aac']['edits']), 3)
                # It overruns the pictures by 64 ms.
                self.assertEqual(laid['aac']['overrun'], Fraction(64, 1000))

    # Scenario: an MP3 track that runs past the pictures is refused. A failure means such a file is joined with sound out of step.
    def test_other_sound_that_runs_past_the_pictures_is_refused(self):
        # An AC-3 track of 4 s.
        ac3 = part(125, 0, codec='ac3', frame=1536)
        # An MP3 track that ends 32 ms past it.
        mp3 = part(168, -1105, codec='mp3', frame=1152)
        # Two sections with both tracks.
        sections = [section(ac3, mp3, name=f'{n}.mp4') for n in range(2)]
        # Place them.
        starts, total = mp4_edits.section_starts(sections, SCALE)
        # Expect LayoutError for MP3.
        with self.assertRaisesRegex(mp4_edits.LayoutError, r'the MP3 sound of clip 1 \(0.mp4\) runs 32 ms past its '
                                                           'pictures, which this app cannot yet line up'):
            # Lay out track 1.
            mp4_edits.sound_layout(sections, 1, starts, total, SCALE)

    # Scenario: the first section's sound starts late. Only one empty edit opens the track. A failure means a silent gap in the wrong place.
    def test_a_late_first_section_opens_with_the_one_empty_edit(self):
        # Two sections with a lead of +960 samples.
        sections = [section(part(189, 960)), section(part(189, 960))]
        # Place them.
        starts, total = mp4_edits.section_starts(sections, SCALE)
        # Lay out the sound.
        laid = mp4_edits.sound_layout(sections, 0, starts, total, SCALE)
        # Runs as one; the first edit is empty for 320 ticks; the next starts at 0.
        self.assertEqual((laid['runs'], laid['edits'][0], laid['edits'][1][1]), (True, (320, -1), 0))


# Build the 4-byte-per-number header of a full box, as a packed run of 32-bit numbers.
# The kind argument is accepted for readability at the call sites but not used.
def atom_header(kind, *values):
    # struct.pack with '>NI' writes N big-endian unsigned 32-bit integers, the number format of MP4 boxes.
    return struct.pack(f'>{len(values)}I', *values)


# Build the list of top-level boxes of a small movie (movie header, one video track, one sound track), in the form check 4 (_check_sound) reads them.
# parts are the sound parts, video_edits and sound_edits are the (duration, media start) edit lists, runs sets the sound packet runs and pictures the video sample runs.
def movie_of(parts, video_edits, sound_edits, runs=None, pictures=None):
    """The boxes of a file with 25 pictures a second and one sound track, as check 4 reads them."""
    # Local helper: a 'full box' (version and flags, then numbers) of the given type.
    def full(kind, *values):
        # library.box wraps the payload in a size-and-type header; version 0 and flags 0 come first.
        return library.box(kind, atom_header(kind, 0, *values))

    # Local helper: build one trak (track) holding an edit list and a media header with its time-to-sample runs.
    def trak(handler, scale, duration, runs, edits):
        # The stts box lists runs of (count, duration) samples: version and flags (0), the number of runs, then each pair as two 32-bit numbers.
        stts = library.box(b'stts', struct.pack('>II', 0, len(runs)) + b''.join(struct.pack('>II', *r) for r in runs))
        # The mdia box: the media header (mdhd, with the time scale and duration), the handler (hdlr, 'vide' or 'soun') and the sample table holding stts.
        media = library.box(b'mdia', full(b'mdhd', 0, 0, scale, duration, 0)
                            + library.box(b'hdlr', bytes(8) + handler + bytes(13))
                            + library.box(b'minf', library.box(b'stbl', stts)))
        # Return the track as (type, payload): the edit list box first, then the media box.
        return (b'trak', mp4_edits._edit_box(edits) + media)

    # The movie duration in movie ticks is the sum of the video edit lengths.
    seconds = sum(duration for duration, _ in video_edits)
    # Unless given, assume 100 pictures of 640 ticks each for every part.
    pictures = pictures or [(len(parts) * 100, 640)]
    # How many pictures that is in total.
    count = sum(number for number, _ in pictures)
    # How many sound packets all the parts hold.
    packets = sum(item['packets'] for item in parts)
    # Movie header (time scale SCALE and the duration, padded with zeros for the unused fields), then the video track, then the sound track.
    return [(b'mvhd', atom_header(b'mvhd', 0, 0, 0, SCALE, seconds) + bytes(80)),
            trak(b'vide', SCALE, sum(number * each for number, each in pictures), pictures, video_edits),
            trak(b'soun', RATE, packets * FRAME, runs or [(packets, FRAME)], sound_edits)]


# Protects check 4 (_check_sound) on sound that plays as ONE run across all sections: it must accept the planned edit and refuse each kind of damage.
# Without this check a joined file could pass with sound out of step with its pictures.
class RunningSoundCheckTests(unittest.TestCase):
    """Check 4 on a track that plays as one run: sections 4.032 s apart, the last picture held for 32 ms."""

    # Runs before each test.
    def setUp(self):
        # Three AAC sound parts of the default length (189 packets).
        self.parts = [part(), part(), part()]
        # One section for each part.
        self.sections = [section(item) for item in self.parts]
        # Place the sections to get their start ticks and the total length.
        starts, total = mp4_edits.section_starts(self.sections, SCALE)
        # Ask the layout for the sound edits of track 0; these are the planned edits the tests then damage.
        self.sound = mp4_edits.sound_layout(self.sections, 0, starts, total, SCALE)['edits']
        # As the layout writes it: one video edit, and the last picture of sections 1 and 2 stored longer.
        # One video edit covering the whole movie, starting at 0.
        self.video = [(193024, 0)]
        # Picture runs of (count, ticks): sections 1 and 2 end with one picture stored 1152 ticks long (held), as the layout writes it.
        self.pictures = [(99, 640), (1, 1152), (99, 640), (1, 1152), (100, 640)]
        # Pin the placement, so a change in the planner shows up here first: sections 4.032 s (64512 ticks) apart.
        self.assertEqual((starts, total), ([0, 64512, 129024], 193024))

    # Helper: build a movie with the given edit lists and run check 4 on it; with a message the check must raise a ValueError matching it.
    def check(self, message=None, sound=None, video=None, runs=None):
        # Build the boxes from the saved parts, using the damaged edits when given or the planned ones otherwise.
        movie = movie_of(self.parts, video or self.video, sound or self.sound, runs, self.pictures)
        # No message means the movie must pass.
        if message is None:
            # A refusal here would raise and fail the test.
            mp4_edits._check_sound(movie, self.sections)
        # A message means the check must refuse.
        else:
            # assertRaisesRegex passes only if a ValueError whose text matches the message is raised.
            with self.assertRaisesRegex(ValueError, message):
                # Run check 4; a matching error is the expected result.
                mp4_edits._check_sound(movie, self.sections)

    # Scenario: the planned single sound edit passes check 4. A failure means a correct file would be refused.
    def test_one_edit_that_follows_the_pictures_passes(self):
        # The plan is one edit as long as the video (193024 ticks) starting 1024 samples into the sound (the decoder's priming packet).
        self.assertEqual(self.sound, [(193024, 1024)])
        # Check 4 must accept it.
        self.check()

    # Scenario: change one thing at a time and expect a specific refusal each time. A failure means that fault could be shipped.
    def test_each_fault_is_caught(self):
        # Unpack the single planned edit into its length and media start.
        [(length, media)] = self.sound
        # Sound moved 100 samples: out of step with the pictures.
        self.check('out of step', sound=[(length, media + 100)])
        # Sound starting 2048 samples earlier: before its sound can be used (the decoder's start-up packet).
        self.check('before its sound can be used', sound=[(length, media - 2048)])
        # Sound edit 2000 ticks too long: longer than the video.
        self.check('longer than the video', sound=[(length + 2000, media)])
        # Sound edit 2000 ticks too short: it ends before the video although sound is left.
        self.check('before the video although sound is left', sound=[(length - 2000, media)])
        # Split into two edits with an empty edit (media start -1) inside: silence in the middle of the sound.
        self.check('empty edit inside it', sound=[(1000, media), (100, -1), (length - 1100, media + 3300)])
        # Two edits with no empty edit: neither one edit nor the one-edit-per-section form.
        self.check('neither one edit', sound=[(1000, media), (length - 1000, media + 3000)])
        # Sound packets that are not one frame long each (one run has packets twice as long): not every packet lasts one sound frame.
        self.check('do not each last one sound frame', runs=[(566, FRAME), (1, FRAME * 2)])
        # Pictures moved without the sound: section 2 shown 200 ticks early.
        self.check('out of step', video=[(64312, 0), (64512, 64512), (64000, 129024)])
        # Section 2 shown before section 1 has ended, then section 1 held longer than allowed.
        self.check('not shown for the time its sound requires', video=[(63000, 0), (66024, 64512), (64000, 129024)])
        # Another fault: an extra 2000-tick video edit starting back at 0, so section 1 is held longer than its sound allows.
        self.check('not shown for the time its sound requires',
                   video=[(64000, 0), (2000, 0), (63024, 64512), (64000, 129024)])


# Protects check 4 for a section whose sound runs out before its pictures: its pictures must be shown for exactly the shortened time and no more (D-064).
class ShortenedSectionCheckTests(unittest.TestCase):
    """Check 4 expects a section whose sound runs out first to be shown for exactly that long (D-064)."""

    # Scenario: only the exact shortened time passes; a section kept for its full length is refused. A failure means sound of the next section would play early.
    def test_only_the_exact_shortened_time_passes(self):
        # 125 AC-3 packets last 4 s; the pictures last 4.025 s, the last of them for 65 ms.
        # Two AC-3 sound parts of 125 packets (1536 samples each).
        parts = [part(125, 0, codec='ac3', frame=1536) for _ in range(2)]
        # Two sections of 4.025 s whose last picture lasts 65 ms.
        sections = [dict(section(item, length=Fraction(161, 40)), last=Fraction(65, 1000)) for item in parts]
        # Place the sections at the 16000 scale.
        starts, total = mp4_edits.section_starts(sections, SCALE)
        # The second section starts after exactly 4 s of sound, 64000 ticks.
        self.assertEqual(starts, [0, 64000])
        # The planned sound edits of track 0.
        sound = mp4_edits.sound_layout(sections, 0, starts, total, SCALE)['edits']
        # Picture runs: every section ends with a single last picture; the final one is held 1040 ticks (65 ms), the other 640.
        pictures = [(99, 640), (1, 640), (99, 640), (1, 1040)]
        # The correct file must pass check 4 (one run of 250 packets).
        mp4_edits._check_sound(movie_of(parts, [(total, 0)], sound, [(250, 1536)], pictures), sections)
        # Kept for its full length, section 1 would put the sound of section 2 early.
        # Three video lengths for section 1 that are all too long or too short.
        for first in (64400, 64200, 63800):
            # subTest keeps going after a failure and names the length; the check must refuse with 'not shown for the time its sound'.
            with self.subTest(first=first), self.assertRaisesRegex(ValueError, 'not shown for the time its sound'):
                # Build the movie with section 1 shown for the wrong length.
                movie = movie_of(parts, [(first, 0), (64400, 64000)], sound, [(250, 1536)], pictures)
                # Run check 4: it must raise.
                mp4_edits._check_sound(movie, sections)


# Protects check 4 for AAC sound with one edit per section: the planned edits pass, and each deliberate damage is named in the refusal.
# A failure means a faulty AAC join could pass.
class AlignedSoundCheckTests(unittest.TestCase):
    """Check 4 on an AAC track with one edit for each section."""

    # Runs before each test.
    def setUp(self):
        # Three AAC sound parts.
        self.parts = [part(), part(), part()]
        # One section for each part.
        self.sections = [section(item) for item in self.parts]
        # The video has one edit per section, each 64000 ticks long.
        self.video = [(64000, n * 64000) for n in range(3)]
        # The planner's sound edits for those sections (the rounding and overlap values are not needed).
        self.sound, _, _ = mp4_edits.place_sound(self.parts, [n * 64000 for n in range(3)], 192000, SCALE, RATE)

    # Helper: build the movie with the given sound edits and run check 4, expecting a pass or a refusal matching message.
    def check(self, sound, message=None):
        # Build the boxes with the planned video edits and the given sound edits.
        movie = movie_of(self.parts, self.video, sound)
        # No message means it must pass.
        if message is None:
            # A refusal would raise and fail the test.
            mp4_edits._check_sound(movie, self.sections)
        # A message means it must be refused.
        else:
            # assertRaisesRegex needs a ValueError matching the message.
            with self.assertRaisesRegex(ValueError, message):
                # Run check 4.
                mp4_edits._check_sound(movie, self.sections)

    # Helper: return a copy of the planned sound edits with edit number 'number' lengthened and/or its media start moved.
    def changed(self, number, duration=0, media=0):
        # Copy the list so the planned edits are not changed.
        edits = list(self.sound)
        # Add the changes to that edit's length and media start.
        edits[number] = edits[number][0] + duration, edits[number][1] + media
        # Return the damaged list.
        return edits

    # Scenario: the planned edits pass. A failure means check 4 refuses a correct AAC join.
    def test_the_planned_edits_pass(self):
        # Check 4 must accept the plan.
        self.check(self.sound)

    # Scenario: each deliberate damage is refused with its own wording. A failure means a fault goes unnoticed or is described wrongly.
    def test_each_fault_is_caught(self):
        # Unpack the three planned edits into (length, media start) pairs.
        (first, one), (second, two), (third, three) = self.sound
        # An empty edit (-1) of 160 ticks inside the second section's sound.
        self.check([(first, one), (second - 160, two), (160, -1), (third, three)], 'empty edit inside it')
        # The first two sections' edits merged into one: neither one edit nor one edit per section.
        self.check([(first + second, one), (third, three)], 'neither one edit')
        # Media start moved by one sample: not a whole sound frame.
        self.check(self.changed(1, media=1), 'whole sound frame')
        # Media start moved a whole frame early: out of step with the picture.
        self.check(self.changed(1, media=-FRAME), 'out of step')
        # Media start two frames early: it plays sound of another section.
        self.check(self.changed(1, media=-2 * FRAME), 'another section')
        # First edit 1000 ticks longer: it plays sound of another section.
        self.check(self.changed(0, duration=1000), 'another section')
        # Last edit 1 tick longer: longer than the video.
        self.check(self.changed(2, duration=1), 'longer than the video')
        # Last edit 1000 ticks shorter: ends before the video although sound is left.
        self.check(self.changed(2, duration=-1000), 'before the video although sound is left')

    # Scenario: AC-3 may not use one edit per section; only AAC may. A failure means a non-AAC file would be given AAC rules.
    def test_only_aac_may_have_one_edit_for_each_section(self):
        # Replace every part with an AC-3 part (assigned in place so the helper sees the change).
        self.parts[:] = [part(codec='ac3') for _ in range(3)]
        # Rebuild the sections from the new parts.
        self.sections = [section(item) for item in self.parts]
        # Check 4 must refuse: AC-3 sound with one edit per section is neither one run nor the AAC form ('neither one edit').
        self.check(self.sound, 'neither one edit')

    # Scenario: a cut section's decoder start-up packet (6 frames before its picture) may not play. A failure means a click or burst of noise at the cut.
    def test_the_decoder_start_up_packet_of_a_cut_may_not_play(self):
        # Replace part 2 with a cut part of 195 packets whose lead is 6 packets early.
        self.parts[1] = part(195, -6 * FRAME, True)
        # Rebuild section 2 from it.
        self.sections[1] = section(self.parts[1])
        # Plan the sound edits again for these parts.
        self.sound, _, _ = mp4_edits.place_sound(self.parts, [n * 64000 for n in range(3)], 192000, SCALE, RATE)
        # The new plan passes check 4.
        self.check(self.sound)
        # Six packets in movie ticks.
        ticks = 6 * FRAME * SCALE // RATE
        # Unpack the first two edits and keep the last.
        (first, one), (second, two), last = self.sound
        # Move the cut earlier so the start-up packet plays; check 4 must refuse it.
        self.check([(first - ticks, one), (second + ticks, two - 6 * FRAME), last], 'before its sound can be used')


# Build the delay tables of a file whose pictures already have decode delays, in the form decode_delay_tables returns, so nothing is rebuilt.
# Used to prove the checks catch an export that skipped the rebuild.
def as_exported(times, parts):
    """The tables a file already has, in the form decode_delay_tables returns them: nothing is rebuilt."""
    # decode collects each picture's decode time; clock is the running total.
    decode, clock = [], 0
    # Walk the pictures in stored order, with (display time, duration).
    for _, duration in times:
        # A picture is decoded when the previous ones have finished.
        decode.append(clock)
        # Advance the clock by this picture's duration.
        clock += duration
    # stts: merged runs of equal durations (count, duration), one entry per picture before merging.
    return {'stts': mp4_edits._merged((1, duration) for _, duration in times),
            'offsets': [shown - at for (shown, _), at in zip(times, decode)],
            'media': [media for _, media, _ in parts], 'duration': clock, 'delay': None}


# Protects the decode-delay rule: every section must give its pictures the same delay between decoding and showing.
# Video with B-frames shows pictures later than it decodes them; if sections differ, later sections are shown late after the join.
class DecodeDelayTests(unittest.TestCase):
    """The decode-delay rule (docs/plans/exact-starts.md 4.12, E17 a)."""

    # Two sections of six pictures, 10 ticks each, in stored order I P B B P B with two ticks of delay: pictures
    # are shown 20 ticks after the start of their section's decoding. The second section's export gave it 15 ticks
    # more delay, and it hides its first two shown pictures.
    SHOWN = (0, 30, 10, 20, 50, 40)

    # Build (display time, duration) for two six-picture sections of 10 ticks each; the second one gets 'extra' ticks more delay.
    def times(self, extra=15):
        # First section: each picture shown 20 ticks after its decode start, using the stored order.
        result = [(20 + shown, 10) for shown in self.SHOWN]
        # The last stored picture of the first section absorbs the extra, so the second section starts later.
        result[-1] = result[-1][0], 10 + extra
        # Second section: the same pattern, 80 ticks later plus the extra delay.
        return result + [(80 + shown + extra, 10) for shown in self.SHOWN]

    # Run decode_delay_tables on those times, treating the second section as hiding 'hidden' of its first shown pictures.
    def rebuilt(self, hidden=2, extra=15):
        # The display time of the first picture that stays visible in the second section: the (hidden)th smallest time.
        second = sorted(time for time, _ in self.times(extra)[6:])[hidden]
        # Call the function with the times and the two (count, first shown time, edit length) sections.
        return mp4_edits.decode_delay_tables(self.times(extra), [(6, 20, 60), (6, second, 60 - 10 * hidden)])

    # Helper: check the rebuilt tables are well formed and return the display time of every picture.
    def check(self, tables, hidden):
        """Every edit's delay is the same, no offset is negative and decode times increase."""
        # decode collects each picture's decode time; clock is the running total.
        decode, clock = [], 0
        # Walk the runs of the time-to-sample table as (count, duration).
        for count, duration in tables['stts']:
            # Repeat for each picture in the run.
            for _ in range(count):
                # A picture with zero or negative duration would break decoding.
                self.assertGreater(duration, 0)
                # Record the decode time of this picture.
                decode.append(clock)
                # Advance the clock.
                clock += duration
        # Display time of each picture is its decode time plus its composition offset.
        shown = [at + offset for at, offset in zip(decode, tables['offsets'])]
        # No negative offsets (the writer refuses them; see the negative composition offset test below).
        self.assertTrue(all(offset >= 0 for offset in tables['offsets']))
        # For each edit start, the delay is that start minus the decode time of the first picture shown at or after it.
        delays = {media - next(at for at, time in zip(decode, shown) if time >= media) for media in tables['media']}
        # All edits must have the same single delay, which the tables report.
        self.assertEqual(delays, {tables['delay']})
        # Display times inside each section keep their spacing.
        # For each of the two sections (starting at picture 0 and 6).
        for first in (0, 6):
            # The display times within the section keep their original spacing.
            self.assertEqual([time - shown[first] for time in shown[first:first + 6]], list(self.SHOWN))
        # Return the display times for further checks.
        return shown

    # Scenario: a section with hidden lead-in pictures must end up with the same delay as a whole section. A failure means the section would be shown late.
    def test_a_lead_in_section_gets_the_same_delay_as_a_whole_one(self):
        # Rebuild with 2 hidden pictures and 15 ticks of extra delay.
        tables = self.rebuilt()
        # Section 2's first stored picture that is shown is its second, 10 ticks before the edit starts in order of
        # display (eps), and a picture is shown at most 10 ticks before the one stored in its place (r).
        # The common delay is 20 ticks, the first section's.
        self.assertEqual(tables['delay'], 20)
        # The tables must be well formed (and the hidden count is 2).
        shown = self.check(tables, 2)
        # Section 1 starts at the decode delay. Section 2's hidden pictures follow the end of section 1's edit.
        # The edits start at 20 and at 100 media ticks.
        self.assertEqual(tables['media'], [20, 80 + 20])
        # The earliest display time in section 2 is 80, right after section 1.
        self.assertEqual(min(shown[6:]), 80)
        # The last picture duration is unchanged at 10.
        self.assertEqual(tables['stts'][-1][1], 10)

    # Scenario: sections with no hidden pictures continue in the media, so their edits can be merged into one. A failure means needless extra edits.
    def test_whole_sections_continue_in_the_media_so_that_their_edits_can_be_one(self):
        # Rebuild with no hidden pictures.
        tables = self.rebuilt(hidden=0)
        # The common delay is 10 ticks.
        self.assertEqual(tables['delay'], 10)
        # The edits start at 10 and 70.
        self.assertEqual(tables['media'], [10, 70])
        # The tables must be well formed with no hidden pictures.
        self.check(tables, 0)

    # Scenario: an edit longer than the section's pictures lasted holds the last picture. A failure means the extra time would go to the wrong picture.
    def test_a_longer_edit_holds_the_last_picture(self):
        # Times with no extra delay; edits of 75 and 60 ticks.
        tables = mp4_edits.decode_delay_tables(self.times(0), [(6, 20, 75), (6, 80, 60)])
        # The edits start at 10 and 85.
        self.assertEqual(tables['media'], [10, 85])
        # Flatten the (count, duration) runs into one duration per picture.
        durations = [each for count, each in tables['stts'] for _ in range(count)]
        # The picture stored last in section 1 carries the hold of 15 ticks.
        # That picture lasts 25; its neighbour 10; the last of section 2 10.
        self.assertEqual((durations[5], durations[4], durations[11]), (25, 10, 10))

    # Scenario: sections that do not match the times are refused with a clear message. A failure means broken input is rebuilt silently.
    def test_unreadable_sections_are_refused(self):
        # A first shown time of 21 does not match any picture.
        with self.assertRaisesRegex(ValueError, 'first shown picture'):
            # Call with the wrong time.
            mp4_edits.decode_delay_tables(self.times(), [(6, 21, 60), (6, 95, 60)])
        # Two sections' times with only one section given.
        with self.assertRaisesRegex(ValueError, 'expected number'):
            # Call with one section.
            mp4_edits.decode_delay_tables(self.times(), [(6, 20, 60)])


# Protects the whole writer on real files made by FFmpeg: B-frame H.264, HEVC, rotation, decode delay, subtitles and sound.
# It proves the visible pictures are exactly the planned ones, which only real encoded files can show.
# Skipped when FFmpeg or ffprobe is not installed.
@unittest.skipUnless(FFMPEG and FFPROBE, 'FFmpeg is not installed')
class MediaTests(unittest.TestCase):
    # Make a 6 second test video (25 pictures a second) with the given encoder options; optionally rotated 90 degrees.
    def make(self, folder, name, video=('-c:v', 'libx264', '-bf', '3'), extra=(), rotate=False):
        # Where the file goes.
        path = Path(folder, name)
        # The FFmpeg command: a test-pattern source, the encoder options, a keyframe every 25 pictures and no scene-change keyframes, in yuv420p.
        command = [FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=25:d=6', *video,
                   '-g', '25', '-keyint_min', '25', '-sc_threshold', '0', '-pix_fmt', 'yuv420p', *extra, str(path)]
        # Run FFmpeg quietly; check=True raises if it fails.
        subprocess.run(command, check=True, capture_output=True)
        # Rotation is a display setting added by a second copy step.
        if rotate:
            # The rotated copy's path.
            turned = Path(folder, 'turned-' + name)
            # Copy the streams unchanged, adding a 90 degree display rotation.
            subprocess.run([FFMPEG, '-v', 'error', '-y', '-display_rotation', '90', '-i', str(path), '-c', 'copy',
                            str(turned)], check=True)
            # Return the rotated file.
            return turned
        # Return the plain file.
        return path

    # Return one hash per picture of a file (FFmpeg's framemd5), so two files can be compared by what is shown.
    def frames(self, path):
        # Decode the video without applying rotation and print one hash line per picture.
        output = subprocess.run([FFMPEG, '-v', 'error', '-noautorotate', '-i', str(path), '-map', '0:v', '-f',
                                 'framemd5', '-'], capture_output=True, text=True, check=True).stdout
        # Skip comment lines (starting with #); the last comma-separated field is the picture hash.
        return [line.split(',')[-1].strip() for line in output.splitlines() if not line.startswith('#')]

    # Build sections from (picture count, hidden lead-in) pairs.
    def sections(self, *counts):
        # Each section: its picture count, the hidden pictures and its visible length at 25 pictures a second.
        return [{'pictures': count, 'lead_in': hidden, 'length': Fraction(count - hidden, 25), 'sound': []}
                for count, hidden in counts]

    # Write a joined file with the edits and then run the verification checks on it.
    def write(self, source, output, sections):
        # Plan and write the output file.
        plan = mp4_edits.write_join_edits(source, output, sections)
        # Verify it with FFprobe against the plan; this raises ValueError if anything is wrong.
        mp4_edits.verify_join_edits(source, output, plan, sections, FFPROBE)
        # Return the plan so tests can damage it.
        return plan

    # Write a three-section file hiding pictures and check that exactly the right pictures remain.
    def check(self, source):
        # Three sections of two seconds, hiding 0, 7 and 13 pictures.
        # Sections of 50 pictures, hiding none, 7 and 13 at their starts.
        sections = self.sections((50, 0), (50, 7), (50, 13))
        # The output sits beside the source with a 'hidden-' prefix.
        output = source.with_name('hidden-' + source.name)
        # Write the file and run the checks.
        self.write(source, output, sections)
        # Hash every picture of the original.
        original = self.frames(source)
        # The output shows pictures 0-49, 57-99 and 113-149 of the original: the hidden ones are skipped.
        self.assertEqual(self.frames(output), original[:50] + original[57:100] + original[113:150])
        # Return the output for further checks.
        return output

    # Scenario: H.264 with reordered (B-frame) pictures in MP4, MOV and a faststart file. A failure means hidden pictures are wrong where decode order differs from display order.
    def test_h264_with_reordered_pictures_in_mp4_and_mov(self):
        # A throwaway folder that is deleted at the end.
        with tempfile.TemporaryDirectory() as folder:
            # Three files: MP4, MOV, and an MP4 whose index is at the front of the file.
            for name, extra in (('a.mp4', ()), ('b.mov', ()), ('c.mp4', ('-movflags', '+faststart'))):
                # Make each file and check it.
                self.check(self.make(folder, name, extra=extra))

    # Scenario: a file with a 90 degree rotation stays rotated after the join. A failure means the picture would come out sideways.
    def test_a_turned_picture_stays_turned(self):
        # A throwaway folder.
        with tempfile.TemporaryDirectory() as folder:
            # A source file that carries a display rotation.
            source = self.make(folder, 'r.mp4', rotate=True)
            # Write and check it.
            output = self.check(source)
            # Helper: read the stream's side data (where the rotation is).
            def turned(path):
                # Run ffprobe asking for the stream side data as JSON and parse it.
                return json.loads(subprocess.run([FFPROBE, '-v', 'error', '-select_streams', 'v', '-show_entries',
                                                  'stream_side_data', '-of', 'json', str(path)],
                                                 capture_output=True, text=True, check=True).stdout)
            # The rotation data of the output equals the source's.
            self.assertEqual(turned(source), turned(output))

    # Scenario: HEVC with open groups of pictures. A failure means pictures that refer to earlier groups are mishandled. Skipped when x265 is missing.
    def test_hevc_with_open_groups(self):
        # List FFmpeg's encoders.
        encoders = subprocess.run([FFMPEG, '-hide_banner', '-encoders'], capture_output=True, text=True).stdout
        # Without libx265 this test cannot run.
        if ' libx265 ' not in encoders:
            # Report a skip instead of a failure.
            self.skipTest('x265 is not available')
        # A throwaway folder.
        with tempfile.TemporaryDirectory() as folder:
            # Make an HEVC file with 3 B-frames and open GOPs, tagged hvc1 as Apple expects.
            source = self.make(folder, 'h.mp4', video=('-c:v', 'libx265', '-x265-params',
                                                       'log-level=none:bframes=3:open-gop=1', '-tag:v', 'hvc1'))
            # The output name.
            output = source.with_name('hidden-h.mp4')
            # Write and check one section of 150 pictures hiding the first 9.
            self.write(source, output, self.sections((150, 9)))
            # The output shows the original from picture 9 on.
            self.assertEqual(self.frames(output), self.frames(source)[9:])

    # Scenario: a plan that is wrong must be caught by the check. A failure means a bad file would be accepted.
    def test_a_wrong_plan_is_caught(self):
        # A throwaway folder.
        with tempfile.TemporaryDirectory() as folder:
            # Make a source file.
            source = self.make(folder, 'w.mp4')
            # The output name.
            output = source.with_name('hidden-w.mp4')
            # One section of 150 pictures hiding 9.
            sections = self.sections((150, 9))
            # Write and check it; keep the plan.
            plan = self.write(source, output, sections)
            # Take the first track in the plan's visible-pictures table.
            position = next(p for p in plan['visible'])
            # Remove its first picture from the plan.
            plan['visible'][position] = plan['visible'][position][1:]
            # The check must refuse with a message about planned pictures.
            with self.assertRaisesRegex(ValueError, 'planned pictures'):
                # Verify the file against the damaged plan.
                mp4_edits.verify_join_edits(source, output, plan, sections, FFPROBE)

    # Scenario: an empty edit inside the sound is caught. A failure means the file would have a silent hole or replay the start of the sound.
    def test_an_empty_edit_inside_the_sound_is_caught_by_what_ffmpeg_plays(self):
        # The fault of the earlier writer (E16 c): FFmpeg plays the opening of the track in such a gap.
        # A throwaway folder.
        with tempfile.TemporaryDirectory() as folder:
            # A video with an added noise audio track, encoded as AAC, ending with the shorter stream.
            source = self.make(folder, 'g.mp4', extra=('-c:a', 'aac', '-shortest'),
                               video=('-f', 'lavfi', '-i', 'anoisesrc=r=48000:a=0.3:d=6', '-c:v', 'libx264'))
            # The good output's name.
            output = source.with_name('gap.mp4')
            # Count the packets of stream 1, the sound.
            packets = sum(1 for p in mp4_edits._packets(FFPROBE, source, True) if p['stream_index'] == 1)
            # One section of 150 pictures lasting 6 s with that sound.
            sections = [{'pictures': 150, 'lead_in': 0, 'length': Fraction(6), 'sound': [
                part(packets, name='g.mp4')]}]
            # Write a good file.
            plan = mp4_edits.write_join_edits(source, output, sections)
            # It passes the checks.
            mp4_edits.verify_join_edits(source, output, plan, sections, FFPROBE)
            # Take the first track that has timing in the plan.
            position = next(p for p in plan['timing'])
            # Its single edit: length and media start.
            [(duration, media)] = plan['edits'][position]
            # Half its length.
            half = duration // 2
            # Sound samples per tick.
            rate_per_tick = Fraction(RATE, plan['scale'])
            # Replace it with three edits: half, an empty edit of one fifth of a second, and the rest starting where the sound would be.
            plan['edits'][position] = [(half, media), (plan['scale'] // 5, -1),
                                       (duration - half - plan['scale'] // 5,
                                        media + round((half + plan['scale'] // 5) * rate_per_tick))]
            # Name of the file written from the damaged plan.
            bad = source.with_name('bad.mp4')
            # Make the writer use the damaged plan.
            with patch.object(mp4_edits, 'plan_join_edits', return_value=plan):
                # Write the damaged file.
                mp4_edits.write_join_edits(source, bad, sections)
            # The first check must refuse it with 'empty edit inside it'.
            with self.assertRaisesRegex(ValueError, 'empty edit inside it'):
                # Verify.
                mp4_edits.verify_join_edits(source, bad, plan, sections, FFPROBE)
            # The second safety net: what FFmpeg plays. FFmpeg 9.0.x wrongly replayed the opening of the track in the
            # gap, so the planned sound did not match; FFmpeg 9.1 plays the gap correctly (e11ab82858), so it matches
            # and there is nothing to catch there (#362, group D). The first net above does not depend on FFmpeg.
            # Switch off the first check to reach the second.
            with patch.object(mp4_edits, '_check_sound'):
                # FFmpeg older than 9.1 plays the gap wrongly, so this check can see the fault.
                if (media_fixtures.ffmpeg_version() or (9, 0)) < (9, 1):
                    # On older FFmpeg the check must refuse with 'planned sound'.
                    with self.assertRaisesRegex(ValueError, 'planned sound'):
                        # Verify the damaged file.
                        mp4_edits.verify_join_edits(source, bad, plan, sections, FFPROBE)
                # On FFmpeg 9.1 or later the gap is played correctly.
                else:
                    # So the check may pass or refuse.
                    try:
                        # Verify the damaged file.
                        mp4_edits.verify_join_edits(source, bad, plan, sections, FFPROBE)
                    # If it does refuse...
                    except ValueError as error:
                        # ...the message must be about the planned sound.
                        self.assertIn('planned sound', str(error))

    # Helper: make a copy of a file whose pictures from number 'first' on are decoded earlier with the same display times, so they have a longer decode delay.
    def late_second_section(self, source, output, first=50, ticks_ms=21):
        """A copy of source whose pictures from number first on are decoded earlier, with the same display times, so
        that they have a longer decode delay, as an export that gives each section its own delay does (R2)."""
        # Open the file for reading as bytes.
        with source.open('rb') as file:
            # Read the movie boxes.
            movie = library.mp4_movie_index(file)[2]
        # Find the video track, its position and its time scale.
        position, video, scale = mp4_edits._video(movie)
        # Get the (display time, duration) of every picture.
        times = mp4_edits.sample_times(video)
        # How many ticks the delay grows by.
        bump = scale * ticks_ms // 1000
        # Every picture's duration.
        durations = [duration for _, duration in times]
        # Every picture's decode time.
        decode = [sum(durations[:number]) for number in range(len(durations))]
        # Every picture's composition offset (display time minus decode time).
        offsets = [shown - at for (shown, _), at in zip(times, decode)]
        # Make the picture before 'first' shorter, so later pictures are decoded earlier.
        durations[first - 1] -= bump
        # The shortened duration must still be positive.
        self.assertGreater(durations[first - 1], 0)
        # Add the bump to the offsets of the later pictures so they are still shown at the same time.
        offsets = [offset + (bump if number >= first else 0) for number, offset in enumerate(offsets)]
        # Package the new time-to-sample and offset tables.
        tables = {'stts': mp4_edits._merged((1, each) for each in durations), 'offsets': offsets,
                  'duration': sum(durations)}
        # Package a plan with these tables and the unchanged edits.
        plan = {'scale': scale, 'total': round(len(times) / 25 * scale), 'video': {position: tables},
                'edits': {position: mp4_edits._edits(video)}}
        # Open the file again to find where the index sits.
        with source.open('rb') as file:
            # Seek to the end to learn the file size.
            size = file.seek(0, 2)
            # Find the position and length of the moov box (the movie index).
            _, start, length, _ = next(e for e in library.find_boxes(file, 0, size) if e[0] == b'moov')
            # Build a new index with the changed tables, given where it will sit.
            index = mp4_edits.new_index(mp4_edits.apply_edits(movie, plan), start + length, length)
            # Go back to the start.
            file.seek(0)
            # Read everything before the index.
            head = file.read(start)
            # Jump past the old index.
            file.seek(start + length)
            # Write: the head, the new index, then everything after.
            output.write_bytes(head + index + file.read())
        # Return the new file.
        return output

    # Scenario: an export gives later sections their own decode delay. The writer must rebuild the tables so they match, and the checks must catch the unrepaired file. A failure means later sections would be shown late.
    def test_unequal_decode_delays_are_rebuilt_and_the_checks_catch_them(self):
        """R2: an export that gives later sections their own decode delay (docs/plans/exact-starts.md 4.12, test 6)."""
        # A throwaway folder.
        with tempfile.TemporaryDirectory() as folder:
            # A clean source.
            clean = self.make(folder, 'u.mp4')
            # A copy of it whose later pictures have a longer delay.
            source = self.late_second_section(clean, Path(folder, 'late.mp4'))
            # Hidden pictures keep the sections' edits apart, as holds do in a join with sound.
            # Three sections of 50 pictures hiding 0, 7 and 13.
            sections = self.sections((50, 0), (50, 7), (50, 13))
            # The repaired output.
            output = Path(folder, 'fixed.mp4')
            # Write and check it.
            self.write(source, output, sections)
            # Hash the pictures of the clean source.
            wanted = self.frames(clean)
            # The repaired file shows the same pictures as a clean join.
            self.assertEqual(self.frames(output), wanted[:50] + wanted[57:100] + wanted[113:150])
            # Name of the unrepaired output.
            bad = Path(folder, 'bad.mp4')
            # Make the writer keep the file's tables as they are.
            with patch.object(mp4_edits, 'decode_delay_tables', as_exported):
                # Write the unrepaired file.
                plan = mp4_edits.write_join_edits(source, bad, sections)
                # Check 2 finds the unequal delays in the tables.
                # Expect a refusal mentioning the same decode delay.
                with self.assertRaisesRegex(ValueError, 'same decode delay'):
                    # Verify.
                    mp4_edits.verify_join_edits(source, bad, plan, sections, FFPROBE)
                # Check 3 finds what FFmpeg then does: later sections are shown late.
                # Skip check 2 to reach check 3.
                with patch.object(mp4_edits, '_check_decode_delay'), \
                        self.assertRaisesRegex(ValueError, r'would show section 2 -?\d+\.\d ms from'):
                    # Verify.
                    mp4_edits.verify_join_edits(source, bad, plan, sections, FFPROBE)

    # Scenario: a negative composition offset is caught. A failure means a player-hostile file would be written.
    def test_a_negative_composition_offset_is_caught(self):
        # A throwaway folder.
        with tempfile.TemporaryDirectory() as folder:
            # Make a source file.
            source = self.make(folder, 'n.mp4')
            # The output path.
            output = Path(folder, 'o.mp4')
            # One section of 150 pictures.
            sections = self.sections((150, 0))
            # Write and check a good file.
            self.write(source, output, sections)
            # Read its bytes in a changeable form.
            data = bytearray(output.read_bytes())
            # Find the ctts (composition offset) box inside the movie box and step past its type.
            at = data.index(b'ctts', data.index(b'moov')) + 4
            # Set its version to 1, which allows negative offsets.
            data[at] = 1
            # Write an offset of -1 (a signed 32-bit number) at the first entry.
            struct.pack_into('>i', data, at + 12, -1)
            # Save the damaged bytes.
            output.write_bytes(data)
            # Open the damaged file.
            with output.open('rb') as file:
                # Read its movie boxes.
                movie = library.mp4_movie_index(file)[2]
            # Expect a refusal about a negative composition offset.
            with self.assertRaisesRegex(ValueError, 'negative composition offset'):
                # Run the decode-delay check.
                mp4_edits._check_decode_delay(movie)

    # Scenario: subtitles (text tracks) move with the pictures, and a subtitle track that is not in step is refused. A failure means subtitles would appear at the wrong time.
    def test_subtitles_move_with_the_pictures(self):
        # A throwaway folder.
        with tempfile.TemporaryDirectory() as folder:
            # Make a source video.
            source = self.make(folder, 't.mp4')
            # Where the subtitle file goes.
            cues = Path(folder, 'c.srt')
            # Two cues, at 1 s and 3 s.
            cues.write_text('1\n00:00:01,000 --> 00:00:02,000\nWords\n\n2\n00:00:03,000 --> 00:00:04,000\nMore\n',
                            encoding='utf-8')
            # The video with subtitles added.
            titled = Path(folder, 'titled.mp4')
            # Add the cues as a mov_text subtitle track, copying the video.
            subprocess.run([FFMPEG, '-v', 'error', '-i', str(source), '-i', str(cues), '-map', '0', '-map', '1',
                            '-c', 'copy', '-c:s', 'mov_text', str(titled)], check=True)
            # One section of 150 pictures.
            sections = self.sections((150, 0))
            # The output path.
            output = Path(folder, 'o.mp4')
            # Write the joined file.
            plan = mp4_edits.write_join_edits(titled, output, sections)
            # Check it.
            mp4_edits.verify_join_edits(titled, output, plan, sections, FFPROBE)
            # A written file whose subtitle times are not the pictures' is refused.
            # Copy the plan so the original stays intact.
            moved = copy.deepcopy(plan)
            # The timing of the first text track.
            timing = next(iter(moved['text'].values()))
            # Flatten the (count, duration) runs into one duration per cue.
            durations = [each for count, each in timing['runs'] for _ in range(count)]
            # A shift of a hundredth of a second in the track's ticks.
            shift = timing['rate'] // 100
            # Make the first cue 10 ms longer.
            durations[0] += shift
            # Make the second shorter by the same amount (the total does not change).
            durations[1] -= shift
            # Store as one run per cue.
            timing['runs'] = [(1, each) for each in durations]
            # The damaged output path.
            bad = Path(folder, 'bad.mp4')
            # Make the writer use the damaged plan.
            with patch.object(mp4_edits, 'plan_join_edits', return_value=moved):
                # Write the damaged file.
                mp4_edits.write_join_edits(titled, bad, sections)
            # Expect a refusal saying the subtitles are not where they should be.
            with self.assertRaisesRegex(ValueError, 'subtitles are not where'):
                # Verify.
                mp4_edits.verify_join_edits(titled, bad, moved, sections, FFPROBE)

    # Scenario: a track that cannot be re-timed (a timecode track) is refused. A failure means such a track would be silently written wrong.
    def test_a_track_that_cannot_be_retimed_is_refused(self):
        # A throwaway folder.
        with tempfile.TemporaryDirectory() as folder:
            # Make a source video.
            source = self.make(folder, 't.mp4')
            # The timecoded copy.
            timed = Path(folder, 'timed.mov')
            # Copy it again, adding a start timecode (this creates a timecode track in a .mov).
            subprocess.run([FFMPEG, '-v', 'error', '-i', str(source), '-c', 'copy', '-timecode', '01:00:00:00',
                            str(timed)], check=True)
            # Expect a refusal naming a track that cannot be re-timed.
            with self.assertRaisesRegex(ValueError, 'a track that cannot be re-timed'):
                # Try to write.
                mp4_edits.write_join_edits(timed, Path(folder, 'o.mov'), self.sections((150, 0)))


# Protects the mapping of old times to times in the joined file (used for chapters): times in hidden pictures go to their section, others follow their section.
class RetimeTests(unittest.TestCase):
    # Two sections of 4 s whose pictures start at 0.05 s and 4.10 s before the edits.
    SECTIONS = [(Fraction('0.05'), Fraction(0), Fraction(4), Fraction(0)),
                (Fraction('4.10'), Fraction(4), Fraction(4), Fraction(0))]

    # Scenario: a time inside the hidden pictures goes to the section that follows it. A failure means chapters point at removed pictures.
    def test_times_in_hidden_pictures_go_to_their_own_section(self):
        # Half a second is hidden before the second section, whose pictures start at 4.55 s before the edits.
        # Build the map from the first section and a second one with half a second hidden.
        moved = mp4_edits.visible_map([self.SECTIONS[0], (Fraction('4.55'), Fraction('4.06'), Fraction(3),
                                                          Fraction('0.5'))])
        # Pairs of (old time, new time) in seconds.
        for old, new in (('4.03', '3.98'), ('4.05', '4.06'), ('4.07', '4.06'), ('4.55', '4.06'), ('5.55', '5.06')):
            # Each time maps to the expected value; the old time is the failure message.
            self.assertEqual(moved(Fraction(old)), Fraction(new), old)

    # Scenario: times follow their section, and a time in a hidden stretch goes to the next section. A failure means chapters would be moved wrongly.
    def test_times_follow_their_section_and_hidden_ones_go_to_the_next(self):
        # Build the map from the two sections.
        moved = mp4_edits.visible_map(self.SECTIONS)
        # Pairs of (old time, new time) in seconds, from the start to the end.
        for old, new in (('0', '0'), ('0.05', '0'), ('1.05', '1'), ('4.05', '4'), ('4.075', '4'), ('4.10', '4'),
                         ('5.10', '5'), ('8.10', '8'), ('9', '8')):
            # Each time maps to the expected value.
            self.assertEqual(moved(Fraction(old)), Fraction(new), old)

    # Scenario: the Nero chapter list is moved, a hidden chapter is dropped, and where two chapters collide the later stays. A failure means chapters are lost or point to the wrong place.
    def test_the_chapter_list_is_moved_and_the_later_of_two_stays(self):
        # Helper: build a Nero chapter box body from (start, title) pairs.
        def listed(*entries):
            # Version 1, flags and reserved bytes, then the number of entries.
            return (bytes([1, 0, 0, 0, 0, 0, 0, 0, len(entries)])
                    + b''.join(struct.pack('>QB', start, len(title)) + title for start, title in entries))

        # Four chapters, the second one hidden and the third one close to it.
        box = listed((500_000, b'one'), (40_600_000, b'hidden'), (41_000_000, b'two'), (51_000_000, b'three'))
        # Move them with the section map.
        moved = mp4_edits.retime_nero(box, mp4_edits.visible_map(self.SECTIONS))
        # The hidden one is dropped, the rest move; the later of two close chapters stays.
        self.assertEqual(moved, listed((0, b'one'), (40_000_000, b'two'), (50_000_000, b'three')))
        # A box with an extra byte cannot be read.
        with self.assertRaisesRegex(ValueError, 'cannot be read'):
            # Read it as a chapter list.
            mp4_edits.nero_chapters(box + b'x')


# Run the tests when this file is executed directly.
if __name__ == '__main__':
    # unittest.main discovers and runs the classes above.
    unittest.main()
