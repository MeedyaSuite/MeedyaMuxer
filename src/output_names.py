# The rules for the name of an output file, the same as the app's (OutputName.swift, D-143).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""The worker's copy of the output name rules (#306).

The app checks a name before it queues a job; the worker checks it again, because a job can reach it another way.
tests/output_name_cases.json is one table that both are run against.
"""
import ctypes
import os
from pathlib import Path
import unicodedata

# macOS limits: a name on APFS and a whole path, in UTF-8 bytes.
NAME_BYTES = 255
PATH_BYTES = 1024
# FAT and exFAT, as macOS names them.
FAT_TYPES = ('msdos', 'exfat')
FAT_CHARACTERS = '\\*?"<>|'
FAT_RESERVED = {'CON', 'PRN', 'AUX', 'NUL'} | {f'{kind}{number}' for kind in ('COM', 'LPT') for number in range(1, 10)}
# What can be written beside an output under a name made from it. 'file' names are added to the whole file name,
# 'stem' names to the name without its extension.
DERIVED = {
    'subtitles': {'file': ('.subtitles',), 'stem': ()},
    'data': {'file': (), 'stem': (' - data.m2ts',)},
    'package': {'file': ('.subtitles', '.vsmeta'), 'stem': ('.manifest.json', '-fanart.jpg', '-poster.jpg')},
    # The .meedyameta file beside a saved file: the name without the ending plus .meedyameta (D-248, spec 4.1, #408). Not part of 'package',
    # because the app's own table (OutputName.swift) is checked against the same cases and that file is not changed here.
    'meedyameta': {'file': (), 'stem': ('.meedyameta',)},
}


def key(name):
    """Two names with the same key are the same file on a drive that ignores capitals and Unicode normalisation."""
    return unicodedata.normalize('NFC', unicodedata.normalize('NFC', name).casefold())


def derived_names(name, derived=()):
    """The name itself and every name made from it."""
    stem = os.path.splitext(name)[0]
    names = [name]
    for kind in derived:
        names += [name + suffix for suffix in DERIVED[kind]['file']]
        names += [stem + suffix for suffix in DERIVED[kind]['stem']]
    return names


def _size(text):
    return len(os.fsencode(text))


def problems(name, folder='/', derived=(), fat=False):
    """(errors, warnings) for a whole file name, extension included, to be written in folder."""
    errors, warnings = [], []
    stem = os.path.splitext(name)[0]
    if not stem.strip() or name in ('.', '..'):
        errors.append('Type a file name.')
    if '/' in name or ':' in name or '\0' in name:
        errors.append('A file name cannot contain "/", ":" or a null character.')
    if any(ord(character) < 32 or ord(character) == 127 for character in name.replace('\0', '')):
        errors.append('A file name cannot contain control characters such as a tab or a line break.')
    try:
        longest = max(derived_names(name, derived), key=_size)
        if _size(longest) > NAME_BYTES:
            more = '' if longest == name else f' (counting the file saved beside it, "…{longest[len(stem):]}")'
            errors.append(f'The name is too long: {_size(longest)} bytes{more}, and a file name holds at most '
                          f'{NAME_BYTES}. Shorten it.')
        elif _size(os.path.join(str(folder), longest)) > PATH_BYTES:
            errors.append(f'The folder and name together are longer than {PATH_BYTES} bytes. Shorten the name or '
                          'choose a folder higher up.')
    except UnicodeError:
        errors.append('The name holds characters that cannot be stored.')
    if fat:
        found = sorted(set(name) & set(FAT_CHARACTERS))
        if found:
            errors.append(f'This drive (FAT or exFAT) cannot keep {" ".join(found)} in a file name.')
        if name.endswith(('.', ' ')) or stem.endswith(('.', ' ')):
            errors.append('This drive (FAT or exFAT) cannot keep a name that ends in a dot or a space.')
        if name.split('.')[0].rstrip(' ').upper() in FAT_RESERVED:
            errors.append(f'"{name.split(".")[0]}" is a reserved name on this drive (FAT or exFAT).')
    if name.startswith('.') and not errors:
        warnings.append('A name that starts with a dot is hidden in Finder.')
    return errors, warnings


def clashes(folder, name):
    """The entry of folder that is the same file name as `name`, or None. A folder that cannot be listed has none;
    publishing still never replaces anything (D-086)."""
    wanted = key(name)
    try:
        with os.scandir(folder) as entries:
            return next((entry.name for entry in entries if key(entry.name) == wanted), None)
    except OSError:
        return None


class _Statfs(ctypes.Structure):
    _fields_ = [('head', ctypes.c_uint8 * 72), ('f_fstypename', ctypes.c_char * 16), ('rest', ctypes.c_uint8 * 4096)]


def filesystem_type(folder):
    """The macOS name of the file system holding folder ('apfs', 'exfat', 'msdos'), or '' where it cannot be read."""
    try:
        library = ctypes.CDLL(None, use_errno=True)
        function = getattr(library, 'statfs$INODE64', None) or library.statfs
        found = _Statfs()
        if function(os.fsencode(str(folder)), ctypes.byref(found)):
            return ''
        return found.f_fstypename.decode(errors='replace')
    except (OSError, AttributeError, ValueError):
        return ''


def check_output(destination, derived=()):
    """Refuse, in words, a destination whose name this drive cannot keep or that is already taken."""
    destination = Path(destination)
    errors, _ = problems(destination.name, destination.parent, derived,
                         filesystem_type(destination.parent) in FAT_TYPES)
    if errors:
        raise ValueError(f'The output name "{destination.name}" cannot be used. ' + ' '.join(errors))
    if (taken := clashes(destination.parent, destination.name)) is not None:
        raise ValueError(f'"{taken}" already exists in that folder. Choose another name. Nothing is replaced.')
