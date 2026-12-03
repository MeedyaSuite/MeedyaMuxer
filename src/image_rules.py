# Picture rules: what pictures are accepted, how big they may be, and how they are read (D-129 to D-133).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Packages IL1 and IL2 of docs/plans/image-limits-and-conversion.md; the rule numbers IR-n are that plan's section 4.

This is the one place that knows the picture formats, the size limits and the refusal texts. Every picture file the person
chooses (a chapter picture, a poster, a cover) goes through `prepare`, which

  1. checks the file size and recognises the format by the file's first bytes, never by its name (IR-2),
  2. asks the helper `ImagePrepare` (its own process, src/image_prepare.swift) for the picture's header only, and refuses an
     over-large picture before anything is decoded (IR-4),
  3. has the helper shrink the picture WHILE decoding it, turn it, flatten transparency onto black and write a JPEG or PNG
     (IR-5 to IR-10), so that memory follows the size of the result and not the size of the source.

Refusals are plain sentences that end "Nothing was changed." (IR-13). Runs only the helper, with an argument list.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time

# ---------------------------------------------------------------- limits (IR-1, IR-4, IR-9)
COVER_SIDE = 5000                 # cover art: longest side (owner, 3 December 2026)
CHAPTER_SIDE = 2160               # chapter pictures: longest side
COVER_FLOOR, CHAPTER_FLOOR = 600, 640   # the lowest a setting may be
MAX_FILE_BYTES = 50_000_000       # a picture file larger than this is refused
MAX_SVG_BYTES = 5_000_000
MAX_SIDE = 16_384                 # wider or taller than this is refused, from the header
MAX_PIXELS = 268_435_456          # 16384 x 16384, width x height
MAX_WHOLE_PIXELS = 150_000_000    # formats the reader cannot shrink while decoding (measured: 583 MB at 144 million)
MAX_PALETTE_PIXELS = 64_000_000   # palette and interlaced PNG: measured decoded whole, 4 bytes a pixel (1.07 GB at 256 million)
TIMEOUT = 60                      # seconds the helper may take
SVG_TIMEOUT = 20                  # a drawing that takes longer than this is stopped (CoreSVG's own cost cannot be predicted)
HELPER_MEMORY_MB = 3000           # the helper stops itself above this (it is also stopped from outside at 1.3 times this)
SVG_MEMORY_MB = 1500              # the same for drawing an SVG
MAX_REPLY = 1_000_000
QUALITIES = (90, 82, 74, 66, 58)
BYTE_LIMIT = {'chapter': 2_000_000, 'cover': 8_000_000, 'ogg-cover': 1_000_000}
ROLES = ('cover', 'chapter')
ACCEPTED_TEXT = 'PNG, JPEG, SVG, AVIF, HEIC, JPEG XL and WebP'
NAMES = {'png': 'PNG', 'jpeg': 'JPEG', 'webp': 'WebP', 'jxl': 'JPEG XL', 'avif': 'AVIF', 'heic': 'HEIC', 'svg': 'SVG',
         'gif': 'GIF', 'tiff': 'TIFF', 'bmp': 'BMP'}   # the last three are read only when they are carried inside a file
# The type identifiers (Apple's uniform types) that must be among those ImageIO reports for each format.
SYSTEM_TYPES = {'png': ('public.png',), 'jpeg': ('public.jpeg',), 'webp': ('org.webmproject.webp',),
                'jxl': ('public.jpeg-xl',), 'avif': ('public.avif',),
                'heic': ('public.heic', 'public.heif', 'public.heics'), 'gif': ('com.compuserve.gif',),
                'tiff': ('public.tiff',), 'bmp': ('com.microsoft.bmp',)}
WHOLE_DECODE = ('webp', 'jxl', 'gif', 'tiff', 'bmp')
MOVING_TYPES = ('public.png', 'org.webmproject.webp', 'public.avis', 'public.jpeg-xl', 'public.heics')


class PictureRefused(ValueError):
    """A plain refusal that is shown to the person as it stands."""


# ---------------------------------------------------------------- settings (S2): only ever lowered
def side_limit(role, environ=None):
    """The longest side allowed for `role`: the owner's number, or lower when the person's setting says so. The setting
    arrives as MEEDYA_COVER_SIDE or MEEDYA_CHAPTER_SIDE; a higher or unreadable value gives the owner's number."""
    environ = os.environ if environ is None else environ
    ceiling, floor, name = ((COVER_SIDE, COVER_FLOOR, 'MEEDYA_COVER_SIDE') if role == 'cover'
                            else (CHAPTER_SIDE, CHAPTER_FLOOR, 'MEEDYA_CHAPTER_SIDE'))
    try:
        value = int(str(environ.get(name, ceiling)).strip())
    except ValueError:
        return ceiling
    return max(floor, min(ceiling, value))


def keep_location(environ=None):
    """True when the person chose to keep the place and camera serial number in a picture they choose (default: removed)."""
    environ = os.environ if environ is None else environ
    return str(environ.get('MEEDYA_KEEP_LOCATION', '0')).strip() == '1'


# ---------------------------------------------------------------- messages (plan section 5.5)
def refuse_text(what):
    return f'{what} Nothing was changed.'


DAMAGED = refuse_text('This picture could not be read (it may be damaged).')
MISMATCH = refuse_text('This picture is damaged or not what it claims to be.')
TOO_HEAVY = refuse_text('This picture needs more memory to read than the app allows, so it was stopped. Save it as a smaller '
                        'PNG or JPEG and choose it again.')
TOO_SLOW = refuse_text('This picture took too long to read, so it was stopped. Save it as a simpler PNG or JPEG and choose '
                       'it again.')


def not_accepted(name):
    return refuse_text(f'This picture is {name}. The app accepts {ACCEPTED_TEXT} pictures. Save it in one of those '
                       'formats and choose it again.')


def too_big(width, height, whole=None, palette=False):
    if palette:
        limit = (f'The largest the app reads for a PNG picture with a colour palette or interlacing is {MAX_PALETTE_PIXELS // 1_000_000} '
                 'million pixels in all, because such a picture has to be opened whole. Save it as a plain full-colour PNG or '
                 'JPEG, or make a smaller copy, and choose that.')
    elif whole:
        limit = (f'The largest the app reads for {whole} pictures is {MAX_WHOLE_PIXELS // 1_000_000} million pixels in '
                 'all, so that reading it cannot run the Mac short of memory. Make a smaller copy and choose that.')
    else:
        limit = (f'The largest the app reads is {MAX_SIDE} pixels on a side and {MAX_PIXELS // 1_000_000} million pixels '
                 'in all, so that reading it cannot run the Mac short of memory. Make a smaller copy and choose that.')
    return refuse_text(f'This picture is {width} by {height} pixels. {limit}')


def file_too_big(size, limit):
    return refuse_text(f'This picture file is {size / 1e6:.0f} MB; the largest accepted is {limit // 1_000_000} MB.')


def not_readable_here(name):
    return refuse_text(f"This Mac's macOS cannot read {name} pictures. Save it as PNG or JPEG and choose it again.")


# ---------------------------------------------------------------- recognising a format (IR-2)
HEIC_BRANDS = {b'heic', b'heix', b'heim', b'heis', b'hevc', b'hevx', b'mif1', b'msf1'}
AVIF_BRANDS = {b'avif', b'avis'}


def _text_head(head):
    """The leading text of an XML or SVG file, or None when the bytes are not UTF-8 or UTF-16 text."""
    for bom, codec in ((b'\xef\xbb\xbf', 'utf-8'), (b'\xff\xfe', 'utf-16'), (b'\xfe\xff', 'utf-16')):
        if head.startswith(bom):
            try:
                return head.decode(codec, errors='replace').lstrip('﻿')
            except UnicodeError:
                return None
    if b'\0' in head[:200]:
        return None
    return head.decode('utf-8', errors='replace')


def _svg_root(text):
    """True when the first element of `text` (after the XML declaration, comments and a DOCTYPE) is `svg`."""
    at, length = 0, len(text)
    while at < length:
        while at < length and text[at].isspace():
            at += 1
        if text.startswith('<?', at):
            end = text.find('?>', at)
        elif text.startswith('<!--', at):
            end = text.find('-->', at)
            end = end + 1 if end >= 0 else -1
        elif text.startswith('<!', at):          # a DOCTYPE, with or without an internal subset
            depth, end, index = 0, -1, at + 2
            while index < length:
                if text[index] == '[':
                    depth += 1
                elif text[index] == ']':
                    depth -= 1
                elif text[index] == '>' and depth <= 0:
                    end = index - 1
                    break
                index += 1
        else:
            return bool(re.match(r'<(?:[A-Za-z_][\w.-]*:)?svg[\s/>]', text[at:at + 80]))
        if end < 0:
            return False
        at = end + 2
    return False


def sniff(path, carried=False):
    """The format of the picture file at `path` from its first bytes: 'png', 'jpeg', 'webp', 'jxl', 'avif', 'heic' or 'svg'.
    PictureRefused, naming the format when it is a known one, for everything else (GIF, TIFF, BMP, PDF, PSD, camera RAW,
    ICO, video, anything unknown). Reads at most 64 KB. A picture that is already carried inside a media file is not an
    input the person chose, so with `carried=True` GIF, TIFF and BMP are named too ('gif', 'tiff', 'bmp') and left for the
    conversion to a JPEG (IR-2, IR-8)."""
    try:
        with open(path, 'rb') as file:
            head = file.read(65536)
    except OSError:
        raise PictureRefused(refuse_text('The picture file could not be read.')) from None
    if not head:
        raise PictureRefused(DAMAGED)   # an empty file is a damaged picture, not an unknown kind
    if head[:8] == b'\x89PNG\r\n\x1a\n':
        return 'png'
    if head[:3] == b'\xff\xd8\xff':
        return 'jpeg'
    if head[:4] == b'RIFF' and head[8:12] == b'WEBP':
        return 'webp'
    if head[:2] == b'\xff\x0a' or head[:12] == b'\x00\x00\x00\x0cJXL \r\n\x87\n':
        return 'jxl'
    if head[4:8] == b'ftyp':
        size = int.from_bytes(head[:4], 'big')
        brands = {head[8:12]} | {head[i:i + 4] for i in range(16, min(size if size >= 16 else 16, len(head)) - 3, 4)}
        if brands & AVIF_BRANDS:
            return 'avif'
        if brands & HEIC_BRANDS:
            return 'heic'
        raise PictureRefused(not_accepted('a video or audio file'))
    if head[:6] in (b'GIF87a', b'GIF89a'):
        if carried:
            return 'gif'
        raise PictureRefused(not_accepted('a GIF'))
    if head[:4] in (b'II*\0', b'MM\0*', b'IIU\0', b'IIRO', b'IIRS'):
        if carried and head[:4] in (b'II*\0', b'MM\0*'):
            return 'tiff'
        raise PictureRefused(not_accepted('a TIFF or camera RAW file'))
    if head[:2] == b'BM':
        if carried:
            return 'bmp'
        raise PictureRefused(not_accepted('a BMP'))
    if head[:4] == b'%PDF':
        raise PictureRefused(not_accepted('a PDF'))
    if head[:4] == b'8BPS':
        raise PictureRefused(not_accepted('a Photoshop file'))
    if head[:4] == b'\0\0\x01\0':
        raise PictureRefused(not_accepted('an icon file'))
    if head[:4] in (b'\x1a\x45\xdf\xa3', b'OggS') or head[:4] == b'RIFF' or head[:3] == b'FLV':
        raise PictureRefused(not_accepted('a video or audio file'))
    if head[:2] == b'\x1f\x8b':
        raise PictureRefused(refuse_text('This picture is compressed (gzip, as an SVGZ file would be). The app accepts '
                                         f'{ACCEPTED_TEXT} pictures; save an SVG without compression and choose it again.'))
    text = _text_head(head)
    if text is not None and _svg_root(text):
        return 'svg'
    raise PictureRefused(not_accepted('not one of those formats'))


def png_class(path):
    """(colour type, bit depth, interlaced) from a PNG file's header, or None."""
    with open(path, 'rb') as file:
        head = file.read(33)
    if len(head) < 29 or head[12:16] != b'IHDR':
        return None
    return head[25], head[24], head[28] == 1


def decoded_whole(kind, path):
    """The reader name for a picture that is decoded whole before it can be shrunk, else None. WebP and JPEG XL are; so is a
    PNG with a colour palette or an interlaced PNG (measured: 1.07 GB for 16000 by 16000, where a plain RGBA PNG needs 141 MB)."""
    if kind in WHOLE_DECODE:
        return NAMES[kind]
    if kind == 'png':
        info = png_class(path)
        if info and (info[0] == 3 or info[2]):
            return 'palette'
    return None


# ---------------------------------------------------------------- the header check (IR-4)
def check_header(facts, kind, path=None):
    """PictureRefused unless the header facts from the helper's `inspect` are within the safety limits. Nothing is decoded."""
    width, height = facts.get('width') or 0, facts.get('height') or 0
    if not isinstance(width, int) or not isinstance(height, int) or width <= 0 or height <= 0:
        raise PictureRefused(MISMATCH)
    if width > MAX_SIDE or height > MAX_SIDE or width * height > MAX_PIXELS:
        raise PictureRefused(too_big(width, height))
    whole = decoded_whole(kind, path) if path else (NAMES[kind] if kind in WHOLE_DECODE else None)
    if whole == 'palette':
        if width * height > MAX_PALETTE_PIXELS:
            raise PictureRefused(too_big(width, height, palette=True))
    elif whole and width * height > MAX_WHOLE_PIXELS:
        raise PictureRefused(too_big(width, height, whole=whole))


# ---------------------------------------------------------------- the helper
def helper_path():
    """ImagePrepare: MEEDYA_IMAGE_PREPARE (the tests), else Contents/MacOS beside Contents/Resources."""
    return os.environ.get('MEEDYA_IMAGE_PREPARE') or str(Path(__file__).resolve().parent.parent / 'MacOS' / 'ImagePrepare')


def _resident_mb(pid):
    """Resident memory of process `pid` in MB, or 0 when it cannot be read (macOS does not enforce RLIMIT_AS or
    RLIMIT_DATA, so the memory ceiling is a watchdog: the helper watches itself, and this watches the helper)."""
    try:
        done = subprocess.run(['/bin/ps', '-o', 'rss=', '-p', str(pid)], capture_output=True, timeout=5)
        return int(done.stdout.strip() or 0) / 1024
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0


def _call(request):
    """Run the helper with `request` (a dict). The reply dict, or PictureRefused with the helper's plain sentence. An SVG
    drawing has its own, shorter time limit, and every call has a memory ceiling: the helper ends itself above it, and if it
    does not, the helper is killed from here."""
    svg = request.get('command') == 'svg'
    timeout = SVG_TIMEOUT if svg else TIMEOUT
    memory = SVG_MEMORY_MB if svg else HELPER_MEMORY_MB
    request = dict(request, memoryMB=memory)
    environment = {'HOME': os.environ.get('HOME', ''), 'TMPDIR': os.environ.get('TMPDIR', '/tmp')}
    try:
        process = subprocess.Popen([helper_path()], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   env=environment)
    except OSError:
        raise PictureRefused(DAMAGED) from None
    deadline, payload = time.monotonic() + timeout, json.dumps(request).encode()
    try:
        while True:
            try:
                stdout, _stderr = process.communicate(input=payload, timeout=0.25)
                break
            except subprocess.TimeoutExpired:
                payload = None
                if time.monotonic() > deadline or _resident_mb(process.pid) > memory * 1.3:
                    process.kill()
                    process.communicate()
                    raise PictureRefused(TOO_SLOW if time.monotonic() > deadline else TOO_HEAVY) from None
    except BaseException:
        process.kill()
        raise
    try:
        reply = json.loads(stdout[:MAX_REPLY].decode(errors='replace') or '{}')
    except ValueError:
        reply = {}
    if process.returncode == 2 and isinstance(reply.get('error'), str):
        raise PictureRefused(reply['error'])
    if process.returncode or not isinstance(reply, dict):
        raise PictureRefused(DAMAGED)
    return reply


_FORMATS = {}


def formats():
    """What this macOS can read, asked of the helper once per run: {'read': [...], 'svg': bool, 'macOS': str}."""
    key = helper_path()
    if key not in _FORMATS:
        _FORMATS[key] = _call({'command': 'formats'})
    return _FORMATS[key]


def check_readable(kind):
    """PictureRefused, naming the format, when this Mac's macOS cannot read it (never assumed; asked at run time)."""
    found = formats()
    if kind == 'svg':
        if not found.get('svg'):
            raise PictureRefused(not_readable_here('SVG'))
        return
    if not any(item in (found.get('read') or []) for item in SYSTEM_TYPES[kind]):
        raise PictureRefused(not_readable_here(NAMES[kind]))


def inspect(path):
    return _call({'command': 'inspect', 'path': str(path)})


def check_file(path, kind):
    size = Path(path).stat().st_size
    limit = MAX_SVG_BYTES if kind == 'svg' else MAX_FILE_BYTES
    if size > limit:
        raise PictureRefused(file_too_big(size, limit))
    if size == 0:
        raise PictureRefused(DAMAGED)


def read_header(path, carried=False):
    """(kind, facts) of a picture file after the file size, format, run-time readability and header checks. Nothing is
    decoded and nothing is written. PictureRefused otherwise."""
    path = Path(path).expanduser().absolute()
    if not path.is_file():
        raise PictureRefused(refuse_text('The picture file does not exist.'))
    kind = sniff(path, carried)
    check_file(path, kind)
    check_readable(kind)
    if kind == 'svg':
        return kind, {}
    facts = inspect(path)
    expected = SYSTEM_TYPES[kind] + (('public.avis',) if kind == 'avif' else ()) + (('public.avci',) if kind == 'heic' else ())
    if facts.get('type') not in expected:
        raise PictureRefused(MISMATCH)
    check_header(facts, kind, path)
    return kind, facts


def details(kind, facts, reply, limit_text, svg_notes=()):
    """The plain lines that say what was done to a picture (S10). Not loss items: nothing the file had is lost."""
    lines = []
    frames = facts.get('frames') or reply.get('frames') or 1
    if kind == 'heic' and frames > 1 and facts.get('type') != 'public.heics':
        lines.append(f'This HEIC file holds {frames} pictures; its main picture is used.')
    elif frames > 1 and (facts.get('type') in MOVING_TYPES or kind in ('png', 'webp', 'avif', 'jxl')):
        lines.append('This is a moving picture; only its first frame is used.')
    if kind not in ('jpeg',):
        lines.append(f'Converted from {NAMES[kind]} to {reply.get("format", "JPEG")}.')
    sw, sh = reply.get('sourceWidth') or 0, reply.get('sourceHeight') or 0
    if sw and (reply['width'] < sw or reply['height'] < sh) and kind != 'svg':
        lines.append(f'Scaled down from {sw} × {sh} to {reply["width"]} × {reply["height"]} pixels ({limit_text}).')
    if reply.get('hasAlpha') and kind != 'svg':
        lines.append('Transparency filled with black.')
    if reply.get('turned'):
        lines.append('Turned as its camera said.')
    if reply.get('colorModel') == 'CMYK' and reply.get('profile') in ('', None, 'Generic CMYK Profile'):
        lines.append('This CMYK picture has no colour profile, so its colours may be slightly off.')
    lines.extend(svg_notes)
    lines.extend(f'The picture was {note}.' for note in reply.get('steps') or [])
    return lines


def prepare(path, role, fmt='jpeg', crop=None, detect_bars=False, kind=None, facts=None, max_bytes=None, carried=False):
    """Read the picture file `path` and make it a JPEG (or PNG when `fmt='png'`) of at most the role's longest side.

    Returns {'data': bytes, 'width', 'height', 'format', 'kind' (the source format), 'details': [lines], 'bars': {...}?}.
    PictureRefused for anything that must not be read. Decoding happens in the helper, in its own process, shrunk while it
    is decoded; `crop` ({'x','y','w','h'} in the result's own pixels) and `detect_bars` work on the shrunk picture."""
    if role not in ROLES:
        raise ValueError('role must be cover or chapter')
    path = Path(path).expanduser().absolute()
    if kind is None:
        kind, facts = read_header(path, carried)
    side = side_limit(role)
    limit = max_bytes or BYTE_LIMIT[role]
    with tempfile.TemporaryDirectory(prefix='.picture-') as scratch:
        out = Path(scratch) / ('out.png' if fmt == 'png' else 'out.jpg')
        request = {'command': 'prepare', 'path': str(path), 'maxSide': side, 'format': fmt, 'qualities': list(QUALITIES),
                   'maxBytes': limit, 'out': str(out), 'detectBars': bool(detect_bars)}
        notes = ()
        if kind == 'svg':
            import svg_clean
            cleaned = svg_clean.clean_file(path, Path(scratch) / 'svg')
            request.update(command='svg', path=str(cleaned['path']))
            notes = tuple(cleaned['notes'])
        if crop:
            request['crop'] = crop
        reply = _call(request)
        try:
            data = out.read_bytes()
        except OSError:
            raise PictureRefused(DAMAGED) from None
    if not data or max(reply.get('width') or 0, reply.get('height') or 0) > side:
        raise PictureRefused(MISMATCH)
    if reply.get('sha256') != hashlib.sha256(data).hexdigest():
        raise PictureRefused(MISMATCH)   # the file written is not the one the helper says it wrote
    reply['format'] = 'PNG' if fmt == 'png' else 'JPEG'
    limit_text = 'the largest cover picture' if role == 'cover' else 'the largest chapter picture'
    result = {'data': data, 'width': reply['width'], 'height': reply['height'], 'format': fmt, 'kind': kind,
              'facts': facts or {}, 'details': details(kind, facts or {}, reply, limit_text, notes)}
    if reply.get('bars') is not None:
        result['bars'] = reply['bars']
    return result


# ---------------------------------------------------------------- location and camera serial number (Q2, applied from the
# owner's privacy principle): a JPEG kept byte for byte loses only these, and nothing else in it changes
def _size_of(kind, count):
    return {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8, 13: 4}.get(kind, 1) * count


def _tiff_strip(tiff):
    """The TIFF part of an Exif block with the GPS directory and the camera and lens serial numbers removed, as
    (new bytes, whether anything was removed). ValueError when the structure is not what is expected."""
    if len(tiff) < 8 or tiff[:2] not in (b'II', b'MM'):
        raise ValueError('not TIFF')
    order = 'little' if tiff[:2] == b'II' else 'big'
    data = bytearray(tiff)
    removed = False

    def u16(at):
        return int.from_bytes(data[at:at + 2], order)

    def u32(at):
        return int.from_bytes(data[at:at + 4], order)

    def blank(offset, length):
        if offset + length > len(data):
            raise ValueError('outside')
        data[offset:offset + length] = bytes(length)

    def clean(ifd, drop, depth=0):
        nonlocal removed
        if depth > 2 or ifd + 2 > len(data):
            raise ValueError('bad IFD')
        count = u16(ifd)
        if ifd + 2 + count * 12 + 4 > len(data):
            raise ValueError('bad IFD')
        entries = [bytes(data[ifd + 2 + n * 12:ifd + 14 + n * 12]) for n in range(count)]
        keep, exif_at = [], None
        for entry in entries:
            tag = int.from_bytes(entry[:2], order)
            if tag in drop:
                kind, items = int.from_bytes(entry[2:4], order), int.from_bytes(entry[4:8], order)
                size = _size_of(kind, items)
                if tag == 0x8825:                       # the GPS directory: blank its entries and their values
                    gps = int.from_bytes(entry[8:12], order)
                    if gps + 2 <= len(data):
                        gps_count = u16(gps)
                        for n in range(min(gps_count, 64)):
                            at = gps + 2 + n * 12
                            if at + 12 > len(data):
                                raise ValueError('outside')
                            g_kind, g_items = u16(at + 2), u32(at + 4)
                            g_size = _size_of(g_kind, g_items)
                            if g_size > 4:
                                blank(u32(at + 8), g_size)
                        blank(gps, 2 + gps_count * 12 + 4)
                elif size > 4:
                    blank(int.from_bytes(entry[8:12], order), size)
                removed = True
                continue
            if tag == 0x8769:
                exif_at = int.from_bytes(entry[8:12], order)
            keep.append(entry)
        next_ifd = bytes(data[ifd + 2 + count * 12:ifd + 6 + count * 12])
        data[ifd:ifd + 2] = len(keep).to_bytes(2, order)
        table = b''.join(keep) + next_ifd + bytes(12 * (count - len(keep)))
        data[ifd + 2:ifd + 6 + count * 12] = table
        return exif_at

    first = u32(4)
    exif_at = clean(first, {0x8825})
    if exif_at:
        clean(exif_at, {0xA431, 0xA435, 0xC62F})
    return bytes(data), removed


def strip_private(data):
    """(bytes, removed): JPEG `data` without the place it was taken (GPS) and the camera and lens serial numbers, or the
    bytes unchanged when it holds neither. Only those entries go; the picture data, the orientation and the rest of the
    EXIF stay. When the EXIF block is not in a form this can edit safely, the whole block goes (a picture kept as it is has
    no turn to lose; one with a turn is converted instead). XMP that names a GPS position is removed."""
    if data[:3] != b'\xff\xd8\xff':
        return data, False
    out, at, removed = bytearray(data[:2]), 2, False
    while at + 4 <= len(data):
        if data[at] != 0xFF:
            break
        marker = data[at + 1]
        if marker == 0xFF:
            out.append(0xFF)
            at += 1
            continue
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            out += data[at:at + 2]
            at += 2
            continue
        if marker == 0xDA:
            break
        length = int.from_bytes(data[at + 2:at + 4], 'big')
        if length < 2 or at + 2 + length > len(data):
            break
        segment = data[at:at + 2 + length]
        body = segment[4:]
        if marker == 0xE1 and body[:6] == b'Exif\0\0':
            try:
                tiff, gone = _tiff_strip(bytes(body[6:]))
                if gone:
                    removed = True
                    segment = segment[:4] + b'Exif\0\0' + tiff
            except (ValueError, IndexError):
                removed = True
                segment = b''
        elif marker == 0xE1 and body[:29] == b'http://ns.adobe.com/xap/1.0/\0' and b'GPS' in body:
            removed = True
            segment = b''
        out += segment
        at += 2 + length
    if not removed:
        return data, False
    out += data[at:]
    return bytes(out), True


def strip_png_private(data):
    """(bytes, removed): PNG `data` without an `eXIf` chunk (which can hold the place it was taken) or XMP that names a GPS
    position. Every other chunk, and so every pixel, stays."""
    if data[:8] != b'\x89PNG\r\n\x1a\n':
        return data, False
    out, at, removed = bytearray(data[:8]), 8, False
    while at + 12 <= len(data):
        length = int.from_bytes(data[at:at + 4], 'big')
        kind = data[at + 4:at + 8]
        end = at + 12 + length
        if end > len(data):
            break
        chunk = data[at:end]
        if kind == b'eXIf' or (kind == b'iTXt' and b'XML:com.adobe.xmp' in chunk[8:40] and b'GPS' in chunk):
            removed = True
        else:
            out += chunk
        at = end
    if not removed:
        return data, False
    out += data[at:]
    return bytes(out), True


MAX_PNG_COVER_BYTES = 16_000_000


def jpeg_end(data):
    """The position just after the end-of-image marker of JPEG `data`, found by reading its parts in order (a marker inside the
    picture data cannot be mistaken for it), or None when no end is found."""
    at, size = 2, len(data)
    while at + 2 <= size:
        if data[at] != 0xFF:
            at += 1
            continue
        marker = data[at + 1]
        if marker == 0xFF:
            at += 1
            continue
        if marker == 0xD9:
            return at + 2
        if marker in (0xD8, 0x01, 0x00) or 0xD0 <= marker <= 0xD7:
            at += 2
            continue
        if at + 4 > size:
            return None
        length = int.from_bytes(data[at + 2:at + 4], 'big')
        if length < 2:
            return None
        at += 2 + length
        if marker == 0xDA:   # the picture data follows: skip to the next real marker
            while True:
                at = data.find(b'\xff', at)
                if at < 0 or at + 1 >= size:
                    return None
                if data[at + 1] == 0 or 0xD0 <= data[at + 1] <= 0xD7 or data[at + 1] == 0xFF:
                    at += 1 if data[at + 1] == 0xFF else 2
                    continue
                break
    return None


def front_cover(data):
    """(bytes, [plain lines]) for the picture to EMBED as a front cover (D-129, D-131). A JPEG or PNG within the cover limits (at
    most 5000 pixels on the longest side, or the person's lower setting; JPEG at most 8 MB, PNG at most 16 MB; a JPEG with no
    turn) is used as it is, after the place it was taken and the camera's serial number are taken out of it (a setting keeps
    them). Anything else is converted once to a JPEG by the picture helper. PictureRefused for what must not be read.
    Nothing here is decoded for a picture that is kept: only its header is read."""
    import chapter_pictures
    with tempfile.TemporaryDirectory(prefix='.cover-') as scratch:
        path = Path(scratch) / 'cover'
        path.write_bytes(data)
        kind = sniff(path)
        check_file(path, kind)
        side = side_limit('cover')
        try:
            if kind == 'jpeg' and len(data) <= BYTE_LIMIT['cover']:
                info = chapter_pictures.jpeg_info(data)
                if info['components'] in (1, 3) and info['orientation'] == 1 and max(info['width'], info['height']) <= side:
                    ended = jpeg_end(data)
                    kept, lines = _private(data[:ended] if ended else data, strip_private, keep_location())
                    if ended and ended < len(data):
                        lines = [*lines, 'Bytes stored after the end of the picture were not kept.']
                    return kept, lines
            if kind == 'png' and len(data) <= MAX_PNG_COVER_BYTES:
                info = chapter_pictures.png_info(data)
                if max(info['width'], info['height']) <= side:
                    return _private(data, strip_png_private, keep_location())
        except ValueError:
            raise PictureRefused(DAMAGED) from None
        done = prepare(path, 'cover')
        lines = list(done['details'])
        if done['facts'].get('location') or done['facts'].get('serial'):
            lines.append("The place this picture was taken and the camera's serial number were removed.")
        return done['data'], lines


def scaled_size(width, height, side):
    """(width, height) once scaled by one factor so that the longest side is at most `side` (never enlarged, each side rounded
    to the nearest whole pixel, at least 1): IR-1."""
    longest = max(width, height)
    if longest <= side:
        return width, height
    factor = side / longest
    return max(1, round(width * factor)), max(1, round(height * factor))


def convert_carried_cover(data, max_bytes=None):
    """A cover picture that is carried inside a media file, made into a JPEG of at most the cover size, for an output that
    cannot hold its format (D-131). The format may be any this module reads, GIF, TIFF and BMP included. Returns
    {'data', 'width', 'height', 'kind', 'details', 'facts', 'source_size': (w, h)}; PictureRefused when it cannot be read."""
    with tempfile.TemporaryDirectory(prefix='.cover-') as scratch:
        path = Path(scratch) / 'cover'
        path.write_bytes(data)
        done = prepare(path, 'cover', carried=True, max_bytes=max_bytes)
    done['source_size'] = (done['facts'].get('width') or 0, done['facts'].get('height') or 0)
    return done


def predict_carried_cover(data):
    """(kind, source size, size after conversion) from the header only, to say what a conversion would do before the job."""
    with tempfile.TemporaryDirectory(prefix='.cover-') as scratch:
        path = Path(scratch) / 'cover'
        path.write_bytes(data)
        kind, facts = read_header(path, carried=True)
    width, height = facts.get('width') or 0, facts.get('height') or 0
    return kind, (width, height), scaled_size(width, height, side_limit('cover'))


def _private(data, strip, keep):
    if keep:
        return data, []
    data, removed = strip(data)
    return data, (["The place this picture was taken and the camera's serial number were removed."] if removed else [])


# ---------------------------------------------------------------- black bars (IR-11): offered, never done by themselves
def bars_offer(bars, width, height):
    """None, or {'crop': {'x','y','w','h'}, 'text': plain sentence} for the black bars the helper found on a picture of
    `width` by `height` pixels (`bars`: {'top','bottom','left','right'} in pixels). The offer is made only when bars lie on two
    opposite sides, each at least 2% of that dimension, the two within 2% (or 4 pixels) of each other, and at least half of
    the picture remains. Bars on all four sides ("a window box") are offered as one crop when both pairs qualify. Nothing is
    ever cropped because of this: the person sees before and after first (D-133)."""
    bars = {side: int(bars.get(side) or 0) for side in ('top', 'bottom', 'left', 'right')}

    def pair(low, high, length):
        return (min(low, high) >= max(1, length * 0.02) and abs(low - high) <= max(4, length * 0.02))

    vertical = pair(bars['top'], bars['bottom'], height)
    horizontal = pair(bars['left'], bars['right'], width)
    if not vertical and not horizontal:
        return None
    x, y = (bars['left'] if horizontal else 0), (bars['top'] if vertical else 0)
    w, h = width - (bars['left'] + bars['right'] if horizontal else 0), height - (bars['top'] + bars['bottom'] if vertical else 0)
    if w <= 0 or h <= 0 or w * h * 2 < width * height:
        return None
    where = 'above and below' if vertical and not horizontal else 'on both sides' if horizontal and not vertical else 'all round'
    sizes = []
    if vertical:
        sizes.append(f'{bars["top"]} pixels above and {bars["bottom"]} below' if bars['top'] != bars['bottom']
                     else f'{bars["top"]} pixels each')
    if horizontal:
        sizes.append(f'{bars["left"]} pixels on the left and {bars["right"]} on the right' if bars['left'] != bars['right']
                     else f'{bars["left"]} pixels each')
    return {'crop': {'x': x, 'y': y, 'w': w, 'h': h},
            'text': f'Black bars found {where} ({"; ".join(sizes)}).'}


def offer_bars(environ=None):
    """The setting "Offer to remove black bars" (on unless switched off). It only decides whether the offer is made."""
    environ = os.environ if environ is None else environ
    return str(environ.get('MEEDYA_OFFER_BARS', '1')).strip() != '0'
