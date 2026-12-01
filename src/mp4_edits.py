# Line up the sections of a joined MP4 or MOV with edit lists.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""docs/plans/exact-starts.md 4.10.5 (#45, #65): only the movie index is rewritten.

An MP4 or MOV holds each sound track as one run, so every section's start-up sound and end padding would
play and push the later sound out of step. Each section therefore gets one edit on the video track and on
every AAC sound track, after the sound's true sample durations are put back. A later section's sound edit
starts on a whole sound packet at or before its first picture, and no sound track has an empty edit inside
it, because FFmpeg plays the opening of the track there (E16). A section may also hide lead-in pictures
(D-040). Subtitle and chapter tracks get no edits: their sample times, and the chapter list some players read,
are moved with the pictures (4.5.3). No sample's data is changed, and a text sample that falls wholly where
nothing is shown leaves the table. Any other kind of track is refused. Times are whole ticks of the file's own
clocks.
"""
from collections import Counter
from fractions import Fraction
import json
import math
import shutil
import struct
import subprocess

import library_metadata as library

CONTAINERS = {b'trak', b'mdia', b'minf', b'stbl'}
# Subtitle and chapter tracks that can be re-timed: their handlers and the form of their samples.
TEXT_HANDLERS = {b'sbtl', b'text'}
TEXT_FORMATS = {b'tx3g', b'text'}
# The sample tables such a track may hold. Any other would need re-timing too.
TEXT_TABLES = {b'stsd', b'stts', b'stsz', b'stsc', b'stco', b'co64'}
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


def _clip(number, part):
    return f'the sound of clip {number}' + (f' ({part["name"]})' if part.get('name') else '')


def _whole_ms(seconds):
    return max(round(seconds * 1000), 1)


def place_sound(parts, starts, total, scale, rate):
    """Where each section's sound edit starts and what it plays, for one AAC track.

    parts holds, for each section, {packets, frame, lead, cut, name}: lead is the seconds from the first shown
    picture to the first sound packet, and cut says that packet follows sound that was cut away. starts are
    the sections' presentation times and total the length of the video, in movie ticks of 1/scale seconds.
    rate is the track's sample rate.

    The sound switches from one section to the next on a packet boundary of the later section, at or before its
    first picture. Returns (edits, rounding, lap): [(duration in ticks, media time or -1)], the largest
    rounding in seconds, and the longest a switch comes before its picture. Raises ValueError, in plain words,
    when the sections cannot be lined up without a gap.
    """
    chosen, before, rounding, lap, opening = [], 0, Fraction(0), Fraction(0), 0
    tolerance = Fraction(rate, 1000)
    for number, (part, start) in enumerate(zip(parts, starts), 1):
        frame, held = part['frame'], part['packets'] * part['frame']
        picture = Fraction(start, scale)
        # The media position of the sound that belongs with the first shown picture, and the first usable one.
        belongs = before - part['lead'] * rate
        usable = before + (frame if part['cut'] else 0)
        if number == 1:
            media, switch = round(belongs), 0
            if media < usable:
                # This section's sound starts after its first picture: the one empty edit a track may have.
                exact = (usable - belongs) / rate * scale
                opening, media = round(exact), usable
                switch = opening
                rounding = max(rounding, abs(exact - opening) / scale)
            else:
                rounding = max(rounding, abs(belongs - media) / rate)
            if not before <= media < before + held:
                raise ValueError(f'{_clip(number, part)} holds nothing where its first picture is shown')
        else:
            previous, ended = chosen[-1]
            lowest = max(usable, belongs - frame) if part['cut'] else usable
            first = max(math.ceil((lowest - before) / frame), 0)
            last = min(math.floor((belongs + tolerance - before) / frame), part['packets'] - 1)
            candidates = [(before + step * frame, picture - (belongs - before - step * frame) / rate)
                          for step in range(last, first - 1, -1)]
            late = (usable - belongs) / rate
            if not candidates and belongs < usable:
                if usable - belongs > frame:
                    raise ValueError(f'{_clip(number, part)} starts {_whole_ms(late)} ms after its pictures do')
                candidates = [(usable, picture + late)]
            for media, exact in candidates:
                switch = round(exact * scale)
                reached = previous[1] + Fraction(switch - previous[0], scale) * rate
                if switch > previous[0] and reached <= ended:
                    rounding = max(rounding, abs(exact - Fraction(switch, scale)))
                    break
            else:
                # How far the earlier section's coded sound falls short of the end of its pictures.
                short = picture - Fraction(previous[0], scale) - Fraction(ended - previous[1], rate)
                if short > 0:
                    raise ValueError(f'{_clip(number - 1, parts[number - 2])} stops {_whole_ms(short)} ms before its '
                                     'pictures do')
                if late > 0:
                    raise ValueError(f'{_clip(number, part)} starts {_whole_ms(late)} ms after its pictures do')
                raise ValueError(f'{_clip(number, part)} is too short to be lined up with its pictures')
            lap = max(lap, picture - Fraction(switch, scale))
        chosen.append(((switch, media), before + held))
        before += held
    edits = [(opening, -1)] if opening else []
    for number, ((switch, media), ended) in enumerate(chosen):
        if number + 1 < len(chosen):
            duration = chosen[number + 1][0][0] - switch
        else:
            # The last edit ends with the video, or where the last section's sound runs out.
            duration = min(total - switch, math.floor(Fraction(ended - media, rate) * scale))
        if duration <= 0:
            raise ValueError(f'{_clip(number + 1, parts[number])} is too short to be lined up with its pictures')
        edits.append((duration, media))
    return edits, rounding, lap


def _is_text(handler, track):
    description = _table(track).get(b'stsd', b'')
    return handler in TEXT_HANDLERS and description[12:16] in TEXT_FORMATS


def visible_map(sections):
    """A function from a time in the file without edits to the time it has once each section is edited.

    sections holds (old start, new start, length) of each, in order, in seconds. A time where nothing is shown
    goes to the end of that range, which is where the next section starts.
    """
    def moved(time):
        for old, new, length in reversed(sections):
            if time >= old:
                return new + min(time - old, length)
        return sections[0][1]

    return moved


def text_samples(track):
    """[(decode time, duration, file offset, size, description number)] of every sample of a text track."""
    table = _table(track)
    if set(table) - TEXT_TABLES or b'stsz' not in table:
        raise ValueError('A subtitle or chapter track has sample tables that cannot be re-timed')
    sizes = table[b'stsz']
    uniform, count = struct.unpack_from('>II', sizes, 4)
    sizes = [uniform] * count if uniform else list(struct.unpack_from(f'>{count}I', sizes, 12))
    durations = [duration for number, duration in _runs(table[b'stts']) for _ in range(number)]
    wide = b'co64' in table
    chunks = table[b'co64' if wide else b'stco']
    chunks = struct.unpack_from(f'>{struct.unpack_from(">I", chunks, 4)[0]}{"Q" if wide else "I"}', chunks, 8)
    runs = [struct.unpack_from('>III', table[b'stsc'], 8 + 12 * number)
            for number in range(struct.unpack_from('>I', table[b'stsc'], 4)[0])]
    result, decode = [], 0
    for position, (first, per_chunk, description) in enumerate(runs):
        last = runs[position + 1][0] - 1 if position + 1 < len(runs) else len(chunks)
        for chunk in range(first - 1, last):
            offset = chunks[chunk]
            for _ in range(per_chunk):
                number = len(result)
                if number >= len(sizes) or number >= len(durations):
                    raise ValueError('The tables of a subtitle or chapter track disagree')
                result.append((decode, durations[number], offset, sizes[number], description))
                offset += sizes[number]
                decode += durations[number]
    if len(result) != len(sizes) or len(sizes) != len(durations):
        raise ValueError('The tables of a subtitle or chapter track disagree')
    return result


def retime_text_track(track, movie_scale, moved):
    """Where each sample of a subtitle or chapter track goes, as {kept, runs, duration, rate, ...}.

    The track ends up without an edit list, so its first kept sample must start at the beginning.
    """
    rate = _timed(_children(track[b'mdia'])[b'mdhd'])[0]
    offset = _offset(track, movie_scale, rate)
    kept, runs, reached = [], [], 0
    for number, (decode, duration, place, size, description) in enumerate(text_samples(track)):
        time = Fraction(decode, rate) - offset
        start = round(moved(time) * rate)
        end = round(moved(time + Fraction(duration, rate)) * rate)
        if end <= start:
            continue
        if start != reached:
            raise ValueError('A subtitle or chapter track would not start with the video, or would have a gap')
        reached = end
        kept.append((number, place, size, description))
        runs.append((1, end - start))
    if not kept:
        raise ValueError('A subtitle or chapter track would be left empty')
    return {'kept': kept, 'runs': _merged(runs), 'duration': reached, 'rate': rate}


def nero_chapters(box):
    """(what comes before the entries, [(start in 100 ns units, the title with its length)]) of a chpl box."""
    at = 8 if box[0] else 4
    count, at, head = box[at], at + 1, box[:at]
    entries = []
    for _ in range(count):
        start, length = struct.unpack_from('>QB', box, at)
        entries.append((start, box[at + 8:at + 9 + length]))
        at += 9 + length
    if at != len(box):
        raise ValueError('The chapter list cannot be read')
    return head, entries


def retime_nero(box, moved):
    """The chapter list with every start moved. Of two that now start together, the later one stays."""
    head, entries = nero_chapters(box)
    result = []
    for start, title in entries:
        new = round(moved(Fraction(start, 10_000_000)) * 10_000_000)
        if result and result[-1][0] >= new:
            result.pop()
        result.append((new, title))
    return head + bytes([len(result)]) + b''.join(struct.pack('>Q', start) + title for start, title in result)


def decode_delay_tables(times, parts):
    """New decode times for the video, so that every edit has the same decode delay (4.12, E17 a).

    FFmpeg shows an edit late by as much as its decode delay (the edit's media time minus the decode time of the
    first picture, in stored order, that is shown inside it) exceeds that of the first edit. times is
    sample_times of the video: [(display time, duration)] in stored order. parts holds, for each section in
    order, (pictures, media, duration): its number of pictures, the display time of its first shown picture and
    how long its edit lasts, in the media's ticks.

    Only decode times and composition offsets change. Returns {stts: [(count, duration)], offsets: [composition
    offset of each picture], media: [each section's new edit media time], duration, delay}.
    """
    shown, found, first = [], [], 0
    for count, media, duration in parts:
        display = [time for time, _ in times[first:first + count]]
        order = sorted(display)
        if len(display) != count or not count or len(set(order)) != count:
            raise ValueError('Two pictures of a section are shown at the same time, or pictures are missing')
        at = next((number for number, time in enumerate(display) if time >= media), None)
        if at is None or media not in order:
            raise ValueError('A section does not hold its first shown picture')
        hidden = media - order[at]
        reorder = max(placed - time for placed, time in zip(order, display))
        found.append((display, order, media, duration, hidden, reorder))
        first += count
    if first != len(times):
        raise ValueError('The file does not hold the expected number of video pictures')
    delay = max(hidden + reorder for *_, hidden, reorder in found)
    decode, composed, media_times, end = [], [], [], 0
    for number, (display, order, media, duration, hidden, _) in enumerate(found):
        placed = [time - (delay - hidden) for time in order]
        if number == 0:
            shift = -placed[0]
        else:
            # The media carries on where the edit before ends, so that the two can be one edit. Hidden pictures
            # come after that end instead, and decode times must always increase.
            shift = max(end - media, end - order[0], decode[-1] + 1 - placed[0])
        decode.extend(time + shift for time in placed)
        composed.extend(time + shift for time in display)
        media_times.append(media + shift)
        end = media + shift + duration
    # The last picture of the file lasts as long as pictures usually do.
    order = found[-1][1]
    steps = Counter(later - earlier for earlier, later in zip(order, order[1:]))
    last = steps.most_common(1)[0][0] if steps else times[-1][1]
    durations = [later - earlier for earlier, later in zip(decode, decode[1:])] + [last]
    offsets = [time - clock for time, clock in zip(composed, decode)]
    if min(durations) <= 0 or min(offsets) < 0 or max(durations + offsets) > LARGEST_32:
        raise ValueError('The video decode times could not be rebuilt')
    return {'stts': _merged((1, each) for each in durations), 'offsets': offsets, 'media': media_times,
            'duration': sum(durations), 'delay': delay}


def plan_join_edits(movie, sections):
    """Plan the edits of a joined file. movie is the list of boxes in moov.

    sections holds, in order, {name, pictures, lead_in, length, sound}: the number of video pictures, how many
    at the start stay hidden, the seconds the section lasts from its first shown picture, and for each AAC sound
    track in movie order {rate, packets, frame, skip, padding, lead, cut}. frame is the samples one packet
    holds, skip and padding are start-up and end samples, lead is the seconds from the first shown picture to
    the section's first sound packet, and cut says that packet follows sound that was cut away.

    Subtitle and chapter tracks, and the chapter list in the movie's user data, are moved with the pictures.

    Returns {scale, total, edits, visible (video samples shown), timing, samples, rounding, lap, text,
    sections (old start, new start and length of each), chapters (the new chapter list, or None)}.
    """
    tracks = _tracks(movie)
    pictures = [entry for entry in tracks if entry[1] == b'vide']
    sounds = [entry for entry in tracks if entry[1] == b'soun']
    if len(pictures) != 1:
        raise ValueError('The file does not hold exactly one video track')
    texts = [entry for entry in tracks if _is_text(entry[1], entry[2])]
    if len(sounds) + len(texts) + 1 != len(tracks):
        raise ValueError('The file has a track that cannot be re-timed')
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
    video_offset = _offset(video, movie_scale, scale)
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
    total = sum(duration for duration, _ in video_edits)
    tables = decode_delay_tables(times, [(section['pictures'], media, duration)
                                         for section, (duration, media) in zip(sections, video_edits)])
    plan = {'scale': scale, 'total': total, 'visible': {position: shown}, 'video': {position: tables},
            'edits': {position: [(duration, media) for (duration, _), media in zip(video_edits, tables['media'])]},
            'timing': {}, 'samples': {}, 'rounding': Fraction(0), 'lap': Fraction(0)}
    starts = [sum(duration for duration, _ in video_edits[:number]) for number in range(len(video_edits))]
    plan['sections'] = [(Fraction(begin, scale) - video_offset, Fraction(start, scale), Fraction(duration, scale))
                        for (duration, begin), start in zip(video_edits, starts)]
    moved = visible_map(plan['sections'])
    plan['text'] = {other: retime_text_track(boxes, movie_scale, moved) for other, _, boxes in texts}
    lists = [_children(payload)[b'chpl'] for kind, payload in movie
             if kind == b'udta' and b'chpl' in _children(payload)]
    plan['chapters'] = retime_nero(lists[0], moved) if lists else None
    for number, (other, _, boxes) in enumerate(sounds):
        rate = _timed(_children(boxes[b'mdia'])[b'mdhd'])[0]
        parts = [dict(section['sound'][number], name=section.get('name')) for section in sections]
        if any(part['rate'] != rate for part in parts):
            raise ValueError('The sound track counts time at another rate than its samples')
        _offset(boxes, movie_scale, rate)
        frames = {part['frame'] for part in parts}
        counts = [part['packets'] for part in parts]
        if len(frames) != 1:
            raise ValueError('The sections hold sound frames of different lengths')
        if sum(count for count, _ in _runs(_table(boxes)[b'stts'])) != sum(counts):
            raise ValueError('The file does not hold the expected number of sound packets')
        frame = frames.pop()
        edits, rounding, lap = place_sound(parts, starts, total, scale, rate)
        plan['edits'][other] = edits
        plan['timing'][other] = [(sum(counts), frame)], sum(counts) * frame
        plan['samples'][other] = counts
        plan['rounding'] = max(plan['rounding'], rounding)
        plan['lap'] = max(plan['lap'], lap)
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


def _retimed_video(payload, tables):
    """The video track's media box with its new decode times and composition offsets."""
    result = []
    offsets = _merged((1, each) for each in tables['offsets'])
    for name, value in library.atoms(payload):
        if name == b'mdhd':
            _, _, place = _timed(value)
            form = '>Q' if value[0] == 1 else '>I'
            if form == '>I' and tables['duration'] > LARGEST_32:
                raise ValueError('A track is too long for its header')
            value = (value[:place] + struct.pack(form, tables['duration'])
                     + value[place + struct.calcsize(form):])
        elif name == b'minf':
            parts = []
            for kind, child in library.atoms(value):
                if kind == b'stbl':
                    boxes = b''
                    for inner, held in library.atoms(child):
                        # ctts is written again beside stts. cslg describes the old offsets, and is optional.
                        if inner in (b'ctts', b'cslg'):
                            continue
                        if inner != b'stts':
                            boxes += library.box(inner, held)
                            continue
                        boxes += library.box(b'stts', _time_table(tables['stts']))
                        if any(tables['offsets']):
                            boxes += library.box(b'ctts', _time_table(offsets))
                    child = boxes
                parts.append(library.box(kind, child))
            value = b''.join(parts)
        result.append(library.box(name, value))
    return b''.join(result)


def _retimed_text(payload, timing):
    """A text track's media box with the new times of the samples it keeps, one sample to a chunk."""
    kept = timing['kept']
    # Each run of chunks that share a sample description needs one entry.
    chunks = [(number, description) for number, (_, _, _, description) in enumerate(kept, 1)
              if number == 1 or kept[number - 2][3] != description]
    tables = {
        b'stts': _time_table(timing['runs']),
        b'stsz': bytes(4) + struct.pack(f'>II{len(kept)}I', 0, len(kept), *(size for _, _, size, _ in kept)),
        b'stsc': (bytes(4) + struct.pack('>I', len(chunks))
                  + b''.join(struct.pack('>III', number, 1, description) for number, description in chunks))}
    places = [place for _, place, _, _ in kept]
    wide = max(places) > LARGEST_32
    offsets = (b'co64' if wide else b'stco',
               bytes(4) + struct.pack(f'>I{len(places)}{"Q" if wide else "I"}', len(places), *places))
    result = []
    for name, value in library.atoms(payload):
        if name == b'mdhd':
            _, _, place = _timed(value)
            form = '>Q' if value[0] == 1 else '>I'
            if form == '>I' and timing['duration'] > LARGEST_32:
                raise ValueError('A track is too long for its header')
            value = value[:place] + struct.pack(form, timing['duration']) + value[place + struct.calcsize(form):]
        elif name == b'minf':
            value = b''.join(library.box(kind, b''.join(
                library.box(*offsets) if inner in (b'stco', b'co64') else library.box(inner, tables.get(inner, held))
                for inner, held in library.atoms(child)) if kind == b'stbl' else child)
                for kind, child in library.atoms(value))
        result.append(library.box(name, value))
    return b''.join(result)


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
            # A sound track may end before the video, where its last section's sound runs out.
            length = sum(duration for duration, _ in planned) if planned else convert(held)
            text = plan.get('text', {}).get(position)
            if text:
                length = round(Fraction(text['duration'] * scale, text['rate']))
            if width == '>I' and length > LARGEST_32:
                raise ValueError('A track is too long for its header.')
            # A track without new edits keeps its own, counted in the new clock.
            if not planned and not text and _edits(track):
                planned = [(convert(duration), media) for duration, media in _edits(track)]
            rebuilt = []
            for name, value in boxes:
                # A re-timed text track has no edit list: its sample times say where each belongs.
                if name == b'edts' and (planned or text):
                    continue
                if name == b'tkhd':
                    value = value[:at] + struct.pack(width, length) + value[at + struct.calcsize(width):]
                elif name == b'mdia' and position in plan.get('timing', {}):
                    value = _retimed(value, *plan['timing'][position])
                elif name == b'mdia' and position in plan.get('video', {}):
                    value = _retimed_video(value, plan['video'][position])
                elif name == b'mdia' and text:
                    value = _retimed_text(value, text)
                rebuilt.append(library.box(name, value))
                if name == b'tkhd' and planned:
                    rebuilt.append(_edit_box(planned))
            payload = b''.join(rebuilt)
        elif kind == b'udta' and plan.get('chapters') is not None:
            payload = b''.join(library.box(name, plan['chapters'] if name == b'chpl' else value)
                               for name, value in library.atoms(payload))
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
               '-show_data_hash', 'sha256', '-show_entries',
               'packet=stream_index,size,data_hash,dts,pts,pts_time,duration,flags,pos',
               '-of', 'json', str(path)]
    return json.loads(subprocess.run(command, capture_output=True, text=True, check=True).stdout)['packets']


def _unchanged_parts(movie, retimed=(), texts=(), pictures=()):
    """Every part of the movie box that the edits must not touch. retimed names the sound tracks, texts the
    subtitle and chapter tracks, and pictures the video track."""
    parts = []

    def walk(path, payload, sound, text, video):
        for key, value in library.atoms(payload):
            if key in CONTAINERS:
                walk(path + (key,), value, sound, text, video)
            elif (key not in {b'edts', b'stco', b'co64'} and not (sound and key == b'stts')
                    and not (video and key in {b'stts', b'ctts', b'cslg'})
                    and not (text and key in {b'stts', b'stsz', b'stsc'})):
                if key == b'tkhd':
                    at, width = _track_duration_place(value)
                    value = value[:at] + value[at + struct.calcsize(width):]
                elif key == b'mdhd' and (sound or text or video):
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
            walk((key,), value, position in retimed, position in texts, position in pictures)
        elif key == b'udta':
            parts.append(((key,), [entry for entry in library.atoms(value) if entry[0] != b'chpl']))
        else:
            parts.append(((key,), value))
    return parts


def _check_placement(movie, sections):
    """Check 3a: work out from the written tables alone where each section's sound plays against its pictures."""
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
        if played and played[0][2] == -1:
            played = played[1:]
        if any(media == -1 for _, _, media in played):
            raise ValueError('A sound track has an empty edit inside it')
        if len(played) != len(sections):
            raise ValueError('The written file does not have one sound edit for each section')
        before = 0
        for index, (section, (begin, duration, media)) in enumerate(zip(sections, played)):
            sound = section['sound'][number]
            packets, frame = sound['packets'], sound['frame']
            held = 0
            for _ in range(packets):
                if take(1) != frame:
                    raise ValueError('A written sound sample does not last one sound frame')
                held += frame
            belongs = before - sound['lead'] * rate
            usable = before + (frame if sound['cut'] else 0)
            if not (before <= media and media + duration * rate <= before + held and duration > 0):
                raise ValueError(f'The sound edit of section {index + 1} plays another section’s sound')
            if media < usable:
                raise ValueError(f'The sound edit of section {index + 1} starts before its sound can be used')
            if index and (media - before) % frame:
                raise ValueError(f'The sound edit of section {index + 1} does not start on a whole sound frame')
            found = begin + (belongs - media) / rate - starts[index]
            if abs(found) > Fraction(1, 1000):
                raise ValueError(f'The sound of section {index + 1} would be {float(found * 1000):.1f} ms out of '
                                 'step')
            if abs(begin - starts[index]) > Fraction(max(frame, sound['skip']), rate) + Fraction(1, 1000):
                raise ValueError(f'The sound of section {index + 1} would start too far from its first picture')
            before += held
        if at > clock:
            raise ValueError('The sound edits last longer than the video edits')
        # Shorter only where the last section's sound has run out, to within one movie tick.
        if at < clock and before - (played[-1][2] + played[-1][1] * rate) >= Fraction(rate, scale) + 1:
            raise ValueError('The sound edits end before the video although sound is left')


def _video(movie):
    """(position, boxes, media timescale) of the video track."""
    position, _, boxes = next(entry for entry in _tracks(movie) if entry[1] == b'vide')
    return position, boxes, _timed(_children(boxes[b'mdia'])[b'mdhd'])[0]


def _written_starts(movie, sections):
    """When the written edits show each section's first picture, in seconds, read from the tables alone."""
    scale = _timed(dict(movie)[b'mvhd'])[0]
    _, video, media_scale = _video(movie)
    times = sample_times(video)
    if sum(section['pictures'] for section in sections) != len(times):
        raise ValueError('The written file does not hold the expected number of video pictures')
    starts, first = [], 0
    for number, section in enumerate(sections, 1):
        chosen = sorted(time for time, _ in times[first:first + section['pictures']])[section.get('lead_in', 0)]
        at = Fraction(0)
        for duration, media in _edits(video):
            length = Fraction(duration, scale)
            if media != -1 and 0 <= Fraction(chosen - media, media_scale) < length:
                starts.append(at + Fraction(chosen - media, media_scale))
                break
            at += length
        else:
            raise ValueError(f'No video edit shows the first picture of section {number}')
        first += section['pictures']
    return starts


def _check_decode_delay(movie):
    """Check 2: every video edit has the same decode delay, and no composition offset is negative."""
    _, video, _ = _video(movie)
    table = _table(video)
    if b'ctts' in table and (table[b'ctts'][0] != 0 or any(value < 0 for _, value in _runs(table[b'ctts']))):
        raise ValueError('The written video has a negative composition offset')
    times = sample_times(video)
    decode, clock = [], 0
    for count, duration in _runs(table[b'stts']):
        for _ in range(count):
            decode.append(clock)
            clock += duration
    if len(decode) != len(times):
        raise ValueError('The written video timing tables disagree')
    delays = []
    for _, media in _edits(video):
        first = next((clock for clock, (time, _) in zip(decode, times) if time >= media), None)
        if media == -1 or first is None:
            raise ValueError('A written video edit shows no picture')
        delays.append(media - first)
    if len(set(delays)) != 1:
        raise ValueError('The video edits do not all have the same decode delay, so some players would show later '
                         'sections late')


def _check_shown(movie, sections, stored, presented, stream):
    """Check 3: FFmpeg, reading the edit lists, shows each section's first picture where the tables put it.

    stored and presented are the packets without and with edit lists; stream is the video's number. A packet is
    matched to its picture by its place in the file.
    """
    places = [packet.get('pos') for packet in stored if packet['stream_index'] == stream]
    numbers = {place: number for number, place in enumerate(places)}
    if None in numbers or len(numbers) != len(places):
        raise ValueError('The places of the video pictures in the file could not be read')
    shown = {}
    for packet in presented:
        if packet['stream_index'] == stream and 'D' not in packet.get('flags', ''):
            number, time = numbers.get(packet.get('pos')), packet.get('pts_time')
            if number is None or time in (None, 'N/A'):
                raise ValueError('A shown picture could not be placed')
            shown.setdefault(number, []).append(Fraction(time))
    first = 0
    for number, (section, start) in enumerate(zip(sections, _written_starts(movie, sections)), 1):
        times = [time for sample in range(first, first + section['pictures']) for time in shown.get(sample, ())]
        if not times or abs(min(times) - start) > Fraction(1, 1000):
            late = f'{float((min(times) - start) * 1000):.1f} ms from' if times else 'nowhere near'
            raise ValueError(f'FFmpeg-based players would show section {number} {late} its planned time')
        first += section['pictures']


def plain_export_lags(path, sections):
    """How much later than its first picture each section's sound plays in a file without join edits.

    Returns, for each sound track, the seconds for each section, read from the file's own tables with the sound
    counted as one run. sections holds {pictures, lead_in, sound}, and for each sound track {packets, lead,
    frame, rate}: frame is the samples in one packet of AAC or AC-3, or None for other sound.

    Only sound whose packets are known to hold a set number of samples can be counted. A join of several sections
    of other sound is refused here: stored sample durations stretch over the gaps at the join points, which
    AVFoundation and one-run players do not wait for, so adding them up reports a join as in step when it is not.
    """
    with open(path, 'rb') as file:
        _, _, movie = library.mp4_movie_index(file)
    movie_scale = _timed(dict(movie)[b'mvhd'])[0]
    tracks = _tracks(movie)
    pictures = [entry for entry in tracks if entry[1] == b'vide']
    sounds = [entry for entry in tracks if entry[1] == b'soun']
    if len(pictures) != 1 or any(len(section['sound']) != len(sounds) for section in sections):
        raise ValueError('The file does not hold the expected tracks')
    video = pictures[0][2]
    video_scale = _timed(_children(video[b'mdia'])[b'mdhd'])[0]
    video_offset = _offset(video, movie_scale, video_scale)
    times = sample_times(video)
    if sum(section['pictures'] for section in sections) != len(times):
        raise ValueError('The file does not hold the expected number of video pictures')
    starts, first = [], 0
    for section in sections:
        part = sorted(time for time, _ in times[first:first + section['pictures']])
        starts.append(Fraction(part[section.get('lead_in', 0)], video_scale) - video_offset)
        first += section['pictures']
    result = []
    for number, (_, _, boxes) in enumerate(sounds):
        offset = _offset(boxes, movie_scale, _timed(_children(boxes[b'mdia'])[b'mdhd'])[0])
        parts = [section['sound'][number] for section in sections]
        if len(parts) > 1:
            if any(not part.get('frame') for part in parts):
                raise ValueError('Only the drift of AAC and AC-3 sound can be measured')
            if sum(count for count, _ in _runs(_table(boxes)[b'stts'])) != sum(part['packets'] for part in parts):
                raise ValueError('The file does not hold the expected number of sound packets')
        before, lags = Fraction(0), []
        for part, start in zip(parts, starts):
            lags.append(before - part['lead'] - offset - start)
            if len(parts) > 1:
                before += Fraction(part['packets'] * part['frame'], part['rate'])
        result.append(lags)
    return result


def farthest_played(lags, early):
    """The farthest, in seconds, that any section's sound may play from its pictures.

    lags is what plain_export_lags returns. early holds, for each sound track, how much earlier than those
    figures some players play it. Both readings count, and the farther one decides.
    """
    return max((abs(lag - shift) for track, ahead in zip(lags, early) for lag in track
                for shift in (Fraction(0), ahead)), default=Fraction(0))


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


def _read_samples(path, track):
    """The bytes of every sample of a text track."""
    result = []
    with open(path, 'rb') as file:
        for _, _, offset, size, description in text_samples(track):
            file.seek(offset)
            data = file.read(size)
            if len(data) != size:
                raise ValueError('The file ended early.')
            result.append((data, description))
    return result


def _listing(ffprobe, path, *options):
    command = [ffprobe, '-v', 'error', *options, '-of', 'json', str(path)]
    return json.loads(subprocess.run(command, capture_output=True, text=True, check=True).stdout)


def _check_text(before, after, plan, sections, old, new, ffprobe):
    """Check 5: chapters and subtitles read from the written file are where the pictures moved them."""
    movie_scale = _timed(dict(old)[b'mvhd'])[0]
    video = next(entry for entry in _tracks(old) if entry[1] == b'vide')
    video_scale = _timed(_children(video[2][b'mdia'])[b'mdhd'])[0]
    video_offset = _offset(video[2], movie_scale, video_scale)
    # Worked out again here from the file before and the planned video edits, not taken from the plan's own list.
    times = sample_times(video[2])
    moves, at, first = [], Fraction(0), 0
    for (duration, _), section in zip(plan['edits'][video[0]], sections):
        length = Fraction(duration, plan['scale'])
        media = sorted(time for time, _ in times[first:first + section['pictures']])[section.get('lead_in', 0)]
        moves.append((Fraction(media, video_scale) - video_offset, at, length))
        at += length
        first += section['pictures']
    moved = visible_map(moves)
    millisecond = Fraction(1, 1000)

    def chapters(path):
        return [(Fraction(chapter['start_time']), Fraction(chapter['end_time']),
                 chapter.get('tags', {}).get('title'))
                for chapter in _listing(ffprobe, path, '-show_chapters')['chapters']]

    wanted = [(moved(start), moved(end), title) for start, end, title in chapters(before)]
    wanted = [entry for entry in wanted if entry[1] > entry[0]]
    found = chapters(after)
    if len(found) != len(wanted) or any(
            title != told or abs(start - begin) > millisecond or abs(end - finish) > millisecond
            for (start, end, title), (begin, finish, told) in zip(found, wanted)):
        raise ValueError('The chapters are not where the pictures moved them')
    lists = [_children(payload).get(b'chpl') for kind, payload in new if kind == b'udta']
    held = [value for value in lists if value is not None]
    if held:
        starts = [Fraction(start, 10_000_000) for start, _ in nero_chapters(held[0])[1]]
        if len(starts) != len(wanted) or any(abs(start - entry[0]) > millisecond
                                             for start, entry in zip(starts, wanted)):
            raise ValueError('The chapter list in the movie is not where the pictures moved it')
    written = {position: boxes for position, _, boxes in _tracks(new)}
    numbers = {position: number for number, (position, _, _) in enumerate(_tracks(old))}
    options = ('-show_packets', '-show_data_hash', 'sha256', '-show_entries',
               'packet=stream_index,pts_time,duration_time,data_hash')
    shown = [_listing(ffprobe, path, *options)['packets'] for path in (before, after)]
    for position, handler, boxes in _tracks(old):
        if position not in plan['text']:
            continue
        timing = plan['text'][position]
        samples = _read_samples(before, boxes)
        if _read_samples(after, written[position]) != [samples[number] for number, _, _, _ in timing['kept']]:
            raise ValueError('Writing the edits changed a subtitle or chapter sample')
        if _edits(written[position]):
            raise ValueError('A subtitle or chapter track still has an edit list')
        # FFmpeg lists no packets for a chapter track, whose times the chapters above stand for.
        mine, theirs = ([packet for packet in listing if packet['stream_index'] == numbers[position]]
                        for listing in shown)
        planned = []
        for packet in mine:
            start = Fraction(packet['pts_time'])
            begin, end = moved(start), moved(start + Fraction(packet.get('duration_time', '0')))
            if end - begin >= Fraction(1, timing['rate']):
                planned.append((begin, end - begin, packet['data_hash']))
        # FFprobe prints six decimal places, and the track counts in whole ticks.
        near = max(Fraction(1, timing['rate']), Fraction(2, 1_000_000))
        if len(theirs) != len(planned) or any(
                packet['data_hash'] != digest or abs(Fraction(packet['pts_time']) - start) > near
                or abs(Fraction(packet.get('duration_time', '0')) - length) > 2 * near
                for packet, (start, length, digest) in zip(theirs, planned)):
            raise ValueError('The subtitles are not where the pictures moved them')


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
    texts = set(plan['text'])
    text_streams = {numbers[position] for position in texts}

    def plain(packets):
        # Picture and sound times follow the new tables. Their packets must still be the same, in the same order.
        return sorted(((p['stream_index'], p['size'], p['data_hash'])
                       for p in packets if p['stream_index'] not in text_streams), key=lambda packet: packet[0])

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
    for position, tables in plan['video'].items():
        table = _table(written[position])
        offsets = ([value for count, value in _runs(table[b'ctts']) for _ in range(count)] if b'ctts' in table
                   else [0] * len(tables['offsets']))
        if (list(_runs(table[b'stts'])) != tables['stts'] or offsets != tables['offsets']
                or _timed(_children(written[position][b'mdia'])[b'mdhd'])[1] != tables['duration']):
            raise ValueError('The video times read back differently from the plan')
    pictures = set(plan['video'])
    if _unchanged_parts(old, retimed, texts, pictures) != _unchanged_parts(new, retimed, texts, pictures):
        raise ValueError('Writing the edits changed more of the movie index than intended')
    _check_decode_delay(new)
    _check_placement(new, sections)
    _check_text(before, after, plan, sections, old, new, ffprobe)
    # FFmpeg also lists packets it reads ahead and throws away, so only the ones it keeps are compared.
    presented = _packets(ffprobe, after, False)
    _check_shown(new, sections, stored, presented, numbers[_video(old)[0]])
    scale = _timed(dict(new)[b'mvhd'])[0]
    for position, handler, _ in _tracks(old):
        if position in texts:
            continue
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
