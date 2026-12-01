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


def decode(path, rate=None, track=0):
    """Decode a file with AVFoundation. Returns (pictures as (time, md5, brightness md5), sound placed by time).
    track picks the sound track, counted from 0."""
    with tempfile.TemporaryDirectory() as folder:
        prefix = Path(folder, 'dump')
        # Apple's reader can stall (E17 h), which must fail a test rather than hang it.
        result = subprocess.run((str(tool()), str(path), str(prefix), str(track)), capture_output=True, text=True,
                                timeout=120)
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


def chapters(path):
    """The chapters AVFoundation reads, as [(start, end, name)] in seconds."""
    with tempfile.TemporaryDirectory() as folder:
        prefix = Path(folder, 'dump')
        result = subprocess.run((str(tool()), str(path), str(prefix)), capture_output=True, text=True)
        if result.returncode:
            raise RuntimeError(f'AVFoundation could not read {Path(path).name}: {result.stderr.strip()}')
        return [(float(start), float(end), name) for start, end, name in
                (line.split('\t', 2) for line in Path(f'{prefix}.chapters').read_text().splitlines())]


def tag(source, output):
    """A copy of a file carrying Apple's named camera tags, written by AVFoundation."""
    result = subprocess.run((str(tool()), '--tag', str(source), str(output), Path(output).suffix[1:].lower()),
                            capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(f'AVFoundation could not tag {Path(source).name}: {result.stderr.strip()}')
    return output


def tags(path):
    """The whole-file tags AVFoundation reads, as {identifier: [values]}, with the recording date it reports."""
    with tempfile.TemporaryDirectory() as folder:
        prefix = Path(folder, 'dump')
        result = subprocess.run((str(tool()), str(path), str(prefix)), capture_output=True, text=True)
        if result.returncode:
            raise RuntimeError(f'AVFoundation could not read {Path(path).name}: {result.stderr.strip()}')
        found = {}
        for line in Path(f'{prefix}.meta').read_text().splitlines():
            name, _, value = line.partition('\t')
            found.setdefault(name, []).append(value)
        return found
