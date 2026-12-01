# Hide the lead-in pictures of joined sections in an MP4 or MOV with edit lists.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Step 2 of docs/plans/exact-starts.md (#65, D-040): only the movie index is rewritten.

A joined file holds every section from its keyframe. Each section then gets one edit on the video track
and on every sound track, starting at the chosen picture, so players decode the pictures before it and
never show them. No packet is changed. Subtitle and chapter tracks are not handled here (they are
re-timed in a later step). Times are whole ticks of the file's own clocks.
"""
from collections import Counter
from fractions import Fraction
import json
import shutil
import struct
import subprocess

import library_metadata as library

CONTAINERS = {b'trak', b'mdia', b'minf', b'stbl'}
LARGEST_32 = 0xFFFFFFFF


def _children(payload):
    return dict(library.atoms(payload))


def _timed(header):
    """(timescale, duration, position of the duration) in an mvhd or mdhd."""
    if header[0] == 1:
        return struct.unpack_from('>I', header, 20)[0], struct.unpack_from('>Q', header, 24)[0], 24
    return struct.unpack_from('>II', header, 12) + (16,)


def _track_duration_place(header):
    return (28, '>Q') if header[0] == 1 else (20, '>I')


def _edits(track):
    """[(duration in movie ticks, media time)] of a track, empty when it has no edit list."""
    edts = track.get(b'edts')
    if not edts:
        return []
    elst = _children(edts)[b'elst']
    form, size = ('>Qq', 20) if elst[0] == 1 else ('>Ii', 12)
    return [struct.unpack_from(form, elst, 8 + size * number)
            for number in range(struct.unpack_from('>I', elst, 4)[0])]


def _edit_box(entries):
    body = b''.join(struct.pack('>QqI', duration, media, 0x10000) for duration, media in entries)
    return library.box(b'edts', library.box(b'elst', bytes([1, 0, 0, 0]) + struct.pack('>I', len(entries)) + body))


def _offset(track, movie_scale, media_scale):
    """How far the track's media clock is ahead of the presentation clock, in seconds."""
    entries = _edits(track)
    real = [entry for entry in entries if entry[1] != -1]
    if len(real) > 1 or len(entries) - len(real) > 1 or (entries and not real):
        raise ValueError('A track already has an edit list that cannot be combined with a lead-in.')
    if not real:
        return Fraction(0)
    waiting = sum(Fraction(duration, movie_scale) for duration, media in entries if media == -1)
    return Fraction(real[0][1], media_scale) - waiting


def _runs(table):
    """The (count, value) pairs of an stts or ctts box."""
    value = '>i' if table[0] == 1 else '>I'
    for number in range(struct.unpack_from('>I', table, 4)[0]):
        count = struct.unpack_from('>I', table, 8 + 8 * number)[0]
        yield count, struct.unpack_from(value, table, 12 + 8 * number)[0]


def sample_times(track):
    """[(display time, duration)] of every sample, in stored order and the media's own ticks."""
    table = _children(_children(_children(track[b'mdia'])[b'minf'])[b'stbl'])
    decode, times = 0, []
    for count, duration in _runs(table[b'stts']):
        for _ in range(count):
            times.append((decode, duration))
            decode += duration
    if b'ctts' in table:
        offsets = [value for count, value in _runs(table[b'ctts']) for _ in range(count)]
        if len(offsets) != len(times):
            raise ValueError('The video track timing tables disagree.')
        times = [(time + offset, duration) for (time, duration), offset in zip(times, offsets)]
    return times


def _tracks(movie):
    """[(position in the movie box, handler, boxes)] for every track."""
    result = []
    for position, (kind, payload) in enumerate(movie):
        if kind == b'trak':
            boxes = _children(payload)
            result.append((position, _children(boxes[b'mdia'])[b'hdlr'][8:12], boxes))
    return result


def plan_lead_in_edits(movie, sections):
    """Plan the edits. movie is the list of boxes in moov; sections is [(video packets, hidden pictures)].

    Returns {scale, total, edits: {track position: [(duration, media time)]}, visible: {track position:
    [sample numbers shown]}, rounding}.
    """
    tracks = _tracks(movie)
    pictures = [entry for entry in tracks if entry[1] == b'vide']
    if len(pictures) != 1:
        raise ValueError('Lead-ins need exactly one video track.')
    position, _, video = pictures[0]
    movie_scale = _timed(dict(movie)[b'mvhd'])[0]
    scale = _timed(_children(video[b'mdia'])[b'mdhd'])[0]
    video_offset = _offset(video, movie_scale, scale)
    times = sample_times(video)
    if sum(count for count, _ in sections) != len(times):
        raise ValueError('The file does not hold the expected number of video pictures.')
    video_edits, shown, starts, first = [], [], [], 0
    for count, hidden in sections:
        part = times[first:first + count]
        if not 0 <= hidden < len(part):
            raise ValueError('A section has fewer pictures than its lead-in.')
        begin = sorted(time for time, _ in part)[hidden]
        end = max(time + duration for time, duration in part)
        if begin < 0:
            raise ValueError('A section would start before the video does.')
        video_edits.append((end - begin, begin))
        shown.extend(first + number for number, (time, _) in enumerate(part) if begin <= time < end)
        starts.append((Fraction(begin, scale) - video_offset, Fraction(end - begin, scale)))
        first += count
    plan = {'scale': scale, 'total': sum(duration for duration, _ in video_edits),
            'edits': {position: video_edits}, 'visible': {position: shown}, 'rounding': Fraction(0)}
    for other, handler, boxes in tracks:
        if handler != b'soun':
            continue
        rate = _timed(_children(boxes[b'mdia'])[b'mdhd'])[0]
        offset = _offset(boxes, movie_scale, rate)
        entries, samples = [], sample_times(boxes)
        visible = []
        for (start, length), (duration, _) in zip(starts, video_edits):
            exact = (start + offset) * rate
            media = round(exact)
            if media < 0:
                raise ValueError('A section would start before the sound does.')
            plan['rounding'] = max(plan['rounding'], abs(exact - media) / rate)
            entries.append((duration, media))
            until = media + length * rate
            visible.extend(number for number, (time, held) in enumerate(samples)
                           if time + Fraction(held, 2) >= media and time + Fraction(held, 2) < until)
        plan['edits'][other] = entries
        plan['visible'][other] = visible
    return plan


def apply_edits(movie, plan):
    """The movie boxes with the planned edits, counted in the video track's clock."""
    header = dict(movie)[b'mvhd']
    old_scale, _, place = _timed(header)
    scale, total = plan['scale'], plan['total']
    convert = lambda ticks: round(Fraction(ticks * scale, old_scale))
    scale_place = 20 if header[0] == 1 else 12
    form = '>Q' if header[0] == 1 else '>I'
    result = []
    for position, (kind, payload) in enumerate(movie):
        if kind == b'mvhd':
            if form == '>I' and total > LARGEST_32:
                raise ValueError('The movie is too long for its header.')
            payload = (payload[:scale_place] + struct.pack('>I', scale) + struct.pack(form, total)
                       + payload[place + struct.calcsize(form):])
        elif kind == b'trak':
            boxes = list(library.atoms(payload))
            track = dict(boxes)
            planned = plan['edits'].get(position)
            at, width = _track_duration_place(track[b'tkhd'])
            held = struct.unpack_from(width, track[b'tkhd'], at)[0]
            length = total if planned else convert(held)
            if width == '>I' and length > LARGEST_32:
                raise ValueError('A track is too long for its header.')
            # A track without new edits keeps its own, counted in the new clock.
            if not planned and _edits(track):
                planned = [(convert(duration), media) for duration, media in _edits(track)]
            rebuilt = []
            for name, value in boxes:
                if name == b'edts' and planned:
                    continue
                if name == b'tkhd':
                    value = value[:at] + struct.pack(width, length) + value[at + struct.calcsize(width):]
                rebuilt.append(library.box(name, value))
                if name == b'tkhd' and planned:
                    rebuilt.append(_edit_box(planned))
            payload = b''.join(rebuilt)
        result.append((kind, payload))
    return result


def widen_chunk_offsets(body, after, delta):
    """Turn chunk offset tables whose moved entries pass 4 GB into 64-bit ones."""
    result = b''
    for key, value in library.atoms(body):
        if key in CONTAINERS:
            value = widen_chunk_offsets(value, after, delta)
        elif key == b'stco':
            count = struct.unpack_from('>I', value, 4)[0]
            entries = struct.unpack_from(f'>{count}I', value, 8)
            if any(entry >= after and entry + delta > LARGEST_32 for entry in entries):
                key, value = b'co64', value[:8] + struct.pack(f'>{count}Q', *entries)
        result += library.box(key, value)
    return result


def move_chunk_offsets(body, after, delta):
    """Add delta to every chunk offset that points at or past after."""
    result = b''
    for key, value in library.atoms(body):
        if key in CONTAINERS:
            value = move_chunk_offsets(value, after, delta)
        elif key in {b'stco', b'co64'}:
            form = 'I' if key == b'stco' else 'Q'
            count = struct.unpack_from('>I', value, 4)[0]
            entries = struct.unpack_from(f'>{count}{form}', value, 8)
            value = value[:8] + struct.pack(f'>{count}{form}', *(e + delta if e >= after else e for e in entries))
        result += library.box(key, value)
    return result


def new_index(movie, end_of_old, old_length):
    """The moov box to write, with chunk offsets following whatever moves behind it."""
    body = library.encode_boxes(movie)
    delta = 0
    # Widening a table changes the size, which changes how far things move, so settle that first.
    for _ in range(3):
        body = widen_chunk_offsets(body, end_of_old, delta)
        wanted = len(body) + 8 - old_length
        if wanted == delta:
            break
        delta = wanted
    return library.box(b'moov', move_chunk_offsets(body, end_of_old, delta))


def write_with_lead_ins(source, destination, sections):
    """Write destination as source with the lead-ins hidden, keeping the order of the top-level boxes."""
    with open(source, 'rb') as file:
        size = file.seek(0, 2)
        _, _, movie = library.mp4_movie_index(file)
        _, start, length, _ = next(entry for entry in library.find_boxes(file, 0, size) if entry[0] == b'moov')
        plan = plan_lead_in_edits(movie, sections)
        index = new_index(apply_edits(movie, plan), start + length, length)
        with open(destination, 'xb') as output:
            file.seek(0)
            remaining = start
            while remaining:
                block = file.read(min(remaining, 8 << 20))
                if not block:
                    raise ValueError('The file ended early.')
                output.write(block)
                remaining -= len(block)
            output.write(index)
            file.seek(start + length)
            shutil.copyfileobj(file, output, 8 << 20)
    return plan


def _packets(ffprobe, path, ignore_edits):
    command = [ffprobe, '-v', 'error', *(('-ignore_editlist', '1') if ignore_edits else ()), '-show_packets',
               '-show_data_hash', 'sha256', '-show_entries', 'packet=stream_index,size,data_hash,dts,pts,flags',
               '-of', 'json', str(path)]
    return json.loads(subprocess.run(command, capture_output=True, text=True, check=True).stdout)['packets']


def _unchanged_parts(movie):
    """Every part of the movie box that hiding lead-ins must not touch."""
    parts = []

    def walk(path, payload):
        for key, value in library.atoms(payload):
            if key in CONTAINERS:
                walk(path + (key,), value)
            elif key not in {b'edts', b'stco', b'co64'}:
                if key == b'tkhd':
                    at, width = _track_duration_place(value)
                    value = value[:at] + value[at + struct.calcsize(width):]
                parts.append((path + (key,), value))

    for key, value in movie:
        if key == b'mvhd':
            _, _, place = _timed(value)
            width = 8 if value[0] == 1 else 4
            value = value[:place - 4] + value[place + width:]
            parts.append(((key,), value))
        elif key == b'trak':
            walk((key,), value)
        else:
            parts.append(((key,), value))
    return parts


def verify_hidden_lead_ins(before, after, plan, ffprobe):
    """Raise unless after is before with exactly the planned pictures hidden (checks 1 to 4)."""
    original = _packets(ffprobe, before, True)
    stored = _packets(ffprobe, after, True)
    plain = lambda packets: [{k: v for k, v in p.items() if k != 'flags'} for p in packets]
    if plain(original) != plain(stored):
        raise ValueError('Hiding the lead-ins changed a packet.')
    with open(before, 'rb') as file:
        _, _, old = library.mp4_movie_index(file)
    with open(after, 'rb') as file:
        _, _, new = library.mp4_movie_index(file)
    held = {position: _edits(boxes) for position, _, boxes in _tracks(new)}
    for position, entries in plan['edits'].items():
        if held.get(position) != entries:
            raise ValueError('The edit lists read back differently from the plan.')
    if _unchanged_parts(old) != _unchanged_parts(new):
        raise ValueError('Hiding the lead-ins changed more of the movie index than intended.')
    # FFmpeg also lists packets it reads ahead and throws away, so only the ones it keeps are compared.
    presented = _packets(ffprobe, after, False)
    # FFmpeg numbers tracks in the order the movie holds them.
    for number, (position, handler, _) in enumerate(_tracks(old)):
        if position not in plan['edits']:
            continue
        shown = Counter(p['data_hash'] for p in presented
                        if p['stream_index'] == number and 'D' not in p.get('flags', ''))
        mine = [p['data_hash'] for p in original if p['stream_index'] == number]
        wanted = Counter(mine[sample] for sample in plan['visible'][position])
        if handler == b'vide':
            if shown != wanted:
                raise ValueError('Players would not show exactly the planned pictures.')
        else:
            # Sound edits are rounded to whole packets, at most one at each end of each section.
            allowed = 2 * len(plan['edits'][position])
            if sum((shown - wanted).values()) + sum((wanted - shown).values()) > allowed:
                raise ValueError('Players would not play the planned sound.')
