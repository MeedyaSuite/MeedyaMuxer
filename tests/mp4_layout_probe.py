# A small, independent reader of where each track's data lies inside an MP4 or MOV file (tests only).
# Copyright © 2026 MWBM Partners. All rights reserved.

# How it fits: the tests of the web-optimised layout (tests/test_mp4_layout_interleave.py) must not trust the engine code
# they check, so this module reads the boxes itself. It answers three questions about a file: what its top-level boxes
# are, where every chunk of every track lies and when it plays, and what the bytes of every track's samples hash to.
# It reads only the movie index into memory, never the media data (except when hashing, in large blocks).
"""Independent layout reader for the interleave tests: top boxes, chunk positions with play times, per-track hashes."""
# bisect finds the video chunk that covers a given time.
import bisect
# hashlib makes the per-track sample digests.
import hashlib
# struct unpacks the big-endian box fields.
import struct


# Boxes whose children matter for the sample tables.
INSIDE = {b'moov', b'trak', b'mdia', b'minf', b'stbl', b'edts'}


# List the boxes between two file positions as (kind, start, size, header size). Inputs: an open file, start and end.
def walk(file, start, end):
    """Yield (kind, start, size, header size) for each box between start and end; a size of 0 runs to the end."""
    # Position of the next box.
    cursor = start
    # While a header fits.
    while cursor + 8 <= end:
        # Read the header (16 bytes cover the 64-bit size form).
        file.seek(cursor)
        head = file.read(16)
        # 32-bit size and the four-letter name.
        size, kind = struct.unpack('>I4s', head[:8])
        # Header length is 8 bytes.
        header = 8
        # A size of 1 means the real size is a 64-bit number after the name.
        if size == 1:
            # Read it.
            size, header = struct.unpack('>Q', head[8:16])[0], 16
        # A size of 0 means the box runs to the end.
        elif size == 0:
            # Take the rest.
            size = end - cursor
        # A broken size ends the walk.
        if size < header:
            # Stop.
            return
        # Hand back this box.
        yield kind, cursor, size, header
        # Move to the next.
        cursor += size


# The top-level boxes of a file as (kind, start, size, header size).
def top_boxes(path):
    """All top-level boxes of the file at path."""
    # Open the file.
    with open(path, 'rb') as file:
        # Walk from byte 0 to the end.
        return list(walk(file, 0, file.seek(0, 2)))


# The names of the top-level boxes, for example ['ftyp', 'moov', 'free', 'mdat'].
def top_kinds(path):
    """The four-letter names of the top-level boxes in order, as text."""
    # Decode each name.
    return [kind.decode('latin1') for kind, *_ in top_boxes(path)]


# Read every track of the file: handler type, timescale, delay from an empty edit, and the chunks as
# (file offset, size in bytes, start time in seconds, first sample, sample count). Inputs: path. Output: list of dicts.
def read_tracks(path):
    """One dict per track: 'handler', 'ts', 'delay' (seconds), 'sizes', 'chunks' [(offset, size, start seconds, first, count)]."""
    # Open the file.
    with open(path, 'rb') as file:
        # The movie index box.
        movie = next(item for item in walk(file, 0, file.seek(0, 2)) if item[0] == b'moov')
        # Read it whole (the index is small compared with the media).
        file.seek(movie[1] + movie[3])
        body = file.read(movie[2] - movie[3])
    # Find the child boxes of a payload held in memory, as a dict of lists.
    def children(data):
        # Collect by name.
        found = {}
        # Cursor through the payload.
        cursor = 0
        # Each box.
        while cursor + 8 <= len(data):
            # Size and name.
            size, kind = struct.unpack_from('>I4s', data, cursor)
            # A broken size ends the walk.
            if size < 8:
                # Stop.
                break
            # Keep the payload.
            found.setdefault(kind, []).append(data[cursor + 8:cursor + size])
            # Next box.
            cursor += size
        # Return the dict.
        return found
    # The movie's children and the movie timescale from 'mvhd'.
    top = children(body)
    mvhd = top[b'mvhd'][0]
    movie_scale = struct.unpack_from('>I', mvhd, 20 if mvhd[0] else 12)[0]
    # The tracks found.
    tracks = []
    # Each 'trak'.
    for trak in top.get(b'trak', []):
        # Down to the sample table.
        parts = children(trak)
        media = children(parts[b'mdia'][0])
        sample_table = children(children(media[b'minf'][0])[b'stbl'][0])
        # Media timescale.
        mdhd = media[b'mdhd'][0]
        scale = struct.unpack_from('>I', mdhd, 20 if mdhd[0] else 12)[0]
        # Handler type such as 'vide', 'soun', 'text', 'sbtl'.
        handler = media[b'hdlr'][0][8:12].decode('latin1')
        # Sample sizes.
        stsz = sample_table[b'stsz'][0]
        constant, count = struct.unpack_from('>II', stsz, 4)
        sizes = [constant] * count if constant else list(struct.unpack_from(f'>{count}I', stsz, 12))
        # Decode times of the samples from the time-to-sample table.
        times, now = [], 0
        stts = sample_table[b'stts'][0]
        for number in range(struct.unpack_from('>I', stts, 4)[0]):
            # (how many samples, each lasting this long)
            many, length = struct.unpack_from('>II', stts, 8 + 8 * number)
            # Each sample starts where the last ended.
            for _ in range(many):
                # Record and move on.
                times.append(now)
                now += length
        # Chunk offsets, 32-bit or 64-bit.
        if b'co64' in sample_table:
            table = sample_table[b'co64'][0]
            offsets = struct.unpack_from(f'>{struct.unpack_from(">I", table, 4)[0]}Q', table, 8)
        else:
            table = sample_table[b'stco'][0]
            offsets = struct.unpack_from(f'>{struct.unpack_from(">I", table, 4)[0]}I', table, 8)
        # Sample-to-chunk rows.
        stsc = sample_table[b'stsc'][0]
        rows = [struct.unpack_from('>III', stsc, 8 + 12 * n) for n in range(struct.unpack_from('>I', stsc, 4)[0])]
        # Delay: an empty first edit (media time -1) delays the track by its duration.
        delay = 0.0
        edits = children(parts.get(b'edts', [b''])[0]) if b'edts' in parts else {}
        if b'elst' in edits:
            # The edit list.
            elst = edits[b'elst'][0]
            # Version 1 has 64-bit fields.
            if elst[0] == 1:
                # Duration and media time of the first entry.
                length, media_time = struct.unpack_from('>Qq', elst, 8)
            else:
                # Version 0 has 32-bit fields.
                length, media_time = struct.unpack_from('>Ii', elst, 8)
            # An empty edit delays the track.
            if media_time == -1:
                # In seconds.
                delay = length / movie_scale
        # Chunks with their first sample and count.
        chunks, sample = [], 0
        # Each chunk number from 1.
        for number, offset in enumerate(offsets, 1):
            # The row in force.
            row = max((item for item in rows if item[0] <= number), key=lambda item: item[0])
            # Its sample count.
            per = row[1]
            # The bytes of its samples.
            length = sum(sizes[sample:sample + per])
            # Start time in seconds (the track's own timeline plus the delay).
            start = (times[sample] / scale if sample < len(times) else now / scale) + delay
            # Record.
            chunks.append((offset, length, start, sample, per))
            # Next chunk.
            sample += per
        # Keep the track.
        tracks.append({'handler': handler, 'ts': scale, 'delay': delay, 'sizes': sizes, 'chunks': chunks})
    # All tracks.
    return tracks


# The sample bytes of every track hashed in sample order, so two files can be compared whatever their layout.
def sample_hashes(path):
    """One SHA-256 hex digest per track, over its samples in sample order."""
    # Digests, one per track.
    result = []
    # Read the tracks.
    tracks = read_tracks(path)
    # Open the media.
    with open(path, 'rb') as file:
        # Each track.
        for track in tracks:
            # A digest for this track.
            digest = hashlib.sha256()
            # Each chunk in sample order.
            for offset, length, _, _, _ in sorted(track['chunks'], key=lambda item: item[3]):
                # Read its bytes in blocks of 8 MiB at most.
                file.seek(offset)
                left = length
                while left:
                    # A block.
                    block = file.read(min(left, 8 << 20))
                    # A short file is an error.
                    assert block, 'chunk lies outside the file'
                    # Feed it.
                    digest.update(block)
                    left -= len(block)
            # Keep it.
            result.append(digest.hexdigest())
    # One digest per track.
    return result


# How far each track's chunks lie from the video chunk that plays at the same time. Output: a dict from track number
# to (largest byte gap, largest time gap in seconds); the video track itself is left out. A gap of 0 bytes means the
# chunk touches or lies inside the video chunk's bytes. With several tracks and no video the largest track is used.
def separation(path):
    """{track number: (largest byte gap to the video chunk of the same time, largest time difference in seconds)}."""
    # Read the tracks.
    tracks = read_tracks(path)
    # The reference: the first video track with chunks, else the track with most bytes.
    videos = [n for n, t in enumerate(tracks) if t['handler'] == 'vide' and t['chunks']]
    reference = videos[0] if videos else max(range(len(tracks)), key=lambda n: sum(tracks[n]['sizes']))
    # Reference chunks in time order.
    chunks = sorted(tracks[reference]['chunks'], key=lambda item: item[2])
    # Their start times for the search.
    starts = [item[2] for item in chunks]
    # The answer.
    result = {}
    # Each other track.
    for number, track in enumerate(tracks):
        # Skip the reference.
        if number == reference:
            continue
        # Largest gaps so far.
        worst_bytes, worst_time = 0, 0.0
        # Each chunk of this track.
        for offset, length, start, _, _ in track['chunks']:
            # The reference chunk that plays at this time.
            covering = chunks[max(0, bisect.bisect_right(starts, start) - 1)]
            # Bytes between the two (0 when they touch or overlap).
            gap = max(0, offset - (covering[0] + covering[1]), covering[0] - (offset + length))
            # Keep the larger.
            worst_bytes = max(worst_bytes, gap)
            # Time difference.
            worst_time = max(worst_time, abs(start - covering[2]))
        # Record.
        result[number] = (worst_bytes, worst_time)
    # All tracks.
    return result
