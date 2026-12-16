# Read the chapters of a file, and (later packages) save changed chapters without a full remux.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Package C1 of docs/plans/chapter-editor-and-release-items.md: reading, for every format the editor opens.

MKV, WebM and MKA are read with `mkvextract chapters`; MP4, M4A, M4V and MOV with this module's own box reader (it
sees every chapter track, one for each language, which FFprobe does not: D-121); MP3 through FFprobe; FLAC and Ogg
from their Vorbis comments, read here (FFmpeg's own reader loses the name of the last chapter, and its Ogg writer
writes wrong times: docs/plans/chapter-editor-and-release-items.md section 11).

`tools` is a dictionary of program paths: ffprobe, and mkvextract for Matroska. Nothing is ever written here by the
reading functions, and the files are only opened for reading.
"""
# Fraction does exact rational arithmetic, so frame rates such as 24000/1001 and times never pick up float error.
from fractions import Fraction
# json reads the JSON that ffprobe prints and the job dictionaries the worker passes in.
import json
# os is used for os.fstat, which reports how big a program's output file has grown so far.
import os
# Path gives suffix and absolute-path handling that does not depend on string slicing.
from pathlib import Path
# re matches the CHAPTERnn / CHAPTERnnNAME comment names in FLAC and Ogg files.
import re
# struct unpacks the big-endian and little-endian binary fields of MP4 boxes and Vorbis comment blocks.
import struct
# subprocess starts ffprobe and mkvextract (see _run); no shell is used, so file names are never parsed as shell text.
import subprocess
# tempfile gives anonymous scratch files for program output, and a scratch folder for the check's trial frames.
import tempfile
# threading.local keeps the per-thread time limit that `bounded` sets.
import threading
# time.monotonic is a clock that never goes backwards, which is what a deadline needs.
import time

# The app's own modules: the MP4 chapter-track reader and writer helpers.
import chapter_mp4
# The ID3 (MP3) tag reader for chapters.
import chapter_sound
# The chapter model itself (documents, editions, checks), which never touches files.
import chapters
# plain_damage is a decorator that turns low-level parse errors into a plain ValueError (see damaged_input.py).
from damaged_input import plain_damage
# The MP4 box-walking helpers (atoms, movie index) shared with the library features, imported under the short name `library`.
import library_metadata as library
# Sample-table and track helpers for MP4 files.
import mp4_edits

# File name endings by container family, all lower case because callers lower-case the suffix before comparing.
MATROSKA = ('.mkv', '.mka', '.mk3d', '.webm')
# MP4-style containers (ISO base media / QuickTime): read by this module's own box reader.
QUICKTIME = ('.mp4', '.m4a', '.m4v', '.mov')
# FLAC and the Ogg family: the chapters live in Vorbis comments.
VORBIS = ('.flac', '.ogg', '.oga', '.opus')
# MP3 (ID3v2 CHAP frames). A one-item tuple, so the `in` test below works the same as for the other families.
MP3 = ('.mp3',)
# Every ending the chapter editor can open. Tuple concatenation builds it from the four lists above.
EDITABLE = MATROSKA + QUICKTIME + MP3 + VORBIS
# The largest comment block read from a FLAC or Ogg file: 8 << 20 shifts 8 left by 20 bits, that is 8 MiB. A bigger one is refused rather than read into memory.
LARGEST_COMMENT = 8 << 20


# Map a file name to the short output name (family) that the checks, loss lists and savers share. Input: a path or name.
# Output: one of the strings in the docstring. Raises ValueError for any other ending (no side effects). Note that
# '.mka' and '.mk3d' count as mkv and '.m4v' as mp4, so the later code has only a few cases to handle.
def family(path):
    """The short output name the checks and loss lists use: mkv, webm, mp4, m4a, mov, mp3, flac or ogg."""
    # Lower-case the ending so 'Movie.MKV' and 'movie.mkv' are treated the same; suffix includes the dot.
    suffix = Path(path).suffix.lower()
    # WebM is its own family because it is a restricted Matroska (fewer chapter features are allowed).
    if suffix == '.webm':
        # WebM is reported on its own, not as mkv.
        return 'webm'
    # Matroska audio (.mka) and 3D (.mk3d) files share the Matroska chapter rules, so they report as mkv.
    if suffix in ('.mkv', '.mka', '.mk3d'):
        # mkv, mka and mk3d all report as mkv.
        return 'mkv'
    # .m4v is Apple's video flavour of MP4, so it is treated as plain mp4 here.
    if suffix == '.m4v':
        # .m4v reports as mp4.
        return 'mp4'
    # These three endings are already the family name once the dot is removed (suffix[1:]).
    if suffix in ('.mp4', '.m4a', '.mov'):
        # Drops the leading dot: '.mp4' gives 'mp4', '.m4a' gives 'm4a', '.mov' gives 'mov'.
        return suffix[1:]
    # MP3 has one family name.
    if suffix == '.mp3':
        # MP3.
        return 'mp3'
    # FLAC has one family name.
    if suffix == '.flac':
        # FLAC.
        return 'flac'
    # .ogg, .oga and .opus are all Ogg containers, which share one chapter format (Vorbis comments).
    if suffix in ('.ogg', '.oga', '.opus'):
        # .ogg, .oga and .opus all report as ogg.
        return 'ogg'
    # Any other ending is not an editable chapter file: refuse in plain words (D-092 plain ValueError messages).
    raise ValueError('Chapters can be edited in MKV, WebM, MP4, M4A, M4V, MOV, MP3, FLAC and Ogg files.')


# Describe a file by the numbers that change when it is replaced or rewritten. Input: a path. Output: a list
# [device, inode, size, modification time ns, status-change time ns, link count]. lstat does not follow a symbolic link, so a
# link is described as itself. Callers compare two of these lists to be sure the file is unchanged between read and save.
def revision(path):
    """The identity and times of a file, as remux_helper.file_revision gives them (the Trash step checks it)."""
    # lstat reads the file's own metadata without opening it.
    info = Path(path).lstat()
    # Build the list in a fixed order; the order matters because callers compare whole lists for equality.
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_nlink]


# Default time limit in seconds for a bounded read (the Properties read): two minutes.
RUN_LIMIT = 120
# Default cap on a program's output: 64 MiB, written as 64 * 1024 * 1024 bytes.
RUN_CAP = 64 * 1024 * 1024
# threading.local gives each thread its own `.values`, so a bound set in one thread never leaks into another thread.
_bounds = threading.local()


# Context manager (a class with __enter__ and __exit__ that a `with` statement calls) that sets the limit and cap for
# _run for the duration of the with-block, in the current thread only. Restores whatever was set before, so blocks nest.
class bounded:
    """`with chapter_files.bounded(limit, cap):` gives every `_run` in this thread a time limit and an output cap (the
    Properties read uses it). Everywhere else `_run` has none: listing the packet times of an 80 GB file takes as long as
    it takes, and nothing here may fail it for being slow."""

    # Remember the pair so __enter__ can publish it later; defaults come from RUN_LIMIT and RUN_CAP.
    def __init__(self, limit=RUN_LIMIT, cap=RUN_CAP):
        # Store the (seconds, bytes) pair on the object.
        self.values = (limit, cap)

    # Called when the with-block starts.
    def __enter__(self):
        # Keep whatever bound was active before (None when there was none) so __exit__ can put it back.
        self.before = getattr(_bounds, 'values', None)
        # Turn this block's bound on for this thread.
        _bounds.values = self.values

    # Called when the with-block ends, even when an error was raised inside it; `*unused` ignores the error details.
    def __exit__(self, *unused):
        # Put back the earlier bound (or None), so code after the block is unbounded again.
        _bounds.values = self.before


# The most error text (stderr) a bounded run may print before it is stopped, in bytes: 4 MB (#379).
ERROR_TEXT_CAP = 4 * 1024 * 1024


# Run a program and return its standard output as bytes. Inputs: the argument list (each item is turned into text, so
# Path objects are fine) and an optional time limit in seconds and output cap in bytes; with neither given, the values of
# the enclosing `bounded` block are used, and with no block there is no limit. Raises ValueError with a short plain
# message when the program is killed for the limit or cap, or exits with a non-zero status (the message is its own error
# text). Side effects: starts a process; uses two anonymous temporary files for its output.
# Limits: the size cap is also checked once after the program exits, so output over the cap is refused with an error
# and is never cut short silently.
def _run(arguments, limit=None, cap=None):
    """Run a program for its output. Inside `bounded(...)` (or with `limit` and `cap` given) it is stopped when it runs on
    or prints more than the cap; the output goes to a file while it runs, so memory holds at most `cap` bytes."""
    # Take the thread's bound (a (limit, cap) pair) when one is set, else (None, None), meaning no limit.
    default = getattr(_bounds, 'values', None) or (None, None)
    # An explicit argument beats the thread's bound; `None` means "not given".
    limit = default[0] if limit is None else limit
    # Same rule for the output cap.
    cap = default[1] if cap is None else cap
    # Two anonymous temporary files (deleted on close) hold stdout and stderr, so a program that prints a lot never fills memory or blocks on a full pipe.
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        # Start the program without a shell. stdin is closed (DEVNULL) so a tool that asks a question cannot hang; its output goes to the files above.
        process = subprocess.Popen(list(map(str, arguments)), stdin=subprocess.DEVNULL, stdout=out, stderr=err)
        # Just the program's file name, used in error messages instead of the whole path.
        name = Path(str(arguments[0])).name
        # The moment after which the program is killed, on the monotonic clock; None when there is no limit.
        deadline = time.monotonic() + limit if limit else None
        # poll() returns None while the process is still running, and its exit code once it has finished.
        while process.poll() is None:
            # Stop when the deadline has passed, or when the stdout file has grown past the cap (os.fstat on its descriptor reports its current size).
            # A bounded run also caps the error text, so a program that chatters on stderr cannot fill the disk during the limit (#379).
            if cap and os.fstat(err.fileno()).st_size > ERROR_TEXT_CAP:
                process.kill()
                process.wait()
                raise ValueError(f'{name} printed more than {ERROR_TEXT_CAP // (1024 * 1024)} MB of error text, so it was stopped.')
            if (deadline is not None and time.monotonic() > deadline) or (cap and os.fstat(out.fileno()).st_size > cap):
                # Kill the program that ran too long or printed too much.
                process.kill()
                # Collect the dead process so it does not stay behind as a zombie entry.
                process.wait()
                # Say which program failed and which limit it broke; `limit or 0` and `cap or 0` keep the f-string from failing when one of them is None.
                raise ValueError(f'{name} did not finish within {int(limit or 0)} s or printed more than '
                                 f'{(cap or 0) // (1024 * 1024)} MB.')
            # Wait 20 ms between checks: short enough to react quickly, long enough not to use a whole processor core.
            time.sleep(0.02)
        # The program may have ended between two checks with more than the cap written; the loop above would not have seen it (#440), so test once more.
        if cap and os.fstat(out.fileno()).st_size > cap:
            # Same message as the in-loop case, so the person gets the clear "too large" wording instead of a parse error.
            raise ValueError(f'{name} did not finish within {int(limit or 0)} s or printed more than '
                             f'{(cap or 0) // (1024 * 1024)} MB.')
        # Go back to the start of the stdout file to read what the program wrote.
        out.seek(0)
        # Read at most cap+1 bytes (one extra byte is enough to see an oversize output); -1 means read everything when there is no cap.
        stdout = out.read(cap + 1 if cap else -1)
        # Same rewind for the stderr file.
        err.seek(0)
        # Keep at most 64 KiB (4096 * 16 bytes) of error text, which is plenty for a message.
        stderr = err.read(4096 * 16)
    # A non-zero exit code means the program failed (0 is success).
    if process.returncode:
        # Build the message from the program's error text, else the start of its output, decoded leniently (errors='replace' swaps bad bytes for a marker) and trimmed to the last 400 characters, else a generic message.
        raise ValueError((stderr or stdout[:400]).decode(errors='replace').strip()[-400:] or f'{name} failed.')
    # Hand back the raw bytes of standard output; the caller parses them (usually as JSON).
    return stdout


# Ask ffprobe about the file's length and first real video track. Inputs: path and `tools` (needs 'ffprobe'). Output: the dictionary
# in the docstring. Raises ValueError (from _run) when ffprobe fails and a JSON error when its output is not JSON.
# NOTE: the docstring below lists a 'timeBase' key, but the dictionary built here has 'videoIndex' and no 'timeBase'.
def probe_summary(path, tools):
    """{'duration': ns or None, 'frameRate': 'n/d' or None, 'frameNs': ns or None, 'hasVideo': bool,
    'timeBase': Fraction} for the first picture track and the file."""
    # Run ffprobe quietly (-v error) and ask for only the fields needed, as JSON: the container duration and, per stream, its number, kind, frame rates, time base and disposition flags.
    data = json.loads(_run([tools['ffprobe'], '-v', 'error', '-show_entries',
                            'format=duration:stream=index,codec_type,avg_frame_rate,r_frame_rate,time_base,disposition',
                            '-of', 'json', path]))
    # duration is a text such as '12.345000' (seconds) or the text 'N/A'; a missing format section gives None.
    duration = data.get('format', {}).get('duration')
    # Convert seconds to whole nanoseconds exactly (via Fraction) unless ffprobe gave no usable duration.
    info = {'duration': chapters.seconds_to_ns(Fraction(duration)) if duration not in (None, 'N/A') else None,
            # The defaults for a file with no picture track: no frame rate, no video.
            'frameRate': None, 'frameNs': None, 'hasVideo': False, 'videoIndex': None}
    # Look at each stream (audio, video, subtitle ...) in the order ffprobe lists them.
    for stream in data.get('streams', []):
        # Only a real video track counts: a cover picture inside an MP3 or M4A shows up as a video stream with the attached_pic flag, and is skipped.
        if stream.get('codec_type') == 'video' and not stream.get('disposition', {}).get('attached_pic'):
            # Prefer the average frame rate; fall back to the 'real' (r_frame_rate) when it is missing or empty.
            rate = stream.get('avg_frame_rate') or stream.get('r_frame_rate')
            # Fraction('25/1') or Fraction('24000/1001') parses ffprobe's 'n/d' text exactly.
            try:
                # Turn the rate text into an exact number.
                value = Fraction(rate)
            # A rate that is missing (None), garbled or '0/0' gives 0 here instead of stopping the whole probe.
            except (ValueError, ZeroDivisionError, TypeError):
                # Zero marks "no usable rate".
                value = Fraction(0)
            # Record the video track: its number, and the rate only when it is above zero.
            info.update(hasVideo=True, videoIndex=stream.get('index'), frameRate=rate if value > 0 else None,
                        # Length of one picture in whole nanoseconds, rounded: one second divided by the rate.
                        frameNs=round(NS_PER_SECOND / value) if value > 0 else None)
            # Stop at the first video track; later ones are ignored.
            break
    # Return the summary dictionary.
    return info


# Nanoseconds in one second as a Fraction (chapters.NS is 1,000,000,000); used for exact division. Defined below probe_summary, which is fine because the name is only looked up when the function runs.
NS_PER_SECOND = Fraction(chapters.NS)


# Most pictures the sub-chapter snapping will list: 1,500,000, more than twice a 3-hour film at 60 frames a second (about 650,000).
SNAP_MAX_PICTURES = 1_500_000
# Picture lists already read in this worker, keyed by (path, size, modified time in ns), so a second Generate on the same unchanged file does not read every packet again (#476 a). At most two files are kept.
_PICTURE_CACHE = {}
# Held while the cache is read or changed, so two threads cannot drop or add entries at the same moment (#486 item 3).
_PICTURE_LOCK = threading.Lock()


# The picture times (nanoseconds) of a file, from the cache when the file is unchanged, else read with ffprobe and remembered. Raises what frame_times raises; failures are never cached.
def cached_picture_grid(source, tools, index, max_pictures):
    # The file's identity: path, size and modification time, so an edited file is read again.
    stat = os.stat(source)
    key = (str(source), stat.st_size, stat.st_mtime_ns)
    # Already read.
    with _PICTURE_LOCK:
        cached = _PICTURE_CACHE.get(key)
    if cached is not None:
        # Reuse (a copy, so a caller cannot change the cached list).
        return list(cached)
    # Read and convert to whole nanoseconds.
    grid = [chapters.seconds_to_ns(time) for time in frame_times(str(source), tools, index, max_pictures)]
    # Keep only two files: drop the oldest first.
    with _PICTURE_LOCK:
        while len(_PICTURE_CACHE) >= 2:
            _PICTURE_CACHE.pop(next(iter(_PICTURE_CACHE)))
        # Remember it.
        _PICTURE_CACHE[key] = grid
    # Return a copy.
    return list(grid)


# Longest the sub-chapter snapping lets ffprobe run: five minutes.
SNAP_LIMIT_SECONDS = 300


# Raised when the chapter step refuses for a reason that has nothing to do with the IAMF sound (D-398): the chapters or pictures
# asked for cannot be written, so making the job again without IAMF would only repeat the same refusal.
# It is both a ValueError and a RuntimeError, so every place that caught either of them before still catches it.
class ChapterRefused(ValueError, RuntimeError):
    # (Only a marker class.)
    pass


# Raised when a file has more pictures than the limit asked for.
class TooManyPictures(ChapterRefused):
    # (A refusal of the chapter step.)
    pass


# List the presentation time of every picture of the first video track, in seconds as exact Fractions, smallest first.
# Inputs: the file, the tools, and optionally the stream number (skips an extra probe). Output: a sorted list; [] when the file has
# no picture track. Raises ValueError when ffprobe fails, and TooManyPictures (a ValueError) when max_pictures is given and exceeded. This can take a long time for a big file because ffprobe has to read every packet.
def frame_times(path, tools, index=None, max_pictures=None):
    """The exact presentation time of every picture of the first picture track, as sorted Fractions of a second,
    from the file's own packet timestamps and time base (never from a rounded display value)."""
    # Find the video track number with a probe, unless the caller already knows it (index).
    info = probe_summary(path, tools) if index is None else {'videoIndex': index}
    # No picture track: nothing to list.
    if info.get('videoIndex') is None:
        # An empty list: the file has no picture track.
        return []
    # Ask ffprobe for only that stream's time base and each packet's pts (presentation time stamp, an integer count of time-base units).
    data = json.loads(_run([tools['ffprobe'], '-v', 'error', '-select_streams', str(info['videoIndex']),
                            '-show_entries', 'stream=time_base:packet=pts', '-of', 'json=compact=1', path]))
    # The time base is a fraction of a second per tick, for example '1/90000'.
    base = Fraction(data['streams'][0]['time_base'])
    # Too many pictures for the caller: refuse before building the big list.
    if max_pictures is not None and len(data.get('packets', [])) > max_pictures:
        # Say so in plain words.
        raise TooManyPictures('The media file has too many pictures to line sub-chapters up with them.')
    # Multiply each tick count by the time base to get seconds, skip packets with no pts, and sort because B-frame files store packets in decode order, not display order.
    return sorted(Fraction(packet['pts']) * base for packet in data.get('packets', []) if packet.get('pts') not in
                  (None, 'N/A'))


# The presentation times of the pictures near some moments only (D-373): a chapter's picture needs only the picture at or
# just before its start, so the file is read in short windows instead of packet by packet from end to end.
# Inputs: the file, the tools, the stream number and the moments in seconds. Output: a sorted list of Fractions, the pictures found
# in the windows; None when a window holds no picture at or before its moment (the caller then reads the whole file).
def frame_times_near(path, tools, index, moments, before=2, after=1):
    """The picture times near each moment (a window of `before` seconds before it to `after` seconds after), as sorted
    Fractions, or None when any window has no picture at or before its moment, so the caller must read every picture."""
    # No moments, nothing to read.
    if not moments:
        # An empty list: nothing was asked for.
        return []
    # One window for each moment, as ffprobe's start%end, never before 0.
    windows = ','.join(f'{max(float(m) - before, 0):.3f}%{float(m) + after:.3f}' for m in moments)
    # A failed read means the caller falls back to the full read.
    try:
        # Only that stream's time base and the packets' pts, inside the windows.
        data = json.loads(_run([tools['ffprobe'], '-v', 'error', '-select_streams', str(index), '-read_intervals', windows,
                                '-show_entries', 'stream=time_base:packet=pts', '-of', 'json=compact=1', path]))
        # The time base, as a fraction of a second per tick.
        base = Fraction(data['streams'][0]['time_base'])
    # Anything unreadable: no answer.
    except (ValueError, KeyError, IndexError):
        # The caller reads everything.
        return None
    # Seconds of every packet seen, once each (windows can overlap), skipping packets with no pts.
    found = sorted({Fraction(packet['pts']) * base for packet in data.get('packets', []) if packet.get('pts') not in (None, 'N/A')})
    # Every moment needs a picture at or before it (half a millisecond of slack, as the choice uses).
    if not found or any(not any(float(t) <= float(m) + 0.0005 for t in found) for m in moments):
        # Not enough: read everything.
        return None
    # The pictures found.
    return found


# Reading MP4 files: a chapter track is a text track whose samples are the chapter names.
# ---------------------------------------------------------------- MP4, M4A, M4V and MOV

# Split the payload of a box into its child boxes. Input: the box's bytes. Output: a dict {4-byte type: payload}. When a type repeats, the last one wins.
def _children(payload):
    # library.atoms yields (type, payload) pairs for every box inside the payload; dict() keeps one payload per type.
    return dict(library.atoms(payload))


# Read the media header (mdhd) box of a track. Input: a track dict of boxes. Output: (time scale in ticks per second, duration in ticks, the packed 2-byte language code). Raises KeyError when the track has no mdia or mdhd box.
# Version 1 of the box uses 64-bit durations and is laid out differently from version 0; see the ISO 14496-12 definition of MediaHeaderBox.
def _mdhd(track):
    # Open the media box (mdia), then take its media header.
    header = _children(track[b'mdia'])[b'mdhd']
    # The first byte of the box is the version: 1 means 64-bit times.
    if header[0] == 1:
        # Version 1: after 20 bytes of header and two 64-bit times, '>IQ' reads a big-endian 32-bit time scale and 64-bit duration.
        scale, duration = struct.unpack_from('>IQ', header, 20)
        # The packed language is the two bytes after the duration at offset 32.
        packed = header[32:34]
    # Otherwise it is version 0 with 32-bit times.
    else:
        # Version 0: '>II' reads a 32-bit time scale at offset 12 and a 32-bit duration right after it.
        scale, duration = struct.unpack_from('>II', header, 12)
        # The packed language sits at offset 20 in version 0.
        packed = header[20:22]
    # Return all three values.
    return scale, duration, packed


# Decode one chapter-name sample of a QuickTime text track. Input: the raw sample bytes. Output: the text ('' for a sample too short to hold a length). Never raises; bad bytes become the replacement character.
# The sample starts with a 16-bit big-endian length, then the text.
def _text_of(sample):
    # Fewer than two bytes cannot hold the length field.
    if len(sample) < 2:
        # Too short to hold the two length bytes: no text.
        return ''
    # '>H' reads a big-endian unsigned 16-bit integer: the number of text bytes that follow.
    length = struct.unpack_from('>H', sample)[0]
    # Take exactly that many bytes (a longer or shorter sample is cut or kept as is).
    body = sample[2:2 + length]
    # A byte-order mark (FE FF big-endian, FF FE little-endian) says the text is UTF-16.
    if body[:2] in (b'\xfe\xff', b'\xff\xfe'):
        # The 'utf-16' codec reads the byte-order mark itself to choose the byte order.
        return body.decode('utf-16', errors='replace')
    # Otherwise the text is UTF-8, which is also what plain ASCII is.
    return body.decode('utf-8', errors='replace')


# Read every chapter track of an MP4/MOV file. Inputs: an open file (for the sample bytes) and the movie's child boxes from library.mp4_movie_index.
# Output: [(track number, language tag, [(start ns, text)])], with the track named last in a 'chap' reference first, because the
# main language is the one FFmpeg reads (D-121). Raises ValueError for a missing time scale or an oversize or cut-off name. Side effect: seeks and reads the file.
def mp4_chapter_tracks(file, movie):
    """[(track number, language tag, [(start ns, text)])] for every chapter track, the track named last in a
    `chap` reference first (D-121: it is the main language, the one FFmpeg reads)."""
    # Pair each track's number with its child boxes, for every 'trak' box in the movie.
    tracks = [(mp4_edits._track_number(_children(payload)), _children(payload))
              for kind, payload in movie if kind == b'trak']
    # Collect the track numbers that other tracks point to as chapter tracks.
    named = []
    # Look at the boxes of each track.
    for _, boxes in tracks:
        # A 'tref' (track reference) box holds typed lists of track numbers; walk its entries, empty when the track has none.
        for kind, value in library.atoms(boxes.get(b'tref', b'')):
            # A 'chap' entry means "these tracks are my chapters".
            if kind == b'chap':
                # Each number is 4 bytes; unpack as that many big-endian 32-bit integers, ignoring a trailing partial number.
                named.extend(struct.unpack(f'>{len(value) // 4}I', value[:len(value) // 4 * 4]))
    # Look up a track's boxes by its number.
    by_number = dict(tracks)
    # Chapter track numbers in priority order, without repeats.
    order = []
    # Last named first, because the last 'chap' reference is the main language (D-121).
    for number in reversed(named):
        # Keep only a number that really exists and was not added already.
        if number in by_number and number not in order:
            # Add the number to the priority list.
            order.append(number)
    # The list that will be returned.
    result = []
    # Go through the chapter tracks in priority order.
    for number in order:
        # Find that track's boxes.
        track = by_number[number]
        # Skip a track that is not a text track: chapter pictures sit in a picture track and are read elsewhere.
        if not mp4_edits._is_text(chapter_mp4._handler(track), track):
            continue  # chapter pictures are not names; the editor does not show them
        # Time scale (ticks per second) and the packed language; the duration is not needed.
        scale, _, packed = _mdhd(track)
        # A zero or negative scale would divide by zero below.
        if scale <= 0:
            # Refuse the file in plain words.
            raise ValueError('A chapter track has no time scale.')
        # The (start, text) pairs for this track.
        rows = []
        # Each text sample: when it starts (decode time in ticks), its file offset and size; the other fields are unused here.
        for decode, _, offset, size, _ in mp4_edits.text_samples(track):
            # More than 1 MiB for one name cannot be real; refuse before reading it into memory.
            if size > 1 << 20:
                # Say so in plain words.
                raise ValueError('A chapter name is too long to be real.')
            # Jump to the sample's position in the file.
            file.seek(offset)
            # Read its bytes.
            sample = file.read(size)
            # A short read means the file ends inside the sample.
            if len(sample) != size:
                # Refuse the file.
                raise ValueError('The file ends inside a chapter name.')
            # Convert ticks to exact nanoseconds, and decode the sample to text.
            rows.append((chapters.seconds_to_ns(Fraction(decode, scale)), _text_of(sample)))
        # The three-letter language packed in the media header, as a BCP 47 tag.
        language = library_language(packed)
        # An optional 'elng' (extended language) box holds the full tag as text.
        extended = _children(track[b'mdia']).get(b'elng')
        # The box is a version/flags word of four zero bytes followed by a zero-ended string; require at least one character.
        if extended and len(extended) > 5 and extended[:4] == bytes(4):
            # The full tag of a track (D-124) takes the place of the three-letter code, when it is a valid tag.
            # Take the text up to the first zero byte and decode it as ASCII.
            text = extended[4:].split(b'\0')[0].decode('ascii', 'replace')
            # Only a well-formed tag from the app's list replaces the short code.
            if chapters.valid_language(text):
                # Store the tag in its standard capitalisation, for example en-ZA.
                language = chapters.case_tag(text)
        # Add this track to the result.
        result.append((number, language, rows))
    # Return all chapter tracks.
    return result


# True when another language's chapter track lines up with the main one: same number of chapters, every start within 1 ms (1,000,000 ns). Inputs: two lists of (start ns, text); no errors.
def _matches_main(main, other):
    # zip pairs the lists; all() is true only when every pair is close enough.
    return len(other) == len(main) and all(abs(a[0] - b[0]) <= 1_000_000 for a, b in zip(other, main))


# Find chapter tracks that do not match the main one. Input: path. Output: their language tags. Raises ValueError for fragmented or damaged files. Opens the file read-only.
def unmatched_chapter_tracks(path):
    """The languages of chapter tracks that do not line up with the main one. The editor cannot show or keep them, so
    a save that rewrites the chapter tracks must refuse rather than delete them (D-113)."""
    # Open read-only in binary mode; with closes the file even on error.
    with open(path, 'rb') as file:
        # Refuse fragmented files and files with two indexes, in the editor's plain words.
        chapter_mp4.layout_or_refuse(path)
        # Read the movie box list; the other two values are not needed here.
        _, _, movie = library.mp4_movie_index(file)
        # Read all chapter tracks.
        found = mp4_chapter_tracks(file, movie)
    # Every track after the first whose starts differ from the first, or none when the file has no chapter track at all.
    return [language for _, language, rows in found[1:] if not _matches_main(found[0][2], rows)] if found else []


# Turn a packed 2-byte language field into a BCP 47 tag ('und' when absent). Reads recording_details' decoder; it is imported inside the function, presumably to avoid loading it (and any import cycle) until needed (reason not recorded).
def library_language(packed):
    # Local import of the other module, run on first call only.
    import recording_details
    # Decode the packed field into a three-letter code (or an old Macintosh number as text).
    code = recording_details._language(packed)
    # Convert the code to a tag, or 'und' (undetermined) when there is none.
    return chapters.tag_from_iso(code) if code else 'und'


# Read the chapter pictures of the hidden picture track in an MP4 file. Inputs: open file and movie boxes. Output: list of picture bytes (JPEG or PNG), one per chapter in time order, or [] when there are none. Raises ValueError for a picture over the size limit or a cut-off file.
def mp4_chapter_pictures(file, movie):
    """The chapter pictures of the hidden picture track, one entry for each chapter in time order (the picture bytes as stored, JPEG
    or PNG), or [] when the file has none."""
    # plan_all sorts the tracks into text, picture and referring tracks; only the picture track numbers (second item) and the track table (fourth) are used.
    _, images, _, tracks = chapter_mp4.plan_all(movie)
    # No picture track means no pictures.
    if not images:
        # Nothing to return.
        return []
    # The list of pictures.
    result = []
    # The first picture track's samples, each one a picture.
    for decode, _, offset, size, _ in mp4_edits.text_samples(tracks[images[0]]):
        # Local import (not at the top of the file; reason not recorded).
        import chapter_pictures
        # A picture larger than the allowed size is refused before reading it.
        if size > chapter_pictures.MAX_KEPT_BYTES:
            # Say so in plain words.
            raise ValueError('A chapter picture in this file is too large to be real.')
        # Jump to the picture's bytes.
        file.seek(offset)
        # Read them.
        data = file.read(size)
        # Fewer bytes than the size means a cut-off file.
        if len(data) != size:
            # Refuse the file.
            raise ValueError('The file ends inside a chapter picture.')
        # Keep the picture bytes as stored.
        result.append(data)
    # Return the list.
    return result


# Attach stored pictures to the chapters read from a file. Inputs: chapter dicts, the picture bytes for each (None for none), the picture folder and a list to which notes are added. Side effects: writes picture files into the folder (through chapter_pictures.store); failures are added to `notes`, never raised.
def _keep_pictures(rows, pictures, folder, notes):
    """Give each chapter the picture the file holds for it (origin 'kept'), stored in the picture folder."""
    # Local import of the picture store.
    import chapter_pictures
    # zip pairs each chapter with the picture at the same position, and stops at the shorter list.
    for chapter, data in zip(rows, pictures):
        # A chapter with no picture is skipped.
        if data is None:
            # Go to the next chapter.
            continue
        # Storing may fail (for example a bad picture), and one bad picture must not stop the read.
        try:
            # Store it in the folder, mark its origin 'kept' (it came from the file) and keep the label shown to the person.
            chapter['picture'] = chapter_pictures.store(folder, data, 'kept', 'from the file')
        # Catch the plain refusal from the store.
        except ValueError as error:
            # Tell the person which picture was skipped, and why.
            notes.append(f'A chapter picture of the file was not read: {error}')


# Turn plain_damage errors into a ValueError saying the movie index of this file is damaged.
@plain_damage('movie index of this file')
# Read the chapters of an MP4, M4A, M4V or MOV file. Inputs: path and an optional picture folder (None: pictures are described but nothing is written). Output: (document, notes). Raises ValueError for a file that is not MP4/MOV, is fragmented, or is damaged. Side effects: reads the file and may write pictures into the folder.
def read_mp4(path, picture_folder=None):
    """A document from an MP4, M4A, M4V or MOV file, and notes about anything odd. The file's chapter pictures are
    stored in `picture_folder` and described in each chapter's `picture`."""
    # Messages about oddities, shown to the person.
    notes = []
    # Open the file read-only in binary mode.
    with open(path, 'rb') as file:
        # The first 8 bytes are the size and the type of the first box.
        header = file.read(8)
        # A real MP4 or MOV starts with a known box type (ftyp, moov, mdat ...), at bytes 4 to 8.
        if len(header) < 8 or header[4:8] not in mp4_edits.FIRST_BOXES:
            # Refuse a file that does not start like one.
            raise ValueError('This file is not an MP4 or MOV file.')
        # Refuse fragmented files and files with two indexes (see layout_or_refuse); the trailing comment says the same.
        chapter_mp4.layout_or_refuse(path)  # refuses fragmented files and files with two indexes
        # Read the movie's boxes.
        _, _, movie = library.mp4_movie_index(file)
        # Find chapter tracks (one per language).
        found = mp4_chapter_tracks(file, movie)
        # When there is a chapter track, build the rows from it (there may be several languages).
        if found:
            # The main track's (start ns, text) list: the first in priority order.
            main = found[0][2]
            # One chapter per entry with the name in the main track's language.
            rows = [chapters.new_chapter(start, [{'name': text, 'language': found[0][1]}]) for start, text in main]
            # A lookup from start time to chapter (never used; see the NOTE at the del below).
            starts = {chapter['start']: chapter for chapter in rows}
            # Look at each further chapter track.
            for _, language, other in found[1:]:
                # A track that does not line up with the main one cannot be shown as names of the same chapters.
                if not _matches_main(main, other):
                    # Tell the person it was skipped and why saving is refused.
                    notes.append(f'A chapter track in {language} does not match the main one, so it was not read. '
                                 'Saving chapters in this file is refused, because the track would be deleted.')
                    # Go to the next track.
                    continue
                # Add the other language's name to each chapter at the same position.
                for chapter, (_, text) in zip(rows, other):
                    # Append a name dictionary to the chapter's list of names.
                    chapter['names'].append({'name': text, 'language': language})
            # NOTE: `starts` is built above but never used; this del only discards it. It is leftover code and can be removed.
            del starts
            # Read the chapter pictures, one per chapter.
            pictures = mp4_chapter_pictures(file, movie)
            # Only if the file has some.
            if pictures:
                # Store them in the folder (when there is one).
                _keep_pictures(rows, pictures, picture_folder, notes)   # no folder: described only, nothing is left behind
        # Otherwise there is no chapter track: try the older Nero chapter list.
        else:
            # Empty list, filled below if a chpl box exists.
            rows = []
            # Take the 'udta' (user data) box of the movie, split into child boxes.
            udta = _children(dict(movie).get(b'udta', b''))
            # chpl is the Nero chapter list, which older players read.
            if b'chpl' in udta:
                # Decode it into the entries; the first value (header bytes) is not needed.
                _, entries = mp4_edits.nero_chapters(udta[b'chpl'])
                # Each entry is (start in 100 ns units, title bytes starting with a one-byte length); convert to nanoseconds exactly.
                rows = [chapters.new_chapter(chapters.seconds_to_ns(Fraction(start, 10_000_000)),
                                             [{'name': title[1:].decode('utf-8', errors='replace'), 'language': 'und'}])
                        for start, title in entries]
    # Sort by start time, so the list is in time order whatever the file's order.
    rows.sort(key=lambda chapter: chapter['start'])
    # One chapter set (edition), marked default, or none when there are no chapters.
    editions = [chapters.new_edition(rows, default=True)] if rows else []
    # Build the document; 'mp4' records where it was read from.
    document = {'origin': 'mp4', 'editions': editions}
    # Fill missing UIDs and return with the notes. fill_uids returns the document.
    return chapters.fill_uids(document), notes


# Reading FLAC and Ogg: the chapters are Vorbis comments named CHAPTER01=time and CHAPTER01NAME=name.
# ---------------------------------------------------------------- FLAC and Ogg (Vorbis comments)

# Parse a Vorbis comment block. Input: the block bytes. Output: a list of 'NAME=value' strings. Raises ValueError (plain words) for a damaged block. Vorbis comments are little-endian: a 32-bit vendor string length and text, a 32-bit count, then each comment as a 32-bit length and UTF-8 text.
def _comment_list(data):
    # struct.error from a too-short block is turned into a plain message below.
    try:
        # '<I' reads a little-endian unsigned 32-bit integer: the length of the vendor (encoder) text.
        (vendor,) = struct.unpack_from('<I', data)
        # Skip the 4-byte length and the vendor text.
        at = 4 + vendor
        # The number of comments.
        (count,) = struct.unpack_from('<I', data, at)
        # Skip that count field.
        at += 4
        # The comments found.
        entries = []
        # Take at most 100,000 comments, so a damaged count cannot make this loop for ever.
        for _ in range(min(count, 100_000)):
            # Length of this comment.
            (length,) = struct.unpack_from('<I', data, at)
            # Move past the length field.
            at += 4
            # A comment longer than the rest of the data is damaged.
            if length > len(data) - at:
                # Refuse in plain words.
                raise ValueError('A comment in this file is damaged.')
            # Read the text (bad bytes become the replacement character).
            entries.append(data[at:at + length].decode('utf-8', errors='replace'))
            # Move to the next comment.
            at += length
        # Return the comments.
        return entries
    # A read past the end of the data raises struct.error.
    except struct.error:
        # Turn it into a plain message; 'from None' hides the technical cause.
        raise ValueError('The comments in this file are damaged.') from None


# Find the comment block of a FLAC or Ogg file. Input: path. Output: the 'NAME=value' list ([] when there is none). Raises ValueError for a file that is neither, is damaged, or has a comment block over the size limit. Reads the file only.
def vorbis_comments(path):
    """The 'NAME=value' comments of a FLAC, Ogg Vorbis or Ogg Opus file."""
    # Open read-only in binary mode.
    with open(path, 'rb') as file:
        # The first 4 bytes tell the container.
        head = file.read(4)
        # Some FLAC files start with an ID3v2 tag; the real FLAC data follows it, so skip over it. The ID3v2 header is 'ID3', version, flags and a 4-byte 'syncsafe' size (7 bits per byte).
        if head[:3] == b'ID3':   # some FLAC files start with an ID3 tag; the FLAC data follows it
            # Read the rest of the 10-byte ID3 header.
            more = file.read(6)
            # Only versions 2.2, 2.3 and 2.4 exist; the four size bytes must have no top bit set.
            if len(more) == 6 and head[3] in (2, 3, 4) and not any(byte & 0x80 for byte in more[2:6]):
                # Combine the four 7-bit groups into the tag size.
                size = (more[2] << 21) | (more[3] << 14) | (more[4] << 7) | more[5]
                # Jump past the tag: 10 header bytes, the size, and the 10-byte footer that version 2.4 adds when flag bit 0x10 is set.
                file.seek(10 + size + (10 if head[3] == 4 and more[1] & 0x10 else 0))
                # Read the container marker again after the tag.
                head = file.read(4)
        # FLAC files start with the four letters 'fLaC', then metadata blocks.
        if head == b'fLaC':
            # Walk the metadata blocks until the comment block or the last block.
            while True:
                # Each block has a 4-byte header.
                block = file.read(4)
                # No more data and no comment block: none.
                if len(block) < 4:
                    # The file ends before any comment block: an empty list.
                    return []
                # The first byte holds a 'last block' flag (top bit) and a type (low 7 bits); the next three bytes are the length, big-endian.
                kind, size = block[0] & 0x7F, int.from_bytes(block[1:4], 'big')
                # Type 4 is the Vorbis comment block.
                if kind == 4:
                    # A huge block is refused rather than read into memory.
                    if size > LARGEST_COMMENT:
                        # Refuse in plain words.
                        raise ValueError('The comment block of this file is too large.')
                    # Read and parse it.
                    return _comment_list(file.read(size))
                # Skip other blocks: seek(size, 1) moves forward from the current position.
                file.seek(size, 1)
                # If the 'last block' flag was set, there is no comment block.
                if block[0] & 0x80:
                    # Return none.
                    return []
        # Anything that is not FLAC must be Ogg, which starts with 'OggS'.
        if head != b'OggS':
            # Refuse other files.
            raise ValueError('This file is not FLAC or Ogg.')
        # Go back to the start to read the Ogg pages from the beginning.
        file.seek(0)
        # Packets collected so far, the packet being built, and the byte count read.
        packets, current, read = [], b'', 0
        # Only the first two packets are needed: the identification header and the comment header.
        while len(packets) < 2:
            # An Ogg page header is 27 bytes.
            page = file.read(27)
            # Each page must start with 'OggS'.
            if len(page) < 27 or page[:4] != b'OggS':
                # Refuse a short or wrong page.
                raise ValueError('This Ogg file is damaged.')
            # Byte 26 is the number of segments; the segment table (one length byte each) follows.
            table = file.read(page[26])
            # The page body is as long as the sum of the segment lengths.
            body = file.read(sum(table))
            # Count the bytes read, to enforce the limit.
            read += 27 + len(table) + len(body)
            # Stop a file that never produces its packets.
            if read > LARGEST_COMMENT:
                # Refuse in plain words.
                raise ValueError('The comment block of this file is too large.')
            # Position within the page body.
            at = 0
            # Go through the segments. A segment of 255 bytes means the packet continues in the next one.
            for lace in table:
                # Add this segment's bytes to the packet being built.
                current += body[at:at + lace]
                # Move on within the body.
                at += lace
                # A segment shorter than 255 bytes ends the packet.
                if lace < 255:
                    # Store the finished packet.
                    packets.append(current)
                    # Start a new one.
                    current = b''
        # The second packet is the comment header.
        packet = packets[1]
        # Opus files start it with 'OpusTags'; Vorbis files with byte 3 and 'vorbis'.
        for marker in (b'OpusTags', b'\x03vorbis'):
            # Check which kind this is.
            if packet.startswith(marker):
                # Parse the comments after the marker.
                return _comment_list(packet[len(marker):])
        # No known comment header: no comments.
        return []


# Turn damage errors into a plain ValueError.
@plain_damage('comment block of this file')
# Read the chapters of a FLAC or Ogg file. Input: path. Output: a document (origin 'vorbis'). Raises ValueError for a damaged comment block, a chapter with a name but no time, or a bad time text.
def read_vorbis(path):
    # Chapter number -> {'time': text, 'name': text}.
    entries = {}
    # Look at every comment.
    for line in vorbis_comments(path):
        # Split at the first '=' into name and value.
        name, _, value = line.partition('=')
        # Match CHAPTER01 or CHAPTER01NAME, ignoring case ((?i)), capturing the number and the NAME marker.
        found = re.fullmatch(r'(?i)CHAPTER(\d+)(NAME)?', name)
        # Only chapter comments matter.
        if found:
            # Create the entry for this number and store the value as its name or time.
            entries.setdefault(int(found[1]), {})['name' if found[2] else 'time'] = value
    # The chapters found.
    rows = []
    # Go in number order.
    for number in sorted(entries):
        # That chapter's values.
        item = entries[number]
        # A name without a time cannot be placed.
        if 'time' not in item:
            # Refuse in plain words.
            raise ValueError(f'Chapter {number} has a name but no time.')
        # Build the chapter from its time and name; Vorbis has no language, so 'und' (undetermined).
        rows.append(chapters.new_chapter(chapters.parse_time(item['time']),
                                         [{'name': item.get('name', ''), 'language': 'und'}]))
    # Sort by start time.
    rows.sort(key=lambda chapter: chapter['start'])
    # Document with one default chapter set, or no sets when empty.
    document = {'origin': 'vorbis', 'editions': [chapters.new_edition(rows, default=True)] if rows else []}
    # Add UIDs and return.
    return chapters.fill_uids(document)


# Reading MP3 and Matroska.
# ---------------------------------------------------------------- MP3 and Matroska

# Read chapters from an MP3. Inputs: path, tools and optional picture folder. Output: a document. This app's own ID3 reader is tried first (FFmpeg cannot read some version 2.4 tags); FFprobe is the fallback. Raises ValueError for an oversize tag. Writes picture files into the folder when it is given.
def read_mp3(path, tools, picture_folder=None):
    """The chapters of an MP3, read from its ID3 tag by this app's own reader (FFmpeg reads none of a version 2.4 tag
    once a chapter sub-frame is 128 bytes or longer); a tag that reader will not take falls back to FFprobe. A chapter
    picture (a JPEG in an APIC sub-frame) is stored in `picture_folder` and described in the chapter's `picture`."""
    # The ID3 tag bytes at the start of the file, empty when there is none.
    head = chapter_sound.tag_head(path)
    # Reading may fail on a tag this reader will not take.
    try:
        # Parse the chapter frames, or none when there is no tag.
        found = chapter_sound.read_chapters(head) if head else None
    # Fall back to FFprobe when the reader refuses.
    except (ValueError, struct.error):
        # Mark as not read.
        found = None
    # The chapters found.
    rows = []
    # The app's own reader succeeded.
    if found is not None:
        # The folder to keep pictures in (None: described only).
        folder = picture_folder   # no folder: pictures are described only, nothing is left behind
        # Each chapter frame.
        for item in found:
            # Convert the milliseconds to nanoseconds and name the chapter; the frame's end time is kept too.
            chapter = chapters.new_chapter(item['start'] * 1_000_000, [{'name': item['title'], 'language': 'und'}],
                                           end=item['end'] * 1_000_000)
            # Remember which frame it came from, so a save can reuse it.
            chapter['id3Element'] = item['key']
            # When the frame holds other parts (links, ...), note them.
            if item['parts']:
                # The sorted, de-duplicated frame ids.
                chapter['id3'] = sorted(set(item['parts']))
            # A picture in the frame.
            if item['picture']:
                # Local import of the picture store.
                import chapter_pictures
                # Storing a picture can fail.
                try:
                    # Store it and attach the stored picture to the chapter.
                    chapter['picture'] = chapter_pictures.store(folder, item['picture'], 'kept', 'from the file')
                # Catch a refusal.
                except ValueError:
                    # Keep it in the list of unread parts: the APIC (picture) frame id is added to what the chapter holds.
                    chapter['id3'] = sorted(set(chapter.get('id3', []) + ['APIC']))
            # Add the chapter to the list.
            rows.append(chapter)
    # Otherwise use FFprobe.
    else:
        # Ask ffprobe for chapters as JSON.
        data = json.loads(_run([tools['ffprobe'], '-v', 'error', '-show_chapters', '-of', 'json', path]))
        # Each chapter ffprobe lists.
        for item in data.get('chapters', []):
            # The title is in the tags, when it has any.
            title = (item.get('tags') or {}).get('title', '')
            # Times are seconds as text; convert exactly to nanoseconds.
            rows.append(chapters.new_chapter(chapters.seconds_to_ns(Fraction(item['start_time'])),
                                             [{'name': title, 'language': 'und'}],
                                             end=chapters.seconds_to_ns(Fraction(item['end_time']))))
        # Tell each chapter which CHAP frame it came from and what else that frame holds (a picture, a link), so that a
        # save can give the same chapter the same frame wherever it moves to.
        # All chapter frames of the tag, to match to the chapters just read.
        details = chapter_sound.chap_details(head)
        # Look at each chapter.
        for chapter in rows:
            # The times in milliseconds (1e6 ns), for comparison with the tag's own values.
            start_ms, end_ms = round(chapter['start'] / 1e6), round((chapter['end'] or 0) / 1e6)
            # First choice: the frame with the same start and an end within 1 ms.
            hit = next((d for d in details if d[1] == start_ms and abs(d[2] - end_ms) <= 1), None)
            # Otherwise.
            if hit is None:
                # Next choice: a frame with the same start.
                hit = next((d for d in details if d[1] == start_ms), None)
            # When a frame matched.
            if hit is not None:
                # Use each frame once.
                details.remove(hit)
                # Remember the frame key.
                chapter['id3Element'] = hit[0]
                # When the frame holds other parts.
                if hit[3]:
                    # Keep their ids, sorted and de-duplicated.
                    chapter['id3'] = sorted(set(hit[3]))
    # Sort by start time.
    rows.sort(key=lambda chapter: chapter['start'])
    # Document with one default chapter set, or no sets when empty.
    document = {'origin': 'mp3', 'editions': [chapters.new_edition(rows, default=True)] if rows else []}
    # Add UIDs and return.
    return chapters.fill_uids(document)


# Read the chapters of a Matroska or WebM file with mkvextract. Inputs: path, tools. Output: a document. Raises ValueError when mkvextract fails or the XML is bad.
def read_matroska(path, tools):
    # mkvextract writes the chapter XML to standard output when the file name is '-'. See the mkvextract manual at https://mkvtoolnix.download/doc/mkvextract.html
    data = _run([tools['mkvextract'], path, 'chapters', '-'])
    # Parse the XML; '.webm' files are marked 'webm' so the checks apply the WebM rules, others 'mkv'.
    return chapters.from_matroska_xml(data, 'webm' if str(path).lower().endswith('.webm') else 'mkv')


# Read the chapters of any editable file. Inputs: path, tools, optional picture folder. Output: (document, info). Raises ValueError for a missing file, damaged chapters or a failed tool. Reads files only, and may write pictures into the folder.
def read_document(path, tools, picture_folder=None):
    """(document, info) for a file. info: format, duration, frameRate, frameNs, hasVideo, notes, size. The chapter
    pictures the file holds are stored in `picture_folder` (none given: they are described only, and nothing is stored or left behind)."""
    # Absolute and without '~', so a name that starts with '-' cannot be taken as an option by a tool.
    path = Path(path).expanduser().absolute()   # never a bare name a tool could read as an option
    # Refuse a path that is not a file.
    if not path.is_file():
        # Plain words.
        raise ValueError('The file does not exist.')
    # The family name, and an empty notes list.
    kind, notes = family(path), []
    # The ending, lower case.
    suffix = path.suffix.lower()
    # Matroska and WebM.
    if suffix in MATROSKA:
        # Read through mkvextract.
        document = read_matroska(path, tools)
    # MP4 family.
    elif suffix in QUICKTIME:
        # Read it with the box reader, which also returns notes.
        document, notes = read_mp4(path, picture_folder)
    # MP3.
    elif suffix in MP3:
        # Read the ID3 tag.
        document = read_mp3(path, tools, picture_folder)
    # FLAC and Ogg (the only other editable kinds).
    else:
        # Read the Vorbis comments.
        document = read_vorbis(path)
    # Probe the file's duration and picture rate.
    info = probe_summary(path, tools)
    # F5 of #392: FFprobe states the length to the microsecond, but a Matroska file holds whole nanoseconds, and a
    # chapter end worked out from the end of the file must be exact. mkvmerge -J gives it; no answer keeps FFprobe's.
    if suffix in MATROSKA:
        # Replace FFprobe's duration with mkvmerge's exact one when it gives an answer.
        info['duration'] = exact_duration(path, tools) or info['duration']
    # Add the format, notes, size and the revision (for the Trash step) to the info.
    info.update(format=kind, notes=notes, size=path.stat().st_size, revision=revision(path))
    # Return both.
    return document, info


# The worker's commands: each takes a job (a plain dictionary, or a JSON path text) and returns a plain dictionary that the worker prints as JSON for the app.
# ---------------------------------------------------------------- the worker's commands (JSON in, JSON out)

# Turn loss phrases into loss items the app can list, for one output format. Input: phrases from chapters.losses_for and the output name. Output: what loss_items.items_from_phrases returns. The module is imported inside the function (reason not recorded).
def _loss_items(phrases, output):
    # Local import of the loss-item classifier.
    import loss_items
    # The container name is passed in upper case (MKV, MP4 ...), as loss_items expects.
    return loss_items.items_from_phrases(phrases, container=output.upper())


# Build the picture-number resolver for one file. Output: (frames, cache). `frames(n)` gives the nanosecond time of picture n; the picture times are listed from the file only the first time they are needed, because listing them reads every packet and can take long. Raises ValueError when the file has no pictures.
def _resolver(path, tools, info):
    # Shared store that remembers the picture times after the first lookup (a closure, a nested function that keeps using this variable).
    cache = {}

    # The function handed back to callers; the job code calls it with a picture number.
    def frames(number):
        # Not listed yet: do the slow listing once.
        if 'times' not in cache:
            # A sound-only file has no picture numbers to resolve.
            if not info['hasVideo']:
                # Say so in plain words.
                raise ValueError('This file has no pictures, so a time cannot be given as a picture number.')
            # List the time of every picture on the known video stream (no second probe needed).
            cache['times'] = frame_times(path, tools, info['videoIndex'])
        # chapters.frame_time sorts the times, checks the number is in range and converts to nanoseconds.
        return chapters.frame_time(cache['times'], number)

    # Return the function and the cache, so check_job can reuse the listed times for the 'checkFrames' grid.
    return frames, cache


# `--read-chapters`: read a file and return its chapters with their problems and losses. Input: a path, or the JSON job text described below. Output as in the docstring. Raises ValueError for a bad job or an unreadable file. Reads the file only; pictures are written to the folder when one is given.
def inspect_job(path, tools):
    """`--read-chapters`: {'document', 'info', 'problems', 'losses', 'notes'} for the file's own format. The argument
    is a path, or a JSON object {'path', 'pictureFolder'} when the app wants the file's chapter pictures stored."""
    # No picture folder unless the job names one.
    folder = None
    # A job in JSON form starts with '{'; a bare path never does (paths are absolute).
    if isinstance(path, str) and path.startswith('{'):
        # Parse the JSON text into a dict.
        job = json.loads(path)
        # It must be an object with a text 'path'.
        if not isinstance(job, dict) or not isinstance(job.get('path'), str):
            # Refuse in plain words rather than fail later with a technical error.
            raise ValueError('The read job is not in the expected form.')
        # Take the path, and the folder only when it is not empty (an empty text means none).
        path, folder = job['path'], job.get('pictureFolder') or None
    # Read the file in whatever format it is.
    document, info = read_document(path, tools, folder)
    # The short format name read_document found (mkv, mp4, mp3 ...).
    output = info['format']
    # Checks against that format, using the file's duration and picture length.
    problems = chapters.check(document, output, info['duration'], info['frameNs'])
    # What the format cannot hold, and the Run Log notes for it.
    phrases, notes = chapters.losses_for(document, output)
    # Add them to the notes the reader already collected.
    info['notes'] = info['notes'] + notes
    # True when any chapter set is read-only (for example an ordered playlist set), so the app can lock the editor.
    info['readOnly'] = any(edition['readOnly'] for edition in document['editions'])
    # Return everything the app needs in one dictionary; losses are classified into items here.
    return {'document': document, 'info': info, 'problems': problems, 'losses': _loss_items(phrases, output)}


# `--check-chapters`: re-check an edited document against an output format, without writing anything. The docstring below gives the job's shape. Raises ValueError for a bad job, document or format. It reads the source file (probing, and listing picture times when asked).
def check_job(job, tools):
    """`--check-chapters`: resolve frame and millisecond times, then check the document against an output.

    job: {'source': path, 'document': document, 'output': format name (default the source's own),
    'checkFrames': bool (warn about starts that are not on a picture)}. Returns the document with every time in
    nanoseconds, the problems, the loss items and the Run Log notes for that output.
    """
    # Absolute path of the source media file, never a bare name that could look like an option to a tool.
    path = Path(job['source']).expanduser().absolute()
    # Probe it for duration, picture rate and video track.
    info = probe_summary(path, tools)
    # Check against the output the job names, else the file's own format.
    output = job.get('output') or family(path)
    # Only these formats can be written.
    if output not in ('mkv', 'webm', 'mp4', 'm4a', 'mov', 'mp3', 'ogg', 'flac'):
        # Refuse in plain words, listing them.
        raise ValueError('The output format must be mkv, webm, mp4, m4a, mov, mp3, ogg or flac.')
    # The edited document from the app.
    document = job['document']
    # Refuse a malformed document, and fill in defaults, before any code reads its fields.
    validate_shape(document)
    # The resolver turns {'frame': N} times into nanoseconds; `cache` will hold the picture times.
    frames, cache = _resolver(path, tools, info)
    # Resolve every {'frame': N} and {'ms': T} time in place, so the checks see whole nanoseconds.
    chapters.resolve_times(document, frames)
    # No picture grid unless the job asks for the 'not on a picture' warning.
    grid = None
    # Only a file with pictures has a grid of picture times.
    if job.get('checkFrames') and info['hasVideo']:
        # Call the resolver once so the picture times are listed into the cache.
        frames(0)
        # Convert each Fraction of a second in the cache to nanoseconds.
        grid = [chapters.seconds_to_ns(time) for time in cache['times']]
    # Run the model's checks (errors block saving, warnings do not).
    problems = chapters.check(document, output, info['duration'], info['frameNs'], grid)
    # Collect the loss phrases and notes for this output.
    phrases, notes = chapters.losses_for(document, output)
    # Add the checks that need the picture folder and the automatic-picture promise; they can change both lists.
    problems, notes = _picture_checks(job, document, output, info, problems, notes, tools)
    # For MP3 saves, plan the ID3 tag (which frames a version 2.3 tag would lose).
    plan = _tag_plan(path, document, output)
    # Add one phrase per lost tag frame to the losses.
    phrases = phrases + _tag_phrases(plan)
    # Return the checked document, the problems, the classified losses, the notes, whether any problem blocks saving, the lost tag frames and the duration and picture length of the file.
    return {'document': document, 'problems': problems, 'losses': _loss_items(phrases, output), 'notes': notes,
            'hasErrors': bool(chapters.blocking(problems)), 'tagLost': list(plan['lost']) if plan else [], 'info': {k: info[k] for k in ('duration', 'frameNs')}}


# Plan how these chapters would be written into the MP3's existing ID3 tag. Returns the plan dictionary from chapter_sound.tag_plan, or None when the output or the source is not MP3 or the tag cannot be planned. The same rows the save writes are used, so the check and the save agree.
def _tag_plan(path, document, output):
    """The plan (`chapter_sound.tag_plan`) for saving these chapters into this MP3, or None. The rows are the ones the save
    makes (`chapter_save.sound_rows`: the main language's name), so the check and the save agree."""
    # Only an MP3 saved as MP3 has an existing tag to plan around.
    if output != 'mp3' or family(path) != 'mp3':
        # No plan for any other combination.
        return None
    # Planning reads the file and may refuse a tag it will not take.
    try:
        # Local import of the saver (reason not recorded; the saver also imports this module, so a top-level import could loop).
        import chapter_save
        # The chapter rows the save would write for MP3.
        rows = chapter_save.sound_rows(document, 'mp3')
        # For each chapter in the saved order, a marker when it has a picture and None when not.
        pictures = [b'1' if c.get('picture') else None for c in chapters.plain_chapters(document)]
        # Ask the tag reader for the plan.
        return chapter_sound.tag_plan(path, rows, pictures)
    # A tag the reader will not take, or a damaged one, means no plan; the real save reports the problem.
    except (ValueError, struct.error):
        # Return None.
        return None


# Turn a tag plan into loss phrases. Input: the plan or None. Output: a list of phrases, [] when nothing is lost.
def _tag_phrases(plan):
    """One phrase for each frame (or part of one) of a version 2.4 MP3 tag that cannot be written in version 2.3, when saving
    these chapters into this MP3 makes the tag version 2.3 (D-127)."""
    # No plan, or an empty one, loses nothing.
    if not plan:
        # Nothing to report.
        return []
    # A name containing '(' stands for part of a frame (for example a sub-frame), which gets different wording from a whole frame.
    return [f'tag frame: {name} has no version 2.3 form and is left out' if '(' not in name
            else f'tag frame: {name} cannot be held in version 2.3 and is left out' for name in plan['lost']]


# Checks that need the picture folder, and the automatic pictures the save will add. Inputs: the job, the document, the output, the file's info, and the problems and notes so far. Output: (problems, notes), extended. Raises nothing itself; chapter_pictures errors for missing pictures become problems. Reads picture files from the folder.
def _picture_checks(job, document, output, info, problems, notes, tools):
    """The checks that need the picture folder (a stored picture missing or changed), and the automatic pictures the
    save will add when the setting is on (not a loss: the person is told what is added)."""
    # Local import of the picture store.
    import chapter_pictures
    # The folder the job names, or '' when none (then every stored picture counts as missing).
    folder = job.get('pictureFolder') or ''
    # Go through every chapter of every set, with its set number and position.
    for number, path, chapter, _ in chapters.every_chapter(document):
        # Only chapters that have a picture.
        if chapter.get('picture'):
            # Try to load it; this proves the stored file still exists and is unchanged.
            try:
                # The load checks the folder and the picture's digest.
                chapter_pictures.load(folder, chapter['picture'])
            # A picture that is missing or changed.
            except ValueError as error:
                # Record an error that offers the 'remove-picture' fix for that chapter.
                problems.append(chapters._problem('error', 'picture-missing', f'{chapters._label(chapter, path)}: {error}',
                                                  path, fix='remove-picture', edition=number))
    # MP4 files keep all chapter pictures in one picture track, which holds one kind.
    if output in chapters.MP4_FAMILY:
        # format_plan says which pictures would be converted to PNG, and whether the formats cannot be reconciled (the save asks the same question, so the answers match).
        convert, mixed = chapter_pictures.format_plan(document)   # the save asks the same, so it does what is said here
        # Formats cannot be mixed.
        if mixed:
            # That is an error.
            problems.append(chapters._problem('error', 'picture-formats-mixed', mixed))
        # Otherwise some pictures only need converting.
        elif convert:
            # Tell the person how many will be made PNG, as a note, not a loss.
            notes = notes + [f'{len(convert)} chapter picture(s) will be made PNG to match the PNG pictures the file '
                             'keeps (a picture track holds one kind).']
    # Automatic pictures apply only when the job says exactly true, the file has video and the output is MP4, M4V or MOV (not M4A, which has no picture to take).
    automatic = job.get('automaticPictures') is True and info.get('hasVideo') and output in chapters.MP4_FAMILY \
        and output != 'm4a'
    # When the setting applies, work out whether the save can really add pictures.
    if automatic:
        # automatic_unavailable returns the reason frames cannot be taken (Dolby Vision profile 5), or an empty value when they can.
        cannot = chapter_pictures.automatic_unavailable(job['source'], tools, info)
        # Count the chapters that have no picture yet.
        missing = sum(1 for chapter in chapters.plain_chapters(document) if not chapter.get('picture'))
        # Frames cannot be taken.
        if cannot:
            # The save will not add them (it asks the same question), so the check promises nothing.
            # Only say so when some chapters would have had one.
            if missing:
                # A warning, with the reason, that the pictures will not be added.
                problems = problems + [chapters._problem('warning', 'automatic-pictures-unavailable', cannot)]
                # Also put it in the Run Log notes.
                notes = notes + [cannot]
        # Frames can be taken. The check decodes no frame (D-373): it promises only the count and the size, so an edit
        # is never slowed down by it. A frame that then cannot be taken is named in the Run Log when the save runs.
        else:
            # The 'mixed pictures' error will not apply (the save adds the missing ones), so remove it.
            problems = [problem for problem in problems if problem['code'] != 'mixed-pictures']
            # Some chapters would get a picture.
            if missing:
                # Tell the person how many and roughly how much space they add (about 0.3 MB each).
                notes = notes + [f'{missing} chapter picture(s) will be made (the frame at the start of each chapter '
                                 f'without one), about {missing * 0.3:.1f} MB.'
                         + (' They are PNG, like the pictures the file keeps.'
                            if chapter_pictures.document_format(document) == 'png' else '')]
                # HDR video without the exact filter: say the colours are approximate (D-368), as a warning and in the notes.
                if chapter_pictures.automatic_approximate(job['source'], tools, info):
                    # The warning (nothing is left out).
                    problems = problems + [chapters._problem('warning', 'pictures-approximate', f'{missing} chapter picture(s) will have approximate colours (HDR).')]
                    # The note, in the shared sentence.
                    notes = notes + [chapter_pictures.APPROXIMATE_NOTE]
    # Return the extended problems and notes.
    return problems, notes


# Check a UID. Raises ValueError unless it is an int (a bool does not count) from 0 to 2^64 - 1.
def _valid_uid(value):
    """A UID is a whole number from 0 (none yet) to 2^64 - 1; anything else would not be held by the app or by Matroska."""
    # bool is a subclass of int in Python, so it is rejected explicitly.
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 2 ** 64 - 1:
        # Say so in plain words.
        raise ValueError('A chapter or chapter set has a UID that is not a whole number from 0 to 18446744073709551615.')


# Check that a document is shaped like the model, and fill in defaults for missing fields. Changes the document in place. Raises ValueError otherwise.
def validate_shape(document):
    """Refuse a document that is not shaped like the model, before anything reads its fields (ValueError)."""
    # The document must be a dict whose 'editions' is a list.
    if not isinstance(document, dict) or not isinstance(document.get('editions'), list):
        # Refuse in plain words.
        raise ValueError('The chapter document is not in the expected form.')
    # Check each chapter set.
    for edition in document['editions']:
        # A set must be a dict whose 'chapters' is a list.
        if not isinstance(edition, dict) or not isinstance(edition.get('chapters'), list):
            # Refuse.
            raise ValueError('A chapter set is not in the expected form.')
        # A missing list of set names becomes empty.
        edition.setdefault('names', [])
        # Missing extra XML elements become empty.
        edition.setdefault('extra', [])
        # A set's UID must be valid (0 means none yet).
        _valid_uid(edition.get('uid', 0))
        # Check the chapters, starting at depth 1.
        _validate_list(edition['chapters'], 1)


# Check one list of chapters, recursively, filling defaults. Depth is the nesting level; the limit is a little above the highest level a file may use (MAX_DEPTH + 8), so a hostile document cannot cause a very deep recursion.
def _validate_list(items, depth):
    # Too deep.
    if depth > chapters.MAX_DEPTH + 8:
        # Refuse.
        raise ValueError('The chapters are nested too deeply.')
    # Check each chapter.
    for chapter in items:
        # Each must be a dict with a list for its children.
        if not isinstance(chapter, dict) or not isinstance(chapter.get('children', []), list):
            # Refuse.
            raise ValueError('A chapter is not in the expected form.')
        # Defaults for a chapter the app did not fill in: no children.
        chapter.setdefault('children', [])
        # No names.
        chapter.setdefault('names', [])
        # No extra XML.
        chapter.setdefault('extra', [])
        # Enabled.
        chapter.setdefault('enabled', True)
        # Not hidden.
        chapter.setdefault('hidden', False)
        # No UID yet.
        chapter.setdefault('uid', 0)
        # The UID must be valid.
        _valid_uid(chapter['uid'])
        # An optional segment edition UID is checked only when given.
        if chapter.get('segmentEditionUid') is not None:
            # Check it.
            _valid_uid(chapter['segmentEditionUid'])
        # No end time when none given.
        chapter.setdefault('end', None)
        # A chapter cannot exist without a start time.
        if 'start' not in chapter:
            # Refuse.
            raise ValueError('A chapter has no start time.')
        # Check each name.
        for entry in chapter['names']:
            # A name entry is a dict whose 'name' is text.
            if not isinstance(entry, dict) or not isinstance(entry.get('name', ''), str):
                # Refuse.
                raise ValueError('A chapter name is not in the expected form.')
        # A null picture means no picture: drop the key so later code can test for presence.
        if chapter.get('picture') is None:
            # Remove it.
            chapter.pop('picture', None)
        # Otherwise check the picture's description.
        else:
            # Local import of the picture checks.
            import chapter_pictures
            # Check the picture dictionary (digest, size ...).
            chapter_pictures.check_picture(chapter['picture'])
        # Check the sub-chapters one level deeper.
        _validate_list(chapter['children'], depth + 1)


# `--import-chapters`: read a chapter file (XML, OGM, CUE or plain) into a document. Raises ValueError for a missing or oversize file (over 10 MB), a bad language or unreadable text. Reads the file only.
def import_job(job):
    """`--import-chapters`: job {'path', 'kind' (optional: xml, ogm, cue or plain), 'language'} -> a document."""
    # The chapter file path.
    path = Path(job['path'])
    # It must be a real file within the size limit.
    if not path.is_file() or path.stat().st_size > chapters.MAX_TEXT:
        # Refuse in plain words.
        raise ValueError('Choose an existing chapter file of under 10 MB.')
    # Read the whole file as bytes.
    data = path.read_bytes()
    # The kind from the job, else guessed from the contents.
    kind = job.get('kind') or chapters.guess_kind(data)
    # Language of the names (the formats other than XML carry none), 'und' when not given.
    language = job.get('language') or 'und'
    # The language must be valid.
    if not chapters.valid_language(language):
        # Refuse.
        raise ValueError(f'"{language}" is not a language in the list.')
    # Parse the text.
    document = chapters.import_text(data, kind, language)
    # Give every set and chapter a UID.
    chapters.fill_uids(document)
    # Return the document and the kind that was used.
    return {'document': document, 'kind': kind}


# `--export-chapters`: write a chapter file. Raises ValueError for a bad document, format or folder, and FileExistsError (from open) when the file exists. Side effect: writes one new file; an existing file is never replaced.
def export_job(job):
    """`--export-chapters`: job {'document', 'kind' (xml, ogm or plain), 'path'}. Writes a new file, never replaces."""
    # Refuse a malformed document first.
    validate_shape(job['document'])
    # The three export functions, by kind.
    exporters = {'xml': chapters.export_xml, 'ogm': chapters.export_ogm, 'plain': chapters.export_plain}
    # The kind must be one of them.
    if job.get('kind') not in exporters:
        # Refuse.
        raise ValueError('The export format must be xml, ogm or plain.')
    # The destination path.
    path = Path(job['path'])
    # Its folder must exist.
    if not path.parent.is_dir():
        # Refuse.
        raise ValueError('Choose an existing folder to save the chapters in.')
    # Make the text.
    text = exporters[job['kind']](job['document'])
    # Mode 'x' creates the file and fails if it already exists; newline='\n' keeps Unix line endings on every system.
    with open(path, 'x', encoding='utf-8', newline='\n') as file:
        # Write the text.
        file.write(text)
    # Return the path, the number of bytes (encoded size) and any notes (rounding).
    return {'path': str(path), 'bytes': len(text.encode('utf-8')),
            'notes': chapters.export_notes(job['document'], job['kind'])}


# Turn a number from a job into an exact Fraction. Accepts whole or decimal numbers, 'n/d' text, or numbers in text. Raises ValueError (plain words, naming `what`) for a missing value, NaN, infinity, a zero denominator, or a size past 10^12.
def _exact(value, what):
    """A number from a job as a Fraction: a whole or decimal number, or 'n/d'. Refused in plain words when it is missing,
    not a number, infinite, not a number at all (NaN), a fraction with nothing to divide by, or past a trillion."""
    # Any failure below is turned into the plain message at the except.
    try:
        # A bool (True is 1 in Python) and None are not numbers here.
        if isinstance(value, bool) or value is None:
            # Jump to the shared message.
            raise ValueError
        # A float that is NaN (the only number not equal to itself) or infinite.
        if isinstance(value, float) and (value != value or value in (float('inf'), float('-inf'))):
            # Jump to the shared message.
            raise ValueError
        # Text is trimmed; a float goes through repr so 0.1 becomes the text '0.1', not a long binary fraction; anything else goes straight to Fraction.
        result = Fraction(value.strip() if isinstance(value, str) else repr(value) if isinstance(value, float) else value)
    # These are the errors Fraction can raise for bad input.
    except (ValueError, TypeError, ZeroDivisionError, OverflowError):
        # One plain message for all of them; 'from None' hides the technical cause.
        raise ValueError(f'{what} must be a number (or a fraction such as 25/24 whose bottom part is not zero).') from None
    # A huge value would make later times meaningless.
    if abs(result) > 10 ** 12:
        # Refuse.
        raise ValueError(f'{what} is too large.')
    # Return the exact number.
    return result


# Return the media tools a job needs. Raises ValueError when job['tools'] lacks ffmpeg or ffprobe.
def _tools(job):
    """The tools a job that reads the media file needs; the worker passes them in `job['tools']`."""
    # The worker puts the tool paths in the job.
    tools = job.get('tools')
    # Both ffmpeg and ffprobe must be given.
    if not isinstance(tools, dict) or not tools.get('ffmpeg') or not tools.get('ffprobe'):
        # Refuse.
        raise ValueError('The media tools were not given to the job.')
    # Return the dictionary.
    return tools


# `--chapter-picture`: store a picture for one chapter, from a frame of the file or from a picture file. Raises ValueError for a missing folder or request, and whatever chapter_pictures raises for a bad frame or image. Side effect: writes a picture file into the picture folder.
def picture_job(job, tools):
    """`--chapter-picture`: store a chapter picture from a frame of the file or from a picture file.

    job: {'path', 'frame' (a picture number from 0) or 'image' (a picture file), 'pictureFolder', 'hasVideo'}.
    Returns {'picture': {...}}."""
    # Local import of the picture helpers.
    import chapter_pictures
    # Folder where pictures are stored.
    folder = job.get('pictureFolder')
    # It must be a non-empty text.
    if not isinstance(folder, str) or not folder:
        # Refuse in plain words.
        raise ValueError('The picture folder is needed.')
    # A frame number is given (0 is a valid number, so this tests for None).
    if job.get('frame') is not None:
        # Take that frame from the file as a PNG when the job asks, else a JPEG.
        return {'picture': chapter_pictures.grab_frame(
            job.get('path') or '', job['frame'], folder, tools, kind='png' if job.get('format') == 'png' else 'jpeg')}
    # Otherwise a picture file may be given.
    if isinstance(job.get('image'), str) and job['image']:
        # Copy and check the image into the folder; `details` describes it for the app.
        picture, details = chapter_pictures.choose_image(job['image'], folder)
        # Return the stored picture and its details.
        return {'picture': picture, 'details': details}
    # Neither a frame nor an image was given.
    raise ValueError('Give a picture number (frame) or a picture file (image).')


# `--chapter-bars`: look for black bars around a stored picture and, when there are some, make a cropped copy to show beside it. Raises ValueError for a missing folder or bad picture. Does not change the chapters.
def bars_job(job):
    """`--chapter-bars`: look for black bars on a stored chapter picture and, when there are some to offer, make the cropped
    picture so that the person can see both. job: {'pictureFolder', 'picture'}. Changes nothing in the chapters."""
    # Local import of the picture helpers.
    import chapter_pictures
    # Folder where pictures are stored.
    folder = job.get('pictureFolder')
    # It must be a non-empty text.
    if not isinstance(folder, str) or not folder:
        # Refuse in plain words.
        raise ValueError('The picture folder is needed.')
    # Check the picture description is well formed.
    chapter_pictures.check_picture(job.get('picture'))
    # Make the preview and return what the app shows.
    return chapter_pictures.bars_preview(folder, job['picture'])


# The UIDs a job says tags point at (the app or worker read them with `tag_targets_of`); only whole numbers are kept.
def _target_list(job):
    """The `tagTargets` of a job as a list of whole numbers (a missing or malformed value gives an empty list)."""
    # A job without the field, or with something that is not a list, has no targets to avoid.
    values = job.get('tagTargets') if isinstance(job, dict) else None
    # Keep whole numbers only (bool is an int in Python, so it is named and refused).
    return [value for value in values if isinstance(value, int) and not isinstance(value, bool)] \
        if isinstance(values, list) else []


def exact_duration(path, tools):
    """The exact length of a Matroska file in whole nanoseconds from `mkvmerge -J`, or None when it cannot be read.

    FFprobe prints the length to six decimals (microseconds), so a chapter end worked out from the end of the file
    would be off by up to 999 ns (F5 of #392). MKVToolNix states the length as a whole number of nanoseconds
    (container.properties.duration). Needs tools['mkvmerge']; any failure gives None so the caller can fall back."""
    # Without mkvmerge there is no exact value.
    if not tools.get('mkvmerge'):
        # The caller falls back to the FFprobe length.
        return None
    # Any failure to run or read the tool is "not known", never a crash.
    try:
        # -J prints the identification of the file as JSON; the path is absolute so it is never read as an option.
        data = json.loads(_run([tools['mkvmerge'], '-J', str(Path(path).expanduser().absolute())]))
        # The length in nanoseconds, as a JSON whole number.
        value = data['container']['properties']['duration']
    # The duration could not be read.
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError):
        # Unknown, not wrong.
        return None
    # Only a positive whole number is a length.
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def tag_targets_of(path, tools):
    """The chapter and edition UIDs the tags of a Matroska file point at (a sorted list; empty when none or unreadable).

    Used so that a new UID never equals one a tag already aims at (F4 of #392). Needs tools['mkvextract']."""
    # No MKVToolNix, or not a Matroska file: nothing can be read, so nothing is avoided.
    if not tools.get('mkvextract') or Path(path).suffix.lower() not in MATROSKA:
        # An empty list is the safe answer.
        return []
    # A failure to read the tags must not stop the job; the random 64-bit UIDs make a clash very unlikely anyway.
    try:
        # `mkvextract <file> tags -` prints the tags as XML on standard output.
        data = _run([tools['mkvextract'], str(Path(path).expanduser().absolute()), 'tags', '-'])
    # mkvextract failed or the output is not valid.
    except (ValueError, OSError, subprocess.SubprocessError):
        # Nothing read.
        return []
    # The parser lives with the model so that every reader of tags agrees.
    return sorted(chapters.tag_target_uids(data))


def generate_job(job):
    """`--generate-edition`: build an ordered chapter set from a filter and say what it would be (D-239, D-240).

    job: {'document', 'request' (see edition_filter), 'source' (the media file; optional), 'duration' (ns; optional)}.
    Returns {'edition', 'preview', 'problems'} and changes nothing on disk or in the document: the app adds the set
    only when the person presses Add. A WebM document is refused because WebM does not keep the ordered flag.
    When 'source' is a Matroska file the exact length (`exact_duration`) and the tag targets are read from it."""
    # The editing code that holds the rules lives in its own module.
    import edition_filter
    # The document is the app's JSON; refuse a shape the model cannot read before anything uses it.
    document = job['document']
    # Same validation as every other chapter job.
    validate_shape(document)
    # WebM drops EditionFlagOrdered (see matroska_keep WEBM_DROPPED), so a generated set could not be kept.
    source = job.get('source')
    # A WebM file is recognised by the document's origin or by the source file's name.
    if document.get('origin') == 'webm' or (isinstance(source, str) and source.lower().endswith('.webm')):
        # A plain reason, as the plan for #392 requires.
        raise ValueError('A WebM file does not keep ordered chapter sets, so one cannot be made for it.')
    # The file's length and tag targets, when the file and the tools are there.
    duration, targets = job.get('duration'), _target_list(job)
    # Only a real file is read; anything else leaves the values from the job.
    if isinstance(source, str) and source and Path(source).is_file():
        # The tools the worker found itself (never the caller's).
        tools = job.get('tools') or {}
        # The exact length wins over a rounded one from the app.
        duration = exact_duration(source, tools) or duration
        # Add the UIDs tags point at to any the job already named.
        targets = sorted(set(targets) | set(tag_targets_of(source, tools)))
    # The length must be a whole number or absent.
    if isinstance(duration, bool) or not (duration is None or isinstance(duration, int)):
        # Refuse text, floats and the like rather than do inexact sums with them.
        raise ValueError('The length of the file must be a whole number of nanoseconds.')
    # The generator is pure: it returns the set, a preview and the problems.
    return edition_filter.generate(document, job.get('request') or {}, duration, targets)


# The ids of the chapters that are entirely blank and no longer than the job's 'blankLimit' seconds (D-394); none when the limit is 0 or missing, or when no picture can be read.
def _blank_ids(job, chapter_list, source, chapter_pictures):
    """The uids of the blank short chapters of `chapter_list`, or [] (the check never fails a job: any trouble means none)."""
    # The limit in seconds, held to 0 to 30; a bad value turns the check off.
    try:
        # A number from the app.
        limit = max(0.0, min(30.0, float(job.get('blankLimit') or 0)))
    # Not a number.
    except (TypeError, ValueError):
        # Off.
        return []
    # Off, or nothing to look at.
    if limit <= 0 or not chapter_list:
        # None found.
        return []
    # Any trouble reading the file means "none found": a blank check must never stop the real work.
    try:
        # The look itself.
        return chapter_pictures.blank_chapter_ids(chapter_list, source, _tools(job), limit)
    # Anything at all (FFmpeg, the file, a bad chapter): none found.
    except Exception:
        # None found.
        return []


# `--modify-chapters`: apply one bulk change from the editor's menu to a document and return it. The docstring lists the actions. Raises ValueError for a bad document, a missing set or chapter, a read-only set or a bad value. Changes the document in place; the first-frames action also writes pictures into the picture folder.
def modify_job(job):
    """`--modify-chapters`: one bulk change of the editor's menu, done here so the app and the worker agree on it.

    job: {'document', 'action', 'edition', 'path' (the chapter, or [] for the whole set), ...}. Actions: shift
    (offsetMs), stretch (factor as 'n/d' or a number), language (language), renumber (pattern), sort, generate (step
    in ms, or parts, and pattern, language), duplicate-edition, duplicate-chapter, new-uid.
    """
    # The document from the app.
    document = job['document']
    # Refuse a malformed one, and fill in defaults.
    validate_shape(document)
    # Which action to do.
    action = job.get('action')
    # A plain-words note for the app; only the generate action sets it.
    notice = None
    # The list of chapter sets.
    editions = document['editions']
    # Which set the change applies to (the first by default).
    number = job.get('edition', 0)
    # It must be a whole number that is in range.
    if not isinstance(number, int) or not 0 <= number < len(editions):
        # Refuse in plain words.
        raise ValueError('That chapter set does not exist.')
    # The chosen set.
    edition = editions[number]
    # A set that plays parts of files in an order cannot be changed yet.
    if edition.get('readOnly'):
        # Refuse with the model's standard reason.
        raise ValueError(chapters.READ_ONLY_REASON)
    # The list of chapters being edited; starts as the set's top level.
    target = edition['chapters']
    # Where in the tree to act: a list of positions, [] for the whole set.
    path = job.get('path') or []
    # The chapter the path points at, None for the whole set.
    node = None
    # Follow the path one position at a time.
    for position in path:
        # Each position must be a whole number inside the current list.
        if not isinstance(position, int) or not 0 <= position < len(target):
            # Refuse in plain words.
            raise ValueError('That chapter does not exist.')
        # Move to that chapter.
        node = target[position]
        # Descend into its sub-chapters, so `target` ends as the list the action works on.
        target = node['children']
    # Move every time in the list by an offset; the milliseconds are exact (Fraction) and then converted to nanoseconds.
    if action == 'shift':
        # Shift (the model refuses a result that is too large).
        chapters.shift_times(target, round(_exact(job.get('offsetMs'), 'The shift') * 1_000_000))
    # Multiply every time by a factor, to fix a speed change.
    elif action == 'stretch':
        # Stretch exactly, with the factor as an exact fraction.
        chapters.stretch_times(target, _exact(job.get('factor'), 'The factor'))
    # Give every name in the list one language.
    elif action == 'language':
        # Set the language (the model checks it is valid).
        chapters.set_language(target, job['language'])
    # Rename the chapters by a pattern such as 'Chapter {n}'.
    elif action == 'renumber':
        # Renumber the names.
        chapters.renumber(target, job.get('pattern', 'Chapter {n}'))
    # Put the chapters in time order.
    elif action == 'sort':
        # An ordered set plays in the order it is stored, so sorting it by time would change what plays (D-238).
        if edition.get('ordered'):
            # Refuse in plain words, and say how to change the order instead.
            raise ValueError('This chapter set plays its chapters in the order they are stored, so it is not sorted by '
                             'time. Use Move Up and Move Down to change the order.')
        # Sort.
        chapters.sort_chapters(target)
    # Make sub-chapters inside the chosen chapter at a regular step or in equal parts.
    elif action == 'generate':
        # It needs a chosen chapter to act on.
        if node is None:
            # Refuse in plain words.
            raise ValueError('Choose the chapter to add sub-chapters to.')
        # The step in ms as an exact number, converted to nanoseconds; None when parts are used instead.
        step = round(_exact(job['stepMs'], 'The step') * 1_000_000) if job.get('stepMs') else None
        # Picture times, when the job names a media file with pictures (#426); otherwise None and times are only rounded.
        grid = None
        # Set when the pictures could not be read, so the answer can say times were only rounded.
        notice = None
        # The media file, if one was given and exists.
        source = Path(job.get('source') or '').expanduser().absolute() if job.get('source') else None
        # Only a real file can give picture times.
        if source is not None and source.is_file():
            # The tools to read it with.
            tools = _tools(job)
            # Reading the pictures may fail (a damaged or unreadable file); the sub-chapters are then still made, rounded.
            try:
                # Does it have a picture track.
                info = probe_summary(str(source), tools)
                # List the exact picture times, in nanoseconds.
                if info['hasVideo']:
                    # A time limit and output cap keep a very long film from tying the app up; beyond them the times are rounded.
                    with bounded(SNAP_LIMIT_SECONDS, RUN_CAP):
                        # Listing is capped at SNAP_MAX_PICTURES pictures.
                        grid = cached_picture_grid(source, tools, info['videoIndex'], SNAP_MAX_PICTURES)
            # Too many pictures (or too slow): rounded times, said plainly.
            except TooManyPictures:
                # No picture times.
                grid = None
                # The words the app shows.
                notice = 'The media file has too many pictures to line sub-chapters up with them, so the times were rounded instead.'
            # ffprobe failed or printed something unreadable.
            except (ValueError, KeyError, IndexError, OSError, ZeroDivisionError, TypeError):
                # No picture times; say so in the answer.
                grid = None
                notice = 'The pictures of the media file could not be read, so the sub-chapter times were rounded instead.'
        # Generate them, using unused UIDs so no identifier repeats.
        fallback = chapters.generate_sub_chapters(node, step, job.get('parts'), job.get('pattern', 'Chapter {n}'),
                                                  job.get('language', 'und'), chapters.used_uids(document, _target_list(job)),
                                                  grid)
        # Snapping that did not fit the chapter is reported too (the first notice wins when both apply).
        notice = notice or fallback
    # Remove every chapter picture.
    elif action == 'remove-pictures':
        # Let the model apply the 'remove-pictures' fix to the whole document.
        chapters.apply_fix(document, {'fix': 'remove-pictures', 'path': [], 'edition': number})
    # Give each chapter without a picture the first frame at its start.
    elif action == 'first-frames':
        # Local import of the picture helpers.
        import chapter_pictures
        # The media file to take frames from.
        source = Path(job.get('source') or '').expanduser().absolute()
        # The file and a folder to store pictures in are both needed.
        if not source.is_file() or not job.get('pictureFolder'):
            # Refuse in plain words.
            raise ValueError('The file and the picture folder are needed to take first frames.')
        # There must be chapters to give pictures to.
        if not chapters.plain_chapters(document):
            # Refuse.
            raise ValueError('There are no chapters to take pictures for.')
        # Take the frames; this needs the tools and writes picture files into the folder.
        chapter_pictures.first_frames(document, source, job['pictureFolder'], _tools(job), origin='frame')
    # Give each chapter without a picture the frame at its start, saying how far it has got (D-370, D-373): the editor's
    # "Generate Chapter Pictures" button. All or none: when a frame cannot be taken, or a refusal applies, no picture is added
    # and the sentences say why. Only the document and the sentences come back; nothing else is written.
    elif action == 'generate-pictures':
        # Local import of the picture helpers.
        import chapter_pictures
        # The media file to take frames from.
        source = Path(job.get('source') or '').expanduser().absolute()
        # The file and a folder to store pictures in are both needed.
        if not source.is_file() or not job.get('pictureFolder'):
            # Refuse in plain words.
            raise ValueError('The file and the picture folder are needed to make chapter pictures.')
        # The sentences the picture step wants the person to read, in order.
        said = []

        # One step line and one fraction for each picture, flushed so the app shows them now.
        def going(done, total):
            # The step in plain words.
            print('MEEDYA_STEP=' + (f'Making the picture for chapter {min(done + 1, total)} of {total}' if done < total else 'Pictures made'), flush=True)
            # The fraction.
            print(f'MEEDYA_PROGRESS={done / max(total, 1):.3f}', flush=True)
        # The short blank chapters, found first from the same samples the pictures use (D-394); the app removes them afterwards.
        blank_ids = _blank_ids(job, chapters.plain_chapters(document), source, chapter_pictures)
        # Take the frames from the file itself, from time zero.
        added = chapter_pictures.fill_missing(chapters.plain_chapters(document), [(0, None, source, 0)], job['pictureFolder'],
                                              _tools(job), said.append, chapter_pictures.document_format(document), going)
        # The document with the new pictures and the sentences.
        return {'document': document, 'pictures': added, 'pictureMessages': said, 'blankIds': blank_ids}
    # Find the chapters in which every picture is blank and which are no longer than the limit (D-394). Nothing is changed:
    # only the ids come back, and the app removes them as one undoable step.
    elif action == 'blank-chapters':
        # Local import of the picture helpers.
        import chapter_pictures
        # The media file to look at.
        source = Path(job.get('source') or '').expanduser().absolute()
        # The file is needed.
        if not source.is_file():
            # Refuse in plain words.
            raise ValueError('The file is needed to look for blank chapters.')
        # The ids of the blank short chapters of the first set's top level.
        return {'document': document, 'blankIds': _blank_ids(job, chapters.plain_chapters(document), source, chapter_pictures)}
    # Copy a whole chapter set.
    elif action == 'duplicate-edition':
        # Insert a deep copy just after the original; new UIDs are chosen so they do not clash with the UIDs in the file's tag targets.
        editions.insert(number + 1, chapters.duplicate(edition, chapters.used_uids(document, _target_list(job))))
        # The copy is not the default set (only one set may be default).
        editions[number + 1]['default'] = False
    # Copy one chapter.
    elif action == 'duplicate-chapter':
        # It needs a chosen chapter.
        if node is None:
            # Refuse in plain words.
            raise ValueError('Choose the chapter to duplicate.')
        # Start from the set's top level.
        siblings = edition['chapters']
        # Follow the path down to the list that holds the chapter (all positions but the last).
        for position in path[:-1]:
            # Descend.
            siblings = siblings[position]['children']
        # Insert a copy of the chapter just after the original, with new UIDs that clash with nothing.
        siblings.insert(path[-1] + 1, chapters.duplicate(node, chapters.used_uids(document, _target_list(job))))
    # Any other action name.
    else:
        # Refuse in plain words.
        raise ValueError('Unknown chapter action.')
    # Return the changed document for the app to show, with a notice when picture snapping was skipped.
    return {'document': document, 'notice': notice} if notice else {'document': document}
