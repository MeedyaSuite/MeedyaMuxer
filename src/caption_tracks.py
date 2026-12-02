# Author standalone captions and edit positioned text and bitmap companions in staged files.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Reference: https://developer.apple.com/documentation/quicktime-file-format/track_reference_type_atom

"""Attach authored QuickTime caption samples without re-encoding the movie."""
from fractions import Fraction
from html import escape
from html.parser import HTMLParser
from itertools import groupby
from pathlib import Path
import re
import struct
import subprocess

from library_metadata import atoms, box, encode_boxes, find_boxes, mp4_track_header


# Parse reviewed cue text into runs with the attributes needed by caption exports.
class ReviewedCaption(HTMLParser):
    # Initialize parser state before receiving events from the input document.
    def __init__(self):
        super().__init__()
        self.stack = []
        self.lines = [[]]

    # Capture the start of a supported element and retain its attributes for subsequent text.
    def handle_starttag(self, tag, attrs):
        if tag in {'i', 'u', 'b', 'font'}:
            self.stack.append((tag, dict(attrs)))

    # Close the active formatting context so it does not leak into the next text span.
    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                del self.stack[index]
                break

    # Append the decoded text using the formatting context active at this position.
    def handle_data(self, data):
        for index, text in enumerate(data.split('\n')):
            if index:
                self.lines.append([])
            if text:
                style = dict(self.stack)
                color = style.get('font', {}).get('color')
                self.lines[-1].append({'text': text, 'italic': 'i' in style, 'underline': 'u' in style,
                                       'bold': 'b' in style, 'color': color})


def lrc_subrip(source, limit_ms):
    """Render line cues and enhanced timestamps as individually styled SubRip cues."""
    clock = r'(\d+):([0-5]\d)(?:[.:](\d{1,3}))?'
    line_stamp = re.compile(r'\[' + clock + r'\]')
    word_stamp = re.compile('<' + clock + '>')
    offset = 0
    lines = {}

    # Convert the captured timestamp components into a uniform millisecond clock.
    def milliseconds(match):
        minutes, seconds, fraction = match.groups()
        return (int(minutes) * 60 + int(seconds)) * 1000 + int((fraction or '').ljust(3, '0'))

    for number, line in enumerate(Path(source).read_text(encoding='utf-8-sig').splitlines(), 1):
        line = line.strip()
        delay = re.fullmatch(r'\[offset:\s*([+-]?\d+)\]', line, re.I)
        if delay:
            # Positive LRC offsets bring lyrics forward, matching FFmpeg's LRC demuxer.
            offset = int(delay[1])
            continue
        starts = []
        while stamp := line_stamp.match(line):
            starts.append(milliseconds(stamp))
            line = line[stamp.end():].lstrip()
        if not starts:
            continue
        stamps = list(word_stamp.finditer(line))
        words = [(0, line[:stamps[0].start()] if stamps else line)]
        for index, stamp in enumerate(stamps):
            tail_end = stamps[index + 1].start() if index + 1 < len(stamps) else len(line)
            words.append((milliseconds(stamp) - starts[0], line[stamp.end():tail_end]))
        if any(left[0] > right[0] for left, right in zip(words, words[1:])):
            raise ValueError(f'LRC line {number} has out-of-order word timestamps.')
        for start in starts:
            entries = lines.setdefault(start, [])
            if words not in entries:
                entries.append(words)

    # Normalize timestamp values for this pass so arithmetic uses consistent units.
    def timestamp(value):
        seconds, millis = divmod(value, 1000)
        minutes, seconds = divmod(seconds, 60)
        hours, minutes = divmod(minutes, 60)
        return f'{hours:02}:{minutes:02}:{seconds:02},{millis:03}'

    cues = []
    times = sorted(lines)
    for index, time in enumerate(times):
        start = time - offset
        end = min(limit_ms, times[index + 1] - offset if index + 1 < len(times) else start + 3000)
        if end <= max(0, start):
            continue
        entries = [words for words in lines[time] if any(word.strip() for _, word in words)]
        if not entries:
            continue
        changes = sorted({max(0, start), end} | {start + stamp for words in entries for stamp, _ in words
                                                  if max(0, start) < start + stamp < end})
        for left, right in zip(changes, changes[1:]):
            rendered = []
            for words in entries:
                enhanced = len(words) > 1
                active = max(i for i, (stamp, _) in enumerate(words) if start + stamp <= left)
                text = []
                for i, (_, word) in enumerate(words):
                    word = escape(word, quote=False)
                    if enhanced and active == i and word.strip():
                        leading = len(word) - len(word.lstrip())
                        trailing = len(word.rstrip())
                        word = word[:leading] + '<b>' + word[leading:trailing] + '</b>' + word[trailing:]
                    text.append(word)
                rendered.append(''.join(text).strip())
            cues.append(f'{len(cues) + 1}\n{timestamp(left)} --> {timestamp(right)}\n' + '\n'.join(rendered))
    if not cues:
        raise ValueError('The LRC file has no lyric cues within the media duration.')
    return '\n\n'.join(cues) + '\n'


def reframe_pgs(source, crop):
    """Yield SUP display sets translated to a different canvas without changing their images."""
    left, top, right, bottom = crop
    objects = {}
    with Path(source).open('rb') as file:
        display = []
        saw_display = False
        while header := file.read(13):
            if len(header) != 13 or header[:2] != b'PG':
                raise ValueError('Invalid PGS segment header.')
            size = int.from_bytes(header[11:], 'big')
            data = file.read(size)
            if len(data) != size:
                raise ValueError('Truncated PGS segment.')
            kind = header[10]
            display.append((header, data))
            if kind != 0x80:
                continue
            compositions = [data for header, data in display if header[10] == 0x16]
            if len(compositions) != 1 or len(compositions[0]) < 11:
                raise ValueError('Expected one composition per PGS display set.')
            composition = compositions[0]
            if composition[7] & 0x80:
                objects.clear()
            width, height = struct.unpack_from('>HH', composition)
            width, height = width - left - right, height - top - bottom
            if not (0 < width <= 65535 and 0 < height <= 65535):
                raise ValueError('The crop leaves no valid PGS canvas.')
            for segment, object_data in display:
                if segment[10] == 0x15 and len(object_data) >= 4 and object_data[3] & 0x80:
                    if len(object_data) < 11:
                        raise ValueError('Truncated PGS bitmap dimensions.')
                    object_id, = struct.unpack_from('>H', object_data)
                    objects[object_id] = struct.unpack_from('>HH', object_data, 7)

            # Translate the bitmap position and reject any rectangle that crosses the new canvas.
            def translate(x, y, w, h):
                x, y = x - left, y - top
                if not (0 <= x < x + w <= width and 0 <= y < y + h <= height):
                    raise ValueError('A PGS bitmap or window overlaps a cropped edge.')
                return x, y

            for segment, data in display:
                modified = bytearray(data)
                if segment[10] == 0x16:
                    struct.pack_into('>HH', modified, 0, width, height)
                    offset = 11
                    for _ in range(data[10]):
                        if offset + 8 > len(data):
                            raise ValueError('Truncated PGS composition object.')
                        object_id, _, flags, x, y = struct.unpack_from('>HBBHH', data, offset)
                        if object_id not in objects:
                            raise ValueError('A PGS composition refers to an unavailable bitmap.')
                        w, h = objects[object_id]
                        extra = 0
                        if flags & 0x80:
                            if offset + 16 > len(data):
                                raise ValueError('Truncated PGS bitmap crop.')
                            crop_x, crop_y, crop_w, crop_h = struct.unpack_from('>HHHH', data, offset + 8)
                            if not (0 < crop_w <= w - crop_x and 0 < crop_h <= h - crop_y):
                                raise ValueError('Invalid PGS bitmap crop.')
                            w, h = crop_w, crop_h
                            extra = 8
                        struct.pack_into('>HH', modified, offset + 4, *translate(x, y, w, h))
                        offset += 8 + extra
                    if offset != len(data):
                        raise ValueError('Unexpected data in a PGS composition.')
                elif segment[10] == 0x17:
                    if not data or len(data) != 1 + 9 * data[0]:
                        raise ValueError('Invalid PGS window list.')
                    for offset in range(2, len(data), 9):
                        x, y, w, h = struct.unpack_from('>HHHH', data, offset)
                        struct.pack_into('>HH', modified, offset, *translate(x, y, w, h))
                yield segment, modified
            display.clear()
            saw_display = True
        if not saw_display and not display:
            raise ValueError('The PGS stream contains no display sets.')
        if display:
            raise ValueError('A PGS display set is missing its end segment.')


# GStreamer reads a backslash in a file location as an escape, so such a path would be cut short and the tool's own
# message would be shown. Say it plainly first (R9).
def refuse_backslash(*paths):
    if any('\\' in str(path) for path in paths):
        raise ValueError('A file name with a backslash cannot be used for caption conversion.')


# Build temporary CEA donor tracks with the GStreamer pipeline for the selected formats.
def encode_srt(launcher, source, folder, frame_rate, formats=(708, 608)):
    refuse_backslash(source, folder)
    supported = {Fraction(rate) for rate in ('24000/1001', '24', '25', '30000/1001', '30',
                                              '50', '60000/1001', '60')}
    if frame_rate not in supported:
        raise ValueError('The source video frame rate is unsupported for CEA encoding.')
    rate = f'(fraction){frame_rate.numerator}/{frame_rate.denominator}'
    outputs = []
    for kind, raw, encoded in ((708, 'cc_data', 'cdp'), (608, 'raw', 's334-1a')):
        if kind not in formats:
            continue
        output = folder / f'cea-{kind}.mov'
        # qtmux needs a reference video track. Only the caption track is attached.
        command = [str(launcher), '-q', 'qtmux', 'name=m', 'movie-timescale=48000',
                   'trak-timescale=90000', '!', 'filesink', f'location={output}',
                   'videotestsrc', 'num-buffers=1', 'pattern=black', '!',
                   f'video/x-raw,width=64,height=64,framerate={rate}', '!', 'jpegenc',
                   '!', 'm.video_0', 'filesrc', f'location={source}', '!', 'subparse', '!',
                   f'tttocea{kind}', 'mode=pop-on']
        if kind == 708:
            command.extend(('service-number=1', 'cea608-channel=1'))
        else:
            command.append('origin-row=13')
        command.extend(('!', f'closedcaption/x-cea-{kind},format={raw},framerate={rate}',
                        '!', 'ccconverter', '!',
                        f'closedcaption/x-cea-{kind},format={encoded},framerate={rate}',
                        '!', 'm.caption_0'))
        result = subprocess.run(command, capture_output=True, text=True, timeout=600)
        if result.returncode or not output.is_file():
            raise RuntimeError(f'CEA-{kind} encoding failed. {result.stderr.strip()}')
        outputs.append(output)
    return outputs


# Read the unfragmented movie index and locate the donor media boxes.
def movie_index(file):
    boxes = list(find_boxes(file, 0, file.seek(0, 2)))
    movies = [entry for entry in boxes if entry[0] == b'moov']
    if len(movies) != 1 or any(entry[0] == b'moof' for entry in boxes):
        raise ValueError('Caption attachment requires a nonfragmented movie with one index.')
    _, offset, size, header = movies[0]
    file.seek(offset + header)
    return offset, list(atoms(file.read(size - header))), [entry for entry in boxes if entry[0] == b'mdat']


# Read the movie clock from the appropriate version of the header.
def scale(header):
    if header[0] not in (0, 1):
        raise ValueError('Unsupported movie header version.')
    return struct.unpack_from('>I', header, 20 if header[0] == 1 else 12)[0]


# Return the ordered caption track IDs referenced by each video track.
def linked_captions(movie):
    result = {}
    for kind, payload in movie:
        if kind != b'trak':
            continue
        track = list(atoms(payload))
        track_id, _ = mp4_track_header(track)
        refs = dict(atoms(dict(track).get(b'tref', b''))).get(b'clcp', b'')
        if refs:
            result[track_id] = [value for value, in struct.iter_unpack('>I', refs)]
    return result


# Convert edit durations between movie clocks without rewriting media timestamps.
def rescale_edits(payload, ratio):
    parts = list(atoms(payload))
    for index, (key, data) in enumerate(parts):
        if key != b'elst':
            continue
        if len(data) < 8 or data[0] not in (0, 1):
            raise ValueError('Invalid caption edit list header.')
        wide = data[0] == 1
        layout = '>Qq4s' if wide else '>Ii4s'
        count, = struct.unpack_from('>I', data, 4)
        if len(data) != 8 + count * struct.calcsize(layout):
            raise ValueError('Invalid caption edit list.')
        edits = [(round(duration * ratio), media_time, rate)
                 for duration, media_time, rate in struct.iter_unpack(layout, data[8:])]
        wide = wide or any(duration > 0xffffffff for duration, _, _ in edits)
        layout = '>Qq4s' if wide else '>Ii4s'
        parts[index] = key, bytes([int(wide)]) + data[1:8] + b''.join(
            struct.pack(layout, *edit) for edit in edits)
    return encode_boxes(parts)


# Update caption chunk addresses while preserving the rest of the sample table.
def relocate_chunks(payload, path, positions):
    children = list(atoms(payload))
    matched = False
    for index, (kind, data) in enumerate(children):
        if kind not in path[0]:
            continue
        if matched:
            raise ValueError('Ambiguous caption chunk table.')
        matched = True
        if len(path) > 1:
            children[index] = kind, relocate_chunks(data, path[1:], positions)
            continue
        entries = list(struct.iter_unpack('>Q' if kind == b'co64' else '>I', data[8:]))
        if int.from_bytes(data[4:8], 'big') != len(entries) or not entries:
            raise ValueError('Invalid caption chunk table.')
        if any(offset not in positions for offset, in entries):
            raise ValueError('Caption chunks must refer to the supplied file.')
        children[index] = b'co64', data[:8] + b''.join(
            struct.pack('>Q', positions[offset]) for offset, in entries)
    if not matched:
        raise ValueError('Missing caption chunk table.')
    return encode_boxes(children)


# Assign a destination track ID, alternate group and language to the donor header.
def author_track(track, new_id, ratio, positions, language, group, preserve=False):
    updated = []
    for key, data in atoms(track):
        if key == b'tkhd':
            header = bytearray(data)
            # Track enabled only on user selection, rather than at movie startup.
            if not preserve:
                header[3] &= ~1
            if header[0] not in (0, 1):
                raise ValueError('Unsupported caption track header version.')
            wide = header[0] == 1
            offset, fmt = (28, '>Q') if wide else (20, '>I')
            duration, = struct.unpack_from(fmt, header, offset)
            unknown = duration == ((1 << (64 if wide else 32)) - 1)
            if not unknown:
                duration = round(duration * ratio)
            if not wide and duration >= 0xffffffff and not unknown:
                created, modified = struct.unpack_from('>II', header, 4)
                header = bytearray(b'\x01' + header[1:4] + struct.pack('>QQ', created, modified)
                                   + header[12:20] + struct.pack('>Q', duration) + header[24:])
                wide, offset, fmt = True, 28, '>Q'
            struct.pack_into('>I', header, 20 if wide else 12, new_id)
            struct.pack_into('>H', header, 46 if wide else 34, group)
            struct.pack_into(fmt, header, offset, duration)
            data = bytes(header)
        elif key == b'edts':
            data = rescale_edits(data, ratio)
        elif key == b'mdia':
            data = relocate_chunks(data, ({b'minf'}, {b'stbl'}, {b'stco', b'co64'}), positions)
            if language:
                media = list(atoms(data))
                for index, (kind, contents) in enumerate(media):
                    if kind == b'mdhd':
                        header = bytearray(contents)
                        packed = sum((ord(letter) - 96) << (10 - 5 * i)
                                     for i, letter in enumerate(language))
                        struct.pack_into('>H', header, 32 if header[0] == 1 else 20, packed)
                        media[index] = kind, bytes(header)
                data = encode_boxes((kind, value) for kind, value in media if kind != b'elng')
        elif key == b'tref':
            raise ValueError('The supplied caption track references other tracks.')
        updated.append((key, data))
    return encode_boxes(updated)


# Expand sample-to-chunk runs into byte ranges needed when copying caption media.
def caption_chunks(track):
    table = track
    for key in (b'mdia', b'minf', b'stbl'):
        table = dict(atoms(table))[key]
    fields = dict(atoms(table))
    sizes = fields[b'stsz']
    fixed, count = struct.unpack_from('>II', sizes, 4)
    sizes = [fixed] * count if fixed else [entry[0] for entry in struct.iter_unpack('>I', sizes[12:])]
    offset_type = b'co64' if b'co64' in fields else b'stco'
    offsets = [value for value, in struct.iter_unpack('>Q' if offset_type == b'co64' else '>I',
                                                      fields[offset_type][8:])]
    table = fields[b'stsc']
    runs = list(struct.iter_unpack('>III', table[8:]))
    if (len(sizes) != count or not runs or runs[0][0] != 1 or len(set(offsets)) != len(offsets)
            or len(runs) != int.from_bytes(table[4:8], 'big')
            or len(offsets) != int.from_bytes(fields[offset_type][4:8], 'big')):
        raise ValueError('Invalid caption sample table.')
    index, run = 0, 0
    for position, offset in enumerate(offsets, 1):
        while run + 1 < len(runs) and runs[run + 1][0] <= position:
            run += 1
        samples = runs[run][1]
        if samples <= 0 or index + samples > count:
            raise ValueError('Invalid caption chunk length.')
        yield offset, sum(sizes[index:index + samples])
        index += samples
    if index != count:
        raise ValueError('The caption chunks do not account for all samples.')


def attach(path, donors, video_ids, subtitle_ids=(), preserved_links=None):
    """Add (movie path, track ID, language override) entries in selection order."""
    with Path(path).open('r+b') as destination:
        old_index, movie, _ = movie_index(destination)
        header = dict(movie)[b'mvhd']
        groups = dict(mp4_track_header(list(atoms(item))) for kind, item in movie if kind == b'trak')
        next_id = max(int.from_bytes(header[-4:], 'big'), max(groups, default=0) + 1)
        existing = {groups[track_id] for track_id in subtitle_ids if groups.get(track_id)}
        occupied = {group for track_id, group in groups.items() if track_id not in subtitle_ids}
        group = min(existing - occupied, default=0)
        if not group:
            group = next((value for value in range(1, 32768) if value not in groups.values()), None)
        if group is None:
            raise ValueError('No subtitle alternate group is available.')
        added = []
        donor_ids = {}
        destination.seek(0, 2)
        for source, track_id, language in donors:
            with Path(source).open('rb') as donor:
                _, donor_movie, media = movie_index(donor)
                tracks = [item for kind, item in donor_movie if kind == b'trak'
                          and mp4_track_header(list(atoms(item)))[0] == track_id]
                if len(tracks) != 1:
                    raise ValueError('The supplied caption track could not be identified.')
                ratio = Fraction(scale(header), scale(dict(donor_movie)[b'mvhd']))
                chunks = list(caption_chunks(tracks[0]))
                positions = {}
                length = sum(size for _, size in chunks)
                destination.write(struct.pack('>I4sQ', 1, b'mdat', length + 16))
                for offset, size in chunks:
                    if not any(start + head <= offset and offset + size <= start + total
                               for _, start, total, head in media):
                        raise ValueError('Caption chunks must stay inside the supplied media data.')
                    positions[offset] = destination.tell()
                    donor.seek(offset)
                    remaining = size
                    while remaining:
                        payload = donor.read(min(remaining, 1024 * 1024))
                        if not payload:
                            raise ValueError('The caption media data ended early.')
                        destination.write(payload)
                        remaining -= len(payload)
                added.append((next_id, author_track(tracks[0], next_id, ratio, positions, language,
                                                    group, preserve=preserved_links is not None)))
                donor_ids[track_id] = next_id
                next_id += 1
        references = b''.join(struct.pack('>I', track_id) for track_id, _ in added)
        updated = []
        for kind, data in movie:
            if kind == b'mvhd':
                data = header[:-4] + struct.pack('>I', next_id)
            elif kind == b'trak':
                items = list(atoms(data))
                track_id, _ = mp4_track_header(items)
                if track_id in video_ids:
                    if preserved_links is not None:
                        references = b''.join(struct.pack('>I', donor_ids[caption_id])
                                              for caption_id in preserved_links.get(track_id, []))
                        if not references:
                            updated.append((kind, data))
                            continue
                    refs = list(atoms(dict(items).get(b'tref', b'')))
                    current = dict(refs).get(b'clcp', b'')
                    refs = [(key, payload) for key, payload in refs if key != b'clcp']
                    refs.append((b'clcp', current + references))
                    items = [(key, payload) for key, payload in items if key != b'tref']
                    items.append((b'tref', encode_boxes(refs)))
                    data = encode_boxes(items)
            updated.append((kind, data))
        updated.extend((b'trak', track) for _, track in added)
        destination.write(box(b'moov', encode_boxes(updated)))
        destination.seek(old_index + 4)
        destination.write(b'free')
    return [track_id for track_id, _ in added]


# Split timed-text text bytes from optional modifier boxes.
def tx3g_layout(sample):
    if len(sample) < 2:
        raise ValueError('Truncated timed-text sample.')
    end = 2 + int.from_bytes(sample[:2], 'big')
    if end > len(sample):
        raise ValueError('Invalid timed-text sample text length.')
    return sample[:end], list(atoms(sample[end:]))


# Update style records for reviewed colored text ranges.
def apply_text_colors(text, boxes, colors, default_style):
    record = struct.Struct('>HHHBB4s')
    styles = next((data for key, data in boxes if key == b'styl'), b'\0\0')
    existing = list(record.iter_unpack(styles[2:]))
    if len(existing) != int.from_bytes(styles[:2], 'big') or len(text.decode('utf-8')) != len(colors):
        raise ValueError('Cannot match reviewed colours to the encoded subtitle characters.')
    values = [default_style] * len(colors)
    for start, end, font, face, size, rgba in existing:
        if not 0 <= start < end <= len(values):
            raise ValueError('Invalid timed-text style range.')
        values[start:end] = [(font, face, size, rgba)] * (end - start)
    for index, rgb in enumerate(colors):
        if rgb:
            font, face, size, rgba = values[index]
            values[index] = font, face, size, rgb + rgba[3:]
    runs, start = [], 0
    for value, group in groupby(values):
        end = start + sum(1 for _ in group)
        if value != default_style:
            runs.append(record.pack(start, end, *value))
        start = end
    return [(key, data) for key, data in boxes if key != b'styl'] + [
        (b'styl', len(runs).to_bytes(2, 'big') + b''.join(runs))]


# Apply positions and styles to timed-text payloads while recording offsets.
def position_samples(file, table, positions, destination_offset, positioned, default_box):
    entries = list(atoms(table))
    fields = dict(entries)
    descriptions = list(atoms(fields[b'stsd'][8:]))
    if (int.from_bytes(fields[b'stsd'][4:8], 'big') != 1 or len(descriptions) != 1
            or descriptions[0][0] != b'tx3g' or len(descriptions[0][1]) < 38):
        raise ValueError('Expected one tx3g subtitle sample description.')
    description = descriptions[0][1]
    default_style = struct.unpack_from('>HBB4s', description, 30)
    sizes = fields[b'stsz']
    fixed, count = struct.unpack_from('>II', sizes, 4)
    sizes = [fixed] * count if fixed else [size for size, in struct.iter_unpack('>I', sizes[12:])]
    offset_type = b'co64' if b'co64' in fields else b'stco'
    chunks = list(struct.iter_unpack('>Q' if offset_type == b'co64' else '>I', fields[offset_type][8:]))
    runs = list(struct.iter_unpack('>III', fields[b'stsc'][8:]))
    if (len(sizes) != count or not runs or runs[0][0] != 1 or
            len(chunks) != int.from_bytes(fields[offset_type][4:8], 'big') or
            len(runs) != int.from_bytes(fields[b'stsc'][4:8], 'big')):
        raise ValueError('Invalid timed-text sample table.')
    payload, updated_sizes, updated_chunks = bytearray(), [], []
    index, run = 0, 0
    remaining_positions = dict(positions)
    for chunk_index, (offset,) in enumerate(chunks, 1):
        while run + 1 < len(runs) and runs[run + 1][0] <= chunk_index:
            run += 1
        per_chunk = runs[run][1]
        if not per_chunk or index + per_chunk > count:
            raise ValueError('Invalid timed-text chunk size.')
        updated_chunks.append(destination_offset + len(payload))
        file.seek(offset)
        for size in sizes[index:index + per_chunk]:
            position = file.tell()
            sample = file.read(size)
            if len(sample) != size:
                raise ValueError('Timed-text sample could not be read.')
            if position in remaining_positions:
                text, boxes = tx3g_layout(sample)
                if len(text) <= 2:
                    raise ValueError('Expected a visible timed-text cue.')
                rectangle, colors = remaining_positions.pop(position)
                if colors:
                    boxes = apply_text_colors(text[2:], boxes, colors, default_style)
                if rectangle:
                    boxes = [(kind, data) for kind, data in boxes if kind != b'tbox']
                    boxes.append((b'tbox', struct.pack('>hhhh', *rectangle)))
                sample = text + encode_boxes(boxes)
            payload.extend(sample)
            updated_sizes.append(len(sample))
        index += per_chunk
    if remaining_positions or index != count:
        raise ValueError('Some subtitle cues could not be matched to their samples.')
    new_entries = []
    for kind, data in entries:
        if kind == b'stsd' and positioned:
            flags = int.from_bytes(description[8:12], 'big') | 0x20000000
            description = description[:8] + flags.to_bytes(4, 'big') + description[12:]
            if default_box:
                description = description[:18] + struct.pack('>hhhh', *default_box) + description[26:]
            data = data[:8] + box(b'tx3g', description)
        elif kind == b'stsz':
            data = data[:4] + struct.pack('>II', 0, count)
            data += b''.join(struct.pack('>I', size) for size in updated_sizes)
        elif kind == offset_type:
            kind = b'co64'
            data = data[:8] + b''.join(struct.pack('>Q', offset) for offset in updated_chunks)
        new_entries.append((kind, data))
    return encode_boxes(new_entries), payload


def position_timed_text(path, tracks):
    """Rewrite selected timed-text samples with per-cue text boxes."""
    with Path(path).open('r+b') as file:
        old_index, movie, _ = movie_index(file)
        end = file.seek(0, 2)
        payloads = []
        updated = []
        found = set()
        for kind, data in movie:
            if kind == b'trak':
                track = list(atoms(data))
                track_id, _ = mp4_track_header(track)
                if track_id in tracks:
                    found.add(track_id)
                    width, height, positions, default_box = tracks[track_id]
                    if width:
                        matrix = struct.pack('>9i', 1 << 16, 0, 0, 0, 1 << 16, 0, 0, 0, 1 << 30)
                        track = [(key, (value[:-44] + matrix if default_box else value[:-8])
                                  + struct.pack('>II', width << 16, height << 16)
                                  if key == b'tkhd' else value) for key, value in track]
                    media = list(atoms(dict(track)[b'mdia']))
                    info = list(atoms(dict(media)[b'minf']))
                    table, payload = position_samples(file, dict(info)[b'stbl'], positions,
                                                      end + 8 + sum(map(len, payloads)), bool(width), default_box)
                    payloads.append(payload)
                    info = [(key, table if key == b'stbl' else value) for key, value in info]
                    media = [(key, encode_boxes(info) if key == b'minf' else value) for key, value in media]
                    data = encode_boxes((key, encode_boxes(media) if key == b'mdia' else value)
                                        for key, value in track)
            updated.append((kind, data))
        if found != tracks.keys():
            raise ValueError('Could not match all positioned subtitle tracks.')
        file.seek(end)
        file.write(box(b'mdat', b''.join(payloads)))
        file.write(box(b'moov', encode_boxes(updated)))
        file.seek(old_index + 4)
        file.write(b'free')
