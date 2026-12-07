# Find the places where one transport stream file holds two recordings, and cut it there.
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# This module is pure Python with no ffmpeg dependency: it reads the raw MPEG transport stream (ISO/IEC 13818-1,
# the 188-byte packet format used by broadcast TV recordings, .ts and .m2ts files) directly through a memory map.
# It is used before a remux or copy so that a file that is really two recordings glued together can be split
# into one file per recording, rather than letting FFmpeg mix them up. Entry points: `find_cuts(path)` returns
# the cut positions, and `write_parts(path, folder, found)` writes the pieces. `scan` does the single pass over
# the packets, and the helper functions below it decode the pieces of the format (PES time stamps, programme
# tables) that the decision needs. No link is given for the transport stream standard because
# docs/code-reference-links.md has no entry for ISO/IEC 13818-1 or the PES/PSI tables (missing link topic).

"""A recorder or `cat` can join two recordings end to end, or a broadcaster can change the programme table in
the middle of one. FFmpeg then mixes the parts: timestamps restart, tracks are counted twice, and a copy stops
at the first "corrupt input packet" (metadata-and-formats C.1, C.4).

A cut is made only at a packet boundary, so that the parts together hold every packet once and in order. Two
signs make a cut:

- the continuity counters of several packets break and the sound's timestamps then jump back (or more than two
  seconds ahead). A break with no jump is damage, which `plain_copy` copies as received (P28);
- the list of tracks in a programme table changes.
"""
# mmap lets us index the whole file like a bytes object without reading it all into memory.
import mmap
# Path builds the output part names (stem and suffix) without string slicing.
from pathlib import Path

# Every transport packet starts with this sync byte (0x47, the letter G); it is how packets are lined up.
SYNC = 0x47
# PIDs (packet identifiers) that carry programme tables rather than media: PAT (0x00), and the DVB/ATSC service
# tables (0x10 NIT, 0x11 SDT/BAT, 0x12 EIT, 0x14 TDT/TOT). back_up uses them to keep a cut before a table group.
PSI_PIDS = {0x00, 0x10, 0x11, 0x12, 0x14}
# Time stamps are 33 bits long and tick at 90 kHz, so they wrap after 2**33 ticks (about 26.5 hours).
CLOCK = 1 << 33
# Sound timestamps only go forward, in small steps. More than this ahead, or any step back, is a new recording.
# 2 * 90000 ticks of the 90 kHz clock is two seconds.
SOUND_AHEAD = 2 * 90000
# Picture timestamps may be a little out of order (B-frames), so they need a wider margin.
# Back by up to one second and ahead by up to three seconds are still treated as one recording.
PICTURE_BACK, PICTURE_AHEAD = -90000, 3 * 90000
# Breaks this close together (in packets) belong to the same join.
# One real join breaks the counter on many PIDs within a few packets; this merges them into one cut candidate.
CLUSTER = 600


# Detects whether the data is a transport stream and which packet layout it uses.
def packet_layout(data):
    """(packet size, offset of the sync byte) or None when the file is not a transport stream.

    188 bytes is the plain transport stream; 192 bytes is the Blu-ray/AVCHD (.m2ts) form, which puts a 4-byte
    timecode in front of each packet so the sync byte sits at offset 4. Four sync bytes in a row at the exact
    spacing is the test, so a random file is very unlikely to pass it."""
    # Try the plain layout first, then the 192-byte layout with its 4-byte prefix.
    for size, offset in ((188, 0), (192, 4)):
        # Needs at least four packets of data, and a sync byte at the start of each of the first four.
        if len(data) >= offset + 4 * size and all(data[offset + size * n] == SYNC for n in range(4)):
            # This layout matches, so report the packet size and where the sync byte sits.
            return size, offset
    # Neither layout matched: not a transport stream.
    return None


# Reads the 33-bit presentation time stamp out of a PES packet header.
def read_stamp(payload):
    """The presentation time of a PES packet that starts at the first byte of `payload`, or None."""
    # A PES header is at least 14 bytes with a time stamp, and always begins with the start code 00 00 01.
    if len(payload) < 14 or payload[0:3] != b'\x00\x00\x01':
        # Too short or not a PES start: there is no time stamp to read.
        return None
    # Byte 3 is the stream id, which says what kind of data follows.
    stream = payload[3]
    # Accept video (E0-EF), audio (C0-DF) and private streams BD/FD (AC-3, DTS and similar) only, and require
    # the PTS flag (top bit of byte 7). Other stream ids (padding, tables) have no usable time.
    if not (0xE0 <= stream <= 0xEF or 0xC0 <= stream <= 0xDF or stream in {0xBD, 0xFD}) or not payload[7] & 0x80:
        # Not a stream we use, or no presentation time present.
        return None
    # The five bytes at 9..13 hold the 33-bit PTS, split in pieces with marker bits between them.
    b = payload[9:14]
    # Re-assemble the 33 bits: 3 bits, then 8, 7, 8 and 7 bits, dropping the marker bit in each byte's low end.
    return ((b[0] >> 1) & 7) << 30 | b[1] << 22 | (b[2] >> 1) << 15 | b[3] << 7 | b[4] >> 1


# What a programme table says each stream carries (#178 S3). Subtitles, teletext and data carry sparse times that
# are no sign of a splice, so only sound and picture are used.
# MPEG stream_type values for sound: MPEG-1/2 audio, AAC (ADTS 0x0F, LATM 0x11), and the common Blu-ray and ATSC
# types (AC-3, DTS, Dolby TrueHD, E-AC-3 and others in the 0x80 to 0x8A range).
AUDIO_TYPES = {0x03, 0x04, 0x0F, 0x11, 0x80, 0x81, 0x82, 0x83, 0x84, 0x85, 0x86, 0x87, 0x8A, 0xA1, 0xA2}
# stream_type values for picture: MPEG-1/2 video, MPEG-4 part 2, H.264 (0x1B), HEVC (0x24), and other video types.
VIDEO_TYPES = {0x01, 0x02, 0x10, 0x1B, 0x20, 0x24, 0x27, 0x42, 0xD1, 0xEA}
# Descriptors that make private data (type 0x06) sound: AC-3, E-AC-3, DTS, AAC, and DTS-HD.
# These are DVB descriptor tags (0x6A AC-3, 0x7A E-AC-3, 0x7B DTS, 0x7C AAC, 0x7F extension).
AUDIO_DESCRIPTORS = {0x6A, 0x7A, 0x7B, 0x7C, 0x7F}


# Classifies one track from its programme map entry.
def kind_of(stream_type, descriptors):
    """'audio', 'video' or 'other' for a stream of a programme map.

    `stream_type` is the one-byte type from the map; `descriptors` is the raw bytes of that stream's descriptor
    loop, needed because type 0x06 (private PES data) is used for both subtitles and DVB audio."""
    # A known audio stream type needs no further look.
    if stream_type in AUDIO_TYPES:
        # Report it as sound.
        return 'audio'
    # A known picture stream type is picture.
    if stream_type in VIDEO_TYPES:
        # Report it as picture.
        return 'video'
    # Private data: only the descriptors can say whether it is sound or (for example) subtitles.
    if stream_type == 0x06:
        # Walk the descriptor loop; each descriptor is tag byte, length byte, then that many bytes.
        place = 0
        # Stop when there is no room left for another tag and length pair.
        while place + 2 <= len(descriptors):
            # An audio descriptor tag means this private stream is sound.
            if descriptors[place] in AUDIO_DESCRIPTORS:
                # Report it as sound.
                return 'audio'
            # Skip this descriptor: 2 header bytes plus its length byte value.
            place += 2 + descriptors[place + 1]
    # Subtitles, teletext, data and unknown types are ignored for splice detection.
    return 'other'


# Decides whether the step between two time stamps is a restart rather than normal progress.
def jump(before, after, sound):
    """True when `after` follows `before` by more than a recording would allow (sound is strict, picture looser).

    The arithmetic is modulo 2**33 so that a normal clock wrap (end of the 33-bit counter) is not a jump."""
    # Difference taken modulo the clock size so a wrap-around shows as a small positive step.
    step = (after - before) % CLOCK
    # Treat steps more than half a clock as negative (the time went backwards).
    if step > CLOCK // 2:
        # Convert the large positive remainder to the equivalent negative step.
        step -= CLOCK
    # Sound is judged strictly.
    if sound:
        # No movement or going back, or more than two seconds ahead, is a jump.
        return step <= 0 or step > SOUND_AHEAD
    # Picture: allow a little reordering back (B-frames) and a longer gap ahead.
    return step < PICTURE_BACK or step > PICTURE_AHEAD


# One pass over every packet to collect everything the cut decision needs.
def scan(data):
    """Read every packet once. Return (size, offset, breaks, stamps, tables).

    breaks: packet numbers where a continuity counter broke; stamps: pid -> [(packet, time, is sound)];
    tables: [(packet, pmt pid, tracks)] for every programme map section seen in one packet; the last item
    lists each programme association section as (packet, the programme map pids it names).

    NOTE: the tuple actually returned has seven items (size, offset, breaks, stamps, tables, pmt_pids, tables_of);
    the text above names five and is out of date. Returns None when `data` is not a transport stream."""
    # Work out the packet size and sync offset; give up if the data is not a transport stream.
    layout = packet_layout(data)
    # No layout means no transport stream.
    if layout is None:
        # Tell the caller there is nothing to scan.
        return None
    # Unpack the layout into packet size and sync byte offset.
    size, offset = layout
    # Whole packets in the file; a trailing partial packet is ignored.
    count = len(data) // size
    # last: last continuity counter per PID; breaks: packet numbers with a broken counter; stamps: time stamps
    # per PID; tables: programme maps seen; pmt_pids: PIDs the PAT says carry programme maps; tables_of: the
    # sets of programme map PIDs listed by each PAT.
    last, breaks, stamps, tables, pmt_pids, tables_of = {}, [], {}, [], set(), []
    # kinds: PID -> 'audio', 'video' or 'other', filled in from programme maps as they are met.
    kinds = {}
    # Visit every packet in order; the packet number is its position and is what cuts are expressed in.
    for number in range(count):
        # Byte position of this packet's sync byte.
        at = number * size + offset
        # Lost sync: skip the packet rather than read garbage.
        if data[at] != SYNC:
            # Move on to the next packet.
            continue
        # The 13-bit PID is the low 5 bits of byte 1 followed by all of byte 2.
        pid = (data[at + 1] & 0x1F) << 8 | data[at + 2]
        # PID 0x1FFF is the null packet used as padding; it has no counter or content.
        if pid == 0x1FFF:
            # Skip padding.
            continue
        # Byte 3 holds: adaptation field control (bits 5-4), continuity counter (bits 3-0). Byte 1 bit 6 is the
        # payload-unit-start flag (a PES packet or table section begins here).
        control, counter, start = data[at + 3] >> 4 & 3, data[at + 3] & 15, bool(data[at + 1] & 0x40)
        # The payload normally begins right after the 4-byte header.
        payload_at = at + 4
        # Set when the sender flags a legitimate counter discontinuity.
        discontinuous = False
        # Control bit 1 means an adaptation field is present before the payload.
        if control & 2:
            # First byte of the adaptation field is its length.
            length = data[at + 4]
            # The discontinuity indicator is the top bit of the adaptation flags byte; it needs length > 0.
            discontinuous = length > 0 and bool(data[at + 5] & 0x80)
            # Skip the length byte and the adaptation field to reach the payload.
            payload_at += 1 + length
        # Control bit 0 means a payload is present; without it the counter does not advance.
        if not control & 1:
            # Remember the counter and move on; nothing to check or read.
            last[pid] = counter
            # Go to the next packet.
            continue
        # A break is a counter that neither repeats (a legal duplicate) nor goes up by one (mod 16), unless
        # the packet flagged the discontinuity itself.
        if pid in last and not discontinuous and counter != last[pid] and counter != (last[pid] + 1) & 15:
            # Record where the counter broke.
            breaks.append(number)
        # Remember this packet's counter for the next one on the same PID.
        last[pid] = counter
        # End of the 188-byte transport packet content (the 4-byte prefix of the 192 layout is before `at`).
        end = at + 188
        # Only a packet that starts a PES packet or table section, and has payload bytes, is of interest.
        if not start or payload_at >= end:
            # Continuation packets carry no header to read.
            continue
        # The payload bytes of this packet.
        payload = data[payload_at:end]
        # PID 0 is the programme association table; known programme map PIDs carry the track lists.
        if pid == 0 or pid in pmt_pids:
            # The first payload byte is the pointer field; the table section starts after that many bytes.
            section = payload[1 + payload[0]:]
            # Shorter than the fixed header plus checksum: incomplete section, ignore.
            if len(section) < 12:
                # Skip it.
                continue
            # 12-bit section_length: bytes following the length field, including the 4-byte CRC.
            length = (section[1] & 15) << 8 | section[2]
            # Programme association table (table id 0): lists programme numbers and their map PIDs.
            if pid == 0 and section[0] == 0:
                # PIDs named by this table.
                listed = set()
                # Entries are 4 bytes each starting at byte 8, up to the CRC; bounded by what is in the packet.
                for entry in range(8, min(3 + length - 4, len(section) - 3), 4):
                    # Programme number 0 means the network PID, not a programme map, so skip it.
                    if section[entry] << 8 | section[entry + 1]:
                        # Add the 13-bit PID of this programme map.
                        listed.add((section[entry + 2] & 0x1F) << 8 | section[entry + 3])
                # Remember these PIDs so later packets on them are read as programme maps.
                pmt_pids |= listed
                # Keep the set at this packet number so changes between tables can be found later.
                tables_of.append((number, frozenset(listed)))
            # Programme map table (table id 2), complete within this one packet.
            elif section[0] == 2 and 3 + length <= len(section):
                # program_info_length: bytes of programme-level descriptors before the track list.
                info = (section[10] & 15) << 8 | section[11]
                # tracks: (stream type, PID) pairs; place: read position, starting after the descriptors.
                tracks, place = [], 12 + info
                # Each track entry is 5 bytes plus its descriptors; stop before the 4-byte CRC.
                while place + 5 <= 3 + length - 4:
                    # Store the stream type and the 13-bit elementary PID.
                    tracks.append((section[place], (section[place + 1] & 0x1F) << 8 | section[place + 2]))
                    # ES_info_length: size of this track's descriptor loop.
                    descriptors = ((section[place + 3] & 15) << 8 | section[place + 4])
                    # Classify the track as audio, video or other, using its type and descriptors.
                    kinds[tracks[-1][1]] = kind_of(section[place], section[place + 5:place + 5 + descriptors])
                    # Advance to the next track entry.
                    place += 5 + descriptors
                # Keep the sorted track list so two maps compare equal whatever the order of entries.
                tables.append((number, pid, tuple(sorted(tracks))))
            # A table packet carries no media time stamp; go to the next packet.
            continue
        # Try to read a presentation time from this packet's PES header.
        stamp = read_stamp(payload)
        # Keep it unless the programme map said this PID is subtitles, data or other.
        if stamp is not None and kinds.get(pid) != 'other':
            # What the map said about this PID, if it has been seen yet.
            known = kinds.get(pid)
            # Save (packet number, time, is sound); if the kind is unknown, guess sound unless the PES stream id
            # is in the video range E0-EF.
            stamps.setdefault(pid, []).append(
                (number, stamp, known == 'audio' if known else not 0xE0 <= payload[3] <= 0xEF))
    # Hand everything the later steps need back in one tuple.
    return size, offset, breaks, stamps, tables, pmt_pids, tables_of


# Checks whether time stamps restart at a candidate cut.
def has_jump(stamps, cut):
    """Whether the timestamps across packet number `cut` jump, judged by sound where there is some."""
    # Judge by sound first; only if no sound PID spans the cut fall back to picture.
    for sound in (True, False):
        # Whether any PID of this kind had data on both sides of the cut.
        seen = False
        # Look at each PID's list of (packet, time, is sound).
        for entries in stamps.values():
            # A PID is of one kind; use its first entry to skip the wrong kind.
            if entries[0][2] != sound:
                # Skip it.
                continue
            # Times before the cut, in file order.
            before = [stamp for number, stamp, _ in entries if number < cut]
            # Times at or after the cut.
            after = [stamp for number, stamp, _ in entries if number >= cut]
            # Only compare when both sides have a time stamp.
            if before and after:
                # Evidence exists for this kind, so do not fall back to the other kind.
                seen = True
                # Compare the last time before the cut with the first one after it.
                if jump(before[-1], after[0], sound):
                    # A real time restart: this cut is a new recording.
                    return True
        # Sound gave an answer (no jump), so picture is not consulted.
        if seen:
            # Reported as no jump.
            return False
    # No PID had data on both sides of the cut: no evidence of a jump.
    return False


# Moves a candidate cut earlier so the new recording starts with its programme tables.
def back_up(data, size, offset, cut, pmt_pids):
    """Move a cut back over the programme tables that open the new recording (counter 0, start of a section)."""
    # PIDs treated as tables: the fixed service table PIDs plus the programme map PIDs found in the PAT.
    psi = PSI_PIDS | pmt_pids
    # Never go below packet 0.
    while cut > 0:
        # Position of the packet just before the cut.
        at = (cut - 1) * size + offset
        # Its PID.
        pid = (data[at + 1] & 0x1F) << 8 | data[at + 2]
        # It is a table packet that starts a section (payload-unit-start), has counter 0 and carries payload
        # (bit 4 of control): this is the first table packet of a fresh recording.
        if pid in psi and data[at + 1] & 0x40 and data[at + 3] & 15 == 0 and data[at + 3] & 0x10:
            # Include it in the new part.
            cut -= 1
        else:
            # Anything else ends the run of opening tables.
            break
    # The adjusted packet number to cut at.
    return cut


# Public entry point: finds the cut positions for a file on disk.
def find_cuts(path):
    """Where the file holds more than one recording: (size, offset, [(packet number, reason)], packet count)."""
    # Open read-only in binary mode; the with-statement closes the file even on error.
    with open(path, 'rb') as handle:
        # Memory-map the file so scanning does not need to hold it all in RAM.
        try:
            # Length 0 maps the whole file, read-only.
            data = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
        # An empty file cannot be mapped.
        except ValueError:
            # mmap raises ValueError for an empty file; there is nothing to cut.
            return None
        # The with-statement closes the map when the analysis is done.
        with data:
            # The real work is in _cuts; the map must stay open while it runs.
            return _cuts(data)


# Turns the scan results into the final list of cuts with a reason for each.
def _cuts(data):
    # One pass over the packets.
    found = scan(data)
    # Not a transport stream.
    if found is None:
        # No cuts can be given.
        return None
    # Unpack the scan results.
    size, offset, breaks, stamps, tables, pmt_pids, associations = found
    # packet number -> reason; a dict so the same place is never listed twice.
    cuts = {}
    # Packet numbers that start each group of nearby counter breaks.
    clusters = []
    # Group counter breaks: a break more than CLUSTER packets after the previous one starts a new group.
    for number in breaks:
        # Compare against the last group's start and open a new group when far enough away.
        if not clusters or number - clusters[-1] > CLUSTER:
            # This break begins a new join candidate.
            clusters.append(number)
    # Test each join candidate.
    for first in clusters:
        # Move the candidate back over the opening tables so they travel with the new recording.
        cut = back_up(data, size, offset, first, pmt_pids)
        # A counter break alone is damage; it is a cut only if the time stamps also jump. Packet 0 is no cut.
        if cut > 0 and has_jump(stamps, cut):
            # Record the cut and why.
            cuts[cut] = 'its timestamps start again'
    # seen: the last track list per programme map PID.
    seen = {}
    # Second sign: a programme map whose track list differs from the previous one on the same PID.
    for number, pid, tracks in tables:
        # Compare with the earlier map on this PID.
        if pid in seen and seen[pid] != tracks:
            # Back up over the opening tables.
            cut = back_up(data, size, offset, number, pmt_pids)
            # Skip a cut that is within CLUSTER packets of one already found for the same join.
            if cut > 0 and not any(abs(cut - other) <= CLUSTER for other in cuts):
                # Record the cut and why.
                cuts[cut] = 'its programme table changes'
        # Remember this list for the next comparison.
        seen[pid] = tracks
    # Third sign: the programme association table lists different programme map PIDs.
    previous = None
    # Walk the association tables in file order.
    for number, listed in associations:
        # A non-empty list that differs from the previous non-empty one means a new programme set.
        if previous is not None and listed != previous and listed:
            # Back up over the opening tables.
            cut = back_up(data, size, offset, number, pmt_pids)
            # Same duplicate-nearby check as above.
            if cut > 0 and not any(abs(cut - other) <= CLUSTER for other in cuts):
                # Record the cut and why.
                cuts[cut] = 'its programme table changes'
        # Keep the last non-empty list, so an empty table does not hide a later change.
        previous = listed or previous
    # Cuts sorted by packet number, plus the packet count so the last part's end is known.
    return size, offset, sorted(cuts.items()), len(data) // size


# Writes the parts out as separate files.
def write_parts(path, folder, found):
    """Write each part beside the others, named after the source, and return their paths. Nothing is dropped.

    `found` is the tuple from find_cuts. Parts are named `<stem>-partNN<suffix>` in `folder`. Raises
    FileExistsError if a part name is already taken (mode 'xb' never overwrites) and RuntimeError if the source
    is shorter than expected. Side effect: creates the part files."""
    # Packet size, cut list and total packet count (the offset is not needed to copy whole packets).
    size, _, cuts, count = found
    # Accept a string or Path.
    path = Path(path)
    # Boundaries in packets: start of file, each cut, end of file; consecutive pairs are the parts.
    bounds = [0, *(cut for cut, _ in cuts), count]
    # Paths of the files written.
    parts = []
    # Read the source once, in order.
    with open(path, 'rb') as source:
        # Number parts from 1 for the file names.
        for number, (start, end) in enumerate(zip(bounds, bounds[1:]), 1):
            # Name like movie-part01.ts; 02d zero-pads to two digits so names sort correctly.
            part = Path(folder, f'{path.stem}-part{number:02d}{path.suffix}')
            # Jump to the first byte of this part (packet number times packet size).
            source.seek(start * size)
            # Bytes still to copy for this part.
            remaining = (end - start) * size
            # 'xb' creates the file and fails if it already exists, so nothing is overwritten.
            with open(part, 'xb') as out:
                # Copy in blocks until the part is complete.
                while remaining:
                    # At most 16 MiB (1 << 24) at a time to keep memory use small.
                    block = source.read(min(remaining, 1 << 24))
                    # An empty read means the source ended early (file truncated while being cut).
                    if not block:
                        # Stop rather than write a short part silently.
                        raise RuntimeError('The file ended while it was being cut.')
                    # Write the block to the part.
                    out.write(block)
                    # Count it off.
                    remaining -= len(block)
            # Record the finished part.
            parts.append(part)
    # All parts, in order.
    return parts
