# How much room a job may count on, including the space macOS can clear (D-633).
# Copyright © 2026 MWBM Partners. All rights reserved.

# Where this fits: every check that asks "is there room beside the file being saved?" comes here, so joins, chapter
# saves, web optimising and the rest all answer the same way. Apple's note on the figure:
# https://developer.apple.com/documentation/foundation/checking-volume-storage-capacity
"""Finder counts space that macOS can clear (old local backup snapshots, caches, local copies of iCloud files).
macOS clears it only when a drive is nearly full, and not at once, so some is kept back and a job that relies on it
is watched (job_control.arm_space_guard)."""
# namedtuple gives the four figures names (https://docs.python.org/3/library/collections.html).
from collections import namedtuple
# ctypes calls CoreFoundation without any added package (https://docs.python.org/3/library/ctypes.html).
import ctypes
# errno names the "no space" and "over quota" errors (https://docs.python.org/3/library/errno.html).
import errno
# os.environ carries the setting from the app; os.fsencode turns a path into bytes.
import os
# shutil.disk_usage gives the space that is free now (https://docs.python.org/3/library/shutil.html).
import shutil

# The pause guard lives with the code that signals the tools.
import job_control
# The opt-in step that makes macOS clear first (D-634).
import make_room
# gigabytes writes a size in the words used everywhere else.
from join_space import gigabytes, KEEP_BACK

# The app sets this to "0" when the person chose to use only space that is free now.
ENV = 'MEEDYA_CLEARABLE_SPACE'
# Under this much really free, a tool that failed is taken to have run out of room.
FULL_BELOW = 16 * 1000 * 1000
# kCFNumberSInt64Type, the number kind asked of CFNumberGetValue.
_INT64 = 4

# free: empty now. expected: what macOS says it can clear on top. usable: what a job may count on. total: drive size.
Room = namedtuple('Room', 'free expected usable total')


# The bytes macOS says it could give a file the person asked for, or 0 when it gives no figure (network drives, most
# other drives, any error). Never raises.
def important(folder):
    try:
        core = ctypes.CDLL('/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation')
        core.CFURLCreateFromFileSystemRepresentation.restype = ctypes.c_void_p
        core.CFURLCreateFromFileSystemRepresentation.argtypes = (ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long,
                                                                 ctypes.c_ubyte)
        core.CFURLCopyResourcePropertyForKey.restype = ctypes.c_ubyte
        core.CFURLCopyResourcePropertyForKey.argtypes = (ctypes.c_void_p, ctypes.c_void_p,
                                                         ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p)
        core.CFNumberGetValue.restype = ctypes.c_ubyte
        core.CFNumberGetValue.argtypes = (ctypes.c_void_p, ctypes.c_long, ctypes.c_void_p)
        core.CFRelease.restype = None
        core.CFRelease.argtypes = (ctypes.c_void_p,)
        path = os.fsencode(os.fspath(folder))
        url = core.CFURLCreateFromFileSystemRepresentation(None, path, len(path), 1)
        if not url:
            return 0
        try:
            key = ctypes.c_void_p.in_dll(core, 'kCFURLVolumeAvailableCapacityForImportantUsageKey')
            value = ctypes.c_void_p()
            if not core.CFURLCopyResourcePropertyForKey(url, key, ctypes.byref(value), None) or not value.value:
                return 0
            try:
                number = ctypes.c_int64()
                return number.value if core.CFNumberGetValue(value, _INT64, ctypes.byref(number)) else 0
            finally:
                core.CFRelease(value)
        finally:
            core.CFRelease(url)
    except (OSError, ValueError, TypeError, AttributeError):
        return 0


# The figures for the drive holding folder. Raises OSError when the drive cannot be measured, as disk_usage does.
def room(folder):
    usage = shutil.disk_usage(folder)
    forecast = 0 if os.environ.get(ENV) == '0' else important(folder)
    expected = max(0, forecast - usage.free)
    return Room(usage.free, expected, max(usage.free, forecast - KEEP_BACK), getattr(usage, 'total', 0))


# Whether a step needing this many bytes may start, with the figures. One that relies on clearing is watched while
# it runs. given is a free figure handed in by a test, used as it is.
def check(folder, needed, given=None, clear=True):
    found = Room(given, 0, given, given) if given is not None else room(folder)
    fits = found.usable >= needed
    # Switched on by the person (D-634): ask for the space before the job starts. Not for optional extras.
    if clear and fits and given is None and found.free < needed and found.expected and make_room.wanted():
        make_room.once(folder, needed, found.free + found.expected, lambda: shutil.disk_usage(folder).free,
                       job_control._say)
        # Read again. The forecast can drop while the freed space is still arriving, so a job that fitted still does.
        found = room(folder)
    if fits and found.free < needed:
        job_control.arm_space_guard(folder, lambda: shutil.disk_usage(folder).free,
                                    lambda: room(folder).expected)
    return fits, found


# The start of a large copy that makes no space check of its own: ask for room (when switched on) and watch the drive.
# needed is only an estimate (about the source's size), so this never refuses the job and never raises.
def prepare(folder, needed, least=None):
    try:
        found = room(folder)
        if found.free >= needed or not found.expected:
            return
        # Only when the forecast could cover the copy: otherwise macOS would be pushed to clear for nothing.
        # macOS is asked only when clearing can help: when least (what the copy cannot do without) fits. The figure may be
        # larger than that (a second pass); then it is cleared as far as macOS says it can (D-639).
        wanted = min(needed, found.usable)
        if make_room.wanted() and found.usable >= (needed if least is None else least) and wanted > found.free:
            make_room.once(folder, wanted, found.free + found.expected, lambda: shutil.disk_usage(folder).free,
                           job_control._say)
        if shutil.disk_usage(folder).free < needed:
            job_control.arm_space_guard(folder, lambda: shutil.disk_usage(folder).free,
                                        lambda: room(folder).expected)
    # A drive that cannot be measured: the copy runs as it did.
    except OSError:
        pass


# A tool's failure sentence with the last error lines it printed, so that a full drive can be recognised in them.
def with_errors(message, lines):
    return ' '.join([message, *(line.replace('#GUI#error', '').strip() for line in lines[-3:])])


# The figures in words for a refusal.
def said(found):
    text = f'{gigabytes(found.free, up=False)} is free'
    # Clearable space adds nothing until there is more of it than is kept back.
    if found.expected > KEEP_BACK:
        text += (f' now and macOS expects to clear about {gigabytes(found.expected, up=False)} more, but '
                 f'{gigabytes(KEEP_BACK)} is kept free for the Mac itself')
    return text


# Whether a failure was the drive filling up: the system's own error anywhere in the chain, its words in a tool's
# message, or almost nothing left on the drive.
def ran_out(error, folder):
    seen = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        if isinstance(error, OSError) and error.errno in (errno.ENOSPC, errno.EDQUOT):
            return True
        if 'No space left on device' in f'{error} {getattr(error, "stderr", "") or ""}':
            return True
        error = error.__cause__ or error.__context__
    try:
        usage = shutil.disk_usage(folder)
    except OSError:
        return False
    # A drive that reports no size does not know its room.
    return usage.total > 0 and usage.free < FULL_BELOW
