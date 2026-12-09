# The versioned correction table for text read from picture subtitles (D-300 step 3, D-302), applied after Vision has read a line.
# Copyright © 2026 MWBM Partners. All rights reserved.
# How this file fits: src/ocr_corrections.json holds the rules (ids, versions, plain-English descriptions, data); this file holds
# the small matching functions ("handlers") the rules name, and apply_table(), which runs them over one line. It is pure Python
# with no Vision and no file or network access apart from reading the JSON once, so tools/ocr_eval/score.py can measure it and
# remux_helper.draft_pgs_subtitles can use it. Rules are deliberately conservative: a missed fix costs a person one edit, a wrong
# fix puts a music note or a letter in dialogue that was right. Rules never fire inside a word.
"""Apply the OCR correction table to one line of text.

Path: src/ocr_corrections.py
"""
# json reads the table.
import json
# re finds tokens and patterns.
import re
# Path locates the JSON next to this file.
from pathlib import Path

# Where the table lives.
TABLE_PATH = Path(__file__).resolve().parent / 'ocr_corrections.json'
# Characters that mean "a comma, colon, dash or similar came before", which makes a trailing letter probably a name or an answer.
_PUNCTUATION_BEFORE = ',:;-–—'


# Read the table from disk. Input: optional path (tests pass their own). Output: the parsed dict with table_version and rules.
def load_table(path=None):
    """Load the correction table JSON."""
    # Plain JSON, UTF-8.
    return json.loads(Path(path or TABLE_PATH).read_text(encoding='utf-8'))


# Only rules not retired take part. Input: the table. Output: list of rule dicts in table order.
def active_rules(table):
    """Return the rules whose retired_in is empty."""
    # A rule with a retired_in version is kept in the file for the record but never applied.
    return [rule for rule in table['rules'] if not rule.get('retired_in')]


# Music note at the start of a line. Input: the line and the rule. Output: the new line or None when the rule does not fire.
def _note_start(text, rule):
    """Replace a lone lookalike token at the line start by the note."""
    # Split off the first token only; the rest keeps its own spacing.
    match = re.match(r'^(\S+)(\s+)(\S.*)$', text, re.S)
    # One token only (or nothing): the whole-line rule handles that case.
    if not match:
        return None
    # First token, the spacing and the rest.
    token, space, rest = match.groups()
    # A symbol token always counts; a letter token needs a long enough line so 'J Smith' is left alone.
    if token in rule['tokens'] or (token in rule['letter_tokens'] and len(text.split()) >= rule['min_words_for_letters']):
        # Swap just the token.
        return rule['replacement'] + space + rest
    # Not a note lookalike.
    return None


# Music note at the end of a line. Input and output as _note_start.
def _note_end(text, rule):
    """Replace a lone lookalike token at the line end by the note."""
    # Last token only, with the text before it and the spacing between.
    match = re.match(r'^(.*\S)(\s+)(\S+)$', text, re.S)
    # Needs something before the token.
    if not match:
        return None
    # Text before, the spacing, and the last token.
    before, space, token = match.groups()
    # After a comma, colon or dash a trailing letter is more likely a name ('Thanks, J').
    if before[-1] in _PUNCTUATION_BEFORE:
        return None
    # Symbol tokens always count; letter tokens need a long enough line.
    if token in rule['tokens'] or (token in rule['letter_tokens'] and len(text.split()) >= rule['min_words_for_letters']):
        # Swap just the token.
        return before + space + rule['replacement']
    # Not a note lookalike.
    return None


# A line that is one lookalike token only. Input and output as _note_start.
def _note_whole_line(text, rule):
    """Replace a line that is only a lookalike token by the note."""
    # The trimmed line must be exactly one listed token.
    if text.strip() in rule['tokens']:
        # Keep any surrounding spaces as they were.
        return text.replace(text.strip(), rule['replacement'])
    # Anything else is left alone.
    return None


# Characters allowed between a bracket pair in a sound description.
_INNER = re.compile(r"^[^\W_][\w '\-,]*$")


# True when the text between brackets is all capitals or all lower case (mixed case is more likely real text).
def _uniform_case(inner):
    """Whether the letters of inner are all upper case or all lower case."""
    # Only letters count.
    letters = [c for c in inner if c.isalpha()]
    # Needs some letters; all one case.
    return bool(letters) and (all(c.isupper() for c in letters) or all(c.islower() for c in letters))


# I, l or | in place of an opening bracket. Input: line, rule (with open and close characters). Output: new line or None.
def _open_bracket(text, rule):
    """Fix a confused opening bracket at the start of a sound description."""
    # Start with I, l or | stuck to the word after it.
    match = re.match(r'^[Il|](\S)', text)
    # No such start.
    if not match:
        return None
    # The closing bracket must exist and the opening one must not (else the bracket is already there).
    close = text.find(rule['close'])
    # Missing, or an opening bracket exists.
    if close < 3 or rule['open'] in text:
        return None
    # The words between the start and the closing bracket.
    inner = text[1:close]
    # Letters, digits, spaces, apostrophes, hyphens and commas only, in one case; a bare 'I' read as a word is not touched.
    if not _INNER.match(inner) or not _uniform_case(inner) or len(inner) < 3:
        return None
    # A capital I before lower-case letters is a real word start ('In case]'), so I is only taken before capitals.
    if text[0] == 'I' and not inner[0].isupper():
        return None
    # Swap the first character.
    return rule['replacement'] + text[1:]


# I, l or | in place of a closing bracket. Input and output as _open_bracket.
def _close_bracket(text, rule):
    """Fix a confused closing bracket at the end of a sound description."""
    # The line opens with the bracket, has no closing one, and ends with I, l or | stuck to a word.
    match = re.match(r'^(\s*' + re.escape(rule['open']) + r')(.*\S)([Il|])$', text, re.S)
    # No such shape, or a closing bracket is there already.
    if not match or rule['close'] in text:
        return None
    # The part before the last character.
    inner, last = match.group(2), match.group(3)
    # Needs a word character directly before it, so 'I' as a separate word is not touched.
    if not inner[-1].isalpha() and not inner[-1].isdigit():
        return None
    # I and l are only taken after capitals ('[DOOR SLAMSI'); | is taken after anything.
    if last != '|' and not inner[-1].isupper():
        return None
    # Same character set check as the opening rule.
    if not _INNER.match(inner) or len(inner) < 3:
        return None
    # Swap the last character.
    return match.group(1) + inner + rule['replacement']


# A lone | where the word I belongs. Input: line, rule. Output: new line or None.
def _pipe_as_i(text, rule):
    """Turn a lone | into I when a lower-case word follows."""
    # The | as a whole token (line edge or space on both sides) followed by a word that starts in lower case.
    new = re.sub(r'(^|(?<=\s))\|(?=\s+[a-z])', rule['replacement'], text)
    # Report a change only when there was one.
    return new if new != text else None


# The handler functions by name, as used in the JSON.
HANDLERS = {'note_start': _note_start, 'note_end': _note_end, 'note_whole_line': _note_whole_line,
            'open_bracket': _open_bracket, 'close_bracket': _close_bracket, 'pipe_as_i': _pipe_as_i}


# Apply every active rule to one line, in table order. Input: the line, optionally a table (default: the shipped one).
# Output: (new text, list of rule ids that changed it). A line nothing matches comes back unchanged with an empty list.
def apply_table(text, table=None):
    """Return (corrected text, ids of the rules applied) for one line."""
    # The shipped table is read once and cached.
    table = table or cached_table()
    # Rule ids that changed the text.
    applied = []
    # Each active rule in order.
    for rule in active_rules(table):
        # The rule's matching function.
        new = HANDLERS[rule['handler']](text, rule)
        # Record only real changes.
        if new is not None and new != text:
            # Keep the new text and note the rule.
            text = new
            applied.append(rule['id'])
    # Done.
    return text, applied


# The shipped table, read once. Input: none. Output: the table dict.
_CACHE = []


def cached_table():
    """Return the shipped table, loading it on first use."""
    # First call reads the file.
    if not _CACHE:
        # Keep it for later calls.
        _CACHE.append(load_table())
    # The one cached copy.
    return _CACHE[0]


# Whether cleanup is wanted, from the MEEDYA_OCR_CLEANUP setting. Input: the environment mapping. Output: bool.
# Missing means on (D-300); only the text '0' turns it off.
def cleanup_enabled(environment):
    """True unless MEEDYA_OCR_CLEANUP is '0'."""
    # Default on.
    return environment.get('MEEDYA_OCR_CLEANUP', '1') != '0'
