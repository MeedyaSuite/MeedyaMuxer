# Line up the sections of a joined MP4 or MOV with edit lists.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""docs/plans/exact-starts.md 4.10.5 (#45, #65): only the movie index is rewritten.

An MP4 or MOV holds each sound track as one run, so every section's start-up sound and end padding would
play and push the later sound out of step. Each section therefore gets one edit on the video track and on
every sound track, after the sound's true sample durations are put back. A section may also hide lead-in
pictures (D-040). No packet is changed. Subtitle and chapter tracks are not re-timed yet, so a file that
has them is refused. Times are whole ticks of the file's own clocks.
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


def _table(track):
    return _children(_children(_children(track[b'mdia'])[b'minf'])[b'stbl'])


def _merged(runs):
    """(count, duration) pairs with neighbours of the same duration put together."""
    result = []
    for count, duration in runs:
        if not count:
            continue
        if result and result[-1][1] == duration:
            result[-1] = result[-1][0] + count, duration
        else:
            result.append((count, duration))
    return result


def _frames(runs):
    """A function giving the sound frames in each further group of stored samples."""
    waiting = [list(run) for run in runs]
    waiting.reverse()

    def take(count):
        frames = 0
        while count and waiting:
            used = min(count, waiting[-1][0])
            frames += used * waiting[-1][1]
            waiting[-1][0] -= used
            count -= used
            if not waiting[-1][0]:
                waiting.pop()
        if count:
            raise ValueError('The sound track holds fewer samples than expected')
        return frames

    return take


def _sound_runs(sound, samples_left):
    """The true sample table of one section's sound, as [(count, samples each)].

    sound['runs'] gives each packet's length. Plain PCM may be stored as one sample for each sound frame,
    which samples_left, the number of samples the track still holds, then shows.
    """
    runs = list(sound['runs'])
    frames = sum(count * length for count, length in runs)
    if sound.get('unpacked') and samples_left >= frames:
        return [(frames, 1)]
    return runs


def plan_join_edits(movie, sections):
    """Plan the edits of a joined file. movie is the list of boxes in moov.

    sections holds, in order, {pictures, lead_in, length, sound}: the number of video pictures, how many at
    the start stay hidden, the seconds the section lasts from its first shown picture, and for each sound
    track in movie order {rate, runs, skip, padding, lead, unpacked}. runs are [(packets, samples each)],
    skip and padding are start-up and end samples, and lead is the seconds from the first shown picture to
    the section's first sound packet.

    Returns {scale, total, edits, visible (video samples shown), timing, samples, rounding}.
    """
    tracks = _tracks(movie)
    pictures = [entry for entry in tracks if entry[1] == b'vide']
    sounds = [entry for entry in tracks if entry[1] == b'soun']
    if len(pictures) != 1:
        raise ValueError('The file does not hold exactly one video track')
    if len(sounds) + 1 != len(tracks):
        raise ValueError('The file has text tracks or chapters, which cannot be re-timed yet')
    if any(kind == b'udta' and b'chpl' in _children(payload) for kind, payload in movie):
        raise ValueError('The file has chapters, which cannot be re-timed yet')
    if any(len(section['sound']) != len(sounds) for section in sections):
        raise ValueError('The file does not hold the expected sound tracks')
    position, _, video = pictures[0]
    movie_scale = _timed(dict(movie)[b'mvhd'])[0]
    scale = _timed(_children(video[b'mdia'])[b'mdhd'])[0]
    # An edit list this writer cannot account for is refused before anything is planned.
    _offset(video, movie_scale, scale)
    times = sample_times(video)
    if sum(section['pictures'] for section in sections) != len(times):
        raise ValueError('The file does not hold the expected number of video pictures')
    video_edits, shown, first = [], [], 0
    for section in sections:
        count, hidden = section['pictures'], section.get('lead_in', 0)
        part = times[first:first + count]
        if not 0 <= hidden < len(part):
            raise ValueError('A section has fewer pictures than its lead-in')
        begin = sorted(time for time, _ in part)[hidden]
        duration = round(section['length'] * scale)
        if begin < 0:
            raise ValueError('A section would start before the video does')
        visible = [first + number for number, (time, _) in enumerate(part) if time >= begin]
        if len(visible) != count - hidden or any(times[number][0] >= begin + duration for number in visible):
            raise ValueError('A section is shorter than its pictures')
        video_edits.append((duration, begin))
        shown.extend(visible)
        first += count
    plan = {'scale': scale, 'total': sum(duration for duration, _ in video_edits),
            'edits': {position: video_edits}, 'visible': {position: shown}, 'timing': {}, 'samples': {},
            'rounding': Fraction(0)}
    for number, (other, _, boxes) in enumerate(sounds):
        rate = _timed(_children(boxes[b'mdia'])[b'mdhd'])[0]
        if any(section['sound'][number]['rate'] != rate for section in sections):
            raise ValueError('The sound track counts time at another rate than its samples')
        _offset(boxes, movie_scale, rate)
        held = sum(count for count, _ in _runs(_table(boxes)[b'stts']))
        entries, runs, counts, before, samples = [], [], [], 0, 0

        def add(duration, media):
            if duration and media == -1 and entries and entries[-1][1] == -1:
                entries[-1] = entries[-1][0] + duration, -1
            elif duration:
                entries.append((duration, media))

        for section, (length, _) in zip(sections, video_edits):
            sound = section['sound'][number]
            part = _sound_runs(sound, held - samples)
            frames = sum(count * each for count, each in part)
            # When the first sound that is meant to be heard plays, counted from the first shown picture.
            start = sound['lead'] + Fraction(sound['skip'], rate)
            end = start + Fraction(frames - sound['skip'] - sound['padding'], rate)
            exact = before + sound['skip'] - min(start, 0) * rate
            media = round(exact)
            waiting = min(round(max(start, 0) * scale), length)
            heard = max(min(round(end * scale), length) - waiting, 0)
            if heard and not before <= media < before + frames:
                raise ValueError('A section holds no sound where its edit would start')
            plan['rounding'] = max(plan['rounding'], abs(exact - media) / rate,
                                   abs(Fraction(waiting, scale) - max(start, 0)) if waiting < length else 0)
            add(waiting, -1)
            add(heard, media)
            add(length - waiting - heard, -1)
            before += frames
            runs.extend(part)
            counts.append(sum(count for count, _ in part))
            samples += counts[-1]
        if samples != held:
            raise ValueError('The file does not hold the expected number of sound packets')
        plan['edits'][other] = entries
        plan['timing'][other] = _merged(runs), before
        plan['samples'][other] = counts
    return plan


def _retimed(payload, runs, duration):
    """A sound track's media box with its true sample durations."""
    result = []
    for name, value in library.atoms(payload):
        if name == b'mdhd':
            _, _, place = _timed(value)
            form = '>Q' if value[0] == 1 else '>I'
            if form == '>I' and duration > LARGEST_32:
                raise ValueError('A track is too long for its header')
            value = value[:place] + struct.pack(form, duration) + value[place + struct.calcsize(form):]
        elif name == b'minf':
            value = b''.join(library.box(kind, b''.join(
                library.box(inner, _time_table(runs) if inner == b'stts' else held)
                for inner, held in library.atoms(child)) if kind == b'stbl' else child)
                for kind, child in library.atoms(value))
        result.append(library.box(name, value))
    return b''.join(result)


def _time_table(runs):
    return (bytes(4) + struct.pack('>I', len(runs))
            + b''.join(struct.pack('>II', count, each) for count, each in runs))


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
                elif name == b'mdia' and position in plan.get('timing', {}):
                    value = _retimed(value, *plan['timing'][position])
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


def write_join_edits(source, destination, sections):
    """Write destination as source with the planned edits, keeping the order of the top-level boxes."""
    with open(source, 'rb') as file:
        size = file.seek(0, 2)
        _, _, movie = library.mp4_movie_index(file)
        _, start, length, _ = next(entry for entry in library.find_boxes(file, 0, size) if entry[0] == b'moov')
        plan = plan_join_edits(movie, sections)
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
               '-show_data_hash', 'sha256', '-show_entries', 'packet=stream_index,size,data_hash,dts,pts,duration,flags',
               '-of', 'json', str(path)]
    return json.loads(subprocess.run(command, capture_output=True, text=True, check=True).stdout)['packets']


def _unchanged_parts(movie, retimed=()):
    """Every part of the movie box that the edits must not touch. retimed names the sound tracks."""
    parts = []

    def walk(path, payload, sound):
        for key, value in library.atoms(payload):
            if key in CONTAINERS:
                walk(path + (key,), value, sound)
            elif key not in {b'edts', b'stco', b'co64'} and not (sound and key == b'stts'):
                if key == b'tkhd':
                    at, width = _track_duration_place(value)
                    value = value[:at] + value[at + struct.calcsize(width):]
                elif key == b'mdhd' and sound:
                    place = _timed(value)[2]
                    value = value[:place] + value[place + (8 if value[0] == 1 else 4):]
                parts.append((path + (key,), value))

    for position, (key, value) in enumerate(movie):
        if key == b'mvhd':
            _, _, place = _timed(value)
            width = 8 if value[0] == 1 else 4
            value = value[:place - 4] + value[place + width:]
            parts.append(((key,), value))
        elif key == b'trak':
            walk((key,), value, position in retimed)
        else:
            parts.append(((key,), value))
    return parts


def _check_placement(movie, plan, sections):
    """Work out from the written tables alone where each section's sound plays against its pictures."""
    scale = _timed(dict(movie)[b'mvhd'])[0]
    tracks = _tracks(movie)
    position, _, video = next(entry for entry in tracks if entry[1] == b'vide')
    times = sample_times(video)
    video_scale = _timed(_children(video[b'mdia'])[b'mdhd'])[0]
    edits = _edits(video)
    if len(edits) != len(sections):
        raise ValueError('The written file does not have one video edit for each section')
    starts, clock, first = [], Fraction(0), 0
    for (duration, media), section in zip(edits, sections):
        part = sorted(time for time, _ in times[first:first + section['pictures']])
        if media != part[section.get('lead_in', 0)]:
            raise ValueError('A video edit does not start on the section’s first picture')
        if abs(Fraction(duration, scale) - section['length']) > Fraction(1, video_scale):
            raise ValueError('A video edit does not last as long as its section')
        starts.append(clock)
        clock += Fraction(duration, scale)
        first += section['pictures']
    sounds = [entry for entry in tracks if entry[1] == b'soun']
    for number, (other, _, boxes) in enumerate(sounds):
        rate = _timed(_children(boxes[b'mdia'])[b'mdhd'])[0]
        take = _frames(_runs(_table(boxes)[b'stts']))
        played, at = [], Fraction(0)
        for duration, media in _edits(boxes):
            played.append((at, Fraction(duration, scale), media))
            at += Fraction(duration, scale)
        if at != clock:
            raise ValueError('The sound edits and the video edits do not last equally long')
        media_start = 0
        for index, section in enumerate(sections):
            sound = section['sound'][number]
            frames = take(plan['samples'][other][index])
            if frames != sum(each * held for each, held in sound['runs']):
                raise ValueError('The written sound durations do not add up to the section’s sound')
            until = starts[index] + section['length']
            wanted = sound['lead'] + Fraction(sound['skip'], rate)
            heard = [(begin, duration, media) for begin, duration, media in played
                     if media != -1 and starts[index] <= begin < until - Fraction(1, 1000)]
            audible = frames - sound['skip'] - sound['padding']
            if not heard:
                if audible > 0 and wanted < section['length'] - Fraction(1, 1000) and wanted + Fraction(
                        audible, rate) > Fraction(1, 1000):
                    raise ValueError('A section’s sound is left out')
            else:
                begin, duration, media = heard[0]
                if len(heard) != 1 or not media_start <= media < media_start + frames:
                    raise ValueError('A sound edit plays another section’s sound')
                found = begin + Fraction(media_start + sound['skip'] - media, rate) - starts[index]
                if abs(found - wanted) > Fraction(1, 1000):
                    raise ValueError(f'The sound of section {index + 1} would be '
                                     f'{float((found - wanted) * 1000):.1f} ms out of step')
            media_start += frames


def typical_sample(path, number):
    """The usual length of one stored sample of the numbered sound track, in sound frames."""
    with open(path, 'rb') as file:
        _, _, movie = library.mp4_movie_index(file)
    boxes = [boxes for _, handler, boxes in _tracks(movie) if handler == b'soun'][number]
    runs = sorted((each, count) for count, each in _runs(_table(boxes)[b'stts']))
    middle, seen = sum(count for _, count in runs) // 2, 0
    for each, count in runs:
        seen += count
        if seen > middle:
            return each
    raise ValueError('A sound track holds no samples')


def verify_join_edits(before, after, plan, sections, ffprobe):
    """Raise unless after is before with exactly the planned edits and every section's sound in step."""
    original = _packets(ffprobe, before, True)
    stored = _packets(ffprobe, after, True)
    with open(before, 'rb') as file:
        _, _, old = library.mp4_movie_index(file)
    with open(after, 'rb') as file:
        _, _, new = library.mp4_movie_index(file)
    # FFmpeg numbers tracks in the order the movie holds them.
    numbers = {position: number for number, (position, _, _) in enumerate(_tracks(old))}
    retimed = set(plan['timing'])
    sound_streams = {numbers[position] for position in retimed}

    def plain(packets):
        # Sound times follow the corrected durations. Its packets must still be the same, in the same order.
        return sorted(((p['stream_index'], p['size'], p['data_hash'])
                       + (() if p['stream_index'] in sound_streams else (p.get('dts'), p.get('pts')))
                       for p in packets), key=lambda packet: packet[0])

    if plain(original) != plain(stored):
        raise ValueError('Writing the edits changed a packet')
    written = {position: boxes for position, _, boxes in _tracks(new)}
    for position, entries in plan['edits'].items():
        if position not in written or _edits(written[position]) != entries:
            raise ValueError('The edit lists read back differently from the plan')
    for position, (runs, duration) in plan['timing'].items():
        media = _children(written[position][b'mdia'])
        if (list(_runs(_table(written[position])[b'stts'])) != runs
                or _timed(media[b'mdhd'])[1] != duration):
            raise ValueError('The sound durations read back differently from the plan')
    if _unchanged_parts(old, retimed) != _unchanged_parts(new, retimed):
        raise ValueError('Writing the edits changed more of the movie index than intended')
    _check_placement(new, plan, sections)
    # FFmpeg also lists packets it reads ahead and throws away, so only the ones it keeps are compared.
    presented = _packets(ffprobe, after, False)
    scale = _timed(dict(new)[b'mvhd'])[0]
    for position, handler, _ in _tracks(old):
        number = numbers[position]
        shown = Counter(p['data_hash'] for p in presented
                        if p['stream_index'] == number and 'D' not in p.get('flags', ''))
        mine = [p['data_hash'] for p in original if p['stream_index'] == number]
        if handler == b'vide':
            if shown != Counter(mine[sample] for sample in plan['visible'][position]):
                raise ValueError('Players would not show exactly the planned pictures')
        else:
            rate = _timed(_children(written[position][b'mdia'])[b'mdhd'])[0]
            windows = [(media, media + Fraction(duration * rate, scale))
                       for duration, media in plan['edits'][position] if media != -1]
            inside, touching = Counter(), Counter()
            for packet in stored:
                if packet['stream_index'] != number:
                    continue
                first, last = packet['pts'], packet['pts'] + packet.get('duration', 0)
                if any(begin <= first and last <= end for begin, end in windows):
                    inside[packet['data_hash']] += 1
                elif any(first < end and last > begin for begin, end in windows):
                    touching[packet['data_hash']] += 1
            # Every packet wholly inside an edit must play, and nothing outside every edit may. FFmpeg plays
            # whole packets, so one that an edit's start or end cuts through may play or not.
            if inside - shown or shown - inside - touching:
                raise ValueError('Players would not play the planned sound')
