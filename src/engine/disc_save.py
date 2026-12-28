# Disc saving: open a disc source, list what can be saved, copy the chosen version and angle, and name the pieces of the result.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Stage 4 of the disc plan (docs/plans/disc-angles-and-seamless-branching.md, decision D-480).

Plain words used here:
  source     what the person gave: an ISO image, a disc folder, or a disc that is put in (a "volume").
  version    one title (DVD) or playlist (Blu-ray) of the disc; angle is one of the alternative pictures of a scene.
  piece      one file our own reader copied off the disc. The join then reads ONLY these copies, never the disc.

Rules kept here (D-469, D-471, D-479, D-480):
  * Pure Python 3.9 standard library. No decryption, no libdvdread, libdvdnav, libbluray or libaacs.
  * Nothing is ever written in or beside the disc. The pieces go into a working folder the caller makes in the output folder.
  * FFmpeg, ffprobe and MKVToolNix are never given a path on the disc; this module is why: it copies first, then they join.
  * A protected-looking disc is refused before anything is copied, and again while copying (a mark in a unit being copied).
  * No module here imports remux_helper; remux_helper imports this one.

Main entry points:
    open_source(spec, destination)   context manager: checks the source, mounts an ISO read-only, always detaches it
    list_disc(spec, extra=None)      what can be saved (one dict, nothing is written); extra adds the scene pool
    bluray_pieces / copy_bluray_piece, dvd_pieces / copy_dvd_piece   the plan and the byte-for-byte copy
    chapter_document, track_languages, palette_rgb, run_log_lines, space_needed, suggested_name, refuse_inside_source
"""
# contextlib builds the source helper; json for the no-mount-path check; os and re for paths and names.
import contextlib
import json
import os
import re

# The readers and the shared pieces. The names with a leading underscore in disc_bluray are private there; they are used here
# on purpose (same project, same release) so the disc folder is located and read the one way everywhere.
import chapters
import disc_bluray
import disc_common
import disc_dvd
import output_names
from disc_common import DiscError, DiscProtected, PROTECTED_TEXT

# The 192-byte source packet of an m2ts clip and the 2048-byte sector of a DVD.
PACKET = disc_bluray.PACKET
UNIT = disc_bluray.UNIT
SECTOR = disc_dvd.SECTOR
# Playlist clock: 45,000 ticks a second. One 25th of a second, the slack allowed when deciding a play item uses a whole clip.
TICKS = disc_bluray.TICKS
SLACK_TICKS = TICKS // 25
# Plain wording.
SACD_TEXT = ("This is an SACD image. SACD images are not supported, and ready-made DSF or DFF audio files are not supported yet either.")
DVD_AUDIO_TEXT = "This is a DVD-Audio disc. DVD-Audio discs are not supported."
INSIDE_TEXT = "The output folder is inside the disc. Choose a folder outside it; nothing on the disc is ever changed."
MENUS_TEXT = "The disc's menus and interactive features are not saved; each version and angle is saved as an ordinary video."
CHOOSE_TEXT = ("This title may choose scenes while it plays, using the disc's own programs. The path you chose has been saved; "
               "the disc may have other versions.")
# Bytes written for every byte copied off the disc: the pieces, the join's temporary MKVs and the finished file. Plus a cushion.
SPACE_FACTOR = 3
SPACE_CUSHION = 16 * 1000 * 1000


# ---------------------------------------------------------------------------------------------------------------------
# Source: what was given, checked and (for an image) mounted.
# ---------------------------------------------------------------------------------------------------------------------

# Say whether an image file is an SACD image: eight bytes at sector 510 read SACDMTOC (the Super Audio CD master table).
# Input: the image path. Output: True or False. Side effects: reads eight bytes of the image; a read error means False.
def _is_sacd(path):
    """True when the image's sector 510 starts with the SACD table of contents mark."""
    try:
        with open(path, "rb") as handle:
            handle.seek(510 * SECTOR)
            return handle.read(8) == b"SACDMTOC"
    except OSError:
        return False


# Find the folder that holds VIDEO_TS or BDMV from a path the person gave (the folder itself, or one of those two inside it).
# Input: a path. Output: the absolute path of that folder. No side effects.
def _disc_root(path):
    """The disc root: the given folder, or its parent when VIDEO_TS, AUDIO_TS or BDMV was given."""
    path = os.path.abspath(path)
    return os.path.dirname(path) if os.path.basename(path).upper() in ("BDMV", "VIDEO_TS", "AUDIO_TS") else path


# Say which kind of disc a root folder holds.
# Input: the disc root. Output: "bluray" or "dvd". Raises DiscError (plain words) for DVD-Audio or for anything else.
def detect_kind(root):
    """BDMV means Blu-ray, VIDEO_TS means DVD-Video; AUDIO_TS alone is DVD-Audio, which is refused."""
    if not os.path.isdir(root):
        raise DiscError("That is not a folder. Give a Blu-ray or DVD disc folder, an image, or a disc.")
    names = {name.upper() for name in disc_common.list_folder(root)}
    if "BDMV" in names:
        return "bluray"
    if "VIDEO_TS" in names:
        return "dvd"
    if "AUDIO_TS" in names:
        raise DiscError(DVD_AUDIO_TEXT)
    raise DiscError("No BDMV or VIDEO_TS folder was found, so this does not look like a Blu-ray or DVD-Video disc.")


# The identity of a path on disk: its device and file number. Two spellings of one place (other capitals on a case-insensitive
# volume, a link, the macOS /System/Volumes/Data alias) have the same identity. Input: a path. Output: a tuple or None.
def _identity(path):
    """(st_dev, st_ino) or None when the path cannot be read."""
    try:
        found = os.stat(path)
    except OSError:
        return None
    return (found.st_dev, found.st_ino)


# Refuse a destination that lies inside the disc, the image or the mounted image. The check is by the places' own identity (so
# a different spelling, a link or an alias cannot get past) and by real path text.
# Input: the destination file path (or None to skip) and a list of source paths (the disc root, VIDEO_TS, BDMV, the mount
# point, /Volumes/<name>, the image file). Output: nothing. Raises DiscError (INSIDE_TEXT). No side effects.
def refuse_inside_source(destination, source_roots):
    """The destination's own folder must not be, or be inside, any source path; the destination must not BE the image file."""
    if not destination:
        return
    target = os.path.realpath(os.path.dirname(os.path.abspath(destination)))
    exact = os.path.realpath(os.path.abspath(destination))
    roots = [root for root in source_roots if root]
    wanted = {_identity(root) for root in roots} - {None}
    # The folder and each of its parents that exists, by identity; and the destination itself when it already exists.
    places = [exact] + [target]
    parent = target
    while True:
        up = os.path.dirname(parent)
        if up == parent:
            break
        places.append(up)
        parent = up
    if wanted and any(_identity(place) in wanted for place in places):
        # A source that is a file (the image) is matched only by the destination itself; a folder only by the destination's
        # folder or one of its parents (a parent of the destination can never be the image file, so no false match).
        raise DiscError(INSIDE_TEXT)
    for root in roots:
        real = os.path.realpath(root)
        if exact == real or target == real or target.startswith(real.rstrip(os.sep) + os.sep):
            raise DiscError(INSIDE_TEXT)


# Open a source for work. For an image: check for SACD, mount it read-only, check the destination again against the real mount
# point, and ALWAYS detach it when the block ends. For a folder or a disc that is put in: check the destination first.
# Input: the spec {"type": "iso"|"folder"|"volume", "path" or "name"} and the destination (or None). Output (as a `with`
# value): {"root": the folder the readers use, "display": what to show people (never a mount path for an image), "mount":
# the mount point or None, "type": the spec's type}. Raises DiscError with plain words.
@contextlib.contextmanager
def open_source(spec, destination=None):
    """Context manager for one disc source."""
    kind = spec.get("type") if isinstance(spec, dict) else None
    if kind == "iso":
        path = os.path.abspath(str(spec.get("path") or ""))
        if not os.path.isfile(path):
            raise DiscError("The disc image was not found: %s" % path)
        if _is_sacd(path):
            raise DiscError(SACD_TEXT)
        refuse_inside_source(destination, [path])
        with disc_bluray.mounted_image(path) as mount:
            root = _disc_root(mount)
            # Again, against where the image really is mounted.
            refuse_inside_source(destination, [mount, root, path])
            detect_kind(root)
            yield {"root": root, "display": path, "mount": mount, "type": "iso"}
        return
    if kind == "volume":
        name = str(spec.get("name") or "")
        if not name or "/" in name:
            raise DiscError("The disc has no usable name.")
        path = os.path.join("/Volumes", name)
        if not os.path.isdir(path):
            raise DiscError("The disc %s is no longer inserted." % name)
    elif kind == "folder":
        path = os.path.abspath(str(spec.get("path") or ""))
        if not os.path.isdir(path):
            raise DiscError("The disc folder was not found: %s" % path)
    else:
        raise DiscError("The disc source is not one of: image, folder or disc.")
    root = _disc_root(path)
    detect_kind(root)
    refuse_inside_source(destination, [root, path, os.path.join(root, "VIDEO_TS"), os.path.join(root, "BDMV")])
    yield {"root": root, "display": root, "mount": None, "type": kind}


# The name of the disc for output file names: the image's file name without its ending, the name of the folder that holds
# VIDEO_TS or BDMV, or the volume's name.
# Input: the spec and the disc root. Output: text. No side effects.
def disc_name(spec, root):
    """A short human name for the disc."""
    if spec.get("type") == "iso":
        return os.path.splitext(os.path.basename(str(spec.get("path"))))[0]
    if spec.get("type") == "volume":
        return str(spec.get("name"))
    return os.path.basename(os.path.abspath(root).rstrip(os.sep)) or "Disc"


# Make a file name safe: no slash, colon or control characters, no leading or trailing blanks or dots, and a stem short
# enough for the drive. Judged by output_names.problems.
# Input: the stem and the extension (with its dot). Output: the clean full name.
def _clean_name(stem, extension):
    """A name that output_names.problems finds no error in (best effort: the stem is cut until it does)."""
    stem = re.sub(r"[\x00-\x1f\x7f/:]", "-", stem).strip(" .") or "Disc"
    stem = stem[:150]
    name = stem + extension
    errors, _ = output_names.problems(name)
    while errors and len(stem) > 8:
        stem = stem[:-8].rstrip(" .") or "Disc"
        name = stem + extension
        errors, _ = output_names.problems(name)
    return name


# The suggested output name of one version and angle: "<Disc> (Version N, angle A).ext". "Version N" is left out when the disc
# has only one distinct version, and "angle A" when this version has no angles.
# Input: the disc name, N (listing order among the non-duplicate versions, longest first), A, whether the version has angles,
# how many distinct versions there are, the extension with its dot. Output: the clean file name.
def suggested_name(disc, number, angle, has_angles, distinct_count, ext=".mkv"):
    """The default file name."""
    parts = []
    if distinct_count > 1:
        parts.append("Version %d" % number)
    if has_angles:
        parts.append("angle %d" % angle)
    stem = "%s (%s)" % (disc, ", ".join(parts)) if parts else disc
    return _clean_name(stem, ext)


# Describe a disc root with the reader that fits.
# Input: the disc root. Output: (kind, description dict). The reader's own errors come back inside the description.
def describe(root):
    """The reader's description of the disc."""
    kind = detect_kind(root)
    return kind, (disc_bluray.describe_disc(root) if kind == "bluray" else disc_dvd.describe_disc(root))


# Replace every disc mount path in a description with the path the person gave, so no mount point is ever stored or shown.
# Input: any nested dict/list/text, the paths to replace and the text to put instead. Output: a copy.
def _rewrite_paths(value, old_paths, shown):
    """Recursive text replacement, longest path first."""
    if isinstance(value, str):
        for old in sorted({p for p in old_paths if p}, key=len, reverse=True):
            value = value.replace(old, shown)
        return value
    if isinstance(value, dict):
        return {key: _rewrite_paths(item, old_paths, shown) for key, item in value.items()}
    if isinstance(value, list):
        return [_rewrite_paths(item, old_paths, shown) for item in value]
    if isinstance(value, tuple):
        return [_rewrite_paths(item, old_paths, shown) for item in value]
    return value


# List what can be saved from a source, writing nothing. An image is mounted, described and detached inside this one call.
# Input: the spec and optionally `extra`, a function called inside the open source as extra(kind, root, description) whose result is
# stored as "scenePool" (the scene picker's list; kept as a parameter so this module does not import disc_custom_path).
# Output: {source, kind, discName, defaultFolder (None for a disc that is put in), description, outputs: [{versionId,
# angle, suggestedName}], scenePool (only when `extra` is given)}. No mount path appears for an image. Raises DiscError (plain words).
def list_disc(spec, extra=None):
    """The Disc sheet's listing."""
    pool = None
    with open_source(spec) as source:
        kind, description = describe(source["root"])
        name = disc_name(spec, source["root"])
        if extra is not None:
            # "extra" is our own callback, not a database query (bandit B610 is a false alarm here).
            pool = extra(kind, source["root"], description)  # nosec B610
        if spec.get("type") == "iso":
            description = _rewrite_paths(description, [source["mount"], source["root"], os.path.realpath(source["mount"] or "")],
                                         source["display"])
            pool = _rewrite_paths(pool, [source["mount"], source["root"], os.path.realpath(source["mount"] or "")], source["display"])
        default = None
        if spec.get("type") == "iso":
            default = os.path.dirname(source["display"])
        elif spec.get("type") == "folder":
            default = os.path.dirname(source["root"])
    distinct = [v for v in description.get("versions", []) if v.get("duplicate_of") is None]
    outputs = []
    for number, version in enumerate(distinct, 1):
        for angle in range(1, int(version.get("angles") or 1) + 1):
            outputs.append({"versionId": version["id"], "angle": angle,
                            "suggestedName": suggested_name(name, number, angle, bool(version.get("has_angles")), len(distinct))})
    result = {"source": dict(spec), "kind": kind, "discName": name, "defaultFolder": default, "description": description,
              "outputs": outputs}
    if extra is not None:
        result["scenePool"] = pool
    if spec.get("type") == "iso" and source["mount"] and source["mount"] in json.dumps(result):
        # Belt and braces: the real mount point never reaches the caller for an image. Only that path is taken out; other
        # text that happens to contain /Volumes/ (an image on an external drive) is left exactly as it is.
        result = _rewrite_paths(result, [source["mount"], os.path.realpath(source["mount"])], "")
    return result


# ---------------------------------------------------------------------------------------------------------------------
# Chapters, languages, subtitle colours, space and the Run Log lines.
# ---------------------------------------------------------------------------------------------------------------------

# Build the chapter document the disc's chapters make, in the form chapter_save.apply_to_output takes.
# Input: the chapter start times in seconds (in order) and the file's duration in seconds. Output: (document, notes). A start at
# or after the duration is left out and named in the notes (for the Run Log). Chapters are named "Chapter N", language en.
def chapter_document(chapter_starts, duration):
    """One chapter set with a chapter per start."""
    rows, notes = [], []
    for number, start in enumerate(chapter_starts, 1):
        if duration is not None and start >= duration - 0.001 and number > 1:
            notes.append("Chapter %d starts at %s, which is at or after the end of the video, so it was left out." % (number, _clock(start)))
            continue
        rows.append(chapters.new_chapter(chapters.seconds_to_ns(_exact(start)), [{"name": "Chapter %d" % number, "language": "en"}]))
    return {"origin": "disc", "editions": [chapters.new_edition(rows, default=True)] if rows else []}, notes


# A number of seconds as an exact fraction of a second to the millisecond (so chapter times do not carry float noise).
# Input: seconds. Output: Fraction.
def _exact(seconds):
    """Millisecond-exact seconds."""
    from fractions import Fraction
    return Fraction(int(round(float(seconds) * 1000)), 1000)


# Seconds as h:mm:ss for plain-language lines.
# Input: seconds. Output: text. No side effects.
def _clock(seconds):
    """h:mm:ss."""
    total = int(round(float(seconds)))
    return "%d:%02d:%02d" % (total // 3600, (total // 60) % 60, total % 60)


# The first number in an ffprobe stream id such as "0x1100" or "0x80" (text) or an int. Output: int or None.
def _stream_id(value):
    """ffprobe's id field as a number."""
    try:
        return int(str(value), 0)
    except (TypeError, ValueError):
        return None


# Where a DVD audio stream id starts for each audio coding (Dolby Digital 0x80, DTS 0x88, LPCM 0xA0, MPEG 0xC0).
AUDIO_BASES = {"Dolby Digital": 0x80, "DTS": 0x88, "LPCM": 0xA0, "MPEG-1 audio": 0xC0, "MPEG-2 audio": 0xC0}


# Find the disc's track a DVD stream id belongs to. When the listing carries the chain's stream numbers ("numbers") they decide
# (so a subtitle sent twice, for letterbox and for pan-scan, is the same track both times); a listing without them falls back to
# the track's own index. Input: the listing's tracks of one kind, "audio" or "subtitle", and the stream id. Output: (entry or
# None, True when the id is one the disc's numbering covers). No side effects.
def _dvd_entry(table, key, ident):
    """The track entry for a DVD stream id."""
    if key == "subtitle":
        if not 0x20 <= ident < 0x40:
            return None, False
        number = ident - 0x20
        # The track whose MAIN number this is wins; padded fields of other tracks only count when nothing else claims it.
        for entry in table:
            if number in (entry.get("main_numbers") or []):
                return entry, True
        for entry in table:
            if "numbers" in entry:
                if number in entry["numbers"]:
                    return entry, True
            elif entry.get("index") == number:
                return entry, True
        return None, True
    # ffprobe numbers MPEG sound 0x1c0 and up; the disc's own numbering is 0xc0 and up.
    ident = ident - 0x100 if 0x1C0 <= ident < 0x1C8 else ident
    for low, high in ((0x80, 0x88), (0x88, 0x90), (0xA0, 0xA8), (0xC0, 0xC8)):
        if low <= ident < high:
            number = ident - low
            for entry in table:
                if "numbers" in entry:
                    if number in entry["numbers"] and AUDIO_BASES.get(entry.get("codec"), low) == low:
                        return entry, True
                elif entry.get("index") == number:
                    return entry, True
            return None, True
    return None, False


# Work out each audio and subtitle stream's language, from how the piece's streams are numbered on the disc.
# Input: probe (the list of stream dicts ffprobe gave for a copied piece: codec_type, id), description (the version dict) and
# the kind ("dvd" or "bluray"). Output: {"audio": [language or None in the piece's order], "subtitle": [...], "notes": [text]}.
# DVD: AC-3 stream ids 0x80+i, DTS 0x88+i, LPCM 0xA0+i, MPEG audio 0xC0+i, picture subtitles 0x20+i, i being the disc's own index.
# Blu-ray: the packet id in the playlist's stream table. When ids are missing the order is used, and the notes say so.
def track_languages(probe, description, kind):
    """Languages by stream id, falling back to order."""
    notes = []
    result = {"audio": [], "subtitle": [], "notes": notes}
    wanted = {"audio": description.get("audio") or [], "subtitle": description.get("subtitles") or []}
    for codec_type, key in (("audio", "audio"), ("subtitle", "subtitle")):
        streams = [s for s in probe if s.get("codec_type") == codec_type]
        table = wanted[key]
        used_order = False
        for position, stream in enumerate(streams):
            ident = _stream_id(stream.get("id"))
            language = None
            found = False
            if ident is not None and kind == "dvd":
                entry, found = _dvd_entry(table, key, ident)
                language = entry.get("language") if entry else None
            elif ident is not None and kind == "bluray":
                entry = next((e for e in table if e.get("pid") == ident), None)
                found = entry is not None
                language = entry.get("language") if entry else None
            if not found and ident is None and position < len(table):
                used_order = True
                language = table[position].get("language")
            result[key].append(language if language and language != "und" else None)
        if used_order:
            notes.append("The %s tracks' languages were matched by their order, because their stream numbers could not be read." % key)
    return result


# Convert a disc palette entry (a 32-bit word 0x00YYCrCb) into the six-digit colour a subtitle .idx file lists.
# Input: the word. Output: "rrggbb" lower-case hex. BT.601, values clamped to 0..255. No side effects.
def palette_rgb(word):
    """BT.601 colour of one palette entry."""
    y, cr, cb = (word >> 16) & 0xFF, (word >> 8) & 0xFF, word & 0xFF
    red = y + 1.402 * (cr - 128)
    green = y - 0.344136 * (cb - 128) - 0.714136 * (cr - 128)
    blue = y + 1.772 * (cb - 128)
    return "".join("%02x" % max(0, min(255, int(round(v)))) for v in (red, green, blue))


# How much free space a disc job needs on the output drive: the copied pieces, the join's temporary MKVs and the finished file
# can all be there at once, so three times the copied bytes, plus a cushion.
# Input: the bytes the pieces will take. Output: bytes.
def space_needed(total_copy_bytes):
    """Peak space estimate."""
    return SPACE_FACTOR * int(total_copy_bytes) + SPACE_CUSHION


# The lines the Run Log gets about what was and was not carried.
# Input: the version dict from the description, the angle, the kind and (optional) the source to name: the image path or the folder,
# never a mount path. Output: a list of plain sentences.
def run_log_lines(version, angle, kind, source=None):
    """Menus, scene-choosing, left-out streams, non-seamless joins, the angle."""
    lines = [MENUS_TEXT]
    if version.get("may_choose_scenes"):
        lines.append(CHOOSE_TEXT)
    for sub in version.get("sub_paths") or []:
        lines.append("Left out: %s (an extra path of the playlist)." % sub.get("name", "an extra path"))
    for other in version.get("other") or []:
        lines.append("Left out: %s stream (packet id %s)." % (other.get("group", "other"), other.get("pid", "?")))
    for index, item in enumerate(version.get("items") or []):
        if index > 0 and not item.get("seamless"):
            lines.append("The join at %s is not seamless on the disc; it was joined the same way." % _clock(item.get("start_seconds", 0)))
    if version.get("has_angles"):
        lines.append("Angle %d of %d." % (angle, int(version.get("angles") or 1)))
    if source:
        lines.append("Source: %s" % source)
    return lines


# ---------------------------------------------------------------------------------------------------------------------
# Copying the chosen pieces off the disc, byte for byte. Everything the join later reads is one of these copies.
# ---------------------------------------------------------------------------------------------------------------------

# The finest step the clip information file's cut-point times are stored in (256 ticks, about 5.7 ms). A play item's in- or
# out-time within this of a cut point counts as being on it.
ENTRY_STEP = 256


# Format a number of ticks as a plain decimal seconds string for the join's start/end fields (six places, exact to the tick).
# Input: ticks (45 kHz). Output: text such as "0.500000".
def _seconds_text(ticks):
    """Seconds as text."""
    return "%.6f" % (ticks / float(TICKS))


# Find the first PAT (packet id 0) and PMT source packets of a clip, so a copy that starts in the middle can be given its
# stream table in front. Only the first 200 packets are looked at.
# Input: the first bytes of the clip. Output: a list of 192-byte packets (empty when none is found).
def _psi_packets(head):
    """The clip's first PAT packet and the first packet of the program map it names."""
    try:
        return _psi_from(head)
    except IndexError:
        # Odd or damaged data: no stream table is found, and the caller says so in plain words.
        return []


# The reading part of _psi_packets (it may raise IndexError on damaged data). Input and output as _psi_packets.
def _psi_from(head):
    """PAT and PMT source packets."""
    packets = [head[i:i + PACKET] for i in range(0, min(len(head), 200 * PACKET) - PACKET + 1, PACKET)]
    pat = next((p for p in packets if p[4] == 0x47 and (((p[5] & 0x1F) << 8) | p[6]) == 0), None)
    if pat is None:
        return []
    ts = pat[4:]
    offset = 4 + (1 + ts[4] if (ts[3] >> 4) & 2 else 0)
    section = offset + 1 + ts[offset]
    length = ((ts[section + 1] & 0x0F) << 8) | ts[section + 2]
    pmt_pid = None
    for at in range(section + 8, section + 3 + length - 4, 4):
        if at + 4 <= len(ts) and ((ts[at] << 8) | ts[at + 1]) != 0:
            pmt_pid = ((ts[at + 2] & 0x1F) << 8) | ts[at + 3]
            break
    pmt = next((p for p in packets if p[4] == 0x47 and (((p[5] & 0x1F) << 8) | p[6]) == pmt_pid), None) if pmt_pid is not None else None
    return [pat] + ([pmt] if pmt is not None else [])


# Plan the pieces of one Blu-ray playlist along one angle: for each play item, which clip, which bytes, and what is left to trim.
# Input: the disc root, the playlist id ("00001") and the angle (1 to 9). Output: a list of piece dicts {kind "bluray", item,
# clip, path, whole, start_byte, end_byte, prefix (PAT and PMT packets to put in front, or b""), trim {start, end} (seconds text
# or None), bytes (what will be written)}. Reads only the playlist, the clip information files and the first packets of a clip
# that is cut in the middle. Raises DiscError (plain words) when the angle does not exist, a clip is missing, or a clip used in
# part has no usable cut points.
def bluray_pieces(root, version_id, angle):
    """The plan for the play items of one playlist."""
    playlist = _bluray_playlist(root, version_id)
    most = max([i["angles"] for i in playlist["items"]] or [1])
    if angle < 1 or angle > most:
        raise DiscError("This version has %d angle%s, so angle %d does not exist." % (most, "" if most == 1 else "s", angle))
    return [bluray_item_piece(root, playlist, number, angle) for number in range(1, len(playlist["items"]) + 1)]


# Read and parse one playlist of a Blu-ray disc folder.
# Input: the disc root and the playlist id ("00001"). Output: the parsed playlist (disc_bluray.parse_mpls). Reads one small file.
# Raises DiscError (plain words) when the disc has no such playlist.
def _bluray_playlist(root, version_id):
    """The parsed playlist."""
    root, bdmv = disc_bluray._locate(root)
    playlist_dir = disc_bluray._child(bdmv, "PLAYLIST")
    path = disc_bluray._child(playlist_dir, version_id + ".mpls") if playlist_dir else None
    if path is None:
        raise DiscError("The disc has no playlist %s." % version_id)
    return disc_bluray.parse_mpls(disc_bluray._read_small(path, "The playlist " + version_id), version_id)


# Plan the piece of ONE play item of a playlist along one angle: which clip, which bytes, and what is left to trim.
# Input: the disc root, the parsed playlist (from _bluray_playlist or disc_bluray.parse_mpls), the play item's number counting from 1,
# and the angle. Output: one piece dict (the same shape bluray_pieces lists). Reads the clip information file and, for a clip cut
# in the middle, its first packets. Raises DiscError (plain words) for a missing clip or unusable cut points.
def bluray_item_piece(root, playlist, number, angle):
    """The plan for one play item."""
    root, bdmv = disc_bluray._locate(root)
    clip_dir = disc_bluray._child(bdmv, "CLIPINF")
    stream_dir = disc_bluray._child(bdmv, "STREAM")
    item = playlist["items"][number - 1]
    # An item with fewer angles than the one asked for plays its first (main) picture, as a disc player does.
    clip = item["clips"][angle - 1] if angle <= item["angles"] and angle <= len(item["clips"]) else item["clips"][0]
    clpi = disc_bluray._child(clip_dir, clip + ".clpi") if clip_dir else None
    m2ts = disc_bluray._child(stream_dir, clip + ".m2ts") if stream_dir else None
    if clpi is None or m2ts is None:
        raise DiscError("The disc is missing the clip %s that play item %d needs." % (clip, number))
    info = disc_bluray.parse_clpi(disc_bluray._read_small(clpi, "Clip information " + clip + ".clpi"), clip + ".clpi")
    try:
        size = os.path.getsize(m2ts)
    except OSError:
        raise DiscError("The disc's video %s." % disc_common.READ_ERROR_TEXT)
    size -= size % PACKET
    stc = info["stc"]
    clip_start = stc[0]["start"] if stc else 0
    clip_end = stc[-1]["end"] if stc else None
    whole = item["in"] <= clip_start + SLACK_TICKS and (clip_end is None or item["out"] >= clip_end - SLACK_TICKS)
    piece = {"kind": "bluray", "item": number, "clip": clip, "path": m2ts, "whole": whole, "start_byte": 0, "end_byte": size,
             "prefix": b"", "trim": {}, "bytes": size}
    if not whole:
        points = info["entry_points"]
        if not points:
            raise DiscError("Play item %d uses only part of clip %s, and the clip's cut points could not be read, so it "
                            "cannot be saved exactly." % (number, clip))
        start = [p for p in points if p[0] <= item["in"] + ENTRY_STEP]
        start = start[-1] if start else points[0]
        # Copy through the NEXT cut point after the out-time (a cut point within one step of it counts as on it): the sound
        # and the last pictures of an item that ends on a cut point are stored after that cut point's own packet, so
        # stopping at it would lose them. The out-time is then trimmed exactly.
        stop = next((p for p in points if p[0] > item["out"] + ENTRY_STEP and p[1] > start[1]), None)
        first = start is points[0]
        piece["start_byte"] = 0 if first else start[1] * PACKET
        if not first:
            head = disc_bluray._read_stream_bytes(m2ts, 0, 200 * PACKET)
            piece["prefix"] = b"".join(_psi_packets(head))
            if not piece["prefix"]:
                raise DiscError("Play item %d of clip %s starts in the middle of the clip, and the clip's stream table could "
                                "not be read, so it cannot be saved exactly." % (number, clip))
        piece["end_byte"] = min(size, stop[1] * PACKET) if stop else size
        origin = start[0]
        if item["in"] > origin and item["in"] - origin > ENTRY_STEP:
            piece["trim"]["start"] = _seconds_text(item["in"] - origin)
        # Only an out-time at the clip's own end (nothing follows it) needs no end trim; anywhere else the end is trimmed.
        if not (stop is None and (clip_end is None or item["out"] >= clip_end - SLACK_TICKS)):
            piece["trim"]["end"] = _seconds_text(item["out"] - origin)
        piece["bytes"] = len(piece["prefix"]) + piece["end_byte"] - piece["start_byte"]
    return piece


# Copy one planned Blu-ray piece into a new file, byte for byte, checking every 6144-byte unit for a copy-permission mark.
# Input: a piece from bluray_pieces and the new file's path. Output: the number of bytes written. Side effects: creates the file
# (and leaves it for the caller's working folder to remove if this raises). Raises DiscProtected (PROTECTED_TEXT) at the first mark
# and DiscError for a read error.
def copy_bluray_piece(piece, destination):
    """Write the prefix and the byte range; refuse at the first marked unit."""
    written = 0
    with open(destination, "xb") as out:
        for at in range(0, len(piece["prefix"]), PACKET):
            if piece["prefix"][at] & 0xC0:
                raise DiscProtected(PROTECTED_TEXT)
        out.write(piece["prefix"])
        written += len(piece["prefix"])
        position = piece["start_byte"]
        # A piece that starts inside a 6144-byte unit: that unit's own first byte (before the start) is checked too.
        if position % UNIT:
            try:
                head = disc_bluray._read_stream_bytes(piece["path"], position - position % UNIT, 1)
            except OSError:
                raise DiscError("The disc's video %s." % disc_common.READ_ERROR_TEXT)
            if head and head[0] & 0xC0:
                raise DiscProtected(PROTECTED_TEXT)
        while position < piece["end_byte"]:
            # Chunks end on unit boundaries so each unit's first byte is looked at once.
            step = min(piece["end_byte"] - position, UNIT * 64 - position % UNIT)
            try:
                chunk = disc_bluray._read_stream_bytes(piece["path"], position, step)
            except OSError:
                raise DiscError("The disc's video %s." % disc_common.READ_ERROR_TEXT)
            if len(chunk) != step:
                raise DiscError("The disc's video %s." % disc_common.READ_ERROR_TEXT)
            for offset in range(position, position + step):
                if offset % UNIT == 0 and chunk[offset - position] & 0xC0:
                    raise DiscProtected(PROTECTED_TEXT)
            out.write(chunk)
            written += step
            position += step
    return written


# The clock reference (SCR base, 90 kHz) of a pack, or None when the sector is not a pack.
# Input: the sector bytes. Output: int or None. No side effects.
def _scr_base(sector):
    """The base clock of the pack header at the start of a sector."""
    if len(sector) < 10 or sector[0:4] != b"\x00\x00\x01\xba":
        return None
    value = int.from_bytes(sector[4:10], "big")
    return (((value >> 43) & 0x7) << 30) | (((value >> 27) & 0x7FFF) << 15) | ((value >> 11) & 0x7FFF)


# The clock of the last real data pack in a run of sectors (padding packs, which some discs stamp with clock zero, are skipped).
# Input: the disc, the title set and the last run (start, end). Output: int or None. Reads at most eight sectors, through read_runs.
def _last_clock(disc, vts, run):
    """The highest clock among the last eight sectors that are not padding."""
    clocks = []
    for chunk in disc.read_runs(vts, [(max(run[0], run[1] - 7), run[1])]):
        for at in range(0, len(chunk), SECTOR):
            sector = chunk[at:at + SECTOR]
            if sector[14:18] != b"\x00\x00\x01\xbe" and _scr_base(sector) is not None:
                clocks.append(_scr_base(sector))
    return max(clocks) if clocks else None


# Plan the pieces of one DVD title along one angle. See dvd_pieces_from_segments for how scenes are grouped into pieces.
# Input: a disc_dvd.DvdDisc, the title number, the angle. Output: a list of piece dicts {kind "dvd", vts, segments, runs, sectors,
# bytes, trim {}}. Reads two sectors per scene through disc.read_runs only. Raises DiscError / DiscProtected from the reader.
def dvd_pieces(disc, title_number, angle):
    """The plan for the scenes of one title."""
    segments = disc.angle_runs(title_number, angle)
    if not segments:
        raise DiscError("The disc has no scenes for title %d." % title_number)
    return dvd_pieces_from_segments(disc, segments)


# Group scenes (segments) into pieces. Consecutive scenes go in one piece; a new piece starts where the disc says the time stamps
# break, where the clock of the next scene's first pack is not later than the one before (the clock starts again), which a flag
# alone would miss, where the title set changes, or where the segment says "split_before" (a join the disc does not make itself,
# as in a path the person chose).
# Input: a disc_dvd.DvdDisc and a non-empty list of segments in the shape DvdDisc.angle_runs returns (a segment may also carry
# "split_before"). Output: a list of piece dicts {kind "dvd", vts, segments, runs, sectors, bytes, trim {}}. Reads two sectors per
# scene through disc.read_runs only. Raises DiscError / DiscProtected from the reader.
def dvd_pieces_from_segments(disc, segments):
    """Pieces of a list of scenes."""
    pieces, previous_first, previous_last = [], None, None
    for segment in segments:
        vts = segment["vts"]
        first_sector = next(disc.read_runs(vts, [(segment["runs"][0][0], segment["runs"][0][0])]))
        first = _scr_base(first_sector)
        restart = bool(pieces) and (
            vts != pieces[-1]["vts"] or segment["time_stamp_break"] or segment.get("split_before")
            or (first is not None and previous_first is not None and first <= previous_first)
            or (first is not None and previous_last is not None and first < previous_last))
        if not pieces or restart:
            pieces.append({"kind": "dvd", "vts": vts, "segments": [], "runs": [], "sectors": 0, "bytes": 0, "trim": {}})
        piece = pieces[-1]
        piece["segments"].append(segment)
        piece["runs"].extend(segment["runs"])
        count = sum(end - start + 1 for start, end in segment["runs"])
        piece["sectors"] += count
        piece["bytes"] += count * SECTOR
        previous_first = first
        previous_last = _last_clock(disc, vts, segment["runs"][-1])
    return pieces


# Say which stream a DVD sector carries, in the numbering ffprobe uses for its "id" field: 0x1e0-0x1ef pictures, 0x1c0-0x1df MPEG
# sound, and for private stream 1 the sub-stream number (0x20-0x3f picture subtitles, 0x80-0x8f Dolby Digital and DTS, 0xa0-0xa7
# LPCM). Input: the 2048 sector bytes. Output: the id or None (navigation packs, padding, anything else). No side effects.
def sector_stream_id(sector):
    """The stream of the first packet in a pack."""
    if len(sector) < 24 or sector[0:4] != b"\x00\x00\x01\xba":
        return None
    at = 14 + (sector[13] & 7)
    if sector[at:at + 3] != b"\x00\x00\x01":
        return None
    stream = sector[at + 3]
    if 0xC0 <= stream <= 0xEF:
        return 0x100 | stream
    if stream == 0xBD and at + 9 < len(sector):
        sub = sector[at + 9 + sector[at + 8]] if at + 9 + sector[at + 8] < len(sector) else None
        if sub is not None and (0x20 <= sub < 0x40 or 0x80 <= sub < 0x90 or 0xA0 <= sub < 0xA8):
            return sub
    return None


# What kind of track a stream id is.
# Input: the id from sector_stream_id. Output: "video", "audio" or "subtitle". No side effects.
def stream_kind(ident):
    """video, audio or subtitle."""
    if 0x20 <= ident < 0x40:
        return "subtitle"
    return "video" if 0x1E0 <= ident < 0x1F0 else "audio"


# Copy one planned DVD piece into a new file, every sector byte for byte, checking each pack for the scrambled mark. Every
# stream the pack headers show is noted with the byte where it first appears (piece["first_seen"]), so a track whose first packet
# comes late is still known about.
# Input: the disc, a piece from dvd_pieces and the new file's path. Output: sectors written. Side effects: creates the file.
# Raises DiscProtected (PROTECTED_TEXT) at the first marked pack.
def copy_dvd_piece(disc, piece, destination):
    """Write the runs through the reader's own read_runs."""
    written = 0
    seen = {}
    with open(destination, "xb") as out:
        for chunk in disc.read_runs(piece["vts"], piece["runs"]):
            for at in range(0, len(chunk), SECTOR):
                sector = chunk[at:at + SECTOR]
                if disc_dvd.is_scrambled(sector):
                    raise DiscProtected(PROTECTED_TEXT)
                ident = sector_stream_id(sector)
                if ident is not None and ident not in seen:
                    seen[ident] = (written + at // SECTOR) * SECTOR
            out.write(chunk)
            written += len(chunk) // SECTOR
    piece["first_seen"] = seen
    return written


# Work out how the pieces' tracks line up, from the stream ids each piece really holds. A piece with no subtitle (or a track the
# others have) gets an empty cell, so the join is told the layout instead of asking a question the disc job cannot answer.
# Input: for each piece a dict {(kind, id): track number in the piece's own file}. Output: {"differs": True when the pieces do
# not all hold the same tracks, "ids": {"audio": [ids], "subtitle": [ids]} in output order, "rows": layout rows for the join:
# {"type", "template": [piece, track], "cells": [track number or None for each piece]}}. No side effects.
def layout_from_ids(pieces_tracks):
    """Union of the pieces' audio and subtitle tracks by stream id."""
    ids = {"audio": [], "subtitle": []}
    for tracks in pieces_tracks:
        for kind, ident in tracks:
            if kind in ids and ident not in ids[kind]:
                ids[kind].append(ident)
    for kind in ids:
        ids[kind].sort()
    rows, differs = [], False
    for kind in ("audio", "subtitle"):
        for ident in ids[kind]:
            cells = [tracks.get((kind, ident)) for tracks in pieces_tracks]
            differs = differs or any(cell is None for cell in cells)
            first = next(number for number, cell in enumerate(cells) if cell is not None)
            rows.append({"type": kind, "template": [first, cells[first]], "cells": cells})
    # Differing order alone (same ids, other positions) needs a layout too: the join pairs by position otherwise.
    orders = {tuple(sorted(tracks.items(), key=lambda item: item[1])) for tracks in pieces_tracks}
    positions = {tuple(ident for (kind, ident), _ in order if kind != "video") for order in orders}
    return {"differs": differs or len(positions) > 1, "ids": ids, "rows": rows}


# Say which tracks the disc lists for the version that no piece holds a single packet of (a listed but unused track: nothing
# can be saved for it, and nothing is lost). Input: the version dict and the ids the pieces hold. Output: a list of plain lines.
def listed_but_absent(version, ids):
    """Notes for tracks that are on the disc's list but never carry any data."""
    lines = []
    for key, kind, bases, word in (("subtitles", "subtitle", (0x20,), "subtitle"), ("audio", "audio", (0x80, 0x88, 0xA0, 0xC0), "sound")):
        for entry in version.get(key) or []:
            if not entry.get("in_chain", True):
                continue
            numbers = entry.get("main_numbers") or entry.get("numbers")
            if numbers is None:
                numbers = [entry.get("index")]
            wanted = {base + number for number in numbers if number is not None for base in bases}
            if wanted.isdisjoint({i - 0x100 if 0x1C0 <= i < 0x1C8 else i for i in ids[kind]}):
                lines.append("The disc lists a %s track (%s) that has no data in this version, so it is not in the saved file." % (
                    word, entry.get("language") or "language not given"))
    return lines


# Refuse when a track the copied pieces hold did not come out in the saved file: never leave a track out silently.
# Input: the stream ids seen in the pieces ({"audio": [...], "subtitle": [...]}), the saved file's probe streams and whether
# picture subtitles are expected in this container. Output: nothing. Raises DiscError (plain words) naming what is missing.
def check_nothing_dropped(ids, streams, expect_subtitles=True):
    """The saved file must hold as many audio (and subtitle) tracks as the copies did."""
    for kind, word in (("audio", "sound"), ("subtitle", "subtitle")):
        if kind == "subtitle" and not expect_subtitles:
            continue
        have = len([s for s in streams if s.get("codec_type") == kind])
        if have < len(ids[kind]):
            raise DiscError("The saved file has %d %s track(s) but the disc's copied pieces hold %d, so nothing was saved rather than "
                            "leave a track out." % (have, word, len(ids[kind])))


# The chapter start times of one DVD title along one angle: the sum of the earlier scenes' playing times on that path.
# Input: the version dict and the segments the path was made of (from angle_runs). Output: list of seconds, in chapter order.
def dvd_chapter_starts(version, segments):
    """Chapter starts for the chosen angle's own path."""
    starts, elapsed = {}, 0.0
    for segment in segments:
        # An angle block's chapter is placed at the block's first cell; this segment's cell is the block's `angle`-th.
        first_cell = segment["cell_index"] - (segment["angle"] - 1) if segment.get("angle") else segment["cell_index"]
        starts.setdefault((segment["chain"], first_cell), elapsed)
        starts[(segment["chain"], segment["cell_index"])] = elapsed
        elapsed += segment["seconds"]
    result = []
    for chapter in version.get("chapters") or []:
        key = (chapter.get("chain"), chapter.get("cell_index"))
        result.append(round(starts[key], 3) if key in starts else chapter["start_seconds"])
    return result


# Plan the whole copy for one version and angle.
# Input: the kind, the disc root, the version dict, the angle, and the DvdDisc (for a DVD). Output: {pieces, bytes, chapter_starts,
# trims (one {start, end} per piece)}. Reads only what the plan functions read.
def plan_version(kind, root, version, angle, disc=None):
    """Pieces, total bytes, chapters and trims."""
    if kind == "bluray":
        pieces = bluray_pieces(root, version["id"], angle)
        starts = [c["start_seconds"] for c in version.get("chapters") or []]
    else:
        pieces = dvd_pieces(disc, version["title"], angle)
        starts = dvd_chapter_starts(version, [s for p in pieces for s in p["segments"]])
    return {"pieces": pieces, "bytes": sum(p["bytes"] for p in pieces), "chapter_starts": starts,
            "trims": [dict(p["trim"]) for p in pieces]}


# Copy every planned piece into a folder as disc-piece-001.vob (or .m2ts), disc-piece-002 ... : never a name taken from the disc.
# Input: the plan, the kind, the DvdDisc (or None), the folder, and an optional progress function. Output: the list of file paths.
# Side effects: writes into the folder only. Raises DiscProtected / DiscError.
def copy_plan(plan, kind, disc, folder, progress=None):
    """Write all pieces."""
    files = []
    for number, piece in enumerate(plan["pieces"], 1):
        target = os.path.join(folder, "disc-piece-%03d%s" % (number, ".m2ts" if kind == "bluray" else ".vob"))
        if progress:
            progress("Copying part %d of %d from the disc…" % (number, len(plan["pieces"])))
        if kind == "bluray":
            copy_bluray_piece(piece, target)
        else:
            copy_dvd_piece(disc, piece, target)
        files.append(target)
    return files
