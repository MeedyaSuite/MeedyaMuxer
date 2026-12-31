# The MeedyaMeta custom fields the Metadata editor shows and changes (D-317, D-318, D-320; issue #504).
# Copyright © 2026 MWBM Partners. All rights reserved.

# How it fits: remux_helper.py builds the editor document and checks a save with this module; library_metadata.py writes
# what plan() returns. MeedyaSuite-core's tag list is the master for the names (D-307); tests/fixtures/core_tag_names.txt
# is a pinned copy and a test compares the two. The tags that say what two-channel sound is come from stereo_kind.py.
"""One table of the fields, how they are read from MP4, MOV and MKV files, and what a save changes.

Rules for writing: a field that was not changed is not touched; an emptied field is removed in every spelling and no empty
tag is written; a changed field updates every spelling it has; a value the app does not recognise is shown as it stands.
Old tag names are never renamed or removed (D-320)."""
# json formats structured values for showing.
import json
# re checks the shape of IDs, times and names.
import re
# struct reads the type code of an MP4 'data' box.
import struct

import library_metadata as library
import eidr
import stereo_kind

APPLE = 'com.apple.iTunes'
MEEDYA = 'MeedyaMeta'
DOMAINS = (APPLE, MEEDYA)
MKV_PREFIX = 'MeedyaMeta:'
TEXT_LIMIT = 4000

# Section id -> title, in the order they are shown.
SECTIONS = (
    ('ai', 'AI disclosure'),
    ('playback', 'Playback start and stop'),
    ('catalogue', 'Catalogue IDs'),
    ('music', 'Music tags'),
    ('genre', 'Genre hierarchy'),
    ('stem', 'Stem'),
    ('marks', 'Sound marks on the whole file'),
    ('history', 'Play history'),
    ('downloaded', 'Downloaded details'),
    ('codec', 'Codec details'),
)

# The quick tags of MeedyaSuite-core (quick_tags.toml).
MOODS = ('euphoric', 'melancholy', 'dark', 'uplifting', 'chill', 'aggressive', 'romantic', 'funky', 'dreamy', 'nostalgic')
CROWD = ('peak-time', 'set-opener', 'set-closer', 'warm-up', 'after-hours')
MIXING = ('intro', 'build', 'drop', 'breakdown', 'outro', 'vocal-cue')
ENERGY = tuple(str(number) for number in range(1, 11))
STEM_ROLES = ('drums', 'bass', 'vocals', 'melody', 'harmony', 'fx', 'full-mix')
STEM_SOURCES = ('demucs', 'spleeter', 'moises', 'landr', 'audioshake', 'ni-stems', 'manual-export', 'unknown')
GENRE_SOURCES = ('beatport-v2', 'discogs', 'musicbrainz', 'traxsource', 'manual')


def field(identifier, section, label, kind, names, *, editable=True, choices=None, help='', mkv_names=()):
    """One row of the table. names are (domain, name) pairs, the first being the one that is read first; mkv_names are
    extra plain Matroska names that mean the same thing."""
    return {'id': identifier, 'section': section, 'label': label, 'kind': kind, 'names': tuple(names),
            'editable': editable, 'choices': choices, 'help': help, 'mkv_names': tuple(mkv_names)}


def meedya(name):
    return [(MEEDYA, name)]


def pair(name):
    return [(APPLE, name), (MEEDYA, name)]


def mirrored(name, generic):
    return [(MEEDYA, name), (APPLE, generic)]


FIELDS = (
    field('IsAI', 'ai', 'Made with AI', 'flag', mirrored('IsAI', 'IS_AI'), help='The work was created fully with AI.'),
    field('AIUsed', 'ai', 'AI used in parts', 'flag', mirrored('AIUsed', 'AI_USED'),
          help='AI was used on some elements.'),
    field('AIEnhanced', 'ai', 'AI enhanced', 'flag', mirrored('AIEnhanced', 'AI_ENHANCED'),
          help='AI processed the work after it was made, for example upscaling or noise reduction.'),
    field('AIEnhanceDetail', 'ai', 'AI details', 'longtext', mirrored('AIEnhanceDetail', 'AI_ENHANCE_DETAIL'),
          help='Which AI tools and settings were used.'),

    field('PlaybackStartMs', 'playback', 'Start time', 'time', meedya('PlaybackStartMs'),
          help='Where a player should start (H:MM:SS.mmm). The sound and picture are not cut.'),
    field('PlaybackStopMs', 'playback', 'Stop time', 'time', meedya('PlaybackStopMs'),
          help='Where a player should stop (H:MM:SS.mmm). The sound and picture are not cut.'),
    field('PlaybackStart', 'playback', 'Start time as text', 'readonly', meedya('PlaybackStart'), editable=False),
    field('PlaybackStop', 'playback', 'Stop time as text', 'readonly', meedya('PlaybackStop'), editable=False),

    field('IMDbId', 'catalogue', 'IMDb ID', 'imdb', meedya('IMDbId'), help='tt followed by digits.',
          mkv_names=('IMDB',)),
    field('TMDbId', 'catalogue', 'TMDB ID', 'digits', meedya('TMDbId'), help='Digits only.', mkv_names=('TMDB',)),
    field('EIDRId', 'catalogue', 'EIDR', 'eidr', meedya('EIDRId'),
          help='An industry number such as 10.5240/XXXX-XXXX-XXXX-XXXX-XXXX-C.', mkv_names=('EIDR',)),
    field('EIDRFormerIds', 'catalogue', 'Former EIDRs', 'readonly', meedya('EIDRFormerIds'), editable=False),
    field('IMDbFormerIds', 'catalogue', 'Former IMDb IDs', 'readonly', meedya('IMDbFormerIds'), editable=False),
    field('TMDbFormerIds', 'catalogue', 'Former TMDB IDs', 'readonly', meedya('TMDbFormerIds'), editable=False),
    field('ParentalAgeRating', 'catalogue', 'Age ratings by country', 'readonly', meedya('ParentalAgeRating'),
          editable=False),

    field('QuickTagMood', 'music', 'Mood', 'multi', meedya('QuickTagMood'), choices=MOODS),
    field('QuickTagEnergy', 'music', 'Energy (1 to 10)', 'choice', meedya('QuickTagEnergy'), choices=ENERGY),
    field('QuickTagCrowdResponse', 'music', 'Crowd response', 'multi', meedya('QuickTagCrowdResponse'), choices=CROWD),
    field('QuickTagMixingRole', 'music', 'Mixing role', 'multi', meedya('QuickTagMixingRole'), choices=MIXING),
    field('Energy', 'music', 'Energy (Mixed In Key)', 'readonly', meedya('Energy'), editable=False),
    field('MikSourceLocations', 'music', 'Mixed In Key source', 'readonly', meedya('MikSourceLocations'),
          editable=False),

    field('GenreRoot', 'genre', 'Genre', 'text', meedya('GenreRoot'), help='Needed when any genre level is set.'),
    field('GenreSubgenre', 'genre', 'Subgenre', 'text', meedya('GenreSubgenre')),
    field('GenreStyle', 'genre', 'Style', 'text', meedya('GenreStyle')),
    field('GenreSource', 'genre', 'Genre list used', 'choiceText', meedya('GenreSource'), choices=GENRE_SOURCES),
    field('GenreFull', 'genre', 'Full genre', 'readonly', meedya('GenreFull'), editable=False),

    field('StemRole', 'stem', 'Stem role', 'choiceText', meedya('StemRole'), choices=STEM_ROLES,
          help='Needed when any stem field is set. You can type your own.'),
    field('StemSource', 'stem', 'Made by', 'choiceText', meedya('StemSource'), choices=STEM_SOURCES),
    field('StemInstruments', 'stem', 'Instruments', 'text', meedya('StemInstruments'),
          help='A comma-separated list.'),
    field('StemCollectionId', 'stem', 'Stem set ID', 'text', meedya('StemCollectionId')),
    field('StemParentTrackId', 'stem', 'Full mix ID', 'text', meedya('StemParentTrackId')),
    field('StemModelVersion', 'stem', 'Model version', 'text', meedya('StemModelVersion')),
    field('StemTotalCount', 'stem', 'Number of stems', 'count', meedya('StemTotalCount'), help='1 to 255.'),
    field('StemIndex', 'stem', 'Stem number', 'count', meedya('StemIndex'), help='1 up to the number of stems.'),

    field('PlayCount', 'history', 'Play count', 'readonly', meedya('PlayCount'), editable=False),
    field('LastPlayed', 'history', 'Last played', 'readonly', meedya('LastPlayed'), editable=False),
    field('FirstPlayed', 'history', 'First played', 'readonly', meedya('FirstPlayed'), editable=False),
    field('DjPlayCount', 'history', 'DJ play count', 'readonly', meedya('DjPlayCount'), editable=False),
    field('DjLastPlayed', 'history', 'DJ last played', 'readonly', meedya('DjLastPlayed'), editable=False),
    field('SkipCount', 'history', 'Skip count', 'readonly', meedya('SkipCount'), editable=False),

    field('isLossless', 'codec', 'Lossless', 'readonly', [(APPLE, 'isLossless')], editable=False),
    field('SpatialType', 'codec', 'Spatial type', 'readonly', pair('SpatialType'), editable=False),
    field('SpatialAudioCodec', 'codec', 'Spatial codec', 'readonly', meedya('SpatialAudioCodec'), editable=False),
    field('ChannelConfig', 'codec', 'Speaker layout', 'readonly', [(APPLE, 'ChannelConfig')], editable=False),
    field('SourceCodec', 'codec', 'Source codec', 'readonly', meedya('SourceCodec'), editable=False),

    field('SubtitlesSrtLanguage', 'codec', 'SRT lyrics language', 'language', meedya('SubtitlesSrtLanguage')),
    field('SubtitlesVttLanguage', 'codec', 'VTT lyrics language', 'language', meedya('SubtitlesVttLanguage')),
    field('SubtitlesSrtPurpose', 'codec', 'SRT text purpose', 'readonly', meedya('SubtitlesSrtPurpose'),
          editable=False),
    field('SubtitlesVttPurpose', 'codec', 'VTT text purpose', 'readonly', meedya('SubtitlesVttPurpose'),
          editable=False),
)
BY_ID = {item['id']: item for item in FIELDS}
# A lyrics language can be set only when the lyrics themselves are in the file.
LYRICS_NEEDED = {'SubtitlesSrtLanguage': 'subtitles-srt', 'SubtitlesVttLanguage': 'subtitles-vtt'}

# Names this app writes or reads that core's list does not hold yet (a core issue is to add them).
NOT_IN_CORE = ('IMDbId', 'TMDbId', 'EIDRId', 'IMDbFormerIds', 'TMDbFormerIds', 'EIDRFormerIds', 'ParentalAgeRating', 'SourceCodec',
               'CrossPlatformUrls', stereo_kind.TAG_HEADPHONE)
# Store and source details written by MeedyaDL from the store's own answer: shown, never typed.
DOWNLOADED_NAMES = re.compile(r'^(AppleMusic.*|iTunes(?!EXTC|MOVI).*|SongLink.*Url|LastModified|SourceStore|'
                              r'CrossPlatformUrls|(?!IMDb|TMDb|EIDR).*Former.*Ids?)$')

# The sound mark of one track: choice id -> (words, tag name).
MARKS = {
    'binaural': ('Binaural', stereo_kind.TAG_BINAURAL),
    'headphone': ('Headphone-processed', stereo_kind.TAG_HEADPHONE),
    'downmix': ('Stereo fold-down', stereo_kind.TAG_DOWNMIX),
}
MARK_DOMAINS = {'binaural': DOMAINS, 'headphone': (stereo_kind.HEADPHONE_DOMAIN.decode(),), 'downmix': DOMAINS}


def known_names():
    """Every (domain, name) the table uses, including the three sound marks."""
    names = [entry for item in FIELDS for entry in item['names']]
    names += [(domain, tag) for key, (_, tag) in MARKS.items() for domain in MARK_DOMAINS[key]]
    return list(dict.fromkeys(names))


# ---------------------------------------------------------------------------------------------------------------- reading

def _add(into, key, spelled, value):
    into.setdefault(key.casefold(), []).append((spelled, value))


def read_mp4_file_tags(path):
    """{name (casefold): [((domain, name), value)]} of the file-level free-form tags of both domains, keeping every value."""
    found = {}
    with open(path, 'rb') as file:
        _, _, movie = library.mp4_movie_index(file)
    for kind, user in movie:
        if kind != b'udta':
            continue
        for child, meta in library.atoms(user):
            if child != b'meta':
                continue
            for listed, items in library.atoms(meta[4:]):
                if listed != b'ilst':
                    continue
                for key, payload in library.atoms(items):
                    if key != b'----':
                        continue
                    parts = list(library.atoms(payload))
                    boxes = dict(parts)
                    domain = boxes.get(b'mean', b'')[4:].decode('utf-8', 'replace')
                    name = boxes.get(b'name', b'')[4:].decode('utf-8', 'replace')
                    if domain not in DOMAINS:
                        continue
                    for box, raw in parts:
                        if box != b'data' or len(raw) < 8:
                            continue
                        kind_code, = struct.unpack_from('>I', raw)
                        value = (raw[8:].decode('utf-8', 'replace') if kind_code in (0, 1)
                                 else str(int.from_bytes(raw[8:], 'big')) if kind_code == 21 else raw[8:].hex())
                        _add(found, name, (domain, name), value)
    return found


def read_mp4_track_marks(path, track_ids):
    """{stream index: {name (casefold): [(name, value)]}} of the per-track markers. track_ids: {stream index: track id}."""
    prefix = library.TRACK_METADATA_TAG_PREFIX
    wanted = {tag.casefold() for _, tag in MARKS.values()}
    found = {}
    for value, ids in library.mp4_characteristic_ids(path, prefixes=(prefix,)).items():
        if not value.startswith(prefix):
            continue
        key, _, text = value[len(prefix):].decode('utf-8', 'replace').partition(':')
        if key.casefold() not in wanted:
            continue
        for index, track_id in track_ids.items():
            if track_id in ids:
                _add(found.setdefault(index, {}), key, key, text)
    return found


def _mkv_key(name):
    """The table name a Matroska tag name stands for, whatever its letter case or MeedyaMeta: prefix."""
    return name[len(MKV_PREFIX):] if name.casefold().startswith(MKV_PREFIX.casefold()) else name


def read_matroska(tags, uids, *, plain_only=False):
    """tags: the XML element of mkvextract. uids: {stream index: track UID}. Returns the same shape as read().

    Whole-file tags are read at the item's own levels only (library.CUSTOM_TAG_LEVELS), never a season's or series'. An
    entry with its own language or nested tags is read only when no plain entry has that name; plain_only (checking a
    save, which keeps such entries) never reads it."""
    by_uid = {uid: index for index, uid in (uids or {}).items()}
    found = {}
    for tag in tags.findall('Tag'):
        targets = tag.find('Targets')
        specific = [] if targets is None else [child for child in targets if child.tag.endswith('UID')]
        if not specific:
            if library.matroska_tag_level(tag) not in library.CUSTOM_TAG_LEVELS:
                continue
            scope = None
        elif len(specific) == 1 and specific[0].tag == 'TrackUID' and (specific[0].text or '').isdecimal() \
                and int(specific[0].text) in by_uid:
            scope = by_uid[int(specific[0].text)]
        else:
            continue
        for simple in tag.findall('Simple'):
            name = simple.findtext('Name', '')
            value = simple.findtext('String')
            if name and value is not None:
                found.setdefault((scope, name.casefold()), []).append((library._plain_entry(simple), name, value))
    file_tags, tracks = {}, {}
    for (scope, _), held in found.items():
        into = file_tags if scope is None else tracks.setdefault(scope, {})
        plain = [entry for entry in held if entry[0]]
        for _, name, value in plain if plain or plain_only else held:
            _add(into, _mkv_key(name), name, value)
    return {'file': file_tags, 'tracks': tracks}


def read(path, movie, *, uids=None, matroska_tags=None, plain_only=False):
    """The custom tags a file holds now: {'matroska': bool, 'file': {...}, 'tracks': {stream index: {...}}}."""
    if matroska_tags is not None:
        return dict(read_matroska(matroska_tags, uids, plain_only=plain_only), matroska=True)
    ids = {stream['index']: int(stream['id'], 0) for stream in movie['streams'] if stream.get('id')}
    return {'matroska': False, 'file': read_mp4_file_tags(path), 'tracks': read_mp4_track_marks(path, ids)}


def entries(found, item):
    """The (spelled name, value) pairs a field has in one scope of a file, under either domain."""
    scope = []
    for name in dict.fromkeys([name.casefold() for _, name in item['names']]
                              + [name.casefold() for name in item['mkv_names']]):
        scope += found.get(name, [])
    return scope


# ------------------------------------------------------------------------------------------------------------- the values

def format_time(milliseconds):
    seconds, millis = divmod(int(milliseconds), 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f'{hours:02}:{minutes:02}:{seconds:02}.{millis:03}'


def parse_time(text):
    """Milliseconds from H:MM:SS.mmm, MM:SS or plain seconds; ValueError otherwise."""
    match = re.fullmatch(r'(?:(?:([0-9]{1,3}):)?([0-9]{1,2}):)?([0-9]{1,7})(?:\.([0-9]{1,3}))?', text)
    if not match or match[2] is not None and int(match[3]) > 59 or match[1] is not None and int(match[2]) > 59:
        raise ValueError('Enter a time such as 0:01:30.000.')
    total = int(match[1] or 0) * 3600 + int(match[2] or 0) * 60 + int(match[3])
    return total * 1000 + int((match[4] or '0').ljust(3, '0'))


def shown(item, scope):
    """The text the editor shows for a field from its (spelled, value) pairs."""
    values = list(dict.fromkeys(value for _, value in scope))
    if not values:
        return ''
    if item['id'] in ('IMDbId', 'TMDbId'):
        # Matroska writes TMDB as movie/123 beside our own plain number.
        values = list(dict.fromkeys(re.sub(r'^(?:movie|tv)/', '', value) for value in values))
    if item['kind'] == 'flag':
        meanings = {'1' if v.strip().casefold() in ('1', 'true', 'yes', 'y', 't', 'on') else
                    '0' if v.strip().casefold() in ('0', 'false', 'no', 'n', 'f', 'off') else v for v in values}
        if len(meanings) == 1:
            return meanings.pop()
    if item['kind'] == 'time' and len(values) == 1 and re.fullmatch(r'[0-9]{1,12}', values[0].strip()):
        return format_time(values[0].strip())
    if item['id'] == 'ParentalAgeRating':
        try:
            ratings = json.loads(values[0])['ratings']
            return '\n'.join(f'{entry["territory"]}: {entry["label"]}' for entry in ratings)
        except (ValueError, KeyError, TypeError):
            pass
    return '; '.join(values)


def clean(item, value, language=None):
    """The stored text for a typed value: '' means remove. ValueError with a plain sentence otherwise."""
    label = item['label']
    if not isinstance(value, str) or '\0' in value:
        raise ValueError(f'{label}: enter plain text.')
    value = value.strip()
    if not value:
        return ''
    if len(value) > TEXT_LIMIT:
        raise ValueError(f'{label}: use at most {TEXT_LIMIT} characters.')
    if any(ord(char) < 32 and not (item['kind'] == 'longtext' and char in '\r\n\t') for char in value):
        raise ValueError(f'{label}: control characters are not allowed.')
    kind = item['kind']
    if kind == 'flag' and value not in ('0', '1'):
        raise ValueError(f'{label}: choose yes, no or not stated.')
    if kind == 'choice' and value not in item['choices']:
        raise ValueError(f'{label}: choose one of the listed values.')
    if kind == 'multi':
        return ','.join(dict.fromkeys(part.strip() for part in value.split(',') if part.strip()))
    if kind == 'time':
        return str(parse_time(value))
    if kind == 'imdb' and not re.fullmatch(r'tt[0-9]{5,10}', value):
        raise ValueError(f'{label}: enter tt followed by digits.')
    if kind == 'eidr':
        number = eidr.normalise(value)
        if not number:
            raise ValueError(f'{label}: enter a number like 10.5240/XXXX-XXXX-XXXX-XXXX-XXXX-C. One letter or digit may be wrong.')
        return number
    if kind == 'digits' and not re.fullmatch(r'[0-9]{1,12}', value):
        raise ValueError(f'{label}: enter digits only.')
    if kind == 'count':
        if not re.fullmatch(r'[0-9]{1,3}', value) or not 1 <= int(value) <= 255:
            raise ValueError(f'{label}: enter a whole number from 1 to 255.')
        return str(int(value))
    if kind == 'language':
        return language(value) if language else value
    return value


# ------------------------------------------------------------------------------------------------------------ the editor

def _relevant(section, found, record):
    """Whether a section appears for this file."""
    has_any = any(entries(found, item) for item in FIELDS if item['section'] == section)
    if section in ('ai', 'playback'):
        return True
    if section == 'catalogue':
        return has_any or record.get('type') != 'music'
    if section in ('music', 'genre', 'stem'):
        return has_any or record.get('type') == 'music'
    return has_any


def _row(item, found, record):
    scope = entries(found, item)
    value = shown(item, scope)
    editable, note = item['editable'], ''
    needed = LYRICS_NEEDED.get(item['id'])
    if needed and not found.get(needed):
        editable, note = False, 'The file has no lyrics text of this kind.'
    row = {'id': item['id'], 'label': item['label'], 'kind': item['kind'] if editable else 'readonly',
           'value': value, 'editable': editable, 'help': item['help'], 'note': note}
    if editable and item['kind'] in ('flag', 'choice', 'multi', 'choiceText'):
        if item['kind'] == 'flag':
            choices = [{'id': '', 'label': 'Not stated'}, {'id': '1', 'label': 'Yes'}, {'id': '0', 'label': 'No'}]
        else:
            choices = [{'id': choice, 'label': choice} for choice in item['choices']]
            if item['kind'] == 'choice':
                choices.insert(0, {'id': '', 'label': 'Not set'})
        known = {choice['id'] for choice in choices}
        extra = [part.strip() for part in value.split(',')] if item['kind'] == 'multi' else [value]
        # A value the app does not know is offered as it stands, so saving never loses it.
        if item['kind'] != 'choiceText':
            choices += [{'id': part, 'label': f'Existing value ({part})'} for part in extra
                        if part and part not in known]
        row['choices'] = choices
    return row


def sections(found, record, matroska=False):
    """The file-level sections of the editor, as the app reads them. found: read()['file']."""
    result = []
    for section, title in SECTIONS:
        rows = []
        if section == 'marks':
            rows = [{'id': f'mark:{key}', 'label': words, 'kind': 'readonly', 'value': 'Yes', 'editable': False,
                     'help': '', 'note': 'This marks the whole file and is kept.'}
                    for key, (words, tag) in MARKS.items() if marked(found, key)]
        elif section == 'downloaded':
            for name, pairs in sorted(found.items()):
                spelled = pairs[0][0]
                plain = spelled[1] if isinstance(spelled, tuple) else _mkv_key(spelled)
                if DOWNLOADED_NAMES.match(plain):
                    rows.append({'id': f'downloaded:{plain}', 'label': plain, 'kind': 'readonly',
                                 'value': '; '.join(dict.fromkeys(value for _, value in pairs))[:TEXT_LIMIT],
                                 'editable': False, 'help': '', 'note': ''})
        elif _relevant(section, found, record):
            rows = [_row(item, found, record) for item in FIELDS if item['section'] == section
                    and (item['editable'] and item['id'] not in LYRICS_NEEDED or entries(found, item))]
        if rows:
            result.append({'id': section, 'title': title, 'fields': rows})
    return result


def marked(found, key):
    """True when a scope of a file switches this sound mark on (either domain or spelling)."""
    return any(str(value).strip().casefold() in ('y', 'yes', 'true', '1')
               for _, value in found.get(MARKS[key][1].casefold(), []))


def _odd(found, key):
    """True when the mark's tag is there with a value that is neither on nor off."""
    return any(str(value).strip().casefold() not in ('y', 'yes', 'true', '1', 'n', 'no', 'false', '0')
               for _, value in found.get(MARKS[key][1].casefold(), []))


def mark_scope(tags, index, audio_count):
    """The tags that speak for one audio track: its own, and the file's when it is the only audio track."""
    scope = dict(tags['tracks'].get(index, {}))
    if audio_count == 1:
        for _, tag in MARKS.values():
            key = tag.casefold()
            if key in tags['file']:
                scope[key] = scope.get(key, []) + tags['file'][key]
    return scope


def track_mark(tags, stream, audio_count, findings=()):
    """The "Made for headphones / fold-down" picker of one audio track, or None when it has nothing to show."""
    scope = mark_scope(tags, stream['index'], audio_count)
    present = [key for key in MARKS if marked(scope, key)]
    odd = [key for key in MARKS if _odd(scope, key)]
    two = stream.get('channels') == 2
    if not two and not present and not odd:
        return None
    stated = any(kind in ('dolby_headphone', 'dts_headphone') and source in ('sound', 'box')
                 for kind, source in findings)
    value = present[0] if len(present) == 1 and not odd else 'none' if not present and not odd else 'existing'
    offered = ['headphone'] if stated else list(MARKS)
    choices = [{'id': 'none', 'label': 'No mark'}] + [{'id': key, 'label': MARKS[key][0]} for key in offered]
    if value == 'existing':
        words = ' and '.join(MARKS[key][0] for key in dict.fromkeys(present + odd))
        choices.append({'id': 'existing', 'label': f'Existing value ({words})'})
    elif value not in {choice['id'] for choice in choices}:
        choices.append({'id': value, 'label': f'Existing value ({MARKS[value][0]})'})
    note = ('This mark is in the file and is kept. Only two-channel sound can be marked.' if not two else
            'The sound itself says it is processed for headphones, so it cannot be marked as binaural.' if stated else '')
    return {'value': value, 'choices': choices, 'editable': two, 'note': note}


# --------------------------------------------------------------------------------------------------------------- the save

def _spellings(item, found, matroska):
    """The names to write for a changed field: the canonical ones, and every other spelling the file already has."""
    held = [spelled for spelled, _ in entries(found, item)]
    if not matroska:
        wanted = list(item['names'])
        wanted += [spelled for spelled in held if spelled not in wanted]
        return wanted
    # EIDR has one Matroska name, EIDR, which write_matroska writes from the record (D-623).
    if item['id'] == 'EIDRId':
        return []
    wanted = [name if domain == APPLE else MKV_PREFIX + name for domain, name in item['names']]
    taken = {name.casefold() for name in wanted}
    # A catalogue ID keeps its own Matroska tag (IMDB, TMDB), which write_matroska writes from the record.
    for spelled in held:
        if spelled.casefold() not in taken and _mkv_key(spelled).casefold() not in {n.casefold() for n in item['mkv_names']}:
            wanted.append(spelled)
            taken.add(spelled.casefold())
    return wanted


def _drop_names(item, matroska):
    """Every name (casefold) that holds this field, to be removed before the new value is written."""
    names = {name.casefold() for _, name in item['names']}
    if matroska:
        names |= {(MKV_PREFIX + name).casefold() for _, name in item['names']}
        names |= {name.casefold() for name in item['mkv_names']}
    return names


def check(rows, tracks, requested, language=None):
    """Validate the requested changes against what was shown. Returns ({field id: stored text}, {track id: mark}).

    rows: the editor's file rows. tracks: the document's tracks. requested: changes['meedyaMeta']. Unchanged values are
    left out."""
    if not isinstance(requested, dict) or not set(requested) <= {'file', 'tracks'}:
        raise ValueError('Only the fields shown in the editor may be changed.')
    by_id = {row['id']: row for row in rows}
    fields, marks = {}, {}
    for key, value in (requested.get('file') or {}).items():
        row = by_id.get(key)
        if row is None or not row['editable']:
            raise ValueError('Only the fields shown in the editor may be changed.')
        if value == row['value']:
            continue
        stored = clean(BY_ID[key], value, language)
        if shown(BY_ID[key], [('', stored)] if stored else []) != row['value']:
            fields[key] = stored
    by_track = {track['id']: track.get('mark') for track in tracks if track.get('editable', True)}
    for key, value in (requested.get('tracks') or {}).items():
        mark = by_track.get(key)
        if not mark or not mark['editable']:
            raise ValueError('Only the sound marks shown in the editor may be changed.')
        if value == mark['value']:
            continue
        if value == 'existing' or value not in {choice['id'] for choice in mark['choices']}:
            raise ValueError('This track cannot be given that mark.')
        marks[key] = value
    return fields, marks


def check_together(found, fields, duration):
    """Rules across fields, applied only to a group that this save changes."""
    def value(name):
        if name in fields:
            return fields[name]
        held = [text for _, text in entries(found, BY_ID[name])]
        return held[0].strip() if held else ''

    if {'PlaybackStartMs', 'PlaybackStopMs'} & set(fields):
        start, stop = value('PlaybackStartMs'), value('PlaybackStopMs')
        if start.isdigit() and stop.isdigit() and int(start) >= int(stop):
            raise ValueError('The playback start time must be before the stop time.')
        for text in (start if 'PlaybackStartMs' in fields else '', stop if 'PlaybackStopMs' in fields else ''):
            if text and duration and int(text) > round(float(duration) * 1000):
                raise ValueError('The playback times cannot be after the end of the file.')
    stem = [item['id'] for item in FIELDS if item['section'] == 'stem']
    if set(stem) & set(fields):
        if any(value(name) for name in stem) and not value('StemRole'):
            raise ValueError('Choose a stem role, or empty every stem field.')
        index, total = value('StemIndex'), value('StemTotalCount')
        if index.isdigit() and total.isdigit() and int(index) > int(total):
            raise ValueError('The stem number cannot be more than the number of stems.')
    levels = ('GenreRoot', 'GenreSubgenre', 'GenreStyle', 'GenreSource')
    if set(levels) & set(fields) and any(value(name) for name in levels) and not value('GenreRoot'):
        raise ValueError('Enter the genre, or empty every genre level.')


def plan(tags, fields, marks, audio_count):
    """What to write. tags: read(); fields and marks: check() (marks by track id text).

    Returns {'file_remove': set of names (casefold), 'file_add': [(spelled, value)], 'tracks': {stream index:
    {'remove': set, 'add': [(spelled, value)]}}, 'fields', 'marks'}. A spelled name is (domain, name) for MP4 and a tag
    name for Matroska."""
    matroska = tags['matroska']
    remove, add, tracks = set(), [], {}

    def write(item, value):
        remove.update(_drop_names(item, matroska))
        if value:
            add.extend((spelled, value) for spelled in _spellings(item, tags['file'], matroska))

    for key, value in fields.items():
        item = BY_ID[key]
        write(item, value)
        # The readable times are always rewritten from the milliseconds.
        if key in ('PlaybackStartMs', 'PlaybackStopMs'):
            write(BY_ID[key[:-2]], format_time(value) if value else '')
    levels = ('GenreRoot', 'GenreSubgenre', 'GenreStyle')
    if set(levels) & set(fields):
        parts = [fields[name] if name in fields else next((v for _, v in entries(tags['file'], BY_ID[name])), '')
                 for name in levels]
        write(BY_ID['GenreFull'], ' > '.join(part for part in parts if part))

    for key, value in marks.items():
        index = int(key)
        names = {tag.casefold() for _, tag in MARKS.values()}
        track = {'remove': names | {(MKV_PREFIX + name).casefold() for name in names}, 'add': []}
        tracks[index] = track
        if audio_count == 1:
            # The file holds only this audio track, so file-level marks are about it too.
            remove.update(track['remove'])
        if value == 'none':
            continue
        tag = MARKS[value][1]
        if matroska:
            track['add'].append((MKV_PREFIX + tag, stereo_kind.TAG_VALUE))
        elif audio_count == 1:
            add.extend(((domain, tag), stereo_kind.TAG_VALUE) for domain in MARK_DOMAINS[value])
        else:
            track['add'].append((tag, stereo_kind.TAG_VALUE))
    return {'file_remove': remove, 'file_add': add, 'tracks': tracks, 'fields': dict(fields),
            'marks': {int(key): value for key, value in marks.items()}}


def verify(found, fields, marks, audio_count, findings=None):
    """ValueError unless the tags read back from the written file say what was asked."""
    for key, value in fields.items():
        item = BY_ID[key]
        values = {re.sub(r'^(?:movie|tv)/', '', text) for _, text in entries(found['file'], item)}
        if values != ({value} if value else set()):
            raise ValueError(f'The new value of "{item["label"]}" did not read back.')
    for index, value in marks.items():
        scope = mark_scope(found, int(index), audio_count)
        present = [key for key in MARKS if marked(scope, key)]
        if present != ([] if value == 'none' else [value]):
            raise ValueError('The sound mark did not read back.')


def summary(rows, tracks, fields, marks):
    """Short lines that say what changes, for the Run Log."""
    labels = {row['id']: row['label'] for row in rows}
    lines = [f'{labels.get(key, key)} {"removed" if not value else "set"}' for key, value in fields.items()]
    numbers = {track['id']: int(track['id']) + 1 for track in tracks}
    for key, value in marks.items():
        words = 'no mark' if value == 'none' else MARKS[value][0].lower()
        lines.append(f'Track {numbers.get(key, key)} marked {words}' if value != 'none'
                     else f'Track {numbers.get(key, key)} mark removed')
    return lines


# ------------------------------------------------------------------------------------------------------- writing helpers

def apply_mp4(current, edits):
    """The iTunes item list with the file-level free-form edits applied. current: [(box type, payload)]."""
    kept = []
    for kind, payload in current:
        if kind == b'----':
            parts = dict(library.atoms(payload))
            domain = parts.get(b'mean', b'')[4:].decode('utf-8', 'replace')
            name = parts.get(b'name', b'')[4:].decode('utf-8', 'replace')
            if domain in DOMAINS and name.casefold() in edits['file_remove']:
                continue
        kept.append((kind, payload))
    return kept + [(b'----', library.freeform(name, value, domain.encode())) for (domain, name), value in edits['file_add']]
