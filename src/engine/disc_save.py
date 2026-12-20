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
    list_disc(spec)                  what can be saved (one dict, nothing is written)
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


# Refuse a destination that lies inside the disc, the image or the mounted image. Real paths are compared, so a link or a
# different spelling cannot get past.
# Input: the destination file path (or None to skip) and a list of source paths (the disc root, VIDEO_TS, BDMV, the mount
# point, /Volumes/<name>, the image file). Output: nothing. Raises DiscError (INSIDE_TEXT). No side effects.
def refuse_inside_source(destination, source_roots):
    """The destination's own folder must not be, or be inside, any source path; the destination must not BE the image file."""
    if not destination:
        return
    target = os.path.realpath(os.path.dirname(os.path.abspath(destination)))
    exact = os.path.realpath(os.path.abspath(destination))
    for root in source_roots:
        if not root:
            continue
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
# Input: the spec. Output: {source, kind, discName, defaultFolder (None for a disc that is put in), description, outputs: [{versionId,
# angle, suggestedName}]}. No mount path appears for an image. Raises DiscError (plain words).
def list_disc(spec):
    """The Disc sheet's listing."""
    with open_source(spec) as source:
        kind, description = describe(source["root"])
        name = disc_name(spec, source["root"])
        if spec.get("type") == "iso":
            description = _rewrite_paths(description, [source["mount"], source["root"], os.path.realpath(source["mount"] or "")],
                                         source["display"])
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
    if spec.get("type") == "iso" and "/Volumes/" in json.dumps(result):
        # Belt and braces: nothing from the mount may reach the caller for an image.
        result = _rewrite_paths(result, ["/Volumes/"], "")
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
                base = None
                if key == "subtitle" and 0x20 <= ident < 0x40:
                    base = 0x20
                elif key == "audio":
                    for low, high in ((0x80, 0x88), (0x88, 0x90), (0xA0, 0xA8), (0xC0, 0xC8)):
                        if low <= ident < high:
                            base = low
                if base is not None:
                    entry = next((e for e in table if e.get("index") == ident - base), None)
                    found = entry is not None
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
