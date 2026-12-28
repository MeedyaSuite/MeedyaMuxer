# Read a media file once for the signals that suggest chapters (scene change, black, level of the sound) and keep them.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Analysis half of "Suggest Chapters" (#294, phase 1, package S2).

`analyse(job, tools)` reads the chosen part of one file with the person's own FFmpeg (D-200) and keeps plain numbers
only: for every picture a scene-change score, the share of black pixels and a 16 by 9 grey signature (144 numbers); for
the sound the loudness of every 10 ms. The numbers go into one "signal store" file in a cache folder the app names
(the same idea as the Properties cache, D-192: complete results only, at most 20 entries or 500 MB, least recently used
removed first). `chapter_suggest.py` then turns a store and some settings into a list of proposed chapters in well under
a second, so the sliders in the sheet never read the media again.

Rules that hold here (the plan's section 4):
  * Nothing leaves the Mac. This module imports no network library and starts no program except ffprobe and ffmpeg;
    tests/test_chapter_suggest_signals.py fails if that ever changes.
  * Programs are started with argument lists, never a shell. The file path is only ever an `-i` argument; filter text is
    built from numbers this module computed, never from a path or a name.
  * Output is read line by line from files, with a size cap, and a stall limit stops a run that makes no progress.
  * A stop request (SIGTERM) ends FFmpeg, keeps what was read so far as a named partial result and removes every
    temporary file. A store holds numbers only: no sound, no picture, no name.
Times in the store are whole nanoseconds taken from the file's own packet stamps (chapter_files.frame_times); the time
base is not kept because chapter times are whole nanoseconds anyway (D-235).
"""
# bisect_left finds, by binary search in a sorted list, the first index whose time is not before a given time; used to cut
# the picture list to the chosen range. https://docs.python.org/3/library/bisect.html
from bisect import bisect_left
# array holds numbers in a compact typed block ('q' = signed 64-bit, 'H' = unsigned 16-bit, 'h' = signed 16-bit, 'B' = byte), which
# is how the store keeps millions of values cheaply. https://docs.python.org/3/library/array.html
from array import array
# hashlib: SHA-256 turns the cache key text into a fixed-length file name. https://docs.python.org/3/library/hashlib.html
import hashlib
# json: the store header and the ffprobe answer are JSON. https://docs.python.org/3/library/json.html
import json
# os: file modes, process priority (nice), utime and replace. https://docs.python.org/3/library/os.html
import os
# pathlib.Path: file paths as objects. https://docs.python.org/3/library/pathlib.html
from pathlib import Path
# shutil.rmtree removes the work folder with everything in it. https://docs.python.org/3/library/shutil.html
import shutil
# signal: the stop handler for SIGTERM and SIGINT. https://docs.python.org/3/library/signal.html
import signal
# stat: S_ISREG tests that a path is a plain file (not a link, folder or device). https://docs.python.org/3/library/stat.html
import stat
# struct: the 4-byte header length is packed little-endian ('<I'). https://docs.python.org/3/library/struct.html
import struct
# subprocess: starts ffmpeg as a child process with an argument list and no shell. https://docs.python.org/3/library/subprocess.html
import subprocess
# sys: byte order of this machine (store files are always little-endian). https://docs.python.org/3/library/sys.html
import sys
# tempfile: a private work folder inside the cache folder. https://docs.python.org/3/library/tempfile.html
import tempfile
# threading: the stop Event and the main-thread test. https://docs.python.org/3/library/threading.html
import threading
# time: monotonic clock for the stall timer and wall clock for leftover ages. https://docs.python.org/3/library/time.html
import time

# Sibling modules: chapter_files runs ffprobe and reads the picture times; chapters has the time conversion helpers;
# job_progress prints the worker's progress lines the app reads.
import chapter_files
# Chapter-document helpers (time conversion).
import chapters
# The summary of an analysis kept in the .meedyameta file (D-348): payload, the helper, reading and writing.
import chapter_summary
# Progress lines for the app.
import job_progress

# Constants. Format and limits of the signal store are fixed here so that readers and writers agree.
# Raise this whenever what the store holds, or how it is measured, changes: old stores are then simply not found.
VERSION = 2
# First bytes of every store file; a file without them is refused as 'not a store'. The 1 in the name is the layout number.
MAGIC = b'MEEDYASIG1\n'
# Nanoseconds per second (all stored times are integer nanoseconds).
NS = 1_000_000_000
# Each level is one 10 ms stretch of sound.
BIN_NS = 10_000_000
# 16 by 9 grey values per picture.
SIGNATURE = 144
# The pictures are looked at at this height (plan 3.2); a smaller picture is not scaled up.
LOOK_HEIGHT = 360
# Black means this brightness (0 to 255) or less; the plan's "under 10 per cent" of the grey range.
BLACK_LEVEL = 32
# Limits: a store keeps at most this many results, bytes and entries; a file holds at most this many pictures or bins.
MAX_ENTRIES = 20
# Total size of all stores: 500 MiB (500 * 1024 * 1024 bytes).
MAX_BYTES = 500 * 1024 * 1024
# Largest picture count accepted for one analysis (about 33 hours at 25 pictures a second).
MAX_FRAMES = 3_000_000
# Largest loudness-bin count accepted: 36,000,000 times 10 ms is 100 hours.
MAX_BINS = 36_000_000
# Largest header text accepted when reading a store: 1,000,000 bytes.
MAX_HEADER = 1_000_000
# Text FFmpeg prints is cut here (the sound pass: about 40 bytes a 10 ms block, so this is well above any real file).
TEXT_CAP = 512 * 1024 * 1024
# The most text the picture pass may print for one picture: the real figure is about 190 bytes (a frame line, the scene score, the black
# share and the four crop edges), measured by a test, so this leaves room for long picture times. #618 review: cropdetect had raised
# the text from about 92 to about 309 bytes a picture and the old cap was reached at 1.7 million pictures, before MAX_FRAMES.
PICTURE_BYTES_MAX = 256
# The picture text cap: derived from MAX_FRAMES so that the picture count is always reached first, never the text size.
PICTURE_TEXT_CAP = MAX_FRAMES * PICTURE_BYTES_MAX
# The cropdetect keys the picture pass does not use (it keeps the four edges x1, y1, x2, y2 only); they are deleted before printing.
CROP_UNUSED = ('w', 'h', 'x', 'y', 'limit')
# Seconds with no new output after which a run is stopped.
STALL = 60
# Folders left by a worker that was killed are removed when they are this old (seconds).
LEFTOVER_AGE = 86_400
# Prefix of the private work folder inside the cache folder; sweep_leftovers() recognises old ones by it.
WORK_PREFIX = '.signals-work-'
# '.chapsig' is a complete store; '.chapsig-partial' is what a stopped run kept. The index (0 or 1) is chosen in store_path().
SUFFIXES = ('.chapsig', '.chapsig-partial')

# Plain sentences shown to the person when a part of the file cannot be read (D-146: say plainly what is not possible).
REFUSE_PICTURES = ('The pictures of this file could not be read, so scene changes cannot be suggested. '
                   'Silence can still be used.')
# Shown when only the sound is lost.
REFUSE_SOUND = 'The sound of this file could not be read, so silence cannot be suggested.'
# Shown when neither could be read.
REFUSE_BOTH = 'This file could not be analysed, so no chapters can be suggested from it.'

# Set by a stop request (SIGTERM, SIGINT); the analysis loops look at it every few hundredths of a second.
stop_requested = threading.Event()


# The one error type that means 'stopped before anything was read'. Deriving from ValueError means the worker's usual error
# handler prints its message as the single failure line, with no special case.
class Stopped(ValueError):
    """A stop was asked for before anything useful was read. A ValueError, so the worker prints its message as the one
    plain failure line the app shows ("Stopped at your request.")."""


# Stop handling: turns the app's Stop button (a signal) into a flag the loops can see, so FFmpeg and temporary files are tidied.
# ---------------------------------------------------------------- stop handling

# Install handlers for SIGTERM and SIGINT that set the stop flag. Side effects: clears the flag, replaces the process's signal
# handlers (main thread only). Called once by analyse_job().
def install_stop_handler():
    """Make SIGTERM and SIGINT set `stop_requested` instead of ending the worker at once, so that FFmpeg is ended and
    the temporary files are removed first. Only the main thread can install a signal handler; elsewhere (a test calling
    `analyse` from a thread) it does nothing and the caller sets `stop_requested` itself."""
    # Forget any earlier stop request: this is the start of a new run.
    stop_requested.clear()
    # signal.signal() only works in the main thread (Python raises ValueError elsewhere), so other threads skip it.
    if threading.current_thread() is not threading.main_thread():
        # Not the main thread: leave the handlers alone.
        return

    # The handler: a signal handler receives (signal number, frame); `*_` accepts and ignores both.
    def request(*_):
        # Only set the flag: doing real work inside a signal handler is unsafe.
        stop_requested.set()

    # Same handler for a terminate request and for Ctrl-C.
    for number in (signal.SIGTERM, signal.SIGINT):
        # Install the handler for this signal.
        signal.signal(number, request)


# Job checks: every value from the app is validated before any file is opened or program started.
# ---------------------------------------------------------------- job checks

# Check that `value` is an int (not a bool) within [low, high]; return it or raise ValueError with a plain sentence.
def _whole(value, name, low=0, high=2 ** 62):
    """An integer inside limits, never a bool; ValueError with a plain sentence otherwise."""
    # bool is a subclass of int in Python, so True would otherwise pass; refuse it explicitly.
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        # Plain sentence naming the field.
        raise ValueError(f'{name} is not a usable number.')
    # The checked value.
    return value


# Validate the cache folder and create it (owner-only, mode 0o700) if missing. Returns a Path. Raises ValueError for a
# missing, relative, link or non-folder path. Side effect: may create the folder and its parents.
def _cache_folder(value):
    """The folder for the store, created owner-only when missing. It must be an absolute path and not a link."""
    # Must be a non-empty text, no NUL byte (which would truncate a C path) and absolute, because a relative path would depend on
    # the worker's current folder.
    if not isinstance(value, str) or not value or '\x00' in value or not os.path.isabs(value):
        # Not a usable absolute path.
        raise ValueError('The folder for the analysis results was not given.')
    # Convert the text to a Path.
    folder = Path(value)
    # A link could point anywhere; refuse it. NOTE: this test and the mkdir below are not one atomic step.
    if folder.is_symlink():
        # A link is refused.
        raise ValueError('The folder for the analysis results cannot be a link.')
    # parents=True makes missing parent folders; exist_ok=True accepts an existing folder; mode 0o700 is owner-only.
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    # The path exists but is something other than a folder.
    if not folder.is_dir():
        # Not a folder.
        raise ValueError('The folder for the analysis results is not a folder.')
    # The usable folder.
    return folder


# Validate an analyse job. Returns (source Path, cache folder Path, start ns, end ns or None, sound track or None, threads,
# stall seconds). Raises ValueError with a plain sentence for any bad field. Does not open the media file, only tests it exists.
def check_job(job):
    """Validate an analyse job and return its numbers: (source Path, cache folder, start ns or 0, end ns or None,
    sound track index or None, threads, stall seconds)."""
    # The job arrives as decoded JSON, which could be any type.
    if not isinstance(job, dict):
        # Not a dict.
        raise ValueError('The chapter job is not in the expected form.')
    # The media file name as text.
    source = job.get('source')
    # Refuse missing, empty or NUL-containing paths.
    if not isinstance(source, str) or not source or '\x00' in source:
        # No usable file name.
        raise ValueError('Choose a media file to analyse.')
    # expanduser handles a leading ~; absolute() makes it absolute without resolving links.
    path = Path(source).expanduser().absolute()
    # The file must be an existing regular file.
    if not path.is_file():
        # The file is missing.
        raise ValueError('The file to analyse does not exist.')
    # Range start, default 0 (the start of the file).
    start = _whole(job.get('startNs', 0), 'The start of the range')
    # Range end, None means 'to the end'.
    end = job.get('endNs')
    # Conditional expression: keep None, else validate.
    end = None if end is None else _whole(end, 'The end of the range')
    # An empty or reversed range makes no sense.
    if end is not None and end <= start:
        # The range is empty or reversed.
        raise ValueError('The end of the range must come after its start.')
    # Optional sound track (ffprobe stream number); None means 'pick the first sound track'.
    track = job.get('soundTrack')
    # Stream numbers are limited to 0..1000 as a sanity check.
    track = None if track is None else _whole(track, 'The sound track', 0, 1000)
    # Threads for FFmpeg's picture pass, 1 to 16.
    threads = _whole(job.get('threads', 4), 'The thread count', 1, 16)
    # Seconds of no output before a run is stopped, 1 second to 1 hour.
    stall = _whole(job.get('stallSeconds', STALL), 'The stall limit', 1, 3600)
    # Validate the cache folder last (it creates the folder), then return everything in one tuple.
    return path, _cache_folder(job.get('cache')), start, end, track, threads, stall


# Probing: ffprobe questions that do not need a full read of the media.
# ---------------------------------------------------------------- probing

# List the sound tracks of a file with ffprobe. Returns [{'index', 'rate', 'language'}]. Raises ValueError/OSError from
# chapter_files._run if ffprobe fails or the answer is not JSON. Side effect: runs ffprobe (a read-only program).
def probe_sound(path, tools):
    """The sound tracks of a file: [{'index': stream number, 'rate': samples a second, 'language': tag or ''}]."""
    # Ask ffprobe for the stream number, type, sample rate and language tag as JSON. Arguments are a list, never a shell string,
    # and the path is just one list item.
    data = json.loads(chapter_files._run([tools['ffprobe'], '-v', 'error', '-show_entries',
                                          'stream=index,codec_type,sample_rate:stream_tags=language', '-of', 'json',
                                          path]))
    # Result list.
    found = []
    # `data.get('streams', [])` tolerates an answer with no streams.
    for stream in data.get('streams', []):
        # Only sound streams matter here.
        if stream.get('codec_type') == 'audio':
            # ffprobe gives the sample rate as text (or none); a bad value becomes 0.
            try:
                # int() of the text; a missing value becomes 0 through `or 0`.
                rate = int(stream.get('sample_rate') or 0)
            # Text that is not a number (or an odd type).
            except (TypeError, ValueError):
                # Treat as unknown.
                rate = 0
            # A rate outside 1..1,000,000 Hz is treated as unknown (0). The language tag is cut to 35 characters.
            found.append({'index': stream['index'], 'rate': rate if 0 < rate <= 1_000_000 else 0,
                          'language': str(stream.get('tags', {}).get('language', ''))[:35]})
    # The sound tracks found.
    return found


# The size and the `sha256-ht4m` fingerprint of a file (spec 14.2), the facts that say which file it is whatever its name or place.
# Raises ValueError (one plain sentence) when the file cannot be read.
def file_facts(path):
    """(size in bytes, fingerprint text) of a media file."""
    # Imported here: the strict reader module is large and only this and the summary use it.
    import meedyameta
    try:
        # The fingerprint reads at most 8 MiB; the size is that of the same file.
        return os.stat(path).st_size, meedyameta.fingerprint_file(path)
    # A file that cannot be read.
    except OSError as error:
        # One plain sentence, like the other failures of this module.
        raise ValueError('The file to analyse could not be read.') from error


# Return the first line of `ffmpeg -version`, used in the cache key so a different FFmpeg re-measures. Returns '' when the
# program cannot be run. Side effect: starts ffmpeg.
def tool_version(tools):
    """The first line of `ffmpeg -version`, part of the cache key so that a new FFmpeg measures afresh."""
    try:
        # Run it with a 20 second time limit and a 1 MiB output cap (the `limit` and `cap` arguments of chapter_files._run).
        text = chapter_files._run([tools['ffmpeg'], '-version'], limit=20, cap=1024 * 1024)
        # First line only, undecodable bytes replaced, cut to 200 characters.
        return text.split(b'\n', 1)[0].decode(errors='replace')[:200]
    # ffmpeg missing, too slow or its output too large.
    except (ValueError, OSError):
        # An empty version text, so the cache key still works.
        return ''


# Number of blocks, and the size of each, that cache_key reads from the middle of a large file (D-407): 16 x 64 KiB = 1 MiB.
MIDDLE_BLOCKS = 16
MIDDLE_BLOCK_BYTES = 64 * 1024


# SHA-256 (hex) of MIDDLE_BLOCKS blocks spread evenly through the part of the file that the fingerprint does not read, or ''
# for a file of 8 MiB or less. Limit (D-407): an edit that misses every sampled block still reuses the old analysis.
def _middle_samples(path, size):
    """Hash of 16 blocks of 64 KiB from the middle of a file bigger than 8 MiB, else an empty string."""
    # The fingerprint reads the first and the last 4 MiB, so only a file over 8 MiB has a middle it misses.
    edge = 4 * 1024 * 1024
    if size <= 2 * edge:
        return ''
    # The middle part runs from 4 MiB to size - 4 MiB; blocks start evenly spaced across it.
    span = size - 2 * edge - MIDDLE_BLOCK_BYTES
    digest = hashlib.sha256()
    try:
        with open(path, 'rb') as file:
            for number in range(MIDDLE_BLOCKS):
                file.seek(edge + span * number // (MIDDLE_BLOCKS - 1))
                digest.update(file.read(MIDDLE_BLOCK_BYTES))
    except OSError:
        # An unreadable file has no samples; the caller's other reads report the real fault.
        return ''
    return digest.hexdigest()


# Build the store's name: a SHA-256 of everything that changes the result (analysis version, the file's size and fingerprint,
# the range, the tracks and the FFmpeg version). The path is NOT part of it (D-348): a copied or moved file finds its results
# again. The modified time is not part of it either; it is only a quick check elsewhere and never decisive (D-254).
# Returns the first 40 hex digits.
def cache_key(path, start, end, video_index, sound_index, tools, facts=None):
    """The name of a store: it changes when the file's size or content ends, the range, the tracks, FFmpeg or the analysis
    version change, and stays the same when the file is copied or moved. `facts` is the (size, fingerprint) pair when the
    caller already has it."""
    # The fingerprint reads at most 8 MiB (the whole file when small, else its first and last 4 MiB); the size comes from the same file.
    size, fingerprint = facts or file_facts(path)
    # JSON text of the list gives an unambiguous string to hash.
    parts = [VERSION, fingerprint, size, start, end, video_index, sound_index, tool_version(tools)]
    # A file over 8 MiB also adds a hash of 16 blocks from its middle (D-407). A smaller file is read whole by the fingerprint,
    # so its key stays as it was.
    middle = _middle_samples(path, size)
    if middle:
        parts.append(middle)
    text = json.dumps(parts)
    # hexdigest() is the hash as hex text; 40 digits is plenty to avoid collisions in a 20-entry cache.
    return hashlib.sha256(text.encode()).hexdigest()[:40]


# The store: one file per analysis. Layout: MAGIC, 4-byte little-endian header length, JSON header, then PARTS in order.
# ---------------------------------------------------------------- the store

# Return an array as little-endian bytes on any machine. Only a big-endian machine needs a byte swap.
def _little(items):
    """The array as little-endian bytes, whatever this machine uses."""
    # sys.byteorder is 'little' on every current Mac; this branch protects the file format on a hypothetical big-endian one.
    if sys.byteorder == 'big':
        # Copy so the caller's array is not changed.
        items = array(items.typecode, items)
        # Reverse the bytes of each item in place.
        items.byteswap()
    # tobytes() gives the raw bytes of the array.
    return items.tobytes()


# Inverse of _little: build an array of type `code` from little-endian bytes.
def _from_little(data, code):
    """An array of the type code from little-endian bytes."""
    # An empty array of the right type.
    items = array(code)
    # frombytes appends the raw bytes as items.
    items.frombytes(data)
    # Swap back on a big-endian machine.
    if sys.byteorder == 'big':
        # Reverse each item's bytes in place.
        items.byteswap()
    # The array of numbers.
    return items


# The pieces of a store in order, each with the array type code that holds it ('s' is raw bytes).
# times: picture times (ns); scene: score scaled to 0..65535; black: per cent 0..100; signature: 144 grey bytes a picture;
# levels: loudness in tenths of a dB.
# crop: four unsigned 16-bit numbers a picture, x1 y1 x2 y2 of the picture area cropdetect found, at the looked-at size
# (`lookWidth` by `lookHeight` in the header); NO_CROP (65535) for a number that was missing or made no sense. Added in version 2.
PARTS = (('times', 'q'), ('scene', 'H'), ('black', 'B'), ('signature', 's'), ('levels', 'h'), ('crop', 'H'))


# The number kept in the crop part where cropdetect gave nothing usable for a picture (a fully black picture, a missing line).
NO_CROP = 65535


# Path of the store for a key; `partial` picks the '.chapsig-partial' suffix used for a stopped run.
def store_path(folder, key, partial=False):
    """Where the result with this key lives in the cache folder."""
    # Index 1 is '.chapsig-partial' and index 0 is '.chapsig'.
    return Path(folder) / (key + SUFFIXES[1 if partial else 0])


# Write a store file. The write goes to a temporary name in the same folder and os.replace() moves it into place, which is
# atomic on one volume, so readers see the old file or the whole new one. Mode 0o600 (owner only). Side effects: creates and
# removes a temporary file; raises OSError on a disk error.
def write_store(path, header, times, scene, black, signature, levels, crop=None):
    """Write a store: a magic line, the header as JSON, then the numbers. Written to a new name and renamed into place,
    so a reader never meets half a file. `crop` is four numbers a picture (see PARTS); None or empty means none were measured."""
    # Convert each part to bytes (little-endian where numbers are wider than a byte).
    pieces = {'times': _little(array('q', times)), 'scene': _little(array('H', scene)),
              'black': bytes(array('B', black)), 'signature': bytes(signature), 'levels': _little(array('h', levels)),
              'crop': _little(array('H', crop or ()))}
    # Add the layout version and the byte size of each piece to the header so a reader can check the lengths.
    header = dict(header, version=VERSION, sizes={name: len(pieces[name]) for name, _ in PARTS})
    # sort_keys=True makes the header text identical for identical data.
    text = json.dumps(header, sort_keys=True).encode()
    # Temporary name includes the process id so two workers never write the same file.
    temporary = Path(str(path) + f'.{os.getpid()}.new')
    # try/finally so the temporary file never stays behind, even on an error.
    try:
        # 'wb': write binary.
        with open(temporary, 'wb') as out:
            # Make the file owner-only before any data goes in.
            os.fchmod(out.fileno(), 0o600)
            # struct.pack('<I', n) is a 4-byte little-endian unsigned length of the header text.
            out.write(MAGIC + struct.pack('<I', len(text)) + text)
            # Then each piece, in PARTS order.
            for name, _ in PARTS:
                # Write this piece's bytes.
                out.write(pieces[name])
        # Atomic rename into the final name.
        os.replace(temporary, path)
    finally:
        # After a successful rename the temporary no longer exists; this removes it only after a failure.
        if temporary.exists():
            # Remove the left-over temporary file.
            temporary.unlink()


# Plain container for what a store holds. `scene` is 0..1, `black` is per cent, `levels` is dB (silence is -100.0).
class Signals:
    """What a store holds: `header` (a dict), `times` (picture times, ns), `scene` (0 to 1), `black` (per cent of
    black pixels), `signature` (144 bytes a picture), `levels` (dB of every 10 ms, -100 for silence),
    `crop` (four numbers a picture, x1 y1 x2 y2 at the looked-at size, NO_CROP where unknown; empty when not measured)."""

    # Store the six values as attributes; nothing is checked here (read_store does that).
    def __init__(self, header, times, scene, black, signature, levels, crop=None):
        # Header, picture times, scene scores and black per cents.
        self.header, self.times, self.scene, self.black = header, times, scene, black
        # Grey signatures and loudness levels.
        self.signature, self.levels = signature, levels
        # The crop numbers, four a picture, or an empty list.
        self.crop = list(crop or [])


# Read and fully check a store. Raises ValueError (with one plain sentence) for any damage: wrong magic, wrong version, a
# size that does not match, extra bytes, bad JSON. Returns Signals. Side effect: reads the file; never writes.
def read_store(path):
    """Read and check a store. ValueError when the file is not a store of this version or is damaged."""
    try:
        # One try-block so every file error becomes the same plain message below.
        with open(path, 'rb') as source:
            # Refuse anything that is not a regular file (checked on the open descriptor, so it cannot change between test and use).
            if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
                # Not a plain file.
                raise ValueError('not a file')
            # The first bytes must be the magic text.
            if source.read(len(MAGIC)) != MAGIC:
                # Wrong first bytes.
                raise ValueError('not a store')
            # '<I' reads a little-endian unsigned 32-bit integer; the tuple has one item.
            (length,) = struct.unpack('<I', source.read(4))
            # A header over 1 MB is a sign of a damaged or hostile file.
            if length > MAX_HEADER:
                # Header too large.
                raise ValueError('header too large')
            # JSON bytes to a Python object.
            header = json.loads(source.read(length))
            # The header must be a dict of this version.
            if not isinstance(header, dict) or header.get('version') != VERSION:
                # A store from another version.
                raise ValueError('another version')
            # The byte sizes of the parts that were written.
            sizes = header['sizes']
            # Raw bytes of each part.
            blobs = {}
            # Read the parts in the fixed order.
            for name, code in PARTS:
                # The recorded size of this part.
                size = sizes[name]
                # Sizes must be non-negative whole numbers, at most 8 GiB, before they are used to read.
                if not isinstance(size, int) or size < 0 or size > 2 ** 33:
                    # A size that is not a sensible whole number.
                    raise ValueError('bad size')
                # Read exactly that many bytes.
                data = source.read(size)
                # A shorter read means the file ends early.
                if len(data) != size:
                    # The file ended early.
                    raise ValueError('short file')
                # Keep the bytes.
                blobs[name] = data
            # Anything left after the last part is also an error.
            if source.read(1):
                # Bytes after the last part.
                raise ValueError('extra bytes')
    # Every way a damaged store can fail becomes the same plain message; the original error is chained with `from error`.
    except (OSError, struct.error, KeyError, TypeError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as error:
        # One plain message for every kind of damage; `from error` keeps the cause for debugging.
        raise ValueError('The saved analysis results are damaged or from another version.') from error
    # Picture times: signed 64-bit integers.
    times = list(_from_little(blobs['times'], 'q'))
    # Scene scores were stored as 0..65535; divide back to 0..1.
    scene = [value / 65535 for value in _from_little(blobs['scene'], 'H')]
    # Black per cents are single bytes; list() turns bytes into a list of ints.
    black = list(blobs['black'])
    # Levels were stored as tenths of a dB; divide to dB.
    levels = [value / 10 for value in _from_little(blobs['levels'], 'h')]
    # Number of pictures.
    count = len(times)
    # All per-picture parts must agree in length, and the signature must be 144 bytes a picture. A store rebuilt from the summary in
    # the .meedyameta file (it says so in its header, with the flash distances it kept instead) has no signatures at all.
    from_summary = header.get('fromSummary') is True and isinstance(header.get('flash'), dict)
    crop = list(_from_little(blobs['crop'], 'H'))
    # The crop numbers are four a picture, or none at all (a store rebuilt from a summary, which keeps no crop).
    if len(scene) != count or len(black) != count \
            or len(blobs['signature']) != (0 if from_summary else count * SIGNATURE) \
            or len(crop) not in (0, count * 4):
        # The parts disagree in length.
        raise ValueError('The saved analysis results are damaged or from another version.')
    # Return the checked data.
    return Signals(header, times, scene, black, blobs['signature'], levels, crop)


# Load a store by key: the complete one if present, else a stopped run's partial one. os.utime marks it recently used
# so trim_cache removes the others first. Raises ValueError when neither exists or the file is damaged.
def load(folder, key):
    """The stored result for a key (a complete one first, else a partial one), as `Signals`; ValueError when there is
    none. The file is touched, so the least recently used one is removed first."""
    # False first, then True: a complete result is preferred.
    for partial in (False, True):
        # Where this key's file would be.
        path = store_path(folder, key, partial)
        # A link is never followed.
        if path.is_file() and not path.is_symlink():
            # Reads and validates.
            result = read_store(path)
            # Touch the file: the 'last used' time for least-recently-used trimming.
            os.utime(path)
            # The checked store.
            return result
    # Neither a complete nor a partial store exists.
    raise ValueError('The analysis results are not there any more. Analyse the file again.')


# List the stores in a folder as (path, size, modified time), skipping links and anything that is not a plain file. The
# work folders are skipped because they do not end with a store suffix.
def _entries(folder):
    """(path, size, modified time) of every store in the folder; links and other things are ignored."""
    # The collected (path, size, mtime) rows.
    rows = []
    # One level only; no sub-folders are walked.
    for item in Path(folder).iterdir():
        # str.endswith accepts a tuple of suffixes. A link is skipped so a planted link cannot make us delete something elsewhere.
        if item.name.endswith(SUFFIXES) and not item.is_symlink():
            # The file may disappear between listing and stat; skip it then.
            try:
                # Size and modified time of the file.
                info = item.stat()
            # The file vanished or cannot be read.
            except OSError:
                # Skip it.
                continue
            # Only regular files are counted.
            if stat.S_ISREG(info.st_mode):
                # Keep it.
                rows.append((item, info.st_size, info.st_mtime))
    # The rows.
    return rows


# Delete least recently used stores until at most `entries` stores and `size` bytes remain. The store named in `keep` (the one
# just written) is never removed. Returns the paths removed. Side effect: deletes files in `folder`.
def trim_cache(folder, keep=None, entries=MAX_ENTRIES, size=MAX_BYTES):
    """Remove the least recently used stores until at most `entries` stores and `size` bytes are left. The store named
    by `keep` is never removed. Returns the paths removed."""
    # Oldest first (smallest modified time).
    rows = sorted(_entries(folder), key=lambda row: row[2])
    # Total size of all stores.
    total = sum(row[1] for row in rows)
    # The removed paths.
    removed = []
    # `bytes_` has a trailing underscore to avoid hiding the built-in name bytes.
    for path, bytes_, _ in rows:
        # Stop as soon as both limits are met.
        if len(rows) - len(removed) <= entries and total <= size:
            # Both limits are met: stop.
            break
        # Skip the protected entry.
        if keep is not None and path == Path(keep):
            # Do not delete the protected store.
            continue
        # A failed delete (already gone, permission) is skipped, not fatal.
        try:
            # Delete the file.
            path.unlink()
        # Could not delete it.
        except OSError:
            # Skip it and carry on.
            continue
        # Count the space freed only after a successful delete.
        total -= bytes_
        # Record the deletion.
        removed.append(path)
    # The removed paths.
    return removed


# Remove every store from the folder (the Clear button); other files are left alone. Returns the number removed.
def clear_cache(folder):
    """The Clear button: remove every store (and nothing else) from the folder. Returns how many were removed."""
    # Count of files deleted.
    count = 0
    # Each store in the folder.
    for path, _, _ in _entries(folder):
        # A failed delete is not counted and not fatal.
        try:
            # Delete the file.
            path.unlink()
            # Count it.
            count += 1
        # Could not delete it.
        except OSError:
            # Ignore it and carry on.
            pass
    # How many were removed.
    return count


# Remove work folders left by a killed worker once they are older than `age` seconds (default one day). Side effect:
# deletes folders whose name starts with WORK_PREFIX. Links are never followed. Errors are ignored.
def sweep_leftovers(folder, age=LEFTOVER_AGE):
    """Remove working folders that an earlier worker left behind when it was killed (older than `age` seconds)."""
    # Each item in the cache folder.
    for item in Path(folder).iterdir():
        # Only real folders with our prefix; a link or another name is never touched.
        if item.name.startswith(WORK_PREFIX) and item.is_dir() and not item.is_symlink():
            try:
                # st_mtime is the folder's last modified time in seconds since 1970.
                if time.time() - item.stat().st_mtime > age:
                    # ignore_errors=True so one stubborn file does not stop the sweep.
                    shutil.rmtree(item, ignore_errors=True)
            # Could not read its time.
            except OSError:
                # Leave it alone.
                pass


# Running FFmpeg: argument builders and the process watcher.
# ---------------------------------------------------------------- running FFmpeg

# Format whole nanoseconds as 'seconds.nnnnnnnnn' using integer maths only (no float rounding), as FFmpeg's -ss and -t expect.
def _seconds(ns):
    """Nanoseconds as seconds text with nine decimals, for an FFmpeg time option."""
    # ns // NS is whole seconds; ns % NS is the remainder, padded to nine digits.
    return f'{ns // NS}.{ns % NS:09d}'


# The darkest level cropdetect still calls picture: D-133's black level (every channel at most 24 of 255). round=2 keeps real
# edges (the default 16 would hide them); reset=1 measures every picture on its own; skip=0 measures the first pictures too.
CROP_LIMIT = 24


# Build the filter graph for the picture pass. `index` is forced to int so no text from the file can enter the graph.
# Input scaled to at most 360 high (the backslash-comma keeps the comma inside min() from ending the filter), converted to
# yuv420p and split in two. Branch 1: scene score, blackframe measure and cropdetect box, printed as metadata text to stdout (file=-).
# Branch 2: a 16 by 9 area-averaged grey picture, the signature. (No FFmpeg filter-documentation link is in
# docs/code-reference-links.md.)
def picture_graph(index):
    """The filter graph of the picture pass for the stream number `index` (a number, never text from the file). Output
    `s` carries the scene score and the black share of every picture and prints them on standard output; output `g` is
    the 16 by 9 grey signature. Both are looked at 360 pictures high at most."""
    # Adjacent string literals are joined into one filter text. select='gte(scene,0)' lets every picture through while FFmpeg
    # computes the scene score; blackframe (amount=0) prints the black share of every picture.
    return (f'[0:{int(index)}]scale=-2:min({LOOK_HEIGHT}\\,ih),format=yuv420p,split=2[a][b];'
            f"[a]select='gte(scene,0)',blackframe=amount=0:threshold={BLACK_LEVEL},"
            f'cropdetect=limit={CROP_LIMIT}:round=2:reset=1:skip=0,'
            + ','.join(f'metadata=mode=delete:key=lavfi.cropdetect.{name}' for name in CROP_UNUSED) + ','
            'metadata=mode=print:file=-[s];'
            '[b]scale=16:9:flags=area,format=gray[g]')


# Filter for the sound pass: resample to 48 kHz, cut into 480-sample blocks (10 ms), measure the RMS level of each block with
# astats (reset=1 starts each block fresh) and print it as text. Output: one 'lavfi.astats.Overall.RMS_level=' line per block.
SOUND_FILTER = ('aresample=48000,asetnsamples=n=480:p=0,astats=metadata=1:reset=1,'
                'ametadata=mode=print:key=lavfi.astats.Overall.RMS_level:file=-')


# Build the input options for the range: -ss (start) only when non-zero; -t (length) only when an end is given. Placed before
# -i they apply to the input, so FFmpeg skips ahead instead of decoding everything.
def _range_arguments(start, end):
    """Input options that limit FFmpeg to the range: where to start and how long to read."""
    # Options list built up in order.
    arguments = []
    # A start of 0 needs no option.
    if start:
        # Skip to the start of the range before decoding.
        arguments += ['-ss', _seconds(start)]
    # end is None means 'to the end of the file'.
    if end is not None:
        # -t takes a length, not an end time, so the start is subtracted.
        arguments += ['-t', _seconds(end - start)]
    # The option list (empty for the whole file).
    return arguments


# Wait for an FFmpeg process while watching for a stop request and for a stall. `files` are the growing output files, whose
# total size is the sign of life. Returns 'done' or 'stopped'; raises ValueError after `stall` seconds without growth.
# Side effects: ends the process on stop or stall; calls progress() with a 0..1 value.
def _watch(process, files, expected, progress, stall):
    """Wait for FFmpeg to end. `files` are the output files whose growth shows life; `expected()` is the fraction done
    (0 to 1) or None. Returns 'done' or 'stopped'; ValueError when nothing grew for `stall` seconds. FFmpeg is ended
    on a stop and on a stall."""
    # last_size starts at -1 so the first look always counts as growth.
    last_size, last_growth = -1, time.monotonic()
    # poll() returns None while the process is still running.
    while process.poll() is None:
        # A stop request ends the process and returns at once.
        if stop_requested.is_set():
            # Stop request: end the process.
            _end(process)
            # Report a stop.
            return 'stopped'
        # Total bytes written so far across all watched files.
        size = sum(_size(item) for item in files)
        # Output grew: restart the stall timer.
        if size != last_size:
            # Remember the new size and the time of this growth.
            last_size, last_growth = size, time.monotonic()
        # No growth for more than `stall` seconds: end the process and fail with a plain message.
        elif time.monotonic() - last_growth > stall:
            # No growth for too long: end the process.
            _end(process)
            # Plain sentence naming the stall limit.
            raise ValueError(f'The analysis made no progress for {stall} seconds, so it was stopped.')
        # The caller's estimate of how far through the job is.
        fraction = expected()
        # Only report when there is both a callback and an estimate.
        if progress is not None and fraction is not None:
            # Clamp to 0..1 so a poor estimate cannot produce a bad bar value.
            progress(min(max(fraction, 0.0), 1.0))
        # Look about 50 times a second so a stop is answered quickly without using much processor time.
        time.sleep(0.02)
    # The loop ended because the process finished by itself.
    return 'done'


# Size of a file in bytes, 0 if it does not exist yet (FFmpeg creates its output a moment after start).
def _size(path):
    try:
        # st_size is the file's length in bytes.
        return os.stat(path).st_size
    # The file does not exist yet.
    except OSError:
        # Count it as zero.
        return 0


# End a process: terminate() sends SIGTERM; if it has not gone after 2 seconds, kill() sends SIGKILL, then reap it.
def _end(process):
    """End FFmpeg: politely first, by force after two seconds."""
    # Ask nicely.
    process.terminate()
    try:
        # Wait up to two seconds for the exit.
        process.wait(timeout=2)
    # Still running: force it.
    except subprocess.TimeoutExpired:
        # Politely first, forcefully if needed.
        process.kill()
        # Collect the exit status so no zombie process remains.
        process.wait()


# Start a program. Arguments are made into text items (a list, never a shell string), no standard input, output to `stdout`,
# error output discarded. `nice` lowers the priority (os.nice(10) runs in the child before the program starts) so the Mac stays
# responsive. Returns the Popen object. Raises OSError if the program cannot start.
def _start(arguments, stdout, nice=True):
    """Start a program with an argument list, no shell, no input, the lowest scheduling priority and its error text
    discarded."""
    # preexec_fn runs between fork and exec in the child; it is used here only for os.nice. stdin=DEVNULL stops FFmpeg waiting
    # for keyboard input.
    return subprocess.Popen([str(item) for item in arguments], stdin=subprocess.DEVNULL, stdout=stdout,
                            stderr=subprocess.DEVNULL, preexec_fn=(lambda: os.nice(10)) if nice else None)


# Read the picture pass text (one block per picture: a 'frame:' line, a scene score line, a black-frame line). Returns two
# lists, one entry per picture. A size cap and a picture-count cap stop a runaway output. Raises ValueError over either cap.
def parse_picture_stats(path, cap=PICTURE_TEXT_CAP, with_crop=False):
    """(scene scores, black per cents) from the picture pass text, one entry per picture, read line by line. Anything
    that is not one of the expected kinds of line is ignored; a value that is not a number counts as 0. With `with_crop`
    true a third list comes back: four numbers a picture (x1, y1, x2, y2 of the cropdetect box at the looked-at size),
    NO_CROP where a number is missing, not whole, or the box is empty (x1 after x2, as for a fully black picture)."""
    # Parallel lists: scene scores (0..65535) and black per cents (0..100).
    scene, black = [], []
    # Four numbers a picture, in the order x1, y1, x2, y2; NO_CROP until a line gives a usable number.
    crop = []
    # Bytes read so far.
    read = 0
    # Open as bytes and decode each line ourselves, so odd bytes cannot cause a decoding error.
    with open(path, 'rb') as text:
        # Reading a binary file line by line; each line is bytes.
        for raw in text:
            # Count the line including its newline.
            read += len(raw)
            # Over the cap: stop reading.
            if read > cap:
                # More text than any real file can produce.
                raise ValueError('The picture analysis printed more than expected, so it was stopped.')
            # Decode as ASCII with replacement for any other byte; strip whitespace.
            line = raw.decode('ascii', errors='replace').strip()
            # 'frame:' starts the block of the next picture.
            if line.startswith('frame:'):
                # Refuse more pictures than MAX_FRAMES.
                if len(scene) >= MAX_FRAMES:
                    # Over the picture limit.
                    raise ValueError('This file has more pictures than can be analysed.')
                # Start each picture with 0, replaced if the value lines follow.
                scene.append(0)
                # Black percentage until a value line replaces it.
                black.append(0)
                # No crop numbers yet for this picture.
                crop.extend((NO_CROP,) * 4)
            # The score line belongs to the latest picture; `and scene` ignores a stray line before any 'frame:'.
            elif line.startswith('lavfi.scene_score=') and scene:
                # Take the text after the first '=' and convert to a 16-bit number.
                scene[-1] = _unit(line.split('=', 1)[1])
            # The percentage of black pixels.
            elif line.startswith('lavfi.blackframe.pblack=') and black:
                # Replace with the black per cent.
                black[-1] = _percent(line.split('=', 1)[1])
            # One of the four cropdetect edges of the latest picture.
            elif line.startswith('lavfi.cropdetect.') and crop:
                # The name after the prefix and the text of the number.
                name, _, text = line[len('lavfi.cropdetect.'):].partition('=')
                # Only the four edges are kept; w, h, x, y and limit are ignored.
                if name in CROP_NAMES:
                    # Replace this edge of the latest picture with the checked number.
                    crop[-4 + CROP_NAMES.index(name)] = _edge(text)
    # An empty box (the first edge past the second) is no measurement at all.
    for at in range(0, len(crop), 4):
        # x1 after x2, or y1 after y2.
        if crop[at] > crop[at + 2] or crop[at + 1] > crop[at + 3]:
            # Forget the whole picture's numbers.
            crop[at:at + 4] = [NO_CROP] * 4
    # The lists, one entry per picture (four a picture for the crop).
    return (scene, black, crop) if with_crop else (scene, black)


# The four cropdetect edge names in the order the store keeps them.
CROP_NAMES = ('x1', 'y1', 'x2', 'y2')


# Convert text to one stored crop edge: a whole number from 0 to 65534, else NO_CROP. Never raises.
def _edge(text):
    """A cropdetect edge as a whole number from 0 to 65534; anything else (not a number, negative, too big) is NO_CROP."""
    try:
        # Whole numbers only: '12' works, '12.5' and 'nan' do not.
        value = int(text)
    # Not a whole number.
    except ValueError:
        # Unusable.
        return NO_CROP
    # Inside the range the store can hold, below the NO_CROP marker.
    return value if 0 <= value < NO_CROP else NO_CROP


# Convert text to a 16-bit whole number for a score from 0 to 1 (clamped); unreadable becomes 0.
# `value == value` is False only for NaN (not a number).
def _unit(text):
    """A score 0 to 1 as a 16-bit whole number; anything unreadable is 0."""
    try:
        # Text to a float; text that is not a number raises ValueError.
        value = float(text)
    # float() raises ValueError for text that is not a number.
    except ValueError:
        # Unreadable becomes 0.
        return 0
    # Clamp to 0..1, scale to 0..65535, and treat NaN as 0.
    return round(min(max(value, 0.0), 1.0) * 65535) if value == value else 0


# Convert text to a whole per cent clamped to 0..100; unreadable becomes 0. OverflowError covers 'inf' passed to int().
def _percent(text):
    """A whole per cent 0 to 100; anything unreadable is 0."""
    try:
        # float() first, because the text may be '3.5'; int() then drops the fraction.
        value = int(float(text))
    # Unreadable text or infinity.
    except (ValueError, OverflowError):
        # Becomes 0.
        return 0
    # Clamp to 0..100.
    return min(max(value, 0), 100)


# Read the sound pass text and return one whole number (tenths of a dB) per 10 ms block. Same caps as the picture reader.
# Raises ValueError when over the size cap or MAX_BINS.
def parse_levels(path, cap=TEXT_CAP):
    """The loudness of every 10 ms as tenths of a dB (a whole number, -1000 for silence), read line by line."""
    # Collected levels.
    levels = []
    # Bytes read so far.
    read = 0
    # Read the sound text as bytes.
    with open(path, 'rb') as text:
        # One line at a time.
        for raw in text:
            # Count the bytes read.
            read += len(raw)
            # Over the size cap.
            if read > cap:
                # Stop with a plain sentence.
                raise ValueError('The sound analysis printed more than expected, so it was stopped.')
            # Decode and trim.
            line = raw.decode('ascii', errors='replace').strip()
            # Only the RMS level lines matter.
            if line.startswith('lavfi.astats.Overall.RMS_level='):
                # Refuse more than 36 million blocks (about 100 hours).
                if len(levels) >= MAX_BINS:
                    # Over the bin limit.
                    raise ValueError('This file has more sound than can be analysed.')
                # Text after the '=' converted to tenths of a dB.
                levels.append(_tenths(line.split('=', 1)[1]))
    # One entry per 10 ms block.
    return levels


# Convert dB text to whole tenths of a dB from -1000 (silence) to 0. '-inf', 'nan' and unreadable text are silence, as is any
# level below -100 dB.
def _tenths(text):
    """dB text as whole tenths of a dB between -1000 and 0; '-inf', 'nan' and rubbish are silence."""
    try:
        # Text to a float.
        value = float(text)
    # Not a number.
    except ValueError:
        # Not a number at all.
        return -1000
    # `value != value` is True only for NaN; a level below -100 dB (including -inf) is also treated as silence.
    if value != value or value < -100:
        # Silence.
        return -1000
    # Levels above 0 dB are clamped to 0 (rounding noise); the result is in tenths.
    return round(min(value, 0.0) * 10)


# The analysis: ties the probes, the two FFmpeg passes and the store together.
# ---------------------------------------------------------------- the analysis

# Describe the progress steps: (key, words, kind, size) as job_progress.begin expects; the last item is a weight here, not real bytes.
# Picture listing and sound take about `seconds` weight units each;
# the picture pass about ten times that. Returns [] when there is nothing to do.
def _plan(hasp, hass, seconds):
    """The steps for the progress lines, weighted by how long each takes (pictures about ten times the sound)."""
    # Listing the picture times is quick: weight one per second of media.
    steps = [('list', 'Listing the pictures', 'read', max(int(seconds), 1))] if hasp else []
    # Picture pass: weight ten times the length.
    if hasp:
        # The picture pass is ten times the weight of the sound pass.
        steps.append(('pictures', 'Looking at the pictures', 'read', max(int(seconds * 10), 1)))
    # Sound pass.
    if hass:
        # The sound pass.
        steps.append(('sound', 'Listening to the sound', 'read', max(int(seconds), 1)))
    # The list of steps.
    return steps


# The suggestion settings that came with the job, checked and completed; the defaults when none came or they cannot be used.
# The summary in the .meedyameta file is only used when it covers these.
def _settings_in_use(job):
    """The checked suggestion settings of a job (the defaults when there are none or they are not usable)."""
    # Imported here: chapter_suggest imports this module's neighbours, not this one, but only this step needs it.
    import chapter_suggest
    try:
        # The sheet's own settings, completed with the safe defaults.
        return chapter_suggest.settings_from(job.get('settings'))
    # Settings that cannot be used: judge the summary by the defaults.
    except ValueError:
        # The safe defaults.
        return chapter_suggest.settings_from(None)


# The worker's analysis of one file. Order: validate the job, remove old leftovers, probe the file, choose the sound track,
# answer from a complete stored result if one exists, otherwise run the picture pass then the sound pass in a private work folder,
# write the store atomically, trim the cache. The work folder is always removed. Raises Stopped, or ValueError with one plain
# sentence. Side effects: runs ffprobe/ffmpeg, writes the cache folder, prints progress lines when `progress` is true.
def analyse(job, tools, progress=True):
    """`--chapter-analyse`: read the file once and keep the signals.

    job: {'source', 'cache' (an absolute folder), 'startNs', 'endNs', 'soundTrack' (stream number), 'threads',
    'stallSeconds'}. Returns {'key', 'cached', 'partial', 'notes', 'summary'}, where `summary` says what the store holds
    ('pictures', 'frameNs', 'hasSound', 'soundRate', 'duration', 'startNs', 'endNs', 'pictureUntilNs', 'soundUntilNs',
    'soundLanguage', 'soundTracks'). The signals themselves stay in the cache folder (`chapter_suggest` reads them).
    A stop keeps what was read as a partial result (`partial` true, with the times it covers); it raises Stopped when
    nothing was read. ValueError carries one plain sentence when the file cannot be analysed."""
    # Both tool paths must be given.
    if not isinstance(tools, dict) or not tools.get('ffmpeg') or not tools.get('ffprobe'):
        # Both ffmpeg and ffprobe paths are needed.
        raise ValueError('The media tools were not given to the job.')
    # Check the job and unpack its numbers.
    path, folder, start, end, track, threads, stall = check_job(job)
    # A job for black-bar stretches needs the crop numbers and has no use for the sound: the picture pass alone is run, and only a
    # store that holds crop numbers answers it (a store rebuilt from a summary has none).
    need_crop, pictures_only = job.get('needCrop') is True, job.get('picturesOnly') is True
    # Remove stale work folders from earlier killed runs.
    sweep_leftovers(folder)
    # Whole-file facts: duration, picture length, video stream number and whether there is video.
    info = chapter_files.probe_summary(path, tools)
    # The sound tracks.
    sounds = probe_sound(path, tools)
    # A track the person asked for by stream number (None if not asked).
    chosen = next((item for item in sounds if item['index'] == track), None) if track is not None else None
    # Asked for a track that does not exist.
    if track is not None and chosen is None:
        # The asked-for track is not in the file.
        raise ValueError('That sound track does not exist.')
    # Default to the first sound track when none was asked for.
    chosen = chosen or (sounds[0] if sounds else None)
    # A pictures-only job looks at no sound.
    chosen = None if pictures_only else chosen
    # Picture stream number, or None for a sound-only file.
    video_index = info['videoIndex'] if info['hasVideo'] else None
    # No pictures and no sound: nothing to analyse.
    if video_index is None and chosen is None:
        # Nothing to analyse.
        raise ValueError(REFUSE_BOTH)
    # Length of the file in seconds (as ffprobe reports it).
    duration = info['duration']
    # The end of the range: the person's choice or the file's end.
    range_end = end if end is not None else duration
    # The file's size and fingerprint: they name the file whatever its path (D-348) and are read once.
    facts = file_facts(path)
    # The store name for exactly this file, range, tracks and FFmpeg.
    key = cache_key(path, start, end, video_index, chosen['index'] if chosen else None, tools, facts)
    # Notes to show the person (a part could not be read).
    summary_notes = []
    # Run Log lines about the summary in the .meedyameta file (counts and settings only, D-272).
    summary_log = []
    # The settings in use, to tell whether a stored summary can answer them (the defaults when none were sent).
    in_use = _settings_in_use(job)
    # The summary in the .meedyameta file belongs to a whole-file analysis only.
    whole = start == 0 and end is None
    # The two switches the app sends: keep a summary after a scan, and read one (follows 'Read .meedyameta files beside media').
    keeping, reading = whole and job.get('keepSummary') is True, whole and job.get('readSummary') is True
    # A summary has no crop numbers and is made from both passes, so a crop job neither reads nor keeps one.
    keeping, reading = keeping and not need_crop and not pictures_only, reading and not need_crop
    # The helper that seals and opens the block; a build without it has the feature off.
    helper = chapter_summary.helper_path(tools) if (keeping or reading) else None
    # Say so once when the feature is wanted and cannot work.
    if (keeping or reading) and helper is None:
        # The Run Log line.
        chapter_summary.note(summary_log, chapter_summary.LINE_NO_HELPER)
    # What the summary needs to know about this file and this analysis.
    summary_facts = {'analyser': VERSION, 'ffmpeg': chapter_summary.ffmpeg_major(tool_version(tools)), 'bytes': facts[0],
                     'fingerprint': facts[1], 'duration': duration, 'mtime': os.stat(path).st_mtime_ns,
                     'video': video_index, 'sound': chosen['index'] if chosen else None, 'sounds': [s['index'] for s in sounds],
                     'frameNs': info['frameNs'], 'rate': chosen['rate'] if chosen else 0}
    # Where a complete result would be.
    cached = store_path(folder, key)
    # Reuse a complete result that is a plain file.
    if cached.is_file() and not cached.is_symlink():
        # A damaged store is not fatal: fall through and measure again.
        try:
            # Read and validate the stored result.
            found = read_store(cached)
            # A crop job is answered only by a store that holds crop numbers for every picture.
            holds_crop = not need_crop or not found.times or len(found.crop) == 4 * len(found.times)
            # A store rebuilt from a summary answers only the settings inside its floors; others are looked at again.
            if holds_crop and chapter_summary.uncovered(found.header.get('floors'), in_use) is None:
                # Mark it recently used.
                os.utime(cached)
                # Mark it recently used and answer without running FFmpeg.
                return _answer(key, found, True, False, summary_notes, summary_log)
        # read_store raises ValueError for a damaged file.
        except ValueError:
            # The stored file is damaged: measure again.
            pass
    # Next the summary kept in the .meedyameta file, when the person allows reading it (a whole-file request only).
    if reading and helper is not None:
        # Never raises: any trouble means 'no summary'.
        rebuilt = chapter_summary.read(path, chapter_summary.identity_for(path, facts[0], duration, facts[1]), summary_facts,
                                       helper, in_use, summary_log)
        # A usable summary: make the store from it and answer without reading the file.
        if rebuilt is not None:
            # The header additions (flash distances, floors) and the arrays.
            extra, times, scene, black, signature, levels = rebuilt
            # Everything the later steps need, as a full scan would have stored it (no path of the summary, no language).
            header = {'source': str(path), 'startNs': 0, 'endNs': range_end, 'duration': duration, 'frameNs': info['frameNs'],
                      'hasPictures': video_index is not None, 'pictureUntilNs': range_end if video_index is not None else None,
                      'hasSound': chosen is not None and bool(levels), 'soundUntilNs': range_end if levels else None,
                      'soundRate': chosen['rate'] if chosen else 0, 'soundLanguage': chosen['language'] if chosen else '',
                      'soundTrack': chosen['index'] if chosen else None, 'soundTracks': [s['index'] for s in sounds],
                      'partial': False, 'ffmpeg': tool_version(tools), **extra}
            # The same name a full scan would give it.
            target = store_path(folder, key)
            # Write it atomically, like any store.
            write_store(target, header, times, scene, black, signature, levels)
            # Keep the cache within its limits.
            trim_cache(folder, keep=target)
            # Read it back and answer.
            return _answer(key, read_store(target), True, False, summary_notes, summary_log)
    # mkdtemp creates a unique private folder; mode is then set to owner-only.
    work = Path(tempfile.mkdtemp(prefix=WORK_PREFIX, dir=folder))
    # Owner-only permissions for the work folder.
    os.chmod(work, 0o700)
    # The progress helper, if one was started.
    tracker = None
    # try/finally: the work folder is removed and progress ended however the analysis ends.
    try:
        # Length to analyse in seconds, at least 1 so no division by zero.
        seconds = max(((range_end or 0) - start) / NS, 1)
        # Progress lines are optional (tests turn them off).
        if progress:
            # Weights follow the steps; True/False say which streams exist.
            tracker = job_progress.begin(_plan(video_index is not None, chosen is not None, seconds))
        # True if a stop request ended the picture pass.
        stopped = False
        # Defaults for a sound-only file: empty picture lists. `until_pictures` is how far the pictures cover.
        times, scene, black, signature, crop, until_pictures = [], [], [], b'', [], start
        # The size the pictures were looked at (the crop numbers are in it); unknown until the picture pass has run.
        looked = None
        # Only when the file has a picture stream.
        if video_index is not None:
            try:
                # Run the picture pass; returns the numbers and whether it was stopped.
                times, scene, black, signature, crop, stopped = _pictures(path, tools, video_index, start, end, threads,
                                                                         stall, work, progress)
                # The looked-at size; if it cannot be read the crop numbers cannot be placed, so none are kept.
                try:
                    # Width and height of the looked-at pictures.
                    looked = look_size(path, tools, video_index)
                # No size from ffprobe.
                except (ValueError, OSError):
                    # Keep the other numbers, drop the crop.
                    crop = []
                # If stopped, the pictures cover up to the last picture read (plus one picture length); else the whole range.
                until_pictures = (times[-1] + (info['frameNs'] or 0)) if times and stopped else range_end
            # The pictures could not be read.
            except ValueError as error:
                # With no sound either, the whole job fails with one sentence.
                if chosen is None:
                    # Join the two sentences so the person sees why nothing could be read.
                    raise ValueError(REFUSE_PICTURES + ' ' + str(error)) from error
                # Otherwise carry on with sound only, and note why.
                summary_notes.append(REFUSE_PICTURES)
                # Forget the pictures completely.
                video_index, times, scene, black, signature, crop = None, [], [], [], b'', []
        # Sound results, how far they cover, and whether the sound pass was stopped.
        levels, until_sound, sound_stopped = [], start, False
        # Skip the sound pass if the picture pass was already stopped.
        if chosen is not None and not stopped:
            try:
                # Run the sound pass.
                levels, sound_stopped = _sound(path, tools, chosen['index'], start, end, range_end, stall, work, progress)
                # If stopped, the sound covers only the bins read; else the whole range.
                until_sound = start + len(levels) * BIN_NS if sound_stopped else range_end
            # The sound could not be read.
            except ValueError as error:
                # With no pictures either, fail.
                if video_index is None:
                    # Join the two sentences so the person sees why nothing could be read.
                    raise ValueError(REFUSE_BOTH + ' ' + str(error)) from error
                # Otherwise carry on with pictures only, and note why.
                summary_notes.append(REFUSE_SOUND)
                # Forget the sound.
                chosen, levels = None, []
        # Either pass being stopped makes the result partial.
        stopped = stopped or sound_stopped
        # Stopped with nothing read: report a stop, not an empty result.
        if stopped and not times and not levels:
            # A stop with nothing read.
            raise Stopped('Stopped at your request.')
        # Everything the later steps need to know about this analysis, stored with the numbers.
        header = {'source': str(path), 'startNs': start, 'endNs': range_end, 'duration': duration,
                  'frameNs': info['frameNs'], 'hasPictures': video_index is not None,
                  'pictureUntilNs': until_pictures if video_index is not None else None,
                  'hasSound': chosen is not None and bool(levels), 'soundUntilNs': until_sound if levels else None,
                  'soundRate': chosen['rate'] if chosen else 0, 'soundLanguage': chosen['language'] if chosen else '',
                  'soundTrack': chosen['index'] if chosen else None, 'soundTracks': [s['index'] for s in sounds],
                  'partial': stopped, 'ffmpeg': tool_version(tools)}
        # Where the crop numbers are measured, so a reader can place them.
        if looked is not None and crop:
            # The looked-at width and height.
            header.update(lookWidth=looked[0], lookHeight=looked[1])
        # A partial result is saved under the '-partial' name, so a complete one is never replaced by it.
        target = store_path(folder, key, stopped)
        # Write the file atomically.
        write_store(target, header, times, scene, black, signature, levels, crop)
        # Keep the cache within its limits, never removing the new file.
        trim_cache(folder, keep=target)
        # A complete scan of the whole file with every part read: keep a summary in the .meedyameta file when the person asked for that.
        if keeping and helper is not None and not stopped and not summary_notes and (times or levels):
            # Never raises; says in the Run Log what was kept or why not.
            chapter_summary.keep(path, chapter_summary.identity_for(path, facts[0], duration, facts[1]), summary_facts,
                                 (times, scene, black, signature, levels), helper, tools, summary_log)
        # Read it back through read_store so the answer reflects exactly what was saved.
        return _answer(key, read_store(target), False, stopped, summary_notes, summary_log)
    finally:
        # End the progress helper first.
        if tracker is not None:
            # Stop the progress helper.
            job_progress.end()
        # Always remove the work folder, even after an error or a stop.
        shutil.rmtree(work, ignore_errors=True)


# Build the reply of analyse(): the store key, whether it came from the cache, whether it is partial, any notes, and a summary.
# `coveredUntilNs` is the earlier of the two covered times (picture and sound), None when neither is known.
def _answer(key, found, cached, partial, notes, log=None):
    """The reply of `analyse`: the key and a short summary; the numbers stay in the store. `summaryLog` holds the Run Log lines about
    the summary in the .meedyameta file (counts and settings only)."""
    # The stored header.
    header = found.header
    # Which cover times exist.
    until = [value for value in (header.get('pictureUntilNs'), header.get('soundUntilNs')) if value is not None]
    # The partial flag is true if either the store or this run says so.
    return {'key': key, 'cached': cached, 'partial': bool(header.get('partial')) or partial, 'notes': notes,
            'summaryLog': list(log or []),
            'summary': {'pictures': len(found.times), 'levels': len(found.levels),
                        'hasPictures': header.get('hasPictures', False), 'hasSound': header.get('hasSound', False),
                        'frameNs': header.get('frameNs'), 'duration': header.get('duration'),
                        'startNs': header.get('startNs'), 'endNs': header.get('endNs'),
                        'coveredUntilNs': min(until) if until else None,
                        'soundRate': header.get('soundRate'), 'soundLanguage': header.get('soundLanguage'),
                        'soundTrack': header.get('soundTrack'), 'soundTracks': header.get('soundTracks', [])}}


# The size of a video stream as stored, and its quarter-turn rotation in degrees (0 when none). Returns (width, height, turn),
# where width and height are the stored ones (not swapped). Raises ValueError when ffprobe gives no usable size. Side effect:
# runs ffprobe, which only reads.
def stream_size(path, tools, index):
    """(width, height, turn) of video stream `index`: the stored size and the rotation in degrees."""
    # Ask only for the size and any rotation; the stream number is forced to int.
    data = json.loads(chapter_files._run([tools['ffprobe'], '-v', 'error', '-select_streams', str(int(index)), '-show_entries',
                                          'stream=width,height:stream_side_data=rotation:stream_tags=rotate', '-of', 'json', str(path)]))
    # The one stream asked for.
    streams = data.get('streams') or [{}]
    # Its own size, only when both are whole positive numbers.
    width, height = streams[0].get('width'), streams[0].get('height')
    # A usable size is needed to say where the pictures' edges are.
    if not all(isinstance(item, int) and not isinstance(item, bool) and 0 < item < 65535 for item in (width, height)):
        # No size.
        raise ValueError('The size of the pictures could not be read.')
    # The rotation, from side data or the old 'rotate' tag (degrees), 0 when absent or not a number.
    turn = 0
    # Side data first, then the tag.
    for source in list(streams[0].get('side_data_list') or []) + [streams[0].get('tags') or {}]:
        # Either key may hold it.
        value = source.get('rotation', source.get('rotate')) if isinstance(source, dict) else None
        # Numbers and numeric text both count.
        try:
            # Degrees as a whole number.
            turn = int(float(value))
            # The first one found wins.
            break
        # Absent or not a number.
        except (TypeError, ValueError):
            # Try the next place.
            continue
    # The stored size and the turn.
    return width, height, turn


# The size of the pictures the picture pass looks at for a stream: the stored size (swapped for a quarter-turn rotation, which
# FFmpeg applies first) scaled to at most LOOK_HEIGHT high, the width rounded to a multiple of 2 as scale=-2 does.
# Returns (width, height). Raises ValueError as stream_size does.
def look_size(path, tools, index):
    """(width, height) of the pictures the picture pass looks at for stream `index`."""
    # Stored size and rotation.
    width, height, turn = stream_size(path, tools, index)
    # A quarter turn swaps width and height before scaling.
    if turn % 180 == 90:
        # Swap.
        width, height = height, width
    # The looked-at height, never more than LOOK_HEIGHT.
    look_height = min(LOOK_HEIGHT, height)
    # Width in proportion, rounded to the nearest multiple of 2 (halves round up), at least 2.
    look_width = max(2, int(look_height * width / height / 2 + 0.5) * 2)
    # The size.
    return look_width, look_height


# The picture pass. Lists the picture times from the file's own packet stamps first, then has FFmpeg print the scene and black
# numbers and write the grey signature. Returns (times ns, scene scores, black per cents, signature bytes, crop numbers, stopped). Raises
# ValueError for an empty list, too many pictures, an FFmpeg failure or a count that does not match the list.
def _pictures(path, tools, index, start, end, threads, stall, work, progress):
    """The picture pass. Returns (times in ns, scene scores, black per cents, signature bytes, crop numbers (four a picture), stopped)."""
    # Presentation times of every picture of the stream (seconds), from chapter_files.
    all_times = chapter_files.frame_times(path, tools, index)
    # No pictures at all.
    if not all_times:
        # The file lists no pictures.
        raise ValueError('The picture list of the file is empty.')
    # Convert to whole nanoseconds.
    ns_times = [chapters.seconds_to_ns(item) for item in all_times]
    # Index of the first picture at or after the start.
    first = bisect_left(ns_times, start)
    # Index one past the last picture before the end.
    last = bisect_left(ns_times, end) if end is not None else len(ns_times)
    # How many pictures FFmpeg should produce for the range.
    expected = last - first
    # The range holds no picture.
    if expected <= 0:
        # The range contains no pictures.
        raise ValueError('There are no pictures in the chosen range.')
    # Refuse an unreasonably large count.
    if expected > MAX_FRAMES:
        # More pictures than the limit.
        raise ValueError('This file has more pictures than can be analysed.')
    # Tell the progress lines the picture pass has begun.
    job_progress.step('pictures')
    # stats: text FFmpeg prints; raw: the signature bytes, 144 per picture.
    stats, raw = work / 'pictures.txt', work / 'signature.raw'
    # One FFmpeg run with two outputs: [s] goes to the null muxer (only its printed metadata matters), [g] goes to a raw file.
    # '-fps_mode passthrough' keeps one output picture per input picture (no duplicates or drops), so counts match the list.
    arguments = [tools['ffmpeg'], '-nostdin', '-v', 'error', '-threads', threads, *_range_arguments(start, end),
                 '-i', path, '-filter_complex', picture_graph(index), '-map', '[s]', '-fps_mode', 'passthrough',
                 '-f', 'null', '-', '-map', '[g]', '-fps_mode', 'passthrough', '-f', 'rawvideo', raw]
    # FFmpeg's printed metadata goes to the stats file via its standard output.
    with open(stats, 'wb') as out:
        # Start FFmpeg at low priority.
        process = _start(arguments, out)
        # Progress is the raw file's size divided by the bytes expected; 144 bytes a picture times the expected count.
        state = _watch(process, (stats, raw), lambda: _size(raw) / SIGNATURE / expected,
                       job_progress.inner if progress else None, stall)
    # A finished run with a failure exit code is an error; a stopped run is judged below.
    if state == 'done' and process.returncode:
        # FFmpeg ended with an error.
        raise ValueError('FFmpeg could not read the pictures.')
    # Read the printed numbers.
    scene, black, crop = parse_picture_stats(stats, with_crop=True)
    # The raw signature bytes, if FFmpeg got far enough to create the file.
    signature = raw.read_bytes() if raw.exists() else b''
    # Use only complete pictures present in both outputs.
    count = min(len(scene), len(signature) // SIGNATURE)
    # A run that finished by itself must match the list within 1 per cent (at least 2 pictures).
    if state == 'done':
        # A larger difference means FFmpeg and the list disagree about the pictures: refuse rather than guess.
        if abs(count - expected) > max(2, expected // 100):
            # FFmpeg's count and the file's list differ too much.
            raise ValueError(f'FFmpeg gave {count} pictures where the file lists {expected}.')
        # Never more than listed.
        count = min(count, expected)
    # A stopped run with nothing read returns an empty, stopped result.
    elif count == 0:
        # Nothing was read before the stop.
        return [], [], [], b'', [], True
    # Cut everything to `count` pictures so the lists have equal length.
    return (ns_times[first:first + count], scene[:count], black[:count], signature[:count * SIGNATURE],
            crop[:count * 4], state == 'stopped')


# The sound pass. Returns (levels in tenths of a dB, stopped). Raises ValueError on an FFmpeg failure. Side effect: runs ffmpeg.
def _sound(path, tools, index, start, end, range_end, stall, work, progress):
    """The sound pass. Returns (levels in tenths of a dB, stopped)."""
    # Tell the progress lines the sound pass has begun.
    job_progress.step('sound')
    # Text file for the printed levels.
    stats = work / 'sound.txt'
    # Select the one sound stream by number (forced to int) and apply the level filter; the output is discarded (null muxer).
    arguments = [tools['ffmpeg'], '-nostdin', '-v', 'error', '-threads', 1, *_range_arguments(start, end), '-i', path,
                 '-map', f'0:{int(index)}', '-af', SOUND_FILTER, '-f', 'null', '-']
    # Number of 10 ms blocks expected, or None when the range end is unknown.
    wanted = ((range_end - start) / BIN_NS) if range_end else None
    # The levels are printed to the stats file.
    with open(stats, 'wb') as out:
        # Start FFmpeg at low priority.
        process = _start(arguments, out)
        # Progress estimate: about 75 bytes of text per block (an estimate; reason not recorded).
        state = _watch(process, (stats,), (lambda: _size(stats) / 75 / wanted) if wanted else (lambda: None),
                       job_progress.inner if progress else None, stall)
    # Fail on an error exit after a normal finish.
    if state == 'done' and process.returncode:
        # FFmpeg ended with an error.
        raise ValueError('FFmpeg could not read the sound.')
    # Parse the printed text; the second item says whether a stop request ended the run.
    return parse_levels(stats), state == 'stopped'


# The worker's --chapter-analyse entry point.
def analyse_job(job):
    """The worker's `--chapter-analyse`: make the stop handler ready, then analyse. `job['tools']` is the worker's own."""
    # Make Stop work properly before the long run begins.
    install_stop_handler()
    # The tool paths are supplied inside the job by the worker.
    return analyse(job, job['tools'])
