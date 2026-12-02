# Find the places where one transport stream file holds two recordings, and cut it there.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""A recorder or `cat` can join two recordings end to end, or a broadcaster can change the programme table in
the middle of one. FFmpeg then mixes the parts: timestamps restart, tracks are counted twice, and a copy stops
at the first "corrupt input packet" (metadata-and-formats C.1, C.4).

A cut is made only at a packet boundary, so that the parts together hold every packet once and in order. Two
signs make a cut:

- the continuity counters of several packets break and the sound's timestamps then jump back (or more than two
  seconds ahead). A break with no jump is damage, which `plain_copy` copies as received (P28);
- the list of tracks in a programme table changes.
"""
import mmap
from pathlib import Path

SYNC = 0x47
PSI_PIDS = {0x00, 0x10, 0x11, 0x12, 0x14}
CLOCK = 1 << 33
# Sound timestamps only go forward, in small steps. More than this ahead, or any step back, is a new recording.
SOUND_AHEAD = 2 * 90000
# Picture timestamps may be a little out of order (B-frames), so they need a wider margin.
PICTURE_BACK, PICTURE_AHEAD = -90000, 3 * 90000
# Breaks this close together (in packets) belong to the same join.
CLUSTER = 600


def packet_layout(data):
    """(packet size, offset of the sync byte) or None when the file is not a transport stream."""
    for size, offset in ((188, 0), (192, 4)):
        if len(data) >= offset + 4 * size and all(data[offset + size * n] == SYNC for n in range(4)):
            return size, offset
    return None


def read_stamp(payload):
    """The presentation time of a PES packet that starts at the first byte of `payload`, or None."""
    if len(payload) < 14 or payload[0:3] != b'\x00\x00\x01':
        return None
    stream = payload[3]
    if not (0xE0 <= stream <= 0xEF or 0xC0 <= stream <= 0xDF or stream in {0xBD, 0xFD}) or not payload[7] & 0x80:
        return None
    b = payload[9:14]
    return ((b[0] >> 1) & 7) << 30 | b[1] << 22 | (b[2] >> 1) << 15 | b[3] << 7 | b[4] >> 1


# What a programme table says each stream carries (#178 S3). Subtitles, teletext and data carry sparse times that
# are no sign of a splice, so only sound and picture are used.
AUDIO_TYPES = {0x03, 0x04, 0x0F, 0x11, 0x80, 0x81, 0x82, 0x83, 0x84, 0x85, 0x86, 0x87, 0x8A, 0xA1, 0xA2}
VIDEO_TYPES = {0x01, 0x02, 0x10, 0x1B, 0x20, 0x24, 0x27, 0x42, 0xD1, 0xEA}
# Descriptors that make private data (type 0x06) sound: AC-3, E-AC-3, DTS, AAC, and DTS-HD.
AUDIO_DESCRIPTORS = {0x6A, 0x7A, 0x7B, 0x7C, 0x7F}


def kind_of(stream_type, descriptors):
    """'audio', 'video' or 'other' for a stream of a programme map."""
    if stream_type in AUDIO_TYPES:
        return 'audio'
    if stream_type in VIDEO_TYPES:
        return 'video'
    if stream_type == 0x06:
        place = 0
        while place + 2 <= len(descriptors):
            if descriptors[place] in AUDIO_DESCRIPTORS:
                return 'audio'
            place += 2 + descriptors[place + 1]
    return 'other'


def jump(before, after, sound):
    step = (after - before) % CLOCK
    if step > CLOCK // 2:
        step -= CLOCK
    if sound:
        return step <= 0 or step > SOUND_AHEAD
    return step < PICTURE_BACK or step > PICTURE_AHEAD


def scan(data):
    """Read every packet once. Return (size, offset, breaks, stamps, tables).

    breaks: packet numbers where a continuity counter broke; stamps: pid -> [(packet, time, is sound)];
    tables: [(packet, pmt pid, tracks)] for every programme map section seen in one packet; the last item
    lists each programme association section as (packet, the programme map pids it names).
    """
    layout = packet_layout(data)
    if layout is None:
        return None
    size, offset = layout
    count = len(data) // size
    last, breaks, stamps, tables, pmt_pids, tables_of = {}, [], {}, [], set(), []
    kinds = {}
    for number in range(count):
        at = number * size + offset
        if data[at] != SYNC:
            continue
        pid = (data[at + 1] & 0x1F) << 8 | data[at + 2]
        if pid == 0x1FFF:
            continue
        control, counter, start = data[at + 3] >> 4 & 3, data[at + 3] & 15, bool(data[at + 1] & 0x40)
        payload_at = at + 4
        discontinuous = False
        if control & 2:
            length = data[at + 4]
            discontinuous = length > 0 and bool(data[at + 5] & 0x80)
            payload_at += 1 + length
        if not control & 1:
            last[pid] = counter
            continue
        if pid in last and not discontinuous and counter != last[pid] and counter != (last[pid] + 1) & 15:
            breaks.append(number)
        last[pid] = counter
        end = at + 188
        if not start or payload_at >= end:
            continue
        payload = data[payload_at:end]
        if pid == 0 or pid in pmt_pids:
            section = payload[1 + payload[0]:]
            if len(section) < 12:
                continue
            length = (section[1] & 15) << 8 | section[2]
            if pid == 0 and section[0] == 0:
                listed = set()
                for entry in range(8, min(3 + length - 4, len(section) - 3), 4):
                    if section[entry] << 8 | section[entry + 1]:
                        listed.add((section[entry + 2] & 0x1F) << 8 | section[entry + 3])
                pmt_pids |= listed
                tables_of.append((number, frozenset(listed)))
            elif section[0] == 2 and 3 + length <= len(section):
                info = (section[10] & 15) << 8 | section[11]
                tracks, place = [], 12 + info
                while place + 5 <= 3 + length - 4:
                    tracks.append((section[place], (section[place + 1] & 0x1F) << 8 | section[place + 2]))
                    descriptors = ((section[place + 3] & 15) << 8 | section[place + 4])
                    kinds[tracks[-1][1]] = kind_of(section[place], section[place + 5:place + 5 + descriptors])
                    place += 5 + descriptors
                tables.append((number, pid, tuple(sorted(tracks))))
            continue
        stamp = read_stamp(payload)
        if stamp is not None and kinds.get(pid) != 'other':
            known = kinds.get(pid)
            stamps.setdefault(pid, []).append(
                (number, stamp, known == 'audio' if known else not 0xE0 <= payload[3] <= 0xEF))
    return size, offset, breaks, stamps, tables, pmt_pids, tables_of


def has_jump(stamps, cut):
    """Whether the timestamps across packet number `cut` jump, judged by sound where there is some."""
    for sound in (True, False):
        seen = False
        for entries in stamps.values():
            if entries[0][2] != sound:
                continue
            before = [stamp for number, stamp, _ in entries if number < cut]
            after = [stamp for number, stamp, _ in entries if number >= cut]
            if before and after:
                seen = True
                if jump(before[-1], after[0], sound):
                    return True
        if seen:
            return False
    return False


def back_up(data, size, offset, cut, pmt_pids):
    """Move a cut back over the programme tables that open the new recording (counter 0, start of a section)."""
    psi = PSI_PIDS | pmt_pids
    while cut > 0:
        at = (cut - 1) * size + offset
        pid = (data[at + 1] & 0x1F) << 8 | data[at + 2]
        if pid in psi and data[at + 1] & 0x40 and data[at + 3] & 15 == 0 and data[at + 3] & 0x10:
            cut -= 1
        else:
            break
    return cut


def find_cuts(path):
    """Where the file holds more than one recording: (size, offset, [(packet number, reason)], packet count)."""
    with open(path, 'rb') as handle:
        try:
            data = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
        except ValueError:
            return None
        with data:
            return _cuts(data)


def _cuts(data):
    found = scan(data)
    if found is None:
        return None
    size, offset, breaks, stamps, tables, pmt_pids, associations = found
    cuts = {}
    clusters = []
    for number in breaks:
        if not clusters or number - clusters[-1] > CLUSTER:
            clusters.append(number)
    for first in clusters:
        cut = back_up(data, size, offset, first, pmt_pids)
        if cut > 0 and has_jump(stamps, cut):
            cuts[cut] = 'its timestamps start again'
    seen = {}
    for number, pid, tracks in tables:
        if pid in seen and seen[pid] != tracks:
            cut = back_up(data, size, offset, number, pmt_pids)
            if cut > 0 and not any(abs(cut - other) <= CLUSTER for other in cuts):
                cuts[cut] = 'its programme table changes'
        seen[pid] = tracks
    previous = None
    for number, listed in associations:
        if previous is not None and listed != previous and listed:
            cut = back_up(data, size, offset, number, pmt_pids)
            if cut > 0 and not any(abs(cut - other) <= CLUSTER for other in cuts):
                cuts[cut] = 'its programme table changes'
        previous = listed or previous
    return size, offset, sorted(cuts.items()), len(data) // size


def write_parts(path, folder, found):
    """Write each part beside the others, named after the source, and return their paths. Nothing is dropped."""
    size, _, cuts, count = found
    path = Path(path)
    bounds = [0, *(cut for cut, _ in cuts), count]
    parts = []
    with open(path, 'rb') as source:
        for number, (start, end) in enumerate(zip(bounds, bounds[1:]), 1):
            part = Path(folder, f'{path.stem}-part{number:02d}{path.suffix}')
            source.seek(start * size)
            remaining = (end - start) * size
            with open(part, 'xb') as out:
                while remaining:
                    block = source.read(min(remaining, 1 << 24))
                    if not block:
                        raise RuntimeError('The file ended while it was being cut.')
                    out.write(block)
                    remaining -= len(block)
            parts.append(part)
    return parts
