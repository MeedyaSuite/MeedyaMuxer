# Test-only maker for a tiny Blu-ray folder with multi-angle play items, seamless joins and shared clips.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Writes a small Blu-ray disc folder (BDMV) from tiny FFmpeg transport streams plus our own playlist and clip-info writers.

Clips (STREAM/nnnnn.m2ts with CLIPINF/nnnnn.clpi):
  00001 intro (shared), 00002 / 00003 / 00004 the three angles of one scene, 00005 outro (shared),
  00006 the theatrical-only scene, 00007 the director's-cut-only scene.
Playlists (PLAYLIST/nnnnn.mpls):
  00000 theatrical: 00001 (join 1, not seamless), angles 00002-4 (join 5, seamless, seamless angle change), 00005 (join 5),
        00006 (join 5)
  00001 director's cut: same first three items, then 00007 with join 1 (not seamless), so both kinds of join appear
  00002 an exact copy of 00000, so duplicate playlists can be folded
The playlist, clip-info, index and movie-object layouts follow the public descriptions (lw/BluRay wiki). The index and movie
object files are signature-only stubs; the clip-info files hold the clip's real entry-point map (stage 4), so cuts at a play item's in- and out-time can be tested.
Test only; it is never shipped, and it writes no protection of any kind.
"""
# os for folders, struct for bytes.
import os
import struct

# The clip maker.
from . import clips

# Clock used by playlists, ticks per second.
TICKS = 45000
# Connection conditions: 1 is not seamless; libbluray treats 5 and 6 as seamless (plan section 3).
CC_NOT_SEAMLESS = 1
CC_SEAMLESS_A = 5
# Condition 6 is for a clip that continues the same clock as the one before; every test clip restarts its clock at 0, so
# 5 is used for every seamless join here and 6 does not appear.
CC_SEAMLESS_B = 5
# Clip number -> (colour, pitch).
CLIPS = {1: ("blue", 440), 2: ("red", 520), 3: ("green", 600), 4: ("yellow", 680), 5: ("gray", 440),
         6: ("orange", 760), 7: ("purple", 840)}
# Playlists: number -> list of play items; each item is (list of clip numbers (angles, first is the main one), connection).
THEATRICAL = [([1], CC_NOT_SEAMLESS), ([2, 3, 4], CC_SEAMLESS_B), ([5], CC_SEAMLESS_A), ([6], CC_SEAMLESS_B)]
DIRECTORS = [([1], CC_NOT_SEAMLESS), ([2, 3, 4], CC_SEAMLESS_B), ([5], CC_SEAMLESS_A), ([7], CC_NOT_SEAMLESS)]
PLAYLISTS = {0: THEATRICAL, 1: DIRECTORS, 2: THEATRICAL}


# The 5-character clip name field.
# Input: clip number. Output: 5 ASCII bytes. No side effects.
def _name(number):
    """Clip name such as b'00001'."""
    return ("%05d" % number).encode("ascii")


# Write one play item (plan section 3, "PlayItem"), with angle entries when the item has several clips.
# Input: the clip numbers, the connection condition, the clip length in seconds and an optional (in, out) span in seconds
# (default: the whole clip). Output: bytes.
def _play_item(clip_numbers, connection, seconds, span=None):
    """A play item, length field first."""
    time_in, time_out = (int(round(span[0] * TICKS)), int(round(span[1] * TICKS))) if span else (0, seconds * TICKS)
    multi = len(clip_numbers) > 1
    body = _name(clip_numbers[0]) + b"M2TS"
    # 11 reserved bits, is-multi-angle bit, 4-bit connection condition.
    body += struct.pack(">H", (0x10 if multi else 0) | connection)
    # STC id, in time, out time, a zero user-operation mask, random-access flag, still mode, still time.
    body += b"\x00" + struct.pack(">II", time_in, time_out) + bytes(8) + b"\x80\x00\x00\x00"
    if multi:
        # Number of angles, then flags: bit 1 different audios (off), bit 0 seamless angle change (on).
        body += bytes([len(clip_numbers), 0x01])
        for number in clip_numbers[1:]:
            body += _name(number) + b"M2TS" + b"\x00"
    # Stream table: one video stream (packet id 0x1011, H.264) and one audio stream (0x1100, AC-3, English).
    video = bytes([9, 1]) + struct.pack(">H", 0x1011) + bytes(6) + bytes([5, 0x1B, 0x73, 0x30, 0, 0])
    audio = bytes([9, 1]) + struct.pack(">H", 0x1100) + bytes(6) + bytes([5, 0x81, 0x31]) + b"eng"
    counts = bytes([1, 1, 0, 0, 0, 0, 0]) + bytes(5)
    stn = b"\x00\x00" + counts + video + audio
    body += struct.pack(">H", len(stn)) + stn
    return struct.pack(">H", len(body)) + body


# Write a playlist file.
# Input: the list of play items (each (clips, connection) or (clips, connection, (in seconds, out seconds))), seconds per clip.
# Output: .mpls bytes. Chapter marks are one at the start (in time) of every item.
def build_mpls(items, seconds):
    """A playlist file."""
    # Header-after-start block: app info, play list, marks.
    app_info = struct.pack(">I", 14) + b"\x00\x01\x00\x00" + bytes(8) + b"\x00\x00"
    play_items = b"".join(_play_item(item[0], item[1], seconds, item[2] if len(item) > 2 else None) for item in items)
    play_list = struct.pack(">IHHH", 6 + len(play_items), 0, len(items), 0) + play_items
    marks = b""
    for index, item in enumerate(items):
        # Reserved, entry-mark type 1, play item number, time (item start, its in time), no stream id, no duration.
        start = int(round(item[2][0] * TICKS)) if len(item) > 2 else 0
        marks += struct.pack(">BBHIHI", 0, 1, index, start, 0xFFFF, 0)
    mark_block = struct.pack(">IH", 2 + len(marks), len(items)) + marks
    play_list_start = 40 + len(app_info)
    mark_start = play_list_start + len(play_list)
    header = b"MPLS0200" + struct.pack(">III", play_list_start, mark_start, 0) + bytes(20)
    return header + app_info + play_list + mark_block


# Find the random-access pictures of a clip: the first packet of every video picture that starts a new decoding point.
# Input: the clip bytes. Output: a list of (time in 45 kHz ticks, source packet number), in order. Test-only reader of our own clips.
def keyframes(stream):
    """Entry points as a disc's clip information would list them."""
    points = []
    for number in range(len(stream) // 192):
        ts = stream[number * 192 + 4:(number + 1) * 192]
        pid = ((ts[1] & 0x1F) << 8) | ts[2]
        if ts[0] != 0x47 or pid != 0x1011 or not ts[1] & 0x40 or not (ts[3] >> 4) & 2:
            continue
        # Adaptation field: length byte, flags byte (0x40 = random access), then the picture header after it.
        if ts[4] == 0 or not ts[5] & 0x40:
            continue
        pes = ts[5 + ts[4]:]
        if pes[:3] == b"\x00\x00\x01" and pes[7] & 0x80:
            pts = (((pes[9] >> 1) & 7) << 30) | (pes[10] << 22) | ((pes[11] >> 1) << 15) | (pes[12] << 7) | (pes[13] >> 1)
            points.append((pts >> 1, number))
    return points


# Write a clip-information file for one clip, with its real entry-point map (the picture start times and packet numbers).
# Input: the clip's stream bytes and its length in seconds. Output: .clpi bytes. The map keeps the disc's own precision: times
# are stored in steps of 256 ticks (about 5.7 ms). Clips shorter than about 11 s only (no coarse-table high bits are written).
def build_clpi(stream, seconds):
    """A clip information file."""
    packets = len(stream) // 192
    # Clip info: stream type 1, application type 1 (movie), flags, rate, packet count, 128 reserved bytes, type block.
    info_body = b"\x00\x00\x01\x01" + bytes(4) + struct.pack(">II", 1_000_000, packets) + bytes(128) \
        + struct.pack(">H", 0x1E) + b"\x80HDMV" + bytes(25)
    clip_info = struct.pack(">I", len(info_body)) + info_body
    # Sequence info: one ATC sequence at packet 0, one STC sequence with start and end times.
    seq = b"\x00\x01" + struct.pack(">I", 0) + b"\x01\x00" + struct.pack(">HIII", 0x1011, 0, 0, seconds * TICKS)
    sequence = struct.pack(">I", len(seq)) + seq
    # Program info: one program, two streams (video then audio).
    prog = b"\x00\x01" + struct.pack(">IH", 0, 0x0100) + b"\x02\x00" \
        + struct.pack(">H", 0x1011) + bytes([5, 0x1B, 0x73, 0x30, 0, 0]) \
        + struct.pack(">H", 0x1100) + bytes([5, 0x81, 0x31]) + b"eng"
    program = struct.pack(">I", len(prog)) + prog
    # Entry-point map: type 1, one stream with one coarse and one fine entry at packet 0. After the stream's packet id
    # come 10 reserved bits, a 4-bit map type, a 16-bit coarse count, an 18-bit fine count and a 32-bit address (80 bits),
    # then at that address: the fine table's start (12), one 8-byte coarse entry and one 4-byte fine entry.
    points = keyframes(stream) or [(0, 0)]
    assert all(t < (1 << 19) and n < (1 << 17) for t, n in points), "fixture clip too long for the single-coarse-entry map"
    fine = b"".join(struct.pack(">I", (((t >> 8) & 0x7FF) << 17) | n) for t, n in points)
    stream_map = struct.pack(">I", 12) + struct.pack(">II", 0, 0) + fine
    cpi_body = b"\x00\x01" + b"\x00\x01" + struct.pack(">H", 0x1011) \
        + ((1 << 66) | (1 << 50) | (len(points) << 32) | 14).to_bytes(10, "big") + stream_map
    cpi = struct.pack(">I", len(cpi_body)) + cpi_body
    sequence_start = 40 + len(clip_info)
    program_start = sequence_start + len(sequence)
    cpi_start = program_start + len(program)
    header = b"HDMV0200" + struct.pack(">IIIII", sequence_start, program_start, cpi_start, 0, 0) + bytes(12)
    return header + clip_info + sequence + program + cpi


# Make a clip's sound arrive later in the file than its picture, as it does on real discs (the picture is sent ahead of the time it
# is shown). Each sound packet is moved on by the number of packets that make up `lag` seconds of this clip.
# Input: the clip bytes, its length in seconds and the lag in seconds (0 leaves it alone). Output: bytes of the same length.
def delay_audio(stream, seconds, lag):
    """Move every sound packet later in the file; nothing is added or removed."""
    if not lag:
        return stream
    packets = [stream[at:at + 192] for at in range(0, len(stream), 192)]
    shift = int(len(packets) / seconds * lag)
    out, waiting = [], []
    for number, packet in enumerate(packets):
        pid = ((packet[5] & 0x1F) << 8) | packet[6]
        if pid == 0x1100:
            waiting.append((number + shift, packet))
        else:
            out.append(packet)
        while waiting and waiting[0][0] <= number:
            out.append(waiting.pop(0)[1])
    out += [packet for _due, packet in waiting]
    return b"".join(out)


# Make the whole disc folder.
# Input: folder to fill, seconds per clip and optional extra playlists ({number: items}, same form as PLAYLISTS). Output: the folder path.
# Side effects: writes index.bdmv, MovieObject.bdmv, PLAYLIST, CLIPINF and STREAM files; empty folders a disc usually has.
def build_bluray(folder, seconds=2, extra_playlists=None, audio_lag=0.0):
    """Write the tiny multi-angle, multi-version Blu-ray folder and return its path."""
    bdmv = os.path.join(folder, "BDMV")
    for sub in ("PLAYLIST", "CLIPINF", "STREAM", "AUXDATA", "BACKUP", "META"):
        os.makedirs(os.path.join(bdmv, sub), exist_ok=True)
    streams = {number: delay_audio(clips.bluray_clip(colour, seconds, pitch), seconds, audio_lag) for number, (colour, pitch) in CLIPS.items()}
    # Signature-only stubs for the index and movie object files.
    with open(os.path.join(bdmv, "index.bdmv"), "wb") as handle:
        handle.write(b"INDX0200" + struct.pack(">II", 40, 0) + bytes(24))
    with open(os.path.join(bdmv, "MovieObject.bdmv"), "wb") as handle:
        handle.write(b"MOBJ0200" + struct.pack(">I", 0) + bytes(32))
    for number, stream in streams.items():
        with open(os.path.join(bdmv, "STREAM", "%05d.m2ts" % number), "wb") as handle:
            handle.write(stream)
        with open(os.path.join(bdmv, "CLIPINF", "%05d.clpi" % number), "wb") as handle:
            handle.write(build_clpi(stream, seconds))
    for number, items in {**PLAYLISTS, **(extra_playlists or {})}.items():
        with open(os.path.join(bdmv, "PLAYLIST", "%05d.mpls" % number), "wb") as handle:
            handle.write(build_mpls(items, seconds))
    return folder
