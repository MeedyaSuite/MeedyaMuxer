# Ask Apple's frameworks what they decode from a generated file.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Build tools/applecheck.swift once into a temporary folder and run it. Skipped when swiftc is missing."""
from array import array
import atexit
from pathlib import Path
import shutil
import subprocess
import tempfile

SOURCE = Path(__file__).resolve().parents[1] / 'tools' / 'applecheck.swift'
SWIFTC = shutil.which('swiftc')
_built = []


def tool():
    if not _built:
        folder = tempfile.TemporaryDirectory(prefix='applecheck-')
        atexit.register(folder.cleanup)
        binary = Path(folder.name, 'applecheck')
        result = subprocess.run((SWIFTC, '-parse-as-library', '-O', '-module-cache-path', str(Path(folder.name, 'cache')),
                                 str(SOURCE), '-o', str(binary)), capture_output=True, text=True)
        if result.returncode:
            raise RuntimeError(f'applecheck.swift did not build: {result.stderr}')
        _built.append((folder, binary))
    return _built[0][1]


def decode(path, rate=None):
    """Decode a file with AVFoundation. Returns (pictures as (time, md5, brightness md5), sound placed by time)."""
    with tempfile.TemporaryDirectory() as folder:
        prefix = Path(folder, 'dump')
        result = subprocess.run((str(tool()), str(path), str(prefix)), capture_output=True, text=True)
        if result.returncode:
            raise RuntimeError(f'AVFoundation could not decode {Path(path).name}: {result.stderr.strip()}')
        frames_file, sound_file = Path(f'{prefix}.frames'), Path(f'{prefix}.pcm')
        pictures = [(float(time), whole, brightness) for time, whole, brightness in
                    (line.split() for line in frames_file.read_text().splitlines())] if frames_file.is_file() else []
        sound = array('h')
        if rate and sound_file.is_file():
            raw = array('h', sound_file.read_bytes())
            position = 0
            for line in Path(f'{prefix}.blocks').read_text().splitlines():
                time, count = line.split()
                start, count = round(float(time) * rate), int(count)
                if start + count > len(sound):
                    sound.extend(array('h', bytes(2 * (start + count - len(sound)))))
                for offset in range(count):
                    if start + offset >= 0:
                        sound[start + offset] = raw[position + offset]
                position += count
    return pictures, sound
