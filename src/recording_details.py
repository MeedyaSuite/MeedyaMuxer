# Keep a recording's device, place, camera and date details when its tracks are copied to a new file.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""QuickTime-family files record details such as the camera, the lens, the location and the recording date.

They are held in metadata boxes on the whole file and on single tracks, and in the creation times.
For MOV, MP4 and M4A outputs the missing boxes and the times are put back after the copy. For other
outputs, what can be kept as text tags is checked, and everything else is named before the job runs.
"""
import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess
import tempfile

import library_metadata as library

# File types that can hold these boxes.
QUICKTIME_FAMILY = {'.mov', '.mp4', '.m4v', '.m4a', '.m4b', '.qta', '.3gp', '.3g2'}
# Output types where details can be put back exactly.
EXACT_OUTPUTS = {'.mov', '.mp4', '.m4a', '.m4v'}
# Tags that describe the file's wrapping, not the recording.
WRAPPER_KEYS = {'major_brand', 'minor_version', 'compatible_brands', 'encoder'}
CREATED = 'file creation date'
# Tags written by a program about the file's own packaging. Losing them loses nothing about the recording.
PACKAGING_TAGS = WRAPPER_KEYS | {'handler_name', 'vendor_id', 'duration', 'language', 'bps', 'number_of_frames',
                                 'number_of_bytes', '_statistics_tags', '_statistics_writing_app',
                                 '_statistics_writing_date_utc', 'variant_bitrate', 'service_name',
                                 'service_provider'}
# Timed data tracks record things moment by moment. Known kinds, by part of their key name.
TIMED_NAMES = (('cinematic-audio', 'Audio Mix data'), ('detected-face', 'face detection data'),
               ('video-orientation', 'orientation changes'), ('live-photo', 'Live Photo data'),
               ('illuminance', 'light level data'), ('milli-lux', 'light level data'),
               ('segment-identifier', 'recording segment data'), ('location', 'location track'))
NAMES = {
    'com.apple.quicktime.location.ISO6709': 'location (GPS)',
    'com.apple.quicktime.location.accuracy.horizontal': 'location accuracy',
    'com.apple.quicktime.make': 'device maker',
    'com.apple.quicktime.model': 'device model',
    'com.apple.quicktime.software': 'device software version',
    'com.apple.quicktime.creationdate': 'recording date and time zone',
    'com.apple.quicktime.camera.lens_model': 'camera lens',
    'com.apple.quicktime.camera.focal_length.35mm_equivalent': 'focal length',
    'com.apple.VoiceMemos.tsrp': 'Voice Memos transcript',
    '©xyz': 'location (GPS)',
}


def applies(source):
    return Path(source).suffix.lower() in QUICKTIME_FAMILY


def _name(key):
    return NAMES.get(key, key)


def _timed_name(keys):
    return next((name for part, name in TIMED_NAMES if part in keys), 'timed data (' + (keys or 'unnamed') + ')')


def _keyed(meta):
    """The key and value of every entry in a metadata box that lists its keys."""
    body = meta if meta[4:8] == b'hdlr' else meta[4:]
    boxes = dict(library.atoms(body))
    if b'keys' not in boxes or b'ilst' not in boxes:
        # An iTunes-style list: each child box is named by its tag.
        return {key.decode('latin1'): value for key, value in library.atoms(boxes.get(b'ilst', b''))}
    names = [entry.decode('utf-8', 'replace') for _, entry in library.atoms(boxes[b'keys'][8:])]
    values = {}
    for number, value in library.atoms(boxes[b'ilst']):
        index = int.from_bytes(number, 'big') - 1
        if 0 <= index < len(names):
            values[names[index]] = value
    return values


def _recording_keys(meta):
    """Keys that say something about the recording, leaving out those about how the file was written."""
    return {key: value for key, value in _keyed(meta).items()
            if key.lower() not in PACKAGING_TAGS | {'creation_time', '©too'}}


def _movie(path):
    with Path(path).open('rb') as file:
        return library.mp4_movie_index(file)[2]


def _tracks(movie):
    """(handler, boxes) for every track, in file order."""
    result = []
    for key, value in movie:
        if key == b'trak':
            boxes = dict(library.atoms(value))
            result.append((dict(library.atoms(boxes[b'mdia']))[b'hdlr'][8:12], boxes))
    return result


def _created(header):
    return struct.unpack_from('>Q' if header[0] else '>I', header, 4)[0]


def inventory(path, positions=None):
    """Every recording detail in a QuickTime file, as {(place, key): value digest}.

    positions limits track details to those track positions and numbers them in that order.
    """
    movie = _movie(path)
    found = {}
    top = dict(movie)
    digest = lambda value: hashlib.sha256(value).hexdigest()
    found[('movie', CREATED)] = str(_created(top[b'mvhd']))
    if b'meta' in top:
        for key, value in _recording_keys(top[b'meta']).items():
            found[('movie', key)] = digest(value)
    for kind, value in library.atoms(top.get(b'udta', b'')):
        if kind == b'meta':
            for key, entry in _recording_keys(value).items():
                found.setdefault(('movie', key), digest(entry))
        elif kind not in {b'free', b'skip'}:
            found[('movie', kind.decode('latin1'))] = digest(value)
    tracks = _tracks(movie)
    for handler, boxes in tracks:
        if handler != b'meta':
            continue
        table = dict(library.atoms(dict(library.atoms(dict(library.atoms(boxes[b'mdia']))[b'minf']))[b'stbl']))
        keys = ' '.join(sorted({match.decode() for match in
                                re.findall(rb'com\.apple\.[A-Za-z0-9._-]+', table.get(b'stsd', b''))}))
        # Presence and kind are compared. Copies are checked piece by piece elsewhere.
        found[('timed', keys)] = 'present'
    counts = {}
    for position in range(len(tracks)) if positions is None else positions:
        handler, boxes = tracks[position]
        number = counts[handler] = counts.get(handler, 0) + 1
        place = f'{handler.decode("latin1")} {number}'
        if b'meta' in boxes:
            for key, value in _keyed(boxes[b'meta']).items():
                found[(place, key)] = digest(value)
    return found


def text_tags(path):
    """Tags another kind of file reports, lower-cased: {name: {values}}."""
    result = subprocess.run((_ffprobe(), '-v', 'error', '-show_entries', 'format_tags:stream_tags', '-of', 'json',
                             str(path)), capture_output=True, text=True, check=True)
    data = json.loads(result.stdout)
    tags = {}
    for group in [data.get('format', {})] + data.get('streams', []):
        for key, value in group.get('tags', {}).items():
            tags.setdefault(key.lower(), set()).add(value)
    return tags


_probe_path = ['/opt/homebrew/bin/ffprobe']


def use_ffprobe(path):
    _probe_path[0] = path


def _ffprobe():
    return _probe_path[0]


def _tag_losses(source, output):
    original, held = text_tags(source), text_tags(output)
    everywhere = set().union(*held.values()) if held else set()
    return sorted(key for key, values in original.items()
                  if key not in PACKAGING_TAGS and not values <= held.get(key, set()) and not values <= everywhere)


def lost(source, output, positions=None):
    """Names of source details the output does not hold. positions: source track positions that were kept."""
    if not applies(source):
        # Other files record details as text tags, such as a recorder's name and date.
        return _tag_losses(source, output)
    wanted = inventory(source, positions)
    if Path(output).suffix.lower() in EXACT_OUTPUTS:
        held = inventory(output)
        names = {_timed_name(key) if place == 'timed' else _name(key)
                 for (place, key), value in wanted.items() if held.get((place, key)) != value}
    else:
        original, held = text_tags(source), text_tags(output)
        names = set()
        for place, key in wanted:
            if place == 'timed':
                names.add(_timed_name(key))
                continue
            if key == CREATED:
                expected = original.get('creation_time')
                if expected and not expected & held.get('creation_time', set()):
                    names.add(CREATED)
                continue
            expected = original.get(key.lower())
            if place != 'movie' or not expected or not expected & held.get(key.lower(), set()):
                names.add(_name(key))
    return sorted(names)


def _trial_losses(source, extension):
    """Copy the first second into the wanted format and see which tags are missing."""
    with tempfile.TemporaryDirectory(prefix='meedya-tags-') as folder:
        trial = Path(folder) / f'trial{extension}'
        maps = ('-map', '0:a') if extension in {'.m4a', '.mp3', '.ogg', '.flac'} else ('-map', '0:v?', '-map', '0:a?')
        result = subprocess.run((_ffprobe().replace('ffprobe', 'ffmpeg'), '-v', 'error', '-nostdin', '-i',
                                 str(source), *maps, '-t', '1', '-c', 'copy', '-map_metadata', '0', str(trial)),
                                capture_output=True)
        return [] if result.returncode else _tag_losses(source, trial)


def expected_loss(source, extension, audio_only=False):
    """What an output of this type is expected to lose, so that it can be asked about beforehand."""
    if not applies(source):
        return _trial_losses(source, extension)
    exact = extension in EXACT_OUTPUTS
    if exact and not audio_only:
        return []
    original = {} if exact else text_tags(source)
    names = set()
    for place, key in inventory(source):
        if place == 'timed':
            # An audio copy carries the Audio Mix data with its spatial track, and no other timed data.
            if not exact or audio_only and 'cinematic-audio' not in key:
                names.add(_timed_name(key))
            continue
        if key == CREATED:
            continue
        # Details on the picture track go when the picture goes. Other file types keep only whole-file text tags.
        if audio_only and place.startswith('vide') or not exact and (place != 'movie' or key.lower() not in original):
            names.add(_name(key))
    return sorted(names)


def _set_times(header, original):
    """Copy creation and modification times between two headers of the same kind."""
    created, modified = struct.unpack_from('>QQ' if original[0] else '>II', original, 4)
    if header[0]:
        return header[:4] + struct.pack('>QQ', created, modified) + header[20:]
    if max(created, modified) > 0xFFFFFFFF:
        return header
    return header[:4] + struct.pack('>II', created, modified) + header[12:]


def _shift_offsets(boxes, after, delta):
    """Move chunk offsets that point past a movie box whose size changed."""
    result = b''
    for key, value in library.atoms(boxes):
        if key in {b'trak', b'mdia', b'minf', b'stbl'}:
            value = _shift_offsets(value, after, delta)
        elif key in {b'stco', b'co64'}:
            form = '>I' if key == b'stco' else '>Q'
            count = struct.unpack_from('>I', value, 4)[0]
            size = struct.calcsize(form)
            entries = [struct.unpack_from(form, value, 8 + number * size)[0] for number in range(count)]
            value = value[:8] + b''.join(struct.pack(form, entry + delta if entry >= after else entry)
                                         for entry in entries)
        result += library.box(key, value)
    return result


def restore(source, output, positions=None):
    """Put missing detail boxes and the original times into a MOV, MP4 or M4A output.

    positions[n] is the source track that output track n came from. Boxes the output already has are
    left as they are, so deliberate edits are not overwritten.
    """
    output = Path(output)
    if not applies(source) or output.suffix.lower() not in EXACT_OUTPUTS:
        return
    if _movie(source) == _movie(output):
        return
    original = _movie(source)
    original_top, original_tracks = dict(original), _tracks(original)
    with output.open('rb') as file:
        end = output.stat().st_size
        cursor, found = 0, None
        while cursor < end:
            file.seek(cursor)
            size, name = struct.unpack('>I4s', file.read(8))
            header = 8
            if size == 1:
                size, = struct.unpack('>Q', file.read(8))
                header = 16
            if size == 0:
                size = end - cursor
            if name == b'moov':
                found = cursor, size, header
            cursor += size
        if not found:
            raise RuntimeError('The output has no movie index.')
        start, length, header = found
        file.seek(start + header)
        movie = list(library.atoms(file.read(length - header)))
    if positions is None:
        # Match tracks of the same kind in order.
        waiting = {}
        for number, (handler, _) in enumerate(original_tracks):
            waiting.setdefault(handler, []).append(number)
        positions = [waiting[handler].pop(0) if waiting.get(handler) else None for handler, _ in _tracks(movie)]
    rebuilt, track = [], 0
    for key, value in movie:
        if key == b'mvhd':
            value = _set_times(value, original_top[b'mvhd'])
        elif key == b'trak':
            origin = positions[track] if track < len(positions) else None
            track += 1
            if origin is not None:
                wanted = original_tracks[origin][1]
                children = []
                for kind, child in library.atoms(value):
                    if kind == b'tkhd':
                        child = _set_times(child, wanted[b'tkhd'])
                    elif kind == b'mdia':
                        theirs = dict(library.atoms(wanted[b'mdia']))
                        child = b''.join(library.box(k, _set_times(v, theirs[b'mdhd']) if k == b'mdhd' else v)
                                         for k, v in library.atoms(child))
                    children.append((kind, child))
                present = {kind for kind, _ in children}
                children += [(kind, wanted[kind]) for kind in (b'meta', b'udta')
                             if kind in wanted and kind not in present]
                value = b''.join(library.box(kind, child) for kind, child in children)
        rebuilt.append((key, value))
    present = {key for key, _ in rebuilt}
    # Keyed details may sit on the movie itself or inside its user data. Put missing ones on the movie.
    theirs_meta = original_top.get(b'meta') or dict(library.atoms(original_top.get(b'udta', b''))).get(b'meta')
    if theirs_meta and b'meta' not in present:
        held = set()
        for key, value in rebuilt:
            if key == b'udta':
                inner = dict(library.atoms(value)).get(b'meta')
                held |= set(_recording_keys(inner)) if inner else set()
        if set(_recording_keys(theirs_meta)) - held:
            rebuilt.append((b'meta', theirs_meta if theirs_meta[4:8] == b'hdlr' else theirs_meta[4:]))
    if b'udta' in original_top:
        theirs = list(library.atoms(original_top[b'udta']))
        mine = next((value for key, value in rebuilt if key == b'udta'), None)
        if mine is None:
            rebuilt.append((b'udta', original_top[b'udta']))
        else:
            held = {kind for kind, _ in library.atoms(mine)}
            extra = b''.join(library.box(kind, value) for kind, value in theirs if kind not in held)
            rebuilt = [(key, value + extra if key == b'udta' else value) for key, value in rebuilt]
    body = b''.join(library.box(key, value) for key, value in rebuilt)
    delta = len(body) + 8 - length
    if delta and start + length < output.stat().st_size:
        body = _shift_offsets(body, start + length, delta)
    changed = library.box(b'moov', body)
    with output.open('r+b') as file:
        file.seek(start + length)
        # Media data after the index is moved in place, from a copy, so large files stay in step.
        tail = output.with_name(output.name + '.tail')
        with tail.open('wb') as spare:
            while block := file.read(8 << 20):
                spare.write(block)
        file.seek(start)
        file.write(changed)
        with tail.open('rb') as spare:
            while block := spare.read(8 << 20):
                file.write(block)
        file.truncate()
        tail.unlink()
