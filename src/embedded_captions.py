# Encode and verify in-band captions in copied AVC and HEVC access units.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Write in-band CEA to copied AVC/HEVC and verify the video access units."""
from collections import defaultdict
from fractions import Fraction
import hashlib
import re
import subprocess
import tempfile

import caption_tracks


VIDEO_TYPES = {
    'h264': ('avc', {7, 8}, {6}),
    'hevc': ('hvc1', {32, 33, 34}, {39, 40}),
}
RATES = {Fraction(rate) for rate in ('24000/1001', '24', '25', '30000/1001', '30',
                                     '50', '60000/1001', '60')}
A53_CAPTION = b'\xb5\x00\x31GA94\x03'
DIRECTV_CAPTION = b'\xb5\x00\x2f\x03'


# Decode the extended numeric fields used in SEI payload headers.
def number(data, offset):
    value = 0
    while offset < len(data):
        part = data[offset]
        offset += 1
        value += part
        if part != 255:
            return value, offset
    raise ValueError('Incomplete video SEI header.')


# Split SEI payloads so embedded caption messages can be checked independently.
def split_sei(unit, header):
    rbsp = re.sub(rb'(?<=\x00\x00)\x03(?=[\x00-\x03])', b'', unit[header:])
    offset = 0
    while offset < len(rbsp) and rbsp[offset:] != b'\x80':
        kind, offset = number(rbsp, offset)
        size, offset = number(rbsp, offset)
        if offset + size > len(rbsp):
            raise ValueError('Incomplete video SEI message.')
        yield kind, rbsp[offset:offset + size]
        offset += size


# Read picture NAL units using the stream’s stored length size.
def split_access_unit(packet, codec, length_size):
    _, parameter_types, sei_types = VIDEO_TYPES[codec]
    parameter_sets, retained, caption_data = [], [], []
    offset = 0
    while offset < len(packet):
        size = int.from_bytes(packet[offset:offset + length_size], 'big')
        offset += length_size
        if size == 0 or offset + size > len(packet):
            raise ValueError('Invalid length-prefixed video access unit.')
        unit = packet[offset:offset + size]
        offset += size
        header = 1 if codec == 'h264' else 2
        kind = unit[0] & 31 if codec == 'h264' else (unit[0] >> 1) & 63
        if kind in parameter_types:
            parameter_sets.append(unit)
        elif kind in sei_types:
            for message, content in split_sei(unit, header):
                if message == 4 and content.startswith(A53_CAPTION):
                    count = content[8] & 31 if len(content) >= 11 else 0
                    if not count or len(content) < 11 + 3 * count:
                        raise ValueError('Invalid A/53 caption payload.')
                    caption_data.append(content[10:10 + 3 * count])
                elif message == 4 and content.startswith(DIRECTV_CAPTION):
                    raise ValueError('Existing DirecTV caption data prevents safe CEA insertion.')
                else:
                    retained.append((unit[:header], message, content))
        else:
            retained.append(unit)
    return parameter_sets, retained, caption_data


# Read one declared block and reject a truncated input.
def read_block(file, position, size, digest):
    file.seek(position)
    first = file.read(1)
    if not first or not first[0]:
        raise ValueError('Could not locate a Matroska video block.')
    track_width = 9 - first[0].bit_length()
    header = file.read(track_width + 2)
    if len(header) != track_width + 2 or header[-1] & 6:
        raise ValueError('Embedded CEA requires unlaced Matroska video blocks.')
    packet = file.read(size)
    if len(packet) != size or hashlib.sha256(packet).hexdigest() != digest.removeprefix('SHA256:').lower():
        raise ValueError('Could not verify the Matroska video packet payload.')
    return packet


# Recover the codec parameter sets used to verify copied video.
def configuration_parameter_sets(codec, extradata):
    # Consume only complete NAL units and reject an access unit that ends in a partial payload.
    def take_units(offset, count, selected, output):
        for _ in range(count):
            size = int.from_bytes(extradata[offset:offset + 2], 'big')
            offset += 2
            if not size or offset + size > len(extradata):
                raise ValueError('Incomplete video decoder configuration.')
            if selected:
                output.add(extradata[offset:offset + size])
            offset += size
        return offset

    result = set()
    if codec == 'h264':
        offset = take_units(6, extradata[5] & 31, True, result)
        take_units(offset + 1, extradata[offset], True, result)
    else:
        offset = 23
        for _ in range(extradata[22]):
            kind = extradata[offset] & 63
            count = int.from_bytes(extradata[offset + 1:offset + 3], 'big')
            offset = take_units(offset + 3, count, kind in VIDEO_TYPES[codec][1], result)
    return result


# Compare picture payloads independently of caption SEI changes.
def video_signature(ffprobe, path, index, codec, extradata):
    offset = 4 if codec == 'h264' else 21
    if len(extradata) <= offset + 1 or extradata[0] != 1:
        raise ValueError('Embedded CEA requires an AVC or HEVC configuration record.')
    length_size = (extradata[offset] & 3) + 1
    configured = configuration_parameter_sets(codec, extradata)
    picture = hashlib.sha256()
    caption_timing = hashlib.sha256()
    caption_packets = []
    count = 0
    command = (ffprobe, '-v', 'error', '-select_streams', str(index), '-show_packets',
               '-show_entries', 'packet=pts_time,dts_time,duration_time,pos,size,data_hash',
               '-show_data_hash', 'sha256', '-of', 'compact=p=0', str(path))
    with path.open('rb') as media, tempfile.TemporaryFile(mode='w+t') as errors:
        with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=errors, text=True) as process:
            for line in process.stdout:
                packet = dict(field.split('=', 1) for field in line.strip().split('|') if '=' in field)
                if 'data_hash' not in packet:
                    continue
                raw = read_block(media, int(packet['pos']), int(packet['size']), packet['data_hash'])
                parameters, kept, cc = split_access_unit(raw, codec, length_size)
                timing = tuple(packet.get(key) for key in ('pts_time', 'dts_time', 'duration_time'))
                # Parsers may repeat the unchanged configuration at an
                # access point. All other parameter sets and SEI stay checked.
                changed_parameters = [unit for unit in parameters if unit not in configured]
                picture.update(repr((timing, changed_parameters, kept)).encode('ascii'))
                if cc:
                    caption_timing.update(repr((timing, cc)).encode('ascii'))
                    if timing[0] in (None, 'N/A'):
                        raise ValueError('An embedded caption packet is missing its presentation time.')
                    caption_packets.append((Fraction(timing[0]), b''.join(cc)))
                count += 1
            if process.wait():
                errors.seek(0)
                raise RuntimeError(f'Could not inspect embedded video captions. {errors.read().strip()}')
    if not count:
        raise ValueError('No video packets could be checked for embedded captions.')
    # Caption encoders run in display order. Video packets with B frames are
    # read in decode order, so assemble DTVCC services by their PTS.
    ordered = sorted(caption_packets, key=lambda packet: packet[0])
    return picture.digest(), caption_timing.digest(), ordered


def caption_events(buffers):
    """Parse meaningful 608 fields and DTVCC service bytes in display order."""
    events = defaultdict(list)
    pending = bytearray()
    expected = 0
    for time, data in buffers:
        if len(data) % 3:
            raise ValueError('Incomplete CEA caption data.')
        for offset in range(0, len(data), 3):
            header, first, second = data[offset:offset + 3]
            if not header & 4:
                continue
            kind = header & 3
            if kind < 2:
                if (first, second) not in {(0x80, 0x80), (0, 0)}:
                    events[608, kind].extend(((time, first), (time, second)))
                continue
            if kind == 3:
                if pending:
                    raise ValueError('An embedded CEA-708 packet was truncated.')
                expected = 2 * ((first & 63) or 64) - 1
                pending.append(second)
            elif pending:
                pending.extend((first, second))
            else:
                raise ValueError('An embedded CEA-708 packet has no start.')
            if len(pending) == expected:
                index = 0
                while index < len(pending):
                    block = pending[index]
                    index += 1
                    service, size = block >> 5, block & 31
                    if service == 7 or index + size > len(pending):
                        raise ValueError('Unexpected CEA-708 service block.')
                    if service and size:
                        events[708, service].extend((time, value) for value in pending[index:index + size])
                    index += size
                pending.clear()
    if pending:
        raise ValueError('An embedded CEA-708 packet was truncated.')
    return events


def reference_packets(reference):
    """Pair the encoder's raw buffers with the timestamps printed by identity."""
    line_format = re.compile(r'caption_clock: last-message = chain .*?\((\d+) bytes, .*?pts: (\d+):(\d+):(\d+\.\d+),')
    with reference.open('rb') as data, reference.with_suffix('.clock').open(encoding='utf-8') as clock:
        for line in clock:
            if match := line_format.search(line):
                size, hours, minutes, seconds = match.groups()
                payload = data.read(int(size))
                if len(payload) != int(size):
                    raise ValueError('The generated caption clock does not match the caption buffers.')
                yield int(hours) * 3600 + int(minutes) * 60 + Fraction(seconds), payload
        if data.read(1):
            raise ValueError('The generated caption buffers are missing timestamps.')


# Verify inserted services and bound their timing against the encoder reference.
def verify_captions(reference, inserted, rate, expected):
    generated = caption_events(reference_packets(reference))
    actual = caption_events(inserted)
    if set(generated) != expected or set(actual) != expected:
        raise ValueError('One or more requested CEA services could not be verified.')
    # The combiner and parser can realign captions across reordered
    # pictures. Bound the insertion shift independently of text encoding.
    tolerance = min(Fraction(1, 4), 6 / rate + Fraction(1, 1000))
    maximum = 0
    for key in sorted(expected):
        old, new = generated[key], actual[key]
        if bytes(value for _, value in old) != bytes(value for _, value in new):
            raise ValueError(f'CEA-{key[0]} service data changed during insertion.')
        drift = max(abs(before - after) for (before, _), (after, _) in zip(old, new))
        maximum = max(maximum, drift)
        if drift > tolerance:
            raise ValueError(f'CEA-{key[0]} service timing changed during insertion '
                             f'(maximum {float(drift):.3f}s, limit {float(tolerance):.3f}s).')
    return maximum


# Generate in-band caption payloads for the requested format and source tracks.
def encode(launcher, video, inputs, output, reference, codec, rate, formats, extradata):
    caption_tracks.refuse_backslash(video, *inputs, output, reference)
    parser = 'h264' if codec == 'h264' else 'h265'
    rate = f'{rate.numerator}/{rate.denominator}'
    caps = f'closedcaption/x-cea-708,format=cc_data,framerate={rate}'
    command = [str(launcher), '-v', 'filesrc', f'location={video}', '!', 'matroskademux', '!',
               f'{parser}parse', '!', f'video/x-{parser},alignment=au,stream-format={VIDEO_TYPES[codec][0]},framerate={rate}',
               '!', 'queue', '!', 'cccombiner', 'name=combine', 'schedule=false', '!', f'{parser}ccinserter',
               'remove-caption-meta=true', 'caption-meta-order=display', '!', f'{parser}parse', '!',
               'capssetter', f'caps=video/x-{parser},codec_data=(buffer){extradata.hex()}', '!',
               'matroskamux', '!', 'filesink', f'location={output}',
               'cea708mux', 'name=mux', '!', caps]
    if 708 not in formats:
        command += ['!', 'ccconverter', '!', f'closedcaption/x-cea-608,format=s334-1a,framerate={rate}',
                    '!', 'ccconverter', '!', caps]
    command += ['!', 'identity', 'name=caption_clock', 'silent=false', '!', 'tee', 'name=encoded', 'encoded.', '!', 'queue', '!', 'combine.caption',
                'encoded.', '!', 'queue', '!', 'filesink', f'location={reference}']
    for index, source in enumerate(inputs):
        legacy = (1, 3)[index] if 608 in formats and index < 2 else 0
        command += ['filesrc', f'location={source}', '!', 'subparse', '!', 'tttocea708', 'mode=pop-on',
                    f'service-number={index + 1}', f'cea608-channel={legacy}', '!', caps, '!', 'queue',
                    '!', f'mux.sink_{index}']
    with reference.with_suffix('.clock').open('w', encoding='utf-8') as clock:
        result = subprocess.run(command, stdout=clock, stderr=subprocess.PIPE, text=True, timeout=900)
    if result.returncode or not output.is_file() or not reference.is_file():
        raise RuntimeError(f'Embedded CEA encoding failed. {result.stderr.strip()}')
