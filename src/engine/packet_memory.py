# What a join has already read of a file's packets, so that the same unchanged file is not read again (#519).
# Copyright © 2026 MWBM Partners. All rights reserved.

# File purpose: a join checks its result against the same source parts several times (the route check, the check after a
# header edit, the check after a second append). Each check used to hash every part again. This module keeps what one
# full, hashed read of a file found, in a small file in the join's own staging folder, and hands it back while that file
# is unchanged on disk.
# How it fits: src/engine/remux_helper.py starts it for one join (begin) and ends it (end); scan_join_packets asks it first.
# Only the SOURCE side of a comparison is ever taken from here. The joined file that is being checked is always read from
# the disk again: nothing here may stand in for it.
# "Unchanged" means the same device, file number, size, modification time and change time (the revision). macOS moves the
# change time on any write to a file, so an altered file is read again.
"""Remember the packets of files a join has already hashed. Without a join in progress every function does nothing."""
# json writes one packet's fields on one line. https://docs.python.org/3/library/json.html
import json
# os gives the file's identity and times. https://docs.python.org/3/library/os.html
import os
# Path is the object-style file path. https://docs.python.org/3/library/pathlib.html
from pathlib import Path

# The memory of the join in progress, or None.
current = None


def revision(path):
    """What tells one state of a file from another, following links; None when it cannot be read."""
    try:
        info = os.stat(path)
    except OSError:
        return None
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


class Memory:
    """The records of one join. folder is a place inside the join's staging folder; it goes when the staging goes."""

    def __init__(self, folder):
        self.folder = Path(folder)
        # Revision of a file -> the record of its packets.
        self.scans = {}
        # Revision of a file -> {stream number: digest of its packet hashes}, as the tag writer's check wants them.
        self.digests = {}
        self.count = 0


def begin(folder):
    """Start remembering, in `folder`. Returns what was there before, to give back to end()."""
    global current
    before, current = current, Memory(folder)
    return before


def end(before=None):
    """Forget everything of this join and put `before` back."""
    global current
    current = before


def replay(path):
    """The packets of `path` as (stream number, fields) pairs, when it was read in full and is unchanged; else None."""
    if current is None:
        return None
    record = current.scans.get(revision(path))
    if record is None or not record.is_file():
        return None
    return _lines(record)


def _lines(record):
    with record.open(encoding='utf-8') as file:
        for line in file:
            index, fields = json.loads(line)
            yield index, fields


class Recording:
    """Takes down one full read of a file. keep() is called only after the whole read has succeeded."""

    def __init__(self, path):
        self.path, self.file, self.record = path, None, None
        self.before = revision(path) if current is not None else None
        if self.before is None:
            return
        current.count += 1
        self.record = current.folder / f'.packets-{current.count}'
        try:
            self.file = self.record.open('w', encoding='utf-8')
        except OSError:
            # No record is only a second read later.
            self.record = None

    def add(self, index, fields):
        if self.file:
            try:
                self.file.write(json.dumps([index, fields], separators=(',', ':')) + '\n')
            except OSError:
                self.drop()

    def keep(self):
        """Keep the record, when the file did not change while it was being read."""
        if not self.file:
            return
        try:
            self.file.close()
        except OSError:
            self.drop()
            return
        self.file = None
        if current is not None and revision(self.path) == self.before:
            current.scans[self.before] = self.record
        else:
            self.drop()

    def drop(self):
        """Throw the record away. Safe to call twice and after keep()."""
        if self.file:
            try:
                self.file.close()
            except OSError:
                pass
            self.file = None
            self.record.unlink(missing_ok=True)


def remember_digests(path, before, digests):
    """Keep the per-stream digests of a file read in full, unless it changed since the read began (`before`)."""
    if current is not None and before is not None and revision(path) == before:
        current.digests[before] = dict(digests)


def digests(path):
    """The per-stream digests of `path` from an earlier full read of this same state of it, or None."""
    if current is None:
        return None
    found = current.digests.get(revision(path))
    return dict(found) if found is not None else None
