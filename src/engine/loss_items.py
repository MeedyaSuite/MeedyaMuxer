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
# re: regular expressions, used to pick a loss phrase apart (https://docs.python.org/3/library/re.html).
import re
# unicodedata.category tells control characters from ordinary ones when cleaning text for the run log.
import unicodedata

# The three severity levels, from worst to mildest. The string values are stored in items and shown in JSON, so keep them stable.
CANNOT, PLAYBACK, COSMETIC = 'unrecoverable', 'playback', 'cosmetic'
# Sort order for items: worst first.
SEVERITY_ORDER = (CANNOT, PLAYBACK, COSMETIC)
# The words shown to a person for each severity level, used in the item text.
SEVERITY_WORDS = {CANNOT: 'Cannot be recovered', PLAYBACK: 'Affects playback or quality', COSMETIC: 'Cosmetic'}

# kind -> (the plain name of the detail, severity, what changes for a person). {c} is the output format.
# Table of every kind of loss. Each entry is: kind -> (plain name of the detail, severity, what changes for a person).
# {c} in the text is replaced with the output format name by make_item. Plain wording is deliberate: it is shown to the owner when they approve a loss (D-113).
KINDS = {
    # Track name.
    'title': ('Name', COSMETIC, 'Not kept. Players will show their own label, such as "English · 7.1".'),
    # Region part of a language code (en-GB becomes en).
    'language-region': ('Regional language', COSMETIC,
                        'Not kept. It becomes the plain language, such as en instead of en-GB. Players that choose a '
                        'track by region treat it as the plain language.'),
    # Whole language code lost.
    'language': ('Language', PLAYBACK,
                 'Not kept. Players cannot tell which language this track is in, so they cannot choose it by language.'),
    # Where colour samples sit relative to brightness samples in the picture.
    'chroma-location': ('Colour sample position (chroma location)', PLAYBACK,
                        'Not kept. Players will assume "left", which can move colour edges by half a pixel. Most '
                        'people cannot see it.'),
    # Which half of an interlaced picture comes first.
    'field-order': ('Field order of interlaced video', PLAYBACK,
                    'Not kept. Players may show the two halves of each interlaced picture in the wrong order, which '
                    'makes moving edges shake.'),
    # Offset of the sound start against the picture.
    'sound-start-delay': ('Start delay of the sound', PLAYBACK,
                          'Not kept. The sound may start slightly early or late against the picture.'),
    # Flag saying the video carries closed captions inside its pictures.
    'captions-flag': ('Closed captions flag', PLAYBACK,
                      'Not kept. Players may not offer the closed captions that are inside the video.'),
    # Flag saying film grain is to be re-added when playing.
    'film-grain-flag': ('Film grain flag', PLAYBACK,
                        'Not kept. Players will not know to add the film grain back when they show the picture.'),
    # Default / forced / described track flags.
    'track-flag': ('Track flag', PLAYBACK,
                   'Not kept. Players will not know this track is the default, forced or described one.'),
    # Free text notes attached to a track (Matroska tags such as Source, Description, Comment).
    'track-text': ('Track note', COSMETIC,
                   'Not kept in {c}. MP4 and MOV have no place for a per-track text note that players and tools read. '
                   'The note stays in the original, and you can keep it by saving as MKV.'),
    # A tag on the whole file.
    'file-tag': ('Tag', COSMETIC,
                 'Not kept. Library apps will not show it. You can type it back in on the Metadata tab.'),
    # The chapter list itself.
    'chapters': ('Chapters', PLAYBACK, 'Not kept. Players will show a different list of chapters.'),
    # Matroska editions: more than one chapter set.
    'chapter-sets': ('Chapter set', PLAYBACK,
                     'Not kept in {c}. Players will show only the first chapter set; the others are not written.'),
    # Matroska ordered chapters (a playback order that differs from the file order; see D-241 in PREDICTION).
    'chapter-ordered': ('Ordered chapter set', PLAYBACK,
                        'Not kept in {c}. The set plays its chapters in a set order, and {c} cannot hold that, so the '
                        'set is left out instead of being written as ordinary chapters.'),
    # Chapters inside chapters.
    'chapter-nesting': ('Sub-chapters', PLAYBACK,
                        'Not kept in {c}. Players will show only the chapters at the top level.'),
    # Chapter names in more than one language.
    'chapter-languages': ('Chapter names in another language', COSMETIC,
                          'Not kept in {c}. Players will show the chapter names in the main language only.'),
    # Region and script of chapter name languages.
    'chapter-language-detail': ('Language detail of chapter names', COSMETIC,
                                'Not kept in {c}. Players will not know which language, region or script the chapter '
                                'names are in.'),
    # A picture attached to a chapter.
    'chapter-pictures': ('Chapter picture', COSMETIC,
                         'Not kept in {c}. Players will show this chapter without its picture.'),
    # Cover art that had to be converted (not lost) so the output can hold it.
    'cover-converted': ('Cover picture converted', COSMETIC,
                        'Changed so that {c} can hold it. The picture looks the same apart from the change named; the '
                        'original file is not touched.'),
    # ID3 tag frames with no version 2.3 form (MP3 output).
    'tag-frames': ('Tag frame', COSMETIC,
                   'Not kept in {c}. The tag is written as version 2.3 so that players find the chapters, and 2.3 has no '
                   'form for this frame.'),
    # An attached file (XML note, font, text file) that MP4 and MOV have no place for (#543).
    'attachment-left-out': ('Attached file', PLAYBACK,
                            'Not kept in {c}. MP4 and MOV have no place for attached files; the file is not copied into the '
                            'new file. Your original is not changed, and only the original keeps it.'),
    # Chapters marked hidden or disabled.
    'chapter-hidden': ('Hidden or disabled chapters', COSMETIC,
                       'Not kept in {c}. The chapters you hid or disabled are left out, so players do not show them.'),
    # Pictures and links on MP3 chapter frames.
    'chapter-parts': ('Chapter pictures and links', COSMETIC,
                      'Not kept in {c}. Players will show these chapters without the picture or link they had.'),
    # The IDs that Matroska chapters carry.
    'chapter-ids': ('Chapter IDs', COSMETIC,
                    'Not kept in {c}. Tags or links that name a chapter by its ID will not find it.'),
    # Several programmes (channels) in one recording; the output is split into one file each.
    'programmes': ('Channels in one recording', PLAYBACK,
                   'Not kept. The channels of the recording are mixed into one file.'),
    # A later audio track longer than the first track of a join.
    'longer-sound': ('Sound that runs longer than the first track', PLAYBACK,
                     'Not kept exactly. It is lined up with edit lists, which Apple\'s players keep in step, but '
                     'FFmpeg-based players can lose about the first fiftieth of a second of that track after each join. '
                     'Choose MKV if you use such a player.'),
    # A subtitle track the plan leaves out.
    'subtitle-left-out': ('Subtitle track', PLAYBACK,
                          'Not kept in this copy. Players will not offer these subtitles.'),
    # Style information in MP4 text subtitles.
    'subtitle-styling': ('Styling of MP4 text subtitles', PLAYBACK,
                         'Not kept. Fonts, sizes, colours and positions are lost; the text, timing, bold, italic and '
                         'underline are kept.'),
    # Reel name inside a time code track.
    'reel-name': ('Reel name', CANNOT,
                  'Not kept in {c}. Editing apps that find the original footage by reel name will not find it. MOV '
                  'keeps it.'),
    # Other tags inside a time code track.
    'timecode-tag': ('Time code detail', CANNOT,
                     'Not kept. Editing apps will not see this time code detail. Only the original keeps it.'),
    # Details of the recording itself: device, lens, place, date.
    'recording-detail': ('Recording detail', CANNOT,
                         'Not kept. Photos and maps, or editing apps, will not know this detail of the recording. Only '
                         'the original keeps it.'),
    # Matroska structure that an MKV copy cannot repeat.
    'matroska-structure': ('Matroska detail', CANNOT,
                           'Not kept. The new file has no place for this detail of the Matroska structure. Only the '
                           'original keeps it.'),
    # The details could not be read, so the check cannot say what is kept.
    'unreadable': ('Recording details that could not be read', CANNOT,
                   'They could not be read, so they may not be kept. Only the original is sure to keep them.'),
    # Never approvable: the video bitstream itself would change.
    'video-units': ('Messages or setup data inside the video', CANNOT,
                    'Not kept. This cannot be agreed to: the video itself would change.'),
    # Never approvable: a join lost video tracks.
    'video-track-count': ('Number of video tracks', CANNOT, 'Not kept. This cannot be agreed to.'),
    # A converted clip that states no sound label (such as the dialogue level) is given the matched file's value (D-567, D-572): nothing of the clip's is lost.
    'sound-label-given': ('Sound label given', PLAYBACK,
                          'Not stated by this clip, so the converted sound carries the value of the matched file, which is the longest input file '
                          '(the film). When the film states none, nothing is added and the sound plays as it is. Your original is not changed.'),
    # Fallback kind, only used when no rule above matched.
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
    'attachment-left-out': ('predicted', 'remux of an MKV with an attached file that is not a convertible picture, going to MP4 or MOV (#543)'),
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
    'sound-label-given': ('predicted', 'join_copy_label_losses: a converted clip that states no dialogue level beside a film that states one (D-567)'),
    'other': ('cannot be predicted', 'a detail no rule names'),
}
# Kinds that are never approvable: a loss of these stops the job whatever has been agreed.
# Kinds that an approval can never cover (see classify and never_approved).
NEVER_APPROVED = {'video-units', 'video-track-count'}

# What older apps were offered as one approval for every other detail (#177). It approves nothing now (D-113).
# Wording of an old blanket approval kept so old settings are still recognised; it approves nothing now (D-113).
LEGACY_CLASS = 'other details of the tracks and the file that this format cannot hold, named in the run log'

# Plain-English names for FFmpeg chroma location values, used when showing a detail's old value to a person.
PRETTY = {'topleft': 'top-left', 'bottomleft': 'bottom-left', 'top': 'top', 'bottom': 'bottom', 'left': 'left',
          'center': 'centre', 'unspecified': 'unspecified'}


# Strip the trailing bracketed detail from a loss phrase, giving the id used for matching an approval.
# Input: a phrase string. Output: the phrase without a final '(...)' group. Pure function.
def predicted_name(name):
    """A loss named without the detail in brackets at its end, which is how a prediction names it (#195)."""
    # re.sub removes optional spaces plus one final group in brackets that contains no brackets; the '$' anchors it to the end.
    return re.sub(r'\s*\([^()]*\)\s*$', '', name)


# Return the text of the final '(...)' group of a phrase, or '' when there is none.
# This is the old/new value that the checks put in brackets. Pure function.
def detail_in_brackets(phrase):
    # Match the last bracketed group at the end of the phrase; found is None when there is no match.
    found = re.search(r'\(([^()]*)\)\s*$', phrase)
    # A match object can be indexed: [1] is the text inside the brackets.
    return found[1] if found else ''


# Return the set of Matroska detail names known to matroska_keep, or an empty set when that module is not importable.
# The import is inside the function so this module still loads on its own (reason not recorded; likely to avoid a circular import).
def _matroska_words():
    # Late import so loading this module does not require matroska_keep.
    try:
        # Imported here, not at the top (see the function comment).
        import matroska_keep
        # WORDS maps keys to the plain phrases used in loss text; only the phrases are needed.
        return set(matroska_keep.WORDS.values())
    # A missing module or a missing WORDS table means there are no known Matroska words; treat as none rather than fail.
    except (ImportError, AttributeError):
        # Empty set: nothing will be classified as matroska-structure.
        return set()


# Work out what kind of loss a phrase describes.
# Input: a loss phrase as written by the checks. Output: (kind, track type or None, track number or None, the rest
# of the phrase). Pure; never raises. Order of the tests matters: the first matching rule wins and 'recording-detail'
# is the fallback.
def classify(phrase):
    """(kind, track type, track number or None, rest of the phrase) for a loss phrase."""
    # Remove surrounding whitespace so the patterns below can anchor with ^ and $.
    text = phrase.strip()
    # Phrases about a track look like 'audio track 2: title (...)'; re.S lets '.' also match newlines inside the text.
    track = re.match(r'^(video|audio|subtitle|data|attachment|time code) track (\d+): (.*)$', text, re.S)
    # The phrase names a track, so classify by the wording after the colon.
    if track:
        # Split the match: the track type word, the track number, and what follows the colon.
        kind_of_track, number, rest = track[1], int(track[2]), track[3]
        # Lower-case copy for case-insensitive prefix tests.
        low = rest.lower()
        # Time code tracks have only two loss kinds: a reel name or any other tag.
        if kind_of_track == 'time code':
            # Reel name vs other time code tag.
            return ('reel-name' if low.startswith('reel name') else 'timecode-tag'), 'time code', number, rest
        # Prefixes of the wording after the colon, mapped to the kind they mean. Longer, more specific text comes first.
        table = (('field order', 'field-order'), ('chroma location', 'chroma-location'),
                 ('start delay of the sound', 'sound-start-delay'), ('closed captions flag', 'captions-flag'),
                 ('film grain flag', 'film-grain-flag'), ('language', 'language'), ('title', 'title'),
                 ('track note', 'track-text'))
        # Try each prefix in order.
        for start, kind in table:
            # First prefix that matches decides the kind.
            if low.startswith(start):
                # Return with the track type and number.
                return kind, kind_of_track, number, rest
        # Messages or setup data carried in the video stream itself (never approvable).
        if 'inside the video' in low:
            # Video units kind.
            return 'video-units', kind_of_track, number, rest
        # A sound label the converted clip is given (a track with no label of its own, 'no dialogue level label in clip 2 (given ...)').
        if low.startswith('no ') and ' label in clip ' in low and detail_in_brackets(rest).lower().startswith('given the matched file'):
            # The label kind that loses nothing.
            return 'sound-label-given', kind_of_track, number, rest
        # No rule knew this wording; classify as 'other'.
        return 'other', kind_of_track, number, rest
    # Lower-case copy for the phrases that do not name a track first.
    low = text.lower()
    # 'the language of audio track 2' or 'the regional language of ...': group 1 is present only for the regional form.
    found = re.match(r'^the (regional )?language of (audio|video|subtitle) track (\d+)$', low)
    # Matched a language phrase.
    if found:
        # Regional form is its own kind, because losing only the region is milder than losing the language.
        return ('language-region' if found[1] else 'language'), found[2], int(found[3]), text
    # '<name> flag on track N': a default, forced or similar flag.
    found = re.match(r'^(.*) flag on track (\d+)$', low)
    # Matched a flag phrase.
    if found:
        # Track flag kind; the flag name is in the text.
        return 'track-flag', None, int(found[2]), text
    # 'N video track(s) of the first clip became M' means a join lost video tracks.
    if re.match(r'^\d+ video track\(s\) of the first clip became \d+', low):
        # This kind can never be approved.
        return 'video-track-count', 'video', None, text
    # Prefixes of the chapter and picture phrases, mapped to kinds. Several are tested by prefix because the text after them varies.
    for start, kind in (('cover picture converted:', 'cover-converted'), ('attached file not kept:', 'attachment-left-out'), ('chapter set ', 'chapter-sets'), ('chapter ordered:', 'chapter-ordered'), ('chapter nesting:', 'chapter-nesting'),
                        ('chapter languages:', 'chapter-languages'), ('chapter picture:', 'chapter-pictures'), ('chapter language detail:', 'chapter-language-detail'),
                        ('chapter hidden:', 'chapter-hidden'),
                        ('chapter ids ', 'chapter-ids'), ('chapter pictures:', 'chapter-parts'), ('tag frame:', 'tag-frames')):
        # First matching prefix wins.
        if low.startswith(start):
            # These losses belong to the file, not one track, so there is no track type or number.
            return kind, None, None, text
    # The plain chapters phrase (including longer wording that begins with 'chapters').
    if low in ('chapters', 'the chapters') or low.startswith('chapters'):
        # Chapters kind.
        return 'chapters', None, None, text
    # 'N programmes' for a recording that holds several programmes.
    if re.match(r'^\d+ programmes', low):
        # Programmes kind.
        return 'programmes', None, None, text
    # A tag on the whole file.
    if low.startswith('file tag '):
        # File tag kind.
        return 'file-tag', None, None, text
    # Exact phrase for lost MP4 text subtitle styling.
    if low == 'the styling of mp4 text subtitles':
        # Subtitle styling kind.
        return 'subtitle-styling', None, None, text
    # Exact phrase used when recording details cannot be read.
    if low == 'recording details that could not be read':
        # Unreadable kind.
        return 'unreadable', None, None, text
    # A later sound track longer than the first (join to MP4/MOV).
    if 'longer than the first' in low:
        # Longer sound kind.
        return 'longer-sound', None, None, text
    # Known Matroska structure names (empty if matroska_keep is unavailable).
    words = _matroska_words()
    # An exact name, or a name followed by ' of track ...', means a Matroska structure detail.
    if text in words or any(text.startswith(word + ' of track') for word in words):
        # Matroska structure kind.
        return 'matroska-structure', None, None, text
    # Last rule: anything that reached here is treated as a recording detail.
    # Anything else that reached here named a recording detail by its own name (device, lens, place, date, ...).
    # Fallback kind.
    return 'recording-detail', None, None, text


# Build the heading shown above a track-level loss.
# Inputs: stream (an FFprobe stream dict, or None), the 1-based track number and an optional type word.
# Output: text such as 'Audio track 2 · eng · TRUEHD 7.1'. Pure.
def track_label(stream, number, type_word=None):
    """A heading such as 'Audio track 2 · eng · truehd 7.1' for a probed stream (or a bare one when it is None)."""
    # Track type word (video, audio...), capitalised; falls back to 'track' when unknown.
    word = (type_word or (stream or {}).get('codec_type') or 'track').capitalize()
    # Start of the heading.
    heading = f'{word} track {number}'
    # With no probe data only the bare heading can be given.
    if not stream:
        # Bare heading.
        return heading
    # Pieces joined with ' · ' at the end.
    parts = [heading]
    # Language tag, if the stream has one.
    language = (stream.get('tags') or {}).get('language')
    # 'und' means undetermined, which tells a person nothing, so it is left out.
    if language and language != 'und':
        # Add the language.
        parts.append(language)
    # Codec name in capitals; empty string when unknown.
    codec = str(stream.get('codec_name') or '').upper()
    # For video add the picture size.
    if stream.get('codec_type') == 'video' and stream.get('width'):
        # Codec plus width and height; strip() removes the stray space if the codec is empty.
        codec = f'{codec} {stream["width"]}×{stream.get("height")}'.strip()
    # For audio add the channel layout (stereo, 5.1...).
    elif stream.get('codec_type') == 'audio' and stream.get('channel_layout'):
        # Codec plus channel layout.
        codec = f'{codec} {stream["channel_layout"]}'.strip()
    # Only add the codec part when there is something to show.
    if codec:
        # Add the codec part.
        parts.append(codec)
    # Join the pieces with a middle dot.
    return ' · '.join(parts)


# Pick the value to show beside a detail (for example the old chroma location).
# Inputs: the kind, the text after the track prefix, and the probed stream or None.
# Output: a string, or '' when the kind has no value to show. Pure.
def _value(kind, rest, stream):
    # The bracketed detail of the phrase, if any.
    held = detail_in_brackets(rest)
    # Kinds whose value is the old setting before ' became '.
    if kind in ('chroma-location', 'field-order', 'captions-flag', 'film-grain-flag'):
        # Text before ' became ' is the original value.
        old = held.split(' became ')[0] if held else ''
        # Not in the phrase: look it up on the probed stream.
        if not old and stream:
            # Only chroma location and field order are on the stream; the flags have no value to show.
            old = str(stream.get('chroma_location') or stream.get('field_order') or '') if kind in (
                'chroma-location', 'field-order') else ''
        # Use the plain name when one exists, else the raw value.
        return PRETTY.get(old, old)
    # The value is 'old became new'.
    if kind == 'sound-start-delay':
        # Reword 'became' to read naturally.
        return held.replace(' became ', ', then ')
    # The note text itself.
    if kind == 'track-text':
        # Value is the bracketed text.
        return held
    # What the clip is given, in the brackets of the phrase.
    if kind == 'sound-label-given':
        # 'given the matched file's dialogue level -27'.
        return held
    # The name or code lost.
    if kind in ('title', 'language'):
        # Prefer the phrase's value, else the stream's own tag of that name.
        return held or (((stream or {}).get('tags') or {}).get(kind, ''))
    # The reel name.
    if kind == 'reel-name':
        # Value is the bracketed text.
        return held
    # The description of the conversion follows the colon.
    if kind == 'cover-converted':
        # Everything after the first colon.
        return rest.split(':', 1)[-1].strip()
    # Tag names: the text after the colon for time code, after the 'file tag ' prefix for file tags.
    if kind in ('file-tag', 'timecode-tag'):
        # str.removeprefix (Python 3.9+) drops the 'file tag ' prefix.
        return rest.split(':', 1)[-1].strip() if kind == 'timecode-tag' else rest.removeprefix('file tag ').strip()
    # No value for any other kind.
    return ''


# Kinds whose detail the .meedyameta file beside the saved file keeps when the sidecar is on (D-256, #410).
# Table: kind -> sentence added to the effect text when the sidecar is on. Chapter pictures are the only entry so far.
SIDECAR_KEPT = {'chapter-pictures': ' Kept in a .meedyameta file beside the saved file, not inside it.'}
# An attached file the .meedyameta file keeps (D-371, D-256): the whole effect text replaces the one in KINDS, because the original
# says that only the original keeps it. The file's own name is not known when the list is shown, so it says "the .meedyameta file".
SIDECAR_ATTACHMENT_EFFECT = ('Not kept inside {c}: MP4 and MOV have no place for attached files. Kept in the .meedyameta file beside '
                             'the saved file, not inside it. Your original is not changed.')


def attachment_fits_sidecar(rest):
    """False when the attached file's size, read from the phrase's last bracket ('type, N bytes'), is above the default size limit
    of the .meedyameta file for its kind (a PDF booklet or any other item, spec 15.1), so it would be left out and only the original
    keeps it. True when the size is below the limit or not stated. Pure."""
    # The bracket at the end of the phrase: 'name (type, 1,234 bytes)'.
    found = re.search(r'\(([^()]*?)(?:, ([\d,]+) bytes)?\)\s*$', rest)
    # No bracket: assume it fits.
    if not found or not found.group(2):
        # Unknown size.
        return True
    # Imported here: the reader module does not import this one, but loading it at start would slow the list for nothing.
    import meedyameta
    # The class of the type: a PDF has its own limit.
    limit = meedyameta.DEFAULT_LIMITS.pdf if found.group(1).strip().lower() == 'application/pdf' else meedyameta.DEFAULT_LIMITS.other
    # Over it: left out.
    return int(found.group(2).replace(',', '')) <= limit


def make_item(phrase, movie=None, container='', file='', value=None, kind=None, sidecar=False):
    """One loss item for a phrase. `movie` (a probe) supplies the track heading and the value when it has them.

    With `sidecar=True` the text of a detail that the .meedyameta file keeps says where (D-256): the loss is still listed,
    approved and counted exactly as before, because what the output file itself holds has not changed."""
    # Split the phrase into its kind, the track type word, the track number (None for a whole-file loss) and the rest of the wording.
    found, track_type, number, rest = classify(phrase)
    # A kind given by the caller wins over the one read from the wording.
    kind = kind or found
    # Look up the fixed wording for this kind: the detail name, how bad the loss is, and the effect sentence (a template with {c} for the container). A kind not in KINDS raises KeyError.
    detail, severity, effect = KINDS[kind]
    # The probed stream the phrase is about, when it can be found.
    stream = None
    # Only a track loss with a probe can be matched to a stream.
    if movie is not None and number is not None:
        # Phrase track numbers count from 1, ffprobe stream indexes from 0, hence number - 1.
        stream = next((s for s in movie.get('streams', []) if s.get('index') == number - 1), None)
    # The value to show: the caller's value if given, else worked out from the wording and the stream.
    shown = _value(kind, rest, stream) if value is None else value
    # The phrase without its closing bracketed detail: this is the item's identity and, for some kinds, its name.
    named = predicted_name(phrase)
    # A file-level tag: name it in the detail and show its value from the probe's format tags (empty if the tag is not there).
    if kind == 'file-tag' and shown:
        # The detail names the tag; the value is looked up in the probe's format tags, '' when absent (the lookup is case-sensitive).
        detail, shown = f'Tag "{shown}"', (((movie or {}).get('format') or {}).get('tags') or {}).get(shown, '')
    # A track note: the detail names the note, taken from between 'track note ' and the following ' ('.
    elif kind == 'track-text':
        # The note's own words, found between 'track note ' and the opening bracket of its detail.
        detail = f'Track note "{rest.split("track note ", 1)[-1].split(" (", 1)[0].strip()}"'
    # A time code tag: the tag name moves into the detail and there is no separate value.
    elif kind == 'timecode-tag' and shown:
        # Move the tag name into the detail and clear the value.
        detail, shown = f'Time code detail "{shown}"', ''
    # An attached file: the detail names the file's name and the value gives its type and size.
    elif kind == 'attachment-left-out':
        # Text after the colon is 'name (type, size)'; the name goes in the detail, the bracket is the value.
        name = rest.split(':', 1)[-1].strip()
        detail, shown = f'Attached file "{predicted_name(name)}"', detail_in_brackets(name)
    # These kinds have no fixed detail wording: use the phrase itself, with its first letter in capitals (text is sliced, not title-cased, so the rest keeps its case).
    elif kind in ('chapter-sets', 'chapter-ordered', 'chapter-nesting', 'chapter-languages', 'chapter-language-detail', 'chapter-pictures',
                  'chapter-hidden', 'chapter-ids', 'chapter-parts', 'tag-frames',
                  'recording-detail', 'matroska-structure', 'video-units', 'video-track-count', 'other'):
        # First letter in capitals.
        detail = named[:1].upper() + named[1:]
    # What the clip is given: the detail is the phrase without its track and its brackets, in capitals at the start.
    if kind == 'sound-label-given':
        # 'No dialogue level label in clip 2'.
        detail = named.split(': ', 1)[-1][:1].upper() + named.split(': ', 1)[-1][1:]
    # Whether the loss is about one track or the whole file.
    scope = 'track' if number is not None else 'file'
    # The heading shown for the item: the track label, or 'Whole file'.
    label = (track_label(stream, number, track_type)
             if number is not None else 'Whole file')
    # Fill the container name into the effect text and, with the sidecar on, add where the detail is kept.
    effect = effect.format(c=container or 'this format') + (SIDECAR_KEPT.get(kind, '') if sidecar else '')
    # An attached file the .meedyameta file keeps says so; one over its size limit (or with the sidecar off) reads as before.
    if kind == 'attachment-left-out' and sidecar and attachment_fits_sidecar(rest):
        # The replacement text.
        effect = SIDECAR_ATTACHMENT_EFFECT.format(c=container or 'this format')
    # The item: id for matching against approvals, then what the person sees and the severity used for sorting.
    item = {'id': predicted_name(phrase), 'file': file, 'scope': scope, 'track': number, 'trackLabel': label,
            'kind': kind, 'detail': detail, 'value': shown, 'effect': effect, 'severity': severity}
    # The full one-line text, used by Copy List and the run log.
    item['text'] = text_of(item)
    # The finished item.
    return item


# Characters that change which way text reads: they are dropped from anything printed or shown.
# Unicode controls that change reading direction (Arabic letter mark, left-to-right and right-to-left marks, embeddings, overrides, isolates). Text with them can be made to display differently from how it is stored, so they are removed.
BIDI_CONTROLS = set('\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069')


# Makes text from a file's tags or names safe for one log line. Input: any value; output: text with no direction controls and no raw control characters.
def clean(text):
    """Text from a file's own tags or names, made safe to print on one line of the run log. A line break or other
    control character is written as a visible escape (so a tag value cannot start a line of its own, such as a fake
    MEEDYA_UNAGREED_LOSSES line), and characters that reverse the reading direction are dropped."""
    # The cleaned characters.
    out = []
    # One character at a time.
    for character in str(text):
        # Drop direction controls.
        if character in BIDI_CONTROLS:
            # Next character.
            continue
        # Category Cc is a control character (tab, line feed, ...); the line and paragraph separators U+2028 and U+2029 also start new lines in some viewers, so they are treated the same.
        if unicodedata.category(character) == 'Cc' or character in '\u2028\u2029':
            # Write it as a visible escape such as \n, so it cannot start a new line in the log.
            out.append(character.encode('unicode_escape').decode('ascii'))
        # An ordinary character.
        else:
            # Keep it.
            out.append(character)
    # Back to one string.
    return ''.join(out)


# Builds the one-line text of an item: file name, track label, detail, value, effect and severity word, all cleaned. Input: an item dict from make_item.
def text_of(item):
    """The full line, used by Copy List and the run log."""
    # The value part, only when there is one.
    value = f': {clean(item["value"])}' if item.get('value') else ''
    # The file name prefix, only when there is one (several files may be listed together).
    where = f'{clean(item["file"])}: ' if item.get('file') else ''
    # Join the parts; the severity is shown in square brackets.
    return (f'{where}{clean(item["trackLabel"])} — {clean(item["detail"])}{value}. {item["effect"]} '
            f'[{SEVERITY_WORDS[item["severity"]]}]')


# Orders the items: most serious first, then by file, track and id. Returns a new list.
def sort_items(items):
    """Cannot be recovered first, then affects playback or quality, then cosmetic; by file and track within a level."""
    # Local helper: the position of the item's severity in SEVERITY_ORDER (0 is the worst). NOTE: an unknown or missing severity also gives 0, so it is sorted as the most serious.
    def level(item):
        # Position in the table.
        return SEVERITY_ORDER.index(item['severity']) if item.get('severity') in SEVERITY_ORDER else 0

    # Sort by the tuple (severity level, file, track number, id); missing values become '' or 0 so they can be compared.
    return sorted(items, key=lambda item: (level(item), item.get('file') or '', item.get('track') or 0,
                                           item.get('id') or ''))


# Turns loss phrases into items, one per distinct id, sorted. Input: the phrases and the optional context for make_item. Output: a sorted list.
def items_from_phrases(phrases, movie=None, container='', file='', sidecar=False):
    """Items for phrases, one per distinct id, in the order of the severity table. `sidecar` adds where a kept detail is kept (see make_item)."""
    # Ids already used, and the items so far.
    seen, items = set(), []
    # Each phrase.
    for phrase in phrases:
        # Build its item.
        item = make_item(phrase, movie, container, file, sidecar=sidecar)
        # The same loss named twice is shown once.
        if item['id'] in seen:
            # Next phrase.
            continue
        # Remember the id.
        seen.add(item['id'])
        # Keep the item.
        items.append(item)
    # Most serious first.
    return sort_items(items)


# The ids of the items, in the same order.
def ids(items):
    # List comprehension.
    return [item['id'] for item in items]


# True for a kind of loss the person may never approve (video-units and video-track-count, see NEVER_APPROVED): those stop the job.
def never_approved(phrase):
    # Only the kind (first item) of the classification matters.
    return classify(phrase)[0] in NEVER_APPROVED


# The run-log lines that record what the person agreed to lose before the copy began. Returns [] for no items.
def block(items):
    """The run-log lines for the details agreed before a copy started (empty when none were)."""
    # Nothing agreed, nothing to write.
    if not items:
        # No lines.
        return []
    # A heading with the count, then one '- ' line per item (the star unpacks the list into this list).
    return [f'Details this copy will not keep, agreed before it started ({len(items)}):',
            *[f'- {item["text"]}' for item in items]]
