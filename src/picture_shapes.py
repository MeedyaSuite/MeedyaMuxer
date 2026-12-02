# Recordings that change picture shape: find the shapes, keep them in MP4 and MOV, declare one in MKV (P32, D-049, D-087).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""A broadcast recording may switch between 4:3 and 16:9 inside one stream. The container of a copy can say only
what its sample descriptions say. Measured with Apple's reader (D-087): one sample description per shape is followed,
and a change inside the video data alone is not (MPEG-2) or stops decoding (H.264, HEVC). MKV can declare one shape."""
from bisect import bisect_right
from fractions import Fraction
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile

import library_metadata as library
from damaged_input import plain_damage
import mp4_edits

# The video codecs whose sample description can be lifted from a copy of one picture.
CODECS = {'mpeg2video': ('mpegvideo', None), 'h264': ('h264', None), 'hevc': ('hevc', 'hvc1')}
# A video sample description's own fields take 78 bytes. Its child boxes follow them.
PAYLOAD_HEAD = 78
CONFIG_BOXES = (b'avcC', b'hvcC', b'esds')


def ratio(text):
    """A picture or pixel shape as a fraction, or None when the file does not say."""
    try:
        top, bottom = str(text).split(':')
        value = Fraction(int(top), int(bottom))
    except (ValueError, ZeroDivisionError):
        return None
    return value if value > 0 else None


def stream_conversion(codec):
    """The step that turns H.264 or HEVC from an MP4, MOV or MKV into a plain stream. Without it FFmpeg's raw writer
    guesses from the first packet alone, and a first unit of 256 to 511 bytes (its length then looks like a start
    code) leaves the stream unconverted and unreadable (R19-A S2)."""
    return ('-bsf:v', f'{codec}_mp4toannexb') if codec in ('h264', 'hevc') else ()


def raw_key_shapes(ffmpeg, codec, ffprobe, path, stream):
    """The (width, height, pixel shape) of each key picture as the video itself states it, in order. FFprobe shows only
    the container's value for every picture of an MKV, MP4 or MOV, so the video is read out as a raw stream first."""
    writer, reader = STREAM_FORMS[codec]
    sender = subprocess.Popen((ffmpeg, '-v', 'error', '-nostdin', '-i', str(path), '-map', f'0:{stream}', '-c', 'copy',
                               *stream_conversion(codec), '-f', writer, '-'), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        result = subprocess.run((ffprobe, '-v', 'error', '-f', reader, '-skip_frame', 'nokey', '-show_entries',
                                 'frame=width,height,sample_aspect_ratio', '-of', 'json', '-i', '-'),
                                stdin=sender.stdout, capture_output=True, text=True)
    finally:
        sender.stdout.close()
        sender.wait()
    if result.returncode:
        raise RuntimeError('The picture shapes inside the video could not be read: ' + result.stderr.strip()[-200:])
    return [(frame['width'], frame['height'], ratio(frame.get('sample_aspect_ratio')))
            for frame in json.loads(result.stdout or '{}').get('frames', [])]


def runs_of(ffprobe, path, stream, duration, raw=None):
    """The stretches of one video track that keep one shape: [{'start', 'end', 'width', 'height', 'sar', 'time'}].
    Only key pictures are read, where a new shape can begin. Times are seconds as text from FFprobe. raw is
    (ffmpeg, codec name) for an MKV, MP4 or MOV, whose shapes are read from the video itself and times from the file."""
    result = subprocess.run((ffprobe, '-v', 'error', '-skip_frame', 'nokey', '-select_streams', str(stream),
                             '-show_entries', 'frame=pts_time,pkt_dts_time,width,height,sample_aspect_ratio',
                             '-of', 'json', str(path)), capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError('The picture shapes could not be read: ' + result.stderr.strip()[-200:])
    frames = json.loads(result.stdout).get('frames', [])
    inside = raw_key_shapes(raw[0], raw[1], ffprobe, path, stream) if raw else None
    if inside is not None and len(inside) != len(frames):
        raise RuntimeError('The key pictures of the video and of the file do not match, so where the picture shape '
                           'changes cannot be placed.')
    found = []
    for number, frame in enumerate(frames):
        when = frame.get('pts_time', frame.get('pkt_dts_time'))
        if when in (None, 'N/A'):
            continue
        shape = inside[number] if inside is not None else (frame['width'], frame['height'], ratio(frame.get('sample_aspect_ratio')))
        if not found or found[-1]['shape'] != shape:
            found.append({'shape': shape, 'time': when, 'start': Fraction(when)})
    for number, run in enumerate(found):
        run['end'] = found[number + 1]['start'] if number + 1 < len(found) else max(Fraction(duration), run['start'])
        run['width'], run['height'], run['sar'] = run['shape']
        # Said to the user from the first picture, not from the file's own clock, which may start at 1.4 s or more.
        run['origin'] = found[0]['start']
    return found


def distinct(runs):
    """The different shapes in order of first appearance, each with the seconds it is shown."""
    shapes = []
    for run in runs:
        for shape in shapes:
            if shape['shape'] == run['shape']:
                break
        else:
            shape = {'shape': run['shape'], 'seconds': Fraction(0), 'runs': []}
            shapes.append(shape)
        shape['seconds'] += run['end'] - run['start']
        shape['runs'].append(run)
    return shapes


def name_shape(shape):
    width, height, sar = shape
    if sar is None:
        return f'{width}x{height}'
    display = Fraction(width, height) * sar
    known = {Fraction(4, 3): '4:3', Fraction(16, 9): '16:9', Fraction(1): '1:1', Fraction(21, 9): '21:9'}
    near = next((name for value, name in known.items() if abs(display - value) < Fraction(1, 50)), None)
    return f'{near or f"{float(display):.2f}:1"} ({width}x{height})'


def pick(shapes, choice):
    """The shape an MKV declares: 'longest' (the one shown longest, the first on a tie), 'first' or 'choose:N'."""
    if choice in (None, '', 'longest'):
        return max(range(len(shapes)), key=lambda number: (shapes[number]['seconds'], -number))
    if choice == 'first':
        return 0
    if choice.startswith('choose:') and choice[7:].isdigit() and 1 <= int(choice[7:]) <= len(shapes):
        return int(choice[7:]) - 1
    raise RuntimeError(f'The picture shape choice "{choice}" does not match the {len(shapes)} shapes in this '
                       'recording. Choose the longest, the first, or a shape by its number.')


def times(runs, shape):
    """Where a shape is shown, in words."""
    return ', '.join(f'{float(run["start"] - run.get("origin", 0)):.1f} s to '
                     f'{float(run["end"] - run.get("origin", 0)):.1f} s' for run in runs if run['shape'] == shape)


def notice(shapes, kept):
    """The D-032 notice for an MKV that can declare only one shape."""
    others = [shape for number, shape in enumerate(shapes) if number != kept]
    return (f'This recording changes picture shape. MKV can declare only one, so the file says '
            f'{name_shape(shapes[kept]["shape"])}, which is shown at {times(shapes[kept]["runs"], shapes[kept]["shape"])}. '
            + ' '.join(f'The part shown as {name_shape(shape["shape"])} ({times(shape["runs"], shape["shape"])}) '
                       'is kept. The video itself still carries the change, so players that follow the picture\'s own '
                       'signals show each part in its own shape; most players show the declared shape.' for shape in others)
            + ' MP4 and MOV keep every shape.')


def switch_samples(ffprobe, path, stream, runs):
    """The number of the sample (counted from 0, in file order) at which each run begins."""
    result = subprocess.run((ffprobe, '-v', 'error', '-select_streams', str(stream), '-show_entries',
                             'packet=pts_time,flags', '-of', 'csv=p=0', str(path)), capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError('The video packets could not be listed.')
    starts = []
    packets = [line.split(',') for line in result.stdout.splitlines() if line]
    for run in runs:
        matches = [number for number, (when, *flags) in enumerate(packets) if when == run['time']
                   and 'K' in ''.join(flags)]
        if len(matches) != 1:
            raise RuntimeError('A change of picture shape could not be placed on one video packet.')
        starts.append(matches[0])
    return starts, len(packets)


# ---- the movie index of an MP4 or MOV file ----

def _track_of(movie, number):
    """The number-th track box of the movie index, counted from 0, as (position in movie, boxes)."""
    seen = -1
    for position, (kind, payload) in enumerate(movie):
        if kind == b'trak':
            seen += 1
            if seen == number:
                return position, list(library.atoms(payload))
    raise RuntimeError('The track is not in the movie index.')


def _tables(track):
    mdia = dict(library.atoms(dict(track)[b'mdia']))
    stbl = list(library.atoms(dict(library.atoms(mdia[b'minf']))[b'stbl']))
    return mdia, stbl


@plain_damage('sample table of the file')
def sample_table(stbl):
    """What the sample tables say: (offsets, sizes, descriptions per sample, entry boxes)."""
    tables = dict(stbl)
    entries_count = struct.unpack_from('>I', tables[b'stsd'], 4)[0]
    entries = list(library.atoms(tables[b'stsd'][8:]))
    if len(entries) != entries_count:
        raise RuntimeError('The sample descriptions could not be read.')
    sizes_box = tables[b'stsz']
    fixed, count = struct.unpack_from('>II', sizes_box, 4)
    sizes = [fixed] * count if fixed else list(struct.unpack_from(f'>{count}I', sizes_box, 12))
    if b'co64' in tables:
        chunks = struct.unpack_from(f'>{struct.unpack_from(">I", tables[b"co64"], 4)[0]}Q', tables[b'co64'], 8)
    else:
        chunks = struct.unpack_from(f'>{struct.unpack_from(">I", tables[b"stco"], 4)[0]}I', tables[b'stco'], 8)
    runs = [struct.unpack_from('>III', tables[b'stsc'], 8 + 12 * number)
            for number in range(struct.unpack_from('>I', tables[b'stsc'], 4)[0])]
    offsets, described, sample = [], [], 0
    for number, chunk in enumerate(chunks, 1):
        first, per_chunk, entry = next(item for item in reversed(runs) if item[0] <= number)
        place = chunk
        for _ in range(per_chunk):
            if sample >= count:
                break
            offsets.append(place)
            described.append(entry)
            place += sizes[sample]
            sample += 1
    if sample != count:
        raise RuntimeError('The sample tables do not agree on how many samples there are.')
    return offsets, sizes, described, entries


# The names FFmpeg gives a video stream written on its own: to write it, and to read it.
STREAM_FORMS = {'mpeg2video': ('mpeg2video', 'mpegvideo'), 'h264': ('h264', 'h264'), 'hevc': ('hevc', 'hevc')}


OPEN_GOP_HINT = ('This is usual for H.264 whose key pictures lean on the pictures before them (open GOP), which cannot '
                 'be given a description of their own; make the clips again with closed groups of pictures. ')


# The hint is only true of H.264 (R20): it says nothing useful for HEVC or MPEG-2, and a join cannot be helped by MKV.
def open_gop_hint(codec):
    return OPEN_GOP_HINT if codec == 'h264' else ''


def lift_entry(ffmpeg, ffprobe, source, stream, codec, extension, run, work):
    """The sample description FFmpeg writes for the first key picture of a run, read from the source itself, which is
    where the setup data of each shape is (an MP4 keeps it outside the pictures)."""
    writer, reader = STREAM_FORMS[codec]
    window = Path(work, 'window.' + reader)
    start = max(Fraction(0), run['start'] - 3)
    cut = subprocess.run((ffmpeg, '-v', 'error', '-y', '-nostdin', '-seek_timestamp', '1', '-ss', f'{float(start):.3f}',
                          '-t', '8', '-i', str(source), '-map', f'0:{stream}', '-c', 'copy',
                          *stream_conversion(codec), '-f', writer, str(window)), capture_output=True, text=True)
    if cut.returncode or not window.is_file():
        raise RuntimeError('The pictures at a change of shape could not be read: ' + cut.stderr.strip()[-200:])
    listing = subprocess.run((ffprobe, '-v', 'error', '-skip_frame', 'nokey', '-show_entries',
                              'frame=pkt_pos,width,height,sample_aspect_ratio', '-of', 'json', str(window)),
                             capture_output=True, text=True)
    where = next((int(frame['pkt_pos']) for frame in json.loads(listing.stdout or '{}').get('frames', [])
                  if frame.get('pkt_pos', 'N/A') != 'N/A'
                  and (frame['width'], frame['height'], ratio(frame.get('sample_aspect_ratio'))) == run['shape']), None)
    if where is None:
        raise RuntimeError('The first picture of a new shape could not be found in the source. ' + open_gop_hint(codec))
    stream_file = Path(work, 'picture.' + reader)
    stream_file.write_bytes(window.read_bytes()[where:])
    target = Path(work, 'lifted' + extension)
    command = [ffmpeg, '-v', 'error', '-y', '-nostdin', '-f', reader, '-r', '25', '-i', str(stream_file), '-c', 'copy',
               '-frames:v', '1', '-strict', 'experimental']
    if codec == 'hevc':
        command += ['-tag:v', 'hvc1']
    made = subprocess.run(command + ['-f', 'mov' if extension == '.mov' else 'mp4', str(target)],
                          capture_output=True, text=True)
    window.unlink()
    stream_file.unlink()
    if made.returncode or not target.is_file():
        raise RuntimeError('The setup data of a new picture shape could not be read. ' + open_gop_hint(codec)
                           + 'FFmpeg said: ' + made.stderr.strip()[-200:])
    with open(target, 'rb') as file:
        _, _, movie = library.mp4_movie_index(file)
    _, track = _track_of(movie, 0)
    entry = sample_table(_tables(track)[1])[3][0]
    target.unlink()
    return entry


def compose_entry(first, lifted):
    """The first picture shape's entry with the new shape's size, setup data and pixel shape."""
    head = bytearray(first[1][:PAYLOAD_HEAD])
    head[24:28] = lifted[1][24:28]
    children = [(name, value) for name, value in library.atoms(first[1][PAYLOAD_HEAD:])
                if name not in CONFIG_BOXES and name != b'pasp']
    taken = dict(library.atoms(lifted[1][PAYLOAD_HEAD:]))
    config = [(name, taken[name]) for name in CONFIG_BOXES if name in taken]
    # MPEG-2 in a MOV carries its setup data in the pictures, so it may have no box for it.
    if not config and any(name in CONFIG_BOXES for name, _ in library.atoms(first[1][PAYLOAD_HEAD:])):
        raise RuntimeError('The new picture shape has no setup data box.')
    # The setup data comes first, as FFmpeg writes it.
    boxes = config + ([(b'pasp', taken[b'pasp'])] if b'pasp' in taken else []) + children
    return first[0], bytes(head) + library.encode_boxes(boxes)


def _rebuilt(stbl, entries, switches, offsets, sizes):
    """The sample tables with every entry and the chunks cut where the description changes."""
    tables = dict(stbl)
    old_runs = [struct.unpack_from('>III', tables[b'stsc'], 8 + 12 * number)
                for number in range(struct.unpack_from('>I', tables[b'stsc'], 4)[0])]
    chunk_count = struct.unpack_from('>I', tables[b'co64' if b'co64' in tables else b'stco'], 4)[0]
    chunk_sizes, sample = [], 0
    for number in range(1, chunk_count + 1):
        per_chunk = next(item for item in reversed(old_runs) if item[0] <= number)[1]
        chunk_sizes.append(per_chunk)
    new_offsets, new_runs, last = [], [], None
    starts = [start for start, _ in switches]
    for per_chunk in chunk_sizes:
        group_start = sample
        while sample < group_start + per_chunk:
            entry = switches[bisect_right(starts, sample) - 1][1]
            stop = group_start + per_chunk
            if bisect_right(starts, sample) < len(starts):
                stop = min(stop, starts[bisect_right(starts, sample)])
            new_offsets.append(offsets[sample])
            if last != (stop - sample, entry):
                new_runs.append((len(new_offsets), stop - sample, entry))
                last = (stop - sample, entry)
            sample = stop
    wide = any(offset > 0xFFFFFFFF for offset in new_offsets)
    stsd = struct.pack('>II', 0, len(entries)) + b''.join(library.box(*entry) for entry in entries)
    stsc = struct.pack('>II', 0, len(new_runs)) + b''.join(struct.pack('>III', *run) for run in new_runs)
    chunk = struct.pack('>II', 0, len(new_offsets)) + struct.pack(f'>{len(new_offsets)}{"Q" if wide else "I"}',
                                                                  *new_offsets)
    rebuilt = []
    for name, value in stbl:
        if name == b'stsd':
            value = stsd
        elif name == b'stsc':
            value = stsc
        elif name in (b'stco', b'co64'):
            name, value = (b'co64' if wide else b'stco'), chunk
        rebuilt.append((name, value))
    return rebuilt


def write_entries(ffmpeg, ffprobe, source, source_stream, path, extension, stream, runs, starts, work):
    """Give the video track of an MP4 or MOV one sample description for each shape (see _write_entries). The work files
    live in a folder of their own with a name made for this call, so that no output a user names can collide with
    them (R19-A M4)."""
    scratch = tempfile.mkdtemp(prefix='.meedya-shape-work-', dir=work)
    try:
        return _write_entries(ffmpeg, ffprobe, source, source_stream, path, extension, stream, runs, starts, scratch)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def _write_entries(ffmpeg, ffprobe, source, source_stream, path, extension, stream, runs, starts, work):
    """Give the video track of an MP4 or MOV one sample description for each shape, switching at the run starts.
    The samples are not touched. Raises, with the file left as it was, when anything does not match."""
    with open(path, 'rb') as file:
        _, _, movie = library.mp4_movie_index(file)
        _, start, length, _ = next(item for item in library.find_boxes(file, 0, file.seek(0, 2)) if item[0] == b'moov')
        size = file.seek(0, 2)
    position, track = _track_of(movie, stream)
    mdia, stbl = _tables(track)
    offsets, sizes, described, entries = sample_table(stbl)
    if len(entries) != 1 or set(described) != {1}:
        raise RuntimeError('The video already has several sample descriptions.')
    codec_name = _entry_kind(entries[0])
    if codec_name not in CODECS:
        raise RuntimeError('Picture shape changes are not written for this kind of video yet.')
    made = {runs[0]['shape']: 1}
    new_entries = [entries[0]]
    for number, run in enumerate(runs):
        if run['shape'] in made:
            continue
        # A join lifts each shape from the staged clip that has it (run['source'], run['stream']).
        lifted = lift_entry(ffmpeg, ffprobe, run.get('source', source), run.get('stream', source_stream), codec_name,
                            extension, run, work)
        new_entries.append(compose_entry(entries[0], lifted))
        made[run['shape']] = len(new_entries)
    switches = [(starts[number], made[run['shape']]) for number, run in enumerate(runs)]
    if switches[0][0] != 0:
        switches.insert(0, (0, 1))
    rebuilt = _rebuilt(stbl, new_entries, switches, offsets, sizes)
    new_track = []
    for name, value in track:
        if name == b'mdia':
            minf = []
            for inner, content in library.atoms(value):
                if inner == b'minf':
                    content = library.encode_boxes([(key, library.encode_boxes(rebuilt) if key == b'stbl' else part)
                                                    for key, part in library.atoms(content)])
                minf.append((inner, content))
            value = library.encode_boxes(minf)
        new_track.append((name, value))
    movie = list(movie)
    movie[position] = (b'trak', library.encode_boxes(new_track))
    # Chunk offsets that point behind the movie index move with it, as in a join's edits.
    index = mp4_edits.new_index(movie, start + length, length)
    target = Path(work, '.meedya-shape-work' + extension)
    with open(path, 'rb') as source, open(target, 'xb') as output:
        remaining = start
        while remaining:
            block = source.read(min(remaining, 8 << 20))
            output.write(block)
            remaining -= len(block)
        output.write(index)
        source.seek(start + length)
        while block := source.read(8 << 20):
            output.write(block)
    check(target, stream, offsets, sizes, switches, len(new_entries), start + length, len(index) - length)
    os.replace(target, path)
    return len(new_entries)


def _entry_kind(entry):
    return {b'mp4v': 'mpeg2video', b'avc1': 'h264', b'avc3': 'h264', b'hvc1': 'hevc', b'hev1': 'hevc',
            b'm2v1': 'mpeg2video'}.get(entry[0])


def check(path, stream, offsets, sizes, switches, entry_count, moved_from, delta):
    """Read the written file back: the same samples in the same places, each described by the planned entry."""
    with open(path, 'rb') as file:
        _, _, movie = library.mp4_movie_index(file)
    _, track = _track_of(movie, stream)
    written, lengths, described, entries = sample_table(_tables(track)[1])
    expected = [offset + delta if offset >= moved_from else offset for offset in offsets]
    starts = [start for start, _ in switches]
    wanted = [switches[bisect_right(starts, number) - 1][1] for number in range(len(sizes))]
    if written != expected or lengths != sizes or described != wanted or len(entries) != entry_count:
        raise RuntimeError('The new sample descriptions do not describe the samples as planned, so the file was '
                           'not changed.')


def entry_sets(path, stream):
    """The hashes of every parameter set that the sample descriptions of a video track hold (H.264 and HEVC), so that a
    check which reads only what FFmpeg shows can count the ones kept for the other shapes."""
    import hashlib
    with open(path, 'rb') as file:
        _, _, movie = library.mp4_movie_index(file)
    _, track = _track_of(movie, stream)
    found = set()
    for kind, payload in sample_table(_tables(track)[1])[3]:
        children = dict(library.atoms(payload[PAYLOAD_HEAD:]))
        units, at = [], 0
        if b'avcC' in children:
            box = children[b'avcC']
            at = 5
            for _ in range(2):
                count = box[at] & (0x1f if _ == 0 else 0xff)
                at += 1
                for _unit in range(count):
                    size = struct.unpack_from('>H', box, at)[0]
                    units.append(box[at + 2:at + 2 + size])
                    at += 2 + size
        elif b'hvcC' in children:
            box = children[b'hvcC']
            at = 23
            for _ in range(box[22]):
                count = struct.unpack_from('>H', box, at + 1)[0]
                at += 3
                for _unit in range(count):
                    size = struct.unpack_from('>H', box, at)[0]
                    units.append(box[at + 2:at + 2 + size])
                    at += 2 + size
        found |= {hashlib.sha256(unit).hexdigest() for unit in units}
    return found
