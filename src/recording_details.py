# Keep a recording's device, place, camera and date details when its tracks are copied to a new file.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""QuickTime-family files record details such as the camera, the lens, the location and the recording date.

They are held in metadata boxes on the whole file and on single tracks, and in the creation times.
For MOV, MP4 and M4A outputs the missing boxes and the times are put back after the copy. For other
outputs, what can be kept as text tags is checked, and everything else is named before the job runs.
"""
import hashlib
import json
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile

import library_metadata as library
import plain_copy

# File types that can hold these boxes.
QUICKTIME_FAMILY = {'.mov', '.mp4', '.m4v', '.m4a', '.m4b', '.qta', '.3gp', '.3g2'}
# Output types where details can be put back exactly.
EXACT_OUTPUTS = {'.mov', '.mp4', '.m4a', '.m4v'}
# Tags that describe the file's wrapping, not the recording.
WRAPPER_KEYS = {'major_brand', 'minor_version', 'compatible_brands', 'encoder'}
CREATED = 'file creation date'
# Tags written by a program about the file's own packaging. Losing them loses nothing about the recording.
PACKAGING_TAGS = WRAPPER_KEYS | {'handler_name', 'vendor_id', 'duration', 'language', 'bps', 'number_of_frames',
                                 'number_of_bytes', '_statistics_tags', '_statistics_writing_app',
                                 '_statistics_writing_date_utc', 'variant_bitrate', 'service_name',
                                 'service_provider'}
# Timed data tracks record things moment by moment. Known kinds, by part of their key name.
TIMED_NAMES = (('cinematic-audio', 'Audio Mix data'), ('detected-face', 'face detection data'),
               ('video-orientation', 'orientation changes'), ('live-photo', 'Live Photo data'),
               ('illuminance', 'light level data'), ('milli-lux', 'light level data'),
               ('segment-identifier', 'recording segment data'), ('location', 'location track'))
NAMES = {
    'com.apple.quicktime.location.ISO6709': 'location (GPS)',
    'com.apple.quicktime.location.accuracy.horizontal': 'location accuracy',
    'com.apple.quicktime.make': 'device maker',
    'com.apple.quicktime.model': 'device model',
    'com.apple.quicktime.software': 'device software version',
    'com.apple.quicktime.creationdate': 'recording date and time zone',
    'com.apple.quicktime.camera.lens_model': 'camera lens',
    'com.apple.quicktime.camera.focal_length.35mm_equivalent': 'focal length',
    'com.apple.VoiceMemos.tsrp': 'Voice Memos transcript',
    '©xyz': 'location (GPS)',
    'covr': 'cover pictures',
    '©nam': 'title',
    '©ART': 'artist',
    '©cmt': 'comment',
    '©day': 'release date',
    'hdvd': 'video quality tag',
    'stik': 'media kind',
}
# Free-form tags in an iTunes-style list share one box name, so each is known here by its own domain and name.
FREEFORM = '----:'


def applies(source):
    return Path(source).suffix.lower() in QUICKTIME_FAMILY


def checked(source):
    """QuickTime-family files, and the other inputs that are copied as they are (their text tags)."""
    return applies(source) or Path(source).suffix.lower() in plain_copy.OTHER_INPUTS


# User-data entries that are not about the recording: padding, streaming hints, a player's window and playback
# state, and the chapter list, which is checked as chapters. Everything else, including a camera maker's own
# entries, counts as a recording detail.
NOT_DETAILS = {b'free', b'skip', b'hnti', b'hinf', b'WLOC', b'LOOP', b'SelO', b'AllF', b'chpl'}


def _describes(kind):
    return kind != b'meta' and kind not in NOT_DETAILS


def _name(key):
    if key.startswith(FREEFORM):
        domain, name = key[len(FREEFORM):].split(':', 1)
        if name == library.COVER_DETAILS_LABEL:
            return 'cover picture names'
        return f'the custom tag “{name}” ({domain})'
    return NAMES.get(key, key)


# The name under which FFmpeg reports a detail as a text tag.
def _text_key(key):
    if key.startswith(FREEFORM):
        key = key[len(FREEFORM):].split(':', 1)[1]
    return key.lower()


def _listed(entries):
    """An iTunes-style list as {tag: value}, with every free-form tag under its own domain and name."""
    found = {}
    for kind, value in entries:
        key = kind.decode('latin1')
        if kind == b'----':
            parts = dict(library.atoms(value))
            key = FREEFORM + ':'.join(parts.get(part, b'')[4:].decode('utf-8', 'replace')
                                      for part in (b'mean', b'name'))
            # The same tag written twice counts as both values together.
            value = found.get(key, b'') + value
        found[key] = value
    return found


def _timed_name(keys):
    return next((name for part, name in TIMED_NAMES if part in keys), 'timed data (' + (keys or 'unnamed') + ')')


def _keyed(meta):
    """The key and value of every entry in a metadata box that lists its keys."""
    body = meta if meta[4:8] == b'hdlr' else meta[4:]
    boxes = dict(library.atoms(body))
    if b'keys' not in boxes or b'ilst' not in boxes:
        # An iTunes-style list: each child box is named by its tag.
        return _listed(library.atoms(boxes.get(b'ilst', b'')))
    names = [entry.decode('utf-8', 'replace') for _, entry in library.atoms(boxes[b'keys'][8:])]
    values = {}
    for number, value in library.atoms(boxes[b'ilst']):
        index = int.from_bytes(number, 'big') - 1
        if 0 <= index < len(names):
            values[names[index]] = value
    return values


def _recording_keys(meta):
    """Keys that say something about the recording, leaving out those about how the file was written."""
    # A keyed copy of the cover names is a leftover of copying that record as an ordinary tag.
    return {key: value for key, value in _keyed(meta).items()
            if key.lower() not in PACKAGING_TAGS | {'creation_time', '©too', library.COVER_DETAILS_LABEL.lower()}}


# Keys FFmpeg writes to repeat user-data entries.
DERIVED_KEYS = {name + suffix for name in ('make', 'model', 'location', 'software') for suffix in ('', '-eng')}


def _is_keyed(meta):
    body = meta if meta[4:8] == b'hdlr' else meta[4:]
    return b'keys' in dict(library.atoms(body))


def _movie(path):
    with Path(path).open('rb') as file:
        return library.mp4_movie_index(file)[2]


def _tracks(movie):
    """(handler, boxes) for every track, in file order."""
    result = []
    for key, value in movie:
        if key == b'trak':
            boxes = dict(library.atoms(value))
            result.append((dict(library.atoms(boxes[b'mdia']))[b'hdlr'][8:12], boxes))
    return result


def _created(header):
    return struct.unpack_from('>Q' if header[0] else '>I', header, 4)[0]


# QuickTime may record a Macintosh language number where MP4 records three letters.
MAC_LANGUAGES = {0: 'eng', 1: 'fra', 2: 'deu', 3: 'ita', 4: 'nld', 5: 'swe', 6: 'spa', 7: 'dan', 8: 'por', 9: 'nor',
                 11: 'jpn', 12: 'ara', 19: 'zho', 23: 'kor', 32: 'rus', 0x7FFF: 'und'}
SAME_LANGUAGE = {'fre': 'fra', 'ger': 'deu', 'dut': 'nld', 'chi': 'zho'}


def _language(packed):
    number = int.from_bytes(packed, 'big')
    if number < 0x400 or number == 0x7FFF:
        return MAC_LANGUAGES.get(number, str(number))
    letters = ''.join(chr(0x60 + (number >> shift & 31)) for shift in (10, 5, 0))
    return SAME_LANGUAGE.get(letters, letters)


def _timed_keys(boxes):
    table = dict(library.atoms(dict(library.atoms(dict(library.atoms(boxes[b'mdia']))[b'minf']))[b'stbl']))
    return ' '.join(sorted({match.decode() for match in
                            re.findall(rb'com\.apple\.[A-Za-z0-9._-]+', table.get(b'stsd', b''))}))


def _signature(boxes):
    """(handler, sample format, number of samples, language): enough to recognise a copied track."""
    media = dict(library.atoms(boxes[b'mdia']))
    table = dict(library.atoms(dict(library.atoms(media[b'minf']))[b'stbl']))
    sizes = table.get(b'stsz') or table.get(b'stz2')
    header = media[b'mdhd']
    language = header[32:34] if header[0] else header[20:22]
    return (media[b'hdlr'][8:12], table.get(b'stsd', b'')[12:16],
            sizes[8:12] if sizes else b'', _language(language))


def match_tracks(original, written):
    """For each written track, the source track it came from, or None when that cannot be told."""
    mine = [_signature(boxes) for _, boxes in written]
    theirs = [_signature(boxes) for _, boxes in original]
    result, used = [None] * len(mine), set()
    # The strongest agreement first: everything, then without the sample count, then without the language.
    for fields in ((0, 1, 2, 3), (0, 1, 2), (0, 1, 3), (0, 1)):
        for position, signature in enumerate(mine):
            if result[position] is not None:
                continue
            key = [signature[field] for field in fields]
            found = [n for n, other in enumerate(theirs) if n not in used and [other[f] for f in fields] == key]
            same = [n for n, other in enumerate(mine) if result[n] is None and [other[f] for f in fields] == key]
            # Only an unambiguous match counts, or identical tracks taken in order.
            if found and (len(found) == 1 and len(same) == 1 or len(fields) == 4 and len(found) == len(same)):
                result[position] = found[0]
                used.add(found[0])
    return result


def _track_details(boxes):
    if b'meta' not in boxes:
        return {}
    return {key: hashlib.sha256(value).hexdigest() for key, value in _keyed(boxes[b'meta']).items()}


def inventory(path, title=None, cover=None):
    """Every recording detail in a QuickTime file, as {(place, key): value digest}.

    A place is 'movie', 'timed' for a timed data track, or the position of a track.
    """
    movie = _movie(path)
    if title is not None:
        movie = library.retitled_movie(movie, title)
    if cover is not None:
        movie = library.movie_with_front_cover(movie, cover)
    found = {}
    top = dict(movie)
    digest = lambda value: hashlib.sha256(value).hexdigest()
    # A creation date of zero means none was recorded.
    if _created(top[b'mvhd']):
        found[('movie', CREATED)] = str(_created(top[b'mvhd']))
    if b'meta' in top:
        for key, value in _recording_keys(top[b'meta']).items():
            found[('movie', key)] = digest(value)
    for kind, value in library.atoms(top.get(b'udta', b'')):
        if kind == b'meta':
            for key, entry in _recording_keys(value).items():
                found.setdefault(('movie', key), digest(entry))
        elif _describes(kind):
            found[('movie', kind.decode('latin1'))] = digest(value)
    tracks = _tracks(movie)
    for position, (handler, boxes) in enumerate(tracks):
        if handler == b'meta':
            # Presence and kind are compared. Copies are checked piece by piece elsewhere.
            found[('timed', _timed_keys(boxes))] = 'present'
        for key, value in _track_details(boxes).items():
            found[(position, key)] = value
    return found


def program_tags(path):
    """The names a transport stream gives its channel, when it holds exactly one."""
    result = subprocess.run((_ffprobe(), '-v', 'error', '-show_entries', 'program_tags', '-of', 'json', str(path)),
                            capture_output=True, text=True, check=True)
    named = [program['tags'] for program in json.loads(result.stdout).get('programs', []) if program.get('tags')]
    return named[0] if len(named) == 1 else {}


def with_program_tags(command, source, extension):
    """The FFmpeg command, also writing the channel's names as tags of the new file."""
    tags = program_tags(source)
    extra = [option for key, value in tags.items() for option in ('-metadata', f'{key}={value}')]
    if extra and extension in EXACT_OUTPUTS:
        # Without this, MP4 and MOV silently drop tags they have no standard place for.
        extra += ['-movflags', '+use_metadata_tags']
    return [*command[:-1], *extra, *without_cover_record(source), command[-1]]


def text_tags(path):
    """Tags another kind of file reports, lower-cased: {name: {values}}."""
    result = subprocess.run((_ffprobe(), '-v', 'error', '-show_entries', 'format_tags:stream_tags:program_tags', '-of', 'json',
                             str(path)), capture_output=True, text=True, check=True)
    data = json.loads(result.stdout)
    tags = {}
    for group in [data.get('format', {})] + data.get('streams', []) + data.get('programs', []):
        for key, value in group.get('tags', {}).items():
            tags.setdefault(key.lower(), set()).add(value)
    return tags


# How to find FFprobe. The worker supplies its own search, so no caller has to set a path first.
_find_probe = [lambda: shutil.which('ffprobe') or '/opt/homebrew/bin/ffprobe']


def find_ffprobe_with(finder):
    _find_probe[0] = finder


def _ffprobe():
    return _find_probe[0]()


def _tag_losses(source, output):
    original, held = text_tags(source), text_tags(output)
    everywhere = set().union(*held.values()) if held else set()
    return sorted(key for key, values in original.items()
                  if key not in PACKAGING_TAGS and not values <= held.get(key, set()) and not values <= everywhere)


def all_names(source):
    """Every recording detail a file holds, by name."""
    if not applies(source):
        return sorted(key for key in text_tags(source) if key not in PACKAGING_TAGS)
    return sorted({_timed_name(key) if place == 'timed' else _name(key) for place, key in inventory(source)})


# Tag names that state the whole file's title.
TITLE_KEYS = {'title', 'titl', '©nam', 'com.apple.quicktime.title'}


def lost(source, output, title=None, cover=None):
    """Names of source details the output does not hold.

    `title` is a new title deliberately given to the output, so the earlier one is not counted as lost.
    `cover` is a picture deliberately put in place of the front cover of an MP4 or MOV output. Every
    other picture and its kept name must still be there.
    """
    if not applies(source):
        # Other files record details as text tags, such as a recorder's name and date.
        return _tag_losses(source, output)
    exact = Path(output).suffix.lower() in EXACT_OUTPUTS
    # Other outputs keep the source's own pictures, so a new front picture changes nothing there.
    wanted = inventory(source, title, cover if exact else None)
    if exact:
        held = inventory(output)
        original, written = _tracks(_movie(source)), _tracks(_movie(output))
        copies = {origin: position for position, origin in enumerate(match_tracks(original, written))
                  if origin is not None}
        names = set()
        for (place, key), value in wanted.items():
            if place == 'timed':
                if held.get((place, key)) != value:
                    names.add(_timed_name(key))
            elif held.get((copies.get(place) if isinstance(place, int) else place, key)) != value:
                names.add(_name(key))
    else:
        original, held = text_tags(source), text_tags(output)
        names = set()
        for place, key in wanted:
            if place == 'timed':
                names.add(_timed_name(key))
                continue
            if title is not None and place == 'movie' and key in TITLE_KEYS and title in held.get('title', set()):
                continue
            if key == CREATED:
                expected = original.get('creation_time')
                if expected and not expected & held.get('creation_time', set()):
                    names.add(CREATED)
                continue
            expected = original.get(_text_key(key))
            if place != 'movie' or not expected or not expected & held.get(_text_key(key), set()):
                names.add(_name(key))
    return sorted(names)


def _trial_losses(source, extension):
    """Copy the first second into the wanted format and see which tags are missing."""
    with tempfile.TemporaryDirectory(prefix='meedya-tags-') as folder:
        trial = Path(folder) / f'trial{extension}'
        maps = ('-map', '0:a') if extension in {'.m4a', '.mp3', '.ogg', '.flac'} else ('-map', '0:v?', '-map', '0:a?')
        command = [_ffprobe().replace('ffprobe', 'ffmpeg'), '-v', 'error', '-nostdin', '-i', str(source), *maps,
                   '-t', '1', '-c', 'copy', '-map_metadata', '0', str(trial)]
        result = subprocess.run(with_program_tags(command, source, extension), capture_output=True)
        return [] if result.returncode else _tag_losses(source, trial)


def _carried_with_audio(movie):
    """Timed data keys that macOS copies with spatial audio: those on tracks not tied to the picture."""
    tracks = _tracks(movie)
    if not any(handler == b'soun' and b'apac' in boxes[b'mdia'] for handler, boxes in tracks):
        return set()
    identities = {}
    for handler, boxes in tracks:
        head = boxes[b'tkhd']
        identities[struct.unpack_from('>I', head, 20 if head[0] == 1 else 12)[0]] = handler
    carried = set()
    for handler, boxes in tracks:
        if handler != b'meta':
            continue
        targets = [number for _, data in library.atoms(boxes.get(b'tref', b''))
                   for number, in struct.iter_unpack('>I', data)]
        if not any(identities.get(number) == b'vide' for number in targets):
            carried.add(_timed_keys(boxes))
    return carried


def cover_record(source):
    """The names and descriptions a source keeps beside its cover pictures, if they still match them."""
    if not applies(source):
        return []
    try:
        return library.mp4_cover_details(source)
    except (OSError, ValueError, KeyError, struct.error):
        return []


def without_cover_record(source):
    """FFmpeg options that stop the cover names being copied as an ordinary tag.

    The names are read from the record and written again in the form each output uses.
    """
    return ('-metadata', f'{library.COVER_DETAILS_LABEL}=') if cover_record(source) else ()


def cover_pictures(source):
    """The cover pictures of an MP4 or MOV file, in order."""
    if not applies(source):
        return []
    try:
        with Path(source).open('rb') as file:
            return library.mp4_pictures(library.inspect_mp4(file)[3])
    except (OSError, ValueError, KeyError, struct.error):
        return []


def cover_names(source):
    """The detail names that stand for cover pictures, and how many pictures there are.

    An MKV remux keeps those pictures, with their names, as attachments, so they are not lost there.
    """
    pictures = len(cover_pictures(source))
    if not pictures:
        return set(), 0
    names = {_name('covr')}
    if cover_record(source):
        names.add(_name(f'{FREEFORM}org.meedyasuite.metadata:{library.COVER_DETAILS_LABEL}'))
    return names, pictures


def expected_loss(source, extension, audio_only=False):
    """What an output of this type is expected to lose, so that it can be asked about beforehand."""
    if not applies(source):
        return _trial_losses(source, extension)
    exact = extension in EXACT_OUTPUTS
    if exact and not audio_only:
        return []
    original = {} if exact else text_tags(source)
    names = set()
    movie = _movie(source)
    tracks = _tracks(movie)
    carried = _carried_with_audio(movie) if exact and audio_only else set()
    for place, key in inventory(source):
        if place == 'timed':
            if not exact or audio_only and key not in carried:
                names.add(_timed_name(key))
            continue
        if key == CREATED:
            continue
        # Details on the picture track go when the picture goes. Other file types keep only whole-file text tags.
        if (audio_only and isinstance(place, int) and tracks[place][0] == b'vide'
                or not exact and (place != 'movie' or _text_key(key) not in original)):
            names.add(_name(key))
    if extension == '.mkv' and Path(source).suffix.lower() in plain_copy.FULL_INPUTS:
        names -= cover_names(source)[0]
    return sorted(names)


def _set_times(header, original):
    """Copy creation and modification times between two headers of the same kind."""
    created, modified = struct.unpack_from('>QQ' if original[0] else '>II', original, 4)
    if header[0]:
        return header[:4] + struct.pack('>QQ', created, modified) + header[20:]
    if max(created, modified) > 0xFFFFFFFF:
        return header
    return header[:4] + struct.pack('>II', created, modified) + header[12:]


def _shift_offsets(boxes, after, delta):
    """Move chunk offsets that point past a movie box whose size changed."""
    result = b''
    for key, value in library.atoms(boxes):
        if key in {b'trak', b'mdia', b'minf', b'stbl'}:
            value = _shift_offsets(value, after, delta)
        elif key in {b'stco', b'co64'}:
            form = '>I' if key == b'stco' else '>Q'
            count = struct.unpack_from('>I', value, 4)[0]
            size = struct.calcsize(form)
            entries = [struct.unpack_from(form, value, 8 + number * size)[0] for number in range(count)]
            value = value[:8] + b''.join(struct.pack(form, entry + delta if entry >= after else entry)
                                         for entry in entries)
        result += library.box(key, value)
    return result


def _better(theirs, mine):
    """Whether the source's keyed box should replace or join the output's: it holds something the output
    lacks or has rewritten, and replacing loses nothing the output added."""
    source_keys, output_keys = _recording_keys(theirs), _recording_keys(mine) if mine else {}
    return (any(output_keys.get(key) != value for key, value in source_keys.items())
            and set(output_keys) <= set(source_keys))


def _set_matrix(header, original):
    """Copy the exact picture placement between track headers that turn the picture the same way."""
    theirs, mine = (52 if value[0] else 40 for value in (original, header))
    wanted = original[theirs:theirs + 36]
    held = header[mine:mine + 36]
    # The first, second, fourth and fifth numbers turn and mirror; the seventh and eighth only move.
    turning = (0, 4, 12, 16)
    if len(wanted) != 36 or any(wanted[at:at + 4] != held[at:at + 4] for at in turning):
        return header
    return header[:mine] + wanted + header[mine + 36:]


def restore(source, output, title=None):
    """Put missing or rewritten detail boxes and the original times into a MOV, MP4 or M4A output.

    Nothing the output holds beyond the source is removed, so deliberate additions survive.
    """
    output = Path(output)
    if not applies(source) or output.suffix.lower() not in EXACT_OUTPUTS:
        return
    original = _movie(source)
    if title is not None:
        original = library.retitled_movie(original, title)
    if original == _movie(output):
        return
    original_top, original_tracks = dict(original), _tracks(original)
    with output.open('rb') as file:
        end = output.stat().st_size
        cursor, found = 0, None
        while cursor < end:
            file.seek(cursor)
            size, name = struct.unpack('>I4s', file.read(8))
            header = 8
            if size == 1:
                size, = struct.unpack('>Q', file.read(8))
                header = 16
            if size == 0:
                size = end - cursor
            if name == b'moov':
                found = cursor, size, header
            cursor += size
        if not found:
            raise RuntimeError('The output has no movie index.')
        start, length, header = found
        file.seek(start + header)
        movie = list(library.atoms(file.read(length - header)))
    positions = match_tracks(original_tracks, _tracks(movie))
    before = b''.join(library.box(key, value) for key, value in movie)
    rebuilt, track = [], 0
    for key, value in movie:
        if key == b'mvhd':
            value = _set_times(value, original_top[b'mvhd'])
        elif key == b'trak':
            origin = positions[track] if track < len(positions) else None
            track += 1
            if origin is not None:
                wanted = original_tracks[origin][1]
                children = []
                for kind, child in library.atoms(value):
                    if kind == b'tkhd':
                        child = _set_matrix(_set_times(child, wanted[b'tkhd']), wanted[b'tkhd'])
                    elif kind == b'mdia':
                        theirs = dict(library.atoms(wanted[b'mdia']))
                        child = b''.join(library.box(k, _set_times(v, theirs[b'mdhd']) if k == b'mdhd' else v)
                                         for k, v in library.atoms(child))
                    children.append((kind, child))
                present = dict(children)
                if b'meta' in wanted and _better(wanted[b'meta'], present.get(b'meta')):
                    children = [(kind, child) for kind, child in children if kind != b'meta']
                    children.append((b'meta', wanted[b'meta']))
                if b'udta' in wanted and b'udta' not in present:
                    children.append((b'udta', wanted[b'udta']))
                value = b''.join(library.box(kind, child) for kind, child in children)
        rebuilt.append((key, value))
    present = dict(rebuilt)
    # Keyed details sit on the movie or inside its user data. A reader mixes up two keyed boxes, so the
    # output ends with one: the source's, which keeps the original value types.
    theirs_meta = original_top.get(b'meta') or dict(library.atoms(original_top.get(b'udta', b''))).get(b'meta')
    if theirs_meta and _is_keyed(theirs_meta):
        theirs_meta = theirs_meta if theirs_meta[4:8] == b'hdlr' else theirs_meta[4:]
        inner = dict(library.atoms(present[b'udta'])).get(b'meta') if b'udta' in present else None
        mine = [box for box in (present.get(b'meta'), inner) if box and _is_keyed(box)]
        held = {}
        for found in reversed(mine):
            held.update(_recording_keys(found))
        wanted_keys = _recording_keys(theirs_meta)
        differs = any(held.get(key) != value for key, value in wanted_keys.items())
        # Replacing must lose nothing the output added. FFmpeg repeats a few user-data entries as keys, and a
        # copy that passes through MKV writes the source's own keys again in capitals.
        known = {key.lower() for key in wanted_keys} | DERIVED_KEYS
        extra = [key for key in held if key.lower() not in known]
        if differs and extra:
            # FFmpeg also reads the source's user-data entries as tags, under its own names for them.
            known |= set(text_tags(source))
            extra = [key for key in extra if key.lower() not in known]
        if differs and not extra:
            if inner and _is_keyed(inner):
                rebuilt = [(key, b''.join(library.box(kind, child) for kind, child in library.atoms(value)
                                          if kind != b'meta' or not _is_keyed(child)) if key == b'udta' else value)
                           for key, value in rebuilt]
            rebuilt = [(key, value) for key, value in rebuilt if not (key == b'meta' and _is_keyed(value))]
            rebuilt.append((b'meta', theirs_meta))
            present = dict(rebuilt)
    if b'udta' in original_top:
        theirs = [(kind, value) for kind, value in library.atoms(original_top[b'udta']) if _describes(kind)]
        mine = present.get(b'udta')
        held = {kind for kind, _ in library.atoms(mine)} if mine is not None else set()
        extra = b''.join(library.box(kind, value) for kind, value in theirs if kind not in held)
        if extra:
            if mine is None:
                rebuilt.append((b'udta', extra))
            else:
                rebuilt = [(key, value + extra if key == b'udta' else value) for key, value in rebuilt]
    body = b''.join(library.box(key, value) for key, value in rebuilt)
    # A file that already holds everything is not rewritten.
    if body == before:
        return
    delta = len(body) + 8 - length
    if delta and start + length < output.stat().st_size:
        body = _shift_offsets(body, start + length, delta)
    changed = library.box(b'moov', body)
    with output.open('r+b') as file:
        file.seek(start + length)
        # Media data after the index is moved in place, from a copy, so large files stay in step.
        tail = output.with_name(output.name + '.tail')
        with tail.open('wb') as spare:
            while block := file.read(8 << 20):
                spare.write(block)
        file.seek(start)
        file.write(changed)
        with tail.open('rb') as spare:
            while block := spare.read(8 << 20):
                file.write(block)
        file.truncate()
        tail.unlink()
