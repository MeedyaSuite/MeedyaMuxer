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
parts of the file or of other files in an order (ordered, segment links, chapter commands) is read-only: `raw` holds
its XML exactly as it was read and it is written back unchanged. `extra` holds XML elements the model does not name,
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
READ_ONLY_REASON = ('This chapter set plays parts of the file, or of other files, in a set order. The editor keeps '
                    'it exactly as it is, but cannot change it yet.')


# ---------------------------------------------------------------- languages (from the app's own list)

@lru_cache(maxsize=1)
def _language_table():
    """(every valid tag in lower case, {two-letter code: the three-letter codes of its line})."""
    tags, pairs = set(), {}
    path = Path(__file__).with_name('language-names.txt')
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        keys = [key.strip().casefold() for key in line.partition('=')[0].split(',')]
        keys = [key for key in keys if re.fullmatch(r'[a-z]{2,8}(?:-[a-z0-9]{1,8})*', key)]
        tags.update(keys)
        if keys and len(keys[0]) == 2 and all(len(key) == 3 for key in keys[1:]):
            # A line with no three-letter code of its own gets the ISO 639-2 code from the table below.
            codes = tuple(keys[1:]) or ((TWO_TO_THREE[keys[0]],) if keys[0] in TWO_TO_THREE else ())
            if codes:
                pairs[keys[0]] = codes
    return tags, pairs


# Languages the app lists by a three-letter tag only, that Matroska and the MP4 track header can still hold. A
# language with a longer or unlisted code has no ISO 639-2 code and is carried by its BCP 47 tag alone.
THREE_LETTER_ONLY = {'haw', 'fil', 'gsw', 'ceb', 'hsb', 'dsb', 'nds', 'sco', 'fur', 'lad', 'mul', 'zxx', 'mis'}

# Two-letter languages whose line in language-names.txt carries no three-letter code (ISO 639-2, the bibliographic
# form where there are two, as Matroska writes it). 'ji' is the old code for Yiddish.
TWO_TO_THREE = {'he': 'heb', 'id': 'ind', 'la': 'lat', 'ji': 'yid', 'aa': 'aar', 'ab': 'abk', 'ae': 'ave',
                'an': 'arg', 'av': 'ava', 'ay': 'aym', 'bh': 'bih', 'bi': 'bis', 'ch': 'cha', 'cu': 'chu',
                'fj': 'fij', 'ho': 'hmo', 'hz': 'her', 'ik': 'ipk', 'kg': 'kon', 'kj': 'kua', 'kr': 'kau',
                'kv': 'kom', 'li': 'lim', 'mh': 'mah', 'na': 'nau', 'ng': 'ndo', 'nr': 'nbl', 'oj': 'oji',
                'pi': 'pli', 'tw': 'twi', 'ty': 'tah', 'vo': 'vol'}


# ISO 639-2 gives 20 languages two three-letter codes; Matroska writes the first (bibliographic) one.
BIBLIOGRAPHIC = dict(zip('sqi hye eus mya zho ces nld fra kat deu ell isl mkd mri msa fas ron slk bod cym'.split(),
                         'alb arm baq bur chi cze dut fre geo ger gre ice mac mao may per rum slo tib wel'.split()))
TERMINOLOGIC = {value: key for key, value in BIBLIOGRAPHIC.items()}


# Languages that have no ISO 639-2 code of their own but belong to a macrolanguage that has one: the three-letter code
# of the parent is the most compatible one (D-125 rule: own code, else the parent's, else 'und'; MKVToolNix does the
# same, measured). 'yue' (Cantonese) is ISO 639-3 only. The full tag is kept wherever the format can hold it.
PARENT_LANGUAGE = {'yue': 'zh', 'cmn': 'zh', 'wuu': 'zh', 'hak': 'zh', 'nan': 'zh', 'gan': 'zh', 'hsn': 'zh',
                   'cdo': 'zh', 'cjy': 'zh', 'cpx': 'zh', 'czh': 'zh', 'czo': 'zh', 'mnp': 'zh'}

# Registered tags that replace a tag the app lists: 'hbs' (Serbo-Croatian) is not in the IANA registry, 'sh' is.
REPLACED_TAGS = {'hbs': 'sh'}


def case_tag(tag):
    """A tag in the case RFC 5646 recommends (en-ZA, zh-Hant-TW, es-419) with 'hbs' replaced by its registered 'sh',
    the form MKVToolNix stores. Anything that is not a plain tag is returned as it was."""
    text = str(tag or 'und')
    parts = text.split('-')
    if not all(re.fullmatch(r'[A-Za-z0-9]{1,8}', part) for part in parts):
        return text
    result = [REPLACED_TAGS.get(parts[0].casefold(), parts[0].casefold())]
    for position, part in enumerate(parts[1:], 1):
        if result[0] in ('x', 'i') or any(len(earlier) == 1 for earlier in parts[1:position]):
            result.append(part.casefold())   # private use and extensions are lower case
        elif len(part) == 4 and part.isalpha():
            result.append(part.title())
        elif len(part) == 2 and part.isalpha():
            result.append(part.upper())
        else:
            result.append(part.casefold())
    return '-'.join(result)


def valid_language(tag):
    return isinstance(tag, str) and tag.casefold() in _language_table()[0]


def primary(tag):
    return str(tag).casefold().split('-')[0]


def iso_639_2(tag, terminologic=False):
    """The three-letter ISO 639-2 code of a tag's language, or 'und' where the language has none (it is then
    carried by the BCP 47 tag alone, which is what MKVToolNix does)."""
    language = primary(tag)
    if language in ('und', 'sh', 'hbs'):
        return 'und'   # Serbo-Croatian is a macrolanguage with no ISO 639-2 code (D-125 rule)
    pairs = _language_table()[1]
    if language not in {code for codes in pairs.values() for code in codes} and language in PARENT_LANGUAGE:
        language = PARENT_LANGUAGE[language]
    if len(language) == 2 and pairs.get(language):
        code = pairs[language][0]
    elif len(language) == 3 and language.isalpha() and (any(language in codes for codes in pairs.values())
                                                         or language in THREE_LETTER_ONLY):
        code = language   # a language that has only a three-letter tag (haw, fil, gsw, yue) keeps it
    else:
        return 'und'
    if terminologic:
        return TERMINOLOGIC.get(code, code)
    return BIBLIOGRAPHIC.get(code, code)


def tag_from_iso(code):
    """The tag the app lists for a three-letter code read from a file, or 'und'."""
    code = str(code or 'und').casefold()
    code = TERMINOLOGIC.get(code, code)
    for two, codes in _language_table()[1].items():
        if code in codes or BIBLIOGRAPHIC.get(code) in codes:
            return two
    return code if valid_language(code) else 'und'


# ---------------------------------------------------------------- times

def parse_time(text):
    """Nanoseconds from 'h:mm:ss', 'h:mm:ss.mmm' (up to nine decimals) or 'mm:ss.mmm'. ValueError otherwise."""
    found = re.fullmatch(r'(?:(\d{1,4}):)?(\d{1,2}):(\d{2})(?:[.,](\d{1,9}))?', str(text).strip())
    if not found:
        raise ValueError(f'"{str(text).strip()[:40]}" is not a time. Use hours:minutes:seconds.milliseconds.')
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
        entry = {'name': _text(display, string_tag), 'language': language}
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


def _is_playlist(element):
    return (_flag(element, 'EditionFlagOrdered', False)
            or any(next(element.iter(tag), None) is not None for tag in PLAYLIST_TAGS))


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


def used_uids(document):
    uids = {edition.get('uid') for edition in document['editions']}
    uids.update(chapter.get('uid') for *_, chapter, _ in every_chapter(document))
    return {uid for uid in uids if uid}


def new_uid(used, rng=None):
    """A random non-zero 64-bit UID that is not in used (and adds it)."""
    rng = rng or random.SystemRandom()
    while True:
        uid = rng.getrandbits(64)
        if uid and uid not in used:
            used.add(uid)
            return uid


def fill_uids(document, rng=None):
    """Give a UID to every edition and chapter that has none; keep every existing one."""
    used = used_uids(document)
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
        if plain_output and number > 0:
            problems.append(_problem('warning', 'edition-left-out',
                                     f'Chapter set {number + 1} is left out of {output.upper()} files.',
                                     edition=number))
        _check_list(problems, edition['chapters'], (), number, plain_output, output, shortest, duration, uids, on_frame,
                    None)
        if (len(edition['names']) != len({primary_key(n) for n in edition['names']})):
            problems.append(_problem('error', 'duplicate-language', f'Chapter set {number + 1} has two names in one '
                                     'language.', edition=number))
    for uid, owners in uids.items():
        if len(owners) > 1:
            for owner in owners:
                problems.append(_problem('error', 'duplicate-uid', f'The identifier {uid} is used more than once.',
                                         path=owner[1] if isinstance(owner[1], (list, tuple)) else None,
                                         fix='new-uid', edition=owner[2] if len(owner) > 2 else owner[1]))
    if plain_output and output in MP4_FAMILY and count_chapters(document) > NERO_LIMIT:
        problems.append(_problem('warning', 'too-many-for-nero',
                                 f'More than {NERO_LIMIT} chapters: the chapter list that older players read is left '
                                 'out; the chapter track holds them all.'))
    return problems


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
    if output in MATROSKA_FAMILY:
        return phrases, notes
    editions = document['editions']
    for number, edition in enumerate(editions[1:], 2):
        name = _first_name(edition) or f'number {number}'
        phrases.append(f'chapter set {number} ({name}) left out')
    first = editions[0]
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
    for tag in sorted(languages):
        if tag not in held:
            phrases.append(f'chapter languages: names in {tag} left out')
    if kept:
        if output in MP4_FAMILY and kept[0]['start'] > 0:
            notes.append(f'The first chapter started at {format_time(kept[0]["start"])}; it starts at 0 in '
                         f'{output.upper()} files.')
        if output != 'mp3':   # MP3 chapters have their own end times; the others end where the next one starts
            for position, chapter in enumerate(kept[:-1]):
                if chapter.get('end') is not None and chapter['end'] < kept[position + 1]['start']:
                    notes.append(f'The gap after chapter {position + 1} was closed: it now ends where the next one '
                                 'starts.')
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
    language that has a distinct three-letter code. For a one-language format, just the main one."""
    main = main_language(chapters)
    result, codes = [main], {iso_639_2(main, True)}
    if output not in MP4_FAMILY:
        return result
    seen = []
    for chapter in chapters:
        for entry in chapter.get('names', []):
            tag = entry.get('language') or 'und'
            if tag not in seen:
                seen.append(tag)
    for tag in seen:
        code = iso_639_2(tag, True)
        if tag != main and code != 'und' and code not in codes:
            result.append(tag)
            codes.add(code)
    return result


def plain_chapters(document):
    """The chapters `plain_list` turns into rows, in the same order: the first set's top level without the hidden and
    disabled ones, sorted by start."""
    if not document['editions']:
        return []
    kept = [chapter for chapter in document['editions'][0]['chapters']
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
    """The OGM simple format for the first set's top level (names in the first language of each chapter)."""
    lines = []
    for number, chapter in enumerate(_top_rows(document), 1):
        lines.append(f'CHAPTER{number:02d}={format_time(chapter["start"])}')
        lines.append(f'CHAPTER{number:02d}NAME={_first_name(chapter)}')
    return '\n'.join(lines) + '\n'


def export_plain(document):
    return ''.join(f'{format_time(chapter["start"])} {_first_name(chapter)}\n' for chapter in _top_rows(document))


def export_xml(document):
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + matroska_xml_text(document) + '\n'
