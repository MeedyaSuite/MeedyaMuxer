# Keep a recording's device, place, camera and date details when its tracks are copied to a new file.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""QuickTime-family files record details such as the camera, the lens, the location and the recording date.

They are held in metadata boxes on the whole file and on single tracks, and in the creation times.
For MOV, MP4 and M4A outputs the missing boxes and the times are put back after the copy. For other
outputs, what can be kept as text tags is checked, and everything else is named before the job runs.
"""
from collections import Counter
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
import re
import shutil
import secrets
import struct
import subprocess
import tempfile

import inventory as inventory_rules
import library_metadata as library
from damaged_input import plain_damage
import plain_copy

# File types that can hold these boxes.
QUICKTIME_FAMILY = {'.mov', '.mp4', '.m4v', '.m4a', '.m4b', '.qta', '.3gp', '.3g2'}
# Output types where details can be put back exactly.
EXACT_OUTPUTS = {'.mov', '.mp4', '.m4a', '.m4v'}
# Tags that describe the file's wrapping, not the recording.
WRAPPER_KEYS = {'major_brand', 'minor_version', 'compatible_brands', 'encoder'}
CREATED = 'file creation date'
# Marks a user-data entry whose name a tag in a metadata list already has.
USER_TEXT = 'udta:'
# Tags written by a program about the file's own packaging. Losing them loses nothing about the recording.
PACKAGING_TAGS = WRAPPER_KEYS | {'software', 'encoder', 'isft', 'encoded_by', 'purl', 'handler_name', 'vendor_id', 'duration', 'language', 'bps', 'number_of_frames',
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
    '©mak': 'device maker',
    '©mod': 'device model',
    '©swr': 'device software version',
    '©too': 'the program that wrote the file',
    '©alb': 'album',
    '©gen': 'genre',
    '©wrt': 'composer',
    '©cpy': 'copyright',
    'cprt': 'copyright',
    'desc': 'description',
    'ldes': 'long description',
    '©dir': 'director',
    '©prd': 'producer',
    '©inf': 'information',
    '©lyr': 'lyrics',
    'name': 'name',
    'titl': 'title',
    'auth': 'author',
    'perf': 'performer',
    'dscp': 'description',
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


def _readable(text):
    """Text that can be shown and passed on: control characters (such as a four-byte kind of zeros) are spelt out."""
    return ''.join(char if char.isprintable() else f'\\x{ord(char):02x}' for char in text)


def _name(key):
    key = key.removeprefix(USER_TEXT)
    if key.startswith(FREEFORM):
        domain, name = key[len(FREEFORM):].split(':', 1)
        if name == library.COVER_DETAILS_LABEL:
            return 'cover picture names'
        # An entry whose name is empty or only spaces is still shown, and says so (P19, #72).
        shown = _readable(name) if name.strip() else '(no name)'
        return f'the custom tag “{shown}” ({_readable(domain)})' if domain else f'the custom tag “{shown}”'
    return NAMES.get(key) or _readable(key)


# The name a person would use for a detail, by the key the inventory holds it under.
def detail_name(key):
    return _name(key)


# The name under which FFmpeg reports a detail as a text tag.
def _text_key(key):
    key = key.removeprefix(USER_TEXT)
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
            if (key.lower() not in PACKAGING_TAGS or (key.lower() == 'encoded_by' and not packaging_tag(key.lower(), value)))
            and key.lower() not in {'creation_time', '©too', library.COVER_DETAILS_LABEL.lower()}}


# Keys that name the file's own brand, which a copy must not take from its source.
FILE_BRAND_KEYS = {'major_brand', 'minor_version', 'compatible_brands'}
# Keys FFmpeg writes to repeat user-data entries.
DERIVED_KEYS = {name + suffix for name in ('make', 'model', 'location', 'software') for suffix in ('', '-eng')}


def _is_keyed(meta):
    body = meta if meta[4:8] == b'hdlr' else meta[4:]
    return b'keys' in dict(library.atoms(body))


def _own_box(movie):
    """The recording keys of the movie's own metadata box, as {key: value digest}.

    Apple software reads named camera tags only from this box. The same box inside the user data is not
    read by name, so the two places are not the same.
    """
    meta = dict(movie).get(b'meta')
    return {key: hashlib.sha256(value).hexdigest() for key, value in _recording_keys(meta).items()} if meta else {}


def _user_keyed(movie):
    """The metadata boxes with named keys inside the movie's user data."""
    return [value for kind, value in library.atoms(dict(movie).get(b'udta', b''))
            if kind == b'meta' and _is_keyed(value)]


def _key_entries(meta):
    """Each recording key of a keyed box, as {name: (its key box, its value)}."""
    parts = dict(library._meta_parts(meta)[1])
    keys = list(library.atoms(parts[b'keys'][8:]))
    values = dict(library.atoms(parts.get(b'ilst', b'')))
    wanted = _recording_keys(meta)
    return {name: (key, values[number.to_bytes(4, 'big')]) for number, key in enumerate(keys, 1)
            if (name := key[1].decode('utf-8', 'replace')) in wanted}


def _with_keys(meta, entries):
    """A keyed metadata box with further (key box, value) entries after its own."""
    if not entries:
        return meta
    prefix, children = library._meta_parts(meta)
    parts = dict(children)
    keys = list(library.atoms(parts[b'keys'][8:]))
    items = list(library.atoms(parts.get(b'ilst', b'')))
    for key, value in entries:
        keys.append(key)
        items.append((len(keys).to_bytes(4, 'big'), value))
    parts[b'keys'] = parts[b'keys'][:4] + len(keys).to_bytes(4, 'big') + library.encode_boxes(keys)
    parts[b'ilst'] = library.encode_boxes(items)
    if b'ilst' not in dict(children):
        children = [*children, (b'ilst', b'')]
    return prefix + library.encode_boxes((kind, parts[kind] if kind in (b'keys', b'ilst') else value)
                                         for kind, value in children)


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
# ISO 639-2 gives 20 languages two three-letter codes: the bibliographic one (what mkvmerge and Matroska write) and
# the terminologic one (what FFmpeg and MP4 write). This is the one list of them; remux_helper derives from it.
SAME_LANGUAGE = dict(zip(
    'alb arm baq bur chi cze dut fre geo ger gre ice mac mao may per rum slo tib wel'.split(),
    'sqi hye eus mya zho ces nld fra kat deu ell isl mkd mri msa fas ron slk bod cym'.split(),
))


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


def _intended(movie, title=None, cover=None, packaged=None):
    """The source's movie index with the changes a library package makes on purpose.

    `packaged` is (record, picture size and quality), as the package wrote them.
    """
    if packaged is not None:
        movie = library.movie_as_packaged(movie, *packaged, cover)
    if title is not None:
        movie = library.retitled_movie(movie, title)
    if cover is not None and packaged is None:
        movie = library.movie_with_front_cover(movie, cover)
    return movie


@plain_damage('movie index of the file')
def inventory(path, title=None, cover=None, packaged=None):
    """Every recording detail in a QuickTime file, as {(place, key): value digest}.

    A place is 'movie', 'timed' for a timed data track, or the position of a track.
    """
    movie = _intended(_movie(path), title, cover, packaged)
    found = {}
    top = dict(movie)
    digest = lambda value: hashlib.sha256(value).hexdigest()
    # A creation date of zero means none was recorded.
    if _created(top[b'mvhd']):
        found[('movie', CREATED)] = str(_created(top[b'mvhd']))
    if b'meta' in top:
        for key, value in _recording_keys(top[b'meta']).items():
            found[('movie', key)] = digest(value)
    user = list(library.atoms(top.get(b'udta', b'')))
    for kind, value in user:
        if kind == b'meta':
            for key, entry in _recording_keys(value).items():
                found.setdefault(('movie', key), digest(entry))
    for kind, value in user:
        if kind != b'meta' and _describes(kind):
            key = kind.decode('latin1')
            # A text entry of QuickTime's own may share its name with a tag in a list. Both are details.
            found[('movie', USER_TEXT + key if ('movie', key) in found else key)] = digest(value)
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


# A second date or time zone of the file's creation, which a creation date tag has no room for.
OTHER_DATES = 'quicktime_creation_time'


def instant(text):
    """The moment a date tag names, or the text itself when it is not a date."""
    try:
        when = datetime.fromisoformat(text.strip().replace('Z', '+00:00'))
    except ValueError:
        return text
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def _states_zone(text):
    """Whether a date names a time zone other than UTC, which writing it again as UTC would drop."""
    when = instant(text)
    return not isinstance(when, str) and bool(when.utcoffset())


def moments(value):
    """Every different moment in a creation date tag. FFmpeg joins the places a file states it with semicolons."""
    return {instant(part) for part in (value or '').split(';') if part}


def dates_kept(source, written, other=None):
    """Whether a copy states the same creation moments as its source, and every time zone it named."""
    held = ';'.join(value for value in (written, other) if value)
    return (bool(written) and moments(held) == moments(source)
            and all(part in held.split(';') for part in source.split(';') if _states_zone(part)))


def date_options(value):
    """FFmpeg options that write a creation date stated more than once as one date.

    Other outputs hold one. The same moment stated twice needs no second copy. A different moment, or a
    time zone, is kept under a name of its own.
    """
    parts = [part for part in (value or '').split(';') if part]
    if len(parts) < 2:
        return []
    first = parts[0]
    others = dict.fromkeys(part for part in parts[1:]
                           if part != first and (instant(part) != instant(first) or _states_zone(part)))
    options = ['-metadata', f'creation_time={first}']
    if others:
        options += ['-metadata', f'{OTHER_DATES}={";".join(others)}']
    return options


def creation_date_options(source, extension):
    if extension in EXACT_OUTPUTS or not applies(source):
        return []
    result = subprocess.run((_ffprobe(), '-v', 'error', '-show_entries', 'format_tags=creation_time', '-of', 'json',
                             str(source)), capture_output=True, text=True)
    if result.returncode:
        return []
    return date_options(json.loads(result.stdout).get('format', {}).get('tags', {}).get('creation_time'))


def guide_tags(source, held=None, service=None):
    """The details of the broadcast guide that the new file does not get another way: title, description, genre and
    date of the programme on at the start. Nothing the file already states is overwritten, and nothing the channel's
    own names already give is repeated (P34)."""
    import broadcast_guide
    try:
        found = broadcast_guide.read_file(source, service)
        stated = {key.lower() for key in text_tags(source, file_level=True)}
    except Exception:
        # Whatever is wrong with the guide, only the guide's tags are lost: the copy goes on (#181).
        return {}
    import broadcast_guide
    clean = {key: broadcast_guide.clean_text(value) if isinstance(value, str) else value
             for key, value in found.items()}
    return {key: value for key, value in clean.items()
            if value and key not in (held or {}) and key.lower() not in stated}


def with_program_tags(command, source, extension, tags=None):
    """The FFmpeg command, also writing the channel's names as tags of the new file."""
    tags = program_tags(source) if tags is None else tags
    extra = [option for key, value in tags.items() for option in ('-metadata', f'{key}={value}')]
    if extension in EXACT_OUTPUTS and (extra or has_keyed_tags(source)):
        # Without this, MP4 and MOV silently drop tags they have no standard place for, and a source's
        # keyed tags would be written a second time in another form, so that each value is read twice.
        extra += ['-movflags', '+use_metadata_tags']
        if applies(source):
            # The new file states its own kind. The source's must not be copied in beside it.
            extra += [option for key in ('major_brand', 'minor_version', 'compatible_brands')
                      for option in ('-metadata', f'{key}=')]
    return [*command[:-1], *extra, *tag_options(source, extension), *creation_date_options(source, extension),
            *without_cover_record(source), command[-1]]


def has_keyed_tags(source):
    """Whether a QuickTime-family file holds keyed tags about the whole file."""
    if not applies(source):
        return False
    try:
        top = dict(_movie(source))
        metas = [top.get(b'meta')] + [value for kind, value in library.atoms(top.get(b'udta', b''))
                                      if kind == b'meta']
        return any(meta and _is_keyed(meta) and _recording_keys(meta) for meta in metas)
    except (OSError, ValueError, KeyError, struct.error):
        return False


def text_tags(path, file_level=False):
    """Tags another kind of file reports, lower-cased: {name: {values}}. file_level leaves out stream and program tags."""
    result = subprocess.run((_ffprobe(), '-v', 'error', '-show_entries', 'format_tags:stream_tags:program_tags', '-of', 'json',
                             str(path)), capture_output=True, text=True, check=True)
    data = json.loads(result.stdout)
    tags = {}
    for group in [data.get('format', {})] + ([] if file_level else data.get('streams', []) + data.get('programs', [])):
        for key, value in group.get('tags', {}).items():
            tags.setdefault(key.lower(), set()).add(value)
    return tags


# How to find FFprobe. The worker supplies its own search, so no caller has to set a path first.
_find_probe = [lambda: shutil.which('ffprobe') or '/opt/homebrew/bin/ffprobe']


def find_ffprobe_with(finder):
    _find_probe[0] = finder


def _ffprobe():
    return _find_probe[0]()


def packaging_tag(key, values):
    """A tag a program wrote about the file's own packaging. encoded_by counts only when it names known software, since
    otherwise it is something a person may have written and is kept or asked about like any other tag (#195)."""
    if key == 'encoded_by':
        return inventory_rules.muxer_tag(key, values)
    return key in PACKAGING_TAGS


def _tag_losses(source, output):
    original, held = text_tags(source), text_tags(output)
    everywhere = set().union(*held.values()) if held else set()
    return sorted(key for key, values in original.items()
                  if not packaging_tag(key, values) and not values <= held.get(key, set()) and not values <= everywhere)


def lost_text_tags(source, output):
    """File-level text tags of a file of another kind that an output does not hold: {name: [values]}.

    Stream tags (such as track titles) are not file details and are never written back as file tags.
    """
    original = text_tags(source, file_level=True)
    # A tag is written back only when the output holds none of that name at all, in any capitals and at any level.
    # A tag FFmpeg already writes under that name would otherwise be read as a second, replacing value (#173 point 1),
    # and a tag FFmpeg never writes into this kind of file (director, rating, url) is not lost for being unknown (#175).
    held = text_tags(output)
    return {key: sorted(original[key]) for key in _tag_losses(source, output) if key in original and key not in held}


def all_names(source):
    """Every recording detail a file holds, by name."""
    if not applies(source):
        return sorted(key for key, values in text_tags(source).items() if not packaging_tag(key, values))
    return sorted({_timed_name(key) if place == 'timed' else _name(key) for place, key in inventory(source)})


# The names under which FFmpeg reads MP4 and MOV tags. A copy to another kind of file carries these.
FFMPEG_NAMES = {
    '©nam': 'title', '©ART': 'artist', '©aut': 'artist', 'aART': 'album_artist', '©alb': 'album', '©day': 'date',
    '©cmt': 'comment', '©inf': 'comment', '©gen': 'genre', 'gnre': 'genre', '©wrt': 'composer', 'cprt': 'copyright',
    '©cpy': 'copyright', 'desc': 'description', 'ldes': 'synopsis', 'tvsh': 'show', 'tvnn': 'network',
    'tven': 'episode_id', 'tves': 'episode_sort', 'tvsn': 'season_number', '©dir': 'director', '©lyr': 'lyrics',
    '©grp': 'grouping', '©st3': 'subtitle', 'sonm': 'sort_name', 'catg': 'category', 'keyw': 'keywords',
    'purd': 'purchase_date', '©mak': 'make', '©mod': 'model', '©xyz': 'location', '©prd': 'producer',
    '©prf': 'performers', '©req': 'playback_requirements', '©fmt': 'original_format', '©src': 'original_source',
    '©url': 'url', 'stik': 'media_type', 'hdvd': 'hd_video', 'cpil': 'compilation', 'pgap': 'gapless_playback',
    'pcst': 'podcast', 'rtng': 'rating', 'trkn': 'track', 'disk': 'disc',
}

# Other file types where a missing detail can be written as a tag of its own.
TAGGED_OUTPUTS = {'.mkv'}


def _plain(name):
    """A tag name as it compares between file types, which differ in capitals and spaces."""
    return name.lower().replace(' ', '_')


def _decoded(kind, entry):
    """One value of an iTunes-style tag as text, or None when it cannot be written as text."""
    form, value = int.from_bytes(entry[:4], 'big'), entry[8:]
    try:
        if form in (1, 2):
            return value.decode('utf-8' if form == 1 else 'utf-16-be')
    except UnicodeDecodeError:
        return None
    if form in (21, 22) and 0 < len(value) <= 8:
        return str(int.from_bytes(value, 'big', signed=form == 21))
    if form == 0 and kind in ('trkn', 'disk') and len(value) >= 6:
        number, total = struct.unpack_from('>HH', value, 2)
        return f'{number}/{total}' if total else str(number)
    if form == 0 and kind == 'gnre' and len(value) == 2:
        return str(int.from_bytes(value, 'big'))
    return None


def text_details(movie):
    """The whole file's tags that can be written as text, as {detail: [values]}.

    These are the entries of the iTunes-style list and QuickTime's own text entries. Anything else, and any
    entry with a value that is not text or a number, is left out, so that it is still reported as lost.
    """
    found = {}
    for kind, value in movie:
        if kind != b'udta':
            continue
        for child, payload in library.atoms(value):
            if child == b'meta':
                if _is_keyed(payload):
                    continue
                for key, entry in _keyed(payload).items():
                    if key in ('covr', '©too'):
                        continue
                    values = [_decoded(key, item) for name, item in library.atoms(entry) if name == b'data']
                    if values and all(values):
                        found[key] = values
            elif child[:1] == b'\xa9':
                entries = library._user_texts(payload)
                try:
                    values = [text.rstrip(b'\0').decode('utf-8') for _, text in entries or ()]
                except UnicodeDecodeError:
                    continue
                if values and all(values):
                    found.setdefault(child.decode('latin1'), values)
    return found


def _tag_names(key):
    """The names a text detail may be held under: the usual one first, then one of its own."""
    if key.startswith(FREEFORM):
        domain, name = key[len(FREEFORM):].split(':', 1)
        names = [name, f'{domain}:{name}']
        if name == 'Library Metadata' and domain == 'org.meedyasuite.metadata':
            names.append(library.MATROSKA_RECORD)
    else:
        own = 'quicktime_' + key.replace('©', '')
        names = [FFMPEG_NAMES[key], own] if key in FFMPEG_NAMES else [own]
    return [_plain(name) for name in names]


def _plain_tags(tags):
    """Tags under comparable names, without the level Matroska may put in front of a whole-file tag."""
    result = {}
    for name, values in tags.items():
        level, _, rest = name.partition('/')
        name = rest if level in ('movie', 'episode') and rest else name
        result.setdefault(_plain(name), set()).update(values)
    return result


def _holds(tags, names, values):
    held = set().union(*(tags.get(name, set()) for name in names))
    pieces = held | {piece for value in held for piece in value.split(';')}
    return ';'.join(values) in held or all(value in pieces for value in values)


def tag_options(source, extension):
    """FFmpeg options that write the text details an MKV copy would otherwise drop."""
    if extension not in TAGGED_OUTPUTS or not applies(source):
        return []
    try:
        details = text_details(_movie(source))
    except (OSError, ValueError, KeyError, struct.error):
        return []
    if not details:
        return []
    carried = _plain_tags(text_tags(source))
    options, used = [], set()
    for key, values in details.items():
        if key.startswith(FREEFORM) and key.endswith(':' + library.COVER_DETAILS_LABEL):
            continue
        # An entry with no name, or a name of control characters, cannot be passed to FFmpeg as a tag name.
        if any(not char.isprintable() for char in key) or (
                key.startswith(FREEFORM) and not key[len(FREEFORM):].split(':', 1)[1].strip()):
            continue
        names = _tag_names(key)
        # FFmpeg copies what it reads, except the writing program's name, which it replaces with its own.
        if names[0] != 'encoder' and _holds(carried, names[:1], values):
            continue
        name = next((name for name in names if name not in carried and name not in used), None)
        if name:
            used.add(name)
            options += ['-metadata', f'{name}={";".join(values)}']
    return options


# Tag names that state the whole file's title.
TITLE_KEYS = {'title', 'titl', '©nam', 'com.apple.quicktime.title'}


def lost(source, output, title=None, cover=None, packaged=None):
    """Names of source details the output does not hold.

    `title` is a new title deliberately given to the output, so the earlier one is not counted as lost.
    `cover` is a picture deliberately put in front of the covers of an MP4 or MOV output. Every
    earlier picture and its kept name must still be there. `packaged` is the (record, resolution) a library
    package wrote, so that the tags it set from the record are expected in their new form.
    """
    if not applies(source):
        # Other files record details as text tags, such as a recorder's name and date.
        return _tag_losses(source, output)
    exact = Path(output).suffix.lower() in EXACT_OUTPUTS
    # Other outputs keep the source's own pictures, so a new front picture changes nothing there.
    wanted = inventory(source, title, cover if exact else None, packaged if exact else None)
    if exact:
        held = inventory(output)
        original, written = _tracks(_movie(source)), _tracks(_movie(output))
        copies = {origin: position for position, origin in enumerate(match_tracks(original, written))
                  if origin is not None}
        names = set()
        # What the source holds in the movie's own metadata box must be there again, not only somewhere.
        placed = _own_box(_movie(output))
        for key, value in _own_box(_intended(_movie(source), title, cover, packaged)).items():
            if placed.get(key) != value:
                names.add(_name(key))
        for (place, key), value in wanted.items():
            if place == 'timed':
                if held.get((place, key)) != value:
                    names.add(_timed_name(key))
            else:
                at = copies.get(place) if isinstance(place, int) else place
                plain = key.removeprefix(USER_TEXT)
                if value not in (held.get((at, plain)), held.get((at, USER_TEXT + plain))):
                    names.add(_name(key))
    else:
        original, held = text_tags(source), text_tags(output)
        plain = _plain_tags(held)
        movie = _movie(source)
        details = text_details(movie)
        changed = text_details(_intended(movie, title, packaged=packaged))
        names = set()
        for place, key in wanted:
            if place == 'timed':
                names.add(_timed_name(key))
                continue
            if title is not None and place == 'movie' and key in TITLE_KEYS and title in held.get('title', set()):
                continue
            if key == CREATED:
                expected = moments(';'.join(original.get('creation_time', ())))
                if expected and not expected & moments(';'.join(held.get('creation_time', ()))):
                    names.add(CREATED)
                continue
            key = key.removeprefix(USER_TEXT) if place == 'movie' else key
            if place == 'movie' and key in details:
                if _holds(plain, _tag_names(key), details[key]):
                    continue
                # A package may state a tag anew from its record. The new value must then be there.
                new = changed.get(key)
                if new and new != details[key] and any(_holds(plain, [name], new) for name in plain):
                    continue
                names.add(_name(key))
                continue
            expected = original.get(_text_key(key))
            if place != 'movie' or not expected or not expected & held.get(_text_key(key), set()):
                names.add(_name(key))
    return sorted(names | set(doubled(source, output)))


# Marks a detail an output would state more often than its source does. It cannot be agreed to.
REPEATED = 'a second copy of '


def _whole_file_tags(path):
    result = subprocess.run((_ffprobe(), '-v', 'error', '-show_entries', 'format_tags', '-of', 'json', str(path)),
                            capture_output=True, text=True, check=True)
    return {key.lower(): value for key, value in json.loads(result.stdout).get('format', {}).get('tags', {}).items()}


def doubled(source, output):
    """Whole-file tags the output states more often than the source does.

    A reader joins the places a file states one tag with semicolons, so a value written back beside a copy
    of itself reads as "Title;Title". Nothing is missing then, and only counting finds it.
    """
    original, found = _whole_file_tags(source), []
    for key, value in _whole_file_tags(output).items():
        if key in PACKAGING_TAGS | {'creation_time'}:
            continue
        theirs = Counter(original.get(key, '').split(';'))
        if any(count > 1 and count > theirs[part] for part, count in Counter(value.split(';')).items() if part):
            found.append(REPEATED + _name(key))
    return sorted(found)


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
    written = set(text_details(movie)) if extension in TAGGED_OUTPUTS else set()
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
                or not exact and (place != 'movie' or key not in written and _text_key(key) not in original)):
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


def _itunes_list(movie):
    """The entries of the iTunes-style list in the movie's user data."""
    for kind, value in library.atoms(dict(movie).get(b'udta', b'')):
        if kind == b'meta' and not _is_keyed(value):
            parts = dict(library.atoms(value[4:]))
            if parts.get(b'hdlr', b'')[8:12] == b'mdir':
                return list(library.atoms(parts.get(b'ilst', b'')))
    return []


def _identity(kind, value):
    return next(iter(_listed([(kind, value)])))


def _with_itunes_list(movie, wanted):
    """`movie` holding every wanted entry of an iTunes-style list, and the names those entries answer to.

    A wanted entry replaces one of the same name. Entries only the output holds stay. Cover pictures and
    their names are added only when the output has none, because the job writes the ones it means to keep.
    """
    # The program that wrote the file names itself here; it is not a detail of the recording.
    wanted = [(kind, value) for kind, value in wanted if kind != b'\xa9too']
    if not wanted:
        return movie
    held = _itunes_list(movie)
    pictured = any(kind == b'covr' for kind, _ in held)
    wanted = [(kind, value) for kind, value in wanted
              if not (pictured and (kind == b'covr' or library._is_cover_record(kind, value)))]
    names = {_identity(kind, value) for kind, value in wanted}
    items = [(kind, value) for kind, value in held if _identity(kind, value) not in names] + wanted
    if _listed(items) == _listed(held):
        return movie
    result = dict(movie)
    body = list(library.atoms(result.get(b'udta', b'')))
    at, meta = None, [(b'hdlr', bytes(8) + b'mdirappl' + bytes(9)), (b'ilst', b'')]
    for index, (kind, value) in enumerate(body):
        if kind == b'meta' and not _is_keyed(value):
            parts = list(library.atoms(value[4:]))
            if dict(parts).get(b'hdlr', b'')[8:12] == b'mdir':
                at, meta = index, parts
    listed = library.encode_boxes(items)
    meta = [(kind, value) for kind, value in meta if kind != b'ilst'] + [(b'ilst', listed)]
    entry = b'meta', bytes(4) + library.encode_boxes(meta)
    if at is None:
        body.append(entry)
    else:
        body[at] = entry
    wrapper = library.encode_boxes(library.apple_metadata_first(body))
    if b'udta' in result:
        return [(kind, wrapper if kind == b'udta' else value) for kind, value in movie]
    return [*movie, (b'udta', wrapper)]


def _without_keys(meta, unwanted):
    """A keyed metadata box without the named keys, or None when none would be left."""
    prefix, children = library._meta_parts(meta)
    parts = dict(children)
    keys = list(library.atoms(parts[b'keys'][8:]))
    kept = [number for number, (_, name) in enumerate(keys)
            if name.decode('utf-8', 'replace').lower() not in unwanted]
    if len(kept) == len(keys):
        return meta
    if not kept:
        return None
    renumbered = {old + 1: new + 1 for new, old in enumerate(kept)}
    parts[b'keys'] = (parts[b'keys'][:4] + len(kept).to_bytes(4, 'big')
                      + library.encode_boxes(keys[number] for number in kept))
    parts[b'ilst'] = library.encode_boxes(
        (renumbered[number].to_bytes(4, 'big'), value) for kind, value in library.atoms(parts.get(b'ilst', b''))
        if (number := int.from_bytes(kind, 'big')) in renumbered)
    return prefix + library.encode_boxes((kind, parts[kind] if kind in (b'keys', b'ilst') else value)
                                         for kind, value in children)


def _keys_in_own_box(source, original, rebuilt):
    """The output's movie index with the source's own metadata box where Apple software reads it.

    The box is the source's, byte for byte, with any further key that only the output (or the source's
    user data) holds added to it. A second keyed box in the user data is then removed, because a reader
    mixes up two of them.
    """
    theirs = dict(original)[b'meta']
    # The file's own wrapping keys (written by FFmpeg's use_metadata_tags) are not put back: the output's muxer
    # writes its own brand, and a stale one fails the container check (#74 point 2).
    theirs = _without_keys(theirs, FILE_BRAND_KEYS)
    if theirs is None:
        return rebuilt
    present = dict(rebuilt)
    mine = present.get(b'meta')
    mine = [box for box in (mine, *_user_keyed(rebuilt)) if box and _is_keyed(box)]
    placed = _own_box(rebuilt)
    if not _user_keyed(rebuilt) and all(placed.get(key) == value for key, value in _own_box(original).items()):
        return rebuilt
    known = {key.lower() for key in _recording_keys(theirs)}
    added = []
    for box in _user_keyed(original):
        for name, entry in _key_entries(box).items():
            if name.lower() not in known:
                known.add(name.lower())
                added.append(entry)
    known |= DERIVED_KEYS
    stated = None
    for box in mine:
        for name, entry in _key_entries(box).items():
            if name.lower() in known:
                continue
            # FFmpeg also reads the source's user-data entries as tags and writes them as keys. Those are
            # repeats of entries that are put back where they were. A value the source never stated stays.
            if stated is None:
                stated = text_tags(source)
            texts = {data[8:].decode('utf-8', 'replace') for kind, data in library.atoms(entry[1]) if kind == b'data'}
            if texts and texts <= stated.get(name.lower(), set()):
                continue
            known.add(name.lower())
            added.append(entry)
    result = []
    for kind, value in rebuilt:
        if kind == b'meta' and _is_keyed(value):
            continue
        if kind == b'udta':
            value = b''.join(library.box(child, payload) for child, payload in library.atoms(value)
                             if child != b'meta' or not _is_keyed(payload))
        result.append((kind, value))
    result = [entry for entry in result if entry[0] != b'meta']
    return [*result, (b'meta', _with_keys(theirs, added))]


def _drop_repeats(movie, original):
    """Remove tags that only repeat the source's iTunes-style list, which is now in place.

    FFmpeg writes that list's tags again, as keyed tags under its own names or as QuickTime's own text
    entries. Readers would then see each value twice. A key or entry the source itself holds is never removed.
    """
    entries = [(kind, value) for kind, value in _itunes_list(original) if kind != b'\xa9too']
    repeats = set()
    for key in _listed(entries):
        if key.startswith(FREEFORM):
            repeats.add(key[len(FREEFORM):].split(':', 1)[1].lower())
        elif key in FFMPEG_NAMES:
            repeats.add(FFMPEG_NAMES[key])
    top = dict(original)
    own = [top.get(b'meta')] + [value for kind, value in library.atoms(top.get(b'udta', b'')) if kind == b'meta']
    repeats -= {key.lower() for meta in own if meta and _is_keyed(meta) for key in _keyed(meta)}
    # Text entries the source does not have, each saying what a tag in its list already says.
    present = {kind for kind, _ in library.atoms(top.get(b'udta', b''))}
    said = {value.encode() for values in text_details([(b'udta', top.get(b'udta', b''))]).values()
            for value in values}

    def repeated(kind, payload):
        if kind[:1] != b'\xa9' or kind in present:
            return False
        texts = library._user_texts(payload)
        # FFmpeg joins the values it read under one name with semicolons.
        return bool(texts) and all(text.rstrip(b'\0') in said or set(text.rstrip(b'\0').split(b';')) <= said
                                   for _, text in texts)

    result = []
    for kind, value in movie:
        if kind == b'meta' and _is_keyed(value):
            value = _without_keys(value, repeats)
        elif kind == b'udta':
            children = [(child, _without_keys(payload, repeats) if child == b'meta' and _is_keyed(payload)
                         else payload) for child, payload in library.atoms(value)
                        if not repeated(child, payload)]
            value = library.encode_boxes((child, payload) for child, payload in children if payload is not None)
        if value is not None:
            result.append((kind, value))
    return result


def _stated(kind, entry):
    """Every value of one tag entry, as comparable text, or bytes when it cannot be written as text."""
    values = [(_decoded(kind, item), item[8:]) for name, item in library.atoms(entry) if name == b'data']
    return [raw if text is None else text.encode() for text, raw in values]


def _list_in_own_box(movie, original, own):
    """The output's movie index with the source's own list of tags back in the movie, and nowhere twice.

    FFmpeg reads a list kept in the movie's own metadata box and writes its tags again into the user data,
    as a list, as named keys or as QuickTime's own text entries. The list goes back where the source keeps
    it, so those repeats go. A name the source also states in its user data, and a value the source never
    stated, both stay.
    """
    said, names = set(), set()
    for kind, entry in _keyed(own).items():
        if kind == '©too':
            continue
        name = (kind[len(FREEFORM):].split(':', 1)[1] if kind.startswith(FREEFORM)
                else FFMPEG_NAMES.get(kind, kind)).lower()
        names.add(name)
        said.update(_stated(kind, entry))
    # What the source's user data states itself is put back there, so it is not a repeat.
    kept = {kind for kind, _ in library.atoms(dict(original).get(b'udta', b''))}
    listed = {_identity(kind, value) for kind, value in _itunes_list(original)}
    keys = {name.lower() for box in _user_keyed(original) for name in _keyed(box)}

    def name_of(kind):
        return FFMPEG_NAMES.get(kind, kind).lower()

    def repeats(values):
        # FFmpeg joins the values it read under one name with semicolons.
        return bool(values) and all(value in said or set(value.split(b';')) <= said for value in values)

    def pruned(meta):
        if _is_keyed(meta):
            unwanted = {name.lower() for name, entry in _keyed(meta).items()
                        if name.lower() in names - keys and repeats(_stated(name, entry))}
            return _without_keys(meta, unwanted)
        prefix, children = library._meta_parts(meta)
        parts = dict(children)
        if b'ilst' not in parts:
            return meta
        items = [(kind, value) for kind, value in library.atoms(parts[b'ilst'])
                 if _identity(kind, value) in listed or name_of(_identity(kind, value)) not in names
                 or not repeats(_stated(kind.decode('latin1'), value))]
        return prefix + library.encode_boxes((kind, library.encode_boxes(items) if kind == b'ilst' else value)
                                             for kind, value in children)

    def repeated_text(kind, payload):
        if kind[:1] != b'\xa9' or kind in kept or name_of(kind.decode('latin1')) not in names:
            return False
        texts = library._user_texts(payload)
        return bool(texts) and repeats([text.rstrip(b'\0') for _, text in texts])

    result = []
    for kind, value in movie:
        if kind == b'meta' and value != own:
            value = pruned(value)
        elif kind == b'udta':
            children = [(child, pruned(payload) if child == b'meta' else payload)
                        for child, payload in library.atoms(value) if not repeated_text(child, payload)]
            value = library.encode_boxes((child, payload) for child, payload in children if payload is not None)
        if value is not None:
            result.append((kind, value))
    if b'meta' not in dict(result):
        result.append((b'meta', own))
    return result


def restore(source, output, title=None, cover=None, packaged=None):
    """Put missing or rewritten detail boxes and the original times into a MOV, MP4 or M4A output.

    Nothing the output holds beyond the source is removed, so deliberate additions survive.
    """
    output = Path(output)
    if not applies(source) or output.suffix.lower() not in EXACT_OUTPUTS:
        return
    original = _intended(_movie(source), title, cover, packaged)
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
    # Keyed details sit on the movie or inside its user data, and stay where the source keeps them. A reader
    # mixes up two keyed boxes, so the output ends with one: the source's, which keeps the original value types.
    own = original_top.get(b'meta')
    theirs_meta = own or next(iter(_user_keyed(original)), None)
    if own and _is_keyed(own):
        if _recording_keys(own):
            rebuilt = _keys_in_own_box(source, original, rebuilt)
            present = dict(rebuilt)
    elif theirs_meta and _is_keyed(theirs_meta):
        theirs_meta = theirs_meta if theirs_meta[4:8] == b'hdlr' else theirs_meta[4:]
        inner = next(iter(_user_keyed(rebuilt)), None)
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
            if inner:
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
    if wanted_list := _itunes_list(original):
        rebuilt = _drop_repeats(_with_itunes_list(rebuilt, wanted_list), original)
    if own and not _is_keyed(own):
        rebuilt = _list_in_own_box(rebuilt, original, own)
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
        tail = output.with_name(f'.mm-{secrets.token_hex(6)}.tail')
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
