# Encode and verify in-band captions in copied AVC and HEVC access units.
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# "In-band" (embedded) captions are CEA-608/CEA-708 caption bytes carried inside the video bitstream itself, in
# SEI messages (Supplemental Enhancement Information, side-data NAL units) of H.264 (AVC) or H.265 (HEVC) pictures,
# instead of in a separate subtitle track. Players such as Apple TV and broadcast gear read them from there.
# This module has two jobs. `encode` runs a GStreamer pipeline (via the bundled launcher) that turns subtitle
# files into CEA caption data and inserts it into the video of a Matroska file without re-encoding the pictures.
# `video_signature` and `verify_captions` then prove the insertion was safe: the pictures must be byte-for-byte
# the same as before (apart from the caption SEI), and the caption text and timing must match what the encoder
# produced. It is driven by the caption job in the app; `caption_tracks` supplies the shared path check.
# CEA-608 and CEA-708 are the US closed-caption standards; no link is given for them or for the H.264/H.265 NAL
# and SEI syntax because docs/code-reference-links.md has no entry for them (missing link topics).

"""Write in-band CEA to copied AVC/HEVC and verify the video access units."""
# defaultdict creates a list on first use of a key, used to gather caption bytes per service.
# defaultdict(list) creates an empty list the first time a key is used (https://docs.python.org/3/library/collections.html).
from collections import defaultdict
# Fraction does exact rational arithmetic, so frame rates and times (for example 30000/1001) never pick up
# floating-point rounding errors.
from fractions import Fraction
# hashlib.sha256 fingerprints video payloads so a copy can be proven identical.
import hashlib
# re handles the SEI emulation-prevention bytes and the encoder log lines.
import re
# subprocess runs ffprobe (to list packets) and the GStreamer launcher (to encode).
import subprocess
# tempfile holds ffprobe's error output without risking a full pipe.
import tempfile

# Shared helper module for caption tracks; used here only for its backslash check on file paths.
import caption_tracks


# Per codec: (GStreamer stream-format name, parameter-set NAL types, SEI NAL types).
# H.264: SPS 7 and PPS 8 are the parameter sets, type 6 is SEI. HEVC: VPS 32, SPS 33, PPS 34, and prefix/suffix
# SEI 39 and 40. 'avc' and 'hvc1' mean length-prefixed NAL units with the parameters kept in the codec config.
VIDEO_TYPES = {
    'h264': ('avc', {7, 8}, {6}),
    'hevc': ('hvc1', {32, 33, 34}, {39, 40}),
}
# The frame rates the caption timing code is built for (the common broadcast rates), as exact fractions.
RATES = {Fraction(rate) for rate in ('24000/1001', '24', '25', '30000/1001', '30',
                                     '50', '60000/1001', '60')}
# Header of an ATSC A/53 caption SEI payload: country code 0xB5 (USA), provider 0x0031, the ASCII user identifier
# "GA94", then user_data_type_code 0x03 meaning cc_data follows.
A53_CAPTION = b'\xb5\x00\x31GA94\x03'
# Header of the older DirecTV caption payload (country 0xB5, provider 0x002F, type 0x03). Not supported for
# insertion: it is only detected so the job can refuse instead of mixing two caption systems.
DIRECTV_CAPTION = b'\xb5\x00\x2f\x03'


# Decode the extended numeric fields used in SEI payload headers.
def number(data, offset):
    """Read one SEI header number starting at `offset`; return (value, next offset).

    SEI payload type and size are written as a run of 0xFF bytes (each worth 255) ended by a byte below 255.
    Raises ValueError if the data ends before the final byte."""
    # Running total of the bytes read so far.
    value = 0
    # Stop at the end of the data so a truncated header cannot read past it.
    while offset < len(data):
        # The next header byte.
        part = data[offset]
        # Step past it.
        offset += 1
        # Every byte adds to the value.
        value += part
        # Any byte other than 0xFF ends the number.
        if part != 255:
            # Done: the number and where the next field starts.
            return value, offset
    # Ran out of data while every byte so far was 0xFF.
    raise ValueError('Incomplete video SEI header.')


# Split SEI payloads so embedded caption messages can be checked independently.
def split_sei(unit, header):
    """Generator of (payload type, payload bytes) for each message in one SEI NAL unit.

    `unit` is the whole NAL unit; `header` is its NAL header length (1 byte for H.264, 2 for HEVC). Raises
    ValueError when a message is cut short."""
    # Remove emulation-prevention bytes: inside a NAL unit the encoder inserts 0x03 after two zero bytes so the
    # data never looks like a start code. The look-behind/look-ahead regex deletes only that 0x03 and keeps the
    # bytes around it.
    rbsp = re.sub(rb'(?<=\x00\x00)\x03(?=[\x00-\x03])', b'', unit[header:])
    # Read position inside the cleaned payload.
    offset = 0
    # A lone 0x80 left at the end is the RBSP trailing bits (a stop bit), which marks the end of the messages.
    while offset < len(rbsp) and rbsp[offset:] != b'\x80':
        # Message type (4 means ITU-T T.35 user data, which carries captions), then its size in bytes.
        kind, offset = number(rbsp, offset)
        # The message size, read the same way as the type.
        size, offset = number(rbsp, offset)
        # The declared size must fit in what is left.
        if offset + size > len(rbsp):
            # The SEI message claims more bytes than the packet has: damaged data is refused.
            raise ValueError('Incomplete video SEI message.')
        # Hand the caller this message's type and bytes.
        yield kind, rbsp[offset:offset + size]
        # Move to the next message.
        offset += size


# Read picture NAL units using the stream’s stored length size.
def split_access_unit(packet, codec, length_size):
    """Split one length-prefixed video packet into (parameter sets, retained units, caption bytes).

    `packet` is the Matroska block payload, `codec` is 'h264' or 'hevc', `length_size` is how many bytes each
    NAL length takes (from the decoder configuration). Parameter sets are returned apart so repeated copies
    can be ignored; caption SEI is removed from the retained list so it does not count as a picture change.
    Raises ValueError for a malformed packet, a bad A/53 payload or existing DirecTV caption data."""
    # Which NAL types are parameter sets and which are SEI for this codec (the first item is not needed here).
    _, parameter_types, sei_types = VIDEO_TYPES[codec]
    # parameter_sets: SPS/PPS/VPS units; retained: everything that must be unchanged; caption_data: cc_data triples.
    parameter_sets, retained, caption_data = [], [], []
    # Read position inside the packet.
    offset = 0
    # Walk the NAL units one by one.
    while offset < len(packet):
        # Each unit starts with its byte length as a big-endian integer.
        size = int.from_bytes(packet[offset:offset + length_size], 'big')
        # Step past the length field.
        offset += length_size
        # A zero size or one running past the packet means the data is not a valid access unit.
        if size == 0 or offset + size > len(packet):
            # Refuse the access unit rather than guess where units end.
            raise ValueError('Invalid length-prefixed video access unit.')
        # The NAL unit itself, header included.
        unit = packet[offset:offset + size]
        # Step past it.
        offset += size
        # NAL header length: 1 byte in H.264, 2 bytes in HEVC.
        header = 1 if codec == 'h264' else 2
        # NAL unit type: low 5 bits of byte 0 in H.264; bits 1-6 of byte 0 in HEVC.
        kind = unit[0] & 31 if codec == 'h264' else (unit[0] >> 1) & 63
        # A parameter set: keep it separately.
        if kind in parameter_types:
            # Keep the unit in the parameter-set list.
            parameter_sets.append(unit)
        # An SEI unit: look at each message inside it.
        elif kind in sei_types:
            # Message type 4 is registered user data (T.35), where caption data lives.
            for message, content in split_sei(unit, header):
                # ATSC A/53 captions: this is the data to collect.
                if message == 4 and content.startswith(A53_CAPTION):
                    # Byte 8 is the flags byte; its low 5 bits are the number of caption triples (cc_count).
                    count = content[8] & 31 if len(content) >= 11 else 0
                    # Each triple is 3 bytes, starting at byte 10 (after the flags and one reserved byte).
                    if not count or len(content) < 11 + 3 * count:
                        # Too short for the triples it claims.
                        raise ValueError('Invalid A/53 caption payload.')
                    # Keep just the cc_data triples.
                    caption_data.append(content[10:10 + 3 * count])
                # DirecTV-style captions cannot be merged safely with new ones, so refuse.
                elif message == 4 and content.startswith(DIRECTV_CAPTION):
                    # Refuse: merging with these captions could damage them.
                    raise ValueError('Existing DirecTV caption data prevents safe CEA insertion.')
                # Any other SEI message is picture data that must survive unchanged; keep its NAL header too.
                else:
                    # Keep this message untouched: NAL header, SEI message type and payload.
                    retained.append((unit[:header], message, content))
        # Any other unit (slices, delimiters) is kept whole for the comparison.
        else:
            # Keep the whole unit.
            retained.append(unit)
    # The three groups the caller compares or hashes.
    return parameter_sets, retained, caption_data


# Read one declared block and reject a truncated input.
def read_block(file, position, size, digest):
    """Return the `size` payload bytes of the Matroska block at file offset `position`, checked against `digest`.

    `digest` is ffprobe's data_hash text ('SHA256:' plus hex). Raises ValueError if the position is not a block,
    the block is laced, the file is short, or the hash does not match."""
    # Go to the start of the block, as reported by ffprobe.
    file.seek(position)
    # The first byte holds the track number as an EBML variable-length integer (RFC 8794).
    first = file.read(1)
    # No byte, or a zero byte (not a valid length marker), means the position is wrong.
    if not first or not first[0]:
        # No valid size marker where a block should start.
        raise ValueError('Could not locate a Matroska video block.')
    # The leading zero bits of the first byte give the integer's length: 0x80..0xFF is 1 byte, 0x40.. is 2, etc.
    track_width = 9 - first[0].bit_length()
    # Read the rest of the track number, the 2-byte relative timestamp and the 1-byte flags.
    header = file.read(track_width + 2)
    # Short read, or the lacing bits (0x06 of the flags byte) set: several frames share the block, and this code
    # only handles one frame per block.
    if len(header) != track_width + 2 or header[-1] & 6:
        # Lacing packs several frames in one block; only unlaced blocks are supported.
        raise ValueError('Embedded CEA requires unlaced Matroska video blocks.')
    # The frame data that follows the block header.
    packet = file.read(size)
    # Reject a truncated file, or any difference from the hash ffprobe computed (guards against a wrong offset).
    if len(packet) != size or hashlib.sha256(packet).hexdigest() != digest.removeprefix('SHA256:').lower():
        # The bytes read do not match what ffprobe hashed: the offset is wrong.
        raise ValueError('Could not verify the Matroska video packet payload.')
    # The verified frame data.
    return packet


# Recover the codec parameter sets used to verify copied video.
def configuration_parameter_sets(codec, extradata):
    """Set of parameter-set NAL units stored in the decoder configuration record (avcC or hvcC) `extradata`.

    Needed so that repeats of these units inside packets can be ignored when comparing pictures. Raises
    ValueError when the record is cut short."""
    # Consume only complete NAL units and reject an access unit that ends in a partial payload.
    def take_units(offset, count, selected, output):
        """Read `count` units (2-byte length then data) from `offset`; add them to `output` when `selected`;
        return the offset after them."""
        # One pass per unit.
        for _ in range(count):
            # 2-byte big-endian length in the configuration record.
            size = int.from_bytes(extradata[offset:offset + 2], 'big')
            # Step past the length.
            offset += 2
            # Zero size, or a unit that runs past the record, is invalid.
            if not size or offset + size > len(extradata):
                # A unit that does not fit in the configuration record.
                raise ValueError('Incomplete video decoder configuration.')
            # Only some groups (HEVC parameter-set arrays) are wanted.
            if selected:
                # Remember the unit (a set removes duplicates).
                output.add(extradata[offset:offset + size])
            # Step past the unit.
            offset += size
        # Where the next group starts.
        return offset

    # Collected parameter sets.
    result = set()
    # AVC configuration record (avcC).
    if codec == 'h264':
        # Byte 5 low 5 bits: number of SPS; they start at byte 6.
        offset = take_units(6, extradata[5] & 31, True, result)
        # The byte after the SPS list is the PPS count; PPS units follow it.
        take_units(offset + 1, extradata[offset], True, result)
    # HEVC configuration record (hvcC).
    else:
        # The fixed header is 22 bytes; byte 22 is the number of NAL arrays; arrays start at byte 23.
        offset = 23
        # One pass per array of NAL units of one type.
        for _ in range(extradata[22]):
            # Low 6 bits of the first byte: the NAL type for the whole array.
            kind = extradata[offset] & 63
            # Next two bytes: how many units are in the array.
            count = int.from_bytes(extradata[offset + 1:offset + 3], 'big')
            # Keep only VPS/SPS/PPS arrays; other arrays (SEI) are skipped but still stepped over.
            offset = take_units(offset + 3, count, kind in VIDEO_TYPES[codec][1], result)
    # All parameter sets from the configuration.
    return result


# Compare picture payloads independently of caption SEI changes.
def video_signature(ffprobe, path, index, codec, extradata):
    """Return (picture digest, caption timing digest, caption packets) for video stream `index` of `path`.

    The picture digest covers timing, changed parameter sets and every non-caption NAL unit, so it is equal for
    the source and the captioned copy exactly when only captions changed. `caption_packets` is a list of
    (presentation time, cc_data bytes) in display order. Raises ValueError for unusable data and RuntimeError if
    ffprobe fails. Side effect: runs ffprobe and reads `path`."""
    # Where the NAL length-size byte sits in the configuration record: byte 4 (avcC) or byte 21 (hvcC).
    offset = 4 if codec == 'h264' else 21
    # The record must be long enough and begin with configurationVersion 1.
    if len(extradata) <= offset + 1 or extradata[0] != 1:
        # Not an AVC or HEVC configuration record.
        raise ValueError('Embedded CEA requires an AVC or HEVC configuration record.')
    # The low 2 bits hold (length size minus 1), so add one.
    length_size = (extradata[offset] & 3) + 1
    # Parameter sets that are already in the configuration.
    configured = configuration_parameter_sets(codec, extradata)
    # Running hash of everything that must not change.
    picture = hashlib.sha256()
    # Running hash of caption data with its timing.
    caption_timing = hashlib.sha256()
    # (presentation time, bytes) for every packet that carries captions.
    caption_packets = []
    # Number of video packets checked.
    count = 0
    # ffprobe lists every packet of the stream with its file position, size and a SHA-256 of its data; the
    # compact format gives one 'key=value|key=value' line per packet.
    command = (ffprobe, '-v', 'error', '-select_streams', str(index), '-show_packets',
               '-show_entries', 'packet=pts_time,dts_time,duration_time,pos,size,data_hash',
               '-show_data_hash', 'sha256', '-of', 'compact=p=0', str(path))
    # Open the media for random access, and a temporary file to collect ffprobe's errors (a pipe could fill up
    # and block while we read stdout).
    with path.open('rb') as media, tempfile.TemporaryFile(mode='w+t') as errors:
        # Start ffprobe and read its output line by line; the with-statement waits for and closes the process.
        with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=errors, text=True) as process:
            # One line per packet.
            for line in process.stdout:
                # Turn 'a=1|b=2' into a dict, ignoring fragments without '='.
                packet = dict(field.split('=', 1) for field in line.strip().split('|') if '=' in field)
                # Lines without a hash (such as side-data summaries) are not packets to check.
                if 'data_hash' not in packet:
                    # Skip lines that are not packets.
                    continue
                # Read the real bytes from the file and check them against ffprobe's hash.
                raw = read_block(media, int(packet['pos']), int(packet['size']), packet['data_hash'])
                # Split the packet into parameter sets, kept units and caption data.
                parameters, kept, cc = split_access_unit(raw, codec, length_size)
                # The packet's timing fields; any may be missing ('N/A' text or None).
                timing = tuple(packet.get(key) for key in ('pts_time', 'dts_time', 'duration_time'))
                # Parsers may repeat the unchanged configuration at an
                # access point. All other parameter sets and SEI stay checked.
                changed_parameters = [unit for unit in parameters if unit not in configured]
                # repr() gives a stable text of the tuple; hashing it makes the digest depend on timing, any
                # new parameter sets, and every kept unit, but not on caption SEI.
                picture.update(repr((timing, changed_parameters, kept)).encode('ascii'))
                # A packet with captions.
                if cc:
                    # Hash the caption bytes with their timing, to compare caption placement later.
                    caption_timing.update(repr((timing, cc)).encode('ascii'))
                    # Captions need a presentation time to be ordered.
                    if timing[0] in (None, 'N/A'):
                        # Refuse: without a time the caption cannot be placed.
                        raise ValueError('An embedded caption packet is missing its presentation time.')
                    # Keep the time as an exact fraction with the joined cc_data triples.
                    caption_packets.append((Fraction(timing[0]), b''.join(cc)))
                # One more packet checked.
                count += 1
            # Wait for ffprobe to finish; a non-zero exit code is a failure.
            if process.wait():
                # Rewind the error file to read what ffprobe said.
                errors.seek(0)
                # Include what ffprobe printed so the person sees why.
                raise RuntimeError(f'Could not inspect embedded video captions. {errors.read().strip()}')
    # An empty stream cannot be verified.
    if not count:
        # No packets were seen at all.
        raise ValueError('No video packets could be checked for embedded captions.')
    # Caption encoders run in display order. Video packets with B frames are
    # read in decode order, so assemble DTVCC services by their PTS.
    ordered = sorted(caption_packets, key=lambda packet: packet[0])
    # The two digests and the display-ordered caption packets.
    return picture.digest(), caption_timing.digest(), ordered


# Splits caption data into its separate streams (608 fields and 708 services), keeping each byte's time.
def caption_events(buffers):
    """Parse meaningful 608 fields and DTVCC service bytes in display order.

    `buffers` is an iterable of (time, cc_data bytes), each a list of 3-byte triples. Returns a dict keyed by
    (608, field) or (708, service number), each holding a list of (time, byte). Raises ValueError for a
    truncated or unstarted CEA-708 packet or a bad service block."""
    # Key -> list of (time, byte); defaultdict(list) starts a new list on first use.
    events = defaultdict(list)
    # Bytes of the CEA-708 (DTVCC) packet being assembled; a packet may span several triples and buffers.
    pending = bytearray()
    # Number of bytes the current packet is declared to contain.
    expected = 0
    # Go through each buffer in display order.
    for time, data in buffers:
        # A cc_data buffer is whole triples only.
        if len(data) % 3:
            # A cc_data buffer must be whole 3-byte triples.
            raise ValueError('Incomplete CEA caption data.')
        # Step through the triples.
        for offset in range(0, len(data), 3):
            # Triple = flags byte (cc_valid bit 2, cc_type bits 0-1) and two data bytes.
            header, first, second = data[offset:offset + 3]
            # cc_valid not set: filler, ignore.
            if not header & 4:
                # Ignore invalid triples.
                continue
            # cc_type: 0 and 1 are CEA-608 field 1 and 2, 2 is a DTVCC continuation, 3 starts a DTVCC packet.
            kind = header & 3
            # CEA-608 data.
            if kind < 2:
                # Skip the idle pairs (0x80 0x80 is parity-marked null; 0 0 is empty) so only real text counts.
                if (first, second) not in {(0x80, 0x80), (0, 0)}:
                    # Record both bytes of the CEA-608 pair with their time, under (608, field).
                    events[608, kind].extend(((time, first), (time, second)))
                # A 608 triple is complete; go to the next one.
                continue
            # Start of a CEA-708 packet.
            if kind == 3:
                # A new packet while the old is unfinished means the old was cut short.
                if pending:
                    # The earlier CEA-708 packet never finished.
                    raise ValueError('An embedded CEA-708 packet was truncated.')
                # The packet header byte's low 6 bits give the size in 2-byte units (0 means 64), and the
                # header byte itself is not counted; so the data after it is 2*size - 1 bytes.
                expected = 2 * ((first & 63) or 64) - 1
                # `second` is the first data byte after the header.
                pending.append(second)
            # A continuation triple, valid only inside a started packet.
            elif pending:
                # Add the two bytes to the open packet.
                pending.extend((first, second))
            # A continuation with no start: damaged stream.
            else:
                # No packet is open for this continuation.
                raise ValueError('An embedded CEA-708 packet has no start.')
            # The packet is complete once its declared length has arrived.
            if len(pending) == expected:
                # Read the service blocks inside the packet.
                index = 0
                # Read the service blocks in order until the packet is used up.
                while index < len(pending):
                    # Block header: service number in the top 3 bits, block size in the low 5.
                    block = pending[index]
                    # Step past the block header byte.
                    index += 1
                    # Split the header: top 3 bits are the service number, low 5 bits the block size.
                    service, size = block >> 5, block & 31
                    # Service 7 would be an extended header (not supported here); also reject a block that
                    # overruns the packet.
                    if service == 7 or index + size > len(pending):
                        # Service 7 is reserved here (an extended header), or the block overruns the packet.
                        raise ValueError('Unexpected CEA-708 service block.')
                    # Service 0 or an empty block is padding; real ones keep every byte with its time.
                    if service and size:
                        # Record every byte of the block with its time under (708, service).
                        events[708, service].extend((time, value) for value in pending[index:index + size])
                    # Skip this block's data.
                    index += size
                # Ready for the next packet.
                pending.clear()
    # A packet still open at the end was truncated.
    if pending:
        # The stream ended with an unfinished packet.
        raise ValueError('An embedded CEA-708 packet was truncated.')
    # Everything by stream.
    return events


# Reads the encoder's raw caption buffers together with the times it printed for them.
def reference_packets(reference):
    """Pair the encoder's raw buffers with the timestamps printed by identity.

    `reference` is the raw caption buffer file the pipeline wrote; a sibling `.clock` file holds the log of the
    `identity` element, one line per buffer with its size and PTS. Yields (time in seconds as a Fraction,
    payload bytes). Raises ValueError if the two files do not line up."""
    # Matches a log line like '... last-message = chain ... (20 bytes, ... pts: 0:00:01.500000000, ...'.
    line_format = re.compile(r'caption_clock: last-message = chain .*?\((\d+) bytes, .*?pts: (\d+):(\d+):(\d+\.\d+),')
    # Open the buffers (binary) and the log (text); both close when the block ends.
    with reference.open('rb') as data, reference.with_suffix('.clock').open(encoding='utf-8') as clock:
        # Read the log line by line.
        for line in clock:
            # Walrus operator: search and test in one step; skip lines that are not buffer reports.
            if match := line_format.search(line):
                # Pieces of the line: byte size and h:m:s of the presentation time.
                size, hours, minutes, seconds = match.groups()
                # Take that many bytes from the buffer file.
                payload = data.read(int(size))
                # Too few bytes: the log and buffers disagree.
                if len(payload) != int(size):
                    # The caption clock log and the caption buffers disagree.
                    raise ValueError('The generated caption clock does not match the caption buffers.')
                # Seconds go through Fraction from text so there is no float rounding.
                yield int(hours) * 3600 + int(minutes) * 60 + Fraction(seconds), payload
        # Bytes left over with no log line means timestamps are missing.
        if data.read(1):
            # There are bytes with no log line.
            raise ValueError('The generated caption buffers are missing timestamps.')


# Verify inserted services and bound their timing against the encoder reference.
def verify_captions(reference, inserted, rate, expected):
    """Check the captions found in the output against what the encoder produced.

    `reference`: the raw buffer file from `encode`; `inserted`: (time, cc_data) packets read back from the
    output (from `video_signature`); `rate`: the frame rate as a Fraction; `expected`: the set of
    (608/708, service) keys that must be present. Returns the largest timing shift seen, in seconds. Raises
    ValueError when a service is missing or extra, its bytes changed, or its timing moved more than the limit."""
    # Caption data the encoder made, parsed the same way as the output.
    generated = caption_events(reference_packets(reference))
    # Caption data actually found in the video.
    actual = caption_events(inserted)
    # Both sides must hold exactly the services that were asked for.
    if set(generated) != expected or set(actual) != expected:
        # A requested caption service is missing from one side.
        raise ValueError('One or more requested CEA services could not be verified.')
    # The combiner and parser can realign captions across reordered
    # pictures. Bound the insertion shift independently of text encoding.
    # The limit is six frame times plus a millisecond, but never more than a quarter of a second.
    tolerance = min(Fraction(1, 4), 6 / rate + Fraction(1, 1000))
    # Largest shift so far.
    maximum = 0
    # Check each service in a fixed order so error messages are repeatable.
    for key in sorted(expected):
        # Lists of (time, byte) from the encoder (old) and from the output (new).
        old, new = generated[key], actual[key]
        # The text bytes must be identical; only their timing may move.
        if bytes(value for _, value in old) != bytes(value for _, value in new):
            # Report which caption standard (608 or 708) changed.
            raise ValueError(f'CEA-{key[0]} service data changed during insertion.')
        # The biggest difference between matching bytes' times (zip pairs them in order).
        drift = max(abs(before - after) for (before, _), (after, _) in zip(old, new))
        # Track the worst across services.
        maximum = max(maximum, drift)
        # Beyond the limit, captions would visibly appear early or late.
        if drift > tolerance:
            # Report which standard drifted too far in time.
            raise ValueError(f'CEA-{key[0]} service timing changed during insertion '
                             f'(maximum {float(drift):.3f}s, limit {float(tolerance):.3f}s).')
    # Largest drift, for the caller to report.
    return maximum


# Generate in-band caption payloads for the requested format and source tracks.
def encode(launcher, video, inputs, output, reference, codec, rate, formats, extradata):
    """Run the GStreamer pipeline that inserts CEA captions into `video` and writes Matroska to `output`.

    `launcher`: path to the gst-launch style program; `inputs`: subtitle files (the first two may become
    608 channels, each becomes a 708 service); `reference`: where the raw caption buffers are saved for
    `verify_captions` (the pipeline log goes beside it with a `.clock` suffix); `codec`: 'h264' or 'hevc';
    `rate`: Fraction frame rate; `formats`: set containing 608 and/or 708; `extradata`: the decoder
    configuration to restore on the output. Raises RuntimeError if the pipeline fails or leaves a file missing,
    and (through caption_tracks) if a path contains a backslash. Side effects: starts a process (15 minute
    limit), writes `output`, `reference` and the `.clock` file."""
    # A backslash in a path would be taken as an escape by the pipeline description, so refuse it up front.
    caption_tracks.refuse_backslash(video, *inputs, output, reference)
    # GStreamer element prefix: its H.265 elements are named h265, not hevc.
    parser = 'h264' if codec == 'h264' else 'h265'
    # The frame rate as the 'n/d' text GStreamer caps use.
    rate = f'{rate.numerator}/{rate.denominator}'
    # Caps describing the CEA-708 cc_data byte stream at this frame rate.
    caps = f'closedcaption/x-cea-708,format=cc_data,framerate={rate}'
    # The pipeline, as launcher arguments: read the Matroska video, parse, insert captions at the combiner,
    # re-parse, restore the original codec_data, mux to Matroska and write the output. Then a second chain
    # (cea708mux) builds the caption stream that feeds the combiner. -v makes elements print messages.
    command = [str(launcher), '-v', 'filesrc', f'location={video}', '!', 'matroskademux', '!',
               f'{parser}parse', '!', f'video/x-{parser},alignment=au,stream-format={VIDEO_TYPES[codec][0]},framerate={rate}',
               '!', 'queue', '!', 'cccombiner', 'name=combine', 'schedule=false', '!', f'{parser}ccinserter',
               'remove-caption-meta=true', 'caption-meta-order=display', '!', f'{parser}parse', '!',
               'capssetter', f'caps=video/x-{parser},codec_data=(buffer){extradata.hex()}', '!',
               'matroskamux', '!', 'filesink', f'location={output}',
               'cea708mux', 'name=mux', '!', caps]
    # If 708 was not asked for, convert the stream down to CEA-608 (S334-1A) and back so only 608 data remains.
    if 708 not in formats:
        # Append a down-conversion to CEA-608 and back to cc_data (GStreamer ccconverter elements).
        command += ['!', 'ccconverter', '!', f'closedcaption/x-cea-608,format=s334-1a,framerate={rate}',
                    '!', 'ccconverter', '!', caps]
    # Name the stream with `identity` so its log lines (buffer sizes and times) can be read back; tee sends the
    # captions both to the combiner and to the reference file.
    command += ['!', 'identity', 'name=caption_clock', 'silent=false', '!', 'tee', 'name=encoded', 'encoded.', '!', 'queue', '!', 'combine.caption',
                'encoded.', '!', 'queue', '!', 'filesink', f'location={reference}']
    # One input chain per subtitle file.
    for index, source in enumerate(inputs):
        # For 608, the first two inputs take channels 1 and 3 (CC1 and CC3); others get 0 meaning none.
        legacy = (1, 3)[index] if 608 in formats and index < 2 else 0
        # Parse the subtitle file, convert it to timed CEA-708 (pop-on style), name its 708 service by position
        # (1-based) and feed it to the muxer's numbered input pad.
        command += ['filesrc', f'location={source}', '!', 'subparse', '!', 'tttocea708', 'mode=pop-on',
                    f'service-number={index + 1}', f'cea608-channel={legacy}', '!', caps, '!', 'queue',
                    '!', f'mux.sink_{index}']
    # The .clock file receives stdout, which is where -v messages go; it is read back by reference_packets.
    with reference.with_suffix('.clock').open('w', encoding='utf-8') as clock:
        # Run to completion with a 15 minute (900 s) timeout; stderr is captured for the error message.
        result = subprocess.run(command, stdout=clock, stderr=subprocess.PIPE, text=True, timeout=900)
    # Failure if the process failed or either output file is missing.
    if result.returncode or not output.is_file() or not reference.is_file():
        # Include the error text of the failed process.
        raise RuntimeError(f'Embedded CEA encoding failed. {result.stderr.strip()}')
