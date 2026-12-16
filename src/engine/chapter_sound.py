# Chapters in MP3 and FLAC files, written by changing only the tag, so that nothing else in the file is touched.
# Copyright © 2026 MWBM Partners. All rights reserved.

# How this file fits: src/engine/chapter_files.py (reading chapters and planning a save) and src/engine/chapter_save.py (the save and its
# before-and-after check) call these functions when the chapter editor reads or saves chapters in an MP3 or FLAC file;
# src/engine/library_metadata.py reuses `read_tag`, `tag_head` and two small decoders, and src/engine/remux_helper.py calls the music writers.
# FFmpeg would rewrite the whole file and drop tags it cannot carry, so this module
# edits the tag bytes itself: it reads the ID3v2 tag (MP3) or the metadata blocks (FLAC), swaps only the chapter frames or
# chapter comments, and copies every other byte unchanged. Each writer is paired with an inventory function that lets the
# caller prove, after the write, that nothing but the chapters changed. The last section (#391, D-246) writes music tags
# (title, artist, MusicBrainz ids, cover) the same careful way. Main entry points: read_chapters, write_mp3, write_flac,
# mp3_inventory, flac_inventory, same_apart_from_chapters, write_music_mp3 and write_music_flac.
# Python references: struct https://docs.python.org/3/library/struct.html , hashlib https://docs.python.org/3/library/hashlib.html ,
# re https://docs.python.org/3/library/re.html , FLAC format https://www.rfc-editor.org/rfc/rfc9639.html .
"""An FFmpeg rewrite of an MP3 or FLAC file drops what it cannot carry: ID3 rating, play count, unique file ids and
lyrics frames, the ID3 version, a FLAC cue sheet and seek table (review finding 2 of the chapter worker, D-113,
D-119). These writers change the chapter frames or comments and copy every other tag block and every byte of sound
exactly. A tag they cannot rewrite safely is refused with the reason, never changed silently.
"""
# hashlib gives SHA-256 digests, used to prove the sound bytes were copied unchanged.
import hashlib
# struct packs and unpacks fixed-size binary fields (frame sizes, times, FLAC lengths).
import struct
# Path is used only to delete a half-written output file after a failed check.
from pathlib import Path
# re matches frame ids and Vorbis comment names.
import re

# The shared chapter module: its `units` and `format_time` give the one agreed rounding of chapter times (D-235).
import chapters
# audio_export reads a picture's colour depth for the FLAC picture block.
import audio_export

# The size of one read when copying sound bytes: 1 MiB (1 << 20), so a long file is never held whole in memory.
COPY_BLOCK = 1 << 20


# ID3v2 tags: a 10-byte header (the letters ID3, version, revision, flags, 4-byte size) then frames, each with a 10-byte header (4-letter id, 4-byte size, 2 flag bytes) and a body.
# ---------------------------------------------------------------- ID3v2 (MP3)

# Decode a "syncsafe" integer: four bytes that each use only their low 7 bits (the top bit is always 0 so the value never looks like an MPEG sync pattern). Used for the tag size and, in version 2.4, frame sizes.
def _syncsafe(data):
    # Mask each byte to 7 bits, shift it into place (21, 14, 7, 0) and join the four parts with bitwise OR.
    return (data[0] & 127) << 21 | (data[1] & 127) << 14 | (data[2] & 127) << 7 | (data[3] & 127)


# Encode an integer as four syncsafe bytes: the reverse of `_syncsafe`. Input: value below 2**28. Output: 4 bytes.
def _syncsafe_bytes(value):
    # Take 7 bits at a time from the top (shifts 21, 14, 7, 0), each masked with 127, so no output byte has its top bit set.
    return bytes([(value >> 21) & 127, (value >> 14) & 127, (value >> 7) & 127, value & 127])


# Reads the ID3v2 tag header and frame list from the first bytes of a file. Raises ValueError (with a plain-English message that reaches the person) for any tag this module will not rewrite, so nothing is changed silently.
def read_tag(head):
    """(version, frames, end) of the ID3v2 tag at the start of `head`: frames are [(id, raw bytes with header)], end is
    the offset of the first byte after the tag (its padding included). (None, [], 0) when there is no tag.
    ValueError for a tag this module will not rewrite."""
    # No "ID3" marker means no tag: report version None, no frames and an end offset of 0 (the sound starts at byte 0).
    if head[:3] != b'ID3':
        # Return the "no tag" answer: (version, frames, end) = (None, [], 0).
        return None, [], 0
    # Refuse a damaged header: too short, a version other than 2.2/2.3/2.4, a revision byte of 0xFF, or a size byte with its top bit set (not syncsafe).
    if len(head) < 10 or head[3] not in (2, 3, 4) or head[4] == 0xFF or any(byte & 0x80 for byte in head[6:10]):
        # Raise with the message the editor shows; "Nothing was changed" tells the person the file is safe.
        raise ValueError('The tag of this file is damaged or of a kind the chapter editor cannot rewrite.')
    # Byte 3 is the major version (2, 3 or 4) and byte 5 holds the flag bits.
    version, flags = head[3], head[5]
    # Version 2.2 uses 3-letter frame ids and a different frame layout; it is refused rather than converted, because conversion could lose details.
    if version == 2:
        # Raise with a message saying the file was left alone.
        raise ValueError('This file has an old ID3v2.2 tag, which the chapter editor cannot rewrite without losing '
                         'details. Nothing was changed.')
    # Flag bits 0x80 (unsynchronisation) and 0x40 (extended header) are refused, as is 0x10 (footer) in version 2.4: rewriting them correctly is not supported.
    if flags & 0xC0 or (version == 4 and flags & 0x10):
        # Raise the refusal message.
        raise ValueError('The tag of this file uses unsynchronisation, an extended header or a footer, which the '
                         'chapter editor cannot rewrite safely. Nothing was changed.')
    # The tag size in the header counts everything after the 10-byte header, as a syncsafe number.
    size = _syncsafe(head[6:10])
    # `end` is the offset of the first byte after the whole tag (header 10 + size); it includes padding.
    end = 10 + size
    # The caller gave fewer bytes than the tag claims: the tag is cut short.
    if len(head) < end:
        # Raise the refusal message.
        raise ValueError('The tag of this file is cut short.')
    # `frames` collects (id, raw bytes) pairs; `at` is the read offset, starting just after the 10-byte tag header.
    frames, at = [], 10
    # Loop while a whole 10-byte frame header fits; a first byte of 0 means padding has begun (padding is zero bytes), so stop.
    while at + 10 <= end and head[at] != 0:
        # The first 4 bytes of a frame header are its id (for example TIT2, CHAP).
        identifier = head[at:at + 4]
        # A real id is four capital letters or digits; anything else means the tag is damaged.
        if not re.fullmatch(rb'[A-Z0-9]{4}', identifier):
            # Refuse the damaged frame.
            raise ValueError('A frame of this file\'s tag is damaged. Nothing was changed.')
        # Frame size: syncsafe in version 2.4, a plain big-endian number in 2.3 (int.from_bytes with 'big').
        length = _syncsafe(head[at + 4:at + 8]) if version == 4 else int.from_bytes(head[at + 4:at + 8], 'big')
        # A frame that claims to run past the end of the tag is damaged.
        if at + 10 + length > end:
            # Refuse it.
            raise ValueError('A frame of this file\'s tag runs past the end of the tag. Nothing was changed.')
        # Keep the id and the frame's full bytes (header included) so it can be copied back unchanged.
        frames.append((identifier.decode('ascii'), head[at:at + 10 + length]))
        # Move to the next frame: 10 header bytes plus the body.
        at += 10 + length
    # Return the version, the frame list and where the tag ends.
    return version, frames, end


# Version 2.4 to 2.3 conversion (D-127). Chapter pictures and long chapter names are only found by readers in a version 2.3 tag, so a 2.4 tag may have to be rewritten as 2.3.
# ---------------------------------------------------------------- version 2.4 to 2.3 (D-127)

# Frames that exist only in version 2.4: they have no 2.3 form, so a conversion leaves them out and lists them.
V24_ONLY = {'TDEN', 'TDRL', 'TDTG', 'TIPL', 'TMCL', 'TMOO', 'TPRO', 'TSOA', 'TSOP', 'TSOT', 'TSST', 'ASPI', 'EQU2', 'RVA2',
            'SEEK', 'SIGN'}
# Frames with an encoding byte that this module does not re-encode.
ENCODED_OTHER = {'SYLT', 'USER', 'OWNE', 'COMR'}   # frames with an encoding byte that this module does not re-encode


# The terminator that ends a text string: two zero bytes for the UTF-16 encodings (1 and 2), one zero byte for the others (0 Latin-1, 3 UTF-8). Input: ID3 encoding byte. Output: bytes.
def _terminator(encoding):
    # Encodings 1 and 2 are two bytes per character, so their terminator is two bytes.
    return b'\0\0' if encoding in (1, 2) else b'\0'


# Splits `data` at the first terminator of the given encoding. Output: (text, rest), or (data, b'') when there is none.
def _split_term(data, encoding):
    """(text, rest) up to the first terminator of the encoding, or (data, b'') when there is none."""
    # The terminator width in bytes (1 or 2).
    unit = len(_terminator(encoding))
    # Step through the data in whole characters (every `unit` bytes) so a 0 byte inside a UTF-16 character is not mistaken for a terminator.
    for at in range(0, len(data) - unit + 1, unit):
        # bytes(unit) is `unit` zero bytes; a match means the terminator was found here.
        if data[at:at + unit] == bytes(unit):
            # Return the text before it and everything after it.
            return data[:at], data[at + unit:]
    # No terminator: all of the data is text and nothing is left.
    return data, b''


# Decodes ID3 text bytes to a Python string by encoding byte: 0 Latin-1, 3 UTF-8, 1 and 2 UTF-16. Raises UnicodeDecodeError for bad bytes (callers catch it).
def _decode(data, encoding):
    # Encoding 0 is ISO-8859-1.
    if encoding == 0:
        # Latin-1 decode never fails: every byte is a character.
        return data.decode('latin-1')
    # Encoding 3 is UTF-8 (version 2.4 only).
    if encoding == 3:
        # Strict UTF-8 decode; invalid bytes raise UnicodeDecodeError.
        return data.decode('utf-8')
    # A UTF-16 byte-order mark FF FE means little-endian.
    if data[:2] == b'\xff\xfe':
        # Skip the 2-byte mark and decode little-endian.
        return data[2:].decode('utf-16-le')
    # FE FF means big-endian.
    if data[:2] == b'\xfe\xff':
        # Skip the mark and decode big-endian.
        return data[2:].decode('utf-16-be')
    # No mark: UTF-16BE (encoding 2 has none by definition; for encoding 1 this is a fallback).
    return data.decode('utf-16-be')


# Encodes text as UTF-16 little-endian with a byte-order mark and a two-byte terminator: the form used for version 2.3 text.
def _utf16(text):
    # FF FE is the little-endian mark; then the text; then the 2-byte terminator.
    return b'\xff\xfe' + text.encode('utf-16-le') + b'\0\0'


# Builds a version 2.3 frame: id, 4-byte big-endian size, two zero flag bytes, body. Output: the frame's full bytes.
def _make23(identifier, body):
    # struct.pack('>I') writes the body length as a big-endian unsigned 32-bit integer (version 2.3 sizes are not syncsafe).
    return identifier.encode('ascii') + struct.pack('>I', len(body)) + b'\0\0' + body


# Converts one version 2.4 frame to its exact version 2.3 equivalent. Input: frame id and full bytes. Output: a list of 2.3 frames, or None when no exact 2.3 form exists. Never raises for odd data: decoding errors give None so the frame is listed as lost instead.
def convert_frame_to_23(identifier, raw):
    """The version 2.3 frames (full bytes) that say exactly what a version 2.4 frame says, or None when there is no
    exact 2.3 form (a 2.4-only frame, a frame with flags, several text values, a date that does not split)."""
    # The body is everything after the 10-byte frame header.
    body = raw[10:]
    # Frames with flag bytes (compression, encryption and so on) cannot be converted exactly, and 2.4-only frames have no 2.3 form: report None.
    if raw[8:10] != b'\0\0' or identifier in V24_ONLY:
        # Return None: the caller lists this frame as left out.
        return None
    # Decoding or indexing may fail on damaged data; the except below turns that into None.
    try:
        # The date frames: 2.4 TDRC (recording time) and TDOR (original release) hold one ISO 8601 text; 2.3 splits it across several frames.
        if identifier in ('TDRC', 'TDOR'):
            # Decode the text after the encoding byte, up to the first terminator; an empty body gives an empty string.
            value = _decode(_split_term(body[1:], body[0])[0], body[0]) if body else ''
            # Accept YYYY, YYYY-MM-DD, or YYYY-MM-DDTHH:MM[:SS] only; anything else cannot be split exactly.
            found = re.fullmatch(r'(\d{4})(?:-(\d{2})-(\d{2})(?:T(\d{2}):(\d{2})(?::\d{2})?)?)?', value)
            # No match, or a TDOR with a month (2.3 TORY holds only a year): no exact 2.3 form.
            if not found or (identifier == 'TDOR' and found[2]):
                # Return None.
                return None
            # Split into parts; seconds have no place in version 2.3 and are reported by `partial_loss`.
            year, month, day, hour, minute = found.groups()   # seconds have no place in version 2.3 (`partial_loss`)
            # TDOR becomes TORY (original release year).
            if identifier == 'TDOR':
                # Encoding byte 0 (Latin-1) plus the year text.
                return [_make23('TORY', b'\x00' + year.encode())]
            # TDRC always gives the year frame TYER.
            made = [_make23('TYER', b'\x00' + year.encode())]
            # A month and day also give TDAT, written DDMM as version 2.3 requires.
            if month:
                # Day then month.
                made.append(_make23('TDAT', b'\x00' + (day + month).encode()))
            # An hour and minute also give TIME, written HHMM.
            if hour:
                # Hour then minute.
                made.append(_make23('TIME', b'\x00' + (hour + minute).encode()))
            # Return the 2.3 frames made.
            return made
        # Other text frames (T...) except TXXX (user text, which has a description).
        if identifier.startswith('T') and identifier != 'TXXX':
            # The first body byte is the encoding.
            encoding = body[0]
            # Encodings 0 and 1 are valid in 2.3 unchanged.
            if encoding == 0 or encoding == 1:
                # Copy the body into a 2.3 frame as it is.
                return [_make23(identifier, body)]
            # Encodings 2 and 3 (2.4 only) must be re-encoded: split into values, ignoring empty ones.
            parts = [part for part in _decode_all(body[1:], encoding) if part != '']
            # Several values (2.4 allows a list) cannot be held in one 2.3 text frame.
            if len(parts) > 1:
                # Return None.
                return None
            # One value: re-encode it as UTF-16 with a mark (encoding byte 1).
            return [_make23(identifier, b'\x01' + _utf16(parts[0] if parts else ''))]
        # Frames with a description and an encoding byte: user text, user link, comment, lyrics, picture, general object.
        if identifier in ('TXXX', 'WXXX', 'COMM', 'USLT', 'APIC', 'GEOB'):
            # The first body byte is the encoding.
            encoding = body[0]
            # Encodings 0 and 1 are valid in 2.3 unchanged.
            if encoding in (0, 1):
                # Copy as it is.
                return [_make23(identifier, body)]
            # Otherwise re-encode the parts that carry text.
            return _convert_encoded(identifier, body)
        # Frames this module does not re-encode, in encodings 2 and 3, cannot be converted.
        if identifier in ENCODED_OTHER and body and body[0] in (2, 3):
            # Return None.
            return None
        # Everything else (links, ids, counters) has the same layout in 2.3: only the header changes.
        return [_make23(identifier, body)]
    # Damaged text, a missing byte or a bad decode: no exact form.
    except (UnicodeDecodeError, IndexError, ValueError):
        # Return None.
        return None


# Names what a successful conversion still cannot keep. Today only one case: a TDRC date with seconds becomes year, day and time frames, which have no seconds. Output: a short phrase for the "left out" list, or None.
def partial_loss(identifier, raw):
    """A phrase for what a converted frame still cannot keep, or None: a version 2.4 date with seconds is held as year,
    day and time (TYER, TDAT, TIME), which have no seconds."""
    # Only TDRC without flag bytes can lose seconds.
    if identifier != 'TDRC' or raw[8:10] != b'\0\0':
        # Return None: nothing lost.
        return None
    # The frame body.
    body = raw[10:]
    # Decoding may fail on damaged data.
    try:
        # Decode the text as `convert_frame_to_23` does.
        value = _decode(_split_term(body[1:], body[0])[0], body[0]) if body else ''
    # Damaged text: report nothing here (the conversion itself will list the frame).
    except (UnicodeDecodeError, IndexError, ValueError):
        # Return None.
        return None
    # A full date and time with seconds loses the seconds.
    return 'TDRC (the seconds of the time)' if re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}', value) else None


# Splits `data` into all its strings (a frame may hold several values separated by terminators) and decodes each. Output: list of str.
def _decode_all(data, encoding):
    # Terminator width for this encoding.
    unit = len(_terminator(encoding))
    # `parts` holds decoded strings, `at` the scan position, `start` where the current string begins.
    parts, at, start = [], 0, 0
    # Scan whole characters while a terminator still fits.
    while at <= len(data) - unit:
        # Found a terminator at this position.
        if data[at:at + unit] == bytes(unit):
            # Decode the string that ended here.
            parts.append(_decode(data[start:at], encoding))
            # Skip the terminator.
            at += unit
            # The next string starts after it.
            start = at
        # Not a terminator.
        else:
            # Move on by one character.
            at += unit
    # Text after the last terminator (a value with no final terminator) is also a string.
    if start < len(data):
        # Decode it.
        parts.append(_decode(data[start:], encoding))
    # Return all the strings.
    return parts


# Re-encodes version 2.4-only encodings (UTF-8, UTF-16BE) as UTF-16 with a mark for frames that carry a description: TXXX, WXXX, COMM, USLT, APIC, GEOB. Returns a list with the one 2.3 frame, or None when several values or an unknown frame make it inexact.
def _convert_encoded(identifier, body):
    """UTF-8 and UTF-16BE (2.4 only) text re-encoded as UTF-16 with a byte-order mark, in frames with a description."""
    # The first body byte is the encoding; the rest is the frame data.
    encoding, data = body[0], body[1:]
    # User text: description, terminator, then value(s).
    if identifier == 'TXXX':
        # Split off the description.
        description, rest = _split_term(data, encoding)
        # Decode every value after it.
        values = [part for part in _decode_all(rest, encoding)]
        # More than one value cannot be held in 2.3.
        if len(values) > 1:
            # Return None.
            return None
        # Build: encoding 1, UTF-16 description, UTF-16 value; `[:-2]` drops the value's terminator, because a TXXX value is not terminated in the final position.
        return [_make23('TXXX', b'\x01' + _utf16(_decode(description, encoding)) + _utf16(values[0] if values else '')[:-2])]
    # User link: description then a Latin-1 URL.
    if identifier == 'WXXX':
        # Split off the description; the rest is the URL.
        description, url = _split_term(data, encoding)
        # Re-encode only the description; the URL is already plain text and is copied.
        return [_make23('WXXX', b'\x01' + _utf16(_decode(description, encoding)) + url)]
    # Comment and unsynchronised lyrics: 3 language bytes, description, text.
    if identifier in ('COMM', 'USLT'):
        # Take the 3-byte language code off the front.
        language, data = data[:3], data[3:]
        # Split the description from the text.
        description, text = _split_term(data, encoding)
        # Rebuild: encoding 1, language, UTF-16 description, UTF-16 text (without its terminator).
        return [_make23(identifier, b'\x01' + language + _utf16(_decode(description, encoding))
                        # A UTF-8 text may carry trailing zero bytes; strip them before decoding.
                        + _utf16(_decode(text.rstrip(b'\0') if encoding == 3 else text, encoding))[:-2])]
    # Attached picture: mime type (Latin-1), picture type byte, description, picture bytes.
    if identifier == 'APIC':
        # The mime type is always Latin-1 terminated by one zero byte.
        mime, data = _split_term(data, 0)
        # One byte for the picture type (3 = front cover, for example).
        picture_type, data = data[:1], data[1:]
        # Split the description from the picture data.
        description, picture = _split_term(data, encoding)
        # Rebuild with a UTF-16 description; the picture bytes are copied unchanged.
        return [_make23('APIC', b'\x01' + mime + b'\0' + picture_type + _utf16(_decode(description, encoding)) + picture)]
    # General encapsulated object: mime type, file name, description, data.
    if identifier == 'GEOB':
        # The mime type is Latin-1.
        mime, data = _split_term(data, 0)
        # The file name uses the frame's encoding.
        name, data = _split_term(data, encoding)
        # Split the description from the payload.
        description, payload = _split_term(data, encoding)
        # Rebuild with UTF-16 name and description; the payload is copied unchanged.
        return [_make23('GEOB', b'\x01' + mime + b'\0' + _utf16(_decode(name, encoding))
                        + _utf16(_decode(description, encoding)) + payload)]
    # Any other frame id: no conversion known.
    return None


# Converts a list of version 2.4 frames to 2.3. Input: [(id, raw)] without CHAP and CTOC. Output: ([2.3 frames], [ids left out]). Nothing is raised: frames that cannot convert are listed.
def convert_frames_to_23(frames):
    """([version 2.3 frames], [ids of the frames left out]) for [(id, raw)] of a version 2.4 tag (without CHAP, CTOC)."""
    # `made` collects converted frames and `lost` the ids of those that could not be.
    made, lost = [], []
    # Walk the frames in their original order so the tag keeps its order.
    for identifier, raw in frames:
        # Try the exact conversion.
        converted = convert_frame_to_23(identifier, raw)
        # None: this frame has no exact form.
        if converted is None:
            # Record its id so the person can be told before the save.
            lost.append(identifier)
        # Converted.
        else:
            # Add every frame made (some conversions give several frames).
            made.extend(converted)
    # Return both lists.
    return made, lost


# The body size of the largest sub-frame a chapter name would make in a 2.4 tag: 1 encoding byte + UTF-8 text + 1 terminator (written here as 2 + length of the text). Used by `needs_version_3`. Input: rows [(start, end, text)]. Output: int.
def sub_frame_sizes(rows):
    """The body size of the largest sub-frame a chapter name makes in a version 2.4 tag (name, one terminator)."""
    # `or [0]` gives max() a value when there are no rows. The 2 is the encoding byte plus the terminator.
    return max([2 + len(text.encode('utf-8')) for _, _, text in rows] or [0])


# Decides whether the tag must be written as version 2.3. Reason (measured 3 December 2026, plan section 11): FFmpeg 9.0.2 cannot read a sub-frame of 128 bytes or more in a 2.4 tag, so such a tag would show no chapters.
def needs_version_3(rows, pictures=None, extras=()):
    """True when the chapter frames cannot be written as version 2.4 so that readers find them: a picture is held, or
    a sub-frame (a name, a link) would be 128 bytes or longer, which FFmpeg 9.0.2 cannot read in a version 2.4 tag
    (measured 3 December 2026; plan section 11)."""
    # Chapter pictures only appear for readers in 2.3 tags.
    if any(pictures or []):
        # Return True.
        return True
    # A long name, or an old sub-frame (link, etc.) of 128 bytes or more, also forces 2.3. The header is 10 bytes, hence `- 10`.
    return sub_frame_sizes(rows) >= 128 or any(len(raw) - 10 >= 128 for raw in extras)


# Works out what saving would do to the tag: its version, whether a 2.4 tag is converted, and which frames would be left out. Shared by the check (which tells the person about losses) and the save itself, so both agree. Input: file path, chapter rows, optional pictures. Output: dict. Errors: ValueError from read_tag.
def tag_plan(source, rows, pictures=None):
    """{'version', 'convert' (True when a version 2.4 tag becomes 2.3), 'lost' [frame ids left out]} for saving these
    rows into the MP3 `source`; shared by the check (which lists the loss) and the save."""
    # Read the tag bytes at the start of the file.
    head = tag_head(source)
    # Parse them, or use "no tag" values when there is none.
    version, frames, _ = read_tag(head) if head else (None, [], 0)
    # `extras` collects sub-frames of existing chapters that would be kept (not the title or a picture).
    extras = []
    # Only when a tag exists.
    if version:
        # Look at every old frame.
        for identifier, raw in frames:
            # Chapter frames carry sub-frames.
            if identifier == 'CHAP':
                # Keep a note of each sub-frame other than TIT2 and APIC, since those are renewed.
                extras += [sub for name, sub in _chap_parts(raw, version)[3] if name not in ('TIT2', 'APIC')]
    # Does this save force version 2.3?
    want3 = needs_version_3(rows, pictures, extras)
    # No tag and 2.3 wanted, or already 2.3: write 2.3, nothing converted, nothing lost.
    if version == 3 or (version is None and want3):
        # Return that plan.
        return {'version': 3, 'convert': False, 'lost': []}
    # No tag and 2.3 not forced: a new tag is written as 2.4.
    if version is None:
        # Return that plan.
        return {'version': 4, 'convert': False, 'lost': []}
    # A 2.4 tag that must become 2.3: work out what is lost.
    if version == 4 and want3:
        # The other (non-chapter) frames; chapters are rebuilt, not converted here.
        others = [(i, r) for i, r in frames if i not in ('CHAP', 'CTOC')]
        # Only the list of lost ids is needed.
        _, lost = convert_frames_to_23(others)
        # Also list frames that convert but lose detail (the walrus `:=` assigns and tests in one expression).
        lost += [phrase for i, r in others if convert_frame_to_23(i, r) is not None and (phrase := partial_loss(i, r))]
        # Look at each old chapter's sub-frames too.
        for identifier, raw in frames:
            # Only chapter frames.
            if identifier == 'CHAP':
                # Each sub-frame of the chapter.
                for name, sub in _chap_parts(raw, version)[3]:
                    # A sub-frame other than the title or picture that cannot convert is lost.
                    if name not in ('TIT2', 'APIC') and convert_frame_to_23(name, sub) is None:
                        # Say where it was lost.
                        lost.append(f'{name} in a chapter')
        # Return the plan.
        return {'version': 3, 'convert': True, 'lost': lost}
    # A 2.4 tag that stays 2.4, or any other case: keep the version, convert nothing.
    return {'version': 4, 'convert': False, 'lost': []}


# Builds a frame for writing: id, size (syncsafe in 2.4, plain in 2.3), two zero flag bytes, body. Output: full frame bytes.
def _frame(identifier, body, version):
    # The size encoding depends on the tag version.
    size = _syncsafe_bytes(len(body)) if version == 4 else struct.pack('>I', len(body))
    # Header then body.
    return identifier.encode('ascii') + size + b'\0\0' + body


# Builds the body of a text frame: version 2.4 uses encoding 3 (UTF-8) and one zero terminator; 2.3 uses encoding 1 with a mark FF FE and a two-byte terminator (UTF-16). Output: bytes.
def _text_body(text, version):
    # Version 2.4.
    if version == 4:
        # Encoding byte 3, UTF-8 text, terminator.
        return b'\x03' + text.encode('utf-8') + b'\0'
    # Version 2.3: encoding 1, byte-order mark, UTF-16 text, terminator.
    return b'\x01\xff\xfe' + text.encode('utf-16-le') + b'\0\0'


# Splits the sub-frames that follow a chapter's fixed fields. Input: bytes and the tag version. Output: [(id, full frame bytes)]. Raises ValueError for a damaged chapter frame.
def _subframes(body, version):
    # `result` collects sub-frames; `at` is the read position.
    result, at = [], 0
    # Loop while a header fits and no padding (a 0 byte) starts.
    while at + 10 <= len(body) and body[at] != 0:
        # Size by version, as in `read_tag`.
        length = _syncsafe(body[at + 4:at + 8]) if version == 4 else int.from_bytes(body[at + 4:at + 8], 'big')
        # A sub-frame running past the end of the chapter is damaged.
        if at + 10 + length > len(body):
            # Refuse it.
            raise ValueError('A chapter frame of this file is damaged. Nothing was changed.')
        # Keep the 4-letter id (Latin-1 decode) and the whole sub-frame.
        result.append((body[at:at + 4].decode('latin-1'), body[at:at + 10 + length]))
        # Move to the next sub-frame.
        at += 10 + length
    # Return them all.
    return result


# Splits a CHAP frame into (element id bytes, start ms, end ms, sub-frames). A CHAP body is: element id, a zero byte, start time, end time, start offset, end offset (four 32-bit numbers), then sub-frames. Raises ValueError if damaged.
def _chap_parts(raw, version):
    # The frame body after the 10-byte header.
    body = raw[10:]
    # The element id ends at the first zero byte.
    end = body.find(b'\0')
    # Need the zero byte plus 16 bytes of numbers (end + 17).
    if end < 0 or len(body) < end + 17:
        # Refuse the damaged frame.
        raise ValueError('A chapter frame of this file is damaged. Nothing was changed.')
    # Unpack the start and end times: '>II' is two big-endian unsigned 32-bit integers, in milliseconds.
    start_ms, end_ms = struct.unpack('>II', body[end + 1:end + 9])
    # Return the id, the times and the parsed sub-frames (after the 16 bytes of numbers).
    return body[:end], start_ms, end_ms, _subframes(body[end + 17:], version)


# Builds the key used to track a chapter through the editor: the element id plus 12 hex digits of a SHA-256 of the whole frame. So a chapter copied from another file with the same id cannot pick up this file's picture. Output: text.
def chap_key(element, raw):
    """What a chapter carries through the editor to name its CHAP frame: the element id and a short digest of the frame, so a
    chapter copied from another file that happens to use the same id never picks up this file's picture."""
    # hexdigest is 64 characters; the first 12 are enough to tell frames apart.
    return f'{element}#{hashlib.sha256(raw).hexdigest()[:12]}'


# Lists the chapters of a tag with their sub-frame ids (src/engine/chapter_files.py uses it to see which sub-frames a chapter holds). Output: [(key, start ms, end ms, [sub-frame ids except TIT2])], or [] for no tag or one that cannot be read (the file's own reader then decides).
def chap_details(head):
    """[(chap_key, start ms, end ms, [ids of the sub-frames other than the title])] of the CHAP frames of the tag at the
    start of `head`, in file order. [] for no tag or one that cannot be read (the file's own reader then decides)."""
    # Errors are turned into "no chapters" at the end.
    try:
        # Parse the tag.
        version, frames, _ = read_tag(head)
        # Collect results.
        result = []
        # Walk the frames.
        for identifier, raw in frames:
            # Only chapters.
            if identifier == 'CHAP':
                # Split the chapter.
                element, start, end, subs = _chap_parts(raw, version)
                # Add its key, times and the ids of its other sub-frames.
                result.append((chap_key(element.decode('latin-1'), raw), start, end, [name for name, _ in subs if name != 'TIT2']))
        # Return the list.
        return result
    # A damaged tag or a struct unpacking error: answer with no chapters.
    except (ValueError, struct.error):
        # Return the empty list.
        return []


# Decodes the first string of a text frame body. Input: body with the encoding byte first. Output: the string, or '' if the body is empty or cannot be decoded. Never raises.
def _decode_text(body):
    """The first string of an ID3 text frame body (encoding byte first), or '' when it cannot be decoded."""
    # Empty body: no text.
    if not body:
        # Return ''.
        return ''
    # Encoding byte and the data after it.
    encoding, data = body[0], body[1:]
    # A bad decode is caught below.
    try:
        # Latin-1: take the data up to the first zero byte.
        if encoding == 0:
            # Decode it.
            return data.split(b'\0')[0].decode('latin-1')
        # UTF-8 likewise.
        if encoding == 3:
            # Decode it.
            return data.split(b'\0')[0].decode('utf-8')
        # UTF-16 forms (1 with mark, 2 without).
        if encoding in (1, 2):
            # Little-endian mark.
            if data[:2] == b'\xff\xfe':
                # Use that codec and drop the mark.
                codec, data = 'utf-16-le', data[2:]
            # Big-endian mark.
            elif data[:2] == b'\xfe\xff':
                # Use that codec and drop the mark.
                codec, data = 'utf-16-be', data[2:]
            # No mark.
            else:
                # Assume big-endian, the definition of encoding 2.
                codec = 'utf-16-be'
            # Cut the text at the first two-byte terminator.
            for at in range(0, len(data) - 1, 2):
                # Found it.
                if data[at:at + 2] == b'\0\0':
                    # Keep only the text before it.
                    data = data[:at]
                    # Stop looking.
                    break
            # Decode what is left.
            return data.decode(codec)
    # Undecodable bytes give an empty title rather than an error.
    except UnicodeDecodeError:
        # Return ''.
        return ''
    # Unknown encoding byte: no text.
    return ''


# Checks that a picture can be held by the editor as a chapter picture: it must be a readable JPEG. Input: bytes or None. Output: bool. An APIC the editor cannot read stays in the tag untouched.
def _readable_picture(data):
    """True for JPEG bytes the editor holds as the chapter's picture; an APIC the editor could not read stays as it was."""
    # No picture at all.
    if data is None:
        # Not readable.
        return False
    # Imported here, not at the top, to avoid a circular import and to keep this module loadable alone.
    import chapter_pictures
    # jpeg_info reads the JPEG header and raises ValueError if it is not a JPEG.
    try:
        # Ask it.
        chapter_pictures.jpeg_info(data)
        # It is a JPEG.
        return True
    # Not a readable JPEG.
    except ValueError:
        # Report that.
        return False


# Finds the JPEG inside an APIC (attached picture) sub-frame. Input: the sub-frame with its 10-byte header. Output: the JPEG bytes, or None for no JPEG (a PNG, for example).
def apic_picture(raw):
    """The picture bytes of an APIC sub-frame (with its 10-byte header) when it holds a JPEG, else None."""
    # Frame body: encoding byte, mime type, zero, picture type, description, terminator, picture data.
    body = raw[10:]
    # Too short to hold even the fixed parts.
    if len(body) < 4:
        # Return None.
        return None
    # The mime type ends at the first zero byte after the encoding byte.
    mime_end = body.find(b'\0', 1)
    # No terminator: damaged.
    if mime_end < 0:
        # Return None.
        return None
    # Only JPEG mime types are held as chapter pictures.
    if body[1:mime_end].lower() not in (b'image/jpeg', b'image/jpg', b'jpeg', b'jpg'):
        # Other kinds (such as PNG) are left alone.
        return None
    # The picture type byte follows the mime type; then the description, ended by a terminator.
    at = mime_end + 2   # the picture type byte follows the mime type; then the description, ended by a terminator
    # A UTF-16 description has a two-byte terminator, others one byte.
    unit = 2 if body[0] in (1, 2) else 1
    # Scan to the description's terminator.
    while at < len(body) and body[at:at + unit] != bytes(unit):
        # Next character.
        at += unit
    # The picture data follows the terminator.
    data = body[at + unit:]
    # A real JPEG starts with FF D8 FF; otherwise it is not a picture we can use.
    return data if data[:3] == b'\xff\xd8\xff' else None


# Reads every chapter from a tag, in file order, in this module rather than through FFmpeg. Output: list of dicts with keys 'key', 'start', 'end' (ms), 'title', 'picture' (bytes or None) and 'parts' (ids of the other sub-frames). Raises ValueError for a tag this module will not read. See the docstring for why FFmpeg is not used.
def read_chapters(head):
    """[{'key', 'start' ms, 'end' ms, 'title', 'picture' bytes or None, 'parts' [ids of the other sub-frames]}] of the
    CHAP frames of the tag at the start of `head`, in file order, read here and not by FFmpeg (which reads none of a
    version 2.4 tag once a sub-frame is 128 bytes or longer). ValueError for a tag this module will not read."""
    # Parse the tag.
    version, frames, _ = read_tag(head)
    # Collect the chapters.
    result = []
    # Look at each frame.
    for identifier, raw in frames:
        # Skip frames that are not chapters.
        if identifier != 'CHAP':
            # Next frame.
            continue
        # Split the chapter into its parts.
        element, start, end, subs = _chap_parts(raw, version)
        # Start with no title, no picture and no other parts.
        title, picture, parts = '', None, []
        # Look at each sub-frame.
        for name, sub in subs:
            # The first title wins.
            if name == 'TIT2' and not title:
                # Decode it.
                title = _decode_text(sub[10:])
            # The first readable JPEG picture wins (the walrus operator assigns and tests it in one go).
            elif name == 'APIC' and picture is None and (found := apic_picture(sub)) is not None:
                # Keep it.
                picture = found
            # Any other sub-frame (link, second picture and so on) is only recorded by id so it can be kept on save.
            else:
                # Record the id.
                parts.append(name)
        # Add the chapter with its tracking key.
        result.append({'key': chap_key(element.decode('latin-1'), raw), 'start': start, 'end': end, 'title': title,
                       # The fields shown to the editor.
                       'picture': picture, 'parts': parts})
    # Return the list.
    return result


# A larger ID3 tag is refused up front rather than read whole into memory (256 MB).
MAX_TAG_BYTES = 256_000_000   # a larger ID3 tag is refused up front rather than read whole into memory


# Reads the tag bytes from the start of a file. Input: path. Output: header plus tag bytes, or b'' when the file has no tag or its size is not syncsafe. Raises ValueError when the tag is larger than MAX_TAG_BYTES.
def tag_head(path):
    """The bytes of the ID3v2 tag at the start of a file (b'' when it has none or its size is not plain)."""
    # The with-statement closes the file even if an error is raised.
    with open(path, 'rb') as file:
        # The 10-byte header.
        head = file.read(10)
        # Not a tag, a short file, or a size byte with its top bit set: report no tag.
        if head[:3] != b'ID3' or len(head) < 10 or any(byte & 0x80 for byte in head[6:10]):
            # Return b''.
            return b''
        # The tag size, as a syncsafe number.
        size = _syncsafe(head[6:10])
        # Too large to handle in memory.
        if size > MAX_TAG_BYTES:
            # Refuse with a message that says what was found and that nothing was changed.
            raise ValueError(f'The ID3 tag of this file is {size / 1e6:.0f} MB, larger than the {MAX_TAG_BYTES // 1_000_000} MB '
                             'the editor reads, so chapters in this file are not read or changed. Nothing was changed.')
        # Go back to the start of the file.
        file.seek(0)
        # Read the header and the tag together.
        return file.read(10 + size)


# Builds the CHAP frames (and the table of contents frame) for the new chapter list. Input: rows [(start ns, end ns, name)]; the old frames; the tag version to write; an optional `say` function for notes; `elements` (the tracking key of the old frame each row came from); `pictures` (JPEG bytes or None per row); `source_version`. Output: (chapter frames, [table of contents frame]). Errors: ValueError for several tables of contents or a time too big for an ID3 frame.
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
    # `say` does nothing unless the caller gave a function.
    say = say or (lambda text: None)
    # If the old frames' version is not given they are in the version being written.
    source_version = source_version or version
    # One picture slot per row, or none at all.
    pictures = list(pictures) if pictures is not None else [None] * len(rows)
    # One tracking key slot per row, or none at all.
    elements = list(elements) if elements is not None else [None] * len(rows)
    # The old chapter frames.
    old = [(identifier, raw) for identifier, raw in old_frames if identifier == 'CHAP']
    # The old table of contents frames (CTOC).
    tables = [raw for identifier, raw in old_frames if identifier == 'CTOC']
    # Nested chapters would need more than one table of contents.
    if len(tables) > 1:
        # Refuse rather than lose the nesting.
        raise ValueError('This file has several tables of contents (nested chapters), which the chapter editor cannot '
                         'rewrite without losing them. Nothing was changed.')
    # Parse each old chapter: (raw frame, element id, start ms, end ms, sub-frames).
    parsed = [(raw, *_chap_parts(raw, source_version)) for _, raw in old]
    # `taken` marks old chapters already used; `used_ids` the element ids in use; `made` the new frames; `ids` the order written.
    taken, used_ids, made, ids = set(), {p[1].decode('latin-1') for p in parsed}, [], []
    # `claimed` maps a new row number to the old chapter it keeps.
    claimed = {}
    # True when at least one row has a tracking key.
    tracked = any(elements)
    # For each row with a key, find its old chapter.
    for number, wanted in enumerate(elements):
        # A row with no key stays unmatched here.
        if wanted:
            # The first old chapter whose key matches and which no other row has claimed.
            hit = next((i for i, p in enumerate(parsed)
                        # Compute the key of each old chapter the same way `chap_key` does.
                        if i not in claimed.values() and chap_key(p[1].decode('latin-1'), p[0]) == wanted), None)
            # Found one.
            if hit is not None:
                # Remember the pairing.
                claimed[number] = hit
    # Now build one frame per row.
    for number, (start, end, text) in enumerate(rows):
        # An ID3 CHAP frame holds whole milliseconds: nearest, halves later (chapters.units, D-235).
        # Convert nanoseconds to whole milliseconds with the shared rounding.
        start_ms, end_ms = chapters.units(start, 1000), chapters.units(end, 1000)
        # A 32-bit field cannot hold more than 0xFFFFFFFE (0xFFFFFFFF means "no offset").
        if max(start_ms, end_ms) > 0xFFFFFFFE:
            # Refuse: about 49 days is the limit.
            raise ValueError('A chapter time is longer than an MP3 chapter frame can hold (about 49 days).')
        # A row claimed by key keeps that old chapter.
        if number in claimed:
            # Use it.
            match = claimed[number]
        # Ids are tracked but this row has none, or none matched: it is a new or copied chapter.
        elif tracked:
            # No old chapter.
            match = None   # the caller tracks ids and this row has none, or one no old chapter has: a new or copied chapter
        # Callers that do not track ids: fall back to an old chapter that starts at the same millisecond.
        else:
            # Pick the first unused one whose start matches.
            match = next((i for i, p in enumerate(parsed)
                          if i not in taken and i not in claimed.values() and p[2] == start_ms), None)
        # `extra` collects the old sub-frames to keep; `element` the chapter's element id.
        extra, element = [], None
        # There is an old chapter to carry over.
        if match is not None:
            # Mark it used so no other row takes it.
            taken.add(match)
            # Keep its element id.
            element = parsed[match][1].decode('latin-1')
            # Look at its sub-frames.
            for name, raw in parsed[match][4]:
                # The title is renewed and a readable JPEG picture is replaced by the document's picture.
                if name == 'TIT2' or (name == 'APIC' and _readable_picture(apic_picture(raw))):
                    # Skip it.
                    continue   # the title is renewed; a JPEG picture is the document's `picture`
                # Same tag version: copy the sub-frame as it is.
                if source_version == version:
                    # Keep it.
                    extra.append(raw)
                # Different version.
                else:
                    # Convert to 2.3 when writing 2.3; going the other way is not supported, so it is dropped.
                    converted = convert_frame_to_23(name, raw) if version == 3 else None
                    # Keep the converted frames, if any.
                    extra.extend(converted or [])
        # Two old chapters can share one id (#264): the second keeps its content but gets a fresh id, so the table of contents lists each id once, and the Run Log says so.
        if element is not None and element in ids:
            # Tell the person which id was repeated and what happened.
            say(f'Two chapters had the same id "{element}"; the later one was given a new id so the table of contents lists each id once.')
            # Fall through to the fresh-id branch.
            element = None
        # A new chapter needs a fresh element id.
        if element is None:
            # Start from the row number.
            counter = number
            # Skip ids already in use.
            while f'chp{counter}' in used_ids:
                # Try the next number.
                counter += 1
            # Use "chp<number>".
            element = f'chp{counter}'
            # Remember it.
            used_ids.add(element)
        # This row's picture, if any.
        picture = pictures[number] if number < len(pictures) else None
        # A PNG has an eight-byte signature; anything else is written as JPEG.
        mime = b'image/png' if picture and picture[:8] == b'\x89PNG\r\n\x1a\n' else b'image/jpeg'
        # An APIC frame: encoding 0, mime type, zero, picture type 0 (other), empty description (one zero), then the picture.
        picture_frame = (_frame('APIC', b'\x00' + mime + b'\x00\x00\x00' + picture, version),) if picture else ()
        # The body: element id, zero, start, end, and two "no offset" markers (0xFFFFFFFF), as struct '>IIII'.
        body = (element.encode('latin-1') + b'\0' + struct.pack('>IIII', start_ms, end_ms, 0xFFFFFFFF, 0xFFFFFFFF)
                # Then the title frame, the picture frame (if any) and the kept sub-frames.
                + _frame('TIT2', _text_body(text, version), version) + b''.join(picture_frame) + b''.join(extra))
        # Wrap the body into a CHAP frame.
        made.append(_frame('CHAP', body, version))
        # Remember the id for the table of contents.
        ids.append(element)
    # The table of contents frame(s) to return.
    table = []
    # At most 255 entries, because the entry count is one byte.
    if ids and len(ids) <= 255:
        # `subframes` are old table-of-contents sub-frames to keep; the default name is 'toc'.
        subframes, name = [], 'toc'
        # There was an old table: reuse its name and sub-frames.
        if tables:
            # Its body.
            body = tables[0][10:]
            # The name ends at the first zero byte.
            end = body.find(b'\0')
            # Keep the old name, or 'toc' if it was empty.
            name = body[:end].decode('latin-1') or 'toc'
            # The entry count is the byte after the flags byte.
            count = body[end + 2] if len(body) > end + 2 else 0
            # The entries start after the count.
            at = end + 3
            # Skip over each old entry (zero-terminated ids).
            for _ in range(count):
                # Move past its zero.
                at = body.find(b'\0', at) + 1
            # What follows the entries are sub-frames (such as a title).
            subframes = [raw for _, raw in _subframes(body[at:], source_version)]
            # Different tag version: convert them.
            if source_version != version:
                # Convert each to 2.3 or drop it.
                subframes = [new for name, raw in _subframes(body[at:], source_version) for new in (convert_frame_to_23(name, raw) or [])]
        # The body: name, zero, flags byte 3 (top-level, ordered), entry count, the ids, then the kept sub-frames.
        body = (name.encode('latin-1') + b'\0' + bytes([3, len(ids)]) + b''.join(i.encode('latin-1') + b'\0' for i in ids)
                + b''.join(subframes))
        # Wrap it into a CTOC frame.
        table = [_frame('CTOC', body, version)]
    # More than 255 chapters.
    elif ids:
        # Say so; the chapters themselves are all kept.
        say('More than 255 chapters: the table of contents frame was left out; the chapter frames hold them all.')
    # Return the chapter frames and the table.
    return made, table


# Writes an MP3 with new chapters. Input: source path, target path (must not exist: opened 'xb'), rows, `say`, element keys, pictures, and the `agreed_loss` list the person was shown. Output: the version written. Errors: ValueError for an unsafe tag or a loss the person was not told about.
def write_mp3(source, target, rows, say=None, elements=None, pictures=None, agreed_loss=None):
    """Copy `source` to `target` with its chapter frames replaced and every other frame and every byte after the tag
    exactly as it was. Chapter pictures go in as APIC sub-frames. A tag with pictures, or with a name or link too long
    for version 2.4 readers, is written as version 2.3 (D-127); a version 2.4 tag is converted with every frame that
    has an exact 2.3 form, and the others are left out (`tag_plan` lists them before the save). `agreed_loss` is the list
    the person was shown and agreed to (None: not checked): a save that would leave out anything not in it refuses.
    Returns the version."""
    # Decide the version and loss first.
    plan = tag_plan(source, rows, pictures)
    # When frames would be dropped and a list was agreed, check it.
    if agreed_loss is not None and plan['convert']:
        # Counter compares lists as multisets.
        from collections import Counter
        # Anything lost beyond what was agreed.
        more = Counter(plan['lost']) - Counter(agreed_loss)
        # Refuse before writing anything.
        if more:
            # List the unexpected frames in the message.
            raise ValueError('Saving would leave out tag frames you were not told about (' + ', '.join(sorted(more))
                             + '). Check the chapters again before saving. Nothing was changed.')
    # Open the original read-only; the with-statement closes it.
    with open(source, 'rb') as file:
        # The first 10 bytes.
        head = file.read(10)
        # Total tag length (size plus the 10-byte header) when a valid ID3 header is present, else 0.
        size = _syncsafe(head[6:10]) + 10 if head[:3] == b'ID3' and len(head) == 10 and not any(
            byte & 0x80 for byte in head[6:10]) else 0
        # Back to the start.
        file.seek(0)
        # Parse the tag.
        old_version, frames, end = read_tag(file.read(size))
        # The version to write.
        version = plan['version']
        # The other frames, which are kept.
        others = [(identifier, raw) for identifier, raw in frames if identifier not in ('CHAP', 'CTOC')]
        # Converting a 2.4 tag to 2.3.
        if plan['convert']:
            # Convert them.
            keep, _ = convert_frames_to_23(others)
            # Tell the person why (only when a `say` function was given: `say and say(...)` calls it only if not None).
            say and say('The tag is written as version 2.3, because readers find chapter pictures and long chapter names '
                        'only in version 2.3.' + (f' {len(plan["lost"])} frame(s) have no 2.3 form and are left out.'
                                                  if plan['lost'] else ''))
        else:
            # Same version: keep the raw bytes.
            keep = [raw for _, raw in others]
        # Build the chapter and table frames.
        chapter_list, table = chapter_frames(rows, frames, version, say, elements, pictures, old_version or version)
        # Join the kept frames, the table and the chapters into the tag body.
        body = b''.join(keep + table + chapter_list)
        # 128 bytes of padding leave room for later edits without rewriting the file.
        padding = 128
        # The size recorded in the header counts body and padding.
        total = len(body) + padding
        # Header: "ID3", version, revision 0, flags 0, syncsafe size; then the body and zero padding.
        tag = b'ID3' + bytes([version, 0, 0]) + _syncsafe_bytes(total) + body + b'\0' * padding
        # Go to where the old tag ended.
        file.seek(end)
        # Create the target; 'xb' fails if it already exists so an existing file is never overwritten.
        with open(target, 'xb') as out:
            # Write the new tag.
            out.write(tag)
            # Copy the sound after the tag in 1 MiB blocks (the walrus operator reads and tests in one expression; an empty read ends the loop).
            while block := file.read(COPY_BLOCK):
                # Write each block.
                out.write(block)
    # Return the version.
    return version


# Records what must be the same before and after a save: the tag version, every non-chapter frame, and a digest of everything after the tag. Used with `same_apart_from_chapters`. Output: dict.
def mp3_inventory(path):
    """What must be the same before and after a chapter save: the tag version, every frame except the chapter ones
    (their full bytes), and a digest of everything after the tag (sound, ID3v1 and trailing data)."""
    # Open read-only.
    with open(path, 'rb') as file:
        # Header bytes.
        head = file.read(10)
        # Tag length with its header, or 0 for no tag.
        size = _syncsafe(head[6:10]) + 10 if head[:3] == b'ID3' and len(head) == 10 else 0
        # Back to the start.
        file.seek(0)
        # Parse the tag.
        version, frames, end = read_tag(file.read(size))
        # SHA-256 of the sound data.
        digest = hashlib.sha256()
        # Read the rest in blocks.
        while block := file.read(COPY_BLOCK):
            # Add each block to the digest.
            digest.update(block)
    # Return the version, the kept frames (their full bytes) and the digest.
    return {'version': version, 'frames': [raw for identifier, raw in frames if identifier not in ('CHAP', 'CTOC')],
            'rest': digest.hexdigest()}


# Decides whether two inventories differ only in what a chapter save may change. Output: True or False.
def same_apart_from_chapters(before, after):
    """True when two `mp3_inventory` results differ only in what a chapter save may change: the chapter frames (not
    counted at all), for a file that had no ID3v2 tag the new tag the chapters live in (no other frame), and for a
    version 2.4 tag written as 2.3 (D-127) the frames converted by value: every frame with an exact 2.3 form must be
    in the new tag as that form, and nothing else may be there. The sound digest must match exactly."""
    # Identical: fine.
    if before == after:
        # Return True.
        return True
    # A file with no tag gets a new tag: allowed if the tag has no other frame and the sound is the same.
    if before['version'] is None and after['version'] in (3, 4):
        # Compare.
        return before['frames'] == after['frames'] == [] and before['rest'] == after['rest']
    # A 2.4 tag written as 2.3 (D-127).
    if before['version'] == 4 and after['version'] == 3:
        # Recompute each frame's id from its first four bytes.
        frames = [(raw[:4].decode('latin-1'), raw) for raw in before['frames']]
        # Convert the old frames by value.
        converted, _ = convert_frames_to_23(frames)
        # The converted frames must equal exactly what is in the new tag, and the sound must match.
        return converted == after['frames'] and before['rest'] == after['rest']
    # Anything else is a difference that is not allowed.
    return False


# FLAC: a file starts with the letters fLaC, then metadata blocks (a 4-byte header: last-block flag + type, 3-byte length; then data), then audio frames. See RFC 9639.
# ---------------------------------------------------------------- FLAC

# Reads a FLAC file's metadata blocks. Input: path. Output: (prefix bytes, [(type, data)], offset where the audio begins). Raises ValueError for a file that is not FLAC or is cut short.
def flac_blocks(path):
    """(prefix, blocks, audio offset): blocks are [(type, data)] in order. The prefix is anything before 'fLaC'
    (an ID3 tag some files carry), kept as it is."""
    # Open read-only.
    with open(path, 'rb') as file:
        # The first ten bytes in case of an ID3 tag before fLaC (some files have one).
        head = file.read(10)
        # The prefix is kept as it is.
        prefix = b''
        # A leading ID3 tag.
        if head[:3] == b'ID3' and len(head) == 10:
            # Read it whole: header plus syncsafe size.
            prefix = head + file.read(_syncsafe(head[6:10]))
        # No tag.
        else:
            # Go back to the start.
            file.seek(0)
        # The next four bytes must be the FLAC marker.
        if file.read(4) != b'fLaC':
            # Refuse a file that is not FLAC.
            raise ValueError('This file is not FLAC.')
        # Collect the blocks.
        blocks = []
        # Loop until the block marked last.
        while True:
            # A block header: one byte (last flag + type), three bytes of length.
            header = file.read(4)
            # Too short: cut off.
            if len(header) < 4:
                # Refuse.
                raise ValueError('The metadata of this FLAC file is cut short.')
            # The length is a 3-byte big-endian number.
            size = int.from_bytes(header[1:4], 'big')
            # The block data.
            data = file.read(size)
            # Shorter than announced.
            if len(data) < size:
                # Refuse.
                raise ValueError('The metadata of this FLAC file is cut short.')
            # The type is the low 7 bits; the top bit is the "last block" flag.
            blocks.append((header[0] & 0x7F, data))
            # The last-block flag is set: the audio follows.
            if header[0] & 0x80:
                # Return where it begins.
                return prefix, blocks, file.tell()


# Builds a Vorbis comment block (type 4): vendor string, count, then entries 'NAME=value', all with little-endian 32-bit lengths. Keeps old comments except chapter ones, then adds the new chapter comments. Input: old block or None; rows. Output: bytes.
def _comment_block(old, rows):
    """A Vorbis comment block holding the old comments but the chapter ones, then the new chapter comments."""
    # The vendor string (the program that wrote the tags), kept from the old block.
    vendor = b''
    # The list of comment entries.
    entries = []
    # There is an old block to read.
    if old is not None:
        # Vendor length, little-endian ('<I').
        (length,) = struct.unpack_from('<I', old)
        # The vendor bytes.
        vendor = old[4:4 + length]
        # The number of comments.
        (count,) = struct.unpack_from('<I', old, 4 + length)
        # Where the first entry starts.
        at = 8 + length
        # Read each entry.
        for _ in range(count):
            # Entry length.
            (size,) = struct.unpack_from('<I', old, at)
            # Entry bytes.
            entries.append(old[at + 4:at + 4 + size])
            # Next entry.
            at += 4 + size
    # Drop old CHAPTERnnn and CHAPTERnnnNAME entries (case-insensitive).
    entries = [entry for entry in entries if not re.match(rb'(?i)CHAPTER\d+(NAME)?=', entry)]
    # Number the new chapters from 1.
    for number, (start, _, text) in enumerate(rows, 1):
        # The comment holds thousandths of a second: the shared rounding (D-235), then three places, nothing cut.
        # CHAPTER001=<time text with three decimal places>: the Vorbis-comment chapter convention, one NAME entry per chapter.
        entries.append(f'CHAPTER{number:03d}={chapters.format_time(chapters.saved_time(start, "flac"), 3)}'.encode())
        # And its name, in UTF-8.
        entries.append(f'CHAPTER{number:03d}NAME={text}'.encode('utf-8'))
    # Vendor, count, then each entry with its length.
    return struct.pack('<I', len(vendor)) + vendor + struct.pack('<I', len(entries)) + b''.join(
        struct.pack('<I', len(entry)) + entry for entry in entries)


# Writes a FLAC file with new chapter comments. Input: source, target (must not exist), rows. Output: none. Errors: ValueError for a non-FLAC file or an oversized block.
def write_flac(source, target, rows):
    """Copy `source` to `target` with its chapter comments replaced. Every other metadata block (stream info, seek
    table, cue sheet, pictures, padding, applications) and every sound byte is copied exactly."""
    # Read the blocks.
    prefix, blocks, audio = flac_blocks(source)
    # `made` is the new block list; `replaced` says whether the comment block was found.
    made, replaced = [], False
    # Walk the blocks in order.
    for kind, data in blocks:
        # The first comment block.
        if kind == 4 and not replaced:
            # Replace it.
            made.append((4, _comment_block(data, rows)))
            # Remember it.
            replaced = True
        # A second comment block is not valid FLAC.
        elif kind == 4:
            # Keep it as it was.
            made.append((kind, data))   # a second comment block is not valid FLAC; kept as it was
        # Any other block type.
        else:
            # Copy it unchanged.
            made.append((kind, data))
    # No comment block existed.
    if not replaced:
        # Add one straight after STREAMINFO (the first block).
        made.insert(1, (4, _comment_block(None, rows)))
    # Check every block fits.
    for _, data in made:
        # A block length is a 24-bit number, so 16 MiB is the limit.
        if len(data) >= 1 << 24:
            # Refuse.
            raise ValueError('The tag of this FLAC file would be too large for its metadata block.')
    # Open both files; the target is created fresh ('xb').
    with open(source, 'rb') as file, open(target, 'xb') as out:
        # The marker, with any leading ID3 tag kept.
        out.write(prefix + b'fLaC')
        # Write every block.
        for index, (kind, data) in enumerate(made):
            # Only the last block carries the last flag (0x80).
            last = 0x80 if index == len(made) - 1 else 0
            # Header byte, 3-byte length, then data.
            out.write(bytes([kind | last]) + len(data).to_bytes(3, 'big') + data)
        # Go to the audio.
        file.seek(audio)
        # Copy it in blocks.
        while block := file.read(COPY_BLOCK):
            # Write each block.
            out.write(block)


# Records what must be the same before and after a FLAC save: all blocks except comments and STREAMINFO (whole), the non-chapter comments, the vendor and a digest of the sound. Output: dict.
def flac_inventory(path):
    """Every block except the comments, whole, and the comments that are not chapters, and a digest of the sound."""
    # Read the blocks.
    prefix, blocks, audio = flac_blocks(path)
    # SHA-256 of the sound.
    digest = hashlib.sha256()
    # Open.
    with open(path, 'rb') as file:
        # Go to the audio.
        file.seek(audio)
        # Read in blocks.
        while block := file.read(COPY_BLOCK):
            # Add to the digest.
            digest.update(block)
    # Non-chapter comments.
    comments = []
    # Walk the blocks.
    for kind, data in blocks:
        # Comment blocks.
        if kind == 4:
            # Vendor length.
            (length,) = struct.unpack_from('<I', data)
            # Number of comments.
            (count,) = struct.unpack_from('<I', data, 4 + length)
            # Where entries start.
            at = 8 + length
            # Record the vendor.
            comments.append(('vendor', data[4:4 + length]))
            # Each entry.
            for _ in range(count):
                # Entry length.
                (size,) = struct.unpack_from('<I', data, at)
                # The entry.
                entry = data[at + 4:at + 4 + size]
                # Next.
                at += 4 + size
                # Skip chapter comments.
                if not re.match(rb'(?i)CHAPTER\d+(NAME)?=', entry):
                    # Keep the others.
                    comments.append(('comment', entry))
    # Everything except comments (4) and STREAMINFO (1) as whole blocks; STREAMINFO is listed apart.
    return {'prefix': prefix, 'blocks': [(k, d) for k, d in blocks if k not in (4, 1)],
            'streaminfo': [d for k, d in blocks if k == 0], 'comments': comments, 'rest': digest.hexdigest()}


# Music tags in MP3 and FLAC (#391, D-246)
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


# Reads the pixel size of a cover from the header only. Input: JPEG or PNG bytes. Output: (width, height). Raises ValueError for anything else.
def _picture_size(data):
    """(width, height) read from the header of a JPEG or PNG, or ValueError."""
    # PNG signature and a long enough header: width and height are two big-endian 32-bit numbers at offsets 16 to 24.
    if data[:8] == b'\x89PNG\r\n\x1a\n' and len(data) >= 24:
        # Return them.
        return struct.unpack('>II', data[16:24])
    # JPEG starts with FF D8.
    if data[:2] == b'\xff\xd8':
        # Scan from after the start marker.
        at = 2
        # A start-of-frame segment needs at least 9 bytes.
        while at + 9 < len(data):
            # Not a marker byte: skip it.
            if data[at] != 0xFF:
                # Next byte.
                at += 1
                # Next byte.
                continue
            # The marker type.
            marker = data[at + 1]
            # Markers without a length (start, TEM, restarts) or fill bytes: skip.
            if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7 or marker == 0xFF:
                # Fill byte FF: advance by one; others by two.
                at += 1 if marker == 0xFF else 2
                # Next.
                continue
            # Segment length.
            length = struct.unpack('>H', data[at + 2:at + 4])[0]
            # Start-of-frame markers C0 to CF except C4, C8, CC hold the size.
            if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                # Height first, then width (2 bytes each).
                height, width = struct.unpack('>HH', data[at + 5:at + 9])
                # Return them.
                return width, height
            # Skip this segment.
            at += 2 + length
    # Not a readable picture.
    raise ValueError('The cover picture is not a JPEG or PNG that can be read.')


# The description of a TXXX frame, or None.
def _txxx_description(raw):
    """The description of a TXXX frame (full bytes), or None when it cannot be read."""
    # Frame body.
    body = raw[10:]
    # No body.
    if not body:
        # Return None.
        return None
    # A bad decode is caught.
    try:
        # Description is the text before the first terminator.
        text, _ = _split_term(body[1:], body[0])
        # Decode it.
        return _decode(text, body[0])
    # Damaged.
    except (UnicodeDecodeError, IndexError):
        # Return None.
        return None


# The picture type byte of an APIC frame (3 = front cover), or None.
def _apic_type(raw):
    """The picture type byte of an APIC frame (full bytes), or None when it cannot be read."""
    # Frame body.
    body = raw[10:]
    # End of the mime type.
    end = body.find(b'\0', 1)
    # The type byte follows the zero; None if the frame is too short.
    return body[end + 1] if 0 < end < len(body) - 1 else None


# Copies `names` and, for a track or disc number given without its total, adds the total the old TRCK or TPOS frame holds ("3/12" gives 12). Input: names {NAME: [values]}, old frames [(id, full bytes)]. Output: a new dict; the argument is not changed.
def _keep_old_totals(names, frames):
    """`names` with the total of an existing "n/total" TRCK or TPOS kept when a number is given without a total."""
    # Work on a copy so the caller's dict stays as it was.
    names = dict(names)
    # Each pair: number name, total name, frame id.
    for number, total, frame in (('TRACKNUMBER', 'TOTALTRACKS', 'TRCK'), ('DISCNUMBER', 'TOTALDISCS', 'TPOS')):
        # Only when a number is given and no total is.
        if names.get(number) and not names.get(total):
            # The first old frame of this id, if any.
            for identifier, raw in frames:
                # Not this frame.
                if identifier != frame:
                    # Next.
                    continue
                # The old text, for example "3/12"; '' when it cannot be decoded.
                found = re.fullmatch(r'\s*\d+\s*/\s*(\d+)\s*', _decode_text(raw[10:]))
                # A total was held: carry it over.
                if found:
                    # Keep it.
                    names[total] = [found.group(1)]
                # Only the first frame counts.
                break
    # Done.
    return names


# Builds the new ID3 frames for the music tags. Input: names {NAME: [values]}, tag version, cover bytes or None. Output: (frames, ids replaced, TXXX descriptions replaced (lower case), whether a front cover is replaced).
def _id3_music_frames(names, version, cover):
    """([new frames (full bytes)], {frame ids replaced}, {TXXX descriptions replaced, lower case}, replace a front cover?)
    for the names in `names`, written as version 2.3 or 2.4."""
    # `made` frames; `replaced` frame ids; `descriptions` lower-case TXXX descriptions.
    made, replaced, descriptions = [], set(), set()

    # Text body in the tag's version.
    def text_body(value):
        # Delegate.
        return _text_body(value, version)

    # A TXXX frame body: description and value.
    def txxx(description, value):
        # Version 2.4: UTF-8.
        if version == 4:
            # Encoding 3, description, zero, value, zero.
            return b'\x03' + description.encode('utf-8') + b'\0' + value.encode('utf-8') + b'\0'
        # Version 2.3: UTF-16 with mark.
        return b'\x01' + _utf16(description) + _utf16(value)

    # Each name that has its own frame.
    for name, frame in ID3_TEXT_FRAMES.items():
        # Non-empty values only.
        values = [v for v in names.get(name, []) if v]
        # None given: skip.
        if not values:
            # Next name.
            continue
        # This frame id will be replaced in the old tag.
        replaced.add(frame)
        # Genre in 2.4 is a list of values.
        if name == 'GENRE' and version == 4:
            # Encoding 3, values separated by zero.
            body = b'\x03' + b'\0'.join(v.encode('utf-8') for v in values) + b'\0'
        # Otherwise one text value.
        else:
            # Genre in 2.3 is joined with commas; others take the first value.
            body = text_body(', '.join(values) if name == 'GENRE' else values[0])
        # Add the frame.
        made.append(_frame(frame, body, version))
    # Track and disc numbers: "n" or "n/total". A total with no number is not written (the number would be unknown).
    # Both pairs.
    for number, total, frame in (('TRACKNUMBER', 'TOTALTRACKS', 'TRCK'), ('DISCNUMBER', 'TOTALDISCS', 'TPOS')):
        # A number was given.
        if names.get(number):
            # Replace the old frame.
            replaced.add(frame)
            # Text "n" or "n/total".
            made.append(_frame(frame, text_body(names[number][0] + ('/' + names[total][0] if names.get(total) else '')), version))
    # The release date: version 2.4 holds it whole in TDRC; version 2.3 splits it (year, day and month).
    # A date was given.
    if names.get('DATE'):
        # Take the first.
        value = names['DATE'][0]
        # Replace all date frames.
        replaced.update({'TDRC', 'TYER', 'TDAT', 'TIME'})
        # 2.4: whole date.
        if version == 4:
            # TDRC.
            made.append(_frame('TDRC', text_body(value), version))
        # 2.3.
        else:
            # Year frame.
            made.append(_frame('TYER', text_body(value[:4]), version))
            # A full date also gives day and month (DDMM).
            if re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
                # TDAT.
                made.append(_frame('TDAT', text_body(value[8:10] + value[5:7]), version))
    # The original release date: TDOR in 2.4; in 2.3 TORY (the year) and the whole date in a TXXX frame.
    # Given.
    if names.get('ORIGINALDATE'):
        # Take the first.
        value = names['ORIGINALDATE'][0]
        # Replace both.
        replaced.update({'TDOR', 'TORY'})
        # Replace an old TXXX with this description.
        descriptions.add('originaldate')
        # 2.4.
        if version == 4:
            # TDOR.
            made.append(_frame('TDOR', text_body(value), version))
        # 2.3.
        else:
            # The whole date first, so a reader that takes the first value gets it (the year frame follows).
            # More than a year.
            if len(value) > 4:
                # TXXX.
                made.append(_frame('TXXX', txxx('ORIGINALDATE', value), version))
            # TORY.
            made.append(_frame('TORY', text_body(value[:4]), version))
    # Other names live in TXXX frames under Picard's descriptions (ORIGINALDATE is handled above).
    # Each.
    for name, description in ID3_TXXX_NAMES.items():
        # Skip ORIGINALDATE (done) and the track id (goes to UFID) and names not given.
        if name == 'ORIGINALDATE' or name == 'MUSICBRAINZ_TRACKID' or not names.get(name):
            # Next.
            continue
        # Replace TXXX frames with these descriptions.
        replaced.add('TXXX')
        # Record the description.
        descriptions.add(description.lower())
        # Add the frame.
        made.append(_frame('TXXX', txxx(description, names[name][0]), version))
    # The recording's ID goes in the UFID frame Picard uses; an old TXXX copy of it is replaced too.
    # Given.
    if names.get('MUSICBRAINZ_TRACKID'):
        # Replace the old UFID.
        replaced.add('UFID')
        # And the old TXXX copy.
        descriptions.add(ID3_TXXX_NAMES['MUSICBRAINZ_TRACKID'].lower())
        # Owner, zero, then the id in ASCII.
        made.append(_frame('UFID', MUSICBRAINZ_UFID + b'\0' + names['MUSICBRAINZ_TRACKID'][0].encode('ascii'), version))
    # The front cover: picture type 3.
    # Given.
    if cover:
        # PNG or JPEG mime type.
        mime = b'image/png' if cover[:8] == b'\x89PNG\r\n\x1a\n' else b'image/jpeg'
        # Encoding 0, mime, zero, type 3, empty description, then the picture.
        made.append(_frame('APIC', b'\x00' + mime + b'\x00\x03\x00' + cover, version))
    # Return everything.
    return made, replaced, descriptions, bool(cover)


# True when an existing frame is one the music tags write again, so it is dropped and the new one takes its place.
def _replaced_by_music(identifier, raw, replaced, descriptions, cover):
    """True when an existing frame is one the music tags write again."""
    # A TXXX frame: replaced if its description matches one written.
    if identifier == 'TXXX':
        # Compare lower-case.
        return (_txxx_description(raw) or '').lower() in descriptions
    # A UFID frame: only the MusicBrainz one, and only when written.
    if identifier == 'UFID':
        # Check the owner prefix.
        return 'UFID' in replaced and raw[10:].startswith(MUSICBRAINZ_UFID + b'\0')
    # A picture frame: only a front cover, and only when a cover was given.
    if identifier == 'APIC':
        # Type 3.
        return cover and _apic_type(raw) == 3
    # Other frames: replaced if their id was written.
    return identifier in replaced and identifier not in ('TXXX', 'UFID')


# Writes music tags into an MP3. Input: source, target (new file), names, optional cover. Output: dict {'version', 'written', 'kept'}. Errors: ValueError, with the target deleted, for a tag it will not rewrite or a result that does not match the source.
def write_music_mp3(source, target, names, cover=None):
    """Copy `source` to `target` with the music tags in `names` written (see above) and the front cover replaced when
    `cover` (JPEG or PNG bytes) is given. The tag keeps its version (2.3 or 2.4); a file with no tag gets 2.4. Every frame
    not written again, the chapter frames included, and all sound are copied exactly; the result is checked before it is
    returned. ValueError, with nothing written to `target`, for a tag this module will not rewrite (version 2.2,
    unsynchronisation, an extended header or a footer, damage) or when the result does not match the source.
    Returns {'version', 'written': [frame ids], 'kept': count of frames kept}."""
    # Open read-only.
    with open(source, 'rb') as file:
        # Header bytes.
        head = file.read(10)
        # A header that starts with ID3 but whose size is not valid (a short header, or a size byte with its top bit set) is damaged: refuse rather than put a new tag in front of it (#435).
        if head[:3] == b'ID3' and (len(head) < 10 or any(byte & 0x80 for byte in head[6:10])):
            # Refuse; nothing has been written yet.
            raise ValueError('The tag of this file is damaged (its size is not valid), so it was not rewritten. Nothing was changed.')
        # Tag length if there is a valid header.
        size = _syncsafe(head[6:10]) + 10 if head[:3] == b'ID3' else 0
        # Too large.
        if size > MAX_TAG_BYTES:
            # Refuse.
            raise ValueError('The tag of this file is too large to rewrite. Nothing was changed.')
        # Back to the start.
        file.seek(0)
        # Parse.
        old_version, frames, end = read_tag(file.read(size))
        # Keep the version; a file with no tag gets 2.4.
        version = old_version or 4
        # A track or disc number given with no total keeps the total the file already holds (D-246: when unsure change nothing).
        names = _keep_old_totals(names, frames)
        # Build the new frames.
        made, replaced, descriptions, with_cover = _id3_music_frames(names, version, cover)
        # Keep every old frame not rewritten.
        keep = [raw for identifier, raw in frames if not _replaced_by_music(identifier, raw, replaced, descriptions, with_cover)]
        # Body: kept then new.
        body = b''.join(keep + made)
        # Total with 128 bytes of padding.
        total = len(body) + 128
        # Header and body and padding.
        tag = b'ID3' + bytes([version, 0, 0]) + _syncsafe_bytes(total) + body + b'\0' * 128
        # Go to the end of the old tag.
        file.seek(end)
        # Digest of the sound as copied.
        digest_before = hashlib.sha256()
        # Create the target ('xb' never overwrites).
        with open(target, 'xb') as out:
            # Write the tag.
            out.write(tag)
            # Copy the sound.
            while block := file.read(COPY_BLOCK):
                # Digest what is copied.
                digest_before.update(block)
                # Write it.
                out.write(block)
    # The check: the kept frames come first and unchanged, the new ones follow, and the sound is the same.
    # A failed check deletes the output.
    try:
        # Open the written file.
        with open(target, 'rb') as file:
            # Parse its tag.
            after_version, after_frames, after_end = read_tag(file.read(size_of_tag(target)))
            # Digest of the sound after the tag.
            digest_after = hashlib.sha256()
            # Go to it.
            file.seek(after_end)
            # Read in blocks.
            while block := file.read(COPY_BLOCK):
                # Digest.
                digest_after.update(block)
        # Version, frame list and sound digest must match what was intended.
        if (after_version != version or [raw for _, raw in after_frames] != keep + made
                or digest_after.hexdigest() != digest_before.hexdigest()):
            # Refuse.
            raise ValueError('The written MP3 does not match the original apart from the new tags.')
    # On any ValueError.
    except ValueError:
        # Delete the half-good output (missing_ok=True ignores a file already gone).
        Path(target).unlink(missing_ok=True)
        # Re-raise the same error.
        raise
    # Return the result.
    return {'version': version, 'written': [raw[:4].decode('latin-1') for raw in made], 'kept': len(keep)}


# Reads the byte length of the ID3v2 tag (header included) at the start of a file. Output: int, 0 when there is no tag.
def size_of_tag(path):
    """The byte length of the ID3v2 tag at the start of a file (0 when there is none)."""
    # Open.
    with open(path, 'rb') as file:
        # Header bytes.
        head = file.read(10)
    # Syncsafe size plus 10, or 0.
    return _syncsafe(head[6:10]) + 10 if head[:3] == b'ID3' and len(head) == 10 else 0


# Parses a Vorbis comment block. Input: block or None. Output: (vendor, [entries]); (b'', []) for None.
def _read_comments(block):
    """(vendor bytes, [entry bytes]) of a Vorbis comment block, or (b'', []) for None."""
    # None.
    if block is None:
        # Nothing.
        return b'', []
    # Vendor length.
    (length,) = struct.unpack_from('<I', block)
    # Vendor.
    vendor = block[4:4 + length]
    # Count.
    (count,) = struct.unpack_from('<I', block, 4 + length)
    # Start and the list.
    at, entries = 8 + length, []
    # Each entry.
    for _ in range(count):
        # Length.
        (size,) = struct.unpack_from('<I', block, at)
        # Add.
        entries.append(block[at + 4:at + 4 + size])
        # Next.
        at += 4 + size
    # Return.
    return vendor, entries


# Builds a FLAC picture block (RFC 9639 section 8.8) of a front cover: type 3, no description. Raises ValueError for an unreadable picture.
def _picture_block(cover):
    """The FLAC picture block (RFC 9639 section 8.8) of a front cover: type 3, no description."""
    # Size of the picture.
    width, height = _picture_size(cover)
    # Mime type.
    mime = b'image/png' if cover[:8] == b'\x89PNG\r\n\x1a\n' else b'image/jpeg'
    # Type 3, mime length and mime, description length 0.
    return (struct.pack('>I', 3) + struct.pack('>I', len(mime)) + mime + struct.pack('>I', 0)
            # Width, height, colour depth (read from the picture), colours 0 (not indexed), data length and data.
            + struct.pack('>IIII', width, height, audio_export.picture_depth(cover), 0) + struct.pack('>I', len(cover)) + cover)


# Writes music comments into a FLAC. Input: source, target (new file), names {NAME: [values]}, optional cover. Output: {'written': [names], 'notes': [lines]}. Errors: ValueError with the target deleted for a file it cannot rewrite or a result that does not match.
def write_music_flac(source, target, names, cover=None):
    """Copy `source` to `target` with the music comments in `names` replaced (the same names in any case are removed
    first; every other comment stays) and a front cover (picture type 3) replaced when `cover` is given. Every other
    block (stream info, seek table, cue sheet, other pictures, padding) and all sound are copied exactly, and the result is
    checked. ValueError, with nothing written to `target`, for a file this module cannot rewrite or a result that does not
    match. Returns {'written': [names], 'notes': [plain lines]}."""
    # Read the blocks.
    prefix, blocks, audio = flac_blocks(source)
    # Plain-English notes to return.
    notes = []
    # A cover too large for one block (16 MB) is left out, with a line, rather than failing the tagging.
    # No picture block yet.
    picture = None
    # A cover was given.
    if cover:
        # Build it.
        try:
            # Make the picture block.
            picture = _picture_block(cover)
        # A cover whose size cannot be read.
        except ValueError as error:
            # A picture whose size cannot be read is left out, with the reason; the tags are still written.
            # Leave it out.
            picture = None
            # Tell the person why.
            notes.append(f'The cover picture was not written ({error}).')
        # Too big for a 24-bit length.
        if picture and len(picture) >= 1 << 24:
            # Leave it out.
            picture = None
            # Tell the person.
            notes.append('The cover picture is too large for a FLAC picture block, so it was not written.')
    # The comments: old ones of other names stay in order, then the new ones.
    # Names to replace, upper case, because Vorbis names are not case sensitive.
    wanted = {name.upper() for name in names}
    # TOTALTRACKS is also written as TRACKTOTAL by some programs; remove both.
    if 'TOTALTRACKS' in wanted:
        # Add it.
        wanted.add('TRACKTOTAL')
    # Same for discs.
    if 'TOTALDISCS' in wanted:
        # Add it.
        wanted.add('DISCTOTAL')
    # `done`: comment block found; `made`: the new block list.
    done, made = False, []
    # Walk the blocks.
    for kind, data in blocks:
        # First comment block.
        if kind == 4 and not done:
            # Read it.
            vendor, entries = _read_comments(data)
            # Keep old entries whose name is not being replaced.
            kept = [e for e in entries if e.split(b'=', 1)[0].decode('latin-1').upper() not in wanted]
            # New entries 'NAME=value' in UTF-8, skipping empty values.
            added = [(name + '=' + value).encode('utf-8') for name, values in names.items() for value in values if value]
            # Kept then added.
            entries = kept + added
            # Rebuild the block.
            made.append((4, struct.pack('<I', len(vendor)) + vendor + struct.pack('<I', len(entries))
                         + b''.join(struct.pack('<I', len(e)) + e for e in entries)))
            # Found.
            done = True
            # A new cover follows the comment block.
            if picture:
                # Add (type 6).
                made.append((6, picture))
        # An old front cover (type 3) is replaced when a new one is given.
        elif kind == 6 and picture and len(data) >= 4 and struct.unpack('>I', data[:4])[0] == 3:
            # Drop it.
            continue   # the old front cover is replaced
        # Any other block.
        else:
            # Copy.
            made.append((kind, data))
    # No comment block existed.
    if not done:
        # Build the entries.
        entries = [(name + '=' + value).encode('utf-8') for name, values in names.items() for value in values if value]
        # Insert a new block with an empty vendor after STREAMINFO.
        made.insert(1, (4, struct.pack('<I', 0) + struct.pack('<I', len(entries)) + b''.join(
            struct.pack('<I', len(e)) + e for e in entries)))
        # And the picture.
        if picture:
            # After it.
            made.insert(2, (6, picture))
    # Check sizes.
    for _, data in made:
        # Limit 16 MiB.
        if len(data) >= 1 << 24:
            # Refuse.
            raise ValueError('The tag of this FLAC file would be too large for its metadata block.')
    # Open both.
    with open(source, 'rb') as file, open(target, 'xb') as out:
        # Prefix and marker.
        out.write(prefix + b'fLaC')
        # Write every block.
        for index, (kind, data) in enumerate(made):
            # Only the last has the flag.
            last = 0x80 if index == len(made) - 1 else 0
            # Header and data.
            out.write(bytes([kind | last]) + len(data).to_bytes(3, 'big') + data)
        # Go to the audio.
        file.seek(audio)
        # Copy.
        while block := file.read(COPY_BLOCK):
            # Write.
            out.write(block)
    # The check: same prefix, every block but the comments and the replaced front cover whole, the kept comments, the sound.
    # A failed check deletes the output.
    try:
        # Inventories.
        before, after = flac_inventory(source), flac_inventory(target)
        # Old pictures that should survive.
        old_pictures = [d for k, d in blocks if k == 6 and not (picture and struct.unpack('>I', d[:4])[0] == 3)]
        # Pictures in the new file.
        new_pictures = [d for k, d in flac_blocks(target)[1] if k == 6]
        # Non-picture blocks before.
        others_before = [(k, d) for k, d in before['blocks'] if k != 6]
        # And after.
        others_after = [(k, d) for k, d in after['blocks'] if k != 6]
        # Comments that should be kept.
        kept_before = [c for c in before['comments'] if c[0] == 'vendor' or c[1].split(b'=', 1)[0].decode('latin-1').upper() not in wanted]
        # And what is found of them after.
        kept_after = [c for c in after['comments'] if c in kept_before or c[0] == 'vendor']
        # Any difference means the output is wrong.
        if (before['prefix'] != after['prefix'] or others_before != others_after or before['rest'] != after['rest']
                or kept_after[:len(kept_before)] != kept_before
                or [p for p in new_pictures if p in old_pictures] != old_pictures
                or (picture and picture not in new_pictures)):
            # Refuse: something other than the intended tags differs, so the caller must not use this output.
            raise ValueError('The written FLAC does not match the original apart from the new tags.')
    # Also turn parsing errors into the same refusal.
    except (ValueError, struct.error):
        # Delete the output.
        Path(target).unlink(missing_ok=True)
        # Raise without chaining the internal error.
        raise ValueError('The written FLAC does not match the original apart from the new tags.') from None
    # Return which names were written.
    return {'written': sorted(wanted & {n.upper() for n in names}), 'notes': notes}
