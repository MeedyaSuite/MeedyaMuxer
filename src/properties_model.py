# The grouped Properties model: merges what FFprobe, MediaInfo, our own checks and our whole-file scan said (D-190, D-191).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Pure merging. This module starts no program and reads no file, so golden tests and fuzzing need no media.

Input: the parsed FFprobe JSON, the parsed MediaInfo JSON (--Full), the facts of our own checks, the structured facts of
the whole-file scan, and what each source did (done, failed, timed out, missing, not run). Output: one JSON-ready
document, `schema` 1, documented in docs/properties-json.md. Every fact says which sources agreed; a fact on which the
sources differ shows the preferred value and lists every source's value (nothing any source states is dropped).
"""
import math
import re
from fractions import Fraction

SCHEMA = 1
SOURCES = ('ours', 'mediainfo', 'ffprobe', 'scan')
SOURCE_NAMES = {'ours': 'Our checks', 'mediainfo': 'MediaInfo', 'ffprobe': 'FFprobe', 'scan': 'Our scan'}
STATES = ('done', 'failed', 'timedOut', 'notRun', 'missing', 'running')
LEVELS = ('key', 'standard', 'everything')
RANK = {name: number for number, name in enumerate(LEVELS)}
TEXT_CAP = 2000
RAW_NAMES = {'mediainfoText': 'MediaInfo', 'mediainfoFullText': 'MediaInfo (full)', 'ffprobeText': 'FFprobe'}
RAW_CAP = 4_000_000
MAX_FACTS = 50_000
MAX_ROWS = 5000

# Which source wins for each family of fact (D-191), and why. The order is the order of preference.
PREFERENCE = {
    'container': (('mediainfo', 'ffprobe'), 'MediaInfo names the container; FFprobe gives a list of names.'),
    'finer': (('ours', 'ffprobe', 'mediainfo'), 'The file system, then FFprobe, whose figures are finer.'),
    'stream_duration': (('mediainfo', 'ffprobe'), 'FFprobe has only a tag for stream durations in Matroska.'),
    'codec': (('mediainfo', 'ffprobe'), 'MediaInfo gives the commercial name, profile, level and tier.'),
    'shape': (('ffprobe', 'mediainfo'), 'FFprobe reads the stream\'s own setup.'),
    'colour': (('ffprobe', 'mediainfo'), 'Both name the same values once the names are made alike.'),
    'hdr': (('ours', 'mediainfo', 'ffprobe'), 'Our check samples frames; FFprobe misses HDR10 stored only as SEI messages.'),
    'spatial': (('ours', 'mediainfo', 'ffprobe'), 'A yes from either source is shown, with its source.'),
    'layout': (('ffprobe', 'mediainfo'), 'The two sources use different names for the layout, so both are shown.'),
    'bit_depth': (('ffprobe', 'mediainfo'), 'Not shown for lossy audio, where MediaInfo reports the decoder\'s depth.'),
    'language': (('ours', 'mediainfo', 'ffprobe'),
                 'Matroska IETF tags and MP4 extended language tags are read by us and by MediaInfo; FFprobe shows '
                 'only the old three-letter code.'),
    'flags': (('ours', 'ffprobe', 'mediainfo'), 'The flags of every source are combined; sources that name flags '
              'differently are listed.'),
    'tool': (('mediainfo', 'ffprobe'), 'MediaInfo first; FFprobe where MediaInfo does not say.'),
    'only': (('ours', 'mediainfo', 'ffprobe', 'scan'), 'Only one source states this.'),
}
RULE_TEXT = {name: 'Order: ' + ', then '.join(SOURCE_NAMES[s] for s in order) + '. ' + why
             for name, (order, why) in PREFERENCE.items()}

LANGUAGE_NAMES = {
    'en': 'English', 'fr': 'French', 'de': 'German', 'es': 'Spanish', 'it': 'Italian', 'pt': 'Portuguese',
    'ja': 'Japanese', 'ko': 'Korean', 'zh': 'Chinese', 'ru': 'Russian', 'nl': 'Dutch', 'sv': 'Swedish',
    'no': 'Norwegian', 'da': 'Danish', 'fi': 'Finnish', 'pl': 'Polish', 'tr': 'Turkish', 'ar': 'Arabic',
    'he': 'Hebrew', 'hi': 'Hindi', 'cs': 'Czech', 'el': 'Greek', 'hu': 'Hungarian', 'th': 'Thai',
    'uk': 'Ukrainian', 'ca': 'Catalan', 'vi': 'Vietnamese', 'id': 'Indonesian', 'ro': 'Romanian',
    'bg': 'Bulgarian', 'hr': 'Croatian', 'sr': 'Serbian', 'sk': 'Slovak', 'sl': 'Slovenian'}
LANGUAGE_THREE = {
    'eng': 'en', 'fre': 'fr', 'fra': 'fr', 'ger': 'de', 'deu': 'de', 'spa': 'es', 'ita': 'it', 'por': 'pt',
    'jpn': 'ja', 'kor': 'ko', 'chi': 'zh', 'zho': 'zh', 'rus': 'ru', 'dut': 'nl', 'nld': 'nl', 'swe': 'sv',
    'nor': 'no', 'nob': 'no', 'dan': 'da', 'fin': 'fi', 'pol': 'pl', 'tur': 'tr', 'ara': 'ar', 'heb': 'he',
    'hin': 'hi', 'cze': 'cs', 'ces': 'cs', 'gre': 'el', 'ell': 'el', 'hun': 'hu', 'tha': 'th', 'ukr': 'uk',
    'cat': 'ca', 'vie': 'vi', 'ind': 'id', 'rum': 'ro', 'ron': 'ro', 'bul': 'bg', 'hrv': 'hr', 'srp': 'sr',
    'slk': 'sk', 'slo': 'sk', 'slv': 'sl'}
PRETTY_CODEC = {
    'hevc': 'HEVC', 'h264': 'AVC (H.264)', 'mpeg2video': 'MPEG-2 Video', 'mpeg4': 'MPEG-4 Visual', 'vp9': 'VP9',
    'av1': 'AV1', 'prores': 'Apple ProRes', 'vc1': 'VC-1', 'eac3': 'E-AC-3', 'ac3': 'AC-3', 'aac': 'AAC',
    'flac': 'FLAC', 'opus': 'Opus', 'vorbis': 'Vorbis', 'mp3': 'MP3', 'mp2': 'MP2', 'truehd': 'Dolby TrueHD',
    'dts': 'DTS', 'alac': 'ALAC', 'subrip': 'SubRip text', 'ass': 'ASS text', 'ssa': 'SSA text',
    'mov_text': 'Timed text (3GPP)', 'webvtt': 'WebVTT', 'hdmv_pgs_subtitle': 'PGS pictures',
    'dvd_subtitle': 'VobSub pictures', 'dvb_subtitle': 'DVB pictures', 'eia_608': 'CEA-608', 'png': 'PNG',
    'mjpeg': 'JPEG', 'bmp': 'BMP', 'gif': 'GIF', 'webp': 'WebP', 'bin_data': 'Binary data'}
PRETTY_KEY = {'srt': 'SubRip text', 'ass': 'ASS text', 'movtext': 'Timed text (3GPP)', 'pgs': 'PGS pictures',
              'vobsub': 'VobSub pictures', 'webvtt': 'WebVTT'}
CODEC_ALIAS = {'avc': 'h264', 'h265': 'hevc', 'mpegaudio': 'mp3', 'dtshd': 'dts', 'dtshdma': 'dts', 'subrip': 'srt',
               'utf8': 'srt', 'ssa': 'ass', 'timedtext': 'movtext', 'hdmvpgssubtitle': 'pgs', 'dvdsubtitle': 'vobsub',
               'mpeg2video': 'mpeg2', 'mpegvideo': 'mpeg2', 'mjpeg': 'jpeg', 'aaclc': 'aac', 'mlp': 'truehd',
               'dolbytruehd': 'truehd', 'mpeg4visual': 'mpeg4', 'ffv1': 'ffv1'}
LOSSLESS_CODECS = {'flac', 'alac', 'truehd', 'ape', 'wavpack', 'tta', 'mlp'}
LOSSY_CODECS = {'aac', 'ac3', 'eac3', 'mp3', 'mp2', 'opus', 'vorbis', 'dts', 'wmav2', 'amr_nb'}   # 'dts' is lossy unless its profile says MA

# Flag names, in the order they are shown.
FLAGS = ('default', 'forced', 'original', 'commentary', 'dub', 'audio description', 'hearing impaired')
MI_SERVICE = {'C': 'commentary', 'O': 'original', 'HI': 'hearing impaired', 'VI': 'audio description'}
FF_FLAGS = {'default': 'default', 'forced': 'forced', 'original': 'original', 'comment': 'commentary', 'dub': 'dub',
            'visual_impaired': 'audio description', 'hearing_impaired': 'hearing impaired'}
FF_FLAG_UNUSED = {'lyrics', 'karaoke', 'clean_effects', 'attached_pic', 'timed_thumbnails', 'non_diegetic', 'captions',
                  'descriptions', 'metadata', 'dependent', 'still_image', 'multilayer'}

BIDI = '‪‫‬‭‮⁦⁧⁨⁩\u200e\u200f\u061c\u200b\u200c\u200d\u2060\ufeff'


# ----------------------------------------------------------------------------------------------------------------
# Safe text and numbers
# ----------------------------------------------------------------------------------------------------------------
def clean(value, cap=TEXT_CAP, keep_lines=False):
    """Text that is safe to show: control and text-direction characters become visible escapes, and it is capped.
    `keep_lines` is for whole tool outputs shown as they are: line ends and tabs stay (the rest is still escaped)."""
    text = value if isinstance(value, str) else str(value)
    out = []
    for char in text[:cap * 2]:
        code = ord(char)
        if keep_lines and char in '\n\t':
            out.append(char)
        elif char in BIDI or code < 32 or 127 <= code < 160 or code in (0x2028, 0x2029):
            if keep_lines:   # a whole tool output, which may be JSON: \\uXXXX is a valid JSON escape, \\x85 is not
                out.append(f'\\u{code:04x}')
            else:
                out.append(f'\\u{code:04x}' if code > 255 else f'\\x{code:02x}' if char not in '\n\t\r' else
                           {'\n': '\\n', '\t': '\\t', '\r': '\\r'}[char])
        else:
            out.append(char)
    text = ''.join(out)
    return text if len(text) <= cap else text[:cap] + f'… ({len(text) - cap:,} more characters)'


def number(value, minimum=None):
    """A finite number from a number or a numeric string, or None (booleans and NaN are not numbers)."""
    if isinstance(value, bool):
        return None
    try:
        result = float(value) if isinstance(value, (int, float, str)) else None
    except (ValueError, OverflowError):
        return None
    if result is None or not math.isfinite(result) or (minimum is not None and result < minimum):
        return None
    return result


def whole(value, minimum=0):
    found = number(value, minimum)
    return None if found is None or abs(found) > 1e18 else int(found)


def stream_order(value):
    """The stream number from MediaInfo's StreamOrder: '3', or '0-3' (programme-stream, as in MPEG-TS) giving 3."""
    if isinstance(value, str) and '-' in value.strip('-'):
        value = value.strip().rsplit('-', 1)[-1]
    return whole(value)


def ratio(value):
    """A Fraction from '24000/1001' or a number; None when it is zero, unreadable or not a finite positive."""
    try:
        if isinstance(value, str) and '/' in value:
            top, bottom = value.split('/', 1)
            found = Fraction(Fraction(top.strip()), Fraction(bottom.strip()))
        else:
            found = Fraction(str(number(value))) if number(value) is not None else None
    except (ValueError, ZeroDivisionError, OverflowError):
        return None
    return found if found is not None and found > 0 else None


def scrub(value, depth=0):
    """A copy of tool output that is safe to store and show: strings cleaned and capped, NaN and infinity gone."""
    if depth > 40:
        return None
    if isinstance(value, dict):
        return {clean(key, 200): scrub(item, depth + 1) for key, item in list(value.items())[:100_000]}
    if isinstance(value, (list, tuple)):
        return [scrub(item, depth + 1) for item in list(value)[:100_000]]
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, (int, bool)) or value is None:
        return value if not isinstance(value, int) or abs(value) < 10 ** 18 else str(value)
    return clean(value, 4000)


def grouped(count):
    return f'{count:,}'


# ----------------------------------------------------------------------------------------------------------------
# Kinds of value: how each is made comparable, compared and written in friendly words
# ----------------------------------------------------------------------------------------------------------------
def clock(seconds):
    total = int(round(abs(seconds) * 1000))
    return (('-' if seconds < 0 and total else '') +
            f'{total // 3_600_000}:{total // 60_000 % 60:02}:{total // 1000 % 60:02}.{total % 1000:03}')


def size_text(count):
    for unit, step in (('GB', 1e9), ('MB', 1e6), ('kB', 1e3)):
        if count >= step:
            return f'{count / step:.2f} {unit}'
    return f'{count} bytes'


def rate_text(bits):
    return f'{bits / 1e6:.2f} Mb/s' if bits >= 1e6 else f'{bits / 1e3:,.0f} kb/s' if bits >= 1e3 else f'{bits:,.0f} b/s'


def hertz_text(rate):
    return f'{rate / 1000:g} kHz' if rate >= 1000 else f'{rate:g} Hz'


NTSC = (Fraction(24000, 1001), Fraction(30000, 1001), Fraction(60000, 1001), Fraction(120000, 1001))


def frame_rate_parts(raw):
    found = ratio(raw)
    if found is None:
        return None
    if found.denominator == 1 or '/' in str(raw):
        if found.denominator != 1 or str(raw).strip().endswith('/1'):
            return found
    near = next((n for n in NTSC if abs(float(n) - float(found)) < 0.001 and abs(float(found) - round(float(found))) > 1e-9),
                None)
    return near or found


def language_key(raw):
    text = clean(raw, 40).strip().replace('_', '-').lower()
    if not text:
        return None
    first, *rest = text.split('-')
    return '-'.join([LANGUAGE_THREE.get(first, first)] + rest)


def language_text(raw):
    key = language_key(raw)
    if key is None:
        return None
    first = key.split('-')[0]
    shown = '-'.join([first] + [p.upper() if len(p) == 2 else p.title() if len(p) == 4 else p for p in key.split('-')[1:]])
    if first in ('und', 'zxx', 'mul'):
        return f'Not set ({shown})' if first == 'und' else clean(raw, 40)
    name = LANGUAGE_NAMES.get(first)
    return f'{name} ({shown})' if name else shown


def codec_key(raw):
    name = raw[0] if isinstance(raw, (tuple, list)) else raw
    key = re.sub(r'[^a-z0-9]', '', str(name).lower())
    return 'pcm' if key.startswith('pcm') else CODEC_ALIAS.get(key, key)


def codec_text(raw):
    name, extra = (raw + (None,))[:2] if isinstance(raw, tuple) else (raw, None)
    text = PRETTY_CODEC.get(str(name)) or PRETTY_KEY.get(codec_key(name)) or str(name)
    return f'{text} ({extra})' if extra and str(extra).lower() != text.lower() else text


CONTAINER_FAMILY = {'mpeg4': 'mp4', 'quicktime': 'mp4', 'mov': 'mp4', 'mp4': 'mp4', 'm4a': 'mp4', 'matroska': 'mkv',
                    'webm': 'mkv', 'mkv': 'mkv'}


def container_key(raw):
    first = re.split(r'[,/]', str(raw))[0].strip().lower()
    simple = re.sub(r'[^a-z0-9]', '', first)
    return CONTAINER_FAMILY.get(simple, simple)


def colour_key(raw):
    """One vocabulary for colour names: 'BT.2020 non-constant' and 'bt2020nc' are the same thing."""
    text = re.sub(r'[^a-z0-9]', '', str(raw).lower())
    aliases = {'tv': 'limited', 'mpeg': 'limited', 'pc': 'full', 'jpeg': 'full', 'smpte2084': 'pq', 'smptest2084': 'pq',
               'aribstdb67': 'hlg', 'bt2020nonconstant': 'bt2020nc', 'bt2020constant': 'bt2020c', 'bt709': 'bt709',
               'bt2020': 'bt2020', 'bt2020ncl': 'bt2020nc', 'bt601': 'bt601', 'bt470bg': 'bt601', 'smpte170m': 'bt601',
               'smpte2085': 'smpte2085', 'left': 'left', 'topleft': 'topleft', 'center': 'center', 'top': 'top'}
    return aliases.get(text, text)


PRETTY_COLOUR = {'limited': 'Limited (TV) range', 'full': 'Full (PC) range', 'pq': 'PQ (SMPTE ST 2084)', 'hlg': 'HLG (ARIB STD-B67)',
                 'bt2020nc': 'BT.2020 non-constant', 'bt2020c': 'BT.2020 constant', 'bt2020': 'BT.2020', 'bt709': 'BT.709',
                 'bt601': 'BT.601', 'left': 'Left', 'topleft': 'Top left', 'center': 'Centre', 'top': 'Top'}


def hdr_key(raw):
    text = str(raw).lower()
    for token, key in (('dolby vision', 'dolby vision'), ('hdr10+', 'hdr10+'), ('hdr10 plus', 'hdr10+'),
                       ('hdr10', 'hdr10'), ('hlg', 'hlg'), ('pq', 'pq'), ('2086', 'hdr10')):
        if token in text:
            return key
    return re.sub(r'\s+', ' ', text).strip()


def hdr_close(a, b):
    return a == b or (a in ('pq', 'hdr10', 'hdr10+', 'dolby vision') and b in ('pq', 'hdr10', 'hdr10+', 'dolby vision')
                      and 'pq' in (a, b))


def flags_set(raw):
    return frozenset(raw) if isinstance(raw, (set, frozenset, list, tuple)) else frozenset()


def text_key(raw):
    return ' '.join(str(raw).split()).casefold()


class Kind:
    def __init__(self, norm, fmt, close=None):
        self.norm, self.fmt = norm, fmt
        self.close = close or (lambda a, b: a == b)


def _tol(limit, relative=False):
    return lambda a, b: abs(a - b) <= (limit * max(abs(a), abs(b)) if relative else limit)


def _int_or_none(raw):
    return whole(raw)


KINDS = {
    'text': Kind(lambda r: text_key(r) or None, lambda r: (clean(r), None)),
    'container': Kind(lambda r: container_key(r) or None, lambda r: (clean(r), None)),
    'size': Kind(lambda r: whole(r), lambda r: (size_text(whole(r)), f'{grouped(whole(r))} bytes')),
    'count': Kind(lambda r: whole(r), lambda r: (grouped(whole(r)), None)),
    'seconds': Kind(lambda r: number(r, 0), lambda r: (clock(number(r, 0)), f'{number(r, 0):.3f} s'), _tol(0.05)),
    'bitrate': Kind(lambda r: number(r, 0),
                    lambda r: (rate_text(number(r, 0)), f'{grouped(round(number(r, 0)))} bit/s'), _tol(0.01, True)),
    'fps': Kind(lambda r: float(ratio(r)) if ratio(r) else None, None, _tol(0.001)),
    'hertz': Kind(lambda r: whole(r), lambda r: (hertz_text(whole(r)), f'{grouped(whole(r))} Hz')),
    'language': Kind(language_key, lambda r: (language_text(r), None)),
    'codec': Kind(codec_key, lambda r: (clean(codec_text(r)), None),
                  lambda a, b: a == b or (len(a) > 2 and len(b) > 2 and (a.startswith(b) or b.startswith(a)))),
    'colour': Kind(colour_key, lambda r: (PRETTY_COLOUR.get(colour_key(r), clean(r)), None)),
    'hdr': Kind(hdr_key, lambda r: (clean(r), None), hdr_close),
    'flags': Kind(flags_set, lambda r: (', '.join(f for f in FLAGS if f in flags_set(r)), None)),
    'compact': Kind(lambda r: re.sub(r'[^a-z0-9]', '', str(r).lower()) or None, lambda r: (clean(r), None)),
    'joined': Kind(text_key, lambda r: (clean(r), None), lambda a, b: True),
    'union': Kind(text_key, lambda r: (clean(r), None), lambda a, b: True),
    'depth': Kind(lambda r: whole(r), lambda r: (f'{whole(r)}-bit', None)),
    'pixels': Kind(lambda r: tuple(r) if isinstance(r, (tuple, list)) and len(r) == 2 and all(
        whole(x) is not None for x in r) else None, lambda r: (f'{whole(r[0])} x {whole(r[1])}', None)),
    'aspect': Kind(lambda r: float(ratio(str(r).replace(':', '/'))) if ratio(str(r).replace(':', '/')) else None,
                   lambda r: (clean(str(r).replace('/', ':')), None), _tol(0.01)),
    'decibel': Kind(lambda r: number(r), lambda r: (f'{number(r):.1f} dB', None), _tol(0.1)),
}


def fps_format(raw):
    found = frame_rate_parts(raw)
    if found is None:
        return None, None
    decimal = f'{float(found):.3f}'.rstrip('0').rstrip('.')
    return (f'{decimal} fps ({found.numerator}/{found.denominator})' if found.denominator != 1 else f'{decimal} fps'), None


KINDS['fps'].fmt = fps_format


# ----------------------------------------------------------------------------------------------------------------
# What each source says, fact by fact (the catalogue)
# ----------------------------------------------------------------------------------------------------------------
def tag(tags, *names):
    """A tag value whatever the capitals of its name."""
    if not isinstance(tags, dict):
        return None
    lowered = {str(key).lower(): value for key, value in tags.items()}
    for name in names:
        if name.lower() in lowered and lowered[name.lower()] not in (None, ''):
            return lowered[name.lower()]
    return None


def ff_level(stream):
    level, codec = whole(stream.get('level'), 1), stream.get('codec_name')
    if level is None:
        return None
    if codec in ('hevc', 'av1'):
        return f'{level / 30:g}' if codec == 'hevc' else None
    return f'{level / 10:g}' if codec in ('h264', 'mpeg4') else str(level)


def ff_depth(stream):
    for key in ('bits_per_raw_sample', 'bits_per_sample'):
        found = whole(stream.get(key), 1)
        if found:
            return found
    match = re.search(r'p(\d+)(?:le|be)?$', str(stream.get('pix_fmt', '')))
    if match and stream.get('codec_type') == 'video':
        return int(match.group(1))
    return 8 if stream.get('pix_fmt') and stream.get('codec_type') == 'video' else None


def ff_chroma(stream):
    match = re.match(r'(?:yuvj?|ya?)(\d{3})', str(stream.get('pix_fmt', '')))
    return {'420': '4:2:0', '422': '4:2:2', '444': '4:4:4', '411': '4:1:1', '440': '4:4:0'}.get(match.group(1)) if match else None


def ff_hdr(stream):
    transfer = stream.get('color_transfer')
    return 'HLG' if transfer == 'arib-std-b67' else 'PQ transfer curve (HDR type not stated)' if transfer == 'smpte2084' else None


def ff_flags(stream):
    disposition = stream.get('disposition') if isinstance(stream.get('disposition'), dict) else {}
    return frozenset(name for key, name in FF_FLAGS.items() if whole(disposition.get(key)) == 1)


def mi_flags(track):
    found = set()
    if str(track.get('Default', '')).lower() == 'yes':
        found.add('default')
    if str(track.get('Forced', '')).lower() == 'yes':
        found.add('forced')
    for token in re.split(r'\s*/\s*', str(track.get('ServiceKind', ''))):
        if token in MI_SERVICE:
            found.add(MI_SERVICE[token])
    return frozenset(found)


def mi_format(track):
    name = track.get('Format')
    return None if not name else (name, track.get('Format_Commercial_IfAny') or track.get('Format_Commercial'))


def mi_hdr(track):
    return track.get('HDR_Format_Commercial') or track.get('HDR_Format_String') or track.get('HDR_Format')


def mi_pair(first, second):
    return lambda track: (whole(track.get(first), 1), whole(track.get(second), 1)) if track.get(first) and track.get(second) else None


def ff_pair(first, second):
    return lambda s: (whole(s.get(first), 1), whole(s.get(second), 1)) if s.get(first) and s.get(second) else None


def mi_fps(track):
    top, bottom = track.get('FrameRate_Num'), track.get('FrameRate_Den')
    return f'{top}/{bottom}' if top and bottom else track.get('FrameRate')


def ff_fps(stream):
    value = stream.get('avg_frame_rate')
    return value if ratio(value) else stream.get('r_frame_rate')


def ff_frame_mode(stream):
    average, real = ratio(stream.get('avg_frame_rate')), ratio(stream.get('r_frame_rate'))
    if average is None or real is None:
        return None
    return 'Constant' if abs(float(average) - float(real)) < 0.01 else 'Variable'


def mi_dimensions(track, key):
    return track.get(key) or None


def ff_stream_duration(stream):
    stated = tag(stream.get('tags'), 'DURATION')
    return (_duration_tag(stated) if stated else None) or stream.get('duration')


def _duration_tag(text):
    match = re.match(r'^(\d+):(\d{2}):(\d{2}(?:\.\d+)?)$', str(text))
    return int(match.group(1)) * 3600 + int(match.group(2)) * 60 + float(match.group(3)) if match else None


def ff_text_or_pictures(stream):
    return 'Pictures' if stream.get('codec_name') in ('hdmv_pgs_subtitle', 'dvd_subtitle', 'dvb_subtitle') else 'Text'


def mi_text_or_pictures(track):
    return 'Pictures' if codec_key(track.get('Format', '')) in ('pgs', 'vobsub', 'dvbsubtitle', 'dvb') else 'Text' \
        if track.get('Format') else None


def mi_spatial(track):
    features = str(track.get('Format_AdditionalFeatures', '')) + ' ' + str(track.get('Format_Commercial_IfAny', ''))
    found = []
    if 'JOC' in features or 'Atmos' in features:
        found.append('Dolby Atmos')
    if 'XLL X' in features or 'DTS:X' in features:
        found.append('DTS:X')
    if str(track.get('Format', '')).startswith('MPEG-H'):
        found.append('MPEG-H 3D Audio')
    if 'Ambisonic' in str(track.get('ChannelLayout', '')) + str(track.get('ChannelPositions', '')):
        found.append('Ambisonics')
    return ', '.join(found) or None


def is_lossless(codec, profile=''):
    key = codec_key(codec)
    if 'MA' in str(profile) and key == 'dts':
        return True
    return key in LOSSLESS_CODECS or key == 'pcm'


def ff_compression(stream):
    codec = stream.get('codec_name')
    if not codec:
        return None
    return 'Lossless' if is_lossless(codec, stream.get('profile')) else 'Lossy' if codec_key(codec) in LOSSY_CODECS else None


def ff_audio_depth(stream):
    return whole(stream.get('bits_per_raw_sample'), 1) or whole(stream.get('bits_per_sample'), 1)


def ff_track_id(stream):
    return int(str(stream['id']), 0) if stream.get('id') not in (None, '') else None


def ff_extra(name):
    return lambda stream: stream.get(name)


def ff_tag(*names):
    return lambda stream: tag(stream.get('tags'), *names)


def ff_title(stream):
    return tag(stream.get('tags'), 'title')


def ff_picture_name(stream):
    return tag(stream.get('tags'), 'filename')


# A fact in the catalogue: (id, label, group, level, kind, family, FFprobe accessor, MediaInfo accessor).
# An accessor is a key name, or a function of the stream (FFprobe) or track (MediaInfo), or None. A function is paired
# with the key names it reads, so that those names are not listed again as "other details" (tuple: function, names).
# 'ours' facts are looked up by the same id in what our own checks reported.
K, S, E = 'key', 'standard', 'everything'
FILE_FACTS = [
    ('file.container', 'Container', 'Overview', K, 'container', 'container', 'format_long_name', ('Format', 'Format_Commercial')),
    ('file.size', 'Size', 'Overview', K, 'size', 'finer', 'size', 'FileSize'),
    ('file.duration', 'Duration', 'Overview', K, 'seconds', 'finer', 'duration', 'Duration'),
    ('file.bitrate', 'Overall bit rate', 'Overview', K, 'bitrate', 'finer', 'bit_rate', 'OverallBitRate'),
    ('file.title', 'Title', 'Overview', K, 'text', 'tool', (lambda f: tag(f.get('tags'), 'title'), 'tags'), 'Title'),
    ('file.brand', 'Brand', 'Container details', S, 'text', 'tool', (lambda f: tag(f.get('tags'), 'major_brand'), 'tags'),
     'CodecID'),
    ('file.compatible_brands', 'Compatible brands', 'Container details', S, 'compact', 'tool',
     (lambda f: tag(f.get('tags'), 'compatible_brands'), 'tags'), 'CodecID_Compatible'),
    ('file.version', 'Container version', 'Container details', S, 'text', 'tool',
     (lambda f: tag(f.get('tags'), 'minor_version'), 'tags'), 'Format_Version'),
    ('file.writing_app', 'Written by', 'Container details', S, 'text', 'tool', None, 'Encoded_Application'),
    ('file.writing_library', 'Writing library', 'Container details', S, 'text', 'tool',
     (lambda f: tag(f.get('tags'), 'encoder'), 'tags'), 'Encoded_Library'),
    ('file.created', 'Created', 'Container details', S, 'text', 'tool',
     (lambda f: tag(f.get('tags'), 'creation_time'), 'tags'), 'Encoded_Date'),
    ('file.unique_id', 'Unique ID', 'Container details', E, 'text', 'tool', None, 'UniqueID'),
    ('file.streamable', 'Web-optimised', 'Container details', S, 'text', 'tool', None, 'IsStreamable'),
    ('file.camera', 'Camera', 'Recording details', S, 'text', 'only', None, None),
    ('file.lens', 'Lens', 'Recording details', S, 'text', 'only', None, None),
    ('file.place', 'Place', 'Recording details', S, 'text', 'only', None, None),
    ('file.recorded', 'Recorded', 'Recording details', S, 'text', 'only', None, None),
    ('file.start_time', 'Start time', 'Structure', S, 'seconds', 'finer', 'start_time', None),
    ('file.programs', 'Programmes', 'Structure', S, 'count', 'tool', (lambda f: whole(f.get('nb_programs'), 2), 'nb_programs'), None),
    ('file.spatial_copy', 'Apple spatial or immersive video', 'Structure', S, 'text', 'only', None, None),
]
VIDEO_FACTS = [
    ('video.format', 'Format', 'Overview', K, 'codec', 'codec', (lambda s: s.get('codec_name') and (s['codec_name'],),
                                                                'codec_name'), (mi_format, 'Format', 'Format_Commercial')),
    ('video.profile', 'Profile', 'Overview', K, 'text', 'codec', 'profile', 'Format_Profile'),
    ('video.level', 'Level', 'Overview', K, 'text', 'codec', (ff_level, 'level'), 'Format_Level'),
    ('video.tier', 'Tier', 'Overview', S, 'text', 'codec', None, 'Format_Tier'),
    ('video.resolution', 'Resolution', 'Overview', K, 'pixels', 'shape', (ff_pair('width', 'height'), 'width', 'height'),
     (mi_pair('Width', 'Height'), 'Width', 'Height')),
    ('video.frame_rate', 'Frame rate', 'Overview', K, 'fps', 'shape', (ff_fps, 'avg_frame_rate', 'r_frame_rate'),
     (mi_fps, 'FrameRate', 'FrameRate_Num', 'FrameRate_Den')),
    ('video.scan_type', 'Scan type', 'Overview', K, 'text', 'shape', 'field_order', 'ScanType'),
    ('video.hdr', 'HDR', 'Overview', K, 'hdr', 'hdr', (ff_hdr, 'color_transfer'), (mi_hdr, 'HDR_Format', 'HDR_Format_String',
                                                                                    'HDR_Format_Commercial')),
    ('video.bit_rate', 'Bit rate (stated)', 'Overview', S, 'bitrate', 'finer', 'bit_rate', 'BitRate'),
    ('video.duration', 'Duration', 'Overview', S, 'seconds', 'stream_duration', (ff_stream_duration, 'duration', 'tags'),
     'Duration'),
    ('video.language', 'Language', 'Overview', K, 'language', 'language', (ff_tag('language'), 'tags'), 'Language'),
    ('video.name', 'Name', 'Overview', K, 'text', 'tool', (ff_title, 'tags'), 'Title'),
    ('video.flags', 'Flags', 'Overview', K, 'flags', 'flags', (ff_flags, 'disposition'), (mi_flags, 'Default', 'Forced', 'ServiceKind')),
    ('video.stored_size', 'Stored size', 'Picture shape', S, 'pixels', 'shape', (ff_pair('coded_width', 'coded_height'),
                                                                                  'coded_width', 'coded_height'),
     (mi_pair('Stored_Width', 'Stored_Height'), 'Stored_Width', 'Stored_Height')),
    ('video.display_aspect', 'Display aspect ratio', 'Picture shape', S, 'aspect', 'shape', 'display_aspect_ratio',
     'DisplayAspectRatio'),
    ('video.pixel_aspect', 'Pixel aspect ratio', 'Picture shape', S, 'aspect', 'shape', 'sample_aspect_ratio', 'PixelAspectRatio'),
    ('video.rotation', 'Rotation', 'Picture shape', S, 'text', 'tool', None, 'Rotation'),
    ('video.bit_depth', 'Bit depth', 'Colour and HDR', S, 'depth', 'shape', (ff_depth, 'bits_per_raw_sample', 'bits_per_sample'),
     'BitDepth'),
    ('video.chroma', 'Chroma subsampling', 'Colour and HDR', S, 'text', 'colour', (ff_chroma, 'pix_fmt'), 'ChromaSubsampling'),
    ('video.chroma_location', 'Chroma location', 'Colour and HDR', S, 'colour', 'colour', 'chroma_location',
     'ChromaSubsampling_Position'),
    ('video.color_range', 'Colour range', 'Colour and HDR', S, 'colour', 'colour', 'color_range', 'colour_range'),
    ('video.primaries', 'Colour primaries', 'Colour and HDR', S, 'colour', 'colour', 'color_primaries', 'colour_primaries'),
    ('video.transfer', 'Transfer characteristics', 'Colour and HDR', S, 'colour', 'colour', 'color_transfer',
     'transfer_characteristics'),
    ('video.matrix', 'Matrix coefficients', 'Colour and HDR', S, 'colour', 'colour', 'color_space', 'matrix_coefficients'),
    ('video.mastering', 'Mastering display', 'Colour and HDR', S, 'text', 'hdr', None, 'MasteringDisplay_Luminance'),
    ('video.mastering_primaries', 'Mastering display primaries', 'Colour and HDR', E, 'text', 'hdr', None,
     'MasteringDisplay_ColorPrimaries'),
    ('video.maxcll', 'Maximum content light level', 'Colour and HDR', S, 'text', 'hdr', None, 'MaxCLL'),
    ('video.maxfall', 'Maximum frame-average light level', 'Colour and HDR', S, 'text', 'hdr', None, 'MaxFALL'),
    ('video.dolby_vision', 'Dolby Vision', 'Colour and HDR', S, 'text', 'hdr', None, 'HDR_Format_Profile'),
    ('video.captions', 'Captions inside the picture', 'Captions inside the picture', S, 'text', 'only', None, None),
    ('video.codec_id', 'Codec ID', 'Coding', S, 'text', 'codec', None, 'CodecID'),
    ('video.frame_rate_mode', 'Frame rate mode', 'Coding', S, 'text', 'shape', (ff_frame_mode, 'avg_frame_rate', 'r_frame_rate'),
     'FrameRate_Mode_String'),
    ('video.frames', 'Frames', 'Coding', S, 'count', 'tool', 'nb_frames', 'FrameCount'),
    ('video.stream_size', 'Stream size', 'Coding', S, 'size', 'tool', None, 'StreamSize'),
    ('video.b_frames', 'B-frame delay', 'Coding', E, 'count', 'tool', 'has_b_frames', None),
    ('video.encoder', 'Encoder', 'Coding', S, 'text', 'tool', None, 'Encoded_Library'),
    ('video.encoder_tag', 'Encoder (stream tag)', 'Coding', E, 'text', 'tool', (ff_tag('ENCODER'), 'tags'), None),
    ('video.encoding_settings', 'Encoding settings', 'Coding', E, 'text', 'tool', None, 'Encoded_Library_Settings'),
    ('video.extradata_hash', 'Setup data hash (SHA-256)', 'Coding', E, 'text', 'tool', 'extradata_hash', None),
    ('video.index', 'Stream number', 'Identity', E, 'count', 'tool', 'index', 'StreamOrder'),
    ('video.track_id', 'Track ID', 'Identity', E, 'count', 'tool', (ff_track_id, 'id'), 'ID'),
    ('video.uid', 'Unique ID', 'Identity', E, 'text', 'tool', None, 'UniqueID'),
]
AUDIO_FACTS = [
    ('audio.format', 'Format', 'Overview', K, 'codec', 'codec', (lambda s: s.get('codec_name') and (s['codec_name'],), 'codec_name'),
     (mi_format, 'Format', 'Format_Commercial', 'Format_Commercial_IfAny')),
    ('audio.channels', 'Channels', 'Overview', K, 'count', 'tool', (lambda s: whole(s.get('channels'), 1), 'channels'), 'Channels'),
    ('audio.layout', 'Channel layout', 'Overview', K, 'joined', 'layout', 'channel_layout', 'ChannelLayout'),
    ('audio.sample_rate', 'Sample rate', 'Overview', K, 'hertz', 'tool', 'sample_rate', 'SamplingRate'),
    ('audio.language', 'Language', 'Overview', K, 'language', 'language', (ff_tag('language'), 'tags'), 'Language'),
    ('audio.name', 'Name', 'Overview', K, 'text', 'tool', (ff_title, 'tags'), 'Title'),
    ('audio.flags', 'Flags', 'Overview', K, 'flags', 'flags', (ff_flags, 'disposition'), (mi_flags, 'Default', 'Forced', 'ServiceKind')),
    ('audio.bit_rate', 'Bit rate (stated)', 'Overview', S, 'bitrate', 'finer', 'bit_rate', 'BitRate'),
    ('audio.bit_rate_mode', 'Bit rate mode', 'Overview', S, 'text', 'tool', None, 'BitRate_Mode_String'),
    ('audio.duration', 'Duration', 'Overview', S, 'seconds', 'stream_duration', (ff_stream_duration, 'duration', 'tags'), 'Duration'),
    ('audio.spatial', 'Spatial or immersive audio', 'Spatial and immersive', K, 'union', 'spatial', None,
     (mi_spatial, 'Format_AdditionalFeatures', 'Format_Commercial_IfAny', 'ChannelPositions')),
    ('audio.auro', 'Auro-3D', 'Spatial and immersive', S, 'text', 'only', None, None),
    ('audio.title_hint', 'Spatial audio named in the title', 'Spatial and immersive', S, 'text', 'only', None, None),
    ('audio.compression', 'Compression', 'Coding', S, 'text', 'tool', (ff_compression, 'codec_name', 'profile'),
     'Compression_Mode_String'),
    ('audio.bit_depth', 'Bit depth', 'Coding', S, 'depth', 'bit_depth', (ff_audio_depth, 'bits_per_raw_sample',
                                                                         'bits_per_sample'), 'BitDepth'),
    ('audio.profile', 'Profile', 'Coding', S, 'text', 'codec', 'profile', 'Format_Profile'),
    ('audio.samples_per_frame', 'Samples per frame', 'Coding', S, 'count', 'tool', None, 'SamplesPerFrame'),
    ('audio.codec_id', 'Codec ID', 'Coding', S, 'text', 'codec', None, 'CodecID'),
    ('audio.encoder', 'Encoder', 'Coding', S, 'text', 'tool', (ff_tag('ENCODER'), 'tags'), 'Encoded_Library'),
    ('audio.md5', 'MD5 of the unencoded audio', 'Coding', S, 'text', 'tool', None, 'MD5_Unencoded'),
    ('audio.stream_size', 'Stream size', 'Coding', S, 'size', 'tool', None, 'StreamSize'),
    ('audio.dialnorm', 'Dialogue level', 'Dolby settings', S, 'decibel', 'tool', None, 'dialnorm'),
    ('audio.bsid', 'Bitstream ID', 'Dolby settings', S, 'text', 'tool', None, 'bsid'),
    ('audio.bsmod', 'Bitstream mode', 'Dolby settings', S, 'text', 'tool', None, 'bsmod'),
    ('audio.acmod', 'Channel mode', 'Dolby settings', S, 'text', 'tool', None, 'acmod'),
    ('audio.index', 'Stream number', 'Identity', E, 'count', 'tool', 'index', 'StreamOrder'),
    ('audio.track_id', 'Track ID', 'Identity', E, 'count', 'tool', (ff_track_id, 'id'), 'ID'),
    ('audio.uid', 'Unique ID', 'Identity', E, 'text', 'tool', None, 'UniqueID'),
]
SUBTITLE_FACTS = [
    ('subtitle.format', 'Format', 'Overview', K, 'codec', 'codec', (lambda s: s.get('codec_name') and (s['codec_name'],), 'codec_name'),
     (mi_format, 'Format', 'Format_Commercial')),
    ('subtitle.type', 'Made of', 'Overview', K, 'text', 'tool', (ff_text_or_pictures, 'codec_name'), (mi_text_or_pictures, 'Format')),
    ('subtitle.language', 'Language', 'Overview', K, 'language', 'language', (ff_tag('language'), 'tags'), 'Language'),
    ('subtitle.name', 'Name', 'Overview', K, 'text', 'tool', (ff_title, 'tags'), 'Title'),
    ('subtitle.flags', 'Flags', 'Overview', K, 'flags', 'flags', (ff_flags, 'disposition'), (mi_flags, 'Default', 'Forced', 'ServiceKind')),
    ('subtitle.events', 'Events', 'Content', S, 'count', 'tool', None, 'Events_Total'),
    ('subtitle.duration', 'Duration', 'Content', S, 'seconds', 'stream_duration', (ff_stream_duration, 'duration', 'tags'), 'Duration'),
    ('subtitle.picture_size', 'Picture size', 'Content', S, 'pixels', 'shape', (ff_pair('width', 'height'), 'width', 'height'),
     (mi_pair('Width', 'Height'), 'Width', 'Height')),
    ('subtitle.codec_id', 'Codec ID', 'Content', S, 'text', 'codec', None, 'CodecID'),
    ('subtitle.stream_size', 'Stream size', 'Content', S, 'size', 'tool', None, 'StreamSize'),
    ('subtitle.index', 'Stream number', 'Identity', E, 'count', 'tool', 'index', 'StreamOrder'),
    ('subtitle.track_id', 'Track ID', 'Identity', E, 'count', 'tool', (ff_track_id, 'id'), 'ID'),
    ('subtitle.uid', 'Unique ID', 'Identity', E, 'text', 'tool', None, 'UniqueID'),
]
PICTURE_FACTS = [
    ('picture.format', 'Format', 'Overview', K, 'codec', 'codec', (lambda s: s.get('codec_name') and (s['codec_name'],), 'codec_name'),
     (mi_format, 'Format', 'Format_Commercial')),
    ('picture.size', 'Size in pixels', 'Overview', K, 'pixels', 'shape', (ff_pair('width', 'height'), 'width', 'height'),
     (mi_pair('Width', 'Height'), 'Width', 'Height')),
    ('picture.type', 'Kind', 'Overview', K, 'text', 'tool', None, 'Type'),
    ('picture.name', 'File name', 'Overview', K, 'text', 'tool', (ff_picture_name, 'tags'), 'Title'),
    ('picture.mime', 'Media type', 'Overview', S, 'text', 'tool', (ff_tag('mimetype'), 'tags'), 'InternetMediaType'),
    ('picture.bytes', 'Stored size', 'Overview', S, 'size', 'tool', None, 'StreamSize'),
    ('picture.index', 'Stream number', 'Identity', E, 'count', 'tool', 'index', None),
]
DATA_FACTS = [
    ('data.format', 'Format', 'Overview', K, 'codec', 'codec', (lambda s: s.get('codec_name') and (s['codec_name'],), 'codec_name'),
     (mi_format, 'Format', 'Format_Commercial')),
    ('data.name', 'Name', 'Overview', K, 'text', 'tool', (ff_tag('handler_name', 'title'), 'tags'), 'Title'),
    ('data.what', 'What it is', 'Overview', K, 'text', 'only', None, None),
    ('data.duration', 'Duration', 'Overview', S, 'seconds', 'stream_duration', (ff_stream_duration, 'duration', 'tags'), 'Duration'),
    ('data.index', 'Stream number', 'Identity', E, 'count', 'tool', 'index', 'StreamOrder'),
]
CATALOGUE = {'file': FILE_FACTS, 'video': VIDEO_FACTS, 'audio': AUDIO_FACTS, 'subtitle': SUBTITLE_FACTS,
             'picture': PICTURE_FACTS, 'data': DATA_FACTS}
KIND_NAMES = {'video': 'Video', 'audio': 'Audio', 'subtitle': 'Subtitle', 'picture': 'Picture', 'data': 'Data'}
GROUP_ORDER = ['Overview', 'Spatial and immersive', 'Container details', 'Recording details', 'Structure',
               'Picture shape', 'Colour and HDR', 'Captions inside the picture', 'Content', 'Coding', 'Dolby settings']

# Keys that are bookkeeping, or spellings of another key, and never "other details".
MI_SKIP = re.compile(r'(_String\d*$|^@|^Count$|^StreamCount$|^StreamKind|^extra$|_Source$|^Menu|^Chapters_Pos|'
                     r'_List$|^CompleteName$|^FileName|^FileExtension$|_Url$|_Info$|_Local$|^StreamOrder$)')
FF_SKIP = {'index', 'codec_name', 'codec_long_name', 'codec_type', 'disposition', 'tags', 'filename'}


def accessor(spec):
    """(function reading a mapping, names it reads) for a catalogue accessor."""
    if spec is None:
        return None, ()
    if isinstance(spec, str):
        return (lambda mapping: mapping.get(spec)), (spec,)
    if isinstance(spec, tuple) and callable(spec[0]):
        return spec[0], tuple(spec[1:])
    if isinstance(spec, tuple):
        return (lambda mapping: next((mapping.get(k) for k in spec if mapping.get(k) not in (None, '')), None)), spec
    return spec, ()


def collect(kind, ff, mi, ours, problems):
    """Every source's raw value for each fact of this kind: {fact id: {source: raw}}, plus the keys that were read."""
    found, read_ff, read_mi = {}, set(), set()
    for fact in CATALOGUE[kind]:
        fid, _, _, _, value_kind, _, ff_spec, mi_spec = fact
        norm = KINDS[value_kind].norm
        for source, mapping, spec, read in (('ffprobe', ff, ff_spec, read_ff), ('mediainfo', mi, mi_spec, read_mi)):
            reader, names = accessor(spec)
            read.update(names)
            if reader is None or not isinstance(mapping, dict):
                continue
            try:
                raw = reader(mapping)
            except (TypeError, ValueError, KeyError, AttributeError, IndexError, ZeroDivisionError, OverflowError):
                raw = None
                problems[source] = problems.get(source, 0) + 1
            if raw in (None, '', (), frozenset()) and value_kind != 'flags':
                continue
            try:
                usable = norm(raw)
            except (TypeError, ValueError, KeyError, AttributeError, IndexError, ZeroDivisionError, OverflowError):
                usable = None
            if usable is None or usable == '':
                if raw not in (None, ''):
                    problems[source] = problems.get(source, 0) + 1
                continue
            if value_kind == 'flags' and not usable:
                continue
            found.setdefault(fid, {})[source] = raw
        if isinstance(ours, dict) and ours.get(fid) not in (None, '', [], ()):
            raw = ours[fid]
            raw = flags_set(raw) if value_kind == 'flags' else (', '.join(map(str, raw)) if isinstance(raw, (list, tuple)) and
                                                                value_kind in ('text', 'union') else raw)
            try:
                if norm(raw) not in (None, ''):
                    found.setdefault(fid, {})['ours'] = raw
                else:
                    problems['ours'] = problems.get('ours', 0) + 1
            except (TypeError, ValueError, KeyError, AttributeError, IndexError, ZeroDivisionError, OverflowError):
                problems['ours'] = problems.get('ours', 0) + 1
    return found, read_ff, read_mi


def describe(value_kind, raw):
    text, exact = KINDS[value_kind].fmt(raw)
    return clean(text) if text else None, clean(exact) if exact else None


def notes_for(fid, value_kind, family, chosen, values):
    """The plain note shown beside a difference."""
    if value_kind == 'language':
        keys = {s: language_key(v) for s, v in values.items()}
        long = [s for s, k in keys.items() if k and '-' in k]
        short = [s for s, k in keys.items() if k and '-' not in k]
        if long and short:
            if 'ffprobe' in short and len(str(values['ffprobe'])) == 3:
                return 'FFprobe shows only the old three-letter code, without the region.'
            return 'One source shows only the language and not the region or script.'
        return 'The sources name different languages.'
    if value_kind == 'flags':
        return 'The sources name different flags for this track.'
    if value_kind in ('seconds', 'bitrate', 'fps'):
        return 'The figures are close but differ by more than the allowed rounding.'
    if value_kind == 'codec':
        return 'The sources name the format differently.'
    if value_kind == 'hdr':
        return 'FFprobe can see only the transfer curve; HDR10 and Dolby Vision details need our check or MediaInfo.'
    return 'The sources report different values.'


def merge_fact(spec, values):
    """One fact from every source's raw value, or None when no source gave a usable one."""
    fid, label, group, level, value_kind, family, _, _ = spec
    order = list(PREFERENCE[family][0]) + [s for s in SOURCES if s not in PREFERENCE[family][0]]
    present = [s for s in order if s in values]
    if not present:
        return None
    kind = KINDS[value_kind]
    chosen = present[0]
    if value_kind == 'flags':
        union = frozenset().union(*(flags_set(values[s]) for s in present))
        text, exact = ', '.join(f for f in FLAGS if f in union), None
        sets = {s: flags_set(values[s]) for s in present if flags_set(values[s])}
        agree = present
        differ = [s for s in sets if len({sets[t] for t in sets}) > 1]
    elif value_kind in ('joined', 'union'):
        parts, seen = [], set()
        for source in present:
            key = kind.norm(values[source])
            if key not in seen:
                seen.add(key)
                parts.append((source, describe(value_kind, values[source])[0]))
        text = parts[0][1] if len(parts) == 1 else '; '.join(f'{t} ({SOURCE_NAMES[s]})' for s, t in parts)
        exact, agree, differ = None, present, []
    else:
        text, exact = describe(value_kind, values[chosen])
        keys = {s: kind.norm(values[s]) for s in present}
        agree = [s for s in present if kind.close(keys[s], keys[chosen])]
        differ = [s for s in present if s not in agree]
    if not text:
        return None
    fact = {'id': fid, 'label': label, 'value': text, 'level': level, 'sources': agree, 'chosen': chosen}
    if exact:
        fact['exact'] = exact
    if differ:
        listing = [{'source': s, 'value': describe(value_kind, values[s])[0] or ''} for s in present]
        fact['differs'] = {'values': listing, 'rule': RULE_TEXT[family], 'note': notes_for(fid, value_kind, family, chosen,
                                                                                         {s: values[s] for s in present})}
    return fact


def group_facts(facts, group_of, extra_groups=None):
    """Facts into groups in the display order, each with the level of its lowest fact."""
    by_group = {}
    for fact in facts:
        by_group.setdefault(group_of[fact['id']] if fact['id'] in group_of else fact.get('group', 'Other'), []).append(fact)
    for name, items in (extra_groups or {}).items():
        by_group.setdefault(name, []).extend(items)
    names = sorted(by_group, key=lambda n: (GROUP_ORDER.index(n) if n in GROUP_ORDER else 50 if n.startswith('Measured')
                                            else 60 if n.startswith('Other') else 70 if n.startswith('Unmatched') else 40, n))
    groups = []
    for name in names:
        items = by_group[name]
        lowest = min(items, key=lambda f: RANK[f['level']])['level']
        groups.append({'id': re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-'), 'title': name, 'level': lowest,
                       'facts': items})
    return groups


def other_facts(source, mapping, read, prefix, skip, limit=2000):
    """What a tool said that the catalogue does not name, so that nothing a source states is dropped."""
    found = []
    if not isinstance(mapping, dict):
        return found
    for key, value in mapping.items():
        if key in read or skip(key) or isinstance(value, (dict, list)) or value in (None, ''):
            continue
        found.append({'id': f'{prefix}.{clean(key, 80)}', 'label': clean(key, 80), 'value': clean(value), 'level': E,
                      'sources': [source], 'chosen': source})
        if len(found) >= limit:
            break
    return found


# ----------------------------------------------------------------------------------------------------------------
# Joining the sources: which FFprobe stream, which MediaInfo track, which of our own results belong together
# ----------------------------------------------------------------------------------------------------------------
MI_KIND = {'Video': 'video', 'Audio': 'audio', 'Text': 'subtitle', 'Image': 'picture', 'Other': 'data'}


def mi_type(track):
    kind = track.get('@type') if isinstance(track, dict) else None
    return kind if isinstance(kind, str) else None


def ff_kind(stream):
    disposition = stream.get('disposition') if isinstance(stream.get('disposition'), dict) else {}
    kind = stream.get('codec_type')
    if kind == 'video':
        return 'picture' if whole(disposition.get('attached_pic')) == 1 else 'video'
    return kind if kind in ('audio', 'subtitle') else 'data'


def entries_from(ffprobe, mediainfo, problems):
    """Entries joined on the stream number (MediaInfo's StreamOrder is FFprobe's index), and what is left over."""
    streams = [s for s in (ffprobe or {}).get('streams', []) if isinstance(s, dict)] if isinstance(ffprobe, dict) else []
    tracks = []
    if isinstance(mediainfo, dict):
        media = mediainfo.get('media')
        tracks = [t for t in (media or {}).get('track', []) if isinstance(t, dict)] if isinstance(media, dict) else []
    general = next((t for t in tracks if mi_type(t) == 'General'), None)
    menus = [t for t in tracks if mi_type(t) == 'Menu']
    others = [t for t in tracks if mi_type(t) in MI_KIND]
    entries, by_order = [], {}
    for track in others:
        order = stream_order(track.get('StreamOrder'))
        if order is not None:
            by_order.setdefault(order, track)
    kinds = {whole(s.get('index')): str(s.get('codec_type')) for s in streams}

    def chapter_like(menu):
        order = stream_order(menu.get('StreamOrder'))
        if order is None:
            return False
        if kinds:
            return kinds.get(order) in ('data', 'subtitle')   # a video or sound stream is never the chapter track
        return isinstance(menu.get('extra'), dict) and any(re.match(r'^_\d+_\d{2}_\d{2}_\d{3}$', str(k)) for k in menu['extra'])

    chapter_tracks = {stream_order(m.get('StreamOrder')): m for m in menus if chapter_like(m)}
    used = set()
    for stream in streams:
        index = whole(stream.get('index'))
        if index is None:
            problems['ffprobe'] = problems.get('ffprobe', 0) + 1
            continue
        if index in chapter_tracks:
            used.add(index)
            continue
        entries.append({'index': index, 'ff': stream, 'mi': by_order.get(index), 'kind': ff_kind(stream)})
        if index in by_order:
            used.add(index)
    unmatched = [t for t in others if stream_order(t.get('StreamOrder')) not in used]
    # Entries FFprobe did not list (it took out the hidden chapter picture track), or all of them when FFprobe is missing.
    pictures = [e for e in entries if e['kind'] == 'picture' and e['mi'] is None]
    rest = []
    for track in unmatched:
        order = stream_order(track.get('StreamOrder'))
        if mi_type(track) == 'Image' and pictures:
            name = track.get('Title')
            pick = next((e for e in pictures if name and tag(e['ff'].get('tags'), 'filename') == name), pictures[0])
            pictures.remove(pick)
            pick['mi'] = track
            continue
        if order is not None and not streams:
            entries.append({'index': order, 'ff': None, 'mi': track, 'kind': MI_KIND[mi_type(track)]})
        else:
            rest.append(track)
    entries.sort(key=lambda e: e['index'])
    return general, entries, rest, menus, chapter_tracks


# ----------------------------------------------------------------------------------------------------------------
# Chapters
# ----------------------------------------------------------------------------------------------------------------
def chapter_text(seconds):
    return clock(seconds)


def ffprobe_chapters(ffprobe):
    rows, extra = [], 0
    for chapter in (ffprobe or {}).get('chapters', []) if isinstance(ffprobe, dict) else []:
        if not isinstance(chapter, dict):
            continue
        start, end = number(chapter.get('start_time'), 0), number(chapter.get('end_time'), 0)
        if start is None:
            continue
        if len(rows) >= MAX_ROWS:
            extra += 1
            continue
        title = clean(tag(chapter.get('tags'), 'title') or '', 400)
        rows.append([clock(start), title, clock(end - start) if end is not None and end >= start else ''])
    return rows, extra


def mediainfo_chapters(menu):
    rows, extra = [], 0
    if not isinstance(menu, dict) or not isinstance(menu.get('extra'), dict):
        return rows, extra
    for key, value in menu['extra'].items():
        match = re.match(r'^_(\d+)_(\d{2})_(\d{2})_(\d{3})$', str(key))
        if not match:
            continue
        if len(rows) >= MAX_ROWS:
            extra += 1
            continue
        hours, minutes, seconds, millis = (int(g) for g in match.groups())
        start = hours * 3600 + minutes * 60 + seconds + millis / 1000
        name = str(value)
        if re.match(r'^[a-z]{2,3}(-[A-Za-z0-9]+)*:', name):
            name = name.split(':', 1)[1]
        rows.append([clock(start), clean(name, 400), ''])
    for position, row in enumerate(rows):
        if position + 1 < len(rows):
            nxt = _duration_tag(rows[position + 1][0])
            now = _duration_tag(row[0])
            row[2] = clock(nxt - now) if nxt is not None and now is not None and nxt >= now else ''
    return rows, extra


def chapters_section(ffprobe, menus, chapter_tracks, ours):
    """One list per source that has chapters, our reader's lists first (editions and languages)."""
    groups, lists = [], 0
    notes = []
    for item in (ours or {}).get('chapters', []) if isinstance(ours, dict) else []:
        if not isinstance(item, dict) or not isinstance(item.get('rows'), list):
            continue
        rows = [[clean(c, 400) for c in row[:3]] for row in item['rows'][:MAX_ROWS] if isinstance(row, (list, tuple))]
        lists += 1
        groups.append({'id': f'list-ours-{lists}', 'title': clean(item.get('title') or f'Chapter list {lists}', 200),
                       'level': S, 'columns': ['Start', 'Name', 'Length'], 'rows': rows, 'source': 'ours',
                       'note': clean(item.get('note') or '', 400), 'facts': [],
                       'more': max(len(item['rows']) - MAX_ROWS, 0)})
    if not groups:
        rows, extra = ffprobe_chapters(ffprobe)
        if rows:
            lists += 1
            groups.append({'id': 'list-ffprobe', 'title': 'Chapters (FFprobe)', 'level': S, 'columns': ['Start', 'Name', 'Length'],
                           'rows': rows, 'source': 'ffprobe', 'note': '', 'facts': [], 'more': extra})
    mi_menus = [m for m in menus if isinstance(m, dict) and isinstance(m.get('extra'), dict) and m['extra']]
    if not groups or len(mi_menus) > 1:
        for number_, menu in enumerate(mi_menus, 1):
            rows, extra = mediainfo_chapters(menu)
            if not rows:
                continue
            via_track = any(menu is m for m in chapter_tracks.values())
            if groups and not via_track and len(rows) == len(groups[0]['rows']) and len(mi_menus) == 1:
                continue
            lists += 1
            note = ('This is the QuickTime chapter track, the list most players use.' if via_track else
                    'This is the Nero chapter list (chpl box).' if len(mi_menus) > 1 else '')
            groups.append({'id': f'list-mediainfo-{number_}', 'title': 'Chapters (MediaInfo)' + (' - chapter track' if via_track
                                                                                                 else ' - Nero list' if note else ''),
                           'level': S, 'columns': ['Start', 'Name', 'Length'], 'rows': rows, 'source': 'mediainfo',
                           'note': note, 'facts': [], 'more': extra})
    if not groups:
        return None
    overview = {'id': 'overview', 'title': 'Overview', 'level': K, 'facts': [
        {'id': 'chapters.lists', 'label': 'Chapter lists', 'value': str(len(groups)), 'level': K, 'sources': [groups[0]['source']],
         'chosen': groups[0]['source']},
        {'id': 'chapters.count', 'label': 'Chapters in the first list', 'value': grouped(len(groups[0]['rows']) + groups[0]['more']),
         'level': K, 'sources': [groups[0]['source']], 'chosen': groups[0]['source']}]}
    return {'id': 'chapters', 'kind': 'chapters', 'title': 'Chapters', 'badges': [], 'groups': [overview] + groups}


# ----------------------------------------------------------------------------------------------------------------
# Whole-file scan facts, badges, notices, summary
# ----------------------------------------------------------------------------------------------------------------
def scan_groups(scan, target):
    """Groups of facts the whole-file scan measured for one stream (target = its FFprobe index) or for the file."""
    groups = {}
    for document in scan if isinstance(scan, list) else []:
        for section in (document.get('sections') or []) if isinstance(document, dict) else []:
            if not isinstance(section, dict) or section.get('streamIndex') != target:
                continue
            title = clean(section.get('group') or 'Measured across the whole file', 120)
            for fact in section.get('facts') or []:
                if not isinstance(fact, dict) or not fact.get('label') or fact.get('value') in (None, ''):
                    continue
                item = {'id': clean(fact.get('id') or 'scan.' + str(fact['label']), 120), 'label': clean(fact['label'], 200),
                        'value': clean(fact['value']), 'level': fact.get('level') if fact.get('level') in LEVELS else S,
                        'sources': ['scan'], 'chosen': 'scan'}
                if fact.get('exact'):
                    item['exact'] = clean(fact['exact'])
                if number(fact.get('number')) is not None:
                    item['number'] = number(fact['number'])
                groups.setdefault(title, []).append(item)
    return groups


def badge(text, kind, explain, sources):
    return {'id': re.sub(r'[^a-z0-9]+', '-', text.lower()).strip('-'), 'text': text, 'kind': kind, 'explain': explain,
            'sources': sources}


def video_badges(facts):
    by_id = {f['id']: f for f in facts}
    found = []
    hdr = by_id.get('video.hdr')
    if hdr:
        text = hdr['value'].lower()
        dolby = by_id.get('video.dolby_vision')
        for token, name, why in (('dolby vision', 'Dolby Vision', 'Dolby Vision dynamic HDR metadata is present.'),
                                 ('hdr10+', 'HDR10+', 'HDR10+ dynamic metadata is present.'),
                                 ('hlg', 'HLG', 'Hybrid Log-Gamma high dynamic range.'),
                                 ('hdr10', 'HDR10', 'HDR10 static high dynamic range metadata.')):
            if token in text and not (token == 'hdr10' and 'hdr10+' in text):
                label = name + (f' {dolby["value"]}' if name == 'Dolby Vision' and dolby and len(dolby['value']) < 14 else '')
                found.append(badge(label, 'hdr', why, hdr['sources']))
    size = by_id.get('video.resolution')
    if size and 'x' in size['value']:
        try:
            width, height = (int(p) for p in size['value'].split(' x '))
            if width >= 7680 or height >= 4320:
                found.append(badge('8K', 'size', 'The picture is 7680 wide or 4320 high, or more.', size['sources']))
            elif width >= 3840 or height >= 2160:
                found.append(badge('4K', 'size', 'The picture is 3840 wide or 2160 high, or more.', size['sources']))
        except ValueError:
            pass
    depth = by_id.get('video.bit_depth')
    if depth and depth['value'] in ('10-bit', '12-bit'):
        found.append(badge(depth['value'], 'depth', 'Each colour is stored with more than 8 bits.', depth['sources']))
    if by_id.get('video.stereo') or by_id.get('video.spatial'):
        found.append(badge('Spatial video', 'spatial', 'The picture holds views for spatial or 3D viewing.', ['ours']))
    return found


def audio_badges(facts):
    by_id = {f['id']: f for f in facts}
    found = []
    spatial = by_id.get('audio.spatial')
    if spatial:
        for token, name, why in (('atmos', 'Atmos', 'Dolby Atmos object audio is present.'),
                                 ('dts:x', 'DTS:X', 'DTS:X object audio is present.'),
                                 ('apac', 'Spatial audio', 'Apple Positional Audio Codec: spatial audio.'),
                                 ('iamf', 'Spatial audio', 'Immersive Audio Model and Formats: spatial audio.'),
                                 ('mpeg-h', 'Spatial audio', 'MPEG-H 3D Audio.'),
                                 ('ambisonic', 'Spatial audio', 'Ambisonic sound field.')):
            if token in spatial['value'].lower() and not any(b['text'] == name for b in found):
                found.append(badge(name, 'spatial', why, spatial['sources']))
    auro = by_id.get('audio.auro')
    if auro and auro['value'].lower().startswith('found'):
        found.append(badge('Auro-3D', 'spatial', 'Auro-3D immersive audio was found.', auro['sources']))
    compression = by_id.get('audio.compression')
    if compression and compression['value'].lower() == 'lossless':
        found.append(badge('Lossless', 'quality', 'The audio is stored without losing detail.', compression['sources']))
    return found


def build_notices(sources, sections, problems, scan_numbers, mismatches):
    notices = []

    def add(severity, text, about=None, sources_=None, affects=None):
        notice = {'id': f'notice-{len(notices) + 1}', 'severity': severity, 'text': clean(text, 600),
                  'sources': sources_ or []}
        if about:
            notice['about'] = about
        if affects:
            notice['affects'] = affects
        notices.append(notice)

    for source in sources:
        if source['id'] == 'scan':
            continue
        message = f'{source["name"]}: {source["message"]}' if source['message'] else ''
        if source['state'] == 'failed':
            add('worth knowing', f'{source["name"]} could not read this file. {message}'.strip(), None, [source['id']])
        elif source['state'] == 'timedOut':
            add('worth knowing', f'{source["name"]} did not finish in time, so its details are missing. {message}'.strip(),
                None, [source['id']])
        elif source['state'] == 'missing':
            add('info', f'{source["name"]} is not installed, so its details are missing.', None, [source['id']])
    for source, count in sorted(problems.items()):
        if count:
            add('info', f'{count} value{"s" if count != 1 else ""} from {SOURCE_NAMES[source]} could not be read and '
                        f'{"were" if count != 1 else "was"} left out.', None, [source])
    if mismatches:
        add('info', (f'{mismatches} details differ' if mismatches != 1 else '1 detail differs') +
            ' between sources. Each is marked, and the mark lists every source\'s value.', None, [])
    for fid, text, severity, about in scan_numbers:
        add(severity, text, about, ['scan'])
    for section in sections:
        if section['kind'] in ('audio', 'subtitle'):
            language = next((f for g in section['groups'] for f in g['facts'] if f['id'].endswith('.language')), None)
            if language and language['value'].startswith('Not set'):
                add('info', f'{section["title"]} has no language set.', section['id'], language['sources'])
    return notices


def scan_checks(scan, merged_facts):
    """Checks that compare what a file says with what the scan measured: (fact id, text, severity, section)."""
    found = []
    for document in scan if isinstance(scan, list) else []:
        for section in (document.get('sections') or []) if isinstance(document, dict) else []:
            if not isinstance(section, dict):
                continue
            target = section.get('streamIndex')
            about = 'file' if target == 'file' else f'stream:{target}' if isinstance(target, int) else None
            for fact in section.get('facts') or []:
                if not isinstance(fact, dict):
                    continue
                fid, value = fact.get('id'), number(fact.get('number'))
                text = str(fact.get('value', ''))
                if fid == 'scan.frame_rate_variable' and value == 1:
                    stated = merged_facts.get(target, {}).get('video.frame_rate_mode')
                    if stated and stated.lower().startswith('constant'):
                        found.append((fid, 'The frame rate is stated as constant but the measured frame spacing varies.',
                                      'worth knowing', about))
                elif fid == 'scan.duration' and value is not None:
                    stated = number(merged_facts.get('file', {}).get('file.duration.number'))
                    if stated is not None and abs(stated - value) > 1:
                        found.append((fid, f'The stated duration and the measured duration differ by '
                                           f'{abs(stated - value):.1f} s.', 'worth knowing', about))
                elif fid == 'scan.timing_gaps' and value and value > 0:
                    found.append((fid, f'Timing gaps or overlaps were found ({text}).', 'worth knowing', about))
                elif fid == 'scan.keyframe_spacing_max' and value is not None and value > 10:
                    found.append((fid, f'The longest gap between keyframes is {value:.1f} s, so seeking can be slow.',
                                  'info', about))
                elif fid == 'loudness.true_peak' and value is not None and value >= 0:
                    found.append((fid, f'The true peak is {value:.1f} dBFS, at or above 0, so the sound may clip.',
                                  'worth knowing', about))
                elif fid == 'scan.peak_bitrate_over_stated' and value == 1:
                    found.append((fid, 'The measured peak bit rate is above the stated maximum.', 'worth knowing', about))
    return found


# ----------------------------------------------------------------------------------------------------------------
# The model
# ----------------------------------------------------------------------------------------------------------------
def source_records(states, have):
    """All four sources, always, even when not run."""
    records = []
    for source in SOURCES:
        given = (states or {}).get(source) if isinstance(states, dict) else None
        given = given if isinstance(given, dict) else {}
        state = given.get('state') if given.get('state') in STATES else ('done' if have.get(source) else 'notRun')
        seconds = number(given.get('seconds'), 0)
        records.append({'id': source, 'name': SOURCE_NAMES[source], 'version': clean(given.get('version') or '', 80),
                        'state': state, 'seconds': round(seconds, 2) if seconds is not None else None,
                        'message': clean(given.get('message') or '', 400)})
    return records


def title_for(kind, number_, facts):
    by_id = {f['id']: f['value'] for f in facts}
    if by_id.get(f'{kind}.format'):
        by_id[f'{kind}.format'] = by_id[f'{kind}.format'].split(' (')[0]
    parts = [f'{KIND_NAMES.get(kind, kind.title())} {number_}']
    language = by_id.get(f'{kind}.language')
    if language and not language.startswith('Not set'):
        parts.append(language.split(' (')[0])
    parts.append(by_id.get(f'{kind}.format', ''))
    if kind == 'audio':
        parts.append(by_id.get('audio.channels', '') and (f'{by_id["audio.channels"]} channel' + ('' if by_id['audio.channels'] == '1' else 's')))
    if kind == 'video':
        parts.append(by_id.get('video.resolution', '').replace(' x ', 'x'))
    parts.append(by_id.get(f'{kind}.name', ''))
    return clean(' - '.join(p for p in parts if p), 200)


def describe_streams(sections):
    counts = {}
    for section in sections:
        if section['kind'] in KIND_NAMES:
            counts[section['kind']] = counts.get(section['kind'], 0) + 1
    names = {'video': 'video', 'audio': 'audio', 'subtitle': 'subtitle', 'picture': 'picture', 'data': 'data'}
    return ', '.join(f'{n} {names[k]}' for k, n in counts.items())


def build_model(file=None, ffprobe=None, mediainfo=None, ours=None, scan=None, states=None, raw=None, now=None, revision=1):
    """The model for one file. Every argument may be missing or damaged; the result then says so."""
    problems = {}
    ffprobe = ffprobe if isinstance(ffprobe, dict) else None
    mediainfo = mediainfo if isinstance(mediainfo, dict) else None
    ours = ours if isinstance(ours, dict) else {}
    have = {'ffprobe': ffprobe is not None, 'mediainfo': mediainfo is not None, 'ours': bool(ours),
            'scan': bool(scan)}
    sources = source_records(states, have)
    general, entries, leftovers, menus, chapter_tracks = entries_from(ffprobe, mediainfo, problems)
    sections, all_facts, mismatches, budget = [], {}, 0, MAX_FACTS

    def section_from(kind, section_id, title_hint, number_, ff, mi, ours_facts, target):
        nonlocal mismatches, budget
        values, read_ff, read_mi = collect(kind, ff, mi, ours_facts, problems)
        facts = []
        for spec in CATALOGUE[kind]:
            if spec[0] in values:
                merged = merge_fact(spec, values[spec[0]])
                if merged:
                    facts.append(merged)
        group_of = {spec[0]: spec[2] for spec in CATALOGUE[kind]}
        if kind == 'audio':
            facts = [f for f in facts if not (f['id'] == 'audio.bit_depth' and any(
                x['id'] == 'audio.compression' and x['value'].lower() == 'lossy' for x in facts))]
            profile_words = ' '.join(str(x) for x in ((ff or {}).get('profile'), (mi or {}).get('Format_Profile'),
                                                       (mi or {}).get('Format_Commercial_IfAny')) if x)
            core_only = not re.search(r'\bMA\b|lossless', profile_words)   # DTS-HD Master Audio is lossless, only a DTS core is not
            facts = [f for f in facts if not (f['id'] == 'audio.bit_depth' and f['chosen'] != 'ours' and core_only and
                                              codec_key((ff or {}).get('codec_name') or (mi or {}).get('Format') or '') in
                                              LOSSY_CODECS)]
        mismatches += sum(1 for f in facts if 'differs' in f)
        extras = {}
        if kind != 'file' or True:
            mi_other = other_facts('mediainfo', mi, read_mi, f'{kind}.mi', lambda k: bool(MI_SKIP.search(k)))
            ff_other = other_facts('ffprobe', ff, read_ff | FF_SKIP, f'{kind}.ff', lambda k: False)
            if mi_other:
                extras['Other details from MediaInfo'] = mi_other
            if ff_other:
                extras['Other details from FFprobe'] = ff_other
        measured = scan_groups(scan, target)
        for name, items in measured.items():
            extras[name if name.startswith(('Measured', 'Loudness', 'Picture check', 'Dolby')) else 'Measured across the whole file'] = \
                extras.get(name, []) + items
        total = len(facts) + sum(len(v) for v in extras.values())
        if total > budget:
            facts = facts[:max(budget, 0)]
            extras = {}
        budget -= len(facts) + sum(len(v) for v in extras.values())
        groups = group_facts(facts, group_of, extras)
        title = title_hint(facts) if callable(title_hint) else title_hint
        section = {'id': section_id, 'kind': kind, 'title': title, 'badges': [], 'groups': groups}
        return section, facts

    file_facts = ours.get('file') if isinstance(ours.get('file'), dict) else {}
    merged_numbers = {'file': {}}
    if ffprobe or mediainfo or file_facts:
        section, facts = section_from('file', 'file', 'File', 0, (ffprobe or {}).get('format'), general, file_facts, 'file')
        section['badges'] = []
        sections.append(section)
        fact = {f['id']: f for f in facts}
        if fact.get('file.duration'):
            seconds = _duration_tag(fact['file.duration']['value'])
            merged_numbers['file']['file.duration.number'] = seconds
    counts, summary_badges, stream_facts = {}, [], {}
    for entry in entries:
        kind = entry['kind']
        counts[kind] = counts.get(kind, 0) + 1
        ours_facts = (ours.get('streams') or {}).get(str(entry['index'])) if isinstance(ours.get('streams'), dict) else None
        number_ = counts[kind]
        section, facts = section_from(kind, f'stream:{entry["index"]}', None, number_, entry['ff'], entry['mi'], ours_facts,
                                      entry['index'])
        section['title'] = title_for(kind, number_, facts)
        section['streamIndex'] = entry['index']
        if entry['mi'] is not None and whole(entry['mi'].get('ID')) is not None:
            section['trackId'] = whole(entry['mi'].get('ID'))
        section['badges'] = video_badges(facts) if kind == 'video' else audio_badges(facts) if kind == 'audio' else []
        for item in section['badges']:
            if not any(b['text'] == item['text'] for b in summary_badges):
                summary_badges.append(item)
        stream_facts[entry['index']] = {f['id']: f['value'] for f in facts}
        sections.append(section)
    # MediaInfo entries that matched no stream and no chapter list are kept, never dropped.
    odd = []
    for position, track in enumerate(leftovers, 1):
        label = f'{mi_type(track) or "Entry"} {clean(track.get("Title") or track.get("Format") or "", 80)}'.strip()
        odd.extend(other_facts('mediainfo', {f'{label}: {k}': v for k, v in track.items()}, set(),
                               f'unmatched{position}', lambda k: bool(MI_SKIP.search(k.split(': ', 1)[-1])), limit=300))
    if odd:
        sections.append({'id': 'unmatched', 'kind': 'data', 'title': 'Unmatched MediaInfo details', 'badges': [],
                         'groups': [{'id': 'unmatched', 'title': 'Unmatched MediaInfo details', 'level': E, 'facts': odd}]})
    chapters = chapters_section(ffprobe, menus, chapter_tracks, ours)
    if chapters:
        sections.append(chapters)
    # Tags, not shown elsewhere.
    tag_facts = []
    for source, mapping in (('ffprobe', (ffprobe.get('format') if isinstance((ffprobe or {}).get('format'), dict) else {})
                                .get('tags') if ffprobe else None),):
        shown = {'title', 'major_brand', 'minor_version', 'compatible_brands', 'encoder', 'creation_time'}
        for key, value in (mapping or {}).items() if isinstance(mapping, dict) else []:
            if str(key).lower() in shown or isinstance(value, (dict, list)):
                continue
            tag_facts.append({'id': f'tag.{clean(key, 80)}', 'label': clean(key, 80), 'value': clean(value), 'level': S,
                              'sources': [source], 'chosen': source})
    if tag_facts:
        sections.append({'id': 'tags', 'kind': 'tags', 'title': 'Tags', 'badges': [],
                         'groups': [{'id': 'file-tags', 'title': 'File tags', 'level': S, 'facts': tag_facts[:2000]}]})
    # Sources are always listed, so that a failure is never silent.
    sections.append({'id': 'sources', 'kind': 'sources', 'title': 'Sources', 'badges': [], 'groups': [
        {'id': 'tools', 'title': 'What each source did', 'level': S, 'facts': [
            {'id': f'source.{s["id"]}', 'label': s['name'], 'level': S, 'sources': [s['id']], 'chosen': s['id'],
             'value': clean(' - '.join(p for p in (s['version'], {'done': 'done', 'failed': 'failed', 'timedOut': 'timed out',
                                                                   'notRun': 'not run', 'missing': 'not installed',
                                                                   'running': 'still running'}[s['state']],
                                                   f'{s["seconds"]} s' if s['seconds'] is not None else '', s['message']) if p))}
            for s in sources]}]})
    shapes = {'file': {**merged_numbers['file']}}
    shapes.update(stream_facts)
    notices = build_notices(sources, sections, problems, scan_checks(scan, shapes), mismatches)
    top = next((s for s in sections if s['id'] == 'file'), None)
    facts_by = {f['id']: f['value'] for g in (top['groups'] if top else []) for f in g['facts']}
    video = next((s for s in sections if s['kind'] == 'video'), None)
    pieces = [facts_by.get('file.container'), facts_by.get('file.duration', '').split('.')[0] if facts_by.get('file.duration') else None,
              facts_by.get('file.size', '').split(' ')[0] + ' ' + facts_by.get('file.size', '').split(' ')[1]
              if len(facts_by.get('file.size', '').split(' ')) > 1 else None]
    line = ', '.join(p for p in pieces if p)
    if video:
        vfacts = {f['id']: f['value'] for g in video['groups'] for f in g['facts']}
        line += ' - ' + ' '.join(p for p in (vfacts.get('video.format'), vfacts.get('video.resolution', '').replace(' x ', 'x'),
                                             vfacts.get('video.frame_rate', '').split(' (')[0]) if p)
    described = describe_streams(sections)
    if described:
        line += ' - ' + described
    chapter_count = next((f['value'] for s in sections if s['id'] == 'chapters' for g in s['groups'] for f in g['facts']
                          if f['id'] == 'chapters.count'), None)
    if chapter_count:
        line += f' - {chapter_count} chapters'
    for section in sections:
        if section['kind'] == 'audio':
            for item in section['badges']:
                if not any(b['text'] == item['text'] for b in summary_badges):
                    summary_badges.append(item)
    name = (file or {}).get('name') if isinstance(file, dict) else None
    raw = raw if isinstance(raw, dict) else {}
    kept = {key: (clean(value, RAW_CAP, keep_lines=True) if isinstance(value, str) else value) for key, value in raw.items()
            if key in ('mediainfoText', 'mediainfoFullText', 'ffprobeText')}
    cut = [RAW_NAMES[key] for key, value in raw.items() if key in RAW_NAMES and isinstance(value, str) and len(value) > RAW_CAP]
    kept['mediainfoJSON'] = scrub(mediainfo)
    kept['ffprobeJSON'] = scrub(ffprobe)
    kept['scanText'] = [clean(t, RAW_CAP, keep_lines=True) for t in raw.get('scanText', []) if isinstance(t, str)][:20]
    for name_ in cut:   # said plainly: a cut tool output is not the whole output, and cut JSON is not valid JSON
        notices.append({'id': f'notice-{len(notices) + 1}', 'severity': 'worth knowing', 'sources': [],
                        'text': f'The {name_} output is longer than {RAW_CAP:,} characters, so its raw view and a saved raw '
                                f'file end with a note saying how much was left out. A saved FFprobe file cut this way is '
                                f'not complete JSON.'})
    return {'schema': SCHEMA, 'revision': revision, 'file': dict(file) if isinstance(file, dict) else {},
            'readAt': now, 'sources': sources, 'summary': {'line': clean(line.strip(' -,') or (name or 'Unreadable file'), 600),
                                                           'badges': summary_badges},
            'notices': notices, 'sections': sections, 'raw': kept}
