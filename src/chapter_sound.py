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


# ---------------------------------------------------------------- version 2.4 to 2.3 (D-127)

# Frames that exist only in version 2.4: they have no 2.3 form, so a conversion leaves them out and lists them.
V24_ONLY = {'TDEN', 'TDRL', 'TDTG', 'TIPL', 'TMCL', 'TMOO', 'TPRO', 'TSOA', 'TSOP', 'TSOT', 'TSST', 'ASPI', 'EQU2', 'RVA2',
            'SEEK', 'SIGN'}
ENCODED_OTHER = {'SYLT', 'USER', 'OWNE', 'COMR'}   # frames with an encoding byte that this module does not re-encode


def _terminator(encoding):
    return b'\0\0' if encoding in (1, 2) else b'\0'


def _split_term(data, encoding):
    """(text, rest) up to the first terminator of the encoding, or (data, b'') when there is none."""
    unit = len(_terminator(encoding))
    for at in range(0, len(data) - unit + 1, unit):
        if data[at:at + unit] == bytes(unit):
            return data[:at], data[at + unit:]
    return data, b''


def _decode(data, encoding):
    if encoding == 0:
        return data.decode('latin-1')
    if encoding == 3:
        return data.decode('utf-8')
    if data[:2] == b'\xff\xfe':
        return data[2:].decode('utf-16-le')
    if data[:2] == b'\xfe\xff':
        return data[2:].decode('utf-16-be')
    return data.decode('utf-16-be')


def _utf16(text):
    return b'\xff\xfe' + text.encode('utf-16-le') + b'\0\0'


def _make23(identifier, body):
    return identifier.encode('ascii') + struct.pack('>I', len(body)) + b'\0\0' + body


def convert_frame_to_23(identifier, raw):
    """The version 2.3 frames (full bytes) that say exactly what a version 2.4 frame says, or None when there is no
    exact 2.3 form (a 2.4-only frame, a frame with flags, several text values, a date that does not split)."""
    body = raw[10:]
    if raw[8:10] != b'\0\0' or identifier in V24_ONLY:
        return None
    try:
        if identifier in ('TDRC', 'TDOR'):
            value = _decode(_split_term(body[1:], body[0])[0], body[0]) if body else ''
            found = re.fullmatch(r'(\d{4})(?:-(\d{2})-(\d{2})(?:T(\d{2}):(\d{2})(?::\d{2})?)?)?', value)
            if not found or (identifier == 'TDOR' and found[2]):
                return None
            year, month, day, hour, minute = found.groups()   # seconds have no place in version 2.3 (`partial_loss`)
            if identifier == 'TDOR':
                return [_make23('TORY', b'\x00' + year.encode())]
            made = [_make23('TYER', b'\x00' + year.encode())]
            if month:
                made.append(_make23('TDAT', b'\x00' + (day + month).encode()))
            if hour:
                made.append(_make23('TIME', b'\x00' + (hour + minute).encode()))
            return made
        if identifier.startswith('T') and identifier != 'TXXX':
            encoding = body[0]
            if encoding == 0 or encoding == 1:
                return [_make23(identifier, body)]
            parts = [part for part in _decode_all(body[1:], encoding) if part != '']
            if len(parts) > 1:
                return None
            return [_make23(identifier, b'\x01' + _utf16(parts[0] if parts else ''))]
        if identifier in ('TXXX', 'WXXX', 'COMM', 'USLT', 'APIC', 'GEOB'):
            encoding = body[0]
            if encoding in (0, 1):
                return [_make23(identifier, body)]
            return _convert_encoded(identifier, body)
        if identifier in ENCODED_OTHER and body and body[0] in (2, 3):
            return None
        return [_make23(identifier, body)]
    except (UnicodeDecodeError, IndexError, ValueError):
        return None


def partial_loss(identifier, raw):
    """A phrase for what a converted frame still cannot keep, or None: a version 2.4 date with seconds is held as year,
    day and time (TYER, TDAT, TIME), which have no seconds."""
    if identifier != 'TDRC' or raw[8:10] != b'\0\0':
        return None
    body = raw[10:]
    try:
        value = _decode(_split_term(body[1:], body[0])[0], body[0]) if body else ''
    except (UnicodeDecodeError, IndexError, ValueError):
        return None
    return 'TDRC (the seconds of the time)' if re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}', value) else None


def _decode_all(data, encoding):
    unit = len(_terminator(encoding))
    parts, at, start = [], 0, 0
    while at <= len(data) - unit:
        if data[at:at + unit] == bytes(unit):
            parts.append(_decode(data[start:at], encoding))
            at += unit
            start = at
        else:
            at += unit
    if start < len(data):
        parts.append(_decode(data[start:], encoding))
    return parts


def _convert_encoded(identifier, body):
    """UTF-8 and UTF-16BE (2.4 only) text re-encoded as UTF-16 with a byte-order mark, in frames with a description."""
    encoding, data = body[0], body[1:]
    if identifier == 'TXXX':
        description, rest = _split_term(data, encoding)
        values = [part for part in _decode_all(rest, encoding)]
        if len(values) > 1:
            return None
        return [_make23('TXXX', b'\x01' + _utf16(_decode(description, encoding)) + _utf16(values[0] if values else '')[:-2])]
    if identifier == 'WXXX':
        description, url = _split_term(data, encoding)
        return [_make23('WXXX', b'\x01' + _utf16(_decode(description, encoding)) + url)]
    if identifier in ('COMM', 'USLT'):
        language, data = data[:3], data[3:]
        description, text = _split_term(data, encoding)
        return [_make23(identifier, b'\x01' + language + _utf16(_decode(description, encoding))
                        + _utf16(_decode(text.rstrip(b'\0') if encoding == 3 else text, encoding))[:-2])]
    if identifier == 'APIC':
        mime, data = _split_term(data, 0)
        picture_type, data = data[:1], data[1:]
        description, picture = _split_term(data, encoding)
        return [_make23('APIC', b'\x01' + mime + b'\0' + picture_type + _utf16(_decode(description, encoding)) + picture)]
    if identifier == 'GEOB':
        mime, data = _split_term(data, 0)
        name, data = _split_term(data, encoding)
        description, payload = _split_term(data, encoding)
        return [_make23('GEOB', b'\x01' + mime + b'\0' + _utf16(_decode(name, encoding))
                        + _utf16(_decode(description, encoding)) + payload)]
    return None


def convert_frames_to_23(frames):
    """([version 2.3 frames], [ids of the frames left out]) for [(id, raw)] of a version 2.4 tag (without CHAP, CTOC)."""
    made, lost = [], []
    for identifier, raw in frames:
        converted = convert_frame_to_23(identifier, raw)
        if converted is None:
            lost.append(identifier)
        else:
            made.extend(converted)
    return made, lost


def sub_frame_sizes(rows):
    """The body size of the largest sub-frame a chapter name makes in a version 2.4 tag (name, one terminator)."""
    return max([2 + len(text.encode('utf-8')) for _, _, text in rows] or [0])


def needs_version_3(rows, pictures=None, extras=()):
    """True when the chapter frames cannot be written as version 2.4 so that readers find them: a picture is held, or
    a sub-frame (a name, a link) would be 128 bytes or longer, which FFmpeg 9.0.2 cannot read in a version 2.4 tag
    (measured 3 December 2026; plan section 11)."""
    if any(pictures or []):
        return True
    return sub_frame_sizes(rows) >= 128 or any(len(raw) - 10 >= 128 for raw in extras)


def tag_plan(source, rows, pictures=None):
    """{'version', 'convert' (True when a version 2.4 tag becomes 2.3), 'lost' [frame ids left out]} for saving these
    rows into the MP3 `source`; shared by the check (which lists the loss) and the save."""
    head = tag_head(source)
    version, frames, _ = read_tag(head) if head else (None, [], 0)
    extras = []
    if version:
        for identifier, raw in frames:
            if identifier == 'CHAP':
                extras += [sub for name, sub in _chap_parts(raw, version)[3] if name not in ('TIT2', 'APIC')]
    want3 = needs_version_3(rows, pictures, extras)
    if version == 3 or (version is None and want3):
        return {'version': 3, 'convert': False, 'lost': []}
    if version is None:
        return {'version': 4, 'convert': False, 'lost': []}
    if version == 4 and want3:
        others = [(i, r) for i, r in frames if i not in ('CHAP', 'CTOC')]
        _, lost = convert_frames_to_23(others)
        lost += [phrase for i, r in others if convert_frame_to_23(i, r) is not None and (phrase := partial_loss(i, r))]
        for identifier, raw in frames:
            if identifier == 'CHAP':
                for name, sub in _chap_parts(raw, version)[3]:
                    if name not in ('TIT2', 'APIC') and convert_frame_to_23(name, sub) is None:
                        lost.append(f'{name} in a chapter')
        return {'version': 3, 'convert': True, 'lost': lost}
    return {'version': 4, 'convert': False, 'lost': []}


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


def _decode_text(body):
    """The first string of an ID3 text frame body (encoding byte first), or '' when it cannot be decoded."""
    if not body:
        return ''
    encoding, data = body[0], body[1:]
    try:
        if encoding == 0:
            return data.split(b'\0')[0].decode('latin-1')
        if encoding == 3:
            return data.split(b'\0')[0].decode('utf-8')
        if encoding in (1, 2):
            if data[:2] == b'\xff\xfe':
                codec, data = 'utf-16-le', data[2:]
            elif data[:2] == b'\xfe\xff':
                codec, data = 'utf-16-be', data[2:]
            else:
                codec = 'utf-16-be'
            for at in range(0, len(data) - 1, 2):
                if data[at:at + 2] == b'\0\0':
                    data = data[:at]
                    break
            return data.decode(codec)
    except UnicodeDecodeError:
        return ''
    return ''


def _readable_picture(data):
    """True for JPEG bytes the editor holds as the chapter's picture; an APIC the editor could not read stays as it was."""
    if data is None:
        return False
    import chapter_pictures
    try:
        chapter_pictures.jpeg_info(data)
        return True
    except ValueError:
        return False


def apic_picture(raw):
    """The picture bytes of an APIC sub-frame (with its 10-byte header) when it holds a JPEG, else None."""
    body = raw[10:]
    if len(body) < 4:
        return None
    mime_end = body.find(b'\0', 1)
    if mime_end < 0:
        return None
    if body[1:mime_end].lower() not in (b'image/jpeg', b'image/jpg', b'jpeg', b'jpg'):
        return None
    at = mime_end + 2   # the picture type byte follows the mime type; then the description, ended by a terminator
    unit = 2 if body[0] in (1, 2) else 1
    while at < len(body) and body[at:at + unit] != bytes(unit):
        at += unit
    data = body[at + unit:]
    return data if data[:3] == b'\xff\xd8\xff' else None


def read_chapters(head):
    """[{'key', 'start' ms, 'end' ms, 'title', 'picture' bytes or None, 'parts' [ids of the other sub-frames]}] of the
    CHAP frames of the tag at the start of `head`, in file order, read here and not by FFmpeg (which reads none of a
    version 2.4 tag once a sub-frame is 128 bytes or longer). ValueError for a tag this module will not read."""
    version, frames, _ = read_tag(head)
    result = []
    for identifier, raw in frames:
        if identifier != 'CHAP':
            continue
        element, start, end, subs = _chap_parts(raw, version)
        title, picture, parts = '', None, []
        for name, sub in subs:
            if name == 'TIT2' and not title:
                title = _decode_text(sub[10:])
            elif name == 'APIC' and picture is None and (found := apic_picture(sub)) is not None:
                picture = found
            else:
                parts.append(name)
        result.append({'key': chap_key(element.decode('latin-1'), raw), 'start': start, 'end': end, 'title': title,
                       'picture': picture, 'parts': parts})
    return result


MAX_TAG_BYTES = 256_000_000   # a larger ID3 tag is refused up front rather than read whole into memory


def tag_head(path):
    """The bytes of the ID3v2 tag at the start of a file ('' when it has none or its size is not plain)."""
    with open(path, 'rb') as file:
        head = file.read(10)
        if head[:3] != b'ID3' or len(head) < 10 or any(byte & 0x80 for byte in head[6:10]):
            return b''
        size = _syncsafe(head[6:10])
        if size > MAX_TAG_BYTES:
            raise ValueError(f'The ID3 tag of this file is {size / 1e6:.0f} MB, larger than the {MAX_TAG_BYTES // 1_000_000} MB '
                             'the editor reads, so chapters in this file are not read or changed. Nothing was changed.')
        file.seek(0)
        return file.read(10 + size)


def chapter_frames(rows, old_frames, version, say=None, elements=None, pictures=None, source_version=None):
    """The CHAP frames (and the table of contents) for rows [(start ns, end ns, name)]. `elements` is the key (see
    `chap_key`) of the CHAP frame each row came from (the chapter's `id3Element`, carried through the editor), or None for a chapter that did not come
    from this file. An old chapter with that element id keeps its other sub-frames (a picture, a link) and its id, wherever
    it moves to; only its name, start and end are renewed. Each old chapter is used once: a copy of a chapter, or a new
    chapter, gets nothing of another's. Only when no row carries an id at all (a caller that does not track them)
    does a row fall back to an old chapter starting at the same millisecond; otherwise a row with no id is a new chapter.

    `pictures` is one JPEG (bytes) or None for each row: it becomes an APIC sub-frame (picture type 0, no description)
    in that chapter's frame, and a JPEG picture that an old chapter held is not kept as an "other" sub-frame (the
    document's picture replaces it). `version` is the version written; `source_version` the one `old_frames` are in,
    and the old chapters' own sub-frames (a link) are converted when they differ."""
    say = say or (lambda text: None)
    source_version = source_version or version
    pictures = list(pictures) if pictures is not None else [None] * len(rows)
    elements = list(elements) if elements is not None else [None] * len(rows)
    old = [(identifier, raw) for identifier, raw in old_frames if identifier == 'CHAP']
    tables = [raw for identifier, raw in old_frames if identifier == 'CTOC']
    if len(tables) > 1:
        raise ValueError('This file has several tables of contents (nested chapters), which the chapter editor cannot '
                         'rewrite without losing them. Nothing was changed.')
    parsed = [(raw, *_chap_parts(raw, source_version)) for _, raw in old]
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
        # An ID3 CHAP frame holds whole milliseconds: nearest, halves later (chapters.units, D-235).
        start_ms, end_ms = chapters.units(start, 1000), chapters.units(end, 1000)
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
            element = parsed[match][1].decode('latin-1')
            for name, raw in parsed[match][4]:
                if name == 'TIT2' or (name == 'APIC' and _readable_picture(apic_picture(raw))):
                    continue   # the title is renewed; a JPEG picture is the document's `picture`
                if source_version == version:
                    extra.append(raw)
                else:
                    converted = convert_frame_to_23(name, raw) if version == 3 else None
                    extra.extend(converted or [])
        if element is None:
            counter = number
            while f'chp{counter}' in used_ids:
                counter += 1
            element = f'chp{counter}'
            used_ids.add(element)
        picture = pictures[number] if number < len(pictures) else None
        mime = b'image/png' if picture and picture[:8] == b'\x89PNG\r\n\x1a\n' else b'image/jpeg'
        picture_frame = (_frame('APIC', b'\x00' + mime + b'\x00\x00\x00' + picture, version),) if picture else ()
        body = (element.encode('latin-1') + b'\0' + struct.pack('>IIII', start_ms, end_ms, 0xFFFFFFFF, 0xFFFFFFFF)
                + _frame('TIT2', _text_body(text, version), version) + b''.join(picture_frame) + b''.join(extra))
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
            subframes = [raw for _, raw in _subframes(body[at:], source_version)]
            if source_version != version:
                subframes = [new for name, raw in _subframes(body[at:], source_version) for new in (convert_frame_to_23(name, raw) or [])]
        body = (name.encode('latin-1') + b'\0' + bytes([3, len(ids)]) + b''.join(i.encode('latin-1') + b'\0' for i in ids)
                + b''.join(subframes))
        table = [_frame('CTOC', body, version)]
    elif ids:
        say('More than 255 chapters: the table of contents frame was left out; the chapter frames hold them all.')
    return made, table


def write_mp3(source, target, rows, say=None, elements=None, pictures=None, agreed_loss=None):
    """Copy `source` to `target` with its chapter frames replaced and every other frame and every byte after the tag
    exactly as it was. Chapter pictures go in as APIC sub-frames. A tag with pictures, or with a name or link too long
    for version 2.4 readers, is written as version 2.3 (D-127); a version 2.4 tag is converted with every frame that
    has an exact 2.3 form, and the others are left out (`tag_plan` lists them before the save). `agreed_loss` is the list
    the person was shown and agreed to (None: not checked): a save that would leave out anything not in it refuses.
    Returns the version."""
    plan = tag_plan(source, rows, pictures)
    if agreed_loss is not None and plan['convert']:
        from collections import Counter
        more = Counter(plan['lost']) - Counter(agreed_loss)
        if more:
            raise ValueError('Saving would leave out tag frames you were not told about (' + ', '.join(sorted(more))
                             + '). Check the chapters again before saving. Nothing was changed.')
    with open(source, 'rb') as file:
        head = file.read(10)
        size = _syncsafe(head[6:10]) + 10 if head[:3] == b'ID3' and len(head) == 10 and not any(
            byte & 0x80 for byte in head[6:10]) else 0
        file.seek(0)
        old_version, frames, end = read_tag(file.read(size))
        version = plan['version']
        others = [(identifier, raw) for identifier, raw in frames if identifier not in ('CHAP', 'CTOC')]
        if plan['convert']:
            keep, _ = convert_frames_to_23(others)
            say and say('The tag is written as version 2.3, because readers find chapter pictures and long chapter names '
                        'only in version 2.3.' + (f' {len(plan["lost"])} frame(s) have no 2.3 form and are left out.'
                                                  if plan['lost'] else ''))
        else:
            keep = [raw for _, raw in others]
        chapter_list, table = chapter_frames(rows, frames, version, say, elements, pictures, old_version or version)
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
    counted at all), for a file that had no ID3v2 tag the new tag the chapters live in (no other frame), and for a
    version 2.4 tag written as 2.3 (D-127) the frames converted by value: every frame with an exact 2.3 form must be
    in the new tag as that form, and nothing else may be there. The sound digest must match exactly."""
    if before == after:
        return True
    if before['version'] is None and after['version'] in (3, 4):
        return before['frames'] == after['frames'] == [] and before['rest'] == after['rest']
    if before['version'] == 4 and after['version'] == 3:
        frames = [(raw[:4].decode('latin-1'), raw) for raw in before['frames']]
        converted, _ = convert_frames_to_23(frames)
        return converted == after['frames'] and before['rest'] == after['rest']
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
        # The comment holds thousandths of a second: the shared rounding (D-235), then three places, nothing cut.
        entries.append(f'CHAPTER{number:03d}={chapters.format_time(chapters.saved_time(start, "flac"), 3)}'.encode())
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


# ---------------------------------------------------------------- music tags in MP3 and FLAC (#391, D-246)
# Writers for the tags of a looked-up song or album. Like the chapter writers above they change only the tag: every frame
# or comment they do not write, every picture they do not replace and every sound byte is copied exactly, and the written
# file is checked against the source before it is returned. A tag they cannot rewrite safely is refused with the reason.
# The values come as the Vorbis-style names library_metadata.music_names_to_write makes: {NAME: [text]}.

# ID3 frames that hold one name each (the same table library_metadata reads them back with).
ID3_TEXT_FRAMES = {'TITLE': 'TIT2', 'ARTIST': 'TPE1', 'ALBUM': 'TALB', 'ALBUMARTIST': 'TPE2', 'LABEL': 'TPUB',
                   'ISRC': 'TSRC', 'GENRE': 'TCON'}
# Names stored in a TXXX frame under Picard's description (library_metadata.MUSIC_ID_NAMES says the same; a test checks it).
ID3_TXXX_NAMES = {'MUSICBRAINZ_TRACKID': 'MusicBrainz Track Id', 'MUSICBRAINZ_ALBUMID': 'MusicBrainz Album Id',
                  'MUSICBRAINZ_RELEASEGROUPID': 'MusicBrainz Release Group Id',
                  'MUSICBRAINZ_ARTISTID': 'MusicBrainz Artist Id',
                  'MUSICBRAINZ_ALBUMARTISTID': 'MusicBrainz Album Artist Id',
                  'MUSICBRAINZ_RELEASETRACKID': 'MusicBrainz Release Track Id',
                  'CATALOGNUMBER': 'CATALOGNUMBER', 'BARCODE': 'BARCODE', 'ORIGINALDATE': 'ORIGINALDATE'}
# The owner of the UFID frame that holds the recording's MusicBrainz ID.
MUSICBRAINZ_UFID = b'http://musicbrainz.org'


def _picture_size(data):
    """(width, height) read from the header of a JPEG or PNG, or ValueError."""
    if data[:8] == b'\x89PNG\r\n\x1a\n' and len(data) >= 24:
        return struct.unpack('>II', data[16:24])
    if data[:2] == b'\xff\xd8':
        at = 2
        while at + 9 < len(data):
            if data[at] != 0xFF:
                at += 1
                continue
            marker = data[at + 1]
            if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7 or marker == 0xFF:
                at += 1 if marker == 0xFF else 2
                continue
            length = struct.unpack('>H', data[at + 2:at + 4])[0]
            if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                height, width = struct.unpack('>HH', data[at + 5:at + 9])
                return width, height
            at += 2 + length
    raise ValueError('The cover picture is not a JPEG or PNG that can be read.')


def _txxx_description(raw):
    """The description of a TXXX frame (full bytes), or None when it cannot be read."""
    body = raw[10:]
    if not body:
        return None
    try:
        text, _ = _split_term(body[1:], body[0])
        return _decode(text, body[0])
    except (UnicodeDecodeError, IndexError):
        return None


def _apic_type(raw):
    """The picture type byte of an APIC frame (full bytes), or None when it cannot be read."""
    body = raw[10:]
    end = body.find(b'\0', 1)
    return body[end + 1] if 0 < end < len(body) - 1 else None


def _id3_music_frames(names, version, cover):
    """([new frames (full bytes)], {frame ids replaced}, {TXXX descriptions replaced, lower case}, replace a front cover?)
    for the names in `names`, written as version 2.3 or 2.4."""
    made, replaced, descriptions = [], set(), set()

    def text_body(value):
        return _text_body(value, version)

    def txxx(description, value):
        if version == 4:
            return b'\x03' + description.encode('utf-8') + b'\0' + value.encode('utf-8') + b'\0'
        return b'\x01' + _utf16(description) + _utf16(value)

    for name, frame in ID3_TEXT_FRAMES.items():
        values = [v for v in names.get(name, []) if v]
        if not values:
            continue
        replaced.add(frame)
        if name == 'GENRE' and version == 4:
            body = b'\x03' + b'\0'.join(v.encode('utf-8') for v in values) + b'\0'
        else:
            body = text_body(', '.join(values) if name == 'GENRE' else values[0])
        made.append(_frame(frame, body, version))
    # Track and disc numbers: "n" or "n/total". A total with no number is not written (the number would be unknown).
    for number, total, frame in (('TRACKNUMBER', 'TOTALTRACKS', 'TRCK'), ('DISCNUMBER', 'TOTALDISCS', 'TPOS')):
        if names.get(number):
            replaced.add(frame)
            made.append(_frame(frame, text_body(names[number][0] + ('/' + names[total][0] if names.get(total) else '')), version))
    # The release date: version 2.4 holds it whole in TDRC; version 2.3 splits it (year, day and month).
    if names.get('DATE'):
        value = names['DATE'][0]
        replaced.update({'TDRC', 'TYER', 'TDAT', 'TIME'})
        if version == 4:
            made.append(_frame('TDRC', text_body(value), version))
        else:
            made.append(_frame('TYER', text_body(value[:4]), version))
            if re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
                made.append(_frame('TDAT', text_body(value[8:10] + value[5:7]), version))
    # The original release date: TDOR in 2.4; in 2.3 TORY (the year) and the whole date in a TXXX frame.
    if names.get('ORIGINALDATE'):
        value = names['ORIGINALDATE'][0]
        replaced.update({'TDOR', 'TORY'})
        descriptions.add('originaldate')
        if version == 4:
            made.append(_frame('TDOR', text_body(value), version))
        else:
            # The whole date first, so a reader that takes the first value gets it (the year frame follows).
            if len(value) > 4:
                made.append(_frame('TXXX', txxx('ORIGINALDATE', value), version))
            made.append(_frame('TORY', text_body(value[:4]), version))
    # Other names live in TXXX frames under Picard's descriptions (ORIGINALDATE is handled above).
    for name, description in ID3_TXXX_NAMES.items():
        if name == 'ORIGINALDATE' or name == 'MUSICBRAINZ_TRACKID' or not names.get(name):
            continue
        replaced.add('TXXX')
        descriptions.add(description.lower())
        made.append(_frame('TXXX', txxx(description, names[name][0]), version))
    # The recording's ID goes in the UFID frame Picard uses; an old TXXX copy of it is replaced too.
    if names.get('MUSICBRAINZ_TRACKID'):
        replaced.add('UFID')
        descriptions.add(ID3_TXXX_NAMES['MUSICBRAINZ_TRACKID'].lower())
        made.append(_frame('UFID', MUSICBRAINZ_UFID + b'\0' + names['MUSICBRAINZ_TRACKID'][0].encode('ascii'), version))
    # The front cover: picture type 3.
    if cover:
        mime = b'image/png' if cover[:8] == b'\x89PNG\r\n\x1a\n' else b'image/jpeg'
        made.append(_frame('APIC', b'\x00' + mime + b'\x00\x03\x00' + cover, version))
    return made, replaced, descriptions, bool(cover)


def _replaced_by_music(identifier, raw, replaced, descriptions, cover):
    """True when an existing frame is one the music tags write again."""
    if identifier == 'TXXX':
        return (_txxx_description(raw) or '').lower() in descriptions
    if identifier == 'UFID':
        return 'UFID' in replaced and raw[10:].startswith(MUSICBRAINZ_UFID + b'\0')
    if identifier == 'APIC':
        return cover and _apic_type(raw) == 3
    return identifier in replaced and identifier not in ('TXXX', 'UFID')


def write_music_mp3(source, target, names, cover=None):
    """Copy `source` to `target` with the music tags in `names` written (see above) and the front cover replaced when
    `cover` (JPEG or PNG bytes) is given. The tag keeps its version (2.3 or 2.4); a file with no tag gets 2.4. Every frame
    not written again, the chapter frames included, and all sound are copied exactly; the result is checked before it is
    returned. ValueError, with nothing written to `target`, for a tag this module will not rewrite (version 2.2,
    unsynchronisation, an extended header or a footer, damage) or when the result does not match the source.
    Returns {'version', 'written': [frame ids], 'kept': count of frames kept}."""
    with open(source, 'rb') as file:
        head = file.read(10)
        size = _syncsafe(head[6:10]) + 10 if head[:3] == b'ID3' and len(head) == 10 and not any(
            byte & 0x80 for byte in head[6:10]) else 0
        if size > MAX_TAG_BYTES:
            raise ValueError('The tag of this file is too large to rewrite. Nothing was changed.')
        file.seek(0)
        old_version, frames, end = read_tag(file.read(size))
        version = old_version or 4
        made, replaced, descriptions, with_cover = _id3_music_frames(names, version, cover)
        keep = [raw for identifier, raw in frames if not _replaced_by_music(identifier, raw, replaced, descriptions, with_cover)]
        body = b''.join(keep + made)
        total = len(body) + 128
        tag = b'ID3' + bytes([version, 0, 0]) + _syncsafe_bytes(total) + body + b'\0' * 128
        file.seek(end)
        digest_before = hashlib.sha256()
        with open(target, 'xb') as out:
            out.write(tag)
            while block := file.read(COPY_BLOCK):
                digest_before.update(block)
                out.write(block)
    # The check: the kept frames come first and unchanged, the new ones follow, and the sound is the same.
    try:
        with open(target, 'rb') as file:
            after_version, after_frames, after_end = read_tag(file.read(size_of_tag(target)))
            digest_after = hashlib.sha256()
            file.seek(after_end)
            while block := file.read(COPY_BLOCK):
                digest_after.update(block)
        if (after_version != version or [raw for _, raw in after_frames] != keep + made
                or digest_after.hexdigest() != digest_before.hexdigest()):
            raise ValueError('The written MP3 does not match the original apart from the new tags.')
    except ValueError:
        Path(target).unlink(missing_ok=True)
        raise
    return {'version': version, 'written': [raw[:4].decode('latin-1') for raw in made], 'kept': len(keep)}


def size_of_tag(path):
    """The byte length of the ID3v2 tag at the start of a file (0 when there is none)."""
    with open(path, 'rb') as file:
        head = file.read(10)
    return _syncsafe(head[6:10]) + 10 if head[:3] == b'ID3' and len(head) == 10 else 0


def _read_comments(block):
    """(vendor bytes, [entry bytes]) of a Vorbis comment block, or (b'', []) for None."""
    if block is None:
        return b'', []
    (length,) = struct.unpack_from('<I', block)
    vendor = block[4:4 + length]
    (count,) = struct.unpack_from('<I', block, 4 + length)
    at, entries = 8 + length, []
    for _ in range(count):
        (size,) = struct.unpack_from('<I', block, at)
        entries.append(block[at + 4:at + 4 + size])
        at += 4 + size
    return vendor, entries


def _picture_block(cover):
    """The FLAC picture block (RFC 9639 section 8.8) of a front cover: type 3, no description."""
    width, height = _picture_size(cover)
    mime = b'image/png' if cover[:8] == b'\x89PNG\r\n\x1a\n' else b'image/jpeg'
    return (struct.pack('>I', 3) + struct.pack('>I', len(mime)) + mime + struct.pack('>I', 0)
            + struct.pack('>IIII', width, height, 24, 0) + struct.pack('>I', len(cover)) + cover)


def write_music_flac(source, target, names, cover=None):
    """Copy `source` to `target` with the music comments in `names` replaced (the same names in any case are removed
    first; every other comment stays) and a front cover (picture type 3) replaced when `cover` is given. Every other
    block (stream info, seek table, cue sheet, other pictures, padding) and all sound are copied exactly, and the result is
    checked. ValueError, with nothing written to `target`, for a file this module cannot rewrite or a result that does not
    match. Returns {'written': [names], 'notes': [plain lines]}."""
    prefix, blocks, audio = flac_blocks(source)
    notes = []
    # A cover too large for one block (16 MB) is left out, with a line, rather than failing the tagging.
    picture = None
    if cover:
        try:
            picture = _picture_block(cover)
        except ValueError as error:
            # A picture whose size cannot be read is left out, with the reason; the tags are still written.
            picture = None
            notes.append(f'The cover picture was not written ({error}).')
        if picture and len(picture) >= 1 << 24:
            picture = None
            notes.append('The cover picture is too large for a FLAC picture block, so it was not written.')
    # The comments: old ones of other names stay in order, then the new ones.
    wanted = {name.upper() for name in names}
    if 'TOTALTRACKS' in wanted:
        wanted.add('TRACKTOTAL')
    if 'TOTALDISCS' in wanted:
        wanted.add('DISCTOTAL')
    done, made = False, []
    for kind, data in blocks:
        if kind == 4 and not done:
            vendor, entries = _read_comments(data)
            kept = [e for e in entries if e.split(b'=', 1)[0].decode('latin-1').upper() not in wanted]
            added = [(name + '=' + value).encode('utf-8') for name, values in names.items() for value in values if value]
            entries = kept + added
            made.append((4, struct.pack('<I', len(vendor)) + vendor + struct.pack('<I', len(entries))
                         + b''.join(struct.pack('<I', len(e)) + e for e in entries)))
            done = True
            if picture:
                made.append((6, picture))
        elif kind == 6 and picture and len(data) >= 4 and struct.unpack('>I', data[:4])[0] == 3:
            continue   # the old front cover is replaced
        else:
            made.append((kind, data))
    if not done:
        entries = [(name + '=' + value).encode('utf-8') for name, values in names.items() for value in values if value]
        made.insert(1, (4, struct.pack('<I', 0) + struct.pack('<I', len(entries)) + b''.join(
            struct.pack('<I', len(e)) + e for e in entries)))
        if picture:
            made.insert(2, (6, picture))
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
    # The check: same prefix, every block but the comments and the replaced front cover whole, the kept comments, the sound.
    try:
        before, after = flac_inventory(source), flac_inventory(target)
        old_pictures = [d for k, d in blocks if k == 6 and not (picture and struct.unpack('>I', d[:4])[0] == 3)]
        new_pictures = [d for k, d in flac_blocks(target)[1] if k == 6]
        others_before = [(k, d) for k, d in before['blocks'] if k != 6]
        others_after = [(k, d) for k, d in after['blocks'] if k != 6]
        kept_before = [c for c in before['comments'] if c[0] == 'vendor' or c[1].split(b'=', 1)[0].decode('latin-1').upper() not in wanted]
        kept_after = [c for c in after['comments'] if c in kept_before or c[0] == 'vendor']
        if (before['prefix'] != after['prefix'] or others_before != others_after or before['rest'] != after['rest']
                or kept_after[:len(kept_before)] != kept_before
                or [p for p in new_pictures if p in old_pictures] != old_pictures
                or (picture and picture not in new_pictures)):
            raise ValueError('The written FLAC does not match the original apart from the new tags.')
    except (ValueError, struct.error):
        Path(target).unlink(missing_ok=True)
        raise ValueError('The written FLAC does not match the original apart from the new tags.') from None
    return {'written': sorted(wanted & {n.upper() for n in names}), 'notes': notes}
