# Line up the sections of a joined MP4 or MOV with its pictures and sound.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""docs/plans/exact-starts.md 4.12 (#45, #65): only the movie index is rewritten.

Sound is never cut at a join. Each sound track plays as one run, with one edit that skips the first section's
start-up samples, and each section's pictures are placed where their own sound plays in that run. The picture
before a join is held until then, or ends early by less than its own length when the sound runs out first
(D-064). The video's decode times are rebuilt so that every video edit has the same
decode delay, which FFmpeg-based players need (E17 a). A sound track that runs longer than the pictures' layout
allows gets one edit per section instead, if it is AAC (4.10.5's planner). A section may also hide lead-in
pictures (D-040). Subtitle and chapter tracks get no edits: their sample times, and the chapter list some
players read, are moved with the pictures (4.5.3). No sample's data is changed, and a text sample that falls
wholly where nothing is shown leaves the table. Any other kind of track is refused. Times are whole ticks of the
file's own clocks.
"""
from collections import Counter
from fractions import Fraction
import json
import math
import os
import shutil
import struct
import subprocess

import library_metadata as library
from damaged_input import plain_damage

CONTAINERS = {b'trak', b'mdia', b'minf', b'stbl'}
# Subtitle and chapter tracks that can be re-timed: their handlers and the form of their samples.
TEXT_HANDLERS = {b'sbtl', b'text'}
TEXT_FORMATS = {b'tx3g', b'text'}
# The sample tables such a track may hold. Any other would need re-timing too.
TEXT_TABLES = {b'stsd', b'stts', b'stsz', b'stsc', b'stco', b'co64'}
LARGEST_32 = 0xFFFFFFFF
# The longest a section's last picture is held while sound runs on, beyond the section's own length (4.12).
HOLD_LIMIT = Fraction(1, 10)
# How far sound may be from its pictures before it counts as out of step.
IN_STEP = Fraction(1, 1000)


class LayoutError(ValueError):
    """A join whose sound cannot be placed in step. The message says why, in plain words."""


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


def sample_count(table):
    """How many samples a track's sample-size table lists, or None when it has no such table. Raises ValueError for
    a table too short for the number it gives.
    """
    if box := table.get(b'stsz'):
        uniform, count = struct.unpack_from('>II', box, 4)
        bits = 0 if uniform else 32
    elif box := table.get(b'stz2'):
        bits, count = box[7], struct.unpack_from('>I', box, 8)[0]
    else:
        return None
    if count * bits > 8 * (len(box) - 12):
        raise ValueError('The table of sample sizes is shorter than it says.')
    return count


def _check_counts(table, kinds=(b'stts', b'ctts')):
    """Raise ValueError unless each timing table covers as many samples as the size table lists. This is checked
    before any table is expanded, so that a damaged one cannot ask for billions of entries.
    """
    count = sample_count(table)
    for kind in kinds:
        if count is not None and kind in table and sum(number for number, _ in _runs(table[kind])) != count:
            raise ValueError('The video track timing tables disagree.')


@plain_damage('movie index of the file')
def sample_times(track):
    """[(display time, duration)] of every sample, in stored order and the media's own ticks."""
    table = _children(_children(_children(track[b'mdia'])[b'minf'])[b'stbl'])
    _check_counts(table)
    decode, times = 0, []
    for count, duration in _runs(table[b'stts']):
        for _ in range(count):
            times.append((decode, duration))
            decode += duration
    if b'ctts' in table:
        # Some writers store negative offsets in the unsigned form too, and FFmpeg reads both as signed.
        offsets = [value for count, value in _runs(b'\x01' + table[b'ctts'][1:]) for _ in range(count)]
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
    first picture. It may come as early as the first usable packet, since the picture before is held meanwhile
    (4.12). Returns (edits, rounding, lap): [(duration in ticks, media time or -1)], the largest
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
            first = max(math.ceil((usable - before) / frame), 0)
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

    sections holds (old start, new start, length, hidden) of each, in order, in seconds: old is where its first
    shown picture was, and hidden how long the pictures kept before that one lasted. A time where nothing is shown
    goes to the end of that range, which is where the next section starts: in the hidden pictures it is the start of
    their own section. A time within IN_STEP before a section's start is that start: chapters keep their own clock,
    and one that begins where a section does must not stay with the picture held before it.
    """
    def moved(time):
        for old, new, length, hidden in reversed(sections):
            if time >= old - hidden - IN_STEP:
                return new + max(min(time - old, length), 0)
        return sections[0][1]

    return moved


def text_samples(track):
    """[(decode time, duration, file offset, size, description number)] of every sample of a text track."""
    table = _table(track)
    if set(table) - TEXT_TABLES or b'stsz' not in table:
        raise ValueError('A subtitle or chapter track has sample tables that cannot be re-timed')
    sizes = table[b'stsz']
    uniform, count = struct.unpack_from('>II', sizes, 4)
    if sum(number for number, _ in _runs(table[b'stts'])) != count:
        raise ValueError('The tables of a subtitle or chapter track disagree')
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


def _clip_name(number, section):
    return f'clip {number}' + (f' ({section["name"]})' if section.get('name') else '')


def sound_label(codec):
    """A codec's name as the app's messages give it."""
    return {'ac3': 'AC-3', 'eac3': 'E-AC-3', 'truehd': 'TrueHD', 'opus': 'Opus', 'vorbis': 'Vorbis'}.get(
        codec, 'PCM' if str(codec).startswith('pcm_') else str(codec).upper().replace('_', ' '))


def sound_positions(sections, number):
    """For one sound track, [(first sample M, sample p that belongs with the first shown picture, first usable
    sample R)] of each section, counted over the track's packets as one run."""
    result, before = [], 0
    for section in sections:
        sound = section['sound'][number]
        result.append((before, before - sound['lead'] * sound['rate'],
                       before + (sound['frame'] if sound['cut'] else 0)))
        before += sound['packets'] * sound['frame']
    return result


def _sound_steps(sections, positions, k):
    """For each sound track, how far on from section k's first picture its own sound reaches the next section's."""
    return [(track[k + 1][1] - track[k][1]) / sections[k]['sound'][number]['rate']
            for number, track in enumerate(positions)]


def shown_for(sections):
    """How long each section's pictures must be shown, from the section facts alone: until the shortest sound track
    reaches the next section's sound, at most HOLD_LIMIT longer than the section; the last section its own length.
    Raises ValueError when that would leave a section's last picture unshown.
    """
    positions = [sound_positions(sections, number) for number in range(len(sections[0]['sound']))]
    lengths = []
    for k, section in enumerate(sections[:-1]):
        steps = _sound_steps(sections, positions, k)
        length = min(min(steps), section['length'] + HOLD_LIMIT) if steps else section['length']
        if length < section['length'] - max(section.get('last', Fraction(0)), IN_STEP):
            raise ValueError(f'Section {k + 1} would lose its last picture')
        lengths.append(length)
    return lengths + [sections[-1]['length']]


def section_starts(sections, scale):
    """Where each section's pictures start, placed where their own sound plays (4.12).

    sections holds, in order, {name, length, last, sound}: the seconds each lasts from its first shown picture,
    the seconds its last picture is shown and, for each sound track, {rate, packets, frame, lead, cut}. scale is
    the video's clock. Returns (starts, total): each section's start and the length of the video, in ticks. A
    section whose sound runs out less than one picture before its pictures do ends its last picture that much
    early (D-064). Raises LayoutError when a sound track would have a longer gap between two sections.
    """
    tracks = len(sections[0]['sound'])
    if any(len(section['sound']) != tracks for section in sections):
        raise ValueError('The file does not hold the expected sound tracks')
    positions = [sound_positions(sections, number) for number in range(tracks)]
    tick = Fraction(1, scale)
    exact = [Fraction(0)]
    for k, section in enumerate(sections[:-1]):
        length = section['length']
        steps = _sound_steps(sections, positions, k)
        short = length - min(steps) if steps else 0
        if short > tick:
            number = steps.index(min(steps))
            sound, later = section['sound'][number], sections[k + 1]['sound'][number]['lead']
            ends = Fraction(sound['packets'] * sound['frame'], sound['rate']) + sound['lead']
            if later > 0 and ends >= length - tick:
                raise LayoutError(f'the sound of {_clip_name(k + 2, sections[k + 1])} starts {_whole_ms(short)} ms '
                                  'after its pictures do')
            # The last picture can end early only while some of its time is left, so that it is still shown.
            last = section.get('last', Fraction(0))
            if short > last - IN_STEP:
                reason = f'the sound of {_clip_name(k + 1, section)} stops {_whole_ms(short)} ms before its pictures do'
                if later > 0:
                    # Part of the shortfall is the next section's own late start.
                    reason = (f'the sound of {_clip_name(k + 1, section)} stops {_whole_ms(length - ends)} ms before '
                              f'its pictures do and that of {_clip_name(k + 2, sections[k + 1])} starts '
                              f'{_whole_ms(later)} ms after its own')
                if last and later > 0:
                    reason += (f', {_whole_ms(short)} ms in all, longer than the last picture before the join is '
                               f'shown ({_whole_ms(last)} ms)')
                elif last:
                    reason += f', longer than its last picture is shown ({_whole_ms(last)} ms)'
                raise LayoutError(reason)
        exact.append(exact[-1] + (min(min(steps), length + HOLD_LIMIT) if steps else length))
    # Each start is rounded once, from the exact total, so that rounding cannot add up.
    starts = [round(time * scale) for time in exact]
    return starts, starts[-1] + round(sections[-1]['length'] * scale)


def sound_layout(sections, number, starts, total, scale):
    """The edits of one sound track against the sections' starts, as {edits, runs, overrun, rounding}.

    A track whose own run puts every section's sound where its pictures start gets one edit. Any other track runs
    past the pictures somewhere: AAC gets one edit per section, and overrun says by how much it runs past in all,
    in seconds. Any other codec is refused.
    """
    parts = [section['sound'][number] for section in sections]
    rates, frames = {part['rate'] for part in parts}, {part['frame'] for part in parts}
    if len(rates) != 1 or len(frames) != 1:
        raise ValueError('The sections hold sound of different rates or frame lengths')
    rate, frame = rates.pop(), frames.pop()
    positions = sound_positions(sections, number)
    held = sum(part['packets'] for part in parts) * frame
    first, usable = positions[0][1], positions[0][2]
    off = [(p - first) / rate - Fraction(start, scale) for (_, p, _), start in zip(positions, starts)]
    if all(abs(value) <= IN_STEP for value in off):
        media, opening = round(first), 0
        if media < usable:
            # The sound starts after the first picture: the one empty edit a track may have.
            opening, media = round((usable - first) / rate * scale), usable
        if not media < parts[0]['packets'] * frame:
            raise LayoutError(f'the sound of {_clip_name(1, sections[0])} holds nothing where its first picture is '
                              'shown')
        duration = min(total - opening, math.floor(Fraction(held - media, rate) * scale))
        if duration <= 0:
            raise LayoutError(f'the sound of {_clip_name(1, sections[0])} is too short to be lined up with its '
                              'pictures')
        return {'edits': ([(opening, -1)] if opening else []) + [(duration, media)], 'runs': True,
                'overrun': Fraction(0), 'rounding': Fraction(0)}
    codec = parts[0]['codec']
    if codec != 'aac':
        k = next(index for index, value in enumerate(off) if abs(value) > IN_STEP)
        words, side = ('runs', 'past') if off[k] > 0 else ('stops', 'before')
        before = sections[k - 1]
        # The pictures may have ended early because another track's sound stops first.
        early = off[k] > 0 and Fraction(starts[k] - starts[k - 1], scale) < before['length'] - IN_STEP
        cause = ' (which end early because another of its sound tracks stops first)' if early else ''
        raise LayoutError(f'the {sound_label(codec)} sound of {_clip_name(k, before)} {words} '
                          f'{_whole_ms(abs(off[k]))} ms {side} its pictures{cause}, which this app cannot yet line '
                          'up in MP4 or MOV')
    try:
        edits, rounding, _ = place_sound([dict(part, name=section.get('name'))
                                          for part, section in zip(parts, sections)], starts, total, scale, rate)
    except ValueError as error:
        raise LayoutError(str(error)) from error
    # How far its own run passes the pictures, added over the joins.
    overrun = sum((max((positions[k + 1][1] - positions[k][1]) / rate - Fraction(starts[k + 1] - starts[k], scale),
                       Fraction(0)) for k in range(len(sections) - 1)), Fraction(0))
    return {'edits': edits, 'runs': False, 'overrun': overrun, 'rounding': rounding}


def plan_join_edits(movie, sections):
    """Plan the sound-led layout of a joined file (4.12). movie is the list of boxes in moov.

    sections holds, in order, {name, pictures, lead_in, length, last, sound}: the number of video pictures, how many
    at the start stay hidden, the seconds the section lasts from its first shown picture, and for each sound
    track in movie order {codec, rate, packets, frame, lead, cut}. frame is the samples one packet holds (1 for
    PCM, where packets counts samples), lead is the seconds from the first shown picture to the section's first
    sound packet, and cut says that packet follows sound that was cut away.

    Subtitle and chapter tracks, and the chapter list in the movie's user data, are moved with the pictures.

    Returns {scale, total, starts (seconds), holds (seconds), edits, visible (video samples shown), video, timing,
    samples, aligned [(sound track, seconds it runs past)], rounding, text, sections (old start, new start, length
    and hidden time of each), pictures (the times of each section's shown pictures from its first), chapters (the new
    chapter list, or None)}.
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
    video_offset = _offset(video, movie_scale, scale)
    times = sample_times(video)
    if sum(section['pictures'] for section in sections) != len(times):
        raise ValueError('The file does not hold the expected number of video pictures')
    starts, total = section_starts(sections, scale)
    # A section's hold is negative where its last picture ends early.
    durations = [later - earlier for earlier, later in zip(starts, starts[1:] + [total])]
    shown, firsts, unseen, relative, first = [], [], [], [], 0
    for section, duration in zip(sections, durations):
        count, hidden = section['pictures'], section.get('lead_in', 0)
        part = times[first:first + count]
        if not 0 <= hidden < len(part):
            raise ValueError('A section has fewer pictures than its lead-in')
        begin = sorted(time for time, _ in part)[hidden]
        if begin < 0:
            raise ValueError('A section would start before the video does')
        visible = [first + number for number, (time, _) in enumerate(part) if time >= begin]
        if len(visible) != count - hidden or any(times[number][0] >= begin + duration for number in visible):
            raise ValueError('A section is shorter than its pictures')
        firsts.append(begin)
        unseen.append(Fraction(begin - min(time for time, _ in part), scale))
        relative.append(sorted(Fraction(times[number][0] - begin, scale) for number in visible))
        shown.extend(visible)
        first += count
    tables = decode_delay_tables(times, [(section['pictures'], begin, duration)
                                         for section, begin, duration in zip(sections, firsts, durations)])
    edits = []
    for duration, media in zip(durations, tables['media']):
        # Where the media carries straight on, the two are one edit.
        if edits and edits[-1][1] + edits[-1][0] == media:
            edits[-1] = edits[-1][0] + duration, edits[-1][1]
        else:
            edits.append((duration, media))
    plan = {'scale': scale, 'total': total, 'starts': [Fraction(start, scale) for start in starts],
            'holds': [Fraction(duration, scale) - section['length']
                      for section, duration in zip(sections[:-1], durations)],
            'edits': {position: edits}, 'visible': {position: shown}, 'video': {position: tables},
            'timing': {}, 'samples': {}, 'aligned': [], 'rounding': Fraction(0)}
    plan['sections'] = [(Fraction(begin, scale) - video_offset, Fraction(start, scale), Fraction(duration, scale),
                         hidden) for begin, start, duration, hidden in zip(firsts, starts, durations, unseen)]
    # When each shown picture of a section comes, counted from its first.
    plan['pictures'] = relative
    moved = visible_map(plan['sections'])
    plan['text'] = {other: retime_text_track(boxes, movie_scale, moved) for other, _, boxes in texts}
    lists = [_children(payload)[b'chpl'] for kind, payload in movie
             if kind == b'udta' and b'chpl' in _children(payload)]
    plan['chapters'] = retime_nero(lists[0], moved) if lists else None
    for number, (other, _, boxes) in enumerate(sounds):
        rate = _timed(_children(boxes[b'mdia'])[b'mdhd'])[0]
        parts = [section['sound'][number] for section in sections]
        if any(part['rate'] != rate for part in parts):
            raise ValueError('The sound track counts time at another rate than its samples')
        _offset(boxes, movie_scale, rate)
        counts = [part['packets'] for part in parts]
        if sum(count for count, _ in _runs(_table(boxes)[b'stts'])) != sum(counts):
            raise ValueError('The file does not hold the expected number of sound packets')
        laid = sound_layout(sections, number, starts, total, scale)
        frame = parts[0]['frame']
        plan['edits'][other] = laid['edits']
        plan['timing'][other] = [(sum(counts), frame)], sum(counts) * frame
        plan['samples'][other] = counts
        plan['rounding'] = max(plan['rounding'], laid['rounding'])
        if not laid['runs']:
            plan['aligned'].append((number, laid['overrun']))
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
               'packet=stream_index,size,data_hash,dts,pts,pts_time,duration,flags,pos:packet_side_data=skip_samples',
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
        if number < len(sections) and max(times) >= _written_starts(movie, sections)[number]:
            raise ValueError(f'The last picture of section {number} would not be shown before the next section')
        first += section['pictures']


def _check_sound(movie, sections):
    """Check 4: from the written tables alone, every section's sound plays where its pictures start.

    The pictures' starts are read from the written video tables, which must show each section for at least its own
    length and at most HOLD_LIMIT longer, or, where its sound runs out first, for exactly the time shown_for gives.
    """
    scale = _timed(dict(movie)[b'mvhd'])[0]
    _, video, video_scale = _video(movie)
    starts = _written_starts(movie, sections)
    # A source's times are not whole ticks of the written clock.
    near = Fraction(1, scale) + Fraction(1, video_scale)
    clock = sum((Fraction(duration, scale) for duration, _ in _edits(video)), Fraction(0))
    if any(len(section['sound']) != len(sections[0]['sound']) for section in sections):
        raise ValueError('The written file does not hold the expected sound tracks')
    for number, (section, wanted, start, end) in enumerate(
            zip(sections, shown_for(sections), starts, starts[1:] + [clock]), 1):
        # A section that ends early does so by exactly its sound's shortfall; any other is shown at least for its
        # own length and, before a join, held at most HOLD_LIMIT longer.
        hold = end - start - section['length']
        longest = HOLD_LIMIT if number < len(sections) else 0
        if (abs(end - start - wanted) > near if wanted < section['length'] - near
                else not -near <= hold <= longest + near):
            raise ValueError(f'Section {number} is not shown for the time its sound requires')
    sounds = [entry for entry in _tracks(movie) if entry[1] == b'soun']
    if any(len(section['sound']) != len(sounds) for section in sections):
        raise ValueError('The written file does not hold the expected sound tracks')
    for number, (_, _, boxes) in enumerate(sounds):
        rate = _timed(_children(boxes[b'mdia'])[b'mdhd'])[0]
        parts = [section['sound'][number] for section in sections]
        frame = parts[0]['frame']
        runs = list(_runs(_table(boxes)[b'stts']))
        held = sum(part['packets'] * part['frame'] for part in parts)
        if any(each != frame for _, each in runs) or sum(count for count, _ in runs) * frame != held:
            raise ValueError('The written sound samples do not each last one sound frame')
        played, at = [], Fraction(0)
        for duration, media in _edits(boxes):
            if duration <= 0:
                raise ValueError('A sound edit lasts no time')
            played.append((at, Fraction(duration, scale), media))
            at += Fraction(duration, scale)
        if played and played[0][2] == -1:
            played = played[1:]
        if not played or any(media == -1 for _, _, media in played):
            raise ValueError('A sound track has an empty edit inside it')
        one = len(played) == 1
        if not one and (len(played) != len(sections) or parts[0]['codec'] != 'aac'):
            raise ValueError('A sound track has neither one edit nor, for AAC, one edit for each section')
        positions = sound_positions(sections, number)
        for index, ((before, belongs, usable), start) in enumerate(zip(positions, starts)):
            begin, duration, media = played[0 if one else index]
            if not one:
                size = parts[index]['packets'] * frame
                if not (before <= media and media + duration * rate <= before + size):
                    raise ValueError(f'The sound edit of section {index + 1} plays another section’s sound')
                if index and (media - before) % frame:
                    raise ValueError(f'The sound edit of section {index + 1} does not start on a whole sound frame')
            if (not one or not index) and media < usable:
                raise ValueError(f'The sound edit of section {index + 1} starts before its sound can be used')
            # When the sample that belongs with the section's first picture is played.
            found = begin + (belongs - media) / rate - start
            if abs(found) > IN_STEP:
                raise ValueError(f'The sound of section {index + 1} would be {float(found * 1000):.1f} ms out of '
                                 'step')
        if at > clock:
            raise ValueError('The sound edits last longer than the video edits')
        # Shorter only where the last section's sound has run out, to within one movie tick.
        if at < clock and held - (played[-1][2] + played[-1][1] * rate) >= Fraction(rate, scale) + 1:
            raise ValueError('The sound edits end before the video although sound is left')


def _check_sound_groups(movie, sections):
    """Check 1, for AAC: the roll group, which players need to place the sound, covers every packet."""
    sounds = [entry for entry in _tracks(movie) if entry[1] == b'soun']
    for number, (_, _, boxes) in enumerate(sounds):
        if sections[0]['sound'][number].get('codec') != 'aac':
            continue
        covered = None
        for kind, value in library.atoms(_children(_children(boxes[b'mdia'])[b'minf'])[b'stbl']):
            if kind != b'sbgp' or value[4:8] != b'roll':
                continue
            at = 12 if value[0] == 1 else 8
            covered = 0
            for entry in range(struct.unpack_from('>I', value, at)[0]):
                count, group = struct.unpack_from('>II', value, at + 4 + 8 * entry)
                covered += count if group else 0
        if covered != sum(section['sound'][number]['packets'] for section in sections):
            raise ValueError('The AAC roll group does not cover every sound packet, so some players would play '
                             'the sound early')


def plain_export_lags(path, section):
    """How much later than its first picture each sound track plays in a file of one section that has no edits of
    this app's own, read from the file's tables. section holds {pictures, lead_in, sound}."""
    with open(path, 'rb') as file:
        _, _, movie = library.mp4_movie_index(file)
    movie_scale = _timed(dict(movie)[b'mvhd'])[0]
    tracks = _tracks(movie)
    pictures = [entry for entry in tracks if entry[1] == b'vide']
    sounds = [entry for entry in tracks if entry[1] == b'soun']
    if len(pictures) != 1 or len(section['sound']) != len(sounds):
        raise ValueError('The file does not hold the expected tracks')
    video = pictures[0][2]
    video_scale = _timed(_children(video[b'mdia'])[b'mdhd'])[0]
    times = sample_times(video)
    if section['pictures'] != len(times):
        raise ValueError('The file does not hold the expected number of video pictures')
    shown = sorted(time for time, _ in times)[section.get('lead_in', 0)]
    start = Fraction(shown, video_scale) - _offset(video, movie_scale, video_scale)
    return [-sound['lead'] - _offset(boxes, movie_scale, _timed(_children(boxes[b'mdia'])[b'mdhd'])[0]) - start
            for (_, _, boxes), sound in zip(sounds, section['sound'])]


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
    movie_scale_new = _timed(dict(new)[b'mvhd'])[0]
    video = next(entry for entry in _tracks(old) if entry[1] == b'vide')
    video_scale = _timed(_children(video[2][b'mdia'])[b'mdhd'])[0]
    video_offset = _offset(video[2], movie_scale, video_scale)
    # Worked out again here from the pictures of the file before and the edits written, not taken from the plan.
    times = sample_times(video[2])
    starts = _written_starts(new, sections)
    end = sum((Fraction(duration, movie_scale_new) for duration, _ in _edits(_video(new)[1])), Fraction(0))
    moves, first = [], 0
    for section, start, following in zip(sections, starts, starts[1:] + [end]):
        shown = sorted(time for time, _ in times[first:first + section['pictures']])
        media = shown[section.get('lead_in', 0)]
        moves.append((Fraction(media, video_scale) - video_offset, start, following - start,
                      Fraction(media - shown[0], video_scale)))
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


def _heard(packets):
    """The sound packets FFmpeg plays: those it does not mark as discarded, less any wholly inside the samples it
    says to skip at the start. For some codecs it marks a packet before the first edit only in that way."""
    kept = [packet for packet in packets if 'D' not in packet.get('flags', '')]
    skip = sum(item.get('skip_samples', 0) for item in kept[0].get('side_data_list', [])) if kept else 0
    first = 0
    while first < len(kept) and 0 < kept[first].get('duration', 0) <= skip:
        skip -= kept[first]['duration']
        first += 1
    return kept[first:]


def _edits_match(written, plan):
    return all(position in written and _edits(written[position]) == entries
               for position, entries in plan['edits'].items())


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
    if not _edits_match(written, plan):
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
    _check_sound_groups(new, sections)
    _check_decode_delay(new)
    _check_sound(new, sections)
    _check_text(before, after, plan, sections, old, new, ffprobe)
    # FFmpeg also lists packets it reads ahead and throws away, so only the ones it keeps are compared.
    presented = _packets(ffprobe, after, False)
    _check_shown(new, sections, stored, presented, numbers[_video(old)[0]])
    scale = _timed(dict(new)[b'mvhd'])[0]
    for position, handler, _ in _tracks(old):
        if position in texts:
            continue
        number = numbers[position]
        mine_shown = [p for p in presented if p['stream_index'] == number]
        shown = Counter(p['data_hash'] for p in (mine_shown if handler == b'vide' else _heard(mine_shown))
                        if 'D' not in p.get('flags', ''))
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


# Web-optimised ("fast start") files: the movie index in front of the media data (D-116, #225).
# A free box right behind the index is the reserve that a later edit may grow the index into.
RESERVE_VIDEO = 256 * 1024
RESERVE_SOUND = 16 * 1024


def _remap_offsets(body, mapper, widen=True, plain=False):
    """body with every chunk offset passed through mapper; a 32-bit table whose offsets no longer fit becomes 64-bit."""
    result = b''
    for key, value in library.atoms(body):
        if key in CONTAINERS:
            value = _remap_offsets(value, mapper, widen, plain)
        elif key in {b'stco', b'co64'}:
            form = 'I' if key == b'stco' else 'Q'
            count = struct.unpack_from('>I', value, 4)[0]
            entries = [mapper(entry) for entry in struct.unpack_from(f'>{count}{form}', value, 8)]
            if plain:
                key, form = b'stco', 'I'
            elif key == b'stco' and widen and any(entry > LARGEST_32 for entry in entries):
                key, form = b'co64', 'Q'
            value = value[:8] + struct.pack(f'>{count}{form}', *entries)
        result += library.box(key, value)
    return result


def _top_boxes(file):
    return list(library.find_boxes(file, 0, file.seek(0, 2)))


def _web_optimised(boxes, reserve):
    """True when the index is in front of the media data, a free box of at least reserve follows it, and no other
    empty box (such as an old index an in-place edit left behind) sits in front of the media data."""
    kinds = [item[0] for item in boxes]
    index_at, first_data = kinds.index(b'moov'), kinds.index(b'mdat')
    if index_at > first_data:
        return False
    if any(kind in {b'free', b'skip'} for number, kind in enumerate(kinds[:first_data]) if number != index_at + 1):
        return False
    following = boxes[index_at + 1][2] if index_at + 1 < len(boxes) and kinds[index_at + 1] == b'free' else 0
    return following >= reserve


def already_web_optimised(path, reserve):
    with open(path, 'rb') as file:
        boxes = _top_boxes(file)
    kinds = [item[0] for item in boxes]
    if kinds.count(b'moov') != 1 or b'mdat' not in kinds:
        return False
    return _web_optimised(boxes, reserve)


def reserve_after_index(path):
    """The bytes of a free box right behind the movie index, 0 when there is none (or the index is not first)."""
    with open(path, 'rb') as file:
        boxes = _top_boxes(file)
    for number, (kind, _, _, _) in enumerate(boxes):
        if kind == b'moov':
            if number + 1 < len(boxes) and boxes[number + 1][0] == b'free':
                return boxes[number + 1][2]
            return 0
    return 0


def has_video(movie):
    for kind, payload in movie:
        if kind == b'trak':
            for name, value in library.atoms(dict(library.atoms(payload))[b'mdia']):
                if name == b'hdlr' and value[8:12] == b'vide':
                    return True
    return False


def reserve_for(path):
    """The reserve to leave: 256 KB for a file with video, 16 KB for sound only."""
    return RESERVE_VIDEO if has_video(read_movie(path) or []) else RESERVE_SOUND


def _digest_tracks(path):
    """For every track, its sample sizes and one digest of its sample bytes, read through the chunk offsets."""
    import hashlib
    movie = read_movie(path)
    result = []
    with open(path, 'rb') as file:
        for kind, payload in movie:
            if kind != b'trak':
                continue
            stbl = dict(library.atoms(dict(library.atoms(dict(library.atoms(payload))[b'mdia']))[b'minf']))[b'stbl']
            table = dict(library.atoms(stbl))
            if b'stz2' in table:
                raise ValueError('Compact sample sizes are not supported.')
            stsz = table[b'stsz']
            constant, count = struct.unpack_from('>II', stsz, 4)
            sizes = [constant] * count if constant else list(struct.unpack_from(f'>{count}I', stsz, 12))
            if b'co64' in table:
                chunks = struct.unpack_from(f'>{struct.unpack_from(">I", table[b"co64"], 4)[0]}Q', table[b'co64'], 8)
            else:
                chunks = struct.unpack_from(f'>{struct.unpack_from(">I", table[b"stco"], 4)[0]}I', table[b'stco'], 8)
            stsc = table[b'stsc']
            runs = [struct.unpack_from('>III', stsc, 8 + 12 * n) for n in range(struct.unpack_from('>I', stsc, 4)[0])]
            digest, sample = hashlib.sha256(), 0
            for number, offset in enumerate(chunks, 1):
                per = [r[1] for r in runs if r[0] <= number][-1]
                length = sum(sizes[sample:sample + per])
                sample += per
                file.seek(offset)
                data = file.read(length)
                if len(data) != length:
                    raise ValueError('A sample lies outside the file.')
                digest.update(data)
            if sample != len(sizes):
                raise ValueError('The sample tables disagree.')
            result.append((sizes, digest.hexdigest()))
    return result


def _plain_index(path):
    """The movie index with every chunk offset set to zero in a 32-bit table, so two files can be compared apart from
    where the data lies and how wide the offsets are."""
    movie = read_movie(path)
    return _remap_offsets(library.encode_boxes(movie), lambda entry: 0, plain=True)


def _walk_boxes(body, found, depth=0):
    """Collect (kind, payload) for the boxes make_fast_start must understand, looking inside the boxes that hold them."""
    for key, value in library.atoms(body):
        if key in {b'saio', b'iloc'}:
            found.append((key, value))
        elif key == b'dref':
            found.append((key, value))
        elif key in CONTAINERS | {b'dinf', b'edts', b'udta', b'meta', b'mvex'} and depth < 12:
            # A "meta" box is a full box in an MP4 (four bytes of version and flags first) and a plain one in QuickTime.
            inner = value[4:] if key == b'meta' and value[8:12] == b'hdlr' else value
            _walk_boxes(inner, found, depth + 1)


def _refuse_other_offsets(file, boxes, movie_body):
    """make_fast_start moves the media data and only rewrites the chunk offset tables. A file that also keeps offsets
    elsewhere (encryption sample information, item locations, data held in another file) would be left pointing at
    the wrong bytes, so it is refused and kept as it is."""
    found = []
    _walk_boxes(movie_body, found)
    for kind, start, size, header in boxes:
        if kind == b'meta':
            file.seek(start + header)
            payload = file.read(size - header)
            _walk_boxes(payload[4:] if payload[8:12] == b'hdlr' else payload, found)
    for kind, value in found:
        if kind == b'saio':
            raise ValueError('The file has encryption or sample information offsets, which moving the index would '
                             'leave wrong.')
        if kind == b'iloc':
            raise ValueError('The file has item locations (such as a still picture), which moving the index would '
                             'leave wrong.')
        count = struct.unpack_from('>I', value, 4)[0]
        for number, (entry, payload) in enumerate(library.atoms(value[8:])):
            if number >= count:
                break
            if not payload[3] & 1:
                raise ValueError('The file keeps some of its media data in another file, so it cannot be '
                                 'web-optimised.')


@plain_damage('movie index of the file')
def make_fast_start(source, target, reserve=RESERVE_VIDEO, update_progress=None):
    """Write target as source with the movie index in front of the media data, followed by a free box of at least
    reserve bytes. Returns False, writing nothing, when source already is fast start with that much reserve.

    Refuses fragmented files, files with more than one index and compressed indexes with a ValueError. The media
    bytes are copied unchanged; every chunk offset moves with them, and a 32-bit table whose offsets pass 4 GiB
    becomes a 64-bit one. The result is checked: fast start, the reserve there, every track's sample sizes and
    sample bytes equal, and the rest of the index (duration, tracks, chapters) equal."""
    reserve = max(0, int(reserve))
    if 0 < reserve < 8:
        reserve = 8
    with open(source, 'rb') as file:
        boxes = _top_boxes(file)
        kinds = [item[0] for item in boxes]
        if b'moof' in kinds or b'mfra' in kinds:
            raise ValueError('A fragmented file cannot be made web-optimised.')
        if kinds.count(b'moov') != 1:
            raise ValueError('Expected one movie index.')
        if b'mdat' not in kinds:
            raise ValueError('The file has no media data.')
        index_at = kinds.index(b'moov')
        first_data = kinds.index(b'mdat')
        _, moov_start, moov_size, moov_header = boxes[index_at]
        file.seek(moov_start + moov_header)
        body = file.read(moov_size - moov_header)
        if b'cmov' in dict(library.atoms(body)):
            raise ValueError('A compressed movie index cannot be made web-optimised.')
        _refuse_other_offsets(file, boxes, body)
        if _web_optimised(boxes, reserve):
            return False
        following = boxes[index_at + 1] if index_at + 1 < len(boxes) and boxes[index_at + 1][0] == b'free' else None
        # What stays in front of the media data, what is left out (the index, its own reserve and any other empty
        # box, such as the space an in-place edit left where an old index was), what follows.
        left_out = {index_at} | ({index_at + 1} if following else set())
        left_out |= {number for number, item in enumerate(boxes[:first_data]) if item[0] in {b'free', b'skip'}}
        head = [item for number, item in enumerate(boxes[:first_data]) if number not in left_out]
        tail = [item for number, item in enumerate(boxes) if number >= first_data and number not in left_out]
        head_size = sum(item[2] for item in head)
        free_box = library.box(b'free', bytes(reserve - 8)) if reserve else b''
        index_size = moov_size
        for _ in range(4):
            data_start = head_size + index_size + len(free_box)
            segments, cursor = [], data_start
            for _, start, size, _ in tail:
                segments.append((start, size, cursor))
                cursor += size
            kept = [(item[1], item[2], position) for item, position in zip(head, _positions(head))]

            def mapper(entry, places=kept + segments):
                for start, size, new in places:
                    if start <= entry < start + size:
                        return new + entry - start
                raise ValueError('A chunk offset points outside the file\'s boxes.')
            moov = library.box(b'moov', _remap_offsets(body, mapper))
            if len(moov) == index_size:
                break
            index_size = len(moov)
        else:
            raise ValueError('The new movie index would not settle in size.')
        total = sum(item[2] for item in boxes) - moov_size - (following[2] if following else 0) + len(moov) + len(free_box)
        written = 0
        with open(target, 'xb') as output:
            try:
                for _, start, size, _ in head:
                    file.seek(start)
                    output.write(file.read(size))
                    written += size
                output.write(moov + free_box)
                written += len(moov) + len(free_box)
                for _, start, size, _ in tail:
                    file.seek(start)
                    left = size
                    while left:
                        block = file.read(min(left, 8 << 20))
                        if not block:
                            raise ValueError('The file ended early.')
                        output.write(block)
                        left -= len(block)
                        written += len(block)
                        if update_progress:
                            update_progress(min(0.99, written / max(1, total)))
            except BaseException:
                output.close()
                os.unlink(target)
                raise
    try:
        _check_fast_start(source, target, reserve)
    except BaseException:
        os.unlink(target)
        raise
    if update_progress:
        update_progress(1.0)
    return True


def _positions(items):
    cursor, result = 0, []
    for item in items:
        result.append(cursor)
        cursor += item[2]
    return result


def _check_fast_start(source, target, reserve):
    if not library.movie_layout(target)['fast_start']:
        raise ValueError('The web-optimised file does not have its movie index in front.')
    if reserve_after_index(target) < reserve:
        raise ValueError('The web-optimised file lacks its reserve.')
    if _digest_tracks(source) != _digest_tracks(target):
        raise ValueError('The web-optimised file does not hold the same samples.')
    if _plain_index(source) != _plain_index(target):
        raise ValueError('The web-optimised file changed the movie index.')


# Files that hide pictures (docs/plans/hidden-pictures.md, #151).

# The playing speed an edit list entry gives when it is the normal one, as a 16.16 fixed point number.
NORMAL_SPEED = 0x10000
# What an ISO media file (MP4, M4V, MOV, 3GP, 3G2) may start with.
FIRST_BOXES = {b'ftyp', b'moov', b'mdat', b'wide', b'free', b'skip', b'pnot', b'uuid'}


@plain_damage('movie index of the file')
def edit_entries(track):
    """[(duration in movie ticks, media time, speed)] of a track, empty when it has no edit list."""
    elst = _children(track[b'edts']).get(b'elst') if track.get(b'edts') else None
    if not elst:
        return []
    form, size = ('>QqI', 20) if elst[0] == 1 else ('>IiI', 12)
    return [struct.unpack_from(form, elst, 8 + size * number)
            for number in range(struct.unpack_from('>I', elst, 4)[0])]


def read_movie(path):
    """The boxes of a file's movie index, or None for a file that is not MP4, M4V, MOV or the like."""
    with open(path, 'rb') as file:
        header = file.read(8)
        if len(header) < 8 or header[4:8] not in FIRST_BOXES:
            return None
        return library.mp4_movie_index(file)[2]


def _track_number(track):
    header = track[b'tkhd']
    return struct.unpack_from('>I', header, 20 if header[0] == 1 else 12)[0]


def _chapter_pictures(tracks):
    """The numbers of the tracks that hold chapter pictures or names, which are not video anybody watches."""
    result = set()
    for _, _, boxes in tracks:
        for kind, value in library.atoms(boxes.get(b'tref', b'')):
            if kind == b'chap':
                result.update(struct.unpack(f'>{len(value) // 4}I', value[:len(value) // 4 * 4]))
    return result


def _first_fragment_time(path, number, defaults):
    """The earliest display time, in media ticks, of a track's pictures in the first fragment that holds any, or
    None when that cannot be read. defaults holds the track's default sample duration from the movie index.
    """
    with open(path, 'rb') as file:
        for kind, offset, length, header in library.find_boxes(file, 0, file.seek(0, 2)):
            if kind != b'moof':
                continue
            file.seek(offset + header)
            for name, fragment in library.atoms(file.read(length - header)):
                if name != b'traf':
                    continue
                parts = list(library.atoms(fragment))
                boxes = dict(parts)
                head = boxes.get(b'tfhd', b'')
                if len(head) < 8 or struct.unpack_from('>I', head, 4)[0] != number:
                    continue
                flags = int.from_bytes(head[1:4], 'big')
                duration = defaults
                if flags & 0x8:
                    at = 8 + (8 if flags & 0x1 else 0) + (4 if flags & 0x2 else 0)
                    duration = struct.unpack_from('>I', head, at)[0]
                clock = 0
                if b'tfdt' in boxes:
                    box = boxes[b'tfdt']
                    clock = struct.unpack_from('>Q' if box[0] == 1 else '>I', box, 4)[0]
                earliest = None
                for inner, run in parts:
                    if inner != b'trun':
                        continue
                    flags = int.from_bytes(run[1:4], 'big')
                    count = struct.unpack_from('>I', run, 4)[0]
                    at = 8 + (4 if flags & 0x1 else 0) + (4 if flags & 0x4 else 0)
                    for _ in range(count):
                        length_here = duration
                        if flags & 0x100:
                            length_here = struct.unpack_from('>I', run, at)[0]
                            at += 4
                        at += (4 if flags & 0x200 else 0) + (4 if flags & 0x400 else 0)
                        shift = 0
                        if flags & 0x800:
                            shift = struct.unpack_from('>i', run, at)[0]
                            at += 4
                        time = clock + shift
                        earliest = time if earliest is None else min(earliest, time)
                        clock += length_here
                if earliest is not None:
                    return earliest
    return None


def _fragments_hide(path, movie, number, entries, movie_scale):
    """Whether a fragmented file's edit list does more than play the whole track once. Its movie index does not
    list the pictures, so anything else counts as hiding some, because the app cannot tell.
    """
    real = [entry for entry in entries if entry[1] != -1]
    if not entries:
        return False
    if len(real) != 1:
        return True
    duration, media, _ = real[0]
    extends = dict(library.atoms(dict(movie)[b'mvex']))
    if duration:
        # A length is only the whole track when it reaches the length the file declares for itself.
        whole = extends.get(b'mehd')
        if not whole:
            return True
        declared = struct.unpack_from('>Q' if whole[0] == 1 else '>I', whole, 4)[0]
        if duration + sum(each[0] for each in entries if each[1] == -1) + movie_scale // 1000 + 1 < declared:
            return True
    default = next((struct.unpack_from('>I', value, 12)[0] for kind, value in library.atoms(dict(movie)[b'mvex'])
                    if kind == b'trex' and struct.unpack_from('>I', value, 4)[0] == number), 0)
    earliest = _first_fragment_time(path, number, default)
    return earliest is None or media > earliest


# The formats of a sample description for HEVC and for H.264 video.
HEVC_FORMATS = {b'hvc1', b'hev1', b'dvh1', b'dvhe'}
H264_FORMATS = {b'avc1', b'avc3', b'dva1', b'dvav'}
# HEVC picture types that nothing can decode when decoding starts at the keyframe they follow (RASL).
HEVC_SKIPPED_LEADING = {8, 9}
H264_RESTART = 5


def _sample_places(table, wanted):
    """{sample number: (place in the file, size)} of the wanted samples, counted from 0."""
    sizes = table[b'stsz']
    uniform = struct.unpack_from('>I', sizes, 4)[0]
    size = lambda number: uniform or struct.unpack_from('>I', sizes, 12 + 4 * number)[0]
    wide = b'co64' in table
    chunks = table[b'co64' if wide else b'stco']
    count = struct.unpack_from('>I', chunks, 4)[0]
    runs = [struct.unpack_from('>III', table[b'stsc'], 8 + 12 * number)
            for number in range(struct.unpack_from('>I', table[b'stsc'], 4)[0])]
    result, number, last = {}, 0, max(wanted)
    for position, (first, per_chunk, _) in enumerate(runs):
        following = runs[position + 1][0] if position + 1 < len(runs) else count + 1
        for chunk in range(first, following):
            place = struct.unpack_from('>Q' if wide else '>I', chunks, 8 + (8 if wide else 4) * (chunk - 1))[0]
            for _ in range(per_chunk):
                if number > last:
                    return result
                if number in wanted:
                    result[number] = place, size(number)
                place += size(number)
                number += 1
    return result


def _unit_types(data, length_size, kind):
    """The types of the units of one H.264 or HEVC sample, each of which follows its length."""
    at = 0
    while at + length_size < len(data):
        length = int.from_bytes(data[at:at + length_size], 'big')
        if length <= 0:
            return
        head = data[at + length_size]
        yield head & 0x1F if kind == 'h264' else head >> 1 & 0x3F
        at += length_size + length


# What an esds box calls MPEG-4 Part 2 video.
MPEG4_VISUAL = 0x20


def _object_type(esds):
    """The kind of stream an esds box describes, or None."""
    at = 4
    while at + 2 <= len(esds):
        tag = esds[at]
        at += 1
        # A descriptor's length takes one byte for each seven bits.
        while at < len(esds) - 1 and esds[at] & 0x80:
            at += 1
        at += 1
        if tag == 4:
            return esds[at] if at < len(esds) else None
        if tag != 3 or at + 3 > len(esds):
            return None
        flags = esds[at + 2]
        at += 3 + (2 if flags & 0x80 else 0)
        if flags & 0x40:
            at += 1 + esds[at]
        at += 2 if flags & 0x20 else 0
    return None


def _undecodable_leading(path, boxes, times):
    """The numbers of the pictures that are stored after the first stored picture, a keyframe, but shown before it,
    and that cannot be decoded because they need pictures from before that keyframe (an "open GOP" cut). No player
    shows them, whatever the edit list says. Empty when that cannot be told.
    """
    table = _table(boxes)
    listed = [table[kind] for kind in (b'stss', b'stps') if kind in table]
    syncs = {number - 1 for box in listed
             for number in struct.unpack_from(f'>{struct.unpack_from(">I", box, 4)[0]}I', box, 8)}
    if not times or b'stss' in table and 0 not in syncs:
        return set()
    following = min((number for number in syncs if number), default=len(times))
    leading = [number for number in range(1, following) if times[number][0] < times[0][0]]
    if not leading or b'stsz' not in table:
        return set()
    entry = table[b'stsd'][8:]
    form = entry[4:8]
    places = _sample_places(table, {0, *leading})
    with open(path, 'rb') as file:
        def sample(number):
            place, size = places[number]
            file.seek(place)
            return file.read(size)

        if form in HEVC_FORMATS or form in H264_FORMATS:
            kind = 'hevc' if form in HEVC_FORMATS else 'h264'
            # The visual sample description holds 78 bytes before its own boxes.
            setup = dict(library.atoms(entry[8 + 78:struct.unpack_from('>I', entry)[0]]))
            length_size = (setup[b'hvcC'][21] if kind == 'hevc' else setup[b'avcC'][4]) % 4 + 1
            if kind == 'h264':
                # Nothing after a restart picture (IDR) can need a picture from before it.
                if H264_RESTART in _unit_types(sample(0), length_size, kind):
                    return set()
                return set(leading)
            result = set()
            for number in leading:
                types = [unit for unit in _unit_types(sample(number), length_size, kind) if unit < 32]
                if types and all(unit in HEVC_SKIPPED_LEADING for unit in types):
                    result.add(number)
            return result
        # MPEG-2 and MPEG-4 Part 2 say in a group header whether the pictures before its first keyframe stand alone:
        # the header's start code, where the flags are after it, and the "closed" and "broken" bits.
        first = sample(0)
        headers = [(b'\x00\x00\x01\xb8', 7, 0x40, 0x20)]
        if form == b'mp4v':
            setup = dict(library.atoms(entry[8 + 78:struct.unpack_from('>I', entry)[0]]))
            if _object_type(setup.get(b'esds', b'')) == MPEG4_VISUAL:
                headers = [(b'\x00\x00\x01\xb3', 6, 0x20, 0x10)]
        for code, place, closed, broken in headers:
            at = first.find(code)
            if at >= 0 and len(first) > at + place:
                flags = first[at + place]
                return set(leading) if flags & broken or not flags & closed else set()
    return set()


@plain_damage('movie index of the file')
def hidden_pictures(path):
    """What each video track of an MP4, M4V, MOV, 3GP or 3G2 file keeps from view, read from its index alone.

    Returns, for each video track, {track (its number among the file's tracks), kind ('video'), pictures (stored),
    hidden (pictures that no edit shows at all, apart from leading pictures that nothing can decode), stretches (edits that play pictures), speed_change, unknown (a fragmented file whose
    hidden pictures cannot be counted), edits [(seconds, media time in seconds or -1, speed)]}. A file of another
    kind gives an empty list. Raises ValueError, KeyError, IndexError or struct.error for a damaged index.
    """
    movie = read_movie(path)
    if movie is None:
        return []
    movie_scale = _timed(dict(movie)[b'mvhd'])[0]
    tracks = _tracks(movie)
    chapters = _chapter_pictures(tracks)
    size = os.path.getsize(path)
    result = []
    for number, (_, handler, boxes) in enumerate(tracks):
        if handler != b'vide' or _track_number(boxes) in chapters:
            continue
        scale = _timed(_children(boxes[b'mdia'])[b'mdhd'])[0]
        if not movie_scale or not scale:
            raise ValueError('A clock in the movie index is zero.')
        count = sample_count(_table(boxes))
        if count is None or count > size:
            raise ValueError('The file cannot hold the number of pictures its index lists.')
        entries = edit_entries(boxes)
        real = [entry for entry in entries if entry[1] != -1]
        fragmented = b'mvex' in dict(movie)
        times = sample_times(boxes)
        unknown = False
        unshown = []
        if fragmented and _fragments_hide(path, movie, _track_number(boxes), entries, movie_scale):
            unknown = True
        if real:
            # In media ticks. A single edit without a length plays to the end.
            ranges = [(media, None if not duration and len(real) == 1 else
                       math.ceil(media + Fraction(duration * scale, movie_scale)))
                      for duration, media, _ in real]
            if fragmented:
                ranges = [(media, None) for media, _ in ranges]
            for picture, (time, length) in enumerate(times):
                last = time + max(length, 1)
                if not any(last > begin and (end is None or time < end) for begin, end in ranges):
                    unshown.append(picture)
        elif entries:
            # Only empty edits: nothing of the track is played.
            unshown = range(len(times))
        hidden = len(unshown)
        if real and hidden:
            try:
                hidden -= len(_undecodable_leading(path, boxes, times).intersection(unshown))
            except (ValueError, KeyError, IndexError, struct.error):
                # Their setup or places cannot be read, so they stay counted.
                pass
        result.append({
            'track': number, 'kind': 'video', 'pictures': len(times), 'hidden': hidden, 'stretches': len(real),
            'speed_change': any(rate != NORMAL_SPEED for _, _, rate in real), 'unknown': unknown,
            'edits': [(Fraction(duration, movie_scale), -1 if media == -1 else Fraction(media, scale), rate)
                      for duration, media, rate in entries]})
    return result


def hides(track):
    """Whether one entry of hidden_pictures is a track that keeps something from view."""
    return bool(track['hidden'] or track['stretches'] > 1 or track['speed_change'] or track['unknown'])


# What a track other than video holds, by its handler.
TRACK_KINDS = {b'soun': 'sound', b'sbtl': 'subtitle', b'text': 'subtitle', b'subt': 'subtitle', b'clcp': 'subtitle'}


@plain_damage('movie index of the file')
def uneven_tracks(path):
    """The tracks other than video whose edit lists play more than one stretch, or play at another speed (#160).

    FFmpeg's copy of such a track does not keep it as the file plays it. A single stretch at normal speed, with or
    without a wait before it, is not listed. Read from the movie index alone. Each entry is {track (its number among
    the file's tracks), kind ('sound', 'subtitle' or 'other'), stretches, speed_change, unknown (the file is
    fragmented), hidden (0), edits [(seconds, media time in seconds or -1, speed)]}. A file that is not MP4, M4V,
    MOV or the like gives an empty list. Raises ValueError, KeyError, IndexError or struct.error for a damaged index.
    """
    movie = read_movie(path)
    if movie is None:
        return []
    tracks = _tracks(movie)
    chapters = _chapter_pictures(tracks)
    result = []
    for number, (_, handler, boxes) in enumerate(tracks):
        if handler == b'vide' or _track_number(boxes) in chapters:
            continue
        entries = edit_entries(boxes)
        real = [entry for entry in entries if entry[1] != -1]
        speed = any(rate != NORMAL_SPEED for _, _, rate in real)
        if len(real) < 2 and not speed:
            continue
        movie_scale = _timed(dict(movie)[b'mvhd'])[0]
        scale = _timed(_children(boxes[b'mdia'])[b'mdhd'])[0]
        if not movie_scale or not scale:
            raise ValueError('A clock in the movie index is zero.')
        result.append({
            'track': number, 'kind': TRACK_KINDS.get(handler, 'other'), 'stretches': len(real),
            'speed_change': speed, 'unknown': b'mvex' in dict(movie), 'hidden': 0,
            'edits': [(Fraction(duration, movie_scale), -1 if media == -1 else Fraction(media, scale), rate)
                      for duration, media, rate in entries]})
    return result


def _same_timing(source, copy):
    """How many seconds later every sample of one track of the copy is than in the source. Raises ValueError when
    the two do not hold the same samples at the same times.
    """
    scales = [_timed(_children(boxes[b'mdia'])[b'mdhd'])[0] for boxes in (source, copy)]
    text = _is_text(_children(source[b'mdia'])[b'hdlr'][8:12], source)
    if all(b'ctts' not in _table(boxes) for boxes in (source, copy)):
        # Runs of equal lengths, since uncompressed sound holds one sample for each moment of it.
        # FFmpeg ends a subtitle track with an empty sample that lasts no time, beside any it already has.
        runs = [[(count, Fraction(length, scale)) for count, length in _merged(_runs(_table(boxes)[b'stts']))
                 if length or not text]
                for boxes, scale in zip((source, copy), scales)]
        if runs[0] == runs[1]:
            return Fraction(0)
        # A writer may give the last sample another length.
        def without_last(held):
            count, length = held[-1]
            return _merged(held[:-1] + [(count - 1, length)])
        if all(runs) and without_last(runs[0]) == without_last(runs[1]):
            return Fraction(0)
        raise ValueError('its samples are timed differently')
    old, new = (sample_times(boxes) for boxes in (source, copy))
    if len(old) != len(new) or not old:
        raise ValueError('it holds another number of samples')
    shift = Fraction(new[0][0], scales[1]) - Fraction(old[0][0], scales[0])
    for (time, length), (other, width) in zip(old, new):
        if (other * scales[0] - time * scales[1] != shift * scales[0] * scales[1]
                or width * scales[0] != length * scales[1] and (time, length) != old[-1]):
            raise ValueError('its samples are timed differently')
    return shift


def _long_header(kind, header):
    """An mvhd or tkhd in the form with 64-bit times, which a long duration needs."""
    if header[0] == 1:
        return header
    created, changed = struct.unpack_from('>II', header, 4)
    start = b'\x01' + header[1:4] + struct.pack('>QQ', created, changed)
    if kind == b'mvhd':
        scale, duration = struct.unpack_from('>II', header, 12)
        return start + struct.pack('>IQ', scale, duration) + header[20:]
    number, reserved, duration = struct.unpack_from('>III', header, 12)
    return start + struct.pack('>IIQ', number, reserved, duration) + header[24:]


def _full_edit_box(entries):
    body = b''.join(struct.pack('>QqI', *entry) for entry in entries)
    return library.box(b'edts', library.box(b'elst', bytes([1, 0, 0, 0]) + struct.pack('>I', len(entries)) + body))


def carried_movie(old, new, sources):
    """The copy's movie boxes with the source's edit lists. old and new are the two lists of movie boxes, and sources
    maps the number of a track in the copy to the number of the source track it copies.

    The movie takes the source's clock, so that every edit's length is carried exactly. A track that copies nothing,
    such as a chapter track, keeps its own edits, counted in that clock. Raises ValueError, in plain words, when an
    edit cannot be carried exactly.
    """
    scale = _timed(dict(old)[b'mvhd'])[0]
    previous = _timed(dict(new)[b'mvhd'])[0]
    originals, copies = _tracks(old), _tracks(new)
    planned = {}
    for number, (position, handler, boxes) in enumerate(copies):
        held = edit_entries(boxes)
        if number not in sources:
            if held:
                planned[position] = [(round(Fraction(duration * scale, previous)), media, rate)
                                     for duration, media, rate in held], None
            else:
                at, width = _track_duration_place(boxes[b'tkhd'])
                length = struct.unpack_from(width, boxes[b'tkhd'], at)[0]
                planned[position] = [], round(Fraction(length * scale, previous))
            continue
        _, kind, source = originals[sources[number]]
        if kind != handler:
            raise ValueError(f'track {number + 1} is of another kind than the one it copies')
        try:
            shift = _same_timing(source, boxes)
        except ValueError as error:
            raise ValueError(f'track {number + 1} could not be matched with the source, because {error}') from error
        clocks = [_timed(_children(each[b'mdia'])[b'mdhd'])[0] for each in (source, boxes)]
        entries = []
        for duration, media, rate in edit_entries(source):
            if media != -1:
                moved = (Fraction(media, clocks[0]) + shift) * clocks[1]
                if moved.denominator != 1 or moved < 0:
                    raise ValueError(f'an edit of track {number + 1} cannot be written exactly')
                media = int(moved)
            entries.append((duration, media, rate))
        if entries:
            planned[position] = entries, None
        else:
            at, width = _track_duration_place(source[b'tkhd'])
            planned[position] = [], struct.unpack_from(width, source[b'tkhd'], at)[0]
    lengths = {position: sum(entry[0] for entry in entries) if entries else length
               for position, (entries, length) in planned.items()}
    total = max(lengths.values())
    result = []
    for position, (kind, payload) in enumerate(new):
        if kind == b'mvhd':
            payload = _long_header(kind, payload)
            payload = payload[:20] + struct.pack('>IQ', scale, total) + payload[32:]
        elif kind == b'trak':
            rebuilt = []
            entries = planned[position][0]
            for name, value in library.atoms(payload):
                if name == b'edts':
                    continue
                if name == b'tkhd':
                    value = _long_header(name, value)
                    value = value[:28] + struct.pack('>Q', lengths[position]) + value[36:]
                rebuilt.append(library.box(name, value))
                if name == b'tkhd' and entries:
                    rebuilt.append(_full_edit_box(entries))
            payload = b''.join(rebuilt)
        result.append((kind, payload))
    return result


def carry_edits(source, destination, sources):
    """Write the source's edit lists into destination, a copy of its tracks made without them, in place.

    sources maps the number of a track in destination to the number of the source track it copies. The copy's movie
    index must be at its end, as FFmpeg writes it, so only the index is written again.
    """
    old = read_movie(source)
    if old is None:
        raise ValueError('The source has no movie index.')
    with open(destination, 'r+b') as file:
        offset, at_end, new = library.mp4_movie_index(file)
        if not at_end:
            raise ValueError('The copy\'s movie index is not at its end.')
        index = library.box(b'moov', library.encode_boxes(carried_movie(old, new, sources)))
        file.seek(offset)
        file.write(index)
        file.truncate()


def _stored(ffprobe, path):
    """{track number: [(size, hash)]} of every stored sample, read without the edit lists."""
    result = {}
    for packet in _packets(ffprobe, path, True):
        result.setdefault(packet['stream_index'], []).append((packet['size'], packet.get('data_hash')))
    return result


# The formats of a sample description for uncompressed sound.
PCM_FORMATS = {b'sowt', b'twos', b'in24', b'in32', b'fl32', b'fl64', b'lpcm', b'raw ', b'NONE', b'ipcm', b'fpcm',
               b'ulaw', b'alaw'}


def _track_bytes(ffmpeg, path, number):
    """A hash of all the stored bytes of one track, read without the edit lists."""
    command = [ffmpeg, '-v', 'error', '-nostdin', '-ignore_editlist', '1', '-i', str(path), '-map', f'0:{number}',
               '-c', 'copy', '-f', 'hash', '-hash', 'sha256', 'pipe:1']
    return subprocess.run(command, capture_output=True, text=True, check=True).stdout.strip()


def verify_carried(source, destination, sources, ffprobe, ffmpeg):
    """Raise unless every copied track holds the source's samples and plays the same stretches of them."""
    old, new = read_movie(source), read_movie(destination)
    originals, copies = _tracks(old), _tracks(new)
    scales = [_timed(dict(movie)[b'mvhd'])[0] for movie in (old, new)]
    held, written = _stored(ffprobe, source), _stored(ffprobe, destination)
    for number, origin in sources.items():
        if _is_text(originals[origin][1], originals[origin][2]):
            for samples in (held.get(origin, []), written.get(number, [])):
                # An empty subtitle sample holds two bytes. Those at the end only say that nothing follows.
                while samples and samples[-1][0] in ('2', 2):
                    samples.pop()
        if (originals[origin][1] == b'soun'
                and _table(originals[origin][2]).get(b'stsd', b'')[12:16] in PCM_FORMATS):
            same = bool(held.get(origin)) and (_track_bytes(ffmpeg, source, origin)
                                               == _track_bytes(ffmpeg, destination, number))
        else:
            same = bool(held.get(origin)) and held[origin] == written.get(number)
        if not same:
            raise ValueError(f'track {number + 1} does not hold the same stored samples as the source')
        boxes = originals[origin][2], copies[number][2]
        shift = _same_timing(*boxes)
        clocks = [_timed(_children(each[b'mdia'])[b'mdhd'])[0] for each in boxes]
        played = [[(Fraction(duration, scale), -1 if media == -1 else Fraction(media, clock) + moved, rate)
                   for duration, media, rate in edit_entries(each)]
                  for each, scale, clock, moved in zip(boxes, scales, clocks, (shift, 0))]
        if played[0] != played[1]:
            raise ValueError(f'the edit list of track {number + 1} differs from the source\'s')
