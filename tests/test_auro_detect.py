# Exercise Auro-3D detection and what the app does with its result.
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# Purpose: guards src/engine/auro_detect.py and the worker code that acts on its
# result. Auro-3D is a 3D-sound format that hides its extra channels inside
# the lowest bits of ordinary lossless audio samples (blocks with a header and
# a checksum), so any lossy conversion or re-labelling destroys it. The
# detector looks for those blocks; the worker then protects detected tracks
# (no lossy copy, no relabelling). Sections below: block format, synthetic
# detection, false positives, decoding real lossless formats with FFmpeg,
# FFmpeg log reading, damaged files, stopping the tool, and the protection
# rules in joins, queues and remuxes.

"""Most Auro-3D material here is synthetic (see auro_fixtures). Detection was also tried on one real Auro-3D film (2 December 2026), read-only; that sample is not in the repository.

The media tests use small generated files and are skipped without FFmpeg.
"""
# StringIO captures printed output.
import io
# json parses lines the worker prints.
import json
# os.kill(pid, 0) tests whether a process still exists; os.environ holds the protection setting.
import os
# Path for file locations.
from pathlib import Path
# random.Random(seed) gives repeatable pseudo-random test data.
import random
# shutil.which finds mkvmerge.
import shutil
# signal.SIGTERM is sent to a child process to simulate Stop.
import signal
# subprocess starts the worker and fake tools.
import subprocess
# sys.path is edited below; sys.executable runs child Python processes.
import sys
# Scratch folders.
import tempfile
# time.monotonic is used for deadlines and timing limits.
import time
# Standard-library test runner.
import unittest
# patch/patch.object/patch.dict replace things for the length of a test.
from unittest.mock import patch

# Repository src/ on the import path (parents[1] of tests/x.py is the repo root).
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# The tests folder, for the shared fixture modules.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Module under test: the Auro-3D detector.
import auro_detect as detect
# Builders for synthetic Auro-3D sample data (blocks, carriers, noise).
import auro_fixtures as auro
# Shared FFmpeg helpers (FFMPEG path, run(), has_encoder()).
import media_fixtures as media
# The worker, whose protection rules are tested.
import remux_helper as worker

# The src folder, used to run remux_helper.py as a separate program.
SOURCE = Path(__file__).resolve().parents[1] / 'src'


# Run the sample-level detector on interleaved channels given as lists of
# integer samples; 'options' (such as deadline=) pass through. Returns True
# when Auro-3D blocks are found; may raise detect.Incomplete.
def found(*channels, **options):
    # Interleave the channels as a decoder would, then scan for blocks.
    return detect.samples_have_blocks(auro.interleaved(channels), len(channels), **options)


# Protects the bit-level block format: that this detector reads a block's
# length and checksum exactly as the independent upstream implementation does,
# and that its fast checksum equals a slow bit-at-a-time one. A failure means
# real Auro-3D blocks would be missed or misread.
class BlockFormatTests(unittest.TestCase):
    # Scenario: 20000 random 16-sample headers. The upstream algorithm (ported
    # here as two inner functions) and the detector must give the same length
    # and checksum for every one. A failure means a bit-twiddling difference.
    def test_header_and_checksum_bits_read_as_the_upstream_code_reads_them(self):
        # The two expressions below are copied from cinema-ONE/auro3d-detector (MIT), commit 426600c, which ports
        # them from almirus/Orua-D3 (MIT). Licences: third_party/auro3d/NOTICE.txt. The detector writes the same
        # reading another way.
        # Upstream block-length reader: 'w' is 16 samples; only bit 2 (value 4) and bit 1-2 of certain samples carry header bits.
        def upstream_length(w):
            # First header byte pair: bit 2 of sample 0 (value 4) and bits 1-2 of sample 1 give the top 3 bits of the length code.
            a = (w[0] & 4) | ((w[1] >> 1) & 3)
            # Shift the earlier bits up by 2 (4 * a) keeping the high bits, then add the same two kinds of bit from samples 2 and 3.
            b = ((4 * a) & 0xF8) | (w[2] & 4) | ((w[3] >> 1) & 3)
            # Third step does the same with samples 4, 5 and 6; sample 6 contributes only its bit 2 as a single low bit.
            c = ((4 * b) & 0x78) | (w[4] & 4) | ((w[5] >> 1) & 2) | (1 if (w[6] & 4) else 0)
            # Sample 7 supplies one more high bit; the 32 * c puts the earlier bits in the upper part, giving the raw coded length.
            raw = ((4 * w[7]) & 0x10) | (32 * c)
            # Start the 4-bit 'setting' number at zero before reading its bits.
            setting = 0
            # The setting is read from bit 2 of samples 12 to 15, most significant bit first.
            for sample in w[12:16]:
                # Shift the number left one place and add this sample's bit 2 (the conditional gives 1 or 0).
                setting = setting << 1 | (1 if sample & 4 else 0)
            # The raw code 0x3D0 is the special case for a length of 1000; every other code means raw + 16 samples.
            length = 1000 if raw == 0x3D0 else raw + 16
            # Upstream gives no length (None) when the setting is out of range or the length is under 64; the detector must agree on those too.
            return None if setting + 13 >= 0x19 or length < 64 else length

        # Upstream checksum: splits each 32-bit word into two 16-bit halves and mixes selected bits.
        def upstream_checksum(x):
            # Low and high 16-bit halves of every word, in order.
            v = []
            # Each 32-bit word is cut into two 16-bit halves, low half first, because the upstream formula numbers the halves v[0], v[1], and so on.
            for w in x:
                # Append the low 16 bits of this word to the list of halves.
                v.append(w & 0xFFFF)
                # Append the high 16 bits (shift right 16, mask to 16 bits).
                v.append((w >> 16) & 0xFFFF)
            # Helper: bit 2 of the low byte of half i, moved into place.
            b4 = lambda i: (2 * (v[i] & 0xFF)) & 4
            # First mixing step: halve a doubled v[0] with its low 2 bits cleared, joined with the low 2 bits of v[2], giving a small running value.
            v22 = (((2 * v[0]) & 0xFFFFFFFC) | (v[2] & 3)) >> 1
            # Second step: combine bit 2 of 2*v[4], the low 2 bits of the running value moved up 3 places, and the low 2 bits of the low byte of v[6]; keep 4 bits.
            a = ((((2 * v[4]) & 4) | (8 * (v22 & 3)) | ((v[6] & 0xFF) & 3)) >> 1) & 0xF
            # Third step uses v[8] and v[10] the same way.
            b = (((2 * v[8]) & 4) | (8 * a) | (v[10] & 3)) >> 1
            # Fourth step uses the b4 helper on v[12] and the low 2 bits of v[14].
            c = (b4(12) | (8 * b) | (v[14] & 3)) >> 1
            # Fifth step uses v[16] and v[18].
            d = (b4(16) | (8 * c) | (v[18] & 3)) >> 1
            # Sixth step uses v[20] and v[22].
            e = (b4(20) | (8 * d) | (v[22] & 3)) >> 1
            # Last combining step, still before the final mask; it uses v[24] and v[26].
            f = b4(24) | (8 * e) | (v[26] & 3)
            # Final result: the running value doubled with its low 2 bits cleared, plus bit 1 of v[28] and bit 1 of v[30], limited to 16 bits.
            return (((2 * f) & 0xFFFFFFFC) | (v[28] & 2) | ((v[30] >> 1) & 1)) & 0xFFFF

        # Seeded generator so the 'random' words are the same on every run.
        source = random.Random(5)
        # Twenty thousand random trials give a lot of header shapes, so one wrong bit position would almost certainly show up.
        for _ in range(20000):
            # 16 random 24-bit samples; '| 1' sets the lowest bit, as a carrier would.
            words = [source.getrandbits(24) | 1 for _ in range(16)]
            # The detector's functions read only the low byte of each sample.
            low = bytes(word & 0xFF for word in words)
            # The detector and the upstream port must agree on the block length (including None) for these samples.
            self.assertEqual(detect.block_length(low), upstream_length(words))
            # They must also agree on the checksum value that the header claims.
            self.assertEqual(detect.claimed_checksum(low), upstream_checksum(words))

    # Scenario: random 24-bit sample bytes; the detector's block_checksum must
    # equal the slow reference auro.checksum on the same data with the 16
    # header bits cleared. A failure means the optimised checksum is wrong.
    def test_the_checksum_matches_one_worked_a_bit_at_a_time(self):
        # 3000 repeatable random bytes (1000 three-byte samples).
        data = bytearray(random.Random(2).randbytes(3000))
        # Copy with the header bit (0x02 in the low byte of each of the first 16 samples) cleared, because the reference does not expect it.
        cleared = bytearray(data)
        # Visit each of the 16 header samples.
        for sample in range(16):
            # Clear bit 1 (value 2) of the low byte of sample number 'sample'; 0xFD is every bit except bit 1. Three bytes per 24-bit sample.
            cleared[3 * sample] &= 0xFD
        # The fast checksum of the real data must equal the slow reference checksum of the header-cleared copy.
        self.assertEqual(detect.block_checksum(data), auro.checksum(cleared))


# Protects the detection rules on generated sample data: where blocks may sit,
# how many are needed (three), how they must be spaced and sized, and that a
# single flipped bit or a lowest-bits change defeats them. A failure means
# real Auro-3D is missed, or something else is mistaken for it.
class SyntheticBlockTests(unittest.TestCase):
    # Scenario: every allowed block length (and the two limits 64 and 4080)
    # carried in one channel, alone and next to quiet channels. All must be
    # found. A failure means some block length is not detected.
    def test_blocks_of_each_length_are_found_in_any_channel(self):
        # Loop over the allowed lengths from the fixtures plus the shortest (64) and longest (4080) lengths the format can code.
        for length in (*auro.LENGTHS, 64, 4080):
            # Enough samples for several blocks.
            frames = max(8192, 4 * length)
            # A dithered silent channel and a channel carrying blocks.
            quiet, carried = auro.dithered(frames, 3), auro.carrier(frames, 4, length)
            # subTest reports each length separately, so a failure names the length that was not found.
            with self.subTest(length):
                # Carrier in the first channel.
                self.assertTrue(found(carried, quiet))
                # Carrier in the last of three channels.
                self.assertTrue(found(quiet, quiet, carried))

    # Scenario: the analysed part begins 337 samples into a block. The later
    # whole blocks must still be found. A failure means detection depends on
    # starting at a block boundary (which a seek will not do).
    def test_blocks_are_found_when_the_part_starts_in_the_middle_of_one(self):
        # One channel of 8000 samples with 1000-sample blocks whose first block starts 337 samples in (the part begins mid-block); the whole blocks after that must still be found.
        self.assertTrue(found(auro.carrier(8000, 7, 1000, first=337)))

    # Scenario: noise whose three samples before each block end in a 1 bit,
    # which could be mistaken for the block's own lead-in. Three blocks, 1024
    # apart, must still be found. A failure means a sync-search shortcut loses
    # blocks that follow certain sound.
    def test_a_block_following_sound_that_ends_in_ones_is_found(self):
        # Random full-scale-ish samples.
        samples = auro.noise(5000, 8)
        # Block positions, exactly one block length (1024) apart.
        starts = (100, 1124, 2148)
        # Force the lowest bit to 1 in the three samples ahead of each block.
        for start in starts:
            # Slice assignment: set bit 0 of the three samples before this start (value | 1) so they look like a possible block lead-in.
            samples[start - 3:start] = [value | 1 for value in samples[start - 3:start]]
        # Then write the blocks themselves.
        for start in starts:
            # Write a real block (header and checksum) at each position, overwriting the low bits only where the format says so.
            auro.put_block(samples, start, 1024)
        # Three blocks of one length, spaced by whole lengths, are enough for a detection.
        self.assertTrue(found(samples))

    # Scenario: one block or two are not enough; three are. A failure means
    # the 'three blocks' rule against chance matches has changed.
    def test_one_or_two_blocks_are_not_enough(self):
        # Each pair is how many blocks are present and whether detection is expected.
        for count, expected in ((1, False), (2, False), (3, True)):
            # subTest names the block count when a case fails.
            with self.subTest(count):
                # assertIs insists on the exact True or False value, not just something truthy.
                self.assertIs(found(auro.carrier(6000, 9, count=count)), expected)

    # Scenario: the same single block repeated 20 times back to back. Identical
    # repeats are one block, so no detection. A failure means a looped or
    # constant pattern is taken for Auro-3D.
    def test_a_repeated_block_counts_once(self):
        # One block's worth of carrier samples.
        block = auro.carrier(1024, 10, count=1)
        # Twenty copies of the same block, one after another, must not count as three different blocks.
        self.assertFalse(found(block * 20))

    # Scenario: three blocks not a whole block length apart, then three blocks
    # of different lengths. Neither is Auro-3D. A failure means spacing or
    # length consistency is no longer checked.
    def test_blocks_must_be_whole_lengths_apart_and_of_one_length(self):
        # Starts 0, 1500, 3100 are not multiples of 1024 apart.
        apart = auro.noise(9000, 11)
        # Block starts of 0, 1500 and 3100 are not whole multiples of 1024 apart.
        for start in (0, 1500, 3100):
            # Write a 1024-sample block at each of those uneven positions.
            auro.put_block(apart, start, 1024)
        # The spacing rule must reject them, so nothing is found.
        self.assertFalse(found(apart))
        # Three blocks with lengths 800, 960 and 1024.
        mixed = auro.noise(9000, 12)
        # Three blocks with three different lengths: all valid on their own, but not the same length.
        for start, length in ((0, 800), (1600, 960), (3840, 1024)):
            # Write each block with its own length at its own start.
            auro.put_block(mixed, start, length)
        # The length-consistency rule must reject them, so nothing is found.
        self.assertFalse(found(mixed))

    # Scenario: blocks at 0, 5 and 12 block lengths: whole-length gaps are
    # fine (silence or other sound between blocks). A failure means detection
    # needs blocks back to back.
    def test_blocks_with_gaps_between_them_are_found(self):
        # Twenty thousand samples of noise leave room for blocks at 12 block lengths.
        samples = auro.noise(20000, 13)
        # Blocks at 0, 5 and 12 block lengths: gaps of whole block lengths between them.
        for start in (0, 5 * 1024, 12 * 1024):
            # Write a 1024-sample block at each of those places.
            auro.put_block(samples, start, 1024)
        # Gaps of whole lengths are allowed, so the three blocks are found.
        self.assertTrue(found(samples))

    # Scenario: flip one bit (bit 1, 5 or 23) of one sample inside each of the
    # three blocks. The checksum then fails and nothing is detected. A failure
    # means damaged blocks are accepted.
    def test_one_changed_bit_fails_the_checksum(self):
        # Try three different bit positions: bit 1, bit 5 and bit 23 (the top bit of a 24-bit sample).
        for bit in (1, 5, 23):
            # Three clean blocks back to back, generated with a different noise seed.
            samples = auro.carrier(3 * 1024, 14)
            # XOR toggles the chosen bit at sample 700 of each block.
            for start in range(0, 3 * 1024, 1024):
                # XOR with 1 shifted left by 'bit' flips exactly that bit in one sample of each block.
                samples[start + 700] ^= 1 << bit
            # subTest names the bit when a case fails.
            with self.subTest(bit):
                # With a flipped bit the checksum no longer matches, so no detection is expected.
                self.assertFalse(found(samples))

    # Scenario: a valid carrier is found; then the same samples with +/-1
    # dither, with a 1 percent gain cut, and with the low 8 bits cleared are
    # not. This pins that Auro-3D does not survive volume change or bit-depth
    # reduction, so such tracks are never reported as clear. A failure means
    # the detector tolerates changes that really destroy the hidden channels.
    def test_changed_lowest_bits_as_dither_or_gain_would_make_them_are_not_detected(self):
        # Eight blocks' worth of clean carrier samples.
        samples = auro.carrier(8 * 1024, 15)
        # A seeded random generator, so the dither is the same on every run.
        source = random.Random(15)
        # Unmodified: detected.
        self.assertTrue(found(samples))
        # Add -1, 0 or +1 to each sample (dither).
        self.assertFalse(found([value + source.randint(-1, 1) for value in samples]))
        # Scale by 0.99 (integer division).
        self.assertFalse(found([value * 99 // 100 for value in samples]))
        # Shift right then left: clears the low 8 bits.
        self.assertFalse(found([value >> 8 << 8 for value in samples]))


# Protects against false alarms: ordinary sound must never be reported as
# Auro-3D, because that would block lossy copies the user wants. It also pins
# the 'cannot decide' outcome (Incomplete) for too much work or no time.
class FalsePositiveTests(unittest.TestCase):
    # Scenario: four seconds of noise, and of dithered quiet sound at two
    # levels. None is Auro-3D. A failure means ordinary audio is flagged.
    def test_noise_and_dithered_sound_are_not_detected(self):
        # 4 s at 48 kHz.
        frames = 48000 * 4
        # Two cases, each a name and its channels: two noise channels, and two dithered channels at levels 1 and 40.
        for name, channels in (('noise', [auro.noise(frames, n) for n in range(2)]),
                               ('dither', [auro.dithered(frames, n, level) for n, level in enumerate((1, 40))])):
            # subTest names the kind of sound when a case fails.
            with self.subTest(name):
                # The star unpacks the channel list into separate arguments for found().
                self.assertFalse(found(*channels))

    # Scenario: 400 valid-looking block headers in a row, each with a bit
    # flipped later in the block so its checksum is wrong. Headers alone must
    # not count. A failure means the checksum check is skipped.
    def test_many_block_headers_without_a_checksum_are_not_detected(self):
        # 400 blocks of 1024 samples, enough for many header candidates.
        samples = auro.noise(400 * 1024, 16)
        # Step through the samples one block length at a time.
        for start in range(0, len(samples), 1024):
            # Write a block header at this position.
            auro.put_block(samples, start, 1024)
            # Corrupt sample 500 of the block (bit value 8), breaking its checksum.
            samples[start + 500] ^= 8
        # None of the damaged blocks may count, so the answer is no.
        self.assertFalse(found(samples))

    # Scenario: samples that are all 0, -1, 1 or 7. Constant data is not a
    # carrier. A failure means silence-like data is flagged.
    def test_constant_samples_are_not_detected(self):
        # Four constant values: silence, minus one, one and seven.
        for value in (0, -1, 1, 7):
            # subTest names the value when a case fails.
            with self.subTest(value):
                # A list repeated 20000 times gives constant samples; they must not be detected.
                self.assertFalse(found([value] * 20000))

    # Scenario: 40 header candidates with broken checksums while the allowed
    # checksum work per channel is cut to 10. The detector must raise
    # Incomplete (cannot decide) rather than guess. A failure means a work
    # limit gives a false 'clear' or an endless scan.
    def test_too_many_candidates_leave_the_track_unchecked(self):
        # Forty blocks' worth of noise, each of which will carry a header.
        samples = auro.noise(40 * 1024, 17)
        # Walk through one block length at a time.
        for start in range(0, len(samples), 1024):
            # Write a header at this block start.
            auro.put_block(samples, start, 1024)
            # Break the checksum of each block by flipping bit 3 of one sample.
            samples[start + 500] ^= 8
        # Lower the limit for this test only.
        with patch.object(detect, 'CHECKSUMS_PER_CHANNEL', 10), self.assertRaises(detect.Incomplete):
            # Calling found() must raise Incomplete, so the answer is 'cannot decide' and not a guess.
            found(samples)

    # Scenario: a deadline one second in the past. The scan must raise
    # Incomplete at once. A failure means a time limit is not honoured.
    def test_a_passed_deadline_leaves_the_track_unchecked(self):
        # The deadline is already one second in the past (monotonic clock), so the scan must give up at once.
        with self.assertRaises(detect.Incomplete):
            # A short noise channel is enough, because the deadline is checked before any real work.
            found(auro.noise(4000, 18), deadline=time.monotonic() - 1)


# Protects which stretches of a track are examined and which tracks can carry
# Auro-3D at all. A failure means blocks could be missed because the wrong
# stretches are read, or time is wasted on lossy tracks.
class PartTests(unittest.TestCase):
    # Scenario: part_starts gives the start times (in seconds) of the stretches
    # to read: every 5 s for short tracks, and for a two-hour track only the
    # beginning plus a few spread-out points. A failure means which parts of a
    # track are examined has changed.
    def test_a_short_track_is_read_whole_and_a_long_one_in_parts(self):
        # A 12.5 second track gives starts every 5 seconds: 0, 5 and 10.
        self.assertEqual(detect.part_starts(12.5), [0, 5, 10])
        # A 30 second track gives six starts, still every 5 seconds.
        self.assertEqual(detect.part_starts(30), [0, 5, 10, 15, 20, 25])
        # A two-hour track gives only the start and a few spread-out points, to keep the check quick.
        self.assertEqual(detect.part_starts(7200), [0, 20, 1800, 3600, 5400])
        # A 40 second track is longer than the every-5-seconds rule, so spacing grows to 10 seconds.
        self.assertEqual(detect.part_starts(40), [0, 10, 20, 30])
        # A track of unknown length (0) gets the start and the 20 second point.
        self.assertEqual(detect.part_starts(0), [0, 20])

    # Scenario: may_carry_auro over many codecs and bit depths. Only lossless
    # sound of 24 bits or more (FLAC, PCM, TrueHD, DTS-HD MA, disc PCM) may
    # carry the hidden channels; lossy codecs and 16/20-bit audio cannot.
    # A failure means lossless tracks are skipped (Auro missed) or lossy ones
    # are examined for nothing.
    def test_how_deep_a_track_must_be(self):
        # Build a minimal audio stream dict for one codec.
        def track(codec, **extra):
            # Build the stream description FFprobe would give, with the codec and any extra fields.
            return {'codec_type': 'audio', 'codec_name': codec, 'index': 0, **extra}

        # Each pair is (stream, whether it may carry Auro-3D).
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
            # subTest shows the stream that was tested when a case fails.
            with self.subTest(value):
                # may_carry_auro must give exactly the expected True or False.
                self.assertIs(worker.may_carry_auro(value), expected)


# Protects detection on real FFmpeg-encoded files: blocks must survive each
# lossless format (FLAC, ALAC, PCM, TrueHD) and be lost in lossy or 16-bit
# ones; silence, damaged files and expired time limits are reported as 'not
# checked', never as clear. A failure means detection works on samples but
# not through real files. Needs ffmpeg.
@unittest.skipUnless(media.FFMPEG, 'FFmpeg is needed')
class DecodedTrackTests(unittest.TestCase):
    """Blocks survive each lossless format and are lost in a lossy one."""

    # Make two raw 6-channel files once: one with Auro blocks in channel 0, one with plain noise there.
    @classmethod
    def setUpClass(cls):
        # TemporaryDirectory object that owns the scratch folder.
        folder = tempfile.TemporaryDirectory()
        # addClassCleanup removes the folder after the last test of the class, even if a test fails.
        cls.addClassCleanup(folder.cleanup)
        # Keep the folder as a Path for building file names.
        cls.folder = Path(folder.name)
        # 8 s at 48 kHz.
        frames = 48000 * 8
        # Five quiet dithered channels (5.1 needs six in total).
        quiet = [auro.dithered(frames, n, 30) for n in range(5)]
        # Channel 0 carries 1000-sample blocks.
        cls.carried = cls.folder / 'carried.raw'
        # s32 interleaves the channels as 32-bit samples; channel 0 carries 1000-sample blocks, followed by the quiet channels.
        cls.carried.write_bytes(auro.s32([auro.carrier(frames, 20, 1000), *quiet]))
        # Same layout, but channel 0 is loud noise (no blocks).
        cls.plain = cls.folder / 'plain.raw'
        # Plain version: channel 0 is loud noise (amplitude 1 << 20) with no blocks.
        cls.plain.write_bytes(auro.s32([auro.noise(frames, 21, 1 << 20), *quiet]))

    # Helper: encode a raw s32 5.1 file into a real container; the extension picks it, 'sound' gives the codec options. Returns the path.
    def make(self, name, raw, *sound):
        # Build the output path inside the scratch folder.
        path = self.folder / name
        # Run FFmpeg on raw 32-bit little-endian 5.1 sound at 48000 Hz; -nostdin stops it reading the terminal and -y overwrites a previous file.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 's32le', '-ar', 48000, '-channel_layout',
                  '5.1', '-i', raw, *sound, path)
        # Return the new file's path to the test.
        return path

    # Helper: run the real track check on audio stream 0 of a file, with the duration from ffprobe. Returns (state, reason).
    def check(self, path, **options):
        # Probe the file with the worker to get its format section, which holds the duration.
        movie = worker.probe(path)
        # Run the real track check on stream 0 with the duration as a number (0 when unknown).
        return detect.check_track(media.FFMPEG, path, 0, float(movie['format'].get('duration') or 0), **options)

    # Scenario: blocks encoded as FLAC (MKV), ALAC (M4A), 24-bit PCM (MOV and
    # MKV) and TrueHD (MKV) are detected, such a track may carry Auro, and the
    # plain-noise twin is NOT_FOUND. A failure means a lossless format
    # corrupts the blocks or the detector cannot read it.
    def test_detects_blocks_in_each_lossless_format(self):
        # File name -> encoder arguments.
        cases = {'flac.mkv': ('-c:a', 'flac'), 'alac.m4a': ('-c:a', 'alac'), 'pcm.mov': ('-c:a', 'pcm_s24le'),
                 'pcm.mkv': ('-c:a', 'pcm_s24le'), 'truehd.mkv': ('-c:a', 'truehd', '-strict', '-2')}
        # Go through each lossless format case.
        for name, sound in cases.items():
            # subTest names the file when a case fails.
            with self.subTest(name):
                # Encode the file that carries Auro blocks in this format.
                path = self.make(name, self.carried, *sound)
                # The blocks must be detected, with no reason text (None).
                self.assertEqual(self.check(path), (detect.DETECTED, None))
                # A track like this must count as one that may carry Auro-3D.
                self.assertTrue(worker.may_carry_auro(worker.probe(path)['streams'][0]))
                # Encode the noise-only twin in the same format.
                plain = self.make('plain-' + name, self.plain, *sound)
                # The twin must be 'not found': checked, no Auro-3D.
                self.assertEqual(self.check(plain), (detect.NOT_FOUND, None))

    # Scenario: a 100 s mono file with blocks only at 50-55 s. The detector
    # must read later parts, not just the start. A failure means Auro-3D that
    # begins late in a film is missed.
    def test_later_parts_are_read_when_the_start_has_no_blocks(self):
        # One hundred seconds at 48 kHz.
        frames = 48000 * 100
        # Mostly very quiet dither as the background sound.
        samples = auro.dithered(frames, 22, 3)
        # Fill 5 s from second 50 with blocks, one per 1024 samples.
        for start in range(48000 * 50, 48000 * 55, 1024):
            # Write one block per 1024 samples across seconds 50 to 55.
            auro.put_block(samples, start, 1024)
        # The WAV file that FFmpeg will write from the raw samples.
        path = self.folder / 'later.wav'
        # FFmpeg turns the raw one-channel file into 24-bit PCM in a WAV file.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 's32le', '-ar', 48000, '-ac', 1, '-i',
                  self.raw('later.raw', [samples]), '-c:a', 'pcm_s24le', path)
        # Blocks only in the middle must still be detected, which proves later parts of the track are read.
        self.assertEqual(self.check(path), (detect.DETECTED, None))

    # Helper: write channels as a raw s32 file and return its path.
    def raw(self, name, channels):
        # Build the path for the raw file.
        path = self.folder / name
        # Write the channels as 32-bit samples, then return the path on the next line.
        path.write_bytes(auro.s32(channels))
        # Return the path so FFmpeg can read it.
        return path

    # Scenario: the blocks encoded as 16-bit FLAC give NOT_FOUND (destroyed);
    # as AC-3 they give NOT_CHECKED with the reason 'decoded as lossy sound'
    # (the detector refuses to call lossy sound clear). Neither may carry Auro
    # as far as the worker is concerned. A failure means lossy output could
    # be reported as clean.
    def test_conversion_to_16_bits_or_a_lossy_format_loses_the_blocks(self):
        # The app examines neither. The detector itself refuses to call lossy sound clear.
        for name, sound, expected in (
                ('short.mkv', ('-c:a', 'flac', '-sample_fmt', 's16'), (detect.NOT_FOUND, None)),
                ('lossy.mkv', ('-c:a', 'ac3', '-b:a', '640k'), (detect.NOT_CHECKED, 'it was decoded as lossy sound'))):
            # subTest names the file when a case fails.
            with self.subTest(name):
                # Encode the carried sound in this format.
                path = self.make(name, self.carried, *sound)
                # The result must match: blocks lost for 16-bit, 'decoded as lossy' for AC-3.
                self.assertEqual(self.check(path), expected)
                # Neither output may count as a track that could still hold Auro-3D.
                self.assertFalse(worker.may_carry_auro(worker.probe(path)['streams'][0]))

    # Scenario: a silent file, a file of garbage bytes and a call whose
    # deadline has passed. All are NOT_CHECKED, never 'not found'. A failure
    # means unreadable input is treated as proof of no Auro-3D.
    def test_silence_a_damaged_file_and_no_time_are_not_checked(self):
        # Three seconds of digital silence as 32-bit FLAC.
        silent = self.folder / 'silent.mkv'
        # Create a three second silent 32-bit FLAC file with FFmpeg's generator source.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
                  'anullsrc=r=48000:cl=stereo:d=3', '-c:a', 'flac', '-sample_fmt', 's32', silent)
        # Digital silence has nothing to analyse, so the state must be NOT_CHECKED.
        self.assertEqual(self.check(silent)[0], detect.NOT_CHECKED)
        # A file that is not media at all.
        damaged = self.folder / 'damaged.mkv'
        # Write 1600 bytes of text that is not media at all.
        damaged.write_bytes(b'not a media file' * 100)
        # check_track must answer NOT_CHECKED for a file FFmpeg cannot read.
        self.assertEqual(detect.check_track(media.FFMPEG, damaged, 0, 10)[0], detect.NOT_CHECKED)
        # A valid file but the deadline is already past.
        self.assertEqual(self.check(self.make('late.mkv', self.plain, '-c:a', 'flac'),
                                    deadline=time.monotonic() - 1), (detect.NOT_CHECKED, 'the time limit was reached'))

    # Scenario (#161): Blu-ray style 24-bit PCM in an M2TS file. It must be
    # probed as pcm_bluray, count as a lossless source, may carry Auro, get the
    # format name 'PCM 24-bit' and be DETECTED. A failure means disc PCM
    # sound is not protected.
    def test_24_bit_blu_ray_pcm_in_an_m2ts_is_listed_protected_and_detected(self):
        # #161: pcm_bluray is a lossless source of 24-bit sound that may hold blocks.
        path = self.folder / 'disc.m2ts'
        # Encode the carried 5.1 sound as Blu-ray style 24-bit PCM inside an M2TS (MPEG transport stream) file.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 's32le', '-ar', 48000, '-channel_layout', '5.1',
                  '-i', self.carried, '-c:a', 'pcm_bluray', '-f', 'mpegts', '-mpegts_m2ts_mode', '1', path)
        # Probe the new file and take its first stream.
        track = worker.probe(path)['streams'][0]
        # FFprobe must name the codec pcm_bluray.
        self.assertEqual(track['codec_name'], 'pcm_bluray')
        # The worker must treat it as a lossless source.
        self.assertTrue(worker.is_lossless_source(track))
        # It may carry Auro-3D; the stream is the failure message.
        self.assertTrue(worker.may_carry_auro(track), track)
        # The format name shown to the user is 'PCM 24-bit'.
        self.assertEqual(worker.auro_candidate_format(track), 'PCM 24-bit')
        # The blocks must come through and be detected.
        self.assertEqual(self.check(path), (detect.DETECTED, None))

    # Scenario (#210): a fake ffprobe that sleeps for 30 s; with the list
    # limit lowered to 1 s the worker must raise RuntimeError saying so, well
    # under 10 s. A failure means a stuck file hangs the app's Auro check.
    def test_a_file_that_will_not_list_in_time_ends_with_an_error(self):
        # #210: a stand-in FFprobe that never finishes. The app shows "not checked" when the worker ends with an error.
        slow = self.folder / 'slow-ffprobe'
        # Script that replaces itself with a 30 s sleep (exec leaves no extra process to clean up).
        slow.write_text('#!/bin/sh\nexec /bin/sleep 30\n')
        # Make it executable (rwxr-xr-x).
        slow.chmod(0o755)
        # Note the start time, so the test can prove the stuck tool was ended early.
        started = time.monotonic()
        # Lower the allowed listing time to one second and point the worker's tool lookup at the fake script.
        with patch.object(worker, 'AURO_LIST_SECONDS', 1), patch.object(worker, 'tool', return_value=str(slow)):
            # The worker must raise a RuntimeError whose message says the file could not be listed within 1 seconds.
            with self.assertRaisesRegex(RuntimeError, 'could not be listed within 1 seconds'):
                # Ask for the Auro track list of a file name that does not exist; the fake tool ignores it anyway.
                worker.auro_detection_list(self.folder / 'whatever.mkv')
        # The whole thing must finish well before the fake tool's 30 seconds, so the time limit really ended it.
        self.assertLess(time.monotonic() - started, 10)

    # Scenario (#218 item 11): the same stuck-ffprobe setup, run through the
    # real command-line entry point for --auro-tracks, --inspect and
    # --queue-inspect. Each must end with the RuntimeError within 10 s. A
    # failure means one of those commands can hang.
    def test_the_track_list_and_the_inspection_also_end_when_a_file_will_not_list_in_time(self):  # #218 item 11
        # A second fake script, kept apart from the first test's.
        slow = self.folder / 'slow-ffprobe-2'
        # The script replaces itself with a 30 second sleep.
        slow.write_text('#!/bin/sh\nexec /bin/sleep 30\n')
        # Make the script executable.
        slow.chmod(0o755)
        # Each command the app may send.
        for option in ('--auro-tracks', '--inspect', '--queue-inspect'):
            # Record the start time for this command.
            started = time.monotonic()
            # Patch the time limit, the tool lookup and the program arguments together; sys.argv is what dispatch() reads.
            with self.subTest(option=option), patch.object(worker, 'AURO_LIST_SECONDS', 1), \
                    patch.object(worker, 'tool', return_value=str(slow)), \
                    patch.object(sys, 'argv', ['remux_helper.py', option, str(self.folder / 'whatever.mkv')]):
                # Every command must raise the same RuntimeError.
                with self.assertRaisesRegex(RuntimeError, 'could not be listed within 1 seconds'):
                    # dispatch() reads sys.argv and runs the matching command, as the app would.
                    worker.dispatch()
            # The command must have ended within 10 seconds.
            self.assertLess(time.monotonic() - started, 10)

    # Scenario (#216): ALAC in M4A with a chapter track; then the same file
    # with its chapter reference changed to track 99 (which does not exist).
    # Detection and non-detection must be unchanged by the broken link. A
    # failure means a harmless FFmpeg chapter warning makes the track
    # unchecked.
    def test_lossless_sound_in_an_mp4_with_chapters_is_checked_and_a_dangling_chapter_link_does_not_spoil_it(self):
        # One chapter, written in FFmpeg's metadata text format.
        chapters = self.folder / 'chapters.txt'
        # Write a one-chapter file in FFmpeg's metadata text format, from 0 to 4000 milliseconds.
        chapters.write_text(';FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=4000\ntitle=One\n')
        # Test two files: one with blocks (detected) and one with noise only (not found).
        for name, raw, expected in (('carried', self.carried, detect.DETECTED), ('plain', self.plain, detect.NOT_FOUND)):
            # Output M4A path for this case.
            path = self.folder / f'{name}-chapters.m4a'
            # FFmpeg encodes 5.1 s32 sound as ALAC, taking metadata and chapters from the second input.
            media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 's32le', '-ar', 48000, '-channel_layout', '5.1',
                      '-i', raw, '-i', chapters, '-map_metadata', '1', '-map_chapters', '1', '-c:a', 'alac', path)
            # The verdict must be the expected one, with no reason text; the name appears in a failure message.
            self.assertEqual(self.check(path), (expected, None), name)
            # The same file with its chapter link pointing at a track that is not there.
            data = bytearray(path.read_bytes())
            # 'chap' is the QuickTime track-reference type for chapters; the 4 bytes after it are the referenced track id.
            at = data.find(b'chap')
            # If this FFmpeg writes no 'chap' reference there is nothing to point at a missing track, so say so by skipping
            # (with the reason) rather than passing without having checked anything.
            if at <= 0:
                self.skipTest('this FFmpeg wrote no chapter reference (chap) into the M4A, so the dangling-link half cannot run')
            # Overwrite the 4 bytes after 'chap' with track number 99, written big-endian.
            data[at + 4:at + 8] = (99).to_bytes(4, 'big')
            # Path for the broken copy.
            broken = self.folder / f'{name}-dangling.m4a'
            # Write the changed bytes out as a new file.
            broken.write_bytes(bytes(data))
            # The verdict must not change because of the dangling chapter link.
            self.assertEqual(self.check(broken), (expected, None), name + ' with a dangling link')

    # Scenario: run remux_helper.py --auro-detect on a file with blocks, as the
    # app does. It must print JSON [{index 0, state detected}] and leave the
    # folder unchanged (read-only). A failure means the app-facing command
    # changed shape or writes files.
    def test_the_app_can_ask_what_a_file_holds(self):
        # Make a FLAC MKV with Auro blocks.
        path = self.make('asked.mkv', self.carried, '-c:a', 'flac')
        # Folder listing before, to prove nothing is created.
        before = sorted(self.folder.iterdir())
        # -B stops Python writing .pyc files into the source folder.
        result = subprocess.run((sys.executable, '-B', str(SOURCE / 'engine' / 'remux_helper.py'), '--auro-detect', str(path)),
                                capture_output=True, text=True, check=True)
        # The program printed JSON on standard output; parse it and compare with the one expected track entry.
        self.assertEqual(json.loads(result.stdout), [{'index': 0, 'state': 'detected'}])
        # The folder listing must be unchanged, which proves the command only reads and writes nothing.
        self.assertEqual(sorted(self.folder.iterdir()), before)


# Build one fake line of FFmpeg's ashowinfo log (one decoded audio frame) for
# sample format 'fmt', for feeding the log reader. Returns a str.
def frame(fmt, samples=512):
    # The first half of the line is the fixed log text, with the sample format and the 512 samples of the frame filled in.
    return (f'[Parsed_ashowinfo_0 @ 0x1] [info] n:0 pts:0 pts_time:0 fmt:{fmt} channels:6 chlayout:5.1 rate:48000 '
            f'nb_samples:{samples} checksum:0\n')


# Protects the reading of FFmpeg's decode log (detect._decode_problem): real
# errors make a part 'unchecked', harmless messages do not, and decoded lossy
# frames (float format) are not accepted as lossless. Uses invented log lines.
# A failure means damaged or lossy decodes could be called clear, or good
# files wrongly called damaged.
class DecodeLogTests(unittest.TestCase):
    """Reading FFmpeg's log. DTS-HD MA cannot be made here, so its fallback is shown with invented log lines."""

    # Scenario: four typical error lines (TrueHD parity, decoder submit error,
    # premature end, fatal) each follow a good frame. The result must mention
    # 'errors'. A failure means decode errors are ignored.
    def test_an_error_leaves_the_part_unchecked_whatever_was_decoded(self):
        # Four typical error lines, each tried alone after a good frame.
        for line in ('[truehd @ 0x1] [error] Substream 1 parity check failed.\n',
                     '[aist#0:1/alac @ 0x1] [dec:alac @ 0x2] [error] Error submitting packet to decoder: x\n',
                     '[in#0/matroska,webm @ 0x1] [error] File ended prematurely\n', '[fatal] stopped\n'):
            # subTest names the line when a case fails.
            with self.subTest(line):
                # The problem text must contain the word 'errors'.
                self.assertIn('errors', detect._decode_problem([frame('s32'), line]))

    # Scenario: FFmpeg's 'keyframes not correctly marked' message, which it
    # prints for healthy TrueHD, must be ignored (None = no problem). A
    # failure means good TrueHD files are reported as damaged.
    def test_the_message_ffmpeg_gives_of_healthy_truehd_is_ignored(self):
        # The message FFmpeg prints for healthy TrueHD.
        line = '[in#0/matroska,webm @ 0x1] [error] File is broken, keyframes not correctly marked!\n'
        # It must give no problem (None), even though it says [error].
        self.assertIsNone(detect._decode_problem([line, frame('s32')]))

    # Scenario (#216): the 'QT chapter track not found' message is ignored,
    # but another error line ('Invalid data') still gives the pinned problem
    # text. A failure means the chapter exemption is too wide or missing.
    def test_a_dangling_chapter_reference_is_ignored(self):
        # #216: FFmpeg's message about an MP4 chapter track that is not there says nothing about the sound.
        log = [frame('s32'), '[in#0 @ 0x1] [error] Referenced QT chapter track not found']
        # A good frame, then FFmpeg's message about a missing QuickTime chapter track.
        self.assertIsNone(detect._decode_problem(log))
        # The chapter message alone is ignored, so no problem.
        self.assertEqual(detect._decode_problem([frame('s32'), '[x @ 0x1] [error] Invalid data']),
                         'FFmpeg reported errors while decoding it')

    # Scenario: integer sample formats (s16, s32, planar or not) are fine;
    # the lossy core's float format (fltp) throughout, part way, or for more
    # than a moment at the start is 'lossy'; a few float frames while the
    # decoder settles after a seek are tolerated. A failure means DTS-HD MA
    # falling back to its lossy core goes unnoticed.
    def test_lossy_sound_in_place_of_lossless_is_not_accepted(self):
        # Integer formats are fine.
        for fmt in ('s16', 's16p', 's32', 's32p'):
            # No problem must be reported for any of these formats.
            self.assertIsNone(detect._decode_problem([frame(fmt)]))
        # The lossy core throughout, the core part way through, and more than a moment of it at the start.
        for log in ([frame('fltp')] * 3, [frame('s32p'), frame('fltp'), frame('s32p')],
                    [frame('fltp')] * 60 + [frame('s32p')]):
            # 'lossy' must appear in the problem text.
            self.assertIn('lossy', detect._decode_problem(log))
        # A decoder getting into step after a seek.
        self.assertIsNone(detect._decode_problem([frame('fltp')] * 3 + [frame('s32p')]))


# Protects the handling of awkward real files: healthy ones of odd lengths are
# checked and found clear; ones starting late, ending early, tiny or trimmed
# are still checked; damaged, holed or truncated ones are NOT_CHECKED; sound
# lost silently is noticed; DTS's lossy core is refused; blocks found before
# damage still count. A failure means files get a wrong verdict. Needs ffmpeg.
@unittest.skipUnless(media.FFMPEG, 'FFmpeg is needed')
class DamagedAndShortTrackTests(unittest.TestCase):
    """A track that cannot be read properly is not checked, and a healthy one is not reported as damaged."""

    # Encoder arguments for each lossless kind used by make().
    LOSSLESS = {'truehd': ('-c:a', 'truehd', '-strict', '-2'), 'flac': ('-c:a', 'flac', '-sample_fmt', 's32'),
                'alac': ('-c:a', 'alac', '-sample_fmt', 's32p'), 'pcm': ('-c:a', 'pcm_s24le')}

    # One scratch folder for the class.
    @classmethod
    def setUpClass(cls):
        # TemporaryDirectory object for the scratch folder.
        folder = tempfile.TemporaryDirectory()
        # Remove it after the last test of the class.
        cls.addClassCleanup(folder.cleanup)
        # Keep the folder as a Path.
        cls.folder = Path(folder.name)

    # Helper: build a test movie.
    def make(self, name, kind, seconds=72, sound=None, late=None):
        """A file whose picture lasts the whole time and whose sound lasts as long as asked."""
        # Build the output path inside the scratch folder.
        path = self.folder / name
        # FFmpeg makes a small test movie: a colour picture of the given length and noise sound in 5.1 for the asked duration.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
                  f'color=s=64x36:r=25:d={seconds}', *(('-itsoffset', late) if late else ()), '-f', 'lavfi', '-i',
                  f'anoisesrc=r=48000:d={sound or seconds}:a=0.1,aformat=cl=5.1', '-map', '0', '-map', '1',
                  '-c:v', 'mpeg4', *self.LOSSLESS[kind], path)
        # Return the new file's path.
        return path

    # Helper: run the real check on stream 'index' (default 1, the audio after the picture). Returns (state, reason).
    def check(self, path, index=1):
        # Probe the file to get its format information.
        movie = worker.probe(path)
        # Run the real check on the chosen stream with the file's duration.
        return detect.check_track(media.FFMPEG, path, index, float(movie['format'].get('duration') or 0))

    # Scenario: seven healthy 72.34 s files in TrueHD, FLAC, ALAC and PCM in
    # MKV, MP4 and MOV. Each is NOT_FOUND (checked, no Auro). A failure means
    # a healthy file is called damaged, so its protection could not be worked out.
    def test_healthy_files_are_checked(self):
        # Each case is a file name and the lossless kind to encode.
        for name, kind in (('a.mkv', 'truehd'), ('b.mkv', 'flac'), ('c.mp4', 'alac'), ('d.mov', 'alac'),
                           ('e.mkv', 'pcm'), ('f.mov', 'pcm'), ('g.mp4', 'flac')):
            # subTest names the file when a case fails.
            with self.subTest(name):
                # A healthy file must be checked and found clear (NOT_FOUND), never called damaged.
                self.assertEqual(self.check(self.make(name, kind, 72.34)), (detect.NOT_FOUND, None))

    # Scenario: sound that ends at 22.2 s of a 72 s picture, starts 7.3 s
    # late, or lasts 0.8 s. All must be checked (NOT_FOUND), not rejected as
    # 'less sound than expected'. A failure means ordinary short tracks go
    # unchecked.
    def test_tracks_that_start_late_or_end_early_are_checked(self):
        # Each case is a name, a kind and the extra options: shorter sound, or sound that starts late.
        for name, kind, extra in (('early.mkv', 'flac', {'sound': 22.2}), ('early.mp4', 'alac', {'sound': 22.2}),
                                  ('early-t.mkv', 'truehd', {'sound': 22.2}),
                                  ('late.mkv', 'flac', {'sound': 30.7, 'late': 7.3}),
                                  ('late.mov', 'alac', {'sound': 30.7, 'late': 7.3}),
                                  ('tiny.mkv', 'flac', {'sound': 0.8})):
            # subTest names the file when a case fails.
            with self.subTest(name):
                # Short or late sound must still be checked and give NOT_FOUND.
                self.assertEqual(self.check(self.make(name, kind, **extra)), (detect.NOT_FOUND, None))

    # Scenario: copy 33.3 s out of the middle (from 7.77 s) of three files
    # without re-encoding; the trimmed file must still be checked. A failure
    # means cut files get an unchecked verdict.
    def test_a_trimmed_copy_is_checked(self):
        # Three formats to trim.
        for name, kind in (('whole.mkv', 'truehd'), ('whole.mp4', 'alac'), ('whole-f.mkv', 'flac')):
            # Make the full-length source movie.
            source = self.make(name, kind)
            # Name for the trimmed copy, beside the source.
            cut = source.with_name('cut-' + name)
            # FFmpeg starts at 7.77 seconds and keeps 33.3 seconds of every stream.
            media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-ss', 7.77, '-i', source, '-t', 33.3, '-map', 0,
                      '-c', 'copy', cut)
            # subTest names the file when a case fails.
            with self.subTest(name):
                # The trimmed file must still give NOT_FOUND, meaning it was checked.
                self.assertEqual(self.check(cut), (detect.NOT_FOUND, None))

    # Helper: copy 'source' into a new file after applying 'change' to its bytes (the function may edit in place or return new data).
    def damaged(self, source, name, change):
        # Read the whole source file as bytes in a bytearray, so the change function can edit it in place.
        data = bytearray(source.read_bytes())
        # 'or data' keeps the edited bytearray when 'change' edits in place and returns None.
        data = change(data) or data
        # Path for the damaged copy.
        path = self.folder / name
        # Write the changed bytes out.
        path.write_bytes(data)
        # Return the new path.
        return path

    # Scenario: for four formats, three kinds of damage: random corruption
    # every 4 KB ('often'), a 200 KB hole in the middle ('hole') and the file
    # cut at 55 percent ('cut'). Every damaged file is NOT_CHECKED. A failure
    # means damage hides blocks and the file is wrongly declared clear.
    def test_damaged_and_cut_off_files_are_not_checked(self):
        # Overwrite 32 bytes with noise every 4096 bytes, leaving the first and last 64 KB alone.
        def often(data):
            # Seeded random bytes, the same on every run.
            noise = random.Random(1)
            # Every 4096 bytes between the first and last 64 KB.
            for place in range(65536, len(data) - 65536, 4096):
                # Replace 32 bytes at that place with noise (slice assignment).
                data[place:place + 32] = noise.randbytes(32)

        # Zero out 200000 bytes from the middle.
        def hole(data):
            # The middle byte position of the file.
            middle = len(data) // 2
            # Replace 200000 bytes from the middle with zeros.
            data[middle:middle + 200000] = bytes(200000)

        # Keep only the first 55 percent of the bytes.
        def cut(data):
            # Return only the first 55 percent of the bytes (integer maths).
            return data[:len(data) * 55 // 100]

        # Four formats to damage.
        for name, kind in (('h.mkv', 'truehd'), ('i.mkv', 'flac'), ('j.mp4', 'alac'), ('k.mkv', 'pcm')):
            # Make the healthy source file.
            source = self.make(name, kind)
            # Three damage functions, each with a label.
            for label, change in (('often', often), ('hole', hole), ('cut', cut)):
                # subTest names the format and damage when a case fails.
                with self.subTest(name=name, damage=label):
                    # A cut MP4 may have lost its index, so the length is given here and not read from the file.
                    damaged = self.damaged(source, f'{label}-{name}', change)
                    # Run the check directly with the true length (72 seconds) because a cut file may not report one.
                    state, reason = detect.check_track(media.FFMPEG, damaged, 1, 72)
                    # Damaged input must be NOT_CHECKED; the reason text is shown on failure.
                    self.assertEqual(state, detect.NOT_CHECKED, reason)

    # Scenario: the decoder is wrapped so it silently returns half the samples,
    # then none. Both must give NOT_CHECKED (the first with the pinned reason).
    # A failure means missing sound with no FFmpeg error is accepted.
    def test_sound_missing_without_a_message_is_noticed(self):
        # FFmpeg reports nothing here: the part is made short after the decode, as a silent failure would.
        path = self.make('l.mkv', 'flac')
        # Keep the real function so the wrapper can call it.
        real = detect.read_part

        # Wrapper: real result with the sample data cut to half.
        def shortened(*arguments):
            # Run the real decoder step.
            samples, channels, rate, problem = real(*arguments)
            # Return half of the samples with the other results unchanged, as if the decoder silently lost sound.
            return samples[:len(samples) // 2], channels, rate, problem

        # Patch read_part for the length of the with block, so check_track uses the shortened reader.
        with patch.object(detect, 'read_part', shortened):
            # The reader is shortened, so the verdict must be NOT_CHECKED with the pinned reason.
            self.assertEqual(self.check(path),
                             (detect.NOT_CHECKED, 'less sound was decoded than the file holds there'))
        # Wrapper two: no samples at all (empty bytes, 6 channels, 48000 Hz, no problem reported).
        with patch.object(detect, 'read_part', lambda *a: (b'', 6, 48000, None)):
            # A second patch with no samples at all; only the state is checked.
            self.assertEqual(self.check(path)[0], detect.NOT_CHECKED)

    # Scenario: an 8 s DTS (lossy core only) file. The check must be
    # NOT_CHECKED with 'decoded as lossy sound'. A failure means plain DTS is
    # treated as lossless sound.
    def test_the_lossy_core_of_dts_is_not_lossless_sound(self):
        # Path for the DTS file.
        path = self.folder / 'core.dts'
        # FFmpeg writes an 8 second 5.1 noise file as DTS (dca encoder), which has only the lossy core.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
                  'anoisesrc=r=48000:d=8:a=0.1,aformat=cl=5.1', '-c:a', 'dca', '-strict', '-2', path)
        # Index 0 is the only stream; the verdict must be NOT_CHECKED with 'it was decoded as lossy sound'.
        self.assertEqual(self.check(path, 0), (detect.NOT_CHECKED, 'it was decoded as lossy sound'))

    # Scenario: a FLAC file with blocks, cut to 60 percent. The blocks in the
    # surviving part are still DETECTED. A failure means a truncated download
    # of an Auro-3D file loses its protection.
    def test_blocks_found_in_a_damaged_file_still_count(self):
        # Path of the raw file.
        raw = self.folder / 'carried.raw'
        # Twenty seconds: channel 0 carries blocks, channel 1 is dither.
        raw.write_bytes(auro.s32([auro.carrier(48000 * 20, 40), auro.dithered(48000 * 20, 41, 20)]))
        # Path of the MKV file.
        source = self.folder / 'carried.mkv'
        # FFmpeg encodes the stereo raw file as FLAC.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 's32le', '-ar', 48000, '-ac', 2, '-i', raw,
                  '-c:a', 'flac', source)
        # Cut the file to 60 percent of its bytes with a lambda that returns the shorter data.
        path = self.damaged(source, 'carried-cut.mkv', lambda data: data[:len(data) * 6 // 10])
        # The blocks in the surviving part must still be found.
        self.assertEqual(self.check(path, 0), (detect.DETECTED, None))


# Protects process hygiene: the media tool must be ended when its time limit
# passes or the job is stopped, leaving no stray process. A shell script that
# only waits stands in for ffmpeg. A failure means stuck or leaked processes.
class StopTests(unittest.TestCase):
    """The media tool is ended when its time runs out or the job is stopped. A script that only waits stands in."""

    # Create the stand-in tool: it writes its process id to tool.pid, then replaces itself with a 60 s sleep.
    def setUp(self):
        # TemporaryDirectory object for the scratch folder.
        folder = tempfile.TemporaryDirectory()
        # Remove it when the test ends.
        self.addCleanup(folder.cleanup)
        # Keep the folder as a Path.
        self.folder = Path(folder.name)
        # The file in which the stand-in tool records its process id.
        self.note = self.folder / 'tool.pid'
        # Path of the stand-in tool script.
        self.tool = self.folder / 'waiting-tool'
        # Script text: write the shell's process id, then become a 60 second sleep; exec keeps the same process id.
        self.tool.write_text(f'#!/bin/sh\necho $$ > "{self.note}"\nexec /bin/sleep 60\n')
        # Make the script executable.
        self.tool.chmod(0o755)

    # Helper: True when the stand-in tool's process no longer exists (signal 0 only tests for existence).
    def gone(self):
        # Read the process id the script saved.
        pid = int(self.note.read_text())
        try:
            # Signal 0 sends nothing, but fails if the process does not exist.
            os.kill(pid, 0)
        # No such process: it has ended.
        except ProcessLookupError:
            # Report that it has gone.
            return True
        # Still alive.
        return False

    # Scenario: read_part with a deadline one second ahead on a tool that
    # waits 60 s. It must raise Incomplete ('time limit') within 10 s and the
    # tool process must be gone. A failure means a stuck ffmpeg survives the limit.
    def test_the_time_limit_ends_the_tool(self):
        # Record the start time.
        started = time.monotonic()
        # read_part must raise Incomplete with 'time limit' in the message.
        with self.assertRaisesRegex(detect.Incomplete, 'time limit'):
            # The deadline is one second after the start; the file name is not opened by the stand-in tool.
            detect.read_part(str(self.tool), self.folder / 'x.mkv', 0, 0, started + 1)
        # It must have returned within 10 seconds.
        self.assertLess(time.monotonic() - started, 10)
        # The stand-in process must be gone, not left running.
        self.assertTrue(self.gone())

    # Scenario: run a child Python that starts the check with job_control
    # enabled, wait until the tool has started, send SIGTERM (the app's Stop).
    # The child must exit with 130 (the stopped status) and the tool process
    # must be gone. A failure means Stop leaves ffmpeg running.
    def test_stop_ends_the_tool(self):
        # Source of the child program, as a string: it cancels cleanly and exits with the STOPPED code.
        program = ('import sys, time; sys.path.insert(0, sys.argv[1]); import auro_detect, job_control\n'
                   'job_control.enable()\n'
                   'try:\n'
                   '    auro_detect.check_track(sys.argv[2], sys.argv[3], 0, 100)\n'
                   'except job_control.Cancelled:\n'
                   '    job_control.finish(); raise SystemExit(job_control.STOPPED)\n')
        # Start it; arguments are the src path, the fake tool and a file name (never opened).
        child = subprocess.Popen((sys.executable, '-B', '-c', program, str(SOURCE / 'engine'), str(self.tool), 'x.mkv'),
                                 stdout=subprocess.DEVNULL)
        # Safety net: kill the child if the test fails before it ends.
        self.addCleanup(lambda: child.poll() is None and child.kill())
        # Wait up to 20 s for the tool to write its pid.
        deadline = time.monotonic() + 20
        # Poll every 50 ms until the pid file has content or the 20 second deadline passes.
        while not (self.note.exists() and self.note.read_text().strip()) and time.monotonic() < deadline:
            # Short sleep so the loop does not use the processor.
            time.sleep(0.05)
        # Simulate the user pressing Stop.
        child.send_signal(signal.SIGTERM)
        # 130 is the exit status the child's job_control.STOPPED gives for a stopped job (as in shell conventions for an interrupted program).
        self.assertEqual(child.wait(timeout=20), 130)
        # The tool process must have been ended too.
        self.assertTrue(self.gone())


# Build a fake ffprobe audio stream: 5.1, 48 kHz, 24-bit, English. Extra
# keys (for example auro=True or a different bit depth) override or add fields.
def audio(index, codec, **extra):
    # A stream dictionary with the fields the rules read: channels, layout, rate, bit depth and language.
    return {'index': index, 'codec_type': 'audio', 'codec_name': codec, 'channels': 6, 'channel_layout': '5.1',
            'sample_rate': '48000', 'bits_per_raw_sample': '24', 'tags': {'language': 'eng'}, **extra}


# Protects the worker's rules for tracks that carry (or may carry) Auro-3D:
# only exact 24-bit lossless copies may be made, lossy copies are skipped,
# unchecked tracks are protected unless the user's setting is off, and
# markers survive joins, renames and pairing. A failure means Auro-3D sound
# could be silently destroyed by a conversion, or ordinary tracks wrongly
# blocked. No media tools needed.
class ProtectionTests(unittest.TestCase):
    # Scenario: for a protected 24-bit 48 kHz 5.1 FLAC, an ALAC or FLAC copy
    # at the same depth, rate and channels is allowed (None); AAC, AC-3, a
    # 20-bit ALAC, a 44.1 kHz ALAC and a stereo FLAC are each refused with a
    # reason naming Auro-3D. A failure means a destructive copy is allowed.
    def test_only_a_24_bit_lossless_copy_may_be_made_from_a_protected_track(self):
        # A 24-bit 48 kHz 5.1 FLAC.
        source = audio(0, 'flac')
        # A copy plan with the same depth, rate and channels as the source.
        exact = {'depth': 24, 'rate': 48000, 'channels': 6}
        # An exact lossless copy is allowed, so no blocker text (None).
        self.assertIsNone(worker.auro_copy_blocker(source, 'alac', exact))
        # FLAC to FLAC is also allowed.
        self.assertIsNone(worker.auro_copy_blocker(source, 'flac', exact))
        # Each pair is a codec and the one thing changed from the exact plan.
        for codec, change in (('aac', {}), ('ac3', {}), ('alac', {'depth': 20}), ('alac', {'rate': 44100}),
                              ('flac', {'channels': 2})):
            # subTest names the codec and change when a case fails.
            with self.subTest(codec=codec, change=change):
                # The refusal text must mention Auro-3D.
                self.assertIn('Auro-3D', worker.auro_copy_blocker(source, codec, dict(exact, **change)))

    # Scenario: a movie with a protected 5.1 FLAC (track 0) and an ordinary
    # stereo FLAC. Only the stereo one gets an AAC copy, and the log says
    # 'track 1. It has Auro-3D'. A failure means a lossy AAC would be made
    # from Auro-3D sound.
    def test_queued_aac_copies_skip_a_protected_track(self):
        # One protected 5.1 track and one stereo track.
        movie = {'streams': [audio(0, 'flac', auro=True), audio(1, 'flac', channels=2, channel_layout='stereo')]}
        # Messages the worker logs.
        said = []
        # Ask for AAC companions for stereo and 5.1; the fourth argument collects log lines in 'said'.
        selected = worker.queued_aac_companions(movie, {'stereo', '5.1'}, True, said.append)
        # Only the stereo track at index 1 gets a companion.
        self.assertEqual(list(selected), [1])
        # The log must say why track 1 was skipped.
        self.assertTrue(any('track 1. It has Auro-3D' in line for line in said))

    # Scenario: a track marked 'unchecked'. With the protect setting on
    # (default) lossless copies are allowed but lossy AAC, a PCM-conversion
    # that is not 24-bit PCM with the same channels, and queued AAC companions
    # are refused with messages that name the track, the way out and the
    # setting. With MEEDYA_PROTECT_UNCHECKED_AURO=0 everything is allowed and
    # holds_auro is false, while detected tracks stay protected. A failure
    # means the setting is ignored or an unchecked track is treated as clear.
    def test_an_unchecked_track_is_protected_unless_the_setting_is_off(self):
        # Track number 3 for the user (index 2), unchecked.
        source = audio(2, 'flac', auro='unchecked')
        # The exact copy plan.
        exact = {'depth': 24, 'rate': 48000, 'channels': 6}
        # Start from the default: remove the variable if the developer's shell has it set (patch.dict restores it afterwards).
        with patch.dict(os.environ, {}, clear=False):
            # Remove the setting so the default (protection on) applies.
            os.environ.pop('MEEDYA_PROTECT_UNCHECKED_AURO', None)
            # A lossless ALAC copy is allowed even for an unchecked track.
            self.assertIsNone(worker.auro_copy_blocker(source, 'alac', exact))
            # A lossy AAC copy is refused with a reason.
            why = worker.auro_copy_blocker(source, 'aac', exact)
            # The reason must name the track, the way out and the setting.
            for words in ('Track 3 could not be checked', 'Keep the original track', worker.AURO_SETTING):
                # Each phrase must be in the reason.
                self.assertIn(words, why)
            # A conversion target: 24-bit PCM with the same channels and rate is acceptable.
            pcm = {'codec_name': 'pcm_s24le', 'channels': 6, 'sample_rate': '48000'}
            # The conversion target has the same depth, channels and rate, so it is allowed.
            self.assertIsNone(worker.auro_blocker(Path('a.mkv'), source, pcm))
            # Each change makes it a lossy or lower-quality target.
            for change in ({'codec_name': 'pcm_s16le'}, {'codec_name': 'ac3'}, {'channels': 2}):
                # Compute the refusal for the changed target.
                why = worker.auro_blocker(Path('a.mkv'), source, dict(pcm, **change))
                # The message must name the file, the track, the conversion way out and the setting.
                for words in ('a.mkv: track 3 could not be checked', 'Convert to PCM', worker.AURO_SETTING):
                    # Each phrase must be in the message.
                    self.assertIn(words, why)
            # With protection on, no AAC companion is queued, and the log names the setting.
            said = []
            # AAC companions with protection on: none is queued.
            self.assertEqual(list(worker.queued_aac_companions({'streams': [dict(source)]}, {'5.1'}, True,
                                                                said.append)), [])
            # The log line names the setting.
            self.assertIn(worker.AURO_SETTING, said[0])
        # Setting off: unchecked tracks are treated like ordinary ones.
        with patch.dict(os.environ, {'MEEDYA_PROTECT_UNCHECKED_AURO': '0'}):
            # With the setting off the track is queued like any other.
            self.assertEqual(list(worker.queued_aac_companions({'streams': [dict(source)]}, {'5.1'}, True,
                                                                lambda line: None)), [source['index']])
            # With the setting off, a lossy target is not blocked.
            self.assertIsNone(worker.auro_blocker(Path('a.mkv'), source, {'codec_name': 'ac3'}))
            # holds_auro is false, since the track is only unchecked.
            self.assertFalse(worker.holds_auro(source))
            # Detected, named and chosen tracks do not depend on the setting.
            self.assertTrue(worker.holds_auro(audio(0, 'flac', auro=True)))

    # Helper: run detect_auro for one FLAC track with a faked detector result
    # 'state' and optional 'shown' lists (what the app's track list already
    # showed). Returns (the track's 'auro' mark, the log lines).
    def examined(self, state, shown=()):
        # One FLAC stream at index 1 and an empty format section.
        movie = {'streams': [audio(1, 'flac')], 'format': {}}
        # Tell the worker what the list showed for this file, and clear that memory after the test.
        worker.note_shown_auro(Path('x.mkv'), *shown)
        # Clear the remembered list state after the test so other tests are not affected.
        self.addCleanup(worker._auro_shown.clear)
        # Replace the real check with one that returns the given state, plus a reason when it is NOT_CHECKED.
        with patch.object(worker, 'examine_auro_tracks',
                          return_value={1: (state, 'the time limit was reached' if state == detect.NOT_CHECKED
                                            else None)}):
            # Run the worker's step with a log function that discards its lines.
            lines = worker.detect_auro('Clip 1', Path('x.mkv'), movie, movie['streams'], lambda line: None)
        # Return the mark the track got and the log lines.
        return movie['streams'][0].get('auro'), lines

    # Scenario: combinations of the job's own result (NOT_FOUND, NOT_CHECKED,
    # DETECTED) with what the track list showed (detected, unchecked, not
    # examined). The more protective view wins, and an unchecked track gets
    # a log line 'track 2 was not checked'. A failure means a track the user
    # saw flagged is treated as clear in the job.
    def test_the_more_protective_of_the_list_and_the_job_counts(self):
        # A clear result and nothing shown by the list: no mark and no log lines.
        self.assertEqual(self.examined(detect.NOT_FOUND), (None, []))
        # The list showed the track as detected, so it is marked True.
        self.assertIs(self.examined(detect.NOT_FOUND, ([1],))[0], True)
        # Not checked now, but detected in the list: still True, the stronger mark wins.
        self.assertIs(self.examined(detect.NOT_CHECKED, ([1],))[0], True)
        # Two ways the list can have shown doubt: track 1 unchecked, or nothing examined.
        for shown in (([], [1]), ([], [], True)):
            # Check the job's clear result against that.
            mark, lines = self.examined(detect.NOT_FOUND, shown)
            # The more protective mark is 'unchecked'.
            self.assertEqual(mark, 'unchecked')
            # The log says the track was not checked.
            self.assertIn('track 2 was not checked', lines[0])
            # A job detection beats any doubt: True.
            self.assertIs(self.examined(detect.DETECTED, shown)[0], True)

    # Scenario: the first check of a file gives NOT_CHECKED and a second
    # would give NOT_FOUND; examine_auro_tracks called twice must say
    # NOT_CHECKED both times (the result is remembered for the run). A failure
    # means a later check could clear a track that was once unreadable.
    def test_a_track_not_checked_once_stays_so_for_the_run(self):
        # One 24-bit FLAC stream.
        movie = {'streams': [audio(0, 'flac')], 'format': {}}
        # NamedTemporaryFile gives a file that exists; patch.dict empties the remembered results for the test.
        with tempfile.NamedTemporaryFile() as file, patch.dict(worker._auro_results, clear=True), \
                patch.object(worker, 'tool', return_value='ffmpeg'), patch.object(
                    detect, 'check_track', side_effect=[(detect.NOT_CHECKED, 'x'), (detect.NOT_FOUND, None)]):
            # Call it twice.
            for _ in range(2):
                # Both calls must give NOT_CHECKED, even though the second fake answer was NOT_FOUND.
                self.assertEqual(worker.examine_auro_tracks(Path(file.name), movie, movie['streams'])[0][0],
                                 detect.NOT_CHECKED)

    # Scenario: join clips whose list results say detected, unchecked and
    # unexamined tracks. mark_found_auro must mark tracks accordingly (a
    # 16-bit track cannot carry Auro, so it stays unmarked) and auro_marked
    # must report them per clip. A failure means a join loses protection the
    # user already saw.
    def test_a_join_keeps_what_the_list_showed(self):
        # Clip 1 has three tracks (the third is 16-bit); clip 2 has one.
        movies = [{'streams': [audio(1, 'flac'), audio(2, 'flac'), audio(3, 'flac', bits_per_raw_sample='16')]},
                  {'streams': [audio(1, 'flac')]}]
        # The app says track 1 was detected, 1 to 3 unchecked in clip 1, and clip 2 not examined.
        worker.mark_found_auro({'auroDetected': [[1], []], 'auroUnchecked': [[1, 2, 3], []],
                                'auroUnexamined': [False, True]}, movies)
        # Collect the mark of every track, in order.
        self.assertEqual([t.get('auro') for movie in movies for t in movie['streams']],
                         [True, 'unchecked', None, 'unchecked'])
        # auro_marked lists the detected tracks per clip.
        self.assertEqual(worker.auro_marked(movies, True), [[1], []])
        # It lists the unchecked ones per clip too.
        self.assertEqual(worker.auro_marked(movies, 'unchecked'), [[2], [1]])

    # Scenario: a track titled 'Auro 11.1' keeps ' · Auro-3D' in its new title,
    # also for an ALAC copy; a title already marked is not marked twice; a lossy
    # AAC copy of a 16-bit track and an ordinary track get no marker. A
    # failure means users lose the label or see it twice.
    def test_a_new_name_keeps_the_marker(self):
        # A track titled 'Auro 11.1'.
        named = audio(0, 'flac', tags={'language': 'eng', 'title': 'Auro 11.1'})
        # A new title for it ends with the marker.
        self.assertTrue(worker.auto_track_title(named, named, None).endswith(' · Auro-3D'))
        # An ALAC copy also keeps it.
        self.assertTrue(worker.auto_track_title(named, named, 'alac').endswith(' · Auro-3D'))
        # A title that already carries the marker.
        renamed = dict(named, tags={'language': 'eng', 'title': worker.auto_track_title(named, named, None)})
        # The word Auro must still appear only once.
        self.assertEqual(worker.auto_track_title(renamed, renamed, None).count('Auro'), 1)
        # A lossy copy, which only a 16-bit track allows, does not carry the sound.
        shallow = dict(named, bits_per_raw_sample='16')
        # A lossy AAC copy of a 16-bit track gets no marker.
        self.assertNotIn('Auro', worker.auto_track_title(shallow, dict(shallow, codec_name='aac'), 'aac'))
        # An ordinary track gets none.
        self.assertNotIn('Auro', worker.auto_track_title(audio(0, 'flac'), audio(0, 'flac'), None))

    # Scenario: two clips, one with an Auro-titled FLAC and one with plain
    # AC-3, paired by hand into one output track. Both titles get the marker,
    # but only the Auro clip's track is protected, and its number and index
    # are kept. A failure means pairing protects or labels the wrong sound.
    def test_pairing_keeps_the_marker_without_protecting_other_clips_sound(self):
        # A bare video stream.
        video = {'index': 0, 'codec_type': 'video', 'codec_name': 'h264', 'disposition': {}}
        # Clip 0 has plain AC-3 titled Main; clip 1 an Auro FLAC.
        movies = [{'streams': [video, audio(1, 'ac3', tags={'language': 'eng', 'title': 'Main'})]},
                  {'streams': [video, audio(1, 'flac', tags={'language': 'eng', 'title': 'Auro-3D 9.1'})]}]
        # Mark Auro tracks in each clip as the worker does before joining.
        for source, movie in zip((Path('a.mkv'), Path('b.mkv')), movies):
            # Mark the tracks by their titles and bits, as the worker does.
            worker.mark_auro_tracks(source, movie, [])
        # One manual pairing row: audio track 1 of clip 0 with track 1 of clip 1.
        # A manual pairing row: audio track 1 of both clips become one output track.
        rows = [{'type': 'audio', 'template': (0, 1), 'cells': [1, 1]}]
        # The planned audio track for each clip.
        # The planned audio stream of each clip (the stream at index 1).
        first, second = (worker.planned_clip(movies, rows, number)['streams'][1] for number in (0, 1))
        # Both titles carry the marker.
        self.assertEqual([first['tags']['title'], second['tags']['title']], ['Main · Auro-3D'] * 2)
        # Only the second clip's track is protected.
        self.assertEqual([worker.auro_protection(first), worker.auro_protection(second)], [None, 'auro'])
        # Its Auro number and index are kept.
        self.assertEqual((second['auro_number'], second['index']), (2, 1))

    # Scenario: the app reports Auro tracks [2, 9] for clip 1 (9 does not
    # exist) and nothing for clip 2; only track 2 is marked. Unusable values
    # (None, wrong shape, a string) are ignored without error and do not
    # clear marks. A failure means bad app data crashes a job or drops protection.
    def test_what_the_app_found_stays_protected(self):
        # Clip 1 has two tracks, clip 2 one.
        movies = [{'streams': [audio(1, 'flac'), audio(2, 'flac')]}, {'streams': [audio(1, 'flac')]}]
        # The app says tracks 2 and 9 of clip 1 (9 does not exist).
        worker.mark_found_auro({'auroDetected': [[2, 9], []]}, movies)
        # Only the track numbered 2 is marked.
        self.assertEqual([bool(t.get('auro')) for movie in movies for t in movie['streams']], [False, True, False])
        # Three unusable values.
        for unusable in (None, [[1]], 'x'):
            # Each is ignored without an error.
            worker.mark_found_auro({'auroDetected': unusable}, movies)
        # The earlier mark is not cleared by bad data.
        self.assertFalse(movies[0]['streams'][0].get('auro'))

    # Scenario: two FLAC tracks, the first 24-bit (checked and NOT_CHECKED with
    # a reason) and the second 16-bit (cannot carry Auro). One log line names
    # track 2 and the reason; the first track is marked 'unchecked' and the
    # second left unmarked. A failure means an unreadable track is reported clear.
    def test_an_unchecked_track_is_reported_and_never_called_clear(self):
        # A 24-bit and a 16-bit track.
        movie = {'streams': [audio(1, 'flac'), audio(2, 'flac', bits_per_raw_sample='16')], 'format': {}}
        # Collects what the worker logs.
        said = []
        # The check is faked to return NOT_CHECKED.
        with patch.object(worker, 'examine_auro_tracks',
                          return_value={1: (detect.NOT_CHECKED, 'the time limit was reached')}):
            # Run the worker step for this clip.
            lines = worker.detect_auro('Clip 1', Path('x.mkv'), movie, movie['streams'], said.append)
        # One log line only.
        self.assertEqual(len(lines), 1)
        # It names track 2 and the reason.
        self.assertIn('track 2 was not checked for Auro-3D (the time limit was reached)', lines[0])
        # The first track is marked 'unchecked'.
        self.assertEqual(movie['streams'][0].get('auro'), 'unchecked')
        # The 16-bit track is not marked.
        self.assertFalse(movie['streams'][1].get('auro'))


# Protects whole joins, queued jobs and remuxes on real generated files: a
# detected track keeps its protection with no choice or label needed, lossy
# conversion is refused, an unchecked track follows the setting, manual
# pairing writes the marker, and a remux refuses lossy copies or ALAC
# replacement of protected tracks. A failure means protection fails in real
# jobs even though the rules pass in isolation. Needs ffmpeg with x264 and mkvmerge.
@unittest.skipUnless(media.has_encoder('libx264') and shutil.which('mkvmerge'),
                     'FFmpeg with x264, and MKVToolNix, are needed')
class DetectedTrackJobTests(unittest.TestCase):
    """A detected track keeps its protection in joins and remuxes without any choice or label."""

    # Build the shared sample movies once: with Auro blocks, a Dolby one, and plain/named/ALAC variants.
    @classmethod
    def setUpClass(cls):
        # TemporaryDirectory object for the scratch folder.
        folder = tempfile.TemporaryDirectory()
        # Remove it after the last test.
        cls.addClassCleanup(folder.cleanup)
        # Keep the folder as a Path.
        cls.folder = Path(folder.name)
        # 3 s at 48 kHz.
        frames = 48000 * 3
        # The raw file of the Auro-carrying sound.
        raw = cls.folder / 'carried.raw'
        # Channel 0 carries blocks; channel 1 is quiet dither.
        raw.write_bytes(auro.s32([auro.carrier(frames, 30), auro.dithered(frames, 31, 20)]))
        # ffmpeg input arguments for this raw audio file.
        carried = ('-f', 's32le', '-ar', 48000, '-ac', 2, '-i', raw)
        # FLAC with Auro blocks in channel 0.
        cls.carried = cls.make('carried.mkv', carried, '-c:a', 'flac')
        # ALAC copy of that track plus a second FLAC track mapped from input 1; used by the replacement test.
        cls.alac = cls.make('replace.mkv', carried, '-c:a:0', 'alac', '-c:a:1', 'flac', extra=('-map', '1'))
        # An ordinary AC-3 clip to join with.
        cls.dolby = cls.make('dolby.mkv', ('-f', 'lavfi', '-i', 'sine=sample_rate=48000:duration=3'),
                             '-ac', 2, '-c:a', 'ac3', '-b:a', '192k')
        # Same layout without blocks.
        raw = cls.folder / 'plain.raw'
        # The plain raw file has loud noise in channel 0, with no blocks.
        raw.write_bytes(auro.s32([auro.noise(frames, 32, 1 << 20), auro.dithered(frames, 33, 20)]))
        # Input arguments for the plain raw audio.
        ordinary = ('-f', 's32le', '-ar', 48000, '-ac', 2, '-i', raw)
        # Plain FLAC titled Main.
        cls.plain = cls.make('plain.mkv', ordinary, '-c:a', 'flac', '-metadata:s:a:0', 'title=Main')
        # Plain FLAC titled 'Auro-3D 9.1': named as Auro but with no blocks.
        cls.named = cls.make('named.mkv', ordinary, '-c:a', 'flac', '-metadata:s:a:0', 'title=Auro-3D 9.1')
        # Plain ALAC plus FLAC.
        cls.ordinary_alac = cls.make('ordinary-alac.mkv', ordinary, '-c:a:0', 'alac', '-c:a:1', 'flac',
                                     extra=('-map', '1'))

    # Helper (class level): make a small H.264 movie with a generated
    # picture and the audio input 'source', encoded as 'sound' says. Returns the path.
    @classmethod
    def make(cls, name, source, *sound, extra=()):
        # Path for the movie.
        path = cls.folder / name
        # FFmpeg makes a test picture, adds the audio input, and encodes with fixed settings.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
                  'testsrc2=s=160x90:r=25:d=3', *source, '-map', '0', '-map', '1', *extra, '-c:v', 'libx264',
                  '-bf', 0, '-g', 25, '-pix_fmt', 'yuv420p', *sound, '-metadata:s:a', 'language=eng', path)
        # Return the path.
        return path

    # Helper: patch out the worker's run-log start/stop so jobs write no log files.
    def quiet(self):
        # Replace the run-log start and close functions with mocks so no log files are written.
        return patch.multiple(worker, start_run_log=unittest.mock.Mock(return_value=(self.folder / 'log', None)),
                              close_run_log=unittest.mock.Mock())

    # Helper: run the join check on the Auro clip plus the AC-3 clip and return the parsed MEEDYA_JOIN_CHECK result the app would receive.
    def checked(self, **extra):
        # The job names the Auro clip and the AC-3 clip, plus any extra settings.
        job = {'sources': [str(self.carried), str(self.dolby)], **extra}
        # Capture what the worker prints.
        with self.quiet(), patch('sys.stdout', new_callable=io.StringIO) as printed:
            # Run the join check; it prints one MEEDYA_JOIN_CHECK= line for the app to read.
            worker.run_join_check(job)
        # Find the printed result line.
        line = next(line for line in printed.getvalue().splitlines() if line.startswith('MEEDYA_JOIN_CHECK='))
        # Parse the JSON after the '=' sign.
        return json.loads(line.split('=', 1)[1])

    # Scenario: join check on [Auro FLAC, AC-3]. The only conversion offered
    # is the lossless one, and the information names clip 1 as protected. A
    # failure means the app could offer a lossy conversion for Auro sound.
    def test_the_join_check_detects_and_offers_only_lossless_conversion(self):
        # Run the check.
        result = self.checked()
        # Only the lossless option may be offered.
        # Beside PCM, the Dolby clip may be matched to the Auro clip's FLAC, or both made FLAC, because the Auro track itself is
        # left as it is (#661); no lossy choice is offered.
        self.assertEqual([option['reference'] for option in result['options']],
                         [worker.LOSSLESS_AUDIO, 0, worker.LOSSLESS_FLAC])
        # The information names clip 1 as protected.
        self.assertIn('Clip 1 (carried.mkv): Auro-3D detected on track 2. It is protected.', result['information'])

    # Scenario: run the join asking for conversion option 1 (a lossy one). It
    # must fail with a message naming carried.mkv's Auro-3D audio and create no
    # output. A failure means a lossy join destroys Auro sound.
    def test_the_join_refuses_a_lossy_conversion(self):
        # Output path that must not appear.
        output = self.folder / 'refused.mkv'
        # A job asking for conversion option 1 (lossy).
        job = {'sources': [str(self.carried), str(self.dolby)], 'destination': str(output), 'trims': [{}, {}],
               'convertAudioTo': 1}
        # Capture prints, replace report_failure, and expect the worker to exit.
        with self.quiet(), patch('sys.stdout', new_callable=io.StringIO), \
                patch.object(worker, 'report_failure') as failed, self.assertRaises(SystemExit):
            # Run the join; it must exit.
            worker.run_join_job(job)
        # The failure message must name carried.mkv.
        self.assertIn('carried.mkv has Auro-3D audio', str(failed.call_args.args[1]))
        # No output may exist.
        self.assertFalse(output.exists())

    # Scenario: join with the lossless conversion; the output's audio track 1
    # must still be DETECTED. A failure means the join changes the sample bits.
    def test_a_lossless_join_keeps_the_blocks(self):
        # Output path.
        output = self.folder / 'lossless.mkv'
        # A join with the lossless conversion.
        job = {'sources': [str(self.carried), str(self.dolby)], 'destination': str(output), 'trims': [{}, {}],
               'convertAudioTo': worker.LOSSLESS_AUDIO,
               # The Dolby clip's night-mode values cannot be kept in PCM: an agreed loss (D-486).
               'acceptedLosses': ['audio track 2: night-mode values (dynamic range) in clip 2']}
        # Capture standard output so the test run stays quiet, with the run log mocked away.
        with self.quiet(), patch('sys.stdout', new_callable=io.StringIO):
            # Run the real join job with the printed output captured; it writes the joined file.
            worker.run_join_job(job)
        # The first audio stream of the output must still be DETECTED.
        self.assertEqual(detect.check_track(media.FFMPEG, output, 1, 6), (detect.DETECTED, None))

    # Helper: run a join of the plain clip and the AC-3 clip with the lossy
    # conversion and the protect setting on or off. Returns (output path, failure
    # message or None when it succeeded).
    def unchecked_job(self, name, protect, **extra):
        # Output path.
        output = self.folder / name
        # A lossy join of the plain and AC-3 clips.
        job = {'sources': [str(self.plain), str(self.dolby)], 'destination': str(output), 'trims': [{}, {}],
               'convertAudioTo': 1, **extra}
        # The setting is read from the environment.
        setting = {'MEEDYA_PROTECT_UNCHECKED_AURO': '1' if protect else '0'}
        # Set the setting, capture prints and replace report_failure.
        with self.quiet(), patch.dict(os.environ, setting), patch('sys.stdout', new_callable=io.StringIO), \
                patch.object(worker, 'report_failure') as failed:
            try:
                # Run the real join job with the printed output captured; it writes the joined file.
                worker.run_join_job(job)
            # The worker exits after reporting a failure; hand back the reported message.
            except SystemExit:
                # Return the output and the failure message.
                return output, str(failed.call_args.args[1])
        # The join succeeded, so no message.
        return output, None

    # Scenario: the job's own check finds nothing in the plain clip, but the
    # list marked its track 'unchecked'. With protection on the lossy join is
    # refused with a message naming the track, the setting and the way out,
    # and nothing is written; with protection off it succeeds. A failure means
    # the list's doubt is forgotten by the job.
    def test_a_join_protects_a_track_the_list_showed_as_not_checked(self):
        # The job's own check reads the track and finds nothing. What the list showed still counts.
        output, why = self.unchecked_job('unchecked.mkv', True, auroUnchecked=[[1], []])
        # The message must contain each phrase.
        for words in ('plain.mkv: track 2 could not be checked', worker.AURO_SETTING, 'Convert to PCM'):
            # Check each phrase.
            self.assertIn(words, why)
        # No output file.
        self.assertFalse(output.exists())
        # Run again with protection off.
        output, why = self.unchecked_job('allowed.mkv', False, auroUnchecked=[[1], []])
        # No failure.
        self.assertIsNone(why)
        # The output exists now.
        self.assertTrue(output.exists())

    # Scenario: the check faked to give NOT_CHECKED. With protection on only
    # the lossless conversion is offered; with it off the lossy option 1 is
    # also offered. Both report auroUnchecked and mention the setting. A
    # failure means the offered choices ignore the setting.
    def test_the_join_check_offers_only_lossless_conversion_for_an_unchecked_track(self):
        # A join of the plain and AC-3 clips.
        job = {'sources': [str(self.plain), str(self.dolby)]}
        # A faked check result of not checked.
        not_checked = {1: (detect.NOT_CHECKED, 'the time limit was reached')}
        # protect '1' = setting on, '0' = off; expected is the exact option list or None for 'must include option 1'.
        for protect, expected in (('1', [worker.LOSSLESS_AUDIO, 0, worker.LOSSLESS_FLAC]), ('0', None)):
            # Set the setting and fake the check for each case.
            with self.subTest(protect), self.quiet(), patch.dict(os.environ,
                                                                 {'MEEDYA_PROTECT_UNCHECKED_AURO': protect}), \
                    patch.object(worker, 'examine_auro_tracks', return_value=not_checked), \
                    patch('sys.stdout', new_callable=io.StringIO) as printed:
                # Run the check.
                worker.run_join_check(job)
                # Find the result line.
                line = next(line for line in printed.getvalue().splitlines() if line.startswith('MEEDYA_JOIN_CHECK='))
                # Parse the JSON.
                result = json.loads(line.split('=', 1)[1])
                # List the offered references.
                offered = [option['reference'] for option in result['options']]
                # The result reports track 1 of clip 1 as unchecked.
                self.assertEqual(result['auroUnchecked'], [[1], []])
                # Some information line names the setting.
                self.assertTrue(any(worker.AURO_SETTING in text for text in result['information']))
                # If an exact list is expected...
                if expected:
                    # ...the offered list must equal it.
                    self.assertEqual(offered, expected)
                else:
                    # Otherwise option 1 must be among the choices.
                    self.assertIn(1, offered)

    # Scenario: join a plain clip with one named 'Auro-3D 9.1', pairing their
    # audio by hand, with the lossless conversion. The output track's title
    # must be 'Main · Auro-3D'. A failure means the marker is lost when the
    # user pairs tracks.
    def test_pairing_by_hand_writes_the_marker_into_the_joined_file(self):
        # One pairing row for audio.
        layout = [{'type': 'audio', 'template': [0, 1], 'cells': [1, 1]}]
        # Output path.
        output = self.folder / 'paired.mkv'
        # A job joining the plain clip and the Auro-named clip.
        job = {'sources': [str(self.plain), str(self.named)], 'destination': str(output), 'trims': [{}, {}],
               'layout': layout, 'convertAudioTo': worker.LOSSLESS_AUDIO}
        # Capture standard output so the test run stays quiet, with the run log mocked away.
        with self.quiet(), patch('sys.stdout', new_callable=io.StringIO):
            # Run the real join job with the printed output captured; it writes the joined file.
            worker.run_join_job(job)
        # The joined title must carry the marker.
        self.assertEqual(worker.probe(output)['streams'][1]['tags']['title'], 'Main · Auro-3D')

    # Scenario: a queued remux of the plain file with AAC companions wanted
    # and track 1 listed as unchecked. With protection on the output has
    # only video and FLAC and the log says 'Skipping AAC for track 2'; with it
    # off an AAC is added. A failure means queued jobs make lossy copies of
    # unchecked tracks.
    def test_a_queued_job_skips_copies_from_a_track_the_list_showed_as_not_checked(self):
        # Each case: protection setting and the expected codecs.
        for protect, expected in (('1', ['h264', 'flac']), ('0', ['h264', 'flac', 'aac'])):
            # Output path per case.
            output = self.folder / f'queued-{protect}.mkv'
            # A queued job asking for AAC companions, with track 1 unchecked.
            job = {'source': str(self.plain), 'destination': str(output), 'subtitles': False, 'aac': True,
                   'audio_changes': True, 'titles': [], 'auro_unchecked': [1]}
            # Set the setting, capture prints and skip the dependency check.
            with self.subTest(protect), self.quiet(), patch.dict(os.environ,
                                                                 {'MEEDYA_PROTECT_UNCHECKED_AURO': protect}), \
                    patch('sys.stdout', new_callable=io.StringIO) as printed, \
                    patch.object(worker, 'check_dependencies', return_value=True):
                # Clear remembered list state afterwards.
                self.addCleanup(worker._auro_shown.clear)
                # Run the job as part of a batch.
                worker.run_native_job(job, batch=True)
                # The output streams must match the expected codecs.
                self.assertEqual([t['codec_name'] for t in worker.probe(output)['streams']], expected)
                # The skip message appears only when protection is on.
                self.assertIs('Skipping AAC for track 2' in printed.getvalue(), protect == '1')

    # Scenario: asking to replace an unchecked ALAC track (with FLAC) in a
    # remux to MP4 must raise ValueError with the pinned explanation and write
    # no output. A failure means a lossless original is replaced although it
    # may hold Auro-3D.
    def test_a_remux_does_not_replace_an_unchecked_alac_track(self):
        # Tell the worker the list showed track 1 as unchecked.
        worker.note_shown_auro(self.ordinary_alac, [], [1])
        # Clear that memory afterwards.
        self.addCleanup(worker._auro_shown.clear)
        # Output path.
        output = self.folder / 'kept.mp4'
        # Regular expression pieces that must all appear, in order.
        why = 'Track 2 could not be checked.*cannot be replaced.*Choose not.*turn off'
        # Protection on; the worker must raise ValueError matching the message.
        with patch.dict(os.environ, {'MEEDYA_PROTECT_UNCHECKED_AURO': '1'}), self.assertRaisesRegex(ValueError, why):
            # Ask to replace track 1 with track 2.
            worker.remux(self.ordinary_alac, output, lambda line: None, alac_replacements={1: 2})
        # No output may exist.
        self.assertFalse(output.exists())

    # Helper: remux must raise ValueError mentioning Auro-3D, leave no output
    # file and log 'Auro-3D detected'.
    def refused(self, source, name, **options):
        # Output path.
        output = self.folder / name
        # Collects the log.
        said = []
        # Must raise a ValueError naming Auro-3D.
        with self.assertRaisesRegex(ValueError, 'Auro-3D'):
            # Run the remux.
            worker.remux(source, output, said.append, **options)
        # No output file.
        self.assertFalse(output.exists())
        # The log says it was detected.
        self.assertTrue(any('Auro-3D detected' in line for line in said))

    # Scenario: ask for an AAC copy ('add') of the detected FLAC track; refused.
    # A failure means a lossy copy can be made from Auro-3D sound.
    def test_a_remux_makes_no_lossy_copy_from_a_detected_track(self):
        # Refuse an AAC copy.
        self.refused(self.carried, 'aac.mp4', aac_actions={1: 'add'})

    # Scenario: ask to replace the detected ALAC track with a FLAC; refused.
    # A failure means protected sound can be replaced.
    def test_a_remux_does_not_replace_a_detected_alac_track(self):
        # Refuse an ALAC replacement.
        self.refused(self.alac, 'replaced.mp4', alac_replacements={1: 2})


# Allow running this file directly.
if __name__ == '__main__':
    # Run all tests in this file.
    unittest.main()
