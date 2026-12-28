# Picture rules: what pictures are accepted, how big they may be, and how they are read (D-129 to D-133).
# Copyright © 2026 MWBM Partners. All rights reserved.
# How the file fits the project: it is the one gatekeeper for every picture file the person chooses. It is imported by
# chapter_pictures.py, library_metadata.py, loss_items.py, svg_clean.py and remux_helper.py. The actual decoding is done by
# the separate helper program ImagePrepare (src/apple/image_prepare.swift), run as its own process so that a damaged or hostile
# picture can only hurt that process. svg_clean.py imports this module at the top, so this module imports svg_clean and
# chapter_pictures only inside the functions that need them (a circular import would otherwise be possible).
# Main entry points: prepare (any chosen picture to a JPEG or PNG), read_header (checks only), front_cover (a cover to embed),
# convert_carried_cover and predict_carried_cover (a picture already inside a media file), strip_private and
# strip_png_private (remove location and serial numbers), bars_offer (black-bar crop offer) and the refusal text builders.
# Decisions: D-129 (size limits), D-130 (accepted formats), D-131 (what is kept byte for byte), D-132 (SVG), D-133 (black bars).
"""Packages IL1 and IL2 of docs/plans/image-limits-and-conversion.md; the rule numbers IR-n are that plan's section 4.

This is the one place that knows the picture formats, the size limits and the refusal texts. Every picture file the person
chooses (a chapter picture, a poster, a cover) goes through `prepare`, which

  1. checks the file size and recognises the format by the file's first bytes, never by its name (IR-2),
  2. asks the helper `ImagePrepare` (its own process, src/apple/image_prepare.swift) for the picture's header only, and refuses an
     over-large picture before anything is decoded (IR-4),
  3. has the helper shrink the picture WHILE decoding it, turn it, flatten transparency onto black and write a JPEG or PNG
     (IR-5 to IR-10), so that memory follows the size of the result and not the size of the source.

Refusals are plain sentences that end "Nothing was changed." (IR-13). Runs only the helper, with an argument list.
"""
# hashlib: SHA-256 of the picture bytes, compared with the digest the helper reports.
# https://docs.python.org/3/library/hashlib.html
import hashlib
# json: the request to the helper and its reply travel as JSON text. https://docs.python.org/3/library/json.html
import json
# os: environment variables (the person's settings arrive that way).
import os
# Path: file paths as objects. https://docs.python.org/3/library/pathlib.html
from pathlib import Path
# re: one regular expression, for the first element of an SVG file. https://docs.python.org/3/library/re.html
import re
# subprocess: starts the helper program and the ps tool. https://docs.python.org/3/library/subprocess.html
import subprocess
# tempfile: scratch folders that are removed afterwards. https://docs.python.org/3/library/tempfile.html
import tempfile
# time: a monotonic clock (never goes backwards) for the helper's time limit. https://docs.python.org/3/library/time.html
import time

# ---------------------------------------------------------------- limits (IR-1, IR-4, IR-9)
# The longest side, in pixels, that a cover picture has by default; a person's setting can raise it up to COVER_CEILING (D-377).
COVER_SIDE = 5000                 # cover art: default longest side (owner, 3 December 2026)
# The same for chapter pictures.
CHAPTER_SIDE = 2160               # chapter pictures: default longest side
# The hard ceilings no setting can pass (D-377, owner, 12 December 2026): twice the defaults, so 8K chapter pictures fit.
COVER_CEILING, CHAPTER_CEILING = 10000, 4320
# The lowest values a person's setting may choose, so a setting can never make pictures uselessly small.
COVER_FLOOR, CHAPTER_FLOOR = 600, 640   # the lowest a setting may be
# The biggest picture FILE accepted, in bytes (50 MB); a larger file is refused before it is read.
MAX_FILE_BYTES = 50_000_000       # a picture file larger than this is refused
# The same limit for an SVG file (5 MB); an SVG is text and is cleaned before it is drawn.
MAX_SVG_BYTES = 5_000_000
# The largest width or height a picture may declare, from its header; guards against decompression bombs.
MAX_SIDE = 16_384                 # wider or taller than this is refused, from the header
# The largest width x height, 16384 x 16384 pixels.
MAX_PIXELS = 268_435_456          # 16384 x 16384, width x height
# The pixel ceiling for formats the helper has to decode completely before it can shrink them.
MAX_WHOLE_PIXELS = 150_000_000    # formats the reader cannot shrink while decoding (measured: 583 MB at 144 million)
# The same, for palette or interlaced PNG, which are decoded whole at 4 bytes a pixel.
MAX_PALETTE_PIXELS = 64_000_000   # palette and interlaced PNG: measured decoded whole, 4 bytes a pixel (1.07 GB at 256 million)
# Seconds the helper may take for one request before it is killed.
TIMEOUT = 60                      # seconds the helper may take
# A shorter time limit for drawing an SVG.
SVG_TIMEOUT = 20                  # a drawing that takes longer than this is stopped (CoreSVG's own cost cannot be predicted)
# Megabytes of memory the helper may use; macOS does not enforce a limit, so the helper and this module watch it.
HELPER_MEMORY_MB = 3000           # the helper stops itself above this (it is also stopped from outside at 1.3 times this)
# The same for drawing an SVG.
SVG_MEMORY_MB = 1500              # the same for drawing an SVG
# The most bytes of the helper's reply that are read, so a runaway reply cannot fill memory.
MAX_REPLY = 1_000_000
# JPEG quality values the helper tries in turn (best first) until the result fits the byte limit.
QUALITIES = (90, 82, 74, 66, 58)
# The largest result in bytes for each use of a picture: chapter picture, cover, and a cover in an Ogg file.
# A sidecar picture file (poster, fanart, logo ...) is never shrunk (D-375): it may be as large as the safety limits allow.
BYTE_LIMIT = {'chapter': 2_000_000, 'cover': 8_000_000, 'ogg-cover': 1_000_000, 'sidecar': MAX_FILE_BYTES}
# The two uses a picture can be prepared for.
ROLES = ('cover', 'chapter', 'sidecar')
# The accepted formats as they are named in messages to the person.
ACCEPTED_TEXT = 'PNG, JPEG, SVG, AVIF, HEIC, JPEG XL and WebP'
# Short format codes used in this module mapped to the names shown to the person.
NAMES = {'png': 'PNG', 'jpeg': 'JPEG', 'webp': 'WebP', 'jxl': 'JPEG XL', 'avif': 'AVIF', 'heic': 'HEIC', 'svg': 'SVG',
         'gif': 'GIF', 'tiff': 'TIFF', 'bmp': 'BMP'}   # the last three are read only when they are carried inside a file
# The type identifiers (Apple's uniform types) that must be among those ImageIO reports for each format.
# ImageIO is the macOS picture-reading framework: https://developer.apple.com/documentation/imageio
SYSTEM_TYPES = {'png': ('public.png',), 'jpeg': ('public.jpeg',), 'webp': ('org.webmproject.webp',),
                'jxl': ('public.jpeg-xl',), 'avif': ('public.avif',),
                'heic': ('public.heic', 'public.heif', 'public.heics'), 'gif': ('com.compuserve.gif',),
                'tiff': ('public.tiff',), 'bmp': ('com.microsoft.bmp',)}
# Formats the helper cannot shrink while decoding, so their whole size in memory is a risk (see MAX_WHOLE_PIXELS).
WHOLE_DECODE = ('webp', 'jxl', 'gif', 'tiff', 'bmp')
# Types that can hold more than one frame; used to say only the first frame is used.
MOVING_TYPES = ('public.png', 'org.webmproject.webp', 'public.avis', 'public.jpeg-xl', 'public.heics')


# One kind of error: a refusal whose text is already the sentence for the person. Callers show str(error) as it stands.
class PictureRefused(ValueError):
    """A plain refusal that is shown to the person as it stands."""


# ---------------------------------------------------------------- settings (S2): only ever lowered
def side_limit(role, environ=None):
    """The longest side allowed for `role`: the default (5000 for covers, 2160 for chapter pictures) unless the person's setting
    says otherwise, which may raise it up to the ceiling (10000 and 4320, D-377) or lower it to the floor. The setting arrives as
    MEEDYA_COVER_SIDE or MEEDYA_CHAPTER_SIDE; an unreadable value gives the default and a value past the ceiling gives the ceiling.

    `environ` is the environment to read (a dict; None means the real one, so tests can pass their own). Returns a whole
    number of pixels between the role's floor and ceiling. Anything that is not the cover role is treated as a chapter."""
    # Use the real environment unless a test passed its own.
    environ = os.environ if environ is None else environ
    # Pick the default, the ceiling, the floor and the setting name for this role (a conditional expression).
    default, ceiling, floor, name = ((COVER_SIDE, COVER_CEILING, COVER_FLOOR, 'MEEDYA_COVER_SIDE') if role == 'cover'
                                     else (CHAPTER_SIDE, CHAPTER_CEILING, CHAPTER_FLOOR, 'MEEDYA_CHAPTER_SIDE'))
    # A sidecar picture file is never scaled down (D-375): only the safety limit on the longest side applies, and no setting changes it.
    if role == 'sidecar':
        # The safety limit (16384 pixels).
        return MAX_SIDE
    # Read the setting, default to the ceiling, trim spaces and turn it into a whole number.
    try:
        # int() raises ValueError for text that is not a whole number; the setting arrives as text.
        value = int(str(environ.get(name, default)).strip())
    # Not a number: ignore the setting and use the default.
    except ValueError:
        # Fall back to the default.
        return default
    # Clamp: never above the ceiling and never below the floor.
    return max(floor, min(ceiling, value))


def keep_location(environ=None):
    """True when the person chose to keep the place and camera serial number in a picture they choose (default: removed).

    `environ` as for `side_limit`; the setting is MEEDYA_KEEP_LOCATION, and only the text "1" turns it on."""
    # Use the real environment unless a test passed its own.
    environ = os.environ if environ is None else environ
    # Only exactly "1" keeps the location; a missing, empty or any other value removes it (the safe default).
    return str(environ.get('MEEDYA_KEEP_LOCATION', '0')).strip() == '1'


# ---------------------------------------------------------------- messages (plan section 5.5)
def refuse_text(what):
    """The standard ending: `what` followed by "Nothing was changed." so every refusal tells the person the file is untouched (IR-13)."""
    # An f-string joining the sentence and the fixed ending.
    return f'{what} Nothing was changed.'


# Ready-made refusal sentences, each built once at import time with refuse_text.
# The picture could not be decoded at all.
DAMAGED = refuse_text('This picture could not be read (it may be damaged).')
# The picture decoded as something other than what its first bytes claimed, or its result was inconsistent.
MISMATCH = refuse_text('This picture is damaged or not what it claims to be.')
# The helper was stopped because it used too much memory.
TOO_HEAVY = refuse_text('This picture needs more memory to read than the app allows, so it was stopped. Save it as a smaller '
                        'PNG or JPEG and choose it again.')
# The helper was stopped because it took too long.
TOO_SLOW = refuse_text('This picture took too long to read, so it was stopped. Save it as a simpler PNG or JPEG and choose '
                       'it again.')


def not_accepted(name):
    """The refusal for a picture in a format the app does not accept; `name` is a phrase such as "a GIF" for the sentence."""
    # Build the sentence from the format phrase and the accepted-format list.
    return refuse_text(f'This picture is {name}. The app accepts {ACCEPTED_TEXT} pictures. Save it in one of those '
                       'formats and choose it again.')


def too_big(width, height, whole=None, palette=False):
    """The refusal for a picture that is too big. `width` and `height` are its pixels; `whole` names a format that is decoded
    whole (WebP, JPEG XL, GIF, TIFF, BMP) and so has a lower pixel limit; `palette=True` selects the lower limit for palette or
    interlaced PNG. Otherwise the general side and pixel limits are described. Limits come from the MAX_ constants above."""
    # Palette or interlaced PNG: such a picture is opened whole, so its limit is the lowest.
    if palette:
        # The text for a palette or interlaced PNG; two adjacent string literals are joined by Python at compile time.
        limit = (f'The largest the app reads for a PNG picture with a colour palette or interlacing is {MAX_PALETTE_PIXELS // 1_000_000} '
                 'million pixels in all, because such a picture has to be opened whole. Save it as a plain full-colour PNG or '
                 'JPEG, or make a smaller copy, and choose that.')
    # A format decoded whole: the pixel limit for that group.
    elif whole:
        # The text for a whole-decoded format; `//` is whole-number division, so 150000000 shows as 150.
        limit = (f'The largest the app reads for {whole} pictures is {MAX_WHOLE_PIXELS // 1_000_000} million pixels in '
                 'all, so that reading it cannot run the Mac short of memory. Make a smaller copy and choose that.')
    # Everything else: the general side and total-pixel limits.
    else:
        # The general text; MAX_PIXELS // 1_000_000 shows 268 million.
        limit = (f'The largest the app reads is {MAX_SIDE} pixels on a side and {MAX_PIXELS // 1_000_000} million pixels '
                 'in all, so that reading it cannot run the Mac short of memory. Make a smaller copy and choose that.')
    # The picture's own size followed by whichever limit applies.
    return refuse_text(f'This picture is {width} by {height} pixels. {limit}')


def file_too_big(size, limit):
    """The refusal for a picture file whose size in bytes (`size`) is above `limit`; both are shown in megabytes."""
    # size / 1e6 is megabytes as a float; :.0f rounds it to a whole number; limit // 1_000_000 is whole megabytes.
    return refuse_text(f'This picture file is {size / 1e6:.0f} MB; the largest accepted is {limit // 1_000_000} MB.')


def not_readable_here(name):
    """The refusal for a format this Mac's macOS has no reader for (found out at run time; `name` is the format's name)."""
    # Double-quoted f-string, because the sentence contains an apostrophe.
    return refuse_text(f"This Mac's macOS cannot read {name} pictures. Save it as PNG or JPEG and choose it again.")


# ---------------------------------------------------------------- recognising a format (IR-2)
# Brand codes (four-byte names listed in the ftyp box) that mark an ISO base media file as HEIC or HEIF, the still-picture form
# of the MP4 family. See the ISO 14496-12 definition of the ftyp box (no link is recorded in docs/code-reference-links.md).
HEIC_BRANDS = {b'heic', b'heix', b'heim', b'heis', b'hevc', b'hevx', b'mif1', b'msf1'}
# Brand codes that mark an AVIF file (a still picture, or avis for an image sequence).
AVIF_BRANDS = {b'avif', b'avis'}


def _text_head(head):
    """The leading text of an XML or SVG file, or None when the bytes are not UTF-8 or UTF-16 text.

    With a byte order mark (BOM) for UTF-8 or UTF-16 the bytes are decoded with that codec; with none they are read as UTF-8,
    unless a zero byte appears in the first 200 (probably binary, or UTF-16 without a BOM), when the answer is None."""
    # Each BOM and the codec that reads it.
    for bom, codec in ((b'\xef\xbb\xbf', 'utf-8'), (b'\xff\xfe', 'utf-16'), (b'\xfe\xff', 'utf-16')):
        # The file starts with this BOM.
        if head.startswith(bom):
            # Decoding with errors='replace' never fails on a bad byte; it puts a replacement character instead.
            try:
                # Strip a leading U+FEFF byte-order character that may remain after decoding.
                return head.decode(codec, errors='replace').lstrip('﻿')
            # Not decodable: say it is not text.
            except UnicodeError:
                # Undecodable: the caller treats None as not text.
                return None
    # A zero byte near the start means this is not UTF-8 text.
    if b'\0' in head[:200]:
        # Binary data is not an SVG.
        return None
    # No BOM: read it as UTF-8, replacing bad bytes.
    return head.decode('utf-8', errors='replace')


def _svg_root(text):
    """True when the first element of `text` (after the XML declaration, comments and a DOCTYPE) is `svg`.

    Reads the text element by element: skips white space, an XML declaration, comments and a DOCTYPE (with or without an internal
    subset in [ ]). The element name may carry an XML namespace prefix. False when none is found or a construct is not closed."""
    # `at` is the read position; `length` the text length.
    at, length = 0, len(text)
    # Keep going while text remains.
    while at < length:
        # Skip white space.
        while at < length and text[at].isspace():
            # Move the read position past one white-space character.
            at += 1
        # An XML declaration or processing instruction: find where it closes.
        if text.startswith('<?', at):
            # str.find returns the index of the closer, or -1 when it is missing.
            end = text.find('?>', at)
        # A comment: find its closing marker, and move one back so the common step below lands just after it.
        elif text.startswith('<!--', at):
            # The index of the comment closer, or -1.
            end = text.find('-->', at)
            # Step one back so that the common `end + 2` below lands after the three-character closer (-1 stays -1: not closed).
            end = end + 1 if end >= 0 else -1
        # A DOCTYPE or other <! item: scan to the matching > while tracking [ ] nesting of an internal subset.
        elif text.startswith('<!', at):          # a DOCTYPE, with or without an internal subset
            # depth counts open square brackets; `end` is -1 until the closing > is found; `index` is the scan position.
            depth, end, index = 0, -1, at + 2
            # Walk the characters.
            while index < length:
                # An opening square bracket starts the internal subset.
                if text[index] == '[':
                    # One level deeper.
                    depth += 1
                # A closing square bracket ends it.
                elif text[index] == ']':
                    # One level shallower.
                    depth -= 1
                # A > outside any brackets ends the DOCTYPE; remember where, adjusted for the step below, then stop scanning.
                elif text[index] == '>' and depth <= 0:
                    # The index just before the closing >, so that `end + 2` lands after it.
                    end = index - 1
                    # Stop scanning.
                    break
                # Next character.
                index += 1
        # Anything else is the first element: it must be an svg tag (optional prefix, then a space, slash or >) within 80 characters.
        else:
            # re.match anchors at the start of the slice: `<`, an optional XML prefix and colon, `svg`, then white space, a slash or `>`.
            return bool(re.match(r'<(?:[A-Za-z_][\w.-]*:)?svg[\s/>]', text[at:at + 80]))
        # A construct never closed: not an SVG we can recognise.
        if end < 0:
            # The loop ended without an element: not an SVG.
            return False
        # Continue just after the construct that was skipped (the closer is two characters long).
        at = end + 2
    # Reached the end of the text without finding an element.
    return False


def sniff(path, carried=False):
    """The format of the picture file at `path` from its first bytes: 'png', 'jpeg', 'webp', 'jxl', 'avif', 'heic' or 'svg'.
    PictureRefused, naming the format when it is a known one, for everything else (GIF, TIFF, BMP, PDF, PSD, camera RAW,
    ICO, video, anything unknown). Reads at most 64 KB. A picture that is already carried inside a media file is not an
    input the person chose, so with `carried=True` GIF, TIFF and BMP are named too ('gif', 'tiff', 'bmp') and left for the
    conversion to a JPEG (IR-2, IR-8).

    Side effect: opens and reads the file. Never decides from the file name. A refusal names the format when it is a known one."""
    # Read only the first 64 KB: enough for every signature and for the start of an SVG, so a huge file is never read here.
    try:
        # with-statement closes the file even if an error is raised; 'rb' reads raw bytes.
        with open(path, 'rb') as file:
            # At most 65536 bytes.
            head = file.read(65536)
    # Unreadable: refuse; `from None` hides the technical OSError chain from the person's message.
    except OSError:
        # The file could not be opened or read (missing, no permission and so on).
        raise PictureRefused(refuse_text('The picture file could not be read.')) from None
    # Nothing in the file.
    if not head:
        # An empty file.
        raise PictureRefused(DAMAGED)   # an empty file is a damaged picture, not an unknown kind
    # The 8-byte PNG signature (0x89, 'PNG', CR LF, 0x1A, LF).
    if head[:8] == b'\x89PNG\r\n\x1a\n':
        # The signature matched a PNG.
        return 'png'
    # JPEG starts with the SOI marker FF D8 followed by another FF marker.
    if head[:3] == b'\xff\xd8\xff':
        # The signature matched a JPEG.
        return 'jpeg'
    # WebP is a RIFF container: 'RIFF', a 4-byte size, then 'WEBP'.
    if head[:4] == b'RIFF' and head[8:12] == b'WEBP':
        # The signature matched a WebP.
        return 'webp'
    # JPEG XL: either the bare codestream (FF 0A) or its ISO container box (a 12-byte 'JXL ' signature box).
    if head[:2] == b'\xff\x0a' or head[:12] == b'\x00\x00\x00\x0cJXL \r\n\x87\n':
        # The signature matched a JPEG XL.
        return 'jxl'
    # 'ftyp' at byte 4 means an ISO base media file (the MP4 family): a still picture (AVIF or HEIC) or a video.
    if head[4:8] == b'ftyp':
        # The big-endian size of the ftyp box, in the first four bytes.
        size = int.from_bytes(head[:4], 'big')
        # The major brand (bytes 8 to 12) plus the compatible brands, read in 4-byte steps from byte 16 up to the box end or the bytes read (set comprehension).
        brands = {head[8:12]} | {head[i:i + 4] for i in range(16, min(size if size >= 16 else 16, len(head)) - 3, 4)}
        # An AVIF brand wins first, because AVIF files often also list a HEIF brand such as mif1.
        if brands & AVIF_BRANDS:
            # The format code for AVIF.
            return 'avif'
        # An HEIC or HEIF brand.
        if brands & HEIC_BRANDS:
            # The format code for HEIC.
            return 'heic'
        # Other ISO media (a video or audio file): refuse.
        raise PictureRefused(not_accepted('a video or audio file'))
    # GIF87a or GIF89a: a GIF.
    if head[:6] in (b'GIF87a', b'GIF89a'):
        # A picture carried inside a media file may be a GIF: name it so it can be converted.
        if carried:
            # Carried GIF.
            return 'gif'
        # A GIF the person chose is refused.
        raise PictureRefused(not_accepted('a GIF'))
    # TIFF byte-order headers: II* and MM*, plus variants used by camera RAW files (IIU, IIRO, IIRS).
    if head[:4] in (b'II*\0', b'MM\0*', b'IIU\0', b'IIRO', b'IIRS'):
        # A carried picture may be a plain TIFF; RAW variants are never accepted.
        if carried and head[:4] in (b'II*\0', b'MM\0*'):
            # Carried TIFF.
            return 'tiff'
        # TIFF or camera RAW the person chose: refuse.
        raise PictureRefused(not_accepted('a TIFF or camera RAW file'))
    # 'BM' starts a Windows bitmap.
    if head[:2] == b'BM':
        # A carried picture may be a bitmap.
        if carried:
            # Carried BMP.
            return 'bmp'
        # A BMP the person chose is refused.
        raise PictureRefused(not_accepted('a BMP'))
    # '%PDF' starts a PDF.
    if head[:4] == b'%PDF':
        # Refuse a PDF.
        raise PictureRefused(not_accepted('a PDF'))
    # '8BPS' starts a Photoshop file.
    if head[:4] == b'8BPS':
        # Refuse a Photoshop file.
        raise PictureRefused(not_accepted('a Photoshop file'))
    # 00 00 01 00 starts a Windows icon file.
    if head[:4] == b'\0\0\x01\0':
        # Refuse an icon file.
        raise PictureRefused(not_accepted('an icon file'))
    # Matroska/WebM (EBML header), Ogg, any other RIFF (AVI, WAV) or Flash video: media, not a picture.
    if head[:4] in (b'\x1a\x45\xdf\xa3', b'OggS') or head[:4] == b'RIFF' or head[:3] == b'FLV':
        # Refuse media that is not a picture.
        raise PictureRefused(not_accepted('a video or audio file'))
    # 1F 8B is gzip, e.g. an SVGZ; compressed pictures are not read.
    if head[:2] == b'\x1f\x8b':
        # Refuse compressed (gzip) pictures with a message that says how to save an uncompressed SVG.
        raise PictureRefused(refuse_text('This picture is compressed (gzip, as an SVGZ file would be). The app accepts '
                                         f'{ACCEPTED_TEXT} pictures; save an SVG without compression and choose it again.'))
    # Whatever is left may be an SVG, which is text: decode the head.
    text = _text_head(head)
    # It must be text and its first element must be svg.
    if text is not None and _svg_root(text):
        # The text is an SVG.
        return 'svg'
    # Nothing matched: refuse as an unknown format.
    raise PictureRefused(not_accepted('not one of those formats'))


def png_class(path):
    """(colour type, bit depth, interlaced) from a PNG file's header, or None.

    Reads the first 33 bytes: the 8-byte signature, then the IHDR chunk (length, 'IHDR', width, height, bit depth, colour type,
    compression, filter, interlace). Colour type 3 means a palette; interlace 1 means Adam7 interlacing."""
    # Read only the header bytes; the with-statement closes the file afterwards.
    with open(path, 'rb') as file:
        # 33 bytes cover the signature plus the whole IHDR chunk.
        head = file.read(33)
    # Too short, or the first chunk is not IHDR: not a usable PNG header.
    if len(head) < 29 or head[12:16] != b'IHDR':
        # Not a PNG header.
        return None
    # Byte 25 is the colour type, byte 24 the bit depth, byte 28 the interlace method (1 = interlaced).
    return head[25], head[24], head[28] == 1


def decoded_whole(kind, path):
    """The reader name for a picture that is decoded whole before it can be shrunk, else None. WebP and JPEG XL are; so is a
    PNG with a colour palette or an interlaced PNG (measured: 1.07 GB for 16000 by 16000, where a plain RGBA PNG needs 141 MB)."""
    # WebP, JPEG XL, GIF, TIFF and BMP are always decoded whole.
    if kind in WHOLE_DECODE:
        # Return the format's display name, used in the message.
        return NAMES[kind]
    # A PNG is decoded whole only when it uses a palette or is interlaced.
    if kind == 'png':
        # Read its header.
        info = png_class(path)
        # colour type 3 (palette) or interlaced.
        if info and (info[0] == 3 or info[2]):
            # A marker word that check_header recognises.
            return 'palette'
    # Decoded progressively: no whole-picture limit applies.
    return None


# ---------------------------------------------------------------- the header check (IR-4)
def check_header(facts, kind, path=None):
    """PictureRefused unless the header facts from the helper's `inspect` are within the safety limits. Nothing is decoded.

    `facts` is the dict from the helper's inspect call; `kind` is the format code; `path` (optional) lets a PNG's palette or
    interlacing be read. Limits: MAX_SIDE, MAX_PIXELS, then the lower whole-decode limits (IR-4)."""
    # Declared size from the helper; a missing value counts as 0.
    width, height = facts.get('width') or 0, facts.get('height') or 0
    # Not whole numbers above zero: the header makes no sense, so the picture is not what it claims.
    if not isinstance(width, int) or not isinstance(height, int) or width <= 0 or height <= 0:
        # The size is not usable.
        raise PictureRefused(MISMATCH)
    # Over the side or total-pixel ceilings: refuse before any decoding.
    if width > MAX_SIDE or height > MAX_SIDE or width * height > MAX_PIXELS:
        # Too large for the general limits.
        raise PictureRefused(too_big(width, height))
    # Does this picture have to be decoded whole? With a path the PNG header is read; without one only the format decides.
    whole = decoded_whole(kind, path) if path else (NAMES[kind] if kind in WHOLE_DECODE else None)
    # A palette or interlaced PNG has the lowest limit.
    if whole == 'palette':
        # Over the palette pixel limit.
        if width * height > MAX_PALETTE_PIXELS:
            # Refuse with the palette message.
            raise PictureRefused(too_big(width, height, palette=True))
    # Other whole-decoded formats have their own limit.
    elif whole and width * height > MAX_WHOLE_PIXELS:
        # Refuse with the message for that format.
        raise PictureRefused(too_big(width, height, whole=whole))


# ---------------------------------------------------------------- the helper
def helper_path():
    """ImagePrepare: MEEDYA_IMAGE_PREPARE (the tests), else Contents/MacOS beside Contents/Resources.

    The test setting wins when it is set and not empty; otherwise the path is built from this file's own location."""
    # `or` picks the environment value if it is non-empty; otherwise the helper two folders up from this file, in MacOS.
    return os.environ.get('MEEDYA_IMAGE_PREPARE') or str(Path(__file__).resolve().parent.parent / 'MacOS' / 'ImagePrepare')


def _resident_mb(pid):
    """Resident memory of process `pid` in MB, or 0 when it cannot be read (macOS does not enforce RLIMIT_AS or
    RLIMIT_DATA, so the memory ceiling is a watchdog: the helper watches itself, and this watches the helper)."""
    # Ask ps (a fixed full path) for the resident set size in kilobytes of that one process, with a 5-second limit.
    try:
        # rss= prints only the number, with no heading.
        done = subprocess.run(['/bin/ps', '-o', 'rss=', '-p', str(pid)], capture_output=True, timeout=5)
        # Kilobytes to megabytes; an empty answer counts as 0.
        return int(done.stdout.strip() or 0) / 1024
    # The tool is missing, the answer is not a number, or the call timed out: the size is unknown, so report 0.
    except (OSError, ValueError, subprocess.SubprocessError):
        # Size unknown.
        return 0


def _call(request):
    """Run the helper with `request` (a dict). The reply dict, or PictureRefused with the helper's plain sentence. An SVG
    drawing has its own, shorter time limit, and every call has a memory ceiling: the helper ends itself above it, and if it
    does not, the helper is killed from here.

    Side effect: starts the helper program and talks to it over its input and output (JSON in, JSON out). The helper gets only
    HOME and TMPDIR in its environment. Exit status 2 with an "error" text means a plain refusal; any other failure is DAMAGED."""
    # An SVG drawing gets the shorter time limit and smaller memory ceiling.
    svg = request.get('command') == 'svg'
    # Choose the time limit in seconds.
    timeout = SVG_TIMEOUT if svg else TIMEOUT
    # Choose the memory ceiling in megabytes.
    memory = SVG_MEMORY_MB if svg else HELPER_MEMORY_MB
    # Copy the request with the memory ceiling added, so the helper can watch itself; the caller's dict is not changed.
    request = dict(request, memoryMB=memory)
    # A minimal environment for the helper: nothing else from this process leaks into it.
    environment = {'HOME': os.environ.get('HOME', ''), 'TMPDIR': os.environ.get('TMPDIR', '/tmp')}
    # Start the helper with pipes for input, output and errors.
    try:
        # Popen starts the helper without waiting; the three pipes let this module send the request and read the answer.
        process = subprocess.Popen([helper_path()], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   env=environment)
    # The helper could not be started (missing or not runnable).
    except OSError:
        # Say the picture could not be read.
        raise PictureRefused(DAMAGED) from None
    # The latest time allowed (monotonic clock), and the request as JSON bytes.
    deadline, payload = time.monotonic() + timeout, json.dumps(request).encode()
    # Whatever happens below, the helper must not be left running.
    try:
        # Loop in 0.25-second slices so time and memory can be checked between them.
        while True:
            # communicate sends the input and collects the output; it raises TimeoutExpired if the helper is not finished yet.
            try:
                # Send the request (first time only) and wait up to a quarter of a second for the helper to finish.
                stdout, _stderr = process.communicate(input=payload, timeout=0.25)
                # Finished: leave the loop.
                break
            # Not finished yet.
            except subprocess.TimeoutExpired:
                # The input has been given already; later calls must not send it again.
                payload = None
                # Too slow, or using more than 1.3 times its allowed memory (watched from outside, as the helper's own check may fail).
                if time.monotonic() > deadline or _resident_mb(process.pid) > memory * 1.3:
                    # Stop the helper.
                    process.kill()
                    # Collect and discard what it left, so no zombie process remains.
                    process.communicate()
                    # Say which limit was hit; `from None` hides the technical chain.
                    raise PictureRefused(TOO_SLOW if time.monotonic() > deadline else TOO_HEAVY) from None
    # Any error at all (including the refusal above and a keyboard interrupt): make sure the helper is dead, then pass the error on.
    except BaseException:
        # Kill the helper (it may already be gone).
        process.kill()
        # A bare raise re-raises the error being handled.
        raise
    # Take at most MAX_REPLY bytes, decode them as text and read the JSON; an empty reply counts as an empty object.
    try:
        # Decode as text (bad bytes replaced) and parse the JSON; '{}' stands in for empty output.
        reply = json.loads(stdout[:MAX_REPLY].decode(errors='replace') or '{}')
    # The reply was not valid JSON.
    except ValueError:
        # Treated as an empty reply; the exit status below decides what to do.
        reply = {}
    # NOTE: if the helper exits with status 2 but its JSON reply is a list or number (not an object), `reply.get` raises AttributeError before
    # the isinstance(reply, dict) test below can refuse it; the helper does not do this today, but the order of the tests allows it.
    # Exit status 2 is the helper's own refusal: its text is shown as it stands.
    if process.returncode == 2 and isinstance(reply.get('error'), str):
        # The helper's own sentence is shown unchanged.
        raise PictureRefused(reply['error'])
    # Any other failure, or a reply that is not a JSON object: the picture could not be read.
    if process.returncode or not isinstance(reply, dict):
        # Non-zero exit or a reply that is not a JSON object.
        raise PictureRefused(DAMAGED)
    # A good reply dict.
    return reply


# Cache of the formats answer, one per helper path.
_FORMATS = {}


def formats():
    """What this macOS can read, asked of the helper once per run: {'read': [...], 'svg': bool, 'macOS': str}."""
    # The cache key is the helper's path, so a test that points at another helper gets its own answer.
    key = helper_path()
    # Ask the helper only the first time.
    if key not in _FORMATS:
        # Ask and remember.
        _FORMATS[key] = _call({'command': 'formats'})
    # Return the stored answer.
    return _FORMATS[key]


def check_readable(kind):
    """PictureRefused, naming the format, when this Mac's macOS cannot read it (never assumed; asked at run time)."""
    # The formats this macOS reads, from the cache or the helper.
    found = formats()
    # SVG is drawn by a separate component, reported under its own key.
    if kind == 'svg':
        # The helper said it cannot draw SVG.
        if not found.get('svg'):
            # SVG drawing is not available.
            raise PictureRefused(not_readable_here('SVG'))
        # SVG is available.
        return
    # Every other format: at least one of its type identifiers must be in the helper's list of readable types.
    if not any(item in (found.get('read') or []) for item in SYSTEM_TYPES[kind]):
        # The format is not readable here.
        raise PictureRefused(not_readable_here(NAMES[kind]))


def inspect(path):
    """Asks the helper for the header facts of the picture at `path` (type, width, height, frames and so on) without decoding it.
    PictureRefused on failure, as for `_call`. Returns the helper's reply dict."""
    # The request is a plain dict; the path is turned into text.
    return _call({'command': 'inspect', 'path': str(path)})


def text_check(paths):
    """Asks the helper how much printed text each small picture shows (D-374). Returns one dict for each path, in order:
    {'lines': number of lines of text, 'area': share of the picture they cover, 0 to 1}, or {'failed': True} when that picture
    could not be checked. Only the two numbers come back; the words are never read out. PictureRefused when the helper cannot
    run or this Mac has no text recognition, so the caller can fall back to its plain choice."""
    # Ask the helper (own process, time limit and memory watch like every other command).
    reply = _call({'command': 'textCheck', 'paths': [str(path) for path in paths]})
    # The answers must be a list of the right length.
    results = reply.get('results')
    # Anything else is not an answer.
    if not isinstance(results, list) or len(results) != len(paths):
        # Treated as unavailable.
        raise PictureRefused(DAMAGED)
    # Keep only the numbers.
    return [{'lines': int(item['lines']), 'area': float(item['area'])} if isinstance(item, dict) and 'lines' in item
            else {'failed': True} for item in results]


def check_file(path, kind):
    """Refuses (PictureRefused) a picture file that is empty or larger than the limit for its kind (50 MB, or 5 MB for an SVG)."""
    # The file's size in bytes.
    size = Path(path).stat().st_size
    # SVG has its own smaller limit.
    limit = MAX_SVG_BYTES if kind == 'svg' else MAX_FILE_BYTES
    # Too big.
    if size > limit:
        # Too big.
        raise PictureRefused(file_too_big(size, limit))
    # Empty file: damaged.
    if size == 0:
        # Empty.
        raise PictureRefused(DAMAGED)


def read_header(path, carried=False):
    """(kind, facts) of a picture file after the file size, format, run-time readability and header checks. Nothing is
    decoded and nothing is written. PictureRefused otherwise.

    `carried=True` accepts GIF, TIFF and BMP, for a picture that is already inside a media file. Runs the helper to read the header."""
    # Make the path absolute and expand a leading ~.
    path = Path(path).expanduser().absolute()
    # Must be an existing regular file.
    if not path.is_file():
        # Say the file is not there.
        raise PictureRefused(refuse_text('The picture file does not exist.'))
    # Format from the first bytes, never from the name.
    kind = sniff(path, carried)
    # File size checks.
    check_file(path, kind)
    # This macOS must be able to read the format.
    check_readable(kind)
    # An SVG has no pixel header to read here; it is cleaned and drawn later.
    if kind == 'svg':
        # SVG has no header facts.
        return kind, {}
    # The helper reads the header only.
    facts = inspect(path)
    # The type identifiers ImageIO may report for this format; AVIF may also be a sequence (public.avis) and HEIC may be public.avci.
    expected = SYSTEM_TYPES[kind] + (('public.avis',) if kind == 'avif' else ()) + (('public.avci',) if kind == 'heic' else ())
    # The type found by the system must be one expected for the claimed format; if not, the file is not what it claims to be.
    if facts.get('type') not in expected:
        # Not the type the first bytes claimed.
        raise PictureRefused(MISMATCH)
    # Size limits from the header.
    check_header(facts, kind, path)
    # Format code and the helper's facts.
    return kind, facts


def details(kind, facts, reply, limit_text, svg_notes=()):
    """The plain lines that say what was done to a picture (S10). Not loss items: nothing the file had is lost.

    `kind` the source format code; `facts` the header facts; `reply` the helper's reply to the prepare request; `limit_text` the phrase
    for the size limit that applied; `svg_notes` extra lines from the SVG cleaner. Returns a list of sentences."""
    # The sentences, in the order they will be shown.
    lines = []
    # Number of frames from the header, else the reply, else one picture.
    frames = facts.get('frames') or reply.get('frames') or 1
    # A HEIC with several pictures (not a sequence): the main one is used.
    if kind == 'heic' and frames > 1 and facts.get('type') != 'public.heics':
        # Say how many pictures the file holds.
        lines.append(f'This HEIC file holds {frames} pictures; its main picture is used.')
    # A moving picture (animated PNG, WebP, AVIF sequence and so on): only the first frame is used.
    elif frames > 1 and (facts.get('type') in MOVING_TYPES or kind in ('png', 'webp', 'avif', 'jxl')):
        # Say only the first frame is used.
        lines.append('This is a moving picture; only its first frame is used.')
    # The format the helper wrote, default JPEG.
    written = reply.get('format', 'JPEG')
    # Anything that was not a JPEG was converted, except a PNG re-saved as PNG (a chapter picture), which is not a conversion (#440).
    if kind not in ('jpeg',) and NAMES[kind].upper() != str(written).upper():
        # The target name comes from the helper's reply.
        lines.append(f'Converted from {NAMES[kind]} to {written}.')
    # Original size from the helper, else 0.
    sw, sh = reply.get('sourceWidth') or 0, reply.get('sourceHeight') or 0
    # Smaller than the source (and not an SVG, which has no pixel source): say so.
    if sw and (reply['width'] < sw or reply['height'] < sh) and kind != 'svg':
        # Show source and result sizes with the limit that applied.
        lines.append(f'Scaled down from {sw} × {sh} to {reply["width"]} × {reply["height"]} pixels ({limit_text}).')
    # Alpha (transparency) is flattened onto black.
    if reply.get('hasAlpha') and kind != 'svg':
        # Say transparency became black.
        lines.append('Transparency filled with black.')
    # The picture was turned to match its camera's orientation.
    if reply.get('turned'):
        # Say the picture was turned.
        lines.append('Turned as its camera said.')
    # A CMYK picture with no profile, or the generic one, may have slightly different colours.
    if reply.get('colorModel') == 'CMYK' and reply.get('profile') in ('', None, 'Generic CMYK Profile'):
        # Warn about colours.
        lines.append('This CMYK picture has no colour profile, so its colours may be slightly off.')
    # Add the SVG cleaner's own notes.
    lines.extend(svg_notes)
    # Add each step the helper reports, as "The picture was <step>.".
    lines.extend(f'The picture was {note}.' for note in reply.get('steps') or [])
    # The list of sentences, possibly empty.
    return lines


def prepare(path, role, fmt='jpeg', crop=None, detect_bars=False, kind=None, facts=None, max_bytes=None, carried=False):
    """Read the picture file `path` and make it a JPEG (or PNG when `fmt='png'`) of at most the role's longest side.

    Returns {'data': bytes, 'width', 'height', 'format', 'kind' (the source format), 'details': [lines], 'bars': {...}?}.
    PictureRefused for anything that must not be read. Decoding happens in the helper, in its own process, shrunk while it
    is decoded; `crop` ({'x','y','w','h'} in the result's own pixels) and `detect_bars` work on the shrunk picture.

    Side effects: runs the helper, which reads the source file and writes the result into a scratch folder that is removed on
    return. `kind` and `facts` may be given by a caller that has already called read_header. `max_bytes` overrides the role's
    byte limit. Raises ValueError for a role other than cover or chapter. Not yet decoded anything when a refusal is raised."""
    # Only the two known roles.
    if role not in ROLES:
        # A programming error, not a refusal: ValueError (PictureRefused is its subclass but this is not one).
        raise ValueError('role must be cover or chapter')
    # Make the path absolute and expand a leading ~.
    path = Path(path).expanduser().absolute()
    # Not already checked by the caller: do the full header checks now.
    if kind is None:
        # Read the header and get the format and facts (this may raise PictureRefused).
        kind, facts = read_header(path, carried)
    # The longest side allowed for this role.
    side = side_limit(role)
    # The most bytes the result may take.
    limit = max_bytes or BYTE_LIMIT[role]
    # A scratch folder, removed with its contents when the block ends; the leading dot keeps it hidden.
    with tempfile.TemporaryDirectory(prefix='.picture-') as scratch:
        # Where the helper writes the result.
        out = Path(scratch) / ('out.png' if fmt == 'png' else 'out.jpg')
        # The request: sizes, output format, JPEG qualities to try, the byte limit and whether to look for black bars.
        request = {'command': 'prepare', 'path': str(path), 'maxSide': side, 'format': fmt, 'qualities': list(QUALITIES),
                   'maxBytes': limit, 'out': str(out), 'detectBars': bool(detect_bars)}
        # Notes from the SVG cleaner, empty unless the source is an SVG.
        notes = ()
        # An SVG is cleaned first (scripts and outside references are refused), then drawn by the helper's svg command.
        if kind == 'svg':
            # Imported here, not at the top, because svg_clean imports this module (a circular import otherwise).
            import svg_clean
            # Write a cleaned copy into the scratch folder.
            cleaned = svg_clean.clean_file(path, Path(scratch) / 'svg')
            # Change the request to the svg command, reading the cleaned file.
            request.update(command='svg', path=str(cleaned['path']))
            # The cleaner's notes become extra lines for the person.
            notes = tuple(cleaned['notes'])
        # An optional crop, in the result's own pixels.
        if crop:
            # Pass the crop rectangle on to the helper.
            request['crop'] = crop
        # Run the helper; PictureRefused passes through.
        reply = _call(request)
        # Read the result while the scratch folder still exists.
        try:
            # bytes of the file the helper wrote.
            data = out.read_bytes()
        # The file could not be read.
        except OSError:
            # The helper said success but wrote nothing readable.
            raise PictureRefused(DAMAGED) from None
    # An empty result, or one bigger than the allowed side, cannot be trusted.
    if not data or max(reply.get('width') or 0, reply.get('height') or 0) > side:
        # The result is empty or too big.
        raise PictureRefused(MISMATCH)
    # The file's own SHA-256 must match the one the helper reports.
    if reply.get('sha256') != hashlib.sha256(data).hexdigest():
        # The file written is not the one the helper says it wrote.
        raise PictureRefused(MISMATCH)   # the file written is not the one the helper says it wrote
    # Record the format name the person will be told about.
    reply['format'] = 'PNG' if fmt == 'png' else 'JPEG'
    # The words used in the 'Scaled down' line.
    limit_text = {'cover': 'the largest cover picture', 'sidecar': 'the largest picture allowed'}.get(role, 'the largest chapter picture')
    # The returned dict.
    result = {'data': data, 'width': reply['width'], 'height': reply['height'], 'format': fmt, 'kind': kind,
              'facts': facts or {}, 'details': details(kind, facts or {}, reply, limit_text, notes)}
    # The helper found black bars: pass them on.
    if reply.get('bars') is not None:
        # Copy them into the result.
        result['bars'] = reply['bars']
    # Give the result to the caller.
    return result


# ---------------------------------------------------------------- location and camera serial number (Q2, applied from the
# owner's privacy principle): a JPEG kept byte for byte loses only these, and nothing else in it changes
def _size_of(kind, count):
    """The number of bytes a TIFF field takes: `count` values of TIFF field type `kind` (1 byte, 2 ASCII, 3 short, 4 long, 5 rational
    and so on, from the TIFF 6.0 specification); an unknown type counts as one byte each."""
    # Bytes per value for field types 1 to 13, times how many values there are.
    return {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8, 13: 4}.get(kind, 1) * count


def _tiff_strip(tiff):
    """The TIFF part of an Exif block with the GPS directory and the camera and lens serial numbers removed, as
    (new bytes, whether anything was removed). ValueError when the structure is not what is expected.

    Works on a copy. A TIFF directory (IFD) is a 2-byte entry count, 12-byte entries (tag, type, count, value or offset) and a 4-byte
    offset of the next directory. Removed entries have their value bytes zeroed and are left out of the table."""
    # A TIFF block starts with II (little-endian) or MM (big-endian) and must be at least 8 bytes.
    if len(tiff) < 8 or tiff[:2] not in (b'II', b'MM'):
        # Not a TIFF block.
        raise ValueError('not TIFF')
    # Byte order for every number read below.
    order = 'little' if tiff[:2] == b'II' else 'big'
    # A changeable copy; the input is not touched.
    data = bytearray(tiff)
    # Becomes True when anything is removed.
    removed = False

    # Read a 2-byte number at an offset, in the file's byte order.
    def u16(at):
        # int.from_bytes reads the two bytes as a number in the file's byte order.
        return int.from_bytes(data[at:at + 2], order)

    # Read a 4-byte number at an offset.
    def u32(at):
        # The same for four bytes.
        return int.from_bytes(data[at:at + 4], order)

    # Overwrite `length` bytes at `offset` with zeros, so removed values leave no trace.
    def blank(offset, length):
        # Refuse anything pointing outside the block.
        if offset + length > len(data):
            # Outside the block.
            raise ValueError('outside')
        # The slice assignment writes zero bytes over that range.
        data[offset:offset + length] = bytes(length)

    # Clean one directory: entries whose tag is in `drop` are removed. Returns the Exif directory offset found in it, if any.
    def clean(ifd, drop, depth=0):
        # `removed` belongs to the enclosing function.
        nonlocal removed
        # The directory must lie inside the block.
        # NOTE: `depth` is never passed or increased by any caller, so the depth > 2 test can never be true; the guard against deep nesting does nothing.
        if depth > 2 or ifd + 2 > len(data):
            # Not a sound directory.
            raise ValueError('bad IFD')
        # Number of entries.
        count = u16(ifd)
        # All entries and the next-directory offset must lie inside the block.
        if ifd + 2 + count * 12 + 4 > len(data):
            # Not a sound directory.
            raise ValueError('bad IFD')
        # Cut the table into 12-byte entries.
        entries = [bytes(data[ifd + 2 + n * 12:ifd + 14 + n * 12]) for n in range(count)]
        # Entries that stay, and the Exif directory offset if this directory has one.
        keep, exif_at = [], None
        # Go through the entries.
        for entry in entries:
            # The tag number is the first two bytes.
            tag = int.from_bytes(entry[:2], order)
            # A tag to drop.
            if tag in drop:
                # Field type and number of values, from the entry.
                kind, items = int.from_bytes(entry[2:4], order), int.from_bytes(entry[4:8], order)
                # Bytes the value takes.
                size = _size_of(kind, items)
                # GPS directory: blank its entries and their values.
                if tag == 0x8825:                       # the GPS directory: blank its entries and their values
                    # The entry's value is the offset of the GPS directory.
                    gps = int.from_bytes(entry[8:12], order)
                    # Only when the directory start lies inside the block.
                    if gps + 2 <= len(data):
                        # Number of GPS entries.
                        gps_count = u16(gps)
                        # At most 64 entries are blanked in a loop, for safety.
                        for n in range(min(gps_count, 64)):
                            # Where this GPS entry is.
                            at = gps + 2 + n * 12
                            # An entry outside the block means the structure is not sound.
                            if at + 12 > len(data):
                                # Outside the block.
                                raise ValueError('outside')
                            # This entry's type and number of values.
                            g_kind, g_items = u16(at + 2), u32(at + 4)
                            # Bytes for the value.
                            g_size = _size_of(g_kind, g_items)
                            # More than 4 bytes means the value is stored elsewhere (the entry holds an offset), so blank it there.
                            if g_size > 4:
                                # Zero the value stored elsewhere.
                                blank(u32(at + 8), g_size)
                        # Then blank the directory itself: count, entries and next offset.
                        blank(gps, 2 + gps_count * 12 + 4)
                # Other dropped tags (serial numbers): blank their stored value when it is held elsewhere.
                elif size > 4:
                    # Zero the value stored elsewhere.
                    blank(int.from_bytes(entry[8:12], order), size)
                # Something was removed.
                removed = True
                # Leave this entry out of the new table.
                continue
            # The Exif directory pointer (tag 0x8769), noted so its serial numbers can be cleaned next.
            if tag == 0x8769:
                # The entry's value is the offset of the Exif directory.
                exif_at = int.from_bytes(entry[8:12], order)
            # Keep this entry.
            keep.append(entry)
        # The 4 bytes after the entries, the offset of the next directory, are kept as they are.
        next_ifd = bytes(data[ifd + 2 + count * 12:ifd + 6 + count * 12])
        # Write the new, smaller entry count.
        data[ifd:ifd + 2] = len(keep).to_bytes(2, order)
        # New table: kept entries, the next offset, and zero padding so the block keeps its size and every other offset stays valid.
        table = b''.join(keep) + next_ifd + bytes(12 * (count - len(keep)))
        # Put the new table in place.
        data[ifd + 2:ifd + 6 + count * 12] = table
        # The Exif directory offset found, or None.
        return exif_at

    # Bytes 4 to 8 hold the offset of the first directory.
    first = u32(4)
    # In the first directory drop the GPS pointer (0x8825); it returns the Exif directory offset.
    exif_at = clean(first, {0x8825})
    # If there is an Exif directory...
    if exif_at:
        # ...drop the body serial number (0xA431), lens serial number (0xA435) and camera serial number (0xC62F, used by DNG).
        clean(exif_at, {0xA431, 0xA435, 0xC62F})
    # The changed bytes and whether anything was removed.
    return bytes(data), removed


def strip_private(data):
    """(bytes, removed): JPEG `data` without the place it was taken (GPS) and the camera and lens serial numbers, or the
    bytes unchanged when it holds neither. Only those entries go; the picture data, the orientation and the rest of the
    EXIF stay. When the EXIF block is not in a form this can edit safely, the whole block goes (a picture kept as it is has
    no turn to lose; one with a turn is converted instead). XMP that names a GPS position is removed.

    Walks the JPEG segments in order. Limits: the XMP test is a plain search for the letters GPS, so the whole XMP block goes when
    they appear anywhere in it."""
    # Not a JPEG: return as it is.
    if data[:3] != b'\xff\xd8\xff':
        # Nothing to do.
        return data, False
    # Output begins with the 2-byte start-of-image marker; `at` is the read position after it.
    out, at, removed = bytearray(data[:2]), 2, False
    # Read segments while at least a marker and a length fit.
    while at + 4 <= len(data):
        # Segments start with 0xFF; anything else means picture data or damage, so stop.
        if data[at] != 0xFF:
            # Not at a marker: stop reading segments.
            break
        # The marker type byte.
        marker = data[at + 1]
        # FF FF is a fill byte: copy one and move on.
        if marker == 0xFF:
            # Copy one fill byte.
            out.append(0xFF)
            # Step on one byte.
            at += 1
            # Read the next marker.
            continue
        # Markers with no length (start of image, TEM, restart markers D0 to D7): copy the two bytes.
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            # Copy the two marker bytes.
            out += data[at:at + 2]
            # Step past them.
            at += 2
            # Read the next marker.
            continue
        # DA is the start of the picture scan: the rest is picture data and is copied unchanged below.
        if marker == 0xDA:
            # Stop: the picture data starts here.
            break
        # The length counts its own two bytes plus the body.
        length = int.from_bytes(data[at + 2:at + 4], 'big')
        # A length that is too short or runs past the end means damage: stop.
        if length < 2 or at + 2 + length > len(data):
            # Stop: the length is not sound.
            break
        # The whole segment: marker, length and body.
        segment = data[at:at + 2 + length]
        # The body after the marker and length.
        body = segment[4:]
        # APP1 (E1) holding Exif starts with 'Exif' and two zero bytes.
        if marker == 0xE1 and body[:6] == b'Exif\0\0':
            # Try to remove only the location and serial numbers from the TIFF part.
            try:
                # Returns the new bytes and whether anything went.
                tiff, gone = _tiff_strip(bytes(body[6:]))
                # Something was removed: rebuild the segment with the same length (the block size does not change).
                if gone:
                    # Record it.
                    removed = True
                    # Rebuild the segment: marker and length (4 bytes), the Exif label, the changed TIFF.
                    segment = segment[:4] + b'Exif\0\0' + tiff
            # The structure could not be edited safely: drop the whole Exif block instead.
            except (ValueError, IndexError):
                # Record it.
                removed = True
                # An empty segment means it is left out.
                segment = b''
        # An XMP block (labelled with Adobe's XMP namespace) that contains the letters GPS: removed whole.
        elif marker == 0xE1 and body[:29] == b'http://ns.adobe.com/xap/1.0/\0' and b'GPS' in body:
            # Record the removal.
            removed = True
            # Drop the segment.
            segment = b''
        # Add the segment (changed, original or empty).
        out += segment
        # Move past this segment.
        at += 2 + length
    # Nothing removed: give the original bytes back.
    if not removed:
        # Unchanged.
        return data, False
    # Add everything not read: the scan data and the end marker.
    out += data[at:]
    # Return the new bytes and True.
    return bytes(out), True


def strip_png_private(data):
    """(bytes, removed): PNG `data` without an `eXIf` chunk (which can hold the place it was taken) or XMP that names a GPS
    position. Every other chunk, and so every pixel, stays.

    A PNG is a signature then chunks of length (4), type (4), data and CRC (4). Removing a whole chunk keeps the others valid."""
    # Not a PNG: return as it is.
    if data[:8] != b'\x89PNG\r\n\x1a\n':
        # Nothing to do.
        return data, False
    # Output starts with the 8-byte signature; `at` is the first chunk.
    out, at, removed = bytearray(data[:8]), 8, False
    # A chunk needs at least 12 bytes (length, type, CRC).
    while at + 12 <= len(data):
        # Data length from the first four bytes (big-endian).
        length = int.from_bytes(data[at:at + 4], 'big')
        # The four-letter chunk type.
        kind = data[at + 4:at + 8]
        # Where this chunk ends: header 8 + data + 4-byte CRC.
        end = at + 12 + length
        # A chunk running past the end means damage: stop.
        if end > len(data):
            # Stop reading chunks.
            break
        # The whole chunk.
        chunk = data[at:end]
        # eXIf may hold the place the picture was taken; an iTXt chunk with Adobe's XMP keyword (near its start) that mentions GPS also goes.
        if kind == b'eXIf' or (kind == b'iTXt' and b'XML:com.adobe.xmp' in chunk[8:40] and b'GPS' in chunk):
            # Mark that something was removed and do not copy this chunk.
            removed = True
        else:
            # Keep every other chunk.
            out += chunk
        # Next chunk.
        at = end
    # Nothing removed: return the original bytes.
    if not removed:
        # Unchanged.
        return data, False
    # Add the rest unread.
    out += data[at:]
    # Result and True.
    return bytes(out), True


# The largest PNG, in bytes, that is embedded as it is as a cover (16 MB).
MAX_PNG_COVER_BYTES = 16_000_000


def jpeg_end(data):
    """The position just after the end-of-image marker of JPEG `data`, found by reading its parts in order (a marker inside the
    picture data cannot be mistaken for it), or None when no end is found.

    Segments are skipped by their length; after the start-of-scan (DA) the data is searched for the next real marker, skipping
    stuffed 00 bytes, restart markers and fill bytes."""
    # Start after the 2-byte start-of-image marker.
    at, size = 2, len(data)
    # While a marker could still fit.
    while at + 2 <= size:
        # Not a marker start: step on.
        if data[at] != 0xFF:
            # Step on one byte.
            at += 1
            # Look at the next byte.
            continue
        # The marker's type byte.
        marker = data[at + 1]
        # FF FF is a fill byte: step on one.
        if marker == 0xFF:
            # Step on one byte.
            at += 1
            # Look at the next byte.
            continue
        # D9 is the end-of-image marker: return the position after it.
        if marker == 0xD9:
            # The end of the picture.
            return at + 2
        # Markers without a length: skip two bytes.
        if marker in (0xD8, 0x01, 0x00) or 0xD0 <= marker <= 0xD7:
            # Skip the marker.
            at += 2
            # Look at the next marker.
            continue
        # A length field must fit.
        if at + 4 > size:
            # Truncated.
            return None
        # The segment length.
        length = int.from_bytes(data[at + 2:at + 4], 'big')
        # Too short: damage.
        if length < 2:
            # A bad length.
            return None
        # Skip the segment.
        at += 2 + length
        # After the scan header: skip the picture data.
        if marker == 0xDA:   # the picture data follows: skip to the next real marker
            # Look for the next FF byte.
            while True:
                # Next FF in the data.
                at = data.find(b'\xff', at)
                # None, or at the very end: no end marker.
                if at < 0 or at + 1 >= size:
                    # No marker found: no end.
                    return None
                # FF 00 is a stuffed byte, D0 to D7 a restart marker and FF a fill byte: all are part of the data.
                if data[at + 1] == 0 or 0xD0 <= data[at + 1] <= 0xD7 or data[at + 1] == 0xFF:
                    # Step over it.
                    at += 1 if data[at + 1] == 0xFF else 2
                    # Continue the search.
                    continue
                # A real marker: leave the loop and read it as a segment.
                break
    # No end found.
    return None


def front_cover(data):
    """(bytes, [plain lines]) for the picture to EMBED as a front cover (D-129, D-131). A JPEG or PNG within the cover limits (at
    most 5000 pixels on the longest side (or the person's own setting, up to 10000); JPEG at most 8 MB, PNG at most 16 MB; a JPEG with no
    turn) is used as it is, after the place it was taken and the camera's serial number are taken out of it (a setting keeps
    them). Anything else is converted once to a JPEG by the picture helper. PictureRefused for what must not be read.
    Nothing here is decoded for a picture that is kept: only its header is read.

    Side effects: writes the bytes into a scratch folder that is removed afterwards, and may run the helper. Decisions D-129 and D-131."""
    # Imported here, not at the top, to avoid a circular import between the two picture modules.
    import chapter_pictures
    # A scratch folder, removed with its contents afterwards.
    with tempfile.TemporaryDirectory(prefix='.cover-') as scratch:
        # A name for the temporary file.
        path = Path(scratch) / 'cover'
        # Write the bytes to the scratch file, because sniff and the helper work on files, not on byte strings.
        path.write_bytes(data)
        # Format by first bytes; PictureRefused for the rest.
        kind = sniff(path)
        # Size checks.
        check_file(path, kind)
        # The cover side limit (the person's setting, 5000 by default and never above the ceiling of 10000).
        side = side_limit('cover')
        # A malformed picture raises ValueError below; it is turned into a refusal.
        try:
            # A JPEG within the byte limit might be used as it is.
            if kind == 'jpeg' and len(data) <= BYTE_LIMIT['cover']:
                # Read size, components and orientation from the JPEG's own header.
                info = chapter_pictures.jpeg_info(data)
                # Grey or colour (1 or 3 components), not turned (orientation 1) and within the side limit: keep.
                if info['components'] in (1, 3) and info['orientation'] == 1 and max(info['width'], info['height']) <= side:
                    # Find the true end of the picture.
                    ended = jpeg_end(data)
                    # Remove place and serial numbers unless the person's setting keeps them; cut off any bytes after the end of the picture.
                    kept, lines = _private(data[:ended] if ended else data, strip_private, keep_location())
                    # Bytes after the end are dropped.
                    if ended and ended < len(data):
                        # Say so.
                        lines = [*lines, 'Bytes stored after the end of the picture were not kept.']
                    # The picture to embed and the lines for the person.
                    return kept, lines
            # A PNG within the byte limit might be used as it is.
            if kind == 'png' and len(data) <= MAX_PNG_COVER_BYTES:
                # Read its size from its header.
                info = chapter_pictures.png_info(data)
                # Within the side limit: keep it.
                if max(info['width'], info['height']) <= side:
                    # Remove place information unless the setting keeps it.
                    return _private(data, strip_png_private, keep_location())
        # A header that cannot be read.
        except ValueError:
            # Refuse.
            raise PictureRefused(DAMAGED) from None
        # Anything else is converted to a JPEG by the helper.
        done = prepare(path, 'cover')
        # Start from the conversion's own lines.
        lines = list(done['details'])
        # If the helper found a location or serial number in the source...
        if done['facts'].get('location') or done['facts'].get('serial'):
            # ...tell the person they were removed.
            lines.append("The place this picture was taken and the camera's serial number were removed.")
        # The new bytes and lines.
        return done['data'], lines


def scaled_size(width, height, side):
    """(width, height) once scaled by one factor so that the longest side is at most `side` (never enlarged, each side rounded
    to the nearest whole pixel, at least 1): IR-1.

    Pure arithmetic; returns a pair of whole numbers."""
    # The longer of the two sides.
    longest = max(width, height)
    # Already small enough: unchanged, never enlarged.
    if longest <= side:
        # Return the size unchanged.
        return width, height
    # One factor for both sides keeps the shape.
    factor = side / longest
    # Round each side to the nearest whole pixel (Python's round goes to the even number at exactly .5) and never below 1.
    return max(1, round(width * factor)), max(1, round(height * factor))


def convert_carried_cover(data, max_bytes=None):
    """A cover picture that is carried inside a media file, made into a JPEG of at most the cover size, for an output that
    cannot hold its format (D-131). The format may be any this module reads, GIF, TIFF and BMP included. Returns
    {'data', 'width', 'height', 'kind', 'details', 'facts', 'source_size': (w, h)}; PictureRefused when it cannot be read.

    Side effects: a scratch folder holds the bytes while the helper works; removed afterwards."""
    # A scratch folder, removed with its contents afterwards.
    with tempfile.TemporaryDirectory(prefix='.cover-') as scratch:
        # A file to hand to the helper.
        path = Path(scratch) / 'cover'
        # Write the carried picture's bytes.
        path.write_bytes(data)
        # Convert it, accepting GIF, TIFF and BMP, within `max_bytes` if given.
        done = prepare(path, 'cover', carried=True, max_bytes=max_bytes)
    # Add the source's size as a pair, from the header facts.
    done['source_size'] = (done['facts'].get('width') or 0, done['facts'].get('height') or 0)
    # The result dict.
    return done


def predict_carried_cover(data):
    """(kind, source size, size after conversion) from the header only, to say what a conversion would do before the job.

    Side effects: writes a temporary file and runs the helper for the header only. PictureRefused when it cannot be read."""
    # A scratch folder, removed afterwards.
    with tempfile.TemporaryDirectory(prefix='.cover-') as scratch:
        # A file to hand to the helper.
        path = Path(scratch) / 'cover'
        # Write the bytes.
        path.write_bytes(data)
        # Header checks only, nothing decoded.
        kind, facts = read_header(path, carried=True)
    # Source size from the header.
    width, height = facts.get('width') or 0, facts.get('height') or 0
    # What the size would be after conversion.
    return kind, (width, height), scaled_size(width, height, side_limit('cover'))


def _private(data, strip, keep):
    """Applies `strip` (strip_private or strip_png_private) to `data` unless `keep` is true (the person's setting). Returns the
    bytes and a list holding one sentence when something was removed, else an empty list."""
    # The person keeps location: nothing is changed or said.
    if keep:
        # Unchanged data and no message.
        return data, []
    # Run the stripper.
    data, removed = strip(data)
    # A list with the message only if something went.
    return data, (["The place this picture was taken and the camera's serial number were removed."] if removed else [])


# ---------------------------------------------------------------- black bars (IR-11): offered, never done by themselves
def bars_offer(bars, width, height):
    """None, or {'crop': {'x','y','w','h'}, 'text': plain sentence} for the black bars the helper found on a picture of
    `width` by `height` pixels (`bars`: {'top','bottom','left','right'} in pixels). The offer is made only when bars lie on two
    opposite sides, each at least 2% of that dimension, the two within 2% (or 4 pixels) of each other, and at least half of
    the picture remains. Bars on all four sides ("a window box") are offered as one crop when both pairs qualify. Nothing is
    ever cropped because of this: the person sees before and after first (D-133)."""
    # Whole numbers for each side, 0 when missing.
    bars = {side: int(bars.get(side) or 0) for side in ('top', 'bottom', 'left', 'right')}

    # True when two opposite bars are at least 2% of the length (and 1 pixel) and nearly equal (within 2% or 4 pixels).
    def pair(low, high, length):
        # Both bars must be big enough and about equal.
        return (min(low, high) >= max(1, length * 0.02) and abs(low - high) <= max(4, length * 0.02))

    # Bars above and below.
    vertical = pair(bars['top'], bars['bottom'], height)
    # Bars on the left and right.
    horizontal = pair(bars['left'], bars['right'], width)
    # Neither pair qualifies: no offer.
    if not vertical and not horizontal:
        # No offer.
        return None
    # The crop's top-left corner.
    x, y = (bars['left'] if horizontal else 0), (bars['top'] if vertical else 0)
    # Its width and height: the picture minus the qualifying bars.
    w, h = width - (bars['left'] + bars['right'] if horizontal else 0), height - (bars['top'] + bars['bottom'] if vertical else 0)
    # Nothing left, or less than half the picture remains: no offer.
    if w <= 0 or h <= 0 or w * h * 2 < width * height:
        # No offer: too little of the picture would remain.
        return None
    # Words for where the bars are.
    where = 'above and below' if vertical and not horizontal else 'on both sides' if horizontal and not vertical else 'all round'
    # The size phrases.
    sizes = []
    # Vertical bars: two sizes or one.
    if vertical:
        # One sentence per pair: two sizes when they differ, one when equal.
        sizes.append(f'{bars["top"]} pixels above and {bars["bottom"]} below' if bars['top'] != bars['bottom']
                     else f'{bars["top"]} pixels each')
    # Horizontal bars.
    if horizontal:
        # The same for the left and right bars.
        sizes.append(f'{bars["left"]} pixels on the left and {bars["right"]} on the right' if bars['left'] != bars['right']
                     else f'{bars["left"]} pixels each')
    # The offer: the crop rectangle and the sentence for the person.
    return {'crop': {'x': x, 'y': y, 'w': w, 'h': h},
            'text': f'Black bars found {where} ({"; ".join(sizes)}).'}


def offer_bars(environ=None):
    """The setting "Offer to remove black bars" (on unless switched off). It only decides whether the offer is made.

    `environ` as for `side_limit`; the setting is MEEDYA_OFFER_BARS, and only the text "0" switches the offer off."""
    # Use the real environment unless a test passed its own.
    environ = os.environ if environ is None else environ
    # Only exactly "0" switches the offer off.
    return str(environ.get('MEEDYA_OFFER_BARS', '1')).strip() != '0'
