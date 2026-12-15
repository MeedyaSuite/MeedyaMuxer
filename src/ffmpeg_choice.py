# Which FFmpeg is in use, which versions MeedyaMuxer has been tested with, and the notice for a newer one (D-200).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""FFmpeg is the person's own installed copy (usually from Homebrew), and Homebrew may update it at any time.

The app supports 9.0.x and later. The newest version its tests have been run against is NEWEST_TESTED, the one place
that number is kept: raise it only after the failing-module run of docs/plans/ffmpeg-91.md has passed on that version.
A newer FFmpeg is never refused: the app says so once, and every job is still checked and not saved if a check fails.
"""
# How this file fits: src/media_analysis.py asks override_directory() when it looks for ffmpeg, ffprobe or qt-faststart (so
# tests can point the app at a second FFmpeg build; see tools/test-with-ffmpeg.zsh), and src/remux_helper.py calls
# describe() through report_ffmpeg_choice() at the start of a job to print which FFmpeg is in use. Nothing here ever
# blocks a job: an unreadable, older or newer FFmpeg only produces a notice (decision D-200, named in the first line).
# FFmpeg command-line documentation: https://ffmpeg.org/ffmpeg.html
# os: environment variables and the path check; re: pull the version out of the banner; subprocess: run `ffmpeg -version`;
# pathlib.Path: folder checks and the folder name shown in the notice.
import os
# re: regular expressions, used to read the version number.
import re
# subprocess: runs the program with -version.
import subprocess
# Path: folder test and the folder name in the notice.
from pathlib import Path

# A folder that holds the ffmpeg and ffprobe to use instead of the installed ones. For running the tests, or a
# person's own run, against a second FFmpeg build. Not set: the installed copy is used as always.
# The environment variable that names the override folder (its value is read in override_directory below).
OVERRIDE_VARIABLE = 'MEEDYA_FFMPEG_DIR'
# Oldest (major, minor) FFmpeg this app supports; anything lower gets a 'please update' notice.
OLDEST_SUPPORTED = (9, 0)
# Newest (major, minor) FFmpeg whose tests have passed; anything higher gets a 'not tested' notice. The one place this number is kept.
NEWEST_TESTED = (9, 1)
# The programs that may be taken from the override folder instead of the installed copy.
PROGRAMS = ('ffmpeg', 'ffprobe', 'qt-faststart')
# Cache for installed_version(): path -> (parsed version or None, first line of the banner). Filled on first use so each ffmpeg is run once.
_versions = {}


# Read MEEDYA_FFMPEG_DIR. Input: the environment. Output: the folder path text when the variable is set and names an
# existing folder, else None (so a typo in the variable falls back to the installed FFmpeg instead of breaking jobs).
# Side effects: none.
def override_directory():
    """The folder named by MEEDYA_FFMPEG_DIR when it is a folder, else None."""
    # Read the variable (empty text when unset) and trim surrounding spaces and newlines.
    value = os.environ.get(OVERRIDE_VARIABLE, '').strip()
    # Return the value only when it is non-empty and an existing folder; a conditional expression gives None otherwise.
    return value if value and Path(value).is_dir() else None


# Pull the FFmpeg version out of the first line of `ffmpeg -version`. Input: that text (None or empty allowed).
# Output: a (major, minor, patch) tuple of ints, patch 0 when absent, or None when no number is found (a build from the
# development branch reads "N-12345-g...", which has no number to compare). A letter before the number ("n9.0.2") is skipped.
def parse_version(text):
    """(major, minor, patch) from the first line of `ffmpeg -version` ("ffmpeg version 9.1 ...", "n9.0.2", "9.1.1-tessus"),
    or None for a build from the development branch ("N-12345-g...") or text that is not a version."""
    # Search for 'ffmpeg version', an optional one-character non-digit prefix such as n, then major.minor and an optional .patch; `text or ''` makes None safe.
    match = re.search(r'ffmpeg version \D?(\d+)\.(\d+)(?:\.(\d+))?', text or '')
    # Build the tuple from the three captured groups (a missing patch counts as 0), else None.
    return (int(match[1]), int(match[2]), int(match[3] or 0)) if match else None


# Find out which FFmpeg lives at `path`. Input: path of the ffmpeg program. Output: its (major, minor, patch) tuple or
# None. Side effects: runs `path -hide_banner -version` once per path (30 second limit, no standard input) and caches the
# result in _versions, together with the banner's first line which describe() shows when the version cannot be parsed.
# Errors never escape: any failure caches (None, '').
def installed_version(path):
    """The version of the ffmpeg at path, or None when it cannot be read. Read once for each path."""
    # Only run the program the first time this path is asked about.
    if path not in _versions:
        # Guard the run so a missing, broken or slow ffmpeg cannot stop a job.
        try:
            # Run it and capture text output; stdin is closed so it can never wait for input, and the 30 second timeout kills a hang.
            result = subprocess.run([path, '-hide_banner', '-version'], capture_output=True, text=True, timeout=30,
                                    stdin=subprocess.DEVNULL)
            # Store (parsed version, banner first line); both use the first line of standard output, or '' when there was no output.
            _versions[path] = (parse_version(result.stdout.splitlines()[0] if result.stdout else ''),
                               result.stdout.splitlines()[0] if result.stdout else '')
        except Exception:  # reading the version must never stop a job (for example a UnicodeDecodeError)
            # Store 'unknown' for this path.
            _versions[path] = (None, '')
    # Return just the parsed version (the first item of the cached pair).
    return _versions[path][0]


# Build the notice lines about the FFmpeg at `path`. Input: its path. Output: a list of one to two lines of plain text for
# the progress log (no side effects beyond running installed_version): which FFmpeg is in use, plus a notice when it is
# older than OLDEST_SUPPORTED, newer than NEWEST_TESTED, or its version could not be recognised. It never blocks a job
# (decision D-200: a newer FFmpeg is never refused; every job's own checks still decide whether the result is saved).
def describe(path):
    """The lines that say which FFmpeg is in use and, when it is newer than the newest tested, the notice. A notice, not
    a block: the job goes on."""
    # The parsed version, or None.
    version = installed_version(path)
    # Version unreadable or unrecognised (for example a development build): say so, without refusing.
    if version is None:
        # The banner text to quote, or a stock phrase when there was none (the cache entry always exists after installed_version).
        first = _versions[path][1] or 'its version could not be read'
        # Return one line explaining the notice; the adjacent string literals are joined into one sentence.
        return [f'FFmpeg at {path}: {first}. Its version could not be recognised, so it has not been checked against '
                'the versions this app was tested with. Every job is still checked, and a job that fails its checks '
                'is not saved.']
    # Show the patch number only when it is not zero (9.1 rather than 9.1.0): map(str, ...) turns the numbers to text and '.'.join glues them.
    text = '.'.join(map(str, version if version[2] else version[:2]))
    # First line: which FFmpeg and from which folder.
    lines = [f'FFmpeg {text} from {Path(path).parent} is in use.']
    # Compare (major, minor) tuples: older than the oldest supported version.
    if version[:2] < OLDEST_SUPPORTED:
        # Add the 'older than supported' notice with the upgrade command.
        lines.append(f'FFmpeg {text} is older than {".".join(map(str, OLDEST_SUPPORTED))}, the oldest this app supports. '
                     'Update FFmpeg (brew upgrade ffmpeg-full). Every job is still checked.')
    # Newer than the newest tested version.
    elif version[:2] > NEWEST_TESTED:
        # Add the 'not tested with this MeedyaMuxer' notice (the job still runs, and still has to pass its checks).
        lines.append(f'FFmpeg {text} has not been tested with this version of MeedyaMuxer (the newest tested is '
                     f'{".".join(map(str, NEWEST_TESTED))}). Every job is still checked, and a job that fails its '
                     'checks is not saved.')
    # Return the one or two lines.
    return lines


# ---- The automatic choice between the app's own FFmpeg and the installed one (D-432, issue #590) ----
# The setting "FFmpeg to use" reaches the worker as this environment variable: automatic (the default), bundled or installed.
CHOICE_VARIABLE = 'MEEDYA_FFMPEG_CHOICE'
# The three values the setting may have; anything else counts as automatic.
CHOICES = ('automatic', 'bundled', 'installed')
# The app's own LGPL programs, inside the app's Contents/MacOS folder: program name -> file name there.
BUNDLED_NAMES = {'ffmpeg': 'ffmpeg-lgpl', 'ffprobe': 'ffprobe-lgpl'}
# The abilities compared: ability name -> (the ffmpeg list to read, the word to look for in the list's name column).
ABILITIES = {'libfdk_aac': ('-encoders', 'libfdk_aac'), 'libopus': ('-encoders', 'libopus'),
             'zscale': ('-filters', 'zscale'), 'iamf': ('-muxers', 'iamf')}
# Cache: (path, modification time, size) -> frozenset of abilities, so each program is asked once while it is unchanged.
_abilities = {}
# Cache: (installed ffmpeg path, bundled ffmpeg path, setting) -> (side, plain line for the Run Log).
_decisions = {}
# The newest decision made, for the Run Log line.
_last_line = ['']


# The folder holding the app's own tools (Contents/MacOS), a separate function so the tests can point it elsewhere.
def bundled_folder():
    """Contents/MacOS beside the app's Resources folder, where this script lives."""
    return Path(__file__).resolve().parent.parent / 'MacOS'


# The app's own copy of a program, or None. Input: 'ffmpeg' or 'ffprobe'. Only a runnable regular file counts.
def bundled_path(name):
    """The path of the bundled ffmpeg-lgpl / ffprobe-lgpl, or None when the build carries none."""
    file = bundled_folder() / BUNDLED_NAMES.get(name, name + '-lgpl')
    return str(file) if file.is_file() and os.access(file, os.X_OK) else None


# The saved setting: automatic, bundled or installed (anything else, or nothing, is automatic).
def setting():
    """The value of MEEDYA_FFMPEG_CHOICE, lower-case, falling back to 'automatic'."""
    value = os.environ.get(CHOICE_VARIABLE, '').strip().lower()
    return value if value in CHOICES else 'automatic'


# Which of the compared abilities the ffmpeg at `path` has. Input: path. Output: a frozenset of ability names (empty when
# it cannot be run). Side effects: runs `path -hide_banner -encoders`, `-filters` and `-muxers` once per file version.
def abilities(path):
    """The abilities (libfdk_aac, libopus, zscale, iamf) that the ffmpeg at path has."""
    # A file's identity: where it is, when it changed and how big it is, so a replaced program is asked again.
    try:
        info = os.stat(path)
        key = (path, info.st_mtime_ns, info.st_size)
    except OSError:
        return frozenset()
    if key not in _abilities:
        found = set()
        # One run per list; the three lists are read at most once each.
        lists = {}
        for ability, (option, word) in ABILITIES.items():
            if option not in lists:
                try:
                    done = subprocess.run([path, '-hide_banner', option], capture_output=True, text=True, timeout=60,
                                          stdin=subprocess.DEVNULL)
                    lists[option] = done.stdout
                except Exception:  # an unrunnable program simply has no abilities
                    lists[option] = ''
            # A listing line reads "flags name description"; match the name word exactly.
            if re.search(r'^\s*\S+\s+' + re.escape(word) + r'(\s|$)', lists[option], re.M):
                found.add(ability)
        _abilities[key] = frozenset(found)
    return _abilities[key]


# Decide the side from the two ffmpeg programs. Input: installed path (or None), bundled path (or None), the setting.
# Output: (side, line): side is 'installed' or 'bundled'; line is one plain sentence saying which and why. Pure apart from
# running abilities(), so the tests can feed it fake programs.
def decide(installed, bundled, choice):
    """The side to use and the Run Log sentence that says why (D-432)."""
    if not installed and not bundled:
        return 'installed', 'No FFmpeg was found.'
    # Only one of them exists: that one, with a note if the person forced the other.
    if not bundled:
        note = ' The bundled FFmpeg you chose is not in this build, so the installed one is used.' if choice == 'bundled' else ''
        return 'installed', "Using the installed FFmpeg (this build carries none of its own)." + note
    if not installed:
        note = ' The installed FFmpeg you chose was not found, so the one inside the app is used.' if choice == 'installed' else ''
        return 'bundled', "Using the FFmpeg inside the app (no installed FFmpeg was found)." + note
    if choice == 'bundled':
        return 'bundled', 'Using the FFmpeg inside the app, as chosen in Settings.'
    if choice == 'installed':
        return 'installed', 'Using the installed FFmpeg, as chosen in Settings.'
    mine, theirs = abilities(installed), abilities(bundled)
    # The installed one wins only when it can do everything the bundled one can and at least one thing more.
    if mine >= theirs and len(mine) > len(theirs):
        extra = ', '.join(sorted(mine - theirs))
        return 'installed', f'Using the installed FFmpeg because it can do more than the one inside the app ({extra}).'
    return 'bundled', 'Using the FFmpeg inside the app because the installed one can do nothing more.'


# Pick the program path for `name`. Input: 'ffmpeg' or 'ffprobe' and a function that finds the installed copy of any
# program by name (returning None when absent). Output: the path to run, or None when neither side has it. ffmpeg and
# ffprobe always come from the same side because the decision is made once from the ffmpeg pair.
def pick(name, find_installed):
    """The path of `name` from the chosen side (the automatic rule, or the Settings choice), or None."""
    choice = setting()
    installed_ffmpeg = find_installed('ffmpeg')
    installed_name = find_installed(name)
    # The bundled side counts only when both of its programs are present, so the pair never splits.
    bundled_ffmpeg = bundled_path('ffmpeg') if bundled_path('ffprobe') else None
    key = (installed_ffmpeg, bundled_ffmpeg, choice)
    if key not in _decisions:
        _decisions[key] = decide(installed_ffmpeg, bundled_ffmpeg, choice)
    side, line = _decisions[key]
    _last_line[0] = line
    if side == 'bundled' and bundled_ffmpeg:
        return bundled_path(name) or installed_name
    # The installed side; if its own copy of this one program is missing, the bundled one fills in.
    return installed_name or (bundled_path(name) if bundled_ffmpeg else None)


# The one plain Run Log line saying which side was used and why (empty before any program was picked).
def choice_line():
    """The sentence from the latest decision."""
    return _last_line[0]
