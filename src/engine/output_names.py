# The rules for the name of an output file, the same as the app's (OutputName.swift, D-143).
# Copyright © 2026 MWBM Partners. All rights reserved.

# How it fits: the app checks a typed name before a job is queued, and remux_helper.py calls check_output() again just
# before a job writes its file (a job can reach the worker without passing the window). problems() returns error and warning
# sentences in plain English; check_output() turns the errors into one ValueError. The file system is asked what kind it is
# (APFS, exFAT or FAT) because FAT and exFAT cannot hold some characters that APFS can.
"""The worker's copy of the output name rules (#306).

The app checks a name before it queues a job; the worker checks it again, because a job can reach it another way.
tests/output_name_cases.json is one table that both are run against.
"""
# ctypes: calls the C library function statfs (https://docs.python.org/3/library/ctypes.html).
import ctypes
# os: file name encoding, scandir, path joining (https://docs.python.org/3/library/os.html).
import os
# pathlib: file paths as objects (https://docs.python.org/3/library/pathlib.html).
from pathlib import Path
# unicodedata: Unicode normalisation (https://docs.python.org/3/library/unicodedata.html; forms are explained at https://unicode.org/reports/tr15/).
import unicodedata

# macOS limits: a name on APFS and a whole path, in UTF-8 bytes.
# Longest file name, in UTF-8 bytes (not characters): an accented or non-Latin letter takes 2 to 4 bytes.
NAME_BYTES = 255
# Longest whole path in bytes (macOS PATH_MAX).
PATH_BYTES = 1024
# FAT and exFAT, as macOS names them.
# (filesystem_type() returns these two words for such volumes.)
FAT_TYPES = ('msdos', 'exfat')
# Characters FAT and exFAT refuse in a name. (":" and "/" are refused everywhere on macOS, so they are checked for all drives.)
FAT_CHARACTERS = '\\*?"<>|'
# Device names that Windows-style file systems reserve: CON, PRN, AUX, NUL and COM1-9 and LPT1-9.
FAT_RESERVED = {'CON', 'PRN', 'AUX', 'NUL'} | {f'{kind}{number}' for kind in ('COM', 'LPT') for number in range(1, 10)}
# What can be written beside an output under a name made from it. 'file' names are added to the whole file name,
# 'stem' names to the name without its extension.
# problems() counts these longer names too, so a name that fits alone but whose sidecar does not is caught early.
# The longest subtitle file name made from a video name (D-554): a language code with a region, a second track of that language, the crop-adjusted
# marker and the ending. Names of the plain library files (poster.jpg, manifest.json ...) do not depend on the video name any more (D-553).
SUBTITLE_STEM = '.pt-BR.2.crop-adjusted.sup'
DERIVED = {
    # Original subtitle files saved beside the video (D-554): the video's name without its ending, then the language and the subtitle ending.
    'subtitles': {'file': (), 'stem': (SUBTITLE_STEM,)},
    # Timed-data sidecar.
    'data': {'file': (), 'stem': (' - data.m2ts',)},
    # A library package: the Video Station file, the NFO and the subtitle files (the pictures and manifest have plain names, D-553).
    'package': {'file': ('.vsmeta',), 'stem': ('.nfo', SUBTITLE_STEM)},
    # The .meedyameta file beside a saved file: the name without the ending plus .meedyameta (D-248, spec 4.1, #408). Not part of 'package',
    # because the app's own table (OutputName.swift) is checked against the same cases and that file is not changed here.
    'meedyameta': {'file': (), 'stem': ('.meedyameta',)},
}


# Build a comparison key so two names that a case-insensitive drive treats as the same file get the same key.
# Input: a file name. Output: the name in Unicode NFC form, case-folded, and normalised again (casefolding can create
# characters that need re-normalising). Used by clashes().
def key(name):
    """Two names with the same key are the same file on a drive that ignores capitals and Unicode normalisation."""
    # Normalise, casefold (a stronger lower-case that also handles letters like the German sharp s), then normalise again.
    return unicodedata.normalize('NFC', unicodedata.normalize('NFC', name).casefold())


# List a name and the extra names that would be written beside it. Inputs: name; derived (kinds from DERIVED, such as
# ("subtitles",)). Output: a list starting with name itself. Raises KeyError for an unknown kind.
def derived_names(name, derived=()):
    """The name itself and every name made from it."""
    # The name without its extension (splitext keeps a leading dot as part of the name, so ".hidden" has no extension).
    stem = os.path.splitext(name)[0]
    # The name itself is always first.
    names = [name]
    # Each requested kind of sidecar.
    for kind in derived:
        # Suffixes added after the whole name (including its extension).
        names += [name + suffix for suffix in DERIVED[kind]['file']]
        # Suffixes that replace the extension.
        names += [stem + suffix for suffix in DERIVED[kind]['stem']]
    # All the names.
    return names


# Size of a name in bytes as the file system stores it. os.fsencode uses the file system encoding (UTF-8 on macOS) and raises UnicodeError for text it cannot encode.
def _size(text):
    # Byte length, not character count.
    return len(os.fsencode(text))


# Check one file name. Inputs: name (the whole name with extension); folder (where it will be written, for the path
# length test); derived (sidecar kinds to count); fat (True when the volume is FAT or exFAT). Output: (errors, warnings), two
# lists of plain-English sentences. Errors must stop the job; warnings are shown only. Nothing is written or read.
def problems(name, folder='/', derived=(), fat=False):
    """(errors, warnings) for a whole file name, extension included, to be written in folder."""
    # Result lists.
    errors, warnings = [], []
    # The name without its extension.
    stem = os.path.splitext(name)[0]
    # Empty, only spaces, or the names for the current and parent folder.
    if not stem.strip() or name in ('.', '..'):
        # Say what to do.
        errors.append('Type a file name.')
    # macOS file names cannot hold a slash (the path separator), a colon (the old Mac separator, shown as a slash in Finder) or a null character.
    if '/' in name or ':' in name or '\0' in name:
        # Say so.
        errors.append('A file name cannot contain "/", ":" or a null character.')
    # Control characters: codes 0-31 and 127 (delete). Null is removed first because it has its own message.
    if any(ord(character) < 32 or ord(character) == 127 for character in name.replace('\0', '')):
        # Say so.
        errors.append('A file name cannot contain control characters such as a tab or a line break.')
    # _size can raise UnicodeError for text that cannot be encoded (for example a lone surrogate).
    try:
        # The longest of the name and its sidecar names, by bytes; if it fits, they all do.
        longest = max(derived_names(name, derived), key=_size)
        # Too long for one name.
        if _size(longest) > NAME_BYTES:
            # When the long one is a sidecar, name its ending so the person knows why.
            more = '' if longest == name else f' (counting the file saved beside it, "…{longest[len(stem):]}")'
            # Say how long and what the limit is.
            errors.append(f'The name is too long: {_size(longest)} bytes{more}, and a file name holds at most '
                          f'{NAME_BYTES}. Shorten it.')
        # The whole path (folder plus name) must also fit.
        elif _size(os.path.join(str(folder), longest)) > PATH_BYTES:
            # Say so.
            errors.append(f'The folder and name together are longer than {PATH_BYTES} bytes. Shorten the name or '
                          'choose a folder higher up.')
    # The name has text that cannot be stored.
    except UnicodeError:
        # Say so.
        errors.append('The name holds characters that cannot be stored.')
    # Extra rules for FAT and exFAT volumes.
    if fat:
        # The characters of the name that FAT refuses, listed in a stable order.
        found = sorted(set(name) & set(FAT_CHARACTERS))
        # Any were present.
        if found:
            # Name them.
            errors.append(f'This drive (FAT or exFAT) cannot keep {" ".join(found)} in a file name.')
        # FAT and exFAT cannot keep a name that ends in a dot or a space (Windows-style rule).
        if name.endswith(('.', ' ')) or stem.endswith(('.', ' ')):
            # Say so.
            errors.append('This drive (FAT or exFAT) cannot keep a name that ends in a dot or a space.')
        # The part before the first dot, without trailing spaces, is checked against the reserved device names, case-insensitively.
        if name.split('.')[0].rstrip(' ').upper() in FAT_RESERVED:
            # Say so.
            errors.append(f'"{name.split(".")[0]}" is a reserved name on this drive (FAT or exFAT).')
    # A leading dot hides the file in Finder; only warn if the name is otherwise fine.
    if name.startswith('.') and not errors:
        # Say so.
        warnings.append('A name that starts with a dot is hidden in Finder.')
    # Both lists, possibly empty.
    return errors, warnings


# Find an existing entry with the same file name, ignoring capitals and Unicode form. Inputs: folder, name. Output: the
# existing entry's name, or None when nothing clashes or the folder cannot be listed. Side effect: lists the folder.
def clashes(folder, name):
    """The entry of folder that is the same file name as `name`, or None. A folder that cannot be listed has none;
    publishing still never replaces anything (D-086)."""
    # The comparison key of the wanted name.
    wanted = key(name)
    # Listing may fail (missing folder, no permission).
    try:
        # scandir lists lazily; the with-statement closes it.
        with os.scandir(folder) as entries:
            # The first entry whose key matches, or None. next(generator, default) stops at the first hit.
            return next((entry.name for entry in entries if key(entry.name) == wanted), None)
    # Cannot list: report no clash. Publishing never replaces an existing file anyway (D-086).
    except OSError:
        # No clash found.
        return None


# A minimal copy of the macOS "struct statfs" (from sys/mount.h), only as large and as shaped as needed to read the file
# system type name. 72 bytes of earlier fields come first, then f_fstypename (16 characters), then padding.
# NOTE: the layout is hand-written to match the 64-bit-inode version of statfs on macOS; a change in the system structure would
# misread the name (the code then returns a name that matches nothing, so FAT rules would not apply).
class _Statfs(ctypes.Structure):
    # ctypes field list: name and C type for each part, in memory order.
    _fields_ = [('head', ctypes.c_uint8 * 72), ('f_fstypename', ctypes.c_char * 16), ('rest', ctypes.c_uint8 * 4096)]


# Ask macOS which file system holds a folder. Input: folder. Output: a name such as "apfs", "exfat" or "msdos" (FAT), or ""
# when it cannot be read. Side effect: a system call. Never raises for ordinary failures.
def filesystem_type(folder):
    """The macOS name of the file system holding folder ('apfs', 'exfat', 'msdos'), or '' where it cannot be read."""
    # Any problem finding or calling the function gives "" (unknown).
    try:
        # CDLL(None) means the C library already loaded in this process; use_errno records errors.
        library = ctypes.CDLL(None, use_errno=True)
        # Prefer the 64-bit-inode variant statfs$INODE64 when the C library has it (the structure above matches that variant);
    # otherwise use plain statfs.
        function = getattr(library, 'statfs$INODE64', None) or library.statfs
        # An empty structure for the system to fill.
        found = _Statfs()
        # Call statfs(path, &found). It returns 0 on success, so a non-zero result means failure.
        if function(os.fsencode(str(folder)), ctypes.byref(found)):
            # Unknown.
            return ''
        # The type name bytes up to the null, as text.
        return found.f_fstypename.decode(errors='replace')
    # AttributeError: neither function exists; ValueError: a path with a null byte.
    except (OSError, AttributeError, ValueError):
        # Unknown.
        return ''


# Refuse an unusable output name, in words. Inputs: destination (full path of the file about to be written); derived
# (sidecar kinds). Output: none. Raises ValueError with a plain sentence when the name breaks a rule for the drive it is on,
# or when something with the same name (ignoring capitals) already exists. Nothing is ever replaced.
def check_output(destination, derived=()):
    """Refuse, in words, a destination whose name this drive cannot keep or that is already taken."""
    # Accept strings or Paths.
    destination = Path(destination)
    # Only errors matter here; warnings are for the window. Whether the drive is FAT or exFAT decides the extra rules.
    errors, _ = problems(destination.name, destination.parent, derived,
                         filesystem_type(destination.parent) in FAT_TYPES)
    # Any rule broken.
    if errors:
        # Join the reasons into one message.
        raise ValueError(f'The output name "{destination.name}" cannot be used. ' + ' '.join(errors))
    # Walrus operator (Python 3.8+): assigns and tests in one step. taken is the clashing name or None.
    if (taken := clashes(destination.parent, destination.name)) is not None:
        # Report the existing name, which may differ in capitals.
        raise ValueError(f'"{taken}" already exists in that folder. Choose another name. Nothing is replaced.')
