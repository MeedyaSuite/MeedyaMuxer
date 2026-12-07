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
import os
from pathlib import Path
import secrets
import shutil
import struct

import chapters
import library_metadata as library
import mp4_edits
from damaged_input import plain_damage

TICKS = 90_000                       # the chapter tracks' own clock
LARGEST_32 = 0xFFFFFFFF

# The boxes of FFmpeg's chapter track that do not depend on the chapters (read from FFmpeg 9.0.2's output).
HDLR = bytes.fromhex('0000003068646c720000000000000000746578740000000000000000000000005375627469746c6548616e646c657200')
GMHD = bytes.fromhex('0000004c676d686400000018676d696e000000000040800080008000000000000000002c746578740001000000000000'
                     '00000000000000000001000000000000000000000000000040000000')
DINF = bytes.fromhex('0000002464696e660000001c6472656600000000000000010000000c75726c2000000001')
# The sample description (a 'text' entry, its font table and a 'btrt' box) is FFmpeg's, but for the bit rate in the
# last box, which FFmpeg works out from the samples: 8 bits for each byte of the samples, over the track's length.
STSD_HEAD = bytes.fromhex(
    '0000005f7374736400000000000000010000004f7465787400000000000000010000000100000000000000000000000000000000000000'
    '010000000000000000000d6674616200010001000000001462747274000000000000004a0000004a')[:-8]


def sample_description(sizes, total):
    rate = sizes * 8 * TICKS // max(total, 1)
    return STSD_HEAD + struct.pack('>II', rate, rate)


# After its duration, a chapter track's header: no layer, group, volume, the plain matrix, no width or height.
TKHD_TAIL = (bytes(8) + struct.pack('>HHHH', 0, 0, 0, 0)
             + struct.pack('>9I', 0x10000, 0, 0, 0, 0x10000, 0, 0, 0, 0x40000000) + bytes(8))


def text_sample(text):
    data = text.encode('utf-8')
    if len(data) > 65535:
        raise ValueError('A chapter name is longer than a chapter track can hold (65 535 bytes).')
    return struct.pack('>H', len(data)) + data + struct.pack('>I4sI', 12, b'encd', 0x100)


def packed_language(tag):
    code = chapters.iso_639_2(tag, terminologic=True)
    letters = code if len(code) == 3 and code.isalpha() and code.islower() else 'und'
    return ((ord(letters[0]) - 0x60) << 10) | ((ord(letters[1]) - 0x60) << 5) | (ord(letters[2]) - 0x60)


def elng_box(tag):
    """The QuickTime extended-language box with the full BCP 47 tag, only when the tag says more than the
    three-letter code in `mdhd` (a region, script or variant, or a language such as yue with no code of its own).
    Apple's reader then lists the track under the full tag and the bare language; FFmpeg ignores the box (D-124)."""
    if not chapters.says_more(tag):
        return b''
    return library.box(b'elng', bytes(4) + chapters.case_tag(tag).encode('ascii') + b'\0')


def ticks(nanoseconds):
    """Whole ticks of the chapter track's 90,000-a-second clock nearest to a time in nanoseconds.

    Uses chapters.units (nearest, a time exactly halfway goes to the later tick, integers only) so that what the
    editor shows (chapters.saved_time) is exactly what is written (D-235)."""
    # One shared rounding rule for every writer and every display.
    return chapters.units(nanoseconds, TICKS)


def full(kind, version_flags, payload):
    return library.box(kind, struct.pack('>I', version_flags) + payload)


def chapter_track(number, tag, texts, starts, total, movie_duration, chunk_offset):
    """One chapter text track as bytes. starts and total are in TICKS; movie_duration in the movie's own clock."""
    samples = [text_sample(text) for text in texts]
    durations = [(starts[i + 1] if i + 1 < len(starts) else total) - start for i, start in enumerate(starts)]
    if any(duration <= 0 for duration in durations) or total > LARGEST_32:
        raise ValueError('The chapter times cannot be written: two chapters start at the same instant, or the file is '
                         'longer than a chapter track can describe (about 13 hours).')
    runs = []
    for duration in durations:
        if runs and runs[-1][1] == duration:
            runs[-1][0] += 1
        else:
            runs.append([1, duration])
    wide = chunk_offset + sum(map(len, samples)) > LARGEST_32
    tkhd = struct.pack('>I4sI', 92, b'tkhd', 2) + struct.pack('>IIII', 0, 0, number, 0) \
        + struct.pack('>I', min(movie_duration, LARGEST_32)) + TKHD_TAIL
    mdhd = library.box(b'mdhd', struct.pack('>IIIIIHH', 0, 0, 0, TICKS, total, packed_language(tag), 0))
    stbl = library.box(b'stbl', b''.join((
        sample_description(sum(map(len, samples)), total),
        full(b'stts', 0, struct.pack('>I', len(runs)) + b''.join(struct.pack('>II', *run) for run in runs)),
        full(b'stsc', 0, struct.pack('>IIII', 1, 1, len(samples), 1)),
        full(b'stsz', 0, struct.pack('>II', 0, len(samples)) + b''.join(struct.pack('>I', len(s)) for s in samples)),
        full(b'co64' if wide else b'stco', 0, struct.pack('>I' + ('Q' if wide else 'I'), 1, chunk_offset)))))
    minf = library.box(b'minf', GMHD + DINF + stbl)
    return library.box(b'trak', tkhd + library.box(b'mdia', mdhd + elng_box(tag) + HDLR + minf)), b''.join(samples)


# After its duration, the picture track's header: no layer, group or volume, the plain matrix (width and height follow).
IMAGE_TKHD_TAIL = (bytes(8) + struct.pack('>HHHH', 0, 0, 0, 0)
                   + struct.pack('>9I', 0x10000, 0, 0, 0, 0x10000, 0, 0, 0, 0x40000000))
VMHD = bytes.fromhex('00000014766d6864000000010000000000000000')
IMAGE_HDLR_MP4 = bytes.fromhex('0000002d68646c72000000000000000076696465000000000000000000000000566964656f48616e646c657200')
IMAGE_HDLR_MOV = bytes.fromhex('0000002d68646c72000000006d686c72766964650000000000000000000000000c566964656f48616e646c6572')
IMAGE_DINF = DINF


def image_sample_entry(width, height, quicktime, bitrate=0, kind='jpeg'):
    """The sample description of a track of JPEG pictures: `jpeg` in MOV, `mp4v` with an `esds` naming JPEG (object
    type 0x6C) in the MP4 brands, as FFmpeg writes them (measured with FFmpeg 9.0.2)."""
    compressor = bytes([3]) + b'png' + bytes(28) if kind == 'png' else bytes([4]) + b'mjpg' + bytes(27)
    head = (bytes(6) + struct.pack('>H', 1) + bytes(16) + struct.pack('>HH', width, height)
            + struct.pack('>II', 0x480000, 0x480000) + bytes(4) + struct.pack('>H', 1) + compressor
            + struct.pack('>Hh', 0x18, -1))
    if kind == 'png':
        return struct.pack('>I4s', 8 + len(head), b'png ') + head   # a `png ` entry is read in either brand
    if quicktime:
        return struct.pack('>I4s', 8 + len(head), b'jpeg') + head
    descriptor = (b'\x03\x80\x80\x80\x1b\x00\x01\x00' + b'\x04\x80\x80\x80\x0d\x6c\x11' + bytes(3)
                  + struct.pack('>II', min(bitrate * 2 + 1, LARGEST_32), min(bitrate, LARGEST_32))
                  + b'\x06\x80\x80\x80\x01\x02')
    esds = struct.pack('>I4sI', 12 + len(descriptor), b'esds', 0) + descriptor
    return struct.pack('>I4s', 8 + len(head) + len(esds), b'mp4v') + head + esds


def image_track(number, pictures, starts, total, movie_duration, chunk_offset, quicktime, size, kind='jpeg'):
    """The hidden picture track of chapter pictures as bytes, and its samples. pictures is one entry for each chapter:
    JPEG bytes, or None for a chapter with no picture of its own (the sample before it then lasts through that
    chapter). starts and total are in TICKS. size is (width, height) of the track. The track is in the movie but not
    enabled, so players do not show it as a second video."""
    entries = [(starts[i], data) for i, data in enumerate(pictures) if data]
    if not entries:
        raise ValueError('There are no chapter pictures to write.')
    if entries[0][0] > 0:
        entries[0] = (0, entries[0][1])   # the first sample starts the track
    samples = [data for _, data in entries]
    durations = [(entries[i + 1][0] if i + 1 < len(entries) else total) - at for i, (at, _) in enumerate(entries)]
    if any(duration <= 0 for duration in durations) or total > LARGEST_32:
        raise ValueError('The chapter pictures cannot be written: two chapters start at the same instant, or the file '
                         'is longer than a picture track can describe (about 13 hours).')
    runs = []
    for duration in durations:
        if runs and runs[-1][1] == duration:
            runs[-1][0] += 1
        else:
            runs.append([1, duration])
    wide = chunk_offset + sum(map(len, samples)) > LARGEST_32
    tkhd = struct.pack('>I4sI', 92, b'tkhd', 2) + struct.pack('>IIII', 0, 0, number, 0) \
        + struct.pack('>I', min(movie_duration, LARGEST_32)) + IMAGE_TKHD_TAIL \
        + struct.pack('>II', size[0] << 16, size[1] << 16)
    mdhd = library.box(b'mdhd', struct.pack('>IIIIIHH', 0, 0, 0, TICKS, total, 0x55C4, 0))   # language und
    bitrate = sum(map(len, samples)) * 8 * TICKS // max(total, 1)
    stsd = full(b'stsd', 0, struct.pack('>I', 1) + image_sample_entry(size[0], size[1], quicktime, bitrate, kind))
    stbl = library.box(b'stbl', b''.join((
        stsd,
        full(b'stts', 0, struct.pack('>I', len(runs)) + b''.join(struct.pack('>II', *run) for run in runs)),
        full(b'stsc', 0, struct.pack('>IIII', 1, 1, len(samples), 1)),
        full(b'stsz', 0, struct.pack('>II', 0, len(samples)) + b''.join(struct.pack('>I', len(s)) for s in samples)),
        full(b'co64' if wide else b'stco', 0, struct.pack('>I' + ('Q' if wide else 'I'), 1, chunk_offset)))))
    hdlr = IMAGE_HDLR_MOV if quicktime else IMAGE_HDLR_MP4
    minf = library.box(b'minf', VMHD + IMAGE_DINF + stbl)
    return library.box(b'trak', tkhd + library.box(b'mdia', mdhd + hdlr + minf)), b''.join(samples)


def chpl_box(rows):
    """The Nero chapter list (main language), or None when there are more than 255 chapters."""
    if len(rows) > chapters.NERO_LIMIT:
        return None
    body = struct.pack('>I', 1 << 24) + bytes(4) + bytes([len(rows)])
    for start, _, names in rows:
        title = next(iter(names.values())).encode('utf-8')[:255]
        while True:
            try:
                title.decode('utf-8')
                break
            except UnicodeDecodeError:
                title = title[:-1]
        # The Nero list holds 100-nanosecond units (10,000,000 a second); chapters.units rounds halves later (D-235).
        body += struct.pack('>QB', chapters.units(start, 10_000_000), len(title)) + title
    return library.box(b'chpl', body)


# ---------------------------------------------------------------- reading what is there

def _children(payload):
    return list(library.atoms(payload))


def _track_boxes(payload):
    return dict(library.atoms(payload))


def _handler(track):
    return dict(library.atoms(track[b'mdia']))[b'hdlr'][8:12]


def movie_header(movie):
    """(timescale, duration, next track id, position of next track id) of the mvhd box payload."""
    header = dict(movie)[b'mvhd']
    if header[0] == 1:
        scale, duration = struct.unpack_from('>IQ', header, 20)
        at = 108
    else:
        scale, duration = struct.unpack_from('>II', header, 12)
        at = 96
    return scale, duration, struct.unpack_from('>I', header, at)[0], at


def _esds_is_jpeg(description):
    """True when an `mp4v` sample description's `esds` box names JPEG (object type 0x6C), as FFmpeg writes it."""
    at = description.find(b'esds')
    if at < 0:
        return False
    body = description[at + 8:]            # after the box name and its version and flags
    for _ in range(12):
        position = body.find(b'\x04')
        if position < 0:
            return False
        position += 1
        while position < len(body) and body[position] & 0x80:
            position += 1
        position += 1
        return position < len(body) and body[position] == 0x6C
    return False


def is_image_track(boxes, count):
    """True for a hidden picture track of chapter pictures: a `vide` track of JPEG (or PNG) pictures with one sample for
    each of the `count` chapters (D-125)."""
    try:
        if _handler(boxes) != b'vide':
            return False
        description = mp4_edits._table(boxes).get(b'stsd', b'')
        kind = description[12:16]
        if kind not in (b'jpeg', b'png ') and not (kind == b'mp4v' and _esds_is_jpeg(description)):
            return False
        return len(mp4_edits.text_samples(boxes)) == count
    except (ValueError, KeyError, struct.error, IndexError):
        return False


def plan_all(movie):
    """(text track numbers, picture track numbers, numbers of the tracks that refer to them, number -> track).

    A `chap` reference to a track that is neither a chapter text track nor a picture track of chapter pictures that
    matches the chapter count is refused: dropping it would lose pictures the editor cannot show."""
    tracks = {}
    for kind, payload in movie:
        if kind == b'trak':
            boxes = _track_boxes(payload)
            tracks[mp4_edits._track_number(boxes)] = boxes
    named, referring = [], []
    for number, boxes in tracks.items():
        for kind, value in library.atoms(boxes.get(b'tref', b'')):
            if kind == b'chap':
                referring.append(number)
                named.extend(struct.unpack(f'>{len(value) // 4}I', value[:len(value) // 4 * 4]))
    text, others = [], []
    for number in dict.fromkeys(named):
        track = tracks.get(number)
        if track is None:
            continue
        (text if mp4_edits._is_text(_handler(track), track) else others).append(number)
    images = []
    for number in others:
        count = None
        if text:
            try:
                count = len(mp4_edits.text_samples(tracks[text[0]]))
            except ValueError:
                count = None
        if count is not None and is_image_track(tracks[number], count):
            images.append(number)
        else:
            raise ValueError('This file keeps its chapters as pictures that the editor cannot read (they do not match '
                             'the chapter names), so they cannot be changed. Nothing was changed.')
    return text, images, referring, tracks


def chapter_plan(movie):
    """(numbers of the text tracks that hold chapters, numbers of the tracks that refer to them, number -> track).
    The picture tracks of chapter pictures are not included: see `plan_all`."""
    text, _, referring, tracks = plan_all(movie)
    return text, referring, tracks


def default_referrer(tracks):
    """The track a new chapter reference goes on: the first enabled picture track, else the first sound track."""
    for wanted in (b'vide', b'soun'):
        for number, boxes in tracks.items():
            flags = struct.unpack_from('>I', boxes[b'tkhd'])[0] & 0xFFFFFF
            if _handler(boxes) == wanted and (flags & 1 or wanted == b'soun'):
                return number
    raise ValueError('The file has no picture or sound track to attach chapters to.')


def build_movie(movie, rows, languages, chunk_offset, old_text, referring, tracks, pictures=None, old_images=(),
                quicktime=False):
    """The new moov box, and the bytes of the new chapter samples. pictures is one entry for each row (JPEG bytes or
    None); when any chapter has one, a hidden picture track is written and named first in the `chap` reference."""
    scale, duration, next_id, id_at = movie_header(movie)
    total = max(ticks(round(duration * chapters.NS / scale)), 1)
    starts = [ticks(0 if number == 0 else row[0]) for number, row in enumerate(rows)]
    if rows:
        starts[0] = 0
    ids = list(old_text)
    ids += [next_id + number for number in range(max(0, len(languages) - len(ids)))]
    ids = ids[:len(languages)]
    new_next = max([next_id] + [number + 1 for number in ids])
    pictures = list(pictures or [])
    with_pictures = bool(rows) and len(pictures) == len(rows) and any(pictures)
    image_id = None
    if with_pictures:
        image_id = old_images[0] if old_images else new_next
        new_next = max(new_next, image_id + 1)
    # The main language is the track named last, which is the one FFmpeg-based players read (D-121); the picture
    # track is named first (measured: either order gives Apple's reader the pictures, FFmpeg still reads the names).
    reference = ([image_id] if with_pictures else []) + ((list(reversed(ids[1:])) + [ids[0]]) if ids else [])
    if rows and len(starts) != len(set(starts)):
        raise ValueError('Two chapters would start at the same instant in this file.')
    referrers = list(dict.fromkeys(referring)) or ([default_referrer(tracks)] if rows else [])
    pieces, new_tracks, offset = [], [], chunk_offset
    if rows:
        for number, tag in zip(ids, languages):
            texts = [row[2][tag] for row in rows]
            trak, data = chapter_track(number, tag, texts, starts, total, duration, offset)
            new_tracks.append(trak)
            pieces.append(data)
            offset += len(data)
        if with_pictures:
            import chapter_pictures
            conflict = chapter_pictures.format_conflict(pictures)
            if conflict:
                raise ValueError(conflict)
            kind = chapter_pictures.image_kind(next(data for data in pictures if data))
            infos = [chapter_pictures.png_info(data) if kind == 'png' else chapter_pictures.jpeg_info(data)
                     for data in pictures if data]
            size = (max(info['width'] for info in infos), max(info['height'] for info in infos))
            trak, data = image_track(image_id, pictures, starts, total, duration, offset, quicktime, size, kind)
            new_tracks.append(trak)
            pieces.append(data)
            offset += len(data)
    body = b''
    for kind, payload in movie:
        if kind == b'trak':
            boxes = _track_boxes(payload)
            number = mp4_edits._track_number(boxes)
            if number in old_text or number in old_images:
                continue
            if number in referrers and rows:
                payload = _with_reference(payload, reference)
            elif number in referrers:
                payload = _without_reference(payload)
        elif kind == b'mvhd':
            payload = payload[:id_at] + struct.pack('>I', new_next) + payload[id_at + 4:]
        elif kind == b'udta':
            payload = b''.join(library.box(k, v) for k, v in library.atoms(payload) if k != b'chpl')
            continue
        body += library.box(kind, payload)
    body += b''.join(new_tracks)
    udta = next((p for k, p in movie if k == b'udta'), b'')
    udta = b''.join(library.box(k, v) for k, v in library.atoms(udta) if k != b'chpl')
    chpl = chpl_box(rows) if rows else None
    if chpl:
        udta += chpl
    if udta:
        body += library.box(b'udta', udta)
    return library.box(b'moov', body), b''.join(pieces)


def _with_reference(payload, reference):
    children, result, placed = _children(payload), [], False
    chap = library.box(b'chap', struct.pack(f'>{len(reference)}I', *reference))
    for kind, value in children:
        if kind == b'tref':
            kept = b''.join(library.box(k, v) for k, v in library.atoms(value) if k != b'chap')
            result.append(library.box(b'tref', kept + chap))
            placed = True
        elif kind == b'mdia' and not placed:
            result.append(library.box(b'tref', chap))
            result.append(library.box(kind, value))
            placed = True
        else:
            result.append(library.box(kind, value))
    return b''.join(result)


def _without_reference(payload):
    result = []
    for kind, value in _children(payload):
        if kind == b'tref':
            kept = b''.join(library.box(k, v) for k, v in library.atoms(value) if k != b'chap')
            if kept:
                result.append(library.box(b'tref', kept))
        else:
            result.append(library.box(kind, value))
    return b''.join(result)


def _signature(payload):
    """A track with its chapter reference and chunk offsets left out, to compare tracks that should not have changed."""
    result = b''
    for kind, value in library.atoms(payload):
        if kind == b'tref':
            continue
        if kind in mp4_edits.CONTAINERS:
            value = _signature(value)
        elif kind in (b'stco', b'co64'):
            value = struct.pack('>I', struct.unpack_from('>I', value, 4)[0])
        result += library.box(kind, value)
    return result


def other_tracks(path):
    """Every track that is not a chapter track, as comparable bytes (chapter reference and chunk offsets left out)."""
    movie = mp4_edits.read_movie(path)
    text, images, _, tracks = plan_all(movie)
    return [_signature(payload) for kind, payload in movie if kind == b'trak'
            and mp4_edits._track_number(_track_boxes(payload)) not in text + images]


def _kinds(boxes):
    return [item[0] for item in boxes]


# ---------------------------------------------------------------- writing

def fits(room, new):
    """True when a new index of `new` bytes can go in `room` bytes (the old index and the free box behind it), the
    rest being nothing or a free box of at least 8 bytes."""
    return new == room or new + 8 <= room


def layout_or_refuse(path):
    """library.movie_layout, with a fragmented file refused in the editor's words."""
    try:
        return library.movie_layout(path)
    except ValueError as error:
        if 'ragmented' in str(error):
            raise ValueError('This file is stored in pieces (fragmented); save a new copy from Remuxing to edit its '
                             'chapters.') from None
        raise


@plain_damage('movie index of this file')
def write_chapters(staged, rows, languages, say=None, free_bytes=None, report=None, pictures=None):
    """Change the chapters of the staged copy. rows is [(start ns, end ns or None, {tag: name})], languages the
    tags with the main one first; rows == [] removes the chapters. Returns the path of the finished staged file
    (the same path, or the path of a rewritten file that replaced it). pictures is one JPEG (bytes) or None for each
    row; no chapter pictures given removes the file's own picture track."""
    say = say or (lambda text: None)
    report = report if report is not None else {}
    staged = Path(staged)
    with open(staged, 'r+b') as file:
        size = file.seek(0, 2)
        boxes = list(library.find_boxes(file, 0, size))
        kinds = _kinds(boxes)
        if b'moof' in kinds or b'mfra' in kinds:
            raise ValueError('This file is stored in pieces (fragmented); save a new copy from Remuxing to edit its '
                             'chapters.')
        if kinds.count(b'moov') != 1:
            raise ValueError('This file does not have exactly one movie index, so its chapters cannot be edited.')
        index = kinds.index(b'moov')
        _, moov_at, moov_size, moov_header = boxes[index]
        file.seek(moov_at + moov_header)
        movie = list(library.atoms(file.read(moov_size - moov_header)))
        if b'cmov' in dict(movie):
            raise ValueError('This file has a compressed movie index, so its chapters cannot be edited.')
        old_text, old_images, referring, tracks = plan_all(movie)
        file.seek(0)
        quicktime = file.read(12)[8:12] == b'qt  '
        # Overwrite the old chapter samples with zeros, so the old names and pictures do not linger.
        for number in old_text + old_images:
            for _, _, offset, length, _ in mp4_edits.text_samples(tracks[number]):
                file.seek(offset)
                file.write(bytes(length))
        free_after = boxes[index + 1] if index + 1 < len(boxes) and kinds[index + 1] == b'free' else None
        room = moov_size + (free_after[2] if free_after else 0)
        last = index == len(boxes) - 1
        front = b'mdat' in kinds and index < kinds.index(b'mdat')
        if last:
            chunk = moov_at + 8
            moov, data = build_movie(movie, rows, languages, chunk, old_text, referring, tracks, pictures, old_images, quicktime)
            file.seek(moov_at)
            if data:
                file.write(library.box(b'mdat', data))
            file.write(moov)
            file.truncate()
            report['method'] = 'index at the end'
            return staged
        chunk = size + 8
        moov, data = build_movie(movie, rows, languages, chunk, old_text, referring, tracks, pictures, old_images, quicktime)
        if front and fits(room, len(moov)):
            file.seek(moov_at)
            file.write(moov)
            rest = room - len(moov)
            if rest:
                file.write(library.box(b'free', bytes(rest - 8)))
            file.seek(size)
            if data:
                file.write(library.box(b'mdat', data))
            file.flush()
            os.fsync(file.fileno())
            report['method'] = 'in place'
            return staged
        # The index does not fit, or it is not in front of the media data: the old one becomes empty space, the new
        # samples and index go at the end, and one rewrite puts the index in front with its reserve again.
        file.seek(moov_at)
        file.write(library.box(b'free', bytes(moov_size - 8)))
        file.seek(size)
        if data:
            file.write(library.box(b'mdat', data))
        file.write(moov)
        file.flush()
        os.fsync(file.fileno())
    report['method'] = 'rewrite'
    if not front:
        report['method'] = 'index at the end'
        return staged
    needed = int(size * 1.02) + 256 * 1024 * 1024
    free = free_bytes if free_bytes is not None else shutil.disk_usage(staged.parent).free
    if free < needed:
        raise ValueError(f'The new chapters do not fit in the space reserved in this file, so it would have to be '
                         f'rewritten, which needs {needed / 1e9:.1f} GB free; {free / 1e9:.1f} GB is free. Nothing '
                         'was changed.')
    say('The new chapters did not fit in the reserved space, so the file is being rewritten once, with its index in '
        'front…')
    second = staged.with_name(f'.mm-{secrets.token_hex(6)}.tmp')
    try:
        mp4_edits.make_fast_start(staged, second, mp4_edits.reserve_for(staged))
        library.copy_file_attributes(staged, second)
        os.replace(second, staged)
    finally:
        second.unlink(missing_ok=True)
    return staged
