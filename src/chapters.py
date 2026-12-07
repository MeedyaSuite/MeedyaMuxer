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
import copy
from fractions import Fraction
from functools import lru_cache
import random
import re
import unicodedata
from pathlib import Path
from xml.etree import ElementTree

import language_tags
import safe_xml

NS = 1_000_000_000
MAX_DEPTH = 8
MAX_CHAPTERS = 100_000
MAX_TEXT = 10_000_000
NERO_LIMIT = 255
MP4_FAMILY = ('mp4', 'm4a', 'm4v', 'mov')
MATROSKA_FAMILY = ('mkv', 'webm', 'mka')
PLAYLIST_TAGS = ('ChapterSegmentUID', 'ChapterSegmentEditionUID', 'ChapterTrack', 'ChapProcess')
FLAG_TAGS = ('EditionFlagHidden', 'EditionFlagDefault', 'EditionFlagOrdered')
KNOWN_EDITION = {'EditionUID', 'EditionDisplay', 'ChapterAtom', *FLAG_TAGS}
KNOWN_ATOM = {'ChapterUID', 'ChapterTimeStart', 'ChapterTimeEnd', 'ChapterFlagHidden', 'ChapterFlagEnabled',
              'ChapterDisplay', 'ChapterAtom', *PLAYLIST_TAGS}
READ_ONLY_REASON = ('This chapter set links to other files, or has a chapter track or chapter commands. The editor '
                    'keeps it exactly as it is, but cannot change it yet.')


# ---------------------------------------------------------------- languages (BCP 47, checked in language_tags.py)

@lru_cache(maxsize=1)
def _language_table():
    """(every tag in the app's display list in lower case,): the names in language-names.txt are for display only;
    whether a tag is valid is decided by `language_tags` against the IANA registry (D-125)."""
    tags = set()
    path = Path(__file__).with_name('language-names.txt')
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        keys = [key.strip().casefold() for key in line.partition('=')[0].split(',')]
        tags.update(key for key in keys if re.fullmatch(r'[a-z]{2,8}(?:-[a-z0-9]{1,8})*', key))
    return (tags,)


def valid_language(tag):
    """True when the tag is a well-formed BCP 47 tag whose parts are all in the IANA registry."""
    return isinstance(tag, str) and language_tags.check(tag)


def case_tag(tag):
    """The stored form of a tag (en-ZA, zh-Hant-TW, hbs as sh). A tag that is not valid is returned as it was."""
    try:
        return language_tags.canonical(tag or 'und')
    except ValueError:
        return str(tag or 'und')


def primary(tag):
    return str(tag).casefold().split('-')[0]


def iso_639_2(tag, terminologic=False):
    """The three-letter ISO 639-2 code of a tag: its language's own, else its macrolanguage's, else 'und' (the
    full tag is then carried by the BCP 47 tag alone, which is what MKVToolNix does; D-125)."""
    return language_tags.legacy_code(tag, 'terminologic' if terminologic else 'bibliographic')


def says_more(tag):
    """True when a tag says more than its three-letter code can: a region, script or variant, or a language with no
    ISO 639-2 code of its own (yue, sh). MP4 and MOV then get an `elng` box with the full tag (D-124)."""
    canonical = case_tag(tag)
    return canonical != 'und' and tag_from_iso(iso_639_2(canonical, True)) != canonical


def tag_from_iso(code):
    """The tag for a three-letter code read from a file ('eng' gives 'en'), or 'und'."""
    return language_tags.tag_from_code(code)


# ---------------------------------------------------------------- times

def parse_time(text):
    """Nanoseconds from 'h:mm:ss', 'h:mm:ss.mmm' (up to nine decimals) or 'mm:ss.mmm'. ValueError otherwise."""
    found = re.fullmatch(r'(?:(\d{1,4}):)?(\d{1,2}):(\d{2})(?:[.,](\d{1,9}))?', str(text).strip())
    if not found:
        # D-235: the parser takes up to nine decimal places, so the message says so.
        raise ValueError(f'"{str(text).strip()[:40]}" is not a time. Use hours:minutes:seconds, with up to nine '
                         'decimal places, such as 0:41.174 or 0:00:41.174000000.')
    hours, minutes, seconds, fraction = found.groups()
    if int(minutes) > 59 and hours is not None or int(seconds) > 59:
        raise ValueError(f'"{found.group(0)}" is not a time: minutes and seconds go up to 59.')
    total = int(hours or 0) * 3600 + int(minutes) * 60 + int(seconds)
    return total * NS + int((fraction or '').ljust(9, '0') or 0)


def format_time(nanoseconds, places=3):
    """'h:mm:ss.mmm' (places 3) or 'hh:mm:ss.nnnnnnnnn' (places 9), cut, not rounded."""
    nanoseconds = max(int(nanoseconds), 0)
    seconds, rest = divmod(nanoseconds, NS)
    fraction = f'{rest:09d}'[:places]
    text = f'{seconds // 3600}:{seconds // 60 % 60:02d}:{seconds % 60:02d}'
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
        return PER_SECOND[output]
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
        return f'{nanoseconds / 1e6:.1f} ms'
    # 100 ns up to 0.1 ms reads best in microseconds (written out, so the line stays plain ASCII).
    if nanoseconds >= 100:
        return f'{nanoseconds / 1e3:.1f} microseconds'
    # Anything smaller is shown as it is.
    return f'{nanoseconds} nanoseconds'


def rounding_note(times, output):
    """One plain line saying how many chapter times the output rounds and by how much, or None when it changes none.

    D-235 point 5: rounding is told, not asked (a note, not a loss item; D-056, D-057), as one line for the whole list
    (D-091). The same text is used by the checks pane, the Run Log and the OGM export message."""
    # Matroska rounds nothing, so there is nothing to tell.
    if per_second(output) == NS:
        return None
    # How many times move and how far.
    count, largest = rounding_summary(times, output)
    # Nothing moves: no note, so a file whose times are already whole units says nothing.
    if not count:
        return None
    # The unit in words: MP3, FLAC, Ogg and OGM keep thousandths; the MP4 family keeps 1/90,000 of a second.
    unit = 'thousandth of a second' if per_second(output) == 1000 else '1/90,000 of a second'
    # One sentence, singular or plural.
    return (f'{count} chapter time{"s are" if count != 1 else " is"} rounded to the nearest {unit}, which is what '
            f'{OUTPUT_NAMES[output]} files keep (largest change {_size_words(largest)}).')


def matroska_time(nanoseconds):
    seconds, rest = divmod(int(nanoseconds), NS)
    return f'{seconds // 3600:02d}:{seconds // 60 % 60:02d}:{seconds % 60:02d}.{rest:09d}'


def seconds_to_ns(value):
    """Whole nanoseconds from a Fraction or number of seconds, to the nearest."""
    return round(Fraction(value) * NS)


# ---------------------------------------------------------------- reading and writing Matroska chapter XML

def _text(element, tag, default=''):
    found = element.find(tag)
    return (found.text or '').strip() if found is not None else default


def _flag(element, tag, default):
    found = element.find(tag)
    if found is None:
        return default
    text = (found.text or '').strip()
    if text not in ('0', '1'):
        raise ValueError(f'{tag} must be 0 or 1, not "{text[:20]}".')
    return text == '1'


def _number(element, tag, limit=2 ** 64 - 1):
    found = element.find(tag)
    if found is None:
        return None
    text = (found.text or '').strip()
    if not text.isdigit() or int(text) > limit:
        raise ValueError(f'{tag} must be a whole number, not "{text[:20]}".')
    return int(text)


def _xml(element):
    return ElementTree.tostring(element, encoding='unicode')


def _names(parent, string_tag, wrapper, default_code='und'):
    names = []
    for display in parent.findall(wrapper):
        language = (_text(display, 'ChapLanguageIETF') or _text(display, 'EditionLanguageIETF')
                    or tag_from_iso(_text(display, 'ChapterLanguage', default_code)))
        entry = {'name': _text(display, string_tag), 'language': case_tag(language)}
        if display.find('ChapterCountry') is not None:
            entry['country'] = _text(display, 'ChapterCountry')
        names.append(entry)
    return names


def _read_atom(element, depth, counter, default_code='und'):
    if depth > MAX_DEPTH + 8:
        raise ValueError('The chapters are nested too deeply.')
    counter[0] += 1
    if counter[0] > MAX_CHAPTERS:
        raise ValueError('There are too many chapters.')
    if element.find('ChapterTimeStart') is None:
        raise ValueError('A chapter has no start time.')
    end = element.find('ChapterTimeEnd')
    segment = _text(element, 'ChapterSegmentUID')
    if segment and not re.fullmatch(r'(?:[0-9a-fA-F]{2}[ ]?)+', segment):
        raise ValueError('A chapter segment UID is not hexadecimal.')
    return {'uid': _number(element, 'ChapterUID') or 0,
            'start': parse_time(_text(element, 'ChapterTimeStart')),
            'end': parse_time(end.text) if end is not None and (end.text or '').strip() else None,
            'hidden': _flag(element, 'ChapterFlagHidden', False),
            'enabled': _flag(element, 'ChapterFlagEnabled', True),
            'names': _names(element, 'ChapterString', 'ChapterDisplay', default_code),
            'segmentUid': segment.replace(' ', '').casefold() or None,
            'segmentEditionUid': _number(element, 'ChapterSegmentEditionUID'),
            'extra': [_xml(child) for child in element if child.tag not in KNOWN_ATOM],
            'children': [_read_atom(child, depth + 1, counter, default_code) for child in element.findall('ChapterAtom')]}


# Whether a set must stay read-only and be written back byte for byte (D-119, D-238).
# Only a segment link, a chapter track or a chapter command makes a set read-only. A same-file ordered set (the
# ordered flag alone) is editable: its stored order is its play order and the editor never sorts it.
def _is_playlist(element):
    # Any of the four tags anywhere inside the set (the tags of a link, a track or a command) means read-only.
    return any(next(element.iter(tag), None) is not None for tag in PLAYLIST_TAGS)


def from_matroska_xml(data, origin='mkv'):
    """A document from Matroska chapter XML (bytes or text, or an Element). Empty input is an empty document."""
    if isinstance(data, (bytes, str)):
        text = data.encode('utf-8') if isinstance(data, str) else data
        text = text.removeprefix(b'\xef\xbb\xbf').strip()
        if len(text) > MAX_TEXT:
            raise ValueError('The chapter file is too large.')
        if not text:
            return {'origin': origin, 'editions': []}
        try:
            root = safe_xml.fromstring(text)
        except ElementTree.ParseError as error:
            raise ValueError(f'The chapter XML cannot be read: {error}.') from None
        except (LookupError, UnicodeError):
            raise ValueError('The chapter XML states a text encoding that cannot be read.') from None
    else:
        root = data
    if root is None:
        return {'origin': origin, 'editions': []}
    if root.tag != 'Chapters':
        raise ValueError('This XML is not a Matroska chapter file (its first element is not Chapters).')
    counter, editions = [0], []
    for element in root.findall('EditionEntry'):
        edition = {'uid': _number(element, 'EditionUID') or 0, 'default': _flag(element, 'EditionFlagDefault', False),
                   'hidden': _flag(element, 'EditionFlagHidden', False),
                   'ordered': _flag(element, 'EditionFlagOrdered', False),
                   'names': _names(element, 'EditionString', 'EditionDisplay'),
                   'readOnly': False, 'readOnlyReason': None, 'raw': None,
                   'extra': [_xml(child) for child in element if child.tag not in KNOWN_EDITION]}
        if _is_playlist(element):
            edition.update(readOnly=True, readOnlyReason=READ_ONLY_REASON, raw=_xml(element))
        edition['chapters'] = [_read_atom(child, 1, counter, 'eng' if origin == 'webm' else 'und')
                               for child in element.findall('ChapterAtom')]
        editions.append(edition)
    return {'origin': origin, 'editions': editions}


def _add(parent, tag, value):
    child = ElementTree.SubElement(parent, tag)
    child.text = str(value)
    return child


def _write_names(parent, names, wrapper, string_tag, language_tag):
    for entry in names:
        display = ElementTree.SubElement(parent, wrapper)
        _add(display, string_tag, entry['name'])
        language = case_tag(entry.get('language') or 'und')
        if language_tag == 'ChapterLanguage':
            _add(display, 'ChapterLanguage', iso_639_2(language))
            _add(display, 'ChapLanguageIETF', language)
            if entry.get('country'):
                _add(display, 'ChapterCountry', entry['country'])
        else:
            _add(display, 'EditionLanguageIETF', language)


def _write_atom(parent, chapter):
    atom = ElementTree.SubElement(parent, 'ChapterAtom')
    if chapter.get('uid'):
        _add(atom, 'ChapterUID', chapter['uid'])
    _add(atom, 'ChapterTimeStart', matroska_time(chapter['start']))
    if chapter.get('end') is not None:
        _add(atom, 'ChapterTimeEnd', matroska_time(chapter['end']))
    if chapter.get('hidden'):
        _add(atom, 'ChapterFlagHidden', 1)
    if not chapter.get('enabled', True):
        _add(atom, 'ChapterFlagEnabled', 0)
    if chapter.get('segmentUid'):
        _add(atom, 'ChapterSegmentUID', chapter['segmentUid'])
    if chapter.get('segmentEditionUid') is not None:
        _add(atom, 'ChapterSegmentEditionUID', chapter['segmentEditionUid'])
    _write_names(atom, chapter.get('names', []), 'ChapterDisplay', 'ChapterString', 'ChapterLanguage')
    for extra in chapter.get('extra', []):
        atom.append(safe_xml.fromstring(extra))
    for child in chapter.get('children', []):
        _write_atom(atom, child)


def to_matroska_xml(document):
    """The Matroska chapter XML (an Element) for a document. Read-only sets are written exactly as read. Exactly one
    editable set is the default (the first marked one, else the first), unless a read-only one is marked default."""
    root = ElementTree.Element('Chapters')
    editions = document['editions']
    # A read-only set is written as it was, with its own default flag. When it is the default, no other set is.
    fixed_default = any(e.get('readOnly') and e.get('raw') and e.get('default') for e in editions)
    marked = None if fixed_default else next((e for e in editions if e.get('default') and not e.get('readOnly')),
                                             next((e for e in editions if not e.get('readOnly')), None))
    for edition in editions:
        if edition.get('readOnly') and edition.get('raw'):
            root.append(safe_xml.fromstring(edition['raw']))
            continue
        element = ElementTree.SubElement(root, 'EditionEntry')
        if edition.get('uid'):
            _add(element, 'EditionUID', edition['uid'])
        _add(element, 'EditionFlagHidden', int(bool(edition.get('hidden'))))
        _add(element, 'EditionFlagDefault', int(edition is marked))
        if edition.get('ordered'):
            _add(element, 'EditionFlagOrdered', 1)
        _write_names(element, edition.get('names', []), 'EditionDisplay', 'EditionString', 'EditionLanguageIETF')
        for extra in edition.get('extra', []):
            element.append(safe_xml.fromstring(extra))
        for chapter in edition['chapters']:
            _write_atom(element, chapter)
    return root


def matroska_xml_text(document):
    root = to_matroska_xml(document)
    ElementTree.indent(root) if hasattr(ElementTree, 'indent') else None
    return ElementTree.tostring(root, encoding='unicode')


# ---------------------------------------------------------------- walking and editing the model

def walk(chapters, path=()):
    """(path of positions, chapter, siblings) for every chapter, parents first."""
    for position, chapter in enumerate(chapters):
        yield (*path, position), chapter, chapters
        yield from walk(chapter.get('children', []), (*path, position))


def every_chapter(document):
    for number, edition in enumerate(document['editions']):
        for path, chapter, siblings in walk(edition['chapters']):
            yield number, path, chapter, siblings


def count_chapters(document):
    return sum(1 for _ in every_chapter(document))


def used_uids(document, tag_targets=()):
    """Every UID the document uses, plus the UIDs that tags in the file point at (`tag_targets`, F4 of #392, D-240).

    A new UID must avoid the tag targets too: a chapter or edition that was given a UID some tag already points at
    would silently pick that tag up. `tag_targets` is any iterable of whole numbers (see `tag_target_uids`); zero
    and missing values are ignored, as they are for the document's own UIDs."""
    # UIDs of the editions themselves (a missing one reads as None and is dropped below).
    uids = {edition.get('uid') for edition in document['editions']}
    # UIDs of every chapter at every depth.
    uids.update(chapter.get('uid') for *_, chapter, _ in every_chapter(document))
    # UIDs that tags aim at; whole numbers only, so a stray text value cannot join the set.
    uids.update(uid for uid in tag_targets if isinstance(uid, int) and not isinstance(uid, bool))
    # Zero means "none yet" and is never a used UID.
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


def new_uid(used, rng=None):
    """A random non-zero 64-bit UID that is not in used (and adds it)."""
    rng = rng or random.SystemRandom()
    while True:
        uid = rng.getrandbits(64)
        if uid and uid not in used:
            used.add(uid)
            return uid


def fill_uids(document, rng=None, tag_targets=()):
    """Give a UID to every edition and chapter that has none; keep every existing one.

    `tag_targets` (see `used_uids`) are UIDs the new ones must also avoid."""
    # Every UID already taken, including the ones tags point at (F4 of #392).
    used = used_uids(document, tag_targets)
    for edition in document['editions']:
        edition['uid'] = edition.get('uid') or new_uid(used, rng)
    for *_, chapter, _ in every_chapter(document):
        chapter['uid'] = chapter.get('uid') or new_uid(used, rng)
    return document


def new_chapter(start, names=None, uid=0, end=None):
    return {'uid': uid, 'start': int(start), 'end': end, 'hidden': False, 'enabled': True,
            'names': names or [], 'segmentUid': None, 'segmentEditionUid': None, 'extra': [], 'children': []}


def new_edition(chapters=None, default=False, uid=0):
    return {'uid': uid, 'default': default, 'hidden': False, 'ordered': False, 'names': [], 'readOnly': False,
            'readOnlyReason': None, 'raw': None, 'extra': [], 'chapters': chapters or []}


def sort_chapters(chapters):
    """Time order within every parent, recursively (stable, so equal starts keep their order)."""
    chapters.sort(key=lambda chapter: chapter['start'])
    for chapter in chapters:
        sort_chapters(chapter.get('children', []))


def duplicate(item, used):
    """A deep copy of an edition or chapter, with new UIDs everywhere."""
    clone = copy.deepcopy(item)
    clone['uid'] = new_uid(used)
    for child in clone.get('chapters', []) or []:
        _renew(child, used)
    for child in clone.get('children', []) or []:
        _renew(child, used)
    return clone


def _renew(chapter, used):
    chapter['uid'] = new_uid(used)
    for child in chapter.get('children', []):
        _renew(child, used)


LARGEST_TIME = 2 ** 62   # nanoseconds: far past any file, and a whole number every reader of the chapters can hold


def _within(value):
    if abs(value) > LARGEST_TIME:
        raise ValueError('That change would make a chapter time larger than any file can have. Nothing was changed.')
    return value


def shift_times(chapters, offset):
    _within(offset)
    for _, chapter, _ in walk(chapters):
        chapter['start'] = _within(chapter['start'] + offset)
        if chapter.get('end') is not None:
            chapter['end'] = _within(chapter['end'] + offset)


def stretch_times(chapters, factor):
    factor = Fraction(factor)
    if factor <= 0:
        raise ValueError('The factor must be more than zero.')
    for _, chapter, _ in walk(chapters):
        chapter['start'] = _within(round(chapter['start'] * factor))
        if chapter.get('end') is not None:
            chapter['end'] = _within(round(chapter['end'] * factor))


def set_language(chapters, language):
    if not valid_language(language):
        raise ValueError(f'"{language}" is not a language in the list.')
    for _, chapter, _ in walk(chapters):
        for name in chapter['names']:
            name['language'] = language


def renumber(chapters, pattern, first=1):
    """Name every chapter of one list by a pattern with {n} (position) in its first name's language."""
    for number, chapter in enumerate(chapters, first):
        text = pattern.replace('{n}', str(number)).replace('{nn}', f'{number:02d}').replace('{nnn}', f'{number:03d}')
        if chapter['names']:
            chapter['names'][0]['name'] = text
        else:
            chapter['names'].append({'name': text, 'language': 'und'})


def generate_sub_chapters(parent, step=None, parts=None, pattern='Chapter {n}', language='und', used=None):
    """Add sub-chapters inside parent at a regular step (nanoseconds) or as a count of equal parts. The parent needs
    an end. Replaces nothing; existing children stay and the list is put in time order."""
    if parent.get('end') is None or parent['end'] <= parent['start']:
        raise ValueError('The chapter needs an end time after its start before sub-chapters can be generated.')
    length = parent['end'] - parent['start']
    if bool(step) == bool(parts):
        raise ValueError('Give either a step or a number of parts.')
    step = Fraction(length, parts) if parts else Fraction(step)
    if step <= 0 or length / step > 10_000:
        raise ValueError('That step would make no sub-chapters, or more than 10 000.')
    used = used if used is not None else set()
    number, at = 1, Fraction(parent['start'])
    while at < parent['end']:
        end = min(Fraction(parent['end']), at + step)
        text = pattern.replace('{n}', str(number)).replace('{nn}', f'{number:02d}').replace('{nnn}', f'{number:03d}')
        parent['children'].append(new_chapter(round(at), [{'name': text, 'language': language}],
                                              new_uid(used) if used is not None else 0, round(end)))
        number, at = number + 1, at + step
    sort_chapters(parent['children'])


# ---------------------------------------------------------------- exact times from frames

def frame_time(presentation_times, frame):
    """Nanoseconds of picture number `frame` (from 0, in display order), from the file's own presentation times
    (Fractions of a second). The times are sorted here, so B-frame order does not matter. ValueError when the
    picture does not exist."""
    times = sorted(presentation_times)
    if not isinstance(frame, int) or isinstance(frame, bool) or not 0 <= frame < len(times):
        raise ValueError(f'The file has no picture number {frame}. It has {len(times)} pictures.')
    return seconds_to_ns(times[frame])


def resolve_times(document, frames=None):
    """Turn any time written as {'frame': N} or {'ms': T} into whole nanoseconds. `frames` is a function from a
    picture number to nanoseconds (None for a file without pictures, which then refuses frame numbers)."""
    for *_, chapter, _ in every_chapter(document):
        for key in ('start', 'end'):
            value = chapter.get(key)
            if isinstance(value, dict):
                if 'frame' in value:
                    if frames is None:
                        raise ValueError('This file has no pictures, so a time cannot be given as a picture number.')
                    chapter[key] = frames(value['frame'])
                elif ('ms' in value and isinstance(value['ms'], (int, float)) and not isinstance(value['ms'], bool)
                      and abs(value['ms']) < 1e12 and value['ms'] == value['ms']):   # not NaN, Infinity or absurd
                    chapter[key] = round(Fraction(value['ms']) * 1_000_000)
                else:
                    raise ValueError('A chapter time must be nanoseconds, {"frame": N} or {"ms": T}.')
            elif value is not None and (not isinstance(value, int) or isinstance(value, bool)):
                raise ValueError('A chapter time must be a whole number of nanoseconds.')
    return document


def end_of_frame(frame_times, frame, duration=None):
    """The time at which picture number `frame` stops being shown: the next picture's time, or the file's end."""
    times = sorted(frame_times)
    if frame + 1 < len(times):
        return seconds_to_ns(times[frame + 1])
    return duration


def snap_to_frame(frame_times_ns, time):
    """The nearest picture time to a time (the earlier one when two are equally near)."""
    best, distance = None, None
    for candidate in frame_times_ns:
        gap = abs(candidate - time)
        if distance is None or gap < distance:
            best, distance = candidate, gap
        elif candidate > time:
            break
    return best if best is not None else time


# ---------------------------------------------------------------- checks (section 6.5)

def _problem(level, code, message, path=None, fix=None, edition=None):
    return {'level': level, 'code': code, 'message': message, 'edition': edition, 'path': list(path or []),
            'fix': fix}


def _label(chapter, path):
    name = next((entry['name'] for entry in chapter.get('names', []) if entry.get('name')), '')
    where = '.'.join(str(number + 1) for number in path)
    return f'Chapter {where}' + (f' "{name}"' if name else '')


def check(document, output='mkv', duration=None, frame_ns=None, frame_times=None):
    """The problems that block or warn before a save. Errors block Save, warnings do not.

    output is the format the list will be written to ('mkv', 'webm', 'mp4', 'm4a', 'mov', 'mp3', 'ogg', 'flac');
    duration is the file's length and frame_ns one picture's length (None for sound-only files, which use 1 ms).
    frame_times is an optional sorted list of picture times in nanoseconds for the "not on a frame" warning.
    """
    problems = []
    plain_output = output not in MATROSKA_FAMILY
    if output == 'webm' and any(edition.get('names') or edition.get('hidden') for edition in document['editions']):
        problems.append(_problem('warning', 'webm-details', 'A WebM file does not keep the names or flags of chapter '
                                 'sets, the default set, or the region of a name\'s language.'))
    shortest = frame_ns or 1_000_000
    uids = {}
    on_frame = set(frame_times) if frame_times else None
    # The one set a one-list format receives (the first set that is not ordered, D-241); the others are left out.
    written_number = plain_edition(document)[0]
    for number, edition in enumerate(document['editions']):
        if edition.get('uid'):
            uids.setdefault(edition['uid'], []).append(('edition', number))
        elif edition.get('uid') == 0 and not edition.get('readOnly') and edition.get('uid') is not None and False:
            pass
        if edition.get('readOnly'):
            continue
        if not edition['chapters']:
            problems.append(_problem('error', 'empty-edition', f'Chapter set {number + 1} has no chapters.',
                                     fix='remove-edition', edition=number))
        if plain_output and number != written_number:
            problems.append(_problem('warning', 'edition-left-out',
                                     f'Chapter set {number + 1} is left out of {output.upper()} files.',
                                     edition=number))
        if edition.get('ordered'):
            # An ordered set is a play list: its own rules replace the time-order rules of a simple set (D-238). The
            # import is inside the function because ordered_editions imports this module.
            import ordered_editions
            problems.extend(ordered_editions.ordered_problems(edition, duration, number=number))
        else:
            _check_list(problems, edition['chapters'], (), number, plain_output, output, shortest, duration, uids,
                        on_frame, None)
        if (len(edition['names']) != len({primary_key(n) for n in edition['names']})):
            problems.append(_problem('error', 'duplicate-language', f'Chapter set {number + 1} has two names in one '
                                     'language.', edition=number))
    for uid, owners in uids.items():
        if len(owners) > 1:
            for owner in owners:
                problems.append(_problem('error', 'duplicate-uid', f'The identifier {uid} is used more than once.',
                                         path=owner[1] if isinstance(owner[1], (list, tuple)) else None,
                                         fix='new-uid', edition=owner[2] if len(owner) > 2 else owner[1]))
    if plain_output:
        _rounding_collisions(problems, document, output)
    _picture_problems(problems, document, output, frame_ns)
    if plain_output and output in MP4_FAMILY and count_chapters(document) > NERO_LIMIT:
        problems.append(_problem('warning', 'too-many-for-nero',
                                 f'More than {NERO_LIMIT} chapters: the chapter list that older players read is left '
                                 'out; the chapter track holds them all.'))
    return problems


def _rounding_collisions(problems, document, output):
    """Add an error for each chapter whose saved start equals the one before it, though its stored start differs (D-235).

    Rounding keeps order, so chapters cannot swap; but two starts less than one unit apart round to the same unit and
    the format could not tell them apart (the MP4 writer refuses them, MP3 would write two chapters at one
    millisecond). Only the chapters the output really writes are compared (`plain_chapters`). Exactly equal stored
    starts are already reported as 'same-start', so they are not repeated here. An MP3 chapter whose end rounds to
    its start is reported too. No automatic fix is offered: moving a chapter could take it off its picture."""
    # The chapters this output writes, in the order it writes them.
    written = plain_chapters(document)
    # Nothing to compare when the first set is empty.
    if not written:
        return
    # How many of the format's units make a second, and the words that name one unit in the message.
    per_sec = per_second(output)
    unit = 'a thousandth of a second' if per_sec == 1000 else '1/90,000 of a second'
    plural = 'thousandths of a second' if per_sec == 1000 else '1/90,000 of a second'
    # The saved start of each written chapter, in units. MP4 files start their first chapter at 0 (D-090).
    keys = [0 if output in MP4_FAMILY and position == 0 else units(chapter['start'], per_sec)
            for position, chapter in enumerate(written)]
    # Where each written chapter sits in the first set's own list, for the "Chapter 3" numbers shown to the person.
    own = (plain_edition(document)[1] or {'chapters': []})['chapters']
    # Compare each chapter with the one before it (rounding keeps order, so equal keys are always neighbours).
    for position in range(1, len(written)):
        before, chapter = written[position - 1], written[position]
        # Equal saved starts but different stored starts: the rounding made them one.
        if keys[position] == keys[position - 1] and chapter['start'] != before['start']:
            first_at = next(number for number, item in enumerate(own) if item is before)
            second_at = next(number for number, item in enumerate(own) if item is chapter)
            shown = format_time(saved_time(chapter['start'], output) if keys[position] else 0, places_for(output))
            first_label, second_label = _label(before, (first_at,)), _label(chapter, (second_at,))
            problems.append(_problem(
                'error', 'same-start-after-rounding',
                f'{first_label} and {second_label[0].lower()}{second_label[1:]} would both start at {shown} in '
                f'{OUTPUT_NAMES[output]} files, which keep {plural}. Move one of them by at least {unit}.',
                (second_at,), edition=0))
    # MP3 is the one format with its own end times: an end that rounds onto its start is a chapter of no length.
    if output == 'mp3':
        for chapter in written:
            end = chapter.get('end')
            if end is not None and end > chapter['start'] and units(end, per_sec) == units(chapter['start'], per_sec):
                at = next(number for number, item in enumerate(own) if item is chapter)
                problems.append(_problem(
                    'error', 'same-start-after-rounding',
                    f'{_label(chapter, (at,))} would start and end at {format_time(saved_time(end, output), 3)} in MP3 '
                    f'files, which keep {plural}. Move its end by at least {unit}.', (at,), edition=0))


# Formats with no place for a picture that belongs to one chapter (D-125): MKV by the owner's answer (an attached picture
# would be shown as cover art by FFmpeg-based players), WebM, FLAC and Ogg because no field exists.
NO_PICTURE_OUTPUTS = ('mkv', 'webm', 'mka', 'flac', 'ogg')
PICTURE_WARNING_BYTES = 50_000_000


def _picture_problems(problems, document, output, frame_ns):
    pictured = [(number, path, chapter) for number, path, chapter, _ in every_chapter(document) if chapter.get('picture')]
    if not pictured:
        return
    if output in NO_PICTURE_OUTPUTS:
        problems.append(_problem('warning', 'pictures-not-kept', f'{len(pictured)} chapter picture(s) cannot be kept in '
                                 f'{output.upper()} files; they are listed before saving.'))
        return
    for number, path, chapter in pictured:
        if number > 0 or len(path) > 1:
            problems.append(_problem('warning', 'picture-not-kept', f'The picture of {_label(chapter, path)} is left out: '
                                     f'{output.upper()} files keep pictures for the first set\'s top-level chapters '
                                     'only.', path, edition=number))
    total = sum(chapter['picture'].get('bytes', 0) for *_, chapter in pictured if isinstance(chapter['picture'], dict))
    if total > PICTURE_WARNING_BYTES:
        problems.append(_problem('warning', 'pictures-large', f'Chapter pictures add about {total / 1e6:.0f} MB to the '
                                 'file.'))
    if output in MP4_FAMILY and plain_edition(document)[1] is not None:
        top = [chapter for chapter in plain_edition(document)[1]['chapters']
               if not (chapter.get('hidden') or not chapter.get('enabled', True))]
        with_picture = sum(1 for chapter in top if chapter.get('picture'))
        if top and 0 < with_picture < len(top):
            # Measured with Apple's reader (plan section 11): a chapter with no picture shows the one before it.
            problems.append(_problem('error', 'mixed-pictures', 'Some chapters have a picture and some do not. Apple\'s '
                                     'players would show the picture of the chapter before for each chapter without one.',
                                     fix='remove-pictures' if frame_ns is None else 'first-frames'))


def primary_key(name):
    return str(name.get('language') or 'und').casefold()


def _check_list(problems, chapters, path, edition, plain_output, output, shortest, duration, uids, on_frame, parent):
    seen_starts = {}
    for position, chapter in enumerate(chapters):
        here = (*path, position)
        label = _label(chapter, here)
        start, end = chapter['start'], chapter.get('end')
        if chapter.get('uid') == 0:
            problems.append(_problem('error', 'zero-uid', f'{label} has no identifier.', here, 'new-uid', edition))
        elif chapter.get('uid') is not None:
            uids.setdefault(chapter['uid'], []).append(('chapter', here, edition))
        if start < 0:
            problems.append(_problem('error', 'start-before-zero', f'{label} starts before the beginning of the file.',
                                     here, edition=edition))
        if duration is not None and start >= duration:
            problems.append(_problem('error', 'start-after-end', f'{label} starts after the end of the file.', here,
                                     edition=edition))
        if end is not None and end <= start:
            problems.append(_problem('error', 'end-not-after-start', f'{label} ends at or before its start.', here,
                                     edition=edition))
        elif end is not None and end - start < shortest:
            problems.append(_problem('error', 'too-short', f'{label} is shorter than one picture.', here,
                                     edition=edition))
        if start in seen_starts:
            problems.append(_problem('error', 'same-start', f'{label} starts at the same time as another chapter in the '
                                     'same list.', here, edition=edition))
        seen_starts[start] = here
        if position + 1 < len(chapters) and end is not None and end > chapters[position + 1]['start'] >= start:
            level = 'error' if output in MP4_FAMILY else 'warning'
            problems.append(_problem(level, 'overlaps-next', f'{label} runs past the start of the next chapter.', here,
                                     'end-at-next-start', edition))
        if parent is not None:
            outside = (start < parent['start'] or (parent.get('end') is not None and
                                                   (start >= parent['end'] or (end is not None and end > parent['end']))))
            if outside:
                problems.append(_problem('error', 'outside-parent', f'{label} is not inside its parent chapter\'s '
                                         'times.', here, 'fit-in-parent', edition))
        if not any(entry.get('name', '').strip() for entry in chapter.get('names', [])):
            # Matroska allows a chapter with no name, so an untouched one must not block a save; the other formats
            # need a name to write.
            problems.append(_problem('error' if plain_output else 'warning', 'no-name', f'{label} has no name.', here,
                                     'name-it', edition))
        seen_languages = set()
        for entry in chapter.get('names', []):
            language = entry.get('language') or 'und'
            if not valid_language(language):
                problems.append(_problem('error', 'bad-language', f'{label} has a name in "{language}", which is not '
                                         'in the language list.', here, edition=edition))
            elif language.casefold() in seen_languages:
                problems.append(_problem('error', 'duplicate-language', f'{label} has two names in one language.',
                                         here, edition=edition))
            seen_languages.add(language.casefold())
            if any((unicodedata.category(c) == 'Cc' and c != '\t') or unicodedata.category(c) in ('Zl', 'Zp')
                   for c in entry.get('name', '')):
                problems.append(_problem('error', 'bad-name', f'{label} has a name with a line break, a paragraph break '
                                         'or a control character.', here, edition=edition))
        if on_frame is not None and start not in on_frame:
            problems.append(_problem('warning', 'not-on-a-frame', f'{label} does not start on a picture.', here,
                                     'snap-to-frame', edition))
        if plain_output and chapter.get('children'):
            problems.append(_problem('warning', 'nesting-left-out', f'The sub-chapters of {label} are left out of '
                                     f'{output.upper()} files.', here, edition=edition))
        if output == 'webm' and (chapter.get('hidden') or not chapter.get('enabled', True)):
            problems.append(_problem('error', 'webm-hidden', f'{label} is hidden or disabled, which a WebM file cannot '
                                     'hold. Show or enable it, or save an MKV file instead.', here, edition=edition))
        if plain_output and (chapter.get('hidden') or not chapter.get('enabled', True)):
            problems.append(_problem('warning', 'hidden-left-out', f'{label} is hidden or disabled, so it is left out '
                                     f'of {output.upper()} files.', here, edition=edition))
        if len(path) + 1 >= MAX_DEPTH and chapter.get('children'):
            problems.append(_problem('error', 'too-deep', f'{label} is nested more than {MAX_DEPTH} levels deep.', here,
                                     edition=edition))
        _check_list(problems, chapter.get('children', []), here, edition, plain_output, output, shortest, duration, uids,
                    on_frame, chapter)


def blocking(problems):
    return [problem for problem in problems if problem['level'] == 'error']


def apply_fix(document, problem, frame_times=None):
    """Apply the safe fix a problem offers, in place. ValueError when the problem has none."""
    fix, edition = problem.get('fix'), problem.get('edition')
    if fix == 'remove-edition':
        del document['editions'][edition]
        return document
    if fix == 'remove-pictures':
        for *_, chapter, _ in every_chapter(document):
            chapter.pop('picture', None)
        return document
    if fix == 'remove-picture':
        _chapter_at(document, edition, problem['path']).pop('picture', None)
        return document
    if fix == 'first-frames':
        raise ValueError('Taking the first frame of each chapter needs the file; use the editor\'s command for it.')
    if fix == 'new-uid':
        used = used_uids(document)
        target = _chapter_at(document, edition, problem['path']) if problem['path'] else document['editions'][edition]
        target['uid'] = new_uid(used)
        return document
    chapter = _chapter_at(document, edition, problem['path'])
    siblings = _siblings_at(document, edition, problem['path'])
    position = problem['path'][-1]
    if fix == 'end-at-next-start':
        chapter['end'] = siblings[position + 1]['start']
    elif fix == 'name-it':
        chapter['names'].append({'name': f'Chapter {position + 1:02d}', 'language': 'und'}) if not chapter['names'] \
            else chapter['names'][0].__setitem__('name', f'Chapter {position + 1:02d}')
    elif fix == 'fit-in-parent':
        parent = _chapter_at(document, edition, problem['path'][:-1])
        chapter['start'] = min(max(chapter['start'], parent['start']), (parent['end'] or chapter['start']) - 1)
        if chapter.get('end') is not None and parent.get('end') is not None:
            chapter['end'] = min(chapter['end'], parent['end'])
    elif fix == 'snap-to-frame':
        if not frame_times:
            raise ValueError('The picture times are needed to snap a chapter to a picture.')
        chapter['start'] = snap_to_frame(frame_times, chapter['start'])
    else:
        raise ValueError('That problem has no safe fix.')
    return document


def _siblings_at(document, edition, path):
    chapters = document['editions'][edition]['chapters']
    for position in path[:-1]:
        chapters = chapters[position]['children']
    return chapters


def _chapter_at(document, edition, path):
    return _siblings_at(document, edition, path)[path[-1]]


# ---------------------------------------------------------------- what an output cannot hold (D-113, D-119, D-120, D-121)

def _first_name(item):
    return next((entry['name'] for entry in item.get('names', []) if entry.get('name')), '')


def _descendants(chapter):
    return sum(1 + _descendants(child) for child in chapter.get('children', []))


def losses_for(document, output):
    """(phrases, notes). phrases are the loss phrases (see loss_items.classify) for what `output` cannot hold; notes
    are Run Log lines for what is changed without asking (a gap closed, a first chapter moved: D-056, D-057, D-090).
    Nothing is lost in a Matroska output."""
    phrases, notes = [], []
    if not document['editions']:
        return phrases, notes
    if output != 'mp3':
        held = sum(1 for _, _, chapter, _ in every_chapter(document) if chapter.get('id3'))
        if held:
            phrases.append(f'chapter pictures: the pictures and links of {held} chapter(s) left out')
    else:
        seen = set()
        for position, chapter in enumerate(plain_chapters(document), 1):
            key = chapter.get('id3Element')
            if chapter.get('id3') and (not key or key in seen):
                name = _first_name(chapter) or f'number {position}'
                phrases.append(f'chapter pictures: chapter {position} ({name}) is a copy, so its picture and link are '
                               'left out; only the original chapter keeps them')
            if key:
                seen.add(key)
    for number, path, chapter, _ in every_chapter(document):
        if not chapter.get('picture'):
            continue
        # One loss item for each picture left out (D-125): all of them where the format has no place for one, and the
        # nested and later-edition ones where only the first set's top level is kept.
        if output in NO_PICTURE_OUTPUTS or number > 0 or len(path) > 1:
            where = '.'.join(str(step + 1) for step in path)
            name = _first_name(chapter)
            phrases.append(f'chapter picture: the picture of chapter {where} ({name or "no name"}) in set {number + 1} '
                           'is left out')
    if output == 'webm':
        # mkvpropedit writes only the three-letter ChapterLanguage into WebM (#243), so the rest of the tag is lost.
        shown = set()
        for _, _, chapter, _ in every_chapter(document):
            for entry in chapter.get('names', []):
                tag = entry.get('language') or 'und'
                if says_more(tag) and case_tag(tag) not in shown:
                    shown.add(case_tag(tag))
                    region = (language_tags.parts(tag)['region'] or {}).get('subtag', '') if valid_language(tag) else ''
                    country = f' and the country {region}' if len(region) == 2 else ''   # mkvpropedit keeps ChapterCountry
                    phrases.append(f'chapter language detail: the tag {case_tag(tag)} is kept only as the code '
                                   f'{iso_639_2(tag)}{country}')
    if output in MATROSKA_FAMILY:
        return phrases, notes
    editions = document['editions']
    # The set that is written is the first one that is not ordered (D-241); every other set is named as left out, and
    # an ordered one gets its own item because what is lost is its play order, not only a list.
    written_number, first = plain_edition(document)
    for number, edition in enumerate(editions):
        if number == written_number:
            continue
        name = _first_name(edition) or f'number {number + 1}'
        if edition.get('ordered'):
            phrases.append(f'chapter ordered: chapter set {number + 1} ({name}) plays its chapters in a set order and '
                           'is left out')
        elif written_number is None or number > written_number:
            phrases.append(f'chapter set {number + 1} ({name}) left out')
    if first is None:
        return phrases, notes
    kept = [chapter for chapter in first['chapters'] if not (chapter.get('hidden') or not chapter.get('enabled', True))]
    for position, chapter in enumerate(first['chapters'], 1):
        if chapter.get('children'):
            name = _first_name(chapter) or f'number {position}'
            phrases.append(f'chapter nesting: {_descendants(chapter)} sub-chapter(s) of chapter {position} ({name}) '
                           'left out')
    hidden = len(first['chapters']) - len(kept)
    if hidden:
        phrases.append(f'chapter hidden: {hidden} hidden or disabled chapter(s) left out')
    if document.get('origin') in MATROSKA_FAMILY + ('xml',):
        phrases.append('chapter IDs not kept')
    languages = {}
    for chapter in kept:
        for entry in chapter.get('names', []):
            languages.setdefault(entry.get('language') or 'und', 0)
            languages[entry.get('language') or 'und'] += 1
    held = plain_languages(kept, output)
    held_full = {case_tag(tag) for tag in held}
    for tag in sorted(languages):
        if case_tag(tag) not in held_full:
            phrases.append(f'chapter languages: names in {tag} left out')
    if output not in MP4_FAMILY:
        # MP3, FLAC and Ogg chapter names carry no language at all: what is kept has none (only 'und' loses nothing).
        main = case_tag(held[0])
        count = sum(1 for chapter in kept for entry in chapter.get('names', [])
                    if case_tag(entry.get('language') or 'und') == main)
        if main != 'und' and count:
            phrases.append(f'chapter language detail: the language {main} of {count} chapter name(s) is not kept')
    if kept:
        if output in MP4_FAMILY and kept[0]['start'] > 0:
            notes.append(f'The first chapter started at {format_time(kept[0]["start"])}; it starts at 0 in '
                         f'{output.upper()} files.')
        if output != 'mp3':   # MP3 chapters have their own end times; the others end where the next one starts
            for position, chapter in enumerate(kept[:-1]):
                if chapter.get('end') is not None and chapter['end'] < kept[position + 1]['start']:
                    notes.append(f'The gap after chapter {position + 1} was closed: it now ends where the next one '
                                 'starts.')
    # D-235: one line saying how many chapter times the output rounds. MP4 files start the first chapter at 0, which
    # the note above already tells, so it is left out of the count there; MP3 also writes ends.
    counted = [chapter['start'] for chapter in (kept[1:] if output in MP4_FAMILY else kept)]
    if output == 'mp3':
        counted += [chapter['end'] for chapter in kept if chapter.get('end') is not None]
    rounded = rounding_note(counted, output)
    if rounded:
        notes.append(rounded)
    if output in MP4_FAMILY and len(kept) > NERO_LIMIT:
        notes.append(f'More than {NERO_LIMIT} chapters: the older chapter list was left out; the chapter track holds '
                     'them all.')
    return phrases, notes


def main_language(chapters):
    """The language of the first name of the first chapter, which is the one a one-language output keeps."""
    for chapter in chapters:
        for entry in chapter.get('names', []):
            return entry.get('language') or 'und'
    return 'und'


def names_in(chapter, tag, fallback_tag):
    """The chapter's name in a language, else its name in the fallback language (D-121 point 3), else its first."""
    for wanted in (tag, fallback_tag):
        for entry in chapter.get('names', []):
            if (entry.get('language') or 'und').casefold() == wanted.casefold() and entry.get('name'):
                return entry['name']
    return _first_name(chapter)


def plain_languages(chapters, output):
    """The languages a format that holds several chapter tracks keeps: the main language first, then each other
    language that differs in its full tag (the `elng` box tells two regions of one language apart, D-124). For a
    one-language format, just the main one."""
    main = main_language(chapters)
    result, kept = [main], {case_tag(main)}
    if output not in MP4_FAMILY:
        return result
    seen = []
    for chapter in chapters:
        for entry in chapter.get('names', []):
            tag = entry.get('language') or 'und'
            if tag not in seen:
                seen.append(tag)
    for tag in seen:
        full = case_tag(tag)
        if full not in kept and valid_language(tag):
            result.append(tag)
            kept.add(full)
    return result


def plain_edition(document):
    """(number, edition) of the set a one-list format (MP4, MOV, MP3, ...) receives: the first set that is not ordered
    (D-241), because an ordered set's ranges would look like ordinary chapter marks and its play order would be lost.
    (None, None) when there is no such set."""
    # Walk the sets in stored order and stop at the first one that is not a play list.
    for number, edition in enumerate(document['editions']):
        # An ordered set is never written as plain marks.
        if not edition.get('ordered'):
            return number, edition
    # Every set is ordered (or there are none): nothing can be written as plain marks.
    return None, None


def plain_chapters(document):
    """The chapters `plain_list` turns into rows, in the same order: the top level of the first set that is not
    ordered (D-241), without the hidden and disabled ones, sorted by start."""
    edition = plain_edition(document)[1]
    if edition is None:
        return []
    kept = [chapter for chapter in edition['chapters']
            if not (chapter.get('hidden') or not chapter.get('enabled', True))]
    return sorted(kept, key=lambda chapter: chapter['start'])


def plain_list(document, output):
    """What a one-list format receives: the first edition's top-level chapters without the hidden and disabled ones,
    as [(start, end or None, {tag: name})], sorted by start, in the languages `plain_languages` keeps."""
    if not document['editions']:
        return [], []
    chapters = plain_chapters(document)
    languages = plain_languages(chapters, output)
    rows = [(chapter['start'], chapter.get('end'), {tag: names_in(chapter, tag, languages[0]) for tag in languages})
            for chapter in chapters]
    return rows, languages


# ---------------------------------------------------------------- import and export (package C2)

OGM_LINE = re.compile(r'^CHAPTER(\d+)(NAME)?=(.*)$', re.ASCII)
CUE_TRACK = re.compile(r'^\s*TRACK\s+(\d+)\s+(\w+)', re.I)
CUE_INDEX = re.compile(r'^\s*INDEX\s+(\d+)\s+(\d+):(\d{2}):(\d{2})\s*$', re.I)
PLAIN_LINE = re.compile(r'^\s*(?:\[|\()?((?:\d{1,4}:)?\d{1,2}:\d{2}(?:[.,]\d{1,9})?)(?:\]|\))?\s*[-–—:]?\s*(.*?)\s*$')


def decode_text(data):
    """Text from bytes: UTF-8 with or without a byte-order mark. Anything else is refused with the reason."""
    if isinstance(data, str):
        text = data
    else:
        if len(data) > MAX_TEXT:
            raise ValueError('The chapter file is too large.')
        if data[:2] in (b'\xff\xfe', b'\xfe\xff'):
            raise ValueError('This file is UTF-16. Save it as UTF-8 and try again.')
        try:
            text = data.removeprefix(b'\xef\xbb\xbf').decode('utf-8')
        except UnicodeDecodeError:
            raise ValueError('This file is not UTF-8 text (it may be in an older code page). Save it as UTF-8 and '
                             'try again.') from None
    if '\x00' in text:
        raise ValueError('This file contains null characters, so it is not a text chapter list.')
    return text.replace('\r\n', '\n').replace('\r', '\n')


def _document_from_rows(rows, origin, language='und'):
    """A one-edition document from [(start ns, name)] rows, in time order, with no UIDs yet."""
    if not rows:
        raise ValueError('No chapters were found in this file.')
    if len(rows) > MAX_CHAPTERS:
        raise ValueError('There are too many chapters.')
    chapters = [new_chapter(start, [{'name': name, 'language': language}]) for start, name in rows]
    chapters.sort(key=lambda chapter: chapter['start'])
    edition = new_edition(chapters, default=True)
    return {'origin': origin, 'editions': [edition]}


def parse_ogm(data, language='und'):
    """The OGM simple format: CHAPTER01=00:00:00.000 and CHAPTER01NAME=Name lines."""
    times, names = {}, {}
    for number, line in enumerate(decode_text(data).split('\n'), 1):
        if not line.strip():
            continue
        found = OGM_LINE.match(line.strip())
        if not found:
            raise ValueError(f'Line {number} is not an OGM chapter line (CHAPTERnn=time or CHAPTERnnNAME=name).')
        index, is_name, value = int(found[1]), bool(found[2]), found[3]
        table = names if is_name else times
        if index in table:
            raise ValueError(f'Line {number}: chapter {index} is listed twice.')
        table[index] = value if is_name else parse_time(value)
    if set(names) - set(times):
        raise ValueError(f'Chapter {min(set(names) - set(times))} has a name but no time.')
    return _document_from_rows([(times[index], names.get(index, '')) for index in sorted(times)], 'ogm', language)


def parse_cue(data, language='und'):
    """A CUE sheet: each TRACK's TITLE and INDEX 01 (minutes, seconds and 75ths of a second)."""
    rows, title, track = [], None, False
    for number, line in enumerate(decode_text(data).split('\n'), 1):
        stripped = line.strip()
        if CUE_TRACK.match(stripped):
            track, title = True, ''
            continue
        if track and stripped.upper().startswith('TITLE'):
            found = re.match(r'TITLE\s+"(.*)"\s*$', stripped, re.I) or re.match(r'TITLE\s+(\S.*)$', stripped, re.I)
            title = found[1] if found else ''
            continue
        index = CUE_INDEX.match(stripped)
        if track and index and int(index[1]) == 1:
            minutes, seconds, frames = int(index[2]), int(index[3]), int(index[4])
            if seconds > 59 or frames > 74:
                raise ValueError(f'Line {number}: the time {minutes:02d}:{seconds:02d}:{frames:02d} is not valid '
                                 '(seconds go to 59 and frames to 74).')
            rows.append((round((minutes * 60 + seconds + Fraction(frames, 75)) * NS), title or f'Track {len(rows) + 1}'))
    return _document_from_rows(rows, 'cue', language)


def parse_plain(data, language='und'):
    """Lines of 'h:mm:ss[.mmm] Name', as video sites list chapters."""
    rows = []
    for number, line in enumerate(decode_text(data).split('\n'), 1):
        if not line.strip():
            continue
        found = PLAIN_LINE.match(line)
        if not found:
            raise ValueError(f'Line {number} does not start with a time (hours:minutes:seconds).')
        rows.append((parse_time(found[1]), found[2]))
    return _document_from_rows(rows, 'plain', language)


def import_text(data, kind, language='und'):
    """A document from an import file. kind is 'ogm', 'cue', 'plain' or 'xml'."""
    if kind == 'xml':
        return from_matroska_xml(data, 'xml')
    parsers = {'ogm': parse_ogm, 'cue': parse_cue, 'plain': parse_plain}
    if kind not in parsers:
        raise ValueError('The chapter format must be xml, ogm, cue or plain.')
    return parsers[kind](data, language)


def guess_kind(data):
    """Which import kind a file looks like: 'xml', 'ogm', 'cue' or 'plain'."""
    text = decode_text(data).lstrip()
    if text.startswith('<'):
        return 'xml'
    if re.match(r'(?i)(CHAPTER\d+=|CHAPTER\d+NAME=)', text):
        return 'ogm'
    if re.search(r'(?im)^\s*(FILE|TRACK)\s', text):
        return 'cue'
    return 'plain'


def _top_rows(document, edition=0):
    editions = document['editions']
    if not editions:
        raise ValueError('There are no chapters to export.')
    return sorted(editions[edition]['chapters'], key=lambda chapter: chapter['start'])


def export_ogm(document):
    """The OGM simple format for the first set's top level (names in the first language of each chapter).

    OGM text holds thousandths of a second, so each time is rounded to the nearest one (D-235 point 6); the export
    job tells the person when anything moved, using `export_notes`."""
    lines = []
    for number, chapter in enumerate(_top_rows(document), 1):
        # saved_time rounds to the thousandth with halves going later; format_time then cuts nothing off.
        lines.append(f'CHAPTER{number:02d}={format_time(saved_time(chapter["start"], "ogm"))}')
        lines.append(f'CHAPTER{number:02d}NAME={_first_name(chapter)}')
    return '\n'.join(lines) + '\n'


def export_plain(document):
    """The app's own plain list, one 'time name' line per top-level chapter of the first set.

    Three decimal places when every time is a whole thousandth of a second; otherwise nine places on every line, so
    nothing is lost (D-235 point 6). The plain importer already reads up to nine places."""
    rows = _top_rows(document)
    # Nine places on every line as soon as one time has a finer part than a thousandth.
    places = 3 if all(chapter['start'] % 1_000_000 == 0 for chapter in rows) else 9
    return ''.join(f'{format_time(chapter["start"], places)} {_first_name(chapter)}\n' for chapter in rows)


def export_notes(document, kind):
    """The notes to show after an export: the rounding line for OGM (the only export that rounds), else none."""
    # Only OGM text rounds; XML keeps nanoseconds and the plain list keeps what it was given.
    if kind != 'ogm':
        return []
    note = rounding_note([chapter['start'] for chapter in _top_rows(document)], 'ogm')
    return [note] if note else []


def export_xml(document):
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + matroska_xml_text(document) + '\n'
