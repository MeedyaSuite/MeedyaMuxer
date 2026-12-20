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
from . import clips

# One DVD sector, in bytes.
SECTOR = 2048
# How many data sectors go in one slice of a plain cell.
PLAIN_SLICE = 4
# Slices per angle cell in the angle block and per scene cell in the branch block.
ANGLE_SLICES = 3
BRANCH_SLICES = 2
# Cell category bytes (plan section 3): bits 7-6 block mode, 5-4 block type, 3 seamless, 2 interleaved, 1 time-stamp break,
# 0 seamless angle change.
CAT_PLAIN = 0x00
CAT_ANGLE_FIRST = 0x5D
CAT_ANGLE_MIDDLE = 0x9D
CAT_ANGLE_LAST = 0xDD
CAT_BRANCH = 0x0E
# The disc commands written as markers only (nothing in this project runs them): pre-commands and a cell command.
PRE_COMMANDS = [bytes.fromhex("0001000000000001"), bytes.fromhex("0001000000000002")]
CELL_COMMANDS = [bytes.fromhex("0001000000000007")]
# Colours and tone pitches of the clips, so every scene looks and sounds different.
SCENES = {
    "intro": ("blue", 440), "angle1": ("red", 520), "angle2": ("green", 600), "angle3": ("yellow", 680),
    "outro": ("gray", 440), "theatrical": ("orange", 760), "directors": ("purple", 840),
}
# PGC header offsets (dvd.sourceforge.net pgc): next-PGC number, and the four table offsets.
OFF_NEXT_PGC = 0x9C
OFF_TABLES = 0xE4
PGC_HEADER_SIZE = 0xEC
# Title type byte: bit 0 set means the title is NOT one sequential chain; the other bits are fixed here.
TITLE_SEQUENTIAL = 0x3C
TITLE_NOT_SEQUENTIAL = 0x3D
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


# Build one navigation pack: pack header, system header, a PCI packet and a DSI packet, 2048 bytes in all.
# The PCI data starts at byte 0x2D and the DSI data at byte 0x407 of the pack. All addresses are in sectors; ILVU and angle
# addresses are relative to this pack's own sector.
# Input: system header, this pack's sector, cell number, unit size, ILVU (next address, next size) or None, angle table.
# Output: 2048 bytes.
def _nav_pack(system_header, lbn, cell_id, size, ilvu, angle_table):
    """A navigation pack carrying the disc position fields a reader follows."""
    # Pack header: start code, clock, the DVD's fixed mux rate, one stuffing byte (14 bytes).
    pack = b"\x00\x00\x01\xba" + _scr_bytes(lbn * 10) + b"\x01\x89\xc3" + b"\xf8"
    # PCI packet: private stream 2, length 980, sub-stream 0; holds the sector number and the start and end times.
    pci = bytearray(979)
    struct.pack_into(">I", pci, 0, lbn)
    struct.pack_into(">II", pci, 8, lbn * 10, lbn * 10 + 9)
    pci_pes = b"\x00\x00\x01\xbf" + struct.pack(">H", 980) + b"\x00" + bytes(pci)
    # DSI data (1017 bytes), then its packet: private stream 2, length 1018, sub-stream 1.
    dsi = bytearray(1017)
    # 0x00 clock, 0x04 own sector number, 0x08 end of this unit relative to this sector.
    struct.pack_into(">III", dsi, 0, lbn * 10, lbn, size - 1)
    # 0x18 VOB number 1, 0x1B cell number.
    struct.pack_into(">H", dsi, 0x18, 1)
    dsi[0x1B] = cell_id
    if ilvu is not None:
        # 0x20 category: bit 15 interleaved unit, 14 starts a unit, 13 ends a unit (bit meanings: stage 8 check).
        struct.pack_into(">H", dsi, 0x20, 0xE000)
        # 0x22 end of this slice relative to this sector, 0x26 start of the next slice of the same angle or scene
        # (0 = none), 0x2A size of that next slice in sectors.
        struct.pack_into(">I", dsi, 0x22, size - 1)
        struct.pack_into(">I", dsi, 0x26, ilvu[0])
        struct.pack_into(">H", dsi, 0x2A, ilvu[1])
    # 0xB4: for angles 1 to 9, where that angle continues (4 bytes) and its slice size (2 bytes). Angle table entry n
    # starts at 0xB4 + 6 * n (the 0xB4 offset is the plan's reading of "dsi_pkt").
    for index, (address, length) in enumerate(angle_table):
        struct.pack_into(">IH", dsi, 0xB4 + index * 6, address, length)
    dsi_pes = b"\x00\x00\x01\xbf" + struct.pack(">H", 1018) + b"\x01" + bytes(dsi)
    return pack + system_header + pci_pes + dsi_pes


# Make a padding sector, which brings every slice of one block up to the same size.
# Input: nothing. Output: 2048 bytes. No side effects.
def _padding_sector():
    """A pack holding one padding packet (stream 0xBE, filled with 0xFF; it has no flags byte)."""
    header = b"\x00\x00\x01\xba" + _scr_bytes(0) + b"\x01\x89\xc3" + b"\xf8"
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
    """Lay the clips out as navigation packs and data sectors, interleaving the angle and branch blocks."""
    made = {name: _clip_sectors(clips.dvd_clip(colour, seconds, pitch)) for name, (colour, pitch) in SCENES.items()}
    system_header = made["intro"][0]
    pad = _padding_sector()
    units = []

    # Add the slices of a plain cell (one lane, no group, so not interleaved); optionally end with a padding pack.
    def plain(cell, name, end_pad=False):
        count = max(1, -(-len(made[name][1]) // PLAIN_SLICE))
        parts = _split(made[name][1], count)
        if end_pad:
            parts[-1] = list(parts[-1]) + [pad]
        for part in parts:
            units.append({"cell": cell, "group": None, "lane": cell, "data": list(part)})

    # Add an interleaved block: slices of every lane alternate, every round padded to its longest slice.
    def block(group, cells_and_names, slices):
        lanes = [(cell, _split(made[name][1], slices)) for cell, name in cells_and_names]
        for index in range(slices):
            longest = max(len(chunk[index]) for _, chunk in lanes)
            for cell, chunk in lanes:
                data = list(chunk[index]) + [pad] * (longest - len(chunk[index]))
                units.append({"cell": cell, "group": group, "lane": cell, "data": data})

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
    # Units of each lane in order, to find "the next slice of the same angle or scene".
    chains = {}
    for unit in units:
        chains.setdefault(unit["lane"], []).append(unit)
    out = bytearray()
    for unit in units:
        ilvu = None
        angle_table = [(0, 0)] * 9
        if unit["group"] is not None:
            chain = chains[unit["lane"]]
            at = chain.index(unit)
            nxt = chain[at + 1] if at + 1 < len(chain) else None
            ilvu = ((nxt["pos"] - unit["pos"]) if nxt else 0, nxt["size"] if nxt else 0)
            if unit["group"] == "angles":
                # For angles 1 to 3 (cells 2 to 4): where each continues from here.
                for angle, cell in enumerate((2, 3, 4)):
                    lane_chain = chains[cell]
                    later = lane_chain[at + 1] if at + 1 < len(lane_chain) else None
                    angle_table[angle] = ((later["pos"] - unit["pos"]) if later else 0, later["size"] if later else 0)
        out += _nav_pack(system_header, unit["pos"], unit["cell"], unit["size"], ilvu, angle_table)
        for sector in unit["data"]:
            out += sector
    cells = {}
    for cell, chain in sorted(chains.items()):
        first, last = chain[0], chain[-1]
        cells[cell] = {
            "first": first["pos"], "last_start": last["pos"], "last_end": last["pos"] + last["size"] - 1,
            "first_ilvu_end": first["pos"] + first["size"] - 1 if first["group"] else 0,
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
            owner[chain_number] = (title, index == 0)
    table_header = 8 + 8 * len(pgcs)
    offsets = []
    blob = b""
    for data in pgcs:
        offsets.append(table_header + len(blob))
        blob += data
    pgci = struct.pack(">HHI", len(pgcs), 0, table_header + len(blob) - 1)
    for number, off in zip(sorted(CHAINS), offsets):
        title, entry = owner[number]
        # Entry chain flag (bit 31) and the title number in bits 22 to 16.
        pgci += struct.pack(">II", (0x80000000 if entry else 0) | (title << 16), off)
    pgci += blob

    # Chapter map (VTS_PTT_SRPT): one entry per title, then (chain number, program number) per chapter. A chained title
    # lists chapters from both of its chains.
    ptt_entries = []
    for title in sorted(TITLES):
        chapters = []
        for chain_number in TITLES[title][0]:
            chapters += [(chain_number, p + 1) for p in range(len(CHAINS[chain_number][1]))]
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
    return bytes(head) + body


# Build the video manager information file (VIDEO_TS.IFO) with the title table (TT_SRPT).
# Input: total sectors of the whole disc's title set files. Output: bytes (two sectors).
def _build_vmg_ifo(total_sectors):
    """VIDEO_TS.IFO with a title table that says which titles are not one sequential chain."""
    entries = b""
    for title in sorted(TITLES):
        chain_numbers, type_byte, angles = TITLES[title]
        chapters = sum(len(CHAINS[c][1]) for c in chain_numbers)
        # Type, angle count, chapter count, parental mask, title set 1, title number in set, start sector of the set.
        entries += struct.pack(">BBHHBBI", type_byte, angles, chapters, 0, 1, title, 0)
    tt = struct.pack(">HHI", len(TITLES), 0, 7 + len(entries)) + entries
    head = bytearray(SECTOR)
    head[0:12] = b"DVDVIDEO-VMG"
    struct.pack_into(">I", head, 0x0C, total_sectors - 1)
    struct.pack_into(">I", head, 0x1C, 1)
    struct.pack_into(">H", head, 0x20, 0x0011)
    # One title set; the title table is in sector 1.
    struct.pack_into(">H", head, 0x3E, 1)
    struct.pack_into(">I", head, 0xC4, 1)
    return bytes(head) + tt + b"\x00" * (-len(tt) % SECTOR)


# Make the whole disc folder.
# Input: the folder to fill and seconds per clip. Output: the folder path.
# Side effects: writes VIDEO_TS/VIDEO_TS.IFO and .BUP, VTS_01_0.IFO and .BUP, VTS_01_1.VOB, and an empty AUDIO_TS.
def build_dvd(folder, seconds=1):
    """Write the tiny multi-angle, multi-version DVD-Video folder and return its path."""
    video_ts = os.path.join(folder, "VIDEO_TS")
    os.makedirs(video_ts, exist_ok=True)
    vob, cells, vob_sectors, nav_sectors = _build_vob(seconds)
    vts = _build_vts_ifo(cells, seconds, vob_sectors, nav_sectors)
    vmg = _build_vmg_ifo(len(vts) // SECTOR * 2 + vob_sectors + 4)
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
