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
cloud folder, a folder that cannot be written to, a file another MeedyaMuxer job holds) are never opened for writing; a cloud
placeholder is never opened at all, because opening it can start a download (cloud support is a later release).
"""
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
        # Another kind of disk.
        return 'cloud folder', f'{reason}; skipped for now'
    # The file and its folder must allow what the swap needs.
    if not os.access(path, os.R_OK) or not os.access(path.parent, os.W_OK | os.X_OK):
        # Say so.
        return 'not writable', 'its folder is not writable, not changed'
    # May be repaired.
    return None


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
        return Result('failed', web_optimised.plain(error), 'unreadable')
    # Nothing to fix.
    if state == 'fine':
        # Left as it is.
        return Result('fine', words, 'fine')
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
        # What the copy needs.
        needed = web_optimised.needed_space(path)
        # What is free (or the test figure).
        free = free_bytes if free_bytes is not None else shutil.disk_usage(path.parent).free
    # Cannot look.
    except OSError as error:
        # Failed, nothing changed.
        return Result('failed', web_optimised.plain(error), 'unreadable')
    # Not enough room.
    if free < needed:
        # Say how much.
        return Result('failed', f'needs {web_optimised.gigabytes(needed)} free, {web_optimised.gigabytes(free)} free', 'no room')
    # Build the copy in a working folder the clean-up can find (D-147).
    try:
        # The folder is removed again whatever happens, including a Stop.
        with job_control.staging('.meedya-layout-', str(path.parent)) as folder:
            # Where the copy goes.
            staged = Path(folder) / f'{secrets.token_hex(6)}{path.suffix.lower()}'
            # The rewrite with its own checks: every sample size and SHA-256 and the rest of the index compared.
            written = mp4_edits.make_fast_start(path, staged, mp4_edits.reserve_for(path), update_progress)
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
            if not (after == 'fine' or (after == 'cannot tell' and mp4_edits.index_place(staged) == 'front')):
                # Discard it.
                return Result('failed', f'the repaired copy was not good enough ({after_words})', 'not repaired')
            # Dates, permissions and tags.
            library.copy_file_attributes(path, staged)
            # The new bytes reach the disk before the rename.
            web_optimised.flush_to_disk(staged)
            # The original must be exactly as it was when the copy was started.
            if _marks(path) != before:
                # Discard the copy.
                return Result('failed', 'the file changed while it was being fixed', 'changed')
            # The swap: nothing may stop it half way (a Stop waits until the block ends).
            with job_control.unstoppable():
                # One atomic rename over the original.
                os.replace(staged, path)
                # Note it for a caller that is stopped right after.
                SWAPPED['path'] = str(path)
                # Make the rename durable.
                try:
                    # Flush the folder entry.
                    web_optimised.flush_to_disk(path.parent)
                # The swap happened; only the flush failed.
                except OSError as error:
                    # Say so rather than claiming the old file is there.
                    say(f'{path.name}: the repaired file is in place; only the final flush of the folder failed: '
                        f'{web_optimised.plain(error)}.')
    # Anything that went wrong before the swap leaves the original in place.
    except (ValueError, OSError, *DAMAGE) as error:
        # Failed, nothing changed.
        return Result('failed', web_optimised.plain(error), 'not repaired')
    # Fixed: name the fault and the size compared.
    return Result('fixed', f'{_problem_phrase(state, words)}; every sample compared, '
                  f'{web_optimised.gigabytes(os.stat(path).st_size)}', 'fixed')


# Facts that change whenever the file does: size, modified time, inode, device and the number of names. Input: path.
def _marks(path):
    """(size, mtime_ns, inode, device, link count) of the file, without following a link."""
    # The file's own status.
    info = os.lstat(path)
    # The five numbers.
    return info.st_size, info.st_mtime_ns, info.st_ino, info.st_dev, info.st_nlink
