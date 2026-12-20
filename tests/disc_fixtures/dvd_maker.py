# Test-only maker for a tiny DVD-Video folder with angles, seamless branching and command-driven or chained titles.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Writes a small DVD-Video disc folder (VIDEO_TS) from tiny FFmpeg clips plus our own IFO writer and interleaver.

What the disc holds (one title set, cell numbers are the disc's own):
  cell 1  intro            shared by every title; ends with a padding pack (so padding packs are present)
  cells 2-4  the angle block: angle 1, 2, 3 of one scene, interleaved in three slices each, seamless angle change
  cell 5  outro            shared by every title, plain
  cells 6 and 7  a seamless branch: the theatrical scene (6) and the director's-cut scene (7), interleaved in two slices
Chains (program chains, PGCs) and titles:
  title 1 "theatrical": PGC 1, cells 1, 2, 3, 4, 5, 6 (one sequential chain)
  title 2 "director's cut": PGC 2, cells 1, 2, 3, 4, 5, 7 (shares cells 1 to 5 with title 1)
  title 3 "chosen by commands": PGC 3, same cells as title 1, disc commands in the chain and on cell 5; its title type says
          "not one sequential chain"
  title 4 "chained": PGC 4 (cells 1 to 4) whose next-PGC link points at PGC 5 (cells 5 and 6); also "not one sequential chain"
The layouts follow the public descriptions cited in the plan (dvd.sourceforge.net pgc, dsi_pkt). The navigation packs are ours:
FFmpeg's own are empty, so every sector address, interleaved-slice field and angle table here is written by this file.
Cell sector addresses count from the start of VTS_01_1.VOB (VOB files 1 to 9 would count as one run; menus are separate).
Fields whose exact bits could not be confirmed without a real disc are named in comments and are for the stage 8 real-disc check.
Test only; it is never shipped, and it writes no protection of any kind.
"""
# os for folders, struct for bytes, subprocess for the ISO helper.
import os
import struct
import subprocess

# The clip maker.
from . import clips, spu

# One DVD sector, in bytes.
SECTOR = 2048
# How many data sectors go in one slice of a plain cell.
PLAIN_SLICE = 4
# Slices per angle cell in the angle block and per scene cell in the branch block.
ANGLE_SLICES = 3
BRANCH_SLICES = 2
# Sectors of the manager set: the IFO (three sectors) and its BUP copy.
VMG_SECTORS = 6
# Cell category bytes (plan section 3): bits 7-6 block mode, 5-4 block type, 3 seamless, 2 interleaved, 1 time-stamp break,
# 0 seamless angle change.
CAT_PLAIN = 0x00
CAT_ANGLE_FIRST = 0x5D
CAT_ANGLE_MIDDLE = 0x9D
CAT_ANGLE_LAST = 0xDD
CAT_BRANCH = 0x0E
# The disc commands are written as do-nothing commands (all zero bytes, the disc's NOP); only their count and place matter here.
PRE_COMMANDS = [bytes(8), bytes(8)]
CELL_COMMANDS = [bytes(8)]
# Colours and tone pitches of the clips, so every scene looks and sounds different.
SCENES = {
    "intro": ("blue", 440), "angle1": ("red", 520), "angle2": ("green", 600), "angle3": ("yellow", 680),
    "outro": ("gray", 440), "theatrical": ("orange", 760), "directors": ("purple", 840),
}
# PGC header offsets (dvd.sourceforge.net pgc): next-PGC number, and the four table offsets.
OFF_NEXT_PGC = 0x9C
OFF_TABLES = 0xE4
PGC_HEADER_SIZE = 0xEC
# Title type byte: bit 6 (0x40) set means the title is NOT one sequential chain; bit 0 is "time play and search prohibited"
# and is left clear. Bits 3 (buttons that jump) and 2 (jump, link or call in the title domain) are clear too, so a plain title
# is not flagged as one that may choose scenes.
TITLE_SEQUENTIAL = 0x00
TITLE_NOT_SEQUENTIAL = 0x40
# The chains: number -> (cells in order, cell numbers where each chapter (program) starts, has commands, next PGC number).
CHAINS = {
    1: ([1, 2, 3, 4, 5, 6], [1, 2, 5, 6], False, 0),
    2: ([1, 2, 3, 4, 5, 7], [1, 2, 5, 7], False, 0),
    3: ([1, 2, 3, 4, 5, 6], [1, 5], True, 0),
    4: ([1, 2, 3, 4], [1, 2], False, 5),
    5: ([5, 6], [5], False, 0),
}
# The titles: number -> (chain numbers in play order, type byte, angle count).
TITLES = {1: ([1], TITLE_SEQUENTIAL, 3), 2: ([2], TITLE_SEQUENTIAL, 3), 3: ([3], TITLE_NOT_SEQUENTIAL, 3),
          4: ([4, 5], TITLE_NOT_SEQUENTIAL, 3)}

# Set while build_dvd(rich=True, realistic=True) runs: each scene follows SUBTITLE_PLAN instead of having an early subtitle.
REALISTIC_SUBTITLES = False
# The realistic disc's subtitles per scene: "early" (one at the start), "late" (the first one after about 6 MB of other data)
# or "none" (the scene has no subtitle at all). An angle scene or a branch scene that is not listed has an early one.
SUBTITLE_PLAN = {"intro": "late", "angle2": "none", "outro": "none", "directors": "none"}
# Seconds of heavy video in the realistic disc's first scene.
HEAVY_SECONDS = 8

# Set while build_dvd(rich=True) runs: the disc then also has an English audio track, a French picture-subtitle track (one subtitle
# in every scene) and a colour palette in every chain. Off for every other test disc, which stay as they were.
RICH = False

# Optional override of each title's chapters: title number -> list of (chain number, program number). None means "every program
# of every chain the title lists" (the normal disc). The episodes variant below sets it.
TITLE_CHAPTERS = None


# Turn a number of seconds into the 4 bytes of DVD playing time (BCD hours, minutes, seconds, frames with 25 fps flag).
# Input: whole seconds. Output: 4 bytes. No side effects.
def bcd_time(seconds):
    """DVD playback time bytes for a whole number of seconds at 25 frames a second."""
    # Split into hours, minutes, seconds.
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    # Each part as two BCD digits; frames are 0 with the 25 fps flag (binary 01) in the top bits.
    return bytes([(hours // 10) << 4 | hours % 10, (minutes // 10) << 4 | minutes % 10,
                  (secs // 10) << 4 | secs % 10, 0x40])


# Encode a clock value into the 6 bytes of an MPEG-2 pack header.
# Input: base count in 90 kHz ticks. Output: 6 bytes. No side effects.
def _scr_bytes(base):
    """MPEG-2 SCR field bytes with extension 0."""
    value = (0b01 << 46) | (((base >> 30) & 0x7) << 43) | (1 << 42) | (((base >> 15) & 0x7FFF) << 27) | (1 << 26) \
            | ((base & 0x7FFF) << 11) | (1 << 10) | (0 << 1) | 1
    return value.to_bytes(6, "big")


# Read the clock count back out of the 6 bytes of an MPEG-2 pack header.
# Input: 6 bytes. Output: the 33-bit base count. No side effects.
def _scr_base(raw):
    """The base clock of a pack header's SCR field."""
    value = int.from_bytes(raw, "big")
    return (((value >> 43) & 0x7) << 30) | (((value >> 27) & 0x7FFF) << 15) | ((value >> 11) & 0x7FFF)


# Build one navigation pack: pack header, system header, a PCI packet and a DSI packet, 2048 bytes in all.
# The PCI data starts at byte 0x2D and the DSI data at byte 0x407 of the pack. All addresses are in sectors; ILVU, angle and
# next/previous-unit addresses are relative to this pack's own sector.
# Input: system header, this pack's sector, the 6 clock bytes to use, cell number, a dict of fields (see _build_vob).
# Output: 2048 bytes.
def _nav_pack(system_header, lbn, scr, cell_id, fields):
    """A navigation pack carrying the disc position fields a reader follows."""
    # Pack header: start code, the clock of the data packs that follow, the DVD's fixed mux rate, one stuffing byte.
    pack = b"\x00\x00\x01\xba" + scr + b"\x01\x89\xc3" + b"\xf8"
    clock = _scr_base(scr) & 0xFFFFFFFF
    # PCI packet: private stream 2, length 980, sub-stream 0. 0x00 sector number, 0x08 user-operation mask (0), 0x0C start
    # time and 0x10 end time.
    pci = bytearray(979)
    struct.pack_into(">I", pci, 0, lbn)
    struct.pack_into(">II", pci, 0x0C, clock, clock + 9)
    pci_pes = b"\x00\x00\x01\xbf" + struct.pack(">H", 980) + b"\x00" + bytes(pci)
    # DSI data (1017 bytes), then its packet: private stream 2, length 1018, sub-stream 1.
    dsi = bytearray(1017)
    # 0x00 clock, 0x04 own sector number, 0x08 end of this unit relative to this sector.
    struct.pack_into(">III", dsi, 0, clock, lbn, fields["size"] - 1)
    # 0x18 VOB number 1, 0x1B cell number.
    struct.pack_into(">H", dsi, 0x18, 1)
    dsi[0x1B] = cell_id
    if fields["interleaved"]:
        # 0x20 category: 0x4000 in an interleaved block, 0x2000 first unit of a slice, 0x1000 last unit of a slice.
        category = 0x4000 | (0x2000 if fields["first_in_slice"] else 0) | (0x1000 if fields["last_in_slice"] else 0)
        struct.pack_into(">H", dsi, 0x20, category)
        # 0x22 end of this slice relative to this sector, 0x26 start of the next slice of the same angle or scene (0 =
        # none), 0x2A size of that next slice in sectors.
        struct.pack_into(">I", dsi, 0x22, fields["slice_end"])
        struct.pack_into(">I", dsi, 0x26, fields["next_slice"][0])
        struct.pack_into(">H", dsi, 0x2A, fields["next_slice"][1])
    # 0xB4: for angles 1 to 9, where that angle continues (4 bytes) and its slice size (2 bytes).
    for index, (address, length) in enumerate(fields["angle_table"]):
        struct.pack_into(">IH", dsi, 0xB4 + index * 6, address, length)
    # 0x13A next unit and 0x13E previous unit of the same cell or angle: high bit set plus the distance, or 0x3FFFFFFF at the
    # cell's last (next) or first (previous) unit.
    struct.pack_into(">II", dsi, 0x13A, fields["next_unit"], fields["prev_unit"])
    dsi_pes = b"\x00\x00\x01\xbf" + struct.pack(">H", 1018) + b"\x01" + bytes(dsi)
    return pack + system_header + pci_pes + dsi_pes


# Make a padding sector, which brings every slice of one block up to the same size.
# Input: the 6 clock bytes to stamp it with (none: clock zero, as some real discs do). Output: 2048 bytes. No side effects.
def _padding_sector(scr=None):
    """A pack holding one padding packet (stream 0xBE, filled with 0xFF; it has no flags byte)."""
    header = b"\x00\x00\x01\xba" + (scr if scr is not None else _scr_bytes(0)) + b"\x01\x89\xc3" + b"\xf8"
    return header + b"\x00\x00\x01\xbe" + struct.pack(">H", SECTOR - 14 - 6) + b"\xff" * (SECTOR - 14 - 6)


# Split a clip into its sectors, dropping FFmpeg's empty navigation placeholders (we write our own).
# Input: clip bytes. Output: (system header bytes, list of 2048-byte data sectors). No side effects.
def _clip_sectors(clip):
    """Data sectors of a clip and the system header FFmpeg used."""
    sectors = [clip[i:i + SECTOR] for i in range(0, len(clip), SECTOR)]
    # A placeholder has a private-stream-2 start code right after the 38 bytes of pack and system header.
    nav = [s for s in sectors if s[38:42] == b"\x00\x00\x01\xbf"]
    data = [s for s in sectors if s[38:42] != b"\x00\x00\x01\xbf"]
    return nav[0][14:38], data


# Divide a list into nearly equal contiguous pieces; early pieces take the extras.
# Input: a list and a piece count. Output: a list of lists. No side effects.
def _split(items, pieces):
    """Split items into `pieces` contiguous chunks."""
    base, extra = divmod(len(items), pieces)
    out = []
    start = 0
    for i in range(pieces):
        size = base + (1 if i < extra else 0)
        out.append(items[start:start + size])
        start += size
    return out


# Build the whole disc content: the VOB bytes and a description of every cell.
# Input: seconds per clip. Output: (vob bytes, dict cell -> positions, total sectors, list of navigation sectors).
def _build_vob(seconds):
    """Lay the clips out as navigation packs and data sectors, interleaving the angle and branch blocks.

    Every unit (VOBU) is one navigation pack plus data. In an interleaved block each slice (ILVU) is two units long, so a
    slice's first unit and last unit differ and the last one can be a jump point for angle changes."""
    made = {name: _clip_sectors(clips.dvd_clip(colour, seconds, pitch)) for name, (colour, pitch) in SCENES.items()}
    if RICH and REALISTIC_SUBTITLES:
        # The first scene is heavy (about 20 MB), so its subtitle can come after FFmpeg's look-ahead has ended.
        made["intro"] = _clip_sectors(clips.dvd_clip_heavy(SCENES["intro"][0], HEAVY_SECONDS, SCENES["intro"][1]))
    system_header = made["intro"][0]
    pad = _padding_sector()
    if RICH:
        # One subtitle in every scene, shown at the start of the picture (0.6 s on the clip's clock), stamped with the clock of
        # the pack before it. The realistic disc (REALISTIC_SUBTITLES) instead gives each scene its own plan, see below.
        for name, (head, data) in list(made.items()):
            data = list(data)
            plan = SUBTITLE_PLAN.get(name, "early") if REALISTIC_SUBTITLES else "early"
            if plan == "early":
                data.insert(1, spu.subpicture_pack(data[0][4:10], 54000))
            elif plan == "late":
                # The scene's first subtitle comes only after about 5.3 MB of other data (padding packs on the same clock), which
                # is past the distance FFmpeg looks ahead to list a piece's tracks: the listing misses the track.
                # The first scene's subtitle comes 30% of the way in (past 5 MB, FFmpeg's look-ahead) and well before the end
                # (FFmpeg also reads the last few megabytes to find the length), so the piece's track list misses it.
                at = int(len(data) * 0.3)
                data.insert(at, spu.subpicture_pack(data[at - 1][4:10], 54000))
            made[name] = (head, data)
    units = []

    # Add the units of a plain cell (one lane, no group, so not interleaved); optionally end with a padding pack.
    def plain(cell, name, end_pad=False):
        count = max(1, -(-len(made[name][1]) // PLAIN_SLICE))
        parts = _split(made[name][1], count)
        if end_pad:
            parts[-1] = list(parts[-1]) + [pad]
        for part in parts:
            units.append({"cell": cell, "group": None, "lane": cell, "slice": 0, "data": list(part)})

    # Add an interleaved block: slices of every lane alternate, every round padded to its longest slice. Each slice is two
    # units; padding goes at the end of the slice's last unit.
    def block(group, cells_and_names, slices):
        lanes = [(cell, _split(made[name][1], slices * 2)) for cell, name in cells_and_names]
        for index in range(slices):
            longest = max(len(chunk[2 * index]) + len(chunk[2 * index + 1]) for _, chunk in lanes)
            for cell, chunk in lanes:
                first, second = list(chunk[2 * index]), list(chunk[2 * index + 1])
                second += [pad] * (longest - len(first) - len(second))
                units.append({"cell": cell, "group": group, "lane": cell, "slice": index, "data": first})
                units.append({"cell": cell, "group": group, "lane": cell, "slice": index, "data": second})

    plain(1, "intro", end_pad=True)
    block("angles", [(2, "angle1"), (3, "angle2"), (4, "angle3")], ANGLE_SLICES)
    plain(5, "outro")
    block("branch", [(6, "theatrical"), (7, "directors")], BRANCH_SLICES)

    # Positions and sizes (one navigation pack plus the data).
    position = 0
    for unit in units:
        unit["pos"] = position
        unit["size"] = 1 + len(unit["data"])
        position += unit["size"]
    # Units of each lane in order, and the slices (runs of units with the same lane and slice number).
    chains = {}
    slices = {}
    for unit in units:
        chains.setdefault(unit["lane"], []).append(unit)
        slices.setdefault((unit["lane"], unit["slice"]), []).append(unit)

    # Start sector, size and last sector of a lane's slice, or None when that slice does not exist.
    def slice_of(lane, index):
        members = slices.get((lane, index))
        if not members:
            return None
        return members[0]["pos"], members[-1]["pos"] + members[-1]["size"] - members[0]["pos"], members[-1]["pos"] + members[-1]["size"] - 1

    out = bytearray()
    for unit in units:
        chain = chains[unit["lane"]]
        at = chain.index(unit)
        fields = {"size": unit["size"], "interleaved": unit["group"] is not None, "angle_table": [(0, 0)] * 9,
                  "next_slice": (0, 0), "slice_end": 0, "first_in_slice": False, "last_in_slice": False,
                  "next_unit": 0x80000000 | (chain[at + 1]["pos"] - unit["pos"]) if at + 1 < len(chain) else 0x3FFFFFFF,
                  "prev_unit": 0x80000000 | (unit["pos"] - chain[at - 1]["pos"]) if at > 0 else 0x3FFFFFFF}
        if fields["interleaved"]:
            members = slices[(unit["lane"], unit["slice"])]
            fields["first_in_slice"] = members[0] is unit
            fields["last_in_slice"] = members[-1] is unit
            fields["slice_end"] = members[-1]["pos"] + members[-1]["size"] - 1 - unit["pos"]
            following = slice_of(unit["lane"], unit["slice"] + 1)
            if following:
                fields["next_slice"] = (following[0] - unit["pos"], following[1])
            if unit["group"] == "angles":
                # For angles 1 to 3 (cells 2 to 4): where each continues from here (its next slice).
                for angle, cell in enumerate((2, 3, 4)):
                    later = slice_of(cell, unit["slice"] + 1)
                    if later:
                        fields["angle_table"][angle] = (later[0] - unit["pos"], later[1])
        # The clock of the first real data pack of this unit (a unit holding only padding uses clock 0).
        scr = next((d[4:10] for d in unit["data"] if d[14:18] != b"\x00\x00\x01\xbe"), None)
        scr = scr or _scr_bytes(0)
        out += _nav_pack(system_header, unit["pos"], scr, unit["cell"], fields)
        for sector in unit["data"]:
            out += sector
    cells = {}
    for cell, chain in sorted(chains.items()):
        first, last = chain[0], chain[-1]
        first_slice = slice_of(cell, 0)
        cells[cell] = {
            "first": first["pos"], "last_start": last["pos"], "last_end": last["pos"] + last["size"] - 1,
            "first_ilvu_end": first_slice[2] if first["group"] else 0,
        }
    return bytes(out), cells, position, [u["pos"] for u in units]


# Write one program chain (header, commands if any, program map, cell playback and cell position tables).
# Input: chain number, the cell table, seconds per clip. Output: the chain's bytes.
def _pgc(number, cells, seconds):
    """One program chain."""
    cell_list, programs, commands, next_pgc = CHAINS[number]
    category = {1: CAT_PLAIN, 2: CAT_ANGLE_FIRST, 3: CAT_ANGLE_MIDDLE, 4: CAT_ANGLE_LAST, 5: CAT_PLAIN,
                6: CAT_BRANCH, 7: CAT_BRANCH}
    body = bytearray()
    # Angle cells 3 and 4 are alternatives of cell 2, so they add no playing time.
    counted = [c for c in cell_list if c not in (3, 4)]
    header = bytearray(PGC_HEADER_SIZE)
    header[2] = len(programs)
    header[3] = len(cell_list)
    header[4:8] = bcd_time(seconds * len(counted))
    # Audio stream 0 is on; no sub-pictures.
    struct.pack_into(">H", header, 0x0C, 0x8000)
    struct.pack_into(">H", header, OFF_NEXT_PGC, next_pgc)
    if RICH:
        # Sub-picture stream 0 is on, and the 16-entry colour palette (0x00YYCrCb words) starts at 0xA4.
        struct.pack_into(">I", header, 0x1C, 0x80000000)
        for index in range(16):
            struct.pack_into(">I", header, 0xA4 + 4 * index, (min(235, 16 + 14 * index) << 16) | (0x80 + 4 * index) << 8 | (0x80 - 4 * index))
    offset = PGC_HEADER_SIZE
    command_offset = 0
    if commands:
        # Command table: counts of pre, post and cell commands, end address, then the 8-byte commands.
        table = struct.pack(">HHHH", len(PRE_COMMANDS), 0, len(CELL_COMMANDS),
                            7 + 8 * (len(PRE_COMMANDS) + len(CELL_COMMANDS))) + b"".join(PRE_COMMANDS) \
            + b"".join(CELL_COMMANDS)
        command_offset = offset
        body += table
        offset += len(table)
    program_offset = offset
    # Program map: the position in the cell list where each program (chapter) starts, counted from 1.
    pmap = bytes(cell_list.index(p) + 1 for p in programs)
    body += pmap
    offset += len(pmap)
    cell_offset = offset
    for cell in cell_list:
        info = cells[cell]
        entry = bytearray(24)
        entry[0] = category[cell]
        # Cell command number (1-based) on cell 5 of the command-driven title.
        entry[3] = 1 if commands and cell == 5 else 0
        entry[4:8] = bcd_time(seconds)
        struct.pack_into(">IIII", entry, 8, info["first"], info["first_ilvu_end"], info["last_start"], info["last_end"])
        body += entry
    offset += 24 * len(cell_list)
    position_offset = offset
    for cell in cell_list:
        body += struct.pack(">HBB", 1, 0, cell)
    struct.pack_into(">HHHH", header, OFF_TABLES, command_offset, program_offset, cell_offset, position_offset)
    return bytes(header) + bytes(body)


# Build the title set information file: chain table, chapter map, cell address table and VOBU address map.
# Input: the cell table, seconds per clip, VOB sector count, navigation sector list. Output: bytes (sector multiples).
def _build_vts_ifo(cells, seconds, vob_sectors, nav_sectors):
    """VTS_01_0.IFO."""
    pgcs = [_pgc(n, cells, seconds) for n in sorted(CHAINS)]
    # Which title each chain belongs to, and whether it is the title's entry chain.
    owner = {}
    for title, (chain_numbers, _type, _angles) in TITLES.items():
        for index, chain_number in enumerate(chain_numbers):
            owner.setdefault(chain_number, (title, index == 0))
    table_header = 8 + 8 * len(pgcs)
    offsets = []
    blob = b""
    for data in pgcs:
        offsets.append(table_header + len(blob))
        blob += data
    pgci = struct.pack(">HHI", len(pgcs), 0, table_header + len(blob) - 1)
    for number, off in zip(sorted(CHAINS), offsets):
        title, entry = owner[number]
        # Byte 0: bit 7 entry chain, bits 6 to 0 the title number; byte 1 block mode and type (0); 2 bytes parental mask (0);
        # then the chain's offset from the start of the table.
        pgci += struct.pack(">BBHI", (0x80 if entry else 0) | title, 0, 0, off)
    pgci += blob

    # Chapter map (VTS_PTT_SRPT): one entry per title, then (chain number, program number) per chapter. A chained title
    # lists chapters from both of its chains.
    ptt_entries = []
    for title in sorted(TITLES):
        chapters = []
        for chain_number in TITLES[title][0]:
            chapters += [(chain_number, p + 1) for p in range(len(CHAINS[chain_number][1]))]
        if TITLE_CHAPTERS:
            chapters = list(TITLE_CHAPTERS[title])
        ptt_entries.append(chapters)
    ptt_head = 8 + 4 * len(ptt_entries)
    ptt_offsets = []
    ptt_body = b""
    for entries in ptt_entries:
        ptt_offsets.append(ptt_head + len(ptt_body))
        ptt_body += b"".join(struct.pack(">HH", a, b) for a, b in entries)
    ptt = struct.pack(">HHI", len(ptt_entries), 0, ptt_head + len(ptt_body) - 1) \
        + b"".join(struct.pack(">I", o) for o in ptt_offsets) + ptt_body

    # Cell address table: one 12-byte entry per cell (VOB 1).
    cadt_body = b"".join(struct.pack(">HBBII", 1, cell, 0, cells[cell]["first"], cells[cell]["last_end"])
                         for cell in sorted(cells))
    cadt = struct.pack(">HHI", 1, 0, 7 + len(cadt_body)) + cadt_body
    # VOBU address map: the sector of every navigation pack.
    admap = struct.pack(">I", 3 + 4 * len(nav_sectors)) + b"".join(struct.pack(">I", s) for s in nav_sectors)

    # Each table starts at a sector boundary after the header sector.
    sector_of = {}
    body = b""
    for name, blob_ in (("ptt", ptt), ("pgci", pgci), ("cadt", cadt), ("admap", admap)):
        sector_of[name] = 1 + len(body) // SECTOR
        body += blob_ + b"\x00" * (-len(blob_) % SECTOR)
    ifo_sectors = 1 + len(body) // SECTOR
    head = bytearray(SECTOR)
    head[0:12] = b"DVDVIDEO-VTS"
    # 0x0C last sector of the whole set (two information files plus the VOB), 0x1C last sector of the information file.
    struct.pack_into(">I", head, 0x0C, ifo_sectors * 2 + vob_sectors - 1)
    struct.pack_into(">I", head, 0x1C, ifo_sectors - 1)
    struct.pack_into(">H", head, 0x20, 0x0011)
    struct.pack_into(">I", head, 0x80, 0x3FF)
    # 0xC4 start sector of the title VOB (no menu VOB), then the table pointers.
    struct.pack_into(">I", head, 0xC4, ifo_sectors)
    struct.pack_into(">I", head, 0xC8, sector_of["ptt"])
    struct.pack_into(">I", head, 0xCC, sector_of["pgci"])
    struct.pack_into(">I", head, 0xE0, sector_of["cadt"])
    struct.pack_into(">I", head, 0xE4, sector_of["admap"])
    # Video: MPEG-2, PAL, 352x288; audio: one AC-3 stereo stream; no sub-pictures.
    head[0x200:0x202] = bytes([0x50, 0x18])
    struct.pack_into(">H", head, 0x202, 1)
    head[0x204:0x20C] = bytes([0x00, 0x01, 0, 0, 0, 0, 0, 0])
    if RICH:
        # Audio stream 0: AC-3, language code present, "en"; one picture-subtitle stream (coding 0, language present) "fr".
        head[0x204:0x20C] = bytes([0x04, 0x01]) + b"en" + bytes(4)
        struct.pack_into(">H", head, 0x254, 1)
        head[0x256:0x25C] = bytes([0x01, 0x00]) + b"fr" + bytes(2)
    return bytes(head) + body


# Build the video manager information file (VIDEO_TS.IFO): title table (TT_SRPT) in sector 1 and the title-set attribute
# table (VTS_ATRT) in sector 2.
# Input: nothing. Output: bytes (three sectors).
def _build_vmg_ifo():
    """VIDEO_TS.IFO with a title table that says which titles are not one sequential chain."""
    entries = b""
    # The title set starts right after the manager set (the IFO and its BUP copy, VMG_SECTORS in all).
    for title in sorted(TITLES):
        chain_numbers, type_byte, angles = TITLES[title]
        chapters = len(TITLE_CHAPTERS[title]) if TITLE_CHAPTERS else sum(len(CHAINS[c][1]) for c in chain_numbers)
        # Type, angle count, chapter count, parental mask, title set 1, title number in set, start sector of the set.
        entries += struct.pack(">BBHHBBI", type_byte, angles, chapters, 0, 1, title, VMG_SECTORS)
    tt = struct.pack(">HHI", len(TITLES), 0, 7 + len(entries)) + entries
    # Title-set attribute table: one title set; its entry is the 542-byte attribute block, mostly zero, listing the
    # title-set video and audio the way the title-set file does (PAL MPEG-2 352x288, one AC-3 audio stream).
    attr = bytearray(542)
    struct.pack_into(">I", attr, 0, 541)
    attr[264:266] = bytes([0x50, 0x0C])
    attr[266:268] = bytes([0, 1])
    attr[268:270] = bytes([0x00, 0x01])
    atrt_entry = bytes(attr)
    atrt = struct.pack(">HHI", 1, 0, 8 + 4 + len(atrt_entry) - 1) + struct.pack(">I", 12) + atrt_entry
    head = bytearray(SECTOR)
    head[0:12] = b"DVDVIDEO-VMG"
    # 0x0C last sector of the manager set (IFO sectors plus the same again for the BUP copy), 0x1C last sector of the IFO.
    struct.pack_into(">I", head, 0x0C, VMG_SECTORS - 1)
    struct.pack_into(">I", head, 0x1C, VMG_SECTORS // 2 - 1)
    struct.pack_into(">H", head, 0x20, 0x0011)
    # One volume, volume 1, disc side 1, one title set.
    struct.pack_into(">HHB", head, 0x26, 1, 1, 1)
    struct.pack_into(">H", head, 0x3E, 1)
    # 0x80 last byte of the file; title table in sector 1 (0xC4); title-set attribute table in sector 2 (0xD0).
    struct.pack_into(">I", head, 0x80, SECTOR * 3 - 1)
    struct.pack_into(">I", head, 0xC4, 1)
    struct.pack_into(">I", head, 0xD0, 2)
    return bytes(head) + tt + b"\x00" * (-len(tt) % SECTOR) \
        + atrt + b"\x00" * (-len(atrt) % SECTOR)


# Make the whole disc folder.
# Input: the folder to fill, seconds per clip and rich (see the function). Output: the folder path.
# Side effects: writes VIDEO_TS/VIDEO_TS.IFO and .BUP, VTS_01_0.IFO and .BUP, VTS_01_1.VOB, and an empty AUDIO_TS.
def build_dvd(folder, seconds=1, rich=False, realistic=False):
    """Write the tiny multi-angle, multi-version DVD-Video folder and return its path. rich=True adds an English audio language,
    a French picture-subtitle track with one subtitle and a colour palette (stage 4 tests). realistic=True (with rich) gives the
    scenes different subtitle plans: a late first subtitle, scenes with none (review items 3 and 4)."""
    global RICH, REALISTIC_SUBTITLES
    saved = RICH, REALISTIC_SUBTITLES
    RICH, REALISTIC_SUBTITLES = rich, realistic
    try:
        return _build_dvd(folder, seconds)
    finally:
        RICH, REALISTIC_SUBTITLES = saved


# The body of build_dvd (see there).
# Input: the folder and seconds per clip. Output: the folder. Side effects: writes the disc.
def _build_dvd(folder, seconds):
    """Write the disc folder."""
    video_ts = os.path.join(folder, "VIDEO_TS")
    os.makedirs(video_ts, exist_ok=True)
    vob, cells, vob_sectors, nav_sectors = _build_vob(seconds)
    vts = _build_vts_ifo(cells, seconds, vob_sectors, nav_sectors)
    vmg = _build_vmg_ifo()
    files = {"VIDEO_TS.IFO": vmg, "VIDEO_TS.BUP": vmg, "VTS_01_0.IFO": vts, "VTS_01_0.BUP": vts, "VTS_01_1.VOB": vob}
    for name, data in files.items():
        with open(os.path.join(video_ts, name), "wb") as handle:
            handle.write(data)
    os.makedirs(os.path.join(folder, "AUDIO_TS"), exist_ok=True)
    return folder


# Make an ISO image of a disc folder with macOS's own hdiutil (UDF and ISO 9660 together).
# Input: the disc folder, the .iso path and the volume name. Output: the image path.
# Side effects: runs hdiutil. The image holds file times the system gives it, so it is not byte-for-byte repeatable.
def make_iso(folder, iso_path, volume="MEEDYATEST"):
    """Wrap a disc folder in an ISO image."""
    base = iso_path[:-4] if iso_path.endswith(".iso") else iso_path
    subprocess.run(["/usr/bin/hdiutil", "makehybrid", "-iso", "-udf", "-default-volume-name", volume, "-o", base, folder],
                   check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return base + ".iso"


# Make a small "TV episodes" disc: ONE chain (cells 1 to 5, programs starting at cells 1, 2 and 5) and TWO titles inside it.
# Title 1 starts at programme 1 (cell 1); title 2 starts at programme 3 (cell 5), as discs with several episodes in one chain do.
# Input: the folder to fill and seconds per clip. Output: the folder. Side effects: writes the disc (test only).
def build_episodes_dvd(folder, seconds=1):
    """Write the one-chain, two-title disc and return its path."""
    global CHAINS, TITLES, TITLE_CHAPTERS
    saved = (CHAINS, TITLES, TITLE_CHAPTERS)
    CHAINS = {1: ([1, 2, 3, 4, 5], [1, 2, 5], False, 0)}
    TITLES = {1: ([1], TITLE_SEQUENTIAL, 3), 2: ([1], TITLE_SEQUENTIAL, 3)}
    TITLE_CHAPTERS = {1: [(1, 1), (1, 2), (1, 3)], 2: [(1, 3)]}
    try:
        return build_dvd(folder, seconds)
    finally:
        CHAINS, TITLES, TITLE_CHAPTERS = saved
