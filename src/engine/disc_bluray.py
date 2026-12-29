# Blu-ray disc reader: playlists, clip information, protection check and the "what can be saved" description.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Reads an UNPROTECTED Blu-ray folder (or an image the caller has mounted read-only) and describes what it holds.

Plain words used here:
  playlist   one thing the disc can play from start to end (a .mpls file in BDMV/PLAYLIST). A film, a director's cut and
             an extra are each a playlist.
  play item  one piece of a playlist: a clip with a start and an end time. Playlists are lists of play items.
  clip       a video file (BDMV/STREAM/nnnnn.m2ts) with a small information file (BDMV/CLIPINF/nnnnn.clpi).
  angle      one of up to 9 alternative pictures of the same moment. On Blu-ray each angle is its own clip file.
  seamless   a join with no gap or jump (connection condition 5 or 6); condition 1 is an ordinary cut.
  45 kHz     the clock playlists use: 45,000 ticks make one second.

Rules this module keeps (decisions D-469, D-471, D-479; plan docs/plans/disc-angles-and-seamless-branching.md):
  * Pure Python 3.9 standard library. No decryption of any kind, no libbluray, no libaacs, no GPL code.
  * It never writes anywhere in or beside the disc. The only things it runs are `hdiutil` (to mount an image read-only)
    when the caller asks for that, and only through `mounted_image`.
  * A protected-looking disc is refused with a plain reason BEFORE any stream data is read: an AACS or BD+ marker file
    is enough. Only a disc with neither has a sample of its streams checked for copy-permission bits.
  * 3D (SSIF) and UHD (4K) discs are not covered; they are named as not supported, with a reason.

Main entry points:
    describe_disc(path)       the whole description (a dict, shape in the function's comment)
    check_protection(path)    the protection verdict alone
    parse_mpls(raw)           bytes of one playlist file -> dict
    parse_clpi(raw)           bytes of one clip information file -> dict
    mounted_image(iso_path)   context manager: mounts an ISO read-only and always detaches it
"""
# contextlib builds the mount helper; os and re handle folders and names; struct reads big-endian numbers.
import contextlib
import hashlib
import logging
import os
import plistlib
import struct
import subprocess
import sys

import disc_common
try:
    import job_control
except ImportError:  # pragma: no cover - the readers also work outside the app
    job_control = None
from disc_common import DiscError, PROTECTED_TEXT, READ_ERROR_TEXT, list_folder, read_capped

# Playlist and clip clock: ticks per second.
TICKS = 45000
# Each source packet in an .m2ts file is 192 bytes; the copy-permission bits sit in the first byte of each.
PACKET = 192
# A reader looks at the first packet of each 32-packet (6144-byte) unit.
UNIT = 32 * PACKET
# How many units to sample per clip when looking for copy-permission bits (spread from the start to the end).
SAMPLES_PER_CLIP = 16
# Plain wording used for read errors and refusals.

# Names of the playlist sub-path kinds (libbluray bdnav/mpls_data.h), as plain words. Browsable slideshow is kind 2.
SUB_PATH_KINDS = {
    2: "browsable slideshow audio", 3: "interactive menu graphics", 4: "text subtitles",
    5: "out-of-mux synchronous streams", 6: "picture-in-picture (asynchronous)", 7: "picture-in-picture (synchronous)",
    8: "3D video (second eye, SSIF)", 10: "Dolby Vision enhancement layer",
}
# Coding type numbers in stream tables -> (kind of stream, plain name).
CODING = {
    0x01: ("video", "MPEG-1"), 0x02: ("video", "MPEG-2"), 0x1B: ("video", "H.264"), 0x20: ("video", "H.264 MVC"),
    0x24: ("video", "HEVC"), 0xEA: ("video", "VC-1"),
    0x03: ("audio", "MPEG-1 audio"), 0x04: ("audio", "MPEG-2 audio"), 0x80: ("audio", "LPCM"), 0x81: ("audio", "Dolby Digital"),
    0x82: ("audio", "DTS"), 0x83: ("audio", "Dolby TrueHD"), 0x84: ("audio", "Dolby Digital Plus"), 0x85: ("audio", "DTS-HD"),
    0x86: ("audio", "DTS-HD Master Audio"), 0xA1: ("audio", "Dolby Digital Plus (secondary)"), 0xA2: ("audio", "DTS-HD (secondary)"),
    0x90: ("subtitle", "picture subtitles"), 0x91: ("menu", "interactive graphics"), 0x92: ("subtitle", "text subtitles"),
}
# Video format numbers -> picture size name; frame rate numbers -> frames per second text.
VIDEO_FORMATS = {1: "480i", 2: "576i", 3: "480p", 4: "1080i", 5: "720p", 6: "1080p", 7: "576p", 8: "2160p"}
FRAME_RATES = {1: "23.976", 2: "24", 3: "25", 4: "29.97", 6: "50", 7: "59.94"}
# Audio channel layout numbers -> plain words.
CHANNELS = {1: "mono", 3: "stereo", 6: "multichannel", 12: "multichannel (combo)"}


# A problem with the disc's own files (damaged, cut short, or not the format claimed); the message is plain English.
class DiscFormatError(DiscError):
    """Raised for a damaged or unreadable disc file. Its text is safe to show to a person."""


# A cursor over bytes that raises DiscFormatError instead of crashing when a file is shorter than its own fields claim.
class _Reader:
    """Big-endian reader with bounds checks."""

    # Input: the bytes, the name shown in errors, and where to start. No side effects.
    def __init__(self, data, name, at=0):
        """Remember the bytes and the starting position."""
        self.data, self.name, self.at = data, name, at

    # Read `size` raw bytes at the cursor and move on. Raises DiscFormatError when the file ends early.
    def take(self, size):
        """The next `size` bytes."""
        if size < 0 or self.at + size > len(self.data):
            raise DiscFormatError("%s is damaged or cut short (it ends before its own tables do)." % self.name)
        out = self.data[self.at:self.at + size]
        self.at += size
        return out

    # Read an unsigned whole number of 1, 2 or 4 bytes.
    def number(self, size):
        """The next big-endian number of `size` bytes."""
        return int.from_bytes(self.take(size), "big")

    # Move to an absolute position (checked against the file length).
    def seek(self, position):
        """Jump to `position`."""
        if position < 0 or position > len(self.data):
            raise DiscFormatError("%s is damaged: a table points outside the file." % self.name)
        self.at = position


# Turn 45 kHz ticks into seconds.
# Input: ticks (int). Output: float seconds. No side effects.
def _seconds(ticks):
    """Seconds for a tick count."""
    return ticks / float(TICKS)


# Read one stream table entry's pid (packet id) and the stream's attribute block.
# Input: a _Reader positioned at the entry, the stream's group name. Output: a dict. Moves the cursor past both parts.
def _read_stream(reader, group):
    """One stream of a play item's stream table: where it lives, its packet id, kind, codec and language."""
    # Entry part: length, then a type byte and the location fields that type has.
    length = reader.number(1)
    end = reader.at + length
    kind = reader.number(1)
    sub_path = None
    if kind == 1:
        pid = reader.number(2)
    elif kind == 2:
        sub_path = reader.number(1)
        reader.number(1)
        pid = reader.number(2)
    elif kind in (3, 4):
        sub_path = reader.number(1)
        if kind == 4:
            reader.number(1)
        pid = reader.number(2)
    else:
        pid = None
    reader.seek(end)
    # Attribute part: length, coding type, then fields that depend on the kind of stream.
    length = reader.number(1)
    end = reader.at + length
    coding = reader.number(1) if length else 0
    info = {"group": group, "pid": pid, "coding_type": coding, "sub_path": sub_path,
            "codec": CODING.get(coding, ("other", "unknown (0x%02X)" % coding))[1], "language": None}
    kind_name = CODING.get(coding, ("other", ""))[0]
    if kind_name == "video" and length >= 2:
        fmt = reader.number(1)
        info["picture"] = VIDEO_FORMATS.get(fmt >> 4, "unknown")
        info["frame_rate"] = FRAME_RATES.get(fmt & 15)
    elif kind_name == "audio" and length >= 5:
        fmt = reader.number(1)
        info["channels"] = CHANNELS.get(fmt >> 4, "unknown")
        info["language"] = reader.take(3).decode("ascii", "replace")
    elif kind_name == "subtitle" and length >= 4:
        if coding == 0x92 and length >= 5:
            reader.number(1)
        info["language"] = reader.take(3).decode("ascii", "replace")
    elif kind_name == "menu" and length >= 4:
        info["language"] = reader.take(3).decode("ascii", "replace")
    info["kind"] = kind_name
    reader.seek(end)
    return info


# Read a play item's stream table (STN): the lists of video, audio, subtitle and other streams.
# Input: a _Reader at the table. Output: (list of streams, True when the table was complete). Never raises on short data:
# whatever was read before the problem is kept and the second value is False.
def _read_stn(reader):
    """Streams of one play item, in the table's order."""
    streams = []
    try:
        length = reader.number(2)
        end = reader.at + length
        reader.take(2)
        counts = [reader.number(1) for _ in range(7)]
        reader.take(5)
        groups = ["video", "audio", "subtitle", "menu", "secondary audio", "secondary video", "picture-in-picture subtitle"]
        for group, count in zip(groups, counts):
            for _ in range(count):
                streams.append(_read_stream(reader, group))
        reader.seek(min(end, len(reader.data)))
        return streams, True
    except DiscFormatError:
        return streams, False


# Parse one playlist file.
# Input: the file's bytes and a name for error messages. Output: a dict:
#   version (text), items (list), sub_paths (list of {kind, name, items}), marks (list), app_info {playback_type},
#   duration_ticks (sum of play item lengths; an angle group counts once).
# Each item: clip (main clip name), clips (main clip then the other angles), angles, is_multi_angle, different_audios,
#   seamless_angle_change, connection (0-15), seamless (joins the previous item with condition 5 or 6), in, out, ticks,
#   still_mode, streams (list), stn_complete.
# Raises DiscFormatError for a damaged file; never any other error.
def parse_mpls(raw, name="the playlist"):
    """Parse an MPLS playlist."""
    if len(raw) < 40 or raw[:4] != b"MPLS":
        raise DiscFormatError("%s is not a Blu-ray playlist file (or is damaged)." % name)
    reader = _Reader(raw, name, 4)
    version = reader.take(4).decode("ascii", "replace")
    list_start, mark_start, ext_start = reader.number(4), reader.number(4), reader.number(4)
    result = {"version": version, "items": [], "sub_paths": [], "marks": [], "duration_ticks": 0, "extension_start": ext_start}
    # Playlist block: length, 2 reserved, item count, sub-path count.
    if not list_start:
        raise DiscFormatError("%s is damaged: it has no list of play items." % name)
    reader.seek(list_start)
    reader.take(4 + 2)
    item_count, sub_count = reader.number(2), reader.number(2)
    for _ in range(item_count):
        length = reader.number(2)
        body = reader.take(length)
        item_reader = _Reader(body, name, 0)
        clip = item_reader.take(5).decode("ascii", "replace")
        item_reader.take(4)
        flags = item_reader.number(2)
        item_reader.number(1)
        time_in, time_out = item_reader.number(4), item_reader.number(4)
        item_reader.take(8)
        item_reader.number(1)
        still_mode = item_reader.number(1)
        item_reader.number(2)
        item = {"clip": clip, "clips": [clip], "is_multi_angle": bool(flags & 0x10), "connection": flags & 0x0F,
                "in": time_in, "out": time_out, "ticks": max(0, time_out - time_in), "still_mode": still_mode,
                "angles": 1, "different_audios": False, "seamless_angle_change": False}
        if item["is_multi_angle"]:
            angles = item_reader.number(1)
            angle_flags = item_reader.number(1)
            item["angles"] = max(1, angles)
            item["different_audios"] = bool(angle_flags & 2)
            item["seamless_angle_change"] = bool(angle_flags & 1)
            for _angle in range(angles - 1):
                item["clips"].append(item_reader.take(5).decode("ascii", "replace"))
                item_reader.take(5)
        item["streams"], item["stn_complete"] = _read_stn(item_reader)
        result["items"].append(item)
    # Join type of each item; item 0 has nothing before it.
    for index, item in enumerate(result["items"]):
        item["seamless"] = index > 0 and item["connection"] in (5, 6)
        result["duration_ticks"] += item["ticks"]
    # Sub-paths: each has a length, a kind and some sub play items. Only the kind and the clips are kept.
    for _ in range(sub_count):
        length = reader.number(4)
        body = reader.take(length)
        kind, clips = None, []
        try:
            sub_reader = _Reader(body, name, 0)
            sub_reader.number(1)
            kind = sub_reader.number(1)
            sub_reader.number(2)
            sub_reader.number(1)
            count = sub_reader.number(1)
            for _item in range(count):
                item_length = sub_reader.number(2)
                item_body = sub_reader.take(item_length)
                clips.append(item_body[:5].decode("ascii", "replace"))
        except DiscFormatError:
            # A damaged sub-path makes the whole playlist damaged (it is skipped and named in the listing's errors).
            raise DiscFormatError("%s is damaged: one of its extra paths (sub-path) is cut short." % name)
        result["sub_paths"].append({"kind": kind, "name": SUB_PATH_KINDS.get(kind, "other (type %d)" % kind), "clips": clips})
    # Marks (chapters): length, count, then 14 bytes each.
    if mark_start:
        reader.seek(mark_start)
        reader.number(4)
        for _ in range(reader.number(2)):
            reader.number(1)
            mark_type, item_ref, mark_time, _pid, _duration = (reader.number(1), reader.number(2), reader.number(4),
                                                                reader.number(2), reader.number(4))
            result["marks"].append({"type": mark_type, "item": item_ref, "time": mark_time})
    return result


# Parse one clip information file.
# Input: bytes and a name. Output: dict: version, stream_type, application_type, packets (source packets in the clip),
#   rate, stc (list of {start, end} in ticks), duration_ticks (the STC sequences added up), streams (list of
#   {pid, coding_type, codec, kind, language, picture, frame_rate}), entry_points (list of (time ticks, packet number) for
#   the first stream that has them), entry_point_count.
# Raises DiscFormatError for a damaged file.
def parse_clpi(raw, name="the clip information file"):
    """Parse a CLPI file."""
    if len(raw) < 40 or raw[:4] != b"HDMV":
        raise DiscFormatError("%s is not a Blu-ray clip information file (or is damaged)." % name)
    reader = _Reader(raw, name, 4)
    version = reader.take(4).decode("ascii", "replace")
    sequence_start, program_start, cpi_start = reader.number(4), reader.number(4), reader.number(4)
    # Clip info block at 40.
    reader.seek(40)
    reader.number(4)
    reader.take(2)
    stream_type, application_type = reader.number(1), reader.number(1)
    reader.take(4)
    rate, packets = reader.number(4), reader.number(4)
    result = {"version": version, "stream_type": stream_type, "application_type": application_type, "packets": packets,
              "rate": rate, "stc": [], "duration_ticks": 0, "streams": [], "entry_points": [], "entry_point_count": 0}
    # Sequence info: ATC sequences, each with STC sequences (clock stretches with their start and end times).
    if sequence_start:
        reader.seek(sequence_start)
        reader.number(4)
        reader.number(1)
        for _atc in range(reader.number(1)):
            reader.number(4)
            stc_count = reader.number(1)
            reader.number(1)
            for _stc in range(stc_count):
                reader.number(2)
                reader.number(4)
                start, end = reader.number(4), reader.number(4)
                result["stc"].append({"start": start, "end": end})
                result["duration_ticks"] += max(0, end - start)
    # Program info: the streams of each program.
    if program_start:
        reader.seek(program_start)
        reader.number(4)
        reader.number(1)
        for _program in range(reader.number(1)):
            reader.number(4)
            reader.number(2)
            count = reader.number(1)
            reader.number(1)
            for _stream in range(count):
                pid = reader.number(2)
                length = reader.number(1)
                end = reader.at + length
                coding = reader.number(1) if length else 0
                kind_name, codec = CODING.get(coding, ("other", "unknown (0x%02X)" % coding))
                info = {"pid": pid, "coding_type": coding, "codec": codec, "kind": kind_name, "language": None}
                if kind_name == "video" and length >= 2:
                    fmt = reader.number(1)
                    info["picture"] = VIDEO_FORMATS.get(fmt >> 4, "unknown")
                    info["frame_rate"] = FRAME_RATES.get(fmt & 15)
                elif kind_name == "audio" and length >= 5:
                    reader.number(1)
                    info["language"] = reader.take(3).decode("ascii", "replace")
                elif kind_name in ("subtitle", "menu") and length >= 4:
                    if coding == 0x92 and length >= 5:
                        reader.number(1)
                    info["language"] = reader.take(3).decode("ascii", "replace")
                result["streams"].append(info)
                reader.seek(end)
    # Entry point map (where a cut can start): coarse entries point into a table of fine entries.
    if cpi_start:
        try:
            _read_entry_points(raw, name, cpi_start, result)
        except DiscFormatError:
            # The map is only needed for cuts; a damaged map is reported as "no entry points", not as a damaged clip.
            result["entry_points"], result["entry_point_count"] = [], 0
            result["entry_points_damaged"] = True
    return result


# Read the entry point map of a clip information file into `result`.
# Input: bytes, name, the map's start and the result dict. Output: nothing; fills entry_points and entry_point_count.
def _read_entry_points(raw, name, cpi_start, result):
    """Decode coarse and fine entry points for the first stream that lists any."""
    reader = _Reader(raw, name, cpi_start)
    reader.number(4)
    reader.number(2)
    map_start = reader.at
    reader.number(1)
    streams = reader.number(1)
    entries = []
    for _ in range(streams):
        pid = reader.number(2)
        bits = int.from_bytes(reader.take(10), "big")
        coarse_count = (bits >> 50) & 0xFFFF
        fine_count = (bits >> 32) & 0x3FFFF
        address = bits & 0xFFFFFFFF
        entries.append((pid, coarse_count, fine_count, address))
    for _pid, coarse_count, fine_count, address in entries:
        if not fine_count:
            continue
        table = _Reader(raw, name, map_start + address)
        fine_start = table.number(4)
        coarse = []
        for _ in range(coarse_count):
            word = table.number(4)
            coarse.append((word >> 14, word & 0x3FFF, table.number(4)))
        fine_reader = _Reader(raw, name, map_start + address + fine_start)
        fine = []
        for _ in range(fine_count):
            word = fine_reader.number(4)
            fine.append(((word >> 17) & 0x7FF, word & 0x1FFFF))
        points = []
        for number, (first_fine, coarse_pts, coarse_spn) in enumerate(coarse):
            last = coarse[number + 1][0] if number + 1 < len(coarse) else len(fine)
            for pts_fine, spn_fine in fine[first_fine:last]:
                points.append((((coarse_pts & ~1) << 18) + (pts_fine << 8), (coarse_spn & ~0x1FFFF) + spn_fine))
        result["entry_points"], result["entry_point_count"] = points, len(points)
        return


# Read index.bdmv: which title objects are movie-object (HDMV) programs and which are Java (BD-J) programs.
# Input: bytes (or None when the file is missing). Output: dict: present, complete, titles, hdmv_titles, bdj_titles.
# An image that is cut short (stubs, or a partial copy) gives complete False and no counts; that is not an error.
def parse_index(raw):
    """Count how many titles run movie objects and how many run Java programs."""
    result = {"present": raw is not None, "complete": False, "titles": 0, "hdmv_titles": 0, "bdj_titles": 0}
    if raw is None:
        return result
    try:
        if raw[:4] != b"INDX":
            return result
        reader = _Reader(raw, "index.bdmv", 8)
        start = reader.number(4)
        reader.seek(start)
        reader.number(4)
        kinds = []
        # First-playback and top-menu entries (12 bytes each), then the title count and 12 bytes per title.
        for _ in range(2):
            kinds.append(reader.number(4) >> 30)
            reader.take(8)
        for _ in range(reader.number(2)):
            kinds.append(reader.number(4) >> 30)
            reader.take(8)
        result["complete"] = True
        result["titles"] = len(kinds) - 2
        result["hdmv_titles"] = sum(1 for kind in kinds if kind == 1)
        result["bdj_titles"] = sum(1 for kind in kinds if kind == 2)
    except DiscFormatError:
        result["complete"] = False
    return result


# Read MovieObject.bdmv: how many movie objects and how many commands they hold in all.
# Input: bytes or None. Output: dict: present, complete, objects, commands. Tolerant of a cut-short file.
def parse_movie_objects(raw):
    """Count movie objects and their commands."""
    result = {"present": raw is not None, "complete": False, "objects": 0, "commands": 0}
    if raw is None:
        return result
    try:
        if raw[:4] != b"MOBJ":
            return result
        reader = _Reader(raw, "MovieObject.bdmv", 40)
        reader.number(4)
        reader.number(4)
        count = reader.number(2)
        commands = 0
        for _ in range(count):
            reader.number(2)
            number = reader.number(2)
            reader.take(12 * number)
            commands += number
        result.update({"complete": True, "objects": count, "commands": commands})
    except DiscFormatError:
        result["complete"] = False
    return result


# Find the disc's root folder and its BDMV folder from whatever path was given (the root, or the BDMV folder itself).
# Input: a path. Output: (root, bdmv) folders. Raises DiscFormatError if it is not a Blu-ray folder.
def _locate(path):
    """Resolve the disc root and the BDMV folder (matching names without regard to capital letters)."""
    path = os.path.abspath(path)
    if not os.path.isdir(path):
        raise DiscFormatError("That is not a folder. Give a Blu-ray disc folder or a mounted disc or image.")
    if os.path.basename(path).upper() == "BDMV":
        return os.path.dirname(path), path
    for name in list_folder(path):
        if name.upper() == "BDMV" and os.path.isdir(os.path.join(path, name)):
            return path, os.path.join(path, name)
    raise DiscFormatError("No BDMV folder was found, so this does not look like a Blu-ray disc.")


# Find a child of a folder by name, ignoring capital letters.
# Input: folder and name. Output: the real path or None. No side effects.
def _child(folder, name):
    """Case-insensitive lookup of one name in a folder."""
    if not folder or not os.path.isdir(folder):
        return None
    for entry in list_folder(folder):
        if entry.upper() == name.upper():
            return os.path.join(folder, entry)
    return None


# Read a small disc file whole; None if it is missing. A read error raises DiscFormatError with the copy-protection wording.
# Input: path, a short name for messages. Output: bytes or None.
def _read_small(path, label):
    """The file's bytes, or None when absent."""
    if path is None or not os.path.isfile(path):
        return None
    return read_capped(path, label)


# Read part of a clip's stream data. EVERY read of stream data goes through here so tests can count and refuse reads.
# Input: path, offset, length. Output: bytes. Raises OSError on a read error.
def _read_stream_bytes(path, offset, length):
    """`length` bytes of a stream file starting at `offset`."""
    with open(path, "rb") as handle:
        handle.seek(offset)
        return handle.read(length)


# Look at the copy-permission bits of a sample of source packets in the clip files.
# Input: the STREAM folder and the clip file names to sample. Output: (marked_count, error_text or None).
# The first byte of every source packet starts with 2 copy-permission bits; a non-zero field means the packets may be
# encrypted (how libbluray decides too). This only READS two bits per sampled unit; nothing is decrypted.
def _copy_bits(stream_dir, names):
    """Count sampled units whose first packet has a non-zero copy-permission field."""
    marked = 0
    for name in names:
        path = os.path.join(stream_dir, name)
        try:
            size = os.path.getsize(path)
            units = max(1, size // UNIT)
            picks = sorted({min(units - 1, (units * k) // SAMPLES_PER_CLIP) for k in range(SAMPLES_PER_CLIP)} | {0, units - 1})
            for unit in picks:
                head = _read_stream_bytes(path, unit * UNIT, 1)
                if head and head[0] & 0xC0:
                    marked += 1
        except OSError:
            return marked, "The disc's video %s." % READ_ERROR_TEXT
    return marked, None


# Decide whether the disc looks protected, reading as little as possible and never any stream data when a marker file is
# present.
# Input: a disc folder (the root or BDMV). Output: dict {protected: bool, reasons: [short codes], message: plain text or "",
#   stream_data_read: bool}. Codes: "aacs", "bdplus", "copy_bits", "read_error".
def check_protection(path):
    """The protection verdict. A decrypted backup that kept its AACS folder is refused (the safe direction)."""
    root, bdmv = _locate(path)
    reasons = []
    # AACS: libbluray calls a disc AACS-protected when AACS/Unit_Key_RO.inf exists (also checked beside BDMV and MKB files).
    for base in (root, bdmv):
        aacs = _child(base, "AACS")
        if aacs and (_child(aacs, "Unit_Key_RO.inf") or _child(aacs, "MKB_RO.inf")):
            reasons.append("aacs")
            break
    # BD+: BDSVM/00000.svm exists.
    for base in (root, bdmv):
        svm = _child(base, "BDSVM")
        if svm and _child(svm, "00000.svm"):
            reasons.append("bdplus")
            break
    if reasons:
        return {"protected": True, "reasons": reasons, "message": PROTECTED_TEXT, "stream_data_read": False}
    # No marker files: sample the streams for copy-permission bits.
    stream_dir = _child(bdmv, "STREAM")
    names = []
    if stream_dir:
        names = sorted(n for n in list_folder(stream_dir) if n.lower().endswith(".m2ts"))
    marked, error = _copy_bits(stream_dir, names) if names else (0, None)
    if error:
        return {"protected": True, "reasons": ["read_error"], "message": error + " " + PROTECTED_TEXT, "stream_data_read": True}
    if marked:
        return {"protected": True, "reasons": ["copy_bits"], "message": PROTECTED_TEXT, "stream_data_read": True}
    return {"protected": False, "reasons": [], "message": "", "stream_data_read": bool(names)}


# Run hdiutil and give back (return code, output bytes, error text); a time-out or a missing program gives code None.
# Input: argument list and a time limit in seconds. Output: tuple. Side effects: runs a program.
def _hdiutil(arguments, timeout=120):
    """One hdiutil call that never raises."""
    try:
        # Its own session: a stop that signals the job's whole process group must not kill the attach or the detach, because
        # that would leave the image mounted.
        done = subprocess.run(["/usr/bin/hdiutil"] + arguments, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout,
                              start_new_session=True)
    except (subprocess.TimeoutExpired, OSError):
        return None, b"", "timed out or could not be started"
    return done.returncode, done.stdout, done.stderr.decode("utf-8", "replace").strip()


# Let go of an attached image: plain detach, then once more with -force.
# Input: the device (for example /dev/disk4) or the mount folder. Output: True when it is gone. Side effects: runs hdiutil.
def _detach(target):
    """Detach with one forced retry."""
    code, _out, _err = _hdiutil(["detach", target])
    if code == 0:
        return True
    code, _out, _err = _hdiutil(["detach", "-force", target])
    return code == 0


# What `hdiutil info` says is attached now.
# Input: none. Output: a list of (real image path, [every device name of it], mount folder or None), or None when hdiutil could not
# be asked. Side effects: runs hdiutil.
def _attached_images():
    """Parsed `hdiutil info -plist`."""
    code, out, _err = _hdiutil(["info", "-plist"], 30)
    if code != 0:
        return None
    try:
        images = plistlib.loads(out).get("images", [])
    except Exception:
        return None
    found = []
    for image in images:
        entities = image.get("system-entities", [])
        mount = next((e["mount-point"] for e in entities if e.get("mount-point")), None)
        found.append((os.path.realpath(image.get("image-path", "")), [e["dev-entry"] for e in entities if "dev-entry" in e], mount))
    return found


# Every device name that is attached right now, by any image (the "before" picture taken ahead of our own attach).
# Input: none. Output: a set of device names, or None when hdiutil could not be asked. Side effects: runs hdiutil.
def _all_devices():
    """The set of attached device nodes."""
    images = _attached_images()
    return None if images is None else {device for _path, devices, _mount in images for device in devices}


# The mount folder of an image somebody else has already attached (the person opened it in Finder, say), or None.
# Input: the image path. Output: a folder that exists, or None. Side effects: runs hdiutil.
def _borrowed_mount(iso_path):
    """An existing mount of this image that we may read from but must never detach."""
    for path, _devices, mount in _attached_images() or []:
        if path == os.path.realpath(iso_path) and mount and os.path.isdir(mount):
            return mount
    return None


# Find the devices an image path is attached as that were not there before our own attach (used when an attach timed out or was cut
# short, so nothing of ours is left mounted). A device that was already attached (the person's own) is never listed.
# Input: the image path and the device names that existed before our attach. Output: list of whole-disk device names. Side effects:
# runs hdiutil.
def _devices_of(iso_path, exclude=()):
    """Whole-disk devices of the image, from `hdiutil info -plist`, minus those that were there before."""
    found = []
    for path, devices, _mount in _attached_images() or []:
        if path == os.path.realpath(iso_path) and devices and not set(devices) & set(exclude):
            found.append(devices[0])
    return found


# A block during which a stop is held back until it ends (the job's own protection when it exists, else nothing).
# Input: none. Output: a context manager. Side effects: none of its own.
def _held():
    """job_control.unstoppable() when available."""
    return job_control.unstoppable() if job_control is not None else contextlib.nullcontext()


# Let an image go, whatever happened: the stop is held back, the device (or mount folder) is detached, and if that did not
# work every device of the image that was not there before our attach is tried (never one somebody else attached). Input: the image path, the device and the mount folder. Output: True when released.
# Side effects: runs hdiutil.
def _release(iso_path, device, mount, before=None):
    """Detach for certain, even when a stop lands in the middle of the detach. `before` is the set of devices that existed before
    our own attach; without it only the device we know of is detached, never "every device of the image"."""
    interrupted = None
    with _held():
        released = False
        try:
            released = bool((device or mount) and _detach(device or mount))
        except BaseException as stop:  # a stop that cut the detach short: finish the job first, then let it carry on
            interrupted = stop
        if not released:
            # Every device the image still has (a time-out, a cut-short or failed detach): all must go.
            found = _devices_of(iso_path, before) if before is not None else []
            released = bool(found) and all([_detach(each) for each in found])
    if interrupted is not None:
        raise interrupted
    return released


# The plain sentence for an attach that failed (hdiutil's own words go to the log and to the error's `detail`, not to the person).
OPEN_FAILED_TEXT = "The disc image could not be opened. It may be damaged or in use by another program."
LOG = logging.getLogger(__name__)


# Where the per-image lock files live: the same claims folder the other file claims use (D-326), on the startup disk.
# Input: none. Output: a folder path. No side effects. Tests replace this function with a scratch folder.
def _lock_dir():
    """The folder that holds `disc-image-<hash>.lock` and `.orphan` files."""
    import file_claims
    return str(file_claims.folder())


# One user of an image's mount, counted by a shared file lock (D-484 follow-up). Every user (the one that attached and every one
# that borrowed our mount) holds a SHARED lock on `disc-image-<sha1 of the real path>.lock` for the whole time it reads. When a user
# lets go it tries an EXCLUSIVE lock without waiting: only the last user gets it, and only the last user may detach. A mount made by
# another MeedyaMuxer helper that was still in use when its maker finished is left attached with a small `.orphan` marker file
# that names its device, so the last user detaches it even though that user only borrowed it. A mount made by the person is never
# in a marker and is never detached. If the lock folder cannot be used the lock is a no-op and the old rule applies (the helper
# that attached detaches its own attach, never with -force).
class _ImageUse:
    """Shared-lock bookkeeping for one image path."""

    # Input: the ISO path. Side effects: makes the lock folder and opens and share-locks the lock file (waits while another
    # helper is detaching, which is brief).
    def __init__(self, iso_path):
        import fcntl
        self._fcntl = fcntl
        digest = hashlib.sha1(os.path.realpath(iso_path).encode("utf-8", "replace"), usedforsecurity=False).hexdigest()  # nosem: python.lang.security.insecure-hash-algorithms.insecure-hash-algorithm-sha1 (only makes a lock-file name, not security)
        self.fd = None
        # True once we have let go (a second letting go does nothing: it could not claim to be the last user).
        self.finished = False
        self.lock_path = self.orphan_path = None
        try:
            folder = _lock_dir()
            os.makedirs(folder, exist_ok=True)
            self.lock_path = os.path.join(folder, "disc-image-%s.lock" % digest)
            self.orphan_path = os.path.join(folder, "disc-image-%s.orphan" % digest)
            self.fd = os.open(self.lock_path, os.O_RDWR | os.O_CREAT, 0o600)
            fcntl.flock(self.fd, fcntl.LOCK_SH)
        except OSError:
            if self.fd is not None:
                os.close(self.fd)
            self.fd = None

    # Whether the lock works (False: no counting is possible).
    def counting(self):
        return self.fd is not None

    # The device a helper of ours left attached for this image, or None. Output: a device name.
    def orphan_device(self):
        try:
            with open(self.orphan_path, "r", encoding="utf-8") as handle:
                return handle.read().strip() or None
        except (OSError, TypeError):
            return None

    # Record that a mount of ours is still attached while others read it. Input: the device. Side effects: writes the marker.
    def mark_orphan(self, device):
        try:
            with open(self.orphan_path, "w", encoding="utf-8") as handle:
                handle.write(device or "")
        except (OSError, TypeError):
            pass

    # Remove the marker.
    def clear_orphan(self):
        try:
            os.unlink(self.orphan_path)
        except (OSError, TypeError):
            pass

    # Let go of our shared lock and try for the exclusive one without waiting. Output: True when we are the last user (we then
    # hold the exclusive lock until close()). When it fails we do NOT take the shared lock back: two users finishing together would
    # each hold it against the other and nobody would detach. A failed attempt leaves the marker (written by the attacher) for the
    # next user to act on. Only call this once our own reading is over. With no working lock it answers True (the old rule).
    def last_user(self):
        if self.fd is None:
            return True
        try:
            self._fcntl.flock(self.fd, self._fcntl.LOCK_UN)
            self._fcntl.flock(self.fd, self._fcntl.LOCK_EX | self._fcntl.LOCK_NB)
            return True
        except OSError:
            return False

    # Give up whatever lock is held and close the file.
    def close(self):
        self.finished = True
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = None


# The devices that are attached right now as this image (so a leftover marker naming some other device is never obeyed).
# Input: the image path. Output: a set of device names. Side effects: runs hdiutil.
def _devices_named_for(iso_path):
    """Every device of this image."""
    real = os.path.realpath(iso_path)
    return {device for path, devices, _mount in (_attached_images() or []) if path == real for device in devices}


# Let go of an attach that failed or was cut short: the same last-user rule as a finished block, so a mount another helper is reading
# is never detached (and never with -force) from under it. If another user holds the lock, the device we found is recorded in the
# marker for the last user to detach. Input: the use record, the image path, the device and mount we know of (may be None), the devices
# that existed before ours. Side effects: may detach (only when we are the last user), closes the lock.
def _give_up_attach(use, iso_path, device, mount, before):
    """Release a failed attach only when nobody else reads the image."""
    if use.finished:
        return
    with _held():
        try:
            known = [device] if device else (_devices_of(iso_path, before) if before is not None else [])
            if known and use.counting():
                use.mark_orphan(known[0])
            if use.last_user():
                _release(iso_path, device, mount, before)
                use.clear_orphan()
        finally:
            use.close()


# Finish with a mount (ours or borrowed) once the block is over. Input: the use record, the image path, the device we attached (None
# when we only borrowed), the mount folder, the devices that existed before ours. Output: True when nothing is left attached that
# ours should have removed. Side effects: may detach (never with -force unless we hold the exclusive lock, i.e. we are the last user).
def _finish_use(use, iso_path, device, mount, before):
    """Detach only when we are the last user, and only what a MeedyaMuxer helper attached."""
    interrupted = None
    result = True
    with _held():
        try:
            if device and use.counting():
                # Marker first, while we still hold the shared lock, so a user that finishes between now and our own attempt
                # sees it (see the order argued in the follow-up notes).
                use.mark_orphan(device)
            if use.last_user():
                # A device we attached ourselves is detached as it is; one named by a marker only while it is still this image's.
                target = device or use.orphan_device()
                if target and (device or target in _devices_named_for(iso_path)):
                    result = _release(iso_path, target, None, before if device else None)
                use.clear_orphan()
        except BaseException as stop:
            interrupted = stop
        finally:
            use.close()
    if interrupted is not None:
        raise interrupted
    return result


# Mount a disc image read-only for the length of a `with` block and detach it when the last user is done.
# Input: the ISO path. Output: the mount folder (a string). Side effects: runs hdiutil; never writes to the image.
# If somebody else (the person, in Finder) already has the image attached, that mount is borrowed: it is read, never detached. If
# another MeedyaMuxer helper has it attached, that mount is borrowed too and shared by a lock count (see _ImageUse). Every exit path
# lets our use go (attach with no volume, attach time-out, a stop arriving at any moment, an error inside the block). If it still
# fails after a good run the person is told plainly to eject it themselves; after a failed run (a refusal or a stop) the original
# problem is kept and the note goes to the error output.
@contextlib.contextmanager
def mounted_image(iso_path):
    """Attach with `hdiutil attach -readonly -nobrowse -noautoopen`, yield the mount point, detach ours when the last user is done."""
    use = _ImageUse(iso_path)
    try:
        borrowed = _borrowed_mount(iso_path)
        if borrowed:
            # Borrowed: a person's mount (never detached) or an orphan of ours that the last user detaches.
            try:
                yield borrowed
            except BaseException:
                _finish_use(use, iso_path, None, borrowed, None)
                raise
            if not _finish_use(use, iso_path, None, borrowed, None):
                raise DiscFormatError("The disc image could not be released. Please eject it yourself (its volume may still be shown).")
            return
        # The devices that exist before ours, so a cleanup can tell ours from anybody else's (None: could not ask, so no searching).
        before = _all_devices()
        device, mount = None, None
        try:
            # The attach and the reading of its answer cannot be cut in half by a stop.
            with _held():
                code, out, error = _hdiutil(["attach", "-readonly", "-nobrowse", "-noautoopen", "-plist", iso_path])
                if code is None:
                    # The attach may have finished after we gave up on it; look for it and let it go (if nobody else reads it).
                    _give_up_attach(use, iso_path, None, None, before)
                    raise DiscFormatError("The disc image took too long to open, so it was not used.")
                if code != 0:
                    LOG.debug("hdiutil attach failed: %s", error)
                    problem = DiscFormatError(OPEN_FAILED_TEXT)
                    problem.detail = error
                    raise problem
                try:
                    entities = plistlib.loads(out).get("system-entities", [])
                    devices = [e["dev-entry"] for e in entities if "dev-entry" in e]
                    device = devices[0] if devices else None
                    mount = next((e["mount-point"] for e in entities if e.get("mount-point")), None)
                except Exception:
                    devices = []
                # An image that was attached without a volume gives back the SAME device: it is somebody else's, never ours.
                if before is not None and set(devices) & set(before):
                    device = None
                    if not mount:
                        raise DiscFormatError("The disc image opened but has no readable volume.")
                elif not mount:
                    _give_up_attach(use, iso_path, device, None, before)
                    raise DiscFormatError("The disc image opened but has no readable volume.")
        except BaseException:
            # A stop that was held back arrives here when the protected block ends: let our attach go before it carries on.
            # The attach may have happened without the answer being read (a stop landed in between): look for it by what is new.
            # A mount that was already attached (device is None) belongs to somebody else: never pass it on to be detached.
            try:
                _give_up_attach(use, iso_path, device, mount if device else None, before)
            except BaseException:
                pass
            use.close()
            raise
        try:
            yield mount
        except BaseException:
            if not _finish_use(use, iso_path, device, mount, before):
                sys.stderr.write("The disc image could not be released. Please eject it yourself (its volume may still be shown).\n")
            raise
        if not _finish_use(use, iso_path, device, mount, before):
            raise DiscFormatError("The disc image could not be released. Please eject it yourself (its volume may still be shown).")
    finally:
        use.close()


# The key that says two playlists are the same: every play item's clips, times and join type.
# Input: a parsed playlist. Output: a tuple. No side effects.
def _signature(playlist):
    """Identical play item lists give equal signatures."""
    return tuple((tuple(i["clips"]), i["in"], i["out"], i["connection"], i["is_multi_angle"]) for i in playlist["items"])


# Build the chapter list of a playlist: each entry mark's time on the playlist's own clock.
# Input: a parsed playlist. Output: list of {number, start_seconds}. Marks that point outside their item are skipped.
def _chapters(playlist):
    """Chapters in seconds from the start of the playlist."""
    starts, total = [], 0
    for item in playlist["items"]:
        starts.append(total)
        total += item["ticks"]
    chapters = []
    for mark in playlist["marks"]:
        if mark["type"] != 1 or mark["item"] >= len(starts):
            continue
        item = playlist["items"][mark["item"]]
        if not item["in"] <= mark["time"] <= item["out"]:
            continue
        chapters.append(starts[mark["item"]] + mark["time"] - item["in"])
    return [{"number": n + 1, "start_seconds": _seconds(t)} for n, t in enumerate(chapters)]


# Collapse a play item's streams into audio / subtitle / video / other lists for the description.
# Input: a parsed playlist (the first item's table is the playlist's stream list). Output: dict of lists of plain dicts.
def _stream_lists(playlist):
    """Streams of the playlist."""
    streams = playlist["items"][0]["streams"] if playlist["items"] else []
    out = {"video": [], "audio": [], "subtitles": [], "other": []}
    for stream in streams:
        entry = {key: stream[key] for key in ("pid", "codec", "language") if key in stream}
        for key in ("picture", "frame_rate", "channels"):
            if key in stream:
                entry[key] = stream[key]
        if stream["group"] == "video":
            out["video"].append(entry)
        elif stream["group"] == "audio":
            out["audio"].append(entry)
        elif stream["group"] == "subtitle":
            out["subtitles"].append(entry)
        else:
            entry["group"] = stream["group"]
            out["other"].append(entry)
    return out


# Describe a Blu-ray disc folder: every playlist, with what can be saved from it, and the protection verdict.
# Input: a disc folder (root or BDMV) that the caller has mounted read-only if it came from an image.
# Output: a dict:
#   kind "bluray", path, protection {protected, reasons, message, stream_data_read}, readable (False when refused),
#   supported (False for 3D and UHD discs), unsupported [plain reasons], notes [plain sentences], errors [plain sentences],
#   programs {movie_objects (commands), bdj_titles, index_complete, uses_programs (True/False/None when unknown)},
#   versions: list, longest first, of {playlist ("00000.mpls"), id ("00000"), duration_seconds, chapters, items, angles
#     (most in any item), has_angles, seamless_joins, video, audio, subtitles, other, sub_paths, may_choose_scenes,
#     duplicate_of (id or None), shares ([{with, same_items, shared_clips, shared_seconds, different_here}]), may_choose_reasons, warnings, missing_clips, not_supported [reasons]},
#   top level also has warnings [plain sentences] and cell_address_shape (always None for Blu-ray).
#   Each item: {clips, start_seconds, angles, connection, seamless, seamless_angle_change, different_audios, in_seconds, out_seconds,
#     duration_seconds, clip_missing}.
# A refused disc returns early with versions == [] and the protection verdict; no stream data is read in that case unless
# the refusal itself came from sampling it.
def describe_disc(path):
    """The plan's disc description."""
    root, bdmv = _locate(path)
    verdict = check_protection(path)
    result = {"kind": "bluray", "path": root, "protection": verdict, "readable": not verdict["protected"], "supported": True,
              "unsupported": [], "notes": [], "errors": [], "warnings": [], "cell_address_shape": None, "versions": [],
              "programs": {"movie_objects": 0, "bdj_titles": 0, "index_complete": False, "uses_programs": None}}
    if verdict["protected"]:
        result["supported"] = False
        result["errors"].append(verdict["message"])
        return result
    # Index and movie objects (tolerant: a cut-short file just means "unknown").
    try:
        index = parse_index(_read_small(_child(bdmv, "index.bdmv"), "The disc index"))
        movie = parse_movie_objects(_read_small(_child(bdmv, "MovieObject.bdmv"), "The disc's movie objects"))
    except DiscError as problem:
        result["errors"].append(str(problem))
        result["readable"] = False
        return result
    result["programs"].update({"movie_objects": movie["commands"], "bdj_titles": index["bdj_titles"],
                               "index_complete": index["complete"]})
    if index["bdj_titles"] or movie["commands"]:
        result["programs"]["uses_programs"] = True
    elif index["complete"] and movie["complete"]:
        result["programs"]["uses_programs"] = False
    else:
        result["notes"].append("The disc's index or movie program file is missing or incomplete, so it is not known whether "
                               "the disc chooses scenes with its own programs.")
    # 3D discs keep a second picture in STREAM/SSIF.
    stream_dir = _child(bdmv, "STREAM")
    ssif = _child(stream_dir, "SSIF") if stream_dir else None
    if ssif and os.path.isdir(ssif) and list_folder(ssif):
        result["supported"] = False
        result["unsupported"].append("This is a 3D Blu-ray. 3D discs are not covered; only the ordinary 2D picture could be listed.")
    # Playlists.
    playlist_dir = _child(bdmv, "PLAYLIST")
    clip_dir = _child(bdmv, "CLIPINF")
    names = sorted(n for n in list_folder(playlist_dir) if n.lower().endswith(".mpls")) if playlist_dir else []
    if not names:
        result["errors"].append("No playlists were found on this disc.")
        return result
    parsed = {}
    clip_cache = {}
    for name in names:
        try:
            parsed[name] = parse_mpls(_read_small(os.path.join(playlist_dir, name), "The playlist " + name), name)
        except DiscError as problem:
            result["errors"].append("%s Playlist %s was skipped." % (problem, name))
    uhd = False
    for name, playlist in parsed.items():
        version = _describe_playlist(name, playlist, clip_dir, stream_dir, clip_cache, result)
        uhd = uhd or version.pop("_uhd")
        result["versions"].append(version)
    if uhd:
        result["supported"] = False
        result["unsupported"].append("This is a 4K (UHD) Blu-ray. UHD discs are not covered; its Dolby Vision enhancement layer, if any, is left out.")
    if any(s["kind"] == 8 for v in result["versions"] for s in v["sub_paths"]) and not any("3D" in r for r in result["unsupported"]):
        result["supported"] = False
        result["unsupported"].append("Some playlists carry 3D video. 3D discs are not covered.")
    # Duplicates and shared scenes (the same rules as the DVD reader; see disc_common.compare_versions).
    item_keys = {v["id"]: [(tuple(i["clips"]), i["in"], i["out"]) for i in parsed[v["playlist"]]["items"]] for v in result["versions"]}
    dup_keys = {v["id"]: _signature(parsed[v["playlist"]]) for v in result["versions"]}
    capped = disc_common.compare_versions(result["versions"], item_keys, dup_keys)
    if capped:
        result["notes"].append(capped)
    # "May choose scenes": Java programs, or movie programs when more than one distinct path exists on the disc.
    programs = result["programs"]
    distinct = [v for v in result["versions"] if v["duplicate_of"] is None]
    reasons = []
    if programs["bdj_titles"]:
        reasons.append("The disc runs Java (BD-J) programs, which can choose what plays.")
    if programs["movie_objects"] and len(distinct) > 1:
        reasons.append("The disc's movie programs can choose between its %d different playlists." % len(distinct))
    for version in result["versions"]:
        version["may_choose_scenes"] = bool(reasons)
        version["may_choose_reasons"] = list(reasons)
        result["warnings"].extend("Playlist %s: %s" % (version["playlist"], w) for w in version["warnings"])
    result["versions"].sort(key=lambda v: (-v["duration_seconds"], v["playlist"]))
    return result


# Describe one playlist for the listing, looking up each clip's information file.
# Input: file name, the parsed playlist, the CLIPINF and STREAM folders, a per-call clip cache, the result dict (notes added).
# Output: the version dict (with a private "_uhd" key the caller removes).
def _describe_playlist(name, playlist, clip_dir, stream_dir, clip_cache, result):
    """One entry of `versions`."""
    streams = _stream_lists(playlist)
    items, missing, warnings, elapsed = [], [], [], 0.0
    uhd = playlist["version"] == "0300"
    for item in playlist["items"]:
        absent = []
        for clip in item["clips"]:
            if clip not in clip_cache:
                info = None
                path = _child(clip_dir, clip + ".clpi") if clip_dir else None
                try:
                    info = parse_clpi(_read_small(path, "Clip information " + clip + ".clpi"), clip + ".clpi") if path else None
                except DiscError as problem:
                    result["errors"].append(str(problem))
                clip_cache[clip] = info
            if clip_cache[clip] is None:
                absent.append(clip)
        if absent:
            missing.extend(c for c in absent if c not in missing)
        items.append({"clips": list(item["clips"]), "angles": item["angles"], "connection": item["connection"],
                      "seamless": item["seamless"], "seamless_angle_change": item["seamless_angle_change"],
                      "different_audios": item["different_audios"], "in_seconds": _seconds(item["in"]),
                      "out_seconds": _seconds(item["out"]), "duration_seconds": _seconds(item["ticks"]),
                      "start_seconds": round(elapsed, 3), "clip_missing": bool(absent)})
        elapsed += _seconds(item["ticks"])
        if not item["stn_complete"] and "Some stream tables are damaged; the audio and subtitle list may be incomplete." not in warnings:
            warnings.append("Some stream tables are damaged; the audio and subtitle list may be incomplete.")
        uhd = uhd or any(s.get("picture") == "2160p" for s in item["streams"] if s["group"] == "video")
    if missing:
        result["notes"].append("Playlist %s names clips whose information files are missing or unreadable (%s)." % (name, ", ".join(missing)))
    not_supported = []
    for sub in playlist["sub_paths"]:
        if sub["kind"] == 8:
            not_supported.append("3D video (second eye) is not covered.")
    return {"playlist": name, "id": name.rsplit(".", 1)[0], "duration_seconds": _seconds(playlist["duration_ticks"]),
            "chapters": _chapters(playlist), "items": items, "angles": max([i["angles"] for i in items] or [1]),
            "has_angles": any(i["angles"] > 1 for i in items), "seamless_joins": sum(1 for i in items if i["seamless"]),
            "video": streams["video"], "audio": streams["audio"], "subtitles": streams["subtitles"], "other": streams["other"],
            "sub_paths": [{"kind": s["kind"], "name": s["name"]} for s in playlist["sub_paths"]], "may_choose_scenes": False,
            "may_choose_reasons": [], "warnings": warnings,
            "duplicate_of": None, "shares": [], "missing_clips": missing, "not_supported": not_supported, "_uhd": uhd}
