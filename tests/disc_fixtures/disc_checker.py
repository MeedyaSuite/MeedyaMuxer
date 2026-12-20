# Test-only: a small independent reader that parses the generated test discs back and reports what it found.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Written separately from the makers on purpose (it shares no code or constants with them), so a mistake in one shows up
as a disagreement with the other. Pure Python, standard library only. It is NOT the app's disc reader (that is stages 2 and 3)."""
# os for files, struct for numbers.
import os
import struct


# Read a whole file.
# Input: path. Output: bytes. No side effects.
def _read(path):
    """File contents."""
    with open(path, "rb") as handle:
        return handle.read()


# Read BCD playing time bytes into seconds (ignoring frames).
# Input: 4 bytes. Output: whole seconds. No side effects.
def _bcd_seconds(raw):
    """Seconds in a DVD playing time."""
    parts = [(b >> 4) * 10 + (b & 15) for b in raw[:3]]
    return parts[0] * 3600 + parts[1] * 60 + parts[2]


# Parse a program chain at an offset of the chain table.
# Input: the IFO bytes and the chain's absolute offset. Output: a dict describing it.
def _parse_pgc(ifo, base):
    """Header counts, next-chain link, cells (category, command number, four sector numbers), programs, commands."""
    programs, cells = ifo[base + 2], ifo[base + 3]
    next_pgc = struct.unpack_from(">H", ifo, base + 0x9C)[0]
    command_off, program_off, cell_off, position_off = struct.unpack_from(">HHHH", ifo, base + 0xE4)
    out = {"programs": programs, "cell_count": cells, "next_pgc": next_pgc, "seconds": _bcd_seconds(ifo[base + 4:base + 8]),
           "pre": 0, "post": 0, "cell_commands": 0, "cells": [], "program_map": [], "positions": []}
    if command_off:
        out["pre"], out["post"], out["cell_commands"] = struct.unpack_from(">HHH", ifo, base + command_off)
    out["program_map"] = list(ifo[base + program_off:base + program_off + programs]) if program_off else []
    for index in range(cells):
        at = base + cell_off + index * 24
        first, first_ilvu_end, last_start, last_end = struct.unpack_from(">IIII", ifo, at + 8)
        out["cells"].append({"category": ifo[at], "command": ifo[at + 3], "first": first, "first_ilvu_end": first_ilvu_end,
                             "last_start": last_start, "last_end": last_end})
        out["positions"].append(ifo[base + position_off + index * 4 + 3])
    return out


# Parse a DVD folder.
# Input: folder. Output: dict with titles, chains, chapters, navigation sectors, angle walks and scrambling counts.
def read_dvd(folder):
    """Everything the self-tests need to know about a generated DVD."""
    video_ts = os.path.join(folder, "VIDEO_TS")
    vmg = _read(os.path.join(video_ts, "VIDEO_TS.IFO"))
    ifo = _read(os.path.join(video_ts, "VTS_01_0.IFO"))
    vob = _read(os.path.join(video_ts, "VTS_01_1.VOB"))
    result = {"vmg_ident": vmg[:12], "vts_ident": ifo[:12], "vob_sectors": len(vob) // 2048, "vob_whole": len(vob) % 2048 == 0}
    # Title table (sector 1 of the manager file): count, then 12-byte entries.
    count = struct.unpack_from(">H", vmg, 2048)[0]
    result["titles"] = []
    for index in range(count):
        kind, angles, chapters, _mask, vts, vts_title, _start = struct.unpack_from(">BBHHBBI", vmg, 2048 + 8 + index * 12)
        result["titles"].append({"not_sequential": bool(kind & 0x40), "angles": angles, "chapters": chapters, "vts": vts,
                                 "vts_title": vts_title})
    # Chain table.
    pgci_sector = struct.unpack_from(">I", ifo, 0xCC)[0]
    base = pgci_sector * 2048
    chain_count = struct.unpack_from(">H", ifo, base)[0]
    result["chains"] = []
    for index in range(chain_count):
        entry_id, block, _mask, offset = struct.unpack_from(">BBHI", ifo, base + 8 + index * 8)
        chain = _parse_pgc(ifo, base + offset)
        chain["entry"] = bool(entry_id & 0x80)
        chain["title"] = entry_id & 0x7F
        chain["block_byte"] = block
        result["chains"].append(chain)
    # Chapter map.
    ptt_base = struct.unpack_from(">I", ifo, 0xC8)[0] * 2048
    ptt_count = struct.unpack_from(">H", ifo, ptt_base)[0]
    ptt_end = ptt_base + struct.unpack_from(">I", ifo, ptt_base + 4)[0] + 1
    offsets = [struct.unpack_from(">I", ifo, ptt_base + 8 + 4 * i)[0] for i in range(ptt_count)] + [ptt_end - ptt_base]
    result["chapters"] = []
    for index in range(ptt_count):
        raw = ifo[ptt_base + offsets[index]:ptt_base + offsets[index + 1]]
        result["chapters"].append([struct.unpack_from(">HH", raw, i) for i in range(0, len(raw), 4)])
    # Walk the VOB: navigation packs, padding packs, packs with a flags byte, scrambled marks.
    navs, padding, flagged, scrambled = [], 0, 0, 0
    for sector in range(len(vob) // 2048):
        data = vob[sector * 2048:(sector + 1) * 2048]
        if data[:4] != b"\x00\x00\x01\xba":
            result.setdefault("bad_packs", []).append(sector)
            continue
        if data[14:18] == b"\x00\x00\x01\xbb" and data[38:42] == b"\x00\x00\x01\xbf" and data[1024:1028] == b"\x00\x00\x01\xbf":
            navs.append(sector)
        elif data[14:18] == b"\x00\x00\x01\xbe":
            padding += 1
        elif data[14:17] == b"\x00\x00\x01" and (data[17] == 0xBD or 0xC0 <= data[17] <= 0xEF):
            flagged += 1
            if data[0x14] & 0x30:
                scrambled += 1
    result.update({"navs": navs, "padding": padding, "flagged": flagged, "scrambled": scrambled})
    # The VOBU address map must list exactly the navigation packs found.
    admap = struct.unpack_from(">I", ifo, 0xE4)[0] * 2048
    end = struct.unpack_from(">I", ifo, admap)[0]
    result["admap"] = [struct.unpack_from(">I", ifo, admap + 4 + i)[0] for i in range(0, end - 3, 4)]

    # Follow the slice chain of one cell from its first sector.
    def walk(first):
        seen, at = [], first
        while True:
            seen.append(at)
            raw = vob[at * 2048:(at + 1) * 2048]
            nxt = struct.unpack_from(">I", raw, 0x407 + 0x26)[0]
            if not nxt:
                return seen
            at += nxt
    result["walks"] = {}
    result["angle_tables"] = {}
    for chain in result["chains"]:
        for cell_number, cell in zip(chain["positions"], chain["cells"]):
            if cell["category"] & 0x04 and cell_number not in result["walks"]:
                result["walks"][cell_number] = walk(cell["first"])
                raw = vob[cell["first"] * 2048:(cell["first"] + 1) * 2048]
                result["angle_tables"][cell_number] = [struct.unpack_from(">IH", raw, 0x407 + 0xB4 + 6 * i) for i in range(9)]
    result["cell_of_nav"] = {n: vob[n * 2048 + 0x407 + 0x1B] for n in navs}
    # Raw 16-bit category, end of slice, and the next/previous unit words of every navigation pack.
    result["nav_category"] = {n: struct.unpack_from(">H", vob, n * 2048 + 0x407 + 0x20)[0] for n in navs}
    result["nav_slice_end"] = {n: struct.unpack_from(">I", vob, n * 2048 + 0x407 + 0x22)[0] for n in navs}
    result["nav_next"] = {n: struct.unpack_from(">I", vob, n * 2048 + 0x407 + 0x13A)[0] for n in navs}
    result["nav_prev"] = {n: struct.unpack_from(">I", vob, n * 2048 + 0x407 + 0x13E)[0] for n in navs}
    return result


# Parse a playlist file.
# Input: path. Output: dict with items (clip names, connection, angles list), marks, and header addresses.
def read_mpls(path):
    """Playlist contents."""
    raw = _read(path)
    result = {"signature": raw[:8], "items": [], "marks": []}
    list_start, mark_start = struct.unpack_from(">II", raw, 8)
    count = struct.unpack_from(">H", raw, list_start + 6)[0]
    at = list_start + 10
    for _ in range(count):
        length = struct.unpack_from(">H", raw, at)[0]
        item = raw[at + 2:at + 2 + length]
        flags = struct.unpack_from(">H", item, 9)[0]
        entry = {"clip": item[:5].decode(), "multi": bool(flags & 0x10), "connection": flags & 0x0F,
                 "in": struct.unpack_from(">I", item, 12)[0], "out": struct.unpack_from(">I", item, 16)[0], "angles": []}
        if entry["multi"]:
            number = item[32]
            entry["seamless_angle_change"] = bool(item[33] & 1)
            for angle in range(number - 1):
                entry["angles"].append(item[34 + angle * 10:39 + angle * 10].decode())
        result["items"].append(entry)
        at += 2 + length
    marks = struct.unpack_from(">H", raw, mark_start + 4)[0]
    for index in range(marks):
        _r, kind, item_id, time, _pid, _dur = struct.unpack_from(">BBHIHI", raw, mark_start + 6 + index * 14)
        result["marks"].append({"type": kind, "item": item_id, "time": time})
    return result


# Parse a clip-information file.
# Input: path. Output: dict with signature, packet count, STC end time and the stream ids.
def read_clpi(path):
    """Clip information contents."""
    raw = _read(path)
    sequence_start, program_start, cpi_start = struct.unpack_from(">III", raw, 8)
    packets = struct.unpack_from(">I", raw, 40 + 4 + 12)[0]
    end_time = struct.unpack_from(">I", raw, sequence_start + 4 + 2 + 4 + 2 + 2 + 4 + 4)[0]
    streams = [struct.unpack_from(">H", raw, program_start + 4 + 2 + 6 + 2)[0]]
    return {"signature": raw[:8], "packets": packets, "end_time": end_time, "first_stream": streams[0],
            "cpi_start": cpi_start}


# Check a transport stream file: 192-byte packets, each with the 0x47 sync byte after its 4-byte extra header.
# Input: path. Output: (packet count, True when every packet is in sync). No side effects.
def check_m2ts(path):
    """Packet count and sync check."""
    raw = _read(path)
    if len(raw) % 192:
        return len(raw) // 192, False
    return len(raw) // 192, all(raw[i + 4] == 0x47 for i in range(0, len(raw), 192))
