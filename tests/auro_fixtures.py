# Make synthetic Auro-3D data blocks for tests.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Samples that carry data blocks of the kind auro_detect looks for.

These are built from the block format as the third-party code reads it (see third_party/auro3d/NOTICE.txt). They
hold no height sound and are not real Auro-3D material: they show only that the app reads that format as written.
The block builder and its checksum are written separately from the detector, so that each checks the other.
"""
from array import array
import random

# Block lengths the third-party readme reports seeing.
LENGTHS = (800, 960, 1000, 1024)


def checksum(data):
    """CRC-16, polynomial 0x1021, start 0, inverted, one bit at a time."""
    value = 0
    for byte in data:
        value ^= byte << 8
        for _ in range(8):
            value = (value << 1 ^ 0x1021 if value & 0x8000 else value << 1) & 0xFFFF
    return value ^ 0xFFFF


def packed(samples):
    """24-bit little-endian bytes of a list of sample values."""
    return b''.join((value & 0xFFFFFF).to_bytes(3, 'little') for value in samples)


def put_block(samples, start, length, setting=11):
    """Turn the samples from start into one block, keeping all but the bits the format uses."""
    code = 976 if length == 1000 else length - 16
    assert code % 16 == 0 and 0 <= code < 4096
    for place in range(16):
        value = samples[start + place] | 1
        value &= ~0b110
        if place < 8:
            value |= (code >> (11 - place) & 1) << 2
        elif place >= 12:
            value |= (setting >> (15 - place) & 1) << 2
        samples[start + place] = value
    # A 0 ends the run of sixteen ones, and one follows every sixteen samples after it.
    for place in range(16, length, 16):
        samples[start + place] &= ~1
    claimed = checksum(packed(samples[start:start + length]))
    for place in range(16):
        samples[start + place] |= (claimed >> (15 - place) & 1) << 1


def noise(count, seed, size=1 << 23):
    source = random.Random(seed)
    return [source.randrange(-size, size) for _ in range(count)]


def dithered(count, seed, level=2):
    """Quiet sound with triangular dither of a few steps of the 24-bit scale."""
    source = random.Random(seed)
    return [source.randint(-level, level) + source.randint(-level, level) for _ in range(count)]


def carrier(frames, seed=1, length=1024, first=0, count=None):
    """Noise holding blocks one after another from first."""
    samples = noise(frames, seed, 1 << 20)
    starts = range(first, frames - length + 1, length)
    for start in list(starts)[:count]:
        put_block(samples, start, length)
    return samples


def interleaved(channels):
    return b''.join(packed(frame) for frame in zip(*channels))


def s32(channels):
    """The same sound as 32-bit samples, which FFmpeg reads without changing the 24 bits."""
    values = array('i', (value << 8 for frame in zip(*channels) for value in frame))
    return values.tobytes()
