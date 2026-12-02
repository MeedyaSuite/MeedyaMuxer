# Compare and restore native stereo and track relationship signals during remuxing.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Reference: https://developer.apple.com/documentation/quicktime-file-format/track_atom

"""Container and codec checks for copied stereoscopic video."""
import hashlib
import io
from pathlib import Path
import struct

from library_metadata import atoms, box, encode_boxes, mp4_movie_index, mp4_track_header


PACKED_MP4_MODES = {'top_bottom': 1, 'left_right': 2}
STEREO_BOXES = {b'st3d', b'vexu', b'sv3d', b'mvcC', b'mvcD', b'lhvC', b'hvcE'}
VIDEO_REFERENCES = {b'vdep', b'dpnd', b'scal', b'sbas'}


# Normalize native stereo arrangement metadata from a probed stream.
def stereo_mode(stream):
    return next((value for key, value in stream.get('tags', {}).items()
                 if key.casefold() == 'stereo_mode'), None)


# Recognize video whose decoder configuration contains multiple views.
def is_multiview(stream):
    views = str(stream.get('view_ids_available', '')).split(',')
    return (len(views) > 1 or stream.get('codec_tag_string') in {'mvc1', 'mvc2', 'dva1', 'dvh1'}
            or 'multiview' in (stream.get('profile') or '').casefold()
            or stream.get('disposition', {}).get('multilayer', 0))


# Collect stereoscopic side data that needs to survive the remux.
def stereo_data(stream):
    return next((item for item in stream.get('side_data_list', [])
                 if item.get('side_data_type') == 'Stereo 3D'), None)


# Read native QuickTime video boxes and relationships before copying a track.
def mp4_video_signals(path):
    with Path(path).open('rb') as file:
        _, _, movie = mp4_movie_index(file)
    signals = {}
    for key, value in movie:
        if key != b'trak':
            continue
        children = list(atoms(value))
        track_id, _ = mp4_track_header(children)
        track = dict(children)
        media = dict(atoms(track[b'mdia'])) if b'mdia' in track else {}
        if media.get(b'hdlr', b'')[8:12] != b'vide':
            continue
        table = dict(atoms(dict(atoms(media[b'minf']))[b'stbl']))
        entries = list(atoms(table[b'stsd'][8:]))
        boxes = [tuple((box, data) for box, data in atoms(entry[78:]) if box in STEREO_BOXES)
                 for _, entry in entries if len(entry) >= 78]
        references = tuple((box, data) for box, data in atoms(track.get(b'tref', b''))
                           if box in VIDEO_REFERENCES)
        signals[track_id] = boxes, references
    return signals


# Walk bounded EBML elements to inspect Matroska track metadata.
def ebml_children(file, end):
    # Read an EBML variable-width integer and return the decoded value with its length.
    def vint(first, identifier):
        if len(first) != 1 or first[0] == 0:
            raise ValueError('Invalid Matroska element header.')
        width = 9 - first[0].bit_length()
        tail = file.read(width - 1)
        if len(tail) != width - 1:
            raise ValueError('Truncated Matroska element header.')
        value = int.from_bytes(first + tail, 'big')
        return value if identifier else value ^ (1 << (7 * width)), width
    while file.tell() < end:
        item, _ = vint(file.read(1), True)
        size, width = vint(file.read(1), False)
        start = file.tell()
        finish = end if size == (1 << (7 * width)) - 1 else start + size
        if finish > end:
            raise ValueError('A Matroska element extends past its parent.')
        yield item, start, finish
        file.seek(finish)


def mkv_segment_title(path):
    """The title in the Matroska segment information, or None when there is none.

    FFprobe reports a TITLE tag in its place when a file has both.
    """
    path = Path(path)
    with path.open('rb') as file:
        for kind, start, end in ebml_children(file, path.stat().st_size):
            if kind != 0x18538067:
                continue
            file.seek(start)
            for kind, start, end in ebml_children(file, end):
                if kind != 0x1549a966:
                    continue
                file.seek(start)
                for kind, start, end in ebml_children(file, end):
                    if kind == 0x7ba9:
                        return file.read(end - start).rstrip(b'\0').decode('utf-8', 'replace')
                return None
    return None


def mkv_attachments(path):
    """(identifier, file name, content digest) for every Matroska attachment."""
    path = Path(path)
    found = []
    with path.open('rb') as file:
        for kind, start, end in ebml_children(file, path.stat().st_size):
            if kind != 0x18538067:
                continue
            file.seek(start)
            for kind, start, end in ebml_children(file, end):
                if kind != 0x1941a469:
                    continue
                file.seek(start)
                for kind, start, end in ebml_children(file, end):
                    if kind != 0x61a7:
                        continue
                    file.seek(start)
                    identity, name, content = None, b'', None
                    for kind, start, end in ebml_children(file, end):
                        if kind == 0x46ae:
                            identity = int.from_bytes(file.read(end - start), 'big')
                        elif kind == 0x466e:
                            name = file.read(end - start).rstrip(b'\0')
                        elif kind == 0x465c:
                            digest = hashlib.sha256()
                            left = end - start
                            while left and (block := file.read(min(left, 1 << 20))):
                                digest.update(block)
                                left -= len(block)
                            content = digest.hexdigest()
                    found.append((identity, name, content))
    return found


def mkv_video_signals(path):
    """Read per-track Matroska stereo mode, projection and track relationships."""
    path = Path(path)
    with path.open('rb') as file:
        for kind, start, end in ebml_children(file, path.stat().st_size):
            if kind != 0x18538067:
                continue
            file.seek(start)
            for kind, start, end in ebml_children(file, end):
                if kind != 0x1654ae6b:
                    continue
                result = []
                file.seek(start)
                for kind, start, end in ebml_children(file, end):
                    if kind != 0xae:
                        continue
                    values, video = {}, {}
                    file.seek(start)
                    for kind, start, end in ebml_children(file, end):
                        if kind in (0x83, 0x6624):
                            values[kind] = file.read(end - start)
                        elif kind == 0xe0:
                            file.seek(start)
                            for kind, start, end in ebml_children(file, end):
                                if kind in (0x53b8, 0x53b9, 0x7670):
                                    payload = file.read(end - start)
                                    video[kind] = int.from_bytes(payload, 'big') if kind != 0x7670 else payload
                    if int.from_bytes(values.get(0x83, b''), 'big') == 1:
                        if video.get(0x53b8) == 0:
                            del video[0x53b8]
                        result.append((video, tuple((key, values[key]) for key in (0x6624,) if key in values)))
                return result
    return []


def comparable_signals(signal):
    """One track's Matroska video signals with the projection read as values.

    The same projection can be written with its parts in another order, with numbers of another width, or with
    parts that only state the usual value (a flat picture, not turned).
    """
    video, relationships = signal
    projection = video.get(0x7670)
    if projection is None:
        return video, relationships
    values = []
    for identity, _, value in _projection_parts(projection):
        if identity == 0x7672:
            values.append((identity, value))
        elif identity == 0x7671:
            if any(value):
                values.append((identity, int.from_bytes(value, 'big')))
        elif len(value) in (4, 8):
            if number := struct.unpack('>f' if len(value) == 4 else '>d', value)[0]:
                values.append((identity, number))
        else:
            values.append((identity, value))
    result = {key: value for key, value in video.items() if key != 0x7670}
    if values:
        result[0x7670] = tuple(sorted(values))
    return result, relationships


def _projection_parts(projection):
    with io.BytesIO(projection) as data:
        for identity, start, end in ebml_children(data, len(projection)):
            data.seek(start)
            yield identity, start, data.read(end - start)


def only_orientation(projection):
    """Whether a Matroska projection element says no more than how to turn or mirror a flat picture."""
    position, values = 0, {}
    while position < len(projection):
        # Each part is a two-byte identity, a one-byte size and the value.
        if position + 3 > len(projection) or not projection[position + 2] & 0x80:
            return False
        kind = int.from_bytes(projection[position:position + 2], 'big')
        size = projection[position + 2] & 0x7f
        value = projection[position + 3:position + 3 + size]
        if len(value) != size:
            return False
        values[kind] = value
        position += 3 + size

    def angle(kind):
        value = values.get(kind, b'')
        return struct.unpack('>f' if len(value) == 4 else '>d', value)[0] if len(value) in (4, 8) else 0.0

    return (set(values) <= {0x7671, 0x7673, 0x7674, 0x7675} and not any(values.get(0x7671, b''))
            and angle(0x7674) == 0 and abs(angle(0x7673)) in (0.0, 180.0))


def hevc_configuration_without_completeness(data):
    """HEVC setup data with each parameter-set list's "complete" mark cleared, or None when it cannot be read.

    MP4 and MKV set that mark differently for the same parameter sets, so it is cleared before comparing.
    This is the one place that does it (P19, #72).
    """
    if len(data) < 23 or data[0] != 1:
        return None
    result = bytearray(data)
    offset = 23
    for _ in range(data[22]):
        if offset + 3 > len(data):
            return None
        result[offset] &= 0x7f
        count = int.from_bytes(data[offset + 1:offset + 3], 'big')
        offset += 3
        for _ in range(count):
            if offset + 2 > len(data):
                return None
            size = int.from_bytes(data[offset:offset + 2], 'big')
            offset += 2 + size
    # Bytes after the last list are kept as they are, so two copies of the same setup data still compare equal (#195).
    return bytes(result) if offset <= len(data) else None


def normalized_hevc_configuration(data):
    """Account for FFmpeg rewriting the hvcC array-completeness flags; unreadable data is returned as it is."""
    cleared = hevc_configuration_without_completeness(data)
    return data if cleared is None else cleared


# Identify the basic stereo arrangement that can be represented in an MP4 output.
def plain_mp4_stereo_mode(signal):
    entries, references = signal
    if references or not entries:
        return None
    bare_eyes = b'\x00\x00\x00\x15eyes\x00\x00\x00\rstri\x00\x00\x00\x00\x03'
    modes = []
    for entry in entries:
        layout = [data for key, data in entry if key == b'st3d']
        if len(layout) != 1 or any(key != b'st3d' and (key, data) != (b'vexu', bare_eyes)
                                   for key, data in entry):
            return None
        modes.append(next((name for name, mode in PACKED_MP4_MODES.items()
                           if layout[0] == bytes([0, 0, 0, 0, mode])), None))
    return modes[0] if len(set(modes)) == 1 else None


# Translate retained video references to their new IDs after a mux.
def mapped_references(references, ids):
    mapped = []
    for kind, data in references:
        if len(data) % 4:
            raise ValueError('Invalid MP4 video track references.')
        targets = [int.from_bytes(data[i:i + 4], 'big') for i in range(0, len(data), 4)]
        if any(target not in ids for target in targets):
            raise ValueError('A stereoscopic MP4 video reference has no matching output track.')
        mapped.append((kind, b''.join(ids[target].to_bytes(4, 'big') for target in targets)))
    return tuple(mapped)


def restore_mp4_video_signals(path, signals, ids):
    """Restore native descriptors in a staged tail index, retaining media offsets."""
    # Walk the native box hierarchy while checking for the requested video signals.
    def visit(payload, children, change):
        result = []
        for kind, data in atoms(payload):
            if kind == children[0]:
                data = visit(data, children[1:], change) if len(children) > 1 else change(data)
            result.append((kind, data))
        return encode_boxes(result)

    with Path(path).open('r+b') as file:
        offset, at_end, movie = mp4_movie_index(file)
        if not at_end:
            raise ValueError('Stereoscopic MP4 metadata needs a staged tail index.')
        lookup = {ids[source_id]: (entries, mapped_references(refs, ids))
                  for source_id, (entries, refs) in signals.items() if any(entries) or refs}
        for i, (kind, payload) in enumerate(movie):
            if kind != b'trak':
                continue
            track = list(atoms(payload))
            track_id, _ = mp4_track_header(track)
            if track_id not in lookup:
                continue
            entries, references = lookup.pop(track_id)

            # Restore stereo boxes inside each verified sample description.
            def descriptions(data):
                current = list(atoms(data[8:]))
                if len(current) != len(entries):
                    raise ValueError('Stereoscopic video sample description count changed.')
                updated = []
                for (entry_type, entry), tags in zip(current, entries):
                    if len(entry) < 78:
                        raise ValueError('Invalid stereoscopic video sample entry.')
                    existing = [(key, value) for key, value in atoms(entry[78:]) if key not in STEREO_BOXES]
                    updated.append((entry_type, entry[:78] + encode_boxes(existing + list(tags))))
                return data[:8] + encode_boxes(updated)

            updated = list(atoms(visit(payload, (b'mdia', b'minf', b'stbl', b'stsd'), descriptions)))
            if references:
                refs = [(key, data) for box_type, value in updated if box_type == b'tref'
                        for key, data in atoms(value) if key not in VIDEO_REFERENCES]
                updated = [(key, data) for key, data in updated if key != b'tref']
                updated.append((b'tref', encode_boxes(refs + list(references))))
            movie[i] = kind, encode_boxes(updated)
        if lookup:
            raise ValueError('Could not match all stereoscopic MP4 tracks.')
        file.seek(offset)
        file.write(box(b'moov', encode_boxes(movie)))
        file.truncate()
