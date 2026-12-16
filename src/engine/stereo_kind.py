# One table that says which kind of two-channel sound a track is (D-316, issue #504).
# Copyright © 2026 MWBM Partners. All rights reserved.

# How it fits: remux_helper.py (companion grouping, converted-copy names, Run Log lines, joins) and the Properties tab
# (properties_ours.py reads the flags, properties_model.py shows the row and badge) ask this module. The tag names MeedyaDL
# writes and the table of kinds live ONLY here, so the later Metadata-editor marking control (D-317) uses the same ones.
"""The kinds of two-channel sound, and what says so.

Every finding is a pair (kind, source). The source is how the app knows: 'sound' (the sound frames say so), 'box' (an MP4 or
MOV settings box says so), 'tag' (a file tag the downloader wrote) or 'name' (a title or file name only). Nothing is ever
judged by listening to the sound (D-316), and a tag or name is never shown as if the sound had stated it.
"""
# re matches the words of titles and file names.
import re
# ElementTree reads and writes the tag XML of MKVToolNix.
import xml.etree.ElementTree as ElementTree

import audio_flags
import safe_xml

# The file tags MeedyaDL writes (MeedyaSuite-core, codec_tags.rs): free-form iTunes boxes under both domains, value 'Y'.
TAG_BINAURAL = 'isBinaural'
TAG_DOWNMIX = 'isDownmix'
TAG_DOMAINS = (b'com.apple.iTunes', b'MeedyaMeta')
# MeedyaMuxer's own tag for headphone-processed sound (D-318), under the MeedyaMeta domain only.
TAG_HEADPHONE = 'isHeadphoneProcessed'
HEADPHONE_DOMAIN = b'MeedyaMeta'
TAG_VALUE = 'Y'
# The tags that describe the sound of every part, so a join keeps one only when every part has it.
SOUND_TAGS = (TAG_BINAURAL, TAG_DOWNMIX, TAG_HEADPHONE)

# The kinds. name: shown to people. word: added to a converted copy's track name (None: none). mix: the label that keeps a
# track as its own source when companion copies are chosen (None: ordinary stereo).
KINDS = {
    'stereo': dict(name='Stereo', word=None, mix=None),
    'dolby_surround': dict(name='Dolby Surround / Pro Logic', word='Dolby Surround', mix='matrix'),
    'dolby_headphone': dict(name='Dolby Headphone', word='Dolby Headphone', mix='headphone processed'),
    'dts_ltrt': dict(name='DTS Lt/Rt matrix', word='Lt/Rt', mix='matrix'),
    'dts_headphone': dict(name='DTS headphone mix', word='Headphone-processed', mix='headphone processed'),
    'headphone_processed': dict(name='Headphone-processed', word='Headphone-processed', mix='headphone processed'),
    'dtsuhd_binaural': dict(name='DTS-UHD binaural', word='Binaural', mix='binaural'),
    'binaural': dict(name='Binaural', word='Binaural', mix='binaural'),
    'fold_down': dict(name='Stereo fold-down', word='Downmix', mix='fold-down'),
    'other_matrix': dict(name='Matrix-encoded stereo (other system)', word=None, mix='other matrix'),
}

# The two groups shown together as "Made for headphones" (D-318). They stay separate kinds: processed for headphones is
# not binaural, and each says how it is known.
HEADPHONE_PROCESSED = ('dolby_headphone', 'dts_headphone', 'headphone_processed')
MADE_FOR_HEADPHONES = HEADPHONE_PROCESSED + ('binaural', 'dtsuhd_binaural')

# What a track's own title or handler name must say. A name is a hint, never a stream fact. App-made titles must match
# too, so that a converted copy is recognised as the same kind on a second run.
TITLE_SIGNS = (
    ('binaural', r'\bbinaural\b'),
    ('dolby_headphone', r'\bdolby[\s_-]*headphone\b'),
    # "Headphone mix" and "Headphone:X" say processed for headphones, not binaural (D-318, D-311, #508).
    ('headphone_processed', r'\bheadphone[\s_-]*processed\b|\bheadphone[\s_-]*mix\b|\bheadphone[\s:_-]*x\b'),
    ('dolby_surround', r'\bdolby[\s_-]*surround\b(?![\s_-]*ex\b)|\bpro[\s_-]*logic\b'),
    ('dts_ltrt', r'\blt[\s/_-]*rt\b'),
    ('other_matrix', r'\b(?:sq (?:matrix|quad\w*)|qs (?:matrix|quad\w*)|uhj|circle surround|logic ?7|dts neo|qsound)\b'),
)
# The suffixes MeedyaDL puts in file names (src-tauri/codecs.toml). Only used for a file with one sound track.
FILE_SIGNS = (('binaural', r'\[(?:HE )?Binaural\]'), ('fold_down', r'\[(?:HE )?Downmix\]'))
# Strongest first: a stronger source replaces a weaker one for the same kind.
SOURCES = ('sound', 'box', 'tag', 'name')


def has_tag(tags, name):
    """True when a file's tags (as FFprobe reports them, any letter case, with or without the MeedyaMeta: prefix that
    Matroska tags may carry) switch `name` on."""
    return any(str(key).casefold().removeprefix('meedyameta:') == name.casefold() and str(value).strip().casefold() in ('y', 'yes', 'true', '1')
               for key, value in (tags or {}).items())


def read_flags(ffmpeg, path, index, codec, ffprobe='ffprobe'):
    """The flags the first packets of an AC-3, E-AC-3 or DTS stream state: {name: value}, only where every readable packet
    agrees. Empty when nothing can be read. Reads at most 20 packets within the first 5 seconds."""
    found = audio_flags.stream_flags(ffmpeg, path, index, codec, limit=20, ffprobe=ffprobe, seconds=5) or {}
    sets = [dict(key) for key in found if key != audio_flags.UNREADABLE]
    if not sets:
        return {}
    names = {name for one in sets for name in one}
    return {name: sets[0].get(name) for name in names
            if sets[0].get(name) is not None and all(one.get(name) == sets[0].get(name) for one in sets)}


def classify(stream, flags=None, file_tags=None, file_name='', sound_streams=1, dts=None):
    """The findings for one audio stream: a list of (kind, source), strongest source first.

    stream: an FFprobe stream. flags: read_flags() result. file_tags: the file-level tags. file_name: the file's name.
    sound_streams: how many sound tracks the file has (a file-level sign cannot say which track it means). dts: the result of
    dts_variant.classify() for a DTS track. A track that is not two channels has no findings, except a DTS headphone mix.
    An empty list means two channels with nothing stated."""
    flags = flags or {}
    found = {}

    def add(kind, source):
        if kind not in found or SOURCES.index(source) < SOURCES.index(found[kind]):
            found[kind] = source

    headphone = (dts or {}).get('headphone')
    if headphone == 'stream':
        add('dts_headphone', 'sound')
    elif headphone == 'container':
        add('dts_headphone', 'box')
    elif headphone == 'binaural':
        add('dtsuhd_binaural', 'box')
    elif headphone == 'title':
        add('dts_headphone', 'name')
    tags = stream.get('tags') or {}
    # A track-level tag speaks for its own track; the file-level one only when the file has one sound track.
    if has_tag(tags, TAG_HEADPHONE) or sound_streams == 1 and has_tag(file_tags, TAG_HEADPHONE):
        add('headphone_processed', 'tag')
    if stream.get('channels') != 2:
        return sorted(found.items(), key=lambda item: SOURCES.index(item[1]))
    codec = stream.get('codec_name')
    plain = False
    if codec in ('ac3', 'eac3'):
        if flags.get('dsurmod') == 2:
            add('dolby_surround', 'sound')
        if flags.get('dheadphonmod') == 2:
            add('dolby_headphone', 'sound')
        plain = flags.get('dsurmod') == 1
    elif codec == 'dts':
        # AMODE 2 is plain left and right, 4 is Lt+Rt (ETSI TS 102 114).
        if flags.get('amode') == 4 or flags.get('representation') == 2:
            add('dts_ltrt', 'sound')
        elif (dts or {}).get('lt_rt'):
            add('dts_ltrt', 'box')
        plain = flags.get('amode') == 2
    # A mark on this track itself (set in the Metadata editor, D-317).
    if has_tag(tags, TAG_BINAURAL):
        add('binaural', 'tag')
    if has_tag(tags, TAG_DOWNMIX):
        add('fold_down', 'tag')
    title = ' '.join(str(tags.get(key, '')) for key in ('title', 'TITLE', 'handler_name', 'name'))
    for kind, pattern in TITLE_SIGNS:
        if re.search(pattern, title, re.I):
            add(kind, 'name')
    if sound_streams == 1:
        if has_tag(file_tags, TAG_BINAURAL):
            add('binaural', 'tag')
        if has_tag(file_tags, TAG_DOWNMIX):
            add('fold_down', 'tag')
        for kind, pattern in FILE_SIGNS:
            if re.search(pattern, str(file_name), re.I):
                add(kind, 'name')
    if not found and plain:
        add('stereo', 'sound')
    return sorted(found.items(), key=lambda item: SOURCES.index(item[1]))


def describe(findings):
    """The "Stereo kind" row for a two-channel track, in words that say where each fact came from."""
    if not findings:
        return 'Stereo'
    wording = {'sound': '{}: the sound says so.', 'box': '{}: the MP4 or MOV settings box says so.',
               'tag': '{} (tagged by MeedyaDL); the sound itself does not say so.',
               'name': '{}: the name says so; the sound itself does not say so.'}
    if findings == [('stereo', 'sound')]:
        return 'Stereo (the sound says plain)'
    return ' '.join(
        f'{KINDS[kind]["name"]} (tagged {TAG_HEADPHONE}); the sound itself may not say so.'
        if kind == 'headphone_processed' and source == 'tag' else wording[source].format(KINDS[kind]['name'])
        for kind, source in findings)


def headphone_processed(findings):
    """True when the sound, its box or a tag says it was processed for headphones. A name alone is not enough to tag a
    copy."""
    return any(kind in HEADPHONE_PROCESSED and source != 'name' for kind, source in findings)


def mix_labels(findings):
    """The labels that keep a track as its own source when companion copies are chosen. Empty for ordinary stereo."""
    return tuple(sorted({KINDS[kind]['mix'] for kind, _ in findings if KINDS[kind]['mix']}))


def title_with_kinds(title, findings):
    """A converted copy's track name with the kind words it does not already say (D-316)."""
    # One headphone-processed word is enough.
    if any(kind == 'dolby_headphone' for kind, _ in findings):
        findings = [item for item in findings if item[0] != 'headphone_processed']
    for kind, _ in findings:
        word = KINDS[kind]['word']
        # 'Pro Logic' already names Dolby Surround.
        said = re.escape(word) + (r'|pro[\s_-]*logic' if kind == 'dolby_surround' else '') if word else None
        if word and not re.search(said, title or '', re.I):
            title = f'{title} · {word}' if title else word
    return title


def loss_line(number, findings):
    """The Run Log line when a converted copy of track `number` loses a marking held inside the sound (or its box), or
    None. A DTS headphone mix has its own sentence in dts_variant (D-311)."""
    names = [KINDS[kind]['name'] for kind, source in findings
             if source in ('sound', 'box') and kind in ('dolby_surround', 'dolby_headphone', 'dts_ltrt', 'dtsuhd_binaural')]
    if not names:
        return None
    return (f'Track {number} is marked as {" and ".join(names)}; the converted copy keeps the sound but not the marking '
            'inside the sound. Its track name says so instead.')


def unshared_tags(tag_sets):
    """The sound tags that some but not all of these files (their file-level tags, in order) have."""
    return [name for name in SOUND_TAGS
            if any(has_tag(tags, name) for tags in tag_sets) and not all(has_tag(tags, name) for tags in tag_sets)]


def matroska_global_tags(xml_text, drop=(), add=()):
    """What `mkvpropedit --tags global:` must write back: every tag of an MKV (mkvextract's XML) that names no track, with
    the whole-file ones changed (those called `drop` taken out, those called `add` switched on). New XML text, or '' when
    nothing is left. mkvpropedit replaces every tag without a TrackUID, so the tags of chapters, editions and attachments
    are written back exactly as they are; track tags it keeps by itself, so they are left out."""
    root = safe_xml.fromstring(xml_text) if xml_text.strip() else ElementTree.Element('Tags')
    wanted = {name.casefold() for name in (*drop, *add)}
    kept = ElementTree.Element('Tags')
    for tag in root.findall('Tag'):
        targets = tag.find('Targets')
        if targets is not None and targets.find('TrackUID') is not None:
            continue
        if targets is not None and any(targets.find(uid) is not None
                                       for uid in ('ChapterUID', 'EditionUID', 'AttachmentUID')):
            kept.append(tag)
            continue
        for simple in tag.findall('Simple'):
            # A name with the MeedyaMeta: prefix counts as the same name, as has_tag reads it (#509 item 1).
            if str(simple.findtext('Name') or '').casefold().removeprefix('meedyameta:') in wanted:
                tag.remove(simple)
        if tag.findall('Simple'):
            kept.append(tag)
    if add:
        tag = ElementTree.SubElement(kept, 'Tag')
        ElementTree.SubElement(tag, 'Targets')
        for name in add:
            simple = ElementTree.SubElement(tag, 'Simple')
            ElementTree.SubElement(simple, 'Name').text = name.upper()
            ElementTree.SubElement(simple, 'String').text = TAG_VALUE
    return ElementTree.tostring(kept, encoding='unicode') if len(kept) else ''
