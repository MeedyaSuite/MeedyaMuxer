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
no blocks. It is not proof that a track is not Auro-3D. It has been tried on one real Auro-3D film (2 December 2026), where both of its Auro-3D tracks were detected and its Atmos track was not.

A part counts as read only when FFmpeg reported no error, gave lossless samples, and gave as much sound as the file
holds there. Otherwise the track is NOT_CHECKED, unless blocks were found.
"""
import binascii
import json
import logging
from pathlib import Path
import re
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
# The most lines kept of what FFmpeg says about one part. TrueHD, with the shortest frames, needs about 12,000.
LOG_LINES = 100_000
CHECKSUMS_PER_CHANNEL = 4000
# How many seconds a part may lack of the sound its packets cover, and of the length the track states.
SHORT_BY = 0.1
STATED_SHORT_BY = 1.0
# A DTS-HD MA decoder that is not yet in step after a seek may give this much of the lossy core first, in seconds.
LOSSY_AT_START = 0.5
# FFmpeg says the first of these at error level of healthy TrueHD in MKV after a seek, and the second of an MP4 or M4A
# whose chapter list points at a track the file does not hold (#216). Neither says anything about the sound.
HARMLESS_ERRORS = ('File is broken, keyframes not correctly marked!', 'Referenced QT chapter track not found')
_ERROR = re.compile(r'^(?:\[[^\]]*\] )*\[(?:error|fatal|panic)\] (.*)')
_FRAME = re.compile(r'ashowinfo[^\]]*\] \[info\] n:.*? fmt:(\w+) .*?rate:(\d+) nb_samples:(\d+)')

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


def _decode_problem(log):
    """What FFmpeg's log says went wrong with a decode, or None.

    The log holds each message with its level, and a line from the ashowinfo filter for each decoded frame.
    """
    lossless = False
    lossy = 0
    for line in log:
        if frame := _FRAME.search(line):
            if not frame[1].startswith(('flt', 'dbl')):
                lossless = True
            elif lossless:
                return 'part of it was decoded as lossy sound'
            else:
                lossy += int(frame[3]) / int(frame[2])
        elif (error := _ERROR.match(line)) and error[1].strip() not in HARMLESS_ERRORS:
            LOG.info('FFmpeg: %s', line.strip())
            return 'FFmpeg reported errors while decoding it'
    if lossy and (not lossless or lossy > LOSSY_AT_START):
        return 'it was decoded as lossy sound'
    return None


def read_part(ffmpeg, path, index, start, deadline):
    """Decode one part of a track to 24-bit samples in memory. Returns (samples, channels, rate, problem).

    The samples are empty when nothing was decoded there. problem says why what was decoded cannot be relied on, or
    is None. FFmpeg is always ended before this returns, including when the job is stopped.
    """
    # -t bounds FFmpeg's own work if this process is ended without a chance to end it. It asks for twice the part,
    # because it counts by timestamps, which in a trimmed file can leave a healthy part short. Only the part is kept.
    command = [ffmpeg, '-hide_banner', '-nostats', '-v', 'level+info', '-nostdin',
               '-err_detect', 'crccheck+bitstream+buffer', *(('-ss', str(start)) if start else ()), '-i', str(path),
               '-map', f'0:{index}', '-t', str(2 * PART_SECONDS), '-af', 'ashowinfo', '-c:a', 'pcm_s24le', '-f', 'wav',
               'pipe:1']
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise Incomplete('the time limit was reached')
    process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    expired = threading.Event()

    def expire():
        expired.set()
        process.kill()

    log = []

    def listen():
        for line in process.stderr:
            line = line.decode(errors='replace')
            # Only these lines matter, and a damaged file can print very many others.
            if len(log) < LOG_LINES and ('ashowinfo' in line or _ERROR.match(line)):
                log.append(line)

    timer = threading.Timer(remaining, expire)
    timer.daemon = True
    listener = threading.Thread(target=listen, daemon=True)
    try:
        timer.start()
        listener.start()
        samples, channels, rate = b'', 0, 0
        try:
            channels, rate = _wave_format(process.stdout)
            wanted = PART_SECONDS * rate * channels * 3
            if not channels or not rate or wanted > PART_BYTES:
                raise Incomplete('the sound has too many channels or too high a sample rate')
            samples = process.stdout.read(wanted)
            # Let FFmpeg finish, so that everything it has to report is heard.
            while process.stdout.read(1 << 16):
                pass
        except EOFError:
            pass
        process.wait()
        listener.join()
        if expired.is_set():
            raise Incomplete('the time limit was reached')
        problem = _decode_problem(log)
        if process.returncode or not channels:
            problem = 'FFmpeg could not decode it'
        return samples, channels, rate, problem
    finally:
        timer.cancel()
        if process.poll() is None:
            process.kill()
        process.wait()
        if listener.ident:
            listener.join()
        process.stdout.close()
        process.stderr.close()


def _ask(ffprobe, path, index, deadline, *options):
    """FFprobe's answer about one track. Any error it reports leaves the part unexplained."""
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise Incomplete('the time limit was reached')
    try:
        result = subprocess.run((ffprobe, '-v', 'error', '-select_streams', str(index), *options, '-of', 'json',
                                 str(path)), stdin=subprocess.DEVNULL, capture_output=True, timeout=remaining)
    except subprocess.TimeoutExpired:
        raise Incomplete('the time limit was reached') from None
    errors = [line for line in result.stderr.decode(errors='replace').splitlines()
              if line.strip() and not line.strip().endswith(HARMLESS_ERRORS)]
    try:
        if result.returncode or errors:
            raise ValueError
        return json.loads(result.stdout)
    except ValueError:
        raise Incomplete('less sound was decoded than expected, and the file could not be read to see why') from None


def _seconds(value):
    """A time FFprobe gives, as seconds or as hours:minutes:seconds, or None."""
    try:
        total = 0.0
        for part in str(value).split(':'):
            total = total * 60 + float(part)
        return total
    except ValueError:
        return None


def short_part_problem(ffprobe, path, index, start, decoded, deadline):
    """Why a part that gave only decoded seconds of sound is not explained by the file, or None.

    A track may start late or end early. What explains a short part is that the track's packets there cover no more
    than was decoded, and that the track does not say it lasts longer than they do.
    """
    facts = _ask(ffprobe, path, index, deadline, '-show_entries',
                 'format=format_name,start_time:stream=start_time,duration:stream_tags=DURATION')
    origin = _seconds(facts.get('format', {}).get('start_time')) or 0
    stream = (facts.get('streams') or [{}])[0]
    low = origin + start
    high = low + PART_SECONDS

    def packets(interval):
        found = _ask(ffprobe, path, index, deadline, '-read_intervals', interval, '-show_entries',
                     'packet=pts_time,duration_time').get('packets', [])
        return sorted((at, _seconds(packet.get('duration_time')) or 0) for packet in found
                      if (at := _seconds(packet.get('pts_time'))) is not None)

    found = packets(f'{max(0, low - 1):f}%{high + 1:f}')
    covered, reached = 0.0, low
    for number, (at, length) in enumerate(found):
        if not length:
            # Not every packet states its length. It lasts until the next one, within reason.
            nearby = found[number + 1][0] - at if number + 1 < len(found) else at - found[number - 1][0]
            length = min(max(nearby, 0), 0.5) if len(found) > 1 else 0
        begin, end = max(at, reached), min(at + length, high)
        if end > begin:
            covered += end - begin
            reached = end
    if covered - decoded > SHORT_BY:
        return 'less sound was decoded than the file holds there'
    # MP4, MOV, FLAC and WAV state how long a track lasts. MKV may state a DURATION for it, which some writers give as
    # the length and others as the end, so it is taken as the earliest the track can end. What FFprobe gives as an
    # MKV track's own duration can be the whole file's. Other files' lengths are estimates and are not used.
    kinds = set(str(facts.get('format', {}).get('format_name', '')).split(','))
    ends = None
    if kinds & {'mov', 'flac', 'wav'}:
        length = _seconds(stream.get('duration'))
        if length is not None:
            begin = _seconds(stream.get('start_time'))
            ends = (origin if begin is None else begin) + length
    elif 'matroska' in kinds:
        stated = _seconds(next((value for key, value in stream.get('tags', {}).items() if key == 'DURATION'), None))
        if stated is not None:
            ends = origin + max(0, stated - max(origin, 0))
    if ends is not None:
        first = packets('%+#1')
        begins = first[0][0] if first else low
        if min(ends, high) - max(reached, begins, low) > STATED_SHORT_BY:
            return 'the track says it lasts longer than the sound that could be read'
    return None


def check_track(ffmpeg, path, index, duration=None, deadline=None, ffprobe=None):
    """Examine one lossless audio track. index counts the file's tracks as FFmpeg does.

    Returns (state, reason), where reason says why a track is NOT_CHECKED and is otherwise None. The track must be
    lossless: decoding has to give the stored samples exactly. ffprobe, by default the one beside ffmpeg, is used
    only to explain a part that gave less sound than asked for.
    """
    ffprobe = ffprobe or str(Path(ffmpeg).with_name('ffprobe'))
    limit = time.monotonic() + TRACK_SECONDS
    deadline = limit if deadline is None else min(limit, deadline)
    problem, sound = None, False
    for start in part_starts(duration):
        try:
            samples, channels, rate, trouble = read_part(ffmpeg, path, index, start, deadline)
            # Blocks that pass their checksums count, whatever else went wrong.
            if samples and samples_have_blocks(samples, channels, deadline):
                return DETECTED, None
            sound = sound or samples.count(0) != len(samples)
            if not trouble:
                decoded = len(samples) / (3 * channels * rate)
                if decoded < PART_SECONDS - SHORT_BY:
                    trouble = short_part_problem(ffprobe, path, index, start, decoded, deadline)
            if trouble:
                raise Incomplete(trouble)
        except (Incomplete, OSError) as error:
            LOG.info('Auro-3D check of track %s from %s s: %s.', index + 1, start, error)
            problem = str(error)
    if problem:
        return NOT_CHECKED, problem
    if not sound:
        return NOT_CHECKED, 'the parts read held no sound'
    return NOT_FOUND, None
