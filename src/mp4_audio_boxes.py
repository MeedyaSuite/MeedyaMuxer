# Read the sound-description boxes of an MP4 or MOV that FFmpeg regenerates or drops (#323, D-155).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Two boxes inside the sound description of an MP4 or MOV track matter to Apple devices and are not carried by a copy:

- `dec3` ends, for Dolby Atmos in E-AC-3 (JOC), in two extra bytes: a flag and a complexity index. Devices use them to
  call the track Dolby Atmos. FFmpeg writes `dec3` again from the stream it copies and does not keep the source's
  extra bytes (measured on a generated file whose `dec3` was extended by hand).
- `SA3D` marks the sound as ambisonic (its order, channel order and normalisation). FFmpeg does not read it as an
  ambisonic layout and a copy to MP4 or MOV does not write it (measured on a generated file with a hand-made `SA3D`).

This module only reads boxes; it writes nothing. A track it cannot read is reported as None, never as "has neither".
"""
import struct

CONTAINERS = (b'moov', b'trak', b'mdia', b'minf', b'stbl')
PLAIN_ENTRY = 28   # the fixed fields of a version 0 sound sample entry, after its 8-byte box header


def body(data, at):
    """Where a box's contents begin: 8 bytes after its start, or 16 when its size is written in 64 bits."""
    return at + (16 if struct.unpack('>I', data[at:at + 4])[0] == 1 else 8)


def boxes(data, start, end):
    at = start
    while at + 8 <= end:
        size, kind = struct.unpack('>I4s', data[at:at + 8])
        if size == 1 and at + 16 <= end:
            size = struct.unpack('>Q', data[at + 8:at + 16])[0]
        if size < 8 or at + size > end:
            return
        yield at, size, kind
        at += size


def find(data, path, start=0, end=None):
    """Every box at the end of the given path of box types, as (start, size) pairs."""
    end = len(data) if end is None else end
    found = []
    for at, size, kind in boxes(data, start, end):
        if kind == path[0]:
            found += [(at, size)] if len(path) == 1 else find(data, path[1:], body(data, at), at + size)
    return found


def dec3_details(payload):
    """(joc flag, complexity index) from the payload of a dec3 box, or None when the box cannot be read."""
    try:
        count = (payload[1] & 7) + 1
        at = 2
        for _ in range(count):
            dependent = (payload[at + 2] >> 1) & 15
            at += 4 if dependent else 3
            # With dependent substreams a 9-bit channel map follows; without, one reserved bit. Both end on a byte.
        rest = payload[at:]
    except IndexError:
        return None
    if len(rest) >= 2:
        return bool(rest[0] & 1), rest[1]
    return False, None


MOST_MOOV = 256 * 1024 * 1024   # a movie index larger than this is not read (it would need that much memory)


def read_moov(path):
    """The bytes of the top-level `moov` box only, found by walking the top-level boxes by their sizes, so a file of
    any size is never read whole. None when there is no readable `moov` or it is larger than MOST_MOOV."""
    try:
        with open(path, 'rb') as handle:
            handle.seek(0, 2)
            length = handle.tell()
            at = 0
            while at + 8 <= length:
                handle.seek(at)
                head = handle.read(16)
                size, kind = struct.unpack('>I4s', head[:8])
                if size == 1 and len(head) == 16:
                    size = struct.unpack('>Q', head[8:16])[0]
                elif size == 0:
                    size = length - at
                if size < 8 or at + size > length:
                    return None
                if kind == b'moov':
                    if size > MOST_MOOV:
                        return None
                    handle.seek(at)
                    return handle.read(size)
                at += size
    except (OSError, struct.error):
        return None
    return None


def audio_entries(path):
    """One dict for each sound track, in file order: {'codec': four letters, 'dec3': (joc, complexity) or None, 'sa3d':
    the payload bytes or None}. Returns None when the file cannot be read as MP4 or MOV."""
    data = read_moov(path)
    if data is None:
        return None
    found = []
    for track in find(data, [b'moov', b'trak']):
        handler = find(data, [b'mdia', b'hdlr'], body(data, track[0]), track[0] + track[1])
        if not handler or data[handler[0][0] + 16:handler[0][0] + 20] != b'soun':
            continue
        stsd = find(data, [b'mdia', b'minf', b'stbl', b'stsd'], body(data, track[0]), track[0] + track[1])
        entry = {'codec': None, 'dec3': None, 'sa3d': None, 'readable': False}
        if stsd:
            first = stsd[0][0] + 16
            if first + 8 <= len(data):
                size, kind = struct.unpack('>I4s', data[first:first + 8])
                version = struct.unpack('>H', data[first + 16:first + 18])[0] if first + 18 <= len(data) else 99
                skip = {0: PLAIN_ENTRY, 1: PLAIN_ENTRY + 16}.get(version)
                entry['codec'] = kind.decode('latin-1')
                if skip is not None:
                    entry['readable'] = True
                    # A MOV keeps the codec's own boxes inside a 'wave' box.
                    places = [(first + 8 + skip, first + size)]
                    while places:
                        low, high = places.pop()
                        for at, length, name in boxes(data, low, high):
                            if name == b'wave':
                                places.append((body(data, at), at + length))
                            elif name == b'dec3':
                                entry['dec3'] = dec3_details(data[body(data, at):at + length])
                            elif name == b'SA3D':
                                entry['sa3d'] = bytes(data[body(data, at):at + length])
        found.append(entry)
    return found


def problems(before, after):
    """Plain sentences for a sound description the copy changed in a way a device notices. Both are audio_entries()
    results for the same tracks in the same order."""
    if before is None or after is None or len(before) != len(after):
        return []
    lines = []
    for number, (old, new) in enumerate(zip(before, after), 1):
        if old['sa3d'] is not None and new['sa3d'] != old['sa3d']:
            lines.append(f'Sound track {number} is marked as ambisonic sound (an SA3D box), and the new file would not '
                         'carry that marking')
        if old['dec3'] and old['dec3'][0] and new['dec3'] != old['dec3']:
            lines.append(f'Sound track {number} is labelled Dolby Atmos in its MP4 or MOV description (the dec3 box), '
                         'and the new file would not carry that label')
    return lines
