# Ask Apple's reader which chapter languages and names a generated file holds (read only; nothing is played).
# Copyright © 2026 MWBM Partners. All rights reserved.
import atexit
from pathlib import Path
import shutil
import subprocess
import tempfile

SOURCE = Path(__file__).resolve().parents[1] / 'tools' / 'chapterlocales.swift'
SWIFTC = shutil.which('swiftc')
_built = []


def available():
    return bool(SWIFTC)


def tool():
    if not _built:
        folder = tempfile.TemporaryDirectory(prefix='chapterlocales-')
        atexit.register(folder.cleanup)
        binary = Path(folder.name, 'chapterlocales')
        result = subprocess.run((SWIFTC, '-O', '-module-cache-path', str(Path(folder.name, 'cache')), str(SOURCE), '-o',
                                 str(binary)), capture_output=True, text=True)
        if result.returncode:
            raise RuntimeError(f'chapterlocales.swift did not build: {result.stderr}')
        _built.append((folder, binary))
    return _built[0][1]


def chapters(path):
    """{locale identifier: [(start seconds, name)]} as Apple's reader lists them."""
    result = subprocess.run((str(tool()), str(path)), capture_output=True, text=True, timeout=120)
    if result.returncode:
        raise RuntimeError(f'AVFoundation could not read {Path(path).name}: {result.stderr.strip()}')
    found = {}
    for line in result.stdout.splitlines():
        locale, start, title = line.split('\t', 2)
        found.setdefault(locale, []).append((float(start), title))
    return found


def artwork(path):
    """{locale identifier: [(title, (sha256 hex, size))]} of the chapter pictures Apple's reader returns, in time order.
    A chapter with no picture has (None, 0)."""
    result = subprocess.run((str(tool()), '--artwork', str(path)), capture_output=True, text=True, timeout=120)
    if result.returncode:
        raise RuntimeError(f'AVFoundation could not read {Path(path).name}: {result.stderr.strip()}')
    found = {}
    for line in result.stdout.splitlines():
        locale, _, title, *picture = line.split('\t')
        found.setdefault(locale, []).append((title, (picture[2], int(picture[1])) if len(picture) == 3 else (None, 0)))
    return found
