# Make synthetic Auro-3D data blocks for tests.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Samples that carry data blocks of the kind auro_detect looks for.

These are built from the block format as the third-party code reads it (see third_party/auro3d/NOTICE.txt). They
hold no height sound and are not real Auro-3D material: they show only that the app reads that format as written.
The block builder and its checksum are written separately from the detector, so that each checks the other.
"""
# array holds typed numbers compactly; used by s32 below to turn samples into 32-bit bytes.
from array import array
# random.Random(seed) gives repeatable noise, so a failing test can be reproduced exactly.
import random

# Block lengths in samples per channel; 1000 is special-cased in put_block (its length code is 976, not 984).
# Block lengths the third-party readme reports seeing.
# These four lengths are the ones the third-party readme reports seeing; tests loop over them to prove each is detected.
LENGTHS = (800, 960, 1000, 1024)


# Checksum used by the block format: 16-bit CRC over the block's 24-bit samples. Written here independently of
# src/engine/auro_detect.py on purpose, so that a mistake in one is caught by the other.
# Input: bytes. Output: an int from 0 to 65535. No side effects.
def checksum(data):
    """CRC-16, polynomial 0x1021, start 0, inverted, one bit at a time."""
    # Running CRC register, starts at 0 as the format says.
    value = 0
    # Feed the data one byte at a time.
    for byte in data:
        # Mix the byte into the top 8 bits of the 16-bit register (the usual bit-by-bit CRC form).
        value ^= byte << 8
        # Process the 8 bits of that byte; the loop variable is not needed.
        for _ in range(8):
            # Shift left one bit; if the top bit was set also XOR the polynomial 0x1021. Python's << binds tighter than ^ so this reads (value<<1) ^ 0x1021. & 0xFFFF keeps 16 bits.
            value = (value << 1 ^ 0x1021 if value & 0x8000 else value << 1) & 0xFFFF
    # The format inverts the final value (XOR with all ones).
    return value ^ 0xFFFF


# Pack sample values into the 3-byte little-endian form of 24-bit PCM, which is what the checksum covers.
# Input: iterable of ints (negative allowed). Output: bytes, 3 per sample.
def packed(samples):
    """24-bit little-endian bytes of a list of sample values."""
    # & 0xFFFFFF keeps the low 24 bits (two's complement for negative values), to_bytes(3, 'little') writes them least significant byte first.
    return b''.join((value & 0xFFFFFF).to_bytes(3, 'little') for value in samples)


# Turns 'length' consecutive samples (list of ints, changed in place) into one data block as the format defines it.
# Input: samples list, start index, block length (one of LENGTHS), and the 4-bit setting code (default 11).
# Only bits 0, 1 and 2 of each sample are rewritten (the lowest bits), so the sound stays almost unchanged.
# Layout used: bit 0 is a marker (1 for the first 16 samples, then 0 at the start of every later group of 16), bit 1 carries
# the 16 checksum bits, bit 2 carries the 12-bit length code in samples 0-7 and the setting in samples 12-15.
def put_block(samples, start, length, setting=11):
    """Turn the samples from start into one block, keeping all but the bits the format uses."""
    # The length code stored in the block: 976 stands for length 1000, otherwise it is the length minus 16.
    code = 976 if length == 1000 else length - 16
    # Sanity check on the test's own input: the code must be a multiple of 16 and fit in 12 bits (below 4096).
    assert code % 16 == 0 and 0 <= code < 4096
    # The first 16 samples form the block header.
    for place in range(16):
        # Set bit 0 to 1: the run of sixteen ones that marks the start of a block.
        value = samples[start + place] | 1
        # Clear bits 1 and 2 so they can be filled in below.
        value &= ~0b110
        # Samples 0-7 hold the first 8 bits of the length code.
        if place < 8:
            # Bit 2 gets the length code bit number (11 - place), most significant first.
            value |= (code >> (11 - place) & 1) << 2
        # Samples 12-15 hold the setting.
        elif place >= 12:
            # Bit 2 gets the setting bit (15 - place), most significant first, so sample 12 holds the setting's top bit of 4.
            value |= (setting >> (15 - place) & 1) << 2
        # Store the rewritten sample back.
        samples[start + place] = value
    # A 0 ends the run of sixteen ones, and one follows every sixteen samples after it.
    # Every 16th sample after the header gets bit 0 cleared (the 'one in sixteen is zero' pattern).
    for place in range(16, length, 16):
        # &= ~1 clears the lowest bit.
        samples[start + place] &= ~1
    # The checksum is calculated with the checksum bits still zero, over the whole block as 24-bit bytes.
    claimed = checksum(packed(samples[start:start + length]))
    # Now write the 16 checksum bits, most significant first, into bit 1 of the header samples.
    for place in range(16):
        # (claimed >> (15 - place) & 1) picks one bit; << 1 moves it to bit 1.
        samples[start + place] |= (claimed >> (15 - place) & 1) << 1


# Random 24-bit style noise for tests. Input: number of samples, seed, and range (default plus or minus 2**23).
# Output: list of ints. Repeatable for the same seed.
def noise(count, seed, size=1 << 23):
    # A private random generator, so the global random state is not touched.
    source = random.Random(seed)
    # One random integer in [-size, size) per sample.
    return [source.randrange(-size, size) for _ in range(count)]


# Same job as noise() but very quiet: used to show that low-level dither is not mistaken for a block.
def dithered(count, seed, level=2):
    """Quiet sound with triangular dither of a few steps of the 24-bit scale."""
    # A private random generator with the given seed.
    source = random.Random(seed)
    # Sum of two uniform values gives a triangular distribution, the usual kind of dither.
    return [source.randint(-level, level) + source.randint(-level, level) for _ in range(count)]


# Noise at a lower level (1 << 20) with blocks written back to back; count limits how many blocks, first is the sample where the first starts.
def carrier(frames, seed=1, length=1024, first=0, count=None):
    """Noise holding blocks one after another from first."""
    # Quieter noise than the default, so block bits are not lost in it.
    samples = noise(frames, seed, 1 << 20)
    # Start positions of each block, stepping by one block length while a whole block still fits.
    starts = range(first, frames - length + 1, length)
    # list(...)[:count] keeps all blocks when count is None, or just the first count blocks.
    for start in list(starts)[:count]:
        # Write the block bits into the samples at that position.
        put_block(samples, start, length)
    # Return the samples (modified in place).
    return samples


# Interleave several channels (lists of samples, all the same length) into one byte string of 24-bit samples,
# frame by frame, as a raw PCM file stores multi-channel sound. Output: bytes.
def interleaved(channels):
    # zip(*channels) yields one tuple per frame (one value per channel); packed turns each tuple into 3 bytes per channel.
    return b''.join(packed(frame) for frame in zip(*channels))


def s32(channels):
    """The same sound as 32-bit samples, which FFmpeg reads without changing the 24 bits."""
    # Shift each 24-bit value left by 8 bits so it fills the top of a 32-bit integer ('i' is a signed 32-bit array), frame by frame.
    values = array('i', (value << 8 for frame in zip(*channels) for value in frame))
    # Return the raw bytes of the array in the machine's byte order (little-endian on Macs).
    return values.tobytes()
