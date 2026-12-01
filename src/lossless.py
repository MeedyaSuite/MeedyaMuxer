# Re-compress the few pictures before a keyframe without any loss, and prove it.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Step 4 of docs/plans/exact-starts.md (#65, D-040, D-047), parts 4.3.1 and 4.3.2.

An MKV cannot hide pictures, so a section that starts between keyframes has the pictures from the chosen
one up to the next keyframe encoded again by x265 in its lossless mode. Every decoded picture must be
identical to the source's. Until per-picture data can be copied across (step 7), a run whose pictures
carry any is refused, and so is one whose keyframe sets something, such as HDR details, that the new
pictures would not repeat.
"""
from fractions import Fraction
import re
import subprocess

# Messages that describe only the old compressed data, so they are not carried over.
SKIPPED_SEI = {0, 1, 6, 129, 130, 132, 133}
SEI_UNITS = {39, 40}
DOLBY_UNITS = {62, 63}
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
        'sample_aspect_ratio', 'chroma_location')


def _run(command):
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(result.stderr.strip()[-600:] or f'{command[0]} failed.')
    return result.stdout


def _picture_filter(times, key_time, frame):
    """Keep the pictures shown from the first chosen time up to, but not including, the keyframe."""
    margin = frame / 4
    return f"select='gte(t\\,{float(times[0] - margin):.9f})*lt(t\\,{float(key_time - margin):.9f})'"


def _decode(ffmpeg, source, index, seek, filters):
    jump = [] if seek is None else ['-ss', f'{float(seek):.9f}']
    return [ffmpeg, '-nostdin', '-v', 'error', '-noautorotate', '-copyts', *jump, '-i', str(source), '-map',
            f'0:{index}', '-vf', filters, '-fps_mode', 'passthrough']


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


def sei_types(unit):
    """The kinds of message in one SEI unit."""
    body = unit[2:].replace(b'\x00\x00\x03', b'\x00\x00')
    kinds, position = [], 0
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
        kinds.append(values[0])
        position += values[1]
    return kinds


def _message(kind):
    return f'{SEI_NAMES.get(kind, "a video message")} (message type {kind})'


def carried_data(units):
    """Names of per-picture data in one packet that a re-compressed picture would lose."""
    found = set()
    for unit in units:
        kind = (unit[0] >> 1) & 0x3f
        # A second layer, such as the other eye of spatial video, is not encoded again.
        if (unit[0] & 1) << 5 | unit[1] >> 3:
            found.add('a second video layer')
        elif kind in DOLBY_UNITS:
            found.add('Dolby Vision data')
        elif kind in SEI_UNITS:
            found.update(_message(message) for message in sei_types(unit) if message not in SKIPPED_SEI)
        elif kind in OTHER_UNITS:
            found.add(f'data of an unknown kind (unit type {kind})')
    return found


def lasting_data(units):
    """Names of what one keyframe sets for the pictures after it, which new pictures would not repeat."""
    return {_message(message) for unit in units if (unit[0] >> 1) & 0x3f in SEI_UNITS
            for message in sei_types(unit) if message in LASTING_SEI}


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


def run_metadata(ffprobe, source, index, times, key_time, seek, frame):
    """Per-picture data held by the source packets of the run."""
    window = f'{float(max(seek, 0)):.6f}%{float(key_time + 8 * frame):.6f}'
    found, seen = set(), 0
    for time, data, side in _packets(ffprobe, source, index, window):
        if not any(abs(time - wanted) <= frame / 4 for wanted in times):
            continue
        found |= carried_data(nal_units(data)) | {f'{kind} held by the container' for kind in side - PLAIN_SIDE_DATA}
        seen += 1
    if seen != len(times):
        raise ValueError('The source packets for the planned pictures could not all be read.')
    return found


def keyframe_metadata(ffprobe, source, index, key_time, frame):
    """What the keyframe before the run sets for the pictures after it."""
    end = f'%{float(key_time + 8 * frame):.6f}'
    # Some containers, such as transport streams, cannot be entered accurately, so then read from the start.
    for window in (f'{float(max(key_time - frame, 0)):.6f}{end}', end):
        for time, data, _ in _packets(ffprobe, source, index, window):
            if abs(time - key_time) <= frame / 4:
                return lasting_data(nal_units(data))
    raise ValueError('The keyframe before the planned pictures could not be read.')


def uncopied_data(ffprobe, source, index, times, key_time, first_key, frame):
    """Everything that re-compressing these pictures would lose. first_key is the keyframe before them."""
    return (run_metadata(ffprobe, source, index, times, key_time, times[0] - frame * 4, frame)
            | keyframe_metadata(ffprobe, source, index, first_key, frame))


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
    if carried := uncopied_data(ffprobe, source, index, times, key_time, first_key, frame):
        raise ValueError('The pictures to re-compress carry data that cannot yet be copied: '
                         + ', '.join(sorted(carried)) + '.')
    pixels = video['pix_fmt']
    try:
        wanted = reference_hashes(ffmpeg, source, index, pixels, times, key_time, seek, frame)
    except ValueError:
        # Some containers, such as transport streams, cannot be entered accurately, so read from the start.
        seek = None
        wanted = reference_hashes(ffmpeg, source, index, pixels, times, key_time, seek, frame)
    quality = folder / 'run.qp'
    quality.write_text(''.join(f'{number} {"P" if number else "I"}\n' for number in range(len(times))))
    run = folder / 'run.hevc'
    options = ('lossless=1:keyint=100000:min-keyint=100000:scenecut=0:open-gop=0:bframes=0:wpp=0:slices=1:'
               f'info=0:repeat-headers=1:log-level=error:qpfile={quality}')
    # The option list is split on colons, so a folder name with one would cut the picture-type file's path short.
    # x265 then ignores a file it cannot read without an error, and the hash check would still catch any damage,
    # but refusing here gives the plain reason.
    if ':' in str(quality):
        raise ValueError('The output folder name contains a colon, which the encoder cannot accept.')
    _run(_decode(ffmpeg, source, index, seek, _picture_filter(times, key_time, frame))
         + ['-frames:v', str(len(times)), '-c:v', 'libx265', '-preset', 'veryfast', '-pix_fmt', pixels,
            '-x265-params', options, '-f', 'hevc', str(run)])
    written = next(stream for stream in probe(run)['streams'] if stream['codec_type'] == 'video')
    for field in SAME:
        old, new = video.get(field), written.get(field)
        if field == 'sample_aspect_ratio':
            old, new = (None if value in ('0:1', '1:1') else value for value in (old, new))
        if old not in (None, 'unknown') and old != new:
            raise ValueError(f'The re-compressed pictures differ in {field.replace("_", " ")}.')
    listing = _run([ffmpeg, '-nostdin', '-v', 'error', '-noautorotate', '-i', str(run), '-pix_fmt', pixels, '-f',
                    'framemd5', '-'])
    if [digest for _, digest in picture_hashes(listing)] != wanted:
        raise ValueError('The re-compressed pictures are not identical to the source.')
    with run.open('ab') as file:
        file.write(END_OF_SEQUENCE)
    return run
