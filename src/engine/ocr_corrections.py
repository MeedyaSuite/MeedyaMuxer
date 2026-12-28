# The versioned correction table for text read from picture subtitles (D-300 step 3, D-302), applied after Vision has read a line.
# Copyright © 2026 MWBM Partners. All rights reserved.
# How this file fits: src/engine/ocr_corrections.json holds the rules (ids, versions, plain-English descriptions, data); this file holds
# the small matching functions ("handlers") the rules name, and apply_table(), which runs them over one line. It is pure Python
# with no Vision and no file or network access apart from reading the JSON once, so tools/ocr_eval/score.py can measure it and
# remux_helper.draft_pgs_subtitles can use it. Rules are deliberately conservative: a missed fix costs a person one edit, a wrong
# fix puts a music note or a letter in dialogue that was right. Rules never fire inside a word.
"""Apply the OCR correction table to one line of text.

Path: src/engine/ocr_corrections.py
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


# What a handler may know about the whole cue (all its lines), not just its own line. Built by apply_cue().
#   english  : True only when the track language is English; letter lookalikes (J, S, s ...) are never touched otherwise.
#   evidence : True when the cue shows other signs of a song (see _cue_has_song_evidence); letters and '&' need it.
#   texts    : the current text of every line of the cue (bracket repair counts brackets across all of them).
# Handlers return the new line or None. They never see ctx=None.

# Does this token count as a letter lookalike of the note, in this rule? Input: token, rule. Output: bool.
def _is_letter(token, rule):
    """True when token is one of the rule's letter lookalikes."""
    # Letter tokens are optional in a rule (q-003 has only J).
    return token in rule.get('letter_tokens', [])


# May this token be turned into the note, given what the cue shows? Input: token, rule, ctx, long_enough (line has enough words).
# Output: bool. Symbols other than '&' always may (they are almost never real text); '&' needs evidence of a song because it is
# common in names and continued lines ('Procter &'); letters need English, evidence and a long enough line.
def _token_allowed(token, rule, ctx, long_enough):
    """Decide whether one lookalike token may become a music note."""
    # A letter: English tracks only, with song evidence, on a line long enough not to be a name.
    if _is_letter(token, rule):
        return ctx['english'] and ctx['evidence'] and long_enough
    # '&' is listed as needing evidence.
    if token in rule.get('evidence_tokens', []):
        return ctx['evidence']
    # Any other symbol token listed in the rule.
    return token in rule['tokens']


# Music note at the start of a line. Input: the line, the rule, ctx. Output: the new line or None when the rule does not fire.
def _note_start(text, rule, ctx):
    """Replace a lone lookalike token at the line start by the note."""
    # Split off the first token only; the rest keeps its own spacing.
    match = re.match(r'^(\S+)(\s+)(\S.*)$', text, re.S)
    # One token only (or nothing): the whole-line rule handles that case.
    if not match:
        return None
    # First token, the spacing and the rest.
    token, space, rest = match.groups()
    # Only listed tokens, and only when the cue allows them.
    if (token in rule['tokens'] or _is_letter(token, rule)) \
            and _token_allowed(token, rule, ctx, len(text.split()) >= rule['min_words_for_letters']):
        # Swap just the token.
        return rule['replacement'] + space + rest
    # Not a note lookalike here.
    return None


# Music note at the end of a line. Input and output as _note_start.
def _note_end(text, rule, ctx):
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
    # Only listed tokens, and only when the cue allows them.
    if (token in rule['tokens'] or _is_letter(token, rule)) \
            and _token_allowed(token, rule, ctx, len(text.split()) >= rule['min_words_for_letters']):
        # Swap just the token.
        return before + space + rule['replacement']
    # Not a note lookalike here.
    return None


# A line that is one lookalike token only. Input and output as _note_start.
def _note_whole_line(text, rule, ctx):
    """Replace a line that is only a lookalike token by the note."""
    # The trimmed line.
    token = text.strip()
    # Symbols (&, bullet, inverted question mark) always count when alone on a line; the letter J needs English and song evidence.
    if (token in rule['tokens'] or _is_letter(token, rule)) and _token_allowed(token, dict(rule, evidence_tokens=[]), ctx, True):
        # Keep any surrounding spaces as they were.
        return text.replace(token, rule['replacement'])
    # Anything else is left alone.
    return None


# The first and last token of a line, or None when the line has fewer than two tokens. Output: (first, last) or None.
def _edge_tokens(text):
    """Return the first and last whitespace-separated tokens of a line of two or more tokens."""
    # Split on whitespace.
    parts = text.split()
    # A line of one token has no separate edges.
    return (parts[0], parts[-1]) if len(parts) >= 2 else None


# Does the cue as a whole look like a song? True when any of: a real note character is already in it; a bullet or inverted
# question mark stands at a line start or end (those are almost never real text); a line is only one of the symbols; or one line has
# a lookalike at BOTH its start and its end ('J Hello there J'). Input: raw lines, the table. Output: bool.
def _cue_has_song_evidence(texts, table):
    """Decide whether other signs in the cue make a letter or '&' lookalike safe to change."""
    # A genuine note already there is the strongest sign.
    if any(ch in text for text in texts for ch in '♪♫'):
        return True
    # The start and end rules give the tokens used for the 'both ends' sign.
    starts = [r for r in active_rules(table) if r['handler'] == 'note_start']
    ends = [r for r in active_rules(table) if r['handler'] == 'note_end']
    # Each line.
    for text in texts:
        # A line that is only a symbol stand-in.
        if text.strip() in ('&', '•', '¿'):
            return True
        # Edge tokens, if the line has at least two.
        edges = _edge_tokens(text)
        # Fewer than two tokens: nothing more to check.
        if not edges:
            continue
        # Bullet or inverted question mark at either end.
        if edges[0] in ('•', '¿') or edges[1] in ('•', '¿'):
            return True
        # Same kind of lookalike (any listed token) at both ends, on a line of enough words.
        begins = any(edges[0] in r['tokens'] or _is_letter(edges[0], r) for r in starts)
        finishes = any(edges[1] in r['tokens'] or _is_letter(edges[1], r) for r in ends)
        # Both ends and at least three words, so 'J Smith J' style two-word lines do not count.
        if begins and finishes and len(text.split()) >= 3:
            return True
    # No sign found.
    return False


# Characters allowed between a bracket pair in a sound description.
_INNER = re.compile(r"^[^\W_][\w '\-,]*$")


# True when the text between brackets is all capitals or all lower case (mixed case is more likely real text).
def _uniform_case(inner):
    """Whether the letters of inner are all upper case or all lower case."""
    # Only letters count.
    letters = [c for c in inner if c.isalpha()]
    # Needs some letters; all one case.
    return bool(letters) and (all(c.isupper() for c in letters) or all(c.islower() for c in letters))


# How many opening and closing brackets of a rule's type are in the whole cue. Input: rule, ctx. Output: (opens, closes).
def _bracket_counts(rule, ctx):
    """Count the opening and closing brackets of this rule's kind across every line of the cue."""
    # Join all current lines; the counts are over the whole cue.
    whole = '\n'.join(ctx['texts'])
    # Opening and closing characters.
    return whole.count(rule['open']), whole.count(rule['close'])


# I, l or | in place of an opening bracket. Input: line, rule (with open and close characters), ctx. Output: new line or None.
# Safe-by-design: it fires only when the cue has exactly one closing bracket more than opening brackets of this kind, so the
# repair makes the whole cue balanced. A sound description that wraps onto two lines (open on line 1, close on line 2) is
# already balanced and is left alone, so a real first letter ('laughing loudly)') is never eaten.
def _open_bracket(text, rule, ctx):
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
    # Whole-cue balance: exactly one stray closing bracket, which the repair will pair up.
    opens, closes = _bracket_counts(rule, ctx)
    # Not exactly one more close than open: leave the text alone.
    if closes != opens + 1:
        return None
    # The words between the start and the closing bracket.
    inner = text[1:close]
    # Letters, digits, spaces, apostrophes, hyphens and commas only, in one case; a bare 'I' read as a word is not touched.
    if not _INNER.match(inner) or not _uniform_case(inner) or len(inner) < 3:
        return None
    # A capital I before lower-case letters is a real word start ('In case]'), so I is only taken before capitals.
    if text[0] == 'I' and not inner[0].isupper():
        return None
    # A lower-case first letter could be a real word's first letter, so a lower-case description is only repaired on a cue of
    # one line (a wrapped cue's second line starts mid-sentence, where the word may be real).
    if inner[0].islower():
        # A lower-case description is never repaired: 'lonely road)' is a real word, and no measured error needs this.
        return None
    # Swap the first character.
    return rule['replacement'] + text[1:]


# I, l or | in place of a closing bracket. Input and output as _open_bracket.
# Same safety: only when the cue has exactly one opening bracket more than closing ones of this kind.
def _close_bracket(text, rule, ctx):
    """Fix a confused closing bracket at the end of a sound description."""
    # The line opens with the bracket, has no closing one, and ends with | stuck to a word. Only | is taken: a capital I or l
    # at the end is as likely to be a real word ending after a dropped bracket ('[SPEAKING HINDI', 'lonely road)').
    match = re.match(r'^(\s*' + re.escape(rule['open']) + r')(.*\S)([|])$', text, re.S)
    # No such shape, or a closing bracket is there already.
    if not match or rule['close'] in text:
        return None
    # Whole-cue balance: exactly one stray opening bracket, which the repair will pair up.
    opens, closes = _bracket_counts(rule, ctx)
    # A wrapped description ('[SPEAKING HINDI' then 'WELL]') is already balanced and is left alone.
    if opens != closes + 1:
        return None
    # The part before the last character.
    inner, last = match.group(2), match.group(3)
    # Needs a word character directly before it, so 'I' as a separate word is not touched.
    if not inner[-1].isalpha() and not inner[-1].isdigit():
        return None
        # Same character set check as the opening rule.
    if not _INNER.match(inner) or len(inner) < 3:
        return None
    # Swap the last character.
    return match.group(1) + inner + rule['replacement']


# A lone | where the word I belongs. Input: line, rule. Output: new line or None.
def _pipe_as_i(text, rule, ctx):
    """Turn a lone | into I when a lower-case word follows."""
    # The | as a whole token (line edge or space on both sides) followed by a word that starts in lower case.
    new = re.sub(r'(^|(?<=\s))\|(?=\s+[a-z])', rule['replacement'], text)
    # Report a change only when there was one.
    return new if new != text else None


# The handler functions by name, as used in the JSON.
HANDLERS = {'note_start': _note_start, 'note_end': _note_end, 'note_whole_line': _note_whole_line,
            'open_bracket': _open_bracket, 'close_bracket': _close_bracket, 'pipe_as_i': _pipe_as_i}


# Whether a track language means English. Input: language as the manifest or a caller gives it ('eng', 'en', 'en-GB', None).
# Output: bool. Unknown or 'und' is NOT English, so letter lookalikes are left alone (a missed note beats a wrong letter).
def is_english(language):
    """True only for English language codes."""
    # Nothing, or not text: not English.
    if not language:
        return False
    # First part of a regional tag, lower case.
    base = str(language).lower().split('-')[0].split('_')[0]
    # Two- and three-letter English codes.
    return base in ('en', 'eng')


# Apply every active rule to a WHOLE cue, in table order. Input: the cue's lines (strings), the track language, optionally a table.
# Output: a list with one (new text, rule ids) pair per line. Doing the whole cue at once is what lets the rules see that a
# sound description wraps over two lines, or that a cue shows other signs of a song.
def apply_cue(texts, language=None, table=None):
    """Return [(corrected text, ids of the rules applied)] for each line of a cue."""
    # The shipped table is read once and cached.
    table = table or cached_table()
    # Working copy of the lines, and the ids recorded per line.
    current = list(texts)
    applied = [[] for _ in current]
    # Facts about the cue shared by every rule (evidence is judged on Vision's own text, before any change).
    ctx = {'english': is_english(language), 'evidence': _cue_has_song_evidence(current, table), 'texts': current}
    # Each active rule in order.
    for rule in active_rules(table):
        # Each line in turn; later lines see earlier changes through ctx['texts'] (the same list).
        for index, text in enumerate(current):
            # The rule's matching function.
            new = HANDLERS[rule['handler']](text, rule, ctx)
            # Record only real changes.
            if new is not None and new != text:
                # Keep the new text (ctx sees it because it is the same list) and note the rule.
                current[index] = new
                applied[index].append(rule['id'])
    # Pair each line with its ids.
    return list(zip(current, applied))


# Apply the table to one line alone (a cue of one line). Input: line, optionally a table and the track language.
# Output: (new text, list of rule ids). Kept for simple callers and tests; the draft uses apply_cue.
def apply_table(text, table=None, language=None):
    """Return (corrected text, ids of the rules applied) for one line treated as a whole cue."""
    # A one-line cue.
    return apply_cue([text], language, table)[0]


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
