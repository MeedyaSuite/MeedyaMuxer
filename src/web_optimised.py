# Put the movie index of a new MP4, M4A or MOV file in front of its media data, when the setting is on (D-116, #225).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""One step, run last on every output path, after every in-place index edit and before the file is published.

The setting "Make MP4 and MOV files web-optimised" reaches the worker as MEEDYA_WEB_OPTIMISED=1 or 0 (default 1).
The rewrite goes to a hidden file beside the file, is checked by `mp4_edits.make_fast_start`, and then replaces the
file with one rename. When the volume has no room for it, or the file cannot be rewritten, the file is kept as it is,
the Run Log says why, and the job does not fail: the optimisation is a convenience, never a reason to lose a copy.
"""
import os
from pathlib import Path
import secrets
import shutil
import stat

from damaged_input import DAMAGE
import library_metadata as library
import mp4_edits

# Room needed on the volume besides the file itself: 2 % of its size and 256 MB.
EXTRA_FRACTION = 0.02
EXTRA_BYTES = 256 * 1024 * 1024


def enabled():
    return os.environ.get('MEEDYA_WEB_OPTIMISED', '1') != '0'


def gigabytes(size):
    return f'{size / 1e9:.1f} GB'


def needed_space(path):
    size = Path(path).stat().st_size
    return int(size * (1 + EXTRA_FRACTION)) + EXTRA_BYTES


def plain(error):
    """The reason in words a person can read: a damaged-file fault has no useful text of its own."""
    if isinstance(error, (ValueError, OSError)):
        return str(error).rstrip('. ') or 'the file could not be rewritten'
    return 'the movie index of the file is damaged and could not be read'


def flush_to_disk(path):
    """Make the bytes of a file (or the entry in a folder) reach the disk before the next step relies on them."""
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def remove_quietly(path):
    """Delete a temporary file, whatever its flags, and never raise: cleanup must not turn a kept file into a failure."""
    try:
        os.unlink(path)
        return
    except FileNotFoundError:
        return
    except OSError:
        pass
    try:
        if hasattr(os, 'chflags'):
            flags = os.lstat(path).st_flags
            os.chflags(path, flags & ~(stat.UF_IMMUTABLE | stat.UF_APPEND), follow_symlinks=False)
        os.unlink(path)
    except OSError:
        pass


def temporary_name(path):
    """A short hidden name in the same folder: the source's own name can already fill the 255 bytes a name may have."""
    return path.with_name(f'.mm-{secrets.token_hex(6)}.tmp')


def optimise(path, say=None, update_progress=None, free_bytes=None, setting=None):
    """Make the file at path web-optimised. Returns one of 'done', 'already', 'off', 'no room' or 'kept'."""
    say = say or (lambda text: None)
    if not (enabled() if setting is None else setting):
        return 'off'
    path = Path(path)
    try:
        reserve = mp4_edits.reserve_for(path)
        if mp4_edits.already_web_optimised(path, reserve):
            return 'already'
    except (ValueError, OSError, *DAMAGE) as error:
        say(f'Not web-optimised: {plain(error)}')
        return 'kept'
    needed = needed_space(path)
    free = free_bytes if free_bytes is not None else shutil.disk_usage(path.parent).free
    if free < needed:
        say(f'Not web-optimised: needs {gigabytes(needed)} free, {gigabytes(free)} free. '
            'The file was saved with its index at the end.')
        return 'no room'
    temporary = temporary_name(path)
    try:
        if not mp4_edits.make_fast_start(path, temporary, reserve, update_progress):
            return 'already'
        library.copy_file_attributes(path, temporary)
        flush_to_disk(temporary)
        os.replace(temporary, path)
        flush_to_disk(path.parent)
    except (ValueError, OSError, *DAMAGE) as error:
        say(f'Not web-optimised: {plain(error)}. The file was saved with its index at the end.')
        return 'kept'
    finally:
        remove_quietly(temporary)
    return 'done'
