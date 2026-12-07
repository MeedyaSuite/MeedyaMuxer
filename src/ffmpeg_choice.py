# Which FFmpeg is in use, which versions MeedyaMuxer has been tested with, and the notice for a newer one (D-200).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""FFmpeg is the person's own installed copy (usually from Homebrew), and Homebrew may update it at any time.

The app supports 9.0.x and later. The newest version its tests have been run against is NEWEST_TESTED, the one place
that number is kept: raise it only after the failing-module run of docs/plans/ffmpeg-91.md has passed on that version.
A newer FFmpeg is never refused: the app says so once, and every job is still checked and not saved if a check fails.
"""
import os
import re
import subprocess
from pathlib import Path

# A folder that holds the ffmpeg and ffprobe to use instead of the installed ones. For running the tests, or a
# person's own run, against a second FFmpeg build. Not set: the installed copy is used as always.
OVERRIDE_VARIABLE = 'MEEDYA_FFMPEG_DIR'
OLDEST_SUPPORTED = (9, 0)
NEWEST_TESTED = (9, 1)
PROGRAMS = ('ffmpeg', 'ffprobe', 'qt-faststart')
_versions = {}


def override_directory():
    """The folder named by MEEDYA_FFMPEG_DIR when it is a folder, else None."""
    value = os.environ.get(OVERRIDE_VARIABLE, '').strip()
    return value if value and Path(value).is_dir() else None


def parse_version(text):
    """(major, minor, patch) from the first line of `ffmpeg -version` ("ffmpeg version 9.1 ...", "n9.0.2", "9.1.1-tessus"),
    or None for a build from the development branch ("N-12345-g...") or text that is not a version."""
    match = re.search(r'ffmpeg version \D?(\d+)\.(\d+)(?:\.(\d+))?', text or '')
    return (int(match[1]), int(match[2]), int(match[3] or 0)) if match else None


def installed_version(path):
    """The version of the ffmpeg at path, or None when it cannot be read. Read once for each path."""
    if path not in _versions:
        try:
            result = subprocess.run([path, '-hide_banner', '-version'], capture_output=True, text=True, timeout=30,
                                    stdin=subprocess.DEVNULL)
            _versions[path] = (parse_version(result.stdout.splitlines()[0] if result.stdout else ''),
                               result.stdout.splitlines()[0] if result.stdout else '')
        except Exception:  # reading the version must never stop a job (for example a UnicodeDecodeError)
            _versions[path] = (None, '')
    return _versions[path][0]


def describe(path):
    """The lines that say which FFmpeg is in use and, when it is newer than the newest tested, the notice. A notice, not
    a block: the job goes on."""
    version = installed_version(path)
    if version is None:
        first = _versions[path][1] or 'its version could not be read'
        return [f'FFmpeg at {path}: {first}. Its version could not be recognised, so it has not been checked against '
                'the versions this app was tested with. Every job is still checked, and a job that fails its checks '
                'is not saved.']
    text = '.'.join(map(str, version if version[2] else version[:2]))
    lines = [f'FFmpeg {text} from {Path(path).parent} is in use.']
    if version[:2] < OLDEST_SUPPORTED:
        lines.append(f'FFmpeg {text} is older than {".".join(map(str, OLDEST_SUPPORTED))}, the oldest this app supports. '
                     'Update FFmpeg (brew upgrade ffmpeg-full). Every job is still checked.')
    elif version[:2] > NEWEST_TESTED:
        lines.append(f'FFmpeg {text} has not been tested with this version of MeedyaMuxer (the newest tested is '
                     f'{".".join(map(str, NEWEST_TESTED))}). Every job is still checked, and a job that fails its '
                     'checks is not saved.')
    return lines
