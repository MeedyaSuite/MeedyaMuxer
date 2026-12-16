# The chapter model: editions, nested chapters, names in several languages, checks, and what an output cannot hold.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""One place that knows what a chapter list is (D-119, D-120, D-121; packages C1 and C2 of
docs/plans/chapter-editor-and-release-items.md).

A document is plain data, so that it is also the JSON the app and the worker pass to each other:

    {'origin': 'mkv', 'editions': [edition, ...]}
    edition = {'uid', 'default', 'hidden', 'ordered', 'names': [name], 'chapters': [chapter],
               'readOnly', 'readOnlyReason', 'raw', 'extra'}
    chapter = {'uid', 'start', 'end', 'hidden', 'enabled', 'names': [name], 'segmentUid', 'segmentEditionUid',
               'extra', 'children': [chapter]}
    name    = {'name', 'language'}            language is a BCP 47 tag from the app's own list ('und' if none)

Times are whole nanoseconds (Matroska's own clock); `end` is None when the chapter states none. A set that plays
parts of other files, or runs commands (segment links, chapter tracks, chapter commands) is read-only: `raw` holds
its XML exactly as it was read and it is written back unchanged. A same-file ordered set is editable (D-238). `extra` holds XML elements the model does not name,
so that they survive an edit.

This module never runs a program and never reads a file; the files are read and written in chapter_files.py.
Everything that parses text refuses bad input with a plain ValueError (D-092) and reads XML only through safe_xml.
"""
# bisect finds the nearest picture time by binary search (snap_to_frame, #427).
import bisect
# copy.deepcopy makes an independent copy of a chapter or set (duplicate), so editing the copy never changes the original.
import copy
# Fraction does exact arithmetic: times given as seconds or ratios are never rounded by floating point.
from fractions import Fraction
# lru_cache remembers a function's result so the language list file is read only once.
from functools import lru_cache
# random gives the identifier generator (new_uid), using the system's secure source by default.
import random
# re handles the regular expressions that parse times, language names and the text chapter formats.
import re
# unicodedata.category tells control and line-break characters apart, to refuse them in chapter names.
import unicodedata
# Path locates language-names.txt beside this file.
from pathlib import Path
# ElementTree builds and reads the Matroska chapter XML; reading goes through safe_xml, never directly.
from xml.etree import ElementTree

# The BCP 47 language-tag checker and converter (language tags against the IANA registry).
import language_tags
# A hardened XML parser that refuses dangerous input (entity expansion and similar tricks).
import safe_xml

# Nanoseconds in one second: all chapter times in the model are whole nanoseconds, Matroska's own clock.
NS = 1_000_000_000
# The deepest nesting a save may write; reading tolerates 8 more (see _read_atom).
MAX_DEPTH = 8
# The most chapters accepted from one file, so a hostile file cannot use unlimited memory.
MAX_CHAPTERS = 100_000
# The largest chapter text or XML accepted, 10 MB.
MAX_TEXT = 10_000_000
# The most chapters the older Nero chapter list (MP4 'chpl' box) can hold, because its count is one byte.
NERO_LIMIT = 255
# Output names that are MP4-style files, which share the chapter-track rules.
MP4_FAMILY = ('mp4', 'm4a', 'm4v', 'mov')
# Output names that are Matroska, which keep the full chapter model.
MATROSKA_FAMILY = ('mkv', 'webm', 'mka')
# XML elements that make a chapter set a playlist (parts or other files played in an order); such sets are read-only.
PLAYLIST_TAGS = ('ChapterSegmentUID', 'ChapterSegmentEditionUID', 'ChapterTrack', 'ChapProcess')
# The three Matroska edition flags (hidden, default, ordered), which the model reads itself.
FLAG_TAGS = ('EditionFlagHidden', 'EditionFlagDefault', 'EditionFlagOrdered')
# Edition children the model names; anything else is kept as `extra` XML so it survives an edit.
KNOWN_EDITION = {'EditionUID', 'EditionDisplay', 'ChapterAtom', *FLAG_TAGS}
# Chapter children the model names (see PLAYLIST_TAGS for the playlist ones); anything else is kept as `extra` XML.
KNOWN_ATOM = {'ChapterUID', 'ChapterTimeStart', 'ChapterTimeEnd', 'ChapterFlagHidden', 'ChapterFlagEnabled',
              'ChapterDisplay', 'ChapterAtom', *PLAYLIST_TAGS}
# The words shown for a read-only set: one that links to other files or has a chapter track or chapter commands. The editor keeps it exactly as it is.
READ_ONLY_REASON = ('This chapter set links to other files, or has a chapter track or chapter commands. The editor '
                    'keeps it exactly as it is, but cannot change it yet.')


# ---------------------------------------------------------------- languages (BCP 47, checked in language_tags.py)

# Cache the result of the function below, so the file is read once however often it is called.
@lru_cache(maxsize=1)
# Read the app's language list. The names are display-only; the tags are collected into a set. Output: a one-item tuple holding the set (the tuple shape is what the tests index with [0]). Reads language-names.txt beside this module. Nothing in the app calls it; only tests do, so it stays for them.
def _language_table():
    """(every tag in the app's display list in lower case,): the names in language-names.txt are for display only;
    whether a tag is valid is decided by `language_tags` against the IANA registry (D-125)."""
    # The tags found.
    tags = set()
    # The list file sits next to this module.
    path = Path(__file__).with_name('language-names.txt')
    # utf-8-sig drops a byte-order mark if the file starts with one; one line at a time.
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        # Trim spaces around each line.
        line = line.strip()
        # Skip blank lines, comment lines and lines without '='.
        if not line or line.startswith('#') or '=' not in line:
            # Skip to the next line.
            continue
        # The part before '=' holds comma-separated codes; lower-case them (casefold) so matching ignores case.
        keys = [key.strip().casefold() for key in line.partition('=')[0].split(',')]
        # Keep only what looks like a language tag: letters, then groups after hyphens (a generator expression feeding set.update).
        tags.update(key for key in keys if re.fullmatch(r'[a-z]{2,8}(?:-[a-z0-9]{1,8})*', key))
    # Return the tags in a one-item tuple.
    return (tags,)


# Say whether a tag is a valid BCP 47 language tag (see language_tags.check). Non-text is never valid.
def valid_language(tag):
    """True when the tag is a well-formed BCP 47 tag whose parts are all in the IANA registry."""
    # isinstance guards against None or numbers, which language_tags.check would not take.
    return isinstance(tag, str) and language_tags.check(tag)


# Return a tag in its standard capitalisation. Input: any tag (None or '' means undetermined). Output: the tag; an invalid one is returned as text unchanged, so display never fails.
def case_tag(tag):
    """The stored form of a tag (en-ZA, zh-Hant-TW, hbs as sh). A tag that is not valid is returned as it was."""
    # canonical may refuse a tag it cannot parse.
    try:
        # 'tag or und' turns None and '' into 'und'.
        return language_tags.canonical(tag or 'und')
    # An invalid tag.
    except ValueError:
        # Return it as it was, as text.
        return str(tag or 'und')


# The language part of a tag in lower case: 'zh-Hant-TW' gives 'zh'. Used to compare names by language alone.
def primary(tag):
    # casefold lowers case more thoroughly than lower(); split('-')[0] keeps the text before the first hyphen.
    return str(tag).casefold().split('-')[0]


def iso_639_2(tag, terminologic=False):
    """The three-letter ISO 639-2 code of a tag: its language's own, else its macrolanguage's, else 'und' (the
    full tag is then carried by the BCP 47 tag alone, which is what MKVToolNix does; D-125)."""
    # Delegate to language_tags, choosing the bibliographic (default) or terminologic form of the three-letter code.
    return language_tags.legacy_code(tag, 'terminologic' if terminologic else 'bibliographic')


def says_more(tag):
    """True when a tag says more than its three-letter code can: a region, script or variant, or a language with no
    ISO 639-2 code of its own (yue, sh). MP4 and MOV then get an `elng` box with the full tag (D-124)."""
    # canonical form of the tag (for example 'zh-Hant-TW').
    canonical = case_tag(tag)
    # Say more than its code when the tag is not 'und' and turning it into a terminologic code and back gives a different tag (the region, script or variant is lost).
    return canonical != 'und' and tag_from_iso(iso_639_2(canonical, True)) != canonical


def tag_from_iso(code):
    """The tag for a three-letter code read from a file ('eng' gives 'en'), or 'und'."""
    # Delegate to language_tags.tag_from_code (three-letter code to BCP 47 tag, 'und' when unknown).
    return language_tags.tag_from_code(code)


# ---------------------------------------------------------------- times

# Parse chapter time text into nanoseconds. Input: text such as '1:02:03.5'. Output: an int. Raises ValueError (plain words, D-092) when it is not a time or minutes or seconds exceed 59. The hour part is optional, and the fraction separator may be '.' or ','.
def parse_time(text):
    """Nanoseconds from 'h:mm:ss', 'h:mm:ss.mmm' (up to nine decimals) or 'mm:ss.mmm'. ValueError otherwise."""
    # One regular expression: optional hours (1-4 digits and ':'), minutes (1-2 digits), seconds (2 digits), optional fraction (1-9 digits after '.' or ',') across the whole trimmed text.
    found = re.fullmatch(r'(?:(\d{1,4}):)?(\d{1,2}):(\d{2})(?:[.,](\d{1,9}))?', str(text).strip(), re.ASCII)
    # No match: not a time.
    if not found:
        # D-235: the parser takes up to nine decimal places, so the message says so.
        # Show at most the first 40 characters of what was given.
        raise ValueError(f'"{str(text).strip()[:40]}" is not a time. Use hours:minutes:seconds, with up to nine '
                         'decimal places, such as 0:41.174 or 0:00:41.174000000.')
    # The matched groups: hours (or None), minutes, seconds, fraction (or None).
    hours, minutes, seconds, fraction = found.groups()
    # Reject minutes over 59 when hours are given, and seconds over 59. With no hours given, minutes such as '75:00' are accepted on purpose (the 'mm:ss' form, D9 in the #440 triage); the brackets show that 'and' binds tighter than 'or'.
    if (int(minutes) > 59 and hours is not None) or int(seconds) > 59:
        # Say so in plain words.
        raise ValueError(f'"{found.group(0)}" is not a time: minutes and seconds go up to 59.')
    # Whole seconds from the hours, minutes and seconds.
    total = int(hours or 0) * 3600 + int(minutes) * 60 + int(seconds)
    # Scale to nanoseconds, then add the fraction padded on the right to nine digits (so '.5' is 500,000,000 ns).
    return total * NS + int((fraction or '').ljust(9, '0') or 0)


def format_time(nanoseconds, places=3):
    # Write a nanosecond time as text. Input: nanoseconds (negative counts as 0) and the number of decimal places (3 or 9). Output: 'h:mm:ss.mmm'; the extra digits are cut, never rounded.
    """'h:mm:ss.mmm' (places 3) or 'hh:mm:ss.nnnnnnnnn' (places 9), cut, not rounded."""
    # Never show a negative time.
    nanoseconds = max(int(nanoseconds), 0)
    # divmod gives whole seconds and the leftover nanoseconds.
    seconds, rest = divmod(nanoseconds, NS)
    # The leftover as nine digits, cut to the places wanted.
    fraction = f'{rest:09d}'[:places]
    # Hours (any size), minutes padded to two digits and seconds padded to two digits.
    text = f'{seconds // 3600}:{seconds // 60 % 60:02d}:{seconds % 60:02d}'
    # Add the fraction unless no places are wanted.
    return f'{text}.{fraction}' if places else text


# What each output keeps a chapter time in (D-235). PER_SECOND is how many of the format's own units make one second:
# Matroska holds nanoseconds, the app's MP4 chapter track runs at 90,000 a second (chapter_mp4.TICKS), and MP3, FLAC,
# Ogg and the OGM text format hold thousandths of a second. 'm4b' is an MP4 audiobook and 'ogm' is the export format.
# MKV, MKA and WebM: RFC 9559 https://www.rfc-editor.org/rfc/rfc9559.html (chapter times are whole nanoseconds).
PER_SECOND = {'mkv': NS, 'webm': NS, 'mka': NS, 'mp4': 90_000, 'm4a': 90_000, 'm4b': 90_000, 'm4v': 90_000,
              'mov': 90_000, 'mp3': 1000, 'flac': 1000, 'ogg': 1000, 'ogm': 1000}
# The names used in messages ("... which is what MP3 files keep").
OUTPUT_NAMES = {'mp3': 'MP3', 'flac': 'FLAC', 'ogg': 'Ogg', 'ogm': 'OGM', 'mp4': 'MP4', 'm4a': 'M4A', 'm4b': 'M4B',
                'm4v': 'M4V', 'mov': 'MOV'}


def per_second(output):
    """How many of the output's own time units make one second (see PER_SECOND).

    output: a format name such as 'mp3'. Returns an int. Raises ValueError (D-092) for a name that is not a chapter
    output, so a typo can never silently round to the wrong unit."""
    # A dict lookup; KeyError is turned into the plain ValueError the rest of this module uses.
    try:
        # Return the number of units per second for a known output name.
        return PER_SECOND[output]
    # The output name is not one of the known formats.
    except KeyError:
        # "from None" hides the internal KeyError, which would only confuse the person reading the message.
        raise ValueError(f'"{output}" is not a chapter output format.') from None


def units(nanoseconds, per_sec):
    """Whole units of 1/per_sec second nearest to a time (D-235).

    A time exactly halfway goes to the LATER unit. That is FFmpeg's own rescaling rule, and it guarantees that two
    times at least one unit apart never become equal; Python's round() goes to the even unit, which can merge 1.5 ms
    and 2.5 ms. Integer arithmetic only, so there is no float error. Returns an int."""
    # Floor division of (2*x + 1) by 2 is "round half up" without floats; here x = ns * per_sec / NS, so the whole sum
    # is scaled by 2 * NS to stay in integers.
    return (2 * int(nanoseconds) * int(per_sec) + NS) // (2 * NS)


def saved_time(nanoseconds, output):
    """The time, in whole nanoseconds, that a file of this output holds for a chapter at `nanoseconds` (D-235).

    It is the time rounded to the output's own unit by `units` and turned back into nanoseconds (also halves later).
    The list being edited is never changed by this: only what is shown or written is rounded (D-119 point 4)."""
    # How many units of the format make a second (a Matroska file holds nanoseconds, so nothing is rounded).
    per_sec = per_second(output)
    # Matroska keeps every nanosecond: return the time unchanged.
    if per_sec == NS:
        # Matroska keeps every nanosecond, so the time is returned as a whole number unchanged.
        return int(nanoseconds)
    # Round to whole units, then convert the units back to nanoseconds with the same halves-later rule.
    return (2 * units(nanoseconds, per_sec) * NS + per_sec) // (2 * per_sec)


def places_for(output, always_nine=False):
    """How many decimal places to show a chapter time in for this output (D-235).

    Nine where the file keeps finer than a thousandth of a second (MKV, WebM, MKA and the MP4 family), three for MP3,
    FLAC and Ogg, and nine for every output when the person asked to see exact times (always_nine)."""
    # The nine-place setting wins; otherwise the format's own unit decides.
    return 9 if always_nine or per_second(output) > 1000 else 3


def rounding_summary(times, output):
    """(how many of these times the output changes, the largest change in nanoseconds). times: whole nanoseconds."""
    # How far each time moves when it is rounded for this output (0 when it already sits on a unit).
    changes = [abs(saved_time(time, output) - int(time)) for time in times]
    # Count those that move, and report the biggest move (0 for an empty list).
    return sum(1 for change in changes if change), max(changes, default=0)


def _size_words(nanoseconds):
    """A small time in plain words: milliseconds, microseconds or nanoseconds, whichever reads best."""
    # 0.1 ms and above reads best in milliseconds.
    if nanoseconds >= 100_000:
        # A small time of 0.1 ms or more, shown in milliseconds with one decimal.
        return f'{nanoseconds / 1e6:.1f} ms'
    # 100 ns up to 0.1 ms reads best in microseconds (written out, so the line stays plain ASCII).
    if nanoseconds >= 100:
        # A time from 100 ns up to 0.1 ms, shown in microseconds with one decimal.
        return f'{nanoseconds / 1e3:.1f} microseconds'
    # Anything smaller is shown as it is.
    return f'{nanoseconds} nanoseconds'


def rounding_note(times, output):
    """One plain line saying how many chapter times the output rounds and by how much, or None when it changes none.

    D-235 point 5: rounding is told, not asked (a note, not a loss item; D-056, D-057), as one line for the whole list
    (D-091). The same text is used by the checks pane, the Run Log and the OGM export message."""
    # Matroska rounds nothing, so there is nothing to tell.
    if per_second(output) == NS:
        # Matroska rounds nothing, so there is no note.
        return None
    # How many times move and how far.
    count, largest = rounding_summary(times, output)
    # Nothing moves: no note, so a file whose times are already whole units says nothing.
    if not count:
        # No time moves, so there is no note.
        return None
    # The unit in words: MP3, FLAC, Ogg and OGM keep thousandths; the MP4 family keeps 1/90,000 of a second.
    unit = 'thousandth of a second' if per_second(output) == 1000 else '1/90,000 of a second'
    # One sentence, singular or plural.
    return (f'{count} chapter time{"s are" if count != 1 else " is"} rounded to the nearest {unit}, which is what '
            f'{OUTPUT_NAMES[output]} files keep (largest change {_size_words(largest)}).')


# Format nanoseconds the way Matroska chapter XML wants: hh:mm:ss.nnnnnnnnn (nine decimals, hours padded to two digits). Input: whole nanoseconds. Output: text.
def matroska_time(nanoseconds):
    # Split into whole seconds and leftover nanoseconds.
    seconds, rest = divmod(int(nanoseconds), NS)
    # Hours, minutes, seconds, each padded to two digits, then the nine-digit fraction.
    return f'{seconds // 3600:02d}:{seconds // 60 % 60:02d}:{seconds % 60:02d}.{rest:09d}'


# Convert seconds (a Fraction or number) to whole nanoseconds. round() sends exact halves to the even number; Fraction avoids float error before that.
def seconds_to_ns(value):
    """Whole nanoseconds from a Fraction or number of seconds, to the nearest."""
    # Multiply by 1,000,000,000 exactly, then round to the nearest whole number.
    return round(Fraction(value) * NS)


# Matroska chapter XML: the file format is defined in RFC 9559, https://www.rfc-editor.org/rfc/rfc9559.html and read by mkvextract.
# ---------------------------------------------------------------- reading and writing Matroska chapter XML

# The stripped text of a child element, or a default when the child is missing. Input: an XML element, a tag name and the default.
def _text(element, tag, default=''):
    # find returns the first child with that tag, or None.
    found = element.find(tag)
    # A child with no text counts as empty; strip removes surrounding spaces and line breaks.
    return (found.text or '').strip() if found is not None else default


# Read a 0/1 flag child. Output: True or False, or the default when the child is missing. Raises ValueError for any other text, in plain words.
def _flag(element, tag, default):
    # The child element, or None.
    found = element.find(tag)
    # A missing flag takes the default.
    if found is None:
        # Return it.
        return default
    # The flag text.
    text = (found.text or '').strip()
    # Only '0' and '1' are allowed by the Matroska format.
    if text not in ('0', '1'):
        # Refuse, showing at most 20 characters.
        raise ValueError(f'{tag} must be 0 or 1, not "{text[:20]}".')
    # '1' is true, '0' is false.
    return text == '1'


# Read a whole-number child (up to `limit`, 64 bits by default). Output: an int, or None when the child is missing. Raises ValueError for text that is not a whole number or is too big.
def _number(element, tag, limit=2 ** 64 - 1):
    # The child element.
    found = element.find(tag)
    # Missing means no value.
    if found is None:
        # Return None.
        return None
    # The number's text.
    text = (found.text or '').strip()
    # isdigit is false for empty text, a sign or a decimal point; the limit stops numbers a 64-bit field cannot hold.
    if not text.isdigit() or int(text) > limit:
        # Refuse, in plain words.
        raise ValueError(f'{tag} must be a whole number, not "{text[:20]}".')
    # Return the number.
    return int(text)


# Write an XML element back out as text (so it can be kept as `extra` and parsed again later).
def _xml(element):
    # encoding='unicode' returns a str instead of bytes.
    return ElementTree.tostring(element, encoding='unicode')


# Read every name entry under a parent (ChapterDisplay or EditionDisplay). Inputs: the XML element, the child tag for the text, the wrapper tag, and the language code to use when none is given. Output: a list of {'name', 'language'} dictionaries, with 'country' when the file has one. Never raises (a missing field is just empty).
def _names(parent, string_tag, wrapper, default_code='und'):
    # The names found.
    names = []
    # Each wrapper element is one name in one language.
    for display in parent.findall(wrapper):
        # Prefer the BCP 47 tag (ChapLanguageIETF or EditionLanguageIETF); otherwise convert the old three-letter ChapterLanguage code, using the default when it is missing.
        language = (_text(display, 'ChapLanguageIETF') or _text(display, 'EditionLanguageIETF')
                    or tag_from_iso(_text(display, 'ChapterLanguage', default_code)))
        # A name entry with its language in standard capitalisation.
        entry = {'name': _text(display, string_tag), 'language': case_tag(language)}
        # ChapterCountry is an older region field that WebM and some files keep.
        if display.find('ChapterCountry') is not None:
            # Keep it with the name, so it survives a round trip.
            entry['country'] = _text(display, 'ChapterCountry')
        # Add the entry to the list.
        names.append(entry)
    # Return all of them.
    return names


# Read one ChapterAtom (one chapter and, recursively, its sub-chapters) into a dictionary. Inputs: the XML element, its depth, a one-item list used as a shared counter, and the default language code. Raises ValueError when it nests too deeply, there are too many chapters, the start time is missing, or a segment UID is not hexadecimal.
def _read_atom(element, depth, counter, default_code='und'):
    # Allow a little more than the highest level a save will write.
    if depth > MAX_DEPTH + 8:
        # Refuse in plain words.
        raise ValueError('The chapters are nested too deeply.')
    # Count this chapter in the shared counter (a list, so every level shares one number).
    counter[0] += 1
    # Refuse a file with too many chapters.
    if counter[0] > MAX_CHAPTERS:
        # Say so.
        raise ValueError('There are too many chapters.')
    # A chapter must have a start time.
    if element.find('ChapterTimeStart') is None:
        # Refuse.
        raise ValueError('A chapter has no start time.')
    # The optional end time element.
    end = element.find('ChapterTimeEnd')
    # The optional segment UID, a hexadecimal identifier of another file's segment.
    segment = _text(element, 'ChapterSegmentUID')
    # It must be hexadecimal bytes, optionally separated by single spaces.
    if segment and not re.fullmatch(r'(?:[0-9a-fA-F]{2}[ ]?)+', segment):
        # Refuse.
        raise ValueError('A chapter segment UID is not hexadecimal.')
    # Build the chapter dictionary. UID 0 means none.
    return {'uid': _number(element, 'ChapterUID') or 0,
            # The start time in nanoseconds.
            'start': parse_time(_text(element, 'ChapterTimeStart')),
            # The end time, only when the element exists and has text.
            'end': parse_time(end.text) if end is not None and (end.text or '').strip() else None,
            # Flags, with Matroska's defaults (not hidden, enabled).
            'hidden': _flag(element, 'ChapterFlagHidden', False),
            'enabled': _flag(element, 'ChapterFlagEnabled', True),
            # The names, from the ChapterDisplay entries.
            'names': _names(element, 'ChapterString', 'ChapterDisplay', default_code),
            # The segment UID without spaces, lower case, or None.
            'segmentUid': segment.replace(' ', '').casefold() or None,
            # The optional segment edition UID.
            'segmentEditionUid': _number(element, 'ChapterSegmentEditionUID'),
            # Any child element the model has no field for is kept as XML text.
            'extra': [_xml(child) for child in element if child.tag not in KNOWN_ATOM],
            # The sub-chapters, read the same way one level down.
            'children': [_read_atom(child, depth + 1, counter, default_code) for child in element.findall('ChapterAtom')]}


# Whether a set must stay read-only and be written back byte for byte (D-119, D-238).
# Only a segment link, a chapter track or a chapter command makes a set read-only. A same-file ordered set (the
# ordered flag alone) is editable: its stored order is its play order and the editor never sorts it.
# True when a chapter set is a playlist (ordered, or holding segment links, track filters or commands). Such sets are read-only.
def _is_playlist(element):
    # Any of the four tags anywhere inside the set (the tags of a link, a track or a command) means read-only.
    return any(next(element.iter(tag), None) is not None for tag in PLAYLIST_TAGS)


# Parse Matroska chapter XML into a document. Described in the docstring. Raises ValueError for oversize or unreadable XML, an unreadable text encoding, a wrong root element or bad values.
def from_matroska_xml(data, origin='mkv'):
    """A document from Matroska chapter XML (bytes or text, or an Element). Empty input is an empty document."""
    # Bytes or text: parse them; otherwise `data` is already an XML element.
    if isinstance(data, (bytes, str)):
        # Text becomes UTF-8 bytes.
        text = data.encode('utf-8') if isinstance(data, str) else data
        # Drop a UTF-8 byte-order mark and surrounding blank space.
        text = text.removeprefix(b'\xef\xbb\xbf').strip()
        # Refuse an oversize file.
        if len(text) > MAX_TEXT:
            # Say so.
            raise ValueError('The chapter file is too large.')
        # Empty input is an empty document.
        if not text:
            # Return it.
            return {'origin': origin, 'editions': []}
        # Parsing may fail.
        try:
            # safe_xml.fromstring parses without allowing entity tricks.
            root = safe_xml.fromstring(text)
        # Badly formed XML.
        except ElementTree.ParseError as error:
            # Show the parser's message in plain words; 'from None' hides the technical traceback.
            raise ValueError(f'The chapter XML cannot be read: {error}.') from None
        # A text encoding Python does not know, or bytes that do not decode.
        except (LookupError, UnicodeError):
            # Say so.
            raise ValueError('The chapter XML states a text encoding that cannot be read.') from None
    # `data` was already an element.
    else:
        # Use it as the root.
        root = data
    # No root: empty document.
    if root is None:
        # Return it.
        return {'origin': origin, 'editions': []}
    # The root must be the Chapters element.
    if root.tag != 'Chapters':
        # Refuse.
        raise ValueError('This XML is not a Matroska chapter file (its first element is not Chapters).')
    # The shared chapter counter (a list so every level can add to it), and the sets found.
    counter, editions = [0], []
    # Each set (EditionEntry) in the file.
    for element in root.findall('EditionEntry'):
        # The set's own fields: UID, flags and names. Matroska defaults are 'not default', 'not hidden', 'not ordered'.
        edition = {'uid': _number(element, 'EditionUID') or 0, 'default': _flag(element, 'EditionFlagDefault', False),
                   'hidden': _flag(element, 'EditionFlagHidden', False),
                   'ordered': _flag(element, 'EditionFlagOrdered', False),
                   'names': _names(element, 'EditionString', 'EditionDisplay'),
                   # Fields for read-only sets, and the set's unknown children kept as XML.
                   'readOnly': False, 'readOnlyReason': None, 'raw': None,
                   'extra': [_xml(child) for child in element if child.tag not in KNOWN_EDITION]}
        # A playlist set cannot be edited.
        if _is_playlist(element):
            # Mark it read-only and keep its XML exactly as read, so it can be written back unchanged.
            edition.update(readOnly=True, readOnlyReason=READ_ONLY_REASON, raw=_xml(element))
        # Read the chapters. WebM names use the old three-letter default 'eng' when none is given; other files use 'und' (undetermined).
        edition['chapters'] = [_read_atom(child, 1, counter, 'eng' if origin == 'webm' else 'und')
                               for child in element.findall('ChapterAtom')]
        # Add the set.
        editions.append(edition)
    # Return the document.
    return {'origin': origin, 'editions': editions}


# Add a child element with text under a parent and return it. Input: parent, tag and a value (turned into text).
def _add(parent, tag, value):
    # Create the child.
    child = ElementTree.SubElement(parent, tag)
    # Set its text.
    child.text = str(value)
    # Return it, so the caller can add things to it.
    return child


# Write names as XML. Inputs: the parent, the names, the wrapper tag, the text tag and which language style to write: ChapterLanguage (three-letter code plus BCP 47) or only EditionLanguageIETF.
def _write_names(parent, names, wrapper, string_tag, language_tag):
    # Each name.
    for entry in names:
        # A wrapper element for one name.
        display = ElementTree.SubElement(parent, wrapper)
        # The text itself.
        _add(display, string_tag, entry['name'])
        # The tag in standard form, 'und' when absent.
        language = case_tag(entry.get('language') or 'und')
        # Chapter names carry both the old code and the new tag.
        if language_tag == 'ChapterLanguage':
            # The old ISO 639-2 three-letter code (bibliographic form).
            _add(display, 'ChapterLanguage', iso_639_2(language))
            # The full BCP 47 tag, which newer players read.
            _add(display, 'ChapLanguageIETF', language)
            # Keep an old region field when the name has one.
            if entry.get('country'):
                # Write it.
                _add(display, 'ChapterCountry', entry['country'])
        # Edition names carry only the BCP 47 tag.
        else:
            # Write it.
            _add(display, 'EditionLanguageIETF', language)


# Write one chapter and its sub-chapters as XML under a parent element (recursion). Optional fields are written only when they have a value.
def _write_atom(parent, chapter):
    # Create the ChapterAtom element.
    atom = ElementTree.SubElement(parent, 'ChapterAtom')
    # UID 0 means none, so it is not written.
    if chapter.get('uid'):
        # Write it.
        _add(atom, 'ChapterUID', chapter['uid'])
    # The start time is always written.
    _add(atom, 'ChapterTimeStart', matroska_time(chapter['start']))
    # An end time exists only when the chapter states one.
    if chapter.get('end') is not None:
        # Write it in Matroska's format.
        _add(atom, 'ChapterTimeEnd', matroska_time(chapter['end']))
    # Hidden is 0 by default, so only write it when set.
    if chapter.get('hidden'):
        # Write 1.
        _add(atom, 'ChapterFlagHidden', 1)
    # Enabled is 1 by default, so write only 'not enabled'.
    if not chapter.get('enabled', True):
        # Write 0.
        _add(atom, 'ChapterFlagEnabled', 0)
    # Link to another segment, when present.
    if chapter.get('segmentUid'):
        # Write it.
        _add(atom, 'ChapterSegmentUID', chapter['segmentUid'])
    # Edition of that other segment, when present.
    if chapter.get('segmentEditionUid') is not None:
        # Write it.
        _add(atom, 'ChapterSegmentEditionUID', chapter['segmentEditionUid'])
    # Write the names.
    _write_names(atom, chapter.get('names', []), 'ChapterDisplay', 'ChapterString', 'ChapterLanguage')
    # Unknown XML elements kept from reading.
    for extra in chapter.get('extra', []):
        # Parse each back into an element and add it.
        atom.append(safe_xml.fromstring(extra))
    # Sub-chapters.
    for child in chapter.get('children', []):
        # Write each one level down.
        _write_atom(atom, child)


# Build the chapter XML for a document. Output: the Chapters element (an Element, not text). Read-only sets are copied from their stored XML.
def to_matroska_xml(document):
    """The Matroska chapter XML (an Element) for a document. Read-only sets are written exactly as read. Exactly one
    editable set is the default (the first marked one, else the first), unless a read-only one is marked default."""
    # Create the root.
    root = ElementTree.Element('Chapters')
    # The chapter sets.
    editions = document['editions']
    # A read-only set is written as it was, with its own default flag. When it is the default, no other set is.
    fixed_default = any(e.get('readOnly') and e.get('raw') and e.get('default') for e in editions)
    # Pick the one editable set to mark as default: none when a read-only set already holds the flag, else the first editable set marked default, else the first editable set, else None. (The inner next(...) is the fallback value of the outer next(...).)
    marked = None if fixed_default else next((e for e in editions if e.get('default') and not e.get('readOnly')),
                                             next((e for e in editions if not e.get('readOnly')), None))
    # Go through the sets in order.
    for edition in editions:
        # A read-only set with stored XML is written as it was.
        if edition.get('readOnly') and edition.get('raw'):
            # Add the stored XML.
            root.append(safe_xml.fromstring(edition['raw']))
            # Go to the next set.
            continue
        # Create the EditionEntry element.
        element = ElementTree.SubElement(root, 'EditionEntry')
        # UID 0 means none, so it is not written.
        if edition.get('uid'):
            # Write it.
            _add(element, 'EditionUID', edition['uid'])
        # The hidden flag, always written as 0 or 1.
        _add(element, 'EditionFlagHidden', int(bool(edition.get('hidden'))))
        # The default flag: 1 only for the one chosen set above (the identity test `is` compares the object, not equal contents).
        _add(element, 'EditionFlagDefault', int(edition is marked))
        # Ordered is false by default.
        if edition.get('ordered'):
            # Write 1.
            _add(element, 'EditionFlagOrdered', 1)
        # The set's names.
        _write_names(element, edition.get('names', []), 'EditionDisplay', 'EditionString', 'EditionLanguageIETF')
        # Its unknown XML.
        for extra in edition.get('extra', []):
            # Parse each back into an element.
            element.append(safe_xml.fromstring(extra))
        # The chapters.
        for chapter in edition['chapters']:
            # Write each.
            _write_atom(element, chapter)
    # Return the element.
    return root


# The Matroska chapter XML of a document as text, indented where Python supports it (ElementTree.indent exists from Python 3.9).
def matroska_xml_text(document):
    # Build the element tree.
    root = to_matroska_xml(document)
    # Indent for people to read when the function exists. The conditional expression is evaluated only for its effect on `root`.
    ElementTree.indent(root) if hasattr(ElementTree, 'indent') else None
    # Turn into text.
    return ElementTree.tostring(root, encoding='unicode')


# ---------------------------------------------------------------- walking and editing the model

# Walk a chapter list depth first, parents before children. Output: a generator of (path of positions, chapter, the sibling list).
def walk(chapters, path=()):
    """(path of positions, chapter, siblings) for every chapter, parents first."""
    # Each chapter with its position.
    for position, chapter in enumerate(chapters):
        # Give this chapter, its path (a tuple of positions) and its sibling list.
        yield (*path, position), chapter, chapters
        # yield from hands on everything the recursive call yields (the sub-chapters), extending the path.
        yield from walk(chapter.get('children', []), (*path, position))


# Every chapter of every set, as (set number, path, chapter, siblings). A generator.
def every_chapter(document):
    # Each set with its number.
    for number, edition in enumerate(document['editions']):
        # Walk its chapters.
        for path, chapter, siblings in walk(edition['chapters']):
            # Yield with the set number first.
            yield number, path, chapter, siblings


# The number of chapters in the whole document (all sets, all levels).
def count_chapters(document):
    # Count each one; a generator expression with sum.
    return sum(1 for _ in every_chapter(document))


def used_uids(document, tag_targets=()):
    """Every UID the document uses, plus the UIDs that tags in the file point at (`tag_targets`, F4 of #392, D-240).

    A new UID must avoid the tag targets too: a chapter or edition that was given a UID some tag already points at
    would silently pick that tag up. `tag_targets` is any iterable of whole numbers (see `tag_target_uids`); zero
    and missing values are ignored, as they are for the document's own UIDs."""
    # UIDs of the editions themselves (a missing one reads as None and is dropped below).
    # The sets' UIDs.
    uids = {edition.get('uid') for edition in document['editions']}
    # UIDs of every chapter at every depth.
    # Add the chapters' (*_ , chapter, _ unpacking takes only the chapter).
    uids.update(chapter.get('uid') for *_, chapter, _ in every_chapter(document))
    # UIDs that tags aim at; whole numbers only, so a stray text value cannot join the set.
    uids.update(uid for uid in tag_targets if isinstance(uid, int) and not isinstance(uid, bool))
    # Zero means "none yet" and is never a used UID.
    # Drop 0 and None.
    return {uid for uid in uids if uid}


def tag_target_uids(tags_xml):
    """The chapter and edition UIDs that tags point at, from the XML `mkvextract <file> tags -` prints (a set of ints).

    Reads only the chapter and edition targets inside each `Targets` element. mkvextract writes them as `ChapterUID`
    and `EditionUID` (measured with MKVToolNix 104.0); the longer EBML names `TagChapterUID` and `TagEditionUID` are
    accepted as well. Every other element is ignored. Empty or unreadable input gives an empty set, because a file
    with no tags (or tags this reader cannot parse) has nothing to avoid. Reads the XML only through safe_xml (D-092)."""
    # Bytes or text; empty input means no tags.
    if not tags_xml or not str(tags_xml).strip():
        # Nothing to avoid.
        return set()
    # Text is turned into bytes the XML parser accepts.
    data = tags_xml.encode('utf-8') if isinstance(tags_xml, str) else tags_xml
    # A tags file that cannot be parsed is treated as having no targets rather than failing a save.
    try:
        # safe_xml refuses entity tricks; a byte-order mark at the start (mkvextract writes one) is removed first.
        root = safe_xml.fromstring(data.removeprefix(b'\xef\xbb\xbf').strip())
    # The tags could not be parsed.
    except (ElementTree.ParseError, LookupError, UnicodeError, ValueError):
        # Nothing readable, nothing to avoid.
        return set()
    # The targets found.
    found = set()
    # Each Targets element lists what one tag applies to.
    for targets in root.iter('Targets'):
        # Look at its direct children only.
        for element in targets:
            # Compare the plain tag name (these files have no namespaces).
            if element.tag in ('ChapterUID', 'EditionUID', 'TagChapterUID', 'TagEditionUID'):
                # Only a whole decimal number is a UID.
                text = (element.text or '').strip()
                # isdigit() is True for text such as '12'; the range test keeps it a valid 64-bit UID.
                if text.isdigit() and 0 < int(text) < 2 ** 64:
                    # Remember it.
                    found.add(int(text))
    # The set of UIDs a new chapter or edition must not take.
    return found


# Make a new random 64-bit UID that is not in use, and add it to the set. `rng` lets tests pass a repeatable generator.
def new_uid(used, rng=None):
    """A random non-zero 64-bit UID that is not in used (and adds it)."""
    # The system's secure random source unless one was given.
    rng = rng or random.SystemRandom()
    # Try until one fits.
    while True:
        # Take 64 random bits.
        uid = rng.getrandbits(64)
        # Zero means none, so it is not allowed, and it must be new.
        if uid and uid not in used:
            # Mark it used.
            used.add(uid)
            # Return it.
            return uid


def fill_uids(document, rng=None, tag_targets=()):
    """Give a UID to every edition and chapter that has none; keep every existing one.

    `tag_targets` (see `used_uids`) are UIDs the new ones must also avoid."""
    # Every UID already taken, including the ones tags point at (F4 of #392).
    used = used_uids(document, tag_targets)
    # Each set.
    for edition in document['editions']:
        # Keep it, or make a new one when it is 0 or missing.
        edition['uid'] = edition.get('uid') or new_uid(used, rng)
    # Each chapter.
    for *_, chapter, _ in every_chapter(document):
        # Same rule.
        chapter['uid'] = chapter.get('uid') or new_uid(used, rng)
    # Return the document.
    return document


# Make a chapter dictionary with every field the model has. Inputs: start (nanoseconds), names, UID (0 for none), end (None for none).
def new_chapter(start, names=None, uid=0, end=None):
    # The fields, with Matroska's defaults: not hidden, enabled.
    return {'uid': uid, 'start': int(start), 'end': end, 'hidden': False, 'enabled': True,
            # Names default to an empty list; no segment links; no extra XML or children.
            'names': names or [], 'segmentUid': None, 'segmentEditionUid': None, 'extra': [], 'children': []}


# Make a chapter set dictionary with every field the model has.
def new_edition(chapters=None, default=False, uid=0):
    # The fields, with Matroska's defaults: not hidden, not ordered, editable.
    return {'uid': uid, 'default': default, 'hidden': False, 'ordered': False, 'names': [], 'readOnly': False,
            'readOnlyReason': None, 'raw': None, 'extra': [], 'chapters': chapters or []}


# Sort a list of chapters by start time, and each sub-list the same way. Changes the list in place. Python's sort is stable, so equal starts keep their order.
def sort_chapters(chapters):
    """Time order within every parent, recursively (stable, so equal starts keep their order)."""
    # Sort this list.
    chapters.sort(key=lambda chapter: chapter['start'])
    # Each chapter.
    for chapter in chapters:
        # Sort its children.
        sort_chapters(chapter.get('children', []))


# Copy a chapter or set with all its descendants and give everything new UIDs (so none repeats). Input: the item and the set of UIDs in use (which grows).
def duplicate(item, used):
    """A deep copy of an edition or chapter, with new UIDs everywhere."""
    # A deep copy shares nothing with the original.
    clone = copy.deepcopy(item)
    # The copy's own UID.
    clone['uid'] = new_uid(used)
    # For a set, renew every chapter.
    for child in clone.get('chapters', []) or []:
        # Renew it.
        _renew(child, used)
    # For a chapter, renew its sub-chapters.
    for child in clone.get('children', []) or []:
        # Renew it.
        _renew(child, used)
    # Return the copy.
    return clone


# Give a chapter and all its sub-chapters new UIDs.
def _renew(chapter, used):
    # This chapter.
    chapter['uid'] = new_uid(used)
    # Its sub-chapters.
    for child in chapter.get('children', []):
        # Same.
        _renew(child, used)


# The largest chapter time allowed, about 4.6 x 10^18 ns: far past any file, and small enough for every reader to hold.
LARGEST_TIME = 2 ** 62   # nanoseconds: far past any file, and a whole number every reader of the chapters can hold


# Refuse a time or offset that is larger than LARGEST_TIME. Returns the value when it is fine. Raises ValueError in plain words.
def _within(value):
    # Compare its size without regard to sign.
    if abs(value) > LARGEST_TIME:
        # Say so; nothing has been changed when this is raised from shift or stretch checks the value first.
        raise ValueError('That change would make a chapter time larger than any file can have. Nothing was changed.')
    # Return the value.
    return value


# Move every chapter time in a list (and sub-lists) by an offset in nanoseconds. Raises ValueError if any time would go beyond LARGEST_TIME; times already changed stay changed in that case.
def shift_times(chapters, offset):
    # Refuse an absurd offset up front.
    _within(offset)
    # Each chapter at every level.
    for _, chapter, _ in walk(chapters):
        # Shift the start (and check it).
        chapter['start'] = _within(chapter['start'] + offset)
        # Chapters with no end have nothing more to shift.
        if chapter.get('end') is not None:
            # Shift the end.
            chapter['end'] = _within(chapter['end'] + offset)


# Multiply every chapter time by a factor, to correct a speed difference. Raises ValueError for a factor of zero or less, or when any time grows beyond LARGEST_TIME.
def stretch_times(chapters, factor):
    # Exact fraction, so '25/24' is not rounded.
    factor = Fraction(factor)
    # Only positive factors make sense.
    if factor <= 0:
        # Refuse.
        raise ValueError('The factor must be more than zero.')
    # Each chapter at every level.
    for _, chapter, _ in walk(chapters):
        # Scale the start, round to a whole nanosecond and check the size.
        chapter['start'] = _within(round(chapter['start'] * factor))
        # No end to scale.
        if chapter.get('end') is not None:
            # Same for the end.
            chapter['end'] = _within(round(chapter['end'] * factor))


# Give every name in a list of chapters (and sub-lists) one language. Raises ValueError for an invalid tag. Changes the list in place.
def set_language(chapters, language):
    # Refuse an invalid tag.
    if not valid_language(language):
        # Say so.
        raise ValueError(f'"{language}" is not a language in the list.')
    # Each chapter at every level.
    for _, chapter, _ in walk(chapters):
        # Each of its names.
        for name in chapter['names']:
            # Set the tag.
            name['language'] = language


# Rename every chapter of one list by a pattern. {n}, {nn} and {nnn} stand for the number with no padding, two digits and three digits. A chapter with no name gets one in 'und'. Sub-chapters are not renamed.
def renumber(chapters, pattern, first=1):
    """Name every chapter of one list by a pattern with {n} (position) in its first name's language."""
    # Number from `first`.
    for number, chapter in enumerate(chapters, first):
        # Fill in the number in each of its three forms.
        text = pattern.replace('{n}', str(number)).replace('{nn}', f'{number:02d}').replace('{nnn}', f'{number:03d}')
        # Chapter already has a name.
        if chapter['names']:
            # Replace the first name (keeping its language).
            chapter['names'][0]['name'] = text
        # No names yet.
        else:
            # Add one with an undetermined language.
            chapter['names'].append({'name': text, 'language': 'und'})


# Add sub-chapters (see the docstring). Raises ValueError for a parent without an end, a step and parts both given or both missing, or a step that makes none or more than 10,000.
def generate_sub_chapters(parent, step=None, parts=None, pattern='Chapter {n}', language='und', used=None,
                          frame_times_ns=None):
    """Add sub-chapters inside parent at a regular step (nanoseconds) or as a count of equal parts. The parent needs
    an end. Replaces nothing; existing children stay and the list is put in time order. With `frame_times_ns` (the
    sorted picture times in nanoseconds) each new start and end goes to the nearest picture, the earlier on a tie (#426,
    D-267), except an end at the parent's own end; without it times are rounded to whole nanoseconds."""
    # The parent needs a usable end.
    if parent.get('end') is None or parent['end'] <= parent['start']:
        # Refuse in plain words.
        raise ValueError('The chapter needs an end time after its start before sub-chapters can be generated.')
    # Length of the parent in nanoseconds.
    length = parent['end'] - parent['start']
    # Exactly one of step and parts: bool(...) turns each into true or false, and they must differ.
    if bool(step) == bool(parts):
        # Refuse.
        raise ValueError('Give either a step or a number of parts.')
    # Step from the parts (an exact fraction), or the given step.
    step = Fraction(length, parts) if parts else Fraction(step)
    # Zero or negative steps loop for ever; too many would flood the editor.
    if step <= 0 or length / step > 10_000:
        # Refuse.
        raise ValueError('That step would make no sub-chapters, or more than 10 000.')
    # With picture times a step shorter than the shortest gap between two pictures would give starts on the same picture.
    if frame_times_ns and len(frame_times_ns) > 1:
        # The shortest positive gap between neighbouring pictures, in nanoseconds.
        period = min((b - a for a, b in zip(frame_times_ns, frame_times_ns[1:]) if b > a), default=None)
        # Refuse a step shorter than that, saying how long a picture lasts.
        if period is not None and step < period:
            # Plain words with the picture length in milliseconds.
            raise ValueError(f'That step is shorter than one picture ({period / 1_000_000:g} ms), so several '
                             'sub-chapters would start on the same picture. Use a longer step or fewer parts.')
    # A set of used UIDs, so new chapters get new ones.
    used = used if used is not None else set()
    # First try with picture snapping (when picture times were given); a result that is not valid falls back to rounded times.
    notice = None
    # The planned (start, end, number) rows.
    rows = _planned_sub_chapters(parent, step, frame_times_ns)
    # Snapped rows must be valid: every start before its end, starts strictly rising, all inside the parent.
    if frame_times_ns and not _rows_are_valid(rows, parent):
        # Redo the whole run with plain rounded times and tell the caller.
        rows = _planned_sub_chapters(parent, step, None)
        # The words the app shows.
        notice = ('The pictures of the media file did not fit these sub-chapters (uneven picture spacing, or the chapter '
                  'starts or ends off the pictures), so the sub-chapter times were rounded instead.')
    # Add every planned sub-chapter.
    for start_ns, end_ns, number in rows:
        # Fill in the name pattern.
        text = pattern.replace('{n}', str(number)).replace('{nn}', f'{number:02d}').replace('{nnn}', f'{number:03d}')
        # Add the sub-chapter.
        parent['children'].append(new_chapter(start_ns, [{'name': text, 'language': language}],
                                              new_uid(used), end_ns))
    # Put all children in time order, including any that were there before.
    sort_chapters(parent['children'])
    # None when nothing was skipped, else the plain-words notice.
    return notice


# The (start, end, number) of every sub-chapter of a parent at a step (a Fraction), snapped to pictures when frame_times_ns is given, else rounded. Does not check the result.
def _planned_sub_chapters(parent, step, frame_times_ns):
    # The rows made so far.
    rows = []
    # The first chapter's number and start (exact, so no drift builds up).
    number, at = 1, Fraction(parent['start'])
    # Until the parent's end.
    while at < parent['end']:
        # The chapter ends one step later, or at the parent's end if that is sooner.
        end = min(Fraction(parent['end']), at + step)
        # The start and end as whole nanoseconds.
        start_ns, end_ns = round(at), round(end)
        # With picture times: put the start, and an end inside the parent, on the nearest picture.
        if frame_times_ns:
            # The start goes to the nearest picture.
            start_ns = snap_to_frame(frame_times_ns, start_ns)
            # A start must not fall before its parent: take the first picture at or after the parent's start instead.
            if start_ns < parent['start']:
                # The first picture not before the parent's start; none left means the parent's own start is kept.
                later = bisect.bisect_left(frame_times_ns, parent['start'])
                start_ns = frame_times_ns[later] if later < len(frame_times_ns) else parent['start']
            # The last chapter keeps the parent's own end; the others end where the next one starts, never past the parent's end.
            end_ns = end_ns if end >= parent['end'] else min(snap_to_frame(frame_times_ns, end_ns), parent['end'])
        # Keep the row.
        rows.append((start_ns, end_ns, number))
        # Next number and start.
        number, at = number + 1, at + step
    # All rows.
    return rows


# True when every row starts before it ends, the starts strictly rise, and all lie inside the parent.
def _rows_are_valid(rows, parent):
    # The previous start, to catch repeats and going backwards.
    previous = None
    # Look at each row.
    for start_ns, end_ns, _number in rows:
        # An empty or backwards chapter, or one outside the parent, is not valid.
        if start_ns >= end_ns or start_ns < parent['start'] or end_ns > parent['end']:
            # Not valid.
            return False
        # A start that does not rise is not valid.
        if previous is not None and start_ns <= previous:
            # Not valid.
            return False
        # Remember it.
        previous = start_ns
    # All fine.
    return True


# ---------------------------------------------------------------- exact times from frames

# Convert a picture number into a time. Inputs: the pictures' presentation times (Fractions of a second) and a picture number counted from 0 in display order. Output: whole nanoseconds. Raises ValueError (plain words) when the number is not a whole number or is past the last picture.
def frame_time(presentation_times, frame):
    """Nanoseconds of picture number `frame` (from 0, in display order), from the file's own presentation times
    (Fractions of a second). The times are sorted here, so B-frame order does not matter. ValueError when the
    picture does not exist."""
    # Sort here so the caller may pass the packet order; files with B-frames store pictures in decode order, which is not display order.
    times = sorted(presentation_times)
    # bool is a kind of int in Python, so it is refused explicitly; the number must be inside 0 .. len-1.
    if not isinstance(frame, int) or isinstance(frame, bool) or not 0 <= frame < len(times):
        # Say how many pictures the file has, so the person can pick a valid one.
        raise ValueError(f'The file has no picture number {frame}. It has {len(times)} pictures.')
    # Convert the chosen time from exact seconds to whole nanoseconds.
    return seconds_to_ns(times[frame])


# Turn times the app wrote as {'frame': N} or {'ms': T} into whole nanoseconds, in place. `frames` converts a picture number (None for a file without pictures). Raises ValueError for a frame time when there are no pictures, for a bad millisecond value, or for any time that is not a whole number of nanoseconds.
def resolve_times(document, frames=None):
    """Turn any time written as {'frame': N} or {'ms': T} into whole nanoseconds. `frames` is a function from a
    picture number to nanoseconds (None for a file without pictures, which then refuses frame numbers)."""
    # Visit every chapter of every set.
    for *_, chapter, _ in every_chapter(document):
        # Both the start and the end may be written in a special form.
        for key in ('start', 'end'):
            # The value as the app sent it (None when a chapter has no end).
            value = chapter.get(key)
            # A dictionary marks the special forms; plain whole numbers are left alone.
            if isinstance(value, dict):
                # A picture number.
                if 'frame' in value:
                    # Without a picture-time function the file has no pictures.
                    if frames is None:
                        # Refuse in plain words.
                        raise ValueError('This file has no pictures, so a time cannot be given as a picture number.')
                    # Look the time up from the picture number (the function checks the range).
                    chapter[key] = frames(value['frame'])
                # A time in milliseconds: a real number, not a bool, under 1e12, and equal to itself (a NaN is the only number that is not, so this rejects NaN; abs(...) < 1e12 also rejects infinity).
                elif ('ms' in value and isinstance(value['ms'], (int, float)) and not isinstance(value['ms'], bool)
                      and abs(value['ms']) < 1e12 and value['ms'] == value['ms']):   # not NaN, Infinity or absurd
                    # Convert exactly: Fraction avoids float error, and 1,000,000 ns make one millisecond.
                    chapter[key] = round(Fraction(value['ms']) * 1_000_000)
                # A dictionary that is neither form.
                else:
                    # Refuse in plain words.
                    raise ValueError('A chapter time must be nanoseconds, {"frame": N} or {"ms": T}.')
            # A time that is not a dictionary must be None (no end) or a whole number that is not a bool.
            elif value is not None and (not isinstance(value, int) or isinstance(value, bool)):
                # Refuse in plain words.
                raise ValueError('A chapter time must be a whole number of nanoseconds.')
    # Hand the same document back for chaining.
    return document


# The time when a picture stops being shown: the next picture's time, or `duration` for the last one. Inputs: picture times (Fractions of a second), the picture number and the file's duration in nanoseconds (None if unknown).
def end_of_frame(frame_times, frame, duration=None):
    """The time at which picture number `frame` stops being shown: the next picture's time, or the file's end."""
    # Sort, so picture numbers match display order.
    times = sorted(frame_times)
    # Is there a picture after this one.
    if frame + 1 < len(times):
        # Its time is where this one ends.
        return seconds_to_ns(times[frame + 1])
    # The last picture ends with the file (or None when the duration is unknown).
    return duration


# The nearest picture time to a time (both in nanoseconds). The earlier time wins a tie. Returns the time itself when there are no pictures.
def snap_to_frame(frame_times_ns, time):
    """The nearest picture time to a time (the earlier one when two are equally near). Binary search (#427)."""
    # No pictures: the time itself.
    if not frame_times_ns:
        # Unchanged.
        return time
    # The first position whose time is not before the wanted time (the list is in time order).
    at = bisect.bisect_left(frame_times_ns, time)
    # Past the last picture: the last one is nearest.
    if at == len(frame_times_ns):
        # The last picture time.
        return frame_times_ns[-1]
    # Before or at the first picture, or exactly on one: that picture is nearest.
    if at == 0 or frame_times_ns[at] == time:
        # The picture at that position.
        return frame_times_ns[at]
    # Between two pictures: the earlier one wins a tie (the later must be strictly nearer).
    before, after = frame_times_ns[at - 1], frame_times_ns[at]
    # Compare the two gaps.
    return after if after - time < time - before else before


# The checks (section 6.5 of docs/plans/chapter-editor-and-release-items.md): the problems that block a save (errors) or only warn.
# ---------------------------------------------------------------- checks (section 6.5)

# Build one problem record for the app. Inputs: level ('error' blocks Save, 'warning' does not), a short code, the message, the chapter's path of positions, the fix the editor can offer and the set number. Output: a dictionary.
def _problem(level, code, message, path=None, fix=None, edition=None):
    # list(path or []) copies the path, so the record does not share a list with the document.
    return {'level': level, 'code': code, 'message': message, 'edition': edition, 'path': list(path or []),
            'fix': fix}


# Name a chapter for messages: 'Chapter 2.1 "Intro"'. Inputs: the chapter and its path of positions (counted from 0).
def _label(chapter, path):
    # The first name that has text, else ''.
    name = next((entry['name'] for entry in chapter.get('names', []) if entry.get('name')), '')
    # Positions are shown counting from 1, joined with dots (2.1 is the first sub-chapter of the second chapter).
    where = '.'.join(str(number + 1) for number in path)
    # Add the name in quotes when there is one.
    return f'Chapter {where}' + (f' "{name}"' if name else '')


# True when a text holds a control character (category Cc, except a tab) or a line or paragraph break (Zl, Zp), which would break the file formats. Input: the text.
def _has_bad_character(text):
    # Any one such character is enough.
    return any((unicodedata.category(c) == 'Cc' and c != '\t') or unicodedata.category(c) in ('Zl', 'Zp') for c in text)


def check(document, output='mkv', duration=None, frame_ns=None, frame_times=None):
    """The problems that block or warn before a save. Errors block Save, warnings do not.

    output is the format the list will be written to ('mkv', 'webm', 'mp4', 'm4a', 'mov', 'mp3', 'ogg', 'flac');
    duration is the file's length and frame_ns one picture's length (None for sound-only files, which use 1 ms).
    frame_times is an optional sorted list of picture times in nanoseconds for the "not on a frame" warning.
    """
    # The list of problems to return.
    problems = []
    # Every output except the Matroska family keeps only a plain list, so this decides which warnings apply.
    plain_output = output not in MATROSKA_FAMILY
    # WebM does not keep names or flags of sets.
    if output == 'webm' and any(edition.get('names') or edition.get('hidden') for edition in document['editions']):
        # Warn in plain words.
        problems.append(_problem('warning', 'webm-details', 'A WebM file does not keep the names or flags of chapter '
                                 'sets, the default set, or the region of a name\'s language.'))
    # The shortest chapter that is allowed: one picture's length, or a millisecond when the file has no pictures.
    shortest = frame_ns or 1_000_000
    # Maps each UID to where it is used, to catch the same UID twice.
    uids = {}
    # A set of picture times, for the 'not on a picture' warning; None when not asked for.
    on_frame = set(frame_times) if frame_times else None
    # The one set a one-list format receives (the first set that is not ordered, D-241); the others are left out.
    written_number = plain_edition(document)[0]
    # Check each chapter set, with its number.
    for number, edition in enumerate(document['editions']):
        # A set with a UID: remember where it is.
        if edition.get('uid'):
            # Remember that this UID belongs to a set, with its number.
            uids.setdefault(edition['uid'], []).append(('edition', number))
        # A read-only set is kept exactly as read, so it is not checked.
        if edition.get('readOnly'):
            # Go to the next set.
            continue
        # A set with no chapters cannot be saved.
        if not edition['chapters']:
            # An error, with the fix 'remove-edition'.
            problems.append(_problem('error', 'empty-edition', f'Chapter set {number + 1} has no chapters.',
                                     fix='remove-edition', edition=number))
        # Plain formats write one set only (see plain_edition), so every other set is left out: warn about it.
        if plain_output and number != written_number:
            # Warn that the others are left out.
            problems.append(_problem('warning', 'edition-left-out',
                                     f'Chapter set {number + 1} is left out of {output.upper()} files.',
                                     edition=number))
        # An ordered set is a play list (ranges played in a set order), so it has its own checks in ordered_editions instead of the time-order checks (D-238).
        if edition.get('ordered'):
            # An ordered set is a play list: its own rules replace the time-order rules of a simple set (D-238). The
            # import is inside the function because ordered_editions imports this module.
            import ordered_editions
            # Add the play-list problems of this set.
            problems.extend(ordered_editions.ordered_problems(edition, duration, number=number))
        else:
            # A simple set: check its chapters from the top level, which has no parent.
            _check_list(problems, edition['chapters'], (), number, plain_output, output, shortest, duration, uids,
                        on_frame, None)
        # #263: a set name must not hold a line break, a paragraph break or a control character, like a chapter name.
        for entry in edition.get('names', []):
            # The same test as for chapter names, in the helper below.
            if _has_bad_character(entry.get('name', '')):
                # Error against this set; say what kind of character is wrong.
                problems.append(_problem('error', 'bad-name', f'Chapter set {number + 1} has a name with a line break, '
                                         'a paragraph break or a control character.', edition=number))
                # One error per set is enough.
                break
        # Two names for the set in one language cannot both be written.
        if (len(edition['names']) != len({primary_key(n) for n in edition['names']})):
            # An error in plain words.
            problems.append(_problem('error', 'duplicate-language', f'Chapter set {number + 1} has two names in one '
                                     'language.', edition=number))
    # Find UIDs used by more than one set or chapter.
    for uid, owners in uids.items():
        # Only a UID with two or more owners.
        if len(owners) > 1:
            # Report every owner, so each can be fixed.
            for owner in owners:
                # Each owner is a tuple: ('edition', number) or ('chapter', path, set number); the fix 'new-uid' gives it a fresh UID.
                problems.append(_problem('error', 'duplicate-uid', f'The identifier {uid} is used more than once.',
                                         path=owner[1] if isinstance(owner[1], (list, tuple)) else None,
                                         fix='new-uid', edition=owner[2] if len(owner) > 2 else owner[1]))
    # The plain formats may round two starts onto one.
    if plain_output:
        # Add errors for chapters that would start at the same time after rounding.
        _rounding_collisions(problems, document, output)
    # Add the picture problems.
    _picture_problems(problems, document, output, frame_ns)
    # The older Nero chapter list in an MP4 holds 255 chapters at most.
    if plain_output and output in MP4_FAMILY and count_chapters(document) > NERO_LIMIT:
        # A warning only, because the chapter track holds them all.
        problems.append(_problem('warning', 'too-many-for-nero',
                                 f'More than {NERO_LIMIT} chapters: the chapter list that older players read is left '
                                 'out; the chapter track holds them all.'))
    # Return the list of problems.
    return problems


# Plain-words checks for chapters that would end up with the same start in a one-list format (see the docstring below for what it adds).
def _rounding_collisions(problems, document, output):
    """Add an error for each chapter whose saved start equals the one before it, though its stored start differs (D-235).

    Rounding keeps order, so chapters cannot swap; but two starts less than one unit apart round to the same unit and
    the format could not tell them apart (the MP4 writer refuses them, MP3 would write two chapters at one
    millisecond). Only the chapters the output really writes are compared (`plain_chapters`). Exactly equal stored
    starts are already reported as 'same-start', so they are not repeated here. An MP3 chapter whose end rounds to
    its start is reported too. No automatic fix is offered: moving a chapter could take it off its picture."""
    # The chapters this output writes, in the order it writes them.
    written = plain_chapters(document)
    # Nothing to compare when no set is written or the written set is empty.
    if not written:
        # Leave early: with no chapters written there is nothing to compare.
        return
    # How many of the format's units make a second, and the words that name one unit in the message.
    per_sec = per_second(output)
    # The singular unit used in the message: a thousandth of a second, or 1/90,000 of a second for the 90 kHz clock.
    unit = 'a thousandth of a second' if per_sec == 1000 else '1/90,000 of a second'
    # The plural form of the same unit for the message.
    plural = 'thousandths of a second' if per_sec == 1000 else '1/90,000 of a second'
    # The saved start of each written chapter, in units. MP4 files start their first chapter at 0 (D-090).
    keys = [0 if output in MP4_FAMILY and position == 0 else units(chapter['start'], per_sec)
            for position, chapter in enumerate(written)]
    # Which set is written (D-241: the first one that is not a play list) and where each written chapter sits in its own list, for the "Chapter 3" numbers shown to the person.
    written_number, written_set = plain_edition(document)
    # The written set's chapters (an empty list when none).
    own = (written_set or {'chapters': []})['chapters']
    # Compare each chapter with the one before it (rounding keeps order, so equal keys are always neighbours).
    for position in range(1, len(written)):
        # The chapter and the one just before it, in the order they are written.
        before, chapter = written[position - 1], written[position]
        # Equal saved starts but different stored starts: the rounding made them one.
        if keys[position] == keys[position - 1] and chapter['start'] != before['start']:
            # Position of the earlier chapter in the written set's own list, found by identity (`is`) because two chapters may look equal.
            first_at = next(number for number, item in enumerate(own) if item is before)
            # Position of the later chapter, found the same way.
            second_at = next(number for number, item in enumerate(own) if item is chapter)
            # The start both would be saved as, in the output's own number of decimals (0 when the key is 0, the MP4 first chapter).
            shown = format_time(saved_time(chapter['start'], output) if keys[position] else 0, places_for(output))
            # The two names for the message ('Chapter 3 "Intro"' form).
            first_label, second_label = _label(before, (first_at,)), _label(chapter, (second_at,))
            # Record the error against the later chapter (its path is (second_at,) in set 0); no fix is offered.
            problems.append(_problem(
                'error', 'same-start-after-rounding',
                f'{first_label} and {second_label[0].lower()}{second_label[1:]} would both start at {shown} in '
                f'{OUTPUT_NAMES[output]} files, which keep {plural}. Move one of them by at least {unit}.',
                (second_at,), edition=written_number))
    # MP3 is the one format with its own end times: an end that rounds onto its start is a chapter of no length.
    if output == 'mp3':
        # Look at each chapter that is written.
        for chapter in written:
            # Its end time, None when it states none.
            end = chapter.get('end')
            # An end that is after the start but rounds to the same unit as the start.
            if end is not None and end > chapter['start'] and units(end, per_sec) == units(chapter['start'], per_sec):
                # Its position in the written set's own list, found by identity.
                at = next(number for number, item in enumerate(own) if item is chapter)
                # Record the error against that chapter; no fix is offered.
                problems.append(_problem(
                    'error', 'same-start-after-rounding',
                    f'{_label(chapter, (at,))} would start and end at {format_time(saved_time(end, output), 3)} in MP3 '
                    f'files, which keep {plural}. Move its end by at least {unit}.', (at,), edition=written_number))


# Formats with no place for a picture that belongs to one chapter (D-125): MKV by the owner's answer (an attached picture
# would be shown as cover art by FFmpeg-based players), WebM, FLAC and Ogg because no field exists.
NO_PICTURE_OUTPUTS = ('mkv', 'webm', 'mka', 'flac', 'ogg')
# Total picture size in bytes, 50 MB, above which a warning is given.
PICTURE_WARNING_BYTES = 50_000_000


# Add problems about chapter pictures. Inputs: the problems list (extended in place), the document, the output and the picture length (None when sound-only). Warns when an output has no place for pictures or keeps only some, when they add over 50 MB, and errors when only some of an MP4's top-level chapters have one.
def _picture_problems(problems, document, output, frame_ns):
    # Chapters with a picture, as (set number, path, chapter).
    pictured = [(number, path, chapter) for number, path, chapter, _ in every_chapter(document) if chapter.get('picture')]
    # No pictures: nothing to say.
    if not pictured:
        # Leave.
        return
    # Pictures taken from HDR video with approximate colours (D-368): nothing is left out, so a warning, not a loss.
    approximate = sum(1 for *_, chapter in pictured if isinstance(chapter['picture'], dict) and chapter['picture'].get('approximate'))
    # Any of them.
    if approximate:
        # One warning with the count.
        problems.append(_problem('warning', 'pictures-approximate', f'{approximate} chapter picture(s) have approximate colours (HDR).'))
    # Outputs with no place for pictures.
    if output in NO_PICTURE_OUTPUTS:
        # One warning with the count.
        problems.append(_problem('warning', 'pictures-not-kept', f'{len(pictured)} chapter picture(s) cannot be kept in '
                                 f'{output.upper()} files; they are listed before saving.'))
        # Nothing more to check for these outputs.
        return
    # For the other outputs, find the pictures that cannot be kept.
    for number, path, chapter in pictured:
        # Only the first set's top-level chapters keep their pictures (path has one position at the top level).
        if number > 0 or len(path) > 1:
            # A warning naming the chapter.
            problems.append(_problem('warning', 'picture-not-kept', f'The picture of {_label(chapter, path)} is left out: '
                                     f'{output.upper()} files keep pictures for the first set\'s top-level chapters '
                                     'only.', path, edition=number))
    # Add up the sizes (in bytes) of the pictures that are dictionaries; others count as 0.
    total = sum(chapter['picture'].get('bytes', 0) for *_, chapter in pictured if isinstance(chapter['picture'], dict))
    # Warn about a large file.
    if total > PICTURE_WARNING_BYTES:
        # Say about how many megabytes.
        problems.append(_problem('warning', 'pictures-large', f'Chapter pictures add about {total / 1e6:.0f} MB to the '
                                 'file.'))
    # Only when a set is written as plain marks (the first set that is not ordered).
    if output in MP4_FAMILY and plain_edition(document)[1] is not None:
        # That set's top-level chapters that are shown (not hidden and enabled).
        top = [chapter for chapter in plain_edition(document)[1]['chapters']
               if not (chapter.get('hidden') or not chapter.get('enabled', True))]
        # How many of them have a picture.
        with_picture = sum(1 for chapter in top if chapter.get('picture'))
        # Some but not all.
        if top and 0 < with_picture < len(top):
            # Measured with Apple's reader (plan section 11): a chapter with no picture shows the one before it.
            # An error; the fix is to remove the pictures, or to take first frames when the file has pictures.
            problems.append(_problem('error', 'mixed-pictures', 'Some chapters have a picture and some do not. Apple\'s '
                                     'players would show the picture of the chapter before for each chapter without one.',
                                     fix='remove-pictures' if frame_ns is None else 'first-frames'))


# The language of a name in lower case, 'und' when empty. Used to compare two names by language.
def primary_key(name):
    # Casefold lower-cases more thoroughly than lower(), so two spellings of one tag compare equal.
    return str(name.get('language') or 'und').casefold()


# Check one list of sibling chapters and, by recursion, their sub-chapters. Adds to `problems`. `parent` is the chapter that holds this list (None for a set's top level), and `uids` collects every UID seen.
def _check_list(problems, chapters, path, edition, plain_output, output, shortest, duration, uids, on_frame, parent):
    # Starts already used in this list, to find two chapters that start together.
    seen_starts = {}
    # Check each chapter in order.
    for position, chapter in enumerate(chapters):
        # Its path of positions from the top of the set.
        here = (*path, position)
        # How the chapter is named in messages.
        label = _label(chapter, here)
        # Its start and end times.
        start, end = chapter['start'], chapter.get('end')
        # A UID of 0 means none has been given yet.
        if chapter.get('uid') == 0:
            # An error, with the fix 'new-uid'.
            problems.append(_problem('error', 'zero-uid', f'{label} has no identifier.', here, 'new-uid', edition))
        # Any other UID is recorded so duplicates can be found afterwards.
        elif chapter.get('uid') is not None:
            # Remember where it was seen.
            uids.setdefault(chapter['uid'], []).append(('chapter', here, edition))
        # A negative start.
        if start < 0:
            # Error: a negative start cannot be stored; there is no automatic fix.
            problems.append(_problem('error', 'start-before-zero', f'{label} starts before the beginning of the file.',
                                     here, edition=edition))
        # A start at or past the end of the file (when the length is known).
        if duration is not None and start >= duration:
            # Error: the chapter would never be reached.
            problems.append(_problem('error', 'start-after-end', f'{label} starts after the end of the file.', here,
                                     edition=edition))
        # An end that is not after the start.
        if end is not None and end <= start:
            # Error: a chapter must have a length; the fix 'end-at-next-start' is offered only for overlaps.
            problems.append(_problem('error', 'end-not-after-start', f'{label} ends at or before its start.', here,
                                     edition=edition))
        # Shorter than one picture (or a millisecond).
        elif end is not None and end - start < shortest:
            # Error: a chapter shorter than one picture cannot be shown on its own.
            problems.append(_problem('error', 'too-short', f'{label} is shorter than one picture.', here,
                                     edition=edition))
        # Two chapters of one list that start together.
        if start in seen_starts:
            # Error: two chapters at one time cannot be told apart in the list.
            problems.append(_problem('error', 'same-start', f'{label} starts at the same time as another chapter in the '
                                     'same list.', here, edition=edition))
        # Remember this start.
        seen_starts[start] = here
        # This chapter ends after the next one starts, and the next starts at or after this one (so they overlap).
        if position + 1 < len(chapters) and end is not None and end > chapters[position + 1]['start'] >= start:
            # MP4 players need exact ends, so an error there; a warning elsewhere.
            level = 'error' if output in MP4_FAMILY else 'warning'
            # Offer the fix of ending this chapter at the next one's start.
            problems.append(_problem(level, 'overlaps-next', f'{label} runs past the start of the next chapter.', here,
                                     'end-at-next-start', edition))
        # A sub-chapter must lie inside its parent's times.
        if parent is not None:
            # Outside: before the parent's start, at or past its end, or ending after it.
            outside = (start < parent['start'] or (parent.get('end') is not None and
                                                   (start >= parent['end'] or (end is not None and end > parent['end']))))
            # When it is outside.
            if outside:
                # Error: the chapter is outside its parent. The fix 'fit-in-parent' moves it inside.
                problems.append(_problem('error', 'outside-parent', f'{label} is not inside its parent chapter\'s '
                                         'times.', here, 'fit-in-parent', edition))
        # At least one name with text is needed (blank names do not count).
        if not any(entry.get('name', '').strip() for entry in chapter.get('names', [])):
            # Matroska allows a chapter with no name, so an untouched one must not block a save; the other formats
            # need a name to write.
            # Error for the plain formats (they need a name to write); warning for Matroska. The fix 'name-it' gives it a name.
            problems.append(_problem('error' if plain_output else 'warning', 'no-name', f'{label} has no name.', here,
                                     'name-it', edition))
        # Languages already used in this chapter's names.
        seen_languages = set()
        # Check each name.
        for entry in chapter.get('names', []):
            # Its language, undetermined when empty.
            language = entry.get('language') or 'und'
            # It must be a valid BCP 47 tag.
            if not valid_language(language):
                # Error: the tag is not in the language list.
                problems.append(_problem('error', 'bad-language', f'{label} has a name in "{language}", which is not '
                                         'in the language list.', here, edition=edition))
            # A second name in the same language.
            elif language.casefold() in seen_languages:
                # Error: two names in one language cannot both be written.
                problems.append(_problem('error', 'duplicate-language', f'{label} has two names in one language.',
                                         here, edition=edition))
            # Remember this language (case folded, so 'EN' and 'en' count as one).
            seen_languages.add(language.casefold())
            # A name must not contain a control character (category Cc, except a tab) or a line or paragraph break (Zl, Zp): they would break the file formats.
            if any((unicodedata.category(c) == 'Cc' and c != '\t') or unicodedata.category(c) in ('Zl', 'Zp')
                   for c in entry.get('name', '')):
                # Error: say what kind of character is wrong.
                problems.append(_problem('error', 'bad-name', f'{label} has a name with a line break, a paragraph break '
                                         'or a control character.', here, edition=edition))
        # Only when picture times are known: a start between pictures is a warning.
        if on_frame is not None and start not in on_frame:
            # Warning only, because a chapter between pictures still works; the fix 'snap-to-frame' moves it.
            problems.append(_problem('warning', 'not-on-a-frame', f'{label} does not start on a picture.', here,
                                     'snap-to-frame', edition))
        # Plain formats have no sub-chapters.
        if plain_output and chapter.get('children'):
            # Warning: the sub-chapters will not be written in this output.
            problems.append(_problem('warning', 'nesting-left-out', f'The sub-chapters of {label} are left out of '
                                     f'{output.upper()} files.', here, edition=edition))
        # WebM cannot hold hidden or disabled chapters.
        if output == 'webm' and (chapter.get('hidden') or not chapter.get('enabled', True)):
            # Error: WebM has no way to hold a hidden or disabled chapter.
            problems.append(_problem('error', 'webm-hidden', f'{label} is hidden or disabled, which a WebM file cannot '
                                     'hold. Show or enable it, or save an MKV file instead.', here, edition=edition))
        # The plain formats leave hidden or disabled chapters out.
        if plain_output and (chapter.get('hidden') or not chapter.get('enabled', True)):
            # Warning: the chapter will be left out of this output.
            problems.append(_problem('warning', 'hidden-left-out', f'{label} is hidden or disabled, so it is left out '
                                     f'of {output.upper()} files.', here, edition=edition))
        # Nesting at or past the allowed depth.
        if len(path) + 1 >= MAX_DEPTH and chapter.get('children'):
            # Error: the chapter is nested more levels deep than a save writes.
            problems.append(_problem('error', 'too-deep', f'{label} is nested more than {MAX_DEPTH} levels deep.', here,
                                     edition=edition))
        # Check the sub-chapters one level deeper, with this chapter as their parent.
        _check_list(problems, chapter.get('children', []), here, edition, plain_output, output, shortest, duration, uids,
                    on_frame, chapter)


# Keep only the problems that are errors (they block Save).
def blocking(problems):
    # List comprehension keeping the problems whose level is 'error'.
    return [problem for problem in problems if problem['level'] == 'error']


# Apply the safe fix a problem offers, in place, and return the document. Raises ValueError when the fix needs the media file ('first-frames'), the picture times are missing, or the problem has no fix.
def apply_fix(document, problem, frame_times=None):
    """Apply the safe fix a problem offers, in place. ValueError when the problem has none."""
    # The fix's name and the set number from the problem record.
    fix, edition = problem.get('fix'), problem.get('edition')
    # Remove a whole set.
    if fix == 'remove-edition':
        # Delete it from the list.
        del document['editions'][edition]
        # Return the document so callers can chain calls.
        return document
    # Remove every chapter picture.
    if fix == 'remove-pictures':
        # Every chapter of every set.
        for *_, chapter, _ in every_chapter(document):
            # pop with a default does nothing when there is no picture.
            chapter.pop('picture', None)
        # Return the document.
        return document
    # Remove the picture of one chapter.
    if fix == 'remove-picture':
        # Find the chapter by its path and drop the key.
        _chapter_at(document, edition, problem['path']).pop('picture', None)
        # Return the document.
        return document
    # Taking frames needs the media file, which this module never reads.
    if fix == 'first-frames':
        # Refuse and point to the editor's command.
        raise ValueError('Taking the first frame of each chapter needs the file; use the editor\'s command for it.')
    # Give a set or chapter a new UID.
    if fix == 'new-uid':
        # UIDs already in use.
        used = used_uids(document)
        # A chapter when the path is not empty, else the set.
        target = _chapter_at(document, edition, problem['path']) if problem['path'] else document['editions'][edition]
        # Put in a fresh one.
        target['uid'] = new_uid(used)
        # Return the document.
        return document
    # The remaining fixes change one chapter.
    chapter = _chapter_at(document, edition, problem['path'])
    # Its sibling list, to find the next chapter.
    siblings = _siblings_at(document, edition, problem['path'])
    # Its position in that list.
    position = problem['path'][-1]
    # Make it end where the next chapter starts.
    if fix == 'end-at-next-start':
        # Set the end to the next chapter's start, which removes the overlap.
        chapter['end'] = siblings[position + 1]['start']
    # Give the chapter a name.
    elif fix == 'name-it':
        # A conditional expression used as a statement: with no names it adds 'Chapter NN'; otherwise it renames the first name (__setitem__ is what `names[0]['name'] = ...` calls).
        chapter['names'].append({'name': f'Chapter {position + 1:02d}', 'language': 'und'}) if not chapter['names'] \
            else chapter['names'][0].__setitem__('name', f'Chapter {position + 1:02d}')
    # Pull the chapter inside its parent.
    elif fix == 'fit-in-parent':
        # The parent chapter, found from the path without its last position.
        parent = _chapter_at(document, edition, problem['path'][:-1])
        # Keep the start no earlier than the parent's start and at least one nanosecond before its end.
        chapter['start'] = min(max(chapter['start'], parent['start']), (parent['end'] or chapter['start']) - 1)
        # Cut the end too, when both exist.
        if chapter.get('end') is not None and parent.get('end') is not None:
            # The end may not pass the parent's end.
            chapter['end'] = min(chapter['end'], parent['end'])
    # Move the start to the nearest picture.
    elif fix == 'snap-to-frame':
        # Needs the picture times.
        if not frame_times:
            # Refuse in plain words.
            raise ValueError('The picture times are needed to snap a chapter to a picture.')
        # Use the nearest picture time.
        chapter['start'] = snap_to_frame(frame_times, chapter['start'])
    # Any other fix name.
    else:
        # Refuse in plain words.
        raise ValueError('That problem has no safe fix.')
    # Return the changed document.
    return document


# The list of chapters that contains the one at a path. Walks down through every position but the last.
def _siblings_at(document, edition, path):
    # The set's top-level list.
    chapters = document['editions'][edition]['chapters']
    # Every position except the last.
    for position in path[:-1]:
        # Descend into that chapter's children.
        chapters = chapters[position]['children']
    # The list the final position indexes.
    return chapters


# The chapter at a path (the last position picks it from its sibling list).
def _chapter_at(document, edition, path):
    # Find the sibling list that holds the chapter, then index it with the last position.
    return _siblings_at(document, edition, path)[path[-1]]


# ---------------------------------------------------------------- what an output cannot hold (D-113, D-119, D-120, D-121)

# The first name that has text, or '' when there is none. Works for a chapter or a set.
def _first_name(item):
    # The first non-empty name in a generator expression; next() gives '' when there is none.
    return next((entry['name'] for entry in item.get('names', []) if entry.get('name')), '')


# How many sub-chapters a chapter has in all, at every level.
def _descendants(chapter):
    # Each child counts one plus its own descendants.
    return sum(1 + _descendants(child) for child in chapter.get('children', []))


# Work out what a one-list output cannot hold. The docstring above lists the results. Nothing is changed in the document.
def losses_for(document, output):
    """(phrases, notes). phrases are the loss phrases (see loss_items.classify) for what `output` cannot hold; notes
    are Run Log lines for what is changed without asking (a gap closed, a first chapter moved: D-056, D-057, D-090).
    Nothing is lost in a Matroska output."""
    # Loss phrases and Run Log notes found so far.
    phrases, notes = [], []
    # A document with no sets loses nothing.
    if not document['editions']:
        # Return both lists empty.
        return phrases, notes
    # For every output but MP3: chapters that hold extra ID3 parts (pictures, links) lose them.
    if output != 'mp3':
        # Count the chapters that hold such parts.
        held = sum(1 for _, _, chapter, _ in every_chapter(document) if chapter.get('id3'))
        # Only say so when there are some.
        if held:
            # One loss phrase for all of them.
            phrases.append(f'chapter pictures: the pictures and links of {held} chapter(s) left out')
    # For MP3: the extra ID3 parts stay with their original chapter frame, not with copies.
    else:
        # Frame keys already given to a chapter.
        seen = set()
        # Walk the chapters in the order the save writes them, counting from 1.
        for position, chapter in enumerate(plain_chapters(document), 1):
            # The key of the CHAP frame the chapter came from.
            key = chapter.get('id3Element')
            # A chapter with extra parts but no key, or a key already used, is a copy.
            if chapter.get('id3') and (not key or key in seen):
                # Its name for the message, or its number.
                name = _first_name(chapter) or f'number {position}'
                # One phrase per copy.
                phrases.append(f'chapter pictures: chapter {position} ({name}) is a copy, so its picture and link are '
                               'left out; only the original chapter keeps them')
            # Remember a key once a chapter has used it.
            if key:
                # Add it to the set.
                seen.add(key)
    # Check the pictures of every chapter.
    for number, path, chapter, _ in every_chapter(document):
        # No picture: nothing is lost.
        if not chapter.get('picture'):
            # Next chapter.
            continue
        # One loss item for each picture left out (D-125): all of them where the format has no place for one, and the
        # nested and later-edition ones where only the first set's top level is kept.
        if output in NO_PICTURE_OUTPUTS or number > 0 or len(path) > 1:
            # Where the chapter is, such as 2.1.
            where = '.'.join(str(step + 1) for step in path)
            # Its name.
            name = _first_name(chapter)
            # One phrase per picture.
            phrases.append(f'chapter picture: the picture of chapter {where} ({name or "no name"}) in set {number + 1} '
                           'is left out')
    # WebM keeps only the three-letter language code.
    if output == 'webm':
        # mkvpropedit writes only the three-letter ChapterLanguage into WebM (#243), so the rest of the tag is lost.
        # Language tags already reported, so each is said once.
        shown = set()
        # Look at every chapter.
        for _, _, chapter, _ in every_chapter(document):
            # And at each name.
            for entry in chapter.get('names', []):
                # The tag, undetermined when empty.
                tag = entry.get('language') or 'und'
                # It says more than a three-letter code can, and has not been reported yet.
                if says_more(tag) and case_tag(tag) not in shown:
                    # Remember it.
                    shown.add(case_tag(tag))
                    # The region part of the tag (for example 'ZA' in en-ZA), or '' when none or invalid.
                    region = (language_tags.parts(tag)['region'] or {}).get('subtag', '') if valid_language(tag) else ''
                    country = f' and the country {region}' if len(region) == 2 else ''   # mkvpropedit keeps ChapterCountry
                    # One phrase naming the tag and what remains of it.
                    phrases.append(f'chapter language detail: the tag {case_tag(tag)} is kept only as the code '
                                   f'{iso_639_2(tag)}{country}')
    # Matroska outputs keep everything else.
    if output in MATROSKA_FAMILY:
        # So return now.
        return phrases, notes
    # The one-list outputs keep one set and more are left out.
    editions = document['editions']
    # The set that is written is the first one that is not ordered (D-241); every other set is named as left out, and
    # an ordered one gets its own item because what is lost is its play order, not only a list.
    written_number, first = plain_edition(document)
    # Go through every set, with its number counted from 0.
    for number, edition in enumerate(editions):
        # The set that is written is not left out.
        if number == written_number:
            # Go to the next set.
            continue
        # How the set is named in the message.
        name = _first_name(edition) or f'number {number + 1}'
        # An ordered set is lost as a play order, which is worded differently from a set that is only left out.
        if edition.get('ordered'):
            # One phrase for the ordered set.
            phrases.append(f'chapter ordered: chapter set {number + 1} ({name}) plays its chapters in a set order and '
                           'is left out')
        # A set after the written one, or any set when none is written, is left out.
        elif written_number is None or number > written_number:
            # One phrase for the set.
            phrases.append(f'chapter set {number + 1} ({name}) left out')
    # Every set is ordered, so nothing is written as plain marks and there is nothing more to report.
    if first is None:
        # Return the phrases and notes collected so far.
        return phrases, notes
    # Its shown chapters (not hidden, not disabled).
    kept = [chapter for chapter in first['chapters'] if not (chapter.get('hidden') or not chapter.get('enabled', True))]
    # Look at every chapter of that set, counting from 1.
    for position, chapter in enumerate(first['chapters'], 1):
        # Sub-chapters are left out of one-list outputs.
        if chapter.get('children'):
            # The chapter's name.
            name = _first_name(chapter) or f'number {position}'
            # One phrase with the count.
            phrases.append(f'chapter nesting: {_descendants(chapter)} sub-chapter(s) of chapter {position} ({name}) '
                           'left out')
    # How many chapters are hidden or disabled.
    hidden = len(first['chapters']) - len(kept)
    # Only say so when there are some.
    if hidden:
        # One phrase.
        phrases.append(f'chapter hidden: {hidden} hidden or disabled chapter(s) left out')
    # Chapters read from Matroska or XML carry IDs that the other formats do not keep.
    if document.get('origin') in MATROSKA_FAMILY + ('xml',):
        # One phrase.
        phrases.append('chapter IDs not kept')
    # Counts the names kept for each language.
    languages = {}
    # Each chapter that is kept.
    for chapter in kept:
        # And each of its names.
        for entry in chapter.get('names', []):
            # Start the count at 0 when the language is new.
            languages.setdefault(entry.get('language') or 'und', 0)
            # Add 1.
            languages[entry.get('language') or 'und'] += 1
    # The languages this output keeps (see plain_languages).
    held = plain_languages(kept, output)
    # In standard capitalisation, for comparing.
    held_full = {case_tag(tag) for tag in held}
    # Each language the chapters use.
    for tag in sorted(languages):
        # Not kept by this output.
        if case_tag(tag) not in held_full:
            # One phrase.
            phrases.append(f'chapter languages: names in {tag} left out')
    # Formats other than MP4 keep one language, and it carries no language tag.
    if output not in MP4_FAMILY:
        # MP3, FLAC and Ogg chapter names carry no language at all: what is kept has none (only 'und' loses nothing).
        # The language that is kept.
        main = case_tag(held[0])
        # How many names it covers.
        count = sum(1 for chapter in kept for entry in chapter.get('names', [])
                    if case_tag(entry.get('language') or 'und') == main)
        # Only worth saying when the language is not 'und'.
        if main != 'und' and count:
            # One phrase.
            phrases.append(f'chapter language detail: the language {main} of {count} chapter name(s) is not kept')
    # When some chapters remain, check their times.
    if kept:
        # MP4 outputs start the first chapter at 0.
        if output in MP4_FAMILY and kept[0]['start'] > 0:
            # Tell the person in the Run Log.
            notes.append(f'The first chapter started at {format_time(kept[0]["start"])}; it starts at 0 in '
                         f'{output.upper()} files.')
        if output != 'mp3':   # MP3 chapters have their own end times; the others end where the next one starts
            # Look at each chapter except the last.
            for position, chapter in enumerate(kept[:-1]):
                # A gap between this chapter's end and the next start.
                if chapter.get('end') is not None and chapter['end'] < kept[position + 1]['start']:
                    # Say that it was closed.
                    notes.append(f'The gap after chapter {position + 1} was closed: it now ends where the next one '
                                 'starts.')
    # D-235: one line saying how many chapter times the output rounds. MP4 files start the first chapter at 0, which
    # the note above already tells, so it is left out of the count there; MP3 also writes ends.
    counted = [chapter['start'] for chapter in (kept[1:] if output in MP4_FAMILY else kept)]
    # MP3 also writes end times.
    if output == 'mp3':
        # Add the ends that exist.
        counted += [chapter['end'] for chapter in kept if chapter.get('end') is not None]
    # The note, or None when nothing moves.
    rounded = rounding_note(counted, output)
    # When there is one.
    if rounded:
        # Add it.
        notes.append(rounded)
    # Many chapters in an MP4.
    if output in MP4_FAMILY and len(kept) > NERO_LIMIT:
        # Tell the person the older chapter list was left out.
        notes.append(f'More than {NERO_LIMIT} chapters: the older chapter list was left out; the chapter track holds '
                     'them all.')
    # Return the phrases and notes.
    return phrases, notes


# The language of the first name of the first chapter that has one. A one-language output keeps this language. 'und' when no chapter has a name.
def main_language(chapters):
    """The language of the first name of the first chapter, which is the one a one-language output keeps."""
    # Each chapter in order.
    for chapter in chapters:
        # Each of its names.
        for entry in chapter.get('names', []):
            # Return the first one found, undetermined when its language is empty.
            return entry.get('language') or 'und'
    # No names at all.
    return 'und'


# Choose a chapter's name for a language. Order of choice: the wanted language, the fallback language (D-121 point 3), then the first name.
def names_in(chapter, tag, fallback_tag):
    """The chapter's name in a language, else its name in the fallback language (D-121 point 3), else its first."""
    # Try each language in turn.
    for wanted in (tag, fallback_tag):
        # Each of the chapter's names.
        for entry in chapter.get('names', []):
            # The same language ignoring case, and the name is not empty.
            if (entry.get('language') or 'und').casefold() == wanted.casefold() and entry.get('name'):
                # Use it.
                return entry['name']
    # Nothing matched.
    return _first_name(chapter)


# The languages a one-list format keeps, main language first. MP4-family outputs keep every other language that differs in its full tag (D-124). Other outputs keep just the main one.
def plain_languages(chapters, output):
    """The languages a format that holds several chapter tracks keeps: the main language first, then each other
    language that differs in its full tag (the `elng` box tells two regions of one language apart, D-124). For a
    one-language format, just the main one."""
    # The first chapter's first language.
    main = main_language(chapters)
    # The result list, and the full tags already in it.
    result, kept = [main], {case_tag(main)}
    # Other outputs keep only the main language.
    if output not in MP4_FAMILY:
        # Return it.
        return result
    # Languages in the order they first appear.
    seen = []
    # Each chapter.
    for chapter in chapters:
        # Each name.
        for entry in chapter.get('names', []):
            # The tag as written, undetermined when empty.
            tag = entry.get('language') or 'und'
            # Only add it once.
            if tag not in seen:
                # Remember it.
                seen.append(tag)
    # Go through the tags found.
    for tag in seen:
        # The standard form.
        full = case_tag(tag)
        # Keep it when it is new and valid.
        if full not in kept and valid_language(tag):
            # Add to the result.
            result.append(tag)
            # Remember the full tag.
            kept.add(full)
    # Return the languages.
    return result


def plain_edition(document):
    """(number, edition) of the set a one-list format (MP4, MOV, MP3, ...) receives: the first set that is not ordered
    (D-241), because an ordered set's ranges would look like ordinary chapter marks and its play order would be lost.
    (None, None) when there is no such set."""
    # Walk the sets in stored order and stop at the first one that is not a play list.
    for number, edition in enumerate(document['editions']):
        # An ordered set is never written as plain marks.
        if not edition.get('ordered'):
            # Return this set's number and the set itself.
            return number, edition
    # Every set is ordered (or there are none): nothing can be written as plain marks.
    return None, None


# The top-level chapters that are shown (not hidden, enabled) of the set a one-list format writes (plain_edition), in start order.
def plain_chapters(document):
    """The chapters `plain_list` turns into rows, in the same order: the top level of the first set that is not
    ordered (D-241), without the hidden and disabled ones, sorted by start."""
    # The set a one-list format writes, or None when every set is ordered.
    edition = plain_edition(document)[1]
    # Nothing can be written: no chapters.
    if edition is None:
        # Return an empty list.
        return []
    # Its chapters that are shown (not hidden, enabled).
    kept = [chapter for chapter in edition['chapters']
            if not (chapter.get('hidden') or not chapter.get('enabled', True))]
    # sorted returns a new list ordered by start time.
    return sorted(kept, key=lambda chapter: chapter['start'])


# Build the rows a one-list output receives. Output: (rows, languages); rows are (start, end or None, {tag: name}). Without sets it returns two empty lists.
def plain_list(document, output):
    """What a one-list format receives: the first edition's top-level chapters without the hidden and disabled ones,
    as [(start, end or None, {tag: name})], sorted by start, in the languages `plain_languages` keeps."""
    # No sets.
    if not document['editions']:
        # Nothing to write.
        return [], []
    # The chapters that are written.
    chapters = plain_chapters(document)
    # The languages kept.
    languages = plain_languages(chapters, output)
    # For each chapter: its times and its name for each language, falling back to the main language (languages[0]) when it has none in that one.
    rows = [(chapter['start'], chapter.get('end'), {tag: names_in(chapter, tag, languages[0]) for tag in languages})
            for chapter in chapters]
    # Return both.
    return rows, languages


# Importing and exporting chapter lists as text files (package C2).
# Importing and exporting chapter lists as text files (package C2 of docs/plans/chapter-editor-and-release-items.md): OGM, CUE sheet, plain list and Matroska XML.
# ---------------------------------------------------------------- import and export (package C2)

# One OGM line: CHAPTERnn=value or CHAPTERnnNAME=value (re.ASCII keeps \d to the digits 0-9).
# One OGM line: CHAPTERnn=value or CHAPTERnnNAME=value, where nn is the chapter number. re.ASCII keeps \d to the digits 0-9.
OGM_LINE = re.compile(r'^CHAPTER(\d+)(NAME)?=(.*)$', re.ASCII)
# A CUE sheet TRACK line: its number and its type (for example AUDIO).
# A CUE sheet TRACK line: the track number and its type (for example AUDIO). re.I ignores letter case.
CUE_TRACK = re.compile(r'^\s*TRACK\s+(\d+)\s+(\w+)', re.I)
# A CUE sheet INDEX line: the index number and the time as minutes, seconds and frames.
# A CUE sheet INDEX line: the index number, then the time as minutes, seconds and frames (75 frames to a second).
CUE_INDEX = re.compile(r'^\s*INDEX\s+(\d+)\s+(\d+):(\d{2}):(\d{2})\s*$', re.I)
# A plain text line: an optional bracket, a time, an optional closing bracket and separator (a dash, an en dash, an em dash or a colon), then the name. NOTE: this pattern contains non-ASCII dash characters.
# A plain list line: an optional opening bracket, the time, an optional closing bracket, an optional separator (a hyphen, an en dash, an em dash or a colon) and then the name. The pattern contains the two non-ASCII dash characters on purpose.
PLAIN_LINE = re.compile(r'^\s*(?:\[|\()?((?:\d{1,4}:)?\d{1,2}:\d{2}(?:[.,]\d{1,9})?)(?:\]|\))?\s*[-–—:]?\s*(.*?)\s*$')


# Read import bytes as text. Text is returned as it is. Raises ValueError (plain words, D-092) for a file over the size limit, UTF-16, text that is not UTF-8, or text with null characters. Line endings are changed to '\n'.
def decode_text(data):
    """Text from bytes: UTF-8 with or without a byte-order mark. Anything else is refused with the reason."""
    # Text from a caller needs no decoding.
    if isinstance(data, str):
        # Use it as it is.
        text = data
    # Bytes come from a file, so check them first.
    else:
        # Refuse a file over the 10 MB limit before decoding it.
        if len(data) > MAX_TEXT:
            # Say so in plain words.
            raise ValueError('The chapter file is too large.')
        # UTF-16 starts with a byte-order mark (FF FE or FE FF); decoding it as UTF-8 would give nonsense, so it is refused.
        if data[:2] in (b'\xff\xfe', b'\xfe\xff'):
            # Tell the person how to fix it.
            raise ValueError('This file is UTF-16. Save it as UTF-8 and try again.')
        # Decoding strictly can fail, which is how a file in an older code page is noticed.
        try:
            # Drop a UTF-8 byte-order mark first, or it would appear as an invisible character in the first line.
            text = data.removeprefix(b'\xef\xbb\xbf').decode('utf-8')
        # Not valid UTF-8.
        except UnicodeDecodeError:
            # Say so, with the likely cause and the fix; 'from None' hides the technical traceback.
            raise ValueError('This file is not UTF-8 text (it may be in an older code page). Save it as UTF-8 and '
                             'try again.') from None
    # A null character means the file is binary, not a text chapter list.
    if '\x00' in text:
        # Say so in plain words.
        raise ValueError('This file contains null characters, so it is not a text chapter list.')
    # Make every line end '\n': first Windows ('\r\n'), then old Mac ('\r').
    return text.replace('\r\n', '\n').replace('\r', '\n')


# Build a one-set document from (start in nanoseconds, name) rows. Raises ValueError for no rows or more than MAX_CHAPTERS. UIDs are not filled in here.
def _document_from_rows(rows, origin, language='und'):
    """A one-edition document from [(start ns, name)] rows, in time order, with no UIDs yet."""
    # No rows: the file held no chapters.
    if not rows:
        # Say so in plain words.
        raise ValueError('No chapters were found in this file.')
    # Refuse an absurd number of chapters.
    if len(rows) > MAX_CHAPTERS:
        # Say so in plain words.
        raise ValueError('There are too many chapters.')
    # One chapter for each row, with its name in the given language.
    chapters = [new_chapter(start, [{'name': name, 'language': language}]) for start, name in rows]
    # Put them in time order, whatever the order in the file.
    chapters.sort(key=lambda chapter: chapter['start'])
    # One set, marked default.
    edition = new_edition(chapters, default=True)
    # Return the document, recording where it came from.
    return {'origin': origin, 'editions': [edition]}


# Read the OGM simple format (lines such as CHAPTER01=00:00:00.000 and CHAPTER01NAME=Name). Raises ValueError for a line that is not in the format, a chapter listed twice, a name with no time, or a bad time.
def parse_ogm(data, language='und'):
    """The OGM simple format: CHAPTER01=00:00:00.000 and CHAPTER01NAME=Name lines."""
    # The times and the names, each by chapter number.
    times, names = {}, {}
    # Go through the lines, counting from 1 for messages; decode_text makes the line endings uniform.
    for number, line in enumerate(decode_text(data).split('\n'), 1):
        # A blank line is allowed and ignored.
        if not line.strip():
            # Go to the next line.
            continue
        # Match the pattern against the trimmed line.
        found = OGM_LINE.match(line.strip())
        # A line of any other form is refused.
        if not found:
            # Name the line, so the person can find it.
            raise ValueError(f'Line {number} is not an OGM chapter line (CHAPTERnn=time or CHAPTERnnNAME=name).')
        # The chapter number, whether the line holds a name (the NAME marker is present), and the value.
        index, is_name, value = int(found[1]), bool(found[2]), found[3]
        # Names and times go to different tables.
        table = names if is_name else times
        # A number used twice in one table is a mistake.
        if index in table:
            # Name the repeated chapter.
            raise ValueError(f'Line {number}: chapter {index} is listed twice.')
        # Keep a name as text; turn a time into nanoseconds with parse_time (which raises for a bad time).
        table[index] = value if is_name else parse_time(value)
    # A name with no matching time cannot be placed.
    if set(names) - set(times):
        # Name the first one found.
        raise ValueError(f'Chapter {min(set(names) - set(times))} has a name but no time.')
    # Build the document in number order. A chapter with a time but no name gets an empty name.
    return _document_from_rows([(times[index], names.get(index, '')) for index in sorted(times)], 'ogm', language)


# Read a CUE sheet (a track list of a disc). Each TRACK's TITLE and its INDEX 01 start give one chapter. Raises ValueError when a time is not valid.
def parse_cue(data, language='und'):
    """A CUE sheet: each TRACK's TITLE and INDEX 01 (minutes, seconds and 75ths of a second)."""
    # The rows, the title of the current track and whether a TRACK line has been seen.
    rows, title, track = [], None, False
    # Go through the lines, counting from 1 for messages.
    for number, line in enumerate(decode_text(data).split('\n'), 1):
        # Leading and trailing spaces are not significant.
        stripped = line.strip()
        # A TRACK line begins a new track with no title yet.
        if CUE_TRACK.match(stripped):
            # Remember that a track began, and clear the title.
            track, title = True, ''
            # Next line.
            continue
        # A TITLE line counts only inside a track.
        if track and stripped.upper().startswith('TITLE'):
            # The title in double quotes, or an unquoted one.
            found = re.match(r'TITLE\s+"(.*)"\s*$', stripped, re.I) or re.match(r'TITLE\s+(\S.*)$', stripped, re.I)
            # The title text, or '' when none could be read.
            title = found[1] if found else ''
            # Next line.
            continue
        # Try to read an INDEX line.
        index = CUE_INDEX.match(stripped)
        # Index 01 is where the track starts (00 is a pre-gap).
        if track and index and int(index[1]) == 1:
            # Minutes, seconds and frames.
            minutes, seconds, frames = int(index[2]), int(index[3]), int(index[4])
            # Frames count 75 to a second, so 74 is the largest; seconds go to 59.
            if seconds > 59 or frames > 74:
                # Say which line and what was wrong.
                raise ValueError(f'Line {number}: the time {minutes:02d}:{seconds:02d}:{frames:02d} is not valid '
                                 '(seconds go to 59 and frames to 74).')
            # One row: the time in nanoseconds (frames converted exactly through Fraction) and the title, or 'Track N' when the track has none.
            rows.append((round((minutes * 60 + seconds + Fraction(frames, 75)) * NS), title or f'Track {len(rows) + 1}'))
    # Build the document, marked as a CUE import.
    return _document_from_rows(rows, 'cue', language)


# Read lines of 'h:mm:ss[.mmm] Name', the way video sites list chapters. Raises ValueError when a line does not start with a time.
def parse_plain(data, language='und'):
    """Lines of 'h:mm:ss[.mmm] Name', as video sites list chapters."""
    # The rows found.
    rows = []
    # Go through the lines, counting from 1 for messages.
    for number, line in enumerate(decode_text(data).split('\n'), 1):
        # Skip blank lines.
        if not line.strip():
            # Next line.
            continue
        # Match the line against the plain-list pattern.
        found = PLAIN_LINE.match(line)
        # No time at the start.
        if not found:
            # Name the line.
            raise ValueError(f'Line {number} does not start with a time (hours:minutes:seconds).')
        # Add the parsed time and the name.
        rows.append((parse_time(found[1]), found[2]))
    # Build the document, marked as a plain list.
    return _document_from_rows(rows, 'plain', language)


# Read an import file of a known kind. Raises ValueError for any kind but xml, ogm, cue or plain. `language` is used by the three text kinds; XML carries its own.
def import_text(data, kind, language='und'):
    """A document from an import file. kind is 'ogm', 'cue', 'plain' or 'xml'."""
    # Matroska XML has its own reader.
    if kind == 'xml':
        # Parse it.
        return from_matroska_xml(data, 'xml')
    # The readers of the three text kinds, by name.
    parsers = {'ogm': parse_ogm, 'cue': parse_cue, 'plain': parse_plain}
    # Unknown kind.
    if kind not in parsers:
        # Refuse in plain words.
        raise ValueError('The chapter format must be xml, ogm, cue or plain.')
    # Parse with the chosen reader.
    return parsers[kind](data, language)


# Guess what kind of chapter file this is, from its first characters. Output: 'xml', 'ogm', 'cue' or 'plain' (the default when nothing else fits).
def guess_kind(data):
    """Which import kind a file looks like: 'xml', 'ogm', 'cue' or 'plain'."""
    # Decode and drop leading blank space, so a leading newline cannot hide the first character.
    text = decode_text(data).lstrip()
    # XML starts with '<'.
    if text.startswith('<'):
        # So it is XML.
        return 'xml'
    # OGM lines start CHAPTERnn= or CHAPTERnnNAME= (case is ignored).
    if re.match(r'(?i)(CHAPTER\d+=|CHAPTER\d+NAME=)', text):
        # So it is OGM.
        return 'ogm'
    # A CUE sheet has FILE or TRACK lines (re.M makes ^ match at every line start).
    if re.search(r'(?im)^\s*(FILE|TRACK)\s', text):
        # So it is a CUE sheet.
        return 'cue'
    # Anything else is treated as a plain time-and-name list.
    return 'plain'


# The first set's top-level chapters in start order, for the exports. Raises ValueError when there are no sets.
def _top_rows(document, edition=0):
    # The chapter sets.
    editions = document['editions']
    # No sets: nothing to export.
    if not editions:
        # Say so in plain words.
        raise ValueError('There are no chapters to export.')
    # Sort a copy by start time; the document is not changed.
    return sorted(editions[edition]['chapters'], key=lambda chapter: chapter['start'])


# Write the OGM format. The docstring says what it holds and how times are rounded.
def export_ogm(document):
    """The OGM simple format for the first set's top level (names in the first language of each chapter).

    OGM text holds thousandths of a second, so each time is rounded to the nearest one (D-235 point 6); the export
    job tells the person when anything moved, using `export_notes`."""
    # The output lines.
    lines = []
    # The chapters to write, in start order.
    rows = _top_rows(document)
    # Two starts that differ but round to the same thousandth would be written as one time: refuse, as Save does (#439).
    for number in range(1, len(rows)):
        # The chapter and the one before it.
        before, chapter = rows[number - 1], rows[number]
        # Different stored starts, same saved start.
        if chapter['start'] != before['start'] and units(chapter['start'], 1000) == units(before['start'], 1000):
            # Name both chapters in plain words.
            raise ValueError(f'{_label(before, (number - 1,))} and {_label(chapter, (number,))[0].lower()}'
                             f'{_label(chapter, (number,))[1:]} would both start at '
                             f'{format_time(saved_time(chapter["start"], "ogm"))} in an OGM file, which keeps '
                             'thousandths of a second. Move one of them by at least a thousandth of a second.')
    # Each top-level chapter, counted from 1 (the two-digit numbers match the OGM format).
    for number, chapter in enumerate(rows, 1):
        # saved_time rounds to the thousandth with halves going later; format_time then cuts nothing off.
        lines.append(f'CHAPTER{number:02d}={format_time(saved_time(chapter["start"], "ogm"))}')
        # The name line is written even when the name is empty.
        lines.append(f'CHAPTER{number:02d}NAME={_first_name(chapter)}')
    # Join the lines, ending with a newline.
    return '\n'.join(lines) + '\n'


# Write the app's plain list. The docstring says how many decimals it uses.
def export_plain(document):
    """The app's own plain list, one 'time name' line per top-level chapter of the first set.

    Three decimal places when every time is a whole thousandth of a second; otherwise nine places on every line, so
    nothing is lost (D-235 point 6). The plain importer already reads up to nine places."""
    # The chapters in start order.
    rows = _top_rows(document)
    # Nine places on every line as soon as one time has a finer part than a thousandth.
    places = 3 if all(chapter['start'] % 1_000_000 == 0 for chapter in rows) else 9
    # One line per chapter: the time, a space and the first name; the join gives one string with no separator.
    return ''.join(f'{format_time(chapter["start"], places)} {_first_name(chapter)}\n' for chapter in rows)


# Notes to show after an export, as a list of text lines.
def export_notes(document, kind):
    """The notes to show after an export: the rounding line for OGM (the only export that rounds), else none."""
    # Only OGM text rounds; XML keeps nanoseconds and the plain list keeps what it was given.
    if kind != 'ogm':
        # Nothing to report for any other export format.
        return []
    # Count how many starts the OGM times round and by how much, or None when none moves.
    note = rounding_note([chapter['start'] for chapter in _top_rows(document)], 'ogm')
    # A list holding the note, or an empty list.
    return [note] if note else []


# Write the Matroska chapter XML as text, with an XML declaration and a final newline. Raises nothing itself.
def export_xml(document):
    # The declaration states UTF-8; the document text comes from matroska_xml_text.
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + matroska_xml_text(document) + '\n'
