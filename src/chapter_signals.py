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
from bisect import bisect_left
from array import array
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time
from fractions import Fraction

import chapter_files
import chapters
import job_progress

# Raise this whenever what the store holds, or how it is measured, changes: old stores are then simply not found.
VERSION = 1
MAGIC = b'MEEDYASIG1\n'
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
MAX_BYTES = 500 * 1024 * 1024
MAX_FRAMES = 3_000_000
MAX_BINS = 36_000_000
MAX_HEADER = 1_000_000
# Text FFmpeg prints is cut here; real output is about 22 bytes a picture, so this is well above any file.
TEXT_CAP = 512 * 1024 * 1024
# Seconds with no new output after which a run is stopped.
STALL = 60
# Folders left by a worker that was killed are removed when they are this old (seconds).
LEFTOVER_AGE = 86_400
WORK_PREFIX = '.signals-work-'
SUFFIXES = ('.chapsig', '.chapsig-partial')

REFUSE_PICTURES = ('The pictures of this file could not be read, so scene changes cannot be suggested. '
                   'Silence can still be used.')
REFUSE_SOUND = 'The sound of this file could not be read, so silence cannot be suggested.'
REFUSE_BOTH = 'This file could not be analysed, so no chapters can be suggested from it.'

# Set by a stop request (SIGTERM, SIGINT); the analysis loops look at it every few hundredths of a second.
stop_requested = threading.Event()


class Stopped(ValueError):
    """A stop was asked for before anything useful was read. A ValueError, so the worker prints its message as the one
    plain failure line the app shows ("Stopped at your request.")."""


# ---------------------------------------------------------------- stop handling

def install_stop_handler():
    """Make SIGTERM and SIGINT set `stop_requested` instead of ending the worker at once, so that FFmpeg is ended and
    the temporary files are removed first. Only the main thread can install a signal handler; elsewhere (a test calling
    `analyse` from a thread) it does nothing and the caller sets `stop_requested` itself."""
    stop_requested.clear()
    if threading.current_thread() is not threading.main_thread():
        return

    def request(*_):
        stop_requested.set()

    for number in (signal.SIGTERM, signal.SIGINT):
        signal.signal(number, request)


# ---------------------------------------------------------------- job checks

def _whole(value, name, low=0, high=2 ** 62):
    """An integer inside limits, never a bool; ValueError with a plain sentence otherwise."""
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ValueError(f'{name} is not a usable number.')
    return value


def _cache_folder(value):
    """The folder for the store, created owner-only when missing. It must be an absolute path and not a link."""
    if not isinstance(value, str) or not value or '\x00' in value or not os.path.isabs(value):
        raise ValueError('The folder for the analysis results was not given.')
    folder = Path(value)
    if folder.is_symlink():
        raise ValueError('The folder for the analysis results cannot be a link.')
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not folder.is_dir():
        raise ValueError('The folder for the analysis results is not a folder.')
    return folder


def check_job(job):
    """Validate an analyse job and return its numbers: (source Path, cache folder, start ns or 0, end ns or None,
    sound track index or None, threads, stall seconds)."""
    if not isinstance(job, dict):
        raise ValueError('The chapter job is not in the expected form.')
    source = job.get('source')
    if not isinstance(source, str) or not source or '\x00' in source:
        raise ValueError('Choose a media file to analyse.')
    path = Path(source).expanduser().absolute()
    if not path.is_file():
        raise ValueError('The file to analyse does not exist.')
    start = _whole(job.get('startNs', 0), 'The start of the range')
    end = job.get('endNs')
    end = None if end is None else _whole(end, 'The end of the range')
    if end is not None and end <= start:
        raise ValueError('The end of the range must come after its start.')
    track = job.get('soundTrack')
    track = None if track is None else _whole(track, 'The sound track', 0, 1000)
    threads = _whole(job.get('threads', 4), 'The thread count', 1, 16)
    stall = _whole(job.get('stallSeconds', STALL), 'The stall limit', 1, 3600)
    return path, _cache_folder(job.get('cache')), start, end, track, threads, stall


# ---------------------------------------------------------------- probing

def probe_sound(path, tools):
    """The sound tracks of a file: [{'index': stream number, 'rate': samples a second, 'language': tag or ''}]."""
    data = json.loads(chapter_files._run([tools['ffprobe'], '-v', 'error', '-show_entries',
                                          'stream=index,codec_type,sample_rate:stream_tags=language', '-of', 'json',
                                          path]))
    found = []
    for stream in data.get('streams', []):
        if stream.get('codec_type') == 'audio':
            try:
                rate = int(stream.get('sample_rate') or 0)
            except (TypeError, ValueError):
                rate = 0
            found.append({'index': stream['index'], 'rate': rate if 0 < rate <= 1_000_000 else 0,
                          'language': str(stream.get('tags', {}).get('language', ''))[:35]})
    return found


def tool_version(tools):
    """The first line of `ffmpeg -version`, part of the cache key so that a new FFmpeg measures afresh."""
    try:
        text = chapter_files._run([tools['ffmpeg'], '-version'], limit=20, cap=1024 * 1024)
        return text.split(b'\n', 1)[0].decode(errors='replace')[:200]
    except (ValueError, OSError):
        return ''


def cache_key(path, start, end, video_index, sound_index, tools):
    """The name of a store: it changes when the file, the range, the tracks, FFmpeg or the analysis version changes."""
    identity = chapter_files.revision(path)
    text = json.dumps([VERSION, str(path), identity[2], identity[3], start, end, video_index, sound_index,
                       tool_version(tools)])
    return hashlib.sha256(text.encode()).hexdigest()[:40]


# ---------------------------------------------------------------- the store

def _little(items):
    """The array as little-endian bytes, whatever this machine uses."""
    if sys.byteorder == 'big':
        items = array(items.typecode, items)
        items.byteswap()
    return items.tobytes()


def _from_little(data, code):
    """An array of the type code from little-endian bytes."""
    items = array(code)
    items.frombytes(data)
    if sys.byteorder == 'big':
        items.byteswap()
    return items


# The pieces of a store in order, each with the array type code that holds it ('s' is raw bytes).
PARTS = (('times', 'q'), ('scene', 'H'), ('black', 'B'), ('signature', 's'), ('levels', 'h'))


def store_path(folder, key, partial=False):
    """Where the result with this key lives in the cache folder."""
    return Path(folder) / (key + SUFFIXES[1 if partial else 0])


def write_store(path, header, times, scene, black, signature, levels):
    """Write a store: a magic line, the header as JSON, then the numbers. Written to a new name and renamed into place,
    so a reader never meets half a file."""
    pieces = {'times': _little(array('q', times)), 'scene': _little(array('H', scene)),
              'black': bytes(array('B', black)), 'signature': bytes(signature), 'levels': _little(array('h', levels))}
    header = dict(header, version=VERSION, sizes={name: len(pieces[name]) for name, _ in PARTS})
    text = json.dumps(header, sort_keys=True).encode()
    temporary = Path(str(path) + f'.{os.getpid()}.new')
    try:
        with open(temporary, 'wb') as out:
            os.fchmod(out.fileno(), 0o600)
            out.write(MAGIC + struct.pack('<I', len(text)) + text)
            for name, _ in PARTS:
                out.write(pieces[name])
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


class Signals:
    """What a store holds: `header` (a dict), `times` (picture times, ns), `scene` (0 to 1), `black` (per cent of
    black pixels), `signature` (144 bytes a picture), `levels` (dB of every 10 ms, -100 for silence)."""

    def __init__(self, header, times, scene, black, signature, levels):
        self.header, self.times, self.scene, self.black = header, times, scene, black
        self.signature, self.levels = signature, levels


def read_store(path):
    """Read and check a store. ValueError when the file is not a store of this version or is damaged."""
    try:
        with open(path, 'rb') as source:
            if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
                raise ValueError('not a file')
            if source.read(len(MAGIC)) != MAGIC:
                raise ValueError('not a store')
            (length,) = struct.unpack('<I', source.read(4))
            if length > MAX_HEADER:
                raise ValueError('header too large')
            header = json.loads(source.read(length))
            if not isinstance(header, dict) or header.get('version') != VERSION:
                raise ValueError('another version')
            sizes = header['sizes']
            blobs = {}
            for name, code in PARTS:
                size = sizes[name]
                if not isinstance(size, int) or size < 0 or size > 2 ** 33:
                    raise ValueError('bad size')
                data = source.read(size)
                if len(data) != size:
                    raise ValueError('short file')
                blobs[name] = data
            if source.read(1):
                raise ValueError('extra bytes')
    except (OSError, struct.error, KeyError, TypeError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as error:
        raise ValueError('The saved analysis results are damaged or from another version.') from error
    times = list(_from_little(blobs['times'], 'q'))
    scene = [value / 65535 for value in _from_little(blobs['scene'], 'H')]
    black = list(blobs['black'])
    levels = [value / 10 for value in _from_little(blobs['levels'], 'h')]
    count = len(times)
    if len(scene) != count or len(black) != count or len(blobs['signature']) != count * SIGNATURE:
        raise ValueError('The saved analysis results are damaged or from another version.')
    return Signals(header, times, scene, black, blobs['signature'], levels)


def load(folder, key):
    """The stored result for a key (a complete one first, else a partial one), as `Signals`; ValueError when there is
    none. The file is touched, so the least recently used one is removed first."""
    for partial in (False, True):
        path = store_path(folder, key, partial)
        if path.is_file() and not path.is_symlink():
            result = read_store(path)
            os.utime(path)
            return result
    raise ValueError('The analysis results are not there any more. Analyse the file again.')


def _entries(folder):
    """(path, size, modified time) of every store in the folder; links and other things are ignored."""
    rows = []
    for item in Path(folder).iterdir():
        if item.name.endswith(SUFFIXES) and not item.is_symlink():
            try:
                info = item.stat()
            except OSError:
                continue
            if stat.S_ISREG(info.st_mode):
                rows.append((item, info.st_size, info.st_mtime))
    return rows


def trim_cache(folder, keep=None, entries=MAX_ENTRIES, size=MAX_BYTES):
    """Remove the least recently used stores until at most `entries` stores and `size` bytes are left. The store named
    by `keep` is never removed. Returns the paths removed."""
    rows = sorted(_entries(folder), key=lambda row: row[2])
    total = sum(row[1] for row in rows)
    removed = []
    for path, bytes_, _ in rows:
        if len(rows) - len(removed) <= entries and total <= size:
            break
        if keep is not None and path == Path(keep):
            continue
        try:
            path.unlink()
        except OSError:
            continue
        total -= bytes_
        removed.append(path)
    return removed


def clear_cache(folder):
    """The Clear button: remove every store (and nothing else) from the folder. Returns how many were removed."""
    count = 0
    for path, _, _ in _entries(folder):
        try:
            path.unlink()
            count += 1
        except OSError:
            pass
    return count


def sweep_leftovers(folder, age=LEFTOVER_AGE):
    """Remove working folders that an earlier worker left behind when it was killed (older than `age` seconds)."""
    for item in Path(folder).iterdir():
        if item.name.startswith(WORK_PREFIX) and item.is_dir() and not item.is_symlink():
            try:
                if time.time() - item.stat().st_mtime > age:
                    shutil.rmtree(item, ignore_errors=True)
            except OSError:
                pass


# ---------------------------------------------------------------- running FFmpeg

def _seconds(ns):
    """Nanoseconds as seconds text with nine decimals, for an FFmpeg time option."""
    return f'{ns // NS}.{ns % NS:09d}'


def picture_graph(index):
    """The filter graph of the picture pass for the stream number `index` (a number, never text from the file). Output
    `s` carries the scene score and the black share of every picture and prints them on standard output; output `g` is
    the 16 by 9 grey signature. Both are looked at 360 pictures high at most."""
    return (f'[0:{int(index)}]scale=-2:min({LOOK_HEIGHT}\\,ih),format=yuv420p,split=2[a][b];'
            f"[a]select='gte(scene,0)',blackframe=amount=0:threshold={BLACK_LEVEL},"
            'metadata=mode=print:file=-[s];'
            '[b]scale=16:9:flags=area,format=gray[g]')


SOUND_FILTER = ('aresample=48000,asetnsamples=n=480:p=0,astats=metadata=1:reset=1,'
                'ametadata=mode=print:key=lavfi.astats.Overall.RMS_level:file=-')


def _range_arguments(start, end):
    """Input options that limit FFmpeg to the range: where to start and how long to read."""
    arguments = []
    if start:
        arguments += ['-ss', _seconds(start)]
    if end is not None:
        arguments += ['-t', _seconds(end - start)]
    return arguments


def _watch(process, files, expected, progress, stall):
    """Wait for FFmpeg to end. `files` are the output files whose growth shows life; `expected()` is the fraction done
    (0 to 1) or None. Returns 'done' or 'stopped'; ValueError when nothing grew for `stall` seconds. FFmpeg is ended
    on a stop and on a stall."""
    last_size, last_growth = -1, time.monotonic()
    while process.poll() is None:
        if stop_requested.is_set():
            _end(process)
            return 'stopped'
        size = sum(_size(item) for item in files)
        if size != last_size:
            last_size, last_growth = size, time.monotonic()
        elif time.monotonic() - last_growth > stall:
            _end(process)
            raise ValueError(f'The analysis made no progress for {stall} seconds, so it was stopped.')
        fraction = expected()
        if progress is not None and fraction is not None:
            progress(min(max(fraction, 0.0), 1.0))
        time.sleep(0.02)
    return 'done'


def _size(path):
    try:
        return os.stat(path).st_size
    except OSError:
        return 0


def _end(process):
    """End FFmpeg: politely first, by force after two seconds."""
    process.terminate()
    try:
        process.wait(timeout=2)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def _start(arguments, stdout, nice=True):
    """Start a program with an argument list, no shell, no input, the lowest scheduling priority and its error text in
    a file kept small."""
    return subprocess.Popen([str(item) for item in arguments], stdin=subprocess.DEVNULL, stdout=stdout,
                            stderr=subprocess.DEVNULL, preexec_fn=(lambda: os.nice(10)) if nice else None)


def parse_picture_stats(path, cap=TEXT_CAP):
    """(scene scores, black per cents) from the picture pass text, one entry per picture, read line by line. Anything
    that is not one of the three expected kinds of line is ignored; a value that is not a number counts as 0."""
    scene, black = [], []
    read = 0
    with open(path, 'rb') as text:
        for raw in text:
            read += len(raw)
            if read > cap:
                raise ValueError('The picture analysis printed more than expected, so it was stopped.')
            line = raw.decode('ascii', errors='replace').strip()
            if line.startswith('frame:'):
                if len(scene) >= MAX_FRAMES:
                    raise ValueError('This file has more pictures than can be analysed.')
                scene.append(0)
                black.append(0)
            elif line.startswith('lavfi.scene_score=') and scene:
                scene[-1] = _unit(line.split('=', 1)[1])
            elif line.startswith('lavfi.blackframe.pblack=') and black:
                black[-1] = _percent(line.split('=', 1)[1])
    return scene, black


def _unit(text):
    """A score 0 to 1 as a 16-bit whole number; anything unreadable is 0."""
    try:
        value = float(text)
    except ValueError:
        return 0
    return round(min(max(value, 0.0), 1.0) * 65535) if value == value else 0


def _percent(text):
    """A whole per cent 0 to 100; anything unreadable is 0."""
    try:
        value = int(float(text))
    except (ValueError, OverflowError):
        return 0
    return min(max(value, 0), 100)


def parse_levels(path, cap=TEXT_CAP):
    """The loudness of every 10 ms as tenths of a dB (a whole number, -1000 for silence), read line by line."""
    levels = []
    read = 0
    with open(path, 'rb') as text:
        for raw in text:
            read += len(raw)
            if read > cap:
                raise ValueError('The sound analysis printed more than expected, so it was stopped.')
            line = raw.decode('ascii', errors='replace').strip()
            if line.startswith('lavfi.astats.Overall.RMS_level='):
                if len(levels) >= MAX_BINS:
                    raise ValueError('This file has more sound than can be analysed.')
                levels.append(_tenths(line.split('=', 1)[1]))
    return levels


def _tenths(text):
    """dB text as whole tenths of a dB between -1000 and 0; '-inf', 'nan' and rubbish are silence."""
    try:
        value = float(text)
    except ValueError:
        return -1000
    if value != value or value < -100:
        return -1000
    return round(min(value, 0.0) * 10)


# ---------------------------------------------------------------- the analysis

def _plan(hasp, hass, seconds):
    """The steps for the progress lines, weighted by how long each takes (pictures about ten times the sound)."""
    steps = [('list', 'Listing the pictures', 'read', max(int(seconds), 1))] if hasp else []
    if hasp:
        steps.append(('pictures', 'Looking at the pictures', 'read', max(int(seconds * 10), 1)))
    if hass:
        steps.append(('sound', 'Listening to the sound', 'read', max(int(seconds), 1)))
    return steps


def analyse(job, tools, progress=True):
    """`--chapter-analyse`: read the file once and keep the signals.

    job: {'source', 'cache' (an absolute folder), 'startNs', 'endNs', 'soundTrack' (stream number), 'threads',
    'stallSeconds'}. Returns {'key', 'cached', 'partial', 'notes', 'summary'}, where `summary` says what the store holds
    ('pictures', 'frameNs', 'hasSound', 'soundRate', 'duration', 'startNs', 'endNs', 'pictureUntilNs', 'soundUntilNs',
    'soundLanguage', 'soundTracks'). The signals themselves stay in the cache folder (`chapter_suggest` reads them).
    A stop keeps what was read as a partial result (`partial` true, with the times it covers); it raises Stopped when
    nothing was read. ValueError carries one plain sentence when the file cannot be analysed."""
    if not isinstance(tools, dict) or not tools.get('ffmpeg') or not tools.get('ffprobe'):
        raise ValueError('The media tools were not given to the job.')
    path, folder, start, end, track, threads, stall = check_job(job)
    sweep_leftovers(folder)
    info = chapter_files.probe_summary(path, tools)
    sounds = probe_sound(path, tools)
    chosen = next((item for item in sounds if item['index'] == track), None) if track is not None else None
    if track is not None and chosen is None:
        raise ValueError('That sound track does not exist.')
    chosen = chosen or (sounds[0] if sounds else None)
    video_index = info['videoIndex'] if info['hasVideo'] else None
    if video_index is None and chosen is None:
        raise ValueError(REFUSE_BOTH)
    duration = info['duration']
    range_end = end if end is not None else duration
    key = cache_key(path, start, end, video_index, chosen['index'] if chosen else None, tools)
    summary_notes = []
    cached = store_path(folder, key)
    if cached.is_file() and not cached.is_symlink():
        try:
            found = read_store(cached)
            os.utime(cached)
            return _answer(key, found, True, False, summary_notes)
        except ValueError:
            pass
    work = Path(tempfile.mkdtemp(prefix=WORK_PREFIX, dir=folder))
    os.chmod(work, 0o700)
    tracker = None
    try:
        seconds = max(((range_end or 0) - start) / NS, 1)
        if progress:
            tracker = job_progress.begin(_plan(video_index is not None, chosen is not None, seconds))
        stopped = False
        times, scene, black, signature, until_pictures = [], [], [], b'', start
        if video_index is not None:
            try:
                times, scene, black, signature, stopped = _pictures(path, tools, video_index, start, end, threads,
                                                                   stall, work, progress)
                until_pictures = (times[-1] + (info['frameNs'] or 0)) if times and stopped else range_end
            except ValueError as error:
                if chosen is None:
                    raise ValueError(REFUSE_PICTURES + ' ' + str(error)) from error
                summary_notes.append(REFUSE_PICTURES)
                video_index, times, scene, black, signature = None, [], [], [], b''
        levels, until_sound, sound_stopped = [], start, False
        if chosen is not None and not stopped:
            try:
                levels, sound_stopped = _sound(path, tools, chosen['index'], start, end, range_end, stall, work, progress)
                until_sound = start + len(levels) * BIN_NS if sound_stopped else range_end
            except ValueError as error:
                if video_index is None:
                    raise ValueError(REFUSE_BOTH + ' ' + str(error)) from error
                summary_notes.append(REFUSE_SOUND)
                chosen, levels = None, []
        stopped = stopped or sound_stopped
        if stopped and not times and not levels:
            raise Stopped('Stopped at your request.')
        header = {'source': str(path), 'startNs': start, 'endNs': range_end, 'duration': duration,
                  'frameNs': info['frameNs'], 'hasPictures': video_index is not None,
                  'pictureUntilNs': until_pictures if video_index is not None else None,
                  'hasSound': chosen is not None and bool(levels), 'soundUntilNs': until_sound if levels else None,
                  'soundRate': chosen['rate'] if chosen else 0, 'soundLanguage': chosen['language'] if chosen else '',
                  'soundTrack': chosen['index'] if chosen else None, 'soundTracks': [s['index'] for s in sounds],
                  'partial': stopped, 'ffmpeg': tool_version(tools)}
        target = store_path(folder, key, stopped)
        write_store(target, header, times, scene, black, signature, levels)
        trim_cache(folder, keep=target)
        return _answer(key, read_store(target), False, stopped, summary_notes)
    finally:
        if tracker is not None:
            job_progress.end()
        shutil.rmtree(work, ignore_errors=True)


def _answer(key, found, cached, partial, notes):
    """The reply of `analyse`: the key and a short summary; the numbers stay in the store."""
    header = found.header
    until = [value for value in (header.get('pictureUntilNs'), header.get('soundUntilNs')) if value is not None]
    return {'key': key, 'cached': cached, 'partial': bool(header.get('partial')) or partial, 'notes': notes,
            'summary': {'pictures': len(found.times), 'levels': len(found.levels),
                        'hasPictures': header.get('hasPictures', False), 'hasSound': header.get('hasSound', False),
                        'frameNs': header.get('frameNs'), 'duration': header.get('duration'),
                        'startNs': header.get('startNs'), 'endNs': header.get('endNs'),
                        'coveredUntilNs': min(until) if until else None,
                        'soundRate': header.get('soundRate'), 'soundLanguage': header.get('soundLanguage'),
                        'soundTrack': header.get('soundTrack'), 'soundTracks': header.get('soundTracks', [])}}


def _pictures(path, tools, index, start, end, threads, stall, work, progress):
    """The picture pass. Returns (times in ns, scene scores, black per cents, signature bytes, stopped)."""
    all_times = chapter_files.frame_times(path, tools, index)
    if not all_times:
        raise ValueError('The picture list of the file is empty.')
    ns_times = [chapters.seconds_to_ns(item) for item in all_times]
    first = bisect_left(ns_times, start)
    last = bisect_left(ns_times, end) if end is not None else len(ns_times)
    expected = last - first
    if expected <= 0:
        raise ValueError('There are no pictures in the chosen range.')
    if expected > MAX_FRAMES:
        raise ValueError('This file has more pictures than can be analysed.')
    job_progress.step('pictures')
    stats, raw = work / 'pictures.txt', work / 'signature.raw'
    arguments = [tools['ffmpeg'], '-nostdin', '-v', 'error', '-threads', threads, *_range_arguments(start, end),
                 '-i', path, '-filter_complex', picture_graph(index), '-map', '[s]', '-fps_mode', 'passthrough',
                 '-f', 'null', '-', '-map', '[g]', '-fps_mode', 'passthrough', '-f', 'rawvideo', raw]
    with open(stats, 'wb') as out:
        process = _start(arguments, out)
        state = _watch(process, (stats, raw), lambda: _size(raw) / SIGNATURE / expected,
                       job_progress.inner if progress else None, stall)
    if state == 'done' and process.returncode:
        raise ValueError('FFmpeg could not read the pictures.')
    scene, black = parse_picture_stats(stats)
    signature = raw.read_bytes() if raw.exists() else b''
    count = min(len(scene), len(signature) // SIGNATURE)
    if state == 'done':
        if abs(count - expected) > max(2, expected // 100):
            raise ValueError(f'FFmpeg gave {count} pictures where the file lists {expected}.')
        count = min(count, expected)
    elif count == 0:
        return [], [], [], b'', True
    return (ns_times[first:first + count], scene[:count], black[:count], signature[:count * SIGNATURE],
            state == 'stopped')


def _sound(path, tools, index, start, end, range_end, stall, work, progress):
    """The sound pass. Returns (levels in tenths of a dB, stopped)."""
    job_progress.step('sound')
    stats = work / 'sound.txt'
    arguments = [tools['ffmpeg'], '-nostdin', '-v', 'error', '-threads', 1, *_range_arguments(start, end), '-i', path,
                 '-map', f'0:{int(index)}', '-af', SOUND_FILTER, '-f', 'null', '-']
    wanted = ((range_end - start) / BIN_NS) if range_end else None
    with open(stats, 'wb') as out:
        process = _start(arguments, out)
        state = _watch(process, (stats,), (lambda: _size(stats) / 75 / wanted) if wanted else (lambda: None),
                       job_progress.inner if progress else None, stall)
    if state == 'done' and process.returncode:
        raise ValueError('FFmpeg could not read the sound.')
    return parse_levels(stats), state == 'stopped'


def analyse_job(job):
    """The worker's `--chapter-analyse`: make the stop handler ready, then analyse. `job['tools']` is the worker's own."""
    install_stop_handler()
    return analyse(job, job['tools'])
