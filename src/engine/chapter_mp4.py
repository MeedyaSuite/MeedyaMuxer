# Write the chapters of an MP4, M4A, M4V or MOV file by rewriting only the movie index (package C4, D-120, D-121).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Plan section 6.4. The staged copy is changed here; the original is never opened for writing.

What is written, in the layout FFmpeg itself writes (the test compares them): one chapter text track for each
language, every one a single chunk of samples (a two-byte length, the UTF-8 name, and the 12-byte `encd` box), with
the track named last in the `chap` reference being the main language (D-121); and the Nero `chpl` list of the main
language when there are 255 chapters or fewer. The new samples go into a small `mdat` at the END of the file, so no
picture or sound byte moves. Then:

- index at the end of the file: the old index is cut off, the new samples and the new index follow;
- index in front, and the new index fits in the old index plus the free space right behind it: the new index is
  written over that space and the rest becomes a `free` box (nothing else moves: the cheap case);
- index in front and it does not fit: the old index becomes a `free` box, the samples and a new index go at the end,
  and `mp4_edits.make_fast_start` rewrites the file once with the index in front and its reserve.

The old chapter samples are overwritten with zeros, so the old names do not linger in the file.
"""
# Free space, including what macOS can clear (D-633).
import free_space
# How it fits: chapter_save.py calls write_chapters() for an MP4, M4A, M4V or MOV file after the chapter editor saves.
# Everything here works on bytes of the movie index ('moov' box): see the QuickTime chapter list description at
# https://developer.apple.com/documentation/quicktime-file-format/chapter_lists and the movie atoms at
# https://developer.apple.com/documentation/quicktime-file-format/movie_atoms. Box helpers (library.box, library.atoms)
# live in library_metadata.py; the track readers (mp4_edits) are shared with the trim and fast-start code.
# Standard-library helpers used: os (fsync, replace), pathlib, secrets (random temp name), shutil (disk space), struct
# (see https://docs.python.org/3/library/struct.html: pack and unpack binary numbers).
import os
# Path builds file paths.
from pathlib import Path
# secrets makes a random temporary name.
import secrets
# shutil checks free disk space.
import shutil
# struct packs and unpacks the binary numbers.
import struct

# Project modules: chapters (time rounding and language codes), library_metadata (box reading and writing),
# mp4_edits (track and sample-table readers, fast-start rewrite) and damaged_input (turns parse errors into plain words).
import chapters
# library_metadata supplies the box helpers (library.box, library.atoms).
import library_metadata as library
# mp4_edits holds the track and sample table readers.
import mp4_edits
# damaged_input turns parse errors into plain words.
from damaged_input import plain_damage

# Time units per second of every chapter track's own clock (the 'mdhd' timescale); FFmpeg uses 90,000 as well.
TICKS = 90_000                       # the chapter tracks' own clock
# Biggest value a 32-bit box field can hold; anything beyond needs a 64-bit form or is refused.
LARGEST_32 = 0xFFFFFFFF

# The boxes of FFmpeg's chapter track that do not depend on the chapters (read from FFmpeg 9.0.2's output).
# Fixed 'hdlr' (handler) box: handler type 'text', name "SubtitleHandler". Same bytes FFmpeg writes.
HDLR = bytes.fromhex('0000003068646c720000000000000000746578740000000000000000000000005375627469746c6548616e646c657200')
# Fixed 'gmhd' (generic media header) box with its 'gmin' and text children, the media header of a text track.
GMHD = bytes.fromhex('0000004c676d686400000018676d696e000000000040800080008000000000000000002c746578740001000000000000'
                     '00000000000000000001000000000000000000000000000040000000')
# Fixed 'dinf' (data information) box saying the media data is in this file ('url ' entry with the self-contained flag).
DINF = bytes.fromhex('0000002464696e660000001c6472656600000000000000010000000c75726c2000000001')
# The sample description (a 'text' entry, its font table and a 'btrt' box) is FFmpeg's, but for the bit rate in the
# last box, which FFmpeg works out from the samples: 8 bits for each byte of the samples, over the track's length.
# The start of the 'stsd' (sample description) box: one 'text' entry, its font table ('ftab') and a 'btrt' (bit rate)
# box. The final 8 bytes (the two bit-rate numbers) are cut off by [:-8] and added by sample_description().
STSD_HEAD = bytes.fromhex(
    '0000005f7374736400000000000000010000004f7465787400000000000000010000000100000000000000000000000000000000000000'
    '010000000000000000000d6674616200010001000000001462747274000000000000004a0000004a')[:-8]


# Input: sizes (total bytes of the samples) and total (track length in TICKS). Output: the finished 'stsd' bytes.
# The bit rate is bits per second: bytes * 8 bits, divided by the length in seconds (total / TICKS), written
# as both the maximum and the average the 'btrt' box holds, matching what FFmpeg works out.
def sample_description(sizes, total):
    # 8 bits per byte, times TICKS to turn ticks into seconds, integer division; max(total, 1) avoids dividing by zero.
    rate = sizes * 8 * TICKS // max(total, 1)
    # Head bytes plus two big-endian 32-bit numbers (maximum and average bit rate).
    return STSD_HEAD + struct.pack('>II', rate, rate)


# After its duration, a chapter track's header: no layer, group, volume, the plain matrix, no width or height.
# Fixed tail of a text track's 'tkhd' header that follows the duration: 8 reserved bytes, layer, alternate group, volume
# and a reserved field (four 16-bit zeros), the 3x3 identity matrix in fixed-point (0x10000 is 1.0, 0x40000000 is 1.0
# in the last cell), and width and height of zero (8 bytes), because a text track has no picture size.
TKHD_TAIL = (bytes(8) + struct.pack('>HHHH', 0, 0, 0, 0)
             + struct.pack('>9I', 0x10000, 0, 0, 0, 0x10000, 0, 0, 0, 0x40000000) + bytes(8))


# Input: one chapter name. Output: one text sample: a 16-bit length, the UTF-8 name, then a 12-byte 'encd' box (text
# encoding) that tells readers the text is UTF-8 (0x100). Raises ValueError for a name over 65,535 bytes, the most a
# 16-bit length can say.
def text_sample(text):
    # UTF-8 bytes of the name.
    data = text.encode('utf-8')
    # The length field is 16 bits, so a longer name cannot be stored.
    if len(data) > 65535:
        # Refuse with a message the editor shows.
        raise ValueError('A chapter name is longer than a chapter track can hold (65 535 bytes).')
    # '>H' big-endian unsigned 16-bit length; '>I4sI' is size 12, the four letters 'encd', and the value 0x100.
    return struct.pack('>H', len(data)) + data + struct.pack('>I4sI', 12, b'encd', 0x100)


# Input: a language tag. Output: the 15-bit packed ISO 639-2 code an 'mdhd' box stores: three letters, each as 5 bits
# (letter minus 0x60, so 'a' is 1), first letter in the top bits. Anything not three lower-case letters becomes 'und'
# (undetermined).
def packed_language(tag):
    # The three-letter terminologic code for the tag (for example 'deu' rather than 'ger').
    code = chapters.iso_639_2(tag, terminologic=True)
    # Accept only exactly three lower-case ASCII-style letters; otherwise use 'und'.
    letters = code if len(code) == 3 and code.isalpha() and code.islower() else 'und'
    # Shift each letter's 5-bit value into place: bits 14-10, 9-5 and 4-0.
    return ((ord(letters[0]) - 0x60) << 10) | ((ord(letters[1]) - 0x60) << 5) | (ord(letters[2]) - 0x60)


# Input: a language tag. Output: an 'elng' box (extended language tag) or b'' when the three-letter code in 'mdhd' already
# says it all. Side effects: none. See the docstring for why (D-124).
def elng_box(tag):
    """The QuickTime extended-language box with the full BCP 47 tag, only when the tag says more than the
    three-letter code in `mdhd` (a region, script or variant, or a language such as yue with no code of its own).
    Apple's reader then lists the track under the full tag and the bare language; FFmpeg ignores the box (D-124)."""
    # Tags like 'en' need no extra box.
    if not chapters.says_more(tag):
        # No box.
        return b''
    # Box = 4 bytes version/flags (zero), the tag as ASCII (the case-normalised form, for example 'zh-Hant-TW') and a
    # terminating zero byte.
    return library.box(b'elng', bytes(4) + chapters.case_tag(tag).encode('ascii') + b'\0')


# Input: a time in nanoseconds. Output: whole ticks of the 90,000 Hz chapter clock. See the docstring and D-235.
def ticks(nanoseconds):
    """Whole ticks of the chapter track's 90,000-a-second clock nearest to a time in nanoseconds.

    Uses chapters.units (nearest, a time exactly halfway goes to the later tick, integers only) so that what the
    editor shows (chapters.saved_time) is exactly what is written (D-235)."""
    # One shared rounding rule for every writer and every display.
    # Delegates to the shared rounding function.
    return chapters.units(nanoseconds, TICKS)


# Input: box type, a 32-bit version-and-flags number, and the payload. Output: a "full box" (one that starts with version
# and flags) as bytes. Used for stts, stsc, stsz, stco, co64 and stsd.
def full(kind, version_flags, payload):
    # Prepend the 4-byte version and flags to the payload and wrap in a box (size, type).
    return library.box(kind, struct.pack('>I', version_flags) + payload)


# Input: the track number, language tag, one name per chapter (texts), the start of each chapter in TICKS (starts), the
# track length in TICKS (total), the movie length in the movie's own clock, and the file offset where the samples will
# sit. Output: (the 'trak' box bytes, the concatenated sample bytes). Raises ValueError when two chapters start at the
# same instant or the length does not fit in 32 bits (about 13 hours at 90 kHz). Each name becomes one sample; one chunk
# holds all samples, matching FFmpeg's layout (D-121). No file access.
def chapter_track(number, tag, texts, starts, total, movie_duration, chunk_offset):
    """One chapter text track as bytes. starts and total are in TICKS; movie_duration in the movie's own clock."""
    # One sample per chapter name.
    samples = [text_sample(text) for text in texts]
    # Each chapter lasts until the next one starts; the last lasts until the end of the track. Conditional expression
    # inside a list comprehension.
    durations = [(starts[i + 1] if i + 1 < len(starts) else total) - start for i, start in enumerate(starts)]
    # Zero or negative means two chapters share a start (or are out of order); a 32-bit time field cannot hold a longer track.
    if any(duration <= 0 for duration in durations) or total > LARGEST_32:
        # Refuse rather than write a track players might misread.
        raise ValueError('The chapter times cannot be written: two chapters start at the same instant, or the file is '
                         'longer than a chapter track can describe (about 13 hours).')
    # Run-length list [count, duration] for the 'stts' (time-to-sample) box: equal durations are stored as one run.
    runs = []
    # Build the runs.
    for duration in durations:
        # Same duration as the previous run: lengthen it.
        if runs and runs[-1][1] == duration:
            # One more sample in the run.
            runs[-1][0] += 1
        else:
            # A new run of one sample.
            runs.append([1, duration])
    # Whether any offset needs 64 bits: then the 'co64' box is used instead of 'stco'.
    wide = chunk_offset + sum(map(len, samples)) > LARGEST_32
    # The 'tkhd' (track header) box, version 0: size 92, flags 2 (track is in the movie but not enabled), zero create and
    # modify times, the track number, a reserved zero, the duration clipped to 32 bits, and the fixed tail. A backslash
    # continues the statement.
    tkhd = struct.pack('>I4sI', 92, b'tkhd', 2) + struct.pack('>IIII', 0, 0, number, 0) \
        + struct.pack('>I', min(movie_duration, LARGEST_32)) + TKHD_TAIL
    # The 'mdhd' (media header): version/flags, creation and modification times (zero), the timescale (TICKS), the length,
    # the packed language, and a zero quality field.
    mdhd = library.box(b'mdhd', struct.pack('>IIIIIHH', 0, 0, 0, TICKS, total, packed_language(tag), 0))
    # The sample table: sample description, time-to-sample runs, sample-to-chunk (one chunk holding every sample, using
    # description 1), sample sizes (size field 0 means a size per sample follows), and the chunk offset (one offset) in
    # the 32-bit or 64-bit form. Reference: https://developer.apple.com/documentation/quicktime-file-format/sample_table_atom
    stbl = library.box(b'stbl', b''.join((
        sample_description(sum(map(len, samples)), total),
        full(b'stts', 0, struct.pack('>I', len(runs)) + b''.join(struct.pack('>II', *run) for run in runs)),
        full(b'stsc', 0, struct.pack('>IIII', 1, 1, len(samples), 1)),
        full(b'stsz', 0, struct.pack('>II', 0, len(samples)) + b''.join(struct.pack('>I', len(s)) for s in samples)),
        full(b'co64' if wide else b'stco', 0, struct.pack('>I' + ('Q' if wide else 'I'), 1, chunk_offset)))))
    # The media information box: the fixed text header, data information and the sample table.
    minf = library.box(b'minf', GMHD + DINF + stbl)
    # The finished track box and its sample bytes. The elng box (if any) goes after mdhd.
    return library.box(b'trak', tkhd + library.box(b'mdia', mdhd + elng_box(tag) + HDLR + minf)), b''.join(samples)


# After its duration, the picture track's header: no layer, group or volume, the plain matrix (width and height follow).
# Same as TKHD_TAIL but without the trailing eight zero bytes: the picture track's width and height are added after it.
IMAGE_TKHD_TAIL = (bytes(8) + struct.pack('>HHHH', 0, 0, 0, 0)
                   + struct.pack('>9I', 0x10000, 0, 0, 0, 0x10000, 0, 0, 0, 0x40000000))
# Fixed 'vmhd' (video media header) box.
VMHD = bytes.fromhex('00000014766d6864000000010000000000000000')
# Fixed 'hdlr' for a video track with the MP4 style handler name "VideoHandler".
IMAGE_HDLR_MP4 = bytes.fromhex('0000002d68646c72000000000000000076696465000000000000000000000000566964656f48616e646c657200')
# Fixed 'hdlr' for QuickTime brands: component type 'mhlr', subtype 'vide', and a Pascal-style name (length byte first).
IMAGE_HDLR_MOV = bytes.fromhex('0000002d68646c72000000006d686c72766964650000000000000000000000000c566964656f48616e646c6572')
# Same data information box as the text track.
IMAGE_DINF = DINF


# Input: width and height, whether the file is QuickTime (MOV), the bit rate and the picture kind ('jpeg' or 'png').
# Output: the sample description entry bytes. PNG uses a 'png ' entry in either brand, JPEG a 'jpeg' entry in MOV, and in
# MP4 brands an 'mp4v' entry with an 'esds' descriptor whose object type 0x6C means JPEG.
def image_sample_entry(width, height, quicktime, bitrate=0, kind='jpeg'):
    """The sample description of a track of JPEG pictures: `jpeg` in MOV, `mp4v` with an `esds` naming JPEG (object
    type 0x6C) in the MP4 brands, as FFmpeg writes them (measured with FFmpeg 9.0.2)."""
    # The 32-byte compressor-name field: a length byte, the name, and zero padding.
    compressor = bytes([3]) + b'png' + bytes(28) if kind == 'png' else bytes([4]) + b'mjpg' + bytes(27)
    # Common visual-entry fields: 6 reserved bytes, data reference index 1, 16 reserved bytes, width and height, 72 dpi
    # horizontal and vertical (0x480000 is 72.0 as fixed point), 4 reserved bytes, frame count 1, the compressor name, depth
    # 0x18 (24-bit colour) and colour table id -1 (none).
    head = (bytes(6) + struct.pack('>H', 1) + bytes(16) + struct.pack('>HH', width, height)
            + struct.pack('>II', 0x480000, 0x480000) + bytes(4) + struct.pack('>H', 1) + compressor
            + struct.pack('>Hh', 0x18, -1))
    # PNG entry is the same for both brands.
    if kind == 'png':
        # Size of the entry (8 header bytes plus fields), its type, then the fields.
        return struct.pack('>I4s', 8 + len(head), b'png ') + head   # a `png ` entry is read in either brand
    # QuickTime brands use a plain 'jpeg' entry.
    if quicktime:
        # Same shape with type 'jpeg'.
        return struct.pack('>I4s', 8 + len(head), b'jpeg') + head
    # MPEG-4 'esds' descriptors written by hand: ES descriptor (tag 3), decoder config descriptor (tag 4) with object type
    # 0x6C (JPEG) and stream type 0x11, buffer size and the max and average bit rate, then an SL config descriptor (tag 6).
    # The 0x80 0x80 0x80 prefix is the long form of a length byte, as FFmpeg writes it.
    descriptor = (b'\x03\x80\x80\x80\x1b\x00\x01\x00' + b'\x04\x80\x80\x80\x0d\x6c\x11' + bytes(3)
                  + struct.pack('>II', min(bitrate * 2 + 1, LARGEST_32), min(bitrate, LARGEST_32))
                  + b'\x06\x80\x80\x80\x01\x02')
    # The 'esds' full box: size, type, version/flags 0, then the descriptor.
    esds = struct.pack('>I4sI', 12 + len(descriptor), b'esds', 0) + descriptor
    # The 'mp4v' entry holds the fields and then the 'esds' box.
    return struct.pack('>I4s', 8 + len(head) + len(esds), b'mp4v') + head + esds


# Input: track number, one JPEG/PNG (bytes or None) per chapter, chapter starts and total in TICKS, movie length,
# sample offset, whether MOV, the (width, height), and the picture kind. Output: (the 'trak' bytes, the samples). Raises
# ValueError when there are no pictures or the times are impossible. A chapter without a picture adds no sample: the
# previous picture lasts through it. Side effects: none. The track flag is 2, so it is not enabled and players do not
# show it as a second video (D-125).
def image_track(number, pictures, starts, total, movie_duration, chunk_offset, quicktime, size, kind='jpeg'):
    """The hidden picture track of chapter pictures as bytes, and its samples. pictures is one entry for each chapter:
    JPEG bytes, or None for a chapter with no picture of its own (the sample before it then lasts through that
    chapter). starts and total are in TICKS. size is (width, height) of the track. The track is in the movie but not
    enabled, so players do not show it as a second video."""
    # Pairs (start time, picture) for the chapters that have a picture.
    entries = [(starts[i], data) for i, data in enumerate(pictures) if data]
    # Nothing to write.
    if not entries:
        # Refuse with a message the editor shows.
        raise ValueError('There are no chapter pictures to write.')
    # The track must start at time 0.
    if entries[0][0] > 0:
        # Move the first picture's start back to 0 (a tuple is replaced because tuples cannot change).
        entries[0] = (0, entries[0][1])   # the first sample starts the track
    # The picture bytes, one per entry.
    samples = [data for _, data in entries]
    # Each picture lasts until the next picture, the last until the end.
    durations = [(entries[i + 1][0] if i + 1 < len(entries) else total) - at for i, (at, _) in enumerate(entries)]
    # Same time checks as for the text track.
    if any(duration <= 0 for duration in durations) or total > LARGEST_32:
        # Refuse with a message the editor shows.
        raise ValueError('The chapter pictures cannot be written: two chapters start at the same instant, or the file '
                         'is longer than a picture track can describe (about 13 hours).')
    # Run-length list for the time-to-sample box, as in chapter_track.
    runs = []
    # Build the runs.
    for duration in durations:
        # Same duration as the previous run.
        if runs and runs[-1][1] == duration:
            # Lengthen the run.
            runs[-1][0] += 1
        else:
            # New run.
            runs.append([1, duration])
    # 64-bit offsets needed?
    wide = chunk_offset + sum(map(len, samples)) > LARGEST_32
    # Track header as in chapter_track, plus the picture's width and height as 16.16 fixed-point numbers (value shifted
    # left 16 bits).
    tkhd = struct.pack('>I4sI', 92, b'tkhd', 2) + struct.pack('>IIII', 0, 0, number, 0) \
        + struct.pack('>I', min(movie_duration, LARGEST_32)) + IMAGE_TKHD_TAIL \
        + struct.pack('>II', size[0] << 16, size[1] << 16)
    # Media header; 0x55C4 is the packed code for 'und' (undetermined language).
    mdhd = library.box(b'mdhd', struct.pack('>IIIIIHH', 0, 0, 0, TICKS, total, 0x55C4, 0))   # language und
    # Bit rate in bits per second from the samples' size and the track length.
    bitrate = sum(map(len, samples)) * 8 * TICKS // max(total, 1)
    # Sample description box with exactly one entry.
    stsd = full(b'stsd', 0, struct.pack('>I', 1) + image_sample_entry(size[0], size[1], quicktime, bitrate, kind))
    # Sample table as in chapter_track.
    stbl = library.box(b'stbl', b''.join((
        stsd,
        full(b'stts', 0, struct.pack('>I', len(runs)) + b''.join(struct.pack('>II', *run) for run in runs)),
        full(b'stsc', 0, struct.pack('>IIII', 1, 1, len(samples), 1)),
        full(b'stsz', 0, struct.pack('>II', 0, len(samples)) + b''.join(struct.pack('>I', len(s)) for s in samples)),
        full(b'co64' if wide else b'stco', 0, struct.pack('>I' + ('Q' if wide else 'I'), 1, chunk_offset)))))
    # Handler box: QuickTime or MP4 style.
    hdlr = IMAGE_HDLR_MOV if quicktime else IMAGE_HDLR_MP4
    # Media information: video header, data information and sample table.
    minf = library.box(b'minf', VMHD + IMAGE_DINF + stbl)
    # Track box and samples.
    return library.box(b'trak', tkhd + library.box(b'mdia', mdhd + hdlr + minf)), b''.join(samples)


# Input: the chapter rows (start in ns, end, {tag: name}). Output: the Nero 'chpl' box (the old chapter list that some
# players still read), or None when there are more than 255 chapters because its count field is one byte. It holds the
# first (main) language's names only. Reason for 255: chapters.NERO_LIMIT.
def chpl_box(rows):
    """The Nero chapter list (main language), or None when there are more than 255 chapters."""
    # Too many for the one-byte count.
    if len(rows) > chapters.NERO_LIMIT:
        # Tell the caller to leave the box out.
        return None
    # Version 1 and flags (as one 32-bit number 1<<24), 4 reserved bytes, then the chapter count in one byte.
    body = struct.pack('>I', 1 << 24) + bytes(4) + bytes([len(rows)])
    # Take each chapter's start and names (end time is not used).
    for start, _, names in rows:
        # The first name in the dictionary, which is the main language, as UTF-8 cut to 255 bytes (one-byte length).
        title = next(iter(names.values())).encode('utf-8')[:255]
        # Cutting at 255 bytes may split a multi-byte character; shorten until it decodes.
        while True:
            # Test whether the bytes are valid UTF-8.
            try:
                # Raises UnicodeDecodeError if a character is cut in half.
                title.decode('utf-8')
                # Valid: stop shortening.
                break
            # Invalid: drop the last byte and try again.
            except UnicodeDecodeError:
                # Remove one byte.
                title = title[:-1]
        # The Nero list holds 100-nanosecond units (10,000,000 a second); chapters.units rounds halves later (D-235).
        # Each entry: start time as a 64-bit number of 100 ns units, a one-byte title length, then the title bytes.
        body += struct.pack('>QB', chapters.units(start, 10_000_000), len(title)) + title
    # Wrap in a 'chpl' box.
    return library.box(b'chpl', body)


# ---------------------------------------------------------------- reading what is there

# Input: a box payload. Output: its child boxes as a list of (type, payload) pairs. library.atoms is a generator, so list() lets the result be used twice.
def _children(payload):
    # The child list.
    return list(library.atoms(payload))


# Input: a 'trak' payload. Output: dictionary {box type: payload} of its children; if a type repeats, the last one wins.
def _track_boxes(payload):
    # The dictionary.
    return dict(library.atoms(payload))


# Input: the dictionary from _track_boxes. Output: the 4-letter handler type of the track ('vide', 'soun', 'text', ...),
# read from the 'hdlr' box inside 'mdia'. Bytes 8 to 12 skip the version/flags and the component-type field.
def _handler(track):
    # Find 'hdlr' in the media box and slice the handler subtype.
    return dict(library.atoms(track[b'mdia']))[b'hdlr'][8:12]


# Input: the children of 'moov' as (type, payload) pairs. Output: (timescale, duration, next free track id, byte position
# of that id in the payload). Version 1 of 'mvhd' uses 64-bit times so its fields sit further along.
def movie_header(movie):
    """(timescale, duration, next track id, position of next track id) of the mvhd box payload."""
    # The 'mvhd' payload.
    header = dict(movie)[b'mvhd']
    # The first byte is the version.
    if header[0] == 1:
        # Version 1: timescale as 32 bits and duration as 64 bits, starting at byte 20.
        scale, duration = struct.unpack_from('>IQ', header, 20)
        # Version 1: byte position of the 'next track id' field.
        at = 108
    # Version 0 uses 32-bit times.
    else:
        # Version 0: timescale and duration, both 32 bits, starting at byte 12.
        scale, duration = struct.unpack_from('>II', header, 12)
        # Version 0: byte position of the 'next track id' field.
        at = 96
    # The next track id is read as a 32-bit number at that position.
    return scale, duration, struct.unpack_from('>I', header, at)[0], at


# Input: the bytes of an 'mp4v' sample description. Output: True when its 'esds' box names JPEG (object type 0x6C).
# The descriptors are read in order (the ES descriptor, with its ES_ID and optional fields, then the decoder config
# descriptor) by mp4_edits._object_type, so an ES_ID that holds a 0x04 byte (FFmpeg writes the track number there, so
# track 4) is not mistaken for the decoder config tag (#440).
def _esds_is_jpeg(description):
    """True when an `mp4v` sample description's `esds` box names JPEG (object type 0x6C), as FFmpeg writes it."""
    # Position of the 'esds' text, or -1 when absent.
    at = description.find(b'esds')
    # No 'esds' box.
    if at < 0:
        # Not a JPEG entry.
        return False
    # The box payload starts after the 4-byte name (it holds the version and flags first); the box size sits before the name.
    return mp4_edits._object_type(description[at + 4:]) == 0x6C


# Input: a track's box dictionary and the number of chapters. Output: True for a picture track written by this editor
# (or FFmpeg): handler 'vide', a JPEG or PNG sample description, and exactly one sample per chapter (D-125). Anything
# unreadable returns False, never an error.
def is_image_track(boxes, count):
    """True for a hidden picture track of chapter pictures: a `vide` track of JPEG (or PNG) pictures with one sample for
    each of the `count` chapters (D-125)."""
    # Parsing can fail on damaged files; treat that as "not ours".
    try:
        # Only video tracks can hold pictures.
        if _handler(boxes) != b'vide':
            # Not a picture track.
            return False
        # The sample description box payload.
        description = mp4_edits._table(boxes).get(b'stsd', b'')
        # The entry type: skip the box version/flags (4), entry count (4) and the entry size (4).
        kind = description[12:16]
        # Accept 'jpeg', 'png ', or 'mp4v' only when its esds says JPEG.
        if kind not in (b'jpeg', b'png ') and not (kind == b'mp4v' and _esds_is_jpeg(description)):
            # Some other video codec.
            return False
        # The sample count must equal the chapter count.
        return len(mp4_edits.text_samples(boxes)) == count
    # Any parse problem means it is not a track this code can read.
    except (ValueError, KeyError, struct.error, IndexError):
        # Not a usable picture track.
        return False


# Input: the children of 'moov'. Output: (chapter text track numbers, picture track numbers, numbers of tracks that carry
# a chapter reference, dictionary number -> track boxes). Raises ValueError for a referenced track that is neither a text
# track nor a matching picture track, so a file with unreadable chapter pictures is left alone ("Nothing was changed").
def plan_all(movie):
    """(text track numbers, picture track numbers, numbers of the tracks that refer to them, number -> track).

    A `chap` reference to a track that is neither a chapter text track nor a picture track of chapter pictures that
    matches the chapter count is refused: dropping it would lose pictures the editor cannot show."""
    # Map each track number to its boxes.
    tracks = {}
    # Walk the children of the movie box.
    for kind, payload in movie:
        # Only track boxes.
        if kind == b'trak':
            # Parse the children of this track.
            boxes = _track_boxes(payload)
            # Store under its track number.
            tracks[mp4_edits._track_number(boxes)] = boxes
    # named: track numbers that chapter references point at; referring: tracks that hold such a reference.
    named, referring = [], []
    # Look at every track.
    for number, boxes in tracks.items():
        # The track reference box ('tref') lists links to other tracks, if present.
        for kind, value in library.atoms(boxes.get(b'tref', b'')):
            # A 'chap' reference points at chapter tracks.
            if kind == b'chap':
                # Remember this track carries the reference.
                referring.append(number)
                # The reference holds 32-bit track numbers; unpack as many whole numbers as fit (len // 4, ignoring stray bytes).
                named.extend(struct.unpack(f'>{len(value) // 4}I', value[:len(value) // 4 * 4]))
    # Split the referenced tracks into text tracks and other kinds.
    text, others = [], []
    # Each referenced number once, in order (dict.fromkeys drops duplicates and keeps order).
    for number in dict.fromkeys(named):
        # The track, or None when the reference is dangling.
        track = tracks.get(number)
        # Ignore a reference to a track that does not exist.
        if track is None:
            # Next number.
            continue
        # Chapter text tracks go to `text`, anything else to `others`.
        (text if mp4_edits._is_text(_handler(track), track) else others).append(number)
    # Referenced tracks that are valid chapter picture tracks.
    images = []
    # Check each non-text referenced track.
    for number in others:
        # Unknown chapter count so far.
        count = None
        # A chapter count can be read only from a text track.
        if text:
            # Counting samples can fail on a damaged track.
            try:
                # Number of chapter names in the first text track.
                count = len(mp4_edits.text_samples(tracks[text[0]]))
            # Unreadable table.
            except ValueError:
                # Treat as unknown.
                count = None
        # It is a picture track only when it has one picture per chapter.
        if count is not None and is_image_track(tracks[number], count):
            # Keep it as a picture track.
            images.append(number)
        # Anything else cannot be edited safely.
        else:
            # Refuse; nothing has been changed at this point.
            raise ValueError('This file keeps its chapters as pictures that the editor cannot read (they do not match '
                             'the chapter names), so they cannot be changed. Nothing was changed.')
    # The plan.
    return text, images, referring, tracks


# Same as plan_all but without the picture tracks: (text track numbers, referring track numbers, track dictionary).
def chapter_plan(movie):
    """(numbers of the text tracks that hold chapters, numbers of the tracks that refer to them, number -> track).
    The picture tracks of chapter pictures are not included: see `plan_all`."""
    # Call plan_all and ignore the picture list.
    text, _, referring, tracks = plan_all(movie)
    # The three results.
    return text, referring, tracks


# Input: the track dictionary. Output: the number of the track a brand-new chapter reference goes on: the first enabled
# video track, else the first audio track. Raises ValueError if neither exists.
def default_referrer(tracks):
    """The track a new chapter reference goes on: the first enabled picture track, else the first sound track."""
    # Prefer a picture track, then a sound track.
    for wanted in (b'vide', b'soun'):
        # Look at each track in file order.
        for number, boxes in tracks.items():
            # The track header flags are the low 24 bits of the first 32-bit number (version byte in the top 8 bits).
            flags = struct.unpack_from('>I', boxes[b'tkhd'])[0] & 0xFFFFFF
            # Bit 0 is "enabled". A video track must be enabled; an audio track is accepted whatever its flag.
            if _handler(boxes) == wanted and (flags & 1 or wanted == b'soun'):
                # First match wins.
                return number
    # Nothing to attach chapters to.
    raise ValueError('The file has no picture or sound track to attach chapters to.')


# Input: the movie children, the chapter rows [(start ns, end, {tag: name})], the languages (main first), the file offset
# where new samples will start, the old chapter text and picture track numbers, the tracks that carry the chapter
# reference, the track dictionary, the pictures (or None) and whether the file is QuickTime. Output: (the new 'moov' box,
# the bytes of new sample data). Rules: old chapter tracks are dropped and new ones appended; the main language is named
# last in the reference (D-121); the old 'chpl' list is replaced; media tracks keep their data untouched. Raises
# ValueError for two chapters at the same instant or unusable pictures. No file access.
def build_movie(movie, rows, languages, chunk_offset, old_text, referring, tracks, pictures=None, old_images=(),
                quicktime=False, link_every_track=False):
    """The new moov box, and the bytes of the new chapter samples. pictures is one entry for each row (JPEG bytes or
    None); when any chapter has one, a hidden picture track is written and named first in the `chap` reference."""
    # Movie clock, length, next free track id, and where it sits.
    scale, duration, next_id, id_at = movie_header(movie)
    # Movie length converted from its own clock to ticks of the chapter clock (nanoseconds go through chapters.NS), at least 1.
    total = max(ticks(round(duration * chapters.NS / scale)), 1)
    # A last chapter that already ends inside the movie keeps its end (D-056, D-057): FFmpeg wrote it, and a rewrite
    # that only adds pictures must not stretch it to the movie's length (4.000167 s instead of 4 s).
    if rows and rows[-1][1] and 0 < ticks(rows[-1][1]) < total and ticks(rows[-1][1]) > ticks(rows[-1][0]):
        # Keep it.
        total = ticks(rows[-1][1])
        # The tracks' own headers say the same (Apple's reader takes the last end from there), in the movie's clock.
        duration = min(duration, max(round(total * scale / TICKS), 1))
    # Chapter starts in ticks; the first chapter is forced to 0.
    starts = [ticks(0 if number == 0 else row[0]) for number, row in enumerate(rows)]
    # When there are chapters the first starts at zero.
    if rows:
        # Force the first start to zero.
        starts[0] = 0
    # Track ids: reuse the numbers of the old chapter text tracks first.
    ids = list(old_text)
    # If more languages than old tracks, take new numbers from the movie's next free id.
    ids += [next_id + number for number in range(max(0, len(languages) - len(ids)))]
    # Drop extra old tracks when there are fewer languages now.
    ids = ids[:len(languages)]
    # The next free id after all numbers used.
    new_next = max([next_id] + [number + 1 for number in ids])
    # Normalise to a list (None becomes empty).
    pictures = list(pictures or [])
    # Pictures are written only when there is one entry per chapter and at least one is real.
    with_pictures = bool(rows) and len(pictures) == len(rows) and any(pictures)
    # Track number of the picture track, if any.
    image_id = None
    # Choose its number.
    if with_pictures:
        # Reuse the old picture track's number if there was one, otherwise take the next free number.
        image_id = old_images[0] if old_images else new_next
        # Make sure the next free id is above it.
        new_next = max(new_next, image_id + 1)
    # The main language is the track named last, which is the one FFmpeg-based players read (D-121); the picture
    # track is named first (measured: either order gives Apple's reader the pictures, FFmpeg still reads the names).
    # The 'chap' reference list: picture track first (if any), then the languages with the main language last. Reason: the
    # main language is the one FFmpeg-based players read (D-121).
    reference = ([image_id] if with_pictures else []) + ((list(reversed(ids[1:])) + [ids[0]]) if ids else [])
    # Two chapters rounded to the same tick would give a zero-length chapter.
    if rows and len(starts) != len(set(starts)):
        # Refuse with a message the editor shows.
        raise ValueError('Two chapters would start at the same instant in this file.')
    # The tracks that will carry the reference: the ones that already do, or a default track when none and chapters exist.
    referrers = list(dict.fromkeys(referring)) or ([default_referrer(tracks)] if rows else [])
    # D-398: when asked, a file that had no chapter reference gets one from every track, as FFmpeg writes it (measured: the
    # IAMF checks, FFprobe and MediaInfo read the movie the same either way).
    if link_every_track and rows and not referring:
        # Every track of the file that is not one of the new chapter tracks.
        referrers = [number for number in tracks if number not in ids and number != image_id]
    # pieces: sample bytes to append; new_tracks: new 'trak' boxes; offset: where the next samples will sit in the file.
    pieces, new_tracks, offset = [], [], chunk_offset
    # No tracks are written when chapters are being removed.
    if rows:
        # One text track per language.
        for number, tag in zip(ids, languages):
            # The name of every chapter in this language.
            texts = [row[2][tag] for row in rows]
            # Build the track and its samples.
            trak, data = chapter_track(number, tag, texts, starts, total, duration, offset)
            # Collect the track box.
            new_tracks.append(trak)
            # Collect the samples.
            pieces.append(data)
            # The next samples follow these.
            offset += len(data)
        # Add the hidden picture track.
        if with_pictures:
            # Imported here, not at the top, only when pictures are used (reason not recorded; may avoid an import cycle).
            import chapter_pictures
            # Check that the pictures can share one track (one format).
            conflict = chapter_pictures.format_conflict(pictures)
            # A problem was found.
            if conflict:
                # Show the problem text as the error.
                raise ValueError(conflict)
            # The format of the first real picture: 'jpeg' or 'png'.
            kind = chapter_pictures.image_kind(next(data for data in pictures if data))
            # Read each picture's width and height with the matching reader.
            infos = [chapter_pictures.png_info(data) if kind == 'png' else chapter_pictures.jpeg_info(data)
                     for data in pictures if data]
            # The track is as big as the biggest picture.
            size = (max(info['width'] for info in infos), max(info['height'] for info in infos))
            # Build the picture track and its samples.
            trak, data = image_track(image_id, pictures, starts, total, duration, offset, quicktime, size, kind)
            # Collect the track box.
            new_tracks.append(trak)
            # Collect the samples.
            pieces.append(data)
            # Advance the offset.
            offset += len(data)
    # The new content of the 'moov' box is built here.
    body = b''
    # Go through the old children in order.
    for kind, payload in movie:
        # A track.
        if kind == b'trak':
            # Parse its children.
            boxes = _track_boxes(payload)
            # Its track number.
            number = mp4_edits._track_number(boxes)
            # Old chapter tracks are dropped; new ones are added below.
            if number in old_text or number in old_images:
                # Skip it.
                continue
            # A track that carries the reference gets the new one.
            if number in referrers and rows:
                # Set its 'chap' reference to the new list.
                payload = _with_reference(payload, reference)
            # Chapters removed: take the reference out.
            elif number in referrers:
                # Remove the 'chap' reference.
                payload = _without_reference(payload)
        # The movie header: update the next free track id.
        elif kind == b'mvhd':
            # Replace the 4 bytes at the id position.
            payload = payload[:id_at] + struct.pack('>I', new_next) + payload[id_at + 4:]
        # User data box: rebuilt below without the old 'chpl'.
        elif kind == b'udta':
            # NOTE: this value is never used, because the next line continues the loop; the user data is rebuilt after the loop.
            payload = b''.join(library.box(k, v) for k, v in library.atoms(payload) if k != b'chpl')
            # Skip writing it here; it is written after the new tracks.
            continue
        # Write this child (possibly changed) into the new body.
        body += library.box(kind, payload)
    # New chapter tracks go after the existing children.
    body += b''.join(new_tracks)
    # Take the old user data payload, or empty bytes if none.
    udta = next((p for k, p in movie if k == b'udta'), b'')
    # Copy every child of it except an old 'chpl' list.
    udta = b''.join(library.box(k, v) for k, v in library.atoms(udta) if k != b'chpl')
    # The new Nero list (or None when no chapters or too many).
    chpl = chpl_box(rows) if rows else None
    # Add it if there is one.
    if chpl:
        # Append to the user data.
        udta += chpl
    # Write the 'udta' box only when it has content.
    if udta:
        # Append it.
        body += library.box(b'udta', udta)
    # The new movie box and the new sample bytes.
    return library.box(b'moov', body), b''.join(pieces)


# Input: a 'trak' payload and the list of track numbers. Output: the payload with its 'tref' box holding a 'chap' entry
# for those numbers. An existing 'tref' keeps its other entries; if none exists, a new 'tref' is placed before 'mdia'.
# An existing 'tref' may sit anywhere in the track (earlier steps write it after 'mdia'); it is merged where it is, because a
# second 'tref' in one track makes Apple's player drop the whole track (the movie then shows only its chapter pictures).
def _with_reference(payload, reference):
    # Child list and output list.
    children, result = _children(payload), []
    # True when the track already has a reference box, wherever it is, so no second one is inserted before 'mdia'.
    placed = any(kind == b'tref' for kind, _ in children)
    # The 'chap' entry: the track numbers as 32-bit big-endian numbers.
    chap = library.box(b'chap', struct.pack(f'>{len(reference)}I', *reference))
    # Walk the children in order.
    for kind, value in children:
        # The existing reference box: merge.
        if kind == b'tref':
            # Its other entries, without any old 'chap'.
            kept = b''.join(library.box(k, v) for k, v in library.atoms(value) if k != b'chap')
            # Rewrite with the new 'chap' added.
            result.append(library.box(b'tref', kept + chap))
            # Done.
            placed = True
        # No 'tref' anywhere in the track: insert a new one just before the media box.
        elif kind == b'mdia' and not placed:
            # The new reference box.
            result.append(library.box(b'tref', chap))
            # Then the media box itself.
            result.append(library.box(kind, value))
            # Done.
            placed = True
        # Any other child is copied as is.
        else:
            # Copy.
            result.append(library.box(kind, value))
    # The new payload. NOTE: if the track has neither a 'tref' nor an 'mdia' box, no reference is added.
    return b''.join(result)


# Input: a 'trak' payload. Output: the payload with any 'chap' entry removed; an emptied 'tref' box is dropped.
def _without_reference(payload):
    # Output children.
    result = []
    # Walk the children.
    for kind, value in _children(payload):
        # The reference box.
        if kind == b'tref':
            # Other entries, without 'chap'.
            kept = b''.join(library.box(k, v) for k, v in library.atoms(value) if k != b'chap')
            # Keep the box only if something is left.
            if kept:
                # Write it back.
                result.append(library.box(b'tref', kept))
        # Other children are copied.
        else:
            # Copy.
            result.append(library.box(kind, value))
    # The new payload.
    return b''.join(result)


# Input: a box payload. Output: the same bytes with the 'tref' boxes and the chunk tables (grouping and offsets) removed,
# recursively. Two tracks that should be unchanged compare equal even though their sample offsets moved.
def _signature(payload):
    """A track with its chapter reference and chunk offsets left out, to compare tracks that should not have changed."""
    # Output bytes.
    result = b''
    # Walk the children.
    for kind, value in library.atoms(payload):
        # Leave references out.
        if kind == b'tref':
            # Next child.
            continue
        # A box that holds boxes: process inside it.
        if kind in mp4_edits.CONTAINERS:
            # Recurse.
            value = _signature(value)
        # How the samples are grouped into chunks and where the chunks lie may change (the time-ordered layout, D-594):
        # the sample sizes and times, which stay in the signature, say what the samples are, and the packets are compared
        # separately.
        elif kind in (b'stco', b'co64', b'stsc'):
            # Left out.
            continue
        # Add the child.
        result += library.box(kind, value)
    # The comparable bytes.
    return result


# Input: a file path. Output: one comparable byte string per track that is not a chapter track, used to prove that saving
# chapters did not change any other track. Reads the file (never writes).
def other_tracks(path):
    """Every track that is not a chapter track, as comparable bytes (chapter reference and chunk offsets left out)."""
    # Read the movie index.
    movie = mp4_edits.read_movie(path)
    # Work out the chapter tracks (tracks is not used).
    text, images, _, tracks = plan_all(movie)
    # All other tracks, normalised.
    return [_signature(payload) for kind, payload in movie if kind == b'trak'
            and mp4_edits._track_number(_track_boxes(payload)) not in text + images]


# Input: a list of box tuples whose first item is the type. Output: just the types.
def _kinds(boxes):
    # The type list.
    return [item[0] for item in boxes]


# ---------------------------------------------------------------- writing

# Input: the space available (old index plus a free box behind it) and the new index size. Output: True when the new one
# fits exactly or leaves at least 8 bytes, the smallest box (size and type), so a valid 'free' box can fill the gap.
def fits(room, new):
    """True when a new index of `new` bytes can go in `room` bytes (the old index and the free box behind it), the
    rest being nothing or a free box of at least 8 bytes."""
    # Exact fit, or room for a free box header.
    return new == room or new + 8 <= room


# Input: a file path. Output: whatever library.movie_layout returns. Fragmented files (movie pieces in 'moof' boxes) are
# refused with the editor's wording, because chapters cannot be edited there.
def layout_or_refuse(path):
    """library.movie_layout, with a fragmented file refused in the editor's words."""
    # Ask for the layout.
    try:
        # The layout.
        return library.movie_layout(path)
    # A problem reading it.
    except ValueError as error:
        # The matching text 'ragmented' covers both 'Fragmented' and 'fragmented'.
        if 'ragmented' in str(error):
            # Replace the technical message with the editor's.
            raise ValueError('This file is stored in pieces (fragmented); save a new copy from Remuxing to edit its '
                             'chapters.') from None
        # Anything else is passed on unchanged.
        raise


# Decorator: turns parsing failures (struct errors, short reads) into one plain-language error naming "movie index of
# this file" instead of a traceback.
@plain_damage('movie index of this file')
# Input: the staged copy's path, the chapter rows, the languages (main first), say (a progress callback), free_bytes (a
# test hook for the disk space), report (a dictionary the method used is stored in) and the pictures. Output: the path
# of the finished file, normally the same path. Side effects: changes the staged file in place (never the original: the
# caller passes a copy). Three methods (see the module header): index at the end, in place, or rewrite with
# make_fast_start. Raises ValueError for fragmented files, files with several or a compressed movie index, or not
# enough free space for a rewrite.
def write_chapters(staged, rows, languages, say=None, free_bytes=None, report=None, pictures=None, link_every_track=False):
    """Change the chapters of the staged copy. rows is [(start ns, end ns or None, {tag: name})], languages the
    tags with the main one first; rows == [] removes the chapters. Returns the path of the finished staged file
    (the same path, or the path of a rewritten file that replaced it). pictures is one JPEG (bytes) or None for each
    row; no chapter pictures given removes the file's own picture track."""
    # A do-nothing function when no callback was given.
    say = say or (lambda text: None)
    # Use the caller's dictionary or a throw-away one.
    report = report if report is not None else {}
    # Make sure it is a Path.
    staged = Path(staged)
    # Open for reading and writing without truncating; the with-statement closes it even on errors.
    with open(staged, 'r+b') as file:
        # Seek to the end; seek returns the new position, which is the file size.
        size = file.seek(0, 2)
        # The top-level boxes as (type, start, size, header size).
        boxes = list(library.find_boxes(file, 0, size))
        # Just the types.
        kinds = _kinds(boxes)
        # Movie fragments ('moof') or a fragment index ('mfra') mean a fragmented file.
        if b'moof' in kinds or b'mfra' in kinds:
            # Refuse.
            raise ValueError('This file is stored in pieces (fragmented); save a new copy from Remuxing to edit its '
                             'chapters.')
        # Exactly one movie index is needed.
        if kinds.count(b'moov') != 1:
            # Refuse.
            raise ValueError('This file does not have exactly one movie index, so its chapters cannot be edited.')
        # Position of the 'moov' in the box list.
        index = kinds.index(b'moov')
        # Where it starts, how big it is, and how long its header is.
        _, moov_at, moov_size, moov_header = boxes[index]
        # Go to its contents.
        file.seek(moov_at + moov_header)
        # Read and split its children.
        movie = list(library.atoms(file.read(moov_size - moov_header)))
        # A compressed movie index (rare, old) cannot be edited.
        if b'cmov' in dict(movie):
            # Refuse.
            raise ValueError('This file has a compressed movie index, so its chapters cannot be edited.')
        # What chapter tracks exist now.
        old_text, old_images, referring, tracks = plan_all(movie)
        # Back to the start.
        file.seek(0)
        # Bytes 8 to 12 are the major brand of the 'ftyp' box; 'qt  ' means a QuickTime MOV.
        quicktime = file.read(12)[8:12] == b'qt  '
        # Overwrite the old chapter samples with zeros, so the old names and pictures do not linger.
        # Zero out the old chapter samples so the old names and pictures do not stay in the file as hidden data.
        for number in old_text + old_images:
            # Each sample's position and length.
            for _, _, offset, length, _ in mp4_edits.text_samples(tracks[number]):
                # Go to the sample.
                file.seek(offset)
                # bytes(n) is n zero bytes.
                file.write(bytes(length))
        # The 'free' box right after the 'moov', if any.
        free_after = boxes[index + 1] if index + 1 < len(boxes) and kinds[index + 1] == b'free' else None
        # Space the new index may use: the old index plus the free box.
        room = moov_size + (free_after[2] if free_after else 0)
        # True when the movie index is the last box in the file.
        last = index == len(boxes) - 1
        # True when the movie index comes before the media data (the "fast start" layout).
        front = b'mdat' in kinds and index < kinds.index(b'mdat')
        # Index at the end: the old index can be cut off and replaced.
        if last:
            # New samples go in an 'mdat' that starts where the old index started; its 8-byte header comes first.
            chunk = moov_at + 8
            # Build the new index and the sample bytes.
            moov, data = build_movie(movie, rows, languages, chunk, old_text, referring, tracks, pictures, old_images, quicktime, link_every_track)
            # Go to the old index.
            file.seek(moov_at)
            # Only if there are samples.
            if data:
                # Write the sample box.
                file.write(library.box(b'mdat', data))
            # Then the new index.
            file.write(moov)
            # Cut off whatever is left of the old index.
            file.truncate()
            # Tell the caller which way was used.
            report['method'] = 'index at the end'
            # Done.
            return staged
        # Otherwise samples go at the end of the file after an 8-byte 'mdat' header.
        chunk = size + 8
        # Build the new index.
        moov, data = build_movie(movie, rows, languages, chunk, old_text, referring, tracks, pictures, old_images, quicktime, link_every_track)
        # Index in front and the new one fits: overwrite it where it is.
        if front and fits(room, len(moov)):
            # Go to the old index.
            file.seek(moov_at)
            # Write the new one over it.
            file.write(moov)
            # Leftover space.
            rest = room - len(moov)
            # Fill any gap.
            if rest:
                # A 'free' box covering the rest (its payload is zeros).
                file.write(library.box(b'free', bytes(rest - 8)))
            # Go to the end of the file.
            file.seek(size)
            # Add the samples.
            if data:
                # Write them in a new 'mdat'.
                file.write(library.box(b'mdat', data))
            # Push Python's buffer to the operating system.
            file.flush()
            # Ask the operating system to write to disk, so a crash cannot leave a half-written index.
            os.fsync(file.fileno())
            # Record the method.
            report['method'] = 'in place'
            # Done.
            return staged
        # The index does not fit, or it is not in front of the media data: the old one becomes empty space, the new
        # samples and index go at the end, and one rewrite puts the index in front with its reserve again.
        # Index does not fit: turn the old one into a 'free' box.
        file.seek(moov_at)
        # The 'free' box has the same total size as the old index (8-byte header plus zeros).
        file.write(library.box(b'free', bytes(moov_size - 8)))
        # Go to the end.
        file.seek(size)
        # Add samples.
        if data:
            # Write them.
            file.write(library.box(b'mdat', data))
        # The new index goes at the very end.
        file.write(moov)
        # Flush Python's buffer.
        file.flush()
        # Force it to disk.
        os.fsync(file.fileno())
    # Provisional: a rewrite follows below.
    report['method'] = 'rewrite'
    # The index was not in front of the media, so the layout is already fine.
    if not front:
        # Record the method.
        report['method'] = 'index at the end'
        # Done.
        return staged
    # Space the rewrite needs: the file size plus 2 percent plus 256 MiB for the reserve.
    needed = int(size * 1.02) + 256 * 1024 * 1024
    # Free disk space on the staged file's volume (or the value a test passed).
    enough, found = free_space.check(staged.parent, needed, free_bytes)
    # Not enough room.
    if not enough:
        # Refuse with the numbers in gigabytes. The staged copy already holds the appended data and the new index (only the staged copy, never
        # the original); NOTE: the message still says nothing was changed.
        raise ValueError(f'The new chapters do not fit in the space reserved in this file, so it would have to be '
                         f'rewritten, which needs {needed / 1e9:.1f} GB free; {found.free / 1e9:.1f} GB is free. Nothing '
                         'was changed.')
    # Tell the user what is about to happen.
    say('The new chapters did not fit in the reserved space, so the file is being rewritten once, with its index in '
        'front…')
    # A hidden temporary name in the same folder with a random part, so os.replace stays on one volume.
    second = staged.with_name(f'.mm-{secrets.token_hex(6)}.tmp')
    # Make sure the temporary file is removed.
    try:
        # Rewrite the whole file into the temporary copy with the index in front and a reserve of free space.
        # make_fast_start falls back to the old box-by-box move when the time-ordered layout cannot be reached (D-597), so a
        # file that the old engine could make fast start never fails the chapter save for that reason. False means nothing was
        # written (the index is already in front with its reserve): there is then nothing to swap.
        if mp4_edits.make_fast_start(staged, second, mp4_edits.reserve_for(staged), note=say):
            # Copy the modification time, permissions and similar attributes.
            library.copy_file_attributes(staged, second)
            # Replace the staged file with the new one in one step.
            os.replace(second, staged)
    # Runs on success and on error.
    finally:
        # Delete the temporary file if it is still there.
        second.unlink(missing_ok=True)
    # The path of the finished file.
    return staged
