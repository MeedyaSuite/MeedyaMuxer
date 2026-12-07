# Ask Apple's frameworks what they decode from a generated file.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Fit in the project: a test helper (not shipped). Tests that compare Apple's decoders with FFmpeg and the app (exact starts,
# chapters, camera tags: for example tests/test_apple_metadata.py and the chapter tests) use decode(), chapters(), tag() and
# tags() here. Each compiles tools/applecheck.swift once per run into a temporary folder and runs it as a child process.
# Everything is skipped by the callers when swiftc is missing (SWIFTC is None). Nothing is played; files are only read, except
# tag(), which writes a new copy.
# AVFoundation: https://developer.apple.com/documentation/avfoundation

"""Build tools/applecheck.swift once into a temporary folder and run it. Skipped when swiftc is missing."""
# array('h') holds signed 16-bit numbers: the decoded sound.
from array import array
# atexit runs the temporary-folder cleanup when Python ends.
import atexit
# pathlib.Path for file paths.
from pathlib import Path
# shutil.which finds swiftc on the PATH.
import shutil
# subprocess runs the compiled tool.
import subprocess
# tempfile makes the private build and output folders.
import tempfile

# The Swift source of the dump tool, found from this file's place (parents[1] is the project root).
SOURCE = Path(__file__).resolve().parents[1] / 'tools' / 'applecheck.swift'
# Path to swiftc, or None when the Swift compiler is not installed.
SWIFTC = shutil.which('swiftc')
# Cache: holds the (folder, binary) pair once built, so the compile happens once per process.
_built = []


# Builds the dump tool the first time and returns the binary's path. Raises RuntimeError with the compiler's messages if the
# build fails. Side effect: makes a temporary folder that is removed when Python exits.
def tool():
    # Only build if nothing is cached yet.
    if not _built:
        # A private folder for the binary and the compiler cache.
        folder = tempfile.TemporaryDirectory(prefix='applecheck-')
        # Remove the folder when Python exits.
        atexit.register(folder.cleanup)
        # Where the binary goes.
        binary = Path(folder.name, 'applecheck')
        # swiftc: -parse-as-library because the source has its own @main; -O optimises the tool; -module-cache-path keeps the compiler cache in the temp folder.
        result = subprocess.run((SWIFTC, '-parse-as-library', '-O', '-module-cache-path', str(Path(folder.name, 'cache')),
                                 str(SOURCE), '-o', str(binary)), capture_output=True, text=True)
        # A non-zero exit means the compile failed.
        if result.returncode:
            raise RuntimeError(f'applecheck.swift did not build: {result.stderr}')
        # Cache the folder (so it is not deleted early) and the binary.
        _built.append((folder, binary))
    # Return the binary's path.
    return _built[0][1]


# Decodes a file with Apple's frameworks and returns what they produced. Inputs: path, optional sample rate (needed to
# place the sound), track number counted from 0. Output: (pictures, sound) as the docstring says; sound is an array of
# 16-bit samples laid out on a timeline from time 0 at 'rate'. Raises RuntimeError if the tool fails; a stalled decode
# raises subprocess.TimeoutExpired after 120 seconds. Side effects: a temporary folder for the dump files.
def decode(path, rate=None, track=0):
    """Decode a file with AVFoundation. Returns (pictures as (time, md5, brightness md5), sound placed by time).
    track picks the sound track, counted from 0."""
    # A scratch folder; its dump files vanish when the with-block ends.
    with tempfile.TemporaryDirectory() as folder:
        # The tool writes dump.frames, dump.pcm, dump.blocks and so on from this prefix.
        prefix = Path(folder, 'dump')
        # Apple's reader can stall (E17 h), which must fail a test rather than hang it.
        # capture_output and text give the error text as a string. timeout is the hang guard described above.
        result = subprocess.run((str(tool()), str(path), str(prefix), str(track)), capture_output=True, text=True,
                                timeout=120)
        # A non-zero exit means AVFoundation could not decode the file.
        if result.returncode:
            raise RuntimeError(f'AVFoundation could not decode {Path(path).name}: {result.stderr.strip()}')
        # The two result files; they may be missing if the file has no pictures or no sound.
        frames_file, sound_file = Path(f'{prefix}.frames'), Path(f'{prefix}.pcm')
        # Each picture line is: time, MD5 of the whole picture, MD5 of the brightness plane alone; time becomes a float. With no picture file there are no pictures.
        pictures = [(float(time), whole, brightness) for time, whole, brightness in
                    (line.split() for line in frames_file.read_text().splitlines())] if frames_file.is_file() else []
        # The sound timeline, empty to start with.
        sound = array('h')
        # Only build the sound when a rate was given and the tool wrote sound.
        if rate and sound_file.is_file():
            # The raw decoded 16-bit samples, in the order they were decoded.
            raw = array('h', sound_file.read_bytes())
            # Where the next block's samples start inside raw.
            position = 0
            # Each line of the blocks file says when a block starts (seconds) and how many samples it has.
            for line in Path(f'{prefix}.blocks').read_text().splitlines():
                # Split the line into the two values.
                time, count = line.split()
                # Convert the block's time to a sample position on the timeline (rounded to the nearest sample) and the count to an int.
                start, count = round(float(time) * rate), int(count)
                # If the block ends past the end of the timeline...
                if start + count > len(sound):
                    # ...grow the timeline with silence (zero bytes, two per sample) so the block fits.
                    sound.extend(array('h', bytes(2 * (start + count - len(sound)))))
                # Copy the block's samples one at a time to their place on the timeline.
                for offset in range(count):
                    # Skip positions before time 0 (the encoder's priming samples sit before the start of the file).
                    if start + offset >= 0:
                        # Place one sample.
                        sound[start + offset] = raw[position + offset]
                # Move on to where the next block starts in the raw data.
                position += count
    # Return both.
    return pictures, sound


# Reads a file's chapters through AVFoundation. Input: path. Output: list of (start, end, name) in seconds.
# Raises RuntimeError when the tool fails.
def chapters(path):
    """The chapters AVFoundation reads, as [(start, end, name)] in seconds."""
    # A scratch folder for the dump files.
    with tempfile.TemporaryDirectory() as folder:
        # Prefix of the dump files.
        prefix = Path(folder, 'dump')
        # Run the tool without a track number; it writes dump.chapters (and the other dump files, which are ignored).
        result = subprocess.run((str(tool()), str(path), str(prefix)), capture_output=True, text=True)
        # A non-zero exit means the file could not be read.
        if result.returncode:
            raise RuntimeError(f'AVFoundation could not read {Path(path).name}: {result.stderr.strip()}')
        # Each line is start, end and name separated by tabs; split('\t', 2) keeps a name that contains a tab whole.
        return [(float(start), float(end), name) for start, end, name in
                (line.split('\t', 2) for line in Path(f'{prefix}.chapters').read_text().splitlines())]


# Makes a copy of a file carrying Apple's named camera tags (as an iPhone recording has) by running the tool in --tag mode.
# Inputs: source path, output path (its extension, mov or mp4, is passed to the tool as the file type). Output: the
# output path. Raises RuntimeError on failure. Side effect: writes the output file.
def tag(source, output):
    """A copy of a file carrying Apple's named camera tags, written by AVFoundation."""
    # Suffix without the dot ('.MOV' becomes 'mov'), which the tool takes as the container type.
    result = subprocess.run((str(tool()), '--tag', str(source), str(output), Path(output).suffix[1:].lower()),
                            capture_output=True, text=True)
    # A non-zero exit means the copy could not be made.
    if result.returncode:
        raise RuntimeError(f'AVFoundation could not tag {Path(source).name}: {result.stderr.strip()}')
    # Return the path so the caller can chain it.
    return output


# Reads the whole-file tags AVFoundation sees. Input: path. Output: {identifier: [values]}; the recording date appears under
# the name 'creationDate' as seconds since 1970. Raises RuntimeError on failure.
def tags(path):
    """The whole-file tags AVFoundation reads, as {identifier: [values]}, with the recording date it reports."""
    # A scratch folder for the dump files.
    with tempfile.TemporaryDirectory() as folder:
        # Prefix of the dump files.
        prefix = Path(folder, 'dump')
        # Run the tool; it writes dump.meta among others.
        result = subprocess.run((str(tool()), str(path), str(prefix)), capture_output=True, text=True)
        # A non-zero exit means the file could not be read.
        if result.returncode:
            raise RuntimeError(f'AVFoundation could not read {Path(path).name}: {result.stderr.strip()}')
        # Result, one list of values per identifier.
        found = {}
        # Each line is identifier, a tab, then the value.
        for line in Path(f'{prefix}.meta').read_text().splitlines():
            # partition splits at the first tab only, so a value may contain tabs.
            name, _, value = line.partition('\t')
            # Collect the values per identifier in order; one identifier can appear several times.
            found.setdefault(name, []).append(value)
        # Return the dictionary.
        return found
