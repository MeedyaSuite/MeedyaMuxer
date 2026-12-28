# The grouped Properties model: merges what FFprobe, MediaInfo, our own checks and our whole-file scan said (D-190, D-191).
# Copyright © 2026 MWBM Partners. All rights reserved.
# This file is the "merge" half of the Properties window. Four sources describe one media file: FFprobe (the FFmpeg
# inspector, JSON output), MediaInfo (a second inspector, JSON --Full output), our own checks (HDR sampling, language
# tags, spatial video and so on) and our whole-file scan (measured figures such as loudness). This module takes what
# each of them said, lines the facts up (same stream, same kind of fact), picks one value to show, and records the
# values of every source that disagrees, so that nothing any tool says is dropped.
#
# Callers: src/engine/properties_read.py builds the inputs and calls build_model(); tests/test_properties_model.py pins the
# output against stored golden models; the Swift side (src/apple/PropertiesModel.swift) reads the JSON this produces.
# Schema, field by field: docs/properties-json.md. Decisions: D-190 (the grouped model), D-191 (which source wins).
# Standards used here: FFprobe JSON https://ffmpeg.org/ffprobe.html and MediaInfo https://www.mediaarea.net/en/MediaInfo

"""Pure merging. This module starts no program and reads no file, so golden tests and fuzzing need no media.

Input: the parsed FFprobe JSON, the parsed MediaInfo JSON (--Full), the facts of our own checks, the structured facts of
the whole-file scan, and what each source did (done, failed, timed out, missing, not run). Output: one JSON-ready
document, `schema` 1, documented in docs/properties-json.md. Every fact says which sources agreed; a fact on which the
sources differ shows the preferred value and lists every source's value (nothing any source states is dropped).
"""
# math.isfinite() is used to refuse NaN and infinity, which JSON cannot hold and which break sums and comparisons.
import math
# re: regular expressions, used to normalise names, parse timestamps and read pixel-format names.
# https://docs.python.org/3/library/re.html
import re

# The central table of DTS kinds (D-310): DTS-UHD / DTS:X Profile 2, IMAX Enhanced and the classic family.
import dts_variant
# The one table of two-channel sound kinds (D-316, D-318).
import stereo_kind
# Fraction keeps frame rates exact (24000/1001 stays a ratio, never a rounded float).
# https://docs.python.org/3/library/fractions.html
from fractions import Fraction

# Version number of the JSON document this module writes (docs/properties-json.md); readers check it.
SCHEMA = 1
# The four sources, in the default order used to break ties when a family of facts names no preference.
SOURCES = ('ours', 'mediainfo', 'ffprobe', 'scan')
# Friendly names of the sources as shown in the window and in notices.
SOURCE_NAMES = {'ours': 'Our checks', 'mediainfo': 'MediaInfo', 'ffprobe': 'FFprobe', 'scan': 'Our scan'}
# Every state a source can be in: finished, failed, ran out of time, not started, tool absent, still working.
STATES = ('done', 'failed', 'timedOut', 'notRun', 'missing', 'running')
# The three detail levels a fact can belong to, from the most important to the most detailed.
LEVELS = ('key', 'standard', 'everything')
# Maps each level name to its number (key 0, standard 1, everything 2) so the lowest level of a group can be found.
RANK = {name: number for number, name in enumerate(LEVELS)}
# Longest text kept for one shown value; longer text is cut with a note saying how much was left out (see clean()).
TEXT_CAP = 2000
# Which tool each raw-text field in the `raw` argument comes from, used in the notice about an over-long output.
RAW_NAMES = {'mediainfoText': 'MediaInfo', 'mediainfoFullText': 'MediaInfo (full)', 'ffprobeText': 'FFprobe'}
# Longest raw tool output kept, in characters (4 million), so one huge file cannot make the model unmanageable.
RAW_CAP = 4_000_000
# Most facts one model may hold in total; build_model() trims the remainder once this budget is spent.
MAX_FACTS = 50_000
# Most chapter rows kept per chapter list; the rest are only counted (the 'more' field).
MAX_ROWS = 5000

# Which source wins for each family of fact (D-191), and why. The order is the order of preference.
# Each entry is: family name -> (sources from most to least trusted, the plain sentence shown to the user in the
# "why this source" explanation). A family name is referenced by the sixth column of the catalogue tables below.
PREFERENCE = {
    # Container name: MediaInfo gives one name; FFprobe lists several names for one format, so it is second.
    'container': (('mediainfo', 'ffprobe'), 'MediaInfo names the container; FFprobe gives a list of names.'),
    # Size, duration, bit rate, start time: our own file-system figure first, then FFprobe's finer figures.
    'finer': (('ours', 'ffprobe', 'mediainfo'), 'The file system, then FFprobe, whose figures are finer.'),
    # Per-stream duration: Matroska stores no real stream duration for FFprobe to read, only a tag, so MediaInfo leads.
    'stream_duration': (('mediainfo', 'ffprobe'), 'FFprobe has only a tag for stream durations in Matroska.'),
    # Codec details (profile, level, tier): MediaInfo's commercial naming is richer than FFprobe's.
    'codec': (('mediainfo', 'ffprobe'), 'MediaInfo gives the commercial name, profile, level and tier.'),
    # Picture shape and stream setup: FFprobe reads the codec's own setup data, so it leads.
    'shape': (('ffprobe', 'mediainfo'), 'FFprobe reads the stream\'s own setup.'),
    # Colour names: both name the same values once colour_key() has made the spellings alike.
    'colour': (('ffprobe', 'mediainfo'), 'Both name the same values once the names are made alike.'),
    # HDR: our own frame-sampling check first, because FFprobe misses HDR10 that is carried only in SEI messages.
    'hdr': (('ours', 'mediainfo', 'ffprobe'), 'Our check samples frames; FFprobe misses HDR10 stored only as SEI messages.'),
    # Spatial audio: any source that says yes is shown, with the source named.
    'spatial': (('ours', 'mediainfo', 'ffprobe'), 'A yes from either source is shown, with its source.'),
    # Channel layout: the two tools name layouts differently, so both are shown (see the 'joined' kind).
    'layout': (('ffprobe', 'mediainfo'), 'The two sources use different names for the layout, so both are shown.'),
    # Audio bit depth: hidden for lossy audio, where MediaInfo reports the decoder's depth, not a stored one.
    'bit_depth': (('ffprobe', 'mediainfo'), 'Not shown for lossy audio, where MediaInfo reports the decoder\'s depth.'),
    # Language: Matroska IETF language tags and MP4 extended language tags are read by us and by MediaInfo.
    'language': (('ours', 'mediainfo', 'ffprobe'),
                 'Matroska IETF tags and MP4 extended language tags are read by us and by MediaInfo; FFprobe shows '
                 'only the old three-letter code.'),
    # Flags (default, forced, and so on): the union of every source is shown; differing names are listed.
    'flags': (('ours', 'ffprobe', 'mediainfo'), 'The flags of every source are combined; sources that name flags '
              'differently are listed.'),
    # Free text such as a title or encoder name: MediaInfo first, FFprobe where MediaInfo is silent.
    'tool': (('mediainfo', 'ffprobe'), 'MediaInfo first; FFprobe where MediaInfo does not say.'),
    # Whether the file is laid out for streaming: our own header reading first (it knows fragmented and not applicable), MediaInfo after.
    'streamable': (('ours', 'mediainfo', 'ffprobe'), 'Our own reading of the file\'s top-level boxes first; MediaInfo where that cannot say.'),
    # Facts only one source can state (for example our own camera or lens read): that source is the only choice.
    'only': (('ours', 'mediainfo', 'ffprobe', 'scan'), 'Only one source states this.'),
}
# Ready-made sentence for each family, "Order: MediaInfo, then FFprobe. <why>", shown beside a fact whose sources
# differ. A dict comprehension: it walks PREFERENCE and joins the friendly source names in order.
RULE_TEXT = {name: 'Order: ' + ', then '.join(SOURCE_NAMES[s] for s in order) + '. ' + why
             for name, (order, why) in PREFERENCE.items()}

# Two-letter language code -> English name, for the languages most often met; a code not listed is shown as its code.
# Codes follow ISO 639-1 (https://www.loc.gov/standards/iso639-2/php/code_list.php) and BCP 47
# (https://www.rfc-editor.org/rfc/rfc5646.html).
LANGUAGE_NAMES = {
    'en': 'English', 'fr': 'French', 'de': 'German', 'es': 'Spanish', 'it': 'Italian', 'pt': 'Portuguese',
    'ja': 'Japanese', 'ko': 'Korean', 'zh': 'Chinese', 'ru': 'Russian', 'nl': 'Dutch', 'sv': 'Swedish',
    'no': 'Norwegian', 'da': 'Danish', 'fi': 'Finnish', 'pl': 'Polish', 'tr': 'Turkish', 'ar': 'Arabic',
    'he': 'Hebrew', 'hi': 'Hindi', 'cs': 'Czech', 'el': 'Greek', 'hu': 'Hungarian', 'th': 'Thai',
    'uk': 'Ukrainian', 'ca': 'Catalan', 'vi': 'Vietnamese', 'id': 'Indonesian', 'ro': 'Romanian',
    'bg': 'Bulgarian', 'hr': 'Croatian', 'sr': 'Serbian', 'sk': 'Slovak', 'sl': 'Slovenian'}
# Three-letter ISO 639-2 codes (bibliographic 'fre' and terminology 'fra' forms both appear in real files) -> the
# two-letter code, so 'eng' from FFprobe and 'en' from MediaInfo compare as the same language.
# https://www.loc.gov/standards/iso639-2/php/code_list.php
LANGUAGE_THREE = {
    'eng': 'en', 'fre': 'fr', 'fra': 'fr', 'ger': 'de', 'deu': 'de', 'spa': 'es', 'ita': 'it', 'por': 'pt',
    'jpn': 'ja', 'kor': 'ko', 'chi': 'zh', 'zho': 'zh', 'rus': 'ru', 'dut': 'nl', 'nld': 'nl', 'swe': 'sv',
    'nor': 'no', 'nob': 'no', 'dan': 'da', 'fin': 'fi', 'pol': 'pl', 'tur': 'tr', 'ara': 'ar', 'heb': 'he',
    'hin': 'hi', 'cze': 'cs', 'ces': 'cs', 'gre': 'el', 'ell': 'el', 'hun': 'hu', 'tha': 'th', 'ukr': 'uk',
    'cat': 'ca', 'vie': 'vi', 'ind': 'id', 'rum': 'ro', 'ron': 'ro', 'bul': 'bg', 'hrv': 'hr', 'srp': 'sr',
    'slk': 'sk', 'slo': 'sk', 'slv': 'sl'}
# FFprobe codec_name -> the name shown to people. A codec not listed is shown as FFprobe wrote it.
PRETTY_CODEC = {
    'hevc': 'HEVC', 'h264': 'AVC (H.264)', 'mpeg2video': 'MPEG-2 Video', 'mpeg4': 'MPEG-4 Visual', 'vp9': 'VP9',
    'av1': 'AV1', 'prores': 'Apple ProRes', 'vc1': 'VC-1', 'eac3': 'E-AC-3', 'ac3': 'AC-3', 'aac': 'AAC',
    'flac': 'FLAC', 'opus': 'Opus', 'vorbis': 'Vorbis', 'mp3': 'MP3', 'mp2': 'MP2', 'truehd': 'Dolby TrueHD',
    'dts': 'DTS', 'alac': 'ALAC', 'subrip': 'SubRip text', 'ass': 'ASS text', 'ssa': 'SSA text',
    'mov_text': 'Timed text (3GPP)', 'webvtt': 'WebVTT', 'hdmv_pgs_subtitle': 'PGS pictures',
    'dvd_subtitle': 'VobSub pictures', 'dvb_subtitle': 'DVB pictures', 'eia_608': 'CEA-608', 'png': 'PNG',
    'mjpeg': 'JPEG', 'bmp': 'BMP', 'gif': 'GIF', 'webp': 'WebP', 'bin_data': 'Binary data'}
# The same idea for the normalised keys that codec_key() makes (used for subtitle names where the two tools differ).
PRETTY_KEY = {'dtsuhd': 'DTS-UHD', 'srt': 'SubRip text', 'ass': 'ASS text', 'movtext': 'Timed text (3GPP)', 'pgs': 'PGS pictures',
              'vobsub': 'VobSub pictures', 'webvtt': 'WebVTT'}
# Spelling differences between MediaInfo and FFprobe codec names, after codec_key() has stripped punctuation and
# lowercased: maps one tool's key onto the other's key so the two compare as equal.
CODEC_ALIAS = {'avc': 'h264', 'h265': 'hevc', 'mpegaudio': 'mp3', 'dtshd': 'dts', 'dtshdma': 'dts', 'subrip': 'srt',
               'utf8': 'srt', 'ssa': 'ass', 'timedtext': 'movtext', 'hdmvpgssubtitle': 'pgs', 'dvdsubtitle': 'vobsub',
               'mpeg2video': 'mpeg2', 'mpegvideo': 'mpeg2', 'mjpeg': 'jpeg', 'aaclc': 'aac', 'mlp': 'truehd',
               'dolbytruehd': 'truehd', 'mpeg4visual': 'mpeg4', 'ffv1': 'ffv1'}
# Codecs that always keep every sample exactly; 'mlp' (Meridian Lossless Packing) is the container of Dolby TrueHD.
LOSSLESS_CODECS = {'flac', 'alac', 'truehd', 'ape', 'wavpack', 'tta', 'mlp'}
# Codecs that throw detail away. DTS is listed here, but is_lossless() overrides it when the profile says MA.
LOSSY_CODECS = {'aac', 'ac3', 'eac3', 'mp3', 'mp2', 'opus', 'vorbis', 'dts', 'wmav2', 'amr_nb'}   # 'dts' is lossy unless its profile says MA

# Flag names, in the order they are shown.
# The flag names as shown, in display order (the order a joined flag string uses).
FLAGS = ('default', 'forced', 'original', 'commentary', 'dub', 'audio description', 'hearing impaired')
# MediaInfo's ServiceKind letters (the ATSC/ETSI audio service type) -> flag names: C commentary, O original, HI hearing
# impaired, VI visually impaired (shown as audio description).
MI_SERVICE = {'C': 'commentary', 'O': 'original', 'HI': 'hearing impaired', 'VI': 'audio description'}
# FFprobe 'disposition' keys (a 0/1 flag object on each stream) -> our flag names.
FF_FLAGS = {'default': 'default', 'forced': 'forced', 'original': 'original', 'comment': 'commentary', 'dub': 'dub',
            'visual_impaired': 'audio description', 'hearing_impaired': 'hearing impaired'}
# FFprobe disposition keys that exist but are not shown as flags, so they never appear as 'other details'.
FF_FLAG_UNUSED = {'lyrics', 'karaoke', 'clean_effects', 'attached_pic', 'timed_thumbnails', 'non_diegetic', 'captions',
                  'descriptions', 'metadata', 'dependent', 'still_image', 'multilayer'}

# Invisible text-direction and zero-width characters (embeddings, overrides, isolates, direction marks, Arabic letter mark,
# zero-width space and joiners, word joiner, byte-order mark). A tag containing them could reorder or hide what the
# window shows, so clean() turns them into visible escapes. The first nine are the literal characters U+202A to U+202E
# and U+2066 to U+2069; the rest are written as \u escapes.
BIDI = '‪‫‬‭‮⁦⁧⁨⁩\u200e\u200f\u061c\u200b\u200c\u200d\u2060\ufeff'


# ----------------------------------------------------------------------------------------------------------------
# Safe text and numbers
# ----------------------------------------------------------------------------------------------------------------
# Make any value safe to put in the window or a file. Input: any value (non-strings are converted with str()), a
# length cap in characters and `keep_lines` (True for whole tool outputs shown as they are). Output: a string in which
# control characters, C1 controls, line and paragraph separators and the BIDI characters above are replaced by visible
# escapes, cut to `cap` characters with a note saying how many more there were. Raises nothing; has no side effects.
# Reason for the escapes: a media tag is outside text and may hold characters that hide or reorder what is shown.
def clean(value, cap=TEXT_CAP, keep_lines=False):
    """Text that is safe to show: control and text-direction characters become visible escapes, and it is capped.
    `keep_lines` is for whole tool outputs shown as they are: line ends and tabs stay (the rest is still escaped)."""
    # Turn the value into text first; str() is safe for numbers, None and anything else a tool might give.
    text = value if isinstance(value, str) else str(value)
    # Collect the output pieces in a list and join once at the end, which is faster than repeated string joins.
    out = []
    # Characters of the input used so far and length of the output so far: the walk stops once the output reaches the cap, so
    # a multi-megabyte input is not scanned fully and the count of unseen characters is exact however long the input is (#379).
    used = shown = fully = 0
    for char in text:
        # Enough output: the rest is only counted.
        if shown >= cap:
            break
        used += 1
        # ord() gives the Unicode code point, so the range tests below can be plain integer comparisons.
        code = ord(char)
        # In keep-lines mode a newline or tab is real layout in a tool output, so it is kept as it is.
        if keep_lines and char in '\n\t':
            # Keep the character itself.
            out.append(char)
        # Dangerous characters: text-direction marks, ASCII control codes (below 32), DEL and C1 controls (127-159), and the Unicode line/paragraph separators U+2028 and U+2029.
        elif char in BIDI or code < 32 or 127 <= code < 160 or code in (0x2028, 0x2029):
            # Raw tool output may be JSON, where \uXXXX is a legal escape but \x85 is not, so always use the \u form here.
            if keep_lines:   # a whole tool output, which may be JSON: \\uXXXX is a valid JSON escape, \\x85 is not
                # f-string: format the code point as four lowercase hex digits after the backslash-u.
                out.append(f'\\u{code:04x}')
            else:
                # Ordinary mode: code points above 255 use \uXXXX, other controls use \xXX, and the three common whitespace controls get
                # their familiar names (backslash-n, backslash-t, backslash-r). A chained conditional expression picks the form.
                out.append(f'\\u{code:04x}' if code > 255 else f'\\x{code:02x}' if char not in '\n\t\r' else
                           {'\n': '\\n', '\t': '\\t', '\r': '\\r'}[char])
        # Any other character is harmless and is kept unchanged.
        else:
            # Append it to the output list.
            out.append(char)
        # Grow the output length; `fully` is how many input characters are shown whole within the cap.
        shown += len(out[-1])
        if shown <= cap:
            fully = used
    # Join the pieces back into one string.
    joined = ''.join(out)
    # Short enough and nothing left unread: return as is. Otherwise cut at the cap and say how many of the INPUT characters
    # were not shown (:, adds thousands separators); this stays right however much longer than the cap the input is (#379).
    if used >= len(text) and len(joined) <= cap:
        return joined
    return joined[:cap] + f'… ({len(text) - fully:,} more characters)'


# Read a real number from a number or numeric text. Input: any value and an optional minimum. Output: a float, or None
# when the value is not a number, is NaN or infinite, is a bool, or is below the minimum. Raises nothing. Reason: tool
# JSON mixes numbers and numeric strings, and Python's bool is a kind of int that must not pass for a number.
def number(value, minimum=None):
    """A finite number from a number or a numeric string, or None (booleans and NaN are not numbers)."""
    # True and False are ints in Python, so refuse them explicitly; a flag is not a quantity.
    if isinstance(value, bool):
        # Booleans are not numbers here.
        return None
    # float() on text can raise ValueError (not numeric) or OverflowError (an enormous int); guard both.
    try:
        # Only ints, floats and strings are convertible; anything else (lists, dicts, None) gives None.
        result = float(value) if isinstance(value, (int, float, str)) else None
    # Unreadable text or a number too large for a float: treat as 'no number'.
    except (ValueError, OverflowError):
        # Not numeric text, or a number too big for a float: callers then treat the field as missing.
        return None
    # Refuse None, NaN and infinity (math.isfinite) and anything below the stated minimum.
    if result is None or not math.isfinite(result) or (minimum is not None and result < minimum):
        # Report no number.
        return None
    # A real, finite float that passed the minimum test.
    return result


# A whole number (int) from the same kinds of input as number(). Input: a value and a minimum (default 0, so negatives
# are refused). Output: an int, or None when it is not a number, is below the minimum, or is larger than 1e18 (so a
# corrupt figure cannot overflow a 64-bit reader). No side effects.
def whole(value, minimum=0):
    # Reuse number() for the parsing, including its refusal of booleans, NaN and infinity.
    found = number(value, minimum)
    # Reject huge magnitudes, otherwise truncate the float to an int.
    return None if found is None or abs(found) > 1e18 else int(found)


# The stream number from MediaInfo's StreamOrder field. Input: text such as '3', or '0-3' (programme number then stream
# number, as MediaInfo writes it for MPEG transport streams) or a number. Output: an int, or None. This number is
# FFprobe's stream index, which is how the two tools' streams are matched up (see entries_from()).
def stream_order(value):
    """The stream number from MediaInfo's StreamOrder: '3', or '0-3' (programme-stream, as in MPEG-TS) giving 3."""
    # An inner hyphen (after stripping any at the ends) means 'programme-stream' form.
    if isinstance(value, str) and '-' in value.strip('-'):
        # Keep only what follows the last hyphen: the stream number inside that programme.
        value = value.strip().rsplit('-', 1)[-1]
    # Convert whatever is left with whole(); a missing or odd value gives None.
    return whole(value)


# A Fraction from text like '24000/1001' or a plain number. Input: value. Output: an exact Fraction greater than zero,
# or None when the value is zero, negative, unreadable or has a zero denominator. FFprobe writes frame rates and aspect
# ratios as fractions, and keeping them exact avoids 23.976 versus 23.97602 mismatches. Raises nothing.
def ratio(value):
    """A Fraction from '24000/1001' or a number; None when it is zero, unreadable or not a finite positive."""
    # Parsing text can raise ValueError (bad text) or ZeroDivisionError ('1/0'); both are caught below.
    try:
        # Text with a slash is a fraction 'top/bottom'.
        if isinstance(value, str) and '/' in value:
            # Split at the first slash only, so extra slashes stay in the bottom part and fail to parse.
            top, bottom = value.split('/', 1)
            # Fraction(a, b) accepts Fraction arguments, so each side may itself be a decimal such as '1.5'.
            found = Fraction(Fraction(top.strip()), Fraction(bottom.strip()))
        else:
            # Otherwise take a plain number; str() of the float feeds Fraction its exact decimal text. number() is called twice, once to test and once to use.
            found = Fraction(str(number(value))) if number(value) is not None else None
    # Bad text, a zero denominator or a value too big: no ratio.
    except (ValueError, ZeroDivisionError, OverflowError):
        # Text that is not a fraction, or a zero denominator: the frame rate or aspect ratio is treated as unknown.
        return None
    # Only strictly positive ratios are meaningful frame rates or aspect ratios.
    return found if found is not None and found > 0 else None


# A deep copy of tool JSON that is safe to store and show. Input: any value read from JSON, and the current depth.
# Output: the same shape with every string passed through clean() (cap 4000), keys cleaned (cap 200), lists and objects
# limited to 100,000 entries, NaN and infinity replaced by None and integers beyond 1e18 turned into strings. Nesting
# deeper than 40 levels becomes None, so a hostile file cannot cause runaway recursion. No side effects.
def scrub(value, depth=0):
    """A copy of tool output that is safe to store and show: strings cleaned and capped, NaN and infinity gone."""
    # Stop at 40 levels; deeper structure is dropped instead of recursed into.
    if depth > 40:
        # Deeper than the limit: nothing kept.
        return None
    # An object: rebuild it with cleaned keys and recursively scrubbed values.
    if isinstance(value, dict):
        # dict comprehension over at most 100,000 items; clean() keeps keys short and free of control characters.
        return {clean(key, 200): scrub(item, depth + 1) for key, item in list(value.items())[:100_000]}
    # A list or tuple becomes a list.
    if isinstance(value, (list, tuple)):
        # list comprehension; each item is scrubbed one level deeper, the first 100,000 only.
        return [scrub(item, depth + 1) for item in list(value)[:100_000]]
    # Floats must be finite to be valid JSON.
    if isinstance(value, float):
        # NaN and infinity become None (JSON null).
        return value if math.isfinite(value) else None
    # Ints, booleans and None pass through (bool is a kind of int).
    if isinstance(value, (int, bool)) or value is None:
        # A very large int is stored as its text so a 64-bit reader cannot overflow; other values are kept. Reason for the 1e18 limit is not recorded; it matches whole().
        return value if not isinstance(value, int) or abs(value) < 10 ** 18 else str(value)
    # Everything else is treated as text and cleaned (cap 4000).
    return clean(value, 4000)


# Format a count with thousands separators ('12,345'), the style used in friendly text. Input: a number. Output: a string.
def grouped(count):
    # The ',' format specifier inserts the separators.
    return f'{count:,}'


# ----------------------------------------------------------------------------------------------------------------
# Kinds of value: how each is made comparable, compared and written in friendly words
# ----------------------------------------------------------------------------------------------------------------
# A duration in friendly clock form 'H:MM:SS.mmm'. Input: seconds (a number, may be negative). Output: text, with a
# leading '-' for a negative value that is not zero after rounding. Hours are not limited to two digits.
# Also used by chapters, and parsed back by _duration_tag().
def clock(seconds):
    # Round to whole milliseconds; integer arithmetic below avoids floating-point drift in the digits.
    total = int(round(abs(seconds) * 1000))
    # Sign only if the rounded value is non-zero, so -0.0001 does not show as '-0:00:00.000'.
    return (('-' if seconds < 0 and total else '') +
            # Hours, minutes (zero padded to 2), seconds (2) and milliseconds (3); // is whole division and % the remainder.
            f'{total // 3_600_000}:{total // 60_000 % 60:02}:{total // 1000 % 60:02}.{total % 1000:03}')


# A byte count in decimal units ('1.50 GB'), as file managers on macOS show them (1 GB = 1e9 bytes). Input: count. Output: text.
def size_text(count):
    # Try the largest unit first.
    for unit, step in (('GB', 1e9), ('MB', 1e6), ('kB', 1e3)):
        # The first unit the count reaches is used.
        if count >= step:
            # Two decimals keep the figure precise enough to compare with other tools.
            return f'{count / step:.2f} {unit}'
    # Under 1 kB: show the exact byte count.
    return f'{count} bytes'


# A bit rate as text: Mb/s from one million bits per second, kb/s from one thousand, else b/s. Input: bits per second.
def rate_text(bits):
    # Chained conditional expression picks the largest sensible unit.
    return f'{bits / 1e6:.2f} Mb/s' if bits >= 1e6 else f'{bits / 1e3:,.0f} kb/s' if bits >= 1e3 else f'{bits:,.0f} b/s'


# A sample rate as text: kHz from 1000 Hz up, with the 'g' format dropping trailing zeros (44100 -> '44.1 kHz').
def hertz_text(rate):
    # Choose kHz or Hz by magnitude.
    return f'{rate / 1000:g} kHz' if rate >= 1000 else f'{rate:g} Hz'


# The NTSC-family frame rates, which are the film or video rates divided by 1.001 (23.976, 29.97, 59.94, 119.88). Tools
# often print them as decimals; frame_rate_parts() snaps close decimals to these exact ratios.
NTSC = (Fraction(24000, 1001), Fraction(30000, 1001), Fraction(60000, 1001), Fraction(120000, 1001))


# Decide the exact frame rate to show. Input: a raw rate (text such as '24000/1001', a decimal, or a number). Output: a
# Fraction, or None when unreadable. A true fraction is trusted as given; a decimal within 0.001 of an NTSC rate (but
# not a whole number) is replaced by that exact NTSC ratio, so '23.976' shows as 24000/1001.
def frame_rate_parts(raw):
    # Parse to an exact positive Fraction.
    found = ratio(raw)
    # ratio() gave None: the text was unreadable or the rate was zero or negative.
    if found is None:
        # Unreadable: nothing to show.
        return None
    # Fractions (text with a slash) and whole numbers need no snapping.
    if found.denominator == 1 or '/' in str(raw):
        # A real fraction, or text ending '/1', is returned exactly as parsed.
        if found.denominator != 1 or str(raw).strip().endswith('/1'):
            # A fraction as written (for example 25/1 or 24000/1001) is exact already, so it is not snapped to an NTSC rate.
            return found
    # Look for an NTSC rate within 0.001 that is not itself a whole number; next() takes the first match or None.
    near = next((n for n in NTSC if abs(float(n) - float(found)) < 0.001 and abs(float(found) - round(float(found))) > 1e-9),
                None)
    # Use the snapped NTSC ratio if there is one, otherwise the value as parsed.
    return near or found


# Make a language code comparable. Input: raw text. Output: lowercase text with '-' separators and any three-letter first
# part converted to its two-letter form ('eng-US' -> 'en-us'), or None when empty. Reason: MediaInfo writes BCP 47 tags,
# FFprobe writes three-letter codes, and they must match. See https://www.rfc-editor.org/rfc/rfc5646.html
def language_key(raw):
    # Clean and shorten, treat '_' as '-', fold case and trim spaces.
    text = clean(raw, 40).strip().replace('_', '-').lower()
    # Nothing there: no language.
    if not text:
        # An empty language field means the file does not say.
        return None
    # Starred assignment: first subtag in `first`, any region or script subtags in `rest`.
    first, *rest = text.split('-')
    # Swap a known three-letter code for its two-letter form, keep the other subtags as they are.
    return '-'.join([LANGUAGE_THREE.get(first, first)] + rest)


# A language as people read it, such as 'English (en-GB)'. Input: raw code. Output: text, or None when empty. 'und'
# (undetermined) shows as 'Not set (und)'; 'zxx' (no linguistic content) and 'mul' (several languages) show the raw
# text; unknown codes show only the code. Region subtags are upper-cased, four-letter script subtags title-cased.
def language_text(raw):
    # language_key() lowercases and maps three-letter codes to two-letter ones, so the region logic below works on one spelling.
    key = language_key(raw)
    # language_key() returns None only for empty text.
    if key is None:
        # The caller then leaves the language fact out.
        return None
    # The primary language subtag.
    first = key.split('-')[0]
    # Tidy the rest: 2 letters = region (upper case, 'GB'), 4 letters = script (title case, 'Latn'), others unchanged.
    shown = '-'.join([first] + [p.upper() if len(p) == 2 else p.title() if len(p) == 4 else p for p in key.split('-')[1:]])
    # Special codes that are not real languages.
    if first in ('und', 'zxx', 'mul'):
        # 'und' is called 'Not set' for users; 'zxx' and 'mul' keep the text the file had.
        return f'Not set ({shown})' if first == 'und' else clean(raw, 40)
    # Look up the English name of the language.
    name = LANGUAGE_NAMES.get(first)
    # 'English (en-GB)' for a known language, just the code for an unknown one.
    return f'{name} ({shown})' if name else shown


# A codec comparison key. Input: a codec name, or a (name, extra) tuple or list as the catalogue gives. Output: the name
# lowercased with everything but letters and digits removed, mapped through CODEC_ALIAS, with every PCM variant
# ('pcm_s16le', 'PCM') becoming 'pcm'. FFprobe's 'h264' and MediaInfo's 'AVC' therefore compare as equal.
def codec_key(raw):
    # A tuple or list carries the name first; take that.
    name = raw[0] if isinstance(raw, (tuple, list)) else raw
    # Lowercase and keep only a-z and 0-9, so punctuation and spacing differences vanish.
    key = re.sub(r'[^a-z0-9]', '', str(name).lower())
    # All PCM flavours are one family; otherwise look up an alias, falling back to the key itself.
    return 'pcm' if key.startswith('pcm') else CODEC_ALIAS.get(key, key)


# The codec name as shown. Input: a name, or a tuple (name, extra) where extra is MediaInfo's commercial name. Output:
# text such as 'HEVC' or 'Dolby TrueHD (Dolby TrueHD + Dolby Atmos)'; the extra text is appended only when it differs
# from the main text. A list of the same shape is read like a tuple.
def codec_text(raw):
    # Pad the tuple with None and keep two items, so a one-item tuple has extra=None; other input is the name alone.
    name, extra = (tuple(raw) + (None,))[:2] if isinstance(raw, (tuple, list)) else (raw, None)
    # Friendly name by exact FFprobe name, then by normalised key, then the raw name.
    text = PRETTY_CODEC.get(str(name)) or PRETTY_KEY.get(codec_key(name)) or str(name)
    # Add the extra text in brackets unless it only repeats the name (compared without case).
    return f'{text} ({extra})' if extra and str(extra).lower() != text.lower() else text


# Container names (after container_key() strips punctuation) -> one family key, so 'QuickTime / MOV' and 'MPEG-4' agree as 'mp4', and Matroska and WebM agree as 'mkv'.
CONTAINER_FAMILY = {'mpeg4': 'mp4', 'quicktime': 'mp4', 'mov': 'mp4', 'mp4': 'mp4', 'm4a': 'mp4', 'matroska': 'mkv',
                    'webm': 'mkv', 'mkv': 'mkv'}


# A container comparison key. Input: a format name; FFprobe gives lists such as 'mov,mp4,m4a' or 'QuickTime / MOV'.
# Output: the family key from CONTAINER_FAMILY, or the stripped lowercase first name when it is not listed.
def container_key(raw):
    # Take the first name before a comma or slash, then trim and lowercase it.
    first = re.split(r'[,/]', str(raw))[0].strip().lower()
    # Keep only letters and digits.
    simple = re.sub(r'[^a-z0-9]', '', first)
    # Group the many MP4-like and Matroska-like names into one family; otherwise use the plain name.
    return CONTAINER_FAMILY.get(simple, simple)


# One vocabulary for colour names, so 'BT.2020 non-constant' and 'bt2020nc' are the same thing. Input: a raw colour
# word. Output: a short key (limited, full, pq, hlg, bt709, bt2020nc ...). Names not known pass through stripped.
# Standards: BT.709 and BT.2020 colour primaries, SMPTE ST 2084 (PQ) and ARIB STD-B67 (HLG) transfer curves. Note that
# bt470bg and smpte170m (the PAL and NTSC SD matrices) are both folded into bt601 on purpose.
def colour_key(raw):
    """One vocabulary for colour names: 'BT.2020 non-constant' and 'bt2020nc' are the same thing."""
    # Lowercase and drop everything except letters and digits.
    text = re.sub(r'[^a-z0-9]', '', str(raw).lower())
    # Spelling table: video-range words (tv/mpeg = limited, pc/jpeg = full), PQ names, HLG name, BT.2020 constant and
    # non-constant spellings, SD matrices and chroma-sample positions.
    aliases = {'tv': 'limited', 'mpeg': 'limited', 'pc': 'full', 'jpeg': 'full', 'smpte2084': 'pq', 'smptest2084': 'pq',
               'aribstdb67': 'hlg', 'bt2020nonconstant': 'bt2020nc', 'bt2020constant': 'bt2020c', 'bt709': 'bt709',
               'bt2020': 'bt2020', 'bt2020ncl': 'bt2020nc', 'bt601': 'bt601', 'bt470bg': 'bt601', 'smpte170m': 'bt601',
               'smpte2085': 'smpte2085', 'left': 'left', 'topleft': 'topleft', 'center': 'center', 'top': 'top'}
    # Known spelling -> short key; unknown text is returned unchanged.
    return aliases.get(text, text)


# Short colour key -> the words shown in the window.
PRETTY_COLOUR = {'limited': 'Limited (TV) range', 'full': 'Full (PC) range', 'pq': 'PQ (SMPTE ST 2084)', 'hlg': 'HLG (ARIB STD-B67)',
                 'bt2020nc': 'BT.2020 non-constant', 'bt2020c': 'BT.2020 constant', 'bt2020': 'BT.2020', 'bt709': 'BT.709',
                 'bt601': 'BT.601', 'left': 'Left', 'topleft': 'Top left', 'center': 'Centre', 'top': 'Top'}


# An HDR comparison key. Input: HDR text from either tool. Output: a short key ('dolby vision', 'hdr10+', 'hdr10', 'hlg',
# 'pq') when a known word is present, else the text with spaces collapsed. The tokens are tried in this order so that
# 'HDR10+' is not taken as 'HDR10'. '2086' is SMPTE ST 2086, the mastering-display metadata that defines HDR10.
def hdr_key(raw):
    # Lowercase so 'HDR10' and 'hdr10' match the same token.
    text = str(raw).lower()
    # (word to look for, key to return) pairs, tried in order; the order is the priority.
    for token, key in (('dolby vision', 'dolby vision'), ('hdr10+', 'hdr10+'), ('hdr10 plus', 'hdr10+'),
                       ('hdr10', 'hdr10'), ('hlg', 'hlg'), ('pq', 'pq'), ('2086', 'hdr10')):
        # First known word found in the text decides.
        if token in text:
            # The first token found decides the key; the tuple above is ordered so the more specific words win.
            return key
    # Unknown wording: normalise runs of spaces so equal texts compare equal.
    return re.sub(r'\s+', ' ', text).strip()


# Do two HDR keys describe compatible things? True when equal, or when both belong to the PQ family (pq, hdr10,
# hdr10+, dolby vision) and at least one is plain 'pq'. Reason: FFprobe sees only the PQ transfer curve, and that
# agrees with, rather than contradicts, MediaInfo's more specific HDR10 or Dolby Vision. Two specific kinds differ.
def hdr_close(a, b):
    # True when the two names are equal, or both are in the PQ family (PQ, HDR10, HDR10+, Dolby Vision) so a general name does not contradict a specific one.
    return a == b or (a in ('pq', 'hdr10', 'hdr10+', 'dolby vision') and b in ('pq', 'hdr10', 'hdr10+', 'dolby vision')
                      and 'pq' in (a, b))


# Normalise a set of flag names to a frozenset (an immutable, comparable set); anything else is the empty set.
def flags_set(raw):
    # isinstance with a tuple of types tests several types at once.
    return frozenset(raw) if isinstance(raw, (set, frozenset, list, tuple)) else frozenset()


# A text comparison key: collapse any run of whitespace to one space and casefold (a stronger lower-casing that also handles letters such as German sharp s).
def text_key(raw):
    # split() with no argument splits on any whitespace and drops empties.
    return ' '.join(str(raw).split()).casefold()


# The yes/no a Web-optimised answer starts with, or None for any other answer (so it is never compared).
def streamable_key(raw):
    """'yes' or 'no' from the first word of a Web-optimised value; None for "Not applicable ...", "Could not ..." or empty."""
    # First word, lower case, without punctuation.
    words = re.findall(r'[a-z]+', str(raw).lower())
    # Only the two clear answers count.
    return words[0] if words and words[0] in ('yes', 'no') else None


# One 'kind of value' (a size, a language, a codec ...). It bundles the three things the merge needs. norm(raw) makes a
# value comparable and returns None when it is unusable; fmt(raw) returns (friendly text, exact text or None); close(a,
# b) says whether two normalised values count as the same (default: equal). No side effects.
class Kind:
    # Constructor: norm and fmt are required; close is optional.
    def __init__(self, norm, fmt, close=None):
        # Tuple assignment stores the two functions on the object.
        self.norm, self.fmt = norm, fmt
        # With no custom test, two values agree only if they are exactly equal. A lambda is a small unnamed function.
        self.close = close or (lambda a, b: a == b)


# Build a closeness test. `limit` is the allowed difference; with relative=True it is a fraction of the larger value (0.01 = 1%), otherwise an absolute amount. Used to ignore rounding differences between tools.
def _tol(limit, relative=False):
    # Returns a function of two values; abs() is the distance between them.
    return lambda a, b: abs(a - b) <= (limit * max(abs(a), abs(b)) if relative else limit)


# Whole number or None. NOTE: not used anywhere in the repository (searched src and tests); kept as it is.
def _int_or_none(raw):
    # Same rules as whole(): a number of at least 0, or None.
    return whole(raw)


# The table of value kinds, keyed by the kind name used in the fifth column of the catalogue tables. Each Kind lists how a
# raw value is normalised for comparison, how it is written for people, and how close two values must be.
KINDS = {
    # Plain text: compare ignoring case and spacing; show cleaned text. An empty text counts as missing (or None).
    'text': Kind(lambda r: text_key(r) or None, lambda r: (clean(r), None)),
    # Web-optimised: only the leading yes or no counts ("Yes (the index is before ...)" and MediaInfo's plain "Yes" agree). Any
    # other answer (not applicable, could not be read) has no key, and a key of None agrees with everything.
    'streamable': Kind(lambda r: streamable_key(r), lambda r: (clean(r), None), lambda a, b: a is None or b is None or a == b),
    # Container name: compare by container family; show cleaned text.
    'container': Kind(lambda r: container_key(r) or None, lambda r: (clean(r), None)),
    # Byte size: show '1.50 GB' with the exact count in bytes as the second text.
    'size': Kind(lambda r: whole(r), lambda r: (size_text(whole(r)), f'{grouped(whole(r))} bytes')),
    # A whole count, shown with thousands separators.
    'count': Kind(lambda r: whole(r), lambda r: (grouped(whole(r)), None)),
    # Seconds: show a clock text plus exact seconds; two durations within 0.05 s count as the same.
    'seconds': Kind(lambda r: number(r, 0), lambda r: (clock(number(r, 0)), f'{number(r, 0):.3f} s'), _tol(0.05)),
    # Bit rate: shown as Mb/s or kb/s with the exact bit/s as the second text; within 1% counts as the same.
    'bitrate': Kind(lambda r: number(r, 0),
                    lambda r: (rate_text(number(r, 0)), f'{grouped(round(number(r, 0)))} bit/s'), _tol(0.01, True)),
    # Frame rate: compared as a float within 0.001; the display function is attached after fps_format() is defined (below).
    'fps': Kind(lambda r: float(ratio(r)) if ratio(r) else None, None, _tol(0.001)),
    # Sample rate in whole hertz, shown in kHz or Hz.
    'hertz': Kind(lambda r: whole(r), lambda r: (hertz_text(whole(r)), f'{grouped(whole(r))} Hz')),
    # Language: compared by language_key(), shown by language_text().
    'language': Kind(language_key, lambda r: (language_text(r), None)),
    # Codec: compared by codec_key(); two keys longer than 2 characters also agree when one starts with the other (for example 'dts' and 'dtshd').
    'codec': Kind(codec_key, lambda r: (clean(codec_text(r)), None),
                  lambda a, b: a == b or (len(a) > 2 and len(b) > 2 and (a.startswith(b) or b.startswith(a))
                                          and 'dtsuhd' not in (a, b))),   # 'dts' and 'dtsuhd' are different families (D-310)
    # Colour word: compared by colour_key(), shown with its friendly name when known.
    'colour': Kind(colour_key, lambda r: (PRETTY_COLOUR.get(colour_key(r), clean(r)), None)),
    # HDR: compared by hdr_key() and hdr_close().
    'hdr': Kind(hdr_key, lambda r: (clean(r), None), hdr_close),
    # Flags: compared as sets; shown joined with commas in the fixed FLAGS order.
    'flags': Kind(flags_set, lambda r: (', '.join(f for f in FLAGS if f in flags_set(r)), None)),
    # Compact text: letters and digits only, so 'isom, iso2' and 'isomiso2' agree (used for brand lists).
    'compact': Kind(lambda r: re.sub(r'[^a-z0-9]', '', str(r).lower()) or None, lambda r: (clean(r), None)),
    # Joined: values from different sources are always listed together and never count as a difference (close always True).
    'joined': Kind(text_key, lambda r: (clean(r), None), lambda a, b: True),
    # Union: like joined, the sources' texts are combined and never flagged as a difference.
    'union': Kind(text_key, lambda r: (clean(r), None), lambda a, b: True),
    # Bit depth: whole number shown as '10-bit'.
    'depth': Kind(lambda r: whole(r), lambda r: (f'{whole(r)}-bit', None)),
    # Pixel size: a pair of two whole numbers (width, height), shown as 'W x H'; anything else is unusable (None).
    'pixels': Kind(lambda r: tuple(r) if isinstance(r, (tuple, list)) and len(r) == 2 and all(
        whole(x) is not None for x in r) else None, lambda r: (f'{whole(r[0])} x {whole(r[1])}', None)),
    # Aspect ratio: '16:9' and '16/9' both parse (':' becomes '/'); compared as floats within 0.01; shown with a colon.
    'aspect': Kind(lambda r: float(ratio(str(r).replace(':', '/'))) if ratio(str(r).replace(':', '/')) else None,
                   lambda r: (clean(str(r).replace('/', ':')), None), _tol(0.01)),
    # Decibels: shown with one decimal; within 0.1 dB counts as the same.
    'decibel': Kind(lambda r: number(r), lambda r: (f'{number(r):.1f} dB', None), _tol(0.1)),
}


# Frame rate for people. Input: a raw rate. Output: (text, None): e.g. '23.976 fps (24000/1001)' for a fraction, or
# '25 fps' for a whole rate; (None, None) when unreadable. Three decimals, trailing zeros trimmed.
def fps_format(raw):
    # Exact ratio, snapped to NTSC when appropriate.
    found = frame_rate_parts(raw)
    # Unreadable: no text and no exact text.
    if found is None:
        # Nothing readable, so the fact is left out of the window.
        return None, None
    # Three decimals, then strip trailing zeros and a dangling dot (25.000 -> 25).
    decimal = f'{float(found):.3f}'.rstrip('0').rstrip('.')
    # Show the exact fraction in brackets only when it is not a whole number.
    return (f'{decimal} fps ({found.numerator}/{found.denominator})' if found.denominator != 1 else f'{decimal} fps'), None


# Attach the display function now that it exists (Kind objects are plain objects, so the attribute can be set later).
KINDS['fps'].fmt = fps_format


# ----------------------------------------------------------------------------------------------------------------
# What each source says, fact by fact (the catalogue)
# ----------------------------------------------------------------------------------------------------------------
# Read a tag from FFprobe's tags object whatever the capitals of its name (MP4 and Matroska write 'TITLE' or 'title').
# Input: the tags dict (or anything) and one or more names to try in order. Output: the first non-empty value, or None.
def tag(tags, *names):
    """A tag value whatever the capitals of its name."""
    # Missing or malformed tags: no value.
    if not isinstance(tags, dict):
        # A tags object that is missing or not a dict cannot supply a value.
        return None
    # A lowercased copy of the keys so the lookup ignores case.
    lowered = {str(key).lower(): value for key, value in tags.items()}
    # Try each wanted name in the order given.
    for name in names:
        # A present, non-empty value wins.
        if name.lower() in lowered and lowered[name.lower()] not in (None, ''):
            # Return it (original case of the value is kept).
            return lowered[name.lower()]
    # No wanted name had a non-empty value.
    return None


# FFprobe 'level' as text. FFprobe gives HEVC level as level_idc (30 per level, so 120 = 4.0, 153 = 5.1), H.264 and
# MPEG-4 as level*10 (41 = 4.1); AV1 levels are not converted (returns None); other codecs show the raw number.
# Input: an FFprobe video stream dict. Output: text or None when the level is missing or below 1.
def ff_level(stream):
    # Level as a positive whole number (whole(...,1) refuses zero and negatives) and the codec name.
    level, codec = whole(stream.get('level'), 1), stream.get('codec_name')
    # FFprobe reports unknown levels as -99 or 0.
    if level is None:
        # Missing, zero or negative level: FFprobe uses -99 or 0 for 'unknown'.
        return None
    # HEVC and AV1 share a branch because AV1 has no usable level number here.
    if codec in ('hevc', 'av1'):
        # HEVC: divide level_idc by 30 and show with 'g' (4.0 shows as '4'); AV1: no figure.
        return f'{level / 30:g}' if codec == 'hevc' else None
    # H.264 and MPEG-4 Visual: divide by 10; any other codec shows the number unchanged.
    return f'{level / 10:g}' if codec in ('h264', 'mpeg4') else str(level)


# Pixel formats that are 8-bit although the name carries no 'p<digits>' (FFmpeg's own names for them).
EIGHT_BIT_FORMATS = frozenset({'nv12', 'nv21', 'rgb24', 'bgr24', 'rgba', 'bgra', 'argb', 'abgr', 'gray', 'pal8', 'yuyv422', 'uyvy422',
                             'bgr0', 'rgb0', '0rgb', '0bgr', 'nv16', 'nv24', 'nv42'})


# Video bit depth from an FFprobe stream. Tries bits_per_raw_sample, then bits_per_sample, then reads the digits of the
# pixel format name ('yuv420p10le' -> 10), then says 8 only for a name known to be 8-bit (a planar name ending in 'p', or one
# listed in EIGHT_BIT_FORMATS). Input: a stream dict. Output: an int or None. A name that cannot be read (for example
# 'gray10le' or 'rgb48le') gives None rather than a wrong 8 (issue #440 A12).
def ff_depth(stream):
    # The two explicit fields FFprobe may provide.
    for key in ('bits_per_raw_sample', 'bits_per_sample'):
        # A positive whole number or None.
        found = whole(stream.get(key), 1)
        # A positive depth was given.
        if found:
            # Prefer the stored value over any guess from the pixel format name.
            return found
    # Only video streams have a pixel format that describes the picture.
    if stream.get('codec_type') != 'video':
        # Anything else has no depth here.
        return None
    # The pixel format name, or empty text.
    pix_fmt = str(stream.get('pix_fmt') or '')
    # Pixel names ending in p<digits> with optional le/be (endianness) carry the depth, e.g. yuv420p10le.
    match = re.search(r'p(\d+)(?:le|be)?$', pix_fmt)
    # The captured digits as an int.
    if match:
        # The depth from the name.
        return int(match.group(1))
    # A planar name ending in 'p' (yuv420p, yuvj422p, yuva444p) or a listed packed name is 8-bit; any other name is not known.
    return 8 if pix_fmt.endswith('p') or pix_fmt in EIGHT_BIT_FORMATS else None


# Chroma subsampling (4:2:0, 4:2:2 ...) from an FFprobe pixel-format name such as 'yuv420p10le'. Input: a stream dict.
# Output: text or None. Names with an alpha plane ('yuva420p') are read too (issue #440 A12).
def ff_chroma(stream):
    # yuv/yuvj (j = full range) or yuva (alpha plane), or y/ya, followed by three digits at the start of the name.
    match = re.match(r'(?:yuvj?|yuva|ya?)(\d{3})', str(stream.get('pix_fmt', '')))
    # Map the three digits to the usual J:a:b notation; None if there was no match.
    return {'420': '4:2:0', '422': '4:2:2', '444': '4:4:4', '411': '4:1:1', '440': '4:4:0'}.get(match.group(1)) if match else None


# What FFprobe can say about HDR from the transfer characteristic alone: 'arib-std-b67' is HLG, 'smpte2084' is PQ.
# Input: a stream dict. Output: text or None. It cannot tell HDR10 from Dolby Vision, so the text says so.
def ff_hdr(stream):
    # The stream's colour transfer name.
    transfer = stream.get('color_transfer')
    # Conditional expression: HLG, or a PQ note, or nothing.
    return 'HLG' if transfer == 'arib-std-b67' else 'PQ transfer curve (HDR type not stated)' if transfer == 'smpte2084' else None


# Our flag names that FFprobe's disposition marks as 1 for this stream. Input: a stream dict. Output: a frozenset.
def ff_flags(stream):
    # The disposition must be a dict; anything else is treated as empty.
    disposition = stream.get('disposition') if isinstance(stream.get('disposition'), dict) else {}
    # Set comprehension over the FF_FLAGS table, keeping the flags whose value is exactly 1.
    return frozenset(name for key, name in FF_FLAGS.items() if whole(disposition.get(key)) == 1)


# Flags from a MediaInfo track: Default and Forced ('Yes') and the ServiceKind letters. Input: a track dict. Output: a frozenset of flag names.
def mi_flags(track):
    # A mutable set to collect names.
    found = set()
    # MediaInfo writes 'Yes' or 'No'.
    if str(track.get('Default', '')).lower() == 'yes':
        # MediaInfo says the track is flagged as the default one.
        found.add('default')
    # The Forced field uses the same Yes/No text.
    if str(track.get('Forced', '')).lower() == 'yes':
        # The track is flagged as forced (shown even when subtitles are off).
        found.add('forced')
    # ServiceKind may hold several letters separated by '/', so split on slashes with optional spaces.
    for token in re.split(r'\s*/\s*', str(track.get('ServiceKind', ''))):
        # Only known service letters become flags.
        if token in MI_SERVICE:
            # Turn the service letter into our flag name (commentary, original, hearing impaired or audio description).
            found.add(MI_SERVICE[token])
    # Freeze the set so the result can be compared and hashed.
    return frozenset(found)


# MediaInfo's codec as a (name, commercial name) tuple, or None when the track has no Format. The commercial name is e.g. 'Dolby Digital Plus'. Input: a track dict.
def mi_format(track):
    # The Format field is MediaInfo's short codec name (for example 'AVC').
    name = track.get('Format')
    # No format: nothing; otherwise name plus the commercial name (either spelling MediaInfo uses).
    return None if not name else (name, track.get('Format_Commercial_IfAny') or track.get('Format_Commercial'))


# FFprobe's names for the two MPEG video formats, and the words shown for them.
MPEG_NAMES = {'mpeg1video': 'MPEG-1', 'mpeg2video': 'MPEG-2'}


# MediaInfo's version of an 'MPEG Video' track as 'MPEG-1' or 'MPEG-2', or None for other formats or no version.
# Input: a track dict, whose Format_Version reads '1', '2', 'Version 1' or 'Version 2'.
def mi_mpeg_version(track):
    if track.get('Format') != 'MPEG Video':
        return None
    version = str(track.get('Format_Version') or '').replace('Version', '').strip()
    return f'MPEG-{version}' if version in ('1', '2') else None


# MediaInfo's HDR description: the first non-empty of the commercial, string and plain HDR_Format fields. Input: a track dict. Output: text or None.
def mi_hdr(track):
    # 'or' chains pick the first truthy value.
    return track.get('HDR_Format_Commercial') or track.get('HDR_Format_String') or track.get('HDR_Format')


# Build an accessor for a (width, height)-style pair of MediaInfo fields. Input: the two field names. Output: a function of a track returning (int, int) when both fields exist, else None.
def mi_pair(first, second):
    # Both values go through whole(...,1), so non-positive sizes become None entries; a missing field gives None for the pair.
    return lambda track: (whole(track.get(first), 1), whole(track.get(second), 1)) if track.get(first) and track.get(second) else None


# The same pair accessor for FFprobe streams (for example width and height). Input: two key names. Output: a function of a stream.
def ff_pair(first, second):
    # Both keys must be present and non-empty, else None.
    return lambda s: (whole(s.get(first), 1), whole(s.get(second), 1)) if s.get(first) and s.get(second) else None


# MediaInfo frame rate: the exact 'numerator/denominator' when both are given (more precise than the rounded FrameRate), else the plain FrameRate text. Input: a track dict.
def mi_fps(track):
    # Tuple assignment reads both parts.
    top, bottom = track.get('FrameRate_Num'), track.get('FrameRate_Den')
    # Build the fraction text or fall back.
    return f'{top}/{bottom}' if top and bottom else track.get('FrameRate')


# FFprobe frame rate: avg_frame_rate if it parses to a positive ratio, else r_frame_rate (the lowest rate that fits every timestamp). Input: a stream dict.
def ff_fps(stream):
    # The average rate over the stream.
    value = stream.get('avg_frame_rate')
    # ratio() is None for '0/0', which FFprobe prints when it cannot measure it.
    return value if ratio(value) else stream.get('r_frame_rate')


# Whether the frame rate is constant or variable, judged by FFprobe's average and 'real base' rates agreeing within 0.01. Input: a stream dict. Output: 'Constant', 'Variable' or None when either is missing. This is a heuristic.
def ff_frame_mode(stream):
    # Both rates as exact ratios.
    average, real = ratio(stream.get('avg_frame_rate')), ratio(stream.get('r_frame_rate'))
    # Cannot judge without both.
    if average is None or real is None:
        # Without both rates the mode cannot be judged.
        return None
    # Close enough means constant.
    return 'Constant' if abs(float(average) - float(real)) < 0.01 else 'Variable'


# A MediaInfo field or None for an empty value. NOTE: not used anywhere in the repository (searched src and tests).
def mi_dimensions(track, key):
    # 'or None' turns empty text into None.
    return track.get(key) or None


# Duration of one stream in seconds. FFprobe has no duration for Matroska streams, only a tag DURATION like '00:01:30.000000000', so read the tag first and fall back to the duration field. Input: a stream dict.
def ff_stream_duration(stream):
    # The tag text, found without regard to case.
    stated = tag(stream.get('tags'), 'DURATION')
    # Parse the tag if present, otherwise use FFprobe's own duration (still possibly None).
    return (_duration_tag(stated) if stated else None) or stream.get('duration')


# Seconds from a 'H:MM:SS' or 'H:MM:SS.fraction' text, or None when the text does not match. Used for the DURATION tag, for chapter times and to read back clock() output.
def _duration_tag(text):
    # Anchored regex with three capture groups; the seconds group takes an optional decimal part.
    match = re.match(r'^(\d+):(\d{2}):(\d{2}(?:\.\d+)?)$', str(text))
    # Hours and minutes become seconds; seconds keep their decimals. No match gives None.
    return int(match.group(1)) * 3600 + int(match.group(2)) * 60 + float(match.group(3)) if match else None


# Whether FFprobe says a subtitle is made of pictures (PGS from Blu-ray, VobSub from DVD, DVB) or text. Input: a stream dict. Output: 'Pictures' or 'Text'.
def ff_text_or_pictures(stream):
    # Known bitmap subtitle codecs are pictures; everything else is text.
    return 'Pictures' if stream.get('codec_name') in ('hdmv_pgs_subtitle', 'dvd_subtitle', 'dvb_subtitle') else 'Text'


# The same judgement from MediaInfo's Format name. Output: 'Pictures', 'Text', or None when there is no Format.
def mi_text_or_pictures(track):
    # Normalised key tested against the bitmap family; a following 'Text' only if a Format exists (a chained conditional expression).
    return 'Pictures' if codec_key(track.get('Format', '')) in ('pgs', 'vobsub', 'dvbsubtitle', 'dvb') else 'Text' \
        if track.get('Format') else None


# Spatial or immersive audio named by MediaInfo. Input: a track dict. Output: a comma list ('Dolby Atmos, ...') or None. Looks at the additional-features and commercial-name fields, the format name and the channel layout fields.
def mi_spatial(track):
    # One searchable text of the two fields.
    features = str(track.get('Format_AdditionalFeatures', '')) + ' ' + str(track.get('Format_Commercial_IfAny', ''))
    # The names of every immersive format found, in a fixed order.
    found = []
    # JOC (Joint Object Coding) is how Dolby Atmos rides in E-AC-3; 'Atmos' is the commercial name. https://www.dolby.com/technologies/dolby-atmos/
    if 'JOC' in features or 'Atmos' in features:
        # Dolby Atmos is present.
        found.append('Dolby Atmos')
    # DTS-UHD (DTS:X Profile 2 or 3) is a different family from DTS:X inside DTS-HD, and Profile 2 is channel based, never called object audio (D-310).
    if str(track.get('Format', '')).upper() == 'DTS-UHD':
        # The profile number from MediaInfo, when it gives one.
        number = str(track.get('Format_Profile') or '').strip()
        # Profile 2 is DTS:X Profile 2; Profile 3 and higher are named DTS-UHD.
        found.append('DTS:X Profile 2' if number == '2' else f'DTS-UHD Profile {number}' if number.isdigit() else 'DTS-UHD')
    # DTS:X is carried in the DTS-HD extension MediaInfo labels 'XLL X'; MediaInfo's profile tokens (X, IMAX) say it too.
    elif 'XLL X' in features or 'DTS:X' in features or any(
            t.strip() in ('X', 'IMAX') for t in str(track.get('Format_Profile', '')).split('/')):
        # DTS:X is present.
        found.append('DTS:X')
    # Format names starting 'MPEG-H' are MPEG-H 3D Audio.
    if str(track.get('Format', '')).startswith('MPEG-H'):
        # MPEG-H 3D Audio is present.
        found.append('MPEG-H 3D Audio')
    # Ambisonic sound-field layouts name themselves in the channel fields.
    if 'Ambisonic' in str(track.get('ChannelLayout', '')) + str(track.get('ChannelPositions', '')):
        # An Ambisonics sound field is present.
        found.append('Ambisonics')
    # Join the names, or None when nothing was found (empty text is falsy).
    return ', '.join(found) or None


# Is this audio lossless? Input: a codec name and an optional profile text. Output: True or False. DTS is lossless only in its Master Audio profile ('MA'); PCM of any kind is lossless.
def is_lossless(codec, profile=''):
    # codec_key() lowercases and strips punctuation, so 'DTS-HD MA' style names compare reliably.
    key = codec_key(codec)
    # DTS-HD Master Audio is lossless while a plain DTS core is not.
    if 'MA' in str(profile) and key == 'dts':
        # A DTS stream with a Master Audio profile is lossless.
        return True
    # Lossless list or any PCM variant.
    return key in LOSSLESS_CODECS or key == 'pcm'


# Compression label for an audio stream: 'Lossless', 'Lossy', 'Not known' (DTS with no profile) or None when the codec is in neither list. Input: an FFprobe stream dict (codec_name and profile are read). Output: text or None.
def ff_compression(stream):
    # FFprobe's short codec name.
    codec = stream.get('codec_name')
    # FFprobe gave no codec name.
    if not codec:
        # Without a codec there is no compression label.
        return None
    # A DTS stream with no profile could be core (lossy) or Master Audio (lossless): say so (#499).
    if codec_key(codec) == 'dts' and not str(stream.get('profile') or '').strip():
        # Not known.
        return 'Not known'
    # is_lossless() knows the DTS MA exception; otherwise the lossy list decides.
    return 'Lossless' if is_lossless(codec, stream.get('profile')) else 'Lossy' if codec_key(codec) in LOSSY_CODECS else None


# Audio bit depth from FFprobe: bits_per_raw_sample (the original sample size) first, then bits_per_sample; None if neither is positive.
def ff_audio_depth(stream):
    # 'or' falls through when the first result is None or 0.
    return whole(stream.get('bits_per_raw_sample'), 1) or whole(stream.get('bits_per_sample'), 1)


# The container's track id from an FFprobe stream. FFprobe prints ids as text, often hex like '0x1'. Input: a stream dict. Output: an int or None (an unparsable id raises ValueError, which collect() counts as a problem).
def ff_track_id(stream):
    # int(text, 0) accepts '0x..' hex, '0o..' octal and plain decimal because base 0 reads the prefix.
    return int(str(stream['id']), 0) if stream.get('id') not in (None, '') else None


# Build an accessor returning the stream's own field of that name. NOTE: not used anywhere in the repository (searched src and tests).
def ff_extra(name):
    # The returned lambda remembers `name` from this call (a closure).
    return lambda stream: stream.get(name)


# Build an accessor for a stream tag, trying several tag names. Input: names. Output: a function of a stream returning a tag value or None.
def ff_tag(*names):
    # *names passes the names on as separate arguments to tag().
    return lambda stream: tag(stream.get('tags'), *names)


# Stream title (the user-visible track name), from the 'title' tag.
def ff_title(stream):
    # Case-insensitive tag lookup.
    return tag(stream.get('tags'), 'title')


# Attached picture (cover art) file name, from the 'filename' tag Matroska stores for attachments.
def ff_picture_name(stream):
    # Case-insensitive tag lookup.
    return tag(stream.get('tags'), 'filename')


# THE CATALOGUE. One tuple per fact the window can show:
#   (fact id, label, group, level, kind, family, FFprobe accessor, MediaInfo accessor)
# - id: stable name, also the key 'ours' (our own checks) uses to supply the fact.
# - label and group: the words and heading shown to the user.
# - level: key, standard or everything (K, S, E) - how much detail the user has to ask for to see it.
# - kind: a name in KINDS (how the value is compared and shown). family: a name in PREFERENCE (which source wins).
# An accessor is a key name, or a function of the stream (FFprobe) or track (MediaInfo), or None. A function is paired
# with the key names it reads, so that those names are not listed again as "other details" (tuple: function, names).
# 'ours' facts are looked up by the same id in what our own checks reported.
# Short names for the three detail levels, to keep the long tables below readable.
K, S, E = 'key', 'standard', 'everything'
# Facts about the whole file (the container).
FILE_FACTS = [
    # Container name: FFprobe's long format name versus MediaInfo's Format or commercial name.
    ('file.container', 'Container', 'Overview', K, 'container', 'container', 'format_long_name', ('Format', 'Format_Commercial')),
    # File size in bytes; FFprobe's format size versus MediaInfo's FileSize.
    ('file.size', 'Size', 'Overview', K, 'size', 'finer', 'size', 'FileSize'),
    # Overall duration in seconds.
    ('file.duration', 'Duration', 'Overview', K, 'seconds', 'finer', 'duration', 'Duration'),
    # Overall bit rate, FFprobe 'bit_rate' versus MediaInfo 'OverallBitRate'.
    ('file.bitrate', 'Overall bit rate', 'Overview', K, 'bitrate', 'finer', 'bit_rate', 'OverallBitRate'),
    # Title tag; FFprobe's is a lambda reading the file tags, paired with the 'tags' key it uses.
    ('file.title', 'Title', 'Overview', K, 'text', 'tool', (lambda f: tag(f.get('tags'), 'title'), 'tags'), 'Title'),
    # Brand (MP4 'ftyp' major brand such as 'isom' or 'qt  '); MediaInfo reports it as CodecID.
    ('file.brand', 'Brand', 'Container details', S, 'text', 'tool', (lambda f: tag(f.get('tags'), 'major_brand'), 'tags'),
     'CodecID'),
    # Compatible brands list (MP4 'ftyp' box); compared as letters and digits only.
    ('file.compatible_brands', 'Compatible brands', 'Container details', S, 'compact', 'tool',
     (lambda f: tag(f.get('tags'), 'compatible_brands'), 'tags'), 'CodecID_Compatible'),
    # Container version (MP4 minor version).
    ('file.version', 'Container version', 'Container details', S, 'text', 'tool',
     (lambda f: tag(f.get('tags'), 'minor_version'), 'tags'), 'Format_Version'),
    # Application that wrote the file; only MediaInfo reports it.
    ('file.writing_app', 'Written by', 'Container details', S, 'text', 'tool', None, 'Encoded_Application'),
    # Writing library or encoder tag.
    ('file.writing_library', 'Writing library', 'Container details', S, 'text', 'tool',
     (lambda f: tag(f.get('tags'), 'encoder'), 'tags'), 'Encoded_Library'),
    # Creation time tag (text, not parsed).
    ('file.created', 'Created', 'Container details', S, 'text', 'tool',
     (lambda f: tag(f.get('tags'), 'creation_time'), 'tags'), 'Encoded_Date'),
    # Container unique ID; MediaInfo only, shown at the 'everything' level.
    ('file.unique_id', 'Unique ID', 'Container details', E, 'text', 'tool', None, 'UniqueID'),
    # Whether the file is laid out for streaming ('fast start'); MediaInfo only.
    ('file.streamable', 'Web-optimised', 'Container details', S, 'streamable', 'streamable', None, 'IsStreamable'),
    # Camera, lens, place, recorded: facts only our own reader supplies (family 'only'), so neither tool has an accessor.
    ('file.camera', 'Camera', 'Recording details', S, 'text', 'only', None, None),
    ('file.lens', 'Lens', 'Recording details', S, 'text', 'only', None, None),
    ('file.place', 'Place', 'Recording details', S, 'text', 'only', None, None),
    ('file.recorded', 'Recorded', 'Recording details', S, 'text', 'only', None, None),
    # Start time of the first packet, in seconds (FFprobe only).
    ('file.start_time', 'Start time', 'Structure', S, 'seconds', 'finer', 'start_time', None),
    # Number of programmes (MPEG-TS can hold several); shown only when 2 or more.
    ('file.programs', 'Programmes', 'Structure', S, 'count', 'tool', (lambda f: whole(f.get('nb_programs'), 2), 'nb_programs'), None),
    # Apple spatial or immersive video copy: only our own check can tell.
    ('file.spatial_copy', 'Apple spatial or immersive video', 'Structure', S, 'text', 'only', None, None),
]
# Video stream facts, grouped for the window: Overview, Picture shape, Colour and HDR, Coding, Identity.
VIDEO_FACTS = [
    # Format: FFprobe codec name as a one-item tuple (so codec_text() can add an extra), versus MediaInfo's (Format, commercial name) pair from mi_format().
    ('video.format', 'Format', 'Overview', K, 'codec', 'codec', (lambda s: s.get('codec_name') and (s['codec_name'],),
                                                                'codec_name'), (mi_format, 'Format', 'Format_Commercial')),
    # Which MPEG video it is (MPEG-1 or MPEG-2): FFprobe's codec name, or MediaInfo's version of 'MPEG Video'.
    ('video.mpeg_version', 'MPEG version', 'Overview', S, 'text', 'codec',
     (lambda s: MPEG_NAMES.get(s.get('codec_name')), 'codec_name'), (mi_mpeg_version, 'Format_Version', 'Format')),
    # Profile (for example Main 10) from either tool.
    ('video.profile', 'Profile', 'Overview', K, 'text', 'codec', 'profile', 'Format_Profile'),
    # Level: FFprobe's number converted by ff_level(); MediaInfo's Format_Level text.
    ('video.level', 'Level', 'Overview', K, 'text', 'codec', (ff_level, 'level'), 'Format_Level'),
    # Tier (Main or High, for HEVC); MediaInfo only.
    ('video.tier', 'Tier', 'Overview', S, 'text', 'codec', None, 'Format_Tier'),
    # Resolution as a (width, height) pair from each tool.
    ('video.resolution', 'Resolution', 'Overview', K, 'pixels', 'shape', (ff_pair('width', 'height'), 'width', 'height'),
     (mi_pair('Width', 'Height'), 'Width', 'Height')),
    # Frame rate from each tool's best field (see ff_fps and mi_fps).
    ('video.frame_rate', 'Frame rate', 'Overview', K, 'fps', 'shape', (ff_fps, 'avg_frame_rate', 'r_frame_rate'),
     (mi_fps, 'FrameRate', 'FrameRate_Num', 'FrameRate_Den')),
    # Scan type: FFprobe's field_order (progressive, tt, bb ...) versus MediaInfo's ScanType.
    ('video.scan_type', 'Scan type', 'Overview', K, 'text', 'shape', 'field_order', 'ScanType'),
    # HDR name: FFprobe only knows the transfer curve; MediaInfo names HDR10, HDR10+ or Dolby Vision.
    ('video.hdr', 'HDR', 'Overview', K, 'hdr', 'hdr', (ff_hdr, 'color_transfer'), (mi_hdr, 'HDR_Format', 'HDR_Format_String',
                                                                                    'HDR_Format_Commercial')),
    # Bit rate as stated in the stream headers.
    ('video.bit_rate', 'Bit rate (stated)', 'Overview', S, 'bitrate', 'finer', 'bit_rate', 'BitRate'),
    # Stream duration; see ff_stream_duration() for why FFprobe needs the tag.
    ('video.duration', 'Duration', 'Overview', S, 'seconds', 'stream_duration', (ff_stream_duration, 'duration', 'tags'),
     'Duration'),
    # Language of the video stream (rarely set); preference follows the 'language' family.
    ('video.language', 'Language', 'Overview', K, 'language', 'language', (ff_tag('language'), 'tags'), 'Language'),
    # Track name from the stream title tag or MediaInfo's Title.
    ('video.name', 'Name', 'Overview', K, 'text', 'tool', (ff_title, 'tags'), 'Title'),
    # Flags: default, forced, commentary and so on, combined from both tools.
    ('video.flags', 'Flags', 'Overview', K, 'flags', 'flags', (ff_flags, 'disposition'), (mi_flags, 'Default', 'Forced', 'ServiceKind')),
    # Stored (coded) size, which can differ from the shown size (cropping, padding).
    ('video.stored_size', 'Stored size', 'Picture shape', S, 'pixels', 'shape', (ff_pair('coded_width', 'coded_height'),
                                                                                  'coded_width', 'coded_height'),
     (mi_pair('Stored_Width', 'Stored_Height'), 'Stored_Width', 'Stored_Height')),
    # Display aspect ratio, for example 16:9.
    ('video.display_aspect', 'Display aspect ratio', 'Picture shape', S, 'aspect', 'shape', 'display_aspect_ratio',
     'DisplayAspectRatio'),
    # Pixel aspect ratio (1:1 for square pixels).
    ('video.pixel_aspect', 'Pixel aspect ratio', 'Picture shape', S, 'aspect', 'shape', 'sample_aspect_ratio', 'PixelAspectRatio'),
    # Rotation metadata; MediaInfo only.
    ('video.rotation', 'Rotation', 'Picture shape', S, 'text', 'tool', None, 'Rotation'),
    # Bit depth per colour sample; see ff_depth() for the guessing rules.
    ('video.bit_depth', 'Bit depth', 'Colour and HDR', S, 'depth', 'shape', (ff_depth, 'bits_per_raw_sample', 'bits_per_sample'),
     'BitDepth'),
    # Chroma subsampling: 4:2:0 and so on.
    ('video.chroma', 'Chroma subsampling', 'Colour and HDR', S, 'text', 'colour', (ff_chroma, 'pix_fmt'), 'ChromaSubsampling'),
    # Where the chroma samples sit relative to luma; both tools name this, compared as colour words.
    ('video.chroma_location', 'Chroma location', 'Colour and HDR', S, 'colour', 'colour', 'chroma_location',
     'ChromaSubsampling_Position'),
    # Colour range: limited (TV) or full (PC).
    ('video.color_range', 'Colour range', 'Colour and HDR', S, 'colour', 'colour', 'color_range', 'colour_range'),
    # Colour primaries (BT.709, BT.2020 ...).
    ('video.primaries', 'Colour primaries', 'Colour and HDR', S, 'colour', 'colour', 'color_primaries', 'colour_primaries'),
    # Transfer characteristics (PQ, HLG ...).
    ('video.transfer', 'Transfer characteristics', 'Colour and HDR', S, 'colour', 'colour', 'color_transfer',
     'transfer_characteristics'),
    # Matrix coefficients (the colour-space conversion matrix).
    ('video.matrix', 'Matrix coefficients', 'Colour and HDR', S, 'colour', 'colour', 'color_space', 'matrix_coefficients'),
    # HDR mastering display facts, MediaInfo only: luminance range, then (at the 'everything' level) the colour primaries.
    ('video.mastering', 'Mastering display', 'Colour and HDR', S, 'text', 'hdr', None, 'MasteringDisplay_Luminance'),
    ('video.mastering_primaries', 'Mastering display primaries', 'Colour and HDR', E, 'text', 'hdr', None,
     'MasteringDisplay_ColorPrimaries'),
    # MaxCLL and MaxFALL: the brightest pixel and brightest frame average of the content, from HDR10 metadata.
    ('video.maxcll', 'Maximum content light level', 'Colour and HDR', S, 'text', 'hdr', None, 'MaxCLL'),
    ('video.maxfall', 'Maximum frame-average light level', 'Colour and HDR', S, 'text', 'hdr', None, 'MaxFALL'),
    # Dolby Vision profile string; MediaInfo only.
    ('video.dolby_vision', 'Dolby Vision', 'Colour and HDR', S, 'text', 'hdr', None, 'HDR_Format_Profile'),
    # Closed captions carried inside the picture data (CEA-608/708); only our own check finds them.
    # Stereoscopic (3D) video, from our own check only. 'spatial' is two separate views (MV-HEVC, Apple spatial video); 'stereo'
    # is both eyes packed into one picture (side by side, top and bottom ...).
    ('video.spatial', 'Spatial video (two views)', 'Stereoscopic', K, 'text', 'only', None, None),
    ('video.stereo', 'Stereoscopic layout (both eyes in one picture)', 'Stereoscopic', K, 'text', 'only', None, None),
    ('video.spatial_views', 'Views', 'Stereoscopic', S, 'text', 'only', None, None),
    ('video.parallax', 'Parallax coverage data', 'Stereoscopic', S, 'text', 'only', None, None),
    # What the second-view sampler found, and Apple's details of the two views (#478, #479 e).
    ('video.second_views', 'Second-view check', 'Stereoscopic', S, 'text', 'only', None, None),
    ('video.main_eye', 'Main eye', 'Stereoscopic', S, 'text', 'only', None, None),
    ('video.field_of_view', 'Horizontal field of view', 'Stereoscopic', S, 'text', 'only', None, None),
    ('video.disparity_adjustment', 'Disparity adjustment', 'Stereoscopic', S, 'text', 'only', None, None),
    ('video.projection', 'Projection', 'Stereoscopic', S, 'text', 'only', None, None),
    ('video.picture_crops', 'Picture descriptions', 'Stereoscopic', S, 'text', 'only', None, None),
    ('video.stereo_source', 'Stereoscopic information found in', 'Stereoscopic', E, 'text', 'only', None, None),
    # The Dolby Vision profile as the file's own configuration box states it (profile 20 is the two-view profile).
    ('video.dolby_vision_profile', 'Dolby Vision profile (from the file)', 'Colour and HDR', S, 'text', 'only', None, None),
    ('video.dolby_vision_compat', 'Dolby Vision compatibility ID (from the file)', 'Colour and HDR', S, 'text', 'only', None, None),
    # Crop and picture-area signals the file carries, and the black-bar notes kept beside it (D-462, spec 13.6); our own check only.
    ('video.crop_mkv', 'Picture area (MKV crop)', 'Picture shape', S, 'text', 'only', None, None),
    ('video.crop_mp4', 'Picture area (MP4 clean aperture)', 'Picture shape', S, 'text', 'only', None, None),
    ('video.afd', 'Picture-shape flag (AFD)', 'Picture shape', S, 'text', 'only', None, None),
    ('video.dolby_vision_level5', 'Dolby Vision picture area (Level 5)', 'Picture shape', S, 'text', 'only', None, None),
    ('video.picture_area_notes', 'Picture-area notes', 'Picture shape', E, 'text', 'only', None, None),
    ('video.display_notes', 'Black-bar notes in the .meedyameta file', 'Picture shape', S, 'text', 'only', None, None),
    ('video.captions', 'Captions inside the picture', 'Captions inside the picture', S, 'text', 'only', None, None),
    # Codec ID as the container names it (for example 'hvc1').
    ('video.codec_id', 'Codec ID', 'Coding', S, 'text', 'codec', None, 'CodecID'),
    # Constant or variable frame rate; see ff_frame_mode().
    ('video.frame_rate_mode', 'Frame rate mode', 'Coding', S, 'text', 'shape', (ff_frame_mode, 'avg_frame_rate', 'r_frame_rate'),
     'FrameRate_Mode_String'),
    # Number of frames; FFprobe's nb_frames versus MediaInfo's FrameCount.
    ('video.frames', 'Frames', 'Coding', S, 'count', 'tool', 'nb_frames', 'FrameCount'),
    # Bytes used by this stream; MediaInfo only.
    ('video.stream_size', 'Stream size', 'Coding', S, 'size', 'tool', None, 'StreamSize'),
    # How many frames the decoder must reorder (B-frame delay); FFprobe only.
    ('video.b_frames', 'B-frame delay', 'Coding', E, 'count', 'tool', 'has_b_frames', None),
    # Encoder and its settings text (x264 or x265 write them into the stream); MediaInfo only.
    ('video.encoder', 'Encoder', 'Coding', S, 'text', 'tool', None, 'Encoded_Library'),
    # Encoder tag on the stream (FFprobe's ENCODER tag).
    ('video.encoder_tag', 'Encoder (stream tag)', 'Coding', E, 'text', 'tool', (ff_tag('ENCODER'), 'tags'), None),
    # The encoder's settings string (for example x265 options); MediaInfo only.
    ('video.encoding_settings', 'Encoding settings', 'Coding', E, 'text', 'tool', None, 'Encoded_Library_Settings'),
    # SHA-256 of the setup data (codec extradata), added by our own reader to FFprobe's stream.
    ('video.extradata_hash', 'Setup data hash (SHA-256)', 'Coding', E, 'text', 'tool', 'extradata_hash', None),
    # Identity: stream number, container track ID and unique ID, all at the 'everything' level.
    ('video.index', 'Stream number', 'Identity', E, 'count', 'tool', 'index', 'StreamOrder'),
    ('video.track_id', 'Track ID', 'Identity', E, 'count', 'tool', (ff_track_id, 'id'), 'ID'),
    ('video.uid', 'Unique ID', 'Identity', E, 'text', 'tool', None, 'UniqueID'),
]
# MediaInfo's audio profile, with DTS-UHD's bare "2" or "3" written as "Profile 2" so it is not read as a bare number. Input: a track dict.
def mi_audio_profile(track):
    # The profile text MediaInfo gave.
    text = track.get('Format_Profile')
    # Only a DTS-UHD track with a number alone is reworded.
    if str(track.get('Format', '')).upper() == 'DTS-UHD' and re.fullmatch(r'\d+', str(text or '').strip()):
        return f'Profile {str(text).strip()}'
    # Everything else is as MediaInfo wrote it.
    return text


# Audio stream facts: Overview, Spatial and immersive, Coding, Dolby settings, Identity.
AUDIO_FACTS = [
    # Audio format: same shape as the video format row.
    ('audio.format', 'Format', 'Overview', K, 'codec', 'codec', (lambda s: s.get('codec_name') and (s['codec_name'],), 'codec_name'),
     (mi_format, 'Format', 'Format_Commercial', 'Format_Commercial_IfAny')),
    # Which kind of DTS this is (D-310). Worked out by dts_variant from both tools and our own box reading, so only 'ours' supplies it.
    ('audio.dts_kind', 'DTS kind', 'Overview', K, 'text', 'only', None, None),
    # Channel count; FFprobe's number must be positive.
    ('audio.channels', 'Channels', 'Overview', K, 'count', 'tool', (lambda s: whole(s.get('channels'), 1), 'channels'), 'Channels'),
    # Channel layout words; FFprobe and MediaInfo use different names, so both are shown (kind 'joined').
    ('audio.layout', 'Channel layout', 'Overview', K, 'joined', 'layout', 'channel_layout', 'ChannelLayout'),
    # Sample rate in hertz (44100, 48000 ...).
    ('audio.sample_rate', 'Sample rate', 'Overview', K, 'hertz', 'tool', 'sample_rate', 'SamplingRate'),
    # Language of the audio track, the one users usually want.
    ('audio.language', 'Language', 'Overview', K, 'language', 'language', (ff_tag('language'), 'tags'), 'Language'),
    # Track name such as 'Director's commentary'.
    ('audio.name', 'Name', 'Overview', K, 'text', 'tool', (ff_title, 'tags'), 'Title'),
    # Flags: default, forced, commentary, hearing impaired, audio description.
    ('audio.flags', 'Flags', 'Overview', K, 'flags', 'flags', (ff_flags, 'disposition'), (mi_flags, 'Default', 'Forced', 'ServiceKind')),
    # Bit rate written in the headers, which may differ from the measured one.
    ('audio.bit_rate', 'Bit rate (stated)', 'Overview', S, 'bitrate', 'finer', 'bit_rate', 'BitRate'),
    # Constant or variable bit rate mode; MediaInfo only.
    ('audio.bit_rate_mode', 'Bit rate mode', 'Overview', S, 'text', 'tool', None, 'BitRate_Mode_String'),
    # Duration of the audio stream, with the Matroska tag fallback.
    ('audio.duration', 'Duration', 'Overview', S, 'seconds', 'stream_duration', (ff_stream_duration, 'duration', 'tags'), 'Duration'),
    # Spatial or immersive audio (Atmos, DTS:X, MPEG-H, Ambisonics) from MediaInfo or our own checks.
    ('audio.spatial', 'Spatial or immersive audio', 'Spatial and immersive', K, 'union', 'spatial', None,
     (mi_spatial, 'Format_AdditionalFeatures', 'Format_Commercial_IfAny', 'ChannelPositions')),
    # Auro-3D and a title that merely names spatial audio: only our checks report them (family 'only').
    ('audio.auro', 'Auro-3D', 'Spatial and immersive', S, 'text', 'only', None, None),
    ('audio.title_hint', 'Spatial audio named in the title', 'Spatial and immersive', S, 'text', 'only', None, None),
    # Lossless or lossy, worked out from the codec by ff_compression(); MediaInfo's own text otherwise.
    ('audio.compression', 'Compression', 'Coding', S, 'text', 'tool', (ff_compression, 'codec_name', 'profile'),
     'Compression_Mode_String'),
    # Bit depth; hidden later for lossy audio (see section_from).
    ('audio.bit_depth', 'Bit depth', 'Coding', S, 'depth', 'bit_depth', (ff_audio_depth, 'bits_per_raw_sample',
                                                                         'bits_per_sample'), 'BitDepth'),
    # Audio profile (for example 'LC' for AAC, 'MA' for DTS-HD).
    ('audio.profile', 'Profile', 'Coding', S, 'text', 'codec', 'profile', (mi_audio_profile, 'Format_Profile', 'Format')),
    # DTS-UHD settings read from the udts box (D-310): IMAX Enhanced (only when a tool reports it), decoder profile, what the sound is made of, speaker mask, presentations.
    # Headphone mix (D-311): from the stream flag, the ddts box or the track's own name; Headphone:X 2.0 cannot be read from a file.
    # Two-channel sound by kind, each saying how it is known (D-316); headphone-processed and binaural sit together (D-318).
    ('audio.stereo_kind', 'Stereo kind', 'Coding', S, 'text', 'only', None, None),
    ('audio.headphones', 'Made for headphones', 'Coding', S, 'text', 'only', None, None),
    ('audio.dts_headphone', 'Headphone mix', 'Coding', S, 'text', 'only', None, None),
    ('audio.dts_headphone_x2', 'DTS Headphone:X 2.0', 'Coding', S, 'text', 'only', None, None),
    ('audio.dts_lt_rt', 'DTS matrix encoding', 'Coding', S, 'text', 'only', None, None),
    ('audio.dts_imax', 'IMAX Enhanced', 'Coding', S, 'text', 'only', None, None),
    ('audio.dts_decoder_profile', 'DTS-UHD decoder profile', 'Coding', S, 'text', 'only', None, None),
    ('audio.dts_representation', 'DTS-UHD sound made of', 'Coding', S, 'text', 'only', None, None),
    ('audio.dts_channel_mask', 'DTS-UHD speaker mask', 'Coding', S, 'text', 'only', None, None),
    ('audio.dts_presentations', 'DTS-UHD presentations', 'Coding', S, 'text', 'only', None, None),
    # Samples per frame of the codec; MediaInfo only.
    ('audio.samples_per_frame', 'Samples per frame', 'Coding', S, 'count', 'tool', None, 'SamplesPerFrame'),
    # Codec ID as the container names it.
    ('audio.codec_id', 'Codec ID', 'Coding', S, 'text', 'codec', None, 'CodecID'),
    # Encoder name: FFprobe's ENCODER tag or MediaInfo's library.
    ('audio.encoder', 'Encoder', 'Coding', S, 'text', 'tool', (ff_tag('ENCODER'), 'tags'), 'Encoded_Library'),
    # MD5 of the unencoded audio, stored by FLAC; MediaInfo only.
    ('audio.md5', 'MD5 of the unencoded audio', 'Coding', S, 'text', 'tool', None, 'MD5_Unencoded'),
    # Bytes used by this stream.
    ('audio.stream_size', 'Stream size', 'Coding', S, 'size', 'tool', None, 'StreamSize'),
    # Dolby settings from the AC-3 or E-AC-3 header: dialogue normalisation level, bitstream ID, bitstream mode and channel mode. MediaInfo only.
    ('audio.dialnorm', 'Dialogue level', 'Dolby settings', S, 'decibel', 'tool', None, 'dialnorm'),
    ('audio.bsid', 'Bitstream ID', 'Dolby settings', S, 'text', 'tool', None, 'bsid'),
    ('audio.bsmod', 'Bitstream mode', 'Dolby settings', S, 'text', 'tool', None, 'bsmod'),
    ('audio.acmod', 'Channel mode', 'Dolby settings', S, 'text', 'tool', None, 'acmod'),
    # Identity group for audio: stream number, track ID, unique ID.
    ('audio.index', 'Stream number', 'Identity', E, 'count', 'tool', 'index', 'StreamOrder'),
    ('audio.track_id', 'Track ID', 'Identity', E, 'count', 'tool', (ff_track_id, 'id'), 'ID'),
    ('audio.uid', 'Unique ID', 'Identity', E, 'text', 'tool', None, 'UniqueID'),
]
# Subtitle stream facts: Overview (format, type, language, name, flags), Content and Identity.
SUBTITLE_FACTS = [
    # Subtitle format (SubRip, ASS, PGS ...).
    ('subtitle.format', 'Format', 'Overview', K, 'codec', 'codec', (lambda s: s.get('codec_name') and (s['codec_name'],), 'codec_name'),
     (mi_format, 'Format', 'Format_Commercial')),
    # Whether the subtitle is text or pictures; see ff_text_or_pictures and mi_text_or_pictures.
    ('subtitle.type', 'Made of', 'Overview', K, 'text', 'tool', (ff_text_or_pictures, 'codec_name'), (mi_text_or_pictures, 'Format')),
    # Language, track name and flags (forced is the important one for subtitles).
    ('subtitle.language', 'Language', 'Overview', K, 'language', 'language', (ff_tag('language'), 'tags'), 'Language'),
    ('subtitle.name', 'Name', 'Overview', K, 'text', 'tool', (ff_title, 'tags'), 'Title'),
    ('subtitle.flags', 'Flags', 'Overview', K, 'flags', 'flags', (ff_flags, 'disposition'), (mi_flags, 'Default', 'Forced', 'ServiceKind')),
    # Number of subtitle events (lines or pictures); MediaInfo only.
    ('subtitle.events', 'Events', 'Content', S, 'count', 'tool', None, 'Events_Total'),
    # Duration of the subtitle stream.
    ('subtitle.duration', 'Duration', 'Content', S, 'seconds', 'stream_duration', (ff_stream_duration, 'duration', 'tags'), 'Duration'),
    # Size of the picture canvas for bitmap subtitles.
    ('subtitle.picture_size', 'Picture size', 'Content', S, 'pixels', 'shape', (ff_pair('width', 'height'), 'width', 'height'),
     (mi_pair('Width', 'Height'), 'Width', 'Height')),
    # The container's codec ID and the bytes used by the subtitle stream.
    ('subtitle.codec_id', 'Codec ID', 'Content', S, 'text', 'codec', None, 'CodecID'),
    ('subtitle.stream_size', 'Stream size', 'Content', S, 'size', 'tool', None, 'StreamSize'),
    # Identity group for subtitles.
    ('subtitle.index', 'Stream number', 'Identity', E, 'count', 'tool', 'index', 'StreamOrder'),
    ('subtitle.track_id', 'Track ID', 'Identity', E, 'count', 'tool', (ff_track_id, 'id'), 'ID'),
    ('subtitle.uid', 'Unique ID', 'Identity', E, 'text', 'tool', None, 'UniqueID'),
]
# Attached pictures (cover art stored as an image 'stream').
PICTURE_FACTS = [
    # Picture format (PNG, JPEG ...).
    ('picture.format', 'Format', 'Overview', K, 'codec', 'codec', (lambda s: s.get('codec_name') and (s['codec_name'],), 'codec_name'),
     (mi_format, 'Format', 'Format_Commercial')),
    # Width and height of the picture, compared as a pair of numbers.
    ('picture.size', 'Size in pixels', 'Overview', K, 'pixels', 'shape', (ff_pair('width', 'height'), 'width', 'height'),
     (mi_pair('Width', 'Height'), 'Width', 'Height')),
    # What the picture is, for example Cover; MediaInfo only.
    ('picture.type', 'Kind', 'Overview', K, 'text', 'tool', None, 'Type'),
    # File name of the attachment: FFprobe's 'filename' tag versus MediaInfo's Title.
    ('picture.name', 'File name', 'Overview', K, 'text', 'tool', (ff_picture_name, 'tags'), 'Title'),
    # Media (MIME) type such as image/jpeg.
    ('picture.mime', 'Media type', 'Overview', S, 'text', 'tool', (ff_tag('mimetype'), 'tags'), 'InternetMediaType'),
    # Bytes the picture takes in the file (MediaInfo's StreamSize).
    ('picture.bytes', 'Stored size', 'Overview', S, 'size', 'tool', None, 'StreamSize'),
    # Stream number (FFprobe only).
    ('picture.index', 'Stream number', 'Identity', E, 'count', 'tool', 'index', None),
]
# Other streams: timecode tracks, data, timed metadata.
DATA_FACTS = [
    # Format of the data stream.
    ('data.format', 'Format', 'Overview', K, 'codec', 'codec', (lambda s: s.get('codec_name') and (s['codec_name'],), 'codec_name'),
     (mi_format, 'Format', 'Format_Commercial')),
    # Name: the handler name (MP4) or the title.
    ('data.name', 'Name', 'Overview', K, 'text', 'tool', (ff_tag('handler_name', 'title'), 'tags'), 'Title'),
    # A plain-words description of what the data is; only our own reader supplies it.
    ('data.what', 'What it is', 'Overview', K, 'text', 'only', None, None),
    # Duration of the data stream.
    ('data.duration', 'Duration', 'Overview', S, 'seconds', 'stream_duration', (ff_stream_duration, 'duration', 'tags'), 'Duration'),
    # The stream's own number, which is the join key between the two tools.
    ('data.index', 'Stream number', 'Identity', E, 'count', 'tool', 'index', 'StreamOrder'),
]
# Which table of facts applies to which kind of section.
CATALOGUE = {'file': FILE_FACTS, 'video': VIDEO_FACTS, 'audio': AUDIO_FACTS, 'subtitle': SUBTITLE_FACTS,
             'picture': PICTURE_FACTS, 'data': DATA_FACTS}
# Singular names of the stream kinds, used for section titles ('Video 1').
KIND_NAMES = {'video': 'Video', 'audio': 'Audio', 'subtitle': 'Subtitle', 'picture': 'Picture', 'data': 'Data'}
# The order in which groups are shown; a group not listed sorts by group_facts() rules.
GROUP_ORDER = ['Overview', 'Spatial and immersive', 'Stereoscopic', 'Container details', 'Recording details', 'Structure',
               'Picture shape', 'Colour and HDR', 'Captions inside the picture', 'Content', 'Coding', 'Dolby settings']

# Keys that are bookkeeping, or spellings of another key, and never "other details".
# Regex of MediaInfo field names to hide from 'Other details': _String variants (a text copy of another field), names
# starting '@', counts, StreamKind fields, the 'extra' object, source/URL/info/local helpers, Menu and chapter position
# fields, lists, file name fields and the stream order (already used for matching).
MI_SKIP = re.compile(r'(_String\d*$|^@|^Count$|^StreamCount$|^StreamKind|^extra$|_Source$|^Menu|^Chapters_Pos|'
                     r'_List$|^CompleteName$|^FileName|^FileExtension$|_Url$|_Info$|_Local$|^StreamOrder$)')
# FFprobe stream keys that are already shown some other way, so they are not repeated as 'other details'.
FF_SKIP = {'index', 'codec_name', 'codec_long_name', 'codec_type', 'disposition', 'tags', 'filename'}


# Turn a catalogue accessor into a function plus the names it reads. Input: an accessor spec (None, a key name, a tuple
# (function, names...), a tuple of key names, or a bare function). Output: (reader or None, tuple of key names read).
# Reason: the names read are removed from the "other details" lists so nothing is shown twice.
def accessor(spec):
    """(function reading a mapping, names it reads) for a catalogue accessor."""
    # No accessor: this source has nothing for this fact.
    if spec is None:
        # Callers test for a None reader and skip this tool for the fact.
        return None, ()
    # A single key name: read that key from the mapping.
    if isinstance(spec, str):
        # The lambda closes over spec; the key name is also reported as read.
        return (lambda mapping: mapping.get(spec)), (spec,)
    # A tuple starting with a function: that function is the reader, the rest are the names it reads.
    if isinstance(spec, tuple) and callable(spec[0]):
        # Slicing spec[1:] gives the names.
        return spec[0], tuple(spec[1:])
    # A tuple of plain key names: the first one that has a non-empty value wins.
    if isinstance(spec, tuple):
        # Generator inside next(): the first non-empty value, or None.
        return (lambda mapping: next((mapping.get(k) for k in spec if mapping.get(k) not in (None, '')), None)), spec
    # A bare function: it reads what it reads; no names are recorded.
    return spec, ()


# Gather every source's raw value for each fact of one kind of section. Input: the section kind, the FFprobe mapping, the
# MediaInfo mapping, our own facts (a dict keyed by fact id) and `problems` (a dict that is added to). Output: ({fact id:
# {source: raw value}}, set of FFprobe keys read, set of MediaInfo keys read). Side effect: problems[source] counts values
# that could not be read, so the window can say so. Errors inside a reader are caught and counted, never raised.
def collect(kind, ff, mi, ours, problems):
    """Every source's raw value for each fact of this kind: {fact id: {source: raw}}, plus the keys that were read."""
    # found maps fact id -> {source: raw value}; read_ff and read_mi remember every key name the accessors touched, so other_facts() can list only keys the catalogue did not use.
    found, read_ff, read_mi = {}, set(), set()
    # Visit each catalogue row for this section kind in table order, which is also the order facts are shown in.
    for fact in CATALOGUE[kind]:
        # Unpack the 8-tuple row; underscores mark columns collect() does not need (label, group, level, family).
        fid, _, _, _, value_kind, _, ff_spec, mi_spec = fact
        # The Kind's norm function turns a raw value into a comparable one, or None when the value is unusable.
        norm = KINDS[value_kind].norm
        # Run the same steps for both tools by looping over (name, data, accessor, key-set) tuples.
        for source, mapping, spec, read in (('ffprobe', ff, ff_spec, read_ff), ('mediainfo', mi, mi_spec, read_mi)):
            # accessor() turns the spec into a reader function (or None) and the key names that reader uses.
            reader, names = accessor(spec)
            # Record the key names even when this stream has no value, so they are never listed again as 'other details'.
            read.update(names)
            # No accessor for this tool, or the tool gave no usable data (not a dict): nothing to read for this source.
            if reader is None or not isinstance(mapping, dict):
                # continue jumps to the next source in the inner loop.
                continue
            # try/except: tool JSON is untrusted, so one odd value must not stop the whole model; the failure is counted instead.
            try:
                # Call the reader on this stream or track to get the raw value.
                raw = reader(mapping)
            # These are the error types odd data can cause (wrong type, bad text, missing key, empty list, zero divide, huge number).
            except (TypeError, ValueError, KeyError, AttributeError, IndexError, ZeroDivisionError, OverflowError):
                # A failed read is the same as no value.
                raw = None
                # Count the failure for this source; dict.get(source, 0) + 1 starts the count at zero.
                problems[source] = problems.get(source, 0) + 1
            # An absent value ends here, except for flags: an empty flag set must still pass through the checks below.
            if raw in (None, '', (), frozenset()) and value_kind != 'flags':
                # Nothing for this source: next source.
                continue
            # Second guarded step: make the raw value comparable.
            try:
                # usable is the comparable form, such as a lowercase key or a whole number.
                usable = norm(raw)
            # Same list of error types as above.
            except (TypeError, ValueError, KeyError, AttributeError, IndexError, ZeroDivisionError, OverflowError):
                # A value that cannot be normalised is unusable.
                usable = None
            # The value is unusable or normalised to empty text.
            if usable is None or usable == '':
                # Something was present but unreadable: that is a problem worth counting. A value that was simply empty is not.
                if raw not in (None, ''):
                    # Count one unreadable value against this source.
                    problems[source] = problems.get(source, 0) + 1
                # Leave this fact out for this source.
                continue
            # A flags value that normalised to an empty set means the tool listed no flags.
            if value_kind == 'flags' and not usable:
                # Skip: an empty flag set is not a fact.
                continue
            # Keep the RAW value (not the normalised one), because the display functions need the original; setdefault creates the inner dict on first use.
            found.setdefault(fid, {})[source] = raw
        # Our own checks give facts under the same ids; a missing, empty or None entry means they said nothing.
        if isinstance(ours, dict) and ours.get(fid) not in (None, '', [], ()):
            # The raw value our check gave.
            raw = ours[fid]
            # Flags become a frozenset; a list or tuple for a text-like fact is joined into one text with ', '; anything else is used as given.
            raw = flags_set(raw) if value_kind == 'flags' else (', '.join(map(str, raw)) if isinstance(raw, (list, tuple)) and
                                                                value_kind in ('text', 'union') else raw)
            # Normalising our own value is guarded as well.
            try:
                # Keep the value only if it normalises to something.
                if norm(raw) not in (None, ''):
                    # Store it under the source name 'ours'.
                    found.setdefault(fid, {})['ours'] = raw
                # Normalised to nothing: the value was unusable.
                else:
                    # Count one problem against 'ours'.
                    problems['ours'] = problems.get('ours', 0) + 1
            # A wrongly typed value from our own check.
            except (TypeError, ValueError, KeyError, AttributeError, IndexError, ZeroDivisionError, OverflowError):
                # A raising value from our own check is counted the same way as a bad value.
                problems['ours'] = problems.get('ours', 0) + 1
    # Return the values plus the keys read, which the caller needs for the 'other details' lists.
    return found, read_ff, read_mi


# Friendly text and optional exact text for one value. Input: the value kind and the raw value. Output: (text or None, exact text or None), both cleaned.
def describe(value_kind, raw):
    # The Kind's own display function.
    text, exact = KINDS[value_kind].fmt(raw)
    # clean() makes the text safe; an empty text becomes None.
    return clean(text) if text else None, clean(exact) if exact else None


# The plain sentence shown beside a fact on which the sources differ. Input: fact id, value kind, family, the chosen
# source and the dict of raw values per source. Output: one sentence. Only the value kind and the values are used today;
# the other arguments are kept for the call signature.
def notes_for(fid, value_kind, family, chosen, values):
    """The plain note shown beside a difference."""
    # Languages are the most common difference.
    if value_kind == 'language':
        # Normalised language key for every source that gave a value.
        keys = {s: language_key(v) for s, v in values.items()}
        # Sources whose key has a region or script part (a '-' in it), such as 'en-gb'.
        long = [s for s, k in keys.items() if k and '-' in k]
        # Sources whose key is only a language, such as 'en'.
        short = [s for s, k in keys.items() if k and '-' not in k]
        # Some sources are more specific than others.
        if long and short:
            # FFprobe is the usual short one: it shows the old three-letter ISO 639-2 code and nothing more.
            if 'ffprobe' in short and len(str(values['ffprobe'])) == 3:
                # So say that, as the plain sentence for the user.
                return 'FFprobe shows only the old three-letter code, without the region.'
            # Another source gave less detail than the rest.
            return 'One source shows only the language and not the region or script.'
        # All sources are equally specific yet disagree, so the languages themselves differ.
        return 'The sources name different languages.'
    # Flag sets that are not identical.
    if value_kind == 'flags':
        # The sentence for differing flags.
        return 'The sources name different flags for this track.'
    # Numbers in these three kinds differ only after the allowed tolerance of the kind was applied.
    if value_kind in ('seconds', 'bitrate', 'fps'):
        # The sentence for close but unequal figures.
        return 'The figures are close but differ by more than the allowed rounding.'
    # Codec names that normalise to different keys.
    if value_kind == 'codec':
        # The sentence for differing format names.
        return 'The sources name the format differently.'
    # HDR names differ when FFprobe sees only the transfer curve.
    if value_kind == 'hdr':
        # The sentence explains where the more detailed HDR facts come from.
        return 'FFprobe can see only the transfer curve; HDR10 and Dolby Vision details need our check or MediaInfo.'
    # Default sentence for any other kind of fact.
    return 'The sources report different values.'


# Merge one fact from every source's raw value. Input: a catalogue row and {source: raw value}. Output: a fact dict
# {id, label, value, level, sources (who agree), chosen (who supplied the shown text), exact?, differs?} or None when no
# source gave a usable value. Rule: the PREFERENCE family sets the order; the first source present supplies the text;
# sources whose normalised value is not 'close' are listed under 'differs' with every source's value (D-191).
# NOTE: for flags, `sources` lists every source even when their flag sets differ.
def merge_fact(spec, values):
    """One fact from every source's raw value, or None when no source gave a usable one."""
    # Take the id, label, group, level, kind and family from the row; the two accessors are not needed here.
    fid, label, group, level, value_kind, family, _, _ = spec
    # The family's preferred sources first, then any other source not named there, so no source's value is ignored.
    order = list(PREFERENCE[family][0]) + [s for s in SOURCES if s not in PREFERENCE[family][0]]
    # Keep only the sources that actually gave a value.
    present = [s for s in order if s in values]
    # No source has a value for this fact.
    if not present:
        # None tells the caller to leave the fact out.
        return None
    # The Kind object holds norm, fmt and close for this value kind.
    kind = KINDS[value_kind]
    # The most preferred source with a value is the one whose text is shown.
    chosen = present[0]
    # Flags are different: every source's flags are combined rather than one chosen.
    if value_kind == 'flags':
        # frozenset().union(*...) unions every source's flag set; * unpacks the generator into arguments.
        union = frozenset().union(*(flags_set(values[s]) for s in present))
        # Show the combined flags in the fixed FLAGS order, as comma-separated text; no exact text for flags.
        text, exact = ', '.join(f for f in FLAGS if f in union), None
        # Each source's flag set, leaving out sources whose set is empty.
        sets = {s: flags_set(values[s]) for s in present if flags_set(values[s])}
        # Every source that had a value is listed as agreeing, even if its flag set is different (see the NOTE above).
        agree = present
        # If the non-empty sets are not all identical, those sources are listed as differing.
        differ = [s for s in sets if len({sets[t] for t in sets}) > 1]
    # 'joined' and 'union' kinds show every source's text together instead of picking one.
    elif value_kind in ('joined', 'union'):
        # parts holds (source, text) pairs; seen holds normalised values already listed so equal values are shown once.
        parts, seen = [], set()
        # present is already in preference order, so the preferred source's text comes first in the joined text.
        for source in present:
            # The normalised value of this source's text.
            key = kind.norm(values[source])
            # Only the first source to give a value is listed.
            if key not in seen:
                # Remember that this value has been listed.
                seen.add(key)
                # Keep the source with its friendly text.
                parts.append((source, describe(value_kind, values[source])[0]))
        # One distinct value is shown plainly; several are shown as 'text (Source); text (Source)'.
        text = parts[0][1] if len(parts) == 1 else '; '.join(f'{t} ({SOURCE_NAMES[s]})' for s, t in parts)
        # These kinds never count as a difference, so everyone agrees and nobody differs.
        exact, agree, differ = None, present, []
    # Every other kind: one source's value is chosen and the others are compared with it.
    else:
        # Friendly text and optional exact text come from the chosen source.
        text, exact = describe(value_kind, values[chosen])
        # Normalised value for every present source, so they can be compared.
        keys = {s: kind.norm(values[s]) for s in present}
        # Sources whose value is close to the chosen source's value (by the Kind's close function) agree with it.
        agree = [s for s in present if kind.close(keys[s], keys[chosen])]
        # Anything not close to the chosen value is listed as differing.
        differ = [s for s in present if s not in agree]
    # If the chosen value formats to no text there is no fact to show.
    if not text:
        # None means 'leave this fact out'.
        return None
    # The fact as the window reads it: shown value, level, agreeing sources and the chosen source.
    fact = {'id': fid, 'label': label, 'value': text, 'level': level, 'sources': agree, 'chosen': chosen}
    # Exact text (such as a byte count) is added only when the Kind gave one.
    if exact:
        # The exact text, for example the byte count behind '1.50 GB', shown on request.
        fact['exact'] = exact
    # When any source differs, record all values so nothing a source says is lost (D-191).
    if differ:
        # One entry per present source with its own friendly text (empty text if it formats to nothing).
        listing = [{'source': s, 'value': describe(value_kind, values[s])[0] or ''} for s in present]
        # The family's rule sentence and the plain note from notes_for() explain the difference.
        fact['differs'] = {'values': listing, 'rule': RULE_TEXT[family], 'note': notes_for(fid, value_kind, family, chosen,
                                                                                         {s: values[s] for s in present})}
    # One merged fact for the window.
    return fact


# Put facts into groups in display order. Input: the facts, a map of fact id -> group name, and extra groups
# ({name: facts}). Output: a list of group dicts {id, title, level, facts}, where level is the lowest (most important)
# level among the group's facts. Order: GROUP_ORDER, then 'Measured...' groups, 'Other...' groups, 'Unmatched...'.
def group_facts(facts, group_of, extra_groups=None):
    """Facts into groups in the display order, each with the level of its lowest fact."""
    # by_group maps a group name to its list of facts.
    by_group = {}
    # Place each fact into a group.
    for fact in facts:
        # Catalogue facts go to their catalogue group; facts not in the catalogue use their own 'group' value, else 'Other'. setdefault creates the list when the group is first seen.
        by_group.setdefault(group_of[fact['id']] if fact['id'] in group_of else fact.get('group', 'Other'), []).append(fact)
    # Extra groups (other details, measured values) are merged in after the catalogue groups.
    for name, items in (extra_groups or {}).items():
        # setdefault finds or creates the group of that name; extend adds all its facts.
        by_group.setdefault(name, []).extend(items)
    # Sort the group names: listed groups by their GROUP_ORDER position, then unlisted names (40), 'Measured' (50), 'Other' (60) and 'Unmatched' (70); the name itself breaks ties.
    names = sorted(by_group, key=lambda n: (GROUP_ORDER.index(n) if n in GROUP_ORDER else 50 if n.startswith('Measured')
                                            else 60 if n.startswith('Other') else 70 if n.startswith('Unmatched') else 40, n))
    # The output list of group dicts.
    groups = []
    # Build one group dict per name, in sorted order.
    for name in names:
        # The facts collected for this group name.
        items = by_group[name]
        # The group takes the lowest level of its facts (key before standard before everything), so a group with a key fact is never hidden.
        lowest = min(items, key=lambda f: RANK[f['level']])['level']
        # The id is the title made lowercase with runs of other characters turned into '-'; the dict also holds title, level and facts.
        groups.append({'id': re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-'), 'title': name, 'level': lowest,
                       'facts': items})
    # The list of groups.
    return groups


# The 'other details' of a tool: every simple value in its output that the catalogue did not already use, so nothing a
# source states is dropped. Input: the source name, its mapping, keys already read, an id prefix, a function that says
# which keys to skip and a cap. Output: a list of fact dicts at the 'everything' level.
def other_facts(source, mapping, read, prefix, skip, limit=2000):
    """What a tool said that the catalogue does not name, so that nothing a source states is dropped."""
    # The 'other details' facts, in the tool's own key order.
    found = []
    # The tool was missing or gave something other than an object.
    if not isinstance(mapping, dict):
        # An empty list: nothing from this tool is left over.
        return found
    # Walk every top-level key of the tool's own output.
    for key, value in mapping.items():
        # Skip keys the catalogue already used, keys the caller hides, nested objects and lists (shown elsewhere) and empty values.
        if key in read or skip(key) or isinstance(value, (dict, list)) or value in (None, ''):
            # Skip this key and go on to the next.
            continue
        # Add a fact with a cleaned id, label and value, at the 'everything' level, credited to this tool only.
        found.append({'id': f'{prefix}.{clean(key, 80)}', 'label': clean(key, 80), 'value': clean(value), 'level': E,
                      'sources': [source], 'chosen': source})
        # Stop at the limit so one hostile file cannot create millions of facts.
        if len(found) >= limit:
            # No more facts from this tool.
            break
    # Everything the catalogue did not use, up to the limit.
    return found


# ----------------------------------------------------------------------------------------------------------------
# Joining the sources: which FFprobe stream, which MediaInfo track, which of our own results belong together
# ----------------------------------------------------------------------------------------------------------------
# MediaInfo track '@type' -> our section kind. 'General' and 'Menu' are handled separately.
MI_KIND = {'Video': 'video', 'Audio': 'audio', 'Text': 'subtitle', 'Image': 'picture', 'Other': 'data'}


# The '@type' of a MediaInfo track as text, or None when the track is not a dict or the value is not text. Input: a track.
def mi_type(track):
    # Only a dict track can have '@type'.
    kind = track.get('@type') if isinstance(track, dict) else None
    # Anything other than text counts as no type.
    return kind if isinstance(kind, str) else None


# Our section kind for an FFprobe stream: 'video', 'audio', 'subtitle', 'picture' (a video stream marked as an attached picture, that is cover art) or 'data' for everything else.
def ff_kind(stream):
    # The disposition object (a set of 0/1 flags), or an empty dict if it is not an object.
    disposition = stream.get('disposition') if isinstance(stream.get('disposition'), dict) else {}
    # FFprobe's codec_type for the stream.
    kind = stream.get('codec_type')
    # Cover art is stored as a video stream.
    if kind == 'video':
        # attached_pic = 1 marks an attached picture (cover art); other video is real video.
        return 'picture' if whole(disposition.get('attached_pic')) == 1 else 'video'
    # Audio and subtitle keep their names; everything else (data, attachment, timecode) is 'data'.
    return kind if kind in ('audio', 'subtitle') else 'data'


# Join the two tools' streams. Input: parsed FFprobe JSON, parsed MediaInfo JSON and `problems` (counts, added to).
# Output: (the MediaInfo 'General' track, entries sorted by stream number [{index, ff, mi, kind}], MediaInfo tracks that
# matched nothing, the MediaInfo 'Menu' tracks, {stream number: menu track} for chapter tracks). The join key is the
# stream number: MediaInfo's StreamOrder equals FFprobe's index. Reason for the chapter handling: MP4 chapter tracks
# are listed by FFprobe as streams but by MediaInfo as 'Menu', and they belong in the chapters section, not as streams.
def entries_from(ffprobe, mediainfo, problems):
    """Entries joined on the stream number (MediaInfo's StreamOrder is FFprobe's index), and what is left over."""
    # FFprobe's stream list, keeping only objects; an empty list if FFprobe gave nothing.
    streams = [s for s in (ffprobe or {}).get('streams', []) if isinstance(s, dict)] if isinstance(ffprobe, dict) else []
    # By default MediaInfo has no tracks.
    tracks = []
    # Only look inside an object.
    if isinstance(mediainfo, dict):
        # MediaInfo JSON has {'media': {'track': [...]}}.
        media = mediainfo.get('media')
        # Keep only dict tracks, so a bad entry cannot break later code.
        tracks = [t for t in (media or {}).get('track', []) if isinstance(t, dict)] if isinstance(media, dict) else []
    # The 'General' track describes the whole file (None if there is none).
    general = next((t for t in tracks if mi_type(t) == 'General'), None)
    # 'Menu' tracks hold chapter lists.
    menus = [t for t in tracks if mi_type(t) == 'Menu']
    # Tracks of stream kinds (Video, Audio, Text, Image, Other).
    others = [t for t in tracks if mi_type(t) in MI_KIND]
    # entries is the joined result; by_order maps a stream number to its MediaInfo track.
    entries, by_order = [], {}
    # Index the MediaInfo stream tracks by stream number.
    for track in others:
        # The stream number, after any programme prefix.
        order = stream_order(track.get('StreamOrder'))
        # A track with no usable number cannot be matched by number.
        if order is not None:
            # setdefault keeps the first track for each number and never overwrites.
            by_order.setdefault(order, track)
    # Stream number -> FFprobe codec_type, used to recognise chapter tracks.
    kinds = {whole(s.get('index')): str(s.get('codec_type')) for s in streams}

    # Nested helper: is this MediaInfo Menu really a chapter list belonging to a chapter-track stream?
    def chapter_like(menu):
        # The stream number the menu belongs to.
        order = stream_order(menu.get('StreamOrder'))
        # A menu without a stream number cannot be matched to a stream.
        if order is None:
            # Treated as an ordinary menu, so it is shown as unmatched details.
            return False
        # FFprobe is available, so use its stream types.
        if kinds:
            # A QuickTime chapter track appears in FFprobe as a data or subtitle stream; a video or sound stream is never a chapter track.
            return kinds.get(order) in ('data', 'subtitle')   # a video or sound stream is never the chapter track
        # Without FFprobe, a menu with time-stamp style keys (like '_00_00_01_000') in 'extra' is a chapter list.
        return isinstance(menu.get('extra'), dict) and any(re.match(r'^_\d+_\d{2}_\d{2}_\d{3}$', str(k)) for k in menu['extra'])

    # Stream number -> chapter menu, for menus that are chapter tracks (also used to drop the matching FFprobe stream).
    chapter_tracks = {stream_order(m.get('StreamOrder')): m for m in menus if chapter_like(m)}
    # Stream numbers already matched to a MediaInfo track.
    used = set()
    # Go through FFprobe's streams in file order.
    for stream in streams:
        # FFprobe's index is the join key for MediaInfo's StreamOrder.
        index = whole(stream.get('index'))
        # A stream without a number cannot be joined.
        if index is None:
            # Count the failure against FFprobe so a notice can mention it.
            problems['ffprobe'] = problems.get('ffprobe', 0) + 1
            # No entry is made, because it could not be matched to anything.
            continue
        # This stream is a chapter track, which belongs in the Chapters section.
        if index in chapter_tracks:
            # Mark the number as used so the MediaInfo side is not shown as an unmatched leftover.
            used.add(index)
            # Do not make a stream entry for it.
            continue
        # New entry: the FFprobe stream, its MediaInfo track (or None) and the kind.
        entries.append({'index': index, 'ff': stream, 'mi': by_order.get(index), 'kind': ff_kind(stream)})
        # Remember when MediaInfo also had a track for this number.
        if index in by_order:
            # MediaInfo's track for this number is claimed, so it is not shown as unmatched.
            used.add(index)
    # MediaInfo stream tracks that no FFprobe stream claimed.
    unmatched = [t for t in others if stream_order(t.get('StreamOrder')) not in used]
    # Entries FFprobe did not list (it took out the hidden chapter picture track), or all of them when FFprobe is missing.
    # FFprobe picture entries that have no MediaInfo track yet: cover art that MediaInfo numbers differently.
    pictures = [e for e in entries if e['kind'] == 'picture' and e['mi'] is None]
    # Tracks that remain unmatched after this step.
    rest = []
    # Look at each unclaimed MediaInfo track.
    for track in unmatched:
        # Its stream number, if it has one.
        order = stream_order(track.get('StreamOrder'))
        # An Image track can be matched to a waiting cover-art entry.
        if mi_type(track) == 'Image' and pictures:
            # For attachments MediaInfo's Title is the file name.
            name = track.get('Title')
            # Prefer the picture whose 'filename' tag equals that title; otherwise take the first waiting picture.
            pick = next((e for e in pictures if name and tag(e['ff'].get('tags'), 'filename') == name), pictures[0])
            # That picture entry is now taken.
            pictures.remove(pick)
            # Attach the MediaInfo track to the entry (mutates the entry dict).
            pick['mi'] = track
            # The picture track is now attached, so skip the 'unmatched' handling.
            continue
        # When FFprobe listed no streams at all, MediaInfo alone supplies the entries.
        if order is not None and not streams:
            # An entry with no FFprobe stream.
            entries.append({'index': order, 'ff': None, 'mi': track, 'kind': MI_KIND[mi_type(track)]})
        # Otherwise the track stays unmatched.
        else:
            # Remember it for the 'Unmatched MediaInfo details' section.
            rest.append(track)
    # Order the entries by stream number.
    entries.sort(key=lambda e: e['index'])
    # The results the caller needs: general track, entries, leftover tracks, menus and chapter tracks.
    return general, entries, rest, menus, chapter_tracks


# ----------------------------------------------------------------------------------------------------------------
# Chapters
# ----------------------------------------------------------------------------------------------------------------
# Chapter start text; it is only clock(). NOTE: not used anywhere in the repository (searched src and tests).
def chapter_text(seconds):
    # Same formatting as every other time.
    return clock(seconds)


# Chapter rows from FFprobe. Input: parsed FFprobe JSON. Output: (rows [start, name, length] as text, count of rows over
# the MAX_ROWS limit). A chapter with no readable start time is skipped.
def ffprobe_chapters(ffprobe):
    # Output rows and the number of chapters over MAX_ROWS.
    rows, extra = [], 0
    # Walk FFprobe's chapter list; a missing or invalid list is treated as empty by a conditional expression.
    for chapter in (ffprobe or {}).get('chapters', []) if isinstance(ffprobe, dict) else []:
        # Ignore entries that are not objects.
        if not isinstance(chapter, dict):
            # An entry that is not an object cannot be read.
            continue
        # Start and end times in seconds (FFprobe writes them as text such as '12.500000').
        start, end = number(chapter.get('start_time'), 0), number(chapter.get('end_time'), 0)
        # A chapter without a start time cannot be placed.
        if start is None:
            # This chapter cannot be placed without a start time.
            continue
        # Past the row limit: only count the rest.
        if len(rows) >= MAX_ROWS:
            # One more chapter left out.
            extra += 1
            # Past the cap: the chapter is counted in `extra` but not shown.
            continue
        # The chapter title from its tags, cleaned and cut at 400 characters.
        title = clean(tag(chapter.get('tags'), 'title') or '', 400)
        # Row of [start, title, length]; the length is blank when the end is missing or before the start.
        rows.append([clock(start), title, clock(end - start) if end is not None and end >= start else ''])
    # The rows and the count of rows left out.
    return rows, extra


# Chapter rows from a MediaInfo 'Menu' track. MediaInfo writes each chapter as a key like '_00_01_30_500' (hours,
# minutes, seconds, milliseconds) whose value is the chapter name, sometimes with a language prefix ('en:Intro').
# Input: a menu track. Output: (rows, overflow count). Lengths are worked out from the next chapter's start; the last
# chapter has no length. NOTE: the rows are in the order MediaInfo wrote its keys; they are not sorted by time.
def mediainfo_chapters(menu):
    # Output rows and the count of rows left out.
    rows, extra = [], 0
    # A menu with no 'extra' object holds no chapters.
    if not isinstance(menu, dict) or not isinstance(menu.get('extra'), dict):
        # Empty rows and a zero count.
        return rows, extra
    # Each key is a time stamp and each value the chapter name.
    for key, value in menu['extra'].items():
        # The key must look like '_hh_mm_ss_mmm' (hours may be longer than two digits).
        match = re.match(r'^_(\d+)_(\d{2})_(\d{2})_(\d{3})$', str(key))
        # Other keys are not chapters.
        if not match:
            # Other keys of the extra object are not chapters.
            continue
        # Over the row limit: only count.
        if len(rows) >= MAX_ROWS:
            # One more chapter left out.
            extra += 1
            # Past the cap: the chapter is counted but not kept.
            continue
        # A generator expression turns the four captured digit groups into ints.
        hours, minutes, seconds, millis = (int(g) for g in match.groups())
        # Start in seconds: hours and minutes converted, milliseconds as a fraction.
        start = hours * 3600 + minutes * 60 + seconds + millis / 1000
        # MediaInfo values are text already; str() guards against other types.
        name = str(value)
        # A language prefix like 'en:' or 'zh-Hans:' may come first.
        if re.match(r'^[a-z]{2,3}(-[A-Za-z0-9]+)*:', name):
            # Keep only what follows the first colon.
            name = name.split(':', 1)[1]
        # Add the row; the length column is filled by the second loop.
        rows.append([clock(start), clean(name, 400), ''])
    # Second pass: work out each chapter's length from the next chapter's start.
    for position, row in enumerate(rows):
        # The last chapter has no next one, so its length stays blank.
        if position + 1 < len(rows):
            # The next row's start, read back from its clock text into seconds.
            nxt = _duration_tag(rows[position + 1][0])
            # This row's start, read back the same way.
            now = _duration_tag(row[0])
            # Length is the difference; blank when either time is unreadable or the order is backwards.
            row[2] = clock(nxt - now) if nxt is not None and now is not None and nxt >= now else ''
    # The rows and the count of rows left out.
    return rows, extra


# Build the 'Chapters' section. Input: FFprobe JSON, the MediaInfo menus, the chapter tracks found by entries_from(), and
# our own facts. Output: a section dict, or None when no source has chapters. Our own reader's lists come first (they
# know editions and languages); FFprobe's list is used when ours has none; MediaInfo's lists are added when there is no
# list yet or when there are several menus (a QuickTime chapter track and a Nero 'chpl' list can both be present).
def chapters_section(ffprobe, menus, chapter_tracks, ours):
    """One list per source that has chapters, our reader's lists first (editions and languages)."""
    # groups are the chapter lists found; lists numbers them for their ids.
    groups, lists = [], 0
    # Our own reader supplies lists with editions and languages; a missing list gives an empty loop.
    for item in (ours or {}).get('chapters', []) if isinstance(ours, dict) else []:
        # Skip an item that is not an object or has no list of rows.
        if not isinstance(item, dict) or not isinstance(item.get('rows'), list):
            # An item without a list of rows is ignored.
            continue
        # Keep at most MAX_ROWS rows and at most three cleaned columns (start, name, length) of each.
        rows = [[clean(c, 400) for c in row[:3]] for row in item['rows'][:MAX_ROWS] if isinstance(row, (list, tuple))]
        # Count this list for its id and default title.
        lists += 1
        # One group: id, cleaned title (or 'Chapter list N'), level standard, the three column names, the rows, source 'ours', a note and how many rows were cut.
        groups.append({'id': f'list-ours-{lists}', 'title': clean(item.get('title') or f'Chapter list {lists}', 200),
                       'level': S, 'columns': ['Start', 'Name', 'Length'], 'rows': rows, 'source': 'ours',
                       'note': clean(item.get('note') or '', 400), 'facts': [],
                       'more': max(len(item['rows']) - MAX_ROWS, 0) + (item['more'] if isinstance(item.get('more'), int) and item['more'] > 0 else 0)})
    # If our reader gave no list, fall back to FFprobe's.
    if not groups:
        # FFprobe's rows and overflow count.
        rows, extra = ffprobe_chapters(ffprobe)
        # FFprobe may report an empty chapter list.
        if rows:
            # Keeps the ids unique.
            lists += 1
            # Add it as a group credited to FFprobe.
            groups.append({'id': 'list-ffprobe', 'title': 'Chapters (FFprobe)', 'level': S, 'columns': ['Start', 'Name', 'Length'],
                           'rows': rows, 'source': 'ffprobe', 'note': '', 'facts': [], 'more': extra})
    # MediaInfo menus that really have chapter-style keys.
    mi_menus = [m for m in menus if isinstance(m, dict) and isinstance(m.get('extra'), dict) and m['extra']]
    # Use MediaInfo's lists when there is nothing yet, or when it has several lists (they can differ).
    if not groups or len(mi_menus) > 1:
        # Number the menus from 1 for their ids.
        for number_, menu in enumerate(mi_menus, 1):
            # Chapter rows and the count cut by MAX_ROWS for this menu.
            rows, extra = mediainfo_chapters(menu)
            # A menu without chapter keys.
            if not rows:
                # A menu with no chapter keys makes no list.
                continue
            # True when this menu is one of the QuickTime chapter tracks.
            via_track = any(menu is m for m in chapter_tracks.values())
            # Keeps the ids unique.
            lists += 1
            # Note text: a chapter track is the list most players use; with several menus a list that is not a chapter track is taken to be the Nero list (the 'chpl' box in MP4); otherwise no note. The Nero assumption is not checked against the box itself.
            note = ('This is the QuickTime chapter track, the list most players use.' if via_track else
                    'This is the Nero chapter list (chpl box).' if len(mi_menus) > 1 else '')
            # Group dict: the title says which kind of list it is, then the columns, rows, source 'mediainfo', note and overflow count.
            groups.append({'id': f'list-mediainfo-{number_}', 'title': 'Chapters (MediaInfo)' + (' - chapter track' if via_track
                                                                                                 else ' - Nero list' if note else ''),
                           'level': S, 'columns': ['Start', 'Name', 'Length'], 'rows': rows, 'source': 'mediainfo',
                           'note': note, 'facts': [], 'more': extra})
    # Nothing found: there is no Chapters section.
    if not groups:
        # No Chapters section is made.
        return None
    # The Overview group says how many lists there are and how many chapters the first one has.
    overview = {'id': 'overview', 'title': 'Overview', 'level': K, 'facts': [
        {'id': 'chapters.lists', 'label': 'Chapter lists', 'value': str(len(groups)), 'level': K, 'sources': [groups[0]['source']],
         'chosen': groups[0]['source']},
        {'id': 'chapters.count', 'label': 'Chapters in the first list', 'value': grouped(len(groups[0]['rows']) + groups[0]['more']),
         'level': K, 'sources': [groups[0]['source']], 'chosen': groups[0]['source']}]}
    # The finished Chapters section: the overview group followed by every list.
    return {'id': 'chapters', 'kind': 'chapters', 'title': 'Chapters', 'badges': [], 'groups': [overview] + groups}


# ----------------------------------------------------------------------------------------------------------------
# Whole-file scan facts, badges, notices, summary
# ----------------------------------------------------------------------------------------------------------------
# Facts the whole-file scan measured for one stream or for the file. Input: the scan result (a list of documents, each
# with sections) and the target: an FFprobe stream index or 'file'. Output: {group title: [fact dicts]}. Every value is
# cleaned; a fact without a label or value is skipped.
def scan_groups(scan, target):
    """Groups of facts the whole-file scan measured for one stream (target = its FFprobe index) or for the file."""
    # group title -> list of facts.
    groups = {}
    # The scan result is a list of documents; anything else counts as empty.
    for document in scan if isinstance(scan, list) else []:
        # Each document holds sections, and only dict documents are read.
        for section in (document.get('sections') or []) if isinstance(document, dict) else []:
            # Use only sections about this stream or this file.
            if not isinstance(section, dict) or section.get('streamIndex') != target:
                # This section is about another stream or the file.
                continue
            # Group heading chosen by the scan, else 'Measured across the whole file'.
            title = clean(section.get('group') or 'Measured across the whole file', 120)
            # Facts may be missing, so `or []` makes the loop safe.
            for fact in section.get('facts') or []:
                # A fact needs a label and a value to be shown.
                if not isinstance(fact, dict) or not fact.get('label') or fact.get('value') in (None, ''):
                    # A fact needs a label and a value to be shown.
                    continue
                # New fact dict: cleaned id (or 'scan.' plus the label), label and value, its level if valid else standard, credited to 'scan'.
                item = {'id': clean(fact.get('id') or 'scan.' + str(fact['label']), 120), 'label': clean(fact['label'], 200),
                        'value': clean(fact['value']), 'level': fact.get('level') if fact.get('level') in LEVELS else S,
                        'sources': ['scan'], 'chosen': 'scan'}
                # Add the exact text when the scan gave one.
                if fact.get('exact'):
                    # The exact text, for example a longer figure behind a rounded value.
                    item['exact'] = clean(fact['exact'])
                # A measured number is kept in raw numeric form so checks can use it.
                if number(fact.get('number')) is not None:
                    # Numeric value kept so scan_checks() can compare it.
                    item['number'] = number(fact['number'])
                # Add the fact to its group.
                groups.setdefault(title, []).append(item)
    # Group title to facts.
    return groups


# A small label (HDR10, 4K, Lossless ...) for the summary. Input: text, kind, explanation, sources. Output: a badge dict; the id is the text as a slug.
def badge(text, kind, explain, sources):
    # The id is the text as a slug (lowercase, other characters turned into '-').
    return {'id': re.sub(r'[^a-z0-9]+', '-', text.lower()).strip('-'), 'text': text, 'kind': kind, 'explain': explain,
            'sources': sources}


# Sound format badges (D-335): the codec_key() of the format the tools stated -> (badge text, one sentence). A codec that is
# not listed earns no badge, so nothing is guessed. DTS is worked out from the DTS kind row (dts_variant), not from this table.
SOUND_FORMAT_BADGES = {
    'aac': ('AAC', 'The sound is stored as AAC.'),
    'ac3': ('Dolby Digital', 'The sound is stored as Dolby Digital (AC-3).'),
    'eac3': ('Dolby Digital Plus', 'The sound is stored as Dolby Digital Plus (E-AC-3).'),
    'truehd': ('Dolby TrueHD', 'The sound is stored as Dolby TrueHD.'),
    'mlpfba': ('Dolby TrueHD', 'The sound is stored as Dolby TrueHD.'),
    'ac4': ('AC-4', 'The sound is stored as Dolby AC-4.'),
    'flac': ('FLAC', 'The sound is stored as FLAC.'),
    'alac': ('ALAC', 'The sound is stored as Apple Lossless (ALAC).'),
    'opus': ('Opus', 'The sound is stored as Opus.'),
    'vorbis': ('Vorbis', 'The sound is stored as Vorbis.'),
    'mp3': ('MP3', 'The sound is stored as MP3.'),
    'mp2': ('MP2', 'The sound is stored as MPEG Audio Layer II (MP2).'),
    'pcm': ('PCM', 'The sound is stored uncompressed (PCM).'),
}
# Picture format badges (D-335), the same idea for the picture.
PICTURE_FORMAT_BADGES = {
    'hevc': ('HEVC', 'The picture is stored as HEVC (H.265).'),
    'h264': ('H.264', 'The picture is stored as H.264 (AVC).'),
    'av1': ('AV1', 'The picture is stored as AV1.'),
    'vp9': ('VP9', 'The picture is stored as VP9.'),
    'vp8': ('VP8', 'The picture is stored as VP8.'),
    'mpeg1': ('MPEG-1', 'The picture is stored as MPEG-1 video.'),
    'mpeg2': ('MPEG-2', 'The picture is stored as MPEG-2 video.'),
    'vc1': ('VC-1', 'The picture is stored as VC-1.'),
    'prores': ('ProRes', 'The picture is stored as Apple ProRes.'),
}


# The codec_key() of a shown format such as 'E-AC-3 (Dolby Digital Plus)': the part before the brackets decides.
def _format_key(by_id, fact_id):
    fact = by_id.get(fact_id)
    return codec_key(fact['value'].split(' (')[0]) if fact else ''


# The sound format badge of one audio stream, as a list of none or one. `spatial_found` are the stream's spatial badges, so a
# DTS-UHD track that already has its own badge does not get a second one.
def sound_format_badges(by_id, spatial_found):
    kind = by_id.get('audio.dts_kind')
    if kind:
        text = kind['value']
        if 'DTS-HD Master Audio' in text:
            name, why = 'DTS-HD MA', 'The sound is stored as DTS-HD Master Audio.'
        elif 'DTS-HD High Resolution' in text:
            name, why = 'DTS-HD HR', 'The sound is stored as DTS-HD High Resolution Audio.'
        elif 'DTS-UHD' in text:
            if any(b['text'] in ('DTS:X P2', 'DTS-UHD') for b in spatial_found):
                return []
            name, why = 'DTS-UHD', 'The sound is stored as DTS-UHD.'
        else:
            name = next((n for n in ('DTS-ES', 'DTS 96/24', 'DTS Express') if text.startswith(n)), 'DTS')
            why = f'The sound is stored as {name}.'
        return [badge(name, 'format', why, kind['sources'])]
    fact = by_id.get('audio.format')
    if not fact:
        return []
    key = _format_key(by_id, 'audio.format')
    # codec_key() files MLP with TrueHD (they compare as one codec); the badge keeps them apart.
    if fact['value'].split(' (')[0].lower() == 'mlp':
        return [badge('MLP', 'format', 'The sound is stored as Meridian Lossless Packing (MLP).', fact['sources'])]
    # MediaInfo calls both MP2 and MP3 'MPEG Audio'; only the stated layer says which it is.
    if fact['value'].split(' (')[0] == 'MPEG Audio':
        layer = (by_id.get('audio.profile') or {}).get('value', '')
        key = 'mp3' if 'Layer 3' in layer else 'mp2' if 'Layer 2' in layer else ''
    if key == 'dts':
        return [badge('DTS', 'format', 'The sound is stored as DTS.', fact['sources'])]
    if key not in SOUND_FORMAT_BADGES:
        return []
    name, why = SOUND_FORMAT_BADGES[key]
    return [badge(name, 'format', why, fact['sources'])]


# The speaker badge of one audio stream: Mono, Stereo, 5.1 or 7.1, from the stated channel count. Six or eight channels are
# called 5.1 or 7.1 only when the stated layout says so (or names a low-frequency channel), so 6.0 is never called 5.1.
def speaker_badges(by_id):
    channels = by_id.get('audio.channels')
    if not channels:
        return []
    count = channels['value']
    layout = (by_id.get('audio.layout') or {}).get('value', '')
    low = re.search(r'\bLFE\b', layout)
    name = {'1': 'Mono', '2': 'Stereo'}.get(count)
    if count == '6' and (low or '5.1' in layout):
        name = '5.1'
    elif count == '8' and (low or '7.1' in layout):
        name = '7.1'
    # Two channels laid out as one speaker plus a low-frequency channel are not stereo.
    if not name or (count == '2' and low):
        return []
    why = {'Mono': 'One sound channel.', 'Stereo': 'Two sound channels.',
           '5.1': 'Five speakers and a low-frequency channel.', '7.1': 'Seven speakers and a low-frequency channel.'}[name]
    return [badge(name, 'speakers', why, channels['sources'])]


# The 1080, 720 or SD size badge (4K and 8K are made in video_badges()). 'p' or 'i' is added only when the file states how the
# picture is scanned. Sizes between these classes (such as 2560 x 1440) get no badge. The longer side counts as the width, so
# a portrait picture is classed like a landscape one.
def size_badges(by_id, width, height):
    long, short = max(width, height), min(width, height)
    scan = (by_id.get('video.scan_type') or {}).get('value', '').lower()
    letter = ''
    if scan.startswith('progressive'):
        letter = 'p'
    elif scan.startswith(('interlace', 'mbaff')) or scan in ('tt', 'bb', 'tb', 'bt'):
        letter = 'i'
    sources = by_id['video.resolution']['sources']
    if (1800 <= long <= 2048 and short <= 1088) or (1080 <= short <= 1088 and long <= 2048):
        return [badge(f'1080{letter}', 'size', 'A Full HD size picture (about 1920 x 1080).', sources)]
    if (long == 1280 and short <= 720) or (short == 720 and long <= 1280):
        return [badge(f'720{letter}', 'size', 'An HD size picture (about 1280 x 720).', sources)]
    if long <= 1024 and short <= 576:
        return [badge('SD', 'size', 'A standard definition picture (576 lines or fewer).', sources)]
    return []


# A title such as 'Forced: No' or 'SDH=false' says the track is not that.
NOT_DENIED = r'(?!\s*[:=]\s*(?:no|false|off|0)\b)'


# The badges for a subtitle stream: Subtitles, plus SDH and Forced only when a flag or the track title says so.
def subtitle_badges(facts):
    by_id = {f['id']: f for f in facts}
    base = by_id.get('subtitle.format') or (facts[0] if facts else None)
    found = [badge('Subtitles', 'subtitle', 'The file has a subtitle track.', base['sources'] if base else [])]
    flags = by_id.get('subtitle.flags')
    title = by_id.get('subtitle.name')
    for name, flag, pattern, meaning in (
            ('SDH', 'hearing impaired', r'\b(?<!not )(?<!not-)(?<!non )(?<!non-)SDH\b' + NOT_DENIED,
             'for deaf and hard-of-hearing viewers'),
            ('Forced', 'forced', r'(?<![\w-])(?<!not )(?<!non )forced(?![\w-])' + NOT_DENIED,
             'as forced (shown even with subtitles off)')):
        if flags and flag in flags['value']:
            found.append(badge(name, 'subtitle', f'A subtitle track is flagged {meaning}.', flags['sources']))
        elif title and re.search(pattern, title['value'], re.I):
            found.append(badge(name, 'subtitle', f'The title of a subtitle track says it is {name}.', title['sources']))
    return found


# The badges for a video stream. Input: the stream's facts. Output: a list of badges: picture format, size (SD, 720, 1080,
# 4K, 8K), HDR kind (Dolby Vision, HDR10+, HLG,
# HDR10), 10-bit or 12-bit depth, and Spatial video (two separate views, fact video.spatial) or 3D
# (both eyes packed in one picture, fact video.stereo). Our stereoscopic check in properties_ours.py supplies both facts.
def video_badges(facts):
    # Dict comprehension: fact id to fact, for quick lookups below.
    by_id = {f['id']: f for f in facts}
    # The badges, in the order found: the picture format first.
    key = _format_key(by_id, 'video.format')
    # MediaInfo calls MPEG-1 and MPEG-2 video both 'MPEG Video', so only the stated version says which it is; with
    # no version there is no badge.
    if key in ('mpeg2', 'mpeg1video'):
        key = {'MPEG-1': 'mpeg1', 'MPEG-2': 'mpeg2'}.get((by_id.get('video.mpeg_version') or {}).get('value'))
    found = []
    if key in PICTURE_FORMAT_BADGES:
        name, why = PICTURE_FORMAT_BADGES[key]
        found.append(badge(name, 'format', why, by_id['video.format']['sources']))
    # The merged HDR fact (None for SDR video).
    hdr = by_id.get('video.hdr')
    # Only look at HDR when there is an HDR fact.
    if hdr:
        # Its text, lowercased, for word matching.
        text = hdr['value'].lower()
        # The Dolby Vision profile fact, if any, which can be added to the badge.
        dolby = by_id.get('video.dolby_vision')
        # Tuples of (word to look for, badge text, why) in priority order.
        for token, name, why in (('dolby vision', 'Dolby Vision', 'Dolby Vision dynamic HDR metadata is present.'),
                                 ('hdr10+', 'HDR10+', 'HDR10+ dynamic metadata is present.'),
                                 ('hlg', 'HLG', 'Hybrid Log-Gamma high dynamic range.'),
                                 ('hdr10', 'HDR10', 'HDR10 static high dynamic range metadata.')):
            # HDR10 is not added when the text names HDR10+.
            if token in text and not (token == 'hdr10' and 'hdr10+' in text):
                # A Dolby Vision badge includes the profile when it is short (under 14 characters).
                label = name + (f' {dolby["value"]}' if name == 'Dolby Vision' and dolby and len(dolby['value']) < 14 else '')
                # Add the badge, credited to the HDR fact's sources.
                found.append(badge(label, 'hdr', why, hdr['sources']))
    # The resolution fact, shown as 'W x H'.
    size = by_id.get('video.resolution')
    # Only if it has that shape.
    if size and 'x' in size['value']:
        # Parsing might fail; guard it.
        try:
            # Split at ' x ' and make two ints with a generator expression.
            width, height = (int(p) for p in size['value'].split(' x '))
            # 8K is 7680 wide or 4320 high, or more.
            if width >= 7680 or height >= 4320:
                # The picture is at least 8K in one direction.
                found.append(badge('8K', 'size', 'The picture is 7680 wide or 4320 high, or more.', size['sources']))
            # 4K is 3840 wide or 2160 high, or more.
            elif width >= 3840 or height >= 2160:
                # The picture is at least 4K in one direction (Ultra HD).
                found.append(badge('4K', 'size', 'The picture is 3840 wide or 2160 high, or more.', size['sources']))
            # Below 4K: 1080, 720 or SD.
            else:
                found.extend(size_badges(by_id, width, height))
        # The text did not hold two numbers.
        except ValueError:
            # No size badge in that case.
            pass
    # The merged bit depth fact, shown as '10-bit'.
    depth = by_id.get('video.bit_depth')
    # Only 10-bit and 12-bit get a badge.
    if depth and depth['value'] in ('10-bit', '12-bit'):
        # The badge text is the depth itself ('10-bit' or '12-bit').
        found.append(badge(depth['value'], 'depth', 'Each colour is stored with more than 8 bits.', depth['sources']))
    # Two separate views (MV-HEVC, Apple spatial video): the 'Spatial video' badge, credited to the fact's sources.
    if by_id.get('video.spatial'):
        # Add the Spatial video badge.
        found.append(badge('Spatial video', 'spatial', 'The file holds a separate picture for each eye, for spatial viewing.',
                           by_id['video.spatial']['sources']))
    # Both eyes packed into one picture (side by side, top and bottom ...): the '3D' badge.
    elif by_id.get('video.stereo'):
        # Add the 3D badge.
        found.append(badge('3D', 'spatial', 'The picture holds both eyes side by side, one above the other or interleaved, for 3D viewing.',
                           by_id['video.stereo']['sources']))
    # The list of video badges.
    return found


# The "Stereo kind" and "Made for headphones" rows of one audio stream (D-316, D-318). Inputs: the stream's FFprobe and
# MediaInfo entries, our facts for it (with the flags read) and the whole FFprobe answer (for the file name, its tags and the
# number of sound tracks). Output: {fact id: text}, empty for a track that is not two channels and states nothing.
def stereo_facts_of(ff, mi, ours_facts, ffprobe):
    container = (ffprobe or {}).get('format') or {}
    sound = sum(isinstance(item, dict) and item.get('codec_type') == 'audio' for item in (ffprobe or {}).get('streams', []))
    name = str(container.get('filename') or '').rsplit('/', 1)[-1]
    flags = dict(ours_facts.get('_stereo_flags') or {})
    representation = ours_facts.get('_dts_representation', flags.get('representation'))
    dts = dts_variant.classify(ff, mi, ours_facts.get('_dts_udts'), representation, ours_facts.get('_dts_ddts'))
    findings = stereo_kind.classify(ff, flags, container.get('tags'), name, sound or 1, dts)
    made = [item for item in findings if item[0] in stereo_kind.MADE_FOR_HEADPHONES]
    other = [item for item in findings if item not in made]
    facts = {}
    if made:
        facts['audio.headphones'] = stereo_kind.describe(made)
    if other or not made and ff.get('channels') == 2:
        facts['audio.stereo_kind'] = stereo_kind.describe(other)
    return facts


# The badges for an audio stream: sound format, speakers, spatial formats (Atmos, DTS:X, Apple APAC, IAMF, MPEG-H, Ambisonics), Auro-3D and Lossless. Input: the stream's facts. Output: a list of badges.
def audio_badges(facts):
    # Dict comprehension: fact id to fact, for quick lookups below.
    by_id = {f['id']: f for f in facts}
    # The badges, in the order found.
    found = []
    # The merged spatial audio fact (text such as 'Dolby Atmos').
    spatial = by_id.get('audio.spatial')
    # Without that fact no spatial badge is possible.
    if spatial:
        # Tuples of (word to look for, badge text, why): Atmos, DTS:X, Apple APAC, IAMF, MPEG-H and Ambisonic.
        # DTS:X Profile 2 (DTS-UHD) is channel based, so it gets its own badge and is hidden from the classic DTS:X test below.
        lowered = spatial['value'].lower()
        for token, name, why in (('atmos', 'Atmos', 'Dolby Atmos object audio is present.'),
                                 ('dts:x profile 2', 'DTS:X P2', 'DTS:X Profile 2 (DTS-UHD): channel-based DTS:X for streaming, up to 5.1.4 speakers.'),
                                 ('dts-uhd', 'DTS-UHD', 'DTS-UHD sound (Profile 3 or higher, or a profile this app could not read).'),
                                 ('dts:x', 'DTS:X', 'DTS:X object audio is present.'),
                                 ('apac', 'Spatial audio', 'Apple Positional Audio Codec: spatial audio.'),
                                 ('iamf', 'Spatial audio', 'Immersive Audio Model and Formats: spatial audio.'),
                                 ('mpeg-h', 'Spatial audio', 'MPEG-H 3D Audio.'),
                                 ('ambisonic', 'Spatial audio', 'Ambisonic sound field.')):
            # Add a badge when the word is in the text and no badge with that name exists yet.
            if token in (lowered.replace('dts:x profile 2', '') if token == 'dts:x' else lowered) \
                    and not any(b['text'] == name for b in found):
                # Add the badge, credited to the spatial fact's sources.
                found.append(badge(name, 'spatial', why, spatial['sources']))
    # Headphones: only when the stream or its settings box says so (D-311); a name in the title alone gives no badge.
    headphone = by_id.get('audio.dts_headphone')
    if headphone and headphone['value'].startswith('Yes'):
        found.append(badge('Headphones', 'spatial', 'The DTS sound says it was processed for headphone playback.', headphone['sources']))
    # Dolby Headphone and tagged sound made for headphones (D-316, D-318); a name alone gives no badge.
    made = by_id.get('audio.headphones')
    if made:
        stated = any(f'{name}: the sound says so' in made['value'] for name in ('Dolby Headphone',))
        tagged = f'(tagged {stereo_kind.TAG_HEADPHONE})' in made['value']
        if (stated or tagged) and not any(b['text'] == 'Headphones' for b in found):
            why = ('The sound says it is Dolby Headphone: processed for headphones.' if stated else
                   f'Processed for headphones, from the {stereo_kind.TAG_HEADPHONE} tag on the file.')
            found.append(badge('Headphones', 'spatial', why, made['sources']))
        if 'Binaural (tagged by MeedyaDL)' in made['value']:
            found.append(badge('Binaural', 'spatial', 'Binaural (tagged by MeedyaDL). This comes from a tag on the file, '
                               'not from the sound itself.', made['sources']))
    # IMAX Enhanced, only when a tool reported it (D-310); never shown as absent.
    imax = by_id.get('audio.dts_imax')
    # The fact exists only when a tool said so.
    if imax:
        found.append(badge('IMAX Enhanced', 'spatial', 'A tool reports this DTS sound as IMAX Enhanced.', imax['sources']))
    # The Auro-3D fact from our own check.
    auro = by_id.get('audio.auro')
    # Our check writes 'Found ...' when it sees Auro-3D.
    if auro and auro['value'].lower().startswith('found'):
        # Auro-3D immersive audio was found by our own check.
        found.append(badge('Auro-3D', 'spatial', 'Auro-3D immersive audio was found.', auro['sources']))
    # The merged 'Lossless' or 'Lossy' fact.
    compression = by_id.get('audio.compression')
    # Lossless audio gets a quality badge.
    if compression and compression['value'].lower() == 'lossless':
        # A quality badge, credited to the compression fact's sources.
        found.append(badge('Lossless', 'quality', 'The audio is stored without losing detail.', compression['sources']))
    # The format and speaker badges come first (D-335).
    return sound_format_badges(by_id, found) + speaker_badges(by_id) + found


# The notices (short messages above the facts). Input: source records, sections, problems (counts per source), the checks
# from scan_checks() and the number of facts with differing sources. Output: a list of notices {id, severity, text, sources,
# about?, affects?} with severity 'worth knowing' or 'info'.
def build_notices(sources, sections, problems, scan_numbers, mismatches):
    # The notices; its length also numbers the ids.
    notices = []

    # Nested helper that builds one notice and appends it.
    def add(severity, text, about=None, sources_=None, affects=None):
        # Notice dict: id 'notice-N', severity, cleaned text (cap 600) and the sources it concerns.
        notice = {'id': f'notice-{len(notices) + 1}', 'severity': severity, 'text': clean(text, 600),
                  'sources': sources_ or []}
        # 'about' is the section id the notice belongs to.
        if about:
            # Name the section the notice is about.
            notice['about'] = about
        # 'affects' lists things the notice affects.
        if affects:
            # Name what is affected.
            notice['affects'] = affects
        # Add to the outer list; the next id is len + 1.
        notices.append(notice)

    # Notices about tools that failed, ran out of time or are missing.
    for source in sources:
        # The scan reports its own findings elsewhere.
        if source['id'] == 'scan':
            # The scan source has no state notice here.
            continue
        # The source's own message, with its name in front unless it already starts with the name (the tool's messages usually do), or empty text.
        message = (source['message'] if source['message'].startswith(source['name']) else f'{source["name"]}: {source["message"]}') if source['message'] else ''
        # State 'failed': the program ran and returned an error.
        if source['state'] == 'failed':
            # Severity 'worth knowing', with the tool's message.
            add('worth knowing', f'{source["name"]} could not read this file. {message}'.strip(), None, [source['id']])
        # State 'timedOut': the read was stopped after its time limit.
        elif source['state'] == 'timedOut':
            # Say the details are missing.
            add('worth knowing', f'{source["name"]} did not finish in time, so its details are missing. {message}'.strip(),
                None, [source['id']])
        # The tool is not installed.
        elif source['state'] == 'missing':
            # A missing tool is only information; the other source may cover the gap.
            add('info', f'{source["name"]} is not installed, so its details are missing.', None, [source['id']])
    # Values the merge could not read, per source in sorted order.
    for source, count in sorted(problems.items()):
        # Only report sources with a count.
        if count:
            # Singular or plural wording chosen with conditional expressions.
            add('info', f'{count} value{"s" if count != 1 else ""} from {SOURCE_NAMES[source]} could not be read and '
                        f'{"were" if count != 1 else "was"} left out.', None, [source])
    # One notice for facts whose sources disagree.
    if mismatches:
        # '3 details differ' or '1 detail differs'.
        add('info', (f'{mismatches} details differ' if mismatches != 1 else '1 detail differs') +
            ' between sources. Each is marked, and the mark lists every source\'s value.', None, [])
    # Add the notices from scan_checks(); fid is unpacked but not used.
    for fid, text, severity, about in scan_numbers:
        # Severity and section come from the check; source is the scan.
        add(severity, text, about, ['scan'])
    # Audio and subtitle sections with no language set get a notice.
    for section in sections:
        # Video has no language rule here because a missing language on video is common.
        if section['kind'] in ('audio', 'subtitle'):
            # The first fact in the section whose id ends in '.language'.
            language = next((f for g in section['groups'] for f in g['facts'] if f['id'].endswith('.language')), None)
            # 'Not set (und)' means the file gave no language.
            if language and language['value'].startswith('Not set'):
                # Notice credited to the sources of that language fact.
                add('info', f'{section["title"]} has no language set.', section['id'], language['sources'])
    # The finished list.
    return notices


# Compare what the file says with what the scan measured. Input: the scan result and {stream index or 'file': {fact id:
# value}}. Output: a list of (fact id, text, severity, section) tuples. Checks: a constant frame rate that measured as
# variable, durations more than 1 s apart, timing gaps, a keyframe gap over 10 s, a true peak at or above 0 dBFS, and a
# peak bit rate above the stated maximum.
def scan_checks(scan, merged_facts):
    """Checks that compare what a file says with what the scan measured: (fact id, text, severity, section)."""
    # Collected checks: (fact id, text, severity, section id).
    found = []
    # Each scan document (anything else is empty).
    for document in scan if isinstance(scan, list) else []:
        # Each section of a dict document.
        for section in (document.get('sections') or []) if isinstance(document, dict) else []:
            # Only objects can be read.
            if not isinstance(section, dict):
                # Move on to the next section.
                continue
            # The stream number or the text 'file'.
            target = section.get('streamIndex')
            # The section id a notice will point at: 'file', 'stream:N', or none.
            about = 'file' if target == 'file' else f'stream:{target}' if isinstance(target, int) else None
            # Facts may be missing, so `or []` makes the loop safe.
            for fact in section.get('facts') or []:
                # Only objects can be read.
                if not isinstance(fact, dict):
                    # Move on to the next fact.
                    continue
                # Fact id and its measured number.
                fid, value = fact.get('id'), number(fact.get('number'))
                # The fact's text, for use in sentences.
                text = str(fact.get('value', ''))
                # Measured frame rate was variable...
                if fid == 'scan.frame_rate_variable' and value == 1:
                    # ...compare with the stated frame-rate mode of the same stream.
                    stated = merged_facts.get(target, {}).get('video.frame_rate_mode')
                    # Stated as constant but measured as variable is worth a notice.
                    if stated and stated.lower().startswith('constant'):
                        # Add the notice about a variable frame rate.
                        found.append((fid, 'The frame rate is stated as constant but the measured frame spacing varies.',
                                      'worth knowing', about))
                # Measured duration: compare it with the stated duration.
                elif fid == 'scan.duration' and value is not None:
                    # The stated duration in seconds, saved by build_model() as file.duration.number.
                    stated = number(merged_facts.get('file', {}).get('file.duration.number'))
                    # More than one second apart is reported.
                    if stated is not None and abs(stated - value) > 1:
                        # Add the notice about the duration difference.
                        found.append((fid, f'The stated duration and the measured duration differ by '
                                           f'{abs(stated - value):.1f} s.', 'worth knowing', about))
                # The scan found timing gaps or overlaps.
                elif fid == 'scan.timing_gaps' and value and value > 0:
                    # Add the notice about timing gaps.
                    found.append((fid, f'Timing gaps or overlaps were found ({text}).', 'worth knowing', about))
                # A gap over 10 s between keyframes makes seeking slow.
                elif fid == 'scan.keyframe_spacing_max' and value is not None and value > 10:
                    # Add the notice about slow seeking.
                    found.append((fid, f'The longest gap between keyframes is {value:.1f} s, so seeking can be slow.',
                                  'info', about))
                # A true peak at or above 0 dBFS can clip when played.
                elif fid == 'loudness.true_peak' and value is not None and value >= 0:
                    # Add the notice about clipping.
                    found.append((fid, f'The true peak is {value:.1f} dBFS, at or above 0, so the sound may clip.',
                                  'worth knowing', about))
                # Peak bit rate above the stated maximum.
                elif fid == 'scan.peak_bitrate_over_stated' and value == 1:
                    # Add the notice about the peak bit rate.
                    found.append((fid, 'The measured peak bit rate is above the stated maximum.', 'worth knowing', about))
    # Zero or more checks for the notices.
    return found


# ----------------------------------------------------------------------------------------------------------------
# The model
# ----------------------------------------------------------------------------------------------------------------
# One record per source, always all four, even if it did not run, so the window can show 'not run'. Input: the states dict from the caller and a dict of which sources gave data. Output: a list of dicts {id, name, version, state, seconds, message}.
def source_records(states, have):
    # The records, in the fixed SOURCES order.
    """All four sources, always, even when not run."""
    # The list of four records.
    records = []
    # The caller's record for this source, if states is an object.
    for source in SOURCES:
        # An empty record when it is missing or not an object.
        given = (states or {}).get(source) if isinstance(states, dict) else None
        # A valid state from the caller, else 'done' when data arrived, else 'notRun'.
        given = given if isinstance(given, dict) else {}
        # The state from the caller when valid, else 'done' when data arrived, else 'notRun'.
        state = given.get('state') if given.get('state') in STATES else ('done' if have.get(source) else 'notRun')
        # Seconds taken, as a non-negative number or None.
        seconds = number(given.get('seconds'), 0)
        # The record: id, friendly name, cleaned version text, state, seconds rounded to 0.01 and a cleaned message.
        records.append({'id': source, 'name': SOURCE_NAMES[source], 'version': clean(given.get('version') or '', 80),
                        'state': state, 'seconds': round(seconds, 2) if seconds is not None else None,
                        'message': clean(given.get('message') or '', 400)})
    # The records in order.
    return records


# A section title like 'Audio 2 - English - AC-3 - 6 channels - Commentary'. Input: the kind, its number and the facts. Output: cleaned text of at most 200 characters.
def title_for(kind, number_, facts):
    # Dict comprehension: fact id to its shown text.
    by_id = {f['id']: f['value'] for f in facts}
    # Format names may carry a bracket like 'AAC (LC)'.
    if by_id.get(f'{kind}.format'):
        # Keep the part before ' (' for the title.
        by_id[f'{kind}.format'] = by_id[f'{kind}.format'].split(' (')[0]
    # Start with the kind name and number, such as 'Audio 2'.
    parts = [f'{KIND_NAMES.get(kind, kind.title())} {number_}']
    # The language fact, if any.
    language = by_id.get(f'{kind}.language')
    # 'Not set' is not shown in the title.
    if language and not language.startswith('Not set'):
        # Keep only the language name without its code.
        parts.append(language.split(' (')[0])
    # The format (codec) name, already shortened above.
    parts.append(by_id.get(f'{kind}.format', ''))
    # Audio titles show the channel count.
    if kind == 'audio':
        # 'N channel' or 'N channels' (singular only for 1).
        parts.append(by_id.get('audio.channels', '') and (f'{by_id["audio.channels"]} channel' + ('' if by_id['audio.channels'] == '1' else 's')))
    # Video titles show the resolution.
    if kind == 'video':
        # Remove the spaces around the x.
        parts.append(by_id.get('video.resolution', '').replace(' x ', 'x'))
    # The track's own name (for example 'Commentary'), empty if none.
    parts.append(by_id.get(f'{kind}.name', ''))
    # Join the non-empty parts with ' - ' and clean the result.
    return clean(' - '.join(p for p in parts if p), 200)


# A summary of how many streams of each kind: '1 video, 2 audio'. Input: the sections. Output: text.
def describe_streams(sections):
    # Count of sections per kind.
    counts = {}
    # Each section of the model.
    for section in sections:
        # Only real stream kinds count (not file, chapters, tags, sources).
        if section['kind'] in KIND_NAMES:
            # Add one to the count of this kind.
            counts[section['kind']] = counts.get(section['kind'], 0) + 1
    # The word shown for each kind.
    names = {'video': 'video', 'audio': 'audio', 'subtitle': 'subtitle', 'picture': 'picture', 'data': 'data'}
    # Text like '1 video, 2 audio'.
    return ', '.join(f'{n} {names[k]}' for k, n in counts.items())


# THE ENTRY POINT. Build the whole model for one file. Input: file (a dict with at least a name), the parsed FFprobe JSON,
# the parsed MediaInfo JSON, our own facts, the scan result, the states of each source, raw tool outputs, the time read
# and a revision number. Every argument may be missing or damaged; the result then says so. Output: a JSON-ready dict
# {schema, revision, file, readAt, sources, summary {line, badges}, notices, sections, raw}. No files are read, no
# programs are run and nothing outside the arguments is changed.
def build_model(file=None, ffprobe=None, mediainfo=None, ours=None, scan=None, states=None, raw=None, now=None, revision=1):
    """The model for one file. Every argument may be missing or damaged; the result then says so."""
    # Counts of unreadable values per source, filled in as the merge runs.
    problems = {}
    # FFprobe data is used only if it is an object.
    ffprobe = ffprobe if isinstance(ffprobe, dict) else None
    # MediaInfo data is used only if it is an object.
    mediainfo = mediainfo if isinstance(mediainfo, dict) else None
    # Our own facts must be an object; anything else means none.
    ours = ours if isinstance(ours, dict) else {}
    # Which sources gave data, for the source records.
    have = {'ffprobe': ffprobe is not None, 'mediainfo': mediainfo is not None, 'ours': bool(ours),
            'scan': bool(scan)}
    # Records for all four sources, even those that did not run.
    sources = source_records(states, have)
    # Join the tools' streams, as described at entries_from().
    general, entries, leftovers, menus, chapter_tracks = entries_from(ffprobe, mediainfo, problems)
    # sections is the result; all_facts is never used afterwards; mismatches counts differing facts; budget is how many facts may still be added.
    sections, all_facts, mismatches, budget = [], {}, 0, MAX_FACTS

    # Nested helper: build one section (the file or one stream) and return (section dict, merged facts).
    def section_from(kind, section_id, title_hint, number_, ff, mi, ours_facts, target):
        # nonlocal lets the helper change the two counters of the outer function.
        nonlocal mismatches, budget
        # Audio: add the DTS rows worked out from both tools and the udts box our own reader found (D-310).
        if kind == 'audio':
            # A copy, so the caller's dict is never changed; property_facts() is empty for a stream that is not DTS.
            ours_facts = {**(ours_facts or {}), **dts_variant.property_facts(
                ff, mi, (ours_facts or {}).get('_dts_udts'), (ours_facts or {}).get('_dts_representation'),
                (ours_facts or {}).get('_dts_ddts'))}
            if ff:
                ours_facts.update(stereo_facts_of(ff, mi, ours_facts, ffprobe))
        # Every source's raw values for this section kind.
        values, read_ff, read_mi = collect(kind, ff, mi, ours_facts, problems)
        # The merged facts, in catalogue order.
        facts = []
        # Merge each catalogue fact in turn.
        for spec in CATALOGUE[kind]:
            # Only facts for which some source had a value.
            if spec[0] in values:
                # merge_fact() returns None when no source gave a usable value.
                merged = merge_fact(spec, values[spec[0]])
                # merge_fact() returned None when nothing usable existed.
                if merged:
                    # Keep the merged fact in catalogue order.
                    facts.append(merged)
        # Fact id -> group heading from the catalogue.
        group_of = {spec[0]: spec[2] for spec in CATALOGUE[kind]}
        # Audio streams: remove misleading bit-depth facts.
        if kind == 'audio':
            # Drop the bit depth when the compression fact says lossy: MediaInfo gives the decoder's depth for lossy codecs.
            facts = [f for f in facts if not (f['id'] == 'audio.bit_depth' and any(
                x['id'] == 'audio.compression' and x['value'].lower() == 'lossy' for x in facts))]
            # Join the profile words of both tools, to see whether this is DTS-HD Master Audio or lossless.
            profile_words = ' '.join(str(x) for x in ((ff or {}).get('profile'), (mi or {}).get('Format_Profile'),
                                                       (mi or {}).get('Format_Commercial_IfAny')) if x)
            # A plain DTS core has no stored bit depth; Master Audio or 'lossless' in the profile text means it does.
            core_only = not re.search(r'\bMA\b|lossless', profile_words)   # DTS-HD Master Audio is lossless, only a DTS core is not
            # Also drop the bit depth for a lossy codec, unless our own check supplied it.
            facts = [f for f in facts if not (f['id'] == 'audio.bit_depth' and f['chosen'] != 'ours' and core_only and
                                              codec_key((ff or {}).get('codec_name') or (mi or {}).get('Format') or '') in
                                              LOSSY_CODECS)]
        # Count the facts whose sources differ, for the summary notice.
        mismatches += sum(1 for f in facts if 'differs' in f)
        # Extra groups of facts: other details and measured values.
        extras = {}
        # The 'other details' lists are built for every section, the file section included.
        # MediaInfo values the catalogue did not use, hiding bookkeeping keys with MI_SKIP.
        mi_other = other_facts('mediainfo', mi, read_mi, f'{kind}.mi', lambda k: bool(MI_SKIP.search(k)))
        # FFprobe values the catalogue did not use or FF_SKIP lists; nothing is hidden by the lambda.
        ff_other = other_facts('ffprobe', ff, read_ff | FF_SKIP, f'{kind}.ff', lambda k: False)
        # Add MediaInfo's group if it has facts.
        if mi_other:
            # Store the group under its heading.
            extras['Other details from MediaInfo'] = mi_other
        # Add FFprobe's group if it has facts.
        if ff_other:
            # Store the group under its heading.
            extras['Other details from FFprobe'] = ff_other
        # Facts the scan measured for this stream or the file.
        measured = scan_groups(scan, target)
        # Each group of measured facts is added to the extra groups below.
        for name, items in measured.items():
            # Groups named Measured, Loudness, Picture check or Dolby keep their name; others go under 'Measured across the whole file', where later groups are added to earlier ones.
            key = name if name.startswith(('Measured', 'Loudness', 'Picture check', 'Dolby')) else 'Measured across the whole file'
            # Add to what that heading already holds (read under the same key, so no group replaces another).
            extras[key] = extras.get(key, []) + items
        # How many facts this section would hold in all.
        total = len(facts) + sum(len(v) for v in extras.values())
        # Over the remaining budget (MAX_FACTS in total).
        if total > budget:
            # Keep only the facts that fit.
            facts = facts[:max(budget, 0)]
            # Extras are the first thing dropped when the fact budget is exceeded.
            extras = {}
        # Reduce the remaining budget by what this section uses.
        budget -= len(facts) + sum(len(v) for v in extras.values())
        # Put facts into groups in display order.
        groups = group_facts(facts, group_of, extras)
        # The title may be given as text or as a function of the facts.
        title = title_hint(facts) if callable(title_hint) else title_hint
        # The section: id, kind, title, badges (filled in by the caller) and groups.
        section = {'id': section_id, 'kind': kind, 'title': title, 'badges': [], 'groups': groups}
        # Return the section and its merged facts.
        return section, facts

    # Our own facts about the file, if valid.
    file_facts = ours.get('file') if isinstance(ours.get('file'), dict) else {}
    # Numbers kept for scan_checks().
    merged_numbers = {'file': {}}
    # Make a file section when any source has file data.
    if ffprobe or mediainfo or file_facts:
        # The inputs are FFprobe's format object and MediaInfo's General track.
        section, facts = section_from('file', 'file', 'File', 0, (ffprobe or {}).get('format'), general, file_facts, 'file')
        # The file section carries no badges.
        section['badges'] = []
        # The file section comes first in the window.
        sections.append(section)
        # Dict comprehension: fact id to merged fact.
        fact = {f['id']: f for f in facts}
        # If there is a duration, keep it as a number for the scan checks.
        if fact.get('file.duration'):
            # Parse it back from its clock text.
            seconds = _duration_tag(fact['file.duration']['value'])
            # Store it under the key scan_checks() reads.
            merged_numbers['file']['file.duration.number'] = seconds
    # counts numbers sections per kind; summary_badges collects badges; stream_facts keeps values for scan checks.
    counts, summary_badges, stream_facts = {}, [], {}
    # One section per stream entry.
    for entry in entries:
        # video, audio, subtitle, picture or data.
        kind = entry['kind']
        # Number within the kind (Video 1, Audio 2).
        counts[kind] = counts.get(kind, 0) + 1
        # Our own facts for this stream, keyed by the stream number as text.
        ours_facts = (ours.get('streams') or {}).get(str(entry['index'])) if isinstance(ours.get('streams'), dict) else None
        # The ordinal for the title.
        number_ = counts[kind]
        # Build the section, with no title yet (the title needs the facts).
        section, facts = section_from(kind, f'stream:{entry["index"]}', None, number_, entry['ff'], entry['mi'], ours_facts,
                                      entry['index'])
        # Make the final title from the merged facts.
        section['title'] = title_for(kind, number_, facts)
        # The window needs the stream number.
        section['streamIndex'] = entry['index']
        # The MediaInfo track ID, when it has one.
        if entry['mi'] is not None and whole(entry['mi'].get('ID')) is not None:
            # MediaInfo's track ID lets the window match a track to its container ID.
            section['trackId'] = whole(entry['mi'].get('ID'))
        # Badges only for video, audio and subtitles.
        make = {'video': video_badges, 'audio': audio_badges, 'subtitle': subtitle_badges}.get(kind)
        section['badges'] = make(facts) if make else []
        # Add each badge to the summary badges.
        for item in section['badges']:
            # Only badges not already there.
            if not any(b['text'] == item['text'] for b in summary_badges):
                # Keep the first badge of each text for the summary line.
                summary_badges.append(item)
        # Remember this stream's fact values for scan_checks().
        stream_facts[entry['index']] = {f['id']: f['value'] for f in facts}
        # Streams follow the file section in stream order.
        sections.append(section)
    # MediaInfo entries that matched no stream and no chapter list are kept, never dropped.
    # Facts from tracks that matched nothing.
    odd = []
    # Number the leftovers from 1.
    for position, track in enumerate(leftovers, 1):
        # A label made of the type and the title or format.
        label = f'{mi_type(track) or "Entry"} {clean(track.get("Title") or track.get("Format") or "", 80)}'.strip()
        # Prefix each key with the label, so facts say which entry they came from.
        odd.extend(other_facts('mediainfo', {f'{label}: {k}': v for k, v in track.items()}, set(),
                               f'unmatched{position}', lambda k: bool(MI_SKIP.search(k.split(': ', 1)[-1])), limit=300))
    # Only if there is anything to show.
    if odd:
        # The 'Unmatched MediaInfo details' section.
        sections.append({'id': 'unmatched', 'kind': 'data', 'title': 'Unmatched MediaInfo details', 'badges': [],
                         'groups': [{'id': 'unmatched', 'title': 'Unmatched MediaInfo details', 'level': E, 'facts': odd}]})
    # The Chapters section (or None).
    chapters = chapters_section(ffprobe, menus, chapter_tracks, ours)
    # Only if there are chapters.
    if chapters:
        # The Chapters section follows the streams.
        sections.append(chapters)
    # Tags, not shown elsewhere.
    # File tags not already shown by catalogue facts.
    tag_facts = []
    # A loop over one source only (FFprobe's file tags); the mapping is None when FFprobe is missing.
    for source, mapping in (('ffprobe', (ffprobe.get('format') if isinstance((ffprobe or {}).get('format'), dict) else {})
                                .get('tags') if ffprobe else None),):
        # Tags already used by catalogue facts.
        shown = {'title', 'major_brand', 'minor_version', 'compatible_brands', 'encoder', 'creation_time'}
        # Each tag, if the mapping is an object.
        for key, value in (mapping or {}).items() if isinstance(mapping, dict) else []:
            # Skip used tags and nested values.
            if str(key).lower() in shown or isinstance(value, (dict, list)):
                # Used or nested tags are not repeated.
                continue
            # A tag fact at the standard level, credited to its source.
            tag_facts.append({'id': f'tag.{clean(key, 80)}', 'label': clean(key, 80), 'value': clean(value), 'level': S,
                              'sources': [source], 'chosen': source})
    # Add a Tags section when there are tags (at most 2000).
    if tag_facts:
        # The Tags section: one group of file tags.
        sections.append({'id': 'tags', 'kind': 'tags', 'title': 'Tags', 'badges': [],
                         'groups': [{'id': 'file-tags', 'title': 'File tags', 'level': S, 'facts': tag_facts[:2000]}]})
    # Sources are always listed, so that a failure is never silent.
    # The Sources section: one fact per source with version, state, time and message.
    sections.append({'id': 'sources', 'kind': 'sources', 'title': 'Sources', 'badges': [], 'groups': [
        {'id': 'tools', 'title': 'What each source did', 'level': S, 'facts': [
            {'id': f'source.{s["id"]}', 'label': s['name'], 'level': S, 'sources': [s['id']], 'chosen': s['id'],
             'value': clean(' - '.join(p for p in (s['version'], {'done': 'done', 'failed': 'failed', 'timedOut': 'timed out',
                                                                   'notRun': 'not run', 'missing': 'not installed',
                                                                   'running': 'still running'}[s['state']],
                                                   f'{s["seconds"]} s' if s['seconds'] is not None else '', s['message']) if p))}
            for s in sources]}]})
    # Numbers from the file section for scan checks.
    shapes = {'file': {**merged_numbers['file']}}
    # Add each stream's fact values.
    shapes.update(stream_facts)
    # The notices, including the scan checks.
    notices = build_notices(sources, sections, problems, scan_checks(scan, shapes), mismatches)
    # The file section supplies the container, duration and size for the summary.
    top = next((s for s in sections if s['id'] == 'file'), None)
    # The file section's fact values.
    facts_by = {f['id']: f['value'] for g in (top['groups'] if top else []) for f in g['facts']}
    # The first video section, if any.
    video = next((s for s in sections if s['kind'] == 'video'), None)
    # Summary pieces: container, duration without its milliseconds, and the size number and unit.
    pieces = [facts_by.get('file.container'), facts_by.get('file.duration', '').split('.')[0] if facts_by.get('file.duration') else None,
              facts_by.get('file.size', '').split(' ')[0] + ' ' + facts_by.get('file.size', '').split(' ')[1]
              if len(facts_by.get('file.size', '').split(' ')) > 1 else None]
    # Join the non-empty pieces with commas.
    line = ', '.join(p for p in pieces if p)
    # Add video details when there is a video stream.
    if video:
        # Dict comprehension: video fact id to shown text.
        vfacts = {f['id']: f['value'] for g in video['groups'] for f in g['facts']}
        # Format, resolution and frame rate (without its fraction).
        line += ' - ' + ' '.join(p for p in (vfacts.get('video.format'), vfacts.get('video.resolution', '').replace(' x ', 'x'),
                                             vfacts.get('video.frame_rate', '').split(' (')[0]) if p)
    # The stream counts.
    described = describe_streams(sections)
    # Skip when there are no stream sections.
    if described:
        # Add the counts to the summary line.
        line += ' - ' + described
    # The chapter count from the first list.
    chapter_count = next((f['value'] for s in sections if s['id'] == 'chapters' for g in s['groups'] for f in g['facts']
                          if f['id'] == 'chapters.count'), None)
    # Only when a chapters section exists.
    if chapter_count:
        # Add the chapter count to the summary line.
        line += f' - {chapter_count} chapters'
    # The file name for the fallback summary.
    name = (file or {}).get('name') if isinstance(file, dict) else None
    # Raw outputs must be an object.
    raw = raw if isinstance(raw, dict) else {}
    # Keep the three tool text outputs, cleaned and capped, with line breaks kept.
    kept = {key: (clean(value, RAW_CAP, keep_lines=True) if isinstance(value, str) else value) for key, value in raw.items()
            if key in ('mediainfoText', 'mediainfoFullText', 'ffprobeText')}
    # Names of the outputs that were longer than the cap.
    cut = [RAW_NAMES[key] for key, value in raw.items() if key in RAW_NAMES and isinstance(value, str) and len(value) > RAW_CAP]
    # MediaInfo JSON, scrubbed for safe storage.
    kept['mediainfoJSON'] = scrub(mediainfo)
    # FFprobe JSON, scrubbed the same way.
    kept['ffprobeJSON'] = scrub(ffprobe)
    # The scan's text outputs, at most 20.
    kept['scanText'] = [clean(t, RAW_CAP, keep_lines=True) for t in raw.get('scanText', []) if isinstance(t, str)][:20]
    # Add a notice for each output that was cut.
    for name_ in cut:   # said plainly: a cut tool output is not the whole output, and cut JSON is not valid JSON
        # The notice, numbered after the existing ones.
        notices.append({'id': f'notice-{len(notices) + 1}', 'severity': 'worth knowing', 'sources': [],
                        'text': f'The {name_} output is longer than {RAW_CAP:,} characters, so its raw view and a saved raw '
                                f'file end with a note saying how much was left out. A saved FFprobe file cut this way is '
                                f'not complete JSON.'})
    # The model: schema, revision, file, time read, sources, summary line and badges, notices, sections and raw views.
    return {'schema': SCHEMA, 'revision': revision, 'file': dict(file) if isinstance(file, dict) else {},
            'readAt': now, 'sources': sources, 'summary': {'line': clean(line.strip(' -,') or (name or 'Unreadable file'), 600),
                                                           'badges': summary_badges},
            'notices': notices, 'sections': sections, 'raw': kept}
