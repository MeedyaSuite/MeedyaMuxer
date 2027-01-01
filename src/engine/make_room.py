# Make macOS clear space before a job starts, when the person switched that on (D-634).
# Copyright © 2026 MWBM Partners. All rights reserved.

# Where this fits: free_space.check calls this before a job that needs more than is free now. Apple offers no call that
# releases purgeable space, so a temporary reservation makes the drive look nearly full and macOS starts its own
# clearing ("man 8 deleted": it listens for low-space events). Measured on one Mac: held at 11 GB free, macOS acted
# within 5 seconds, cleared 80 GB of local iCloud copies at once and then a backup snapshot over 2 minutes; the
# reservation itself did not come back for some minutes after it was closed.
"""No data is written. The reservation is files with no name, so closing them (or the worker ending) gives it back."""
# fcntl reserves the blocks and takes the per-drive lock (https://docs.python.org/3/library/fcntl.html).
import fcntl
# os.environ carries the setting; os.stat names the drive.
import os
# struct packs the request F_PREALLOCATE reads (https://docs.python.org/3/library/struct.html).
import struct
# tempfile makes a file that already has no name (https://docs.python.org/3/library/tempfile.html).
import tempfile
# time paces the waits.
import time

# job_control knows whether a stop is waiting.
import job_control
# gigabytes writes a size in the words used everywhere else.
from join_space import gigabytes

# The app sets this to "1" when the person switched it on.
ENV = 'MEEDYA_CLEAR_FIRST'
GB = 1000 ** 3
# Free space the drive is held at (the tested figure), the level under which pieces are let go at once, and one piece.
HOLD_AT = 11 * GB
FLOOR = 8 * GB
PIECE = GB
# Asked for on top of what the job needs.
MARGIN = 10 * GB
# Seconds: between looks; with nothing cleared at all; with no more cleared after some was; the longest hold.
POLL = 0.25
NOTHING_LIMIT = 180
STEADY = 30
HOLD_LIMIT = 600
# Seconds waiting for the reservation to come back: with no rise, and the longest.
RETURN_QUIET = 240
RETURN_LIMIT = 420
# <sys/fcntl.h>: F_PREALLOCATE, F_ALLOCATEALL and F_PEOFPOSMODE.
F_PREALLOCATE = 42
ALLOCATE_ALL = 4
FROM_END = 3

# Drives already tried by this worker: once for each job.
_tried = set()


def forget():
    _tried.clear()


def wanted():
    return os.environ.get(ENV) == '1'


# One nameless file holding `size` bytes of disk. The caller closes it. Raises OSError when it cannot be had.
def reserve(folder, size):
    piece = tempfile.TemporaryFile(dir=folder)
    try:
        # fstore_t: flags, position mode, offset, length, bytes allocated.
        fcntl.fcntl(piece.fileno(), F_PREALLOCATE, struct.pack('=Iiqqq', ALLOCATE_ALL, FROM_END, 0, size, 0))
    except BaseException:
        piece.close()
        raise
    return piece


# Only one worker at a time holds a drive; the other carries on without this step. Returns the open lock, or None.
def _lock(folder):
    try:
        handle = open(os.path.join(tempfile.gettempdir(), f'meedya-clearing-{os.stat(folder).st_dev}.lock'), 'a')
    except OSError:
        return None
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    return handle


# Try once on this drive.
def once(folder, needed, forecast, read_free, say):
    try:
        drive = os.stat(folder).st_dev
    except OSError:
        return
    if drive in _tried:
        return
    _tried.add(drive)
    lock = _lock(folder)
    if lock is None:
        return
    try:
        make_room(folder, needed, forecast, read_free, say)
    finally:
        lock.close()


# Hold the drive nearly full until macOS has cleared enough, give everything back, then wait for it to show. Returns
# the bytes macOS cleared. A drive that cannot be measured or reserved on ends the step quietly; a stop goes through.
def make_room(folder, needed, forecast, read_free, say, reserve=None, clock=time.monotonic, sleep=time.sleep):
    reserve = reserve or globals()['reserve']
    target = min(needed + MARGIN, max(forecast, needed))
    pieces, cleared = [], 0
    try:
        start_free = read_free()
        # Already at or under the level the drive would be held at: there is nothing to reserve, so no wait either.
        if start_free - HOLD_AT < PIECE // 10:
            return 0
        say(f'This job needs about {gigabytes(needed)} and {gigabytes(start_free, up=False)} is free. Asking macOS to '
            'clear space first; this can take some minutes…')
        held = 0
        try:
            # Bounded, so a drive whose figure does not fall cannot be reserved on for ever.
            for _ in range(int(start_free / PIECE) + 50):
                size = int(min(PIECE, read_free() - HOLD_AT))
                if size < PIECE // 10:
                    break
                pieces.append((reserve(folder, size), size))
                held += size
            started = changed = last_said = clock()
            # Free plus held rises only as macOS clears (or others delete); our own releases do not move it.
            base = best = read_free() + held
            while True:
                sleep(POLL)
                now, moment = read_free(), clock()
                # Something else is filling the drive: let a piece go each look.
                if now < FLOOR and pieces:
                    piece, size = pieces.pop()
                    piece.close()
                    held -= size
                total = now + held
                cleared = max(cleared, total - base)
                if total > best + GB // 2:
                    best, changed = total, moment
                if (total >= target or moment - started >= HOLD_LIMIT or job_control.stop_waiting()
                        or (best > base + GB and moment - changed >= STEADY)
                        or (best <= base + GB and moment - started >= NOTHING_LIMIT)):
                    break
                if moment - last_said >= 20:
                    last_said = moment
                    say(f'Waiting for macOS to clear space: {gigabytes(cleared, up=False)} cleared so far…')
        finally:
            while pieces:
                pieces.pop()[0].close()
        # The space given up does not always show at once (measured), so wait while it is still arriving.
        expected = min(needed, start_free + cleared - GB)
        started = changed = clock()
        best = read_free()
        told = False
        while read_free() < expected and clock() - started < RETURN_LIMIT and not job_control.stop_waiting():
            if not told:
                told = True
                say('macOS is still giving the space back. Waiting…')
            sleep(1)
            if read_free() > best + GB // 2:
                best, changed = read_free(), clock()
            elif clock() - changed >= RETURN_QUIET:
                break
        free = read_free()
        if cleared >= GB:
            say(f'macOS cleared {gigabytes(cleared, up=False)}. {gigabytes(free, up=False)} is free now.')
        else:
            say('macOS did not clear any space. Carrying on; it may clear some while the job runs, and the job stops '
                'cleanly if the drive fills.')
    except OSError as error:
        say(f'Space could not be asked for in advance ({error.strerror or error}). Carrying on.')
    return cleared
