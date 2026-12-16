# Re-compress the few pictures before a keyframe without any loss, and prove it.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Step 4 of docs/plans/exact-starts.md (#65, D-040, D-047), parts 4.3.1 and 4.3.2.

Main entry points: encode_lossless_run() (called from exact_sections.py to write the re-compressed pictures),
read_source() and uncopied_data() (what the source's pictures carry and what cannot be copied; uncopied_data is also
used by remux_helper.py), reference_hashes() and picture_hashes() (the checksums every new picture is compared with)
and the H.265 unit helpers (nal_units, sei_messages, sei_unit). H.265 itself is described in
https://www.itu.int/rec/T-REC-H.265 ; FFmpeg options are in https://ffmpeg.org/ffmpeg.html .

An MKV cannot hide pictures, so a section that starts between keyframes has the pictures from the chosen
one up to the next keyframe encoded again by x265 in its lossless mode. Every decoded picture must be
identical to the source's. The per-picture data of the source (HDR10+, captions, time codes and other messages)
is then copied unchanged onto the new pictures, and the keyframe's lasting messages (HDR details, 3D, orientation)
onto the first of them (part 4.3.3, package P12). Data that cannot be copied, such as a second video layer, still
makes the run refuse. Dolby Vision per-picture units (type 62) are copied (#74); a second layer (type 63) refuses.
"""
# Fraction does exact rational arithmetic, so picture times such as 1001/30000 s never pick up floating-point rounding.
from fractions import Fraction
# sha256 fingerprints a Dolby Vision unit so two pictures' units can be compared without keeping the bytes.
from hashlib import sha256
# lru_cache remembers a function's results by its arguments; x265_pixel_formats uses it to ask FFmpeg only once.
from functools import lru_cache
# Path handles file names; resolve() gives an absolute path so FFmpeg started in another folder still finds the file.
from pathlib import Path
# re is the regular-expression module, used to read FFmpeg and FFprobe text output and to split Annex B streams.
import re
# subprocess runs ffmpeg and ffprobe with an argument list (no shell), see https://docs.python.org/3/library/subprocess.html
import subprocess

# Messages that describe only the old compressed data, so they are not carried over.
SKIPPED_SEI = {0, 1, 6, 128, 129, 130, 131, 132, 133, 134, 139, 145, 146}
# Messages about one picture only, which are copied with it wherever they are: filler, user data (HDR10+ and captions
# among it), recorder notes and time codes. Any other kind on the keyframe before a run is not carried, and a kind
# not on this list, LASTING_SEI or SKIPPED_SEI makes the run refuse rather than lose it (#171).
PICTURE_SEI = {2, 3, 4, 5, 136}
# NAL unit types 39 and 40 are the prefix and suffix SEI (Supplemental Enhancement Information) units of H.265.
SEI_UNITS = {39, 40}
# Unit types 62 and 63 are 'unspecified' types that Dolby Vision uses: 62 holds per-picture data, 63 the enhancement layer.
DOLBY_UNITS = {62, 63}
# Dolby Vision per-picture data (unit 62) is copied; its enhancement layer (unit 63) is not, and refuses (#74).
DOLBY_COPY = True
# Unit types 41 to 63 have no fixed meaning, so what they hold cannot be rebuilt.
OTHER_UNITS = range(41, 64)
# Messages on a keyframe that hold for every picture after it, up to the next one: frame packing (3D), display
# orientation, mastering display, light levels, alternative transfer, viewing conditions and colour volume.
LASTING_SEI = {45, 47, 137, 144, 147, 148, 149}
# Plain-language names of message kinds, used only in refusal messages; any other kind is called 'a video message'.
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


# _run is the single place FFmpeg and FFprobe are started here: argument list, captured output, and a short error on failure.
def _run(command, cwd=None):
    # capture_output collects stdout and stderr; text=True decodes them as text; cwd sets the folder the program starts in.
    result = subprocess.run(command, capture_output=True, text=True, cwd=cwd)
    # A non-zero exit status means the tool failed.
    if result.returncode:
        # Raise RuntimeError with the last 600 characters of the tool's error text (where the cause is), or a generic line if it printed none.
        raise RuntimeError(result.stderr.strip()[-600:] or f'{command[0]} failed.')
    # Return what the tool printed on stdout.
    return result.stdout


def _picture_filter(times, key_time, frame):
    """Keep the pictures shown from the first chosen time up to, but not including, the keyframe."""
    # A quarter of a picture interval: picture times are compared with this much slack, so a rounded time still matches.
    margin = frame / 4
    # Build FFmpeg's select filter: keep t >= first chosen time and t < keyframe time (both moved back by the margin). The backslash before each comma stops the filter graph from reading it as a separator. See https://ffmpeg.org/ffmpeg-filters.html
    return f"select='gte(t\\,{float(times[0] - margin):.9f})*lt(t\\,{float(key_time - margin):.9f})'"


# _decode builds the first part of every FFmpeg command here: decode one video stream of the source with the filter chain given.
def _decode(ffmpeg, source, index, seek, filters):
    # With a seek time, start reading near it (-ss before -i is a fast seek by packet position); None reads from the start.
    jump = [] if seek is None else ['-ss', f'{float(seek):.9f}']
    # -nostdin stops FFmpeg reading the keyboard; -v error keeps output quiet; -noautorotate keeps the picture as stored; -copyts keeps the source's own times so the select filter sees them; -map picks the one video stream; -fps_mode passthrough stops FFmpeg duplicating or dropping pictures. See https://ffmpeg.org/ffmpeg.html
    return [ffmpeg, '-nostdin', '-v', 'error', '-noautorotate', '-copyts', *jump, '-i', str(Path(source).resolve()),
            '-map', f'0:{index}', '-vf', filters, '-fps_mode', 'passthrough']


def picture_hashes(text):
    """[(time, hash)] from FFmpeg's framemd5 listing."""
    # framemd5 prints a header line '#tb 0: numerator/denominator', the time base of stream 0 (re.M lets ^ match at every line start).
    base = re.search(r'^#tb 0: (\d+)/(\d+)', text, re.M)
    # Without a time base the times cannot be turned into seconds, so refuse.
    if not base:
        # ValueError is what callers catch to refuse the plan.
        raise ValueError('The picture listing has no time base.')
    # One tick of the time base, as an exact fraction of a second.
    unit = Fraction(int(base[1]), int(base[2]))
    # Every non-comment line is 'stream, dts, pts, duration, size, hash'; split each on commas.
    rows = [line.split(',') for line in text.splitlines() if line and not line.startswith('#')]
    # Column 2 is the picture's presentation time in ticks; multiply by the tick length for seconds. The last column is the MD5 of the decoded picture.
    return [(int(row[2]) * unit, row[-1].strip()) for row in rows]


def reference_hashes(ffmpeg, source, index, pixels, times, key_time, seek, frame):
    """The source's own pictures for the run, which must be exactly those planned."""
    # Decode the planned pictures from the source with the same filter the encode will use, and ask FFmpeg for one MD5 per decoded picture (-f framemd5, written to stdout).
    # -frames:v limits the count to the planned pictures; -pix_fmt fixes the pixel format being hashed; -enc_time_base:v demux keeps the demuxer's time base so the listed times are the file's own.
    listing = _run(_decode(ffmpeg, source, index, seek, _picture_filter(times, key_time, frame))
                   + ['-frames:v', str(len(times)), '-pix_fmt', pixels, '-enc_time_base:v', 'demux', '-f',
                      'framemd5', '-'])
    # Turn the listing into [(time, hash)].
    found = picture_hashes(listing)
    # The count must match, and each picture must be within a quarter interval of the planned time; otherwise the source gave different pictures than planned.
    if len(found) != len(times) or any(abs(time - wanted) > frame / 4 for (time, _), wanted in zip(found, times)):
        # Refuse, so a wrong set of pictures is never hashed as the reference.
        raise ValueError('The source did not give the planned pictures.')
    # Only the hashes are needed from here on.
    return [digest for _, digest in found]


def _prefixed(data, length_size):
    """The units of a packet where each is preceded by its length, or None when it is not laid out so."""
    # units collects the units found; position is the byte offset into the packet.
    units, position = [], 0
    # Walk through the packet until all bytes are used.
    while position < len(data):
        # Read the length field (length_size bytes, big-endian), as MP4, MKV and similar containers store HEVC.
        size = int.from_bytes(data[position:position + length_size], 'big')
        # Step past the length field.
        position += length_size
        # A unit has at least a two-byte header, whose first bit is always clear.
        if size < 2 or position + size > len(data) or data[position] & 0x80:
            # Not laid out this way (for example Annex B start codes): the caller tries the other layout.
            return None
        # Cut the unit out of the packet.
        units.append(data[position:position + size])
        # Step past the unit.
        position += size
    # Every byte belonged to a unit: return them.
    return units


def nal_units(data, length_size=4):
    """The units of one HEVC packet, in either of the two ways containers hold them."""
    # A length from 256 to 511 looks like a start code, so lengths are tried first: they must fit exactly.
    if (units := _prefixed(data, length_size)) is not None:
        # The lengths fitted exactly: use them.
        return units
    # Annex B: units are separated by the start code 00 00 01 (optionally with one more zero byte before it).
    if data[:3] == b'\x00\x00\x01' or data[:4] == b'\x00\x00\x00\x01':
        # Split on the 3-byte start code, drop whatever precedes the first one, and strip the zero bytes that belong to the next 4-byte start code. Units never end in zero bytes.
        return [part.rstrip(b'\x00') for part in re.split(rb'\x00\x00\x01', data)[1:]]
    # Neither layout fits: refuse rather than guess.
    raise ValueError('A video packet could not be read.')


def _unescaped(unit):
    """The body of a unit without its two header bytes and without emulation prevention bytes."""
    # Drop the 2-byte NAL header; replace each emulation prevention sequence 00 00 03 by 00 00 (the encoder inserts the 03 so payload bytes never look like a start code).
    return unit[2:].replace(b'\x00\x00\x03', b'\x00\x00')


def _escaped(body):
    """A unit's body with emulation prevention bytes put back."""
    # out is the rebuilt body; zeros counts consecutive zero bytes just written.
    out, zeros = bytearray(), 0
    # Look at each byte of the body in turn.
    for byte in body:
        # After two zero bytes, a byte of 0 to 3 would look like a start code or an escape, so a 03 must come first.
        if zeros >= 2 and byte <= 3:
            # Insert the emulation prevention byte 03.
            out.append(3)
            # The zero run starts again after it.
            zeros = 0
        # Copy the byte itself.
        out.append(byte)
        # Count the zero run: one more if this byte is 0, else back to 0.
        zeros = zeros + 1 if byte == 0 else 0
    # Return the escaped body as immutable bytes.
    return bytes(out)


def sei_messages(unit):
    """[(kind, payload)] of the messages in one SEI unit, payloads as they are before emulation prevention."""
    # The unit's body with headers and emulation prevention bytes removed.
    body = _unescaped(unit)
    # messages collects (kind, payload); position is the offset into the body.
    messages, position = [], 0
    # The unit ends with a single stop bit.
    while position < len(body) - 1:
        # Two numbers are read for each message: its kind, then its payload size.
        values = []
        # Run the same number-reading twice.
        for _ in range(2):
            # A number is a run of 0xFF bytes (each adds 255) followed by one smaller byte.
            value = 0
            # Each 0xFF adds 255 and continues.
            while position < len(body) and body[position] == 0xff:
                # Add 255.
                value += 255
                # Step forward.
                position += 1
            # Ran out of bytes before the final byte of the number.
            if position >= len(body):
                # The unit is damaged, so refuse.
                raise ValueError('A video message could not be read.')
            # Add the last byte, which is below 255, and store the number.
            values.append(value + body[position])
            # Step past it.
            position += 1
        # The payload must fit before the final stop-bit byte.
        if position + values[1] > len(body) - 1:
            # Refuse a payload that runs past the unit.
            raise ValueError('A video message could not be read.')
        # Store (kind, payload bytes).
        messages.append((values[0], body[position:position + values[1]]))
        # Move to the next message.
        position += values[1]
    # The unit must end with the single stop bit 0x80 exactly where the messages stopped.
    if body[-1:] != b'\x80' or position != len(body) - 1:
        # Otherwise the unit is not in the shape this code can rebuild, so refuse.
        raise ValueError('A video message could not be read.')
    # Return all messages in order.
    return messages


# Encode a number the way SEI sizes and kinds are written: runs of 0xFF for each 255, then the remainder.
def _number(value):
    # b'\xff' * n repeats the 0xFF byte; bytes([x]) makes one byte.
    return b'\xff' * (value // 255) + bytes([value % 255])


def sei_unit(kind, messages):
    """A prefix (39) or suffix (40) unit holding these [(message kind, payload)], or None where there are none."""
    # Nothing to write: no unit.
    if not messages:
        # Return None so the caller leaves the unit out.
        return None
    # For each message write its kind, its payload length and its payload, joined into one body.
    body = b''.join(_number(message) + _number(len(payload)) + payload for message, payload in messages)
    # The header is (unit type << 1) then 1 (layer 0, temporal layer 0); the body gets its stop bit 0x80 and emulation prevention.
    return bytes([kind << 1, 1]) + _escaped(body + b'\x80')


def sei_types(unit):
    """The kinds of message in one SEI unit."""
    # Keep only the kinds.
    return [kind for kind, _ in sei_messages(unit)]


# _message words a message kind for a refusal message.
def _message(kind):
    # Look the kind up in SEI_NAMES; the number is always added so the message is unambiguous.
    return f'{SEI_NAMES.get(kind, "a video message")} (message type {kind})'


# _kind reads the NAL unit type from the first header byte.
def _kind(unit):
    # The type is bits 1 to 6 of the first byte: shift right one, keep 6 bits.
    return (unit[0] >> 1) & 0x3f


def carried_data(units):
    """Names of per-picture data in one packet that a re-compressed picture would lose even after copying."""
    # Names found so far.
    found = set()
    # Look at each unit of the packet.
    for unit in units:
        # Its type.
        kind = _kind(unit)
        # A second layer, such as the other eye of spatial video, is not encoded again.
        # nuh_layer_id is 6 bits: the last bit of header byte 0 and the first 5 bits of byte 1. Non-zero means a second layer (such as the other eye of spatial video).
        if (unit[0] & 1) << 5 | unit[1] >> 3:
            # Such data cannot be re-encoded, so name it.
            found.add('a second video layer')
        # Dolby Vision unit types.
        elif kind in DOLBY_UNITS:
            # Type 63 (enhancement layer) is never copied; type 62 only when DOLBY_COPY is off.
            if kind == 63 or not DOLBY_COPY:
                # Name it as Dolby Vision data.
                found.add('Dolby Vision data')
        # Other reserved or unspecified unit types have no known meaning, so they cannot be rebuilt.
        elif kind in OTHER_UNITS:
            # Name it with its unit type.
            found.add(f'data of an unknown kind (unit type {kind})')
        # SEI units are checked for readability.
        elif kind in SEI_UNITS:
            # sei_messages raises ValueError when the unit is not well formed, which makes the run refuse.
            sei_messages(unit)
    # Return the names, empty when nothing would be lost.
    return found


def unknown_data(units):
    """Names of message kinds in these units that are neither copied, nor skipped on purpose, nor lasting."""
    # Every message kind the code knows what to do with.
    known = PICTURE_SEI | LASTING_SEI | SKIPPED_SEI
    # Names of kinds in SEI units that are not in that set (a set comprehension, so each name appears once).
    return {_message(kind) for unit in units if _kind(unit) in SEI_UNITS for kind, _ in sei_messages(unit)
            if kind not in known}


def lasting_data(units):
    """Names of what one keyframe sets for the pictures after it."""
    # Names of the lasting messages (kinds in LASTING_SEI) found in the units.
    return {_message(kind) for unit in units if _kind(unit) in SEI_UNITS for kind, _ in sei_messages(unit)
            if kind in LASTING_SEI}


def _first_layer(unit):
    """The unit with the run's own temporal layer number (the second header byte is 1: layer 0, temporal layer 0),
    since the new picture is in its own first layer whatever the source's was (#171)."""
    # Keep the unit if it already has layer bits set; otherwise rewrite the second byte to 1, which means layer 0 and temporal layer 0.
    return unit if unit[1] != 1 and unit[1] & 0xf8 else unit[:1] + b'\x01' + unit[2:]


def copied_units(units):
    """What a packet's picture carries that is copied onto its new picture, as [(place, unit)] in the source's order.

    place is 'before' (prefix messages, which go in front of the picture) or 'after' (suffix messages and Dolby
    Vision units). Messages that describe only the old compressed data are left out, and a unit is rebuilt only
    where some of its messages are.
    """
    # kept collects (place, unit) pairs in source order.
    kept = []
    # Look at each unit of the source packet.
    for unit in units:
        # Its type.
        kind = _kind(unit)
        # SEI units hold messages, some of which are copied.
        if kind in SEI_UNITS:
            # Read its messages.
            messages = sei_messages(unit)
            # Leave out messages that describe only the old compressed data (SKIPPED_SEI).
            wanted = [item for item in messages if item[0] not in SKIPPED_SEI]
            # If any message remains...
            if wanted:
                # ...copy it before the picture for a prefix unit (39), after it for a suffix unit (40)...
                kept.append(('before' if kind == 39 else 'after',
                             # ...keeping the unit as it is if all its messages stay, else rebuilding it from the remaining ones.
                             _first_layer(unit) if len(wanted) == len(messages) else sei_unit(kind, wanted)))
        # Dolby Vision per-picture data (unit 62).
        elif kind == 62:
            # Copy it after the picture, with the layer numbers set for the new picture.
            kept.append(('after', _first_layer(unit)))
    # Return the list.
    return kept


def signature(units):
    """What a picture carries, as comparable values: [(place, message kind, payload)] or ('rpu', hash), sorted."""
    # result collects signature tuples.
    result = []
    # Take the units that will be copied.
    for place, unit in copied_units(units):
        # A Dolby Vision unit is compared by a SHA-256 of its bytes.
        if _kind(unit) == 62:
            # Store (place, 62, digest).
            result.append((place, 62, sha256(unit).hexdigest()))
        else:
            # An SEI unit contributes one entry per message: (place, kind, payload as hex).
            result.extend((place, kind, payload.hex()) for kind, payload in sei_messages(unit))
    # Sorted, so the comparison does not depend on order.
    return sorted(result)


def _packets(ffprobe, source, index, window):
    """[(time, units, kinds of side data)] of the source's video packets in one interval."""
    # Ask FFprobe for the packets in the time window, with their data in hex and their side data type.
    # -show_data prints each packet's bytes; -read_intervals limits which packets are read. See https://ffmpeg.org/ffprobe.html
    listing = _run([ffprobe, '-v', 'error', '-select_streams', str(index), '-read_intervals', window, '-show_data',
                    '-show_entries', 'packet=pts_time,data:packet_side_data=side_data_type', '-of', 'default',
                    str(source)])
    # Split the output into one text block per packet ('[PACKET]' starts each).
    for block in listing.split('[PACKET]')[1:]:
        # Find the packet's presentation time in seconds.
        time = re.search(r'^pts_time=(\S+)', block, re.M)
        # A packet without a time cannot be matched to a picture.
        if not time or time[1] == 'N/A':
            # Skip it.
            continue
        # Collect the hex part of each dump line: 8 hex digits for the offset, a colon, then groups of hex bytes.
        rows = re.findall(r'^[0-9a-f]{8}: ((?:[0-9a-f]{2,4} )+)', block, re.M)
        # Yield (time as an exact Fraction, the packet's bytes, the set of side data kinds). A generator: the caller reads packets one at a time.
        yield (Fraction(time[1]), bytes.fromhex(''.join(rows).replace(' ', '')),
               set(re.findall(r'^side_data_type=(.+)$', block, re.M)))


def read_source(ffprobe, source, index, times, key_time, first_key, frame):
    """What the source's packets from the keyframe before the run to the keyframe after it carry (4.3.3 steps 1 to 4).

    Returns {'units': one list of units for each picture of the run, in time order, 'lasting': [(kind, payload)] of
    the keyframe's lasting messages that the first picture does not carry itself, 'refused': names of data that
    cannot be copied}.
    """
    # The window ends 8 picture intervals after the next keyframe, so that keyframe's packet is surely included.
    end = f'%{float(key_time + 8 * frame):.6f}'
    # Some containers, such as transport streams, cannot be entered accurately, so then read from the start.
    # Try a window starting just before the first keyframe; if that cannot be entered accurately (as with transport streams), read from the start.
    for window in (f'{float(max(first_key - frame, 0)):.6f}{end}', end):
        # Read all packets of the window.
        packets = list(_packets(ffprobe, source, index, window))
        # The window must include the keyframe the run starts from.
        if any(abs(time - first_key) <= frame / 4 for time, _, _ in packets):
            # Good enough: stop trying windows.
            break
    else:
        # No window held it: refuse.
        raise ValueError('The keyframe before the planned pictures could not be read.')
    # refused = reasons the run cannot be copied; units = planned time -> units of that picture; keyframe = the earlier keyframe's units; others = pictures between.
    refused, units, keyframe, others = set(), {}, None, []
    # Look at each packet.
    for time, data, side in packets:
        # Split it into NAL units.
        parts = nal_units(data)
        # The earlier keyframe, matched by time within a quarter interval.
        if abs(time - first_key) <= frame / 4:
            # Remember its units.
            keyframe = parts
        # A picture of the run: its time matches one of the planned times.
        elif any(abs(time - wanted) <= frame / 4 for wanted in times):
            # Store its units under the nearest planned time.
            units[min(times, key=lambda wanted: abs(time - wanted))] = parts
            # Add anything about this picture that cannot be re-created.
            refused |= carried_data(parts)
            # Also refuse side data the container attached that is not on the harmless list.
            refused |= {f'{kind} held by the container' for kind in side - PLAIN_SIDE_DATA}
        # Pictures between the keyframe and the next keyframe that are not part of the run.
        elif first_key < time < key_time - frame / 4:
            # Keep them to check that lasting messages do not change partway.
            others.append(parts)
    # The keyframe and every planned picture must have been found.
    if keyframe is None or len(units) != len(times):
        # Refuse otherwise.
        raise ValueError('The source packets for the planned pictures could not all be read.')
    # The lasting messages (HDR details, 3D, orientation) on the keyframe: list of (kind, payload).
    lasting = [(kind, payload) for unit in keyframe if _kind(unit) in SEI_UNITS
               for kind, payload in sei_messages(unit) if kind in LASTING_SEI]
    # Refuse any message kind that is not known.
    refused |= unknown_data(keyframe)
    # The same lasting messages as a set, for comparison.
    held = {(kind, payload) for unit in keyframe if _kind(unit) in SEI_UNITS
            for kind, payload in sei_messages(unit) if kind in LASTING_SEI}
    # Check the other pictures between the keyframe and the next keyframe.
    for parts in others:
        # They must not hold unknown kinds either.
        refused |= unknown_data(parts)
        # A lasting message that differs from the keyframe's would be lost, so the run refuses.
        if any(item not in held for unit in parts if _kind(unit) in SEI_UNITS
               for item in sei_messages(unit) if item[0] in LASTING_SEI):
            # Name that reason.
            refused.add('a message about the whole sequence that changes partway')
    # Units in the order of the planned times.
    ordered = [units[time] for time in times]
    # Kinds of message the first picture already carries itself.
    own = {kind for unit in ordered[0] if _kind(unit) in SEI_UNITS for kind, _ in sei_messages(unit)}
    # Return the units, the keyframe's lasting messages the first picture lacks, and the refusal reasons.
    return {'units': ordered, 'lasting': [item for item in lasting if item[0] not in own], 'refused': refused}


def uncopied_data(ffprobe, source, index, times, key_time, first_key, frame):
    """Everything that re-compressing these pictures would lose even with the copy. first_key is the keyframe
    before them."""
    # Only the reasons for refusal are wanted.
    return read_source(ffprobe, source, index, times, key_time, first_key, frame)['refused']


def stored_signatures(ffprobe, path, index, count):
    """The signatures of the first count video packets of a finished file, in the order they are stored."""
    # Re-read the first count packets of the finished file and compute each one's signature.
    # '%+#N' is FFprobe's interval meaning the first N packets.
    return [signature(nal_units(data)) for _, data, _ in
            _packets(ffprobe, path, index, f'%+#{count}')][:count]


# Split an Annex B byte stream into its units: cut at each start code 00 00 01, strip trailing zero bytes, drop empty pieces.
def _annex_b(data):
    # Same split as above, as a list comprehension over the pieces after the first start code.
    return [unit for unit in (part.rstrip(b'\x00') for part in re.split(rb'\x00\x00\x01', data)[1:]) if unit]


def _by_picture(units):
    """The units of an Annex B file, grouped by picture."""
    # pictures is a list of lists of units; seen says whether the current picture already has a slice.
    pictures, seen = [], False
    # Go through the units in file order.
    for unit in units:
        # Unit type.
        kind = _kind(unit)
        # Types that start a new picture: parameter sets (32 to 34), access unit delimiter (35), prefix SEI (39), reserved types 41 to 44, unspecified types 48 to 55.
        opens = kind in (32, 33, 34, 35, 39) or 41 <= kind <= 44 or 48 <= kind <= 55
        # Start a new picture at the first unit, at such a type once a slice was seen, or at a slice whose first_slice_segment_in_pic_flag (top bit of the third byte) is set.
        if not pictures or (seen and (opens or kind < 32 and unit[2] & 0x80)):
            # Open a new group.
            pictures.append([])
            # No slice yet in it.
            seen = False
        # Add the unit to the current picture.
        pictures[-1].append(unit)
        # Types below 32 are slice units; note one was seen.
        seen = seen or kind < 32
    # Return the grouped pictures.
    return pictures


def copy_picture_metadata(path, found):
    """Rewrite the encoder's file so that each picture carries the source's data and none of the encoder's own.

    Returns the units that were put in, for each picture in order, so that a second reading can compare.
    """
    # Read the encoder's Annex B file and group it by picture.
    pictures = _by_picture(_annex_b(path.read_bytes()))
    # The number of pictures must match what was planned.
    if len(pictures) != len(found['units']):
        # Otherwise the copy cannot be paired with its pictures.
        raise ValueError('The re-compressed file does not hold the planned number of pictures.')
    # put records what was written for each picture; out collects the new file.
    put, out = [], bytearray()
    # Pair each picture with the source units of its planned picture.
    for number, (picture, units) in enumerate(zip(pictures, found['units'])):
        # What to copy from the source for this picture.
        copied = copied_units(units)
        # Prefix messages go before the slices.
        before = [unit for place, unit in copied if place == 'before']
        # The first picture also gets the keyframe's lasting messages, ahead of its own.
        if number == 0 and found['lasting']:
            # Insert them first.
            before.insert(0, sei_unit(39, found['lasting']))
        # Suffix messages and Dolby Vision units go after the slices.
        after = [unit for place, unit in copied if place == 'after']
        # The picture's slice units (type below 32).
        slices = [unit for unit in picture if _kind(unit) < 32]
        # Positions of the first and last slice; the last is found by searching the reversed list.
        first, last = picture.index(slices[0]), len(picture) - 1 - picture[::-1].index(slices[-1])
        # Units before the slices, without the encoder's own SEI units.
        head = [unit for unit in picture[:first] if _kind(unit) not in SEI_UNITS]
        # Units after the slices, without SEI units or Dolby Vision units.
        rest = [unit for unit in picture[last + 1:] if _kind(unit) not in SEI_UNITS and _kind(unit) != 62]
        # Remember what was added for the check in verify_copy.
        put.append(before + after)
        # Write in order: head, source prefix data, slices, source suffix data, rest.
        for unit in head + before + picture[first:last + 1] + after + rest:
            # Each unit gets a 4-byte start code (00 00 00 01) in front.
            out += b'\x00\x00\x00\x01' + unit
    # Replace the encoder's file with the rewritten one.
    path.write_bytes(bytes(out))
    # Return what was put in.
    return put


def verify_copy(path, put):
    """Read the file again: each picture must hold exactly the units that were put in and no other message."""
    # Read the rewritten file and group it again.
    pictures = _by_picture(_annex_b(path.read_bytes()))
    # For each picture keep only the SEI units and Dolby Vision units.
    again = [[unit for unit in picture if _kind(unit) in SEI_UNITS or _kind(unit) == 62] for picture in pictures]
    # They must equal exactly what was written.
    if again != put:
        # Refuse otherwise.
        raise ValueError('The data copied onto the re-compressed pictures could not be read back as written.')


def expected_signatures(found):
    """What each picture of the run must carry, from the source: the signatures of 4.3.3 for each picture."""
    # The signature of each picture's source units.
    result = [signature(units) for units in found['units']]
    # The first picture also carries the keyframe's lasting messages.
    result[0] = sorted(result[0] + [('before', kind, payload.hex()) for kind, payload in found['lasting']])
    # Return the list.
    return result


def aspect_signals(ffmpeg, path, index, seek=None, frames=None):
    """The pixel shape statement of every sequence header FFmpeg reads: [(aspect_ratio_idc, sar_width, sar_height)].

    The stored setup data comes first, then any in the packets. Where a header states no aspect ratio the idc is 0,
    "unspecified", which H.265 (E.3.1) gives to an absent field. Nothing is rounded and no container value is read.
    """
    # Run FFmpeg with the trace_headers bitstream filter, which prints every syntax element of the headers, no re-encoding (-c copy) and no output (-f null). -ss seeks, -frames:v limits the packets. See https://ffmpeg.org/ffmpeg-bitstream-filters.html
    command = [ffmpeg, '-nostdin', '-v', 'debug', *(() if seek is None else ('-ss', f'{float(seek):.9f}')), '-i',
               str(Path(path).resolve()), '-map', f'0:{index}', '-c', 'copy', '-bsf:v', 'trace_headers',
               *(() if frames is None else ('-frames:v', str(frames))), '-f', 'null', '-']
    # Run it and keep stderr, where the trace is printed; errors='replace' avoids a crash on odd bytes.
    result = subprocess.run(command, capture_output=True, text=True, errors='replace')
    # Non-zero exit means failure.
    if result.returncode:
        # Report the tail of the error text.
        raise RuntimeError(result.stderr.strip()[-600:] or f'{command[0]} failed.')
    # found is one dict per sequence header; header is the one being filled.
    found, header = [], None
    # Read the trace line by line.
    for line in result.stderr.splitlines():
        # Ignore lines that are not trace output.
        if '[trace_headers' not in line:
            # Skip it.
            continue
        # Split into words.
        words = line.split()
        # A Sequence Parameter Set starts a new header.
        if line.rstrip().endswith('Sequence Parameter Set'):
            # Start an empty dict for it.
            header = {}
            # Save it in the result.
            found.append(header)
        # Other parameter sets or slice headers end the current one.
        elif line.rstrip().endswith('Parameter Set') or line.rstrip().endswith('Slice Segment Header'):
            # Stop collecting.
            header = None
        # A value line has the form '<position> <name> <bits> = <value>'.
        elif header is not None and len(words) > 4 and words[-2] == '=':
            # "<bit position> <name> <bits> = <value>"
            if words[-4] in ('aspect_ratio_idc', 'sar_width', 'sar_height'):
                # Keep only the three fields about pixel shape.
                header[words[-4]] = int(words[-1])
    # One tuple per header, with 0 for fields it does not state.
    return [tuple(item.get(name, 0) for name in ('aspect_ratio_idc', 'sar_width', 'sar_height')) for item in found]


# Two kinds of ValueError, so that `unwritable_setup` can tell the two pixel shape problems apart by type and not by the words of the message.
# Both are still ValueError, so code that catches ValueError and the tests that match the message keep working.
class SeveralPixelShapes(ValueError):
    """The video states more than one pixel shape in the stretch to be re-compressed."""


# Raised when one pixel shape statement cannot be written again by the encoder.
class UnwritablePixelShape(ValueError):
    """The one pixel shape statement cannot be reproduced by x265."""


def x265_aspect(statement):
    """What to tell x265 so that it writes exactly this statement: '' for none, else one -x265-params option.
    Raises where it cannot."""
    # Split the statement.
    idc, width, height = statement
    # Index 0 means the video does not state a pixel shape.
    if idc == 0:
        # Tell x265 nothing.
        return ''
    # Indexes 1 to 16 name entries of H.265's table of pixel shapes, which x265 takes as a number.
    if 1 <= idc <= 16:
        # Return the x265 option.
        return f'sar={idc}'
    # Index 255 means 'extended': the width and height are written out.
    if idc == 255 and width > 0 and height > 0:
        # Spelled like a table entry, x265 would write the entry; with a leading zero it writes the pair.
        # A pair that is also a table entry is written with a leading zero, otherwise x265 would use the table index instead.
        first = f'0{width}' if f'{width}:{height}' in X265_TABLE_NAMES else str(width)
        # The colon is escaped, because FFmpeg splits the option list on colons.
        # Return the option.
        return f'sar={first}\\:{height}'
    # Anything else cannot be reproduced.
    raise UnwritablePixelShape('The pixel shape statement cannot be written again by the encoder.')


def source_aspect(ffmpeg, source, index, first_key, start, frame):
    """The one statement at the source's keyframe at first_key. start is the file's own first time."""
    # Read the first picture's statement; the seek is moved a quarter interval past the keyframe's time.
    found = set(aspect_signals(ffmpeg, source, index, max(first_key - start + frame / 4, Fraction(0)), 1))
    # More than one different statement means a single encode cannot reproduce them.
    if len(found) > 1:
        # Refuse; the section then starts at the keyframe.
        raise SeveralPixelShapes('The video states more than one pixel shape in the stretch to be re-compressed, so it cannot be written again exactly. The section starts at the keyframe instead, which keeps them as they are.')
    # Nothing could be read.
    if not found:
        # Refuse.
        raise ValueError('The pixel shape statement at the keyframe could not be read.')
    # Return the one statement.
    return found.pop()


@lru_cache(maxsize=4)
def x265_pixel_formats(ffmpeg):
    """The picture formats FFmpeg's libx265 encoder takes, or an empty set where it does not say."""
    # ffmpeg -h encoder=libx265 prints the encoder's help.
    listing = _run([ffmpeg, '-hide_banner', '-h', 'encoder=libx265'])
    # Find the line listing supported pixel formats.
    found = re.search(r'Supported pixel formats: (.+)', listing)
    # Return them as a frozenset (immutable and cacheable), or an empty set when the line is missing.
    return frozenset(found[1].split()) if found else frozenset()


def unwritable_setup(ffmpeg, source, index, first_key, start, frame, pixels):
    """Plain names of what the encoder could not reproduce of this keyframe's setup, found from headers only, by the
    same rules the encoding uses."""
    # Names of the problems found.
    found = set()
    # Try to produce the pixel shape option exactly as the encode would.
    try:
        # Result unused: only the exceptions matter.
        x265_aspect(source_aspect(ffmpeg, source, index, first_key, start, frame))
    # x265_aspect or source_aspect refused.
    except ValueError as error:
        # The type of the error says which problem it is (not the words of its message).
        if isinstance(error, SeveralPixelShapes):
            # Several different statements.
            found.add('more than one pixel shape statement')
        # A statement that cannot be written.
        elif isinstance(error, UnwritablePixelShape):
            # Name it.
            found.add('a pixel shape statement the encoder cannot write')
        else:
            # Another error (such as 'could not be read'): pass it on.
            raise
    # The encoder's supported formats.
    formats = x265_pixel_formats(ffmpeg)
    # If the list is known and lacks the source's format...
    if formats and pixels not in formats:
        # ...name that problem.
        found.add('a pixel format the lossless encoder cannot write')
    # Return the problems found.
    return found


def encode_lossless_run(ffmpeg, ffprobe, probe, source, video, plan, folder, frame, first_key):
    """Write folder/run.hevc holding plan['recompress'] without loss, or raise.

    probe describes a file as FFprobe does; video is the source's video stream; plan comes from
    plan_exact_start; frame is the shortest time between two pictures there, in seconds; first_key is the time of
    the keyframe before them. The file ends with an end-of-sequence unit, ready to be followed by the source's
    own pictures from that next keyframe.
    """
    # The pictures to re-compress and the time of the keyframe after them.
    times, key_time = plan['recompress'], plan['key_pts']
    # The source video stream's number.
    index = video['index']
    # The file's own start time, as an exact fraction (0 when it has none).
    start = Fraction(probe(source)['format'].get('start_time') or 0)
    # FFmpeg counts a seek from the file's start, and pictures are chosen by their own times.
    # Seek four picture intervals before the first chosen picture, so FFmpeg has settled by the time it reaches it.
    seek = times[0] - start - frame * 4
    # Never seek before the start.
    seek = max(seek, Fraction(0))
    # Read what the source's packets carry.
    found = read_source(ffprobe, source, index, times, key_time, first_key, frame)
    # Anything that cannot be copied.
    if found['refused']:
        # Refuse, and list it.
        raise ValueError('The pictures to re-compress carry data that cannot be copied: '
                         + ', '.join(sorted(found['refused'])) + '.')
    # Pixel format of the source.
    pixels = video['pix_fmt']
    # The select filter for the run.
    filters = _picture_filter(times, key_time, frame)
    # First try seeking.
    try:
        # Hash the source's pictures as the reference.
        wanted = reference_hashes(ffmpeg, source, index, pixels, times, key_time, seek, frame)
    # Seeking was not accurate.
    except ValueError:
        # Some containers, such as transport streams, cannot be entered accurately, so read from the start.
        # Read from the start instead.
        seek = None
        # Hash again.
        wanted = reference_hashes(ffmpeg, source, index, pixels, times, key_time, seek, frame)
    # The new pictures state the pixel shape exactly as the source's keyframe states it inside the video (D-144).
    # FFmpeg is told to pass none of its own, which would be the container's value, and rounded: its setsar filter
    # keeps no term above 100 (#309).
    # What the source's own keyframe says about pixel shape.
    statement = source_aspect(ffmpeg, source, index, first_key, start, frame)
    # The x265 option that reproduces it.
    shape_option = x265_aspect(statement)
    # setsar=0 stops FFmpeg passing any pixel shape of its own.
    filters = f'{filters},setsar=0'
    # x265's picture-type file.
    quality = folder / 'run.qp'
    # One line per picture: its number and I for the first picture, P for the rest.
    quality.write_text(''.join(f'{number} {"P" if number else "I"}\n' for number in range(len(times))))
    # The encoder's output file.
    run = folder / 'run.hevc'
    # The encoder's option list is split on colons and read with quoting rules of its own, so a folder name holding a
    # colon, quote or backslash would cut the picture-type file's path short. FFmpeg is therefore started inside the
    # folder and given only the file's plain name, whatever the folder is called (R9).
    # The x265 settings: lossless mode, no extra keyframes, no B-frames, no scene cuts, a single slice, headers repeated, no encoder info message, and the picture-type file by name.
    options = ('lossless=1:keyint=100000:min-keyint=100000:scenecut=0:open-gop=0:bframes=0:wpp=0:slices=1:'
               f'info=0:repeat-headers=1:log-level=error:qpfile={quality.name}'
               + (f':{shape_option}' if shape_option else ''))
    # Decode and encode in one FFmpeg run with libx265 (the veryfast preset, which does not change the exact result in lossless mode), writing a raw HEVC stream (-f hevc). See https://ffmpeg.org/ffmpeg-codecs.html
    _run(_decode(ffmpeg, source, index, seek, filters)
         + ['-frames:v', str(len(times)), '-c:v', 'libx265', '-preset', 'veryfast', '-pix_fmt', pixels,
            '-x265-params', options, '-f', 'hevc', str(run.resolve())], cwd=folder)
    # Copy the source's per-picture data onto the new pictures.
    put = copy_picture_metadata(run, found)
    # Check the copy by reading it back.
    verify_copy(run, put)
    # Find the video stream of the new file.
    written = next(stream for stream in probe(run)['streams'] if stream['codec_type'] == 'video')
    # Compared field by field as the headers state it, never through FFprobe's rounded or container-coloured text.
    # The pixel shape the new file states must equal the source's statement.
    if set(aspect_signals(ffmpeg, run, 0)) != {statement}:
        # Refuse otherwise.
        raise ValueError('The re-compressed pictures differ in sample aspect ratio.')
    # Compare the stream properties listed in SAME.
    for field in SAME:
        # Source and new value.
        old, new = video.get(field), written.get(field)
        # A property that is known and different is a failure.
        if old not in (None, 'unknown') and old != new:
            # Name it in plain words.
            raise ValueError(f'The re-compressed pictures differ in {field.replace("_", " ")}.')
    # Decode the new file and hash each picture.
    listing = _run([ffmpeg, '-nostdin', '-v', 'error', '-noautorotate', '-i', str(run), '-pix_fmt', pixels, '-f',
                    'framemd5', '-'])
    # The hashes must equal the source's exactly (that is what lossless means).
    if [digest for _, digest in picture_hashes(listing)] != wanted:
        # Refuse otherwise.
        raise ValueError('The re-compressed pictures are not identical to the source.')
    # Open the file for appending in binary.
    with run.open('ab') as file:
        # Add the end-of-sequence unit, so a decoder treats the following keyframe as a new start.
        file.write(END_OF_SEQUENCE)
    # Return the file.
    return run
