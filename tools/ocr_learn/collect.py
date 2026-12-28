#!/usr/bin/env python3
# Compare what the picture-subtitle reader (Vision) read with what a person corrected, and keep only short character mix-ups.
# Copyright © 2026 MWBM Partners. All rights reserved.
# How this file fits: first step of the OCR learning file (decision D-302, refining D-300). It reads an *.ocr-review.json
# (written by draft_pgs_subtitles in src/engine/remux_helper.py) and the person's corrected *.reviewed.srt, lines the two texts up
# character by character, and writes or merges a *.ocrlearn file. It never touches the app and never uploads anything.
# The file holds counts of short mix-ups only: never whole lines, words, times, names, paths or pictures.
"""Build or update an `.ocrlearn` learning file from one review file and its corrected SRT.

Path: tools/ocr_learn/collect.py

Usage: collect.py X.ocr-review.json X.reviewed.srt [--language en] [--source pgs|vobsub|dvb] [--out FILE]
"""
# argparse reads the command line; json reads and writes files; re checks shapes of values; sys gives exit codes.
import argparse
# Loads the scorer's library by file path.
import importlib.util
# Reads and writes the review and learning files.
import json
# Pattern checks for times, versions and SRT blocks.
import re
# Exit codes and error output.
import sys
# Character categories, to drop control characters.
import unicodedata
# date stamps the file; Fraction converts 90 kHz ticks to milliseconds exactly (same maths as the app's srt_timestamp).
from datetime import date
# Exact tick-to-millisecond maths.
from fractions import Fraction
# HTMLParser strips the SRT style tags the same way the app's own reader does.
from html.parser import HTMLParser
# File paths.
from pathlib import Path

# Absolute path of the project root: this file is tools/ocr_learn/collect.py, so parents[2].
ROOT = Path(__file__).resolve().parents[2]
# Load the scorer's library by path (tools/ocr_eval is not a package) so its edit-distance code is reused, not copied.
_spec = importlib.util.spec_from_file_location('ocr_eval_lib', ROOT / 'tools' / 'ocr_eval' / 'ocr_eval_lib.py')
# Make the library module object.
eval_lib = importlib.util.module_from_spec(_spec)
# Run the library so its functions exist.
_spec.loader.exec_module(eval_lib)

# The file format name and schema number; a file with anything else is refused when merging.
FORMAT = 'meedya-ocrlearn'
# Only schema 1 exists so far.
SCHEMA = 1
# Table version of the correction table (src/engine/ocr_corrections.json); 0 until step 3 of D-300 exists.
TABLE_VERSION = 0
# The only situations a mix-up is filed under.
CONTEXTS = ('line-start', 'line-end', 'between-letters', 'next-to-space', 'next-to-bracket', 'next-to-digit', 'other')
# The only source types, and the picture-height bands (pixels) a track is filed under.
SOURCES = ('pgs', 'vobsub', 'dvb')
# Picture-height bands in pixels.
BANDS = (480, 576, 720, 1080)
# A cue is skipped as a rewrite when the edit changes more than this share of it.
REWRITE_LIMIT = 0.40
# The longest piece of text allowed on either side of a pair.
MAX_SIDE = 3
# Letters and symbols whose "kept unchanged" counts are recorded: every non-letter, plus these classic look-alikes.
KEPT_LETTERS = set('lI1|0Oi!')
# Brackets for the next-to-bracket situation.
BRACKETS = set('()[]{}<>')


# Collects only the visible text of an SRT cue, dropping <i>, <b>, <u>, <font> and any other tag.
class _TextOnly(HTMLParser):
    """HTMLParser that keeps text (entities decoded) and ignores every tag."""

    # Start with no text.
    def __init__(self):
        # Set up the parser's own state first.
        super().__init__()
        # Text pieces seen so far.
        self.parts = []

    # Keep each run of text between tags.
    def handle_data(self, data):
        # Append the decoded text.
        self.parts.append(data)


# Remove tags and control characters from one cue's text, keeping line breaks.
# Input: raw SRT cue text. Output: lines of plain text, whitespace tidied per line, empty lines dropped.
def clean_lines(raw):
    """Return the visible text of an SRT cue as a list of tidied lines."""
    # Strip tags with the HTML parser.
    parser = _TextOnly()
    # Give the tag stripper the raw cue text.
    parser.feed(raw)
    # Flush anything the parser still holds.
    parser.close()
    # Put the text pieces back together.
    text = ''.join(parser.parts)
    # Tidy each line: NFC form, control characters removed, whitespace collapsed.
    lines = []
    # Tidy each line on its own.
    for line in text.split('\n'):
        # Drop control (Cc) characters, such as tabs and escapes, and format (Cf) ones, such as zero-width marks.
        kept = ''.join(c for c in line if unicodedata.category(c) not in ('Cc', 'Cf'))
        # Collapse spacing the same way the scorer does.
        tidy = eval_lib.normalise(kept)
        # Empty lines are dropped.
        if tidy:
            # Keep the tidy line.
            lines.append(tidy)
    # Hand back the lines.
    return lines


# Convert 90 kHz ticks to an SRT timing text 'HH:MM:SS,mmm' (the same rounding as srt_timestamp in src/engine/remux_helper.py).
def srt_time(ticks):
    """Return the SRT time text for a tick count."""
    # Milliseconds rounded exactly, then split into parts.
    seconds, millis = divmod(round(Fraction(ticks, 90)), 1000)
    # Seconds into minutes and seconds.
    minutes, seconds = divmod(seconds, 60)
    # Minutes into hours and minutes.
    hours, minutes = divmod(minutes, 60)
    # Zero-padded SRT time text.
    return f'{hours:02}:{minutes:02}:{seconds:02},{millis:03}'


# Read a corrected SRT into {timing line: [text lines]}. Input: file path. Output: the dict; blocks without text are kept empty.
def read_reviewed_srt(path):
    """Parse an SRT file into a dict keyed by its timing line."""
    # Accept both Unix and Windows line ends, and a leading byte-order mark.
    text = Path(path).read_text(encoding='utf-8-sig').replace('\r\n', '\n').replace('\r', '\n')
    # Corrected text keyed by timing line.
    cues = {}
    # Blocks are separated by blank lines.
    for block in re.split(r'\n\s*\n', text.strip()):
        # The block's lines: number, timing, text.
        lines = block.split('\n')
        # Find the timing line (the first line containing ' --> ').
        for index, line in enumerate(lines[:2]):
            # This is the timing line.
            if '-->' in line:
                # Normalise spacing so the key matches the review's.
                timing = re.sub(r'\s+', ' ', line.strip())
                # Everything after the timing line is the text.
                cues[timing] = clean_lines('\n'.join(lines[index + 1:]))
                # Stop looking once the timing line is found.
                break
    # Hand back the corrected cues.
    return cues


# Pick the nearest picture-height band for a canvas height in pixels. Input: height. Output: 480, 576, 720 or 1080.
def height_band(height):
    """Return the band the picture height falls in."""
    # Thresholds are the midpoints between neighbouring bands.
    if height <= 528:
        # Closest to 480 (DVD NTSC).
        return 480
    # Next band up.
    if height <= 648:
        # Closest to 576 (DVD PAL).
        return 576
    # Next band up.
    if height <= 900:
        # Closest to 720.
        return 720
    # Anything taller counts as 1080.
    return 1080


# Line up two strings with edit-distance alignment. Output: a list of (read_index_start, read_index_end, fixed_text) chunks
# for each run of changes, where the read slice is read[start:end] and fixed_text is what replaced it; matched characters
# are reported separately as single-character positions in the second return value.
def align(read, fixed):
    """Return (changes, matched_read_indexes) from a character-level edit-distance alignment of read to fixed."""
    # Lengths of the two texts.
    n, m = len(read), len(fixed)
    # dist[i][j] is the edit distance between read[:i] and fixed[:j]; this is the same measure as eval_lib.edit_distance,
    # kept as a full table here because the alignment needs to walk back through it.
    dist = [[0] * (m + 1) for _ in range(n + 1)]
    # First column: i deletions.
    for i in range(n + 1):
        # Turning i characters into nothing costs i.
        dist[i][0] = i
    # First row: j insertions.
    for j in range(m + 1):
        # Building j characters from nothing costs j.
        dist[0][j] = j
    # Fill the table row by row.
    for i in range(1, n + 1):
        # And column by column.
        for j in range(1, m + 1):
            # Cheapest of delete, insert or replace.
            dist[i][j] = min(dist[i - 1][j] + 1, dist[i][j - 1] + 1, dist[i - 1][j - 1] + (read[i - 1] != fixed[j - 1]))
    # Walk back from the end, labelling each step as match, replace, delete or insert.
    steps = []
    # Start at the end of both texts.
    i, j = n, m
    # Until both texts are used up.
    while i or j:
        # Same character on both sides: a match.
        if i and j and read[i - 1] == fixed[j - 1] and dist[i][j] == dist[i - 1][j - 1]:
            # Record the match.
            steps.append(('=', i - 1, j - 1))
            # Step back in both texts.
            i, j = i - 1, j - 1
        elif i and j and dist[i][j] == dist[i - 1][j - 1] + 1:
            # Record a replacement.
            steps.append(('~', i - 1, j - 1))
            # Step back in both texts.
            i, j = i - 1, j - 1
        elif i and dist[i][j] == dist[i - 1][j] + 1:
            # Record a deletion (read character dropped).
            steps.append(('-', i - 1, j))
            # Step back in the read text only.
            i -= 1
        else:
            # Record an insertion (corrected character added).
            steps.append(('+', i, j - 1))
            # Step back in the corrected text only.
            j -= 1
    # The walk went backwards; put it in reading order.
    steps.reverse()
    # Group consecutive non-match steps into one change chunk.
    changes, matched = [], []
    # No change chunk is open.
    current = None
    # Go through the steps in order.
    for kind, ri, fj in steps:
        # A match ends any open chunk.
        if kind == '=':
            # Remember which read characters were left alone.
            matched.append(ri)
            # No change chunk is open.
            current = None
            # Move on to the next item.
            continue
        # Start a new chunk when none is open: remember where in the read text it begins.
        if current is None:
            # Open a chunk: read start, read end, corrected text.
            current = [ri, ri, '']
            # Keep the chunk.
            changes.append(current)
        # Deletions and replacements consume a read character; insertions and replacements add a fixed character.
        if kind in '-~':
            # The chunk now covers this read character.
            current[1] = ri + 1
        # Insertions and replacements add corrected text.
        if kind in '+~':
            # Add the corrected character.
            current[2] += fixed[fj]
    # Hand back the chunks and matches.
    return [tuple(c) for c in changes], matched


# Name the situation of a mix-up from the characters on each side of it in the read text.
# Input: the read text (lines joined by newline), the start and end of the changed part. Output: one of CONTEXTS.
def context_of(text, start, end):
    """Classify where in the line a change sits."""
    # Character before the change; a newline at the very start.
    before = text[start - 1] if start > 0 else '\n'
    # Character after the change; a newline at the very end.
    after = text[end] if end < len(text) else '\n'
    # Edges of the line come first.
    if before == '\n':
        # Change begins the line.
        return 'line-start'
    # Change ends the line.
    if after == '\n':
        # Change ends the line.
        return 'line-end'
    # Then neighbours that are brackets, digits or spaces.
    if before in BRACKETS or after in BRACKETS:
        # A bracket sits beside it.
        return 'next-to-bracket'
    # A digit sits beside it.
    if before.isdigit() or after.isdigit():
        # A digit sits beside it.
        return 'next-to-digit'
    # A space sits beside it.
    if before == ' ' or after == ' ':
        # A space sits beside it.
        return 'next-to-space'
    # Both neighbours are letters.
    if before.isalpha() and after.isalpha():
        # Inside a word.
        return 'between-letters'
    # Anything else, such as punctuation on both sides.
    return 'other'


# Decide whether a piece of text may be recorded on one side of a pair.
# A side is fine when it is at most MAX_SIDE characters and is not made only of three letters (which could be a word).
def side_ok(text):
    """True when the text is short enough and could not be a three-letter word."""
    # Short, and not a possible three-letter word.
    return len(text) <= MAX_SIDE and not (len(text) == MAX_SIDE and text.isalpha())


# Work out the learning numbers for one cue. Input: Vision's lines and the corrected lines. Output: None when the cue is
# skipped as a rewrite, else (pairs dict, kept dict, characters compared). Keys: pairs (from, to, context), kept (token, context).
def compare_cue(read_lines, fixed_lines):
    """Compare one cue; return (pairs, kept, chars) or None when it is a rewrite rather than an OCR error."""
    # Lines joined by newline so line start and end can be recognised; tidy each Vision line the same way as the corrected ones.
    read_clean = [eval_lib.normalise(''.join(c for c in line if unicodedata.category(c) not in ('Cc', 'Cf')))
                  for line in read_lines]
    # Vision's text, one line per picture line.
    read = '\n'.join(line for line in read_clean if line)
    # The person's text, the same way.
    fixed = '\n'.join(fixed_lines)
    # Nothing read or nothing corrected cannot be aligned usefully.
    if not read or not fixed:
        # Skipped: not usable as an OCR example.
        return None
    # A cue whose edit touches more than the limit is a rewrite, not an OCR error (uses the scorer's edit distance).
    if eval_lib.edit_distance(read, fixed) / max(len(read), len(fixed)) > REWRITE_LIMIT:
        # Skipped: not usable as an OCR example.
        return None
    # Line the two texts up.
    changes, matched = align(read, fixed)
    # Tables of changes and of left-alone characters.
    pairs, kept = {}, {}
    # Look at each run of changes.
    for start, end, to in changes:
        # What Vision read there.
        frm = read[start:end]
        # Skip pieces that carry a newline, are too long, or could be a short word.
        if '\n' in frm or '\n' in to or not side_ok(frm) or not side_ok(to):
            # Move on to the next item.
            continue
        # Table key: from, to and the situation.
        key = (frm, to, context_of(read, start, end))
        # Count it.
        pairs[key] = pairs.get(key, 0) + 1
    # Kept tokens: single characters that matched unchanged and are not ordinary letters or digits.
    for index in matched:
        # The character left alone.
        char = read[index]
        # Ordinary letters, digits and spaces are not recorded.
        if char == '\n' or char == ' ' or (char.isalnum() and char not in KEPT_LETTERS):
            # Move on to the next item.
            continue
        # Table key: the character and its situation.
        key = (char, context_of(read, index, index + 1))
        # Count it.
        kept[key] = kept.get(key, 0) + 1
    # Hand back the tables and the characters compared.
    return pairs, kept, len(read.replace('\n', ''))


# Add one input pair of files to a group's running totals. Input: the group dict, a result from compare_cue.
def add_to_group(group, result):
    """Add one cue's numbers to the group."""
    # Unpack one cue's numbers.
    pairs, kept, chars = result
    # One more cue compared.
    group['cues_compared'] += 1
    # Add its characters.
    group['chars_compared'] += chars
    # Pair counts are keyed in a side table keyed by (from, to, context).
    for (frm, to, context), count in pairs.items():
        # Add the pair's count.
        group['_pairs'][(frm, to, context)] = group['_pairs'].get((frm, to, context), 0) + count
    # Now the left-alone characters.
    for (token, context), count in kept.items():
        # Add the count.
        group['_kept'][(token, context)] = group['_kept'].get((token, context), 0) + count


# Read the app version and build number from BuildApp.command if present. Output: (version text or None, build int or None).
def app_version_and_build():
    """Return the app version and build number typed into BuildApp.command, or (None, None)."""
    # Where the version numbers are typed in.
    script = ROOT / 'BuildApp.command'
    # Not present (for example a copied-out tool).
    if not script.exists():
        # Skipped: not usable as an OCR example.
        return None, None
    # Read the script as text.
    text = script.read_text(encoding='utf-8', errors='replace')
    # The build number: the app_build= line, or (older commits) the literal CFBundleVersion line.
    build = re.search(r'^app_build=(\d+)\s*$', text, re.M) or re.search(r'<key>CFBundleVersion</key><string>(\d+)</string>', text)
    # The version: the app_version= line, or (older commits) the literal CFBundleShortVersionString line.
    version = re.search(r'^app_version=([0-9.]+)\s*$', text, re.M) or re.search(r'<key>CFBundleShortVersionString</key><string>([0-9.]+)</string>', text)
    # Version text and build number, or None.
    return (version.group(1) if version else None), (int(build.group(1)) if build else None)


# The macOS major version, for example 27, or None when it cannot be read.
def macos_major():
    """Return the macOS major version number."""
    # Needed only here.
    import platform
    # Empty on a non-Mac.
    version = platform.mac_ver()[0]
    # Major number only.
    return int(version.split('.')[0]) if version else None


# Compare one review file with one corrected SRT. Output: (group key, group dict, skipped counts).
# group key is (language, source, band). The group dict holds the counters and the pair and kept tables.
def collect(review_path, srt_path, language, source):
    """Return the learning numbers for one input pair of files."""
    # Vision's cues.
    review = json.loads(Path(review_path).read_text(encoding='utf-8'))
    # The person's corrected cues.
    reviewed = read_reviewed_srt(srt_path)
    # Picture height band from the first cue that has a canvas.
    heights = [cue['canvas'][1] for cue in review if cue.get('canvas')]
    # No picture size anywhere.
    if not heights:
        # Refuse: the group cannot be filed.
        raise ValueError('The review file has no picture size, so the height band cannot be set.')
    # Band for this track.
    band = height_band(heights[0])
    # The running totals for this input pair.
    group = {'language': language, 'source': source, 'height_band': band, 'tracks': 1,
             'cues_compared': 0, 'chars_compared': 0, '_pairs': {}, '_kept': {}}
    # Counts of cues left out, printed but not stored.
    skipped = {'retimed': 0, 'rewritten': 0, 'no_text': 0}
    # Go through every review cue.
    for cue in review:
        # Cues with no end time cannot be matched by timing line.
        if cue.get('end_90khz') is None:
            # Count it.
            skipped['no_text'] += 1
            # Move on to the next item.
            continue
        # The timing line to look for.
        timing = f"{srt_time(cue['start_90khz'])} --> {srt_time(cue['end_90khz'])}"
        # No reviewed cue at this timing: the person retimed, merged or deleted it.
        if timing not in reviewed:
            # Count it.
            skipped['retimed'] += 1
            # Move on to the next item.
            continue
        # Compare the two texts.
        result = compare_cue([line.get('text', '') for line in cue.get('lines', [])], reviewed[timing])
        # Rewrite or empty.
        if result is None:
            # Count it.
            skipped['rewritten'] += 1
            # Move on to the next item.
            continue
        # Add the numbers.
        add_to_group(group, result)
    # Every pair seen in this input pair counts the track once.
    group['_tracks_of'] = {key: 1 for key in group['_pairs']}
    # Hand back the totals.
    return group, skipped


# Turn the working group (tuple-keyed tables) into the JSON shape. Output: a dict with sorted lists.
def group_to_json(group):
    """Return the JSON-ready form of a working group."""
    # Pairs as JSON rows, sorted.
    pairs = [{'from': f, 'to': t, 'context': c, 'count': n, 'tracks': group['_tracks_of'].get((f, t, c), 1)}
             for (f, t, c), n in sorted(group['_pairs'].items())]
    # Kept characters as JSON rows.
    kept = [{'token': tok, 'context': c, 'count': n} for (tok, c), n in sorted(group['_kept'].items())]
    # The group in file shape.
    return {'language': group['language'], 'source': group['source'], 'height_band': group['height_band'],
            'tracks': group['tracks'], 'cues_compared': group['cues_compared'], 'chars_compared': group['chars_compared'],
            'pairs': pairs, 'kept': kept, 'rule_outcomes': group.get('rule_outcomes', [])}


# Read an existing .ocrlearn file back into working groups so more counts can be added. Refuses another format or schema.
def load_existing(path):
    """Return (document, dict of working groups keyed by (language, source, band)); raise ValueError if not ours."""
    # Read the existing file.
    doc = json.loads(Path(path).read_text(encoding='utf-8'))
    # Only our own format and schema 1 can be merged; anything else is left untouched.
    if not isinstance(doc, dict) or doc.get('format') != FORMAT or doc.get('schema') != SCHEMA:
        # Refuse and leave it unchanged.
        raise ValueError(f'{path} is not a {FORMAT} schema {SCHEMA} file; refusing to merge into it.')
    # An existing file must be clean too.
    problems = privacy_problems(doc)
    # Something is wrong.
    if problems:
        # Refuse and leave it unchanged.
        raise ValueError(f'{path} fails the privacy check ({problems[0]}); refusing to merge into it.')
    # Working groups by language, source and band.
    groups = {}
    # Each group.
    for g in doc.get('groups', []):
        # Back into working form.
        working = {'language': g['language'], 'source': g['source'], 'height_band': g['height_band'],
                   'tracks': g['tracks'], 'cues_compared': g['cues_compared'], 'chars_compared': g['chars_compared'],
                   '_pairs': {(p['from'], p['to'], p['context']): p['count'] for p in g['pairs']},
                   '_tracks_of': {(p['from'], p['to'], p['context']): p['tracks'] for p in g['pairs']},
                   '_kept': {(k['token'], k['context']): k['count'] for k in g['kept']},
                   'rule_outcomes': g.get('rule_outcomes', [])}
        # File it under its key.
        groups[(g['language'], g['source'], g['height_band'])] = working
    # Hand back both.
    return doc, groups


# Add a new group's numbers into an existing one (counts add; tracks add once per input pair of files).
def merge_group(into, new):
    """Add the counters and tables of new into into."""
    # The simple counters.
    for name in ('tracks', 'cues_compared', 'chars_compared'):
        # Add them.
        into[name] += new[name]
    # Each pair.
    for key, count in new['_pairs'].items():
        # Counts add.
        into['_pairs'][key] = into['_pairs'].get(key, 0) + count
        # Tracks add once per input pair.
        into['_tracks_of'][key] = into['_tracks_of'].get(key, 0) + new['_tracks_of'].get(key, 1)
    # Each left-alone character.
    for key, count in new['_kept'].items():
        # Counts add.
        into['_kept'][key] = into['_kept'].get(key, 0) + count


# Allowed keys at each level of the file, so nothing unexpected (such as a text field) can slip in.
TOP_KEYS = {'format', 'schema', 'app_version', 'app_build', 'macos_major', 'table_version', 'date', 'groups'}
# Keys a group may hold.
GROUP_KEYS = {'language', 'source', 'height_band', 'tracks', 'cues_compared', 'chars_compared', 'pairs', 'kept',
              'rule_outcomes'}
# Keys a pair may hold.
PAIR_KEYS = {'from', 'to', 'context', 'count', 'tracks'}
# Keys a kept row may hold.
KEPT_KEYS = {'token', 'context', 'count'}


# Privacy self-check. Input: a learning-file dict. Output: a list of problem descriptions; empty means it passes.
# Every string must be at most 3 characters, except the fixed words (format, context, source), app_version, date and language,
# which must match their own strict shapes. Unknown keys and non-whole numbers are problems too.
def privacy_problems(doc):
    """Return the reasons a learning-file document would leak more than short mix-ups (empty list when clean)."""
    # Reasons found so far.
    problems = []

    # Check that a dict has only the allowed keys.
    def keys_ok(obj, allowed, where):
        # Any key outside the allowed set is reported.
        for key in obj:
            # Unknown key.
            if key not in allowed:
                # Report it.
                problems.append(f'unexpected key {key!r} in {where}')

    # Check one string value against a strict pattern or the 3-character limit.
    def string_ok(value, where, pattern=None, allowed=None):
        # Not a string at all.
        if not isinstance(value, str):
            # Report it.
            problems.append(f'{where} is not text')
        # Fixed words must be one of the allowed values.
        elif allowed is not None:
            # Not a permitted word.
            if value not in allowed:
                # Report it.
                problems.append(f'{where} has an unexpected value')
        # Strict shapes (version, date, language) are checked by pattern.
        elif pattern is not None:
            # Wrong shape.
            if not re.fullmatch(pattern, value):
                # Report it.
                problems.append(f'{where} does not match its shape')
        # Everything else is at most 3 characters with no control characters.
        elif len(value) > MAX_SIDE:
            # Report it.
            problems.append(f'{where} is longer than {MAX_SIDE} characters')
        # Control characters are never allowed.
        if isinstance(value, str) and any(unicodedata.category(c) in ('Cc', 'Cf') for c in value):
            # Report it.
            problems.append(f'{where} holds a control character')

    # Top-level keys.
    keys_ok(doc, TOP_KEYS, 'the file')
    # Fixed format name.
    string_ok(doc.get('format'), 'format', allowed={FORMAT})
    # Date shape.
    string_ok(doc.get('date'), 'date', pattern=r'\d{4}-\d{2}-\d{2}')
    # The version may be unknown.
    if doc.get('app_version') is not None:
        # Version shape.
        string_ok(doc.get('app_version'), 'app_version', pattern=r'[0-9.]{1,20}')
    # Numbers must be whole numbers or null.
    for name in ('schema', 'app_build', 'macos_major', 'table_version'):
        # Not a whole number.
        if doc.get(name) is not None and not isinstance(doc.get(name), int):
            # Report it.
            problems.append(f'{name} is not a whole number')
    # Each group.
    for g in doc.get('groups', []):
        # Group keys.
        keys_ok(g, GROUP_KEYS, 'a group')
        # Language code shape.
        string_ok(g.get('language'), 'language', pattern=r'[a-z]{2,3}(-[A-Za-z0-9]{2,8})?')
        # Source word.
        string_ok(g.get('source'), 'source', allowed=set(SOURCES))
        # Group numbers.
        for name in ('height_band', 'tracks', 'cues_compared', 'chars_compared'):
            # Not a whole number.
            if not isinstance(g.get(name), int):
                # Report it.
                problems.append(f'{name} is not a whole number')
        # rule_outcomes is empty until step 3 exists; anything in it must be whole numbers or short text.
        if g.get('rule_outcomes'):
            # Report it.
            problems.append('rule_outcomes must be empty in schema 1 until step 3 defines it')
        # Each pair.
        for pair in g.get('pairs', []):
            # Pair keys.
            keys_ok(pair, PAIR_KEYS, 'a pair')
            # Short text only.
            string_ok(pair.get('from'), 'pair from')
            # Short text only.
            string_ok(pair.get('to'), 'pair to')
            # Fixed situation word.
            string_ok(pair.get('context'), 'pair context', allowed=set(CONTEXTS))
            # Pair numbers.
            for name in ('count', 'tracks'):
                # Not a whole number.
                if not isinstance(pair.get(name), int):
                    # Report it.
                    problems.append(f'pair {name} is not a whole number')
        # Each kept row.
        for item in g.get('kept', []):
            # Kept keys.
            keys_ok(item, KEPT_KEYS, 'a kept token')
            # Short text only.
            string_ok(item.get('token'), 'kept token')
            # Fixed situation word.
            string_ok(item.get('context'), 'kept context', allowed=set(CONTEXTS))
            # Not a whole number.
            if not isinstance(item.get('count'), int):
                # Report it.
                problems.append('kept count is not a whole number')
    # Empty means clean.
    return problems


# Build the whole document from working groups. Output: the JSON-ready dict (the privacy check is run by the caller).
def build_document(groups):
    """Return the .ocrlearn document for the given working groups."""
    # Which app made this file.
    version, build = app_version_and_build()
    # The whole file in order.
    return {'format': FORMAT, 'schema': SCHEMA, 'app_version': version, 'app_build': build,
            'macos_major': macos_major(), 'table_version': TABLE_VERSION, 'date': date.today().isoformat(),
            'groups': [group_to_json(groups[key]) for key in sorted(groups)]}


# Run the whole job for one input pair: compare, merge into an existing file if there is one, check privacy, write.
# Output: (document, skipped counts). Raises ValueError when the existing file is refused or the output would fail the check.
def run(review_path, srt_path, language, source, out_path):
    """Collect one input pair and write or merge the learning file at out_path."""
    # Numbers for this input pair.
    group, skipped = collect(review_path, srt_path, language, source)
    # The learning file.
    out = Path(out_path)
    # Start from the existing file when there is one, so counts add.
    groups = load_existing(out)[1] if out.exists() else {}
    # The group this input belongs to.
    key = (language, source, group['height_band'])
    # Already in the file.
    if key in groups:
        # Add to it.
        merge_group(groups[key], group)
    else:
        # Start a new group.
        groups[key] = group
    # The file's new contents.
    doc = build_document(groups)
    # Never write a file that fails the privacy check.
    problems = privacy_problems(doc)
    # Something is wrong.
    if problems:
        # Refuse to write it.
        raise ValueError(f'privacy check failed: {problems[0]}')
    # Write readable UTF-8 JSON.
    out.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    # Hand back the file and the skip counts.
    return doc, skipped


# Command-line entry point. Returns the exit code: 0 on success, 2 when a file is refused or unreadable.
def main(argv=None):
    """Parse the command line and run."""
    # The command line.
    parser = argparse.ArgumentParser(description='Build or update an .ocrlearn file from an OCR review and its corrected SRT.')
    # First file.
    parser.add_argument('review', help='the X.ocr-review.json file')
    # Second file.
    parser.add_argument('srt', help='the corrected X.reviewed.srt file')
    # Language option.
    parser.add_argument('--language', default='en', help='language code of the track (default en)')
    # Source option.
    parser.add_argument('--source', default='pgs', choices=SOURCES, help='kind of picture subtitle (default pgs)')
    # Output option.
    parser.add_argument('--out', help='output file (default: next to the review file, ending .ocrlearn)')
    # Read the arguments.
    args = parser.parse_args(argv)
    # Default output name: the review name without .ocr-review.json, plus .ocrlearn.
    review = Path(args.review)
    # Name the output.
    out = args.out or str(review.with_name(review.name.replace('.ocr-review.json', '') + '.ocrlearn'))
    try:
        # Do the work.
        doc, skipped = run(args.review, args.srt, args.language, args.source, out)
    except (ValueError, OSError, KeyError) as error:
        # Say what went wrong.
        print(f'collect.py: {error}', file=sys.stderr)
        # Failure.
        return 2
    # Report what was left out.
    print(f'Wrote {out}: skipped {skipped["retimed"]} retimed, {skipped["rewritten"]} rewritten, '
          f'{skipped["no_text"]} without an end time.')
    # Success.
    return 0


# Run only when started from the command line.
if __name__ == '__main__':
    # Exit with main's code.
    sys.exit(main())
