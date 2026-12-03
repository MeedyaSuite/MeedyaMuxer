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
picture is scaled down to at most 2160 pixels on the longest side (the person's setting may lower that), never cropped,
stretched or enlarged. Refuses plainly (D-092); runs only the fixed programs `ffmpeg` and `ffprobe`, with an argument list,
and the picture helper.
"""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile

import image_rules

MAX_SOURCE_BYTES = image_rules.MAX_FILE_BYTES   # a picture file larger than this is refused (D-129)
MAX_BYTES = 2_000_000             # each stored picture
CHAPTER_SIDE = image_rules.CHAPTER_SIDE   # longest side of a chapter picture: 2160 for every file (D-129; D-127's 1920 and 3000 are replaced)
GRAB_SIDE = 1280                  # a grabbed frame is scaled down to this (or to the person's lower setting)
ORIGINS = ('kept', 'file', 'frame', 'automatic')
TIMEOUT = 120


# ---------------------------------------------------------------- JPEG facts

def jpeg_info(data):
    """{'width', 'height', 'baseline', 'components', 'orientation'} of JPEG bytes, or ValueError. Only the headers are
    read."""
    if not isinstance(data, (bytes, bytearray)) or data[:3] != b'\xff\xd8\xff':
        raise ValueError('This is not a JPEG picture.')
    at, orientation, found = 2, 1, None
    while at + 4 <= len(data):
        if data[at] != 0xFF:
            at += 1
            continue
        marker = data[at + 1]
        if marker == 0xFF:
            at += 1
            continue
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            at += 2
            continue
        length = int.from_bytes(data[at + 2:at + 4], 'big')
        if length < 2:
            raise ValueError('This JPEG picture is damaged.')
        body = data[at + 4:at + 2 + length]
        if marker == 0xE1 and body[:6] == b'Exif\0\0':
            orientation = _exif_orientation(body[6:]) or 1
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            if len(body) < 6:
                raise ValueError('This JPEG picture is damaged.')
            found = {'height': int.from_bytes(body[1:3], 'big'), 'width': int.from_bytes(body[3:5], 'big'),
                     'components': body[5], 'baseline': marker in (0xC0, 0xC1), 'orientation': orientation}
            break
        if marker == 0xDA:
            break
        at += 2 + length
    if not found or not found['width'] or not found['height']:
        raise ValueError('This JPEG picture is damaged.')
    found['orientation'] = orientation
    return found


def _exif_orientation(tiff):
    """The EXIF orientation (1 to 8) in the TIFF part of an Exif block, or None."""
    if len(tiff) < 8 or tiff[:2] not in (b'II', b'MM'):
        return None
    order = 'little' if tiff[:2] == b'II' else 'big'
    start = int.from_bytes(tiff[4:8], order)
    if start + 2 > len(tiff):
        return None
    count = int.from_bytes(tiff[start:start + 2], order)
    for number in range(min(count, 64)):
        entry = tiff[start + 2 + number * 12:start + 14 + number * 12]
        if len(entry) == 12 and int.from_bytes(entry[:2], order) == 0x0112:
            value = int.from_bytes(entry[8:10], order)
            return value if 1 <= value <= 8 else None
    return None


PNG_SIGNATURE = b'\x89PNG\r\n\x1a\n'
MAX_NEW_PNG_BYTES = 16_000_000     # a new picture made as PNG (to sit beside the PNG pictures a file already holds)
MAX_KEPT_BYTES = 256_000_000      # a picture already in a file is kept whatever its size, up to a sanity limit


def image_kind(data):
    """'jpeg' or 'png' for picture bytes, else None."""
    if data[:3] == b'\xff\xd8\xff':
        return 'jpeg'
    if data[:8] == PNG_SIGNATURE:
        return 'png'
    return None


def png_info(data):
    """{'width', 'height'} of PNG bytes (read from the header only), or ValueError. Bytes after the picture are ignored."""
    if data[:8] != PNG_SIGNATURE or data[12:16] != b'IHDR' or len(data) < 24:
        raise ValueError('This is not a PNG picture.')
    width, height = int.from_bytes(data[16:20], 'big'), int.from_bytes(data[20:24], 'big')
    if not width or not height:
        raise ValueError('This PNG picture is damaged.')
    return {'width': width, 'height': height}


def format_conflict(datas):
    """A plain sentence when the pictures of one file are in two formats (one picture track holds one format), else None."""
    kinds = {image_kind(data) for data in datas if data}
    if len(kinds) > 1:
        return ('This file keeps its chapter pictures as PNG, and a picture track holds only one kind of picture, so a '
                'JPEG picture cannot be added next to them. Remove the PNG pictures (or the new ones) first. Nothing '
                'was changed.')
    return None


def document_format(document):
    """'png' when the chapters already hold a PNG picture that the file keeps (new pictures are then made as PNG, so that
    the one picture track holds one kind), else 'jpeg'."""
    import chapters
    kept = [c['picture'].get('format', 'jpeg') for c in chapters.plain_chapters(document)
            if c.get('picture') and c['picture'].get('origin') == 'kept']
    return 'png' if 'png' in kept else 'jpeg'


def format_plan(document):
    """(chapters whose picture is made PNG, conflict sentence or None) for what the save will write. The check and the save
    both ask this, so a promise before saving is never one the save then breaks. A picture the person chose or grabbed as
    JPEG beside the PNG pictures of the file is converted to PNG (the decoded picture, nothing cropped); two kinds that
    cannot be made one (the file's own JPEG and PNG pictures together) stay a refusal."""
    import chapters
    pictured = [c for c in chapters.plain_chapters(document) if c.get('picture')]
    kinds = {c['picture'].get('format', 'jpeg') for c in pictured}
    if len(kinds) < 2:
        return [], None
    kept = {c['picture'].get('format', 'jpeg') for c in pictured if c['picture'].get('origin') == 'kept'}
    if kept == {'png'}:
        return [c for c in pictured if c['picture'].get('format', 'jpeg') != 'png'], None
    return [], format_conflict([b'\x89PNG\r\n\x1a\n' if k == 'png' else b'\xff\xd8\xff' for k in kinds])


def unify_formats(document, tools):
    """Carry out `format_plan`: make the pictures it names PNG, in the picture folder. Returns how many."""
    convert, conflict = format_plan(document)
    if conflict:
        raise ValueError(conflict)
    folder = document.get('pictureFolder') or ''
    for chapter in convert:
        old = chapter['picture']
        data = to_png(load(folder, old), tools)
        new = store(folder, data, old['origin'], old.get('label', ''), 'png')
        chapter['picture'] = new
    return len(convert)


def to_png(data, tools):
    """PNG bytes of the decoded picture `data` (a JPEG), at most the chapter size on the longest side (D-129): the one place
    a PNG is made from a picture."""
    with tempfile.TemporaryDirectory(prefix='.chapter-picture-') as scratch:
        source, out = Path(scratch) / 'in.jpg', Path(scratch) / 'out.png'
        source.write_bytes(data)
        cap = image_rules.side_limit('chapter')
        done = _run([tools['ffmpeg'], '-v', 'error', '-nostdin', '-y', '-i', str(source), '-frames:v', '1', '-vf',
                     f"scale=w='min({cap},iw)':h='min({cap},ih)':force_original_aspect_ratio=decrease,format=rgb24", str(out)],
                    'FFmpeg')
        if done.returncode or not out.exists():
            raise ValueError('A picture could not be made into a PNG to match the file. Nothing was changed.')
        return out.read_bytes()


def check_picture(picture):
    """ValueError unless `picture` has the small shape the app and the worker share."""
    if not isinstance(picture, dict):
        raise ValueError('A chapter picture is not in the expected form.')
    digest = picture.get('sha256')
    if not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest):
        raise ValueError('A chapter picture has no valid digest.')
    for key in ('width', 'height', 'bytes'):
        value = picture.get(key)
        if not isinstance(value, int) or isinstance(value, bool) or not 0 < value < 1 << 31:
            raise ValueError('A chapter picture has no valid size.')
    if picture.get('format', 'jpeg') not in ('jpeg', 'png'):
        raise ValueError('A chapter picture is in a form the app does not hold.')
    if picture.get('origin') not in ORIGINS:
        raise ValueError('A chapter picture has an unknown origin.')
    label = picture.get('label', '')
    if not isinstance(label, str) or len(label) > 300:
        raise ValueError('A chapter picture has a label that is too long.')


# ---------------------------------------------------------------- the store

def store_path(folder, digest):
    return Path(folder) / f'{digest}.jpg'


def store(folder, data, origin, label='', kind=None):
    """Write picture bytes into the picture folder and return their description. A picture of origin 'kept' (already in
    the file) is a JPEG or a PNG of any size and is stored byte for byte; every other picture is a JPEG within the size
    limit and within the chapter picture size (D-129). `kind='png'` stores a new picture as a PNG, which is only for a file whose own pictures are PNG (a picture track
    holds one kind). ValueError otherwise."""
    found = image_kind(data)
    if found == 'png' and (origin == 'kept' or kind == 'png'):
        info = png_info(data)
        kind = 'png'
    else:
        info = jpeg_info(data)
        kind = 'jpeg'
    if origin != 'kept':
        cap = image_rules.side_limit('chapter')
        if max(info['width'], info['height']) > cap:
            raise ValueError(f'The picture is {info["width"]} by {info["height"]} pixels; the largest chapter picture is '
                             f'{cap} pixels on its longest side.')
    limit = MAX_KEPT_BYTES if origin == 'kept' else MAX_NEW_PNG_BYTES if kind == 'png' else MAX_BYTES
    if len(data) > limit:
        raise ValueError(f'The picture is {len(data) / 1e6:.1f} MB; the largest stored is {limit / 1e6:.0f} MB.')
    digest = hashlib.sha256(data).hexdigest()
    if folder is not None:   # no folder: the picture is described, not stored (a reader that only needs to know it is there)
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        target = store_path(folder, digest)
        if not target.exists():
            part = target.with_name(f'.{digest}.part')
            part.write_bytes(data)
            part.replace(target)
    return {'sha256': digest, 'width': info['width'], 'height': info['height'], 'bytes': len(data),
            'origin': origin, 'label': str(label)[:300], 'format': kind}


def load(folder, picture):
    """The bytes of a stored picture, checked against its digest and size. ValueError when missing or changed."""
    check_picture(picture)
    if not folder:
        raise ValueError('The chapter pictures were not sent with the job (no picture folder).')
    target = store_path(folder, picture['sha256'])
    try:
        data = target.read_bytes()
    except OSError:
        raise ValueError('A chapter picture is missing from the picture folder. Remove the picture or choose it again. '
                         'Nothing was changed.') from None
    if hashlib.sha256(data).hexdigest() != picture['sha256'] or len(data) != picture['bytes']:
        raise ValueError('A chapter picture changed since it was chosen. Remove the picture or choose it again. '
                         'Nothing was changed.')
    return data


def pictured(document):
    """[(path, chapter)] of every chapter that has a picture, in document order."""
    import chapters
    return [(path, chapter) for _, path, chapter, _ in chapters.every_chapter(document) if chapter.get('picture')]


# ---------------------------------------------------------------- picture files

def _run(arguments, what):
    try:
        done = subprocess.run(arguments, capture_output=True, timeout=TIMEOUT)
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError(f'{what} could not be run.') from None
    return done


def choose_image(path, folder):
    """Read a picture file the person chose and store it as a chapter picture. Returns (the description, [plain lines saying
    what was done to it]). A JPEG within the limits is stored as it is; the rest goes through the picture helper."""
    path = Path(path).expanduser().absolute()
    if not path.is_file():
        raise ValueError('The picture file does not exist.')
    try:
        kind, facts = image_rules.read_header(path)
    except image_rules.PictureRefused as refused:
        raise ValueError(str(refused)) from None
    side = image_rules.side_limit('chapter')
    label = path.name
    if kind == 'jpeg':
        size = path.stat().st_size
        if size <= MAX_BYTES:
            data = path.read_bytes()
            info = jpeg_info(data)
            if (info['baseline'] and info['components'] in (1, 3) and info['orientation'] == 1
                    and max(info['width'], info['height']) <= side):
                lines = []
                if not image_rules.keep_location():
                    data, removed = image_rules.strip_private(data)
                    if removed:
                        lines.append('The place this picture was taken and the camera\'s serial number were removed.')
                return store(folder, data, 'file', label), lines   # within the limits: as given
    try:
        done = image_rules.prepare(path, 'chapter', kind=kind, facts=facts, max_bytes=MAX_BYTES)
    except image_rules.PictureRefused as refused:
        raise ValueError(str(refused)) from None
    lines = list(done['details'])
    if facts.get('location') or facts.get('serial'):
        lines.append('The place this picture was taken and the camera\'s serial number are not kept: a picture that has to '
                     'be converted carries no camera details.' if image_rules.keep_location() else
                     'The place this picture was taken and the camera\'s serial number were removed.')
    return store(folder, done['data'], 'file', label), lines


def bars_preview(folder, picture):
    """The black-bar offer for a stored chapter picture (D-133): {'offer': None} when there is nothing to offer, else
    {'offer': {'text', 'crop', 'before': description, 'after': description}} where `after` is the cropped picture, already
    in the picture folder so that the window can show both. Nothing is changed: the chapter keeps its picture until the person
    chooses "Remove Bars". The picture is read by the picture helper like any other."""
    data = load(folder, picture)
    kind = 'png' if image_kind(data) == 'png' else 'jpeg'
    with tempfile.TemporaryDirectory(prefix='.chapter-picture-') as scratch:
        path = Path(scratch) / ('p.png' if kind == 'png' else 'p.jpg')
        path.write_bytes(data)
        try:
            found = image_rules.prepare(path, 'chapter', fmt=kind, detect_bars=True, max_bytes=MAX_NEW_PNG_BYTES)
            offer = image_rules.bars_offer(found.get('bars') or {}, found['width'], found['height'])
            if not offer or (found['width'], found['height']) != (picture['width'], picture['height']):
                return {'offer': None}
            cropped = image_rules.prepare(path, 'chapter', fmt=kind, crop=offer['crop'],
                                          max_bytes=MAX_NEW_PNG_BYTES if kind == 'png' else MAX_BYTES)
        except image_rules.PictureRefused as refused:
            raise ValueError(str(refused)) from None
    label = (picture.get('label') or '') + (' ' if picture.get('label') else '') + '(black bars removed)'
    after = store(folder, cropped['data'], picture.get('origin') if picture.get('origin') in ('file', 'frame') else 'file',
                  label, kind)
    return {'offer': {'text': offer['text'], 'crop': offer['crop'], 'before': picture, 'after': after}}


def convert_image(path, folder, has_video=None, tools=None):
    """`choose_image` without the lines. (`has_video` and `tools` are no longer needed: the chapter size is 2160 for every file
    and the picture helper reads the file.)"""
    return choose_image(path, folder)[0]


# ---------------------------------------------------------------- frame grabs

def _video_facts(path, tools, index):
    done = _run([tools['ffprobe'], '-v', 'error', '-select_streams', str(index), '-show_entries',
                 'stream=color_transfer,codec_name:stream_side_data=dv_profile', '-of', 'json', str(path)], 'FFprobe')
    try:
        stream = json.loads(done.stdout or b'{}')['streams'][0]
    except (ValueError, KeyError, IndexError):
        raise ValueError('The picture track of this file could not be read.') from None
    profiles = [item.get('dv_profile') for item in stream.get('side_data_list', []) if 'dv_profile' in item]
    return stream.get('color_transfer', ''), profiles


def tonemapping_available(tools):
    """True when this FFmpeg has `zscale` (the filter that makes PQ and HLG frames linear and back); measured absent
    in the FFmpeg tested (plan section 11)."""
    done = _run([tools['ffmpeg'], '-hide_banner', '-filters'], 'FFmpeg')
    return bool(re.search(rb'\bzscale\b', done.stdout))


def _container_start(path, tools):
    """The start time of the file in seconds (0 when it has none): the amount FFmpeg adds to a seek."""
    done = _run([tools['ffprobe'], '-v', 'error', '-show_entries', 'format=start_time', '-of', 'json', str(path)], 'FFprobe')
    try:
        return float(json.loads(done.stdout or b'{}')['format']['start_time'])
    except (ValueError, KeyError, TypeError):
        return 0.0


AUTOMATIC_HDR = ('Automatic chapter pictures cannot be made for HDR video with the FFmpeg in use (it cannot convert HDR '
                 'colours to normal ones), so none are added. To give chapters pictures, choose an image file for each one, '
                 'or turn the automatic setting off.')


def automatic_unavailable(path, tools, info=None):
    """A plain sentence when the automatic first-frame pictures cannot be made for this video (HDR that this FFmpeg cannot
    convert, or Dolby Vision profile 5), else None. The check and the save both ask this, so that a promise made before
    saving is never one the save then breaks."""
    import chapter_files
    try:
        info = info or chapter_files.probe_summary(path, tools)
        if info.get('videoIndex') is None:
            return None
        transfer, profiles = _video_facts(path, tools, info['videoIndex'])
    except ValueError:
        return None
    if 5 in profiles:
        return ('Automatic chapter pictures cannot be made for Dolby Vision profile 5 video (its colours cannot be shown '
                'correctly without its own processing), so none are added. Choose an image file for each chapter instead.')
    if transfer in ('smpte2084', 'arib-std-b67') and not tonemapping_available(tools):
        return AUTOMATIC_HDR
    return None


def grab_frame(path, frame, folder, tools, info=None, kind='jpeg'):
    """Store picture number `frame` (counting from 0) of the file as a chapter picture. The frame is found by its exact
    presentation time, made square, turned as the file says, and scaled to at most 1280 pixels, or the person's lower chapter picture size (D-126). Refuses HDR
    pictures unless this FFmpeg can tone-map them, and Dolby Vision profile 5."""
    import chapter_files
    path = Path(path).expanduser().absolute()
    info = info or chapter_files.probe_summary(path, tools)
    if not info.get('hasVideo') or info.get('videoIndex') is None:
        raise ValueError('This file has no pictures, so no frame can be used as a chapter picture.')
    if not isinstance(frame, int) or isinstance(frame, bool) or frame < 0:
        raise ValueError('The picture number is not a whole number from 0.')
    times = chapter_files.frame_times(path, tools, info['videoIndex'])
    if frame >= len(times):
        raise ValueError(f'This file has {len(times)} pictures; there is no picture number {frame}.')
    transfer, profiles = _video_facts(path, tools, info['videoIndex'])
    if 5 in profiles:
        raise ValueError('This is Dolby Vision profile 5, whose colours cannot be shown correctly without its own '
                         'processing, so no picture is taken from it.')
    tone = ''
    if transfer in ('smpte2084', 'arib-std-b67'):
        if not tonemapping_available(tools):
            raise ValueError('This picture is HDR, and the FFmpeg in use cannot convert HDR to normal colours '
                             '(it has no zscale filter), so a picture taken from it would have wrong colours. Choose an '
                             'image file instead.')
        tone = ('zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=tonemap=hable:desat=0,'
                'zscale=t=bt709:m=bt709:r=tv')
    at = float(times[frame])
    start = _container_start(path, tools)
    # FFmpeg adds the file's own start time to an input seek, and the packet times above include it, so the seek is the
    # picture's time minus that start. -copyts keeps the file's times, and the filter lets through only a picture at or
    # after this time; the first one is then checked against the time asked for, so a wrong picture is never stored.
    seek = max(at - start - 0.0004, 0.0)
    grab_side = min(GRAB_SIDE, image_rules.side_limit('chapter'))
    square = "scale=w='trunc(iw*sar/2)*2':h=ih,setsar=1"
    filters = ','.join(filter(None, [tone, square]))
    with tempfile.TemporaryDirectory(prefix='.chapter-picture-') as scratch:
        png = kind == 'png'
        out = Path(scratch) / ('frame.png' if png else 'frame.jpg')
        data = None
        for quality in ((None,) if png else (3, 5, 8, 12, 16)):
            command = [tools['ffmpeg'], '-hide_banner', '-v', 'info', '-nostdin', '-y', '-copyts', '-ss', f'{seek:.6f}',
                       '-i', str(path), '-map', f'0:{info["videoIndex"]}', '-frames:v', '1', '-vf',
                       f"select='gte(t\\,{at - 0.0004:.6f})',showinfo,{filters},"
                       f"scale=w='min({grab_side},iw)':h='min({grab_side},ih)':force_original_aspect_ratio=decrease,"
                       + ('format=rgb24' if png else 'format=yuvj420p'), *(() if png else ('-q:v', str(quality))), str(out)]
            done = _run(command, 'FFmpeg')
            text = done.stderr.decode(errors='replace')
            if done.returncode or not out.exists():
                lines = [line for line in text.splitlines() if 'showinfo' not in line and line.strip()]
                raise ValueError(f'Picture {frame} (at {at:.3f} seconds) could not be taken from the file: '
                                 + (' '.join(lines)[-200:] or 'FFmpeg found no picture at that time.'))
            shown = re.search(r'pts_time:(-?[0-9.]+)', text)
            if not shown or abs(float(shown.group(1)) - at) > 0.0006:
                raise ValueError(f'Picture {frame} (at {at:.3f} seconds) could not be taken exactly: FFmpeg gave the '
                                 f'picture at {shown.group(1) if shown else "an unknown time"} seconds instead, so none '
                                 'was stored. Choose an image file instead.')
            data = out.read_bytes()
            if len(data) <= (MAX_NEW_PNG_BYTES if png else MAX_BYTES):
                break
            out.unlink()
        return store(folder, data, 'frame', f'picture {frame}', kind)


def first_frames(document, path, folder, tools, only_missing=True, origin='automatic'):
    """Give each top-level chapter of the first set that has no picture the frame at its start. Returns the number
    added. Video files only."""
    import chapter_files
    import chapters
    info = chapter_files.probe_summary(path, tools)
    if not info.get('hasVideo'):
        raise ValueError('This file has no pictures, so chapters cannot get a first-frame picture.')
    times = chapter_files.frame_times(path, tools, info['videoIndex'])
    if not document['editions'] or not times:
        return 0
    kind = document_format(document)   # PNG beside the PNG pictures of the file, so that a chapter can be added
    added = 0
    for chapter in chapters.plain_chapters(document):
        if only_missing and chapter.get('picture'):
            continue
        start = chapter['start'] / chapters.NS
        number = max((i for i, t in enumerate(times) if float(t) <= start + 0.0005), default=0)
        picture = grab_frame(path, number, folder, tools, info, kind)
        picture['origin'] = origin
        picture['label'] = f'first frame, picture {number}'
        chapter['picture'] = picture
        added += 1
    return added


def automatic_first_frames(document, path, folder, tools):
    """The automatic setting: (number added, [one phrase for each chapter whose frame could not be taken exactly]). Every
    chapter gets its picture or none does (a chapter list with some pictures and not others is refused), so when any frame
    cannot be taken the document is left as it was and the phrases say which. The check runs this on a copy, the save on the
    document, so what the check says is what the save does."""
    import copy
    import chapter_files
    import chapters
    info = chapter_files.probe_summary(path, tools)
    times = chapter_files.frame_times(path, tools, info['videoIndex']) if info.get('hasVideo') else []
    if not document['editions'] or not times:
        return 0, []
    kind = document_format(document)
    found, failed = [], []
    for position, chapter in enumerate(chapters.plain_chapters(document), 1):
        if chapter.get('picture'):
            continue
        number = max((i for i, t in enumerate(times) if float(t) <= chapter['start'] / chapters.NS + 0.0005), default=0)
        try:
            picture = grab_frame(path, number, folder, tools, info, kind)
        except ValueError as error:
            name = next((e['name'] for e in chapter.get('names', []) if e.get('name')), 'no name')
            failed.append(f'chapter {position} ({name}): {error}')
            continue
        picture['origin'] = 'automatic'
        picture['label'] = f'first frame, picture {number}'
        found.append((chapter, picture))
    if failed:
        return 0, failed
    for chapter, picture in found:
        chapter['picture'] = picture
    return len(found), []
