# DVD-Video reader: titles, chains, cells, angle blocks, protection check and the "what can be saved" description.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Reads an UNPROTECTED DVD-Video disc (a VIDEO_TS folder, or an image the caller has mounted read-only) and describes it.

Plain words used here (the Blu-ray reader, src/engine/disc_bluray.py, has the matching description shape):
  title        one thing the disc can play from start to end (the film, a director's cut, an extra). Listed as a "version".
  chain        a "program chain": an ordered list of cells plus chapter starts and, sometimes, disc commands.
  cell         one piece of video on the disc with a first and last sector. Listed as an "item".
  angle block  several cells that are alternative pictures of the same moment; the first is angle 1, the next angle 2, ...
  slice        one small interleaved unit (ILVU). In an interleaved block the pieces of different angles or versions
               alternate in small slices, so a reader must follow each slice's "next slice" address to stay on one angle.
  sector       2048 bytes, the unit the disc is addressed in.
  navigation pack  the first sector of each short playing unit; its DSI part holds the addresses followed here.

Rules kept here (decisions D-469, D-471, D-479; plan docs/plans/disc-angles-and-seamless-branching.md, stage 3):
  * Pure Python 3.9 standard library. NO decryption of any kind; no libdvdread, libdvdcss or libdvdnav.
  * Nothing is ever written in or beside the disc. An image is mounted read-only by the CALLER (see
    disc_bluray.mounted_image, which does `hdiutil attach -readonly -nobrowse -noautoopen` and detaches in `finally`).
  * A protected disc is refused with a plain reason before any picture or sound data is handed out. The scrambling bits
    (mask 0x30 at pack byte 0x14) are looked at ONLY in packs whose packet has a flags byte (video 0xE0-0xEF, MPEG audio
    0xC0-0xDF, private stream 1 0xBD), never in padding (0xBE) or navigation (0xBF) packs.
  * Read errors are worded "could not be read; this often means copy protection" and never claimed as fact.

Where the numbers count from (checked against libdvdread on our own test discs, D-479):
  * Cell sector addresses count from the start of VTS_nn_1.VOB, treating VTS_nn_1.VOB to VTS_nn_9.VOB as one run.
    VTS_nn_0.VOB (menus) is separate and never read.
  * A navigation pack has PCI data at byte 0x2D and DSI data at byte 0x407; the DSI fields count from there.
  * Slice and angle addresses are relative to the sector of the navigation pack they are read from.

Main entry points:
    describe_disc(path)       the whole description (a dict; same top-level shape as disc_bluray.describe_disc)
    check_protection(path)    the protection verdict alone
    DvdDisc(path)             an opened disc: .angle_runs(title, angle), .walk_cell(...), .read_runs(...)
    parse_vmg(raw), parse_vts(raw)   bytes of the two kinds of information file -> dict

Open point (stage 8): the cell address table has one spanning entry per interleaved cell in our test discs, while a real
disc may have one entry per contiguous piece. Both are handled (the table is only used as an outer limit for a cell's
slices); the result says which shape was seen in "cell_address_shape".
"""
# os for folders and files, struct is not needed (numbers are read with int.from_bytes), contextlib is not needed.
import os

import disc_common
from disc_common import DiscError, DiscProtected, PROTECTED_TEXT, READ_ERROR_TEXT, list_folder, read_capped

# One DVD sector, in bytes.
SECTOR = 2048
# Largest number of sectors read in one call when handing out the data of a run.
READ_CHUNK_SECTORS = 256
# Audio coding names by the 3-bit code in the title set's audio attributes.
AUDIO_CODINGS = {0: "Dolby Digital", 2: "MPEG-1 audio", 3: "MPEG-2 audio", 4: "LPCM", 6: "DTS"}
# Picture sizes by (is PAL, resolution code).
VIDEO_SIZES = {(False, 0): "720x480", (False, 1): "704x480", (False, 2): "352x480", (False, 3): "352x240",
               (True, 0): "720x576", (True, 1): "704x576", (True, 2): "352x576", (True, 3): "352x288"}


# Same name the Blu-ray reader uses for its error class (both are the one class in disc_common.py).
DiscFormatError = DiscError


# ---------------------------------------------------------------------------------------------------------------------
# Safe number reading: every read is bounds-checked so a cut-short or damaged file gives one clear DiscError.
# ---------------------------------------------------------------------------------------------------------------------

# Read an unsigned big-endian number of `size` bytes, or raise a clear error when the file ends too soon.
# Input: bytes, offset, size, the file's name for the message. Output: int. No side effects.
def _num(data, offset, size, what):
    """Big-endian unsigned number at an offset, checked against the end of the data."""
    if offset < 0 or offset + size > len(data):
        raise DiscError("%s is damaged or cut short (it ends before byte %d)." % (what, max(offset, 0) + size))
    return int.from_bytes(data[offset:offset + size], "big")


# Take `length` bytes at an offset, or raise a clear error when the file ends too soon.
# Input: bytes, offset, length, file name. Output: bytes. No side effects.
def _take(data, offset, length, what):
    """A checked slice."""
    if offset < 0 or length < 0 or offset + length > len(data):
        raise DiscError("%s is damaged or cut short (it ends before byte %d)." % (what, max(offset, 0) + max(length, 0)))
    return data[offset:offset + length]


# Turn 4 DVD playing-time bytes (BCD hours, minutes, seconds, frames with a frame-rate flag) into seconds.
# Input: 4 bytes. Output: float seconds (frames count when the flag says 25 or 30 a second). No side effects.
def bcd_seconds(raw):
    """Playing time in seconds."""
    hours, minutes, seconds = [((b >> 4) & 15) * 10 + (b & 15) for b in raw[:3]]
    frames = ((raw[3] >> 4) & 3) * 10 + (raw[3] & 15)
    fps = {1: 25.0, 3: 30000.0 / 1001.0}.get((raw[3] >> 6) & 3)
    return round(hours * 3600 + minutes * 60 + seconds + (frames / fps if fps else 0.0), 3)


# Turn 2 language bytes into a two-letter code, or None when they are not letters.
# Input: 2 bytes. Output: str or None. No side effects.
def _language(raw):
    """Two ASCII letters, lower case, or None."""
    if len(raw) == 2 and all(0x61 <= (b | 0x20) <= 0x7A for b in raw):
        return raw.decode("ascii").lower()
    return None


# ---------------------------------------------------------------------------------------------------------------------
# VIDEO_TS.IFO: the title table.
# ---------------------------------------------------------------------------------------------------------------------

# Read the video manager information file (VIDEO_TS.IFO).
# Input: the file's bytes. Output: {"titles": [{number, not_sequential, uop0, type_byte, angles, chapters, vts, vts_title,
# start}]}. Raises DiscError for a file that is not a manager file, is cut short, or is damaged. No side effects.
def parse_vmg(data):
    """The title table (TT_SRPT)."""
    what = "VIDEO_TS.IFO"
    if _take(data, 0, 12, what) != b"DVDVIDEO-VMG":
        raise DiscError("VIDEO_TS.IFO is not a DVD-Video manager file.")
    last_ifo_sector = _num(data, 0x1C, 4, what)
    if len(data) < (last_ifo_sector + 1) * SECTOR:
        raise DiscError("VIDEO_TS.IFO is cut short (it is %d bytes but should be %d)." % (len(data), (last_ifo_sector + 1) * SECTOR))
    table = _num(data, 0xC4, 4, what) * SECTOR
    if table == 0:
        raise DiscError("VIDEO_TS.IFO has no title table.")
    titles = []
    for index in range(_num(data, table, 2, what)):
        at = table + 8 + index * 12
        kind = _num(data, at, 1, what)
        titles.append({
            "number": index + 1,
            # Bit 6 of the type byte: the title is NOT one sequential chain (random, shuffle, stills, loops or several
            # chains). Bit 0 is "time play and search prohibited" (UOP0), kept for the listing.
            "not_sequential": bool(kind & 0x40), "uop0": bool(kind & 0x01), "type_byte": kind,
            "angles": _num(data, at + 1, 1, what), "chapters": _num(data, at + 2, 2, what),
            "vts": _num(data, at + 6, 1, what), "vts_title": _num(data, at + 7, 1, what),
            "start": _num(data, at + 8, 4, what)})
    return {"titles": titles}


# ---------------------------------------------------------------------------------------------------------------------
# VTS_nn_0.IFO: chains, chapters, cell addresses, stream attributes.
# ---------------------------------------------------------------------------------------------------------------------

# Read one cell playback entry (24 bytes) and its position entry.
# Input: bytes, offset of the playback entry, offset of the position entry, 1-based index, file name. Output: a dict.
def _parse_cell(data, at, position_at, index, what):
    """One cell: flags, time, the four sector addresses, and the disc's own VOB and cell numbers."""
    category = _num(data, at, 1, what)
    return {
        "index": index, "block_mode": (category >> 6) & 3, "block_type": (category >> 4) & 3,
        "seamless": bool(category & 0x08), "interleaved": bool(category & 0x04),
        "time_stamp_break": bool(category & 0x02), "seamless_angle_change": bool(category & 0x01),
        "seconds": bcd_seconds(_take(data, at + 4, 4, what)),
        "first": _num(data, at + 8, 4, what), "first_ilvu_end": _num(data, at + 12, 4, what),
        "last_start": _num(data, at + 16, 4, what), "last_end": _num(data, at + 20, 4, what),
        "vob_id": _num(data, position_at, 2, what), "cell_id": _num(data, position_at + 3, 1, what)}


# Read one program chain.
# Input: the file bytes, the chain's absolute offset, its 1-based number, its entry byte, file name. Output: a dict.
def _parse_chain(data, base, number, entry_id, what):
    """Counts, playing time, links, palette, command counts, program map, cells and angle blocks."""
    programs, cell_count = _num(data, base + 2, 1, what), _num(data, base + 3, 1, what)
    command_off, program_off, cell_off, position_off = [_num(data, base + 0xE4 + 2 * i, 2, what) for i in range(4)]
    chain = {"number": number, "entry": bool(entry_id & 0x80), "title": entry_id & 0x7F,
             "seconds": bcd_seconds(_take(data, base + 4, 4, what)),
             "next_pgc": _num(data, base + 0x9C, 2, what), "prev_pgc": _num(data, base + 0x9E, 2, what),
             "up_pgc": _num(data, base + 0xA0, 2, what),
             # Playback mode byte: 0 is plain sequential play; anything else is random or shuffle (libdvdread's layout).
             "playback_mode": _num(data, base + 0xA2, 1, what),
             "palette": [_num(data, base + 0xA4 + 4 * i, 4, what) for i in range(16)],
             "audio_control": [_num(data, base + 0x0C + 2 * i, 2, what) for i in range(8)],
             "subtitle_control": [_num(data, base + 0x1C + 4 * i, 4, what) for i in range(32)],
             "pre": 0, "post": 0, "cell_commands": 0, "program_map": [], "cells": [], "angle_groups": []}
    if command_off:
        chain["pre"], chain["post"], chain["cell_commands"] = [_num(data, base + command_off + 2 * i, 2, what) for i in range(3)]
    if programs and program_off:
        chain["program_map"] = list(_take(data, base + program_off, programs, what))
    if cell_count and (not cell_off or not position_off):
        raise DiscError("%s has a chain with cells but no cell tables." % what)
    for index in range(cell_count):
        chain["cells"].append(_parse_cell(data, base + cell_off + 24 * index, base + position_off + 4 * index, index + 1, what))
    # Angle blocks: a run of cells starting at block mode 1 and ending at block mode 3 with block type 1 (angle).
    group = None
    for cell in chain["cells"]:
        if cell["block_type"] == 1 and cell["block_mode"] == 1:
            group = [cell["index"]]
        elif cell["block_type"] == 1 and cell["block_mode"] in (2, 3) and group is not None:
            group.append(cell["index"])
            if cell["block_mode"] == 3:
                chain["angle_groups"].append(group)
                group = None
    if group is not None and len(group) > 1:
        chain["angle_groups"].append(group)
    return chain


# The stream number a chain's audio control word sends a track as (bit 15 says it is in use, bits 10 to 8 are the number).
# Input: the 16-bit word. Output: list of 0 or 1 numbers. No side effects.
def audio_numbers(word):
    """[number] when the track is in the chain, else []."""
    return [(word >> 8) & 7] if word & 0x8000 else []


# The stream numbers a chain's subtitle control word sends a track as: bit 31 says it is in use; five bits each for 4:3, wide,
# letterbox and pan-scan pictures (bits 28-24, 20-16, 12-8, 4-0). A player reads only the field for the title's own picture shape,
# and discs often pad the unused fields with 0, so the other fields are not trusted: for a 4:3 title only the 4:3 field counts; for a
# 16:9 title the wide field is the main number and the letterbox and pan-scan fields (when the video allows them) add only
# non-zero numbers. Input: the 32-bit word, the picture shape ("4:3", "16:9" or None when it cannot be told) and whether letterbox
# and pan-scan are allowed. Output: (main numbers, all numbers); with no shape every non-zero field joins in, and the first field
# found is the main one. No side effects.
def subtitle_numbers(word, shape="16:9", letterbox=True, panscan=True):
    """(main, all) physical subtitle numbers of the track."""
    if not word & 0x80000000:
        return [], []
    four, wide, box, pan = [(word >> shift) & 0x1F for shift in (24, 16, 8, 0)]
    if shape == "4:3":
        return [four], [four]
    if shape == "16:9":
        extra = [n for n, allowed in ((box, letterbox), (pan, panscan)) if allowed and n != 0 and n != wide]
        return [wide], sorted({wide, *extra})
    found = sorted({n for n in (four, wide, box, pan) if n != 0} | {wide})
    return [wide], found


# Read a title set information file (VTS_nn_0.IFO).
# Input: the file's bytes and the title set number (for messages). Output: dict with chains, chain_order, ptt (chapters per
# title), cell_addresses, cell_address_shape, video, audio, subtitles. Raises DiscError for damage or a cut-short file.
def parse_vts(data, vts_number=1):
    """Everything VTS_nn_0.IFO says that the reader needs."""
    what = "VTS_%02d_0.IFO" % vts_number
    if _take(data, 0, 12, what) != b"DVDVIDEO-VTS":
        raise DiscError("%s is not a DVD-Video title set file." % what)
    last_ifo_sector = _num(data, 0x1C, 4, what)
    if len(data) < (last_ifo_sector + 1) * SECTOR:
        raise DiscError("%s is cut short (it is %d bytes but should be %d)." % (what, len(data), (last_ifo_sector + 1) * SECTOR))
    ptt_at, pgcit_at, cadt_at = [_num(data, off, 4, what) * SECTOR for off in (0xC8, 0xCC, 0xE0)]
    result = {"vts": vts_number, "chains": {}, "chain_order": [], "ptt": [], "cell_addresses": {}, "cell_address_shape": "none"}
    if pgcit_at:
        for index in range(_num(data, pgcit_at, 2, what)):
            entry_id = _num(data, pgcit_at + 8 + 8 * index, 1, what)
            offset = _num(data, pgcit_at + 8 + 8 * index + 4, 4, what)
            result["chains"][index + 1] = _parse_chain(data, pgcit_at + offset, index + 1, entry_id, what)
            result["chain_order"].append(index + 1)
    # Chapters (VTS_PTT_SRPT): per title a list of (chain number, programme number) pairs.
    if ptt_at:
        count = _num(data, ptt_at, 2, what)
        offsets = [_num(data, ptt_at + 8 + 4 * i, 4, what) for i in range(count)] + [_num(data, ptt_at + 4, 4, what) + 1]
        for index in range(count):
            start, stop = offsets[index], offsets[index + 1]
            if stop < start or (stop - start) % 4:
                raise DiscError("%s has a damaged chapter table." % what)
            result["ptt"].append([(_num(data, ptt_at + start + i, 2, what), _num(data, ptt_at + start + i + 2, 2, what))
                                  for i in range(0, stop - start, 4)])
    # Cell address table: one entry per cell, or on some discs one per contiguous piece of an interleaved cell.
    if cadt_at:
        end = _num(data, cadt_at + 4, 4, what) + 1
        pieces = {}
        for at in range(8, end - 11, 12):
            key = (_num(data, cadt_at + at, 2, what), _num(data, cadt_at + at + 2, 1, what))
            pieces.setdefault(key, []).append((_num(data, cadt_at + at + 4, 4, what), _num(data, cadt_at + at + 8, 4, what)))
        result["cell_addresses"] = pieces
        result["cell_address_shape"] = "one-per-piece" if any(len(v) > 1 for v in pieces.values()) else "one-per-cell"
    # Streams: video attributes at 0x200, audio count at 0x202 then eight 8-byte attributes from 0x204, subtitle count at
    # 0x254 then 32 six-byte attributes from 0x256 (libdvdread's layout).
    video = _take(data, 0x200, 2, what)
    pal = ((video[0] >> 4) & 3) == 1
    result["video"] = {"codec": "MPEG-2" if (video[0] >> 6) == 1 else "MPEG-1", "standard": "PAL" if pal else "NTSC",
                       "frame_rate": "25" if pal else "29.97", "aspect": "16:9" if ((video[0] >> 2) & 3) == 3 else "4:3",
                       "aspect_code": (video[0] >> 2) & 3, "letterbox_allowed": not video[0] & 1, "panscan_allowed": not video[0] & 2,
                       "picture": VIDEO_SIZES.get((pal, (video[1] >> 3) & 7), "unknown")}
    result["audio"], result["subtitles"] = [], []
    for index in range(min(_num(data, 0x202, 2, what), 8)):
        raw = _take(data, 0x204 + 8 * index, 8, what)
        result["audio"].append({"index": index, "codec": AUDIO_CODINGS.get(raw[0] >> 5, "unknown"), "channels": (raw[1] & 7) + 1,
                                "language": _language(raw[2:4]) if (raw[0] >> 2) & 3 == 1 else None})
    for index in range(min(_num(data, 0x254, 2, what), 32)):
        raw = _take(data, 0x256 + 6 * index, 6, what)
        result["subtitles"].append({"index": index, "codec": "picture subtitles",
                                    "language": _language(raw[2:4]) if raw[0] & 3 == 1 else None})
    return result


# ---------------------------------------------------------------------------------------------------------------------
# Navigation packs and scrambling marks.
# ---------------------------------------------------------------------------------------------------------------------

# Say whether a sector is a navigation pack (pack header, system header, then private stream 2 for PCI at 0x26 and DSI at 0x400).
# Input: sector bytes. Output: True or False. No side effects.
def is_nav_pack(sector):
    """A navigation pack has a pack start code, then two private-stream-2 packets."""
    return (len(sector) >= SECTOR and sector[0:4] == b"\x00\x00\x01\xba" and sector[38:42] == b"\x00\x00\x01\xbf"
            and sector[0x400:0x404] == b"\x00\x00\x01\xbf")


# Read the DSI fields this reader follows out of a navigation pack.
# Input: the 2048-byte sector. Output: a dict; addresses are relative to this pack's sector (signed). Raises DiscError if the
# sector is not a navigation pack. No side effects.
def parse_nav(sector):
    """DSI fields: category, unit end, slice end and next slice, angle table, next unit."""
    if not is_nav_pack(sector):
        raise DiscError("A sector that should start a video unit does not (the disc is damaged or not a normal DVD).")
    dsi = sector[0x407:]

    # Unsigned number inside the DSI data.
    def num(off, size):
        """DSI number at `off` from the start of the DSI data."""
        return int.from_bytes(dsi[off:off + size], "big")

    # Relative address as libdvdnav reads it: the top bit says "backward" and the other 31 bits are the size (NOT two's
    # complement); 0x7FFFFFFF means there is none. Forward addresses are unchanged. Output 0 means none.
    def rel(off):
        """Signed address from sign bit plus size."""
        value = num(off, 4)
        size = value & 0x7FFFFFFF
        if size == 0x7FFFFFFF:
            return 0
        return -size if value & 0x80000000 else size

    return {"own_sector": num(0x04, 4), "vobu_end": num(0x08, 4), "vob_id": num(0x18, 2), "cell_id": dsi[0x1B],
            "category": num(0x20, 2), "ilvu_end": num(0x22, 4), "next_ilvu": rel(0x26), "next_ilvu_size": num(0x2A, 2),
            "angles": [(rel(0xB4 + 6 * i), num(0xB8 + 6 * i, 2)) for i in range(9)], "next_vobu": num(0x13A, 4)}


# Say whether a pack's first packet has a flags byte and so can carry a scrambling mark.
# Input: sector bytes. Output: True or False. Padding (0xBE) and navigation (0xBF) packets never qualify.
def has_flags_byte(sector):
    """True for video 0xE0-0xEF, MPEG audio 0xC0-0xDF or private stream 1 0xBD right after the pack header."""
    if len(sector) < 0x15 or sector[14:17] != b"\x00\x00\x01":
        return False
    return sector[17] == 0xBD or 0xC0 <= sector[17] <= 0xEF


# Say whether a pack carries the scrambled mark (the two scrambling bits, mask 0x30, at byte 0x14).
# Input: sector bytes. Output: True or False. Only packs with a flags byte are looked at. No side effects.
def is_scrambled(sector):
    """True when a flags-byte pack has a non-zero scrambling field."""
    return has_flags_byte(sector) and bool(sector[0x14] & 0x30)


# ---------------------------------------------------------------------------------------------------------------------
# The disc on disk.
# ---------------------------------------------------------------------------------------------------------------------

# Read part of a title VOB file. EVERY read of video data goes through here so tests can count or refuse reads.
# Input: path, offset, length. Output: bytes. Raises OSError on a read error.
def _read_stream_bytes(path, offset, length):
    """`length` bytes of a VOB file starting at `offset`."""
    with open(path, "rb") as handle:
        handle.seek(offset)
        return handle.read(length)


# Hands out the disc's files and sectors, read-only, and counts every read of video data.
class DiscSource:
    """A VIDEO_TS folder opened for reading. It never writes anything."""

    # Find the VIDEO_TS folder from the path given (the folder itself, its parent, or a mounted image's top).
    # Input: the path. Raises DiscError when there is none.
    def __init__(self, path):
        """Locate VIDEO_TS (any letter case) and set the read counters."""
        self.path = os.path.abspath(path)
        self.video_ts = self._find_video_ts(self.path)
        # How many read calls and sectors of video data were read (information files are not counted).
        self.reads = 0
        self.sectors_read = 0
        self._vobs = {}

    # Look for the VIDEO_TS folder.
    # Input: a path. Output: the folder path. Raises DiscError.
    @staticmethod
    def _find_video_ts(path):
        """The folder that holds VIDEO_TS.IFO."""
        if not os.path.isdir(path):
            raise DiscError("That is not a folder. Give a DVD disc folder or a mounted disc or image.")
        if os.path.basename(path).upper() == "VIDEO_TS":
            return path
        for name in sorted(list_folder(path)):
            if name.upper() == "VIDEO_TS" and os.path.isdir(os.path.join(path, name)):
                return os.path.join(path, name)
        raise DiscError("No VIDEO_TS folder was found, so this does not look like a DVD-Video disc.")

    # Find a file in VIDEO_TS ignoring letter case (disc images often use capitals).
    # Input: file name. Output: real path or None.
    def find(self, name):
        """Case-insensitive file lookup in VIDEO_TS."""
        for entry in list_folder(self.video_ts):
            if entry.upper() == name.upper():
                return os.path.join(self.video_ts, entry)
        return None

    # Read a whole information file.
    # Input: file name. Output: bytes. Raises DiscError when it is missing or cannot be read.
    def read_info(self, name):
        """File contents of an IFO or BUP file."""
        path = self.find(name)
        if path is None:
            raise DiscError("The disc has no %s." % name)
        return read_capped(path, name)

    # The title VOB files of a title set in order with their sizes in sectors (files 1 to 9 as one run).
    # Input: title set number. Output: list of (path, first sector, sector count). Raises DiscError when there is none.
    def vob_files(self, vts):
        """VTS_nn_1.VOB to VTS_nn_9.VOB counted as one continuous run."""
        if vts in self._vobs:
            return self._vobs[vts]
        files, start = [], 0
        for part in range(1, 10):
            path = self.find("VTS_%02d_%d.VOB" % (vts, part))
            if path is None:
                break
            try:
                count = os.path.getsize(path) // SECTOR
            except OSError:
                raise DiscError("The disc's video %s." % READ_ERROR_TEXT)
            files.append((path, start, count))
            start += count
        if not files:
            raise DiscError("The disc has no video file for title set %d." % vts)
        self._vobs[vts] = files
        return files

    # Total sectors in a title set's video run.
    # Input: title set number. Output: int.
    def total_sectors(self, vts):
        """Sector count of VTS_nn_1.VOB to VTS_nn_9.VOB together."""
        files = self.vob_files(vts)
        return files[-1][1] + files[-1][2]

    # Read sectors from a title set's video run, across file boundaries.
    # Input: title set number, first sector, count. Output: bytes. Counts the read. Raises DiscError for addresses past the end
    # and for a read error (worded "could not be read; this often means copy protection").
    def read_sectors(self, vts, start, count=1):
        """Bytes of `count` sectors from `start`."""
        total = self.total_sectors(vts)
        if start < 0 or count < 0 or start + count > total:
            raise DiscError("The disc points past the end of its video file (sector %d of %d); it may be damaged or cut short." % (start + count, total))
        self.reads += 1
        self.sectors_read += count
        out, remaining, at = [], count, start
        for path, first, size in self.vob_files(vts):
            if remaining <= 0:
                break
            if at >= first + size:
                continue
            take = min(remaining, first + size - at)
            try:
                chunk = _read_stream_bytes(path, (at - first) * SECTOR, take * SECTOR)
            except OSError:
                raise DiscError("The disc's video %s." % READ_ERROR_TEXT)
            if len(chunk) != take * SECTOR:
                raise DiscError("The disc's video %s." % READ_ERROR_TEXT)
            out.append(chunk)
            at += take
            remaining -= take
        return b"".join(out)


# ---------------------------------------------------------------------------------------------------------------------
# The disc: description, protection verdict and the angle walker.
# ---------------------------------------------------------------------------------------------------------------------

# One opened DVD. Information files are parsed once in the constructor; nothing is written anywhere.
class DvdDisc:
    """A DVD-Video disc folder (or mounted image) with the reader's operations."""

    # Open the disc and read its information files (no video data is read here).
    # Input: the disc path. Raises DiscError for damaged or missing information files.
    def __init__(self, path):
        """Read the manager file and every title set file the title table names."""
        self.source = DiscSource(path)
        self.vmg = parse_vmg(self._read_info("VIDEO_TS.IFO", "VIDEO_TS.BUP", parse_vmg))
        self.vts = {}
        # Title sets the title table names but that are missing or damaged: number -> plain reason. Their titles are skipped.
        self.bad_sets = {}
        for number in sorted({t["vts"] for t in self.vmg["titles"]}):
            if number == 0:
                self.bad_sets[0] = "names title set 0, which does not exist"
                continue
            try:
                data = self._read_info("VTS_%02d_0.IFO" % number, "VTS_%02d_0.BUP" % number, lambda raw, n=number: parse_vts(raw, n))
                self.vts[number] = parse_vts(data, number)
            except DiscError as problem:
                self.bad_sets[number] = "needs title set %d, which could not be used (%s)" % (number, problem)
        self._verdict = None
        # Title sets whose cells were all sampled by the protection check and found unmarked.
        self._sampled_sets = set()

    # Read an information file and make sure it parses; fall back to its BUP backup copy when the IFO is unusable.
    # Input: IFO name, BUP name, parse function. Output: the bytes that parsed. Raises DiscError.
    def _read_info(self, name, backup, parser):
        """The IFO bytes, or the BUP bytes if the IFO is damaged and the backup is fine."""
        first = self.source.read_info(name)
        try:
            parser(first)
            return first
        except DiscError as problem:
            if self.source.find(backup) is None:
                raise
            try:
                second = self.source.read_info(backup)
                parser(second)
            except DiscError:
                raise problem
            return second

    # The cell key: the disc's own name for a piece of video, the same in every title that plays it.
    # Input: title set number, a parsed cell. Output: a tuple (title set, VOB id, cell id).
    @staticmethod
    def cell_key(vts, cell):
        """(title set, VOB id, cell id)."""
        return (vts, cell["vob_id"], cell["cell_id"])

    # Printable form of a cell key for the description ("vts01-vob1-cell3").
    # Input: key tuple. Output: str.
    @staticmethod
    def key_text(key):
        """Text name of a cell."""
        return "vts%02d-vob%d-cell%d" % key

    # Which angle each angle-block cell is: {cell index: (angle number, group)}.
    # Input: a parsed chain. Output: dict.
    @staticmethod
    def _angle_of(chain):
        """Angle numbers of the angle-block cells."""
        return {index: (position + 1, group) for group in chain["angle_groups"] for position, index in enumerate(group)}

    # The cells of a chain along one angle's path, in play order.
    # Input: parsed chain, angle wanted (1 to 9). Output: list of (cell, angle number used or None).
    def chain_path(self, chain, angle=1, start_cell=1):
        """Plain cells all play; in an angle block only the chosen angle's cell plays (angle 1 when the number is out of range,
        as libdvdnav does). Cells before `start_cell` (the cell of the title's first chapter) are left out."""
        angle_of = self._angle_of(chain)
        path = []
        for cell in chain["cells"]:
            if cell["index"] < start_cell:
                continue
            if cell["index"] not in angle_of:
                path.append((cell, None))
            else:
                number, group = angle_of[cell["index"]]
                wanted = angle if 1 <= angle <= len(group) else 1
                if number == wanted:
                    path.append((cell, number))
        return path

    # The cell number where a title's first chain starts playing: the cell of the programme its first chapter names (a TV-episode
    # disc keeps several titles inside one chain). An angle-block cell moves to the block's first cell.
    # Input: parsed title set, title number inside the set, the title's chain numbers. Output: cell number (1 when unknown).
    @staticmethod
    def _title_start(vts, vts_title, chain_numbers):
        """First cell of the title's first chain."""
        pairs = vts["ptt"][vts_title - 1] if 0 < vts_title <= len(vts["ptt"]) else []
        if not pairs or not chain_numbers or pairs[0][0] != chain_numbers[0]:
            return 1
        chain = vts["chains"][chain_numbers[0]]
        program = pairs[0][1]
        if not 0 < program <= len(chain["program_map"]):
            return 1
        cell_index = chain["program_map"][program - 1]
        for group in chain["angle_groups"]:
            if cell_index in group:
                return group[0]
        return max(1, cell_index)

    # The chains that make up a title in play order: those its chapters name, then next-chain links followed while the last
    # chain has no disc commands (never into another title's own entry chain).
    # Input: parsed title set, the title's number inside the set. Output: list of chain numbers.
    @staticmethod
    def _title_chains(vts, vts_title):
        """Chain numbers of a title."""
        numbers = []
        chapters = vts["ptt"][vts_title - 1] if 0 < vts_title <= len(vts["ptt"]) else []
        for chain_number, _program in chapters:
            if chain_number in vts["chains"] and chain_number not in numbers:
                numbers.append(chain_number)
        if not numbers:
            for number in vts["chain_order"]:
                if vts["chains"][number]["entry"] and vts["chains"][number]["title"] == vts_title:
                    numbers.append(number)
                    break
        while numbers:
            chain = vts["chains"][numbers[-1]]
            follow = chain["next_pgc"]
            target = vts["chains"].get(follow)
            if not follow or chain["pre"] or chain["post"] or chain["cell_commands"] or target is None or follow in numbers:
                break
            if target["entry"] and target["title"] != vts_title:
                break
            numbers.append(follow)
        return numbers

    # Build the description of one title (one "version").
    # Input: the title-table entry. Output: the version dict. Raises DiscError when the title names a missing title set.
    def _build_version(self, entry):
        """One title's full description in the shared shape."""
        vts_number = entry["vts"]
        vts = self.vts.get(vts_number)
        if vts is None:
            raise DiscError("Title %d %s." % (entry["number"], self.bad_sets.get(vts_number, "names title set %d, which the disc does not have" % vts_number)))
        chain_numbers = self._title_chains(vts, entry["vts_title"])
        start_cell = self._title_start(vts, entry["vts_title"], chain_numbers)
        total = self.source.total_sectors(vts_number)
        items, blocks, starts, warnings, missing = [], [], {}, [], []
        elapsed, counts, shuffled = 0.0, {"pre": 0, "post": 0, "cell": 0}, False
        for chain_number in chain_numbers:
            chain = vts["chains"][chain_number]
            starts[chain_number] = {}
            counts["pre"] += chain["pre"]
            counts["post"] += chain["post"]
            counts["cell"] += chain["cell_commands"]
            shuffled = shuffled or chain["playback_mode"] != 0
            for group in chain["angle_groups"]:
                if chain_number == chain_numbers[0] and group[-1] < start_cell:
                    continue
                cells = [chain["cells"][i - 1] for i in group]
                blocks.append({"chain": chain_number, "first_cell_index": group[0], "angle_count": len(group),
                               "seamless_angle_change": all(c["seamless_angle_change"] for c in cells),
                               "cells": [self.key_text(self.cell_key(vts_number, c)) for c in cells]})
            angle_of = self._angle_of(chain)
            for cell, angle in self.chain_path(chain, 1, start_cell if chain_number == chain_numbers[0] else 1):
                starts[chain_number][cell["index"]] = elapsed
                absent = cell["last_end"] >= total or cell["first"] > cell["last_end"]
                key = self.key_text(self.cell_key(vts_number, cell))
                if absent and key not in missing:
                    missing.append(key)
                # Same item fields as the Blu-ray reader, with the cell name in "clips"; "connection" is the cell's
                # seamless-play flag and "angle" is which angle of a block this cell is (None for a plain cell).
                # An angle block's item lists ALL the block's cells in "clips" (angle 1 first), as a Blu-ray multi-angle item does.
                group = angle_of[cell["index"]][1] if cell["index"] in angle_of else None
                clip_names = [self.key_text(self.cell_key(vts_number, chain["cells"][i - 1])) for i in group] if group else [key]
                items.append({"clips": clip_names, "angles": len(group) if group else 1, "connection": 5 if cell["seamless"] else 1, "seamless": cell["seamless"],
                              "seamless_angle_change": cell["seamless_angle_change"], "different_audios": False,
                              "in_seconds": 0.0, "out_seconds": cell["seconds"], "duration_seconds": cell["seconds"],
                              "start_seconds": round(elapsed, 3), "clip_missing": absent, "chain": chain_number,
                              "cell_index": cell["index"], "interleaved": cell["interleaved"],
                              "time_stamp_break": cell["time_stamp_break"], "angle": angle})
                elapsed += cell["seconds"]
        chapters, number = [], 0
        pairs = vts["ptt"][entry["vts_title"] - 1] if 0 < entry["vts_title"] <= len(vts["ptt"]) else []
        for chain_number, program in pairs:
            chain = vts["chains"].get(chain_number)
            if chain is None or chain_number not in starts or not 0 < program <= len(chain["program_map"]):
                warnings.append("A chapter points at a chain or programme that does not exist; it is left out.")
                continue
            cell_index = chain["program_map"][program - 1]
            # A chapter that starts on an angle other than angle 1 is placed at the start of the angle block.
            for group in chain["angle_groups"]:
                if cell_index in group:
                    cell_index = group[0]
            if cell_index not in starts[chain_number]:
                warnings.append("A chapter starts at a cell that does not exist; it is left out.")
                continue
            number += 1
            chapters.append({"number": number, "chain": chain_number, "program": program, "cell_index": cell_index,
                             "start_seconds": round(starts[chain_number][cell_index], 3)})
        reasons = []
        if entry["type_byte"] & 0x08:
            reasons.append("The title shows buttons that can jump elsewhere while it plays.")
        if entry["type_byte"] & 0x04:
            reasons.append("The disc says this title can jump, link or call other parts of the disc.")
        if entry["not_sequential"]:
            reasons.append("The disc says this title is not one sequential chain (it may loop, shuffle or use several chains).")
        if counts["pre"] or counts["post"] or counts["cell"]:
            reasons.append("The title's scenes carry disc commands that can choose what plays.")
        if shuffled:
            reasons.append("The title plays its programmes in random or shuffled order.")
        first = vts["chains"][chain_numbers[0]] if chain_numbers else None
        # "numbers" are the stream numbers the chain really sends this track as (a 16:9 disc can send one subtitle as two
        # streams, one for letterbox and one for pan-scan), so a stream found in the video is matched back to its track.
        audio = [dict(a, in_chain=bool(first and first["audio_control"][a["index"]] & 0x8000),
                      numbers=audio_numbers(first["audio_control"][a["index"]]) if first else []) for a in vts["audio"]]
        video_info = vts["video"]
        shape = video_info["aspect"] if video_info.get("aspect_code") in (0, 3) else None
        if shape is None:
            warnings.append("The title set does not say whether its picture is 4:3 or 16:9, so subtitle languages are matched by every "
                            "stream number the chain lists; check them.")
        subtitles = []
        for s in vts["subtitles"]:
            word = first["subtitle_control"][s["index"]] if first else 0
            main, every = subtitle_numbers(word, shape, video_info.get("letterbox_allowed", True), video_info.get("panscan_allowed", True))
            subtitles.append(dict(s, in_chain=bool(first and word & 0x80000000), numbers=every, main_numbers=main))
        return {"title": entry["number"], "playlist": "title%02d" % entry["number"], "id": "title%02d" % entry["number"],
                "vts": vts_number, "vts_title": entry["vts_title"], "duration_seconds": round(elapsed, 3),
                "chapters": chapters, "items": items, "chains": chain_numbers, "angle_blocks": blocks,
                "angles": max([entry["angles"]] + [b["angle_count"] for b in blocks] + [1]),
                "has_angles": bool(blocks) or entry["angles"] > 1,
                "seamless_joins": sum(1 for i in items if i["seamless"]), "has_interleaved": any(i["interleaved"] for i in items),
                "video": [dict(vts["video"])], "audio": audio, "subtitles": subtitles, "other": [], "sub_paths": [],
                "palette": dict((n, list(vts["chains"][n]["palette"])) for n in chain_numbers[:1]),
                "may_choose_scenes": bool(reasons), "may_choose_reasons": reasons,
                "not_one_sequential_chain": entry["not_sequential"], "command_counts": counts,
                "duplicate_of": None, "shares": [],
                # DVD name for the Blu-ray reader's "missing_clips": cells whose sectors lie past the end of the video file.
                "missing_cells": missing, "missing_clips": missing, "not_supported": [], "warnings": warnings}

    # Work out which titles are exact duplicates and which scenes versions share (angle 1 paths), by the shared rules.
    # Input: the list of version dicts (changed in place). Output: a note when the comparison was capped, else None.
    @staticmethod
    def _compare(versions):
        """Fill in duplicate_of and shares using each item's cell names (all angle cells of a block)."""
        keys = {v["id"]: [tuple(i["clips"]) for i in v["items"]] for v in versions}
        # Two titles with no items cannot be compared; give each its own key so they are never folded together.
        dups = {v["id"]: (tuple(keys[v["id"]]) or ("empty", v["id"])) for v in versions}
        return disc_common.compare_versions(versions, keys, dups)

    # Build the shared disc description (same top-level keys as disc_bluray.describe_disc). A protected disc returns early
    # with versions == [] and no video data beyond the sample the verdict needed.
    # Input: nothing. Output: dict. Never raises for damaged files: they are reported in "errors" with readable False.
    def describe(self):
        """The plan's disc description for this DVD."""
        try:
            verdict = self.check_protection()
        except DiscError as problem:
            # Damaged addresses or a cut-short video file: nothing can be listed safely.
            return {"kind": "dvd", "path": os.path.dirname(self.source.video_ts),
                    "protection": {"protected": False, "reasons": [], "message": "", "stream_data_read": True},
                    "readable": False, "supported": False, "unsupported": [], "notes": [], "warnings": [], "errors": [str(problem)],
                    "programs": {"movie_objects": 0, "bdj_titles": 0, "index_complete": False, "uses_programs": None},
                    "cell_address_shape": "none", "versions": []}
        result = {"kind": "dvd", "path": os.path.dirname(self.source.video_ts), "protection": verdict,
                  "readable": not verdict["protected"], "supported": True, "unsupported": [], "notes": [], "warnings": [], "errors": [],
                  "programs": {"movie_objects": 0, "bdj_titles": 0, "index_complete": True, "uses_programs": None},
                  "cell_address_shape": "none", "versions": []}
        if verdict["protected"]:
            result["supported"] = False
            result["errors"].append(verdict["message"])
            return result
        versions = []
        try:
            for entry in self.vmg["titles"]:
                if entry["vts"] not in self.vts:
                    # A title that names a missing or damaged title set is skipped; the others are still listed.
                    result["notes"].append("Title %d %s, so it was skipped." % (
                        entry["number"], self.bad_sets.get(entry["vts"], "names title set %d, which the disc does not have" % entry["vts"])))
                    continue
                versions.append(self._build_version(entry))
        except DiscError as problem:
            result["errors"].append(str(problem))
            result["readable"] = False
            return result
        if not versions:
            result["errors"].append("No title on this disc could be read%s." % ((" (" + "; ".join(sorted(set(self.bad_sets.values()))) + ")") if self.bad_sets else ""))
            result["readable"] = False
            return result
        capped = self._compare(versions)
        if capped:
            result["notes"].append(capped)
        result["warnings"].extend(verdict.get("warnings", []))
        shapes = {v["cell_address_shape"] for v in self.vts.values()}
        result["cell_address_shape"] = "one-per-piece" if "one-per-piece" in shapes else "one-per-cell"
        # Disc commands: counted once per chain used by any title (movie_objects mirrors the Blu-ray key).
        used = {(v["vts"], c) for v in versions for c in v["chains"]}
        result["programs"]["movie_objects"] = sum(self.vts[n]["chains"][c]["pre"] + self.vts[n]["chains"][c]["post"]
                                                  + self.vts[n]["chains"][c]["cell_commands"] for n, c in used)
        result["programs"]["uses_programs"] = bool(result["programs"]["movie_objects"])
        for version in versions:
            for text in version["warnings"]:
                result["notes"].append("Title %d: %s" % (version["title"], text))
                result["warnings"].append("Title %d: %s" % (version["title"], text))
        if any(v["may_choose_scenes"] for v in versions):
            result["notes"].append("Some titles may choose scenes while they play, using the disc's own programs. The straight path is listed.")
        result["versions"] = sorted(versions, key=lambda v: (-v["duration_seconds"], v["title"]))
        return result

    # --- protection ---------------------------------------------------------------------------------------------------

    # Every distinct cell of a title set with its first and last sector.
    # Input: title set number. Output: list of (key, first, last).
    def _all_cells(self, vts_number):
        """Every cell of every chain once."""
        seen, out = set(), []
        for number in self.vts[vts_number]["chain_order"]:
            for cell in self.vts[vts_number]["chains"][number]["cells"]:
                key = self.cell_key(vts_number, cell)
                if key not in seen:
                    seen.add(key)
                    out.append((key, cell["first"], cell["last_end"]))
        return out

    # Look for copy-protection marks before any data is handed out. Samples packs of every cell of every title set: eight
    # sectors at the cell's start and up to eight single sectors spread over it; stops at the first mark. Nothing is decrypted.
    # Input: nothing. Output: {"protected", "reasons", "message", "stream_data_read", "sampled_packs", "reads"}; cached.
    def check_protection(self):
        """The protection verdict (same keys as disc_bluray.check_protection, plus sampled_packs and reads)."""
        if self._verdict is not None:
            return self._verdict
        before = self.source.reads
        sampled, reasons, message = 0, [], ""
        try:
            for vts_number in sorted(self.vts):
                if reasons:
                    break
                total = self.source.total_sectors(vts_number)
                for _key, first, last in self._all_cells(vts_number):
                    if first > last or last >= total:
                        raise DiscError("A scene on the disc points past the end of its video file; the disc may be damaged or cut short.")
                    head = self.source.read_sectors(vts_number, first, min(8, last - first + 1))
                    sectors = [head[i:i + SECTOR] for i in range(0, len(head), SECTOR)]
                    spots = sorted({first + (last - first) * i // 9 for i in range(1, 9)})
                    sectors += [self.source.read_sectors(vts_number, spot, 1) for spot in spots if spot > first + 7]
                    for sector in sectors:
                        sampled += has_flags_byte(sector)
                        if is_scrambled(sector):
                            reasons, message = ["scrambled"], PROTECTED_TEXT
                            break
                    if reasons:
                        break
                if not reasons:
                    self._sampled_sets.add(vts_number)
        except DiscError as problem:
            # A read error is not proof of protection; it is reported as "could not be read; this often means copy protection".
            if READ_ERROR_TEXT in str(problem):
                reasons, message = ["read_error"], str(problem) + " " + PROTECTED_TEXT
            else:
                raise
        warnings = []
        if not reasons and sampled == 0:
            warnings.append("No readable data was found to check for copy protection; the disc is treated as unprotected. "
                            "Please be sure of where it came from.")
        self._verdict = {"protected": bool(reasons), "reasons": reasons, "message": message,
                         "stream_data_read": self.source.reads > before, "sampled_packs": sampled,
                         "reads": self.source.reads - before, "warnings": warnings}
        if reasons:
            self._sampled_sets = set()
        return self._verdict

    # --- the angle walker ---------------------------------------------------------------------------------------------

    # Add a run to a list, merging with the previous one when they touch.
    # Input: list of (start, end), new start and end (inclusive). Output: nothing (the list changes).
    @staticmethod
    def _add_run(runs, start, end):
        """Append (start, end) or extend the last run."""
        if runs and runs[-1][1] + 1 == start:
            runs[-1] = (runs[-1][0], end)
        else:
            runs.append((start, end))

    # The sector span of a cell according to the cell address table (hull of its entries), or None when the table has no
    # entry for it. Works for one entry per cell and for one entry per contiguous piece.
    # Input: title set number, a cell. Output: (first, last) or None.
    def _cell_hull(self, vts_number, cell):
        """The cell's address-table span."""
        pieces = self.vts[vts_number]["cell_addresses"].get((cell["vob_id"], cell["cell_id"]))
        return (min(p[0] for p in pieces), max(p[1] for p in pieces)) if pieces else None

    # Walk one cell and give the sector runs to read for it. A plain cell is one run. An interleaved cell is walked slice by
    # slice: read the navigation pack at the slice start, take the slice's end from it, then jump to the next slice of the same
    # angle or scene (in an angle block, the chosen angle's own entry of the pack's angle table), until the cell's last sector.
    # Input: title set number, a parsed cell, the angle number inside its block (or None). Output: list of (start, end).
    # Raises DiscError on a loop, a bad address or a sector that is not a navigation pack.
    def walk_cell(self, vts_number, cell, angle_number=None):
        """Sector runs of one cell."""
        self._require_unprotected(vts_number)
        if not cell["interleaved"]:
            return [(cell["first"], cell["last_end"])]
        hull = self._cell_hull(vts_number, cell) or (cell["first"], cell["last_end"])
        low, high = min(hull[0], cell["first"]), max(hull[1], cell["last_end"])
        total = self.source.total_sectors(vts_number)
        runs, seen, at = [], set(), cell["first"]
        while True:
            if at in seen or at < low or at > high or at >= total:
                raise DiscError("The disc's scene addresses loop or lead outside a scene; the disc may be damaged.")
            seen.add(at)
            nav = parse_nav(self.source.read_sectors(vts_number, at, 1))
            if not nav["category"] & 0x4000:
                # Not an interleaved unit after all: the rest of the cell is one run.
                self._add_run(runs, at, cell["last_end"])
                return runs
            end = at + nav["ilvu_end"]
            if end < at or end > high or end >= total:
                raise DiscError("A slice on the disc ends outside its scene; the disc may be damaged.")
            self._add_run(runs, at, end)
            if end >= cell["last_end"]:
                return runs
            step = nav["next_ilvu"]
            if angle_number is not None and nav["angles"][angle_number - 1][0] > 0:
                step = nav["angles"][angle_number - 1][0]
            if step <= 0:
                raise DiscError("A scene ends before its last sector; the disc may be damaged.")
            at += step

    # The sector runs of one title for one chosen angle, scene by scene.
    # Input: the disc title number, the angle (1 to 9; more than a block has uses that block's last angle). Output: a list of
    # segments {"vts", "chain", "cell_index", "key", "angle", "runs", "seconds", "seamless", "interleaved", "time_stamp_break"};
    # stage 4 splits its pieces wherever time_stamp_break is true. Raises DiscError.
    def angle_runs(self, title_number, angle=1):
        """The runs that make up the title along one angle."""
        self._require_unprotected(None)
        entry = next((t for t in self.vmg["titles"] if t["number"] == title_number), None)
        if entry is None:
            raise DiscError("The disc has no title %d." % title_number)
        vts = self.vts.get(entry["vts"])
        if vts is None:
            raise DiscError("Title %d names a title set the disc does not have." % title_number)
        segments = []
        chains = self._title_chains(vts, entry["vts_title"])
        start = self._title_start(vts, entry["vts_title"], chains)
        for chain_number in chains:
            for cell, used in self.chain_path(vts["chains"][chain_number], angle, start if chain_number == chains[0] else 1):
                segments.append({"vts": entry["vts"], "chain": chain_number, "cell_index": cell["index"],
                                 "key": self.cell_key(entry["vts"], cell), "angle": used,
                                 "runs": self.walk_cell(entry["vts"], cell, used), "seconds": cell["seconds"],
                                 "seamless": cell["seamless"], "interleaved": cell["interleaved"],
                                 "time_stamp_break": cell["time_stamp_break"]})
        return segments

    # Run the protection check and refuse (DiscProtected) when it found marks, or when the check never sampled the given title set.
    # Input: a title set number, or None to ask only for the disc-wide verdict. Output: nothing.
    def _require_unprotected(self, vts_number):
        """Raise unless the disc is checked and unmarked (and the named title set was among the sampled ones)."""
        verdict = self.check_protection()
        if verdict["protected"]:
            raise DiscProtected(verdict["message"], verdict)
        if vts_number is not None and vts_number not in self._sampled_sets:
            raise DiscProtected("Title set %d was not checked for copy protection, so it is not read." % vts_number, verdict)

    # Hand back the bytes of some runs in order, in pieces of at most READ_CHUNK_SECTORS sectors. Refuses first when the
    # disc shows protection marks.
    # Input: title set number, list of (start, end) runs. Output: yields bytes. Raises DiscProtected or DiscError.
    def read_runs(self, vts_number, runs):
        """The disc data of the runs (stage 4 saves these; tests compare them with the clips that went in)."""
        self._require_unprotected(vts_number)
        for start, end in runs:
            at = start
            while at <= end:
                count = min(READ_CHUNK_SECTORS, end - at + 1)
                yield self.source.read_sectors(vts_number, at, count)
                at += count


# Describe a DVD disc folder: every title with what can be saved from it, and the protection verdict.
# Input: a disc folder (the folder holding VIDEO_TS, or VIDEO_TS itself), mounted read-only by the caller if it came from an
# image. Output: dict like disc_bluray.describe_disc: kind "dvd", path, protection {protected, reasons, message,
# stream_data_read, sampled_packs, reads}, readable, supported, unsupported, notes, errors, programs {movie_objects (disc
# commands), bdj_titles (always 0), index_complete, uses_programs}, cell_address_shape ("one-per-cell" or "one-per-piece"),
# versions: longest first, each {title, playlist/id ("title01"), vts, vts_title, duration_seconds, chapters, items, chains,
# angle_blocks, angles, has_angles, seamless_joins, has_interleaved, video, audio, subtitles, other, sub_paths, palette,
# may_choose_scenes, may_choose_reasons, not_one_sequential_chain, command_counts, duplicate_of (id or None), shares
# ([{with, same_items, shared_clips, shared_seconds, different_here}]), missing_cells (also under the Blu-ray name
# missing_clips: cells whose sectors lie past the end of the video file), not_supported, warnings}. Each item: {clips (the
# cell's name "vtsNN-vobN-cellN"), angles, connection (5 seamless, 1 plain), seamless, seamless_angle_change,
# different_audios, in_seconds, out_seconds, duration_seconds, start_seconds, clip_missing, chain, cell_index, interleaved,
# time_stamp_break, angle (which angle of a block this cell is, or None)}. A refused or damaged disc returns early with
# versions == [] and the reason in "errors". Raises DiscError only when the path is not a folder holding VIDEO_TS.
def describe_disc(path):
    """The plan's disc description for a DVD."""
    try:
        disc = DvdDisc(path)
    except DiscError as problem:
        # Not a disc folder at all is an error for the caller; damaged information files are reported in the result.
        source = DiscSource(path)
        return {"kind": "dvd", "path": os.path.dirname(source.video_ts),
                "protection": {"protected": False, "reasons": [], "message": "", "stream_data_read": False},
                "readable": False, "supported": False, "unsupported": [], "notes": [], "warnings": [], "errors": [str(problem)],
                "programs": {"movie_objects": 0, "bdj_titles": 0, "index_complete": False, "uses_programs": None},
                "cell_address_shape": "none", "versions": []}
    return disc.describe()


# Decide whether the disc looks protected. Input: a disc folder. Output: the verdict dict (see DvdDisc.check_protection);
# a disc whose information files are damaged raises DiscError.
def check_protection(path):
    """The protection verdict alone."""
    return DvdDisc(path).check_protection()
