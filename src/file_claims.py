# Shared file claims, so separate copies of MeedyaMuxer never work on the same file (D-324, D-326).
# Copyright © 2026 MWBM Partners. All rights reserved.

# How it fits: remux_helper.py claims a job's files before any work starts, and the app (src/FileClaims.swift) claims
# them when a job is queued. Both write the same files in the same form, so each sees the other's claims.
#
# A claim is one small file, claims/<key>.claim, in the app's folder on the startup disk (never on the media drive, so
# exFAT and network drives work too). It is live only while some process holds the lock on it (flock); the system drops
# the lock when that process ends, however it ends, so a crashed copy never leaves a file blocked.
"""Claims on files and output names, shared by every copy of MeedyaMuxer."""
# contextlib: the "with" form of a claim.
from contextlib import contextmanager
# fcntl: flock, the lock that makes a claim live.
import fcntl
# hashlib: the claim file's name.
import hashlib
# json: the claim file's content.
import json
# os: file descriptors, stat and real paths.
import os
# pathlib: the claims folder.
from pathlib import Path
# time: the short wait for a holder that has not written its claim yet.
import time

# The same name comparison the output names use: capitals and Unicode form do not tell two files apart.
import output_names

# The exit status of a worker that refused to start because another copy holds a file (EX_TEMPFAIL: try again later).
# src/FileClaims.swift has the same number.
CLAIMED_STATUS = 75
# How long a held claim may stay unreadable before the job is refused.
READ_WAIT = 1.0


# Raised when another copy holds a file or name this job needs. The text is shown to the person as it is.
class ClaimedElsewhere(RuntimeError):
    pass


# Where the claim files are. Under the home folder, beside the other things the app keeps there.
def folder():
    return Path.home() / 'Library/Application Support/MacRemuxHelper/claims'


# The key of a file or of a name that does not exist yet: the real parent folder's device and inode, and the name with
# capitals and Unicode form ignored. FileClaims.key in Swift must give the same answer (tests/test_instance_copies.py compares the two).
def key(path):
    real = os.path.realpath(os.path.expanduser(str(path)))
    parent, name = os.path.split(real)
    try:
        found = os.stat(parent)
        text = f'{found.st_dev & 0xffffffff}:{found.st_ino}/{output_names.key(name)}'
    except OSError:
        # The folder cannot be looked at: fall back to the whole path, which still matches the same spelling.
        text = f'path:{output_names.key(real)}'
    return hashlib.sha256(text.encode('utf-8', 'surrogateescape')).hexdigest()


# Open and lock one claim file. Returns (descriptor, True) when this process now holds it, or (descriptor, False) when
# another holds it. A holder removes its file before it lets go, so a file locked after being removed is opened again.
def _lock(place):
    while True:
        descriptor = os.open(place, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return descriptor, False
        except BaseException:
            os.close(descriptor)
            raise
        try:
            if os.fstat(descriptor).st_ino == os.lstat(place).st_ino:
                return descriptor, True
        except FileNotFoundError:
            pass
        os.close(descriptor)


# What the holder of a locked claim wrote, or None when it cannot be read or was left by a process that has ended (the
# new holder has locked the file and not yet written it).
def _read(descriptor):
    try:
        found = json.loads(os.pread(descriptor, 65536, 0).decode('utf-8'))
        os.kill(int(found['pid']), 0)
    except (OSError, ValueError, KeyError, TypeError, OverflowError):
        return None
    return found if isinstance(found, dict) and found.get('pid', 0) > 0 else None


# Take one claim. Returns the descriptor to keep, or None when this copy of the app already holds it (the app claimed
# it when the job was queued). Raises ClaimedElsewhere when another holds it, or when its claim cannot be read.
def _take(place, record):
    deadline = time.monotonic() + READ_WAIT
    while True:
        descriptor, mine = _lock(place)
        if mine:
            os.ftruncate(descriptor, 0)
            os.pwrite(descriptor, json.dumps(record).encode('utf-8'), 0)
            return descriptor
        try:
            holder = _read(descriptor)
        finally:
            os.close(descriptor)
        if holder is not None:
            if record['launch'] and holder.get('launch') == record['launch']:
                return None
            raise ClaimedElsewhere(refusal(record['path'], holder))
        if time.monotonic() >= deadline:
            raise ClaimedElsewhere(refusal(record['path'], None))
        time.sleep(0.05)


# The sentence for a refusal. holder is the other claim's content, or None when it cannot be read.
def refusal(path, holder):
    name = os.path.basename(str(path))
    number = holder.get('copy') if holder else None
    who = f'MeedyaMuxer copy {number}' if number else 'another MeedyaMuxer job'
    if holder and holder.get('role') == 'output':
        owner = f"copy {number}'s job" if number else 'another MeedyaMuxer job'
        return f'The name {name} is being used by {owner}. Nothing was changed. Choose another name.'
    what = f' ({holder["what"]})' if holder and holder.get('what') else ''
    return (f'This file ({name}) is being used by {who}{what}. Nothing was changed. '
            'Try again when that job has finished.')


# Hold claims on several files for the length of a "with" block. wanted is a list of (path, role) pairs, where role is
# 'source', 'output' or 'editor'; what says what the job is ("a join"). The same file named twice is claimed once, so a
# job never refuses itself. All are taken or none.
@contextmanager
def claim_all(wanted, what):
    launch = os.environ.get('MEEDYA_INSTANCE', '')
    copy = os.environ.get('MEEDYA_COPY', '')
    unique = {}
    for path, role in wanted:
        if path:
            unique.setdefault(key(path), (str(path), role))
    held = []
    try:
        if unique:
            folder().mkdir(parents=True, exist_ok=True)
        # In key order, so two jobs wanting the same two files cannot each take one and both refuse for ever.
        for found, (path, role) in sorted(unique.items()):
            place = folder() / f'{found}.claim'
            descriptor = _take(place, {'launch': launch, 'copy': int(copy) if copy.isdigit() else 0,
                                       'pid': os.getpid(), 'role': role, 'path': path, 'what': what})
            if descriptor is not None:
                held.append((place, descriptor))
        yield
    finally:
        for place, descriptor in held:
            # Removed while still locked, so nobody can lock the old file and think it holds the claim.
            try:
                os.unlink(place)
            except OSError:
                pass
            os.close(descriptor)


# The same for files that all have one role.
def claim(paths, role, what):
    return claim_all([(path, role) for path in paths], what)


# The claim another process holds on path, as its content, or None when the file is free. A claim of this copy of the app
# counts as free. A held claim that cannot be read is returned as an empty dict.
def held_by_other(path):
    place = folder() / f'{key(path)}.claim'
    try:
        descriptor = os.open(place, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return None
    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_SH | fcntl.LOCK_NB)
            return None
        except BlockingIOError:
            found = _read(descriptor)
        launch = os.environ.get('MEEDYA_INSTANCE', '')
        if found and launch and found.get('launch') == launch:
            return None
        return found or {}
    finally:
        os.close(descriptor)
