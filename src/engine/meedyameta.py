# The strict reader for .meedyameta sidecar files: parse, check, match entries, verify one item at a time (#408, D-248 to D-263).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Reads a `.meedyameta` file (docs/specs/meedyameta.md, schema 1.0) as UNTRUSTED input (D-257).

A `.meedyameta` file sits beside a media file and holds a full copy of its metadata: tags, chapter sets, pictures and
other items. Anyone can put such a file beside a video, so every rule here assumes the file is hostile.

What this module does, in the order a reader meets it:
  1. `open_manifest` opens the file without following a link and without blocking, refuses anything that is not a
     regular file, and refuses it from its size before reading a byte (spec 16.1, reason `too-large`).
  2. `_parse` reads it in chunks with its own JSON parser. It is strict where Python's `json` module is lax (byte-order
     mark, duplicate names, NaN, fractions, huge integers, lone surrogates, raw control characters), it counts nesting
     with an explicit stack (never recursion), and it does NOT read asset data strings into memory: it records only
     where each one starts and how long it is (`DataRef`). Everything else must fit in 64 MiB (`metadata-too-large`).
  3. `_check_structure` checks the parsed document against the JSON Schema that ships beside this file
     (`meedyameta.schema.json`, an exact copy of docs/specs/meedyameta.schema.json; a test keeps them equal) with a
     small evaluator for the keywords that schema uses, plus the checks a schema cannot make (UID range, chapter
     counts and nesting).
  4. `Manifest.check_asset` decodes ONE asset at a time in chunks, hashes it as it goes, tells its real type from its
     first bytes, and refuses the item (not the file) with a reason code when anything is wrong.
  5. `Manifest.match` sorts the entries into "same file", "same content", "stale" and "other" for one media file
     (spec 6.3) and `Manifest.differ_notes` finds entries of neighbouring files that disagree (spec 6.5).

Nothing here opens a network connection, runs a program, writes a file, or follows a path found inside the manifest
(spec 19). Text that came from a manifest must be passed through `escape_text` before it is shown, logged or printed
on a worker line, so it can never forge a line that carries the run's token (D-216).

The writer lives in meedyameta_write.py. Pixels are never decoded here; only headers are read, and the picture size
limits of D-129 are applied through image_rules.check_header. Python 3.9, standard library only.
"""
# base64 gives strict decoding of asset data (RFC 4648: https://docs.python.org/3/library/base64.html).
import base64
# binascii.Error is what base64.b64decode raises for bad base64.
import binascii
# errno names the error numbers (ELOOP: a link met where O_NOFOLLOW forbids one).
import errno
# codecs gives an incremental UTF-8 decoder, to check a text item chunk by chunk.
import codecs
# hashlib gives SHA-256 (https://docs.python.org/3/library/hashlib.html).
import hashlib
# json is used ONLY to unescape one string at a time and to load the schema, never to parse the file.
import json
# os gives os.open with O_NOFOLLOW and O_NONBLOCK, and fstat (https://docs.python.org/3/library/os.html).
import os
# re gives the compiled patterns used for tokens and for the schema's `pattern` keyword.
import re
# stat tells a regular file from a link, a FIFO or a device.
import stat
# struct reads the few big-endian numbers in picture headers.
import struct
# unicodedata normalises file names to NFC before they are compared (spec 3.6).
import unicodedata
# Path finds the schema file next to this module.
from pathlib import Path

# image_rules holds the picture limits of D-129 and the brand sets used to tell AVIF from HEIC (no helper process is started here).
import image_rules

# ----------------------------------------------------------------------------------------------- limits (spec 15)
# Largest and smallest integer the format allows: 2^53 - 1, so every JSON parser in every language reads it exactly.
MAX_SAFE = 2 ** 53 - 1
# At most 16 digits in any integer (spec 3.4), counted BEFORE the number is converted.
MAX_DIGITS = 16
# Objects and arrays nest at most this deep (spec 3.5).
MAX_DEPTH = 64
# The metadata part (everything except asset data strings) may hold at most 64 MiB (spec 15.2).
METADATA_LIMIT = 64 * 1024 * 1024
# A reader's own bound on the number of values parsed, so a 64 MiB file of one-digit numbers cannot use gigabytes of
# Python objects. Real files stay far below it (100,000 chapters and 50,000 tags come to about 2 million values; measured: a 64 MiB file of one-digit
# numbers is refused after about ten seconds).
VALUE_LIMIT = 4_000_000
# Counts of spec 15.2.
MAX_CHAPTERS = 100_000
# The deepest chapter nesting allowed (spec 15.2); deeper files are refused.
MAX_CHAPTER_DEPTH = 16
# The largest UID: an unsigned 64-bit number (spec 8.3).
MAX_UID = 2 ** 64 - 1
# How many bytes are read from the file per step.
CHUNK = 1024 * 1024
# The extension key that holds the chapter-analysis block (spec 13.5, D-388).
ANALYSIS_EXTENSION = 'com.meedyasuite.analysis'
# The extension key that holds the readable black-bar and picture-area section (spec 13.6, D-463).
DISPLAY_EXTENSION = 'com.meedyasuite.display'
# The longest block text a reader looks at: 256 KiB of block as base64 text is 349,528 characters.
ANALYSIS_TEXT_LIMIT = 349_528
# A bare word (number or literal) longer than this is refused without reading the rest of it.
BARE_LIMIT = 65_536
# Base64 characters read first from an item: enough decoded bytes (about 48 KB) for every signature and the PNG and WebP headers.
HEAD_CHARS = 65_536
# One step of streaming base64 decoding, in characters; a multiple of 4 so a step never splits a group.
DECODE_CHARS = 1024 * 1024


class Limits:
    """The size limits of spec 15.1, in bytes. A writer follows the person's settings; a reader always uses CEILINGS."""

    # __slots__ keeps the object small and stops a misspelt attribute from silently adding a field.
    __slots__ = ('still', 'animated', 'pdf', 'other', 'file')

    # Stores the five size limits in bytes: one still picture, one animated item, one PDF, any other item, and the whole file.
    # No checking is done here; the callers pass either the person's settings (writer) or CEILINGS (reader).
    def __init__(self, still, animated, pdf, other, file):
        # One still picture, decoded.
        self.still = still
        # One piece of animated art (also video), decoded.
        self.animated = animated
        # One PDF booklet, decoded.
        self.pdf = pdf
        # Any other item, decoded.
        self.other = other
        # The whole .meedyameta file on disk.
        self.file = file

    def for_class(self, size_class):
        """The limit for 'still', 'animated', 'pdf' or 'other'."""
        # getattr by name is safe here because size_class only ever comes from size_class_of below.
        return getattr(self, size_class)


# What every reader enforces, whatever the writer's settings (spec 15.1, last column).
CEILINGS = Limits(still=50_000_000, animated=268_435_456, pdf=268_435_456, other=134_217_728, file=1_073_741_824)
# What a writer uses unless the person changed a setting (spec 15.1, "Default").
DEFAULT_LIMITS = Limits(still=33_554_432, animated=134_217_728, pdf=134_217_728, other=67_108_864, file=536_870_912)
# The lowest value a setting may take (spec 15.1, "Lowest").
FLOOR_LIMITS = Limits(still=1_048_576, animated=1_048_576, pdf=1_048_576, other=65_536, file=16_777_216)


def clamp_limits(wanted):
    """A Limits made from a dict of the five names, each kept between its lowest value and its ceiling.

    Input: dict such as {'still': 2000000}; names left out take the default. Output: Limits. Pure; never raises for numbers."""
    # Collect the five values one by one.
    values = {}
    # Loop over the five size limits.
    for name in Limits.__slots__:
        # The person's value when given and a whole number, else the default.
        asked = (wanted or {}).get(name)
        # bool is a kind of int in Python, so exclude it explicitly.
        if not isinstance(asked, int) or isinstance(asked, bool):
            # Not usable: take the default.
            asked = getattr(DEFAULT_LIMITS, name)
        # Keep it between the lowest value and the ceiling.
        values[name] = max(getattr(FLOOR_LIMITS, name), min(asked, getattr(CEILINGS, name)))
    # Build the object.
    return Limits(**values)


# ----------------------------------------------------------------------------------------------- reason codes (spec 21)
# What to tell a person for each reason, in plain words. Every file-level text ends "Nothing was changed." (spec 2).
REASON_TEXT = {
    'not-regular-file': 'The .meedyameta file is a link, a folder or a special file, so it was not opened.',
    'too-large': 'The .meedyameta file is larger than the 1 GiB the format allows.',
    'metadata-too-large': 'The details in the .meedyameta file are larger than the 64 MiB the format allows.',
    'bom': 'The .meedyameta file starts with a byte-order mark, which the format does not allow.',
    'bad-utf8': 'The .meedyameta file is not valid UTF-8 text.',
    'bad-json': 'The .meedyameta file is empty, cut off or not valid JSON.',
    'duplicate-key': 'The .meedyameta file names the same member twice in one object.',
    'non-finite-number': 'The .meedyameta file holds NaN or Infinity, which is not a number the format allows.',
    'fraction-number': 'The .meedyameta file holds a number with a decimal point or an exponent; only whole numbers are allowed.',
    'integer-too-large': 'The .meedyameta file holds a whole number that is too large.',
    'too-deep': 'The .meedyameta file is nested more deeply than the format allows.',
    'too-many': 'The .meedyameta file holds more items than the format allows.',
    'not-meedyameta': 'This is not a .meedyameta file.',
    'schema-violation': 'The .meedyameta file does not follow the format.',
    'path-in-name': 'The .meedyameta file names a file with a folder path, which the format does not allow.',
    'newer-major': 'This .meedyameta file was written by a newer app. It can be looked at but not changed.',
    'must-understand': 'This .meedyameta file needs a feature this app does not have. It can be looked at but not changed.',
    'digest-mismatch': 'An item is not what its checksum says it is.',
    'size-mismatch': 'An item is not the size it says it is.',
    'bad-base64': 'An item is not plain base64 text.',
    'type-mismatch': 'An item is not the kind of file it says it is.',
    'type-not-allowed': 'An item is a kind of file the format does not allow.',
    'item-too-large': 'An item is larger than the limit for its kind.',
    'picture-too-large': 'A picture is larger than the safe limits.',
    'missing-asset': 'A picture or item points at something the file does not hold.',
    'external-not-supported': 'An item is stored outside the file, which this app does not support yet.',
    'svg-cleaned': 'A drawing is used only after it has been cleaned.',
    'svg-not-supported': 'A drawing (SVG) in the file is not used by this app.',
    'entries-conflict': 'Two entries in the .meedyameta file claim to describe the same media file.',
    'entries-differ': 'Entries for files of the same name differ.',
    'name-differs': 'The same file under another name.',
}
# Reason codes that stop the whole file (refuse-file).
FILE_REASONS = frozenset({'not-regular-file', 'too-large', 'metadata-too-large', 'bom', 'bad-utf8', 'bad-json',
                          'duplicate-key', 'non-finite-number', 'fraction-number', 'integer-too-large', 'too-deep',
                          'too-many', 'not-meedyameta', 'schema-violation', 'path-in-name'})


class MetaRefused(Exception):
    """The whole file is refused, or (for newer-major and must-understand) is read-only. `reason` is a code from spec 21."""

    # Builds the exception for a refused file. Inputs: `reason`, a spec 21 code such as 'bom', and an optional technical `detail` for logs.
    # The plain sentence shown to the person is looked up in REASON_TEXT; file-level reasons add that nothing was changed.
    def __init__(self, reason, detail=''):
        # Keep the code for callers and tests.
        self.reason = reason
        # A short technical note for logs (never shown as the main message).
        self.detail = detail
        # The plain sentence a person is shown; file-level refusals say nothing was changed.
        self.message = REASON_TEXT.get(reason, reason) + (' Nothing was changed.' if reason in FILE_REASONS else '')
        # Python's Exception wants the text too.
        super().__init__(self.message)


class ItemRefused(Exception):
    """One item (an asset) is unavailable; the rest of the file is still used. `reason` is a code from spec 21."""

    # Builds the exception for one unavailable item. Inputs: a spec 21 reason code and an optional technical detail for logs.
    # The sentence for the person comes from REASON_TEXT, or is the code itself when no text is recorded.
    def __init__(self, reason, detail=''):
        # Keep the code.
        self.reason = reason
        # A short technical note.
        self.detail = detail
        # The plain sentence.
        self.message = REASON_TEXT.get(reason, reason)
        # Python's Exception wants the text too.
        super().__init__(self.message)


# ----------------------------------------------------------------------------------------------- display (spec 19.6)
# Characters that can hide or reorder text on screen, shown as visible escapes: bidirectional controls, zero-width
# characters, line and paragraph separators, the byte-order mark, and the language-tag block.
_UNSAFE = re.compile('[\u0000-\u001f\u007f-\u009f؜​-‏ -‮⁠-⁯﻿￹-￻\ud800-\udfff\U000e0000-\U000e007f]')
# The short escapes for the common ones.
_SHORT = {'\n': '\\n', '\r': '\\r', '\t': '\\t', '\0': '\\0', '\\': '\\\\'}


def escape_text(text, limit=None):
    """Text made safe to show, log or print on a worker line: control characters, bidirectional overrides and the like
    become visible escapes such as \\n and \\u202e, and a backslash is doubled so an escape cannot be forged.

    Input: any value (shown with str()), optional `limit` in characters (longer text is cut and ends with an ellipsis).
    Output: a str with no line break and no control character. Pure."""
    # Anything that is not text is turned into text first.
    text = text if isinstance(text, str) else str(text)
    # Replace each unsafe character with its escape; a backslash is always escaped.
    text = _UNSAFE.sub(lambda found: _SHORT.get(found.group(), '\\u%04x' % ord(found.group()) if ord(found.group()) < 0x10000 else '\\U%08x' % ord(found.group())), text.replace('\\', '\\\\'))
    # Cut a very long string; the full value stays available to the caller.
    if limit is not None and len(text) > limit:
        # Leave room for the ellipsis.
        text = text[:max(0, limit - 1)] + '…'
    # Done.
    return text


# ----------------------------------------------------------------------------------------------- the parser (spec 3, 16)
class DataRef:
    """Where an asset's base64 `data` string sits in the file. The text itself is never held in memory (spec 16.3)."""

    # Two numbers only.
    __slots__ = ('offset', 'length')

    # Stores where the base64 text sits in the file. Inputs: the byte offset of its first character and its length in bytes.
    def __init__(self, offset, length):
        # Byte offset of the first character after the opening quote.
        self.offset = offset
        # Number of bytes between the quotes.
        self.length = length

    # Debugging text such as DataRef(120, 4096). Output: a short string. It never includes the data itself, so logs stay small and private.
    def __repr__(self):
        # Short form for debugging; never prints content.
        return f'DataRef({self.offset}, {self.length})'


class _Unset:
    """Marks 'no value yet' without using None, which is a real JSON value."""

    # No state.
    __slots__ = ()


# The single marker object.
_UNSET = _Unset()
# Whitespace JSON allows between tokens (RFC 8259 section 2: https://www.rfc-editor.org/rfc/rfc8259.html).
_SPACE = re.compile(rb'[ \t\r\n]*')
# The text after an opening quote up to and including the closing quote; escapes are `\` plus any one character.
_STRING_END = re.compile(rb'[^"\\]*(?:\\.[^"\\]*)*"', re.S)
# A number, `true`, `false`, `null` or a bad word: everything up to the next space or structural character.
_BARE = re.compile(rb'[^ \t\r\n"\[\]{},:]+')
# A whole number written as JSON allows (no leading zero, optional minus).
_INTEGER = re.compile(rb'-?(?:0|[1-9][0-9]*)')
# Any JSON number, so a fraction or exponent can be told from garbage.
_ANY_NUMBER = re.compile(rb'-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?')
# Digits only (used to refuse an over-long run of digits without reading it all).
_DIGITS = re.compile(rb'-?[0-9]+')
# An unescaped control character inside a string, which RFC 8259 forbids.
_RAW_CONTROL = re.compile(rb'[\x00-\x1f]')
# Half of a surrogate pair left over after unescaping: not a character (spec 3.2).
_LONE_SURROGATE = re.compile('[\ud800-\udfff]')


class _Source:
    """The file read forward in chunks, with a byte buffer, a running SHA-256 and the offsets the parser needs."""

    # Starts a forward-only reader. Inputs: an open binary file and `ceiling`, the largest file size this reader will accept.
    # It keeps a byte buffer, the parse position and a running SHA-256 of every byte consumed.
    def __init__(self, file, ceiling):
        # The open binary file object.
        self.file = file
        # Bytes read but not yet consumed.
        self.buf = bytearray()
        # Where the parser is inside `buf`.
        self.pos = 0
        # The file offset of buf[0].
        self.base = 0
        # True once the end of the file has been reached.
        self.eof = False
        # SHA-256 of every byte read, kept for the "has it changed" check before a rewrite (spec 17.5).
        self.digest = hashlib.sha256()
        # Total bytes read so far.
        self.total = 0
        # Never read more than the ceiling plus one byte, so a file that grows while it is read is still refused.
        self.ceiling = ceiling

    def more(self, want=CHUNK):
        """Read at least `want` more bytes into the buffer when the file has them. Returns True when any were added."""
        # Nothing more to read.
        if self.eof:
            # Report that nothing was added.
            return False
        # Never read past the ceiling plus one byte.
        room = self.ceiling + 1 - self.total
        # Ask for the wanted amount, but not beyond the room.
        data = self.file.read(max(1, min(max(want, CHUNK), room))) if room > 0 else b''
        # An empty read means the end of the file (or the ceiling).
        if not data:
            # Remember it so later calls return at once.
            self.eof = True
            # Nothing added.
            return False
        # Count the bytes for the whole-file digest and the ceiling.
        self.digest.update(data)
        # Keep the running total.
        self.total += len(data)
        # Add to the buffer.
        self.buf += data
        # More than the ceiling means the file is too large (it grew, or the size lied).
        if self.total > self.ceiling:
            # Refuse it.
            raise MetaRefused('too-large')
        # Something was added.
        return True

    def compact(self):
        """Drop consumed bytes from the front of the buffer once there are many, so memory stays near one chunk."""
        # Only when a lot has been consumed, to avoid moving bytes on every token.
        if self.pos > CHUNK:
            # Remove the consumed part.
            del self.buf[:self.pos]
            # Record how far into the file the buffer now starts.
            self.base += self.pos
            # The parser is at the start of the buffer again.
            self.pos = 0

    def skip_space(self):
        """Move past whitespace; True when a byte is waiting, False at the end of the file."""
        # Keep going until a non-space byte or the end.
        while True:
            # Match the whitespace run at the current position.
            end = _SPACE.match(self.buf, self.pos).end()
            # Step over it.
            self.pos = end
            # A byte is waiting.
            if self.pos < len(self.buf):
                # Yes.
                return True
            # The buffer ended inside whitespace: try to read more; if none, the file has ended.
            if not self.more():
                # No byte is waiting.
                return False


def _decode_string(raw):
    """The Python string for the bytes between two quotes of a JSON string (escapes included), strictly.

    Raises MetaRefused: bad-json for a raw control character or a bad escape; bad-utf8 for bytes that are not UTF-8 and
    for an escape that makes half of a surrogate pair."""
    # A raw control character (tab, newline, NUL ...) inside a string is not JSON.
    if _RAW_CONTROL.search(raw):
        # Refuse the file.
        raise MetaRefused('bad-json', 'control character in a string')
    # Strict UTF-8: overlong forms, surrogates and stray bytes raise UnicodeDecodeError.
    try:
        # bytes.decode is strict by default.
        text = bytes(raw).decode('utf-8')
    # Not UTF-8.
    except UnicodeDecodeError:
        # Refuse the file.
        raise MetaRefused('bad-utf8') from None
    # Only strings with a backslash need unescaping.
    if '\\' in text:
        # json's own scanner understands every escape; the added quote ends the string for it.
        try:
            # strict=True also rejects control characters (already refused above).
            text = json.decoder.scanstring(text + '"', 0, True)[0]
        # A bad escape such as \x or \u12G4.
        except (ValueError, IndexError):
            # Not JSON.
            raise MetaRefused('bad-json', 'bad escape') from None
        # An escape such as \ud800 on its own is not a character.
        if _LONE_SURROGATE.search(text):
            # Refuse the file.
            raise MetaRefused('bad-utf8', 'lone surrogate escape')
    # The decoded text.
    return text


def _bare_value(token):
    """The value of a bare word: true, false, null or a whole number. Anything else raises MetaRefused with its reason."""
    # The three literals.
    if token == b'true':
        # JSON true.
        return True
    # JSON false.
    if token == b'false':
        # False.
        return False
    # JSON null.
    if token == b'null':
        # None.
        return None
    # Words some parsers accept but JSON does not (spec 3.4).
    if token in (b'NaN', b'Infinity', b'-Infinity'):
        # Refuse the file.
        raise MetaRefused('non-finite-number')
    # A whole number.
    if _INTEGER.fullmatch(token):
        # Count the digits BEFORE converting (spec 3.4), so a ten-thousand-digit number costs nothing.
        digits = len(token) - (1 if token[:1] == b'-' else 0)
        # More than 16 digits.
        if digits > MAX_DIGITS:
            # Refuse the file.
            raise MetaRefused('integer-too-large')
        # Safe to convert: at most 16 digits.
        value = int(token)
        # Above 2^53 - 1 (16 digits can still be too large).
        if abs(value) > MAX_SAFE:
            # Refuse the file.
            raise MetaRefused('integer-too-large')
        # A good integer.
        return value
    # A decimal point or an exponent, even for a whole value such as 1.0 or 1e3.
    if _ANY_NUMBER.fullmatch(token):
        # Refuse the file.
        raise MetaRefused('fraction-number')
    # Anything else is not JSON.
    raise MetaRefused('bad-json', 'unexpected word')


def _parse(source, limit=METADATA_LIMIT):
    """Read the whole JSON document from `source`. Returns (value, entry_spans, skipped) where entry_spans is the list of
    (start, end) file offsets of each object directly inside the top-level `entries` array, and skipped is the number
    of asset data bytes left out of memory.

    Strict rules of spec 3: no byte-order mark, UTF-8, unique names, integers only, nesting at most 64. Asset `data`
    strings (the value of `data` inside a member of the top-level `assets` object) become DataRef objects and are never
    read into memory. Raises MetaRefused. Uses an explicit stack, so deep nesting cannot overflow Python's own."""
    # The stack of open containers: [container, current_key_or_None]; an object has a dict, an array a list.
    stack = []
    # The finished top-level value.
    root = _UNSET
    # What the parser expects next (see the branches below).
    expect = 'value'
    # Offsets of entry objects, for byte-for-byte copying of entries a writer does not change.
    spans = []
    # File offset where the entry object now being read began.
    entry_start = None
    # Bytes of asset data skipped so far (they do not count towards the 64 MiB limit).
    skipped = 0
    # How many values have been parsed (see VALUE_LIMIT).
    values = 0
    # The first bytes: a byte-order mark is refused with its own reason (spec 3.1).
    while len(source.buf) < 3 and source.more():
        # Keep reading until three bytes or the end.
        pass
    # EF BB BF is the UTF-8 byte-order mark.
    if bytes(source.buf[:3]) == b'\xef\xbb\xbf':
        # Refuse the file.
        raise MetaRefused('bom')
    # The main loop: one token per turn.
    while True:
        # Free the bytes already consumed.
        source.compact()
        # Skip whitespace; at the end of the file this is the place the document must be complete.
        if not source.skip_space():
            # Complete only when the top value is finished and nothing is open.
            if expect == 'done':
                # Finished.
                break
            # Empty or cut off.
            raise MetaRefused('bad-json', 'ends early')
        # The metadata limit: bytes consumed so far minus the data strings left out.
        if source.base + source.pos - skipped > limit:
            # Refuse the file.
            raise MetaRefused('metadata-too-large')
        # The next byte as a one-byte bytes object.
        char = bytes(source.buf[source.pos:source.pos + 1])
        # After the top-level value only whitespace may follow.
        if expect == 'done':
            # Anything else is trailing garbage.
            raise MetaRefused('bad-json', 'text after the document')
        # A key is expected (just after `{` or after a comma inside an object).
        if expect in ('key', 'key_or_end'):
            # `}` closes an empty object (or follows a comma only when allowed).
            if char == b'}' and expect == 'key_or_end':
                # Step over it.
                source.pos += 1
                # Close the container.
                value = stack.pop()[0]
                # An entry object just closed: record its span.
                if len(stack) == 2 and stack[0][1] == 'entries' and entry_start is not None:
                    # End offset is just past the brace.
                    spans.append((entry_start, source.base + source.pos))
                    # Forget the start.
                    entry_start = None
                # Deliver the finished object to its parent.
                expect = _deliver(stack, value)
                # Next token.
                if expect == 'done':
                    # Remember the root.
                    root = value
                # Continue with the next token.
                continue
            # Otherwise it must be a string key.
            if char != b'"':
                # Not JSON.
                raise MetaRefused('bad-json', 'a member name was expected')
            # Read the key string.
            key, skip_info = _read_string(source, limit, skipped, False)
            # Names are compared after unescaping; a second use of the name in this object is refused (spec 3.3).
            if key in stack[-1][0]:
                # Refuse the file.
                raise MetaRefused('duplicate-key')
            # Remember the key; the value that follows is stored under it.
            stack[-1][1] = key
            # Reserve the name so a repeat is caught even before its value arrives (value placed on delivery).
            stack[-1][0][key] = None
            # A colon must follow.
            expect = 'colon'
            # Next token.
            continue
        # A colon between a name and its value.
        if expect == 'colon':
            # Anything but a colon is not JSON.
            if char != b':':
                # Refuse the file.
                raise MetaRefused('bad-json', 'a colon was expected')
            # Step over it.
            source.pos += 1
            # Now a value.
            expect = 'value'
            # Next token.
            continue
        # After a value inside a container: a comma or the closing bracket.
        if expect == 'comma_or_end':
            # The top container (there is always one in this state).
            container = stack[-1][0]
            # A comma: more members or elements follow.
            if char == b',':
                # Step over it.
                source.pos += 1
                # An object wants a key next, an array a value.
                expect = 'key' if isinstance(container, dict) else 'value'
                # Next token.
                continue
            # The matching closing bracket for this container.
            if char == (b'}' if isinstance(container, dict) else b']'):
                # Step over it.
                source.pos += 1
                # Close the container.
                value = stack.pop()[0]
                # An entry object just closed: record its span.
                if isinstance(value, dict) and len(stack) == 2 and stack[0][1] == 'entries' and entry_start is not None:
                    # End offset is just past the brace.
                    spans.append((entry_start, source.base + source.pos))
                    # Forget the start.
                    entry_start = None
                # Deliver to the parent.
                expect = _deliver(stack, value)
                # The root is finished.
                if expect == 'done':
                    # Remember it.
                    root = value
                # Next token.
                continue
            # Anything else is not JSON.
            raise MetaRefused('bad-json', 'a comma or a closing bracket was expected')
        # From here a value is expected: expect is 'value' or 'value_or_end'.
        # `]` right after `[` closes an empty array.
        if char == b']' and expect == 'value_or_end':
            # Step over it.
            source.pos += 1
            # Close the array.
            value = stack.pop()[0]
            # Deliver it.
            expect = _deliver(stack, value)
            # The root is finished.
            if expect == 'done':
                # Remember it.
                root = value
            # Next token.
            continue
        # Count every value, so a flood of tiny values is stopped (see VALUE_LIMIT).
        values += 1
        # Too many values.
        if values > VALUE_LIMIT:
            # Refuse the file.
            raise MetaRefused('metadata-too-large', 'too many values')
        # An object starts.
        if char in (b'{', b'['):
            # Nesting limit (spec 3.5); the stack length is the depth of the new container.
            if len(stack) >= MAX_DEPTH:
                # Refuse the file.
                raise MetaRefused('too-deep')
            # An entry object begins when the new container sits directly in the top-level `entries` array.
            if char == b'{' and len(stack) == 2 and stack[0][1] == 'entries' and isinstance(stack[1][0], list):
                # Remember where it starts.
                entry_start = source.base + source.pos
            # Step over the bracket.
            source.pos += 1
            # Push the new container.
            stack.append([{} if char == b'{' else [], None])
            # An object wants a key (or `}`), an array a value (or `]`).
            expect = 'key_or_end' if char == b'{' else 'value_or_end'
            # Next token.
            continue
        # A string value.
        if char == b'"':
            # Is this the `data` of an asset? (top-level `assets` object -> one asset object -> its `data` member)
            is_data = (len(stack) == 3 and all(isinstance(frame[0], dict) for frame in stack)
                       and stack[0][1] == 'assets' and stack[2][1] == 'data')
            # Read it, skipping the content for asset data.
            value, skip_info = _read_string(source, limit, skipped, is_data)
            # An asset data string was skipped: count its bytes out of the metadata limit.
            if skip_info:
                # Add its length.
                skipped += skip_info
            # Deliver the value.
            expect = _deliver(stack, value)
            # The root is finished (a bare string at the top).
            if expect == 'done':
                # Remember it.
                root = value
            # Next token.
            continue
        # A bare word: number, true, false, null.
        found = _BARE.match(source.buf, source.pos)
        # Nothing matched: a stray character such as `}` or `,` where a value belongs.
        if not found:
            # Not JSON.
            raise MetaRefused('bad-json', 'a value was expected')
        # The word may continue past the end of the buffer: read more first, up to a limit.
        while found.end() == len(source.buf) and not source.eof and found.end() - source.pos <= BARE_LIMIT and source.more():
            # Match again on the longer buffer.
            found = _BARE.match(source.buf, source.pos)
        # A word longer than the limit: decide from its start without reading the rest.
        if found.end() - source.pos > BARE_LIMIT:
            # A long run of digits is an integer that is too large; anything else is not JSON.
            raise MetaRefused('integer-too-large' if _DIGITS.fullmatch(bytes(source.buf[source.pos:source.pos + BARE_LIMIT])) else 'bad-json')
        # Take the word and step over it.
        token = bytes(source.buf[source.pos:found.end()])
        # Move past it.
        source.pos = found.end()
        # Turn it into a value (raises for numbers that are not allowed).
        value = _bare_value(token)
        # Deliver it.
        expect = _deliver(stack, value)
        # The root is finished.
        if expect == 'done':
            # Remember it.
            root = value
    # The top-level value exists when the loop ended normally.
    if root is _UNSET:
        # Nothing was read.
        raise MetaRefused('bad-json', 'empty')
    # The parsed document, the entry spans and the skipped byte count.
    return root, spans, skipped


def _deliver(stack, value):
    """Place a finished value in its parent and return what the parser expects next ('done' at the top level)."""
    # No parent: this is the whole document.
    if not stack:
        # Finished.
        return 'done'
    # The parent container and the key waiting for this value (objects only).
    container, key = stack[-1]
    # An object: the value goes under the key that was read before it.
    if isinstance(container, dict):
        # Store it (the key was reserved with None when it was read).
        container[key] = value
    # An array: append.
    else:
        # Add at the end.
        container.append(value)
    # A comma or the closing bracket comes next.
    return 'comma_or_end'


def _read_string(source, limit, skipped, is_data):
    """Read the string whose opening quote is at the current position. Returns (value, skipped_bytes).

    For an asset data string (is_data) the content is NOT read into memory: the value is a DataRef and skipped_bytes is
    its length; the end is the next `"` (spec 11.3: data holds only the base64 alphabet, so it has no escapes)."""
    # Step over the opening quote.
    source.pos += 1
    # The data of an asset: skip it by finding the next quote.
    if is_data:
        # Where the content starts in the file.
        start = source.base + source.pos
        # How many content bytes have been passed.
        length = 0
        # 1 when the content so far ends in an odd number of backslashes, else 0.
        odd = 0
        # Keep looking until the closing quote.
        while True:
            # Look for a quote in what is buffered.
            found = source.buf.find(b'"', source.pos)
            # The piece of content in this buffer, up to the quote or the end of the buffer.
            piece = bytes(source.buf[source.pos:found if found >= 0 else len(source.buf)])
            # The backslashes at the end of the piece (bytes.rstrip removes them; the difference is how many there were).
            run = len(piece) - len(piece.rstrip(b'\\'))
            # A run that fills the whole piece continues the one from before; otherwise it starts again.
            odd = (odd + run) % 2 if run == len(piece) else run % 2
            # A quote after an odd number of backslashes is an escaped quote to any other JSON parser, which would read on and
            # see a different document from this reader (spec 11.3 allows no escapes before the end of data): refuse the file.
            if found >= 0 and odd:
                # Not a valid manifest.
                raise MetaRefused('bad-json', 'an escaped quote in asset data')
            # Found: the content ends here.
            if found >= 0:
                # Count the last piece.
                length += found - source.pos
                # Step over the content and the closing quote.
                source.pos = found + 1
                # The reference replaces the text.
                return DataRef(start, length), length
            # Not in the buffer: everything buffered is content; count and drop it.
            length += len(source.buf) - source.pos
            # Consume the whole buffer.
            source.pos = len(source.buf)
            # Drop consumed bytes now (the buffer would otherwise hold a whole asset).
            del source.buf[:]
            # The offset of the buffer start moves forward.
            source.base = start + length
            # The position inside the empty buffer.
            source.pos = 0
            # No more data before a closing quote: the file is cut off.
            if not source.more():
                # Not JSON.
                raise MetaRefused('bad-json', 'a string is not closed')
    # An ordinary string: find its end, reading more as needed, with a growing read size so the work stays linear.
    want = CHUNK
    # Loop until the closing quote is in the buffer.
    while True:
        # Try to match from after the opening quote to the closing quote.
        found = _STRING_END.match(source.buf, source.pos)
        # Matched: the string is complete.
        if found:
            # The raw bytes without the closing quote.
            raw = source.buf[source.pos:found.end() - 1]
            # Step over the string and its closing quote.
            source.pos = found.end()
            # Decode strictly.
            return _decode_string(raw), 0
        # More bytes than the metadata limit could hold, and still no end: refuse early without reading further.
        if len(source.buf) - source.pos > limit - (source.base + source.pos - skipped) + 1024:
            # Refuse the file.
            raise MetaRefused('metadata-too-large')
        # Read more (the amount grows each time, so the matching work stays linear overall).
        if not source.more(want):
            # No more data and no closing quote: cut off.
            raise MetaRefused('bad-json', 'a string is not closed')
        # Double the read size for the next round.
        want = min(want * 2, 64 * CHUNK)


# ----------------------------------------------------------------------------------------------- the structure check (spec 5 to 15)
# The schema that ships beside this file; loaded once on first use.
_SCHEMA = None
# Compiled `pattern` regular expressions, by pattern text.
_PATTERNS = {}


def _schema():
    """The JSON Schema as a dict (docs/specs/meedyameta.schema.json, copied into src/ so the app bundle holds it)."""
    # Use the cached copy when there is one.
    global _SCHEMA
    # Load on first use.
    if _SCHEMA is None:
        # Read the file next to this module as UTF-8 text and parse it with the ordinary parser (it is our own file, not untrusted).
        _SCHEMA = json.loads(Path(__file__).with_name('meedyameta.schema.json').read_text(encoding='utf-8'))
    # The cached schema.
    return _SCHEMA


class _Violation(Exception):
    """A structural fault found by the evaluator: where it is (a tuple of keys and indexes) and which keyword failed."""

    # Records a schema fault. Inputs: `path`, the tuple of keys and indexes from the document root, and `keyword`, the schema keyword
    # that failed (for example maxItems). Used by the evaluator to stop at the first fault.
    def __init__(self, path, keyword):
        # The path from the document root, for tests and logs.
        self.path = path
        # The schema keyword that failed (maxItems, pattern, ...).
        self.keyword = keyword
        # Python's Exception wants a message.
        super().__init__(f'{keyword} at {"/".join(str(part) for part in path)}')


def _pattern(text):
    """The compiled regular expression for a schema `pattern`, cached."""
    # Compile on first use.
    if text not in _PATTERNS:
        # Python's re understands the \u escapes the schema uses; fullmatch is used so `$` cannot match before a final newline.
        _PATTERNS[text] = re.compile(text)
    # The compiled form.
    return _PATTERNS[text]


def _type_ok(value, name):
    """True when `value` has the JSON type `name`. A DataRef counts as a string (it stands for one)."""
    # Strings (a skipped data string is a string).
    if name == 'string':
        # str or DataRef.
        return isinstance(value, (str, DataRef))
    # Integers: bool is a subclass of int in Python and is not a JSON integer.
    if name == 'integer':
        # An int that is not a bool.
        return isinstance(value, int) and not isinstance(value, bool)
    # Objects.
    if name == 'object':
        # A dict.
        return isinstance(value, dict)
    # Arrays.
    if name == 'array':
        # A list.
        return isinstance(value, list)
    # Booleans.
    if name == 'boolean':
        # True or False.
        return isinstance(value, bool)
    # Null.
    if name == 'null':
        # None.
        return value is None
    # Any other type name is not used by the schema.
    return False


def _evaluate(value, schema, path):
    """Check `value` against `schema` (a dict from meedyameta.schema.json). Raises _Violation at the first fault.

    Implements only the keywords that schema uses: $ref, type, const, pattern, minLength, maxLength, minimum, maximum,
    minItems, maxItems, maxProperties, propertyNames, properties, required, items, additionalProperties, anyOf, oneOf,
    not, allOf, if and then. Recursion depth follows the document's nesting, which parsing already limited to 64."""
    # A reference to a definition: evaluate that instead (only local references of the form #/$defs/name exist).
    if '$ref' in schema:
        # The definition's name.
        name = schema['$ref'].rsplit('/', 1)[-1]
        # Evaluate against it.
        _evaluate(value, _schema()['$defs'][name], path)
        # A UID must also be within 1 to 2^64 - 1 (the pattern only counts digits).
        if name == 'uid' and isinstance(value, str) and not 1 <= int(value) <= MAX_UID:
            # Out of range.
            raise _Violation(path, 'uid-range')
        # Done with this reference.
        return
    # The type keyword.
    if 'type' in schema and not _type_ok(value, schema['type']):
        # Wrong type.
        raise _Violation(path, 'type')
    # A fixed value.
    if 'const' in schema and value != schema['const']:
        # Not the required value.
        raise _Violation(path, 'const')
    # Strings: length and pattern (a skipped data string is checked by length only, and by the decoder later).
    if isinstance(value, (str, DataRef)):
        # Its length in characters (bytes for a DataRef; base64 is ASCII so they agree).
        size = value.length if isinstance(value, DataRef) else len(value)
        # Too short.
        if 'minLength' in schema and size < schema['minLength']:
            # Violation.
            raise _Violation(path, 'minLength')
        # Too long.
        if 'maxLength' in schema and size > schema['maxLength']:
            # Violation.
            raise _Violation(path, 'maxLength')
        # The pattern, for real strings (the base64 alphabet of a DataRef is checked while decoding).
        if 'pattern' in schema and isinstance(value, str) and not _pattern(schema['pattern']).fullmatch(value):
            # Violation.
            raise _Violation(path, 'pattern')
    # Integers: range.
    if isinstance(value, int) and not isinstance(value, bool):
        # Below the minimum.
        if 'minimum' in schema and value < schema['minimum']:
            # Violation.
            raise _Violation(path, 'minimum')
        # Above the maximum.
        if 'maximum' in schema and value > schema['maximum']:
            # Violation.
            raise _Violation(path, 'maximum')
    # Arrays: count and items.
    if isinstance(value, list):
        # Too many items (a count limit: reason too-many).
        if 'maxItems' in schema and len(value) > schema['maxItems']:
            # Violation.
            raise _Violation(path, 'maxItems')
        # Too few.
        if 'minItems' in schema and len(value) < schema['minItems']:
            # Violation.
            raise _Violation(path, 'minItems')
        # Every item against the item schema.
        if 'items' in schema:
            # Walk the items with their index in the path.
            for index, item in enumerate(value):
                # Evaluate one.
                _evaluate(item, schema['items'], path + (index,))
    # Objects: members.
    if isinstance(value, dict):
        # Too many members (a count limit).
        if 'maxProperties' in schema and len(value) > schema['maxProperties']:
            # Violation.
            raise _Violation(path, 'maxProperties')
        # Required members.
        for name in schema.get('required', ()):
            # Missing.
            if name not in value:
                # Violation.
                raise _Violation(path + (name,), 'required')
        # Rules for member names.
        if 'propertyNames' in schema:
            # Each name is a string, so check it against the name schema.
            for name in value:
                # Evaluate the name.
                _evaluate(name, schema['propertyNames'], path + (name,))
        # Known members.
        properties = schema.get('properties', {})
        # Walk the members the schema names; unknown members are allowed on purpose (spec 13).
        for name, item in value.items():
            # Known member: check it.
            if name in properties:
                # Evaluate it.
                _evaluate(item, properties[name], path + (name,))
            # Unknown member in an object with additionalProperties as a schema (the asset pool): check it.
            elif isinstance(schema.get('additionalProperties'), dict):
                # Evaluate it.
                _evaluate(item, schema['additionalProperties'], path + (name,))
    # anyOf: at least one alternative must pass.
    if 'anyOf' in schema:
        # Try each.
        for option in schema['anyOf']:
            # Passing one is enough.
            try:
                # Evaluate.
                _evaluate(value, option, path)
            # This one failed; try the next.
            except _Violation:
                # Continue.
                continue
            # Passed.
            break
        # None passed.
        else:
            # Violation.
            raise _Violation(path, 'anyOf')
    # oneOf: exactly one alternative must pass.
    if 'oneOf' in schema:
        # Count the ones that pass.
        passed = 0
        # Try each.
        for option in schema['oneOf']:
            # Passing counts.
            try:
                # Evaluate.
                _evaluate(value, option, path)
                # One more passed.
                passed += 1
            # Failing is fine.
            except _Violation:
                # Continue.
                continue
        # Not exactly one.
        if passed != 1:
            # Violation.
            raise _Violation(path, 'oneOf')
    # not: the schema must NOT pass (only `not: {required: [...]}` is used).
    if 'not' in schema:
        # If it passes, that is the violation.
        try:
            # Evaluate.
            _evaluate(value, schema['not'], path)
        # It failed, which is what we want.
        except _Violation:
            # Fine.
            pass
        # It passed.
        else:
            # Violation.
            raise _Violation(path, 'not')
    # allOf: every part must pass; the parts here are if/then pairs.
    for part in schema.get('allOf', ()):
        # An if/then pair: when `if` passes, `then` must pass too.
        if 'if' in part:
            # Does the condition hold?
            try:
                # Evaluate it.
                _evaluate(value, part['if'], path)
            # No: the pair does not apply.
            except _Violation:
                # Skip.
                continue
            # Yes: the consequence must hold.
            _evaluate(value, part['then'], path)
        # A plain sub-schema.
        else:
            # Evaluate it.
            _evaluate(value, part, path)


def _check_structure(doc):
    """Check a whole parsed document (version 1.x) and raise MetaRefused for the first fault.

    Order: the structure against the schema (count limits become too-many, a bad file name becomes path-in-name, the
    rest schema-violation), then chapter totals and nesting per entry (too-many, too-deep)."""
    # Evaluate against the root schema.
    try:
        # The root schema is the whole file.
        _evaluate(doc, _schema(), ())
    # A fault: translate the keyword and place into a reason code.
    except _Violation as fault:
        # Count limits.
        if fault.keyword in ('maxItems', 'maxProperties') and not (fault.path and fault.path[-1] == 'mustUnderstand'):
            # Too many.
            raise MetaRefused('too-many', str(fault)) from None
        # A media file name or attachment name that is not a bare name.
        if _is_name_path(fault.path):
            # A path form in a file name.
            raise MetaRefused('path-in-name', str(fault)) from None
        # Everything else.
        raise MetaRefused('schema-violation', str(fault)) from None
    # Per entry: chapter totals and nesting.
    for index, entry in enumerate(doc['entries']):
        # Count chapters and find the deepest nesting with an explicit stack (no recursion).
        total, deepest = _chapter_counts(entry)
        # More than 100,000 in one entry.
        if total > MAX_CHAPTERS:
            # Too many.
            raise MetaRefused('too-many', f'chapters in entry {index}')
        # Nested deeper than 16 levels.
        if deepest > MAX_CHAPTER_DEPTH:
            # Too deep.
            raise MetaRefused('too-deep', f'chapters in entry {index}')


def _is_name_path(path):
    """True when `path` points at media.fileName of an entry or at the name of an attachment."""
    # entries / n / media / fileName
    if len(path) == 4 and path[0] == 'entries' and path[2] == 'media' and path[3] == 'fileName':
        # A media file name.
        return True
    # entries / n / attachments / m / name
    if len(path) == 5 and path[0] == 'entries' and path[2] == 'attachments' and path[4] == 'name':
        # An attachment name.
        return True
    # Anything else.
    return False


def _chapter_counts(entry):
    """(total chapters, deepest nesting) of every edition in an entry. Iterative, so a hostile tree cannot overflow the stack."""
    # Start with every top-level chapter of every edition at depth 1.
    todo = [(chapter, 1) for edition in entry.get('editions', ()) for chapter in edition.get('chapters', ())]
    # Running totals.
    total = deepest = 0
    # Walk the tree.
    while todo:
        # Take one chapter and its depth.
        chapter, depth = todo.pop()
        # Count it.
        total += 1
        # Track the deepest level seen.
        deepest = max(deepest, depth)
        # Queue its children one level down.
        todo.extend((child, depth + 1) for child in chapter.get('children', ()))
    # The two numbers.
    return total, deepest


# ----------------------------------------------------------------------------------------------- types and pictures (spec 11)
# Types a reader accepts, mapped to the group that decides the size ceiling (spec 11.1).
ALLOWED_TYPES = {
    'image/jpeg': 'still', 'image/png': 'still', 'image/webp': 'still', 'image/avif': 'still', 'image/heic': 'still',
    'image/jxl': 'still', 'image/gif': 'still', 'image/tiff': 'still', 'image/svg+xml': 'still',
    'video/mp4': 'animated', 'video/quicktime': 'animated', 'application/pdf': 'pdf',
    'font/ttf': 'other', 'font/otf': 'other', 'font/woff2': 'other', 'text/plain': 'other',
    'application/octet-stream': 'other',
}
# Types allowed only for a picture copied byte for byte from a file (spec 11.1, D-130).
CARRIED_ONLY = frozenset({'image/gif', 'image/tiff'})
# The `origin` values that mean "copied from a file".
CARRIED_ORIGINS = frozenset({'carried', 'kept'})
# image_rules' short format names for the types it limits.
_KIND = {'image/jpeg': 'jpeg', 'image/png': 'png', 'image/webp': 'webp', 'image/avif': 'avif', 'image/heic': 'heic',
         'image/jxl': 'jxl', 'image/gif': 'gif', 'image/tiff': 'tiff'}


def _ftyp(head):
    """The set of brands in an ISO base media `ftyp` box at the start of `head`, and its major brand; None when there is none."""
    # The box type sits at bytes 4 to 8.
    if head[4:8] != b'ftyp':
        # Not an ISO base media file.
        return None
    # The big-endian size of the box.
    size = int.from_bytes(head[:4], 'big')
    # The major brand is bytes 8 to 12; compatible brands follow from byte 16 in groups of four.
    major = bytes(head[8:12])
    # The brand set (same approach as image_rules.sniff).
    brands = {major} | {bytes(head[i:i + 4]) for i in range(16, min(size if size >= 16 else 16, len(head)) - 3, 4)}
    # The major brand and every brand.
    return major, brands


def sniff_bytes(head):
    """(media type, facts) for the first bytes of an item, told from the bytes alone (never the name, spec 11.4).

    `facts` may hold 'animated' (True when the header says so) and 'brand'. The media type is None when nothing matches.
    Input: the first bytes (at least 12 are useful). Pure."""
    # PNG: the 8-byte signature; an acTL chunk with more than one frame marks an animated PNG.
    if head[:8] == b'\x89PNG\r\n\x1a\n':
        # Walk the chunks that fit in the head looking for acTL before IDAT.
        return 'image/png', {'animated': _png_animated(head)}
    # JPEG: FF D8 FF.
    if head[:3] == b'\xff\xd8\xff':
        # A still picture.
        return 'image/jpeg', {}
    # WebP: RIFF, a size, then WEBP; the VP8X chunk's animation flag marks animated art.
    if head[:4] == b'RIFF' and head[8:12] == b'WEBP':
        # The VP8X chunk, when present, starts at byte 12 and its flags byte is at byte 20 (bit 1 = animation).
        return 'image/webp', {'animated': head[12:16] == b'VP8X' and len(head) > 20 and bool(head[20] & 0x02)}
    # JPEG XL: bare codestream or its container signature.
    if head[:2] == b'\xff\x0a' or head[:12] == b'\x00\x00\x00\x0cJXL \r\n\x87\n':
        # A still picture here.
        return 'image/jxl', {}
    # An ISO base media file: AVIF, HEIC, QuickTime or MP4.
    boxed = _ftyp(head)
    # It is one.
    if boxed:
        # Unpack.
        major, brands = boxed
        # AVIF brands win first (AVIF files often also list mif1).
        if brands & image_rules.AVIF_BRANDS:
            # `avis` is the animated brand.
            return 'image/avif', {'animated': b'avis' in brands}
        # HEIC family.
        if brands & image_rules.HEIC_BRANDS:
            # A still picture.
            return 'image/heic', {}
        # A QuickTime movie says so in its major brand.
        if major == b'qt  ':
            # QuickTime.
            return 'video/quicktime', {'animated': True}
        # Any other ISO base media file is treated as MP4.
        return 'video/mp4', {'animated': True}
    # GIF.
    if head[:6] in (b'GIF87a', b'GIF89a'):
        # A still class here (frames are not counted).
        return 'image/gif', {}
    # TIFF byte-order marks.
    if head[:4] in (b'II*\x00', b'MM\x00*'):
        # A still picture.
        return 'image/tiff', {}
    # PDF.
    if head[:5] == b'%PDF-':
        # A booklet.
        return 'application/pdf', {}
    # Fonts: TrueType, OpenType, WOFF2.
    if head[:4] in (b'\x00\x01\x00\x00', b'true'):
        # TrueType.
        return 'font/ttf', {}
    # OpenType with CFF outlines.
    if head[:4] == b'OTTO':
        # OpenType.
        return 'font/otf', {}
    # WOFF2.
    if head[:4] == b'wOF2':
        # Web font.
        return 'font/woff2', {}
    # An SVG is XML text with an svg root; image_rules already knows how to tell (it reads text only).
    text = image_rules._text_head(bytes(head[:65536]))
    # It is text and its first element is svg.
    if text is not None and image_rules._svg_root(text):
        # An SVG drawing.
        return 'image/svg+xml', {}
    # Nothing matched.
    return None, {}


def _png_animated(head):
    """True when a PNG's `acTL` chunk (before the first IDAT) says more than one frame. Reads only chunks inside `head`."""
    # The first chunk starts after the 8-byte signature.
    at = 8
    # Walk the chunks that fit.
    while at + 8 <= len(head):
        # Chunk length and type.
        length, kind = struct.unpack('>I4s', bytes(head[at:at + 8]))
        # The animation control chunk: the first four bytes are the frame count.
        if kind == b'acTL':
            # Not enough bytes in the head to read the count: call it still (the stricter ceiling).
            if at + 12 > len(head):
                # Treat as still.
                return False
            # The number of frames.
            return struct.unpack('>I', bytes(head[at + 8:at + 12]))[0] > 1
        # Pixel data begins: acTL must come before it.
        if kind == b'IDAT':
            # Not animated.
            return False
        # Jump over the chunk (length, type, data, CRC).
        at += 12 + length
    # Ran out of head: call it still.
    return False


def png_header(head):
    """(width, height, colour type, interlace) from a PNG's IHDR chunk, or None when the head has no IHDR."""
    # IHDR is always first: 8 signature bytes, 4 length, 4 type, then 13 bytes of data.
    if len(head) < 29 or head[12:16] != b'IHDR':
        # Not usable.
        return None
    # Width and height are big-endian 32-bit numbers at bytes 16 and 20; colour type is byte 25, interlace byte 28.
    width, height = struct.unpack('>II', bytes(head[16:24]))
    # The four facts.
    return width, height, head[25], head[28]


def jpeg_size(data):
    """(width, height) from a JPEG's first start-of-frame marker, or None. Walks the marker segments; never decodes pixels."""
    # Skip the SOI marker.
    at = 2
    # Walk the segments.
    while at + 4 <= len(data):
        # Every segment starts with FF.
        if data[at] != 0xFF:
            # Out of step: stop.
            return None
        # The marker byte.
        marker = data[at + 1]
        # Fill bytes.
        if marker == 0xFF:
            # Step one byte.
            at += 1
            # Continue.
            continue
        # Markers without a length (SOI, TEM, RSTn).
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            # Two bytes.
            at += 2
            # Continue.
            continue
        # The segment length includes its own two bytes.
        length = int.from_bytes(data[at + 2:at + 4], 'big')
        # A start-of-frame marker (not DHT C4, JPG C8, DAC CC).
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            # Height then width, 16 bits each, after the precision byte.
            if at + 9 > len(data):
                # Cut off.
                return None
            # Unpack height and width.
            height, width = struct.unpack('>HH', bytes(data[at + 5:at + 9]))
            # The two numbers.
            return width, height
        # A bad length.
        if length < 2:
            # Stop.
            return None
        # Next segment.
        at += 2 + length
    # No frame header found.
    return None


def webp_size(head):
    """(width, height) from a WebP's first chunk (VP8 lossy, VP8L lossless or VP8X extended), or None."""
    # The first chunk starts at byte 12.
    kind = head[12:16]
    # Extended: 24-bit width-1 at byte 24, height-1 at byte 27, little-endian.
    if kind == b'VP8X' and len(head) >= 30:
        # Width and height.
        return int.from_bytes(head[24:27], 'little') + 1, int.from_bytes(head[27:30], 'little') + 1
    # Lossless: a signature byte 0x2F then 14 bits of width-1 and 14 bits of height-1.
    if kind == b'VP8L' and len(head) >= 25 and head[20] == 0x2F:
        # Pack the four bytes after the signature into one little-endian number.
        bits = int.from_bytes(head[21:25], 'little')
        # The low 14 bits are width-1, the next 14 height-1.
        return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    # Lossy: after the frame tag (3 bytes) and the start code 9D 01 2A, two 14-bit numbers.
    if kind == b'VP8 ' and len(head) >= 30 and head[23:26] == b'\x9d\x01\x2a':
        # Width and height, little-endian, low 14 bits.
        return int.from_bytes(head[26:28], 'little') & 0x3FFF, int.from_bytes(head[28:30], 'little') & 0x3FFF
    # Not parsable here.
    return None


def gif_size(head):
    """(width, height) from a GIF's logical screen descriptor, or None."""
    # Bytes 6 to 10 hold width and height as little-endian 16-bit numbers.
    if len(head) < 10:
        # Too short.
        return None
    # Unpack them.
    return struct.unpack('<HH', bytes(head[6:10]))


def picture_size(mime, data):
    """(width, height, colour type or None, interlace or None) for the picture types whose headers are read here, else None."""
    # PNG.
    if mime == 'image/png':
        # IHDR facts.
        found = png_header(data)
        # Rearrange to the common shape.
        return found if found is None else (found[0], found[1], found[2], found[3])
    # JPEG.
    if mime == 'image/jpeg':
        # Frame header.
        found = jpeg_size(data)
        # Add the empty colour facts.
        return None if found is None else (found[0], found[1], None, None)
    # WebP.
    if mime == 'image/webp':
        # First chunk.
        found = webp_size(data)
        # Add the empty colour facts.
        return None if found is None else (found[0], found[1], None, None)
    # GIF.
    if mime == 'image/gif':
        # Screen descriptor.
        found = gif_size(data)
        # Add the empty colour facts.
        return None if found is None else (found[0], found[1], None, None)
    # AVIF, HEIC, JPEG XL and TIFF sizes are not read here; the picture reader in its own process checks them (D-131).
    return None


def check_picture_header(mime, data):
    """Apply the header limits of D-129 (image_rules.check_header) to a picture's first bytes; return (width, height) or None.

    Raises ItemRefused('picture-too-large') for a picture over the limits and ItemRefused('type-mismatch') for a header
    that makes no sense (a size of zero). A picture whose size this module cannot read is left to the picture reader."""
    # Read the size from the header.
    found = picture_size(mime, data)
    # Not readable here.
    if found is None:
        # PNG without IHDR or a JPEG with no frame header is damaged; other kinds are checked later.
        if mime in ('image/png', 'image/jpeg', 'image/webp', 'image/gif'):
            # The header is wrong.
            raise ItemRefused('type-mismatch', 'picture header unreadable')
        # Left to the picture reader.
        return None
    # Unpack.
    width, height, colour, interlace = found
    # image_rules.check_header raises PictureRefused for a size of zero or one over the limits.
    try:
        # `path` is None, so a palette PNG is handled below.
        image_rules.check_header({'width': width, 'height': height}, _KIND[mime])
    # Over the limits.
    except image_rules.PictureRefused:
        # Zero or negative sizes mean the header is wrong; the rest are too large.
        raise ItemRefused('picture-too-large' if width > 0 and height > 0 else 'type-mismatch') from None
    # A palette or interlaced PNG is decoded whole, so it has the lowest pixel limit.
    if mime == 'image/png' and (colour == 3 or interlace == 1) and width * height > image_rules.MAX_PALETTE_PIXELS:
        # Over it.
        raise ItemRefused('picture-too-large')
    # The size.
    return width, height


def size_class_of(mime, animated=False, role=None):
    """'still', 'animated', 'pdf' or 'other' for an item (spec 15.1). A `cover-animated` picture is always animated art."""
    # The base class from the type table.
    base = ALLOWED_TYPES.get(mime, 'other')
    # Animated art (moving image, video, or a role that says so).
    if base == 'animated' or (base == 'still' and (animated or role == 'cover-animated')):
        # The animated ceiling.
        return 'animated'
    # Otherwise the table's class.
    return base


# ----------------------------------------------------------------------------------------------- the manifest
class Facts:
    """What a successfully checked item turned out to be."""

    # Plain record.
    __slots__ = ('mime', 'bytes', 'digest', 'size_class', 'width', 'height', 'animated', 'data')

    # Fills every slot from the keyword arguments; a slot not given becomes None. Used so a checker can return only the facts it learned.
    def __init__(self, **found):
        # Fill every slot from the keyword arguments (missing ones are None).
        for name in self.__slots__:
            # Set it.
            setattr(self, name, found.get(name))


class Match:
    """The outcome of choosing the entry for one media file (spec 6.3)."""

    # Plain record.
    __slots__ = ('result', 'entry', 'notes', 'detail')

    # Records the result of choosing an entry for a media file. Inputs: `result` (one of the five words in the comment below),
    # the chosen entry or None, any visible notes, and the detail text for notes that need it.
    def __init__(self, result, entry=None, notes=(), detail=None):
        # 'use', 'conflict', 'same-content', 'stale' or 'none'.
        self.result = result
        # The chosen entry (a dict from the manifest), or None.
        self.entry = entry
        # Visible notes: 'entries-conflict', 'entries-differ', 'name-differs'.
        self.notes = list(notes)
        # What differs, for the note's text: {'entries-differ': [(file name, [what ...]), ...]}.
        self.detail = detail or {}


class Manifest:
    """A manifest read from disk: the parsed document, its checksum, and the open file its asset data is read from.

    Use `open_manifest` to make one and `close` (or a with-statement) to release the file. `read_only` is None for a file
    that may be written, or the reason ('newer-major', 'must-understand') when it may only be looked at."""

    # Stores everything read from disk. Inputs: the path, the parsed document, the entry spans, the source object, the file size,
    # the read-only reason (None when writable) and the open file the asset data is read from.
    def __init__(self, path, doc, spans, source, size, read_only, file):
        # Where it was read from (for messages and the rewrite).
        self.path = path
        # The parsed document; asset data are DataRef objects.
        self.doc = doc
        # (start, end) file offsets of every entry object, for byte-for-byte copying.
        self.entry_spans = spans
        # Size of the file when it was read.
        self.size = size
        # SHA-256 of the bytes read, as hex (spec 17.5).
        self.sha256 = source.digest.hexdigest()
        # None, 'newer-major' or 'must-understand'.
        self.read_only = read_only
        # The open file object.
        self._file = file

    # -- lifecycle
    def close(self):
        """Close the file; safe to call twice."""
        # Close only when open.
        if self._file is not None:
            # Release the descriptor.
            self._file.close()
            # Remember it is closed.
            self._file = None

    # with-statement entry: returns the manifest itself so `with open_manifest(...) as manifest:` works.
    def __enter__(self):
        # with-statement support.
        return self

    # with-statement exit: closes the file even when an error was raised inside the block. The exception arguments are ignored (so it is never suppressed).
    def __exit__(self, *_):
        # Always release the file.
        self.close()

    # -- the chapter-analysis block (spec 13.5)
    def analysis_block(self, identity):
        """The chapter-analysis block kept in the entry for the media file `identity` (spec 13.5), as a dict.

        {'state': one of 'none' (no entry for this file, or no block in it), 'conflict' (two entries claim the file), 'stale' (the
        entry describes another version of the file), 'found' (a block of a shape this version knows) or 'unreadable' (an
        extension of a shape or version this version does not know), 'block': the text or None, 'version': the extension's
        version or None}. The block text is NOT opened here: that is the bundled helper's job (D-389), and what it holds is
        untrusted input like everything else in the file (D-257)."""
        # The answer when there is nothing to use.
        nothing = {'state': 'none', 'block': None, 'version': None}
        # Choose the entry the same way every reader does (spec 6.3).
        match = self.match(identity)
        # Two entries claim the file: use none.
        if match.result == 'conflict':
            # Say so.
            return dict(nothing, state='conflict')
        # An entry for another version of the file contributes nothing.
        if match.result == 'stale':
            # Say so.
            return dict(nothing, state='stale')
        # No entry for this file (or only a same-content offer, which is never applied by itself).
        if match.result != 'use':
            # Nothing to use.
            return nothing
        # The entry's extensions, when it has them.
        extensions = match.entry.get('extensions')
        # The record under the analysis key.
        record = extensions.get(ANALYSIS_EXTENSION) if isinstance(extensions, dict) else None
        # No block.
        if record is None:
            # Nothing to use.
            return nothing
        # A record of a shape this version does not know is reported, never used and never changed.
        version = record.get('version') if isinstance(record, dict) else None
        # The block text must be a string within the size bound (256 KiB of block is 349,528 characters of base64 text).
        text = record.get('block') if isinstance(record, dict) else None
        # Bad shape, a newer version or an over-long text.
        if not isinstance(text, str) or version != 1 or isinstance(version, bool) or len(text) > ANALYSIS_TEXT_LIMIT:
            # Unreadable, but kept.
            return {'state': 'unreadable', 'block': None, 'version': version if isinstance(version, int) else None}
        # A block to open.
        return {'state': 'found', 'block': text, 'version': version}

    # -- plain views
    @property
    def entries(self):
        """The list of entry dicts (empty for a read-only file whose entries this version cannot rely on)."""
        # A newer major version's entries may mean something else: show none.
        if self.read_only == 'newer-major':
            # Nothing usable.
            return []
        # The entries of a version 1 file.
        return self.doc.get('entries', [])

    @property
    def assets(self):
        """The asset pool: digest key to record."""
        # Absent means empty.
        return self.doc.get('assets') or {}

    def display_names(self):
        """For a newer-major file: [(generator app, file name)] that may be shown to say which app wrote it (spec 5.2)."""
        # Collect safely: every access is checked, because nothing in this file is trusted.
        names = []
        # The generator, if it is shaped as expected.
        generator = self.doc.get('generator')
        # The app name.
        app = generator.get('app') if isinstance(generator, dict) else None
        # Each entry's media file name.
        for entry in self.doc.get('entries') or []:
            # Only when the shape is as expected.
            media = entry.get('media') if isinstance(entry, dict) else None
            # The name.
            name = media.get('fileName') if isinstance(media, dict) else None
            # Keep strings only.
            if isinstance(name, str):
                # Both, escaped for display.
                names.append((escape_text(app or '', 128), escape_text(name, 255)))
        # The list.
        return names

    # -- items
    def references(self):
        """[(asset key, where, origin)] for every reference to an asset made by an entry: pictures, attachments, tag values and losses."""
        # Collect them all.
        found = []
        # Each entry in turn.
        for number, entry in enumerate(self.entries):
            # Pictures: the asset, and for animated art its still.
            for index, picture in enumerate(entry.get('pictures', ())):
                # The picture's own bytes.
                found.append((picture['asset'], f'entries/{number}/pictures/{index}', picture.get('origin')))
                # The still of an animated cover.
                if 'still' in picture:
                    # Same origin rule.
                    found.append((picture['still'], f'entries/{number}/pictures/{index}/still', picture.get('origin')))
            # Attachments.
            for index, attachment in enumerate(entry.get('attachments', ())):
                # The item's bytes.
                found.append((attachment['asset'], f'entries/{number}/attachments/{index}', attachment.get('origin')))
            # Tags whose value is binary, and tags scoped to an attachment.
            for index, tag in enumerate(entry.get('tags', ())):
                # Binary values.
                for value in tag['values']:
                    # `asset` replaces `text` for binary values.
                    if 'asset' in value:
                        # No origin for tag values.
                        found.append((value['asset'], f'entries/{number}/tags/{index}', None))
                # A tag about an attachment.
                if 'asset' in tag['scope']:
                    # The attachment's asset.
                    found.append((tag['scope']['asset'], f'entries/{number}/tags/{index}/scope', None))
            # Losses name the asset that holds the only copy.
            for index, loss in enumerate(entry.get('losses', ())):
                # Only some losses have one.
                if 'asset' in loss:
                    # Reference.
                    found.append((loss['asset'], f'entries/{number}/losses/{index}', None))
        # The list.
        return found

    def _chunks(self, data, first=None):
        """Yield the characters of an asset's `data` as bytes chunks of at most DECODE_CHARS (HEAD_CHARS for the first)."""
        # Text held in memory (a document built by hand).
        if isinstance(data, str):
            # ASCII only: anything else is refused by the strict decoder later.
            raw = data.encode('utf-8')
            # Cut into chunks.
            at = 0
            # Loop over the text.
            while at < len(raw):
                # The first chunk is small so the type can be judged early.
                size = first if (at == 0 and first) else DECODE_CHARS
                # Yield a piece.
                yield raw[at:at + size]
                # Advance.
                at += size
            # Done.
            return
        # A reference into the file: read it piece by piece.
        remaining = data.length
        # Position at the start of the data.
        self._file.seek(data.offset)
        # Is this the first read?
        initial = True
        # Loop until all of it has been read.
        while remaining > 0:
            # The first read is small; later ones are large (multiples of 4 characters).
            size = min(remaining, first if (initial and first) else DECODE_CHARS)
            # Read.
            piece = self._file.read(size)
            # The file ended early (it shrank while open).
            if len(piece) != size:
                # Treat as damaged.
                raise ItemRefused('size-mismatch', 'the file is shorter than it was')
            # Count it.
            remaining -= size
            # Not the first any more.
            initial = False
            # Hand it over.
            yield piece

    def check_asset(self, key, origins=(), limits=CEILINGS, keep=False):
        """Verify ONE item completely and return its Facts, or raise ItemRefused with the reason (spec 11, 16.5).

        Steps: the item exists and is not external; its claimed type is on the allow-list; the data length fits the claimed
        byte count; the first bytes give the real type, which must equal the claim; the size class ceiling is applied
        before the rest is read; the data is decoded strictly in chunks and hashed; length and SHA-256 are compared; the
        picture header limits of D-129 are applied. `origins` are the `origin` values of the pictures that use the item
        (GIF and TIFF need 'carried' or 'kept'). With keep=True, Facts.data holds the decoded bytes (only sensible for
        small items); otherwise nothing is kept, so memory stays at one chunk plus a still picture."""
        # The record, if there is one.
        record = self.assets.get(key)
        # A reference to nothing.
        if record is None:
            # Missing.
            raise ItemRefused('missing-asset', key)
        # The reserved external form is never followed.
        if 'external' in record:
            # Unavailable.
            raise ItemRefused('external-not-supported')
        # The claimed type must be on the allow-list.
        claimed = record['type']
        # Not allowed.
        if claimed not in ALLOWED_TYPES:
            # Refuse the item.
            raise ItemRefused('type-not-allowed', claimed)
        # GIF and TIFF only for pictures copied from a file.
        if claimed in CARRIED_ONLY and not (origins and all(origin in CARRIED_ORIGINS for origin in origins)):
            # Not allowed here.
            raise ItemRefused('type-not-allowed', claimed)
        # The data string: a reference, or text.
        data = record.get('data')
        # No data and no external form: the schema would have refused; guard anyway.
        if data is None:
            # Missing data.
            raise ItemRefused('bad-base64', 'no data')
        # The number of characters.
        length = data.length if isinstance(data, DataRef) else len(data)
        # The claimed byte count.
        claimed_bytes = record['bytes']
        # The ceiling of any class bounds what is read at all; an item beyond the largest ceiling is refused at once.
        if claimed_bytes > max(limits.animated, limits.other, limits.pdf, limits.still):
            # Too large for every class.
            raise ItemRefused('item-too-large')
        # Running state of the decode.
        digest = hashlib.sha256()
        # Decoded length so far.
        count = 0
        # A UTF-8 decoder for text items.
        text_decoder = codecs.getincrementaldecoder('utf-8')()
        # The first decoded bytes, for the type and header.
        head = b''
        # Decoded pieces kept for still pictures (the header check may need bytes beyond the first chunk) or on request.
        kept = []
        # What the real type is, once known.
        mime = None
        # The size class, once known.
        size_class = None
        # Facts from the first bytes.
        sniffed = {}
        # Whether the data can still end (padding is only legal at the very end).
        position = 0
        # Walk the chunks.
        for piece in self._chunks(data, first=HEAD_CHARS):
            # Where this piece ends in the data.
            position += len(piece)
            # Decode strictly: only the base64 alphabet, padding only at the end.
            try:
                # validate=True rejects characters outside the alphabet and misplaced padding.
                raw = base64.b64decode(piece, validate=True)
            # Not base64.
            except (binascii.Error, ValueError):
                # Refuse the item.
                raise ItemRefused('bad-base64') from None
            # The last piece must be the canonical encoding of what it decodes to (no stray bits in the padding).
            if position == length and base64.b64encode(raw) != piece:
                # Not canonical.
                raise ItemRefused('bad-base64', 'non-canonical')
            # On the first piece, decide the real type and the size class before reading more.
            if mime is None:
                # The base64 text must be exactly 4 * ceil(bytes / 3) characters (spec 11.2). It is checked here, after the
                # first piece proved to be plain base64 (so a bad character is reported as bad-base64) and before the rest is read.
                if length != 4 * ((claimed_bytes + 2) // 3):
                    # The sizes disagree.
                    raise ItemRefused('size-mismatch', 'data length')
                # Keep the head.
                head = raw
                # Tell the type from the bytes.
                real, sniffed = sniff_bytes(head)
                # A claim of octet-stream is accepted for anything; any other claim must equal the real type.
                if claimed != 'application/octet-stream' and claimed != 'text/plain' and real != claimed:
                    # The bytes are not what they say.
                    raise ItemRefused('type-mismatch', f'claimed {claimed}')
                # A plain text item has no signature; it is checked as a whole below.
                mime = claimed
                # Which ceiling applies.
                size_class = size_class_of(mime, bool(sniffed.get('animated')))
                # Over the ceiling of its class: refuse before reading the rest.
                if claimed_bytes > limits.for_class(size_class):
                    # Too large.
                    raise ItemRefused('item-too-large')
                # A PNG, WebP or GIF header gives its size at once: apply the picture limits early.
                if mime in ('image/png', 'image/webp', 'image/gif'):
                    # May raise picture-too-large.
                    check_picture_header(mime, head)
            # Hash the decoded bytes.
            digest.update(raw)
            # Count them.
            count += len(raw)
            # Never decode more than was claimed.
            if count > claimed_bytes:
                # The data holds more than it says.
                raise ItemRefused('size-mismatch', 'more data than bytes')
            # A text item: every byte must be valid UTF-8, strictly.
            if claimed == 'text/plain':
                # Incremental decoding handles characters split between chunks.
                try:
                    # Decode (not final until the end).
                    text_decoder.decode(raw, final=position == length)
                # Not UTF-8.
                except UnicodeDecodeError:
                    # The bytes are not text.
                    raise ItemRefused('type-mismatch', 'not UTF-8 text') from None
            # Keep pieces for a still picture header check or for the caller.
            if keep or size_class == 'still':
                # Memory: a still is at most 50 MB.
                kept.append(raw)
        # The decoded length must equal the claim.
        if count != claimed_bytes:
            # Different.
            raise ItemRefused('size-mismatch', 'decoded length')
        # The SHA-256 must be the key.
        if 'sha256:' + digest.hexdigest() != key:
            # Not what the key says it is.
            raise ItemRefused('digest-mismatch')
        # The picture header limits and the claims of size.
        width = height = None
        # Only for pictures this module can read.
        if claimed in _KIND:
            # Join the pieces (a still is at most 50 MB).
            body = kept[0] if len(kept) == 1 else b''.join(kept)
            # Apply D-129's limits to the header (a JPEG's size may sit after the first chunk).
            size = check_picture_header(claimed, body if body else head)
            # A size was read.
            if size:
                # Unpack.
                width, height = size
                # The claims must agree with the header.
                if ('width' in record and record['width'] != width) or ('height' in record and record['height'] != height):
                    # The claim is wrong.
                    raise ItemRefused('type-mismatch', 'claimed picture size')
        # SVG is not used by this reader: it is only ever drawn after the allow-list cleaner (D-132), which runs with the picture reader.
        if claimed == 'image/svg+xml':
            # Unavailable here.
            raise ItemRefused('svg-not-supported')
        # The result.
        return Facts(mime=mime, bytes=count, digest=key, size_class=size_class, width=width, height=height,
                     animated=bool(sniffed.get('animated')), data=(kept[0] if len(kept) == 1 else b''.join(kept)) if keep else None)

    def read_asset(self, key, origins=(), limits=CEILINGS):
        """The verified decoded bytes of one item. Raises ItemRefused. Holds the whole item in memory, so use it for small items."""
        # Verify and keep.
        return self.check_asset(key, origins, limits, keep=True).data

    def item_report(self, limits=CEILINGS):
        """Check every reference and every asset, one asset at a time. Returns [(where, key, reason)] for each fault.

        An asset that nothing refers to is still checked (reported with where='assets'). Never raises for a bad item."""
        # Faults found.
        problems = []
        # Which origins refer to each key.
        origins = {}
        # Walk all references.
        for key, where, origin in self.references():
            # A reference to nothing.
            if key not in self.assets:
                # Report it.
                problems.append((where, key, 'missing-asset'))
            # Remember the origin of the user.
            origins.setdefault(key, []).append(origin)
        # Check every asset once.
        for key in self.assets:
            # Verify it.
            try:
                # Facts are not kept.
                self.check_asset(key, origins.get(key, ()), limits)
            # Refused item.
            except ItemRefused as refused:
                # Report with its reason.
                problems.append(('assets', key, refused.reason))
        # The list.
        return problems

    # -- matching entries to a media file
    def match(self, media, folder_names=()):
        """Choose the entry for one media file (spec 6.3). `media` is an identity dict (fileName, container, sizeBytes,
        durationNs, fingerprint, optional sha256 and contentDigest). `folder_names` are the names present in the folder,
        used for the 'entries differ' note (spec 6.5). Returns a Match."""
        # Sort every entry into its group.
        same, content, stale = [], [], []
        # Look at each entry.
        for entry in self.entries:
            # The entry's identity.
            other = entry['media']
            # Rule 1: same file.
            if _same_file(other, media):
                # Group it.
                same.append(entry)
            # Rule 2: same content in another wrapper.
            elif _same_content(other, media):
                # Group it.
                content.append(entry)
            # Rule 3: same name and container but other bytes.
            elif (_nfc(other['fileName']) == _nfc(media['fileName']) and other['container'] == media['container']):
                # Group it.
                stale.append(entry)
        # Two or more claim the file: use none.
        if len(same) > 1:
            # Conflict.
            return Match('conflict', None, ['entries-conflict'])
        # Exactly one: use it, and look for notes.
        if len(same) == 1:
            # The chosen entry.
            chosen = same[0]
            # Notes.
            notes, detail = [], {}
            # Other entries whose media files are present in the folder.
            present = {_nfc(name) for name in folder_names}
            # Compare with each such entry.
            differing = []
            # Look at each other entry.
            for entry in self.entries:
                # Not itself, and only files that exist beside the media.
                if entry is not chosen and _nfc(entry['media']['fileName']) in present:
                    # What differs.
                    found = _differences(chosen, entry)
                    # Something does.
                    if found:
                        # Remember file and what.
                        differing.append((entry['media']['fileName'], found))
            # Add the note.
            if differing:
                # Information only.
                notes.append('entries-differ')
                # The detail for the text.
                detail['entries-differ'] = differing
            # A copied or renamed file is still the same file; say so.
            if _nfc(chosen['media']['fileName']) != _nfc(media['fileName']):
                # The name differs.
                notes.append('name-differs')
            # Use it.
            return Match('use', chosen, notes, detail)
        # None is the same file, but one holds the same content: offer it.
        if content:
            # Rule 2 applies.
            return Match('same-content', content[0])
        # Same name and container, other bytes.
        if stale:
            # Nothing is applied.
            return Match('stale', stale[0])
        # No entry describes this file.
        return Match('none')


def _nfc(text):
    """A file name in Unicode normalisation form C, because macOS may store a name decomposed (spec 3.6)."""
    # Normalise.
    return unicodedata.normalize('NFC', text)


def _same_file(a, b):
    """Spec 6.3 rule 1: container, size and fingerprint equal, durations within 1 ms, and sha256 equal when both have one."""
    # Container and size.
    if a['container'] != b['container'] or a['sizeBytes'] != b['sizeBytes']:
        # Different.
        return False
    # The fingerprint: algorithm and value only (a later version may add members, which must not make equal files differ).
    if a['fingerprint']['algorithm'] != b['fingerprint']['algorithm'] or a['fingerprint']['value'] != b['fingerprint']['value']:
        # Different bytes at the ends of the file.
        return False
    # Durations: both unknown, or within 1,000,000 ns (different probes round differently).
    first, second = a['durationNs'], b['durationNs']
    # One known and one not.
    if (first is None) != (second is None):
        # Different.
        return False
    # Both known and too far apart.
    if first is not None and abs(first - second) > 1_000_000:
        # Different.
        return False
    # The whole-file digest, when both sides state one.
    if 'sha256' in a and 'sha256' in b and a['sha256'] != b['sha256']:
        # Different.
        return False
    # The same file.
    return True


def _same_content(a, b):
    """Spec 6.3 rule 2: both have a contentDigest with the same algorithm name and the same value."""
    # Both must state one.
    if 'contentDigest' not in a or 'contentDigest' not in b:
        # Cannot say.
        return False
    # Equal algorithm and value (a dict comparison does both).
    return a['contentDigest'] == b['contentDigest']


def _differences(first, second):
    """What differs between two entries (spec 6.5): file-level tags with the same name and standard, the default
    edition's chapter start times and first names, and the cover-front assets. Returns a list of short labels."""
    # Collected labels.
    found = []
    # File-level tags keyed by name (ignoring case and the standard), valued by their list of texts.
    # NOTE: spec 6.5 says "the same name and standard", but an MKV entry says `matroska` and an MP4 entry `mp4-ilst`,
    # so by that wording two entries for the same title in two containers could never be compared. Name only is used (reported on #406).
    def file_tags(entry):
        # The dict for one entry: lower-cased name to (shown name, values).
        table = {}
        # Each tag.
        for tag in entry.get('tags', ()):
            # Only file-scoped ones.
            if tag['scope']['kind'] == 'file':
                # Compare the values as a list of (text or asset, language).
                table[tag['name'].casefold()] = (tag['name'], [(v.get('text', v.get('asset')), v.get('language')) for v in tag['values']])
        # The table.
        return table
    # Build both tables.
    one, two = file_tags(first), file_tags(second)
    # Tags present in both with different values.
    for key in sorted(set(one) & set(two)):
        # Different values.
        if one[key][1] != two[key][1]:
            # Name the tag as the first entry spells it.
            found.append(one[key][0])
    # The default edition's chapters: start times and first names of the top-level chapters.
    def chapter_view(entry):
        # The default edition, else the first.
        editions = entry.get('editions', ())
        # None at all.
        if not editions:
            # Nothing to compare.
            return None
        # Prefer the default one.
        edition = next((e for e in editions if e.get('default')), editions[0])
        # Start time and first name of each chapter.
        return [(c['start'], (c.get('names') or [{}])[0].get('name')) for c in edition['chapters']]
    # Both views.
    view_one, view_two = chapter_view(first), chapter_view(second)
    # Both have chapters and they differ.
    if view_one is not None and view_two is not None and view_one != view_two:
        # Say so.
        found.append('chapters')
    # The front covers.
    def covers(entry):
        # The assets of cover-front pictures.
        return {p['asset'] for p in entry.get('pictures', ()) if p['role'] == 'cover-front'}
    # Both have front covers and the sets differ.
    if covers(first) and covers(second) and covers(first) != covers(second):
        # Say so.
        found.append('cover')
    # The labels.
    return found


# ----------------------------------------------------------------------------------------------- opening a file
def open_manifest(path, limits=CEILINGS):
    """Open, parse and check a .meedyameta file. Returns a Manifest (use it as a context manager), or raises MetaRefused.

    Safety (spec 16): the final path component is never followed if it is a link (O_NOFOLLOW); the open does not block on a
    FIFO (O_NONBLOCK); only a regular file is read; the size is checked against the ceiling before any byte is read; reading
    never goes past the ceiling plus one byte. A missing file raises FileNotFoundError (that is not a refusal: there is
    simply no manifest), and a file the person may not read raises PermissionError. Nothing is written, ever."""
    # Open without following a link and without blocking.
    try:
        # O_CLOEXEC keeps the descriptor out of child processes.
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, 'O_CLOEXEC', 0))
    # A symbolic link (ELOOP) or a device that cannot be opened this way (ENXIO): refused as not a regular file.
    except OSError as error:
        # ELOOP is what O_NOFOLLOW reports for a link; EMLINK on some systems.
        if error.errno in (errno.ELOOP, errno.EMLINK, errno.ENXIO):
            # Not a regular file.
            raise MetaRefused('not-regular-file') from None
        # Anything else (missing, permission) is the caller's to handle.
        raise
    # From here, close the descriptor on any failure.
    try:
        # What it is.
        info = os.fstat(descriptor)
        # Only regular files.
        if not stat.S_ISREG(info.st_mode):
            # A folder, FIFO, device or socket.
            raise MetaRefused('not-regular-file')
        # Over the ceiling: refuse from the size alone.
        if info.st_size > limits.file:
            # Too large.
            raise MetaRefused('too-large')
        # A buffered-off file object for reading.
        file = os.fdopen(descriptor, 'rb', buffering=0)
    # Any failure: release the descriptor and pass the error on.
    except BaseException:
        # Close it.
        os.close(descriptor)
        # Re-raise.
        raise
    # The descriptor now belongs to `file`.
    try:
        # A reader that gives up must close the file too.
        source = _Source(file, limits.file)
        # Parse the whole document (asset data are skipped).
        doc, spans, _ = _parse(source)
        # It must be an object whose `format` is meedyameta.
        if not isinstance(doc, dict) or doc.get('format') != 'meedyameta':
            # Not our file.
            raise MetaRefused('not-meedyameta')
        # The version is a "MAJOR.MINOR" string.
        version = doc.get('schemaVersion')
        # Check the shape with the schema's own pattern.
        if not isinstance(version, str) or not _pattern(_schema()['properties']['schemaVersion']['pattern']).fullmatch(version):
            # Wrong.
            raise MetaRefused('schema-violation', 'schemaVersion')
        # The major number.
        major = int(version.split('.')[0])
        # What kind of use is allowed.
        read_only = None
        # A newer major version: read-only, and nothing else about it is checked or used (spec 5.2).
        if major > 1:
            # Read-only.
            read_only = 'newer-major'
        else:
            # A version 1 file: the full structure check.
            _check_structure(doc)
            # `mustUnderstand` names something this reader does not know (version 1.0 defines no names).
            if doc.get('mustUnderstand'):
                # Read-only.
                read_only = 'must-understand'
        # Build the result; it owns the open file from now on.
        return Manifest(str(path), doc, spans, source, info.st_size, read_only, file)
    # Any failure: close the file.
    except BaseException:
        # Release it.
        file.close()
        # Re-raise.
        raise


# ----------------------------------------------------------------------------------------------- names and fingerprints
def manifest_name(media_file_name):
    """The name of the manifest for a media file: the name without its ending, plus `.meedyameta` (spec 4.1).

    The ending is the part from the last dot, unless that dot is the first character. `Concert.mkv` -> `Concert.meedyameta`,
    `Concert.2024.mkv` -> `Concert.2024.meedyameta`, `Concert` -> `Concert.meedyameta`, `.hidden` -> `.hidden.meedyameta`."""
    # The last dot.
    dot = media_file_name.rfind('.')
    # A first-character dot is not an ending.
    stem = media_file_name if dot <= 0 else media_file_name[:dot]
    # Add the new ending.
    return stem + '.meedyameta'


def fingerprint_file(path):
    """The `sha256-ht4m` fingerprint of a media file (spec 14.2): SHA-256 over the size as an unsigned 64-bit big-endian
    number, then the whole file when it is 8 MiB or smaller, otherwise its first 4 MiB and its last 4 MiB. Reads at most 8 MiB.

    Input: a path. Output: 64 lower-case hex digits. Raises OSError when the file cannot be read."""
    # Four mebibytes.
    part = 4 * 1024 * 1024
    # Open for reading.
    with open(path, 'rb') as file:
        # The size, from the open file so it matches what is read.
        size = os.fstat(file.fileno()).st_size
        # The size is hashed first, as 8 bytes big-endian.
        digest = hashlib.sha256(struct.pack('>Q', size))
        # A small file is hashed whole.
        if size <= 2 * part:
            # Read it all (at most 8 MiB).
            digest.update(file.read())
        # A large file: first and last 4 MiB.
        else:
            # The start.
            digest.update(file.read(part))
            # Jump to the last 4 MiB.
            file.seek(size - part)
            # The end.
            digest.update(file.read(part))
    # Lower-case hex.
    return digest.hexdigest()
