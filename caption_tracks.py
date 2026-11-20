"""Attach authored QuickTime caption samples without re-encoding the movie."""
from fractions import Fraction
from pathlib import Path
import struct
import subprocess

from library_metadata import atoms, box, encode_boxes, find_boxes, mp4_track_header


def encode_srt(launcher, source, folder, frame_rate):
    supported = {Fraction(rate) for rate in ('24000/1001', '24', '25', '30000/1001', '30',
                                              '50', '60000/1001', '60')}
    if frame_rate not in supported:
        raise ValueError('The source video frame rate is unsupported for CEA encoding.')
    rate = f'(fraction){frame_rate.numerator}/{frame_rate.denominator}'
    outputs = []
    for kind, raw, encoded in ((708, 'cc_data', 'cdp'), (608, 'raw', 's334-1a')):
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


def movie_index(file):
    boxes = list(find_boxes(file, 0, file.seek(0, 2)))
    movies = [entry for entry in boxes if entry[0] == b'moov']
    if len(movies) != 1 or any(entry[0] == b'moof' for entry in boxes):
        raise ValueError('Caption attachment requires a nonfragmented movie with one index.')
    _, offset, size, header = movies[0]
    file.seek(offset + header)
    return offset, list(atoms(file.read(size - header))), [entry for entry in boxes if entry[0] == b'mdat']


def scale(header):
    if header[0] not in (0, 1):
        raise ValueError('Unsupported movie header version.')
    return struct.unpack_from('>I', header, 20 if header[0] == 1 else 12)[0]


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


def rescale_edits(payload, ratio):
    parts = list(atoms(payload))
    for index, (key, data) in enumerate(parts):
        if key != b'elst':
            continue
        width = 8 if data[0] == 1 else 4
        length = 2 * width + 4
        count, = struct.unpack_from('>I', data, 4)
        if len(data) != 8 + count * length:
            raise ValueError('Invalid caption edit list.')
        updated = bytearray(data)
        for offset in range(8, len(data), length):
            value = int.from_bytes(data[offset:offset + width], 'big')
            updated[offset:offset + width] = round(value * ratio).to_bytes(width, 'big')
        parts[index] = key, bytes(updated)
    return encode_boxes(parts)


def relocate_chunks(payload, path, bounds, shift):
    children = list(atoms(payload))
    matched = False
    for index, (kind, data) in enumerate(children):
        if kind not in path[0]:
            continue
        if matched:
            raise ValueError('Ambiguous caption chunk table.')
        matched = True
        if len(path) > 1:
            children[index] = kind, relocate_chunks(data, path[1:], bounds, shift)
            continue
        entries = list(struct.iter_unpack('>Q' if kind == b'co64' else '>I', data[8:]))
        if int.from_bytes(data[4:8], 'big') != len(entries) or not entries:
            raise ValueError('Invalid caption chunk table.')
        if any(not bounds[0] <= offset < bounds[1] for offset, in entries):
            raise ValueError('Caption chunks must refer to the supplied file.')
        children[index] = b'co64', data[:8] + b''.join(
            struct.pack('>Q', offset + shift) for offset, in entries)
    if not matched:
        raise ValueError('Missing caption chunk table.')
    return encode_boxes(children)


def author_track(track, new_id, ratio, bounds, shift, language):
    updated = []
    for key, data in atoms(track):
        if key == b'tkhd':
            header = bytearray(data)
            # Track enabled only on user selection, rather than at movie startup.
            header[3] &= ~1
            wide = header[0] == 1
            struct.pack_into('>I', header, 20 if wide else 12, new_id)
            offset, fmt = (28, '>Q') if wide else (20, '>I')
            duration, = struct.unpack_from(fmt, header, offset)
            struct.pack_into(fmt, header, offset, round(duration * ratio))
            data = bytes(header)
        elif key == b'edts':
            data = rescale_edits(data, ratio)
        elif key == b'mdia':
            data = relocate_chunks(data, ({b'minf'}, {b'stbl'}, {b'stco', b'co64'}), bounds, shift)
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


def attach(path, donors, video_ids):
    """Add (movie path, track ID, language override) entries in selection order."""
    with Path(path).open('r+b') as destination:
        old_index, movie, _ = movie_index(destination)
        header = dict(movie)[b'mvhd']
        ids = [mp4_track_header(list(atoms(item)))[0] for kind, item in movie if kind == b'trak']
        next_id = max(int.from_bytes(header[-4:], 'big'), max(ids, default=0) + 1)
        added = []
        destination.seek(0, 2)
        for source, track_id, language in donors:
            with Path(source).open('rb') as donor:
                _, donor_movie, media = movie_index(donor)
                if len(media) != 1:
                    raise ValueError('A caption input must have one media data box.')
                _, offset, size, head = media[0]
                tracks = [item for kind, item in donor_movie if kind == b'trak'
                          and mp4_track_header(list(atoms(item)))[0] == track_id]
                if len(tracks) != 1:
                    raise ValueError('The supplied caption track could not be identified.')
                ratio = Fraction(scale(header), scale(dict(donor_movie)[b'mvhd']))
                shift = destination.tell() - offset
                added.append((next_id, author_track(tracks[0], next_id, ratio,
                                                    (offset + head, offset + size), shift, language)))
                donor.seek(offset)
                remaining = size
                while remaining:
                    payload = donor.read(min(remaining, 1024 * 1024))
                    if not payload:
                        raise ValueError('The caption media data ended early.')
                    destination.write(payload)
                    remaining -= len(payload)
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
