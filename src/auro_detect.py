# Look for the Auro-3D data hidden in a lossless sound track.
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# The block header reading and the checksum below are rewritten from third-party code under the MIT licence:
#   cinema-ONE/auro3d-detector, commit 426600c891ad71c7e93be50f9ec793222dbf0b28, auro3d.py
#     Copyright (c) 2026 cinemaONE
#   which says it ports that part from almirus/Orua-D3
#     Copyright (c) 2026 almirus
# Both licence texts are in third_party/auro3d/NOTICE.txt, which the app also carries. Upstream describes the
# method as reverse-engineered. It is not Auro's specification, and Auro has not reviewed it.

"""Detect Auro-3D by finding its checksummed data blocks.

Auro-3D keeps its height speakers in the lowest bits of 24-bit samples, in blocks. A block starts with sixteen
samples whose lowest bit is 1, gives its own length in the third-lowest bit of its first samples, and carries a
16-bit checksum of all its samples. The app reads short parts of a track, decoded by FFmpeg straight into memory,
so nothing is written to disk.

This module is the only place that knows the method, so that MediaInfo's detection can replace check_track once a
MediaInfo release has it (D-066).

A track is reported as DETECTED, NOT_FOUND or NOT_CHECKED. NOT_FOUND means every planned part was read and held
no blocks. It is not proof that a track is not Auro-3D, and no real Auro-3D material has been tried.
"""
import binascii
import logging
import struct
import subprocess
import threading
import time

LOG = logging.getLogger(__name__)

DETECTED, NOT_FOUND, NOT_CHECKED = 'detected', 'not found', 'not checked'

# Blocks that must pass the checksum, in one channel, with one length, a whole number of lengths apart and with
# different contents, before a track counts as Auro-3D. One block can pass by chance; upstream accepts one.
NEEDED_BLOCKS = 3
SYNC_SAMPLES = 16
SHORTEST_BLOCK = 64

# How much is read: parts of this many seconds, at these places. A short track is read from end to end.
PART_SECONDS = 5
WHOLE_UP_TO_SECONDS = 30
EARLY_PART_SECONDS = 20
LATER_PARTS = (0.25, 0.5, 0.75)
# Limits. A track that reaches one of them without a result is NOT_CHECKED.
TRACK_SECONDS = 30
PART_BYTES = 48 * 1024 * 1024
CHECKSUMS_PER_CHANNEL = 4000

_LOW_BIT = bytes(value & 1 for value in range(256))
_SYNC = b'\x01' * SYNC_SAMPLES


class Incomplete(Exception):
    """A part could not be examined in full, so the track cannot be reported as NOT_FOUND."""


def block_length(low):
    """The length, in samples, that a block starting here claims, or None if this cannot be a block start.

    low holds the lowest byte of each of the block's first sixteen samples.
    """
    # Bit 2 of the first eight samples gives bits 11 down to 4 of the length.
    value = 0
    for byte in low[:8]:
        value = value << 1 | byte >> 2 & 1
    value <<= 4
    length = 1000 if value == 0x3D0 else value + 16
    # Bit 2 of samples 12 to 15 is a setting that upstream accepts only below 12.
    setting = 0
    for byte in low[12:16]:
        setting = setting << 1 | byte >> 2 & 1
    if setting >= 12 or length < SHORTEST_BLOCK:
        return None
    return length


def claimed_checksum(low):
    """The checksum a block carries: bit 1 of each of its first sixteen samples, first sample highest."""
    value = 0
    for byte in low[:SYNC_SAMPLES]:
        value = value << 1 | byte >> 1 & 1
    return value


def block_checksum(block):
    """CRC-16 (polynomial 0x1021, start 0, inverted) of a block of 24-bit little-endian samples, with the bits
    that carry the checksum itself read as 0.
    """
    data = bytearray(block)
    for sample in range(SYNC_SAMPLES):
        data[3 * sample] &= 0xFD
    return binascii.crc_hqx(bytes(data), 0) ^ 0xFFFF


def channel_has_blocks(channel, deadline=None):
    """Whether one channel's samples, three bytes each, hold enough consistent checksummed blocks."""
    low = bytes(channel[0::3])
    bits = low.translate(_LOW_BIT)
    found = {}
    checksums = position = 0
    while (start := bits.find(_SYNC, position)) >= 0:
        end = bits.find(0, start + SYNC_SAMPLES)
        end = len(bits) if end < 0 else end
        position = end + 1
        # The block starts where the run of ones starts, or, after data that ended in ones, sixteen before its end.
        for first in sorted({start, end - SYNC_SAMPLES}):
            head = low[first:first + SYNC_SAMPLES]
            length = block_length(head)
            if length is None or first + length > len(low):
                continue
            checksums += 1
            if checksums > CHECKSUMS_PER_CHANNEL or deadline is not None and time.monotonic() > deadline:
                raise Incomplete('the limit for checking was reached')
            block = bytes(channel[3 * first:3 * (first + length)])
            if block_checksum(block) != claimed_checksum(head):
                continue
            # A repeated stretch of sound repeats a lucky block, so only different blocks count.
            same_grid = found.setdefault((length, first % length), set())
            same_grid.add(block)
            if len(same_grid) >= NEEDED_BLOCKS:
                return True
    return False


def samples_have_blocks(samples, channels, deadline=None):
    """Whether any channel of interleaved 24-bit little-endian samples holds Auro-3D blocks."""
    frames = len(samples) // (3 * channels)
    view = memoryview(samples)[:frames * 3 * channels]
    unfinished = None
    for number in range(channels):
        if deadline is not None and time.monotonic() > deadline:
            raise Incomplete('the limit for checking was reached')
        channel = bytearray(frames * 3)
        for byte in range(3):
            channel[byte::3] = view[3 * number + byte::3 * channels]
        try:
            if channel_has_blocks(channel, deadline):
                return True
        except Incomplete as reason:
            unfinished = reason
    if unfinished:
        raise unfinished
    return False


def part_starts(duration):
    """Where to read, in seconds from the start of the file."""
    if not duration or duration <= 0:
        return [0, EARLY_PART_SECONDS]
    if duration <= WHOLE_UP_TO_SECONDS:
        return list(range(0, max(1, int(-(-duration // PART_SECONDS))) * PART_SECONDS, PART_SECONDS))
    starts = []
    for start in (0, EARLY_PART_SECONDS, *(int(duration * share) for share in LATER_PARTS)):
        if all(abs(start - other) >= PART_SECONDS for other in starts):
            starts.append(start)
    return sorted(starts)


def _exactly(stream, count):
    data = stream.read(count)
    if len(data) != count:
        raise EOFError
    return data


def _wave_format(stream):
    """Read a WAV header up to its samples. Returns the channel count and sample rate."""
    if _exactly(stream, 12)[:4] != b'RIFF':
        raise EOFError
    layout = None
    while True:
        name, size = struct.unpack('<4sI', _exactly(stream, 8))
        if name == b'data':
            if layout is None:
                raise EOFError
            return layout
        body = _exactly(stream, size + (size & 1))
        if name == b'fmt ':
            layout = struct.unpack_from('<HI', body, 2)


def read_part(ffmpeg, path, index, start, deadline):
    """Decode one part of a track to 24-bit samples in memory. Returns (samples, channels).

    The samples are empty when the track has nothing there. FFmpeg is always ended before this returns,
    including when the job is stopped.
    """
    # -t bounds FFmpeg's own work if this process is ended without a chance to end it.
    command = [ffmpeg, '-v', 'error', '-nostdin', *(('-ss', str(start)) if start else ()), '-i', str(path),
               '-map', f'0:{index}', '-t', str(PART_SECONDS), '-c:a', 'pcm_s24le', '-f', 'wav', 'pipe:1']
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise Incomplete('the time limit was reached')
    process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL)
    expired = threading.Event()

    def expire():
        expired.set()
        process.kill()

    timer = threading.Timer(remaining, expire)
    timer.daemon = True
    try:
        timer.start()
        samples, channels = b'', 0
        try:
            channels, rate = _wave_format(process.stdout)
            wanted = PART_SECONDS * rate * channels * 3
            if not channels or not rate or wanted > PART_BYTES:
                raise Incomplete('the sound has too many channels or too high a sample rate')
            samples = process.stdout.read(wanted)
        except EOFError:
            pass
        complete = channels and len(samples) == wanted
        if not complete:
            process.wait()
        if expired.is_set():
            raise Incomplete('the time limit was reached')
        if not complete and process.returncode:
            raise Incomplete('FFmpeg could not decode it')
        return samples, channels
    finally:
        timer.cancel()
        if process.poll() is None:
            process.kill()
        process.stdout.close()
        process.wait()


def check_track(ffmpeg, path, index, duration=None, deadline=None):
    """Examine one lossless audio track. index counts the file's tracks as FFmpeg does.

    Returns (state, reason), where reason says why a track is NOT_CHECKED and is otherwise None. The track must be
    lossless: decoding has to give the stored samples exactly.
    """
    limit = time.monotonic() + TRACK_SECONDS
    deadline = limit if deadline is None else min(limit, deadline)
    problem, sound = None, False
    for start in part_starts(duration):
        try:
            samples, channels = read_part(ffmpeg, path, index, start, deadline)
            if not samples:
                continue
            if samples_have_blocks(samples, channels, deadline):
                return DETECTED, None
            sound = sound or samples.count(0) != len(samples)
        except (Incomplete, OSError) as error:
            LOG.info('Auro-3D check of track %s from %s s: %s.', index + 1, start, error)
            problem = str(error)
    if problem:
        return NOT_CHECKED, problem
    if not sound:
        return NOT_CHECKED, 'the parts read held no sound'
    return NOT_FOUND, None
