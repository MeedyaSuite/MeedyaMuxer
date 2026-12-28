# Which FFmpeg is in use, which versions MeedyaMuxer has been tested with, and the notice for a newer one (D-200).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""FFmpeg is the person's own installed copy (usually from Homebrew), and Homebrew may update it at any time.

The app supports 9.0.x and later. The newest version its tests have been run against is NEWEST_TESTED, the one place
that number is kept: raise it only after the failing-module run of docs/plans/ffmpeg-91.md has passed on that version.
A newer FFmpeg is never refused: the app says so once, and every job is still checked and not saved if a check fails.
"""
# How this file fits: src/engine/media_analysis.py asks override_directory() when it looks for ffmpeg, ffprobe or qt-faststart (so
# tests can point the app at a second FFmpeg build; see tools/test-with-ffmpeg.zsh), and src/engine/remux_helper.py calls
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


# ---- The automatic choice between the app's own FFmpeg and the installed one (D-432, D-433, D-434, issue #590) ----
# The setting "FFmpeg to use" reaches the worker as this environment variable: automatic (the default), bundled or installed.
CHOICE_VARIABLE = 'MEEDYA_FFMPEG_CHOICE'
# The three values the setting may have; anything else counts as automatic.
CHOICES = ('automatic', 'bundled', 'installed')
# The app's own public LGPL programs, inside the app's Contents/MacOS folder: program name -> file name there.
BUNDLED_NAMES = {'ffmpeg': 'ffmpeg-lgpl', 'ffprobe': 'ffprobe-lgpl'}
# The private Plus app's richer pair (FDK AAC, Opus, zscale, IAMF writer): used as the bundled side when BOTH programs are there (D-436).
PLUS_NAMES = {'ffmpeg': 'ffmpeg-fdk', 'ffprobe': 'ffprobe-fdk'}
# The installed copies are looked for in these folders, in this order (Homebrew's ffmpeg-full first), by every caller.
INSTALLED_DIRECTORIES = ('/opt/homebrew/opt/ffmpeg-full/bin', '/usr/local/opt/ffmpeg-full/bin', '/opt/homebrew/bin',
                         '/usr/local/bin', '/usr/bin', '/opt/homebrew/opt/ffmpeg/bin', '/usr/local/opt/ffmpeg/bin')
# The abilities read from a program: ability name -> (the ffmpeg list to read, the names that count in its name column).
ABILITIES = {'libfdk_aac': ('-encoders', ('libfdk_aac',)), 'libx265': ('-encoders', ('libx265',)),
             'libopus': ('-encoders', ('libopus',)), 'zscale': ('-filters', ('zscale',)), 'iamf': ('-muxers', ('iamf',)),
             'av1_software': ('-decoders', ('libdav1d', 'libaom-av1'))}
# The abilities that decide the general choice (D-434): the installed pair is used for ordinary jobs when it has any of these
# that the app's own pair lacks, because the app needs each of them (FDK AAC output, exact starts and re-compression, AV1 sources).
DECIDING = ('libfdk_aac', 'libx265', 'av1_software')
# What a feature needs from whichever side has it: exact HDR chapter pictures need zscale; creating IAMF needs the IAMF writer and Opus.
IAMF_NEEDS = ('iamf', 'libopus')
ZSCALE_NEEDS = ('zscale',)
# Cache: (path, modification time, size) -> frozenset of abilities, so each program is asked once while it is unchanged.
_abilities = {}
# Cache: (stamps of the programs, setting, needs) -> (side, plain line for the Run Log).
_decisions = {}
# The newest decision's line for the Run Log.
_last_line = ['']


# The folder holding the app's own tools (Contents/MacOS), a separate function so the tests can point it elsewhere.
def bundled_folder():
    """Contents/MacOS beside the app's Resources folder, where this script lives."""
    return Path(__file__).resolve().parent.parent / 'MacOS'


# Whether this app carries the private Plus pair: it counts only when BOTH ffmpeg-fdk and ffprobe-fdk are runnable files.
def plus_pair_present():
    """True when Contents/MacOS holds both ffmpeg-fdk and ffprobe-fdk (the private Plus build, D-436)."""
    folder = bundled_folder()
    return all((folder / name).is_file() and os.access(folder / name, os.X_OK) for name in PLUS_NAMES.values())


# The app's own copy of a program, or None. Input: 'ffmpeg' or 'ffprobe'. Only a runnable regular file counts.
# The Plus pair is the bundled side when both its programs are there (D-436); otherwise the public LGPL pair.
def bundled_path(name):
    """The path of the bundled program: ffmpeg-fdk / ffprobe-fdk in the Plus app, else ffmpeg-lgpl / ffprobe-lgpl, or None."""
    names = PLUS_NAMES if plus_pair_present() else BUNDLED_NAMES
    file = bundled_folder() / names.get(name, name + '-lgpl')
    return str(file) if file.is_file() and os.access(file, os.X_OK) else None


# The saved setting: automatic, bundled or installed (anything else, or nothing, is automatic).
def setting():
    """The value of MEEDYA_FFMPEG_CHOICE, lower-case, falling back to 'automatic'."""
    value = os.environ.get(CHOICE_VARIABLE, '').strip().lower()
    return value if value in CHOICES else 'automatic'


# The override folder for one program. ffmpeg and ffprobe count only when the folder holds BOTH, so the pair never splits.
def override_for(name):
    """The MEEDYA_FFMPEG_DIR folder when it may supply `name`, else None."""
    folder = override_directory() if name in PROGRAMS else None
    if folder and name in ('ffmpeg', 'ffprobe') and not all(os.access(f'{folder}/{n}', os.X_OK) for n in ('ffmpeg', 'ffprobe')):
        return None
    return folder


# A file's identity: where it is, when it changed and how big it is (None when it cannot be read).
def _stamp(path):
    try:
        info = os.stat(path)
        return (path, info.st_mtime_ns, info.st_size)
    except (OSError, TypeError):
        return None


# Which of the compared abilities the ffmpeg at `path` has. Input: path. Output: a frozenset of ability names (empty when
# it cannot be run). Side effects: runs `path -hide_banner -encoders` (and -filters, -muxers, -decoders) once per file version.
def abilities(path):
    """The abilities (see ABILITIES) that the ffmpeg at path has."""
    key = _stamp(path)
    if key is None:
        return frozenset()
    if key not in _abilities:
        found = set()
        lists = {}
        for ability, (option, words) in ABILITIES.items():
            if option not in lists:
                try:
                    done = subprocess.run([path, '-hide_banner', option], capture_output=True, text=True, timeout=60,
                                          stdin=subprocess.DEVNULL)
                    lists[option] = done.stdout
                except Exception:  # an unrunnable program simply has no abilities
                    lists[option] = ''
            # A listing line reads "flags name description"; match the name word exactly.
            if any(re.search(r'^\s*\S+\s+' + re.escape(word) + r'(\s|$)', lists[option], re.M) for word in words):
                found.add(ability)
        _abilities[key] = frozenset(found)
    return _abilities[key]


# The complete pair of one side: (ffmpeg, ffprobe) or None when either is missing. Never half a pair.
def _pair(side, find_installed):
    if side == 'bundled':
        pair = (bundled_path('ffmpeg'), bundled_path('ffprobe'))
    else:
        pair = (find_installed('ffmpeg'), find_installed('ffprobe'))
    return pair if all(pair) else None


# Words for a list of ability names, for the Run Log.
def _words(names):
    return ', '.join(sorted(names)) or 'none of those'


# Decide the side. Input: the two complete pairs (or None), the setting, and what the feature needs (empty for general jobs).
# Output: (side, line): side is 'installed' or 'bundled'; line is one plain sentence saying which, why and which ability
# decided it. Pure apart from running abilities(), so the tests can feed it fake programs.
def decide(installed, bundled, choice, needs=()):
    """The side to use and the Run Log sentence that says why (D-434)."""
    if not installed and not bundled:
        return 'installed', 'No complete FFmpeg and FFprobe pair was found.'
    mine = abilities(installed[0]) if installed else frozenset()
    theirs = abilities(bundled[0]) if bundled else frozenset()
    facts = f' (installed: {_words(mine)}; inside the app: {_words(theirs)})'
    # Only one complete pair exists: that one, with a note when the person forced the other.
    if not bundled:
        note = ' The bundled FFmpeg you chose is not complete in this build, so the installed one is used.' if choice == 'bundled' else ''
        return 'installed', 'Using the installed FFmpeg (this build carries no complete FFmpeg of its own).' + note + facts
    if not installed:
        note = ' The installed FFmpeg you chose is missing or incomplete, so the one inside the app is used.' if choice == 'installed' else ''
        return 'bundled', 'Using the FFmpeg inside the app (no complete installed FFmpeg was found).' + note + facts
    if choice == 'bundled':
        side, line = 'bundled', 'Using the FFmpeg inside the app, as chosen in Settings.'
    elif choice == 'installed':
        side, line = 'installed', 'Using the installed FFmpeg, as chosen in Settings.'
    else:
        extra = [name for name in DECIDING if name in mine and name not in theirs]
        if extra:
            side, line = 'installed', f'Using the installed FFmpeg because it has {_words(extra)}, which the one inside the app lacks.'
        else:
            side, line = 'bundled', 'Using the FFmpeg inside the app because the installed one has no FDK AAC, x265 or software AV1 decoding that it lacks.'
    # A feature that needs an ability the chosen side lacks uses the other side when that has it (never a half-and-half mix).
    wanted = set(needs)
    have = mine if side == 'installed' else theirs
    other_side = 'bundled' if side == 'installed' else 'installed'
    other_have = theirs if side == 'installed' else mine
    if wanted and not wanted <= have and wanted <= other_have:
        label = 'installed' if other_side == 'installed' else "app's own"
        return other_side, f'Using the {label} FFmpeg for this feature because it has {_words(wanted)}.' + facts
    return side, line + facts


# Pick the program path for `name`. Input: 'ffmpeg' or 'ffprobe', a function that finds the installed copy of any program by
# name (None when absent), and the abilities a feature needs (none for general jobs). Output: the path to run, or None when the
# chosen side lacks that program. ffmpeg and ffprobe always come from the same side, because the decision is made once for
# the complete pairs.
def pick(name, find_installed, needs=()):
    """The path of `name` from the chosen side (the automatic rule, or the Settings choice), or None."""
    choice = setting()
    installed, bundled = _pair('installed', find_installed), _pair('bundled', find_installed)
    key = (tuple(_stamp(p) for p in (installed or ())), tuple(_stamp(p) for p in (bundled or ())), choice, tuple(needs))
    if key not in _decisions:
        _decisions[key] = decide(installed, bundled, choice, needs)
    side, line = _decisions[key]
    _last_line[0] = line
    pair = bundled if side == 'bundled' else installed
    if pair:
        return pair[0] if name == 'ffmpeg' else pair[1]
    # Neither side is complete: give the installed program if there is one, else the bundled one, but never a mix with a pair.
    return find_installed(name) or bundled_path(name)


# The one plain Run Log line saying which side was used and why (empty before any program was picked).
def choice_line():
    """The sentence from the latest decision."""
    return _last_line[0]
