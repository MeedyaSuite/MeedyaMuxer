# Language tags (BCP 47, RFC 5646) checked against the IANA registry, and the old three-letter codes (D-125 rule).
# Copyright © 2026 MWBM Partners. All rights reserved.
# How this file fits: chapters.py, the track and chapter editors and the language picker all call check(), canonical()
# and legacy_code() here so that one rule decides what a language tag is. Standards used: RFC 5646 (BCP 47) for the
# tag grammar, https://www.rfc-editor.org/rfc/rfc5646.html ; the IANA language subtag registry for which subtags exist,
# https://www.iana.org/assignments/language-subtag-registry/language-subtag-registry ; and the ISO 639-2 list for the
# older three-letter codes MP4 and Matroska files store, https://www.loc.gov/standards/iso639-2/php/code_list.php .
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
# lru_cache memoises results so the data files are read once per run.
from functools import lru_cache
# pathlib.Path finds the data files that sit next to this source file.
from pathlib import Path
# re is the regular-expression module, used to check the shape of each subtag.
import re

# The only extension singletons (single-letter subtags) MKVToolNix accepts: u (Unicode locale) and t (transformed content).
REGISTERED_EXTENSIONS = ('u', 't')   # the singletons in the IANA language tag extensions registry
# Longest tag accepted, in characters; stops a pasted paragraph from being parsed.
MAX_TAG = 120   # no real tag is longer; keeps a pasted paragraph from being parsed

# Aliases: an input code that is rewritten to the registered tag before lookup.
# 'hbs' (Serbo-Croatian) is an ISO 639-3 code that is not in the IANA registry; its registered tag is 'sh', which is
# also what MKVToolNix stores. The app accepts 'hbs' and stores 'sh'.
# Maps the ISO 639-3 code 'hbs' to the registered tag 'sh'.
ALIASES = {'hbs': 'sh'}

# Bibliographic versus terminologic spellings: see ISO 639-2, the Library of Congress list linked in the header.
# ISO 639-2 gives 20 languages two three-letter codes; the first (bibliographic) one is what Matroska writes.
# Build {terminologic: bibliographic} by pairing two parallel lists of codes with zip; split() makes each a list of words.
# The first list is terminologic (the 'zho' style), the second is bibliographic (the 'chi' style).
BIBLIOGRAPHIC = dict(zip('sqi hye eus mya zho ces nld fra kat deu ell isl mkd mri msa fas ron slk bod cym'.split(),
                         'alb arm baq bur chi cze dut fre geo ger gre ice mac mao may per rum slo tib wel'.split()))
# Dict comprehension that flips the table, giving {bibliographic: terminologic}.
TERMINOLOGIC = {value: key for key, value in BIBLIOGRAPHIC.items()}


# Section: reading the bundled data files.
# ---------------------------------------------------------------- the data files

# Parse the IANA registry text (RFC 5646 section 3.1 record-jar format) into records.
# Input: the whole file as one string. Output: a generator that yields one list of (field, value) pairs per record.
# No errors are raised here; lines that are neither fields nor continuations are skipped.
def _records(text):
    """The registry's records as lists of (field, value), continuation lines joined."""
    # Records are separated by a line holding only '%%'.
    for block in text.split('%%\n'):
        # Fields collects the (name, value) pairs of this record, in file order.
        fields = []
        # Walk the record one line at a time.
        for line in block.splitlines():
            # A line starting with a space or tab continues the previous field's value (long Descriptions wrap this way).
            if line.startswith((' ', '\t')) and fields:
                # Replace the last pair with the same name and the value extended by the stripped continuation text.
                fields[-1] = (fields[-1][0], fields[-1][1] + ' ' + line.strip())
            # Otherwise a line with a colon starts a new 'Field: value' pair.
            elif ':' in line:
                # partition splits at the first colon only, so colons inside the value survive.
                key, _, value = line.partition(':')
                # Store the trimmed field name and value as a new pair; strip removes the padding around the colon.
                fields.append((key.strip(), value.strip()))
        # Skip blank blocks such as the one before the first '%%'.
        if fields:
            # yield makes this function a generator: the caller reads one record at a time without a second list being built.
            yield fields


# Turn a registry range such as 'qaa..qtz' (private-use language codes) into the explicit list of subtags inside it.
# Input: the two ends. Output: a list; a single-element list holding 'low' when the ends are not a usable letter range.
def _expand(low, high):
    """A registry range such as 'qaa..qtz' or 'QM..QZ' as the list of subtags it covers."""
    # Ranges only make sense for equal-length alphabetic ends; anything else is returned as it is.
    if len(low) != len(high) or not low.isalpha() or not high.isalpha():
        # Give back just the low end for such input.
        return [low]
    # All 26 lower-case letters; chr/ord convert between letters and character codes.
    letters = [chr(code) for code in range(ord('a'), ord('z') + 1)]
    # Registry ranges mix upper case (QM..QZ) and lower case, so compare in lower case.
    low, high = low.lower(), high.lower()
    # Collects the subtags that fall inside the range.
    out = []

    # Depth-first walk over every string of letters, pruned to the range, so only matches are visited.
    def walk(prefix):
        # Once the prefix is as long as the subtag it is a full candidate.
        if len(prefix) == len(low):
            # Strings compare alphabetically, so this checks low <= candidate <= high.
            if low <= prefix <= high:
                # Keep this subtag: it lies inside the registry range, so it is a valid private-use code.
                out.append(prefix)
            # Stop descending: the prefix is already as long as the subtag, so there is nothing further to try.
            return
        # Try each next letter.
        for letter in letters:
            # Prune: continue only when the extended prefix is still between the matching-length prefixes of low and high.
            if low[:len(prefix) + 1] <= prefix + letter <= high[:len(prefix) + 1]:
                # Recurse one letter deeper with the extended prefix.
                walk(prefix + letter)
    # Start with the empty prefix.
    walk('')
    # Return every subtag in the range, in alphabetical order because the letters are tried in order.
    return out


# lru_cache(maxsize=1): the registry is parsed once and the same dict is reused for every call.
@lru_cache(maxsize=1)
# Load the bundled IANA registry into a dict of dicts: data[kind][subtag] gives one entry.
# Input: none (reads language-subtag-registry.txt beside this file). Output: the data dict, with 'date' as File-Date.
# Raises ValueError if the file has no File-Date or no languages (the bundle is damaged).
def _registry():
    # The registry file sits next to this source file; with_name swaps the file name.
    path = Path(__file__).with_name('language-subtag-registry.txt')
    # One empty table for each registry record Type, plus the File-Date.
    data = {'date': '', 'language': {}, 'extlang': {}, 'script': {}, 'region': {}, 'variant': {},
            'grandfathered': {}, 'redundant': {}}
    # Read the whole file as UTF-8 and go through its records.
    for fields in _records(path.read_text(encoding='utf-8')):
        # Gather each record's repeated fields (Description, Prefix) into lists.
        record = {}
        # Each (field, value) pair of this record.
        for key, value in fields:
            # setdefault creates the list the first time a field name appears, then append adds the value.
            record.setdefault(key, []).append(value)
        # The first record is the 'File-Date: ...' header, not a subtag.
        if 'File-Date' in record:
            # Remember the date; it is shown in the picker so the user knows how old the registry is.
            data['date'] = record['File-Date'][0]
            # Skip to the next record: the header record holds only the date and has no subtag to store.
            continue
        # Type is language, extlang, script, region, variant, grandfathered or redundant.
        kind = (record.get('Type') or [''])[0]
        # Subtags have a Subtag field; grandfathered and redundant records have a Tag field. Lower-case it for lookups.
        name = (record.get('Subtag') or record.get('Tag') or [''])[0].lower()
        # Ignore unknown types and records with no name.
        if kind not in data or not name:
            # Skip records of a type the app does not use, or without a subtag name, so the tables hold only usable entries.
            continue
        # Build one flat entry: names, whether it is deprecated, the Prefix list, the Preferred-Value to replace it with,
        # its Macrolanguage, its Scope (for example private-use) and its Suppress-Script (the script left out by default).
        entry = {'subtag': name, 'names': record.get('Description', []), 'deprecated': 'Deprecated' in record,
                 'prefix': [value.lower() for value in record.get('Prefix', [])],
                 'preferred': (record.get('Preferred-Value') or [''])[0],
                 'macro': (record.get('Macrolanguage') or [''])[0].lower(),
                 'scope': (record.get('Scope') or [''])[0], 'suppress': (record.get('Suppress-Script') or [''])[0]}
        # A range like 'qaa..qtz' is expanded to one entry per subtag; a plain name is stored as it is.
        for single in (_expand(*name.split('..')) if '..' in name else [name]):
            # Copy the entry per subtag with dict(entry, subtag=single) so each has its own subtag value.
            data[kind][single] = dict(entry, subtag=single)
    # Sanity check: a registry without a date or without languages means the bundled file is damaged.
    if not data['date'] or not data['language']:
        # Plain-words error (D-092 style) because a damaged bundle means nothing in the app can validate a language.
        raise ValueError('The bundled language registry could not be read.')
    # Return the finished tables; lru_cache keeps this result for later calls.
    return data


# Cached for the same reason as _registry.
@lru_cache(maxsize=1)
# Load the bundled ISO 639-2 list (iso-639-2.txt): each line is a three-letter code, optionally followed by its two-letter code.
# Output: two dicts, see the docstring. No errors expected unless the data file is missing.
def _iso_639_2():
    """(bibliographic code -> two-letter code or '', two-letter code -> bibliographic code)."""
    # Two lookup tables filled below.
    by_code, by_two = {}, {}
    # Read the file and walk its lines.
    for line in Path(__file__).with_name('iso-639-2.txt').read_text(encoding='utf-8').splitlines():
        # split() on whitespace gives [code, two-letter code?].
        parts = line.split()
        # Skip blank lines and '#' comment lines.
        if not parts or line.startswith('#'):
            # Skip this line: blank lines and '#' comments carry no code.
            continue
        # Store the code with its two-letter partner, or '' when it has none.
        by_code[parts[0]] = parts[1] if len(parts) > 1 else ''
        # Only codes that have a two-letter partner go in the reverse table.
        if len(parts) > 1:
            # Reverse lookup: two-letter code to three-letter code.
            by_two[parts[1]] = parts[0]
    # Return both tables as a tuple: bibliographic code to two-letter code, and two-letter code to bibliographic code.
    return by_code, by_two


# Cached: the display-name file is read once.
@lru_cache(maxsize=1)
# Load language-names.txt, the app's own list of language names written in each language (the picker's 'native' label).
# Output: dict from a case-folded tag to its label. Missing lines are skipped; a missing file raises OSError.
def _native_names():
    """{lower-case tag: the language's own name} from the app's display list, for the picker."""
    # Result dict.
    names = {}
    # utf-8-sig drops a byte-order mark if an editor saved one at the start of the file.
    for line in Path(__file__).with_name('language-names.txt').read_text(encoding='utf-8-sig').splitlines():
        # Trim spaces around the line.
        line = line.strip()
        # Skip blanks, comments and lines without '='.
        if not line or line.startswith('#') or '=' not in line:
            # Skip this line: it is blank, a comment, or has no '=' so it is not a name entry.
            continue
        # The format is 'tag,tag=Name'; split at the first '='.
        keys, _, name = line.partition('=')
        # One name can be listed under several tags separated by commas.
        for key in keys.split(','):
            # setdefault keeps the first label if a tag appears twice; casefold makes matching case-insensitive.
            names.setdefault(key.strip().casefold(), name.strip())
    # Return the table of case-folded tag to native name, used by the picker for the 'native' label.
    return names


# Public accessor used by the About text and the picker.
def registry_date():
    """The File-Date of the bundled IANA registry, as 'YYYY-MM-DD'."""
    # Return the File-Date field from the cached registry, so the About and picker text can say how current the data is.
    return _registry()['date']


# Section: checking a tag against the RFC 5646 grammar and the registry.
# ---------------------------------------------------------------- the grammar

# Raise a ValueError with a plain message; a helper so the many checks in parse() stay one line each.
def _fail(message):
    # Always raises ValueError and never returns; keeps each failure in parse() to one readable line.
    raise ValueError(message)


# Find one registry entry. kind is a registry table name, subtag is looked up in lower case. Returns the entry or None.
def _lookup(kind, subtag):
    # Look the lower-cased subtag up in that table; get returns None if it is missing.
    entry = _registry()[kind].get(subtag.lower())
    # Return the entry dict, or None when the subtag is not in that table.
    return entry


# Decide whether an extlang's registry Prefix list allows it after the tag so far (RFC 5646 section 3.1.8 Prefix).
# Input: the registry entry and the text of the tag so far. Output: True or False.
def _prefix_fits(entry, so_far):
    """A variant or extlang with a Prefix list fits when the tag so far starts with one of its prefixes."""
    # An entry with no Prefix list can follow anything.
    if not entry['prefix']:
        # Accept: an entry with no Prefix restriction fits after anything.
        return True
    # Fits when the tag so far is exactly a prefix or starts with that prefix plus a hyphen (so 'zh' does not match 'zha').
    return any(so_far == prefix or so_far.startswith(prefix + '-') for prefix in entry['prefix'])


# Find the two-letter tag that replaces a three-letter code, so 'fra' can be refused with the hint 'use fr'.
# Input: a three-letter code. Output: the two-letter tag or None. Never raises: any problem reading the other module gives None.
def _two_letter_form(code):
    """The registered two-letter tag of a three-letter ISO 639-2 code ('fra' gives 'fr'), or None."""
    # Guard: the chapters module may be unavailable or fail, and this only improves an error message.
    try:
        # Imported inside the function to avoid a circular import at load time (reason inferred, not recorded).
        import chapters
        # chapters.tag_from_iso maps an ISO 639-2 code to the tag the app uses.
        short = chapters.tag_from_iso(code)
    # Any lookup trouble just means no hint.
    except (ImportError, ValueError, KeyError, AttributeError):
        # Give up quietly.
        return None
    # Accept only a real two-letter, different, registered answer; otherwise None.
    return short if short and short != code and len(short) == 2 and _lookup('language', short) is not None else None
# Accept only a different two-letter result that is itself a registered language; otherwise report no hint with None.


# Validate a tag against the RFC 5646 grammar and the IANA registry and split it into parts.
# Input: any value (non-text is refused). Output: a dict described in the docstring. Raises ValueError with a plain
# message saying what is wrong. No files or network. Rules: only registered subtags, one extlang, u and t extensions
# only (what MKVToolNix accepts), variant prefixes are advice only. See https://www.rfc-editor.org/rfc/rfc5646.html .
def parse(tag):
    """The parts of a well-formed, fully registered tag as a dict, or ValueError with the reason.

    {'kind': 'tag' | 'private' | 'grandfathered', 'language', 'extlang', 'script', 'region', 'variants',
     'extensions' [(singleton, [subtags])], 'private' [subtags]}. Everything lower case."""
    # Refuse non-text input.
    if not isinstance(tag, str):
        # Plain message: names the expected kind of input so the user can fix it.
        _fail('A language tag is text such as en or en-ZA.')
    # strip removes spaces around the tag.
    text = tag.strip()
    # An empty tag is an error; 'und' is the way to say unknown.
    if not text:
        # Tell the user an empty tag is not allowed and that und means unknown, because und is what MKV and MP4 use for that.
        _fail('A language tag is not empty. Use und when the language is not known.')
    # Too long or not ASCII is never a valid tag.
    if len(text) > MAX_TAG or not text.isascii():
        # Reject text that is too long or has non-ASCII characters: the tag grammar allows only ASCII letters, digits and hyphens.
        _fail('A language tag is plain letters and digits joined by hyphens, such as en-ZA.')
    # Tags are case-insensitive: lower-case and split on hyphens.
    subtags = text.lower().split('-')
    # Each subtag must be 1 to 8 letters or digits (RFC 5646 section 2.1); fullmatch must match the whole string.
    if not all(re.fullmatch(r'[a-z0-9]{1,8}', part) for part in subtags):
        # Refuse the tag with a plain sentence.
        _fail('A language tag is plain letters and digits joined by hyphens, each part 1 to 8 characters, '
              'such as en-ZA.')
    # Rebuilt lower-case tag, used to look up grandfathered tags.
    lowered = '-'.join(subtags)
    # The result skeleton, filled in as the grammar is walked.
    result = {'kind': 'tag', 'language': '', 'extlang': '', 'script': '', 'region': '', 'variants': [],
              'extensions': [], 'private': []}
    # Registry loaded once from the cache.
    registry = _registry()
    # Grandfathered tags (such as i-klingon) and redundant tags with a preferred value are accepted whole.
    if lowered in registry['grandfathered'] or registry['redundant'].get(lowered, {}).get('preferred'):
        # Record the tag as one 'grandfathered' unit.
        result.update(kind='grandfathered', language=lowered)
        # Return at once: a grandfathered tag is already complete and needs no further grammar checks.
        return result
    # A tag starting with x is entirely private use.
    if subtags[0] == 'x':
        # Private use needs something after 'x-'.
        if len(subtags) < 2:
            # Reject 'x' alone: private use needs at least one subtag after the x.
            _fail('A private-use tag needs at least one part after x-, such as x-private.')
        # Keep everything after the 'x'.
        result.update(kind='private', private=subtags[1:])
        # Return at once: everything after x- is private and unchecked.
        return result
    # Other i- tags are not registered.
    if subtags[0] == 'i':
        # Reject i- tags that are not in the grandfathered list; the i prefix is reserved by IANA for registered legacy tags.
        _fail(f'"{text}" is not a registered tag.')
    # Index of the next subtag to read.
    position = 0
    # The first subtag is the language; ALIASES turns 'hbs' into 'sh'.
    language = ALIASES.get(subtags[0], subtags[0])
    # It must be letters.
    if not language.isalpha():
        # Refuse a first subtag that is not letters, for example a digit; the message says a tag must start with a language.
        _fail(f'"{subtags[0]}" is not a language. A tag starts with a language such as en.')
    # Reject one-letter first subtags: those are singletons and cannot be a language.
    if len(language) == 1:
        # Refuse a single-letter first subtag: single letters are extension singletons, never languages.
        _fail(f'"{subtags[0]}" is not a language. A tag starts with a language such as en.')
    # Reject four letters: RFC 5646 reserves 4-letter language subtags for future use.
    if len(language) == 4:
        # Refuse a four-letter first subtag: RFC 5646 reserves that length for future use.
        _fail(f'"{subtags[0]}" is a reserved four-letter code, not a language.')
    # Reject five to eight letters: RFC 5646 allows them as registered languages, but MKVToolNix accepts two or three letters only.
    if len(language) > 3:
        # Refuse five to eight letters: RFC 5646 allows registered languages that long, but MKVToolNix accepts two or three letters only.
        _fail(f'"{subtags[0]}" is too long for a language: MKVToolNix accepts two or three letters only.')
    # Language must be in the IANA registry.
    if _lookup('language', language) is None:
        # If it is a three-letter ISO code with a two-letter tag, point to that tag.
        short = _two_letter_form(language)
        # Use the hint when there is one.
        if short:
            # Name the two-letter tag in the message, because MKVToolNix and the app store 'fr' not 'fra'.
            _fail(f'"{subtags[0]}" is a three-letter code; the registered tag for this language is "{short}". Use "{short}".')
        # Fall through to the plain unknown-language message when there is no two-letter form.
        _fail(f'"{subtags[0]}" is not a language in the IANA registry.')
    # Record the validated (and alias-resolved) language in the result dict.
    result['language'] = language
    # Continue with the second subtag.
    position = 1
    # An optional extended language: exactly three letters right after the language.
    if position < len(subtags) and len(subtags[position]) == 3 and subtags[position].isalpha():
        # Look it up in the extlang table.
        extlang = _lookup('extlang', subtags[position])
        # A three-letter subtag in this slot must be a registered extended language; otherwise it is an error.
        if extlang is None:
            # Reject a three-letter subtag that is not a registered extended language (for example a mistyped region).
            _fail(f'"{subtags[position]}" is not a registered extended language.')
        # An extlang is held to its registry Prefix, such as 'zh' for 'yue'.
        if not _prefix_fits(extlang, language):
            # Say which language it needs.
            _fail(f'"{subtags[position]}" does not go with {language}; it needs {" or ".join(extlang["prefix"])}.')
        # Record the extended language in the result dict.
        result['extlang'] = subtags[position]
        # Advance the position so the next grammar slot (script) reads the following subtag.
        position += 1
        # A second three-letter subtag would be a second extlang.
        if position < len(subtags) and len(subtags[position]) == 3 and subtags[position].isalpha():
            # Reject two extended languages in a row: RFC 5646 allows up to three but MKVToolNix allows one.
            _fail('Only one extended language is accepted (MKVToolNix allows one).')
    # An optional script: exactly four letters.
    if position < len(subtags) and len(subtags[position]) == 4 and subtags[position].isalpha():
        # A four-letter subtag must be a registered script such as Latn or Hant.
        if _lookup('script', subtags[position]) is None:
            # Reject unknown script; title() shows it the way scripts are normally written, for example Latn.
            _fail(f'"{subtags[position].title()}" is not a registered script.')
        # Record the script in the result dict (lower case; recased later).
        result['script'] = subtags[position]
        # Advance the position so the next grammar slot (region) reads the following subtag.
        position += 1
    # An optional region: two letters or three digits (for example ZA or 419).
    if position < len(subtags) and (len(subtags[position]) == 2 and subtags[position].isalpha()
                                    or len(subtags[position]) == 3 and subtags[position].isdigit()):
        # A two-letter or three-digit subtag must be a registered region such as ZA or 419.
        if _lookup('region', subtags[position]) is None:
            # Show it in upper case.
            _fail(f'"{subtags[position].upper()}" is not a registered region.')
        # Record the region in the result dict (lower case; recased later).
        result['region'] = subtags[position]
        # Advance the position so the variant loop reads the following subtag.
        position += 1
    # Variants: five to eight characters, or four starting with a digit (RFC 5646 section 2.2.5).
    while position < len(subtags) and (len(subtags[position]) >= 5
                                       or len(subtags[position]) == 4 and subtags[position][0].isdigit()):
        # Look the variant up in the registry's variant table; None means it is not registered.
        variant = _lookup('variant', subtags[position])
        # Reject a variant that is not in the registry; variants cannot be invented.
        if variant is None:
            # Refuse an unregistered variant, naming it so the user can correct the spelling.
            _fail(f'"{subtags[position]}" is not a registered variant.')
        # The registry's Prefix of a variant is advice, not a rule MKVToolNix enforces (es-ES-valencia and lt-1996
        # are accepted by it), so a variant is accepted with any language. An extended language is held to its prefix.
        # The same variant twice is an error.
        if subtags[position] in result['variants']:
            # Refuse a repeated variant: RFC 5646 section 2.2.5 does not allow the same variant twice.
            _fail(f'The variant "{subtags[position]}" is given twice.')
        # Record the variant in the result dict.
        result['variants'].append(subtags[position])
        # Advance the position to the next possible variant.
        position += 1
    # Extension singletons already used.
    seen = set()
    # Extensions: a single character other than x starts one.
    while position < len(subtags) and len(subtags[position]) == 1 and subtags[position] != 'x':
        # The singleton letter.
        singleton = subtags[position]
        # Only u and t are accepted.
        if singleton not in REGISTERED_EXTENSIONS:
            # Reject any singleton other than u and t, because MKVToolNix refuses the others.
            _fail(f'"{singleton}" is not a registered extension (only u and t are; MKVToolNix refuses the others).')
        # Each extension may appear once.
        if singleton in seen:
            # Refuse a repeated extension singleton: each extension may appear only once (RFC 5646 section 2.2.6).
            _fail(f'The extension "{singleton}" is given twice.')
        # Remember this singleton so a second use is caught above.
        seen.add(singleton)
        # Move past the singleton.
        position += 1
        # The extension's subtags (two or more characters each).
        words = []
        # Take subtags until the next singleton.
        while position < len(subtags) and len(subtags[position]) >= 2:
            # Collect the subtag.
            words.append(subtags[position])
            # Advance the position past this extension subtag.
            position += 1
        # An extension needs at least one subtag.
        if not words:
            # Refuse an extension with no subtags after its singleton, because an empty extension is not valid.
            _fail(f'The extension "{singleton}" needs at least one part after it.')
        # Record the extension as a (singleton, subtags) pair.
        result['extensions'].append((singleton, words))
    # Private use at the end ('x-...').
    if position < len(subtags) and subtags[position] == 'x':
        # Needs something after it.
        if position + 1 >= len(subtags):
            # Reject a trailing 'x' with nothing after it.
            _fail('A private-use part needs at least one part after x-.')
        # Keep every subtag after the x as the private-use part, then mark the whole tag as read.
        result['private'] = subtags[position + 1:]
        # All consumed.
        position = len(subtags)
    # Anything left is out of order or unknown.
    if position < len(subtags):
        # Report the first subtag that did not fit any slot, and the part before it, so the user sees where the tag went wrong.
        _fail(f'"{subtags[position]}" does not fit in a language tag after {"-".join(subtags[:position])}.')
    # Return the dict: tag parts as lower-case strings, empty where absent.
    return result


# Public check that returns the reason as plain words instead of raising. Input: any tag. Output: None when valid, else the message.
def problem(tag):
    """None when the tag is valid, else the reason in plain words."""
    # Try the parser.
    try:
        # Result is discarded; only the error matters.
        parse(tag)
    # Catch just the validation error.
    except ValueError as error:
        # Return its message.
        return str(error)
    # Valid.
    return None


# Yes/no form of problem(). Input: a tag. Output: bool.
def check(tag):
    """True when the tag is well formed and every part of it is in the IANA registry."""
    # A tag is valid exactly when problem() has nothing to report.
    return problem(tag) is None


# Section: the canonical form.
# ---------------------------------------------------------------- the canonical form

# Apply RFC 5646 section 2.1.1 capitalisation to a tag's subtags: scripts Title case, two-letter regions UPPER, rest lower.
# Input: list of lower-case subtags. Output: list of strings. Everything after a one-letter singleton stays lower case.
def _case(parts):
    """Subtags in the case RFC 5646 recommends: scripts Title case, two-letter regions upper case, the rest lower.
    Extensions and private use (after a one-letter part) are lower case, as MKVToolNix stores them."""
    # Collects the cased subtags in order.
    out = []
    # Number each subtag.
    for position, part in enumerate(parts):
        # plain is True for subtags after the first that are not inside an extension or private-use part (i.e. no singleton earlier).
        plain = position and out[0] not in ('x', 'i') and not any(len(earlier) == 1 for earlier in parts[:position])
        # Title-case a four-letter alphabetic subtag (script), upper-case a two-letter one (region), keep the rest.
        out.append(part.title() if plain and len(part) == 4 and part.isalpha()
                   # Keep the part unchanged when it is not a script or region slot (language, variant, extension).
                   else part.upper() if plain and len(part) == 2 and part.isalpha() else part)
    # Return the cased subtags.
    return out


# Return the tag as MKVToolNix stores it. Input: any tag. Output: the canonical string. Raises ValueError for an invalid tag.
# Applies the registry's Preferred-Value (for example iw becomes he) and sorts extensions.
def canonical(tag):
    """The tag in the form MKVToolNix stores: the case convention, the registry's preferred values (iw to he,
    i-klingon to tlh, zh-yue to yue, zh-cmn-Hans to cmn-Hans, fr-FX to fr-FR), extensions in order. ValueError when
    the tag is not valid."""
    # Validate and split first; this raises the error.
    parsed = parse(tag)
    # Registry for preferred-value lookups.
    registry = _registry()
    # A private-use tag is just x- plus its parts.
    if parsed['kind'] == 'private':
        # Rebuild the private-use tag as 'x-' followed by its subtags.
        return 'x-' + '-'.join(parsed['private'])
    # A grandfathered or redundant tag may have a preferred modern replacement.
    if parsed['kind'] == 'grandfathered':
        # Find the entry in whichever table holds it.
        entry = registry['grandfathered'].get(parsed['language']) or registry['redundant'][parsed['language']]
        # If one exists, canonicalise that instead (recursion).
        if entry['preferred']:
            # Canonicalise the registry's preferred replacement tag; recursion ends because preferred tags have no further replacement.
            return canonical(entry['preferred'])
        # Otherwise keep the old tag, correctly cased.
        return '-'.join(_case(parsed['language'].split('-')))
    # Pull out the language and extlang.
    language, extlang = parsed['language'], parsed['extlang']
    # An extlang is folded in: zh-yue becomes yue.
    if extlang:
        # The extlang's preferred value is the new primary language.
        preferred = registry['extlang'][extlang]['preferred']
        # Use it, falling back to the extlang itself; the extlang slot is cleared.
        language, extlang = (preferred or extlang), ''
    # Fetch the language's registry entry so a Preferred-Value (such as he for iw) can replace it.
    entry = registry['language'].get(language)
    # Replace deprecated language codes (iw becomes he).
    if entry and entry['preferred']:
        # Use the preferred code.
        language = entry['preferred']
    # Region may also be deprecated (fr-FX).
    region = parsed['region']
    # If it has a preferred value...
    if region and registry['region'][region]['preferred']:
        # use it, lower-cased for later casing.
        region = registry['region'][region]['preferred'].lower()
    # Variants after replacement.
    variants = []
    # Go through each variant.
    for variant in parsed['variants']:
        # Its preferred replacement, if any.
        preferred = registry['variant'][variant]['preferred']
        # Use the replacement or the original.
        variants.append(preferred.lower() if preferred else variant)
    # Assemble: language, extlang, script, region, variants in RFC order, skipping empty ones. Backslash joins the two lines.
    parts = [language] + ([extlang] if extlang else []) + ([parsed['script']] if parsed['script'] else []) \
        + ([region] if region else []) + variants
    # Extensions sorted by singleton so output is stable.
    for singleton, words in sorted(parsed['extensions']):
        # Add the singleton then its subtags.
        parts += [singleton] + words
    # Private-use section last.
    if parsed['private']:
        # Add 'x' and its parts.
        parts += ['x'] + parsed['private']
    # Apply the case rules and join with hyphens.
    return '-'.join(_case(parts))


# Section: the old three-letter code that MP4 and Matroska files store.
# ---------------------------------------------------------------- the old three-letter code

# All ISO 639-2 codes in the bundled list. Output: a set of three-letter strings (bibliographic form).
def iso_639_2_codes():
    """Every ISO 639-2 code (bibliographic form) the bundled list holds."""
    # Keys of the first table, as a set.
    return set(_iso_639_2()[0])


# Convert a bibliographic code to the terminologic one ('chi' to 'zho'). Input: any code. Output: lower-case code; codes
# without a second spelling are returned unchanged.
def to_terminologic(code):
    """The terminologic spelling of a bibliographic ISO 639-2 code (chi gives zho); other codes are unchanged."""
    # Normalise to a bibliographic code first so either spelling can be given.
    code = BIBLIOGRAPHIC.get(str(code).lower(), str(code).lower())
    # Map to the terminologic code, or keep it.
    return TERMINOLOGIC.get(code, code)


# True if the code is an ISO 639-2 code in either spelling.
# Input: any value. Output: bool.
def is_iso_639_2(code):
    # Lower-case text form.
    code = str(code).lower()
    # Check the list and the bibliographic table.
    return code in _iso_639_2()[0] or code in BIBLIOGRAPHIC


# Find the ISO 639-2 code to write into a file for a tag, following the D-125 rule in the file's first line.
# Input: tag and form. Output: a three-letter code, or 'und' when none applies. Never raises: an invalid tag gives 'und'.
def legacy_code(tag, form='bibliographic'):
    """The ISO 639-2 code of a tag: its language's own code; if that language has none, the code of its macrolanguage
    (yue gives chi, or zho for form 'terminologic'); otherwise 'und'. A private-use tag is 'und'. This is what
    MKVToolNix writes, and Apple's advice for the MP4 language field ("the most compatible language code").

    form: 'bibliographic' (Matroska) or 'terminologic' (MP4 and QuickTime)."""
    # Canonicalise first.
    try:
        # Try it.
        text = canonical(tag)
    # Invalid tags become 'und' rather than an error, so writing a file never fails here.
    except ValueError:
        # Return 'und' (undetermined) so callers writing a file never fail on a bad tag.
        return 'und'
    # The first subtag.
    language = text.split('-')[0].lower()
    # Private use or i- has no ISO code.
    if language in ('x', 'i'):
        # Return 'und': private-use and legacy i- tags have no ISO 639-2 code.
        return 'und'
    # The two lookup tables.
    by_code, by_two = _iso_639_2()
    # Default answer.
    code = 'und'
    # Codes qaa to qtz are reserved for local use and are returned as they are.
    if re.fullmatch(r'q[a-t][a-z]', language):
        # Return it.
        return language   # the ISO 639-2 range set aside for local use
    # If the language is itself an extended language, remember its entry (for its Prefix).
    extlang = _registry()['extlang'].get(language)
    # Own code; then the language it is an extended language of (yue and cmn give zh, every sign language gives
    # sgn), which is what MKVToolNix does; then its macrolanguage (aat gives sq), which MKVToolNix leaves as 'und'
    # but is the most compatible code for the MP4 language field.
    # Candidates in order: own code, the language it is an extlang of, then its macrolanguage.
    for candidate in (language, extlang['prefix'][0] if extlang and extlang['prefix'] else '',
                      _registry()['language'].get(language, {}).get('macro', '')):
        # Skip empty candidates.
        if not candidate:
            # Skip this candidate and try the next one: an empty slot means there is no extlang or macrolanguage to try.
            continue
        # A two-letter candidate maps to its three-letter code.
        if len(candidate) == 2 and candidate in by_two:
            # Take that code.
            code = by_two[candidate]
        # A three-letter candidate is accepted if the list holds it.
        elif len(candidate) == 3 and candidate in by_code:
            # Take it.
            code = candidate
        # Or if it is a terminologic code with a bibliographic partner.
        elif candidate in BIBLIOGRAPHIC:
            # Take the bibliographic one.
            code = BIBLIOGRAPHIC[candidate]
        # Stop at the first candidate that produced a code, so the language's own code beats its extlang and macrolanguage.
        if code != 'und':
            # Leave the loop with the code found.
            break
    # Convert to the terminologic spelling for MP4 and QuickTime if asked.
    return TERMINOLOGIC.get(code, code) if form == 'terminologic' else code


# Convert a three-letter code read from a file into the tag the app uses. Input: any value (None allowed).
# Output: a two-letter tag, a registered three-letter tag, or 'und'. Never raises.
def tag_from_code(code):
    """The tag for a three-letter code read from a file: the two-letter one where there is one ('eng' to 'en'),
    else the three-letter code if it is a registered language, else 'und'."""
    # Treat None or empty as 'und'; lower-case.
    code = str(code or 'und').lower()
    # Convert terminologic to bibliographic.
    code = BIBLIOGRAPHIC.get(code, code)
    # The code table.
    by_code = _iso_639_2()[0]
    # A code with a two-letter partner returns that.
    if by_code.get(code):
        # Return the two-letter tag that goes with this three-letter code.
        return by_code[code]
    # Return a registered three-letter language (not an alias such as hbs) as the tag, otherwise 'und'.
    return code if code in _registry()['language'] and len(code) == 3 and not ALIASES.get(code) else 'und'


# Section: names and lists for the language picker.
# ---------------------------------------------------------------- names and lists for the picker

# Return the first Description of a subtag, or the subtag itself if there is none. kind is a registry table name.
def _names(kind, subtag):
    # Look the entry up.
    entry = _registry()[kind].get(subtag.lower())
    # Return the first Description, or the subtag itself when the registry has no description.
    return entry['names'][0] if entry and entry['names'] else subtag


# Describe a tag part by part for the picker. Input: a tag. Output: dict as in the docstring.
# Raises ValueError for an invalid tag.
def parts(tag):
    """{'tag', 'language', 'script', 'region', 'variants', 'name'}: each part as {'subtag', 'name'}; name is the whole
    tag in words, such as 'English (South Africa)'. ValueError when the tag is not valid."""
    # Canonical form of the tag.
    text = canonical(tag)
    # Parse it again.
    parsed = parse(text)
    # Result skeleton.
    result = {'tag': text, 'language': None, 'script': None, 'region': None, 'variants': [], 'name': text}
    # Private-use and grandfathered tags have no parts.
    if parsed['kind'] != 'tag':
        # Their name is 'Private use' or the tag itself.
        result['name'] = 'Private use' if parsed['kind'] == 'private' else text
        # Return early: private-use and grandfathered tags are shown as one name with no language, script or region parts.
        return result
    # The language is the first subtag.
    language = text.split('-')[0]
    # Language name plus its own name for the picker.
    result['language'] = {'subtag': language, 'name': _names('language', language),
                          'native': _native_names().get(language, '')}
    # A script is in Title case.
    if parsed['script']:
        # Scripts are written in Title case (Latn), so convert before the lookup and before showing it.
        script = parsed['script'].title()
        # Add script name.
        result['script'] = {'subtag': script, 'name': _names('script', script)}
    # A region is in upper case.
    if parsed['region']:
        # Regions are written in upper case (ZA), so convert before the lookup and before showing it.
        region = parsed['region'].upper()
        # Add region name.
        result['region'] = {'subtag': region, 'name': _names('region', region)}
    # List comprehension building one dict per variant.
    result['variants'] = [{'subtag': variant, 'name': _names('variant', variant)} for variant in parsed['variants']]
    # Collect script, region and variant names for the part in brackets.
    details = [item['name'] for item in (result['script'], result['region']) if item] \
        + [item['name'] for item in result['variants']]
    # Name is the language plus '(details)' when there are any (f-string with a nested join).
    result['name'] = result['language']['name'] + (f' ({", ".join(details)})' if details else '')
    # Return the dict the picker reads.
    return result


# Cached: built once because it walks the whole display list.
@lru_cache(maxsize=1)
# List every full tag the display list names, for the picker. Output: a list of dicts sorted by name.
# See the docstring. Uses canonical() and parts(), so errors are skipped, not raised.
def full_tags():
    """Every full tag (language plus script, region or variant, such as pt-BR, zh-Hant or sr-Latn-RS) that the bundled
    display list names, in the case RFC 5646 recommends, each as {'tag', 'name', 'native'}: name is the tag in words
    ('Portuguese (Brazil)'), native is the display list's own label. Only tags check() accepts are listed, so no
    entry can be a tag the app would then mark as not valid (#367, D-220). Sorted by name."""
    # Collects tags keyed by canonical text so duplicates merge.
    found = {}
    # Walk every display-list entry.
    for key, label in _native_names().items():
        # Only keys with a hyphen and a 2 or 3 letter language are full tags.
        if '-' not in key or not 2 <= len(key.split('-')[0]) <= 3:
            # Skip entries without a hyphen or whose language part is not two or three letters; plain languages are listed elsewhere.
            continue
        # Guard: a bad entry must not stop the whole list.
        try:
            # Canonical spelling.
            text = canonical(key)
            # Names for the tag.
            named = parts(text)
        # Skip entries the validator rejects (#367, D-220).
        except ValueError:
            # Skip an entry that the validator rejects, so the picker never offers a tag the app would flag as invalid (#367, D-220).
            continue
        # Keep the first label seen for this canonical tag; setdefault will not overwrite.
        found.setdefault(text, {'tag': text, 'name': named['name'], 'native': label})
    # Return the list sorted by name ignoring case, then by tag, so the picker order is stable.
    return sorted(found.values(), key=lambda item: (item['name'].casefold(), item['tag']))


# Build everything the picker shows in one dict. Output: dict with keys fileDate, tags, languages, scripts, regions, variants.
# No errors expected; reads the cached data.
def lists():
    """What the app's picker shows, from the registry: languages (each with the scripts and regions the app's display
    list knows for it, and the old three-letter codes files store for it), scripts, regions and variants (with the
    prefixes they fit), and `tags`, the full tags the display list names (see full_tags). Deprecated entries are left
    out."""
    # Registry data.
    registry = _registry()
    # Scripts and regions the display list mentions for each language.
    known = {}
    # Walk each display tag.
    for key in _native_names():
        # Split into pieces.
        pieces = key.split('-')
        # Only tags with a hyphen and a 2 or 3 letter language.
        if len(pieces) > 1 and 2 <= len(pieces[0]) <= 3:
            # Get or create this language's slot, holding a set of scripts and a set of regions seen in the display list.
            slot = known.setdefault(pieces[0], {'scripts': set(), 'regions': set()})
            # Look at each piece after the language.
            for piece in pieces[1:]:
                # Four letters means a script.
                if len(piece) == 4 and piece.isalpha():
                    # Store in Title case.
                    slot['scripts'].add(piece.title())
                # Two letters or three digits means a region.
                elif len(piece) == 2 and piece.isalpha() or len(piece) == 3 and piece.isdigit():
                    # Store the region in upper case, as regions are written.
                    slot['regions'].add(piece.upper())
    # Two-letter to three-letter table.
    by_two = _iso_639_2()[1]
    # Languages list built below.
    languages = []
    # Walk every registry language.
    for subtag, entry in registry['language'].items():
        # Skip deprecated entries and the private-use range.
        if entry['deprecated'] or subtag.startswith('q') and entry['scope'] == 'private-use':
            # Skip deprecated languages and the private-use range, which the user should not pick.
            continue
        # Extras for this language.
        extra = known.get(subtag, {})
        # Base item: code, name and native name.
        item = {'subtag': subtag, 'name': entry['names'][0] if entry['names'] else subtag,
                'native': _native_names().get(subtag, '')}
        # The three-letter code files store for this language.
        old = by_two.get(subtag)   # the three-letter ISO 639-2 code(s) files store for a two-letter language ('eng')
        # If there is one...
        if old:
            # Both spellings, as a sorted list, because files may store either (bibliographic or terminologic).
            item['codes'] = sorted({old, to_terminologic(old)})
        # Scripts: the default-suppressed script plus those the display list knows.
        if entry['suppress'] or extra.get('scripts'):
            # Union of both, sorted.
            item['scripts'] = sorted(set(extra.get('scripts', ())) | ({entry['suppress']} if entry['suppress'] else set()))
        # Regions from the display list.
        if extra.get('regions'):
            # Store them sorted.
            item['regions'] = sorted(extra['regions'])
        # Add the finished item to the picker's language list.
        languages.append(item)
    # Return the picker data: a dict with fileDate, tags, languages, scripts, regions and variants.
    return {
        # Date of the bundled registry.
        'fileDate': registry['date'],
        # Full tags.
        'tags': full_tags(),
        # Languages sorted by name ignoring case.
        'languages': sorted(languages, key=lambda item: (item['name'].casefold(), item['subtag'])),
        # Scripts: non-deprecated, non-private-use, excluding the 'qa' private range.
        'scripts': sorted(({'subtag': key.title(), 'name': entry['names'][0]} for key, entry in registry['script'].items()
                           if not entry['deprecated'] and entry['scope'] != 'private-use'
                           and not key.startswith('qa')), key=lambda item: item['name'].casefold()),
        # Regions: same filter, and excluding user-assigned x-codes.
        'regions': sorted(({'subtag': key.upper(), 'name': entry['names'][0]} for key, entry in registry['region'].items()
                           if not entry['deprecated'] and entry['scope'] != 'private-use'
                           and not (key.startswith('x') and key.isalpha())), key=lambda item: item['name'].casefold()),
        # Variants with the prefixes they fit.
        'variants': sorted(({'subtag': key, 'name': entry['names'][0], 'prefixes': entry['prefix']}
                            for key, entry in registry['variant'].items() if not entry['deprecated']),
                           key=lambda item: item['name'].casefold()),
    }
