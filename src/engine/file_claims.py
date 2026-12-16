# Shared file claims, so separate copies of MeedyaMuxer never work on the same file (D-324, D-326).
# Copyright © 2026 MWBM Partners. All rights reserved.

# How it fits: remux_helper.py claims a job's files before any work starts, and the app (src/apple/FileClaims.swift) claims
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
# src/apple/FileClaims.swift has the same number.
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
    problem = None
    try:
        # In key order, so two jobs wanting the same two files cannot each take one and both refuse for ever.
        for found, (path, role) in sorted(unique.items()):
            record = {'launch': launch, 'copy': int(copy) if copy.isdigit() else 0, 'pid': os.getpid(), 'role': role,
                      'path': path, 'what': what}
            try:
                folder().mkdir(parents=True, exist_ok=True)
                _claim_one(found, record, held)
            except OSError as error:
                # A claims folder that cannot be used, or a disk that cannot lock, must not fail the job.
                problem = error
        if problem is not None:
            print('Run Log: files could not be claimed, so another copy of MeedyaMuxer is not stopped from using them '
                  f'({problem}).', flush=True)
        yield
    finally:
        # The worker claim (first for each file) is let go last.
        for place, descriptor in reversed(held):
            _drop(place, descriptor)


# The same for files that all have one role.
def claim(paths, role, what):
    return claim_all([(path, role) for path in paths], what)


# Who else holds one claim file: its content, {} when a held claim cannot be read, or None when it is free or this
# copy's own.
def _holder(place, launch):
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
        except OSError:
            return None
        if found and launch and found.get('launch') == launch:
            return None
        return found or {}
    finally:
        os.close(descriptor)


# Another copy's running worker on this key, or None. Every worker holds <key>.<process>.worker.claim for as long as it
# runs, so a file stays taken when the app that started the worker has died. An empty one belongs to a worker still
# claiming, which looks at the main claim again before it starts. Files left by ended workers are removed.
def _worker(found, launch, own=None):
    for place in folder().glob(f'{found}.*.worker.claim'):
        if place == own:
            continue
        try:
            descriptor = os.open(place, os.O_RDONLY | os.O_NOFOLLOW)
        except OSError:
            continue
        try:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                os.unlink(place)
                continue
            except OSError:
                pass
            if os.fstat(descriptor).st_size == 0:
                continue
        finally:
            os.close(descriptor)
        holder = _holder(place, launch)
        if holder is not None:
            return holder
    return None


# Make and lock this process's own worker claim, still empty.
def _own(found):
    place = folder() / f'{found}.{os.getpid()}.worker.claim'
    while True:
        descriptor, mine = _lock(place)
        if mine:
            os.ftruncate(descriptor, 0)
            return place, descriptor
        # Somebody is only looking at it.
        os.close(descriptor)
        time.sleep(0.01)


def _drop(place, descriptor):
    # Removed while still locked, so nobody can lock the old file and think it holds the claim.
    try:
        os.unlink(place)
    except OSError:
        pass
    os.close(descriptor)


# Claim one file for this worker: its own worker claim, then the main claim (unless this copy's app holds it). What is
# held is added to held.
def _claim_one(found, record, held):
    place = folder() / f'{found}.claim'
    own = _own(found)
    held.append(own)
    main = _take(place, record)
    if main is not None:
        held.append((place, main))
    os.pwrite(own[1], json.dumps(record).encode('utf-8'), 0)
    other = _worker(found, record['launch'], own[0])
    if other is None and main is None:
        # The app may have ended since its claim was read, and another copy taken it.
        other = _holder(place, record['launch'])
    if other is not None:
        raise ClaimedElsewhere(refusal(record['path'], other or None))


# The claim another process holds on path, as its content, or None when the file is free. A claim of this copy of the app
# counts as free. A held claim that cannot be read is returned as an empty dict.
def held_by_other(path):
    found = key(path)
    launch = os.environ.get('MEEDYA_INSTANCE', '')
    holder = _holder(folder() / f'{found}.claim', launch)
    return holder if holder is not None else _worker(found, launch)
