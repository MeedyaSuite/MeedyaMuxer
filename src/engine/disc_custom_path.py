# Choosing your own scenes from a disc: the list of scenes, the checks on a chosen path, the pieces, chapters and Run Log lines.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Stage 5 of the disc plan (docs/plans/disc-angles-and-seamless-branching.md, decision D-475; wording of the choices: stage 5 brief).

Plain words used here:
  scene     the smallest piece the disc itself names and our reader copies whole: a DVD cell (an angle block of cells is ONE scene
            with an angle choice) or a Blu-ray play item (a multi-angle play item is one scene with an angle choice).
  pool      every scene the disc offers for picking, grouped (a DVD title set; all Blu-ray playlists) and listed by section
            (a DVD program chain; a Blu-ray playlist).
  path      the person's ordered list of picks; a pick is a scene plus an angle.
  made join a join between two picks that the disc itself does not play one after the other; a new copied piece always starts there.

Rules kept here (D-469, D-475, D-480):
  * No interpreter of disc commands of any kind; commands are only counted (the Run Log says the disc may choose scenes).
  * No decryption and no libdvdread, libdvdnav, libbluray or libaacs. Pure Python 3.9 standard library.
  * Nothing is written in or beside the disc; the head copy for a preview picture goes only where the caller says.
  * This module imports disc_save and the readers, never remux_helper.
"""
# hashlib makes the short colour-table fingerprint; os is for removing a half-made copy.
import hashlib
import os

import disc_bluray
import disc_common
import disc_dvd
import disc_save
from disc_common import DiscError, DiscProtected, PROTECTED_TEXT

# The playlist clock, packets and sectors.
TICKS = disc_bluray.TICKS
PACKET = disc_bluray.PACKET
SECTOR = disc_dvd.SECTOR
# Limits: scenes in the pool, picks in a path, the head copied for a preview picture.
MAX_POOL = 2000
MAX_PICKS = 500
HEAD_SECTORS = 2048
HEAD_BYTES = 8 * 1024 * 1024
# How many join or angle lines are written before "and N more".
MAX_LINES = 20
# Two chapter starts closer than this many seconds count as one.
CHAPTER_MERGE = 0.5
# Plain wording (exact words are part of the contract with the app and the tests).
LIST_TEXT = "The scene list could not be read. List the disc again."
EMPTY_TEXT = "Tick at least one scene to save your own path."
TOO_MANY_TEXT = "A path can have at most 500 scenes."
CHAPTER_TEXT = "The chapter choice could not be read."
STALE_TEXT = "The disc has changed since it was listed. List it again."
MISSING_TEXT = "Scene %d of your path uses a part of the disc that is missing or unreadable."
ANGLE_TEXT = "Scene %d of your path has %d angle(s), so angle %d does not exist."
REPEAT_TEXT = "Scene %d is the same as the scene before it. A scene may be used again, but not twice in a row."
OTHER_SET_TEXT = ("Scene %d comes from another part of the disc (title set %d), whose sound and subtitle tracks are numbered differently, "
                  "so it cannot be joined into this path.")
TRACKS_TEXT = "Scene %d has different picture, sound or subtitle tracks from the first scene, so it cannot be joined exactly into one file."
POOL_LARGE_TEXT = "This disc has too many scenes (%d) to pick from; save its listed versions instead."
CUSTOM_TEXT = "This file follows the scenes you chose (%d scenes), in the order you set; it is not one of the paths listed on the disc."
MADE_JOIN_TEXT = ("At %s your path joins two scenes the disc does not play one after the other. They are joined exactly, but the picture "
                  "or sound may jump there.")
NOT_SEAMLESS_TEXT = "The join at %s is not seamless on the disc; it was joined the same way."
PALETTE_TEXT = "Your path uses scenes with different subtitle colours on the disc; the colours of the first scene are used."
MORE_JOINS_TEXT = "…and %d more joins like these."
MORE_ANGLES_TEXT = "…and %d more angle choices."


# ---------------------------------------------------------------------------------------------------------------------
# The scene pool (what --list-disc adds as "scenePool").
# ---------------------------------------------------------------------------------------------------------------------

# A pool that offers nothing, with the reason in plain words.
# Input: the reason. Output: the pool dict. No side effects.
def _not_offered(reason):
    """{"offered": False, ...}."""
    return {"offered": False, "reason": reason, "groups": [], "versionPaths": {}}


# Build the scene pool of a disc.
# Input: the kind ("dvd" or "bluray"), the disc root (a folder our reader may read) and the description dict from disc_save.describe.
# Output: the pool dict described in the stage 5 brief, section 3 (JSON-safe). Reads the disc's information files only; never video.
# Never raises for a disc it cannot use: it returns "offered": False with a plain reason instead.
def scene_pool(kind, root, description):
    """The scene pool, or a refusal in plain words."""
    if not description.get("readable") or not description.get("supported"):
        return _not_offered("This disc cannot be read, so its scenes cannot be listed.")
    if (description.get("protection") or {}).get("protected"):
        return _not_offered(disc_common.PROTECTED_TEXT)
    distinct = [v for v in description.get("versions", []) if v.get("duplicate_of") is None]
    if not distinct:
        return _not_offered("This disc has no versions to pick scenes from.")
    try:
        pool = _dvd_pool(root, distinct) if kind == "dvd" else _bluray_pool(root, distinct)
    except DiscError as problem:
        return _not_offered(str(problem))
    count = sum(len(g["scenes"]) for g in pool["groups"])
    if count > MAX_POOL:
        return _not_offered(POOL_LARGE_TEXT % count)
    return pool


# Say whether a DVD cell's sectors lie outside the title set's video or run backwards (the cell is missing or unreadable).
# Input: the cell and the title set's total sectors. Output: True or False. No side effects.
def _cell_absent(cell, total):
    """The same test the reader uses for "missing_cells"."""
    return cell["last_end"] >= total or cell["first"] > cell["last_end"]


# A short fingerprint of a chain's colour table, so two chains can be compared without carrying sixteen numbers.
# Input: the list of palette words. Output: text. No side effects.
def _palette_key(palette):
    """Twelve hex digits."""
    return hashlib.sha1(",".join("%08x" % word for word in palette).encode("ascii"), usedforsecurity=False).hexdigest()[:12]  # nosem: python.lang.security.insecure-hash-algorithms.insecure-hash-algorithm-sha1 (only makes a short name, not security)


# Build the pool of a DVD: one group per title set that a distinct version uses, one section per program chain, one scene per cell
# (an angle block counts as one scene, named by its first cell).
# Input: the disc root and the distinct version dicts. Output: the pool dict. Raises DiscError when the disc's files cannot be read.
def _dvd_pool(root, distinct):
    """The DVD pool."""
    disc = disc_dvd.DvdDisc(root)
    sets = sorted({v["vts"] for v in distinct if v["vts"] in disc.vts and v["vts"] not in disc.bad_sets})
    groups = []
    for number in sets:
        vts = disc.vts[number]
        total = disc.source.total_sectors(number)
        scenes, order, sections = {}, [], []
        # Programme starts of the whole title set: a cell key that starts a programme in ANY chain gets a chapter.
        starts = set()
        for chain_number in vts["chain_order"]:
            chain = vts["chains"][chain_number]
            for index in chain["program_map"]:
                if 1 <= index <= len(chain["cells"]):
                    starts.add(disc_dvd.DvdDisc.key_text(disc_dvd.DvdDisc.cell_key(number, chain["cells"][index - 1])))
        for chain_number in vts["chain_order"]:
            chain = vts["chains"][chain_number]
            angle_of = disc_dvd.DvdDisc._angle_of(chain)
            entries = []
            for cell in chain["cells"]:
                block = angle_of[cell["index"]][1] if cell["index"] in angle_of else None
                if block is not None and cell["index"] != block[0]:
                    continue
                cells = [chain["cells"][i - 1] for i in block] if block else [cell]
                name = disc_dvd.DvdDisc.key_text(disc_dvd.DvdDisc.cell_key(number, cell))
                if name not in scenes:
                    # This chain is the scene's home: its length, angles and sectors come from here.
                    token = "%s@%d-%d" % (name, cell["first"], cell["last_end"])
                    for other in cells[1:]:
                        token += "+%d-%d" % (other["first"], other["last_end"])
                    scenes[name] = {"id": name, "seconds": cells[0]["seconds"], "angles": len(cells),
                                    "angleSeconds": [c["seconds"] for c in cells],
                                    "seamlessAngleChange": all(c["seamless_angle_change"] for c in cells) if block else False,
                                    "chapterStarts": [0.0] if name in starts else [],
                                    "missing": any(_cell_absent(c, total) for c in cells), "sameAs": None,
                                    "streams": "vts%02d" % number, "expect": token}
                    order.append(name)
                entries.append({"scene": name, "seamlessFromPrevious": bool(cell["seamless"]) and bool(entries)})
            for position, entry in enumerate(entries):
                entry["seamlessToNext"] = position + 1 < len(entries) and entries[position + 1]["seamlessFromPrevious"]
            follow = chain["next_pgc"]
            target = vts["chains"].get(follow)
            commands = bool(chain["pre"] or chain["post"] or chain["cell_commands"])
            next_ok = bool(follow and target is not None and not commands and follow != chain_number
                           and not (target["entry"] and target["title"] != chain["title"]))
            sections.append({"id": "pgc%d" % chain_number, "label": "Chain %d" % chain_number,
                             "versionIds": [v["id"] for v in distinct if v["vts"] == number and chain_number in v["chains"]],
                             "mayChoose": commands, "next": ("pgc%d" % follow) if next_ok else None,
                             "palette": _palette_key(chain["palette"]), "entries": entries})
        groups.append({"id": "vts%02d" % number, "label": "Title set %d" % number, "order": order, "sections": sections,
                       "scenes": [scenes[name] for name in order]})
    paths = {v["id"]: [{"id": item["clips"][0], "angle": 1} for item in v["items"]] for v in distinct if v["vts"] in sets}
    return {"offered": True, "reason": None, "groups": groups, "versionPaths": paths}


# A text that says what streams a Blu-ray play item carries, in order, ignoring packet ids: "video:H.264:und:1080p:23.976;audio:...".
# Input: the play item's stream list (from parse_mpls). Output: text. No side effects.
def _stream_signature(streams):
    """group:codec:language for every stream, plus picture and frame rate for video."""
    parts = []
    for stream in streams:
        text = "%s:%s:%s" % (stream.get("group"), stream.get("codec"), stream.get("language") or "und")
        if stream.get("group") == "video":
            text += ":%s:%s" % (stream.get("picture"), stream.get("frame_rate"))
        parts.append(text)
    return ";".join(parts)


# Build the pool of a Blu-ray: one group, one section per distinct playlist (longest first), one scene per play item.
# Input: the disc root and the distinct version dicts. Output: the pool dict. Raises DiscError when a playlist cannot be read.
def _bluray_pool(root, distinct):
    """The Blu-ray pool."""
    _root, bdmv = disc_bluray._locate(root)
    clip_dir = disc_bluray._child(bdmv, "CLIPINF")
    stream_dir = disc_bluray._child(bdmv, "STREAM")
    scenes, order, sections, identical, paths = {}, [], [], {}, {}
    for version in distinct:
        playlist = disc_save._bluray_playlist(root, version["id"])
        entries, path = [], []
        for number, item in enumerate(playlist["items"], 1):
            name = "%s/%d" % (version["id"], number)
            absent = any(not (clip_dir and disc_bluray._child(clip_dir, clip + ".clpi")
                              and stream_dir and disc_bluray._child(stream_dir, clip + ".m2ts")) for clip in item["clips"])
            marks = sorted((mark["time"] - item["in"]) / float(TICKS) for mark in playlist["marks"]
                           if mark["type"] == 1 and mark["item"] == number - 1 and item["in"] <= mark["time"] <= item["out"])
            seconds = item["ticks"] / float(TICKS)
            same_key = (tuple(item["clips"]), item["in"], item["out"])
            scenes[name] = {"id": name, "seconds": seconds, "angles": item["angles"], "angleSeconds": [seconds] * item["angles"],
                            "seamlessAngleChange": bool(item["seamless_angle_change"]) if item["angles"] > 1 else False,
                            "chapterStarts": [round(m, 3) for m in marks], "missing": absent, "sameAs": identical.get(same_key),
                            "streams": _stream_signature(item["streams"]),
                            "expect": "%s@%d-%d" % ("+".join(item["clips"]), item["in"], item["out"]),
                            "other": [{"group": s.get("group", "other"), "pid": s.get("pid")}
                                      for s in item["streams"] if s.get("group") not in ("video", "audio", "subtitle")]}
            identical.setdefault(same_key, name)
            order.append(name)
            entries.append({"scene": name, "seamlessFromPrevious": bool(item["seamless"])})
            path.append({"id": name, "angle": 1})
        for position, entry in enumerate(entries):
            entry["seamlessToNext"] = position + 1 < len(entries) and entries[position + 1]["seamlessFromPrevious"]
        sections.append({"id": version["id"], "label": "Playlist %s" % version["id"], "versionIds": [version["id"]],
                         "mayChoose": bool(version.get("may_choose_scenes")), "next": None,
                         "subPaths": [s.get("name", "an extra path") for s in version.get("sub_paths") or []], "entries": entries})
        paths[version["id"]] = path
    groups = [{"id": "disc", "label": "All playlists", "order": order, "sections": sections, "scenes": [scenes[n] for n in order]}]
    return {"offered": True, "reason": None, "groups": groups, "versionPaths": paths}


# ---------------------------------------------------------------------------------------------------------------------
# Checking a chosen path.
# ---------------------------------------------------------------------------------------------------------------------

# Say whether the person's list has the right shape: a list of {id: text, angle: whole number, expect: text}.
# Input: anything. Output: True or False. No side effects.
def _list_ok(scenes):
    """Shape check (a True or False is not a whole number here)."""
    if not isinstance(scenes, list):
        return False
    for entry in scenes:
        if not isinstance(entry, dict) or not isinstance(entry.get("id"), str) or not isinstance(entry.get("expect"), str):
            return False
        if not isinstance(entry.get("angle"), int) or isinstance(entry.get("angle"), bool):
            return False
    return True


# Check a chosen path against the scene pool and resolve it.
# Input: the pool, the version dict the path started from (its "vts" says which DVD title set is allowed), the person's list of
# picks and the chapter choice ("disc" or "every-scene"). Output: {"ok": bool, "problems": [plain text], "resolved": list of pick
# dicts, or None when not ok}. A pick dict: {position, id, angle, scene, group, section, seconds, start, follows, seamless,
# may_choose, palette, sub_paths}. Every problem found is listed, in the order of the table in the brief. No side effects.
def check_path(pool, version, scenes, chapters="disc"):
    """Validate and resolve."""
    for failed, text in ((not _list_ok(scenes), LIST_TEXT), (_list_ok(scenes) and not scenes, EMPTY_TEXT),
                         (_list_ok(scenes) and len(scenes) > MAX_PICKS, TOO_MANY_TEXT),
                         (chapters not in ("disc", "every-scene"), CHAPTER_TEXT)):
        if failed:
            return {"ok": False, "problems": [text], "resolved": None}
    if not pool or not pool.get("offered"):
        return {"ok": False, "problems": [STALE_TEXT], "resolved": None}
    where = {}
    for group in pool["groups"]:
        for section in group["sections"]:
            for entry in section["entries"]:
                info = where.setdefault(entry["scene"], {"section": section["id"], "may_choose": False, "palette": section.get("palette"),
                                                         "sub_paths": section.get("subPaths") or []})
                info["may_choose"] = info["may_choose"] or bool(section.get("mayChoose"))
        for scene in group["scenes"]:
            where.setdefault(scene["id"], {"section": None, "may_choose": False, "palette": None, "sub_paths": []})["scene"] = scene
            where[scene["id"]]["group"] = group
    problems, resolved, first_streams, elapsed = [], [], None, 0.0
    allowed = "vts%02d" % version["vts"] if version and version.get("vts") is not None else None
    for position, wanted in enumerate(scenes, 1):
        found = where.get(wanted["id"])
        if found is None or "scene" not in found or found["scene"]["expect"] != wanted["expect"]:
            if STALE_TEXT not in problems:
                problems.append(STALE_TEXT)
            continue
        scene, group, angle = found["scene"], found["group"], wanted["angle"]
        if scene["missing"]:
            problems.append(MISSING_TEXT % position)
        if angle < 1 or angle > scene["angles"]:
            problems.append(ANGLE_TEXT % (position, scene["angles"], angle))
        if position > 1 and scenes[position - 2]["id"] == wanted["id"] and scenes[position - 2]["angle"] == angle:
            problems.append(REPEAT_TEXT % position)
        if allowed is not None and group["id"] != allowed:
            problems.append(OTHER_SET_TEXT % (position, int(group["id"][3:]) if group["id"][3:].isdigit() else 0))
        if first_streams is None:
            first_streams = scene["streams"]
        elif allowed is None and scene["streams"] != first_streams:
            problems.append(TRACKS_TEXT % position)
        seconds = scene["angleSeconds"][angle - 1] if 1 <= angle <= len(scene["angleSeconds"]) else scene["seconds"]
        pick = {"position": position, "id": wanted["id"], "angle": angle, "scene": scene, "group": group["id"],
                "section": found["section"], "seconds": seconds, "start": round(elapsed, 3), "follows": False, "seamless": False,
                "may_choose": found["may_choose"], "palette": found["palette"], "sub_paths": found["sub_paths"]}
        if resolved and resolved[-1]["group"] == group["id"]:
            pick["follows"], pick["seamless"] = _follows(group, resolved[-1], pick)
        resolved.append(pick)
        elapsed += seconds
    if problems:
        return {"ok": False, "problems": problems, "resolved": None}
    return {"ok": True, "problems": [], "resolved": resolved}


# Say whether the disc itself plays pick B straight after pick A, and whether it marks that join seamless.
# Input: the group dict, the previous pick and this pick (both need "id"). Output: (follows, seamless). No side effects.
def _follows(group, previous, pick):
    """The shared work of follows_on_disc."""
    if previous["id"] == pick["id"]:
        return False, False
    sections = {section["id"]: section for section in group["sections"]}
    for section in group["sections"]:
        names = [entry["scene"] for entry in section["entries"]]
        for index in range(len(names) - 1):
            if names[index] == previous["id"] and names[index + 1] == pick["id"]:
                return True, bool(section["entries"][index + 1]["seamlessFromPrevious"])
        # A DVD chain with no commands that continues into the next chain: its last scene is followed by that chain's first.
        target = sections.get(section.get("next"))
        if names and names[-1] == previous["id"] and target and target["entries"] and target["entries"][0]["scene"] == pick["id"]:
            return True, bool(target["entries"][0]["seamlessFromPrevious"])
    return False, False


# Say whether the disc itself plays one scene straight after another (inside one section, or across a DVD chain's next-chain link).
# Input: the group dict from the pool, the previous pick and this pick (each a dict with "id"). Output: True or False. A scene that
# repeats (same id) never follows itself. No side effects.
def follows_on_disc(group, previous_pick, pick):
    """True when the disc plays `pick` right after `previous_pick`."""
    return _follows(group, previous_pick, pick)[0]


# ---------------------------------------------------------------------------------------------------------------------
# Chapters, notes and Run Log lines.
# ---------------------------------------------------------------------------------------------------------------------

# The chapter start times of a chosen path: the disc's own chapter points that fall in the chosen scenes (or one at every scene),
# on the new clock, with starts closer than half a second folded together.
# Input: the resolved picks and the mode ("disc" or "every-scene"). Output: a sorted list of seconds, rounded to milliseconds,
# beginning with 0.0. No side effects.
def path_chapter_starts(resolved, mode="disc"):
    """Chapter starts on the path's own clock."""
    found = [0.0]
    for pick in resolved:
        if mode == "every-scene":
            found.append(pick["start"])
        else:
            found.extend(pick["start"] + offset for offset in pick["scene"].get("chapterStarts") or [])
    result = []
    for start in sorted(round(float(s), 3) for s in found):
        if not result or start - result[-1] >= CHAPTER_MERGE:
            result.append(start)
    return result


# The notes about a path the person should see before saving and that go in the Run Log: joins the disc does not make, joins the disc
# marks as not seamless, and subtitle colours that differ between scenes.
# Input: the resolved picks, the version dict and the kind. Output: a list of plain sentences (at most MAX_LINES join lines).
def path_notes(resolved, version, kind):
    """Warnings for the join points."""
    lines = []
    for pick in resolved[1:]:
        if not pick["follows"]:
            lines.append(MADE_JOIN_TEXT % disc_save._clock(pick["start"]))
        elif not pick["seamless"]:
            lines.append(NOT_SEAMLESS_TEXT % disc_save._clock(pick["start"]))
    if len(lines) > MAX_LINES:
        lines = lines[:MAX_LINES] + [MORE_JOINS_TEXT % (len(lines) - MAX_LINES)]
    if kind == "dvd" and len({p["palette"] for p in resolved if p.get("palette")}) > 1:
        lines.append(PALETTE_TEXT)
    return lines


# The lines the Run Log gets about a chosen path, in the order the brief lists them.
# Input: the resolved picks, the version dict, the kind and optionally the source to name (never a mount path). Output: a list.
def run_log_lines(resolved, version, kind, source=None):
    """Menus, the custom-path line, scene-choosing, left-out streams, join notes, angle choices, source."""
    lines = [disc_save.MENUS_TEXT, CUSTOM_TEXT % len(resolved)]
    if version.get("may_choose_scenes") or any(p.get("may_choose") for p in resolved):
        lines.append(disc_save.CHOOSE_TEXT)
    if kind == "bluray":
        seen = []
        for pick in resolved:
            for name in pick.get("sub_paths") or []:
                if name not in seen:
                    seen.append(name)
                    lines.append("Left out: %s (an extra path of the playlist)." % name)
        for other in (resolved[0]["scene"].get("other") or []) if resolved else []:
            lines.append("Left out: %s stream (packet id %s)." % (other.get("group", "other"), other.get("pid", "?")))
    lines.extend(path_notes(resolved, version, kind))
    angled = [p for p in resolved if p["scene"]["angles"] > 1]
    for pick in angled[:MAX_LINES]:
        lines.append("Scene %d: angle %d of %d." % (pick["position"], pick["angle"], pick["scene"]["angles"]))
    if len(angled) > MAX_LINES:
        lines.append(MORE_ANGLES_TEXT % (len(angled) - MAX_LINES))
    if source:
        lines.append("Source: %s" % source)
    return lines


# The suggested output name of a path of chosen scenes: "<Disc> (Version N, chosen scenes).mkv", or without "Version N" when the disc
# has only one distinct version.
# Input: the disc name, N (the version's number among the distinct versions, longest first), how many distinct versions there are
# and the extension with its dot. Output: the clean file name. No side effects.
def suggested_name(disc_name, number, distinct_count, ext=".mkv"):
    """The default file name."""
    parts = (["Version %d" % number] if distinct_count > 1 else []) + ["chosen scenes"]
    return disc_save._clean_name("%s (%s)" % (disc_name, ", ".join(parts)), ext)


# ---------------------------------------------------------------------------------------------------------------------
# Pieces: planning the copy of a chosen path, and the small head copy for a preview picture.
# ---------------------------------------------------------------------------------------------------------------------

# Make the segment (in the shape DvdDisc.angle_runs returns) for one pick on a DVD.
# Input: the disc, the pick and whether the scene starts a new piece. Output: the segment dict. Reads the cell's own slices through
# disc.walk_cell. Raises DiscError when the scene cannot be found in the title set.
def _dvd_segment(disc, pick, split):
    """The reader's own cell walk for one pick."""
    vts_number = int(pick["group"][3:])
    chain_number = int(pick["section"][3:])
    chain = disc.vts[vts_number]["chains"][chain_number]
    cell = next((c for c in chain["cells"] if disc_dvd.DvdDisc.key_text(disc_dvd.DvdDisc.cell_key(vts_number, c)) == pick["id"]), None)
    if cell is None:
        raise DiscError(STALE_TEXT)
    block = next((g for g in chain["angle_groups"] if cell["index"] == g[0]), None)
    number = None
    if block:
        number = max(1, min(pick["angle"], len(block)))
        cell = chain["cells"][block[number - 1] - 1]
    return {"vts": vts_number, "chain": chain_number, "cell_index": cell["index"], "key": disc_dvd.DvdDisc.cell_key(vts_number, cell),
            "angle": number, "runs": disc.walk_cell(vts_number, cell, number), "seconds": cell["seconds"], "seamless": cell["seamless"],
            "interleaved": cell["interleaved"], "time_stamp_break": cell["time_stamp_break"], "split_before": split}


# Plan the copy of a chosen path.
# Input: the kind, the disc root, the resolved picks, and the DvdDisc (for a DVD; opened here when not given). Output: {pieces, bytes,
# chapter_starts (the disc's own chapters, "disc" mode), trims, language_source (Blu-ray: {"audio", "subtitles"} lists of the first
# pick's play item; DVD: None, use the version's lists), palette (DVD: the first pick's chain colour table; else None)}. A made join
# always starts a new piece. Reads only what the plan functions of disc_save read. Raises DiscError / DiscProtected.
def plan_path(kind, root, resolved, disc=None):
    """Pieces, total bytes, chapters, trims."""
    palette, language_source = None, None
    if kind == "bluray":
        playlists, pieces = {}, []
        for pick in resolved:
            playlist_id, number = pick["id"].rsplit("/", 1)
            if playlist_id not in playlists:
                playlists[playlist_id] = disc_save._bluray_playlist(root, playlist_id)
            pieces.append(disc_save.bluray_item_piece(root, playlists[playlist_id], int(number), pick["angle"]))
        first_playlist, first_number = resolved[0]["id"].rsplit("/", 1)
        lists = disc_bluray._stream_lists({"items": [playlists[first_playlist]["items"][int(first_number) - 1]]})
        language_source = {"audio": lists["audio"], "subtitles": lists["subtitles"]}
    else:
        disc = disc or disc_dvd.DvdDisc(root)
        segments = [_dvd_segment(disc, pick, not pick["follows"]) for pick in resolved]
        pieces = disc_save.dvd_pieces_from_segments(disc, segments)
        first = resolved[0]
        palette = list(disc.vts[int(first["group"][3:])]["chains"][int(first["section"][3:])]["palette"])
    return {"pieces": pieces, "bytes": sum(p["bytes"] for p in pieces), "chapter_starts": path_chapter_starts(resolved, "disc"),
            "trims": [dict(p["trim"]) for p in pieces], "language_source": language_source, "palette": palette}


# Copy the start of one scene into a new file, for a preview picture. Nothing but our own reader touches the disc; the copy is the
# only thing a picture tool is later given. The copy is cut at 2,048 sectors (DVD) or 8 MiB (Blu-ray).
# Input: the kind, the disc root, one resolved pick, the new file's path and optionally the DvdDisc. Output: bytes written. Side effects:
# creates the file (and removes it again if the copy fails). Raises DiscProtected (PROTECTED_TEXT) at a marked pack or unit, DiscError.
def copy_scene_head(kind, root, pick, destination, disc=None):
    """The head of one scene, checked as it is copied."""
    if kind == "bluray":
        playlist_id, number = pick["id"].rsplit("/", 1)
        playlist = disc_save._bluray_playlist(root, playlist_id)
        piece = disc_save.bluray_item_piece(root, playlist, int(number), pick["angle"])
        length = min(piece["end_byte"] - piece["start_byte"], HEAD_BYTES)
        piece["end_byte"] = piece["start_byte"] + length - length % PACKET
        return _remove_on_failure(destination, lambda: disc_save.copy_bluray_piece(piece, destination))
    disc = disc or disc_dvd.DvdDisc(root)
    segment = _dvd_segment(disc, pick, False)
    runs, left = [], HEAD_SECTORS
    for start, end in segment["runs"]:
        if left <= 0:
            break
        take = min(end - start + 1, left)
        runs.append((start, start + take - 1))
        left -= take
    return _remove_on_failure(destination, lambda: _write_dvd_head(disc, segment["vts"], runs, destination))


# Write the sectors of some runs to a new file, refusing at the first scrambled pack.
# Input: the disc, the title set, the runs and the file path. Output: bytes written. Side effects: creates the file.
def _write_dvd_head(disc, vts_number, runs, destination):
    """Copy the sectors one by one through read_runs."""
    written = 0
    with open(destination, "xb") as out:
        for chunk in disc.read_runs(vts_number, runs):
            for at in range(0, len(chunk), SECTOR):
                if disc_dvd.is_scrambled(chunk[at:at + SECTOR]):
                    raise DiscProtected(PROTECTED_TEXT)
            out.write(chunk)
            written += len(chunk)
    return written


# Run a copy that creates a file, and remove that file if the copy raises (only when this call created it).
# Input: the file path and the copy function. Output: what the function returns. Raises what the function raises.
def _remove_on_failure(destination, copy):
    """Never leave a half copy behind."""
    existed = os.path.lexists(destination)
    try:
        return copy()
    except BaseException:
        if not existed and os.path.lexists(destination):
            os.remove(destination)
        raise
