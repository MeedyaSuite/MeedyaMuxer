# One central table that says which kind of DTS a sound track is (D-310, issue #337).
# Copyright © 2026 MWBM Partners. All rights reserved.

# How it fits: remux_helper.py, library_metadata.py (the refusal), mp4_audio_boxes.py (the settings box reader) and the Properties tab
# (properties_model.py, properties_ours.py) all ask this module instead of each guessing from the word "dts". It reads only what the
# tools already reported (FFprobe stream fields, MediaInfo track fields, the raw `udts` box of an MP4/MOV) and does no file access.
# Sources: ETSI TS 103 491 (DTS-UHD) at https://www.etsi.org/deliver/etsi_ts/103400_103499/103491/01.02.01_60/ts_103491v010201p.pdf,
# MP4 sample entry names at https://mp4ra.org/registered-types/codecs, FFmpeg profile names in libavcodec/profiles.c, and MediaInfo's
# own rules in MediaInfoLib Source/MediaInfo/Audio/File_DtsUhd.cpp and File_Dts.cpp. Nothing here was checked against a real
# DTS-UHD file (none exists on the build machine, issue #342): every UHD rule is container-level only.
"""The kinds of DTS this app tells apart, and how each is recognised.

To add a kind later (for example DTS Headphone or Headphone:X), add ONE entry to VARIANTS and, if it has its own wording in the
tools' output, one line to CLASSIC_FEATURES or a branch in classify(). Nothing else in the app needs to change: the Properties
tab, the badges and the protection checks all read the dict that classify() returns.

Rules that must not be broken (D-310):
- A DTS:X Profile 2 track is never called object audio (ETSI TS 103 491 Annex F: channels only).
- IMAX Enhanced is reported only when a tool says so; it is never reported as absent (imax is True or None, never False).
- Any sign of DTS-UHD wins over the classic DTS family.
"""
# re matches the tools' profile wording.
import re

# Everything the app knows about each kind. Keys are stable internal names (never shown; safe to store).
#   name: plain words shown to people. badge: short text for the Properties badge (None = no badge of its own).
#   family: 'classic' (inside the DTS core or DTS-HD family) or 'uhd' (DTS-UHD, DTS:X Profile 2 and 3).
#   lossless / objects / immersive: True, False or None (None = cannot be told from what the tools report).
#   copy_only: True when the app must never re-encode, trim or re-wrap the track.
VARIANTS = {
    'dts_core': dict(name='DTS', badge=None, family='classic', lossless=False, objects=False, immersive=False, copy_only=False),
    'dts_es': dict(name='DTS-ES', badge=None, family='classic', lossless=False, objects=False, immersive=False, copy_only=False),
    'dts_96_24': dict(name='DTS 96/24', badge=None, family='classic', lossless=False, objects=False, immersive=False, copy_only=False),
    'dts_express': dict(name='DTS Express', badge=None, family='classic', lossless=False, objects=False, immersive=False, copy_only=False),
    'dts_hd_hra': dict(name='DTS-HD High Resolution Audio', badge=None, family='classic', lossless=False, objects=False, immersive=False, copy_only=False),
    'dts_hd_ma': dict(name='DTS-HD Master Audio', badge=None, family='classic', lossless=True, objects=False, immersive=False, copy_only=False),
    'dts_hd_ma_x': dict(name='DTS:X (in DTS-HD Master Audio)', badge='DTS:X', family='classic', lossless=True, objects=True, immersive=True, copy_only=False),
    'dts_hd_ma_x_imax': dict(name='DTS:X with IMAX Enhanced (in DTS-HD Master Audio)', badge='DTS:X', family='classic', lossless=True, objects=True, immersive=True, copy_only=False),
    'dts_hd_hra_x': dict(name='DTS:X (in DTS-HD High Resolution Audio)', badge='DTS:X', family='classic', lossless=False, objects=True, immersive=True, copy_only=False),
    'dts_hd_hra_x_imax': dict(name='DTS:X with IMAX Enhanced (in DTS-HD High Resolution Audio)', badge='DTS:X', family='classic', lossless=False, objects=True, immersive=True, copy_only=False),
    'dts_uhd_p2': dict(name='DTS:X Profile 2 (DTS-UHD)', badge='DTS:X P2', family='uhd', lossless=None, objects=False, immersive=None, copy_only=True),
    'dts_uhd_p2_imax': dict(name='DTS:X Profile 2 with IMAX Enhanced (DTS-UHD)', badge='DTS:X P2', family='uhd', lossless=None, objects=False, immersive=None, copy_only=True),
    'dts_uhd_p3': dict(name='DTS-UHD Profile 3', badge='DTS-UHD P3', family='uhd', lossless=None, objects=None, immersive=None, copy_only=True),
    'dts_uhd_p3_imax': dict(name='DTS-UHD Profile 3 with IMAX Enhanced', badge='DTS-UHD P3', family='uhd', lossless=None, objects=None, immersive=None, copy_only=True),
    'dts_uhd_other': dict(name='DTS-UHD (profile {n})', badge='DTS-UHD', family='uhd', lossless=None, objects=None, immersive=None, copy_only=True),
    'dts_uhd_other_imax': dict(name='DTS-UHD (profile {n}) with IMAX Enhanced', badge='DTS-UHD', family='uhd', lossless=None, objects=None, immersive=None, copy_only=True),
    'dts_uhd': dict(name='DTS-UHD (profile not known)', badge='DTS-UHD', family='uhd', lossless=None, objects=None, immersive=None, copy_only=True),
    'dts_uhd_imax': dict(name='DTS-UHD (profile not known) with IMAX Enhanced', badge='DTS-UHD', family='uhd', lossless=None, objects=None, immersive=None, copy_only=True),
    # The safe default: a DTS stream whose tools gave no usable profile. It is not assumed to be lossy core DTS.
    'dts_unknown': dict(name='DTS (kind not identified)', badge=None, family='classic', lossless=None, objects=None, immersive=None, copy_only=False),
}

# How the classic DTS family is recognised. Each line: (feature, regular expression tried on the text of FFprobe's profile and on
# MediaInfo's profile tokens and commercial name, joined). Order does not matter; classify() combines every feature found, because
# FFprobe and MediaInfo read different parts of the stream. DTS Headphone / Headphone:X would be one more line here plus its
# VARIANTS entry (do not add them until a checked source names the exact wording).
# FFprobe's exact profile strings (libavcodec/profiles.c): 'DTS', 'DTS-ES', 'DTS 96/24', 'DTS-HD HRA', 'DTS-HD MA',
# 'DTS-HD MA + DTS:X', 'DTS-HD MA + DTS:X IMAX', 'DTS Express'. MediaInfo's profile tokens (split on ' / ') include Core, ES, x96, Express, HRA, MA, X, IMAX.
CLASSIC_FEATURES = (
    ('express', r'\bexpress\b'),
    ('es', r'\bDTS-ES\b|\bES (?:Matrix|Discrete)\b|^ES$'),
    ('96_24', r'96/24|\bx96\b'),
    ('hra', r'\bHRA\b|high resolution'),
    ('ma', r'\bMA\b|master audio'),
    ('x', r'DTS:X|^X$'),
    ('imax', r'imax'),
    ('core', r'^DTS$|^Core$|\bCore\b'),
)

# What each value of the udts box's RepresentationType means (ETSI TS 103 491 Annex B).
REPRESENTATION = {0: 'Channels', 1: 'Two-dimensional matrix', 2: 'Three-dimensional matrix', 3: 'Binaural',
                  4: 'Ambisonic', 5: 'Tracks with a mixing matrix', 6: 'Three-dimensional objects', 7: 'A mix of kinds'}


# Reads the payload of a udts box (the DTS-UHD settings box in an MP4 or MOV sample entry). Input: payload bytes (after the box header).
# Output: a dict of the leading fields, or None when it is too short to hold them. Layout in bits (ETSI TS 103 491 Annex B.2.2.3):
# DecoderProfileCode 6, FrameDurationCode 2, MaxPayloadCode 3, NumPresentationsCode 5, ChannelMask 32, BaseSamplingFrequencyCode 1,
# SampleRateMod 2, RepresentationType 3, StreamIndex 3, ExpansionBoxPresent 1. Only these 58 bits are read; the ID tags after them are not.
def parse_udts(payload):
    """The leading fields of a udts box payload as a dict, or None when the payload is shorter than 8 bytes."""
    # 58 bits need 8 bytes.
    if not isinstance(payload, (bytes, bytearray)) or len(payload) < 8:
        # Nothing to read.
        return None
    # One big integer of the first 8 bytes; fields are cut from the top.
    number = int.from_bytes(bytes(payload[:8]), 'big')
    # Position of the next field from the left, in bits (64 in total).
    left = 64

    # Takes the next `width` bits.
    def take(width):
        # nonlocal lets the helper move the shared position.
        nonlocal left
        left -= width
        return (number >> left) & ((1 << width) - 1)
    profile_code = take(6)
    frame_duration = take(2)
    max_payload = take(3)
    presentations_code = take(5)
    mask = take(32)
    base_frequency = take(1)
    rate_mod = take(2)
    representation = take(3)
    stream_index = take(3)
    expansion = take(1)
    return {'decoder_profile': profile_code + 2, 'frame_duration_code': frame_duration, 'max_payload_code': max_payload,
            'presentations': presentations_code + 1, 'channel_mask': mask, 'base_frequency_code': base_frequency,
            'sample_rate_mod': rate_mod, 'representation': representation, 'stream_index': stream_index,
            'expansion_box': bool(expansion)}


# Does this FFprobe stream look like DTS-UHD? Input: an FFprobe stream dict. Output: True when the four-letter tag is dtsx or dtsy, or a
# codec name reads as dts-uhd (a future FFmpeg may name it). FFmpeg 9.1 gives such a stream no codec_name at all, only the tag.
def is_dts_uhd(stream):
    """True when an FFprobe stream is DTS-UHD (tag dtsx or dtsy, or a codec name like dtsuhd)."""
    # Not a stream dict: no.
    if not isinstance(stream, dict):
        return False
    # Four-letter tag, lower case.
    tag = str(stream.get('codec_tag_string') or '').lower()
    # Codec name with punctuation removed.
    name = re.sub(r'[^a-z0-9]', '', str(stream.get('codec_name') or '').lower())
    # dtsx = Profile 2, dtsy = Profile 3 or higher (mp4ra.org).
    return tag in ('dtsx', 'dtsy') or name in ('dtsuhd', 'dtsuhdp2')


# Words of the kind of classic DTS in the tools' text, as a set of feature names. Input: FFprobe stream (or None) and MediaInfo track (or None).
def _classic_features(ff, mi):
    """The set of features (see CLASSIC_FEATURES) found in the two tools' profile text."""
    # Pieces of text to search: FFprobe's profile whole, MediaInfo's profile split into tokens, MediaInfo's commercial name.
    pieces = []
    if ff and ff.get('profile'):
        pieces.append(str(ff['profile']))
    if mi:
        pieces += [t.strip() for t in str(mi.get('Format_Profile') or '').split('/') if t.strip()]
        pieces.append(str(mi.get('Format_Commercial_IfAny') or ''))
    # Features are collected over every piece.
    found = set()
    for piece in pieces:
        for feature, pattern in CLASSIC_FEATURES:
            if re.search(pattern, piece, re.I if feature not in ('core',) else 0):
                found.add(feature)
    # Core is only a hint: DTS-HD streams also list it. It never decides anything when another feature is present.
    return found


# The DTS-UHD profile number from the evidence, with where it came from. Output: (number or None, source text).
def _uhd_profile(ff, mi, udts):
    # The box is the best source.
    if udts:
        return udts['decoder_profile'], f'the udts box says decoder profile {udts["decoder_profile"]}'
    # MediaInfo's Format_Profile for DTS-UHD is the number alone ("2" or "3").
    text = str((mi or {}).get('Format_Profile') or '').strip()
    if re.fullmatch(r'\d+', text):
        return int(text), f'MediaInfo reports profile {text}'
    # The four-letter tag: dtsx is Profile 2, dtsy is Profile 3 or higher (shown as 3).
    tag = str((ff or {}).get('codec_tag_string') or (mi or {}).get('CodecID') or '').lower()
    if tag == 'dtsx':
        return 2, 'the sample entry is dtsx (Profile 2)'
    if tag == 'dtsy':
        return 3, 'the sample entry is dtsy (Profile 3 or higher)'
    return None, ''


# Works out which kind of DTS a track is. Inputs: ff (an FFprobe stream dict or None), mi (a MediaInfo track dict or None), udts (the dict
# from parse_udts or None). Output: None when the track is not DTS at all, otherwise a dict:
#   key, name, badge, family ('classic' or 'uhd'), profile (DTS-UHD profile number or None), imax (True, or None = not reported),
#   lossless, objects, immersive (True/False/None), copy_only (bool), confidence ('reported', 'inferred' or 'unknown'), evidence (list of sentences).
def _classify_base(ff=None, mi=None, udts=None):
    """The kind of DTS without the headphone modifier. See classify()."""
    ff = ff if isinstance(ff, dict) else None
    mi = mi if isinstance(mi, dict) else None
    evidence = []
    # MediaInfo's own text, used for the IMAX rule and the commercial name.
    commercial = str((mi or {}).get('Format_Commercial_IfAny') or '')
    settings = str((mi or {}).get('Format_Settings') or '')
    # IMAX is true only when a tool says so (MediaInfo's commercial name, or its T1-CC setting, which MediaInfo adds for IMAX; its rule, unverified).
    imax_reported = bool(re.search(r'imax enhanced', commercial, re.I) or 'T1-CC' in settings)
    # ---- DTS-UHD first: any sign wins over the classic family.
    uhd = (ff is not None and is_dts_uhd(ff)) or udts is not None or str((mi or {}).get('Format') or '').upper() == 'DTS-UHD' \
        or str((mi or {}).get('CodecID') or '').lower() in ('dtsx', 'dtsy')
    if uhd:
        number, why = _uhd_profile(ff, mi, udts)
        if why:
            evidence.append(why[0].upper() + why[1:] + '.')
        if udts:
            evidence.append(f'The udts box lists {udts["presentations"]} presentation(s), representation '
                            f'{REPRESENTATION.get(udts["representation"], udts["representation"])}, channel mask 0x{udts["channel_mask"]:08X}.')
        if imax_reported:
            evidence.append('MediaInfo reports IMAX Enhanced (its own rule, not checked against a real file).')
        # Key from the profile number.
        base = 'dts_uhd_p2' if number == 2 else 'dts_uhd_p3' if number == 3 else 'dts_uhd_other' if number else 'dts_uhd'
        key = base + ('_imax' if imax_reported else '')
        entry = dict(VARIANTS[key])
        entry['name'] = entry['name'].replace('{n}', str(number))
        # Profile 3 objects: only when the box says objects or a mix; otherwise not known.
        if number != 2 and udts:
            entry['objects'] = udts['representation'] in (6, 7) or None
        # Immersive: only from the representation type (the speaker bits of the mask are not decoded here).
        if udts and udts['representation'] in (2, 4, 6, 7):
            entry['immersive'] = True
        # Confidence: the box or MediaInfo's profile is a reading; the tag alone is an inference.
        confidence = 'reported' if (udts or (number is not None and 'sample entry' not in why)) else 'inferred' if number else 'unknown'
        return dict(entry, key=key, profile=number, imax=True if imax_reported else None, confidence=confidence, evidence=evidence)
    # ---- Classic DTS: only when a tool says the stream is DTS.
    is_dts = (ff is not None and str(ff.get('codec_name') or '').lower() == 'dts') or str((mi or {}).get('Format') or '').upper().startswith('DTS')
    if not is_dts:
        return None
    features = _classic_features(ff, mi)
    # IMAX only exists with DTS:X, so an IMAX word also means X.
    if 'imax' in features:
        features.add('x')
    imax = 'imax' in features
    if features & {'express'}:
        key = 'dts_express'
    elif 'x' in features and 'hra' in features and 'ma' not in features:
        key = 'dts_hd_hra_x' + ('_imax' if imax else '')
    elif 'x' in features:
        # X without a stated base is treated as the Master Audio form, which is the only form FFmpeg names.
        key = 'dts_hd_ma_x' + ('_imax' if imax else '')
    elif 'ma' in features:
        key = 'dts_hd_ma'
    elif 'hra' in features:
        key = 'dts_hd_hra'
    elif 'es' in features:
        key = 'dts_es'
    elif '96_24' in features:
        key = 'dts_96_24'
    elif 'core' in features or (ff is not None and str(ff.get('profile') or '') == 'DTS'):
        key = 'dts_core'
    else:
        key = 'dts_unknown'
    profile_text = str((ff or {}).get('profile') or (mi or {}).get('Format_Profile') or '')
    evidence.append(f'The tools\' profile wording was "{profile_text}".' if profile_text else 'No profile wording was reported, so the kind of DTS is not known.')
    return dict(VARIANTS[key], key=key, profile=None, imax=True if imax else None,
                confidence='unknown' if key == 'dts_unknown' else 'reported', evidence=evidence)


# How a headphone mix is recognised and worded (D-311). One entry per way of knowing; add DTS Headphone:X variants HERE and nowhere else.
#   'stream': the DTS-HD extension substream says "processed for headphone playback" (representation type 3, read by audio_flags).
#   'container': the same value in the MP4/MOV ddts box, used only when the packets state nothing.
#   'binaural': DTS-UHD representation type 3 (udts box) or MediaInfo's "Binaurally Processed Audio Representation".
#   'title': the track's own title or handler name says Headphone:X; that is a name, not a stream fact, so no badge.
# Never matched: "Lh Rh" (height speakers) and "2.0" (two channels). Headphone:X 2.0 is live processing and cannot be told from a file.
HEADPHONE = {
    'stream': dict(suffix=', mixed for headphones', badge='Headphones',
                   fact='Yes: the DTS stream says it was processed for headphone playback (read by MeedyaMuxer; FFmpeg and MediaInfo do not show this).'),
    'container': dict(suffix=', mixed for headphones', badge='Headphones',
                      fact='Yes: the MP4 or MOV settings box (ddts) says the DTS sound was processed for headphone playback (read by MeedyaMuxer).'),
    'binaural': dict(suffix=', binaural for headphones', badge='Headphones',
                     fact='Yes: the DTS-UHD settings say the sound is binaural, made for headphones.'),
    'title': dict(suffix='', badge=None, fact='Named in the track title only.'),
}
# Shown for any DTS track that has a headphone sign; Headphone:X 2.0 is processing done by headsets and PC software, not a file format.
HEADPHONE_X2_TEXT = 'DTS Headphone:X 2.0 cannot be detected from a file (it is live processing in headsets and PC software).'
# What the track's own name must look like to count as naming Headphone:X.
HEADPHONE_X_TITLE = r'headphone\s*:?\s*x'


# Works out which kind of DTS a track is, with the headphone modifier. Inputs: ff, mi, udts as for _classify_base, plus representation (what the
# DTS-HD packets state: 3 headphone, 2 Lt/Rt, 0, 'speakers' or None = not stated; from audio_flags) and ddts (the ddts box's RepresentationType, 3 or 2,
# or None). Output as _classify_base plus: headphone ('stream', 'container', 'binaural', 'title' or None), lt_rt (True or None), headphone_x_named
# (True when the track's own name says Headphone:X, else None). Packets win over ddts when they disagree; both are kept as evidence.
def classify(ff=None, mi=None, udts=None, representation=None, ddts=None):
    """Which DTS kind a track is, and whether it is a headphone mix. See the comment above."""
    result = _classify_base(ff, mi, udts)
    if result is None:
        return None
    ff = ff if isinstance(ff, dict) else {}
    mi = mi if isinstance(mi, dict) else {}
    evidence = result['evidence']
    # The track's own names: FFprobe tags and MediaInfo's title.
    tags = ff.get('tags') if isinstance(ff.get('tags'), dict) else {}
    names = ' '.join(str(v) for v in (tags.get('title'), tags.get('handler_name'), tags.get('TITLE'), mi.get('Title')) if v)
    named = bool(re.search(HEADPHONE_X_TITLE, names, re.I))
    way = None
    if result['family'] == 'uhd':
        # DTS-UHD binaural: the box's representation type 3, or MediaInfo's own words.
        if (udts and udts['representation'] == 3) or 'binaural' in str(mi.get('Format_Settings') or '').lower():
            way = 'binaural'
            evidence.append('The DTS-UHD settings say binaurally processed (representation type 3).')
    else:
        if representation == 3:
            way = 'stream'
            evidence.append('The DTS-HD packets say the sound was processed for headphone playback (representation type 3).')
            if ddts is not None and ddts != 3:
                evidence.append(f'The MP4 settings box (ddts) says type {ddts}; the packets are used.')
        elif representation is None and ddts == 3:
            way = 'container'
            evidence.append('The MP4 settings box (ddts) says processed for headphone playback; the packets state nothing.')
        elif representation == 'speakers':
            evidence.append('The stream says its channels go to speakers, so it is not a headphone mix.')
    if way is None and named:
        way = 'title'
        evidence.append('The track title or handler name says Headphone:X; that is a name, not a stream fact.')
    result['headphone'] = way
    result['headphone_x_named'] = True if named else None
    result['lt_rt'] = True if (representation == 2 or (representation is None and ddts == 2)) else None
    # The flagged kinds get their words after the base name.
    if way:
        result['name'] += HEADPHONE[way]['suffix']
        if HEADPHONE[way]['badge']:
            result['badge'] = result['badge'] or HEADPHONE[way]['badge']
    result['representation'] = representation
    return result


# Run Log sentences (D-311). The converted copy is an extra file; the original is never replaced for this reason.
def conversion_loss_line(number):
    """The Run Log line for a converted copy of a DTS headphone mix on track `number` (1-based)."""
    return f'Track {number} is a DTS headphone mix; the converted copy keeps the sound but not the marking that says it is for headphones.'


# The Run Log line for a headphone or Lt/Rt marking held only in the MP4/MOV settings box (ddts) that the written file does not carry.
def ddts_loss_line(value):
    """The Run Log line when the container marking (ddts RepresentationType 3 or 2) was not carried to the new file."""
    what = 'a headphone mix' if value == 3 else 'matrix-encoded (Lt/Rt)'
    return f'The source marks a DTS track as {what} in its MP4 or MOV settings box (ddts); the new file does not carry that box. The sound and the stream flag are unchanged.'


# The Properties facts for a DTS track. Input: ff, mi, udts as for classify. Output: {fact id: text}, empty when the track is not DTS.
# Fact ids are listed in properties_model.AUDIO_FACTS (audio.dts_kind and the audio.dts_* rows).
def property_facts(ff=None, mi=None, udts=None, representation=None, ddts=None):
    """{fact id: plain text} for the DTS rows of the Properties tab."""
    result = classify(ff, mi, udts, representation, ddts)
    if not result:
        return {}
    facts = {'audio.dts_kind': result['name']}
    if result['imax']:
        facts['audio.dts_imax'] = 'Reported by MediaInfo' if result['family'] == 'uhd' else 'Reported by the tools'
    if udts:
        facts['audio.dts_decoder_profile'] = f'Profile {udts["decoder_profile"]}'
        facts['audio.dts_representation'] = REPRESENTATION.get(udts['representation'], str(udts['representation']))
        facts['audio.dts_channel_mask'] = f'0x{udts["channel_mask"]:08X}'
        facts['audio.dts_presentations'] = str(udts['presentations'])
    # The headphone row: a stated yes, a name only, "No" only when the stream says its channels go to speakers, otherwise "Not stated".
    way = result['headphone']
    facts['audio.dts_headphone'] = HEADPHONE[way]['fact'] if way else 'No (the stream says its channels go to speakers).' \
        if representation == 'speakers' else 'Not stated.'
    if way or result['headphone_x_named']:
        facts['audio.dts_headphone_x2'] = HEADPHONE_X2_TEXT
    if result['lt_rt']:
        facts['audio.dts_lt_rt'] = 'Yes: the DTS stream says it is matrix-encoded (Lt/Rt).'
    return facts
