# Builds a small hand-made MP4 (one sound track, index at the end) with many chunks and many sample-to-chunk rows, the shape
# that made the sample check of a web-optimised rewrite slow on a long recording (#718). No FFmpeg is needed.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""A synthetic MP4 with a chosen number of chunks and sample size, for speed and corruption tests."""
import os
import random
import struct


# Make one box. Input: the four-letter kind and the payload. Output: the box bytes.
def box(kind, payload):
    """One MP4 box: size, kind, payload."""
    # Size covers the 8 header bytes too.
    return struct.pack('>I4s', 8 + len(payload), kind) + payload


# Make one box that starts with version and flags. Input: kind, payload, version. Output: bytes.
def full(kind, payload, version=0):
    """One MP4 box that starts with a version and flags word."""
    # Version byte and 3 flag bytes, then the payload.
    return box(kind, struct.pack('>I', version) + payload)


# Write the file. Inputs: path, number of chunks, bytes per sample, random seed, share of chunks that hold two samples
# (the rest hold one), and an optional list of per-sample sizes (all equal to sample_size when None).
# Output: the number of sample-to-chunk rows written. Side effect: the file is created (about chunks x sample_size bytes).
def build(path, chunks, sample_size, seed=1, mix=0.1, sizes=None):
    """Write the synthetic file and return its number of sample-to-chunk rows."""
    # Repeatable choice of which chunks hold two samples.
    chooser = random.Random(seed)
    # Samples per chunk.
    counts = [2 if chooser.random() < mix else 1 for _ in range(chunks)]
    # File type box.
    ftyp = box(b'ftyp', b'isom\0\0\2\0isomiso2mp41')
    # Media bytes are random so a changed byte cannot hide.
    blob = os.urandom(1 << 16)
    # Media data starts after the ftyp box and a 16-byte (64-bit size) header.
    start = len(ftyp) + 16
    # Chunk offsets and the running size.
    offsets, total = [], 0
    # Per-sample sizes.
    samples = sum(counts)
    per_sample = list(sizes) if sizes is not None else [sample_size] * samples
    # Write the file.
    with open(path, 'wb') as file:
        # File type, then a media data header to be filled in once the size is known.
        file.write(ftyp)
        file.write(struct.pack('>I4sQ', 1, b'mdat', 0))
        # The next sample to write.
        number = 0
        # One chunk at a time.
        for count in counts:
            # Where this chunk starts.
            offsets.append(start + total)
            # Its bytes.
            length = sum(per_sample[number:number + count])
            number += count
            # Write them from the random block.
            left = length
            while left:
                part = min(left, len(blob))
                file.write(blob[:part])
                left -= part
            total += length
        # Fill in the media data size.
        file.seek(len(ftyp))
        file.write(struct.pack('>I4sQ', 1, b'mdat', 16 + total))
        file.seek(0, 2)
        # The sample-to-chunk rows: a new row whenever the samples per chunk change.
        rows, previous = [], None
        for number, count in enumerate(counts, 1):
            if count != previous:
                rows.append((number, count, 1))
                previous = count
        stsc = full(b'stsc', struct.pack('>I', len(rows)) + b''.join(struct.pack('>III', *row) for row in rows))
        # Sizes: one repeated size when all are equal, else the list.
        if sizes is None:
            stsz = full(b'stsz', struct.pack('>II', sample_size, samples))
        else:
            stsz = full(b'stsz', struct.pack('>II', 0, samples) + struct.pack(f'>{samples}I', *per_sample))
        stco = full(b'stco', struct.pack('>I', len(offsets)) + struct.pack(f'>{len(offsets)}I', *offsets))
        stts = full(b'stts', struct.pack('>III', 1, samples, 1024))
        stsd = full(b'stsd', struct.pack('>I', 1) + box(b'mp4a', bytes(6) + struct.pack('>H', 1) + bytes(8)
                                                       + struct.pack('>HHHHI', 2, 16, 0, 0, 48000 << 16)))
        stbl = box(b'stbl', stsd + stts + stsc + stsz + stco)
        dinf = box(b'dinf', full(b'dref', struct.pack('>I', 1) + struct.pack('>I4sI', 12, b'url ', 1)))
        minf = box(b'minf', full(b'smhd', bytes(4)) + dinf + stbl)
        mdhd = full(b'mdhd', struct.pack('>IIII', 0, 0, 48000, samples * 1024) + struct.pack('>HH', 0x55c4, 0))
        hdlr = full(b'hdlr', struct.pack('>I4s', 0, b'soun') + bytes(12) + b'\0')
        mdia = box(b'mdia', mdhd + hdlr + minf)
        duration = samples * 1024 // 48
        matrix = struct.pack('>9I', 0x10000, 0, 0, 0, 0x10000, 0, 0, 0, 0x40000000)
        tkhd = (struct.pack('>I', 7) + struct.pack('>IIIII', 0, 0, 1, 0, duration) + bytes(8)
                + struct.pack('>hhhh', 0, 0, 0x100, 0) + matrix + struct.pack('>II', 0, 0))
        trak = box(b'trak', box(b'tkhd', tkhd) + mdia)
        mvhd = full(b'mvhd', struct.pack('>IIII', 0, 0, 1000, duration) + struct.pack('>IH', 0x10000, 0x100) + bytes(10)
                    + matrix + bytes(24) + struct.pack('>I', 2))
        # The index goes last, as FFmpeg writes it without the fast-start option.
        file.write(box(b'moov', mvhd + trak))
    # How many rows there are.
    return len(rows)
