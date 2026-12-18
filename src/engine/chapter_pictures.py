# Chapter pictures: the picture store, picture files and frame grabs turned into stored JPEGs (D-125, D-126).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Packages CP1 to CP4 of docs/plans/chapter-pictures-and-language-tags.md. Picture bytes never travel in the JSON the
app and the worker pass to each other; a chapter holds a small description

    chapter['picture'] = {'sha256', 'width', 'height', 'bytes', 'origin', 'label'}
    origin: 'kept' (read from the file), 'file' (chosen by the person), 'frame' (a grabbed frame), 'automatic'

and the JPEG itself sits in `<pictureFolder>/<sha256>.jpg`, a folder the app makes for its session. The worker hashes a
stored file again before using it, so a changed or missing file stops a save with a plain message.

Everything is one format: JPEG, baseline, sRGB, no transparency (D-126). A JPEG that is within the limits is stored byte
for byte as given (minus the place it was taken and the camera's serial number, D-131); anything else is read by the picture
helper in its own process (`image_rules.prepare`, D-129 to D-132), which shrinks it WHILE decoding it, so that a huge picture
never needs a huge amount of memory, turns it, flattens transparency onto black and writes one JPEG at quality 90. A larger
picture is scaled down to at most 2160 pixels on the longest side (the person's setting may lower or raise that, up to 4320), never cropped,
stretched or enlarged. Refuses plainly (D-092); runs only the fixed programs `ffmpeg` and `ffprobe`, with an argument list,
and the picture helper.

Main entry points: choose_image() (a picture file), grab_frame() (one frame of the video), first_frames() and
automatic_first_frames() (a first-frame picture for each chapter), bars_preview() (the black-bar offer), store() and
load() (the picture folder), and format_plan() / unify_formats() (keeping one picture format per file). They are called
from chapter_files.py and the chapter editor's worker; errors are ValueError with a plain message.
"""
# bisect finds a chapter's picture among the sorted picture times without a scan.
import bisect
# hashlib.sha256 names every stored picture by its content: the file name is the SHA-256 hex digest of the bytes.
import hashlib
# json reads FFprobe's JSON output.
import json
# logging: the retry of a picture that could not be taken is logged.
import logging

# Maths for the HDR conversion chain.
import math
# os: the person's settings arrive as environment variables; SEEK_END for reading a PNG's last bytes.
import os
# Path builds picture-folder and temporary paths.
from pathlib import Path
# re validates digests and reads text from FFmpeg's output.
import re
# subprocess runs ffmpeg and ffprobe with argument lists (no shell), see https://docs.python.org/3/library/subprocess.html
import subprocess
# tempfile.TemporaryDirectory makes scratch folders that are deleted when the with-block ends, even after an error.
import tempfile
# threading: a watchdog timer that stops an FFmpeg run that takes too long.
import threading
# time: a monotonic clock for waiting on a picture file.
import time

LOG = logging.getLogger(__name__)

# image_rules is the module that holds the picture limits and the picture helper (D-129 to D-132).
import image_rules

MAX_SOURCE_BYTES = image_rules.MAX_FILE_BYTES   # a picture file larger than this is refused (D-129)
MAX_BYTES = 2_000_000             # each stored picture
CHAPTER_SIDE = image_rules.CHAPTER_SIDE   # longest side of a chapter picture: 2160 for every file (D-129; D-127's 1920 and 3000 are replaced)
# The only values a picture's 'origin' field may hold; check_picture refuses anything else.
ORIGINS = ('kept', 'file', 'frame', 'automatic')
# Seconds a run of ffmpeg or ffprobe may take before it is stopped (see _run).
TIMEOUT = 120


# ---------------------------------------------------------------- JPEG facts

def jpeg_info(data):
    """{'width', 'height', 'baseline', 'components', 'orientation'} of JPEG bytes, or ValueError. Only the headers are
    read."""
    # Anything that is not bytes, or does not start with the JPEG start-of-image marker FF D8 FF, is refused.
    if not isinstance(data, (bytes, bytearray)) or data[:3] != b'\xff\xd8\xff':
        # ValueError is the module's error for bad pictures; callers show its plain message.
        raise ValueError('This is not a JPEG picture.')
    # at is the read position (after the 2-byte start marker); orientation defaults to 1 (upright); found stays None until the frame header is read.
    at, orientation, found = 2, 1, None
    # Walk the marker segments while at least a marker and length (4 bytes) remain.
    while at + 4 <= len(data):
        # Markers start with an FF byte; anything else is skipped one byte at a time.
        if data[at] != 0xFF:
            # Move on one byte.
            at += 1
            # Look again.
            continue
        # The marker code is the byte after FF.
        marker = data[at + 1]
        # FF FF is a padding byte before a marker.
        if marker == 0xFF:
            # Skip one byte.
            at += 1
            # Look again.
            continue
        # Markers D8 (start), 01 (TEM) and D0 to D7 (restart markers) have no length field and are only two bytes long.
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            # Skip the two bytes.
            at += 2
            # Look again.
            continue
        # Every other marker is followed by a 2-byte big-endian length that includes those two bytes themselves.
        length = int.from_bytes(data[at + 2:at + 4], 'big')
        # A length under 2 is impossible.
        if length < 2:
            # Refuse the damaged file.
            raise ValueError('This JPEG picture is damaged.')
        # The segment's content after the length field.
        body = data[at + 4:at + 2 + length]
        # An APP1 (E1) segment starting 'Exif' holds camera metadata, including orientation.
        if marker == 0xE1 and body[:6] == b'Exif\0\0':
            # Read the orientation; None (unreadable) counts as 1.
            orientation = _exif_orientation(body[6:]) or 1
        # C0 to CF are 'start of frame' markers, except C4 (Huffman tables), C8 and CC; the frame header holds the picture size.
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            # A frame header is at least 6 bytes: precision, height, width, component count.
            if len(body) < 6:
                # Refuse a truncated header.
                raise ValueError('This JPEG picture is damaged.')
            # Fields: height is bytes 1-2, width bytes 3-4, components byte 5; C0 and C1 are baseline (sequential) coding, others such as C2 are progressive.
            found = {'height': int.from_bytes(body[1:3], 'big'), 'width': int.from_bytes(body[3:5], 'big'),
                     'components': body[5], 'baseline': marker in (0xC0, 0xC1), 'orientation': orientation}
            # Stop reading: all that is needed has been found.
            break
        # DA starts the compressed picture data, after which no more headers matter.
        if marker == 0xDA:
            # Stop reading.
            break
        # Step over this whole segment (marker, length and content).
        at += 2 + length
    # No frame header, or a zero size, means the picture is unreadable.
    if not found or not found['width'] or not found['height']:
        # Refuse it.
        raise ValueError('This JPEG picture is damaged.')
    # Store the orientation found even if the Exif block came after the frame header.
    found['orientation'] = orientation
    # Return the facts.
    return found


def _exif_orientation(tiff):
    """The EXIF orientation (1 to 8) in the TIFF part of an Exif block, or None."""
    # A TIFF block starts with a byte-order mark ('II' little-endian, 'MM' big-endian), a fixed number 42 (not checked here) and the offset of the first directory; fewer than 8 bytes or another mark is not readable.
    if len(tiff) < 8 or tiff[:2] not in (b'II', b'MM'):
        # Orientation unknown.
        return None
    # Choose the byte order for every number that follows.
    order = 'little' if tiff[:2] == b'II' else 'big'
    # Offset of the first directory (IFD0).
    start = int.from_bytes(tiff[4:8], order)
    # The directory's count must fit.
    if start + 2 > len(tiff):
        # Orientation unknown.
        return None
    # Number of 12-byte entries in the directory.
    count = int.from_bytes(tiff[start:start + 2], order)
    # Look at up to 64 entries only, so a damaged count cannot make this loop long.
    for number in range(min(count, 64)):
        # One entry: tag (2 bytes), type (2), count (4), value (4).
        entry = tiff[start + 2 + number * 12:start + 14 + number * 12]
        # Tag 0x0112 is Orientation.
        if len(entry) == 12 and int.from_bytes(entry[:2], order) == 0x0112:
            # The value is a 2-byte number at the start of the value field.
            value = int.from_bytes(entry[8:10], order)
            # Valid orientations are 1 to 8 (rotations and mirrors); anything else counts as unknown.
            return value if 1 <= value <= 8 else None
    # Not found.
    return None


# First 8 bytes of every PNG file.
PNG_SIGNATURE = b'\x89PNG\r\n\x1a\n'
MAX_NEW_PNG_BYTES = 16_000_000     # a new picture made as PNG (to sit beside the PNG pictures a file already holds)
MAX_KEPT_BYTES = 256_000_000      # a picture already in a file is kept whatever its size, up to a sanity limit


def image_kind(data):
    """'jpeg' or 'png' for picture bytes, else None."""
    # JPEG start-of-image.
    if data[:3] == b'\xff\xd8\xff':
        # It is a JPEG.
        return 'jpeg'
    # PNG signature.
    if data[:8] == PNG_SIGNATURE:
        # It is a PNG.
        return 'png'
    # Neither.
    return None


def png_info(data):
    """{'width', 'height'} of PNG bytes (read from the header only), or ValueError. Bytes after the picture are ignored."""
    # A PNG starts with its 8-byte signature, then the IHDR chunk (length 4 bytes, name 4 bytes); the header is 24 bytes at least.
    if data[:8] != PNG_SIGNATURE or data[12:16] != b'IHDR' or len(data) < 24:
        # Refuse anything else.
        raise ValueError('This is not a PNG picture.')
    # Width and height are big-endian 4-byte numbers at offsets 16 and 20, inside IHDR.
    width, height = int.from_bytes(data[16:20], 'big'), int.from_bytes(data[20:24], 'big')
    # A zero size is invalid.
    if not width or not height:
        # Refuse it.
        raise ValueError('This PNG picture is damaged.')
    # Return the size.
    return {'width': width, 'height': height}


def format_conflict(datas):
    """A plain sentence when the pictures of one file are in two formats (one picture track holds one format), else None."""
    # The set of picture kinds ('jpeg', 'png') present; empty data is ignored.
    kinds = {image_kind(data) for data in datas if data}
    # More than one kind cannot go in one picture track.
    if len(kinds) > 1:
        # Return the plain sentence shown to the person.
        return ('This file keeps its chapter pictures as PNG, and a picture track holds only one kind of picture, so a '
                'JPEG picture cannot be added next to them. Remove the PNG pictures (or the new ones) first. Nothing '
                'was changed.')
    # No conflict.
    return None


def document_format(document):
    """'png' when the chapters already hold a PNG picture that the file keeps (new pictures are then made as PNG, so that
    the one picture track holds one kind), else 'jpeg'."""
    # chapters is imported inside the function, not at the top (reason not recorded; probably a circular import).
    import chapters
    # Formats of the pictures that the file already holds (origin 'kept'); a picture with no format field counts as JPEG.
    kept = [c['picture'].get('format', 'jpeg') for c in chapters.plain_chapters(document)
            if c.get('picture') and c['picture'].get('origin') == 'kept']
    # PNG if any kept picture is PNG, so new pictures match; otherwise JPEG.
    return 'png' if 'png' in kept else 'jpeg'


def format_plan(document):
    """(chapters whose picture is made PNG, conflict sentence or None) for what the save will write. The check and the save
    both ask this, so a promise before saving is never one the save then breaks. A picture the person chose or grabbed as
    JPEG beside the PNG pictures of the file is converted to PNG (the decoded picture, nothing cropped); two kinds that
    cannot be made one (the file's own JPEG and PNG pictures together) stay a refusal."""
    # chapters imported here, as in document_format.
    import chapters
    # Chapters that have a picture.
    pictured = [c for c in chapters.plain_chapters(document) if c.get('picture')]
    # The set of picture formats in use.
    kinds = {c['picture'].get('format', 'jpeg') for c in pictured}
    # One format only: nothing to unify.
    if len(kinds) < 2:
        # No chapters to convert and no conflict.
        return [], None
    # Formats of pictures the file already keeps.
    kept = {c['picture'].get('format', 'jpeg') for c in pictured if c['picture'].get('origin') == 'kept'}
    # Only PNG is kept: the pictures that are not PNG can be converted to match.
    if kept == {'png'}:
        # Return those chapters and no conflict.
        return [c for c in pictured if c['picture'].get('format', 'jpeg') != 'png'], None
    # Otherwise (the file keeps both kinds) return the conflict sentence.
    return [], format_conflict([b'\x89PNG\r\n\x1a\n' if k == 'png' else b'\xff\xd8\xff' for k in kinds])


def unify_formats(document, tools):
    """Carry out `format_plan`: make the pictures it names PNG, in the picture folder. Returns how many."""
    # What to convert and whether it is refused.
    convert, conflict = format_plan(document)
    # A conflict stops the save.
    if conflict:
        # Raise with the plain sentence.
        raise ValueError(conflict)
    # The picture folder from the document, or an empty string.
    folder = document.get('pictureFolder') or ''
    # Each chapter to convert.
    for chapter in convert:
        # Its current picture description.
        old = chapter['picture']
        # Decoded picture bytes as PNG.
        data = to_png(load(folder, old), tools)
        # Store the PNG and get its description (same origin and label).
        new = store(folder, data, old['origin'], old.get('label', ''), 'png')
        # The colours are as approximate as they were before the conversion, so the flag travels with the picture (#553 item 4).
        if old.get('approximate'):
            # Keep the flag.
            new['approximate'] = True
        # Replace the description on the chapter.
        chapter['picture'] = new
    # How many were converted.
    return len(convert)


def to_png(data, tools):
    """PNG bytes of the decoded picture `data` (a JPEG), at most the chapter size on the longest side (D-129): the one place
    a PNG is made from a picture."""
    # Make a folder for the files, deleted afterwards.
    with tempfile.TemporaryDirectory(prefix='.chapter-picture-') as scratch:
        # An input JPEG and an output PNG path in it.
        source, out = Path(scratch) / 'in.jpg', Path(scratch) / 'out.png'
        # Write the picture bytes for FFmpeg to read.
        source.write_bytes(data)
        # The chapter picture size limit: 2160 pixels on the longest side unless the person set it otherwise, up to 4320 (D-129, D-377).
        cap = image_rules.side_limit('chapter')
        # Run FFmpeg: -frames:v 1 takes one frame; -vf scales down only (min with the original size) keeping the aspect ratio, and format=rgb24 gives plain RGB; -y overwrites the output. See https://ffmpeg.org/ffmpeg-filters.html
        done = _run([tools['ffmpeg'], '-v', 'error', '-nostdin', '-y', '-i', str(source), '-frames:v', '1', '-vf',
                     f"scale=w='min({cap},iw)':h='min({cap},ih)':force_original_aspect_ratio=decrease,format=rgb24", str(out)],
                    'FFmpeg')
        # FFmpeg failed or wrote nothing.
        if done.returncode or not out.exists():
            # Refuse with a plain message.
            raise ValueError('A picture could not be made into a PNG to match the file. Nothing was changed.')
        # Return the PNG bytes.
        return out.read_bytes()


def check_picture(picture):
    """ValueError unless `picture` has the small shape the app and the worker share."""
    # The description must be a dict.
    if not isinstance(picture, dict):
        # Refuse otherwise.
        raise ValueError('A chapter picture is not in the expected form.')
    # The SHA-256 digest.
    digest = picture.get('sha256')
    # It must be 64 lower-case hex characters.
    if not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest):
        # Refuse otherwise.
        raise ValueError('A chapter picture has no valid digest.')
    # Each size must be a positive whole number below 2**31 (bool is excluded because True is an int in Python).
    for key in ('width', 'height', 'bytes'):
        # Read it.
        value = picture.get(key)
        # Check it.
        if not isinstance(value, int) or isinstance(value, bool) or not 0 < value < 1 << 31:
            # Refuse a bad size.
            raise ValueError('A chapter picture has no valid size.')
    # Format is 'jpeg' unless it says 'png'.
    if picture.get('format', 'jpeg') not in ('jpeg', 'png'):
        # Refuse an unknown format.
        raise ValueError('A chapter picture is in a form the app does not hold.')
    # The origin must be one of ORIGINS.
    if picture.get('origin') not in ORIGINS:
        # Refuse otherwise.
        raise ValueError('A chapter picture has an unknown origin.')
    # 'approximate' is an optional yes/no: the colours were converted from HDR without the exact filter (D-368).
    if not isinstance(picture.get('approximate', False), bool):
        # Refuse anything else.
        raise ValueError('A chapter picture has an unclear colour flag.')
    # A label is optional text.
    label = picture.get('label', '')
    # At most 300 characters.
    if not isinstance(label, str) or len(label) > 300:
        # Refuse otherwise.
        raise ValueError('A chapter picture has a label that is too long.')


# ---------------------------------------------------------------- the store

# Path of a stored picture: <folder>/<digest>.jpg. The extension is .jpg even for a PNG; the content decides (see image_kind).
def store_path(folder, digest):
    # Build the path.
    return Path(folder) / f'{digest}.jpg'


def store(folder, data, origin, label='', kind=None):
    """Write picture bytes into the picture folder and return their description. A picture of origin 'kept' (already in
    the file) is a JPEG or a PNG of any size and is stored byte for byte; every other picture is a JPEG within the size
    limit and within the chapter picture size (D-129). `kind='png'` stores a new picture as a PNG, which is only for a file whose own pictures are PNG (a picture track
    holds one kind). ValueError otherwise."""
    # Detect JPEG or PNG from the first bytes.
    found = image_kind(data)
    # A PNG is accepted if it is already in the file ('kept') or a PNG was asked for.
    if found == 'png' and (origin == 'kept' or kind == 'png'):
        # Read its size.
        info = png_info(data)
        # Remember the kind.
        kind = 'png'
    else:
        # Anything else must be a JPEG (jpeg_info raises if it is not).
        info = jpeg_info(data)
        # Remember the kind.
        kind = 'jpeg'
    # New pictures (not kept ones) must be within the chapter size.
    if origin != 'kept':
        # The size limit for the longest side.
        cap = image_rules.side_limit('chapter')
        # Too large.
        if max(info['width'], info['height']) > cap:
            # Refuse with the real size and the limit.
            raise ValueError(f'The picture is {info["width"]} by {info["height"]} pixels; the largest chapter picture is '
                             f'{cap} pixels on its longest side.')
    # Byte limit: kept pictures up to a sanity limit, new PNGs 16 MB, new JPEGs 2 MB.
    limit = MAX_KEPT_BYTES if origin == 'kept' else MAX_NEW_PNG_BYTES if kind == 'png' else MAX_BYTES
    # Too large.
    if len(data) > limit:
        # Refuse with sizes in megabytes.
        raise ValueError(f'The picture is {len(data) / 1e6:.1f} MB; the largest stored is {limit / 1e6:.0f} MB.')
    # The picture's SHA-256: its name in the folder and its identity.
    digest = hashlib.sha256(data).hexdigest()
    # A None folder means only describe the picture.
    if folder is not None:   # no folder: the picture is described, not stored (a reader that only needs to know it is there)
        # Make it a Path.
        folder = Path(folder)
        # Create the folder (and its parents) if needed.
        folder.mkdir(parents=True, exist_ok=True)
        # The final file name.
        target = store_path(folder, digest)
        # A picture with this content is already stored: nothing to write.
        if not target.exists():
            # Write to a hidden temporary name first.
            part = target.with_name(f'.{digest}.part')
            # Write the bytes.
            part.write_bytes(data)
            # Rename into place; replace() is atomic on the same disk, so a half-written picture is never seen under its real name.
            part.replace(target)
    # The description the app and the worker pass around: digest, size, bytes, origin, label (cut to 300 characters) and format.
    return {'sha256': digest, 'width': info['width'], 'height': info['height'], 'bytes': len(data),
            'origin': origin, 'label': str(label)[:300], 'format': kind}


def load(folder, picture):
    """The bytes of a stored picture, checked against its digest and size. ValueError when missing or changed."""
    # Check the description first.
    check_picture(picture)
    # A picture cannot be loaded without a folder.
    if not folder:
        # Refuse with a plain message.
        raise ValueError('The chapter pictures were not sent with the job (no picture folder).')
    # Where it should be.
    target = store_path(folder, picture['sha256'])
    # Try to read it.
    try:
        # Read all bytes.
        data = target.read_bytes()
    # A missing or unreadable file.
    except OSError:
        # Refuse; 'from None' hides the system error text.
        raise ValueError('A chapter picture is missing from the picture folder. Remove the picture or choose it again. '
                         'Nothing was changed.') from None
    # The bytes must still hash to the digest and have the stated size, so a changed file is caught before use.
    if hashlib.sha256(data).hexdigest() != picture['sha256'] or len(data) != picture['bytes']:
        # Refuse otherwise.
        raise ValueError('A chapter picture changed since it was chosen. Remove the picture or choose it again. '
                         'Nothing was changed.')
    # Return the checked bytes.
    return data


def pictured(document):
    """[(path, chapter)] of every chapter that has a picture, in document order."""
    # chapters is imported inside the function (reason not recorded; probably a circular import).
    import chapters
    # Pairs (path, chapter) for chapters with a picture; every_chapter yields (?, path, chapter, ?) and the first and last parts are ignored.
    return [(path, chapter) for _, path, chapter, _ in chapters.every_chapter(document) if chapter.get('picture')]


# ---------------------------------------------------------------- picture files

# _run starts a program with an argument list and returns the finished process; a time-out or missing program becomes a plain ValueError.
def _run(arguments, what):
    # Try to run it.
    try:
        # Capture output as bytes; stop after TIMEOUT seconds.
        done = subprocess.run(arguments, capture_output=True, timeout=TIMEOUT)
    # The program is missing or took too long.
    except (OSError, subprocess.TimeoutExpired):
        # Plain message naming the program; 'from None' hides the system error.
        raise ValueError(f'{what} could not be run.') from None
    # Return the finished process (return code, stdout, stderr).
    return done


def choose_image(path, folder):
    """Read a picture file the person chose and store it as a chapter picture. Returns (the description, [plain lines saying
    what was done to it]). A JPEG within the limits is stored as it is; the rest goes through the picture helper."""
    # Expand ~ and make the path absolute.
    path = Path(path).expanduser().absolute()
    # The file must exist.
    if not path.is_file():
        # Refuse otherwise.
        raise ValueError('The picture file does not exist.')
    # Read its header with image_rules (kind and facts such as size and place).
    try:
        # kind ('jpeg', 'png' and so on) and facts such as size and whether it holds a location.
        kind, facts = image_rules.read_header(path)
    # The helper refused the picture.
    except image_rules.PictureRefused as refused:
        # Pass its plain message on.
        raise ValueError(str(refused)) from None
    # Longest side allowed.
    side = image_rules.side_limit('chapter')
    # The label is the file name.
    label = path.name
    # A JPEG within the limits is stored as it is.
    if kind == 'jpeg':
        # Size in bytes.
        size = path.stat().st_size
        # Small enough.
        if size <= MAX_BYTES:
            # Read the bytes.
            data = path.read_bytes()
            # Read its facts.
            info = jpeg_info(data)
            # Baseline coding, grey or colour (1 or 3 components), upright and not too large.
            if (info['baseline'] and info['components'] in (1, 3) and info['orientation'] == 1
                    and max(info['width'], info['height']) <= side):
                # Lines saying what was done.
                lines = []
                # Unless the person chose to keep the location.
                if not image_rules.keep_location():
                    # Remove place and camera serial number from the Exif data.
                    data, removed = image_rules.strip_private(data)
                    # Only say so if something was removed.
                    if removed:
                        # Tell the person.
                        lines.append('The place this picture was taken and the camera\'s serial number were removed.')
                return store(folder, data, 'file', label), lines   # within the limits: as given
    # Everything else goes through the picture helper, which converts it.
    try:
        # Run it.
        done = image_rules.prepare(path, 'chapter', kind=kind, facts=facts, max_bytes=MAX_BYTES)
    # The helper refused.
    except image_rules.PictureRefused as refused:
        # Pass its message on.
        raise ValueError(str(refused)) from None
    # The helper's lines about what it did.
    lines = list(done['details'])
    # A picture with a place or serial number that gets converted carries none of them.
    if facts.get('location') or facts.get('serial'):
        # Say so, in the wording that fits the person's setting.
        lines.append('The place this picture was taken and the camera\'s serial number are not kept: a picture that has to '
                     'be converted carries no camera details.' if image_rules.keep_location() else
                     'The place this picture was taken and the camera\'s serial number were removed.')
    # Store the converted picture.
    return store(folder, done['data'], 'file', label), lines


def bars_preview(folder, picture):
    """The black-bar offer for a stored chapter picture (D-133): {'offer': None} when there is nothing to offer, else
    {'offer': {'text', 'crop', 'before': description, 'after': description}} where `after` is the cropped picture, already
    in the picture folder so that the window can show both. Nothing is changed: the chapter keeps its picture until the person
    chooses "Remove Bars". The picture is read by the picture helper like any other."""
    # The stored picture, checked.
    data = load(folder, picture)
    # PNG or JPEG.
    kind = 'png' if image_kind(data) == 'png' else 'jpeg'
    # Work in a scratch folder.
    with tempfile.TemporaryDirectory(prefix='.chapter-picture-') as scratch:
        # A file name with the right extension.
        path = Path(scratch) / ('p.png' if kind == 'png' else 'p.jpg')
        # Write the picture.
        path.write_bytes(data)
        # Run the helper, translating its refusal below.
        try:
            # Ask it for the picture's size and for detected black bars.
            found = image_rules.prepare(path, 'chapter', fmt=kind, detect_bars=True, max_bytes=MAX_NEW_PNG_BYTES)
            # Build the offer text and crop from those bars.
            offer = image_rules.bars_offer(found.get('bars') or {}, found['width'], found['height'])
            # No offer, or the picture changed size since: offer nothing.
            if not offer or (found['width'], found['height']) != (picture['width'], picture['height']):
                # Nothing to offer.
                return {'offer': None}
            # Crop the picture as the offer says.
            cropped = image_rules.prepare(path, 'chapter', fmt=kind, crop=offer['crop'],
                                          max_bytes=MAX_NEW_PNG_BYTES if kind == 'png' else MAX_BYTES)
        # The helper refused.
        except image_rules.PictureRefused as refused:
            # Pass its message on.
            raise ValueError(str(refused)) from None
    # Label with '(black bars removed)'.
    label = (picture.get('label') or '') + (' ' if picture.get('label') else '') + '(black bars removed)'
    # Store the cropped picture; origin 'file' unless the original came from a frame grab.
    after = store(folder, cropped['data'], picture.get('origin') if picture.get('origin') in ('file', 'frame') else 'file',
                  label, kind)
    # Return the offer.
    return {'offer': {'text': offer['text'], 'crop': offer['crop'], 'before': picture, 'after': after}}


def convert_image(path, folder, has_video=None, tools=None):
    """`choose_image` without the lines. (`has_video` and `tools` are no longer needed: the chapter size is 2160 for every file
    and the picture helper reads the file.)"""
    # Same as choose_image, but only the description is returned.
    return choose_image(path, folder)[0]


# ---------------------------------------------------------------- frame grabs

# Ask FFprobe about the first video stream of a file. Returns a dict: 'transfer' (curve name), 'profiles' (Dolby Vision profile numbers), 'matrix' (colour matrix name), 'range' ('tv' or 'pc'), 'primaries' and 'peak' (the brightest the film goes, in nits: the content light level or the mastering display maximum from the file, else 1000, held between 400 and 6400). ValueError when FFprobe gives nothing usable; raises ValueError from _run when FFprobe cannot be started.
def _video_facts(path, tools, index):
    # Ask FFprobe for the colour facts and all side data (Dolby Vision profile, mastering display, content light level), as JSON. See https://ffmpeg.org/ffprobe.html
    done = _run([tools['ffprobe'], '-v', 'error', '-select_streams', str(index), '-show_entries',
                 'stream=color_transfer,color_space,color_range,color_primaries,codec_name:stream_side_data', '-of', 'json',
                 str(path)], 'FFprobe')
    # Parse the answer.
    try:
        # First stream in the answer.
        stream = json.loads(done.stdout or b'{}')['streams'][0]
    # Missing or invalid JSON.
    except (ValueError, KeyError, IndexError):
        # Plain message.
        raise ValueError('The picture track of this file could not be read.') from None
    # The side data items.
    side = [item for item in stream.get('side_data_list', []) if isinstance(item, dict)]
    # Dolby Vision profile numbers in the stream's side data.
    profiles = [item.get('dv_profile') for item in side if 'dv_profile' in item]
    # The brightest the film goes: the content light level first, else the mastering display maximum (a fraction as text).
    peak = 0.0
    # Look at each item.
    for item in side:
        # Content light level (whole nits).
        if isinstance(item.get('max_content'), (int, float)) and item['max_content'] > 0:
            # Use it.
            peak = float(item['max_content'])
            # It wins over the mastering display.
            break
        # Mastering display maximum, written like '10000000/10000'.
        if peak == 0.0 and isinstance(item.get('max_luminance'), str):
            # Read the fraction.
            try:
                # Numerator and denominator.
                top, _, bottom = item['max_luminance'].partition('/')
                # Divide.
                peak = float(top) / float(bottom or 1)
            # An unusable fraction counts as unknown.
            except (ValueError, ZeroDivisionError):
                # Leave it unknown.
                peak = 0.0
    # Unknown means 1000 nits; the answer is held between 400 and 6400.
    peak = min(max(peak or 1000.0, 400.0), 6400.0)
    # The facts.
    return {'transfer': stream.get('color_transfer', ''), 'profiles': profiles, 'matrix': stream.get('color_space', ''),
            'range': stream.get('color_range', ''), 'primaries': stream.get('color_primaries', ''), 'peak': peak}


# The answers already found, so FFmpeg's filter list is asked for once per program and file state, never once per picture.
_ZSCALE_ANSWERS = {}


def tonemapping_available(tools):
    """True when this FFmpeg has `zscale` (the filter that makes PQ and HLG frames linear and back); measured absent
    in the FFmpeg tested (plan section 11). The answer is remembered for the same program file (same path, size and time),
    so the choice cannot change in the middle of a job."""
    # The program's identity: where it is and what state the file is in.
    try:
        info = os.stat(tools['ffmpeg'])
        key = (tools['ffmpeg'], info.st_size, info.st_mtime_ns)
    except OSError:
        key = None
    # Already asked.
    if key is not None and key in _ZSCALE_ANSWERS:
        return _ZSCALE_ANSWERS[key]
    # Ask FFmpeg for its filter list.
    done = _run([tools['ffmpeg'], '-hide_banner', '-filters'], 'FFmpeg')
    # True when 'zscale' appears as a whole word.
    answer = bool(re.search(rb'\bzscale\b', done.stdout))
    # Remember it.
    if key is not None:
        _ZSCALE_ANSWERS[key] = answer
    # Done.
    return answer


def zscale_ffmpeg(tools):
    """The FFmpeg program to use for HDR chapter pictures: the installed one when it has `zscale`, else the FFmpeg bundled in
    the app (`tools['ffmpeg_bundled']`, D-403 and D-423) when that has it, else None (the approximate chain is then used, D-368)."""
    # The installed FFmpeg is tried first, the bundled one second; a missing key or None is skipped.
    for candidate in (tools.get('ffmpeg'), tools.get('ffmpeg_bundled')):
        # Ask that one program for its filter list; a program that cannot run counts as not having it.
        try:
            # The first one with zscale wins.
            if candidate and tonemapping_available({'ffmpeg': candidate}):
                # Return its path.
                return candidate
        # A program that cannot be run is passed over.
        except ValueError:
            # Try the next one.
            continue
    # Neither has it.
    return None


def ffmpeg_for(tools, tone):
    """The FFmpeg path to run a picture command with: the one that has `zscale` when `tone` is the exact chain, else the
    ordinary one."""
    # Only the exact chain needs zscale; the approximate chain and normal video run on any FFmpeg.
    if tone == TONE_CHAIN:
        # The chain was chosen because some FFmpeg has zscale; find which.
        return zscale_ffmpeg(tools) or tools['ffmpeg']
    # Otherwise the installed one.
    return tools['ffmpeg']


def _container_start(path, tools):
    """The start time of the file in seconds (0 when it has none): the amount FFmpeg adds to a seek."""
    # Ask FFprobe for the container's start time.
    done = _run([tools['ffprobe'], '-v', 'error', '-show_entries', 'format=start_time', '-of', 'json', str(path)], 'FFprobe')
    # Parse it.
    try:
        # Seconds as a float.
        return float(json.loads(done.stdout or b'{}')['format']['start_time'])
    # Missing or invalid.
    except (ValueError, KeyError, TypeError):
        # Treat as 0.
        return 0.0


# The sentence shown when automatic pictures cannot be made for Dolby Vision profile 5 video; shared so the check and the save say the same thing.
AUTOMATIC_DV5 = ('Automatic chapter pictures cannot be made for Dolby Vision profile 5 video (its colours cannot be shown '
                 'correctly without its own processing), so none are added. Choose an image file for each chapter instead.')

# The sentence the editor shows beside pictures taken from HDR video with approximate colours (D-368); the app and the worker say the same thing.
APPROXIMATE_NOTE = 'Colours approximate: this film is HDR and the FFmpeg in use cannot convert HDR colours exactly.'

# The transfer curves that mean HDR: PQ (smpte2084) and HLG (arib-std-b67).
HDR_TRANSFERS = ('smpte2084', 'arib-std-b67')


def _lut(expression):
    """A `lutrgb` filter applying `expression` (written in terms of `v`, the 0..1 input) to all three channels, with the result
    clipped to 0..1 and scaled back to the full range. Commas are escaped for the filtergraph."""
    # Replace v by the normalised value, then escape the commas for the filtergraph.
    body = expression.replace('v', '(val/maxval)')
    # One expression for each channel.
    one = ("'clip(" + body + ",0,1)*maxval'").replace(',', '\\,')
    # The filter.
    return f'lutrgb=r={one}:g={one}:b={one}'


def _exposure_stops(stops):
    """Up to two `exposure` filters whose stops add up to `stops` (each is held to +-3, the most the filter takes)."""
    # Split the stops between two filters, each held to +-3.
    first = max(-3.0, min(3.0, stops))
    # The rest.
    second = max(-3.0, min(3.0, stops - first))
    # The filters.
    return f'exposure=exposure={first:.4f},exposure=exposure={second:.4f}'


def hdr_approx_chain(facts):
    """The filter chain that turns HDR (PQ or HLG) pictures into normal colours WITHOUT zscale (D-368): approximate, but
    close for grey and for most colours. Steps: (1) make full-range RGB with the file's own matrix; (2) turn the PQ or HLG
    curve into linear light with 65535 meaning the film's peak brightness; (3) BT.2020 (or P3) primaries to BT.709;
    (4) float; (5) exposure so 100 nits is 1.0; (6) the 'hable' tone map; (7) the sRGB curve."""
    # Peak brightness in nits (HLG is a relative scale, 1000 nits at its reference).
    hlg = facts.get('transfer') == 'arib-std-b67'
    # HLG pictures are shown at 1000 nits peak; PQ at the film's own peak.
    peak = 1000.0 if hlg else float(facts.get('peak') or 1000.0)
    # The colour matrix swscale uses to make RGB from the video's own colours.
    matrix = {'bt2020nc': 'bt2020', 'bt2020c': 'bt2020', 'bt709': 'bt709', 'smpte170m': 'smpte170m',
              'bt470bg': 'bt470bg'}.get(facts.get('matrix'), 'bt2020')
    # Studio range unless the file says full.
    in_range = 'pc' if facts.get('range') == 'pc' else 'tv'
    # Step 1: RGB straight from the video (still PQ or HLG coded), full range, 16 bits.
    first = f'scale=in_color_matrix={matrix}:in_range={in_range}:out_range=pc,format=rgb48le'
    # Step 2: the curve to linear light, scaled so that 1.0 is the peak.
    if hlg:
        # HLG: inverse curve, then the 1.2 system gamma of the reference display (1.0 = 1000 nits).
        a = 0.17883277
        # Constants of the HLG curve.
        b = 1 - 4 * a
        # The curve's join point.
        c = 0.5 - a * math.log(4 * a)
        # Inverse HLG then 1.2 gamma.
        curve = (f'pow(if(lt(v,0.5),v*v/3,(exp((v-{c:.8f})/{a:.8f})+{b:.8f})/12),1.2)')
    else:
        # PQ constants (SMPTE ST 2084).
        m1, m2 = 2610 / 16384, 2523 / 4096 * 128
        # More PQ constants.
        c1, c2, c3 = 3424 / 4096, 2413 / 4096 * 32, 2392 / 4096 * 32
        # The inverse PQ curve gives nits/10000; times 10000/peak makes 1.0 the peak.
        root = f'pow(v,{1 / m2:.10f})'
        # The expression.
        curve = f'pow(max({root}-{c1:.10f},0)/({c2:.10f}-{c3:.10f}*{root}),{1 / m1:.10f})*{10000 / peak:.6f}'
    # Step 2 as a filter.
    linear = _lut(curve)
    # Step 3: primaries to BT.709 (none when already BT.709, P3 D65 for DCI-P3 films, BT.2020 otherwise).
    if facts.get('primaries') == 'bt709':
        # Nothing to do.
        mix = ''
    elif facts.get('primaries') == 'smpte432':
        # P3 D65 to BT.709.
        mix = ('colorchannelmixer=rr=1.2249:rg=-0.2247:rb=0:gr=-0.0420:gg=1.0419:gb=0:br=-0.0197:bg=-0.0786:bb=1.0979')
    else:
        # BT.2020 to BT.709.
        mix = ('colorchannelmixer=rr=1.6605:rg=-0.5876:rb=-0.0728:gr=-0.1246:gg=1.1329:gb=-0.0083:br=-0.0182:bg=-0.1006:bb=1.1187')
    # Steps 4 to 6: float, exposure so that 100 nits is 1.0, tell the tone mapper the light is linear, tone map.
    mapped = (f'format=gbrpf32le,{_exposure_stops(math.log2(peak / 100.0))},setparams=color_trc=linear,'
              f'tonemap=tonemap=hable:peak={peak / 100.0:.4f}:desat=0')
    # Step 7: back to 16-bit and the sRGB curve.
    srgb = _lut('if(lt(v,0.0031308),12.92*v,1.055*pow(v,1/2.4)-0.055)')
    # The chain.
    return ','.join(filter(None, [first, linear, mix, mapped, 'format=rgb48le', srgb]))


def tone_plan(facts, tools):
    """How HDR pictures are made for this file: (filter chain, approximate, refusal). The chain is empty for normal video;
    `approximate` is True when the app's own chain is used because neither the installed nor the bundled FFmpeg has `zscale`; `refusal` is a plain sentence
    when no picture can be made (Dolby Vision profile 5 only)."""
    # Dolby Vision profile 5 cannot be shown correctly.
    if 5 in facts['profiles']:
        # Refuse.
        return '', False, AUTOMATIC_DV5
    # Normal video needs nothing.
    if facts['transfer'] not in HDR_TRANSFERS:
        # No chain.
        return '', False, None
    # With zscale the exact chain is used and nothing is marked.
    if zscale_ffmpeg(tools):
        # Exact.
        return TONE_CHAIN, False, None
    # Otherwise the app's own chain, and the pictures are marked approximate.
    return hdr_approx_chain(facts), True, None


def automatic_unavailable(path, tools, info=None):
    """A plain sentence when the automatic first-frame pictures cannot be made for this video (Dolby Vision profile 5), else
    None. HDR is no longer refused (D-368): its pictures are approximate. The check and the save both ask this, so that a
    promise made before saving is never one the save then breaks."""
    # chapter_files imported here (probably to avoid a circular import; reason not recorded).
    import chapter_files
    # If the facts cannot be read, assume pictures can be made.
    try:
        # Use the given summary or read one.
        info = info or chapter_files.probe_summary(path, tools)
        # No video track: nothing to refuse.
        if info.get('videoIndex') is None:
            # Allowed.
            return None
        # Read the colour facts.
        facts = _video_facts(path, tools, info['videoIndex'])
    # Could not read them.
    except ValueError:
        # Allowed (the save will report real errors).
        return None
    # Only Dolby Vision profile 5 is refused.
    return tone_plan(facts, tools)[2]


def automatic_approximate(path, tools, info=None):
    """True when pictures taken from this video would have approximate colours (HDR and no `zscale`), so the check and the
    editor can say so before anything is saved."""
    # chapter_files imported here.
    import chapter_files
    # Unreadable facts mean no claim.
    try:
        # Use the given summary or read one.
        info = info or chapter_files.probe_summary(path, tools)
        # No video: nothing approximate.
        if info.get('videoIndex') is None:
            # No.
            return False
        # The plan for this file.
        return tone_plan(_video_facts(path, tools, info['videoIndex']), tools)[1]
    # Could not read them.
    except ValueError:
        # No claim.
        return False


def grab_frame(path, frame, folder, tools, info=None, kind='jpeg'):
    """Store picture number `frame` (counting from 0) of the file as a chapter picture. The frame is found by its exact
    presentation time, made square, turned as the file says, and scaled to at most the chapter picture size setting (2160 by default, D-377). Refuses HDR
    pictures unless this FFmpeg can tone-map them, and Dolby Vision profile 5."""
    # chapter_files is imported here.
    import chapter_files
    # Make the path absolute.
    path = Path(path).expanduser().absolute()
    # Facts about the file.
    info = info or chapter_files.probe_summary(path, tools)
    # A video track is needed.
    if not info.get('hasVideo') or info.get('videoIndex') is None:
        # Refuse otherwise.
        raise ValueError('This file has no pictures, so no frame can be used as a chapter picture.')
    # The number must be a whole number from 0 (bool excluded).
    if not isinstance(frame, int) or isinstance(frame, bool) or frame < 0:
        # Refuse otherwise.
        raise ValueError('The picture number is not a whole number from 0.')
    # Presentation time of every picture.
    times = chapter_files.frame_times(path, tools, info['videoIndex'])
    # The number must exist.
    if frame >= len(times):
        # Refuse with the count.
        raise ValueError(f'This file has {len(times)} pictures; there is no picture number {frame}.')
    # Colour facts and the plan for them: the filter chain (empty unless HDR), whether colours are approximate, and any refusal.
    tone, approximate, refusal = tone_plan(_video_facts(path, tools, info['videoIndex']), tools)
    # Dolby Vision profile 5 cannot be shown correctly.
    if refusal:
        # Refuse.
        raise ValueError('This is Dolby Vision profile 5, whose colours cannot be shown correctly without its own '
                         'processing, so no picture is taken from it.')
    # Exact time of the picture in seconds.
    at = float(times[frame])
    # Container start time.
    start = _container_start(path, tools)
    # The FFmpeg work is shared with grab_frames, which prepares the facts above once for a whole batch.
    return _grab_at(path, frame, at, start, tone, info, folder, tools, kind, approximate)


def _grab_at(path, frame, at, start, tone, info, folder, tools, kind, approximate=False, margin=0.0):
    """Take the picture at `at` seconds (picture number `frame`) with one FFmpeg run per quality tried, check that FFmpeg gave
    exactly that picture, and store it. `start` is the container start time and `tone` the HDR filter chain (empty for normal
    video); both are worked out by the caller; `approximate` marks the stored picture as having approximate colours. Returns the stored picture's description; ValueError when it cannot be taken."""
    # FFmpeg adds the file's own start time to an input seek, and the packet times above include it, so the seek is the
    # picture's time minus that start. -copyts keeps the file's times, and the filter lets through only a picture at or
    # after this time; the first one is then checked against the time asked for, so a wrong picture is never stored.
    # The seek is the picture's time minus the start, and a little earlier (0.4 ms) so the wanted picture is not skipped. `margin` seeks
    # that many seconds earlier still: the select filter below passes only the wanted picture, so the extra pictures are only decoded.
    seek = max(at - start - 0.0004 - margin, 0.0)
    # A grabbed frame follows the person's chapter picture size (2160 by default, up to 4320; D-377).
    grab_side = image_rules.side_limit('chapter')
    # Make pixels square: widen by the sample aspect ratio, rounded to an even width, then set the ratio to 1.
    square = "scale=w='trunc(iw*sar/2)*2':h=ih,setsar=1"
    # Scratch folder.
    with tempfile.TemporaryDirectory(prefix='.chapter-picture-') as scratch:
        # PNG or JPEG.
        png = kind == 'png'
        # Output path.
        out = Path(scratch) / ('frame.png' if png else 'frame.jpg')
        # Result bytes.
        data = None
        # The most bytes the picture may have.
        most = MAX_NEW_PNG_BYTES if png else MAX_BYTES
        # The picture is shrunk to 80 percent of the side, up to six times, when even the lowest quality is too large.
        for shrink in range(7):
            # The longest side for this round.
            side = max(round(grab_side * 0.8 ** shrink), 1)
            # The picture is made small BEFORE the colour conversion, so the HDR chain works on few pixels.
            filters = ','.join(filter(None, [
                square, f"scale=w='min({side},iw)':h='min({side},ih)':force_original_aspect_ratio=decrease", tone]))
            # A JPEG is tried at increasing quality numbers (-q:v: larger is smaller file) until it is small enough; a PNG is tried once.
            for quality in ((None,) if png else (3, 5, 8, 12, 16)):
                # One FFmpeg run: -copyts keeps file times, -ss seeks, select passes only a picture at or after the time, showinfo prints its time, then the pixel format (yuvj420p, full-range JPEG colour, or rgb24 for PNG). See https://ffmpeg.org/ffmpeg-filters.html
                command = [ffmpeg_for(tools, tone), '-hide_banner', '-v', 'info', '-nostdin', '-y', '-copyts', '-ss', f'{seek:.6f}',
                           '-i', str(path), '-map', f'0:{info["videoIndex"]}', '-frames:v', '1', '-vf',
                           f"select='gte(t\\,{at - 0.0004:.6f})',showinfo,{filters},"
                           + ('format=rgb24' if png else 'format=yuvj420p'), *(() if png else ('-q:v', str(quality))), str(out)]
                # Run it.
                done = _run(command, 'FFmpeg')
                # Its message text (showinfo writes to stderr).
                text = done.stderr.decode(errors='replace')
                # FFmpeg failed or wrote nothing.
                if done.returncode or not out.exists():
                    # Keep error lines, not showinfo lines.
                    lines = [line for line in text.splitlines() if 'showinfo' not in line and line.strip()]
                    # Refuse with the end of the message.
                    raise ValueError(f'Picture {frame} (at {at:.3f} seconds) could not be taken from the file: '
                                     + (' '.join(lines)[-200:] or 'FFmpeg found no picture at that time.'))
                # The time FFmpeg reports for the picture it gave.
                shown = re.search(r'pts_time:(-?[0-9.]+)', text)
                # It must match the time asked for within 0.6 ms, so a neighbouring picture is never stored.
                if not shown or abs(float(shown.group(1)) - at) > 0.0006:
                    # A seek can land on the keyframe AFTER the picture (a transport stream with B-frames: the pictures shown just before
                    # a keyframe come after it in the file, and the seek skips them). Try once more from well before the picture; the
                    # check above still decides, so a wrong picture is never stored (#618 review).
                    if not margin:
                        # One more try, 10 seconds earlier.
                        return _grab_at(path, frame, at, start, tone, info, folder, tools, kind, approximate, margin=10.0)
                    # Refuse with the times.
                    raise ValueError(f'Picture {frame} (at {at:.3f} seconds) could not be taken exactly: FFmpeg gave the '
                                     f'picture at {shown.group(1) if shown else "an unknown time"} seconds instead, so none '
                                     'was stored. Choose an image file instead.')
                # Read the picture.
                data = out.read_bytes()
                # Small enough: stop trying qualities.
                if len(data) <= most:
                    # Done with this round.
                    break
                # Too large: remove it and try the next quality.
                out.unlink()
            # Small enough: no more shrinking.
            if data is not None and len(data) <= most:
                # Done.
                break
        # Even six shrinks were not enough (a picture this noisy is unusual): refuse in plain words.
        if data is None or len(data) > most:
            # Say so.
            raise ValueError(f'Picture {frame} (at {at:.3f} seconds) cannot be made small enough to be a chapter picture.')
        # Store the picture.
        picture = store(folder, data, 'frame', f'picture {frame}', kind)
        # Mark approximate colours (HDR without zscale), so the editor can say so.
        if approximate:
            # The flag.
            picture['approximate'] = True
        # Return the description.
        return picture


def first_frames(document, path, folder, tools, only_missing=True, origin='automatic'):
    """Give each top-level chapter of the first set that has no picture the frame at its start. Returns the number
    added. Video files only. A thin wrapper on `grab_frames` (one probe and one read of the picture times for the whole
    call); a chapter whose frame cannot be taken raises ValueError, as before."""
    # chapters imported here.
    import chapters
    # No chapter sets: nothing to do (and no need to look at the file).
    if not document['editions']:
        # Zero added.
        return 0
    # PNG beside the PNG pictures of the file, so that a chapter can be added.
    kind = document_format(document)
    # The chapters to work on; with only_missing off every chapter is given a new picture.
    wanted = [chapter for chapter in chapters.plain_chapters(document) if not (only_missing and chapter.get('picture'))]
    # Take the frames.
    added, failed, reason = grab_frames(wanted, path, folder, tools, kind, origin=origin, replace=not only_missing,
                                        context=chapters.plain_chapters(document))
    # No picture can be made for this file at all.
    if reason:
        # Refuse with the reason.
        raise ValueError(reason)
    # One frame could not be taken.
    if failed:
        # Refuse with the first.
        raise ValueError(failed[0])
    # The count.
    return added


# The filter chain that turns HDR (PQ or HLG) pictures into normal colours; used by grab_frame and grab_frames alike.
TONE_CHAIN = ('zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=tonemap=hable:desat=0,'
              'zscale=t=bt709:m=bt709:r=tv')


# ---------------------------------------------------------------- the smarter choice (D-366, D-374)

# How far into a chapter the choice looks, in seconds: the setting "Look up to N seconds into each chapter" (default 5, 1 to 15).
LOOK_DEFAULT, LOOK_MIN, LOOK_MAX = 5, 1, 15
# The first moments looked at, in seconds into the chapter; later moments follow one second apart (3, 4, 5 ...).
EARLY_MOMENTS = (0.0, 0.5, 1.0, 1.5, 2.0)
# A picture counts as blank when its grey copy varies less than this (standard deviation on 0 to 255)...
BLANK_SPREAD = 8.0
# ...or when at least this share of its pixels is this dark or darker.
BLANK_DARK_LEVEL, BLANK_DARK_SHARE = 24, 0.98
# A picture is "still fading in" when the next candidate is this much brighter AND this much more varied (a ratio).
FADE_RATIO = 1.25
# The size of the grey copy used to judge blankness, and the width of the copy used to look for text.
GREY_WIDTH, GREY_HEIGHT, LOOK_PICTURE_WIDTH = 160, 90, 640
# The longest the picture-judging FFmpeg run may take, in seconds, before it is stopped (the grab still falls back to the start frame).
JUDGE_SECONDS = 180


def look_seconds(environ=None):
    """How many seconds into a chapter the automatic choice looks: the person's setting (MEEDYA_CHAPTER_LOOK), held between 1 and
    15; the default (5) when it is missing or not a whole number."""
    # The real environment unless a test passes its own.
    environ = os.environ if environ is None else environ
    # A whole number or the default.
    try:
        # Setting text to number.
        value = int(str(environ.get('MEEDYA_CHAPTER_LOOK', LOOK_DEFAULT)).strip())
    # Not a number.
    except ValueError:
        # The default.
        return LOOK_DEFAULT
    # Held to the allowed range.
    return max(LOOK_MIN, min(LOOK_MAX, value))


def candidate_offsets(look):
    """The moments, in seconds into the chapter, that the choice looks at: 0, 0.5, 1, 1.5 and 2, then 3, 4, 5 and so on up to `look`."""
    # The early moments that fit, then one a second after that.
    return [moment for moment in EARLY_MOMENTS if moment <= look] + [float(second) for second in range(3, int(look) + 1)]


def frame_source(path, tools, moments=(), near=False, look=None):
    """Everything the choice needs to know about a file, found once for a whole batch: a dict with 'path', 'info' (the probe
    summary), 'seconds' (the picture times as floats, in order), 'numbered' (True when the list is the whole file's, so a
    position is the picture number), 'tone' and 'approximate' (the HDR plan), 'start' (the container start), 'end' (the file's
    end in seconds or None), 'look' (the look window) and 'reason'. `reason` is a plain sentence when no picture can be made
    for this file at all (sound only, no pictures, Dolby Vision profile 5), else None. `moments` and `near` read the picture times
    only around the chapter starts (and the look window after them), which is quicker for a long film."""
    # chapter_files imported here (as in grab_frame).
    import chapter_files
    # Make the path absolute.
    path = Path(path).expanduser().absolute()
    # One probe for the whole batch.
    info = chapter_files.probe_summary(path, tools)
    # The result so far.
    source = {'path': path, 'info': info, 'seconds': [], 'numbered': True, 'tone': '', 'approximate': False, 'start': 0.0,
              'end': None, 'look': look or look_seconds(), 'reason': None, 'tools': tools}
    # The sentence for a file with no pictures.
    no_pictures = 'This file has no pictures, so no frame can be used as a chapter picture.'
    # A sound-only file has no frame to take.
    if not info.get('hasVideo') or info.get('videoIndex') is None:
        # Say so.
        source['reason'] = no_pictures
        # Nothing more to read.
        return source
    # The picture times: around the moments when asked and found (the window reaches past the look window), else every picture.
    times = (chapter_files.frame_times_near(path, tools, info['videoIndex'], list(moments), after=source['look'] + 1.5)
             if near and moments else None)
    # Not read that way: the full read, whose positions are the picture numbers.
    if times is None:
        # One read of the picture times.
        times = chapter_files.frame_times(path, tools, info['videoIndex'])
        # The whole list is numbered from 0.
        source['numbered'] = True
    # Read in windows: the positions are not the file's own numbers.
    else:
        # The label names the time instead.
        source['numbered'] = False
    # No pictures at all.
    if not times:
        # Say so.
        source['reason'] = no_pictures
        # Nothing more to read.
        return source
    # One reading of the colour facts and the plan for them.
    source['tone'], source['approximate'], refusal = tone_plan(_video_facts(path, tools, info['videoIndex']), tools)
    # Dolby Vision profile 5 cannot be shown correctly.
    if refusal:
        # The reason.
        source['reason'] = refusal
        # Nothing more to read.
        return source
    # One read of the container start time.
    source['start'] = _container_start(path, tools)
    # The file's end in seconds, when known.
    source['end'] = info['duration'] / 1e9 if info.get('duration') else None
    # The times as plain numbers, in order.
    source['seconds'] = [float(t) for t in times]
    # The source.
    return source


def _chapter_limit(chapter, context, file_end):
    """The time, in seconds, a chosen picture must stay BEFORE: the earliest of the chapter's own end, the start of the next
    chapter (the earliest start after this one among `context`, a list of chapter dicts) and the end of the file. None when
    nothing limits it. A chapter dict that carries 'lookLimit' (seconds, on the file's own timeline) uses that instead."""
    # chapters imported here for the nanosecond unit.
    import chapters
    # A limit already worked out by the caller (the remux path, whose chapters are on the output's timeline).
    if chapter.get('lookLimit') is not None:
        # It, and never past the end of the file.
        return min(float(chapter['lookLimit']), file_end) if file_end is not None else float(chapter['lookLimit'])
    # Every limit that applies.
    limits = []
    # The chapter's own end.
    if chapter.get('end') is not None:
        # In seconds.
        limits.append(chapter['end'] / chapters.NS)
    # The next chapter's start.
    later = [other['start'] for other in context if other['start'] > chapter['start']]
    # The earliest of them.
    if later:
        # In seconds.
        limits.append(min(later) / chapters.NS)
    # The end of the file.
    if file_end is not None:
        # In seconds.
        limits.append(file_end)
    # The earliest, or none.
    return min(limits) if limits else None


def _grey_numbers(data):
    """(mean, spread, share of dark pixels) of one grey copy (bytes, one byte a pixel, 0 to 255)."""
    # The count.
    count = len(data)
    # The mean grey level.
    mean = sum(data) / count
    # The standard deviation (the square root of the mean of the squares minus the square of the mean).
    spread = math.sqrt(max(sum(value * value for value in data) / count - mean * mean, 0.0))
    # The share of pixels at or below the dark level.
    dark = sum(1 for value in data if value <= BLANK_DARK_LEVEL) / count
    # The three numbers.
    return mean, spread, dark


def _is_blank(entry):
    """True for a grey copy that is almost flat (a colour, black or white) or almost all very dark."""
    # Flat or nearly all dark.
    return entry['spread'] < BLANK_SPREAD or entry['dark'] >= BLANK_DARK_SHARE


def _png_ready(path, wait=10.0):
    """True when the PNG at `path` has been written completely (it ends with the PNG end marker), waiting up to `wait` seconds."""
    # The latest time to give up.
    deadline = time.monotonic() + wait
    # Poll in small steps.
    while time.monotonic() < deadline:
        # The file may not exist yet.
        try:
            # Read the last 12 bytes: the end chunk of every complete PNG.
            with open(path, 'rb') as handle:
                # To the end.
                handle.seek(-12, os.SEEK_END)
                # Complete?
                if handle.read(12)[4:8] == b'IEND':
                    # Yes.
                    return True
        # Not there yet or too short.
        except OSError:
            # Try again shortly.
            pass
        # A short pause.
        time.sleep(0.005)
    # Never completed.
    return False


def _look_at(source, picks, tools, report=None):
    """Look at the pictures numbered `picks` (ascending) with ONE FFmpeg run and return (number, why) for the first that is
    not blank and has no text; else the non-blank one with the least text; None when there is no non-blank one. FFmpeg decodes
    in software only (never the video chip), so the same file always gives the same pictures. For each wanted picture it makes
    a small grey copy (judged here) and a 640-pixel PNG (text found with Apple's text recognition in the picture helper); HDR
    is shrunk BEFORE the colour conversion, so the approximate chain costs almost nothing. FFmpeg is stopped at the first
    acceptable picture. Only counts of text leave the helper (D-272); nothing is logged. When `report` is a dict it gets
    'allBlank': True when every one of the `picks` arrived and every one was blank (D-394), else False."""
    # The times of the wanted pictures.
    at = [source['seconds'][number] for number in picks]
    # Only the exact pictures are let through (0.4 ms each way).
    keep = '+'.join(f'between(t\\,{moment - 0.0004:.6f}\\,{moment + 0.0004:.6f})' for moment in at)
    # The seek: the first picture's time minus the container start, and a little earlier so it is not skipped.
    seek = max(at[0] - source['start'] - 0.0004, 0.0)
    # Pixels made square, then shrunk to the look width (never enlarged), then HDR made normal, then split in two.
    square = "scale=w='trunc(iw*sar/2)*2':h=ih,setsar=1"
    # The shrink.
    shrink = (f"scale=w='min({LOOK_PICTURE_WIDTH},iw)':h='min({LOOK_PICTURE_WIDTH},ih)':force_original_aspect_ratio=decrease:"
              'force_divisible_by=2')
    # The whole graph: one branch to a tiny grey copy, one to an RGB picture for the text check.
    graph = (f"[0:{source['info']['videoIndex']}]select='{keep}',showinfo,"
             + ','.join(filter(None, [square, shrink, source['tone'], 'split[a][b]']))
             + f';[a]scale={GREY_WIDTH}:{GREY_HEIGHT}:flags=area,format=gray[g];[b]format=rgb24[p]')
    # The entries, one for each picture that arrived, and the pool of pictures that have text.
    entries, pool, fading = [], [], []
    # Whether the text check works on this Mac (turned off for the rest of the run when it fails).
    text_works = True
    # The answer, once found.
    answer = None

    # Judge one entry, given the one after it (or None): True when it is the answer.
    def consider(entry, after):
        # The names are those of the enclosing function.
        nonlocal text_works, answer
        # Judged once only.
        entry['done'] = True
        # A blank picture is skipped.
        if _is_blank(entry):
            # Not this one.
            return False
        # Still fading in: the next one is both brighter and more varied.
        if after is not None and after['mean'] > FADE_RATIO * entry['mean'] and after['spread'] > FADE_RATIO * entry['spread']:
            # Kept only as a last resort.
            fading.append(entry)
            # Not this one.
            return False
        # Without a text check the first picture that is not blank is the answer.
        if not text_works:
            # This one.
            answer = (entry['number'], 'first picture that is not blank')
            # Done.
            return True
        # The text check needs the whole PNG.
        png = entry['png']
        # Ask the helper, with only two numbers coming back.
        try:
            # One picture.
            found = image_rules.text_check([png])[0] if _png_ready(png) else {'failed': True}
        # No helper or no text recognition here.
        except image_rules.PictureRefused:
            # Treat as failed.
            found = {'failed': True}
        # The check did not work: stop using it.
        if found.get('failed'):
            # From now on the first picture that is not blank is used.
            text_works = False
            # This one.
            answer = (entry['number'], 'first picture that is not blank')
            # Done.
            return True
        # No text: the answer.
        if found['lines'] == 0:
            # This one.
            answer = (entry['number'], 'first clear picture')
            # Done.
            return True
        # Has text: remembered, the least text wins later (earlier on a tie, because the pool is in order).
        pool.append((found['area'], entry['number']))
        # Not this one.
        return False

    # A scratch folder for the pictures and FFmpeg's messages, removed afterwards.
    with tempfile.TemporaryDirectory(prefix='.chapter-look-') as scratch:
        # Where the 640-pixel pictures go.
        folder = Path(scratch)
        # FFmpeg's messages go to a file, so a full pipe can never stop it.
        with open(folder / 'ffmpeg.log', 'wb') as log:
            # One FFmpeg run. -copyts keeps the file's times; software decoding (no -hwaccel); each output stops after the wanted pictures.
            process = subprocess.Popen(
                [ffmpeg_for(tools, source['tone']), '-hide_banner', '-v', 'info', '-nostdin', '-y', '-copyts', '-ss', f'{seek:.6f}', '-i',
                 str(source['path']), '-an', '-sn', '-dn', '-filter_complex', graph,
                 '-map', '[g]', '-frames:v', str(len(picks)), '-fps_mode', 'passthrough', '-f', 'rawvideo', 'pipe:1',
                 '-map', '[p]', '-frames:v', str(len(picks)), '-fps_mode', 'passthrough', '-start_number', '0',
                 str(folder / 'c%03d.png')], stdout=subprocess.PIPE, stderr=log, stdin=subprocess.DEVNULL)
            # A watchdog that stops the run if it takes too long.
            watchdog = threading.Timer(JUDGE_SECONDS, process.kill)
            # Start it.
            watchdog.start()
            # Whatever happens, FFmpeg and the watchdog must end.
            try:
                # One grey copy arrives for each wanted picture.
                for position, number in enumerate(picks):
                    # Read exactly one copy.
                    data = b''
                    # A read can return less than asked.
                    while len(data) < GREY_WIDTH * GREY_HEIGHT:
                        # The next piece.
                        piece = process.stdout.read(GREY_WIDTH * GREY_HEIGHT - len(data))
                        # End of the stream.
                        if not piece:
                            # No more pictures.
                            break
                        # Add it.
                        data += piece
                    # An incomplete copy ends the run.
                    if len(data) < GREY_WIDTH * GREY_HEIGHT:
                        # Stop reading.
                        break
                    # The numbers of this picture.
                    mean, spread, dark = _grey_numbers(data)
                    # Remember it (the PNG is c000.png for the first and so on).
                    entries.append({'number': number, 'mean': mean, 'spread': spread, 'dark': dark,
                                    'png': folder / f'c{position:03d}.png'})
                    # The picture before this one can now be judged (it needed this one to see a fade).
                    if len(entries) > 1 and consider(entries[-2], entries[-1]):
                        # Found: stop.
                        break
                # Nothing found yet: the last picture has no next one, so it is judged on its own.
                if answer is None and entries and not entries[-1].get('done'):
                    # Judge it.
                    consider(entries[-1], None)
            # FFmpeg and the watchdog are always ended.
            finally:
                # Stop the watchdog.
                watchdog.cancel()
                # Stop FFmpeg (it may already be done).
                process.kill()
                # Collect it so no zombie remains.
                process.communicate()
    # Tell the caller whether every wanted picture arrived and was blank (D-394); no extra decoding is needed for this.
    if report is not None:
        # All arrived, and each is blank.
        report['allBlank'] = bool(entries) and len(entries) == len(picks) and all(_is_blank(entry) for entry in entries)
    # The first clear picture.
    if answer is not None:
        # With its reason.
        return answer
    # The one with the least text (the first on a tie).
    if pool:
        # min keeps the first of equals.
        return min(pool, key=lambda item: item[0])[1], 'least text'
    # A picture that was still fading in is better than the start picture's blank.
    if fading:
        # The first.
        return fading[0]['number'], 'still fading in'
    # Nothing usable.
    return None


def choose_frame(source, start_s, limit_s=None, report=None):
    """The picture a chapter that starts at `start_s` seconds gets: (picture position in source['seconds'], why). One place for
    every automatic picture (Suggest Chapters, the automatic pictures of a remux, the Generate button and the fix for the others,
    D-374). Candidate moments are 0, 0.5, 1, 1.5 and 2 seconds into the chapter and then each second up to the look window; for
    each the first picture at or after it is taken, and any at or after `limit_s` (the chapter's end, the next chapter's start or
    the file's end; half a millisecond of slack) is dropped. The pick is the first that is not blank and has no text, else the
    non-blank one with the least text, else the picture at the chapter's start. It never fails: any trouble gives the start picture.
    When `report` is a dict it gets 'allBlank' (D-394): True only when every sampled picture was blank AND the samples reached
    the chapter's END (within a second). A chapter with no known end is never called blank."""
    # The picture times.
    seconds = source['seconds']
    # Today's start picture: the last at or before the start (half a millisecond of slack), or picture 0.
    fallback = max(bisect.bisect_right(seconds, start_s + 0.0005) - 1, 0)
    # The ceiling: nothing at or after it.
    ceiling = float('inf') if limit_s is None else limit_s - 0.0005
    # The candidate pictures, in order, each once.
    picks = []
    # Each moment.
    for offset in candidate_offsets(source['look']):
        # The first picture at or after the moment (half a millisecond of slack).
        number = bisect.bisect_left(seconds, start_s + offset - 0.0005)
        # None left in the file, or past the limit: drop it.
        if number >= len(seconds) or seconds[number] >= ceiling:
            # Next moment.
            continue
        # Not twice.
        if not picks or picks[-1] != number:
            # Keep it.
            picks.append(number)
    # Nothing sampled yet counts as not blank.
    if report is not None:
        # Until the look says otherwise.
        report['allBlank'] = False
    # Nothing to look at: the start picture.
    if not picks:
        # With the reason.
        return fallback, 'start picture'
    # Look at them; any trouble means the start picture (never a failure).
    try:
        # One FFmpeg run.
        found = _look_at(source, picks, source['tools'], report)
    # FFmpeg or the helper could not run.
    except (OSError, ValueError, subprocess.SubprocessError):
        # Nothing found.
        found = None
        # Not judged, so not blank.
        if report is not None:
            # Keep the chapter.
            report['allBlank'] = False
    # Blank only counts when the samples reached the chapter's end or its first 5 seconds (D-394).
    if report is not None and report.get('allBlank'):
        # The time the samples must have reached: the chapter's end (never reached when it is unknown, so nothing is called blank).
        reach = ceiling
        # The last sampled picture's time must be within a second of it.
        if seconds[picks[-1]] < reach - 1.0:
            # Not far enough: do not call it blank.
            report['allBlank'] = False
    # A picture, or the start picture.
    return found if found else (fallback, 'start picture')


def grab_frames(new_chapters, path, folder, tools, kind='jpeg', progress=None, origin='automatic', replace=False, near=False, context=None):
    """Give each of `new_chapters` (chapter dicts that have a start) its automatic picture (D-344, D-374): the picture
    `choose_frame` picks, which is the first clear picture (not blank, no text) in the first seconds of the chapter and
    otherwise the chapter's first frame. The file is probed ONCE (`frame_source`); then each chapter costs one FFmpeg run to
    look at its candidate pictures and one quick run that takes the chosen one. Chapters that already have a picture are left
    exactly as they are (unless `replace`). `context` is the whole list of the file's chapters (for the next chapter's start);
    without it `new_chapters` is used. With `near` the picture times are read only around the chapter starts, which is much
    quicker for a long film, and the label then names the time, not the number.

    `progress(done, total)` is called before each grab. Returns (number added, [one phrase for each chapter whose frame could not
    be taken, naming it], reason), where the reason is a plain sentence when NO picture can be made for this file (sound
    only, Dolby Vision profile 5) and otherwise None. A failed grab never stops the rest."""
    # chapters imported here.
    import chapters
    # The chapters that need a picture, in the order given.
    wanted = [chapter for chapter in new_chapters if replace or not chapter.get('picture')]
    # Nothing to do.
    if not wanted:
        # Zero added, nothing failed.
        return 0, [], None
    # The chapter starts in seconds, in the order of `wanted`.
    moments = [chapter['start'] / chapters.NS for chapter in wanted]
    # One probe, one read of the picture times and one check of the colour facts for the whole Add.
    source = frame_source(path, tools, moments, near)
    # No picture can be made for this file.
    if source['reason']:
        # Say why.
        return 0, [], source['reason']
    # The path as the source holds it.
    path = source['path']
    # The seconds, for the labels.
    seconds = source['seconds']
    # The chapters that limit the look (all of the file's, else the ones given).
    context = context if context is not None else new_chapters
    # How many pictures were added, and the phrases for those that failed.
    added, failed = 0, []
    # Go through the chapters in the order given.
    for position, chapter in enumerate(wanted):
        # Tell the caller which picture is next.
        if progress:
            # Before the grab, so the bar moves while FFmpeg works.
            progress(position, len(wanted))
        # The picture this chapter gets: the one place the choice is made.
        number, _why = choose_frame(source, moments[position], _chapter_limit(chapter, context, source['end']))
        # Try it.
        try:
            # One quick grab at that picture's time.
            picture = _grab_at(path, number, seconds[number], source['start'], source['tone'], source['info'], folder, tools,
                               kind, source['approximate'])
        # This one could not be taken: try once with the picture shown at the chapter's start, else the chapter stays without one and is named.
        except ValueError as error:
            # The picture on screen at the chapter's start (at or before it, half a millisecond of slack), when it is another one.
            nearest = max(bisect.bisect_right(seconds, moments[position] + 0.0005) - 1, 0)
            # The first name of the chapter for the message.
            name = next((e['name'] for e in chapter.get('names', []) if e.get('name')), 'no name')
            # Second try (a mixed list of pictures would be refused only after the whole remux, so one more attempt is cheap).
            picture = None
            if nearest != number:
                # Log it.
                LOG.warning('Chapter picture %s could not be taken at picture %s (%s); trying picture %s.', name, number, error, nearest)
                # try: this one may fail too.
                try:
                    # The same grab, at the other picture's time.
                    picture = _grab_at(path, nearest, seconds[nearest], source['start'], source['tone'], source['info'], folder,
                                       tools, kind, source['approximate'])
                    # The label names the picture really taken.
                    number = nearest
                except ValueError:
                    # Still none.
                    picture = None
            # Neither worked: record the reason.
            if picture is None:
                failed.append(f'{name} ({error})')
                # Next chapter.
                continue
        # Mark where it came from and label it.
        picture['origin'] = origin
        # The picture number when the whole list was read, else the time it was taken at.
        picture['label'] = f'first frame, picture {number}' if source['numbered'] else f'first frame, at {seconds[number]:.3f} s'
        # Attach it.
        chapter['picture'] = picture
        # Count it.
        added += 1
    # Final progress.
    if progress:
        # All done.
        progress(len(wanted), len(wanted))
    # The result.
    return added, failed, None


def automatic_first_frames(document, path, folder, tools):
    """The automatic setting: (number added, [one phrase for each chapter whose frame could not be taken exactly]). Every
    chapter gets its picture or none does (a chapter list with some pictures and not others is refused), so when any frame
    cannot be taken the document is left as it was and the phrases say which. A thin wrapper on `grab_frames`."""
    # chapter_files imported here.
    import chapter_files
    # chapters imported here.
    import chapters
    # Facts about the file.
    info = chapter_files.probe_summary(path, tools)
    # No chapters, or no video: nothing to do.
    if not document['editions'] or not info.get('hasVideo') or info.get('videoIndex') is None:
        # No pictures added, no failures.
        return 0, []
    # The chapters without a picture, in order.
    wanted = [chapter for chapter in chapters.plain_chapters(document) if not chapter.get('picture')]
    # Work on stand-ins, so a failure leaves the document exactly as it was (the end is kept: it limits how far the choice looks).
    stand_ins = [{'start': chapter['start'], 'end': chapter.get('end'), 'names': chapter.get('names', [])} for chapter in wanted]
    # Take the frames; every chapter of the file limits the look, not only the ones without a picture.
    added, failed, reason = grab_frames(stand_ins, path, folder, tools, document_format(document),
                                        context=chapters.plain_chapters(document))
    # Nothing can be made for this file.
    if reason:
        # Not added; the reason says why.
        return 0, [reason]
    # Any failure: change nothing and return the reasons.
    if failed:
        # Zero added.
        return 0, failed
    # All succeeded: attach every picture.
    for chapter, stand_in in zip(wanted, stand_ins):
        # Attach it.
        chapter['picture'] = stand_in['picture']
    # Return the count and no failures.
    return added, []


# Make the missing chapter pictures of a remux from the source file or files (D-370, D-373).
def fill_missing(chapters_list, sources, folder, tools, say, kind='jpeg', progress=None, failed_out=None):
    """Give every chapter of `chapters_list` (chapter dicts on the OUTPUT's timeline, with 'start' in nanoseconds) that has no
    picture the frame at its start, taken from the SOURCE (D-370, D-373), never from the new output. `sources` is a list of
    (output start, output end or None, file, shift) in seconds: a chapter that starts at time t of the output lies in the entry
    whose range holds t and is taken at time t - shift of that file. Returns the number added.

    All or none: if any frame cannot be taken, or a refusal applies (Dolby Vision profile 5, a file with no pictures), every new
    picture is discarded and ONE `say` line names the chapters, because MP4 keeps pictures for every chapter or none (D-127).
    Pictures that already exist are never touched. `progress(done, total)` is called as in `grab_frames`. When `failed_out` is a
    list, the phrases of the chapters whose frame could not be taken are appended to it (the caller may refuse a mixed list)."""
    # chapters imported here.
    import chapters
    # The chapters that need a picture.
    missing = [chapter for chapter in chapters_list if not chapter.get('picture')]
    # Nothing to do (so running twice adds nothing).
    if not missing:
        # Zero added.
        return 0
    # No place to take frames from.
    if not sources:
        # Nothing can be added.
        return 0
    # The work for each file: (file, [(chapter, stand-in)]), in the order the files first appear.
    groups = {}
    # Go through the chapters.
    for chapter in missing:
        # Where the chapter starts in the output, in seconds.
        moment = chapter['start'] / chapters.NS
        # The last entry that starts at or before the moment and has not ended; else the first entry.
        entry = next((e for e in reversed(sources) if e[0] <= moment + 0.0005 and (e[1] is None or moment < e[1])), None) or sources[0]
        # Time in the file, never before its start.
        at = max(moment - float(entry[3]), 0.0)
        # How far the choice may look, on the file's own timeline: the earliest of the chapter's end, the next chapter's start and the entry's end.
        limits = [chapter['end'] / chapters.NS] if chapter.get('end') is not None else []
        # The next chapter of the output.
        later = [other['start'] / chapters.NS for other in chapters_list if other['start'] > chapter['start']]
        # The earliest of them.
        if later:
            # Keep it.
            limits.append(min(later))
        # The end of the entry the chapter lies in.
        if entry[1] is not None:
            # Keep it.
            limits.append(float(entry[1]))
        # A stand-in with the file's time, so grab_frames works on the file's own timeline.
        stand_in = {'start': round(at * chapters.NS), 'names': chapter.get('names', []),
                    'lookLimit': (min(limits) - float(entry[3])) if limits else float('inf')}
        # Remember it under its file.
        groups.setdefault(str(entry[2]), []).append((chapter, stand_in))
    # Pictures added so far, the phrases of the chapters that failed, and a reason that stops everything.
    count, failed, reason, approximate = 0, [], None, False
    # For the progress bar: how many pictures there are in all and how many are done.
    total, done = len(missing), 0
    # Go through the files.
    for path, pairs in groups.items():
        # Pass the progress on with the count of the earlier files added.
        inner = (lambda n, _t, base=done: progress(base + n, total)) if progress else None
        # Take the frames for this file's chapters, reading the picture times near them only.
        added, bad, reason = grab_frames([stand for _, stand in pairs], path, folder, tools, kind, inner, near=True)
        # A refusal stops everything.
        if reason:
            # Leave the loop.
            break
        # Count and keep the failures.
        count, failed, done = count + added, failed + bad, done + len(pairs)
        # Any approximate picture.
        approximate = approximate or any((stand.get('picture') or {}).get('approximate') for _, stand in pairs)
    # A refusal or a failed frame: discard all, one line.
    if reason or failed:
        # Tell the caller which chapters failed.
        if failed_out is not None:
            failed_out.extend(failed if failed else [reason])
        # The line.
        say('No chapter pictures were added to the new file: ' + (reason if reason else
            'the frame could not be taken for ' + '; '.join(failed) + '. The pictures are all added or none are.'))
        # Nothing was attached.
        return 0
    # Attach every picture.
    for pairs in groups.values():
        # Each chapter gets its stand-in's picture.
        for chapter, stand in pairs:
            # Attach it.
            chapter['picture'] = stand['picture']
    # Say so once when colours are approximate (D-368).
    if approximate:
        # The shared sentence.
        say(APPROXIMATE_NOTE)
    # How many were added.
    return count


def blank_chapter_ids(chapters_list, path, tools, limit_s, context=None):
    """The ids (uid) of the chapters in `chapters_list` (top-level chapter dicts of one file's own set) in which EVERY sampled
    picture is blank and which are no longer than `limit_s` seconds (D-394). The samples are the ones `choose_frame` takes
    (D-374), so a chapter costs one short FFmpeg run. A chapter is judged only when its whole length is no more than the limit
    AND no more than the look window the samples cover, and the samples must reach within a second of its end: a longer chapter
    is never called blank, because pictures after the sampled seconds were not seen. A chapter with sub-chapters, with no uid,
    or with no known end is never reported. `context` is the whole list (for the next chapter's start); `path` is the media
    file. Returns a list of uids, in order; an empty list when pictures cannot be read."""
    # chapters imported here for the nanosecond unit.
    import chapters
    # Setting 0 (or less) is off.
    if not limit_s or limit_s <= 0:
        # Nothing to find.
        return []
    # The whole list limits the look.
    context = context if context is not None else chapters_list
    # The look window the samples cover; no chapter longer than it (or than the limit) is judged.
    look = look_seconds()
    # The longest chapter that may be judged, in seconds.
    longest = min(float(limit_s), float(look))
    # The chapters that are short enough, found BEFORE any picture time is read: (chapter, start in seconds).
    candidates = []
    # Each chapter in turn.
    for chapter in chapters_list:
        # Not with sub-chapters, nor without an id or an exact start.
        if chapter.get('children') or not chapter.get('uid') or not isinstance(chapter.get('start'), int):
            # Skip.
            continue
        # Where it must stop: its end or the next start; unknown means it is left alone.
        stop = _chapter_limit(chapter, context, None)
        # The start in seconds.
        start_s = chapter['start'] / chapters.NS
        # Unknown, empty or too long: leave it.
        if stop is None or stop <= start_s or stop - start_s > longest:
            # Skip.
            continue
        # Keep it.
        candidates.append((chapter, start_s))
    # Nothing to look at.
    if not candidates:
        # None found.
        return []
    # One probe for the batch; the picture times are read only around the candidates' starts.
    source = frame_source(path, tools, [start for _chapter, start in candidates], True, look)
    # No pictures can be made for this file.
    if source['reason']:
        # Nothing is judged.
        return []
    # The ids found.
    found = []
    # Each candidate in turn.
    for chapter, start_s in candidates:
        # Where it must stop looking: its end, the next start, or the file's end.
        stop = _chapter_limit(chapter, context, source['end'])
        # Sample it, and ask whether every picture was blank.
        report = {}
        # The same choice every automatic picture uses.
        choose_frame(source, start_s, stop, report)
        # Every picture blank and the samples reached the end.
        if report.get('allBlank'):
            # Report it.
            found.append(chapter['uid'])
    # The ids.
    return found
