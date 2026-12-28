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

# Where this fits: remux_helper.py imports this module and calls check_track (through its Auro-3D track check, which
# caches results per file and track) so that a lossless track that carries Auro-3D is flagged and protected from being
# converted away. Copying the detector rather than waiting for MediaInfo is D-066; tracks that could not be checked are
# protected rather than assumed clean (D-069). FFmpeg and FFprobe options used: https://ffmpeg.org/ffmpeg.html and
# https://ffmpeg.org/ffprobe.html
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
# Standard-library modules: binascii for the CRC-16, json for FFprobe's answers, logging for diagnostic notes, pathlib to
# find ffprobe beside ffmpeg, re for FFmpeg log lines, struct for the WAV header, subprocess to run FFmpeg and FFprobe,
# threading for the watchdog timer and the log reader, time for monotonic deadlines.
import binascii
# json parses FFprobe's answers (https://docs.python.org/3/library/json.html).
import json
# logging writes diagnostic notes (https://docs.python.org/3/library/logging.html).
import logging
# Path finds ffprobe beside ffmpeg (https://docs.python.org/3/library/pathlib.html).
from pathlib import Path
# re reads FFmpeg log lines (https://docs.python.org/3/library/re.html).
import re
# struct writes the WAV header (https://docs.python.org/3/library/struct.html).
import struct
# subprocess runs FFmpeg and FFprobe (https://docs.python.org/3/library/subprocess.html).
import subprocess
# threading runs the watchdog timer and the log reader (https://docs.python.org/3/library/threading.html).
import threading
# time gives monotonic deadlines (https://docs.python.org/3/library/time.html).
import time

# Module logger; messages go to the app's normal log, named after this module.
LOG = logging.getLogger(__name__)

# The three answers a track can get. They are plain strings because the caller stores and shows them as they are.
DETECTED, NOT_FOUND, NOT_CHECKED = 'detected', 'not found', 'not checked'

# Blocks that must pass the checksum, in one channel, with one length, a whole number of lengths apart and with
# different contents, before a track counts as Auro-3D. One block can pass by chance; upstream accepts one.
# How many different checksum-passing blocks one channel must hold (see the comment above) to count as Auro-3D.
NEEDED_BLOCKS = 3
# A block starts with this many samples whose lowest bit is 1; the search looks for that run.
SYNC_SAMPLES = 16
# Shortest block length, in samples, that is accepted; a shorter claim is treated as chance.
SHORTEST_BLOCK = 64

# How much is read: parts of this many seconds, at these places. A short track is read from end to end.
# Length, in seconds, of one part that is decoded and examined.
PART_SECONDS = 5
# A track no longer than this many seconds is read from end to end, in consecutive parts.
WHOLE_UP_TO_SECONDS = 30
# For a longer track the second part starts this many seconds in (the first part starts at 0).
EARLY_PART_SECONDS = 20
# The remaining parts start at these fractions of the track's length: a quarter, a half and three quarters through.
LATER_PARTS = (0.25, 0.5, 0.75)
# Limits. A track that reaches one of them without a result is NOT_CHECKED.
# Most seconds one track may take in total before it is given up as NOT_CHECKED.
TRACK_SECONDS = 30
# Most bytes of decoded sound one part may need (48 MiB). A part needing more (many channels or a very high sample
# rate) is not read and the track is NOT_CHECKED.
PART_BYTES = 48 * 1024 * 1024
# The most lines kept of what FFmpeg says about one part. TrueHD, with the shortest frames, needs about 12,000.
LOG_LINES = 100_000
# Most checksums worked out for one channel of one part; a channel that reaches it raises Incomplete.
CHECKSUMS_PER_CHANNEL = 4000
# How many seconds a part may lack of the sound its packets cover, and of the length the track states.
# Seconds a part may fall short of the sound its packets cover before the shortfall is called a problem.
SHORT_BY = 0.1
# Seconds a part may fall short of the length the track states before the shortfall is called a problem.
STATED_SHORT_BY = 1.0
# A DTS-HD MA decoder that is not yet in step after a seek may give this much of the lossy core first, in seconds.
LOSSY_AT_START = 0.5
# FFmpeg says the first of these at error level of healthy TrueHD in MKV after a seek, and the second of an MP4 or M4A
# whose chapter list points at a track the file does not hold (#216). Neither says anything about the sound.
HARMLESS_ERRORS = ('File is broken, keyframes not correctly marked!', 'Referenced QT chapter track not found')
# Matches an FFmpeg log line at error, fatal or panic level; group 1 is the message after the level tag. Leading
# bracketed tags (such as the program name) are skipped.
_ERROR = re.compile(r'^(?:\[[^\]]*\] )*\[(?:error|fatal|panic)\] (.*)')
# Matches the per-frame line of the ashowinfo filter. Groups: sample format name, sample rate, samples in the frame.
# A format starting flt or dbl is floating point, which FFmpeg gives for lossy codecs.
_FRAME = re.compile(r'ashowinfo[^\]]*\] \[info\] n:.*? fmt:(\w+) .*?rate:(\d+) nb_samples:(\d+)')

# Lookup table for bytes.translate: maps every byte value 0 to 255 to its lowest bit (0 or 1).
_LOW_BIT = bytes(value & 1 for value in range(256))
# The sync pattern: sixteen bytes of value 1, that is sixteen samples whose lowest bit is set.
_SYNC = b'\x01' * SYNC_SAMPLES


# Raised when a part or a whole track cannot be examined in full (a time or size limit, or decode trouble). Its text
# is the reason the track is reported as NOT_CHECKED.
class Incomplete(Exception):
    """A part could not be examined in full, so the track cannot be reported as NOT_FOUND."""


# Work out how long a block is from the lowest byte of its first sixteen samples (bit 2 of those bytes holds it).
# Parameter low: the lowest byte of each of the block's first sixteen samples.
# Returns the length the block claims, in samples, or None if these values cannot start a block.
def block_length(low):
    """The length, in samples, that a block starting here claims, or None if this cannot be a block start.

    low holds the lowest byte of each of the block's first sixteen samples.
    """
    # Bit 2 of the first eight samples gives bits 11 down to 4 of the length.
    # Start with no bits gathered; the loop below builds the length bits.
    value = 0
    # Go through the first eight samples in order.
    for byte in low[:8]:
        # Shift the bits gathered so far left by one and add this sample's bit 2 (byte >> 2 & 1: shift right, keep one bit).
        value = value << 1 | byte >> 2 & 1
    # The low four bits of a length are not stored (they are always 0 here), so move the value into place.
    value <<= 4
    # The value 0x3D0 is a special code for 1000 samples; any other value gives the length value + 16.
    length = 1000 if value == 0x3D0 else value + 16
    # Bit 2 of samples 12 to 15 is a setting that upstream accepts only below 12.
    # Gather the four setting bits in the same way.
    setting = 0
    # Go through samples 12 to 15 of the block.
    for byte in low[12:16]:
        # Add this sample's bit 2 at the bottom of the setting.
        setting = setting << 1 | byte >> 2 & 1
    # Reject the candidate if the setting is 12 or more (upstream's rule) or the block would be shorter than allowed.
    if setting >= 12 or length < SHORTEST_BLOCK:
        # None tells the caller this is not a block start.
        return None
    # A plausible block: report its claimed length.
    return length


# Read the 16-bit checksum a block claims for itself.
# Parameter low: the lowest byte of each of the block's samples (only the first sixteen are used).
# Returns the claimed checksum as an integer from 0 to 65535.
def claimed_checksum(low):
    """The checksum a block carries: bit 1 of each of its first sixteen samples, first sample highest."""
    # Start with no bits gathered.
    value = 0
    # Bit 1 (the second-lowest) of each of the first sixteen samples holds one bit of the checksum.
    for byte in low[:SYNC_SAMPLES]:
        # Shift left and add this sample's bit 1, so the first sample is the top bit.
        value = value << 1 | byte >> 1 & 1
    # Hand back the assembled 16-bit number.
    return value


# Work out the checksum a block should have, so it can be compared with the one it claims.
# Parameter block: the block's samples as bytes, three bytes per 24-bit little-endian sample.
# Returns an integer from 0 to 65535. binascii.crc_hqx is a CRC-16 with polynomial 0x1021
# (https://docs.python.org/3/library/binascii.html); start value 0 and the final inversion (xor 0xFFFF) match upstream.
def block_checksum(block):
    """CRC-16 (polynomial 0x1021, start 0, inverted) of a block of 24-bit little-endian samples, with the bits
    that carry the checksum itself read as 0.
    """
    # Work on a copy in a bytearray so the caller's data is not changed.
    data = bytearray(block)
    # The checksum bits live in the first sixteen samples.
    for sample in range(SYNC_SAMPLES):
        # Clear bit 1 (mask 0xFD is 11111101) of the lowest byte of the sample; those bits carry the checksum
        # itself, so they count as 0 when it is calculated. Byte 3*sample is the lowest byte because samples
        # are little-endian.
        data[3 * sample] &= 0xFD
    # Return the CRC of the edited bytes, inverted with xor 0xFFFF.
    return binascii.crc_hqx(bytes(data), 0) ^ 0xFFFF


# Search one channel for Auro-3D blocks.
# Parameter channel: that channel's samples, three bytes each (24-bit little-endian).
# Parameter deadline: a time.monotonic() value after which the search stops (None means no time limit).
# Returns True once enough different, checksum-correct blocks sit on one grid, otherwise False.
# Raises Incomplete if the checksum limit or the deadline is reached first.
def channel_has_blocks(channel, deadline=None):
    """Whether one channel's samples, three bytes each, hold enough consistent checksummed blocks."""
    # Every third byte, starting at the first, is the lowest byte of a sample (little-endian).
    low = bytes(channel[0::3])
    # Reduce each of those bytes to its lowest bit, so the sync run can be found with one bytes.find call.
    bits = low.translate(_LOW_BIT)
    # Blocks found so far: key is (length, position within a length-sized grid), value is the set of different blocks.
    found = {}
    # checksums counts checksums worked out; position is where the next search for a sync run begins. Both start at 0.
    checksums = position = 0
    # Find the next run of sixteen ones. The walrus operator := assigns start and tests it in one expression.
    while (start := bits.find(_SYNC, position)) >= 0:
        # Find where the run of ones ends: the next 0 bit.
        end = bits.find(0, start + SYNC_SAMPLES)
        # No 0 bit means the run goes to the end of the data.
        end = len(bits) if end < 0 else end
        # The next search starts after this run.
        position = end + 1
        # The block starts where the run of ones starts, or, after data that ended in ones, sixteen before its end.
        # Try the start of the run and the position sixteen before its end. A set removes the duplicate when they are the same.
        for first in sorted({start, end - SYNC_SAMPLES}):
            # The lowest bytes of the sixteen samples at this candidate start.
            head = low[first:first + SYNC_SAMPLES]
            # Ask what length a block starting here would claim.
            length = block_length(head)
            # Skip a candidate that is not a block start or would run past the end of the data.
            if length is None or first + length > len(low):
                # Try the next candidate.
                continue
            # Count this checksum against the limit.
            checksums += 1
            # Give up when too many checksums have been worked out or the deadline has passed; the result is then incomplete.
            if checksums > CHECKSUMS_PER_CHANNEL or deadline is not None and time.monotonic() > deadline:
                # Stop with an incomplete result.
                raise Incomplete('the limit for checking was reached')
            # Cut out the whole block. Sample n starts at byte 3*n, so the slice is bytes 3*first up to 3*(first+length).
            block = bytes(channel[3 * first:3 * (first + length)])
            # A block whose worked-out checksum differs from the one it claims is chance, not Auro-3D; try the next candidate.
            if block_checksum(block) != claimed_checksum(head):
                # Try the next candidate.
                continue
            # A repeated stretch of sound repeats a lucky block, so only different blocks count.
            # Blocks of a real stream sit a whole number of lengths apart, so the key is the length and the position within one
            # length. setdefault returns the set already held for the key, or stores and returns an empty one.
            same_grid = found.setdefault((length, first % length), set())
            # Add this block's bytes; a set ignores a block identical to one already held.
            same_grid.add(block)
            # Enough different blocks on one grid mean this channel holds Auro-3D.
            if len(same_grid) >= NEEDED_BLOCKS:
                # Report success at once; the other channels need not be searched.
                return True
    # No consistent blocks in this channel.
    return False


# Check every channel of interleaved samples for Auro-3D blocks.
# Parameter samples: bytes of interleaved 24-bit little-endian samples (all channels of frame 0, then frame 1, ...).
# Parameter channels: how many channels are interleaved.
# Parameter deadline: as in channel_has_blocks.
# Returns True if any channel holds blocks, otherwise False.
# Raises Incomplete if the deadline passed, or some channel could not be finished and no channel had blocks.
def samples_have_blocks(samples, channels, deadline=None):
    """Whether any channel of interleaved 24-bit little-endian samples holds Auro-3D blocks."""
    # Number of complete frames (one sample per channel each); a partial last frame is ignored.
    frames = len(samples) // (3 * channels)
    # A memoryview slices the data without copying it; the slice drops any partial last frame.
    view = memoryview(samples)[:frames * 3 * channels]
    # Holds the last Incomplete so it can be raised once the other channels have been tried.
    unfinished = None
    # Take the channels one at a time.
    for number in range(channels):
        # Stop early if the deadline has passed.
        if deadline is not None and time.monotonic() > deadline:
            # Stop with an incomplete result.
            raise Incomplete('the limit for checking was reached')
        # Buffer for this one channel's samples, three bytes each.
        channel = bytearray(frames * 3)
        # For each byte position within a sample, copy that byte from every frame.
        for byte in range(3):
            # The extended slice [a::b] steps through the interleaved data: 3 bytes per sample, 3*channels bytes per frame.
            channel[byte::3] = view[3 * number + byte::3 * channels]
        # channel_has_blocks may raise Incomplete, which is handled below.
        try:
            # A channel with blocks answers the whole question.
            if channel_has_blocks(channel, deadline):
                # No need to look at other channels.
                return True
        # This channel could not be finished; remember why and carry on with the next channel.
        except Incomplete as reason:
            # Remember the reason (the last one wins).
            unfinished = reason
    # No channel had blocks but one was unfinished, so the track cannot be called NOT_FOUND.
    if unfinished:
        # Pass on the Incomplete that was held.
        raise unfinished
    # Every channel was fully examined and none held blocks.
    return False


# Decide where in the track to read.
# Parameter duration: the track's length in seconds, or None when unknown.
# Returns a sorted list of start times in seconds, each to be read for PART_SECONDS. An unknown length gives the start
# and 20 s in. A short track is covered end to end; a longer one gets the start, 20 s in, and 25, 50 and 75 percent.
def part_starts(duration):
    """Where to read, in seconds from the start of the file."""
    # Unknown or nonsensical length: read the beginning and the early part only.
    if not duration or duration <= 0:
        # Read the beginning and the early part.
        return [0, EARLY_PART_SECONDS]
    # A short track: consecutive parts. -(-x // n) is ceiling division (rounds up) without importing math; max(1, ...)
    # guarantees at least one part.
    if duration <= WHOLE_UP_TO_SECONDS:
        # Parts of PART_SECONDS each, covering the whole length (the ceiling division -(-x // n) rounds up).
        return list(range(0, max(1, int(-(-duration // PART_SECONDS))) * PART_SECONDS, PART_SECONDS))
    # A long track: start with an empty list of chosen starts.
    starts = []
    # Candidates: the beginning, 20 s in, then a quarter, half and three quarters of the way through (generator expression).
    for start in (0, EARLY_PART_SECONDS, *(int(duration * share) for share in LATER_PARTS)):
        # Keep a candidate only if it is a full part away from every start already kept, so parts do not overlap.
        if all(abs(start - other) >= PART_SECONDS for other in starts):
            # Keep it.
            starts.append(start)
    # Return the starts in time order.
    return sorted(starts)


# Read exactly count bytes from a stream. Raises EOFError when the stream ends first, because read() can return less.
def _exactly(stream, count):
    # Ask for count bytes.
    data = stream.read(count)
    # Fewer bytes than asked means the stream ended early.
    if len(data) != count:
        # Signal the end of data to the caller.
        raise EOFError
    # Hand back the full amount.
    return data


# Read a WAV header from FFmpeg's pipe up to where the sample data begins.
# Parameter stream: a readable binary stream (FFmpeg's stdout).
# Returns (channel count, sample rate). Raises EOFError if the header is cut short or has no format chunk.
# A WAV file is a RIFF file made of chunks, each an 8-byte header (a 4-letter name and a little-endian 32-bit size)
# followed by a body.
def _wave_format(stream):
    """Read a WAV header up to its samples. Returns the channel count and sample rate."""
    # The first 12 bytes are 'RIFF', a size and 'WAVE'. Only the 'RIFF' tag is checked; anything else is not a WAV stream.
    if _exactly(stream, 12)[:4] != b'RIFF':
        # Not a WAV stream: treated like a truncated one.
        raise EOFError
    # No format chunk seen yet.
    layout = None
    # Walk the chunks until the sample data starts.
    while True:
        # struct.unpack with '<4sI' reads a 4-byte name and a little-endian unsigned 32-bit size.
        name, size = struct.unpack('<4sI', _exactly(stream, 8))
        # The data chunk marks where the samples start, so stop here and leave them in the stream.
        if name == b'data':
            # Samples without a format description cannot be used.
            if layout is None:
                # Treated like a truncated header.
                raise EOFError
            # Hand back (channels, rate).
            return layout
        # Read and drop this chunk's body. RIFF pads an odd-sized chunk with one byte, hence size + (size & 1).
        body = _exactly(stream, size + (size & 1))
        # The format chunk is the one that is wanted.
        if name == b'fmt ':
            # Skip the 2-byte format tag (offset 2) and read the channel count (unsigned 16-bit) and sample rate (unsigned 32-bit),
            # both little-endian, as the pair returned.
            layout = struct.unpack_from('<HI', body, 2)


# Judge FFmpeg's log of one decode.
# Parameter log: the kept lines, in order: error lines and one ashowinfo line per decoded frame.
# Returns a short sentence saying what is wrong, or None when the decode looks sound.
# A problem is a real error line, lossy sound after lossless, or more lossy sound at the start than is tolerated.
def _decode_problem(log):
    """What FFmpeg's log says went wrong with a decode, or None.

    The log holds each message with its level, and a line from the ashowinfo filter for each decoded frame.
    """
    # Whether a lossless frame has been seen yet.
    lossless = False
    # Seconds of lossy sound seen so far.
    lossy = 0
    # Go through the log in order.
    for line in log:
        # A frame line: group 1 is the sample format, 2 the rate, 3 the number of samples in the frame.
        if frame := _FRAME.search(line):
            # Floating-point formats (flt, dbl) are what FFmpeg gives for lossy codecs; integer formats are lossless.
            if not frame[1].startswith(('flt', 'dbl')):
                # Remember that lossless sound was seen.
                lossless = True
            # A lossy frame after lossless ones.
            elif lossless:
                # The decoder fell back to lossy sound part way through the part: report it at once.
                return 'part of it was decoded as lossy sound'
            # A lossy frame before any lossless one: add its length in seconds (samples divided by rate).
            else:
                # Add this frame's seconds to the lossy total.
                lossy += int(frame[3]) / int(frame[2])
        # Any other line is an error message unless it is one of the harmless ones.
        elif (error := _ERROR.match(line)) and error[1].strip() not in HARMLESS_ERRORS:
            # Note the line in the log for diagnosis.
            LOG.info('FFmpeg: %s', line.strip())
            # Report it as the problem.
            return 'FFmpeg reported errors while decoding it'
    # Some lossy sound at the start is tolerated up to LOSSY_AT_START seconds when lossless frames follow it (a DTS-HD MA
    # decoder just after a seek can give its lossy core first). With no lossless frame at all, any lossy sound is a problem.
    if lossy and (not lossless or lossy > LOSSY_AT_START):
        # Report it.
        return 'it was decoded as lossy sound'
    # Nothing wrong found.
    return None


# Decode one part of a track with FFmpeg to 24-bit samples held in memory.
# Parameter ffmpeg: path to the ffmpeg program.
# Parameter path: the media file.
# Parameter index: the stream number as FFmpeg counts it (used as -map 0:index).
# Parameter start: where to begin, in seconds.
# Parameter deadline: a time.monotonic() value; FFmpeg is killed when it passes.
# Returns (samples, channels, rate, problem) as described in the docstring.
# Raises Incomplete if the time is already up, runs out, or the sound would be too large to hold.
# Side effects: starts an FFmpeg process, a timer thread and a log-reading thread; all are ended before returning.
# FFmpeg options: -hide_banner -nostats and -v level+info keep the log short but tagged with levels; -nostdin stops it
# reading the keyboard; -err_detect makes it report damage; -ss before -i seeks quickly; -af ashowinfo prints a line
# per decoded frame; pcm_s24le in a wav container writes 24-bit samples to stdout (pipe:1).
def read_part(ffmpeg, path, index, start, deadline):
    """Decode one part of a track to 24-bit samples in memory. Returns (samples, channels, rate, problem).

    The samples are empty when nothing was decoded there. problem says why what was decoded cannot be relied on, or
    is None. FFmpeg is always ended before this returns, including when the job is stopped.
    """
    # The command, as a list so that no shell is involved and no quoting is needed.
    # -t bounds FFmpeg's own work if this process is ended without a chance to end it. It asks for twice the part,
    # because it counts by timestamps, which in a trimmed file can leave a healthy part short. Only the part is kept.
    command = [ffmpeg, '-hide_banner', '-nostats', '-v', 'level+info', '-nostdin',
               '-err_detect', 'crccheck+bitstream+buffer', *(('-ss', str(start)) if start else ()), '-i', str(path),
               '-map', f'0:{index}', '-t', str(2 * PART_SECONDS), '-af', 'ashowinfo', '-c:a', 'pcm_s24le', '-f', 'wav',
               'pipe:1']
    # Seconds left before the deadline.
    remaining = deadline - time.monotonic()
    # No time left: do not start FFmpeg at all.
    if remaining <= 0:
        # Report the time limit.
        raise Incomplete('the time limit was reached')
    # Start FFmpeg with no input; its sound comes back on stdout and its log on stderr, both as pipes.
    process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    # Set by the timer when the deadline passes, so a timeout can be told from a normal end.
    expired = threading.Event()

    # Called by the timer thread when the time is up.
    def expire():
        # Record the timeout first, so the code below sees it once the kill ends the reads.
        expired.set()
        # Kill FFmpeg; its pipes then close.
        process.kill()

    # The kept FFmpeg log lines, handed to _decode_problem later.
    log = []

    # Runs on its own thread so that FFmpeg's log is read as it is written; a full stderr pipe would block FFmpeg.
    def listen():
        # Read the log one line at a time until FFmpeg closes it.
        for line in process.stderr:
            # Turn the bytes into text; errors='replace' stops a damaged line from raising an error.
            line = line.decode(errors='replace')
            # Only these lines matter, and a damaged file can print very many others.
            # Keep ashowinfo frame lines and error lines, up to the cap.
            if len(log) < LOG_LINES and ('ashowinfo' in line or _ERROR.match(line)):
                # Remember the line.
                log.append(line)

    # A timer that calls expire when the time left runs out.
    timer = threading.Timer(remaining, expire)
    # A daemon thread does not keep the program alive if it is still waiting.
    timer.daemon = True
    # The log reader, also a daemon thread.
    listener = threading.Thread(target=listen, daemon=True)
    # try/finally ensures FFmpeg and both threads are cleaned up on every path, including a stopped job.
    try:
        # Start the watchdog.
        timer.start()
        # Start reading the log.
        listener.start()
        # Defaults if the WAV header never arrives: no samples, no channels, rate 0.
        samples, channels, rate = b'', 0, 0
        try:
            # Read the WAV header; this waits until FFmpeg writes it.
            channels, rate = _wave_format(process.stdout)
            # Bytes wanted: seconds times rate times channels times 3 bytes per 24-bit sample.
            wanted = PART_SECONDS * rate * channels * 3
            # Refuse a missing format or a part that would need more than PART_BYTES.
            if not channels or not rate or wanted > PART_BYTES:
                # Report why the track cannot be examined.
                raise Incomplete('the sound has too many channels or too high a sample rate')
            # Read only the wanted bytes, not the extra second that -t allows.
            samples = process.stdout.read(wanted)
            # Let FFmpeg finish, so that everything it has to report is heard.
            # Read and drop the rest in 64 KiB chunks (1 << 16); this also stops FFmpeg blocking on a full pipe.
            while process.stdout.read(1 << 16):
                # Do nothing with the data: it is discarded.
                pass
        # No usable WAV header: leave samples empty and channels 0, so the problem is set below.
        except EOFError:
            # Nothing to do; the defaults stand.
            pass
        # Wait for FFmpeg to exit.
        process.wait()
        # Wait for the log reader to finish, so the log is complete.
        listener.join()
        # If the timer fired, the data is cut short and cannot be trusted.
        if expired.is_set():
            # Report the time limit.
            raise Incomplete('the time limit was reached')
        # Judge the decode from its log.
        problem = _decode_problem(log)
        # A non-zero exit status, or no channels at all, means FFmpeg could not decode the part; this replaces any other problem.
        if process.returncode or not channels:
            # Replace the problem with this plain statement.
            problem = 'FFmpeg could not decode it'
        # Hand back what was read and why it may not be trusted.
        return samples, channels, rate, problem
    finally:
        # Stop the timer if it has not fired yet.
        timer.cancel()
        # If FFmpeg is still running (an error or stop happened), kill it.
        if process.poll() is None:
            # Kill FFmpeg.
            process.kill()
        # Wait for it, so no zombie process (a finished process nobody has collected) is left.
        process.wait()
        # Join the log reader only if it was started (ident is None before start).
        if listener.ident:
            # Wait for the reader to end.
            listener.join()
        # Close the pipe from FFmpeg's stdout to release the file handle.
        process.stdout.close()
        # Close the pipe from FFmpeg's stderr as well.
        process.stderr.close()


# Run FFprobe for one track and return its JSON answer as a dict.
# Parameter ffprobe: path to ffprobe.
# Parameter path: the media file.
# Parameter index: the stream number as FFmpeg counts it.
# Parameter deadline: a time.monotonic() value.
# Parameter options: extra FFprobe options such as -show_entries.
# Raises Incomplete if time is up, FFprobe fails, or it prints an error that is not harmless: then the file cannot be
# read well enough to explain why a part was short.
def _ask(ffprobe, path, index, deadline, *options):
    """FFprobe's answer about one track. Any error it reports leaves the part unexplained."""
    # Seconds left before the deadline.
    remaining = deadline - time.monotonic()
    # No time left: do not start FFprobe.
    if remaining <= 0:
        # Report the time limit.
        raise Incomplete('the time limit was reached')
    # subprocess.run waits for FFprobe to finish, with the remaining time as its limit.
    try:
        # -v error prints only errors; -select_streams chooses the track; -of json asks for JSON output.
        result = subprocess.run((ffprobe, '-v', 'error', '-select_streams', str(index), *options, '-of', 'json',
                                 str(path)), stdin=subprocess.DEVNULL, capture_output=True, timeout=remaining)
    # The time limit passed: FFprobe is stopped by subprocess.run.
    except subprocess.TimeoutExpired:
        # 'from None' hides the TimeoutExpired from the traceback, since the Incomplete says it all.
        raise Incomplete('the time limit was reached') from None
    # Keep the non-empty error lines other than the harmless ones.
    errors = [line for line in result.stderr.decode(errors='replace').splitlines()
              if line.strip() and not line.strip().endswith(HARMLESS_ERRORS)]
    # Any failure exit or error line is turned into a ValueError so that one handler below reports it.
    try:
        # A non-zero exit status or a real error line.
        if result.returncode or errors:
            # Jump to the handler.
            raise ValueError
        # Parse FFprobe's JSON output into a dict.
        return json.loads(result.stdout)
    # Both the deliberate ValueError and a JSON parse error (json.JSONDecodeError is a ValueError) land here.
    except ValueError:
        # Report that the file could not be read to explain the shortfall.
        raise Incomplete('less sound was decoded than expected, and the file could not be read to see why') from None


# Turn a time FFprobe gives into seconds. Accepts plain seconds or hours:minutes:seconds.
# Parameter value: the text, or None.
# Returns the seconds as a float, or None if it cannot be read.
def _seconds(value):
    """A time FFprobe gives, as seconds or as hours:minutes:seconds, or None."""
    # Any text that is not a number raises ValueError, handled below.
    try:
        # Start from zero.
        total = 0.0
        # Split on colons; each part multiplies the running total by 60 (hours, then minutes, then seconds).
        for part in str(value).split(':'):
            # Add this part.
            total = total * 60 + float(part)
        # Hand back the total in seconds.
        return total
    # Not a time.
    except ValueError:
        # Report it as unknown.
        return None


# Find out whether a part that decoded less sound than asked for is explained by the file itself.
# Parameter ffprobe: path to ffprobe.
# Parameter path: the media file.
# Parameter index: the stream number as FFmpeg counts it.
# Parameter start: the part's start in seconds.
# Parameter decoded: seconds of sound that were decoded.
# Parameter deadline: a time.monotonic() value.
# Returns a sentence saying the missing sound should have been there, or None when the file explains the shortfall.
# Raises Incomplete if FFprobe cannot answer.
def short_part_problem(ffprobe, path, index, start, decoded, deadline):
    """Why a part that gave only decoded seconds of sound is not explained by the file, or None.

    A track may start late or end early. What explains a short part is that the track's packets there cover no more
    than was decoded, and that the track does not say it lasts longer than they do.
    """
    # Ask for the container name and start time, the track's start time and duration, and its DURATION tag (Matroska).
    facts = _ask(ffprobe, path, index, deadline, '-show_entries',
                 'format=format_name,start_time:stream=start_time,duration:stream_tags=DURATION')
    # The file's start time (some files do not start at 0); a missing or zero value counts as 0.
    origin = _seconds(facts.get('format', {}).get('start_time')) or 0
    # The one stream FFprobe described, or an empty dict if none came back.
    stream = (facts.get('streams') or [{}])[0]
    # Where the part begins in the file's own time.
    low = origin + start
    # Where the part ends in the file's time.
    high = low + PART_SECONDS

    # Helper: the track's packets in a time interval, as a sorted list of (start time, duration) pairs.
    def packets(interval):
        # Ask FFprobe for the packet times in just this interval (-read_intervals).
        found = _ask(ffprobe, path, index, deadline, '-read_intervals', interval, '-show_entries',
                     'packet=pts_time,duration_time').get('packets', [])
        # Sort by start time; a packet with no usable start time is dropped, and a missing duration counts as 0.
        return sorted((at, _seconds(packet.get('duration_time')) or 0) for packet in found
                      if (at := _seconds(packet.get('pts_time'))) is not None)

    # Look at packets from one second before to one second after the part (read_intervals takes start%end).
    found = packets(f'{max(0, low - 1):f}%{high + 1:f}')
    # covered adds up the seconds of sound the packets hold inside the part; reached is how far they have got.
    covered, reached = 0.0, low
    # Go through the packets in time order.
    for number, (at, length) in enumerate(found):
        # Not every packet states its length.
        if not length:
            # Not every packet states its length, so it is estimated (next line).
            # Not every packet states its length. It lasts until the next one, within reason.
            # The gap to the next packet; for the last packet, the gap since the previous one.
            nearby = found[number + 1][0] - at if number + 1 < len(found) else at - found[number - 1][0]
            # The estimated length is kept between 0 and half a second; with a single packet nothing can be estimated, so 0.
            length = min(max(nearby, 0), 0.5) if len(found) > 1 else 0
        # Clip this packet to the part and to what earlier packets already covered, so overlaps are not counted twice.
        begin, end = max(at, reached), min(at + length, high)
        # Only a packet that adds new sound counts.
        if end > begin:
            # Add the new sound.
            covered += end - begin
            # Move the covered point on.
            reached = end
    # If the file holds more sound there than was decoded, by more than the tolerance, the decode lost something.
    if covered - decoded > SHORT_BY:
        # Report that problem.
        return 'less sound was decoded than the file holds there'
    # MP4, MOV, FLAC and WAV state how long a track lasts. MKV may state a DURATION for it, which some writers give as
    # the length and others as the end, so it is taken as the earliest the track can end. What FFprobe gives as an
    # MKV track's own duration can be the whole file's. Other files' lengths are estimates and are not used.
    # The container names FFprobe gives, as a set (it prints a comma list such as 'mov,mp4,m4a,3gp').
    kinds = set(str(facts.get('format', {}).get('format_name', '')).split(','))
    # The time the track should end, if the file states it; None means not known.
    ends = None
    # Containers whose stated track length can be trusted.
    if kinds & {'mov', 'flac', 'wav'}:
        # The stated duration in seconds.
        length = _seconds(stream.get('duration'))
        # If it is stated, use it.
        if length is not None:
            # The track's own start time, falling back to the file's start time.
            begin = _seconds(stream.get('start_time'))
            # The end is the start plus the length.
            ends = (origin if begin is None else begin) + length
    # A Matroska file.
    elif 'matroska' in kinds:
        # The DURATION tag, as hours:minutes:seconds text; the loop picks out that one tag.
        stated = _seconds(next((value for key, value in stream.get('tags', {}).items() if key == 'DURATION'), None))
        # If it is there, use it.
        if stated is not None:
            # The earliest the track can end: the file start plus the stated duration less any start offset.
            ends = origin + max(0, stated - max(origin, 0))
    # Only if an end time is known can the length be checked.
    if ends is not None:
        # The first packet only: '%+#1' means from the start, for one packet.
        first = packets('%+#1')
        # When the track's sound first begins, or the part's start if there is no packet.
        begins = first[0][0] if first else low
        # If the track says it lasts more than the tolerance beyond what could be read, the file has sound the decode missed.
        if min(ends, high) - max(reached, begins, low) > STATED_SHORT_BY:
            # Report that problem.
            return 'the track says it lasts longer than the sound that could be read'
    # The file explains the shortfall (a late start or early end).
    return None


# Examine one lossless audio track for Auro-3D.
# Parameter ffmpeg: path to ffmpeg.
# Parameter path: the media file.
# Parameter index: the stream number as FFmpeg counts it.
# Parameter duration: the track's length in seconds, if known (decides where parts are read).
# Parameter deadline: an overall time.monotonic() deadline from the caller; the track's own limit also applies.
# Parameter ffprobe: path to ffprobe, defaulting to the one beside ffmpeg.
# Returns (state, reason) as in the docstring. Side effects: runs FFmpeg and FFprobe processes and writes log notes.
def check_track(ffmpeg, path, index, duration=None, deadline=None, ffprobe=None):
    """Examine one lossless audio track. index counts the file's tracks as FFmpeg does.

    Returns (state, reason), where reason says why a track is NOT_CHECKED and is otherwise None. The track must be
    lossless: decoding has to give the stored samples exactly. ffprobe, by default the one beside ffmpeg, is used
    only to explain a part that gave less sound than asked for.
    """
    # Use the given ffprobe, or find it in the same folder as ffmpeg.
    ffprobe = ffprobe or str(Path(ffmpeg).with_name('ffprobe'))
    # This track's own time limit.
    limit = time.monotonic() + TRACK_SECONDS
    # The earlier of the track limit and the caller's deadline.
    deadline = limit if deadline is None else min(limit, deadline)
    # problem keeps the last reason a part could not be relied on; sound records whether any part held non-silent sound.
    problem, sound = None, False
    # Read each planned part in turn.
    for start in part_starts(duration):
        # Any Incomplete or OS error (such as the program missing) makes this part unreliable but does not stop the others.
        try:
            # Decode the part; trouble says why it cannot be relied on, or is None.
            samples, channels, rate, trouble = read_part(ffmpeg, path, index, start, deadline)
            # Blocks that pass their checksums count, whatever else went wrong.
            # Look for blocks in the decoded samples.
            if samples and samples_have_blocks(samples, channels, deadline):
                # Found: report Auro-3D at once.
                return DETECTED, None
            # Remember whether any byte of the sound is non-zero (silence cannot show blocks); count(0) counts zero bytes.
            sound = sound or samples.count(0) != len(samples)
            # If nothing is wrong yet, check the part was as long as it should be.
            if not trouble:
                # Seconds decoded: bytes divided by (3 bytes per sample times channels times samples per second).
                decoded = len(samples) / (3 * channels * rate)
                # Shorter than a part, beyond the tolerance.
                if decoded < PART_SECONDS - SHORT_BY:
                    # Ask FFprobe whether the file explains the shortfall.
                    trouble = short_part_problem(ffprobe, path, index, start, decoded, deadline)
            # Any trouble means this part cannot support NOT_FOUND.
            if trouble:
                # Record it through the same path as the other limits.
                raise Incomplete(trouble)
        # Time limit, size limit or a program that would not run.
        except (Incomplete, OSError) as error:
            # Note it in the log (the track is numbered from 1 for people).
            LOG.info('Auro-3D check of track %s from %s s: %s.', index + 1, start, error)
            # Keep the reason for the final answer.
            problem = str(error)
    # Some part could not be examined, and none found blocks: the track cannot be called NOT_FOUND.
    if problem:
        # Report NOT_CHECKED and why.
        return NOT_CHECKED, problem
    # Silent parts cannot show blocks, so they prove nothing.
    if not sound:
        # Say why.
        return NOT_CHECKED, 'the parts read held no sound'
    # Every part was read in full, held sound, and had no blocks.
    return NOT_FOUND, None
