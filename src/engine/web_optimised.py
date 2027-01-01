# Put the movie index of a new MP4, M4A or MOV file in front of its media data, when the setting is on (D-116, #225).
# Copyright © 2026 MWBM Partners. All rights reserved.

# How it fits: optimise(path, ...) is called from remux_helper.py (the step before publishing) and from
# chapter_save.py. The real work (reading the box layout, rewriting with the index first, and checking the result) is
# in mp4_edits.py; this file only decides whether to run it, checks free space, and makes the swap safe. A "fast-start"
# or "web-optimised" file has its moov box (the movie index) before the mdat box (the media), so a player can start
# playing before the whole file has downloaded. https://developer.apple.com/documentation/quicktime-file-format/movie_atoms
"""One step, run last on every output path, after every in-place index edit and before the file is published.

The setting "Make MP4 and MOV files web-optimised" reaches the worker as MEEDYA_WEB_OPTIMISED=1 or 0 (default 1).
The rewrite goes to a hidden file beside the file, is checked by `mp4_edits.make_fast_start`, and then replaces the
file with one rename. When the volume has no room for it, or the file cannot be rewritten, the file is kept as it is,
the Run Log says why, and the job does not fail: the optimisation is a convenience, never a reason to lose a copy.
"""
# Free space, including what macOS can clear (D-633).
import free_space
# os: environment variable, file descriptors, rename and delete (https://docs.python.org/3/library/os.html).
import os
# errno names the error codes (ENOTSUP, EINVAL) that mean 'the strong flush is not supported here'.
import errno
# fcntl gives F_FULLFSYNC (macOS), which asks the drive itself to write its cache.
import fcntl
# pathlib: file paths as objects (https://docs.python.org/3/library/pathlib.html).
from pathlib import Path
# secrets: random hex for the temporary file name (https://docs.python.org/3/library/secrets.html).
import secrets
# shutil: disk_usage reports free space (https://docs.python.org/3/library/shutil.html).
import shutil
# stat: file flag constants such as UF_IMMUTABLE (https://docs.python.org/3/library/stat.html).
import stat

# DAMAGE is a tuple of exception classes meaning "the input file is damaged"; caught so a bad index never fails a job.
from damaged_input import DAMAGE
# library_metadata: shared MP4 helpers (here copy_file_attributes).
import library_metadata as library
# mp4_edits: layout checks and the fast-start rewrite.
import mp4_edits

# Room needed on the volume besides the file itself: 2 % of its size and 256 MB.
# The rewrite needs a whole second copy of the file, so the check asks for the file size plus this margin.
EXTRA_FRACTION = 0.02
# 256 MB in bytes (256 * 1024 * 1024).
EXTRA_BYTES = 256 * 1024 * 1024


# Whether the setting is on. Input: the MEEDYA_WEB_OPTIMISED environment variable set by the app (see the header).
# Output: True unless it is exactly "0"; an unset variable means on (the default).
def enabled():
    # environ.get returns the default "1" when the variable is missing.
    return os.environ.get('MEEDYA_WEB_OPTIMISED', '1') != '0'


# Format a byte count as decimal gigabytes with one decimal place for messages. Input: bytes. Output: text such as "1.5 GB".
def gigabytes(size):
    # 1e9 bytes = 1 GB (decimal, as macOS shows sizes).
    return f'{size / 1e9:.1f} GB'


# Free space required to rewrite a file safely: its size, plus 2 percent, plus 256 MB. Input: path of the file.
# Output: bytes (int). Raises OSError if the file cannot be stat-ed.
def needed_space(path):
    # Current size of the file in bytes.
    size = Path(path).stat().st_size
    # Size plus the margin, as a whole number.
    return int(size * (1 + EXTRA_FRACTION)) + EXTRA_BYTES


# Turn an exception into words for the Run Log. Input: the exception. Output: a short message without a trailing full stop.
def plain(error):
    """The reason in words a person can read: a damaged-file fault has no useful text of its own."""
    # These carry readable text already (for example "No space left on device").
    if isinstance(error, (ValueError, OSError)):
        # rstrip removes trailing dots and spaces so the caller can add its own full stop; an empty text gets a default.
        return str(error).rstrip('. ') or 'the file could not be rewritten'
    # Any other fault (the DAMAGE family) has no useful text of its own.
    return 'the movie index of the file is damaged and could not be read'


# Force a file's (or a folder's) data to the disk. Input: path of a file or folder. Raises OSError on failure.
# Why: the rename below must not become durable before the new file's bytes do, or a power cut could leave a
# short file under the real name.
def flush_to_disk(path):
    """Make the bytes of a file (or the entry in a folder) reach the disk before the next step relies on them."""
    # A read-only descriptor is enough for a flush, and works for folders too.
    descriptor = os.open(path, os.O_RDONLY)
    # try/finally guarantees the descriptor is closed.
    try:
        # Try the strong form first: on macOS F_FULLFSYNC reaches the drive itself, not just the system's cache.
        try:
            # Not every file system supports it.
            fcntl.fcntl(descriptor, fcntl.F_FULLFSYNC)
        # Fall back to the ordinary flush only when the system or file system says it does not support the strong form
        # (ENOTSUP / EOPNOTSUPP / EINVAL / ENOTTY, or no such request at all); any other error (for example a disk fault, EIO) is real and is raised.
        except AttributeError:
            # No F_FULLFSYNC on this system.
            os.fsync(descriptor)
        except OSError as error:
            # Only "not supported" style errors fall back.
            if error.errno not in (errno.ENOTSUP, errno.EOPNOTSUPP, errno.EINVAL, errno.ENOTTY):
                # A real failure: say so.
                raise
            # Ordinary fsync; a failure here is a real failure and is raised to the caller.
            os.fsync(descriptor)
    # Runs whether or not the flush raised.
    finally:
        # Release the descriptor.
        os.close(descriptor)


# Delete a temporary file and never raise. Input: path. Output: none. Side effect: removes the file; if macOS file
# flags (immutable or append-only) block deletion it clears those flags and tries once more.
def remove_quietly(path):
    """Delete a temporary file, whatever its flags, and never raise: cleanup must not turn a kept file into a failure."""
    # First attempt: a plain delete.
    try:
        # unlink removes one file name.
        os.unlink(path)
        # Deleted; nothing more to do.
        return
    # Already gone (for example the rewrite never started or the rename moved it).
    except FileNotFoundError:
        # Nothing to clean.
        return
    # Another problem, possibly a locked file; try again below after clearing flags.
    except OSError:
        # Fall through to the second attempt.
        pass
    # Second attempt.
    try:
        # chflags exists on macOS and BSD but not on every platform.
        if hasattr(os, 'chflags'):
            # Current flags of the file itself (lstat does not follow a link).
            flags = os.lstat(path).st_flags
            # Clear the user-immutable and user-append flags, keeping all other flags.
            os.chflags(path, flags & ~(stat.UF_IMMUTABLE | stat.UF_APPEND), follow_symlinks=False)
        # Retry the delete.
        os.unlink(path)
    # Give up silently: a stray hidden temporary file is better than failing a job whose output is already safe.
    except OSError:
        # Nothing more to do.
        pass


# Choose a name for the rewrite file. Input: path (a Path). Output: a Path in the same folder like ".mm-1a2b3c4d5e6f.tmp".
def temporary_name(path):
    """A short hidden name in the same folder: the source's own name can already fill the 255 bytes a name may have."""
    # 6 random bytes give 12 hex characters, so two jobs never clash. Same folder keeps the later rename on one volume (atomic).
    return path.with_name(f'.mm-{secrets.token_hex(6)}.tmp')


# Say in the Run Log why the data of the tracks of an already web-optimised file was not put in playing order, when the
# time-ordered layout could not judge or re-order it (more than 12 million samples, tables it cannot read, and so on). Says
# nothing when there is no such reason (D-602). Never raises. Inputs: path, say (the logger).
def say_old_order(path, say):
    """One plain sentence for the Run Log naming why the tracks stay in their old order, or nothing."""
    # A problem reading must not stop the job.
    try:
        # The plain reason, or None.
        reason = mp4_edits.layout_refusal(path)
    # Only reading problems are caught.
    except (ValueError, OSError, *DAMAGE):
        # Nothing to say.
        return
    # A reason: the same sentence the rewrite path uses.
    if reason:
        # Say it.
        say(f'The data of the tracks was left in its old order: {reason}.')


# The Run Log sentence saying how the file was left when it could not be web-optimised: its index at the end, its tracks not
# stored in the order they play, or both (D-597). Never raises: an unreadable file gives the index sentence. Input: path.
def left_as_is(path):
    """'The file was saved with ...' naming what is wrong with the file that was left as it was."""
    # What is wrong with it; a problem reading must not stop the job.
    try:
        # Where the index is, and whether the tracks lie in playing order.
        place, problem = mp4_edits.index_place(path), mp4_edits.layout_problem(path)
    # Only reading problems are caught.
    except (ValueError, OSError, *DAMAGE):
        # The old sentence.
        return 'The file was saved with its index at the end.'
    # Both are wrong.
    if place != 'front' and problem:
        # Both reasons.
        return f'The file was saved with its index at the end and its tracks not in the order they play ({problem}).'
    # Only the tracks.
    if problem:
        # The index is in front: do not say it is at the end.
        return f'The file was saved with its index in front but its tracks not in the order they play ({problem}).'
    # Only the index, or nothing known: the index is in front when the layout is fine.
    if place == 'front':
        # The index is not the problem.
        return 'The file was saved as it was, with its index in front.'
    # The index at the end.
    return 'The file was saved with its index at the end.'


# The Run Log sentence saying why a rewrite happens. Inputs: path, reserve (bytes kept after the index), size (bytes).
# Output: one plain sentence naming the cause and the size written. Never raises: an unreadable file gives the general text.
def rewrite_reason(path, reserve, size):
    """Why the whole file is rewritten: the index is at the end, or it is in front with too little space after it."""
    # Try to read the layout; a problem here must not stop the job.
    try:
        # Where the index is.
        place = mp4_edits.index_place(path)
        # The spare room right behind the index.
        spare = mp4_edits.reserve_after_index(path)
    # Only reading problems are caught.
    except (ValueError, OSError, *DAMAGE):
        # The general sentence.
        place, spare = None, 0
    # Whether the tracks' data lies far apart (D-594); a file that cannot be read gives no reason.
    try:
        # The reason, or None.
        problem = mp4_edits.layout_problem(path)
    # Only reading problems are caught.
    except (ValueError, OSError, *DAMAGE):
        # No reason to give.
        problem = None
    # What is about to be written, in the message's words.
    written = f'Rewriting the whole file (about {gigabytes(size)}) with the index first, because'
    # The index is in front with room, but the data of the tracks is not in time order: say that.
    if place == 'front' and spare >= reserve and problem:
        # The tracks are re-ordered by playing time.
        return (f'Rewriting the whole file (about {gigabytes(size)}) with the data of every track stored in the order it '
                f'plays, because {problem}, so a player streaming it would jump around the file.')
    # The index is at the end: the tags or the cover did not fit in the space after it, or the writer put it there.
    if place == 'end':
        # The usual cause for a package; when the tracks are also out of playing order, say so too (D-597).
        return (f'{written} the index is at the end of the file (the cover and tags did not fit in the space after '
                'the index, or the file was written that way)'
                + (f' and also {problem}.' if problem else '.'))
    # The index is in front but the room behind it is below what later edits need.
    if place == 'front':
        # Say how much room there is against what is kept.
        return (f'{written} the index is first but only {spare // 1024} KB of spare room follows it, and '
                f'{reserve // 1024} KB is kept for later edits.')
    # Layout could not be read for the reason line.
    return f'{written} the file is not laid out with the index first.'


# Make a file web-optimised if the setting allows it. Inputs: path (the finished output); say (a function that takes one
# line for the Run Log, default does nothing); update_progress (optional progress callback passed to the rewrite);
# free_bytes (override for the free-space figure, used by tests); setting (True or False overrides the environment
# setting, None means read it). Output: 'done' (rewritten), 'already' (index was already first), 'off' (setting off),
# 'no room' (not enough free space) or 'kept' (a problem, so the file is left as it was). Side effects: a hidden temporary
# file is written then renamed over path, and removed in every case. It does not raise for file problems (D-116).
def optimise(path, say=None, update_progress=None, free_bytes=None, setting=None):
    """Make the file at path web-optimised. Returns one of 'done', 'already', 'off', 'no room' or 'kept'."""
    # A do-nothing logger when none is given (lambda: a small unnamed function).
    say = say or (lambda text: None)
    # Respect the explicit setting argument first, otherwise the environment; off means leave everything alone.
    if not (enabled() if setting is None else setting):
        # Nothing was done.
        return 'off'
    # Accept strings or Paths.
    path = Path(path)
    # Look at the file before copying it; a damaged index is reported, not raised.
    try:
        # How many bytes of free-box padding to leave after the index (bigger for video) so small later edits fit in place.
        reserve = mp4_edits.reserve_for(path)
        # Index already in front with enough reserve: nothing to do.
        if mp4_edits.already_web_optimised(path, reserve):
            # The index is in front, but the tracks may not have been judged or re-ordered (for example more than 12 million
            # samples): say so in the Run Log, so 'already' never reads as "fully in playing order" (D-602).
            say_old_order(path, say)
            # Report that nothing needed changing.
            return 'already'
    # The star unpacks the DAMAGE tuple into the exception list. These are all "could not read the file" problems.
    except (ValueError, OSError, *DAMAGE) as error:
        # Tell the person why.
        say(f'Not web-optimised: {plain(error)}')
        # The file stays as it is.
        return 'kept'
    # Bytes the rewrite needs.
    needed = needed_space(path)
    # Free bytes on the volume holding the file (or the test override).
    fits, found = free_space.check(path.parent, needed, free_bytes, clear=False)
    # Not enough room for a second copy.
    if not fits:
        # Say how much is needed and available. The next line of text is the continuation of the same message.
        say(f'Not web-optimised: needs {gigabytes(needed)} free, {gigabytes(found.free)} free. {left_as_is(path)}')
        # Keep the file as it is; the job does not fail.
        return 'no room'
    # Where the rewritten copy will be built.
    temporary = temporary_name(path)
    # The finally clause below removes the temporary file whatever happens.
    try:
        # Writes and checks the new file; returns False without writing when it turns out to be fast-start already.
        if not mp4_edits.make_fast_start(
                path, temporary, reserve, update_progress,
                # Said once, after every refusal check, just before the rewrite starts (B81-b).
                about_to_write=lambda: say(rewrite_reason(path, reserve, path.stat().st_size)),
                # Said whenever the tracks cannot be put in playing order, so the log never stays silent about it (D-597).
                note=say):
            # Nothing to swap.
            return 'already'
        # Copy dates, permissions and extended attributes so the swap does not change how the file looks in Finder.
        library.copy_file_attributes(path, temporary)
        # Make the new bytes durable before the rename.
        flush_to_disk(temporary)
        # One atomic rename over the original: at every moment the path holds a complete file, old or new.
        os.replace(temporary, path)
        # The new file is now in place. Flushing the folder entry only makes the rename durable; it cannot undo it.
        try:
            # Make the rename itself durable by flushing the folder entry.
            flush_to_disk(path.parent)
        # The swap happened; only the flush failed, so say that rather than claiming the old file is still there.
        except OSError as error:
            # The new file is in place and complete.
            say(f'The web-optimised file is in place. Only the final flush of the folder to the disk failed: {plain(error)}.')
    # Any failure before the swap leaves the original in place because os.replace never ran.
    except (ValueError, OSError, *DAMAGE) as error:
        # Report it.
        say(f'Not web-optimised: {plain(error)}. {left_as_is(path)}')
        # Keep the file as it is.
        return 'kept'
    # Always runs, including after a return above.
    finally:
        # Remove the leftover temporary copy if it still exists (after a successful replace it no longer does).
        remove_quietly(temporary)
    # The file now has its index in front.
    return 'done'
