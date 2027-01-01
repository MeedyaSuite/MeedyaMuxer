# Fix streaming layout: repair an existing MP4, M4V, M4A or MOV file in place, losslessly (D-596).
# Copyright © 2026 MWBM Partners. All rights reserved.

# How it fits: remux_helper.py's --layout-scan and --fix-layout commands call refusal(path) and repair(path, say) for each file
# the app sends. The real rewrite and its checks are mp4_edits.make_fast_start (index first, samples of every track in playing
# order, every sample size and SHA-256 compared); this file decides whether a file may be touched at all, judges it with
# mp4_edits.layout_state, builds the copy in a working folder from job_control.staging, checks it again, and swaps it in with
# one rename. A player that streams a file reads it from front to back; a file whose index is at the end, or whose subtitle
# data lies far from the picture, stalls. https://developer.apple.com/documentation/quicktime-file-format/movie_atoms
"""Repair one file's streaming layout. The original is replaced only by a copy that passed every check; any doubt leaves it as it is.

Files that are refused (a link, a hidden name, a file with two names, a locked file, a cloud placeholder or a file in a synced
cloud folder, a file on a disk of a kind this action does not know, a folder that cannot be written to, a file that cannot be
read, a file another MeedyaMuxer job holds) are never opened for writing; a cloud placeholder is never opened at all, because
opening it can start a download (cloud support is a later release). A file on a network drive (SMB, NFS, AFP, WebDAV) is repaired
with extra care (D-606): the original is set aside until the new file has been checked again in its final place.
"""
# Free space, including what macOS can clear (D-633).
import free_space
# ctypes: the one macOS call that sets a file's creation date.
import ctypes
# errno: names for the system's error numbers, to word them plainly.
import errno
# hashlib: SHA-256 of the first and last stretch of a file, to check it again after the swap on a network drive.
import hashlib
# collections: the Result record.
import collections
# os: file facts, rename (https://docs.python.org/3/library/os.html).
import os
# secrets: a random name for the staged copy.
import secrets
# shutil: free space.
import shutil
# stat: file type and flag constants.
import stat
# sys: tells macOS from other systems.
import sys
# pathlib: file paths as objects.
from pathlib import Path

# DAMAGE: the exception classes meaning "the input file is damaged".
from damaged_input import DAMAGE
# file_claims: one job at a time per file across copies of the app (D-326).
import file_claims
# job_control: the working folder, and the hold on a stop while the swap happens.
import job_control
# library_metadata: copy_file_attributes keeps the dates, permissions and tags.
import library_metadata as library
# mp4_edits: the judging and the rewrite.
import mp4_edits
# output_names: the name of the file system holding a folder.
import output_names
# video_preservation: the cloud checks of D-298.
import video_preservation
# web_optimised: free-space maths, flush and messages shared with the web-optimised step.
import web_optimised

# The file types this action repairs.
TYPES = {'.mp4', '.m4v', '.m4a', '.mov'}
# Folder name endings that make a folder a package (a library or an app) whose insides are never touched.
PACKAGES = {'.app', '.photoslibrary', '.fcpbundle', '.imovielibrary', '.tvlibrary', '.musiclibrary', '.bundle', '.framework',
            '.rtfd', '.xcodeproj', '.xcworkspace', '.sparsebundle', '.plugin'}
# Working-file name starts the app uses: never repaired, they belong to a running or interrupted job.
WORKING_NAMES = ('.meedya-', '.mm-')


# File systems that are network drives (as macOS names them in statfs). A file there is repaired, with extra care (D-606).
NETWORK_FILE_SYSTEMS = {'smbfs', 'nfs', 'afpfs', 'webdav', 'webdavfs'}
# How much of the start and of the end of a file is read to compare the final file with the checked copy on a network drive.
EDGE_BYTES = 1024 * 1024
# How far apart (nanoseconds) the modified times of the checked copy and the final file may be on a network drive: some
# servers keep times to the second or two.
TIME_SLACK_NS = 2_000_000_000

# The file the last repair() swapped in (a Stop waits for the swap, so the caller can tell a file was fixed just before it stopped).
SWAPPED = {'path': None}


# What happened to one file. state: 'fixed', 'fine', 'skipped' or 'failed'. reason: plain words without a final full stop.
# code: a short name for the kind of skip or failure ('link', 'hidden', 'type', 'hard link', 'locked', 'not writable',
# 'cloud only', 'cloud folder', 'in use', 'cannot tell', 'not supported', 'missing', 'no room', ...), '' when none.
Result = collections.namedtuple('Result', 'state reason code', defaults=('',))


# The macOS status flags of the file itself (a link is not followed). Input: path. Output: the flags number, 0 when there are none.
# Reading flags never opens the file, so it cannot start a cloud download.
def _flags(path):
    """st_flags of the file at path (0 where the system has none)."""
    # lstat looks at the name itself.
    return getattr(os.lstat(path), 'st_flags', 0)


# Say why a file must not be touched, or None when it may be repaired. Input: the path. Output: (code, reason) or None.
# Only looks at the name and the file's status; it never opens the file, so a cloud placeholder stays where it is.
def refusal(path):
    """(code, reason) for a file this action must leave alone, or None."""
    # The path as an object, without following a link.
    path = Path(path)
    # The name.
    name = path.name
    # The file's own status.
    try:
        # Not followed: a link is looked at, not its target.
        info = os.lstat(path)
    # Not there.
    except OSError:
        # Nothing to repair.
        return 'missing', 'the file could not be found'
    # A link is never followed or replaced.
    if stat.S_ISLNK(info.st_mode):
        # Say so.
        return 'link', 'is a link, not changed'
    # A folder is not a file.
    if stat.S_ISDIR(info.st_mode):
        # Say so.
        return 'type', 'is a folder'
    # The stub name a cloud service leaves for a file that is not on this Mac (".Film.mp4.icloud").
    if name.startswith('.') and name.lower().endswith('.icloud'):
        # Say so.
        return 'cloud only', 'only in the cloud, not on this Mac; skipped'
    # The data is held in the cloud only.
    if _flags(path) & video_preservation.DATALESS_FLAG:
        # Say so.
        return 'cloud only', 'only in the cloud, not on this Mac; skipped'
    # Hidden names and the app's own working files.
    if name.startswith('.') or name.startswith(WORKING_NAMES):
        # Say so.
        return 'hidden', 'is a hidden file, not changed'
    # Only the listed types.
    if path.suffix.lower() not in TYPES:
        # Say so.
        return 'type', 'is not an MP4, M4V, M4A or MOV file'
    # Inside a package or an app's working folder.
    for part in path.parent.parts:
        # A package, or a folder of the app's own.
        if part.startswith(WORKING_NAMES) or Path(part).suffix.lower() in PACKAGES:
            # Say so.
            return 'hidden', 'is inside a package or a working folder, not changed'
    # Only ordinary files.
    if not stat.S_ISREG(info.st_mode):
        # Say so.
        return 'type', 'is not an ordinary file'
    # Two names for one file: repairing makes a new file, so the other name would keep the old one (owner choice, 30 Dec 2026).
    if info.st_nlink > 1:
        # Say so.
        return 'hard link', 'has two names (hard link), not changed'
    # A Finder-locked file.
    if getattr(info, 'st_flags', 0) & (stat.UF_IMMUTABLE | stat.UF_APPEND | getattr(stat, 'SF_IMMUTABLE', 0)):
        # Say so.
        return 'locked', 'is locked, not changed'
    # Cloud drives and other disks that are not local (D-298); no cloud support yet, so they are skipped, not read.
    reason = video_preservation.remote_reason(path)
    # Not local.
    if reason:
        # A cloud drive folder.
        if 'cloud drive' in reason:
            # Say so.
            return 'cloud folder', 'in a synced cloud folder; skipped for now'
        # Data only in the cloud.
        if 'stored in the cloud' in reason:
            # Say so.
            return 'cloud only', 'only in the cloud, not on this Mac; skipped'
        # The kind of disk (D-606): a network drive is repaired, with extra care; any other kind is not known to be safe.
        kind = filesystem_kind(path)
        # Not a network drive either.
        if kind not in NETWORK_FILE_SYSTEMS:
            # Say so, with the true reason.
            return 'other disk', f"on a disk of a kind this action doesn't know ({kind or 'unknown'}); skipped"
    # The file itself must be readable (a file with no permissions cannot be copied).
    if not os.access(path, os.R_OK):
        # Say so.
        return 'unreadable', 'cannot be read, not changed'
    # Its folder must allow what the swap needs.
    if not os.access(path.parent, os.W_OK | os.X_OK):
        # Say so.
        return 'not writable', 'its folder is not writable, not changed'
    # May be repaired.
    return None


# The macOS name of the file system holding a file ('apfs', 'smbfs'), '' when it cannot be read. Input: the path.
def filesystem_kind(path):
    """The file system name for the folder holding path (looked up on the resolved folder, as video_preservation does)."""
    # The folder, with links resolved, as the cloud check does.
    return output_names.filesystem_type(Path(path).expanduser().resolve().parent)


# True when the file is on a network drive (SMB, NFS, AFP, WebDAV). Input: the path.
def is_network(path):
    """Whether the file is on a network drive, where the repair takes extra care (D-606)."""
    # The name of the file system.
    return filesystem_kind(path) in NETWORK_FILE_SYSTEMS


# Turn a fault into plain words for the Run Log and the result; a system error never shows its raw text or a path (D-606).
# Input: the exception. Output: a short sentence without a final full stop.
def _words(error):
    """Plain English for an exception: the system's own text and file names are never passed on."""
    # Only system errors need rewording; the others carry readable text already.
    if not isinstance(error, OSError):
        # The shared wording.
        return web_optimised.plain(error)
    # The system's error number.
    number = getattr(error, 'errno', None)
    # No permission.
    if number in (errno.EACCES, errno.EPERM):
        # Say so.
        return 'the file or its folder does not allow this change'
    # The disk is full.
    if number in (errno.ENOSPC, getattr(errno, 'EDQUOT', -1)):
        # Say so.
        return 'the disk is full or over its allowance'
    # A read-only disk.
    if number == errno.EROFS:
        # Say so.
        return 'the disk is read-only'
    # Something went missing.
    if number == errno.ENOENT:
        # Say so.
        return 'the file or its folder could not be found'
    # Used by another program.
    if number in (errno.EBUSY, errno.ETXTBSY):
        # Say so.
        return 'the file is in use by another program'
    # A lost network connection.
    if number in tuple(getattr(errno, name) for name in ('ETIMEDOUT', 'ECONNRESET', 'ENOTCONN', 'EHOSTDOWN', 'ENETDOWN',
                                                          'ENETUNREACH', 'ESTALE', 'EHOSTUNREACH') if hasattr(errno, name)):
        # Say so.
        return 'the connection to the drive was lost'
    # A read or write fault.
    if number == errno.EIO:
        # Say so.
        return 'the drive reported a read or write error'
    # Anything else: only the system's short description, never a file name.
    return f'the drive reported an error ({os.strerror(number)})' if number else 'the drive reported an error'


# The creation (birth) date of a file, to the nanosecond. Input: path. Output: (seconds, nanoseconds) or None. macOS only.
def _creation_date(path):
    """The file's creation date via getattrlist (ATTR_CMN_CRTIME), or None where it cannot be read."""
    # Only macOS has the call.
    if sys.platform != 'darwin':
        # Unknown.
        return None
    # Any failure of the call gives None.
    try:
        # The C library already loaded in this process.
        library = ctypes.CDLL(None, use_errno=True)

        # The request: five attribute groups, the common group asking for the creation time.
        class AttrList(ctypes.Structure):
            _fields_ = [('bitmapcount', ctypes.c_ushort), ('reserved', ctypes.c_ushort), ('commonattr', ctypes.c_uint32),
                        ('volattr', ctypes.c_uint32), ('dirattr', ctypes.c_uint32), ('fileattr', ctypes.c_uint32),
                        ('forkattr', ctypes.c_uint32)]

        # A time as the 64-bit system states it.
        class Timespec(ctypes.Structure):
            _fields_ = [('seconds', ctypes.c_int64), ('nanoseconds', ctypes.c_int64)]

        # The answer: a length, then the time, packed to 4 bytes as the system returns it.
        class Answer(ctypes.Structure):
            _pack_ = 4
            _fields_ = [('length', ctypes.c_uint32), ('time', Timespec)]
        # Ask for the creation time (ATTR_BIT_MAP_COUNT is 5, ATTR_CMN_CRTIME is 0x200).
        request = AttrList(5, 0, 0x200, 0, 0, 0, 0)
        # Room for the answer.
        answer = Answer()
        # getattrlist(path, &request, &answer, size, FSOPT_NOFOLLOW): 0 means success.
        if library.getattrlist(os.fsencode(str(path)), ctypes.byref(request), ctypes.byref(answer), ctypes.sizeof(answer), 1):
            # Not available on this file system.
            return None
        # The time.
        return answer.time.seconds, answer.time.nanoseconds
    # No such function, or a bad name.
    except (OSError, AttributeError, ValueError):
        # Unknown.
        return None


# Give target the creation date of source (macOS setattrlist, ATTR_CMN_CRTIME). Used only by this repair, because
# library_metadata.copy_file_attributes (shared with other features) does not carry the creation date across. Input: source, target.
# Output: True when the date was set and reads back the same, False when it could not be done (nothing else is affected).
def copy_creation_date(source, target):
    """Set target's creation date to source's. Must run after the modified time is set: a modified time earlier than the
    creation date would pull the creation date back."""
    # The date to give.
    wanted = _creation_date(source)
    # Unknown: nothing to do.
    if wanted is None:
        # Not done.
        return False
    # Any failure of the call means not done.
    try:
        # The C library already loaded in this process.
        library = ctypes.CDLL(None, use_errno=True)

        # The request: the common group asking for the creation time.
        class AttrList(ctypes.Structure):
            _fields_ = [('bitmapcount', ctypes.c_ushort), ('reserved', ctypes.c_ushort), ('commonattr', ctypes.c_uint32),
                        ('volattr', ctypes.c_uint32), ('dirattr', ctypes.c_uint32), ('fileattr', ctypes.c_uint32),
                        ('forkattr', ctypes.c_uint32)]

        # A time as the 64-bit system states it.
        class Timespec(ctypes.Structure):
            _fields_ = [('seconds', ctypes.c_int64), ('nanoseconds', ctypes.c_int64)]
        # The request and the value.
        request = AttrList(5, 0, 0x200, 0, 0, 0, 0)
        value = Timespec(*wanted)
        # setattrlist(path, &request, &value, size, FSOPT_NOFOLLOW): 0 means success.
        if library.setattrlist(os.fsencode(str(target)), ctypes.byref(request), ctypes.byref(value), ctypes.sizeof(value), 1):
            # Refused.
            return False
    # No such function, or a bad name.
    except (OSError, AttributeError, ValueError):
        # Not done.
        return False
    # Read it back: it must be the date that was asked for.
    return _creation_date(target) == wanted


# Whether a judged layout counts as repaired: fine, not judgeable or kept in its old order (D-605, D-607), the last two with the
# index in front (the best that can be done for such a file). Inputs: the state and words of layout_state and the file's path.
def _good_enough(state, words, path):
    """True when the layout is fine, or is as good as this file can get."""
    # Fine.
    if state == 'fine':
        # Done.
        return True
    # Not judgeable, or kept in its old order: the index must be in front.
    if state == 'cannot tell' or (state == 'not supported' and words.startswith(mp4_edits.OLD_ORDER_PREFIX)):
        # The index place decides.
        return mp4_edits.index_place(path) == 'front'
    # Anything else.
    return False


# What a person is told was wrong, from the judged words. Input: the state and the words of mp4_edits.layout_state. Output: a
# short phrase for the Run Log ("subtitle data was far from the picture").
def _problem_phrase(state, words):
    """A short past-tense phrase for the fault that was fixed."""
    # The index at the end.
    if state == 'index at end':
        # Say so.
        return 'the index was at the end of the file'
    # The subtitle data far from the picture.
    if 'far from the picture' in words:
        # Say so.
        return 'subtitle data was far from the picture'
    # Anything else, as the check worded it.
    return words


# Fix one file. Inputs: path; say (a function taking one line, for notes such as a failed final flush); update_progress (an
# optional callback receiving 0..1 while the copy is written); free_bytes (overrides the free-space figure, for tests).
# Output: Result. Side effects: for a file that needs it, a working folder beside the file holds the repaired copy and is
# removed again in every case; the original is replaced only by a checked copy, with its dates, permissions and tags. Never
# raises for a file problem. A Stop (job_control.Cancelled) is not caught: the working copy is discarded and the original stays.
def repair(path, say, update_progress=None, free_bytes=None):
    """Repair the streaming layout of the file at path. Returns Result(state, reason, code)."""
    # Accept strings or Paths.
    path = Path(path)
    # A file that must not be touched.
    refused = refusal(path)
    # Say why.
    if refused:
        # Skipped, nothing opened.
        return Result('skipped', refused[1], refused[0])
    # One job at a time per file, across copies of the app; the claim is held for this file only.
    try:
        # The claim, held while the file is judged and replaced.
        with file_claims.claim([str(path)], 'source', 'a streaming layout fix'):
            # Everything else.
            return _repair_claimed(path, say, update_progress, free_bytes)
    # Another copy of MeedyaMuxer holds the file.
    except file_claims.ClaimedElsewhere as error:
        # Its own sentence says what happened.
        return Result('skipped', str(error), 'in use')


# The rest of repair, with the file claimed. Same inputs and output as repair.
def _repair_claimed(path, say, update_progress, free_bytes):
    """Judge, copy, check and swap one file."""
    # The file as it is now, to notice a change by anyone else before the swap.
    try:
        # Facts that change when the file does.
        before = _marks(path)
        # What the layout is.
        state, words = mp4_edits.layout_state(path)
    # A file that cannot be read.
    except (ValueError, OSError, *DAMAGE) as error:
        # Failed, nothing changed.
        return Result('failed', _words(error), 'unreadable')
    # Nothing to fix.
    if state == 'fine':
        # Left as it is.
        return Result('fine', words, 'fine')
    # Index first but the data cannot be put in playing order (trimmed uncompressed sound, too many units): left as it is, said plainly.
    if state == 'not supported' and words.startswith(mp4_edits.OLD_ORDER_PREFIX):
        # Skipped, not fixed and not failed.
        return Result('skipped', words, 'old order')
    # The code cannot judge it, so it claims nothing and changes nothing.
    if state == 'cannot tell':
        # Left alone.
        return Result('skipped', 'cannot tell whether the layout is good; left alone', 'cannot tell')
    # A file this action cannot rewrite.
    if state == 'not supported':
        # Left alone, with the reason.
        return Result('skipped', f'{words}; left alone', 'not supported')
    # Free space for a second copy.
    try:
        # What the copy needs: the file's size, 2 percent and 256 MB (web_optimised.EXTRA_FRACTION, EXTRA_BYTES). The Swift sheet
        # (LayoutFix.room) uses the same rule.
        needed = web_optimised.needed_space(path)
        # What is free in the folder the copy goes to (on a network drive that is the share's own figure), or the test figure.
        usage = None if free_bytes is not None else shutil.disk_usage(path.parent)
        # A drive that reports a total of 0 (some WebDAV drives) does not know its room: that is "unknown", not "no room" (D-609).
        unknown = usage is not None and usage.total == 0
        # The figure to compare.
        # Room: free now plus what macOS can clear (D-633); an unknown total is not measured again.
        fits, found = (True, None) if unknown else free_space.check(path.parent, needed, free_bytes)
        # A network drive gets extra care after the swap (D-606).
        network = is_network(path)
    # Cannot look.
    except OSError as error:
        # Failed, nothing changed.
        return Result('failed', _words(error), 'unreadable')
    # Not enough room (never claimed when the drive does not say how much it has).
    if not fits:
        # Say how much.
        return Result('failed', f'needs {web_optimised.gigabytes(needed)} free, {web_optimised.gigabytes(found.free)} free', 'no room')
    # Plain sentences about things that were not done, for the result.
    notes = []
    # The room could not be read: the copy itself fails cleanly when the disk is full, and the result says so.
    if unknown:
        # Said honestly.
        notes.append('The free space of the drive could not be read, so the room was not checked before the copy was made.')
    # What the final file is, for the result words (None when it could not be looked at).
    final_size = None
    # Build the copy in a working folder the clean-up can find (D-147).
    try:
        # The folder is removed again whatever happens, including a Stop.
        with job_control.staging('.meedya-layout-', str(path.parent)) as folder:
            # Where the copy goes.
            staged = Path(folder) / f'{secrets.token_hex(6)}{path.suffix.lower()}'
            # The rewrite with its own checks: every sample size and SHA-256 and the rest of the index compared.
            written = mp4_edits.make_fast_start(path, staged, mp4_edits.reserve_for(path), update_progress, note=notes.append)
            # Nothing needed writing after all.
            if not written:
                # The rewrite writes nothing when the index is in front and the time-ordered writer refused the file: that is not
                # "fine", so judge again and only call it fine when it is.
                again, again_words = mp4_edits.layout_state(path)
                # Really fine now.
                if again == 'fine':
                    # Left as it is.
                    return Result('fine', again_words, 'fine')
                # Still wrong and the file cannot be re-ordered: left as it was, and said so.
                return Result('failed', f'the data could not be put in playing order for this file ({again_words}); left as it was',
                              'not repaired')
            # The copy must now be judged fine; the old box-by-box move is used when the time-ordered writer refuses a file, and
            # it can leave the problem where it was.
            after, after_words = mp4_edits.layout_state(staged)
            # Fine, or not judgeable but with the index in front.
            if not _good_enough(after, after_words, staged):
                # Discard it.
                return Result('failed', f'the repaired copy was not good enough ({after_words})', 'not repaired')
            # Dates, permissions and tags.
            library.copy_file_attributes(path, staged)
            # The creation date, which the shared routine does not carry across (M2, D-606). It is set last, because a later
            # change of the modified time could pull it back.
            if not copy_creation_date(path, staged):
                # Said in the result, not hidden.
                notes.append('The creation date could not be kept.')
            # The new bytes reach the disk before the rename.
            web_optimised.flush_to_disk(staged)
            # The original must be exactly as it was when the copy was started (size, times including the change time, inode).
            if _marks(path) != before:
                # Discard the copy.
                return Result('failed', 'the file changed while it was being fixed', 'changed')
            # What the checked copy looks like, to compare the final file with it on a network drive.
            expected = _edges(staged) if network else None
            # The swap: nothing may stop it half way (a Stop waits until the block ends).
            with job_control.unstoppable():
                # A network drive: the original is set aside until the new file has been checked in its final place.
                if network:
                    # None when it worked, else the plain sentence for the failure (the original is back or its place is named).
                    problem = _swap_on_network(path, staged, expected, say, before[0])
                    # Not swapped.
                    if problem:
                        # Failed; the original is as it was.
                        return Result('failed', problem, 'not repaired')
                # A local disk: one atomic rename over the original.
                else:
                    # The swap itself.
                    os.replace(staged, path)
                # Note it for a caller that is stopped right after.
                SWAPPED['path'] = str(path)
                # Make the rename durable (a network drive did this already).
                if not network:
                    # A failure of the flush does not undo the swap.
                    try:
                        # Flush the folder entry.
                        web_optimised.flush_to_disk(path.parent)
                    # The swap happened; only the flush failed.
                    except OSError as error:
                        # Say so rather than claiming the old file is there.
                        say(f'{path.name}: the repaired file is in place; only the final flush of the folder failed: '
                            f'{_words(error)}.')
                # The final file's size for the result; a failure here must not turn a finished swap into a failure.
                try:
                    # The size.
                    final_size = os.stat(path).st_size
                # Not readable just now: the result simply gives no size.
                except OSError:
                    # Leave it unknown.
                    final_size = None
    # Anything that went wrong before the swap leaves the original in place.
    except (ValueError, OSError, *DAMAGE) as error:
        # Failed, nothing changed.
        return Result('failed', _words(error), 'not repaired')
    # Fixed: name the fault and the size compared, then anything that was not done (such as the track order not being checked).
    sentence = f'{_problem_phrase(state, words)}; every sample compared' + (
        f', {web_optimised.gigabytes(final_size)}' if final_size is not None else '')
    # Notes from the rewrite and the attributes, each without its final full stop.
    for note in notes:
        # Appended in plain words.
        sentence += f'; note: {note.rstrip(". ")}'
    # Done.
    return Result('fixed', sentence, 'fixed')


# The first and last stretch of a file, hashed, with its size and modified time. Input: path. Output: (size, mtime_ns, head hash,
# tail hash). Cheap enough to repeat on a network drive; raises OSError if the file cannot be read.
def _edges(path):
    """Facts to compare a file with itself after a swap on a network drive."""
    # The size and time.
    info = os.stat(path)
    # Read both ends.
    with open(path, 'rb') as file:
        # The start.
        head = hashlib.sha256(file.read(EDGE_BYTES)).hexdigest()
        # The end.
        file.seek(max(0, info.st_size - EDGE_BYTES))
        # Hash it.
        tail = hashlib.sha256(file.read(EDGE_BYTES)).hexdigest()
    # The four facts.
    return info.st_size, info.st_mtime_ns, head, tail


# The start of the hidden name the original gets while it is set aside on a network drive. The name goes on with a random part and
# HIDDEN_JOIN and the film's own name, so the clean-up can say which film it belongs to (D-609).
HIDDEN_ORIGINAL = '.meedya-layout-original-'
# What separates the random part from the film's own name in the hidden name.
HIDDEN_JOIN = '--'
# The longest file name (in bytes) the drives accept.
NAME_LIMIT = 255


# The hidden name for the original of path: it holds the film's own name when that fits, so a person can see what it is.
# Input: path. Output: a Path beside it.
def hidden_name(path):
    """The hidden name the original is set aside under (D-609)."""
    # The random part.
    token = secrets.token_hex(6)
    # With the film's own name.
    named = f'{HIDDEN_ORIGINAL}{token}{HIDDEN_JOIN}{path.name}'
    # Too long for the drive: the file type alone.
    if len(named.encode('utf-8')) > NAME_LIMIT:
        # Without the name; the messages still give the real name.
        named = f'{HIDDEN_ORIGINAL}{token}{path.suffix.lower()}'
    # Beside the film.
    return path.with_name(named)


# The film's own name held in a hidden name, or None when the name does not hold it. Input: the file name. Output: str or None.
def real_name_of(hidden):
    """The film's own name stored in a hidden original's name, or None."""
    # Only the app's hidden originals.
    if not hidden.startswith(HIDDEN_ORIGINAL):
        # Not one.
        return None
    # After the random part.
    rest = hidden[len(HIDDEN_ORIGINAL):]
    # The name follows the join.
    _, join, name = rest.partition(HIDDEN_JOIN)
    # The name, or None when it did not fit.
    return name if join and name else None


# Whether the hidden original of a film is in a folder, for the clean-up: every hidden original with the name it must get back.
# Input: folder. Output: list of (hidden file name, real name or None). Looks only; changes nothing.
def hidden_originals(folder):
    """The hidden originals a failed swap left in the folder (D-609)."""
    # The folder may not be readable.
    try:
        # Its names.
        names = sorted(os.listdir(folder))
    # Nothing to report when it cannot be listed.
    except OSError:
        # Nothing found.
        return []
    # Real files only, with the app's hidden-original name.
    return [(name, real_name_of(name)) for name in names if name.startswith(HIDDEN_ORIGINAL)
            and os.path.isfile(os.path.join(folder, name))]


# The sentence the clean-up and the Run Log use for a hidden original. Input: hidden file name, real name (or None), folder.
def hidden_words(hidden, real, folder):
    """One plain sentence naming a hidden original and what to do with it."""
    # The name to give it back.
    back = real if real else 'its own name'
    # The sentence.
    return f'hidden original found: {hidden} in {folder}: rename it back to {back}'


# Whether a failure reason already says where the original is (put back, hidden, or verified unchanged), so nothing more is added.
# Input: the reason. Output: bool.
def says_where_original_is(reason):
    """True when the reason itself tells the state of the original file."""
    # The two kinds of sentence the swap uses.
    return 'original' in reason or 'was not changed' in reason


# Look at the drive and say where the original is after a swap step reported an error, which may or may not have happened.
# Inputs: path (the film's own name), aside (the hidden name), size (the original's size in bytes, or None). Output: 'back' (the
# original is at its own name and nothing is hidden), 'hidden' (it is under the hidden name), or 'unknown' (the drive cannot be
# looked at, or the state is not one of those). Looks only.
def _where_original(path, aside, size):
    """Where the original file is now: back, hidden or unknown."""
    # The hidden name.
    try:
        # Present?
        os.stat(aside)
        # It is there, so the original is hidden (even if something else is also at the real name).
        return 'hidden'
    # Not there: the other name must be looked at.
    except FileNotFoundError:
        # Carry on.
        pass
    # The drive cannot be looked at.
    except OSError:
        # Not known.
        return 'unknown'
    # The real name.
    try:
        # What is there.
        found = os.stat(path)
    # Cannot say.
    except OSError:
        # Missing or unreadable: not known.
        return 'unknown'
    # The original's size is known and it differs: this is not the original.
    if size is not None and found.st_size != size:
        # Not known to be the original.
        return 'unknown'
    # Nothing hidden and the real name holds a file of the original's size.
    return 'back'


# Try to put the original back at its own name, then look at the drive: an error from the drive does not prove nothing happened.
# Inputs as _where_original. Output: the same three words.
def _put_back(path, aside, size):
    """Rename the hidden original back (over anything at the real name), then report where it really is."""
    # The rename; a drive error is not believed either way.
    try:
        # One step, replacing the new file when it is in place.
        os.replace(aside, path)
    # The drive said no, or said no after doing it: look.
    except OSError:
        # Carry on to the look.
        pass
    # What is true now.
    return _where_original(path, aside, size)


# The plain end of a failure sentence for each place the original can be. Inputs: where (the three words), path, aside.
def _original_words(where, path, aside):
    """The words that say where the original is, for the end of a failure sentence."""
    # At its own name.
    if where == 'back':
        # Say so.
        return 'the original was put back'
    # Under the hidden name.
    if where == 'hidden':
        # Name it and say what to do.
        return f'the original is hidden in the same folder as {aside.name}; rename it back to {path.name}'
    # Unknown.
    return (f'the drive cannot be looked at, so where the original is could not be checked; if {path.name} is missing it is hidden '
            f'in the same folder as {aside.name}: rename it back to {path.name}')


# Swap the checked copy in on a network drive, keeping the original until the new file is checked in its final place (D-606).
# Inputs: path (the original), staged (the checked copy), expected (_edges of the copy), say, size (the original's size, for the
# look at the drive; None skips that part of the look). Output: None when it worked, otherwise one plain sentence saying why not and
# where the original is. A drive error never proves that a step did not happen (the connection may drop after the server did it),
# so after any error the drive is looked at (D-609). Must run inside job_control.unstoppable().
# The original is renamed to a hidden name beside it, never deleted before the check; if the swap or the check fails it is put back.
def _swap_on_network(path, staged, expected, say, size=None):
    """Replace path by staged on a network drive, verify, and undo if the final file does not check out."""
    # A hidden name beside the file, in the app's working-name family, holding the film's own name.
    aside = hidden_name(path)
    # Set the original aside.
    try:
        # Rename, not copy: nothing is read or written.
        os.rename(path, aside)
    # The drive reported an error; the rename may still have happened.
    except OSError as error:
        # Look first: is the original at its own name with nothing hidden?
        if _where_original(path, aside, size) == 'back':
            # Verified: nothing changed.
            return f'the drive would not let the file be replaced ({_words(error)}); the file was not changed'
        # The rename did happen (or the drive cannot be looked at): put the original back and look again.
        where = _put_back(path, aside, size)
        # The sentence says where the original is, never "not changed".
        return f'the drive would not let the file be replaced ({_words(error)}); {_original_words(where, path, aside)}'
    # Put the checked copy under the real name.
    try:
        # Rename inside the same drive.
        os.rename(staged, path)
    # It failed (or failed after happening): put the original back over whatever is there.
    except OSError as error:
        # Undo and look.
        where = _put_back(path, aside, size)
        # The sentence.
        return f'the repaired file could not be put in place ({_words(error)}); {_original_words(where, path, aside)}'
    # What is wrong with the file in its final place, or None.
    problem = None
    # Flush and re-read it.
    try:
        # Make the rename durable; a drive that cannot is only noted.
        try:
            # Flush the folder entry.
            web_optimised.flush_to_disk(path.parent)
        # Only the flush failed.
        except OSError as error:
            # Say so.
            say(f'{path.name}: the final flush of the folder failed: {_words(error)}.')
        # The facts of the final file.
        final = _edges(path)
        # Size and both ends must match the checked copy; the time may differ by what the server keeps.
        if final[0] != expected[0] or final[2:] != expected[2:]:
            # Different bytes.
            problem = 'its size or contents differ from the checked copy'
        # The modified time must be about what it was.
        elif abs(final[1] - expected[1]) > TIME_SLACK_NS:
            # Different time.
            problem = 'its modified time differs from the checked copy'
        # The layout must read as fine again from the drive.
        else:
            # Judge it again.
            again, again_words = mp4_edits.layout_state(path)
            # Fine, or not judgeable but with the index in front (the same test as before the swap).
            if not _good_enough(again, again_words, path):
                # Not what was checked.
                problem = f'it does not read as fixed ({again_words})'
    # Any fault reading it back counts as a failed check.
    except (ValueError, OSError, *DAMAGE) as error:
        # Say so.
        problem = f'it could not be read back ({_words(error)})'
    # Checked: the original is no longer needed.
    if problem is None:
        # Remove it; a failure leaves only a hidden spare copy, which is said (never deleted by the clean-up, D-609).
        try:
            # Delete the set-aside original.
            os.unlink(aside)
        # Could not delete (it may still have gone: only say so when it is still there).
        except OSError:
            # Still there?
            if os.path.exists(aside):
                # Tell the person where it is.
                say(f'{path.name}: fixed; the old copy could not be removed. It is hidden in the same folder as {aside.name}; you can delete it.')
        # Success.
        return None
    # Failed: put the original back over the new file, and look at the drive (an error from it proves nothing either way).
    where = _put_back(path, aside, size)
    # Back where it was.
    if where == 'back':
        # Say so.
        return f'the repaired file did not check out on the network drive ({problem}); the original was put back'
    # Hidden or not known: say where everything is.
    return f'the repaired file did not check out ({problem}) and the original could not be put back; {_original_words(where, path, aside)}'


# Facts that change whenever the file does: size, modified time, inode, device, the number of names and the change time (which
# an edit that puts the modified time back still moves). Input: path.
def _marks(path):
    """(size, mtime_ns, inode, device, link count, ctime_ns) of the file, without following a link."""
    # The file's own status.
    info = os.lstat(path)
    # The six numbers.
    return info.st_size, info.st_mtime_ns, info.st_ino, info.st_dev, info.st_nlink, info.st_ctime_ns
