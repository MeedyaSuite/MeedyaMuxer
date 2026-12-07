# The list of details a copy or join will not keep, as items a person can read (#217, #218, D-113).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""One list of loss items, used by the inspection, the job's approval, the run log and the join check.

Everything the worker knows about a lost detail is a short phrase (what `inventory.losses`, `timecode_losses`,
`recording_details` and the other checks return). This module turns a phrase into an item with a track heading,
the plain name of the detail, its value, what changes for a person and how serious it is. The item's `id` is the
phrase without the bracketed detail at its end, and it is the only thing an approval is matched on: what is shown
is exactly what is approved (D-113).

Nothing here runs a program or reads a file.
"""
import re
import unicodedata

CANNOT, PLAYBACK, COSMETIC = 'unrecoverable', 'playback', 'cosmetic'
SEVERITY_ORDER = (CANNOT, PLAYBACK, COSMETIC)
SEVERITY_WORDS = {CANNOT: 'Cannot be recovered', PLAYBACK: 'Affects playback or quality', COSMETIC: 'Cosmetic'}

# kind -> (the plain name of the detail, severity, what changes for a person). {c} is the output format.
KINDS = {
    'title': ('Name', COSMETIC, 'Not kept. Players will show their own label, such as "English · 7.1".'),
    'language-region': ('Regional language', COSMETIC,
                        'Not kept. It becomes the plain language, such as en instead of en-GB. Players that choose a '
                        'track by region treat it as the plain language.'),
    'language': ('Language', PLAYBACK,
                 'Not kept. Players cannot tell which language this track is in, so they cannot choose it by language.'),
    'chroma-location': ('Colour sample position (chroma location)', PLAYBACK,
                        'Not kept. Players will assume "left", which can move colour edges by half a pixel. Most '
                        'people cannot see it.'),
    'field-order': ('Field order of interlaced video', PLAYBACK,
                    'Not kept. Players may show the two halves of each interlaced picture in the wrong order, which '
                    'makes moving edges shake.'),
    'sound-start-delay': ('Start delay of the sound', PLAYBACK,
                          'Not kept. The sound may start slightly early or late against the picture.'),
    'captions-flag': ('Closed captions flag', PLAYBACK,
                      'Not kept. Players may not offer the closed captions that are inside the video.'),
    'film-grain-flag': ('Film grain flag', PLAYBACK,
                        'Not kept. Players will not know to add the film grain back when they show the picture.'),
    'track-flag': ('Track flag', PLAYBACK,
                   'Not kept. Players will not know this track is the default, forced or described one.'),
    'track-text': ('Track note', COSMETIC,
                   'Not kept in {c}. MP4 and MOV have no place for a per-track text note that players and tools read. '
                   'The note stays in the original, and you can keep it by saving as MKV.'),
    'file-tag': ('Tag', COSMETIC,
                 'Not kept. Library apps will not show it. You can type it back in on the Metadata tab.'),
    'chapters': ('Chapters', PLAYBACK, 'Not kept. Players will show a different list of chapters.'),
    'chapter-sets': ('Chapter set', PLAYBACK,
                     'Not kept in {c}. Players will show only the first chapter set; the others are not written.'),
    'chapter-ordered': ('Ordered chapter set', PLAYBACK,
                        'Not kept in {c}. The set plays its chapters in a set order, and {c} cannot hold that, so the '
                        'set is left out instead of being written as ordinary chapters.'),
    'chapter-nesting': ('Sub-chapters', PLAYBACK,
                        'Not kept in {c}. Players will show only the chapters at the top level.'),
    'chapter-languages': ('Chapter names in another language', COSMETIC,
                          'Not kept in {c}. Players will show the chapter names in the main language only.'),
    'chapter-language-detail': ('Language detail of chapter names', COSMETIC,
                                'Not kept in {c}. Players will not know which language, region or script the chapter '
                                'names are in.'),
    'chapter-pictures': ('Chapter picture', COSMETIC,
                         'Not kept in {c}. Players will show this chapter without its picture.'),
    'cover-converted': ('Cover picture converted', COSMETIC,
                        'Changed so that {c} can hold it. The picture looks the same apart from the change named; the '
                        'original file is not touched.'),
    'tag-frames': ('Tag frame', COSMETIC,
                   'Not kept in {c}. The tag is written as version 2.3 so that players find the chapters, and 2.3 has no '
                   'form for this frame.'),
    'chapter-hidden': ('Hidden or disabled chapters', COSMETIC,
                       'Not kept in {c}. The chapters you hid or disabled are left out, so players do not show them.'),
    'chapter-parts': ('Chapter pictures and links', COSMETIC,
                      'Not kept in {c}. Players will show these chapters without the picture or link they had.'),
    'chapter-ids': ('Chapter IDs', COSMETIC,
                    'Not kept in {c}. Tags or links that name a chapter by its ID will not find it.'),
    'programmes': ('Channels in one recording', PLAYBACK,
                   'Not kept. The channels of the recording are mixed into one file.'),
    'longer-sound': ('Sound that runs longer than the first track', PLAYBACK,
                     'Not kept exactly. It is lined up with edit lists, which Apple\'s players keep in step, but '
                     'FFmpeg-based players can lose about the first fiftieth of a second of that track after each join. '
                     'Choose MKV if you use such a player.'),
    'subtitle-left-out': ('Subtitle track', PLAYBACK,
                          'Not kept in this copy. Players will not offer these subtitles.'),
    'subtitle-styling': ('Styling of MP4 text subtitles', PLAYBACK,
                         'Not kept. Fonts, sizes, colours and positions are lost; the text, timing, bold, italic and '
                         'underline are kept.'),
    'reel-name': ('Reel name', CANNOT,
                  'Not kept in {c}. Editing apps that find the original footage by reel name will not find it. MOV '
                  'keeps it.'),
    'timecode-tag': ('Time code detail', CANNOT,
                     'Not kept. Editing apps will not see this time code detail. Only the original keeps it.'),
    'recording-detail': ('Recording detail', CANNOT,
                         'Not kept. Photos and maps, or editing apps, will not know this detail of the recording. Only '
                         'the original keeps it.'),
    'matroska-structure': ('Matroska detail', CANNOT,
                           'Not kept. The new file has no place for this detail of the Matroska structure. Only the '
                           'original keeps it.'),
    'unreadable': ('Recording details that could not be read', CANNOT,
                   'They could not be read, so they may not be kept. Only the original is sure to keep them.'),
    'video-units': ('Messages or setup data inside the video', CANNOT,
                    'Not kept. This cannot be agreed to: the video itself would change.'),
    'video-track-count': ('Number of video tracks', CANNOT, 'Not kept. This cannot be agreed to.'),
    'other': ('Other detail', CANNOT, 'Not kept. Only the original keeps it.'),
}

# kind -> ('predicted', the rule that predicts it) or ('cannot be predicted', why). Every kind of phrase that
# `inventory.losses` and the other checks can produce has an entry here, and tests/test_loss_items.py fails when one
# is added without one. A loss that cannot be predicted is found by the check after the copy, and stops the job
# with nothing saved until a person has been shown it (MEEDYA_UNAGREED_LOSSES).
PREDICTION = {
    'title': ('predicted', 'never for MP4 or MOV remuxes (FFmpeg and the app write the name as the handler name and as '
                           'the name entry); the check after the copy accepts both'),
    'language-region': ('predicted', 'only where the path cannot write it back: joins to MP4 or MOV, read with mkvmerge '
                                     'for MKV clips; remuxes write it back (D-080)'),
    'language': ('cannot be predicted', 'the plain language code is kept by every format this app writes'),
    'chroma-location': ('predicted', 'MKV to MP4 or MOV, when the wrapper\'s value differs from the video\'s own '
                                     'statement and cannot be written back'),
    'field-order': ('cannot be predicted', 'known only from the written file'),
    'sound-start-delay': ('cannot be predicted', 'known only from the written file'),
    'captions-flag': ('cannot be predicted', 'known only from the written file'),
    'film-grain-flag': ('cannot be predicted', 'known only from the written file'),
    'track-flag': ('cannot be predicted', 'known only from the written file'),
    'track-text': ('predicted', 'an MKV source whose track holds a Source, Description or Comment note, going to MP4 or '
                                'MOV (plain text tags the editor shows; MKV keeps them)'),
    'file-tag': ('cannot be predicted', 'which tags a muxer writes is known only from the written file'),
    'chapters': ('predicted', 'joins to MP4 or MOV with chapter structure; remuxes name it only after the copy'),
    'chapter-sets': ('predicted', 'chapters.losses_for: every chapter set after the first, for MP4, M4A, MOV, MP3, OGG, FLAC'),
    'chapter-ordered': ('predicted', 'chapters.losses_for: every ordered chapter set, for MP4, M4A, MOV, MP3, OGG, FLAC (D-241)'),
    'chapter-nesting': ('predicted', 'chapters.losses_for: each top-level chapter that has sub-chapters, same outputs'),
    'chapter-languages': ('predicted', 'chapters.losses_for: names in a language the output cannot hold (D-121)'),
    'chapter-language-detail': ('predicted', 'chapters.losses_for: the language, region or script of chapter names that WebM, MP3, FLAC and Ogg cannot hold'),
    'cover-converted': ('predicted', 'remux and audio export: a carried cover the output cannot hold, converted by '
                                      'image_rules.prepare (IL6, D-131)'),
    'chapter-pictures': ('predicted', 'chapters.losses_for: one for each chapter picture the output cannot hold (D-125)'),
    'tag-frames': ('predicted', 'chapter_files.check_job: each frame of a version 2.4 MP3 tag that has no 2.3 form (D-127)'),
    'chapter-hidden': ('predicted', 'chapters.losses_for: hidden or disabled chapters of the first set'),
    'chapter-ids': ('predicted', 'chapters.losses_for: when the chapters came from Matroska'),
    'chapter-parts': ('predicted', 'chapters.losses_for: pictures and links of MP3 chapter frames the output cannot hold'),
    'programmes': ('cannot be predicted', 'a recording with several programmes is split into one file each'),
    'longer-sound': ('predicted', 'joins to MP4 or MOV where a later sound track runs longer'),
    'subtitle-left-out': ('cannot be predicted', 'named by the track plan, not by the check after the copy'),
    'subtitle-styling': ('predicted', 'joins of clips that hold MP4 text subtitles'),
    'reel-name': ('predicted', 'time code tracks that carry a reel name, going to MP4'),
    'timecode-tag': ('predicted', 'time code tracks that carry other tags'),
    'recording-detail': ('predicted', 'recording_details.expected_loss for the chosen format'),
    'matroska-structure': ('predicted', 'matroska_keep.expected_losses for an MKV copy of an MKV'),
    'unreadable': ('predicted', 'when the details cannot be read for the prediction'),
    'video-units': ('cannot be predicted', 'a hard refusal that cannot be approved'),
    'video-track-count': ('cannot be predicted', 'a hard refusal that cannot be approved'),
    'other': ('cannot be predicted', 'a detail no rule names'),
}
# Kinds that are never approvable: a loss of these stops the job whatever has been agreed.
NEVER_APPROVED = {'video-units', 'video-track-count'}

# What older apps were offered as one approval for every other detail (#177). It approves nothing now (D-113).
LEGACY_CLASS = 'other details of the tracks and the file that this format cannot hold, named in the run log'

PRETTY = {'topleft': 'top-left', 'bottomleft': 'bottom-left', 'top': 'top', 'bottom': 'bottom', 'left': 'left',
          'center': 'centre', 'unspecified': 'unspecified'}


def predicted_name(name):
    """A loss named without the detail in brackets at its end, which is how a prediction names it (#195)."""
    return re.sub(r'\s*\([^()]*\)\s*$', '', name)


def detail_in_brackets(phrase):
    found = re.search(r'\(([^()]*)\)\s*$', phrase)
    return found[1] if found else ''


def _matroska_words():
    try:
        import matroska_keep
        return set(matroska_keep.WORDS.values())
    except (ImportError, AttributeError):
        return set()


def classify(phrase):
    """(kind, track type, track number or None, rest of the phrase) for a loss phrase."""
    text = phrase.strip()
    track = re.match(r'^(video|audio|subtitle|data|attachment|time code) track (\d+): (.*)$', text, re.S)
    if track:
        kind_of_track, number, rest = track[1], int(track[2]), track[3]
        low = rest.lower()
        if kind_of_track == 'time code':
            return ('reel-name' if low.startswith('reel name') else 'timecode-tag'), 'time code', number, rest
        table = (('field order', 'field-order'), ('chroma location', 'chroma-location'),
                 ('start delay of the sound', 'sound-start-delay'), ('closed captions flag', 'captions-flag'),
                 ('film grain flag', 'film-grain-flag'), ('language', 'language'), ('title', 'title'),
                 ('track note', 'track-text'))
        for start, kind in table:
            if low.startswith(start):
                return kind, kind_of_track, number, rest
        if 'inside the video' in low:
            return 'video-units', kind_of_track, number, rest
        return 'other', kind_of_track, number, rest
    low = text.lower()
    found = re.match(r'^the (regional )?language of (audio|video|subtitle) track (\d+)$', low)
    if found:
        return ('language-region' if found[1] else 'language'), found[2], int(found[3]), text
    found = re.match(r'^(.*) flag on track (\d+)$', low)
    if found:
        return 'track-flag', None, int(found[2]), text
    if re.match(r'^\d+ video track\(s\) of the first clip became \d+', low):
        return 'video-track-count', 'video', None, text
    for start, kind in (('cover picture converted:', 'cover-converted'), ('chapter set ', 'chapter-sets'), ('chapter ordered:', 'chapter-ordered'), ('chapter nesting:', 'chapter-nesting'),
                        ('chapter languages:', 'chapter-languages'), ('chapter picture:', 'chapter-pictures'), ('chapter language detail:', 'chapter-language-detail'),
                        ('chapter hidden:', 'chapter-hidden'),
                        ('chapter ids ', 'chapter-ids'), ('chapter pictures:', 'chapter-parts'), ('tag frame:', 'tag-frames')):
        if low.startswith(start):
            return kind, None, None, text
    if low in ('chapters', 'the chapters') or low.startswith('chapters'):
        return 'chapters', None, None, text
    if re.match(r'^\d+ programmes', low):
        return 'programmes', None, None, text
    if low.startswith('file tag '):
        return 'file-tag', None, None, text
    if low == 'the styling of mp4 text subtitles':
        return 'subtitle-styling', None, None, text
    if low == 'recording details that could not be read':
        return 'unreadable', None, None, text
    if 'longer than the first' in low:
        return 'longer-sound', None, None, text
    words = _matroska_words()
    if text in words or any(text.startswith(word + ' of track') for word in words):
        return 'matroska-structure', None, None, text
    # Anything else that reached here named a recording detail by its own name (device, lens, place, date, ...).
    return 'recording-detail', None, None, text


def track_label(stream, number, type_word=None):
    """A heading such as 'Audio track 2 · eng · truehd 7.1' for a probed stream (or a bare one when it is None)."""
    word = (type_word or (stream or {}).get('codec_type') or 'track').capitalize()
    heading = f'{word} track {number}'
    if not stream:
        return heading
    parts = [heading]
    language = (stream.get('tags') or {}).get('language')
    if language and language != 'und':
        parts.append(language)
    codec = str(stream.get('codec_name') or '').upper()
    if stream.get('codec_type') == 'video' and stream.get('width'):
        codec = f'{codec} {stream["width"]}×{stream.get("height")}'.strip()
    elif stream.get('codec_type') == 'audio' and stream.get('channel_layout'):
        codec = f'{codec} {stream["channel_layout"]}'.strip()
    if codec:
        parts.append(codec)
    return ' · '.join(parts)


def _value(kind, rest, stream):
    held = detail_in_brackets(rest)
    if kind in ('chroma-location', 'field-order', 'captions-flag', 'film-grain-flag'):
        old = held.split(' became ')[0] if held else ''
        if not old and stream:
            old = str(stream.get('chroma_location') or stream.get('field_order') or '') if kind in (
                'chroma-location', 'field-order') else ''
        return PRETTY.get(old, old)
    if kind == 'sound-start-delay':
        return held.replace(' became ', ', then ')
    if kind == 'track-text':
        return held
    if kind in ('title', 'language'):
        return held or (((stream or {}).get('tags') or {}).get(kind, ''))
    if kind == 'reel-name':
        return held
    if kind == 'cover-converted':
        return rest.split(':', 1)[-1].strip()
    if kind in ('file-tag', 'timecode-tag'):
        return rest.split(':', 1)[-1].strip() if kind == 'timecode-tag' else rest.removeprefix('file tag ').strip()
    return ''


# Kinds whose detail the .meedyameta file beside the saved file keeps when the sidecar is on (D-256, #410).
SIDECAR_KEPT = {'chapter-pictures': ' Kept in a .meedyameta file beside the saved file, not inside it.'}


def make_item(phrase, movie=None, container='', file='', value=None, kind=None, sidecar=False):
    """One loss item for a phrase. `movie` (a probe) supplies the track heading and the value when it has them.

    With `sidecar=True` the text of a detail that the .meedyameta file keeps says where (D-256): the loss is still listed,
    approved and counted exactly as before, because what the output file itself holds has not changed."""
    found, track_type, number, rest = classify(phrase)
    kind = kind or found
    detail, severity, effect = KINDS[kind]
    stream = None
    if movie is not None and number is not None:
        stream = next((s for s in movie.get('streams', []) if s.get('index') == number - 1), None)
    shown = _value(kind, rest, stream) if value is None else value
    named = predicted_name(phrase)
    if kind == 'file-tag' and shown:
        detail, shown = f'Tag "{shown}"', (((movie or {}).get('format') or {}).get('tags') or {}).get(shown, '')
    elif kind == 'track-text':
        detail = f'Track note "{rest.split("track note ", 1)[-1].split(" (", 1)[0].strip()}"'
    elif kind == 'timecode-tag' and shown:
        detail, shown = f'Time code detail "{shown}"', ''
    elif kind in ('chapter-sets', 'chapter-ordered', 'chapter-nesting', 'chapter-languages', 'chapter-language-detail', 'chapter-pictures',
                  'chapter-hidden', 'chapter-ids', 'chapter-parts', 'tag-frames',
                  'recording-detail', 'matroska-structure', 'video-units', 'video-track-count', 'other'):
        detail = named[:1].upper() + named[1:]
    scope = 'track' if number is not None else 'file'
    label = (track_label(stream, number, track_type if track_type != 'time code' else 'time code')
             if number is not None else 'Whole file')
    effect = effect.format(c=container or 'this format') + (SIDECAR_KEPT.get(kind, '') if sidecar else '')
    item = {'id': predicted_name(phrase), 'file': file, 'scope': scope, 'track': number, 'trackLabel': label,
            'kind': kind, 'detail': detail, 'value': shown, 'effect': effect, 'severity': severity}
    item['text'] = text_of(item)
    return item


# Characters that change which way text reads: they are dropped from anything printed or shown.
BIDI_CONTROLS = set('\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069')


def clean(text):
    """Text from a file's own tags or names, made safe to print on one line of the run log. A line break or other
    control character is written as a visible escape (so a tag value cannot start a line of its own, such as a fake
    MEEDYA_UNAGREED_LOSSES line), and characters that reverse the reading direction are dropped."""
    out = []
    for character in str(text):
        if character in BIDI_CONTROLS:
            continue
        if unicodedata.category(character) == 'Cc' or character in '\u2028\u2029':
            out.append(character.encode('unicode_escape').decode('ascii'))
        else:
            out.append(character)
    return ''.join(out)


def text_of(item):
    """The full line, used by Copy List and the run log."""
    value = f': {clean(item["value"])}' if item.get('value') else ''
    where = f'{clean(item["file"])}: ' if item.get('file') else ''
    return (f'{where}{clean(item["trackLabel"])} — {clean(item["detail"])}{value}. {item["effect"]} '
            f'[{SEVERITY_WORDS[item["severity"]]}]')


def sort_items(items):
    """Cannot be recovered first, then affects playback or quality, then cosmetic; by file and track within a level."""
    def level(item):
        return SEVERITY_ORDER.index(item['severity']) if item.get('severity') in SEVERITY_ORDER else 0

    return sorted(items, key=lambda item: (level(item), item.get('file') or '', item.get('track') or 0,
                                           item.get('id') or ''))


def items_from_phrases(phrases, movie=None, container='', file='', sidecar=False):
    """Items for phrases, one per distinct id, in the order of the severity table. `sidecar` adds where a kept detail is kept (see make_item)."""
    seen, items = set(), []
    for phrase in phrases:
        item = make_item(phrase, movie, container, file, sidecar=sidecar)
        if item['id'] in seen:
            continue
        seen.add(item['id'])
        items.append(item)
    return sort_items(items)


def ids(items):
    return [item['id'] for item in items]


def never_approved(phrase):
    return classify(phrase)[0] in NEVER_APPROVED


def block(items):
    """The run-log lines for the details agreed before a copy started (empty when none were)."""
    if not items:
        return []
    return [f'Details this copy will not keep, agreed before it started ({len(items)}):',
            *[f'- {item["text"]}' for item in items]]
