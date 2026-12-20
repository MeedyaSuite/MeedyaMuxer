# Shared pieces of the Blu-ray and DVD disc readers: one error class, plain wording, safe file reads, version comparison.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Both readers (disc_bluray.py and disc_dvd.py) use this file so a caller handles ONE error class and gets ONE shape.

Pure Python 3.9 standard library. No decryption, nothing is ever written. See plan docs/plans/disc-angles-and-seamless-branching.md.
"""
# os for listing folders and sizes.
import os

# Plain wording used for read errors and refusals by both readers.
READ_ERROR_TEXT = "could not be read; this often means copy protection"
PROTECTED_TEXT = "This disc is copy-protected. MeedyaMuxer does not remove copy protection, so it cannot read it."
# The biggest disc information file (IFO, playlist, clip information, index) that is read; real ones are far smaller.
MAX_INFO_BYTES = 16 * 1024 * 1024
# The most distinct playlists or titles compared with each other for shared scenes (the longest ones; duplicates are still all found).
MAX_COMPARED = 100


# The one error class both readers raise (and subclass). Its text is plain English and safe to show to a person.
class DiscError(Exception):
    """A damaged, unreadable or unsupported disc file."""


# Raised by operations that hand out data when the disc is protected. `verdict` is the protection dict.
class DiscProtected(DiscError):
    """The disc is copy-protected (or could not be read in a way that often means protection) and is refused."""

    # Keep the verdict beside the message.
    def __init__(self, message, verdict=None):
        """Store the message and the verdict."""
        DiscError.__init__(self, message)
        self.verdict = verdict or {}


# List a folder, turning an operating-system error into the plain disc error.
# Input: folder path. Output: list of names. Raises DiscError (never OSError).
def list_folder(path):
    """os.listdir with a plain error."""
    try:
        return os.listdir(path)
    except OSError:
        raise DiscError("The disc's file list %s." % READ_ERROR_TEXT)


# A size in plain words.
# Input: bytes. Output: text such as "3 MiB", "5 KiB" or "90 bytes". No side effects.
def size_text(count):
    """Human-readable size."""
    if count >= 1024 * 1024:
        return "%d MiB" % (count // (1024 * 1024))
    return "%d KiB" % (count // 1024) if count >= 1024 else "%d bytes" % count


# Read a small disc file whole, refusing files over the size cap.
# Input: path and a short name for messages. Output: bytes. Raises DiscError for a read error or an oversized file.
def read_capped(path, label, limit=None):
    """The file's bytes, at most `limit` of them (MAX_INFO_BYTES when not given)."""
    limit = MAX_INFO_BYTES if limit is None else limit
    try:
        size = os.path.getsize(path)
        if size > limit:
            raise DiscError("%s is %s, far bigger than a disc information file should be (the limit is %s), so it was not read."
                            % (label, size_text(size), size_text(limit)))
        with open(path, "rb") as handle:
            return handle.read(limit + 1)
    except OSError:
        raise DiscError("%s %s." % (label, READ_ERROR_TEXT))


# Fill in `duplicate_of` and `shares` for a list of versions (the same rules for Blu-ray playlists and DVD titles).
# Input: versions (dicts with id, items, duration_seconds; changed in place), `item_keys` {id: list of one key per item, equal
# keys mean the same scene}, `dup_keys` {id: hashable; equal means an identical play list}. Output: a plain-English note when the
# comparison was capped, else None.
# shares entry: {with, same_items (ALL pairs (mine, theirs) of equal items), shared_clips (clip names, in this version's item
# order, of items whose clips also appear in the other version), shared_seconds (length of the items in same_items),
# different_here ([{clip, start_seconds, seconds}] items of this version with no equal item there)}.
def compare_versions(versions, item_keys, dup_keys, cap=MAX_COMPARED):
    """Duplicates and shared scenes."""
    first = {}
    for version in versions:
        key = dup_keys[version["id"]]
        if key in first:
            version["duplicate_of"] = first[key]
        else:
            first[key] = version["id"]
    distinct = [v for v in versions if v["duplicate_of"] is None]
    note = None
    if len(distinct) > cap:
        distinct = sorted(distinct, key=lambda v: (-v["duration_seconds"], v["id"]))[:cap]
        note = "Shared scenes were compared for the %d longest of the disc's playlists or titles only." % cap
    for version in distinct:
        mine = item_keys[version["id"]]
        for other in distinct:
            if other is version:
                continue
            theirs = item_keys[other["id"]]
            where = {}
            for number, key in enumerate(theirs):
                where.setdefault(key, []).append(number)
            same = [(a, b) for a, key in enumerate(mine) for b in where.get(key, [])]
            other_clips = {c for item in other["items"] for c in item["clips"]}
            clips, seen = [], set()
            for item in version["items"]:
                for clip in item["clips"]:
                    if clip in other_clips and clip not in seen:
                        seen.add(clip)
                        clips.append(clip)
            if not clips and not same:
                continue
            matched = {a for a, _b in same}
            version["shares"].append({
                "with": other["id"], "same_items": same, "shared_clips": clips,
                "shared_seconds": round(sum(version["items"][a]["duration_seconds"] for a in sorted(matched)), 3),
                "different_here": [{"clip": item["clips"][0], "start_seconds": item["start_seconds"],
                                    "seconds": item["duration_seconds"]}
                                   for n, item in enumerate(version["items"]) if n not in matched]})
    return note
