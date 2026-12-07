# Language tags (BCP 47, RFC 5646) checked against the IANA registry, and the old three-letter codes (D-125 rule).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""One validator for every language tag the app stores, shows or writes: chapter names and tracks.

It reads a bundled copy of the IANA language subtag registry (`language-subtag-registry.txt`, verbatim, with its
`File-Date`) and the ISO 639-2 code list (`iso-639-2.txt`). It never runs a program, never touches the network, and
refuses bad input with a plain ValueError (D-092).

    problem(tag)        None when the tag is valid, else the reason in plain words
    canonical(tag)      the tag in the form MKVToolNix stores (case convention, preferred values), or ValueError
    legacy_code(tag, form)   the ISO 639-2 code: its own, else its macrolanguage's, else 'und'
    parts(tag)          language, script, region and variants, each with a name
    lists()             everything the app's picker needs
    registry_date()     the File-Date of the bundled registry

Source of the registry: https://www.iana.org/assignments/language-subtag-registry/language-subtag-registry . IANA and
the IETF state that their Protocol Registries (this one is listed at https://www.iana.org/protocols) "may be freely
used by any party for any purpose" under the CC0 1.0 dedication (https://www.iana.org/help/licensing-terms)."""
from functools import lru_cache
from pathlib import Path
import re

REGISTERED_EXTENSIONS = ('u', 't')   # the singletons in the IANA language tag extensions registry
MAX_TAG = 120   # no real tag is longer; keeps a pasted paragraph from being parsed

# 'hbs' (Serbo-Croatian) is an ISO 639-3 code that is not in the IANA registry; its registered tag is 'sh', which is
# also what MKVToolNix stores. The app accepts 'hbs' and stores 'sh'.
ALIASES = {'hbs': 'sh'}

# ISO 639-2 gives 20 languages two three-letter codes; the first (bibliographic) one is what Matroska writes.
BIBLIOGRAPHIC = dict(zip('sqi hye eus mya zho ces nld fra kat deu ell isl mkd mri msa fas ron slk bod cym'.split(),
                         'alb arm baq bur chi cze dut fre geo ger gre ice mac mao may per rum slo tib wel'.split()))
TERMINOLOGIC = {value: key for key, value in BIBLIOGRAPHIC.items()}


# ---------------------------------------------------------------- the data files

def _records(text):
    """The registry's records as lists of (field, value), continuation lines joined."""
    for block in text.split('%%\n'):
        fields = []
        for line in block.splitlines():
            if line.startswith((' ', '\t')) and fields:
                fields[-1] = (fields[-1][0], fields[-1][1] + ' ' + line.strip())
            elif ':' in line:
                key, _, value = line.partition(':')
                fields.append((key.strip(), value.strip()))
        if fields:
            yield fields


def _expand(low, high):
    """A registry range such as 'qaa..qtz' or 'QM..QZ' as the list of subtags it covers."""
    if len(low) != len(high) or not low.isalpha() or not high.isalpha():
        return [low]
    letters = [chr(code) for code in range(ord('a'), ord('z') + 1)]
    low, high = low.lower(), high.lower()
    out = []

    def walk(prefix):
        if len(prefix) == len(low):
            if low <= prefix <= high:
                out.append(prefix)
            return
        for letter in letters:
            if low[:len(prefix) + 1] <= prefix + letter <= high[:len(prefix) + 1]:
                walk(prefix + letter)
    walk('')
    return out


@lru_cache(maxsize=1)
def _registry():
    path = Path(__file__).with_name('language-subtag-registry.txt')
    data = {'date': '', 'language': {}, 'extlang': {}, 'script': {}, 'region': {}, 'variant': {},
            'grandfathered': {}, 'redundant': {}}
    for fields in _records(path.read_text(encoding='utf-8')):
        record = {}
        for key, value in fields:
            record.setdefault(key, []).append(value)
        if 'File-Date' in record:
            data['date'] = record['File-Date'][0]
            continue
        kind = (record.get('Type') or [''])[0]
        name = (record.get('Subtag') or record.get('Tag') or [''])[0].lower()
        if kind not in data or not name:
            continue
        entry = {'subtag': name, 'names': record.get('Description', []), 'deprecated': 'Deprecated' in record,
                 'prefix': [value.lower() for value in record.get('Prefix', [])],
                 'preferred': (record.get('Preferred-Value') or [''])[0],
                 'macro': (record.get('Macrolanguage') or [''])[0].lower(),
                 'scope': (record.get('Scope') or [''])[0], 'suppress': (record.get('Suppress-Script') or [''])[0]}
        for single in (_expand(*name.split('..')) if '..' in name else [name]):
            data[kind][single] = dict(entry, subtag=single)
    if not data['date'] or not data['language']:
        raise ValueError('The bundled language registry could not be read.')
    return data


@lru_cache(maxsize=1)
def _iso_639_2():
    """(bibliographic code -> two-letter code or '', two-letter code -> bibliographic code)."""
    by_code, by_two = {}, {}
    for line in Path(__file__).with_name('iso-639-2.txt').read_text(encoding='utf-8').splitlines():
        parts = line.split()
        if not parts or line.startswith('#'):
            continue
        by_code[parts[0]] = parts[1] if len(parts) > 1 else ''
        if len(parts) > 1:
            by_two[parts[1]] = parts[0]
    return by_code, by_two


@lru_cache(maxsize=1)
def _native_names():
    """{lower-case tag: the language's own name} from the app's display list, for the picker."""
    names = {}
    for line in Path(__file__).with_name('language-names.txt').read_text(encoding='utf-8-sig').splitlines():
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        keys, _, name = line.partition('=')
        for key in keys.split(','):
            names.setdefault(key.strip().casefold(), name.strip())
    return names


def registry_date():
    """The File-Date of the bundled IANA registry, as 'YYYY-MM-DD'."""
    return _registry()['date']


# ---------------------------------------------------------------- the grammar

def _fail(message):
    raise ValueError(message)


def _lookup(kind, subtag):
    entry = _registry()[kind].get(subtag.lower())
    return entry


def _prefix_fits(entry, so_far):
    """A variant or extlang with a Prefix list fits when the tag so far starts with one of its prefixes."""
    if not entry['prefix']:
        return True
    return any(so_far == prefix or so_far.startswith(prefix + '-') for prefix in entry['prefix'])


def _two_letter_form(code):
    """The registered two-letter tag of a three-letter ISO 639-2 code ('fra' gives 'fr'), or None."""
    try:
        import chapters
        short = chapters.tag_from_iso(code)
    except (ImportError, ValueError, KeyError, AttributeError):
        return None
    return short if short and short != code and len(short) == 2 and _lookup('language', short) is not None else None


def parse(tag):
    """The parts of a well-formed, fully registered tag as a dict, or ValueError with the reason.

    {'kind': 'tag' | 'private' | 'grandfathered', 'language', 'extlang', 'script', 'region', 'variants',
     'extensions' [(singleton, [subtags])], 'private' [subtags]}. Everything lower case."""
    if not isinstance(tag, str):
        _fail('A language tag is text such as en or en-ZA.')
    text = tag.strip()
    if not text:
        _fail('A language tag is not empty. Use und when the language is not known.')
    if len(text) > MAX_TAG or not text.isascii():
        _fail('A language tag is plain letters and digits joined by hyphens, such as en-ZA.')
    subtags = text.lower().split('-')
    if not all(re.fullmatch(r'[a-z0-9]{1,8}', part) for part in subtags):
        _fail('A language tag is plain letters and digits joined by hyphens, each part 1 to 8 characters, '
              'such as en-ZA.')
    lowered = '-'.join(subtags)
    result = {'kind': 'tag', 'language': '', 'extlang': '', 'script': '', 'region': '', 'variants': [],
              'extensions': [], 'private': []}
    registry = _registry()
    if lowered in registry['grandfathered'] or registry['redundant'].get(lowered, {}).get('preferred'):
        result.update(kind='grandfathered', language=lowered)
        return result
    if subtags[0] == 'x':
        if len(subtags) < 2:
            _fail('A private-use tag needs at least one part after x-, such as x-private.')
        result.update(kind='private', private=subtags[1:])
        return result
    if subtags[0] == 'i':
        _fail(f'"{text}" is not a registered tag.')
    position = 0
    language = ALIASES.get(subtags[0], subtags[0])
    if not language.isalpha():
        _fail(f'"{subtags[0]}" is not a language. A tag starts with a language such as en.')
    if len(language) == 1:
        _fail(f'"{subtags[0]}" is not a language. A tag starts with a language such as en.')
    if len(language) == 4:
        _fail(f'"{subtags[0]}" is a reserved four-letter code, not a language.')
    if len(language) > 3:
        _fail(f'"{subtags[0]}" is too long for a language: MKVToolNix accepts two or three letters only.')
    if _lookup('language', language) is None:
        short = _two_letter_form(language)
        if short:
            _fail(f'"{subtags[0]}" is a three-letter code; the registered tag for this language is "{short}". Use "{short}".')
        _fail(f'"{subtags[0]}" is not a language in the IANA registry.')
    result['language'] = language
    position = 1
    if position < len(subtags) and len(subtags[position]) == 3 and subtags[position].isalpha():
        extlang = _lookup('extlang', subtags[position])
        if extlang is None:
            _fail(f'"{subtags[position]}" is not a registered extended language.')
        if not _prefix_fits(extlang, language):
            _fail(f'"{subtags[position]}" does not go with {language}; it needs {" or ".join(extlang["prefix"])}.')
        result['extlang'] = subtags[position]
        position += 1
        if position < len(subtags) and len(subtags[position]) == 3 and subtags[position].isalpha():
            _fail('Only one extended language is accepted (MKVToolNix allows one).')
    if position < len(subtags) and len(subtags[position]) == 4 and subtags[position].isalpha():
        if _lookup('script', subtags[position]) is None:
            _fail(f'"{subtags[position].title()}" is not a registered script.')
        result['script'] = subtags[position]
        position += 1
    if position < len(subtags) and (len(subtags[position]) == 2 and subtags[position].isalpha()
                                    or len(subtags[position]) == 3 and subtags[position].isdigit()):
        if _lookup('region', subtags[position]) is None:
            _fail(f'"{subtags[position].upper()}" is not a registered region.')
        result['region'] = subtags[position]
        position += 1
    while position < len(subtags) and (len(subtags[position]) >= 5
                                       or len(subtags[position]) == 4 and subtags[position][0].isdigit()):
        variant = _lookup('variant', subtags[position])
        if variant is None:
            _fail(f'"{subtags[position]}" is not a registered variant.')
        # The registry's Prefix of a variant is advice, not a rule MKVToolNix enforces (es-ES-valencia and lt-1996
        # are accepted by it), so a variant is accepted with any language. An extended language is held to its prefix.
        if subtags[position] in result['variants']:
            _fail(f'The variant "{subtags[position]}" is given twice.')
        result['variants'].append(subtags[position])
        position += 1
    seen = set()
    while position < len(subtags) and len(subtags[position]) == 1 and subtags[position] != 'x':
        singleton = subtags[position]
        if singleton not in REGISTERED_EXTENSIONS:
            _fail(f'"{singleton}" is not a registered extension (only u and t are; MKVToolNix refuses the others).')
        if singleton in seen:
            _fail(f'The extension "{singleton}" is given twice.')
        seen.add(singleton)
        position += 1
        words = []
        while position < len(subtags) and len(subtags[position]) >= 2:
            words.append(subtags[position])
            position += 1
        if not words:
            _fail(f'The extension "{singleton}" needs at least one part after it.')
        result['extensions'].append((singleton, words))
    if position < len(subtags) and subtags[position] == 'x':
        if position + 1 >= len(subtags):
            _fail('A private-use part needs at least one part after x-.')
        result['private'] = subtags[position + 1:]
        position = len(subtags)
    if position < len(subtags):
        _fail(f'"{subtags[position]}" does not fit in a language tag after {"-".join(subtags[:position])}.')
    return result


def problem(tag):
    """None when the tag is valid, else the reason in plain words."""
    try:
        parse(tag)
    except ValueError as error:
        return str(error)
    return None


def check(tag):
    """True when the tag is well formed and every part of it is in the IANA registry."""
    return problem(tag) is None


# ---------------------------------------------------------------- the canonical form

def _case(parts):
    """Subtags in the case RFC 5646 recommends: scripts Title case, two-letter regions upper case, the rest lower.
    Extensions and private use (after a one-letter part) are lower case, as MKVToolNix stores them."""
    out = []
    for position, part in enumerate(parts):
        plain = position and out[0] not in ('x', 'i') and not any(len(earlier) == 1 for earlier in parts[:position])
        out.append(part.title() if plain and len(part) == 4 and part.isalpha()
                   else part.upper() if plain and len(part) == 2 and part.isalpha() else part)
    return out


def canonical(tag):
    """The tag in the form MKVToolNix stores: the case convention, the registry's preferred values (iw to he,
    i-klingon to tlh, zh-yue to yue, zh-cmn-Hans to cmn-Hans, fr-FX to fr-FR), extensions in order. ValueError when
    the tag is not valid."""
    parsed = parse(tag)
    registry = _registry()
    if parsed['kind'] == 'private':
        return 'x-' + '-'.join(parsed['private'])
    if parsed['kind'] == 'grandfathered':
        entry = registry['grandfathered'].get(parsed['language']) or registry['redundant'][parsed['language']]
        if entry['preferred']:
            return canonical(entry['preferred'])
        return '-'.join(_case(parsed['language'].split('-')))
    language, extlang = parsed['language'], parsed['extlang']
    if extlang:
        preferred = registry['extlang'][extlang]['preferred']
        language, extlang = (preferred or extlang), ''
    entry = registry['language'].get(language)
    if entry and entry['preferred']:
        language = entry['preferred']
    region = parsed['region']
    if region and registry['region'][region]['preferred']:
        region = registry['region'][region]['preferred'].lower()
    variants = []
    for variant in parsed['variants']:
        preferred = registry['variant'][variant]['preferred']
        variants.append(preferred.lower() if preferred else variant)
    parts = [language] + ([extlang] if extlang else []) + ([parsed['script']] if parsed['script'] else []) \
        + ([region] if region else []) + variants
    for singleton, words in sorted(parsed['extensions']):
        parts += [singleton] + words
    if parsed['private']:
        parts += ['x'] + parsed['private']
    return '-'.join(_case(parts))


# ---------------------------------------------------------------- the old three-letter code

def iso_639_2_codes():
    """Every ISO 639-2 code (bibliographic form) the bundled list holds."""
    return set(_iso_639_2()[0])


def to_terminologic(code):
    """The terminologic spelling of a bibliographic ISO 639-2 code (chi gives zho); other codes are unchanged."""
    code = BIBLIOGRAPHIC.get(str(code).lower(), str(code).lower())
    return TERMINOLOGIC.get(code, code)


def is_iso_639_2(code):
    code = str(code).lower()
    return code in _iso_639_2()[0] or code in BIBLIOGRAPHIC


def legacy_code(tag, form='bibliographic'):
    """The ISO 639-2 code of a tag: its language's own code; if that language has none, the code of its macrolanguage
    (yue gives chi, or zho for form 'terminologic'); otherwise 'und'. A private-use tag is 'und'. This is what
    MKVToolNix writes, and Apple's advice for the MP4 language field ("the most compatible language code").

    form: 'bibliographic' (Matroska) or 'terminologic' (MP4 and QuickTime)."""
    try:
        text = canonical(tag)
    except ValueError:
        return 'und'
    language = text.split('-')[0].lower()
    if language in ('x', 'i'):
        return 'und'
    by_code, by_two = _iso_639_2()
    code = 'und'
    if re.fullmatch(r'q[a-t][a-z]', language):
        return language   # the ISO 639-2 range set aside for local use
    extlang = _registry()['extlang'].get(language)
    # Own code; then the language it is an extended language of (yue and cmn give zh, every sign language gives
    # sgn), which is what MKVToolNix does; then its macrolanguage (aat gives sq), which MKVToolNix leaves as 'und'
    # but is the most compatible code for the MP4 language field.
    for candidate in (language, extlang['prefix'][0] if extlang and extlang['prefix'] else '',
                      _registry()['language'].get(language, {}).get('macro', '')):
        if not candidate:
            continue
        if len(candidate) == 2 and candidate in by_two:
            code = by_two[candidate]
        elif len(candidate) == 3 and candidate in by_code:
            code = candidate
        elif candidate in BIBLIOGRAPHIC:
            code = BIBLIOGRAPHIC[candidate]
        if code != 'und':
            break
    return TERMINOLOGIC.get(code, code) if form == 'terminologic' else code


def tag_from_code(code):
    """The tag for a three-letter code read from a file: the two-letter one where there is one ('eng' to 'en'),
    else the three-letter code if it is a registered language, else 'und'."""
    code = str(code or 'und').lower()
    code = BIBLIOGRAPHIC.get(code, code)
    by_code = _iso_639_2()[0]
    if by_code.get(code):
        return by_code[code]
    return code if code in _registry()['language'] and len(code) == 3 and not ALIASES.get(code) else 'und'


# ---------------------------------------------------------------- names and lists for the picker

def _names(kind, subtag):
    entry = _registry()[kind].get(subtag.lower())
    return entry['names'][0] if entry and entry['names'] else subtag


def parts(tag):
    """{'tag', 'language', 'script', 'region', 'variants', 'name'}: each part as {'subtag', 'name'}; name is the whole
    tag in words, such as 'English (South Africa)'. ValueError when the tag is not valid."""
    text = canonical(tag)
    parsed = parse(text)
    result = {'tag': text, 'language': None, 'script': None, 'region': None, 'variants': [], 'name': text}
    if parsed['kind'] != 'tag':
        result['name'] = 'Private use' if parsed['kind'] == 'private' else text
        return result
    language = text.split('-')[0]
    result['language'] = {'subtag': language, 'name': _names('language', language),
                          'native': _native_names().get(language, '')}
    if parsed['script']:
        script = parsed['script'].title()
        result['script'] = {'subtag': script, 'name': _names('script', script)}
    if parsed['region']:
        region = parsed['region'].upper()
        result['region'] = {'subtag': region, 'name': _names('region', region)}
    result['variants'] = [{'subtag': variant, 'name': _names('variant', variant)} for variant in parsed['variants']]
    details = [item['name'] for item in (result['script'], result['region']) if item] \
        + [item['name'] for item in result['variants']]
    result['name'] = result['language']['name'] + (f' ({", ".join(details)})' if details else '')
    return result


@lru_cache(maxsize=1)
def full_tags():
    """Every full tag (language plus script, region or variant, such as pt-BR, zh-Hant or sr-Latn-RS) that the bundled
    display list names, in the case RFC 5646 recommends, each as {'tag', 'name', 'native'}: name is the tag in words
    ('Portuguese (Brazil)'), native is the display list's own label. Only tags check() accepts are listed, so no
    entry can be a tag the app would then mark as not valid (#367, D-220). Sorted by name."""
    found = {}
    for key, label in _native_names().items():
        if '-' not in key or not 2 <= len(key.split('-')[0]) <= 3:
            continue
        try:
            text = canonical(key)
            named = parts(text)
        except ValueError:
            continue
        found.setdefault(text, {'tag': text, 'name': named['name'], 'native': label})
    return sorted(found.values(), key=lambda item: (item['name'].casefold(), item['tag']))


def lists():
    """What the app's picker shows, from the registry: languages (each with the scripts and regions the app's display
    list knows for it, and the old three-letter codes files store for it), scripts, regions and variants (with the
    prefixes they fit), and `tags`, the full tags the display list names (see full_tags). Deprecated entries are left
    out."""
    registry = _registry()
    known = {}
    for key in _native_names():
        pieces = key.split('-')
        if len(pieces) > 1 and 2 <= len(pieces[0]) <= 3:
            slot = known.setdefault(pieces[0], {'scripts': set(), 'regions': set()})
            for piece in pieces[1:]:
                if len(piece) == 4 and piece.isalpha():
                    slot['scripts'].add(piece.title())
                elif len(piece) == 2 and piece.isalpha() or len(piece) == 3 and piece.isdigit():
                    slot['regions'].add(piece.upper())
    by_two = _iso_639_2()[1]
    languages = []
    for subtag, entry in registry['language'].items():
        if entry['deprecated'] or subtag.startswith('q') and entry['scope'] == 'private-use':
            continue
        extra = known.get(subtag, {})
        item = {'subtag': subtag, 'name': entry['names'][0] if entry['names'] else subtag,
                'native': _native_names().get(subtag, '')}
        old = by_two.get(subtag)   # the three-letter ISO 639-2 code(s) files store for a two-letter language ('eng')
        if old:
            item['codes'] = sorted({old, to_terminologic(old)})
        if entry['suppress'] or extra.get('scripts'):
            item['scripts'] = sorted(set(extra.get('scripts', ())) | ({entry['suppress']} if entry['suppress'] else set()))
        if extra.get('regions'):
            item['regions'] = sorted(extra['regions'])
        languages.append(item)
    return {
        'fileDate': registry['date'],
        'tags': full_tags(),
        'languages': sorted(languages, key=lambda item: (item['name'].casefold(), item['subtag'])),
        'scripts': sorted(({'subtag': key.title(), 'name': entry['names'][0]} for key, entry in registry['script'].items()
                           if not entry['deprecated'] and entry['scope'] != 'private-use'
                           and not key.startswith('qa')), key=lambda item: item['name'].casefold()),
        'regions': sorted(({'subtag': key.upper(), 'name': entry['names'][0]} for key, entry in registry['region'].items()
                           if not entry['deprecated'] and entry['scope'] != 'private-use'
                           and not (key.startswith('x') and key.isalpha())), key=lambda item: item['name'].casefold()),
        'variants': sorted(({'subtag': key, 'name': entry['names'][0], 'prefixes': entry['prefix']}
                            for key, entry in registry['variant'].items() if not entry['deprecated']),
                           key=lambda item: item['name'].casefold()),
    }
