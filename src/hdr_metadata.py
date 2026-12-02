# Inspect HDR and edit HEVC HDR metadata without re-encoding the picture.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""HDR analysis and Dolby Vision / HDR10+ conversion rules for copied HEVC video.

Pure logic: standard library only, importable without FFmpeg or the HDR tools.
External tools (dovi_tool, hdr10plus_tool) only make metadata. Samples are edited
here so sample count, order and timestamps stay exact.
"""
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import re
import struct

from embedded_captions import split_sei
from library_metadata import atoms, box, encode_boxes, find_boxes, mp4_movie_index, mp4_track_header
import video_preservation as stereo_video

RPU_NAL = 62
EL_NAL = 63
PREFIX_SEI = 39
EOS_EOB = {36, 37}
HDR10PLUS_T35 = b'\xb5\x00\x3c\x00\x01\x04'
ACTIONS = ('dv-from-hdr10plus', 'dv-from-hdr10', 'strip-dv', 'strip-hdr10plus')
RESERVED_ACTIONS = ('dv84-from-hlg',)
RESERVED_REASON = 'Planned for HLG to Dolby Vision 8.4 (#21).'
HDR_SAMPLE_FRAMES = 24
DOVI_BOX_TYPES = (b'dvcC', b'dvvC', b'dvwC')
GENERATE_SOURCES = (None, 'hdr10plus', 'hdr10')


# ---------------------------------------------------------------- analysis

# Parse rational metadata without silently treating invalid data as a genuine zero.
def _fraction(value):
    try:
        return Fraction(value)
    except (TypeError, ValueError, ZeroDivisionError):
        return None


# Normalize optional numeric side data from FFprobe.
def _int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


# Search both stream and sampled frame metadata for the requested side-data type.
def _side_items(stream, frames):
    for item in stream.get('side_data_list', []):
        yield 'stream', item
    for frame in frames:
        for item in frame.get('side_data_list', []):
            yield 'frames', item


# Derive bit depth when FFprobe exposes it through pixel format rather than a numeric field.
def _bit_depth(stream):
    depth = _int(stream.get('bits_per_raw_sample'))
    if depth:
        return depth
    pix_fmt = stream.get('pix_fmt') or ''
    for bits in (12, 10):
        if str(bits) in pix_fmt:
            return bits
    return 8 if pix_fmt else None


def analyze_stream(stream, frames, scan_complete):
    """Classify the HDR formats of one video stream from ffprobe stream and frame data."""
    frames = frames or []
    dolby_vision, hdr10plus, mastering, content_light = None, False, None, None
    for origin, item in _side_items(stream, frames):
        kind = (item.get('side_data_type') or '').casefold()
        if kind == 'dovi configuration record':
            dolby_vision = {
                'profile': _int(item.get('dv_profile')), 'level': _int(item.get('dv_level')),
                'compatibility': _int(item.get('dv_bl_signal_compatibility_id')),
                'rpu': bool(item.get('rpu_present_flag')), 'el': bool(item.get('el_present_flag')),
                'bl': bool(item.get('bl_present_flag', 1)), 'source': 'container'}
        elif origin == 'frames' and ('dolby vision' in kind or 'dovi' in kind):
            if dolby_vision is None:
                dolby_vision = {'profile': None, 'level': None, 'compatibility': None,
                                'rpu': True, 'el': False, 'bl': True, 'source': 'frames'}
        elif '2094-40' in kind or 'hdr10+' in kind:
            hdr10plus = True
        elif kind == 'mastering display metadata' and mastering is None and 'max_luminance' in item:
            luminance = _fraction(item.get('max_luminance'))
            if luminance is not None:
                mastering = {'max_luminance': luminance,
                             'min_luminance': _fraction(item.get('min_luminance')) or Fraction(0)}
        elif kind == 'content light level metadata' and content_light is None:
            content_light = {'max_cll': _int(item.get('max_content')) or 0,
                             'max_fall': _int(item.get('max_average')) or 0}

    transfers = {stream.get('color_transfer')} | {frame.get('color_transfer') for frame in frames}
    pq = 'smpte2084' in transfers
    compatibility = dolby_vision['compatibility'] if dolby_vision else None
    hlg = 'arib-std-b67' in transfers or compatibility == 4
    base_ok = dolby_vision is None or compatibility is None or compatibility in (1, 6)
    hdr10 = bool(pq and stream.get('color_primaries') == 'bt2020' and mastering and base_ok)
    formats = []
    if dolby_vision:
        formats.append('dolby-vision')
    if hdr10plus:
        formats.append('hdr10plus')
    if hdr10:
        formats.append('hdr10')
    elif pq and base_ok:
        formats.append('pq')
    if hlg:
        formats.append('hlg')
    if not formats:
        formats.append('sdr')
    analysis = {
        'stream': stream.get('index'), 'codec': stream.get('codec_name'),
        'width': stream.get('width'), 'height': stream.get('height'),
        'frame_rate': stream.get('avg_frame_rate') or stream.get('r_frame_rate'),
        'bit_depth': _bit_depth(stream), 'transfer': stream.get('color_transfer'),
        'primaries': stream.get('color_primaries'), 'matrix': stream.get('color_space'),
        'formats': formats, 'dolby_vision': dolby_vision, 'hdr10plus': hdr10plus,
        'mastering': mastering, 'content_light': content_light,
        'scan': 'frames' if scan_complete else 'stream-only'}
    analysis['summary'] = summary_text(analysis)
    return analysis


# Describe the detected profile and base compatibility for inspection.
def dolby_vision_label(dolby_vision):
    if not dolby_vision or dolby_vision.get('profile') is None:
        return 'Dolby Vision (profile unknown)'
    profile, compatibility = dolby_vision['profile'], dolby_vision.get('compatibility')
    label = f'Dolby Vision {profile}'
    if compatibility:
        label += f'.{compatibility}'
    if dolby_vision.get('el'):
        label += ' (enhancement layer)'
    return label


# Combine detected formats into a short track description.
def summary_text(analysis):
    names = {'hdr10plus': 'HDR10+', 'hdr10': 'HDR10', 'pq': 'PQ HDR (no mastering metadata)',
             'hlg': 'HLG', 'sdr': 'SDR'}
    parts = [dolby_vision_label(analysis['dolby_vision']) if name == 'dolby-vision' else names[name]
             for name in analysis['formats']]
    return ' · '.join(parts)


# ---------------------------------------------------------------- eligibility

def stream_blocker(stream, movie, mkv_signal=None):
    """Return a reason this stream cannot be changed, or None."""
    if stream.get('codec_name') != 'hevc':
        return 'Dolby Vision and HDR10+ changes support HEVC only.'
    if stream.get('disposition', {}).get('attached_pic'):
        return 'Cover art is not video.'
    if stereo_video.stereo_mode(stream) or stereo_video.stereo_data(stream):
        return 'Stereoscopic and multiview video is not supported.'
    if stream.get('codec_tag_string') == 'dvh1':
        return 'Dolby Vision "dvh1" sample entries are treated as multiview and are not supported.'
    if stereo_video.is_multiview(stream):
        return 'Stereoscopic and multiview video is not supported.'
    if stream.get('disposition', {}).get('dependent'):
        return 'Dual-track Dolby Vision layout is not supported.'
    for other in movie.get('streams', []):
        if (other is not stream and other.get('codec_type') == 'video'
                and other.get('disposition', {}).get('dependent')):
            return 'Dual-track Dolby Vision layout is not supported.'
    if stream.get('field_order') not in (None, 'progressive', 'unknown'):
        return 'Interlaced video is not supported.'
    if mkv_signal is not None:
        fields, relationships = mkv_signal
        if any(key in fields for key in (0x53b8, 0x53b9, 0x7670)) or relationships:
            return 'Video with Matroska stereo, projection or track relationships is not supported.'
    if (_bit_depth(stream) or 0) != 10:
        return 'Only 10-bit video is supported.'
    if stream.get('profile') and stream['profile'] != 'Main 10':
        return 'Only HEVC Main 10 video is supported.'
    return None


def eligibility(analysis, blocker=None):
    """Return (eligible action set, {action: reason for actions that are unavailable})."""
    reasons = {action: blocker for action in ACTIONS} if blocker else {}
    reasons.update({action: RESERVED_REASON for action in RESERVED_ACTIONS})
    if blocker:
        return set(), reasons
    formats, dolby_vision = analysis['formats'], analysis['dolby_vision']
    light = analysis.get('content_light') or {}
    complete = analysis.get('scan') == 'frames'
    eligible = set()

    # Record a supported operation or the reason it should be disabled.
    def decide(action, ok, reason):
        if ok:
            eligible.add(action)
        else:
            reasons[action] = reason

    scan_reason = 'The frames could not be sampled, so the metadata could not be confirmed.'
    decide('dv-from-hdr10plus', 'hdr10plus' in formats and dolby_vision is None and 'hdr10' in formats
           and complete,
           'Already Dolby Vision.' if dolby_vision else
           (scan_reason if 'hdr10plus' in formats and not complete else
            'Needs HDR10+ metadata with HDR10 mastering information.'))
    decide('dv-from-hdr10', 'hdr10' in formats and dolby_vision is None and 'hdr10plus' not in formats
           and bool(light.get('max_cll')) and bool(light.get('max_fall')) and complete,
           'Already Dolby Vision.' if dolby_vision else
           ('HDR10+ metadata is present. Use HDR10+ to Dolby Vision.' if 'hdr10plus' in formats else
            (scan_reason if not complete else
             'Needs HDR10 mastering metadata with MaxCLL and MaxFALL.')))
    profile = dolby_vision['profile'] if dolby_vision else None
    compatibility = dolby_vision['compatibility'] if dolby_vision else None
    decide('strip-dv', profile in (7, 8) and compatibility in (1, 6),
           'No Dolby Vision metadata.' if not dolby_vision else
           'Only profile 7 or 8 with an HDR10 base can be removed safely.')
    decide('strip-hdr10plus', 'hdr10plus' in formats, 'No HDR10+ metadata.')
    return eligible, reasons


# ---------------------------------------------------------------- operations

def normalize_ops(item):
    """Validate one job item and return the operations dict."""
    if not isinstance(item, dict):
        raise ValueError('Each hdr_streams entry must be an object.')
    generate = item.get('generate_dolby_vision')
    if generate not in GENERATE_SOURCES:
        raise ValueError(f'Unknown generate_dolby_vision value {generate!r}.')
    ops = {'generate': generate}
    for key in ('strip_dolby_vision', 'strip_hdr10plus'):
        value = item.get(key, False)
        if not isinstance(value, bool):
            raise ValueError(f'{key} must be true or false.')
        ops[key] = value
    return ops


# Tell callers whether the requested operations require any HDR rewrite.
def ops_active(ops):
    return bool(ops['generate'] or ops['strip_dolby_vision'] or ops['strip_hdr10plus'])


# Require every requested action to be eligible for the inspected stream.
def validate_ops(analysis, ops, blocker=None):
    eligible, reasons = eligibility(analysis, blocker)

    # Reject a requested operation with the stream’s actual eligibility reason.
    def require(action):
        if action not in eligible:
            raise ValueError(f'{analysis.get("summary", "Video")}: {reasons.get(action, "not eligible")}'
                             f' ({action})')

    if ops['generate'] and ops['strip_dolby_vision']:
        raise ValueError('Generating and removing Dolby Vision cannot be combined.')
    if ops['generate'] == 'hdr10plus':
        require('dv-from-hdr10plus')
    elif ops['generate'] == 'hdr10':
        require('dv-from-hdr10')
    if ops['strip_dolby_vision']:
        require('strip-dv')
    if ops['strip_hdr10plus']:
        require('strip-hdr10plus')


# Return external tools only for operations that generate Dolby Vision.
def required_tools(ops):
    return {'hdr10plus': {'hdr10plus_tool', 'dovi_tool'}, 'hdr10': {'dovi_tool'}}.get(ops['generate'], set())


# Describe which formats should remain after the requested operations.
def predicted_result(analysis, ops):
    formats = list(analysis['formats'])
    dolby_vision = analysis['dolby_vision']
    generated = ops['generate']
    if generated:
        formats = ['dolby-vision'] + [name for name in formats if name != 'dolby-vision']
        dolby_vision = {'profile': 8, 'compatibility': 1, 'level': None, 'rpu': True,
                        'el': False, 'bl': True, 'source': 'generated'}
    if ops['strip_dolby_vision']:
        formats = [name for name in formats if name != 'dolby-vision']
        dolby_vision = None
    if ops['strip_hdr10plus']:
        formats = [name for name in formats if name != 'hdr10plus']
    return {'formats': formats, 'dolby_vision': dolby_vision, 'generated_from': generated}


def title_variants(result):
    """Variant names in the vocabulary of video_track_title."""
    formats = result['formats']
    variants = []
    if 'dolby-vision' in formats:
        variants.append('Dolby Vision')
    if 'hdr10plus' in formats:
        variants.append('HDR10+')
    elif 'hdr10' in formats or 'pq' in formats:
        variants.append('HDR')
    if 'hlg' in formats:
        variants.append('HLG')
    return variants


# Format requested changes and state which HDR formats the output is expected to retain.
def describe_ops(ops, analysis=None):
    parts = []
    if ops['generate']:
        parts.append('Dolby Vision 8.1 from ' + ('HDR10+' if ops['generate'] == 'hdr10plus' else 'HDR10'))
    if ops['strip_dolby_vision'] and analysis is not None:
        if ops['strip_hdr10plus']:
            return 'Remove Dolby Vision and HDR10+ (Keep HDR10 Base)'
        kept = 'HDR10+' if 'hdr10plus' in analysis['formats'] else 'HDR10 Base'
        return f'Remove Dolby Vision (Keep {kept})'
    if ops['strip_dolby_vision']:
        parts.append('remove Dolby Vision')
    if ops['strip_hdr10plus']:
        parts.append('remove HDR10+')
    return ' · '.join(parts) or 'no change'


# ---------------------------------------------------------------- Dolby Vision helpers

# VERIFY: (level, max pixels per second, max width) must be checked against Dolby's
# "Dolby Vision Profiles and Levels" specification. Not verified in this build.
DOVI_LEVELS = (
    (1, 22118400, 1280), (2, 27648000, 1280), (3, 49766400, 1920), (4, 62208000, 2560),
    (5, 124416000, 3840), (6, 199065600, 3840), (7, 248832000, 3840), (8, 398131200, 3840),
    (9, 497664000, 3840), (10, 995328000, 3840), (11, 995328000, 7680), (12, 1990656000, 7680),
    (13, 3981312000, 7680))


def pq_code(nits):
    """12-bit SMPTE ST 2084 code for an absolute luminance in nits."""
    m1, m2 = 2610 / 16384, 2523 / 4096 * 128
    c1, c2, c3 = 3424 / 4096, 2413 / 4096 * 32, 2392 / 4096 * 32
    y = max(0.0, min(1.0, float(nits) / 10000)) ** m1
    return round(4095 * ((c1 + c2 * y) / (1 + c3 * y)) ** m2)


# Select a codec level compatible with the picture size and frame rate.
def dovi_level(width, height, fps):
    rate = Fraction(fps)
    pixels = width * height * rate
    for level, max_pps, max_width in DOVI_LEVELS:
        if max_pps >= pixels and max_width >= max(width, height):
            return level
    raise ValueError('The video exceeds the highest Dolby Vision level.')


def dovi_record(profile, level, compatibility, rpu=True, el=False, bl=True, compression=0):
    """24-byte Dolby Vision configuration record (dvcC / dvvC payload)."""
    flags = (profile << 9) | (level << 3) | (int(rpu) << 2) | (int(el) << 1) | int(bl)
    return (bytes((1, 0)) + flags.to_bytes(2, 'big')
            + bytes(((compatibility << 4) | (compression << 2),)) + bytes(19))


def record_fields(record):
    """The ffprobe-style fields encoded in a configuration record."""
    flags = int.from_bytes(record[2:4], 'big')
    return {'dv_profile': flags >> 9, 'dv_level': (flags >> 3) & 0x3f,
            'dv_bl_signal_compatibility_id': record[4] >> 4,
            'rpu_present_flag': (flags >> 2) & 1, 'el_present_flag': (flags >> 1) & 1,
            'bl_present_flag': flags & 1}


# Choose the appropriate sample-entry child box for the Dolby Vision profile.
def dovi_box_type(record):
    profile = int.from_bytes(record[2:4], 'big') >> 9
    return b'dvcC' if profile <= 7 else (b'dvvC' if profile <= 10 else b'dvwC')


# Encode the selected Dolby Vision configuration as a sample-entry child.
def dovi_box(record):
    return box(dovi_box_type(record), record)


# FFprobe prints the metadata compression as a word.
COMPRESSION_CODES = {'none': 0, 'limited': 1, 'extended': 2}


# Build a native record from existing FFprobe Dolby Vision fields. The compression may be a word or a number.
def record_from_side_data(item):
    given = item.get('dv_md_compression', 0)
    item = dict(item, dv_md_compression=COMPRESSION_CODES.get(given, 0) if isinstance(given, str) else given)
    return dovi_record(
        item['dv_profile'], item['dv_level'], item.get('dv_bl_signal_compatibility_id', 0),
        rpu=bool(item.get('rpu_present_flag')), el=bool(item.get('el_present_flag')),
        bl=bool(item.get('bl_present_flag', 1)), compression=item.get('dv_md_compression', 0) or 0)


def generator_config(analysis, frame_count, source, profile='8.1'):
    """JSON config for `dovi_tool generate` (schema from dovi_tool docs/generator.md)."""
    mastering = analysis.get('mastering')
    light = analysis.get('content_light') or {}
    if not mastering:
        raise ValueError('Dolby Vision generation needs mastering display metadata.')
    config = {
        'cm_version': 'V40', 'profile': profile, 'length': frame_count,
        'level6': {
            'max_display_mastering_luminance': round(mastering['max_luminance']),
            'min_display_mastering_luminance': round(mastering['min_luminance'] * 10000),
            'max_content_light_level': light.get('max_cll') or 0,
            'max_frame_average_light_level': light.get('max_fall') or 0}}
    if source == 'hdr10':
        config['shots'] = [{
            'start': 0, 'duration': frame_count,
            'metadata_blocks': [{'Level1': {
                'min_pq': 0, 'max_pq': pq_code(light.get('max_cll') or 0),
                'avg_pq': pq_code(light.get('max_fall') or 0)}}]}]
    return config


# ---------------------------------------------------------------- NAL and SEI editing

# Decode length-prefixed HEVC NAL boundaries without touching compressed payload bytes.
def split_nals(sample, length_size):
    nals, offset = [], 0
    while offset < len(sample):
        if offset + length_size > len(sample):
            raise ValueError('Truncated NAL unit length.')
        size = int.from_bytes(sample[offset:offset + length_size], 'big')
        offset += length_size
        if size == 0 or offset + size > len(sample):
            raise ValueError('Invalid length-prefixed video access unit.')
        nals.append(sample[offset:offset + size])
        offset += size
    return nals


# Reassemble edited NAL units using the destination’s existing length size.
def join_nals(nals, length_size):
    return b''.join(len(nal).to_bytes(length_size, 'big') + nal for nal in nals)


# Extract the HEVC NAL unit type from the header.
def nal_type(nal):
    return (nal[0] >> 1) & 63


# Reapply HEVC emulation prevention after changing the SEI payload.
def escape_rbsp(rbsp):
    return re.sub(rb'\x00\x00(?=[\x00-\x03])', b'\x00\x00\x03', rbsp)


# Encode a size or type value in the extended SEI integer representation.
def _number(value):
    return b'\xff' * (value // 255) + bytes((value % 255,))


# Reassemble a SEI NAL while preserving unrelated messages.
def encode_sei_nal(header, messages):
    rbsp = b''.join(_number(kind) + _number(len(payload)) + payload for kind, payload in messages)
    return header + escape_rbsp(rbsp + b'\x80')


# Recognize the registered ITU-T payload that carries HDR10+.
def _is_hdr10plus(kind, payload):
    return kind == 4 and payload.startswith(HDR10PLUS_T35)


def remove_hdr10plus(nal):
    """Return (nal or None, removed count) for a prefix SEI NAL unit."""
    if nal_type(nal) != PREFIX_SEI:
        return nal, 0
    messages = list(split_sei(nal, 2))
    removed = sum(1 for kind, payload in messages if _is_hdr10plus(kind, payload))
    if not removed:
        return nal, 0
    kept = [(kind, payload) for kind, payload in messages if not _is_hdr10plus(kind, payload)]
    return (encode_sei_nal(nal[:2], kept) if kept else None), removed


# Return detected HDR10+ payloads for byte-level comparison.
def hdr10plus_payloads(nals):
    return [payload for nal in nals if nal_type(nal) == PREFIX_SEI
            for kind, payload in split_sei(nal, 2) if _is_hdr10plus(kind, payload)]


def transform_sample(sample, length_size, ops, rpu=None):
    """Apply the operations to one sample. Returns (new sample, stats)."""
    nals = split_nals(sample, length_size)
    stats = {'rpu_removed': 0, 'el_removed': 0, 'hdr10plus_removed': 0}
    result = []
    for nal in nals:
        kind = nal_type(nal)
        if ops.get('strip_dolby_vision') and kind in (RPU_NAL, EL_NAL):
            stats['rpu_removed' if kind == RPU_NAL else 'el_removed'] += 1
            continue
        if ops.get('strip_hdr10plus') and kind == PREFIX_SEI:
            nal, removed = remove_hdr10plus(nal)
            stats['hdr10plus_removed'] += removed
            if nal is None:
                continue
        result.append(nal)
    if rpu is not None:
        if any(nal_type(nal) == RPU_NAL for nal in result):
            raise ValueError('The sample already contains a Dolby Vision RPU.')
        position = len(result)
        while position and nal_type(result[position - 1]) in EOS_EOB:
            position -= 1
        result.insert(position, rpu)
    return join_nals(result, length_size), stats


def core_signature(nals):
    """NAL units that must survive any HDR metadata change unchanged."""
    signature = []
    for nal in nals:
        kind = nal_type(nal)
        if kind in (RPU_NAL, EL_NAL):
            continue
        if kind == PREFIX_SEI:
            nal, _ = remove_hdr10plus(nal)
            if nal is None:
                continue
        signature.append(nal)
    return signature


def split_annexb(data):
    """Split an Annex B byte stream into NAL units without start codes."""
    nals, last = [], None
    for match in re.finditer(rb'\x00\x00\x01', data):
        if last is not None:
            nals.append(data[last:match.start()])
        last = match.end()
    if last is not None:
        nals.append(data[last:])
    return [nal for nal in (nal.rstrip(b'\x00') for nal in nals) if nal]


def generated_rpu_nals(data, frame_count):
    """Convert dovi_tool's Annex B RPU records to HEVC NAL units."""
    records = split_annexb(data)
    if len(records) != frame_count:
        raise ValueError(f'Expected {frame_count} Dolby Vision RPUs, found {len(records)}.')
    header = b'\x7c\x01'
    prefix = b'\x19\x08\x09'
    nals = []
    for index, record in enumerate(records, 1):
        payload = record[len(header):] if record.startswith(header) else record
        if not payload.startswith(prefix):
            raise ValueError(f'Generated Dolby Vision RPU {index} has an invalid payload prefix.')
        nals.append(header + payload)
    return nals


def presentation_ranks(pts_list):
    """Map each decode-order sample to its presentation-order index."""
    if any(pts is None for pts in pts_list):
        raise ValueError('A video packet has no presentation time.')
    order = sorted(range(len(pts_list)), key=lambda i: pts_list[i])
    ranks = [0] * len(pts_list)
    for rank, i in enumerate(order):
        if rank and pts_list[order[rank - 1]] == pts_list[i]:
            raise ValueError('Two video packets share a presentation time.')
        ranks[i] = rank
    return ranks


# ---------------------------------------------------------------- MP4 video sample rewrite

# Identify the single video track whose copied samples are being staged.
def _is_video_track(children):
    media = dict(atoms(children[b'mdia'])) if b'mdia' in children else {}
    return media.get(b'hdlr', b'')[8:12] == b'vide'


# Find the native sample tables required for a verified rewrite.
def _sample_table(children):
    media = dict(atoms(children[b'mdia']))
    return dict(atoms(dict(atoms(media[b'minf']))[b'stbl']))


# Replace children along the requested box path while copying unrelated boxes.
def _edit_path(payload, path, change):
    result = []
    for kind, data in atoms(payload):
        if kind == path[0]:
            data = change(data) if len(path) == 1 else _edit_path(data, path[1:], change)
        result.append((kind, data))
    return encode_boxes(result)


def _stsd_with_record(stsd, record):
    """Replace any Dolby Vision configuration box in every sample entry."""
    entries = []
    for entry_type, entry in atoms(stsd[8:]):
        if len(entry) < 78:
            raise ValueError('Invalid video sample entry.')
        children = [(kind, data) for kind, data in atoms(entry[78:]) if kind not in DOVI_BOX_TYPES]
        if record is not None:
            children.append((dovi_box_type(record), record))
        entries.append((entry_type, entry[:78] + encode_boxes(children)))
    return stsd[:8] + encode_boxes(entries)


MASTERING_BOX, LIGHT_BOX = b'mdcv', b'clli'


def _scaled(value, scale):
    return int(Fraction(value) * scale + Fraction(1, 2))


def hdr_boxes(items):
    """The mastering display (mdcv) and content light level (clli) boxes for ffprobe's side data items."""
    boxes = []
    for item in items:
        kind = item.get('side_data_type')
        if kind == 'Mastering display metadata':
            # Green, blue and red, then the white point, in steps of 0.00002; then the two luminances, in 0.0001 nits.
            numbers = [_scaled(item[f'{colour}_{axis}'], 50000) for colour in ('green', 'blue', 'red')
                       for axis in ('x', 'y')]
            numbers += [_scaled(item['white_point_x'], 50000), _scaled(item['white_point_y'], 50000)]
            boxes.append((MASTERING_BOX, struct.pack('>8H2I', *numbers, _scaled(item['max_luminance'], 10000),
                                                     _scaled(item['min_luminance'], 10000))))
        elif kind == 'Content light level metadata':
            boxes.append((LIGHT_BOX, struct.pack('>2H', int(item['max_content']), int(item['max_average']))))
    return boxes


def _stsd_with_boxes(stsd, boxes):
    """Replace the mastering display and content light level boxes of every sample entry."""
    replaced = {kind for kind, _ in boxes}
    entries = []
    for entry_type, entry in atoms(stsd[8:]):
        if len(entry) < 78:
            raise ValueError('Invalid video sample entry.')
        children = [(kind, data) for kind, data in atoms(entry[78:]) if kind not in replaced]
        entries.append((entry_type, entry[:78] + encode_boxes(children + boxes)))
    return stsd[:8] + encode_boxes(entries)


def set_mp4_hdr_boxes(path, items_by_track_id):
    """Write HDR10 mastering display and content light level boxes into a final MP4/MOV whose moov is at the end."""
    with Path(path).open('r+b') as file:
        offset, at_end, movie = mp4_movie_index(file)
        if not at_end:
            raise ValueError('HDR10 MP4 metadata needs a staged tail index.')
        pending = {track_id: hdr_boxes(items) for track_id, items in items_by_track_id.items()}
        for i, (kind, payload) in enumerate(movie):
            if kind != b'trak':
                continue
            track_id, _ = mp4_track_header(list(atoms(payload)))
            if track_id not in pending:
                continue
            boxes = pending.pop(track_id)
            movie[i] = kind, _edit_path(payload, (b'mdia', b'minf', b'stbl', b'stsd'),
                                        lambda data, boxes=boxes: _stsd_with_boxes(data, boxes))
        if pending:
            raise ValueError('Could not match all HDR10 MP4 tracks.')
        file.seek(offset)
        file.write(box(b'moov', encode_boxes(movie)))
        file.truncate()


def read_video_track(path):
    """Describe the single video track of a stream-copied MP4 (sample sizes, chunks, entry)."""
    path = Path(path)
    with path.open('rb') as file:
        _, _, movie = mp4_movie_index(file)
        file.seek(0)
        ftyp = b''
        for kind, offset, size, _ in find_boxes(file, 0, path.stat().st_size):
            if kind == b'ftyp':
                file.seek(offset)
                ftyp = file.read(size)
    tracks = [dict(atoms(payload)) for kind, payload in movie if kind == b'trak']
    video = [children for children in tracks if _is_video_track(children)]
    if len(video) != 1:
        raise ValueError('Expected exactly one video track.')
    table = _sample_table(video[0])
    entries = list(atoms(table[b'stsd'][8:]))
    if len(entries) != 1 or entries[0][0] not in (b'hvc1', b'hev1'):
        raise ValueError('Unsupported sample entry. Only a single hvc1 or hev1 entry is supported.')
    entry_type, entry = entries[0]
    config = next((data for kind, data in atoms(entry[78:]) if kind == b'hvcC'), None)
    if config is None or len(config) < 22:
        raise ValueError('The HEVC sample entry has no decoder configuration.')
    if b'stsz' not in table:
        raise ValueError('Unsupported compact sample size table.')
    size_table = table[b'stsz']
    fixed, count = struct.unpack_from('>II', size_table, 4)
    sizes = [fixed] * count if fixed else list(struct.unpack_from(f'>{count}I', size_table, 12))
    stsc = table[b'stsc']
    runs = [struct.unpack_from('>III', stsc, 8 + 12 * i) for i in range(struct.unpack_from('>I', stsc, 4)[0])]
    if b'co64' in table:
        raw = table[b'co64']
        total = struct.unpack_from('>I', raw, 4)[0]
        offsets = list(struct.unpack_from(f'>{total}Q', raw, 8))
    elif b'stco' in table:
        raw = table[b'stco']
        total = struct.unpack_from('>I', raw, 4)[0]
        offsets = list(struct.unpack_from(f'>{total}I', raw, 8))
    else:
        raise ValueError('The video track has no chunk offsets.')
    return {'entry_type': entry_type, 'entry': entry, 'length_size': (config[21] & 3) + 1,
            'sizes': sizes, 'chunk_offsets': offsets, 'stsc': runs, 'ftyp': ftyp}


def iter_samples(path, layout):
    """Yield video samples in decode order."""
    sizes, runs, offsets = layout['sizes'], layout['stsc'], layout['chunk_offsets']
    index = 0
    with Path(path).open('rb') as file:
        for chunk, offset in enumerate(offsets, 1):
            per_chunk = [count for first, count, _ in runs if first <= chunk][-1]
            file.seek(offset)
            for _ in range(per_chunk):
                if index >= len(sizes):
                    raise ValueError('The chunk table describes more samples than the size table.')
                sample = file.read(sizes[index])
                if len(sample) != sizes[index]:
                    raise ValueError('Truncated video sample.')
                yield sample
                index += 1
    if index != len(sizes):
        raise ValueError('The chunk table describes fewer samples than the size table.')


def rewrite_mp4_samples(source, destination, transform, record, progress=None):
    """Copy a one-track MP4, replacing each sample with transform(k, sample).

    Only stsz, stsc, chunk offsets and the Dolby Vision box are rewritten, so
    timing tables stay untouched. Returns (sample count, combined sha256 hex).
    """
    layout = read_video_track(source)
    with Path(source).open('rb') as file:
        _, _, movie = mp4_movie_index(file)
    new_sizes = []
    combined = hashlib.sha256()
    total = len(layout['sizes'])
    with Path(destination).open('wb') as out:
        out.write(layout['ftyp'])
        header = out.tell()
        out.write(struct.pack('>I4sQ', 1, b'mdat', 0))
        data_start = out.tell()
        for k, sample in enumerate(iter_samples(source, layout)):
            new = transform(k, sample)
            out.write(new)
            new_sizes.append(len(new))
            combined.update(hashlib.sha256(new).digest())
            if progress and total and k % 64 == 0:
                progress(k / total)
        end = out.tell()
        out.seek(header)
        out.write(struct.pack('>I4sQ', 1, b'mdat', end - header))
        out.seek(end)
        count = len(new_sizes)

        # Rebuild this sample table while remapping the offsets for the rewritten media.
        def rebuild_table(stbl):
            children = []
            for kind, data in atoms(stbl):
                if kind == b'stsz':
                    data = struct.pack('>III', 0, 0, count) + struct.pack(f'>{count}I', *new_sizes)
                elif kind == b'stsc':
                    data = struct.pack('>IIIII', 0, 1, 1, count, 1)
                elif kind in (b'stco', b'co64'):
                    kind, data = b'co64', struct.pack('>IIQ', 0, 1, data_start)
                elif kind == b'stsd':
                    data = _stsd_with_record(data, record)
                children.append((kind, data))
            return encode_boxes(children)

        rebuilt = []
        for kind, payload in movie:
            if kind == b'trak' and _is_video_track(dict(atoms(payload))):
                payload = _edit_path(payload, (b'mdia', b'minf', b'stbl'), rebuild_table)
            rebuilt.append((kind, payload))
        out.write(box(b'moov', encode_boxes(rebuilt)))
    if progress:
        progress(1.0)
    return count, combined.hexdigest()


def set_mp4_dovi_boxes(path, records_by_track_id):
    """Replace Dolby Vision configuration boxes in a final MP4/MOV whose moov is at the end."""
    with Path(path).open('r+b') as file:
        offset, at_end, movie = mp4_movie_index(file)
        if not at_end:
            raise ValueError('Dolby Vision MP4 metadata needs a staged tail index.')
        pending = dict(records_by_track_id)
        for i, (kind, payload) in enumerate(movie):
            if kind != b'trak':
                continue
            track_id, _ = mp4_track_header(list(atoms(payload)))
            if track_id not in pending:
                continue
            record = pending.pop(track_id)
            movie[i] = kind, _edit_path(payload, (b'mdia', b'minf', b'stbl', b'stsd'),
                                        lambda data, record=record: _stsd_with_record(data, record))
        if pending:
            raise ValueError('Could not match all Dolby Vision MP4 tracks.')
        file.seek(offset)
        file.write(box(b'moov', encode_boxes(movie)))
        file.truncate()
