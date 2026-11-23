"""HDR analysis and Dolby Vision / HDR10+ conversion rules for copied HEVC video.

Pure logic: standard library only, importable without FFmpeg or the HDR tools.
External tools (dovi_tool, hdr10plus_tool) only make metadata. Samples are edited
here so sample count, order and timestamps stay exact.
"""
from fractions import Fraction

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

def _fraction(value):
    try:
        return Fraction(value)
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def _int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _side_items(stream, frames):
    for item in stream.get('side_data_list', []):
        yield 'stream', item
    for frame in frames:
        for item in frame.get('side_data_list', []):
            yield 'frames', item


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


def ops_active(ops):
    return bool(ops['generate'] or ops['strip_dolby_vision'] or ops['strip_hdr10plus'])


def validate_ops(analysis, ops, blocker=None):
    eligible, reasons = eligibility(analysis, blocker)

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


def required_tools(ops):
    return {'hdr10plus': {'hdr10plus_tool', 'dovi_tool'}, 'hdr10': {'dovi_tool'}}.get(ops['generate'], set())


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
        variants.append('Generated Dolby Vision' if result.get('generated_from') else 'Dolby Vision')
    if 'hdr10plus' in formats:
        variants.append('HDR10+')
    elif 'hdr10' in formats or 'pq' in formats:
        variants.append('HDR')
    if 'hlg' in formats:
        variants.append('HLG')
    return variants


def describe_ops(ops):
    parts = []
    if ops['generate']:
        parts.append('Dolby Vision 8.1 from ' + ('HDR10+' if ops['generate'] == 'hdr10plus' else 'HDR10'))
    if ops['strip_dolby_vision']:
        parts.append('remove Dolby Vision')
    if ops['strip_hdr10plus']:
        parts.append('remove HDR10+')
    return ' · '.join(parts) or 'no change'
