# Re-compress the few pictures before a keyframe without any loss, and prove it.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Step 4 of docs/plans/exact-starts.md (#65, D-040, D-047), parts 4.3.1 and 4.3.2.

An MKV cannot hide pictures, so a section that starts between keyframes has the pictures from the chosen
one up to the next keyframe encoded again by x265 in its lossless mode. Every decoded picture must be
identical to the source's. The per-picture data of the source (HDR10+, captions, time codes and other messages)
is then copied unchanged onto the new pictures, and the keyframe's lasting messages (HDR details, 3D, orientation)
onto the first of them (part 4.3.3, package P12). Data that cannot be copied, such as a second video layer, still
makes the run refuse. Dolby Vision per-picture units (type 62) are copied (#74); a second layer (type 63) refuses.
"""
from fractions import Fraction
from hashlib import sha256
from functools import lru_cache
from pathlib import Path
import re
import subprocess

# Messages that describe only the old compressed data, so they are not carried over.
SKIPPED_SEI = {0, 1, 6, 128, 129, 130, 131, 132, 133, 134, 139, 145, 146}
# Messages about one picture only, which are copied with it wherever they are: filler, user data (HDR10+ and captions
# among it), recorder notes and time codes. Any other kind on the keyframe before a run is not carried, and a kind
# not on this list, LASTING_SEI or SKIPPED_SEI makes the run refuse rather than lose it (#171).
PICTURE_SEI = {2, 3, 4, 5, 136}
SEI_UNITS = {39, 40}
DOLBY_UNITS = {62, 63}
# Dolby Vision per-picture data (unit 62) is copied; its enhancement layer (unit 63) is not, and refuses (#74).
DOLBY_COPY = True
# Unit types 41 to 63 have no fixed meaning, so what they hold cannot be rebuilt.
OTHER_UNITS = range(41, 64)
# Messages on a keyframe that hold for every picture after it, up to the next one: frame packing (3D), display
# orientation, mastering display, light levels, alternative transfer, viewing conditions and colour volume.
LASTING_SEI = {45, 47, 137, 144, 147, 148, 149}
SEI_NAMES = {4: 'HDR10+, caption or recorder data', 5: 'recorder notes', 45: '3D frame packing',
             47: 'a display orientation', 137: 'HDR mastering display details', 144: 'HDR light levels',
             147: 'an alternative transfer curve', 148: 'viewing conditions', 149: 'a colour volume'}
# The only extra data a container may attach to a packet that says nothing about its picture.
PLAIN_SIDE_DATA = {'MPEGTS Stream ID', 'Skip Samples'}
# The end of a coded sequence. A decoder then reads the next keyframe as a fresh start.
END_OF_SEQUENCE = b'\x00\x00\x01\x48\x01'
# What the new pictures must share with the source's.
SAME = ('profile', 'pix_fmt', 'width', 'height', 'color_range', 'color_space', 'color_transfer', 'color_primaries',
        'chroma_location')
# The pixel shapes that x265 writes as an entry of H.265's table when it is given one of these spellings.
X265_TABLE_NAMES = {'1:1', '12:11', '10:11', '16:11', '40:33', '24:11', '20:11', '32:11', '80:33', '18:11', '15:11',
                    '64:33', '160:99', '4:3', '3:2', '2:1'}


def _run(command, cwd=None):
    result = subprocess.run(command, capture_output=True, text=True, cwd=cwd)
    if result.returncode:
        raise RuntimeError(result.stderr.strip()[-600:] or f'{command[0]} failed.')
    return result.stdout


def _picture_filter(times, key_time, frame):
    """Keep the pictures shown from the first chosen time up to, but not including, the keyframe."""
    margin = frame / 4
    return f"select='gte(t\\,{float(times[0] - margin):.9f})*lt(t\\,{float(key_time - margin):.9f})'"


def _decode(ffmpeg, source, index, seek, filters):
    jump = [] if seek is None else ['-ss', f'{float(seek):.9f}']
    return [ffmpeg, '-nostdin', '-v', 'error', '-noautorotate', '-copyts', *jump, '-i', str(Path(source).resolve()),
            '-map', f'0:{index}', '-vf', filters, '-fps_mode', 'passthrough']


def picture_hashes(text):
    """[(time, hash)] from FFmpeg's framemd5 listing."""
    base = re.search(r'^#tb 0: (\d+)/(\d+)', text, re.M)
    if not base:
        raise ValueError('The picture listing has no time base.')
    unit = Fraction(int(base[1]), int(base[2]))
    rows = [line.split(',') for line in text.splitlines() if line and not line.startswith('#')]
    return [(int(row[2]) * unit, row[-1].strip()) for row in rows]


def reference_hashes(ffmpeg, source, index, pixels, times, key_time, seek, frame):
    """The source's own pictures for the run, which must be exactly those planned."""
    listing = _run(_decode(ffmpeg, source, index, seek, _picture_filter(times, key_time, frame))
                   + ['-frames:v', str(len(times)), '-pix_fmt', pixels, '-enc_time_base:v', 'demux', '-f',
                      'framemd5', '-'])
    found = picture_hashes(listing)
    if len(found) != len(times) or any(abs(time - wanted) > frame / 4 for (time, _), wanted in zip(found, times)):
        raise ValueError('The source did not give the planned pictures.')
    return [digest for _, digest in found]


def _prefixed(data, length_size):
    """The units of a packet where each is preceded by its length, or None when it is not laid out so."""
    units, position = [], 0
    while position < len(data):
        size = int.from_bytes(data[position:position + length_size], 'big')
        position += length_size
        # A unit has at least a two-byte header, whose first bit is always clear.
        if size < 2 or position + size > len(data) or data[position] & 0x80:
            return None
        units.append(data[position:position + size])
        position += size
    return units


def nal_units(data, length_size=4):
    """The units of one HEVC packet, in either of the two ways containers hold them."""
    # A length from 256 to 511 looks like a start code, so lengths are tried first: they must fit exactly.
    if (units := _prefixed(data, length_size)) is not None:
        return units
    if data[:3] == b'\x00\x00\x01' or data[:4] == b'\x00\x00\x00\x01':
        return [part.rstrip(b'\x00') for part in re.split(rb'\x00\x00\x01', data)[1:]]
    raise ValueError('A video packet could not be read.')


def _unescaped(unit):
    """The body of a unit without its two header bytes and without emulation prevention bytes."""
    return unit[2:].replace(b'\x00\x00\x03', b'\x00\x00')


def _escaped(body):
    """A unit's body with emulation prevention bytes put back."""
    out, zeros = bytearray(), 0
    for byte in body:
        if zeros >= 2 and byte <= 3:
            out.append(3)
            zeros = 0
        out.append(byte)
        zeros = zeros + 1 if byte == 0 else 0
    return bytes(out)


def sei_messages(unit):
    """[(kind, payload)] of the messages in one SEI unit, payloads as they are before emulation prevention."""
    body = _unescaped(unit)
    messages, position = [], 0
    # The unit ends with a single stop bit.
    while position < len(body) - 1:
        values = []
        for _ in range(2):
            value = 0
            while position < len(body) and body[position] == 0xff:
                value += 255
                position += 1
            if position >= len(body):
                raise ValueError('A video message could not be read.')
            values.append(value + body[position])
            position += 1
        if position + values[1] > len(body) - 1:
            raise ValueError('A video message could not be read.')
        messages.append((values[0], body[position:position + values[1]]))
        position += values[1]
    if body[-1:] != b'\x80' or position != len(body) - 1:
        raise ValueError('A video message could not be read.')
    return messages


def _number(value):
    return b'\xff' * (value // 255) + bytes([value % 255])


def sei_unit(kind, messages):
    """A prefix (39) or suffix (40) unit holding these [(message kind, payload)], or None where there are none."""
    if not messages:
        return None
    body = b''.join(_number(message) + _number(len(payload)) + payload for message, payload in messages)
    return bytes([kind << 1, 1]) + _escaped(body + b'\x80')


def sei_types(unit):
    """The kinds of message in one SEI unit."""
    return [kind for kind, _ in sei_messages(unit)]


def _message(kind):
    return f'{SEI_NAMES.get(kind, "a video message")} (message type {kind})'


def _kind(unit):
    return (unit[0] >> 1) & 0x3f


def carried_data(units):
    """Names of per-picture data in one packet that a re-compressed picture would lose even after copying."""
    found = set()
    for unit in units:
        kind = _kind(unit)
        # A second layer, such as the other eye of spatial video, is not encoded again.
        if (unit[0] & 1) << 5 | unit[1] >> 3:
            found.add('a second video layer')
        elif kind in DOLBY_UNITS:
            if kind == 63 or not DOLBY_COPY:
                found.add('Dolby Vision data')
        elif kind in OTHER_UNITS:
            found.add(f'data of an unknown kind (unit type {kind})')
        elif kind in SEI_UNITS:
            sei_messages(unit)
    return found


def unknown_data(units):
    """Names of message kinds in these units that are neither copied, nor skipped on purpose, nor lasting."""
    known = PICTURE_SEI | LASTING_SEI | SKIPPED_SEI
    return {_message(kind) for unit in units if _kind(unit) in SEI_UNITS for kind, _ in sei_messages(unit)
            if kind not in known}


def lasting_data(units):
    """Names of what one keyframe sets for the pictures after it."""
    return {_message(kind) for unit in units if _kind(unit) in SEI_UNITS for kind, _ in sei_messages(unit)
            if kind in LASTING_SEI}


def _first_layer(unit):
    """The unit with the run's own temporal layer number (the second header byte is 1: layer 0, temporal layer 0),
    since the new picture is in its own first layer whatever the source's was (#171)."""
    return unit if unit[1] != 1 and unit[1] & 0xf8 else unit[:1] + b'\x01' + unit[2:]


def copied_units(units):
    """What a packet's picture carries that is copied onto its new picture, as [(place, unit)] in the source's order.

    place is 'before' (prefix messages, which go in front of the picture) or 'after' (suffix messages and Dolby
    Vision units). Messages that describe only the old compressed data are left out, and a unit is rebuilt only
    where some of its messages are.
    """
    kept = []
    for unit in units:
        kind = _kind(unit)
        if kind in SEI_UNITS:
            messages = sei_messages(unit)
            wanted = [item for item in messages if item[0] not in SKIPPED_SEI]
            if wanted:
                kept.append(('before' if kind == 39 else 'after',
                             _first_layer(unit) if len(wanted) == len(messages) else sei_unit(kind, wanted)))
        elif kind == 62:
            kept.append(('after', _first_layer(unit)))
    return kept


def signature(units):
    """What a picture carries, as comparable values: [(place, message kind, payload)] or ('rpu', hash), sorted."""
    result = []
    for place, unit in copied_units(units):
        if _kind(unit) == 62:
            result.append((place, 62, sha256(unit).hexdigest()))
        else:
            result.extend((place, kind, payload.hex()) for kind, payload in sei_messages(unit))
    return sorted(result)


def _packets(ffprobe, source, index, window):
    """[(time, units, kinds of side data)] of the source's video packets in one interval."""
    listing = _run([ffprobe, '-v', 'error', '-select_streams', str(index), '-read_intervals', window, '-show_data',
                    '-show_entries', 'packet=pts_time,data:packet_side_data=side_data_type', '-of', 'default',
                    str(source)])
    for block in listing.split('[PACKET]')[1:]:
        time = re.search(r'^pts_time=(\S+)', block, re.M)
        if not time or time[1] == 'N/A':
            continue
        rows = re.findall(r'^[0-9a-f]{8}: ((?:[0-9a-f]{2,4} )+)', block, re.M)
        yield (Fraction(time[1]), bytes.fromhex(''.join(rows).replace(' ', '')),
               set(re.findall(r'^side_data_type=(.+)$', block, re.M)))


def read_source(ffprobe, source, index, times, key_time, first_key, frame):
    """What the source's packets from the keyframe before the run to the keyframe after it carry (4.3.3 steps 1 to 4).

    Returns {'units': one list of units for each picture of the run, in time order, 'lasting': [(kind, payload)] of
    the keyframe's lasting messages that the first picture does not carry itself, 'refused': names of data that
    cannot be copied}.
    """
    end = f'%{float(key_time + 8 * frame):.6f}'
    # Some containers, such as transport streams, cannot be entered accurately, so then read from the start.
    for window in (f'{float(max(first_key - frame, 0)):.6f}{end}', end):
        packets = list(_packets(ffprobe, source, index, window))
        if any(abs(time - first_key) <= frame / 4 for time, _, _ in packets):
            break
    else:
        raise ValueError('The keyframe before the planned pictures could not be read.')
    refused, units, keyframe, others = set(), {}, None, []
    for time, data, side in packets:
        parts = nal_units(data)
        if abs(time - first_key) <= frame / 4:
            keyframe = parts
        elif any(abs(time - wanted) <= frame / 4 for wanted in times):
            units[min(times, key=lambda wanted: abs(time - wanted))] = parts
            refused |= carried_data(parts)
            refused |= {f'{kind} held by the container' for kind in side - PLAIN_SIDE_DATA}
        elif first_key < time < key_time - frame / 4:
            others.append(parts)
    if keyframe is None or len(units) != len(times):
        raise ValueError('The source packets for the planned pictures could not all be read.')
    lasting = [(kind, payload) for unit in keyframe if _kind(unit) in SEI_UNITS
               for kind, payload in sei_messages(unit) if kind in LASTING_SEI]
    refused |= unknown_data(keyframe)
    held = {(kind, payload) for unit in keyframe if _kind(unit) in SEI_UNITS
            for kind, payload in sei_messages(unit) if kind in LASTING_SEI}
    for parts in others:
        refused |= unknown_data(parts)
        if any(item not in held for unit in parts if _kind(unit) in SEI_UNITS
               for item in sei_messages(unit) if item[0] in LASTING_SEI):
            refused.add('a message about the whole sequence that changes partway')
    ordered = [units[time] for time in times]
    own = {kind for unit in ordered[0] if _kind(unit) in SEI_UNITS for kind, _ in sei_messages(unit)}
    return {'units': ordered, 'lasting': [item for item in lasting if item[0] not in own], 'refused': refused}


def uncopied_data(ffprobe, source, index, times, key_time, first_key, frame):
    """Everything that re-compressing these pictures would lose even with the copy. first_key is the keyframe
    before them."""
    return read_source(ffprobe, source, index, times, key_time, first_key, frame)['refused']


def stored_signatures(ffprobe, path, index, count):
    """The signatures of the first count video packets of a finished file, in the order they are stored."""
    return [signature(nal_units(data)) for _, data, _ in
            _packets(ffprobe, path, index, f'%+#{count}')][:count]


def _annex_b(data):
    return [unit for unit in (part.rstrip(b'\x00') for part in re.split(rb'\x00\x00\x01', data)[1:]) if unit]


def _by_picture(units):
    """The units of an Annex B file, grouped by picture."""
    pictures, seen = [], False
    for unit in units:
        kind = _kind(unit)
        opens = kind in (32, 33, 34, 35, 39) or 41 <= kind <= 44 or 48 <= kind <= 55
        if not pictures or (seen and (opens or kind < 32 and unit[2] & 0x80)):
            pictures.append([])
            seen = False
        pictures[-1].append(unit)
        seen = seen or kind < 32
    return pictures


def copy_picture_metadata(path, found):
    """Rewrite the encoder's file so that each picture carries the source's data and none of the encoder's own.

    Returns the units that were put in, for each picture in order, so that a second reading can compare.
    """
    pictures = _by_picture(_annex_b(path.read_bytes()))
    if len(pictures) != len(found['units']):
        raise ValueError('The re-compressed file does not hold the planned number of pictures.')
    put, out = [], bytearray()
    for number, (picture, units) in enumerate(zip(pictures, found['units'])):
        copied = copied_units(units)
        before = [unit for place, unit in copied if place == 'before']
        if number == 0 and found['lasting']:
            before.insert(0, sei_unit(39, found['lasting']))
        after = [unit for place, unit in copied if place == 'after']
        slices = [unit for unit in picture if _kind(unit) < 32]
        first, last = picture.index(slices[0]), len(picture) - 1 - picture[::-1].index(slices[-1])
        head = [unit for unit in picture[:first] if _kind(unit) not in SEI_UNITS]
        rest = [unit for unit in picture[last + 1:] if _kind(unit) not in SEI_UNITS and _kind(unit) != 62]
        put.append(before + after)
        for unit in head + before + picture[first:last + 1] + after + rest:
            out += b'\x00\x00\x00\x01' + unit
    path.write_bytes(bytes(out))
    return put


def verify_copy(path, put):
    """Read the file again: each picture must hold exactly the units that were put in and no other message."""
    pictures = _by_picture(_annex_b(path.read_bytes()))
    again = [[unit for unit in picture if _kind(unit) in SEI_UNITS or _kind(unit) == 62] for picture in pictures]
    if again != put:
        raise ValueError('The data copied onto the re-compressed pictures could not be read back as written.')


def expected_signatures(found):
    """What each picture of the run must carry, from the source: the signatures of 4.3.3 for each picture."""
    result = [signature(units) for units in found['units']]
    result[0] = sorted(result[0] + [('before', kind, payload.hex()) for kind, payload in found['lasting']])
    return result


def aspect_signals(ffmpeg, path, index, seek=None, frames=None):
    """The pixel shape statement of every sequence header FFmpeg reads: [(aspect_ratio_idc, sar_width, sar_height)].

    The stored setup data comes first, then any in the packets. Where a header states no aspect ratio the idc is 0,
    "unspecified", which H.265 (E.3.1) gives to an absent field. Nothing is rounded and no container value is read.
    """
    command = [ffmpeg, '-nostdin', '-v', 'debug', *(() if seek is None else ('-ss', f'{float(seek):.9f}')), '-i',
               str(Path(path).resolve()), '-map', f'0:{index}', '-c', 'copy', '-bsf:v', 'trace_headers',
               *(() if frames is None else ('-frames:v', str(frames))), '-f', 'null', '-']
    result = subprocess.run(command, capture_output=True, text=True, errors='replace')
    if result.returncode:
        raise RuntimeError(result.stderr.strip()[-600:] or f'{command[0]} failed.')
    found, header = [], None
    for line in result.stderr.splitlines():
        if '[trace_headers' not in line:
            continue
        words = line.split()
        if line.rstrip().endswith('Sequence Parameter Set'):
            header = {}
            found.append(header)
        elif line.rstrip().endswith('Parameter Set') or line.rstrip().endswith('Slice Segment Header'):
            header = None
        elif header is not None and len(words) > 4 and words[-2] == '=':
            # "<bit position> <name> <bits> = <value>"
            if words[-4] in ('aspect_ratio_idc', 'sar_width', 'sar_height'):
                header[words[-4]] = int(words[-1])
    return [tuple(item.get(name, 0) for name in ('aspect_ratio_idc', 'sar_width', 'sar_height')) for item in found]


def x265_aspect(statement):
    """What to tell x265 so that it writes exactly this statement: '' for none, else one -x265-params option.
    Raises where it cannot."""
    idc, width, height = statement
    if idc == 0:
        return ''
    if 1 <= idc <= 16:
        return f'sar={idc}'
    if idc == 255 and width > 0 and height > 0:
        # Spelled like a table entry, x265 would write the entry; with a leading zero it writes the pair.
        first = f'0{width}' if f'{width}:{height}' in X265_TABLE_NAMES else str(width)
        # The colon is escaped, because FFmpeg splits the option list on colons.
        return f'sar={first}\\:{height}'
    raise ValueError('The pixel shape statement cannot be written again by the encoder.')


def source_aspect(ffmpeg, source, index, first_key, start, frame):
    """The one statement at the source's keyframe at first_key. start is the file's own first time."""
    found = set(aspect_signals(ffmpeg, source, index, max(first_key - start + frame / 4, Fraction(0)), 1))
    if len(found) > 1:
        raise ValueError('The video states more than one pixel shape in the stretch to be re-compressed, so it cannot be written again exactly. The section starts at the keyframe instead, which keeps them as they are.')
    if not found:
        raise ValueError('The pixel shape statement at the keyframe could not be read.')
    return found.pop()


@lru_cache(maxsize=4)
def x265_pixel_formats(ffmpeg):
    """The picture formats FFmpeg's libx265 encoder takes, or an empty set where it does not say."""
    listing = _run([ffmpeg, '-hide_banner', '-h', 'encoder=libx265'])
    found = re.search(r'Supported pixel formats: (.+)', listing)
    return frozenset(found[1].split()) if found else frozenset()


def unwritable_setup(ffmpeg, source, index, first_key, start, frame, pixels):
    """Plain names of what the encoder could not reproduce of this keyframe's setup, found from headers only, by the
    same rules the encoding uses."""
    found = set()
    try:
        x265_aspect(source_aspect(ffmpeg, source, index, first_key, start, frame))
    except ValueError as error:
        if 'more than one' in str(error):
            found.add('more than one pixel shape statement')
        elif 'cannot be written' in str(error):
            found.add('a pixel shape statement the encoder cannot write')
        else:
            raise
    formats = x265_pixel_formats(ffmpeg)
    if formats and pixels not in formats:
        found.add('a pixel format the lossless encoder cannot write')
    return found


def encode_lossless_run(ffmpeg, ffprobe, probe, source, video, plan, folder, frame, first_key):
    """Write folder/run.hevc holding plan['recompress'] without loss, or raise.

    probe describes a file as FFprobe does; video is the source's video stream; plan comes from
    plan_exact_start; frame is the shortest time between two pictures there, in seconds; first_key is the time of
    the keyframe before them. The file ends with an end-of-sequence unit, ready to be followed by the source's
    own pictures from that next keyframe.
    """
    times, key_time = plan['recompress'], plan['key_pts']
    index = video['index']
    start = Fraction(probe(source)['format'].get('start_time') or 0)
    # FFmpeg counts a seek from the file's start, and pictures are chosen by their own times.
    seek = times[0] - start - frame * 4
    seek = max(seek, Fraction(0))
    found = read_source(ffprobe, source, index, times, key_time, first_key, frame)
    if found['refused']:
        raise ValueError('The pictures to re-compress carry data that cannot be copied: '
                         + ', '.join(sorted(found['refused'])) + '.')
    pixels = video['pix_fmt']
    filters = _picture_filter(times, key_time, frame)
    try:
        wanted = reference_hashes(ffmpeg, source, index, pixels, times, key_time, seek, frame)
    except ValueError:
        # Some containers, such as transport streams, cannot be entered accurately, so read from the start.
        seek = None
        wanted = reference_hashes(ffmpeg, source, index, pixels, times, key_time, seek, frame)
    # The new pictures state the pixel shape exactly as the source's keyframe states it inside the video (D-144).
    # FFmpeg is told to pass none of its own, which would be the container's value, and rounded: its setsar filter
    # keeps no term above 100 (#309).
    statement = source_aspect(ffmpeg, source, index, first_key, start, frame)
    shape_option = x265_aspect(statement)
    filters = f'{filters},setsar=0'
    quality = folder / 'run.qp'
    quality.write_text(''.join(f'{number} {"P" if number else "I"}\n' for number in range(len(times))))
    run = folder / 'run.hevc'
    # The encoder's option list is split on colons and read with quoting rules of its own, so a folder name holding a
    # colon, quote or backslash would cut the picture-type file's path short. FFmpeg is therefore started inside the
    # folder and given only the file's plain name, whatever the folder is called (R9).
    options = ('lossless=1:keyint=100000:min-keyint=100000:scenecut=0:open-gop=0:bframes=0:wpp=0:slices=1:'
               f'info=0:repeat-headers=1:log-level=error:qpfile={quality.name}'
               + (f':{shape_option}' if shape_option else ''))
    _run(_decode(ffmpeg, source, index, seek, filters)
         + ['-frames:v', str(len(times)), '-c:v', 'libx265', '-preset', 'veryfast', '-pix_fmt', pixels,
            '-x265-params', options, '-f', 'hevc', str(run.resolve())], cwd=folder)
    put = copy_picture_metadata(run, found)
    verify_copy(run, put)
    written = next(stream for stream in probe(run)['streams'] if stream['codec_type'] == 'video')
    # Compared field by field as the headers state it, never through FFprobe's rounded or container-coloured text.
    if set(aspect_signals(ffmpeg, run, 0)) != {statement}:
        raise ValueError('The re-compressed pictures differ in sample aspect ratio.')
    for field in SAME:
        old, new = video.get(field), written.get(field)
        if old not in (None, 'unknown') and old != new:
            raise ValueError(f'The re-compressed pictures differ in {field.replace("_", " ")}.')
    listing = _run([ffmpeg, '-nostdin', '-v', 'error', '-noautorotate', '-i', str(run), '-pix_fmt', pixels, '-f',
                    'framemd5', '-'])
    if [digest for _, digest in picture_hashes(listing)] != wanted:
        raise ValueError('The re-compressed pictures are not identical to the source.')
    with run.open('ab') as file:
        file.write(END_OF_SEQUENCE)
    return run
