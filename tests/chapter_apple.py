# Ask Apple's reader which chapter languages and names a generated file holds (read only; nothing is played).
# Copyright © 2026 MWBM Partners. All rights reserved.
# Fit in the project: a test helper (not shipped). The chapter tests use it to
# compile tools/chapterlocales.swift once per run and ask Apple's own reader (AVFoundation) which chapter languages, names
# and pictures it sees in a file the app wrote. That is the proof that QuickTime Player and Finder would show the chapters.
# Callers should check available() first: without swiftc nothing here can run. Entry points: available(), chapters(),
# artwork().
import atexit
from pathlib import Path
import shutil
import subprocess
import tempfile

# The Swift source of the reader tool, found relative to this file (two levels up is the project root).
SOURCE = Path(__file__).resolve().parents[1] / 'tools' / 'chapterlocales.swift'
# Path to the Swift compiler, or None when it is not installed.
SWIFTC = shutil.which('swiftc')
# Cache of the built tool: filled on first use so the compile (slow) happens once per Python process.
_built = []


# Whether the tool can be built here. Output: True when swiftc was found. Tests use it to skip when it is not.
def available():
    return bool(SWIFTC)


# Builds the Swift reader the first time and returns the path of the binary. Side effects: makes a temporary folder that
# is removed when Python exits (atexit). Raises RuntimeError with the compiler's messages when the build fails.
def tool():
    # Empty list means not built yet.
    if not _built:
        # A private folder for the binary and the compiler's module cache.
        folder = tempfile.TemporaryDirectory(prefix='chapterlocales-')
        # atexit runs the cleanup when the Python process ends, so the folder lives as long as the tests do.
        atexit.register(folder.cleanup)
        # Where the compiled program will be written.
        binary = Path(folder.name, 'chapterlocales')
        # Compile with -O (optimised); -module-cache-path keeps the compiler's cache inside the temporary folder instead of the user's home.
        result = subprocess.run((SWIFTC, '-O', '-module-cache-path', str(Path(folder.name, 'cache')), str(SOURCE), '-o',
                                 str(binary)), capture_output=True, text=True)
        # Non-zero exit status means the compile failed.
        if result.returncode:
            raise RuntimeError(f'chapterlocales.swift did not build: {result.stderr}')
        # Keep the folder object too: if it were dropped, the folder would be deleted while the binary is still needed.
        _built.append((folder, binary))
    # Return the binary path (second item of the stored pair).
    return _built[0][1]


# Reads the chapters of a file through Apple's reader. Input: file path. Output: {locale: [(start seconds, title)]}.
# Side effects: runs the built tool as a child process. Raises RuntimeError if the tool fails; the 120 second limit makes a
# stalled reader fail the test (subprocess.TimeoutExpired) instead of hanging it.
def chapters(path):
    """{locale identifier: [(start seconds, name)]} as Apple's reader lists them."""
    result = subprocess.run((str(tool()), str(path)), capture_output=True, text=True, timeout=120)
    if result.returncode:
        raise RuntimeError(f'AVFoundation could not read {Path(path).name}: {result.stderr.strip()}')
    # Result built up per language.
    found = {}
    # The tool prints one line per chapter: locale, start seconds and title, separated by tabs.
    for line in result.stdout.splitlines():
        # split('\t', 2) splits at most twice, so a title that itself contains a tab stays whole.
        locale, start, title = line.split('\t', 2)
        # setdefault creates the list for a new language, then the chapter is appended in the order printed (time order).
        found.setdefault(locale, []).append((float(start), title))
    return found


# Reads the chapter pictures the same way. Input: file path. Output: {locale: [(title, (sha256, size))]}; a chapter with no
# picture gives (None, 0). Raises RuntimeError on failure, with the same time limit as chapters().
def artwork(path):
    """{locale identifier: [(title, (sha256 hex, size))]} of the chapter pictures Apple's reader returns, in time order.
    A chapter with no picture has (None, 0)."""
    # --artwork makes the tool add the picture's type, size and SHA-256 to each line.
    result = subprocess.run((str(tool()), '--artwork', str(path)), capture_output=True, text=True, timeout=120)
    if result.returncode:
        raise RuntimeError(f'AVFoundation could not read {Path(path).name}: {result.stderr.strip()}')
    # Result built up per language.
    found = {}
    # One output line per chapter.
    for line in result.stdout.splitlines():
        # Fields: locale, start (unused here), title, then optionally type, size and sha256; *picture collects whatever follows the title (empty if no picture).
        locale, _, title, *picture = line.split('\t')
        # With three picture fields use (sha256, size as int); with none, (None, 0). The index order is type [0], size [1], hash [2].
        found.setdefault(locale, []).append((title, (picture[2], int(picture[1])) if len(picture) == 3 else (None, 0)))
    return found
