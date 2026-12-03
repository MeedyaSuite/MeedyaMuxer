# Chapters in MP3 and FLAC files, written by changing only the tag, so that nothing else in the file is touched.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""An FFmpeg rewrite of an MP3 or FLAC file drops what it cannot carry: ID3 rating, play count, unique file ids and
lyrics frames, the ID3 version, a FLAC cue sheet and seek table (review finding 2 of the chapter worker, D-113,
D-119). These writers change the chapter frames or comments and copy every other tag block and every byte of sound
exactly. A tag they cannot rewrite safely is refused with the reason, never changed silently.
"""
import hashlib
import struct
from pathlib import Path
import re

import chapters

COPY_BLOCK = 1 << 20


# ---------------------------------------------------------------- ID3v2 (MP3)

def _syncsafe(data):
    return (data[0] & 127) << 21 | (data[1] & 127) << 14 | (data[2] & 127) << 7 | (data[3] & 127)


def _syncsafe_bytes(value):
    return bytes([(value >> 21) & 127, (value >> 14) & 127, (value >> 7) & 127, value & 127])


def read_tag(head):
    """(version, frames, end) of the ID3v2 tag at the start of `head`: frames are [(id, raw bytes with header)], end is
    the offset of the first byte after the tag (its padding included). (None, [], 0) when there is no tag.
    ValueError for a tag this module will not rewrite."""
    if head[:3] != b'ID3':
        return None, [], 0
    if len(head) < 10 or head[3] not in (2, 3, 4) or head[4] == 0xFF or any(byte & 0x80 for byte in head[6:10]):
        raise ValueError('The tag of this file is damaged or of a kind the chapter editor cannot rewrite.')
    version, flags = head[3], head[5]
    if version == 2:
        raise ValueError('This file has an old ID3v2.2 tag, which the chapter editor cannot rewrite without losing '
                         'details. Nothing was changed.')
    if flags & 0xC0 or (version == 4 and flags & 0x10):
        raise ValueError('The tag of this file uses unsynchronisation, an extended header or a footer, which the '
                         'chapter editor cannot rewrite safely. Nothing was changed.')
    size = _syncsafe(head[6:10])
    end = 10 + size
    if len(head) < end:
        raise ValueError('The tag of this file is cut short.')
    frames, at = [], 10
    while at + 10 <= end and head[at] != 0:
        identifier = head[at:at + 4]
        if not re.fullmatch(rb'[A-Z0-9]{4}', identifier):
            raise ValueError('A frame of this file\'s tag is damaged. Nothing was changed.')
        length = _syncsafe(head[at + 4:at + 8]) if version == 4 else int.from_bytes(head[at + 4:at + 8], 'big')
        if at + 10 + length > end:
            raise ValueError('A frame of this file\'s tag runs past the end of the tag. Nothing was changed.')
        frames.append((identifier.decode('ascii'), head[at:at + 10 + length]))
        at += 10 + length
    return version, frames, end


def _frame(identifier, body, version):
    size = _syncsafe_bytes(len(body)) if version == 4 else struct.pack('>I', len(body))
    return identifier.encode('ascii') + size + b'\0\0' + body


def _text_body(text, version):
    if version == 4:
        return b'\x03' + text.encode('utf-8') + b'\0'
    return b'\x01\xff\xfe' + text.encode('utf-16-le') + b'\0\0'


def _subframes(body, version):
    result, at = [], 0
    while at + 10 <= len(body) and body[at] != 0:
        length = _syncsafe(body[at + 4:at + 8]) if version == 4 else int.from_bytes(body[at + 4:at + 8], 'big')
        if at + 10 + length > len(body):
            raise ValueError('A chapter frame of this file is damaged. Nothing was changed.')
        result.append((body[at:at + 4].decode('latin-1'), body[at:at + 10 + length]))
        at += 10 + length
    return result


def _chap_parts(raw, version):
    body = raw[10:]
    end = body.find(b'\0')
    if end < 0 or len(body) < end + 17:
        raise ValueError('A chapter frame of this file is damaged. Nothing was changed.')
    start_ms, end_ms = struct.unpack('>II', body[end + 1:end + 9])
    return body[:end], start_ms, end_ms, _subframes(body[end + 17:], version)


def chap_key(element, raw):
    """What a chapter carries through the editor to name its CHAP frame: the element id and a short digest of the frame, so a
    chapter copied from another file that happens to use the same id never picks up this file's picture."""
    return f'{element}#{hashlib.sha256(raw).hexdigest()[:12]}'


def chap_details(head):
    """[(chap_key, start ms, end ms, [ids of the sub-frames other than the title])] of the CHAP frames of the tag at the
    start of `head`, in file order. [] for no tag or one that cannot be read (the file's own reader then decides)."""
    try:
        version, frames, _ = read_tag(head)
        result = []
        for identifier, raw in frames:
            if identifier == 'CHAP':
                element, start, end, subs = _chap_parts(raw, version)
                result.append((chap_key(element.decode('latin-1'), raw), start, end, [name for name, _ in subs if name != 'TIT2']))
        return result
    except (ValueError, struct.error):
        return []


def tag_head(path):
    """The bytes of the ID3v2 tag at the start of a file ('' when it has none or its size is not plain)."""
    with open(path, 'rb') as file:
        head = file.read(10)
        if head[:3] != b'ID3' or len(head) < 10 or any(byte & 0x80 for byte in head[6:10]):
            return b''
        file.seek(0)
        return file.read(10 + _syncsafe(head[6:10]))


def chapter_frames(rows, old_frames, version, say=None, elements=None):
    """The CHAP frames (and the table of contents) for rows [(start ns, end ns, name)]. `elements` is the key (see
    `chap_key`) of the CHAP frame each row came from (the chapter's `id3Element`, carried through the editor), or None for a chapter that did not come
    from this file. An old chapter with that element id keeps its other sub-frames (a picture, a link) and its id, wherever
    it moves to; only its name, start and end are renewed. Each old chapter is used once: a copy of a chapter, or a new
    chapter, gets nothing of another's. Only when no row carries an id at all (a caller that does not track them)
    does a row fall back to an old chapter starting at the same millisecond; otherwise a row with no id is a new chapter."""
    say = say or (lambda text: None)
    elements = list(elements) if elements is not None else [None] * len(rows)
    old = [(identifier, raw) for identifier, raw in old_frames if identifier == 'CHAP']
    tables = [raw for identifier, raw in old_frames if identifier == 'CTOC']
    if len(tables) > 1:
        raise ValueError('This file has several tables of contents (nested chapters), which the chapter editor cannot '
                         'rewrite without losing them. Nothing was changed.')
    parsed = [(raw, *_chap_parts(raw, version)) for _, raw in old]
    taken, used_ids, made, ids = set(), {p[1].decode('latin-1') for p in parsed}, [], []
    claimed = {}
    tracked = any(elements)
    for number, wanted in enumerate(elements):
        if wanted:
            hit = next((i for i, p in enumerate(parsed)
                        if i not in claimed.values() and chap_key(p[1].decode('latin-1'), p[0]) == wanted), None)
            if hit is not None:
                claimed[number] = hit
    for number, (start, end, text) in enumerate(rows):
        start_ms, end_ms = round(start / 1e6), round(end / 1e6)
        if max(start_ms, end_ms) > 0xFFFFFFFE:
            raise ValueError('A chapter time is longer than an MP3 chapter frame can hold (about 49 days).')
        if number in claimed:
            match = claimed[number]
        elif tracked:
            match = None   # the caller tracks ids and this row has none, or one no old chapter has: a new or copied chapter
        else:
            match = next((i for i, p in enumerate(parsed)
                          if i not in taken and i not in claimed.values() and p[2] == start_ms), None)
        extra, element = [], None
        if match is not None:
            taken.add(match)
            element, extra = parsed[match][1].decode('latin-1'), [raw for name, raw in parsed[match][4] if name != 'TIT2']
        if element is None:
            counter = number
            while f'chp{counter}' in used_ids:
                counter += 1
            element = f'chp{counter}'
            used_ids.add(element)
        body = (element.encode('latin-1') + b'\0' + struct.pack('>IIII', start_ms, end_ms, 0xFFFFFFFF, 0xFFFFFFFF)
                + _frame('TIT2', _text_body(text, version), version) + b''.join(extra))
        made.append(_frame('CHAP', body, version))
        ids.append(element)
    table = []
    if ids and len(ids) <= 255:
        subframes, name = [], 'toc'
        if tables:
            body = tables[0][10:]
            end = body.find(b'\0')
            name = body[:end].decode('latin-1') or 'toc'
            count = body[end + 2] if len(body) > end + 2 else 0
            at = end + 3
            for _ in range(count):
                at = body.find(b'\0', at) + 1
            subframes = [raw for _, raw in _subframes(body[at:], version)]
        body = (name.encode('latin-1') + b'\0' + bytes([3, len(ids)]) + b''.join(i.encode('latin-1') + b'\0' for i in ids)
                + b''.join(subframes))
        table = [_frame('CTOC', body, version)]
    elif ids:
        say('More than 255 chapters: the table of contents frame was left out; the chapter frames hold them all.')
    return made, table


def write_mp3(source, target, rows, say=None, elements=None):
    """Copy `source` to `target` with its chapter frames replaced and every other frame and every byte after the tag
    exactly as it was. Returns the tag's version."""
    with open(source, 'rb') as file:
        head = file.read(10)
        size = _syncsafe(head[6:10]) + 10 if head[:3] == b'ID3' and len(head) == 10 and not any(
            byte & 0x80 for byte in head[6:10]) else 0
        file.seek(0)
        version, frames, end = read_tag(file.read(size))
        keep = [raw for identifier, raw in frames if identifier not in ('CHAP', 'CTOC')]
        chapter_list, table = chapter_frames(rows, frames, version or 4, say, elements)
        version = version or 4
        body = b''.join(keep + table + chapter_list)
        padding = 128
        total = len(body) + padding
        tag = b'ID3' + bytes([version, 0, 0]) + _syncsafe_bytes(total) + body + b'\0' * padding
        file.seek(end)
        with open(target, 'xb') as out:
            out.write(tag)
            while block := file.read(COPY_BLOCK):
                out.write(block)
    return version


def mp3_inventory(path):
    """What must be the same before and after a chapter save: the tag version, every frame except the chapter ones
    (their full bytes), and a digest of everything after the tag (sound, ID3v1 and trailing data)."""
    with open(path, 'rb') as file:
        head = file.read(10)
        size = _syncsafe(head[6:10]) + 10 if head[:3] == b'ID3' and len(head) == 10 else 0
        file.seek(0)
        version, frames, end = read_tag(file.read(size))
        digest = hashlib.sha256()
        while block := file.read(COPY_BLOCK):
            digest.update(block)
    return {'version': version, 'frames': [raw for identifier, raw in frames if identifier not in ('CHAP', 'CTOC')],
            'rest': digest.hexdigest()}


def same_apart_from_chapters(before, after):
    """True when two `mp3_inventory` results differ only in what a chapter save may change: the chapter frames (not
    counted at all) and, for a file that had no ID3v2 tag, the new tag the chapters live in (version 4, no other frame).
    The sound digest and every other frame must match exactly."""
    if before == after:
        return True
    if before['version'] is None and after['version'] == 4:
        return before['frames'] == after['frames'] == [] and before['rest'] == after['rest']
    return False


# ---------------------------------------------------------------- FLAC

def flac_blocks(path):
    """(prefix, blocks, audio offset): blocks are [(type, data)] in order. The prefix is anything before 'fLaC'
    (an ID3 tag some files carry), kept as it is."""
    with open(path, 'rb') as file:
        head = file.read(10)
        prefix = b''
        if head[:3] == b'ID3' and len(head) == 10:
            prefix = head + file.read(_syncsafe(head[6:10]))
        else:
            file.seek(0)
        if file.read(4) != b'fLaC':
            raise ValueError('This file is not FLAC.')
        blocks = []
        while True:
            header = file.read(4)
            if len(header) < 4:
                raise ValueError('The metadata of this FLAC file is cut short.')
            size = int.from_bytes(header[1:4], 'big')
            data = file.read(size)
            if len(data) < size:
                raise ValueError('The metadata of this FLAC file is cut short.')
            blocks.append((header[0] & 0x7F, data))
            if header[0] & 0x80:
                return prefix, blocks, file.tell()


def _comment_block(old, rows):
    """A Vorbis comment block holding the old comments but the chapter ones, then the new chapter comments."""
    vendor = b''
    entries = []
    if old is not None:
        (length,) = struct.unpack_from('<I', old)
        vendor = old[4:4 + length]
        (count,) = struct.unpack_from('<I', old, 4 + length)
        at = 8 + length
        for _ in range(count):
            (size,) = struct.unpack_from('<I', old, at)
            entries.append(old[at + 4:at + 4 + size])
            at += 4 + size
    entries = [entry for entry in entries if not re.match(rb'(?i)CHAPTER\d+(NAME)?=', entry)]
    for number, (start, _, text) in enumerate(rows, 1):
        entries.append(f'CHAPTER{number:03d}={chapters.format_time(round(start / 1e6) * 1_000_000)}'.encode())
        entries.append(f'CHAPTER{number:03d}NAME={text}'.encode('utf-8'))
    return struct.pack('<I', len(vendor)) + vendor + struct.pack('<I', len(entries)) + b''.join(
        struct.pack('<I', len(entry)) + entry for entry in entries)


def write_flac(source, target, rows):
    """Copy `source` to `target` with its chapter comments replaced. Every other metadata block (stream info, seek
    table, cue sheet, pictures, padding, applications) and every sound byte is copied exactly."""
    prefix, blocks, audio = flac_blocks(source)
    made, replaced = [], False
    for kind, data in blocks:
        if kind == 4 and not replaced:
            made.append((4, _comment_block(data, rows)))
            replaced = True
        elif kind == 4:
            made.append((kind, data))   # a second comment block is not valid FLAC; kept as it was
        else:
            made.append((kind, data))
    if not replaced:
        made.insert(1, (4, _comment_block(None, rows)))
    for _, data in made:
        if len(data) >= 1 << 24:
            raise ValueError('The tag of this FLAC file would be too large for its metadata block.')
    with open(source, 'rb') as file, open(target, 'xb') as out:
        out.write(prefix + b'fLaC')
        for index, (kind, data) in enumerate(made):
            last = 0x80 if index == len(made) - 1 else 0
            out.write(bytes([kind | last]) + len(data).to_bytes(3, 'big') + data)
        file.seek(audio)
        while block := file.read(COPY_BLOCK):
            out.write(block)


def flac_inventory(path):
    """Every block except the comments, whole, and the comments that are not chapters, and a digest of the sound."""
    prefix, blocks, audio = flac_blocks(path)
    digest = hashlib.sha256()
    with open(path, 'rb') as file:
        file.seek(audio)
        while block := file.read(COPY_BLOCK):
            digest.update(block)
    comments = []
    for kind, data in blocks:
        if kind == 4:
            (length,) = struct.unpack_from('<I', data)
            (count,) = struct.unpack_from('<I', data, 4 + length)
            at = 8 + length
            comments.append(('vendor', data[4:4 + length]))
            for _ in range(count):
                (size,) = struct.unpack_from('<I', data, at)
                entry = data[at + 4:at + 4 + size]
                at += 4 + size
                if not re.match(rb'(?i)CHAPTER\d+(NAME)?=', entry):
                    comments.append(('comment', entry))
    return {'prefix': prefix, 'blocks': [(k, d) for k, d in blocks if k not in (4, 1)],
            'streaminfo': [d for k, d in blocks if k == 0], 'comments': comments, 'rest': digest.hexdigest()}
