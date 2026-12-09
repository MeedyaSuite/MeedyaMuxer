# Pure scoring functions for the picture-subtitle reading (OCR) measuring tools: edit distance, error rates, music notes.
# Copyright © 2026 MWBM Partners. All rights reserved.
# How this file fits: score.py imports it to turn Vision's output into numbers, and tests/test_ocr_eval.py tests it without
# Vision or any image. Nothing here reads files, runs programs or touches the app (decision D-300, step 1).
"""Functions that compare the text Vision read with the text that should have been read.

Path: tools/ocr_eval/ocr_eval_lib.py
"""
# unicodedata lets the comparison ignore differences that are only Unicode spelling of the same letter (e + accent).
import unicodedata

# The two music-note characters the subtitle trade uses: eighth note and beamed eighth notes.
NOTE_CHARS = '♪♫'


# Collapse every run of whitespace to one space and trim the ends, so line breaks and double spaces never count as errors.
# Input: any string. Output: the tidied string. Composed (NFC) form is used so "e" + accent equals the single letter "é".
def normalise(text):
    """Return text in NFC form with whitespace collapsed to single spaces and trimmed."""
    # split() with no argument splits on any whitespace and drops empties; join puts back single spaces.
    return ' '.join(unicodedata.normalize('NFC', text).split())


# Count the single-character changes (insert, delete, replace) needed to turn string a into string b (Levenshtein distance).
# Input: two strings. Output: an integer, 0 when they are equal.
def edit_distance(a, b):
    """Levenshtein distance between a and b."""
    # An empty side means every character of the other side is one insert or delete.
    if not a:
        return len(b)
    # Same, the other way round.
    if not b:
        return len(a)
    # previous[j] holds the distance between the first i-1 characters of a and the first j characters of b.
    previous = list(range(len(b) + 1))
    # Build the table one row (one character of a) at a time, keeping only the last row to save memory.
    for i, char_a in enumerate(a, start=1):
        # Turning i characters of a into nothing costs i deletes.
        current = [i]
        # Fill the row left to right.
        for j, char_b in enumerate(b, start=1):
            # A match costs nothing extra; a mismatch costs one replace.
            replace = previous[j - 1] + (char_a != char_b)
            # Cheapest of: delete from a, insert into a, or replace.
            current.append(min(previous[j] + 1, current[j - 1] + 1, replace))
        # The finished row becomes the previous row for the next character.
        previous = current
    # The last cell of the last row is the answer.
    return previous[-1]


# Character error rate of one pair: edit distance divided by the length of the expected text.
# Input: expected and read strings (both normalised first). Output: a float; 0.0 is perfect, can exceed 1.0.
# An empty expected text gives 0.0 when nothing was read and 1.0 otherwise (there is nothing to divide by).
def cer(expected, read):
    """Character error rate of read against expected."""
    # Compare in tidied form so layout never counts.
    expected, read = normalise(expected), normalise(read)
    # Guard against dividing by zero.
    if not expected:
        return 0.0 if not read else 1.0
    # Edits needed, per expected character.
    return edit_distance(expected, read) / len(expected)


# Count how many music-note characters a string holds. Input: a string. Output: an integer.
def note_count(text):
    """Number of music-note characters in text."""
    # Add one for every character that is one of the note characters.
    return sum(1 for char in text if char in NOTE_CHARS)


# Share of the expected notes that appear in the output. Input: expected and read strings.
# Output: a float from 0 to 1, or None when the expected text has no notes (recall is then undefined).
# Counting is by number: three expected notes and two read gives 2/3; extra read notes never push it above 1.
def note_recall(expected, read):
    """Fraction of expected music notes found in read, or None when none were expected."""
    # How many notes should be there.
    wanted = note_count(expected)
    # Nothing to find, so there is no recall to report.
    if wanted == 0:
        return None
    # How many are there; a note found cannot be counted twice, so cap at the wanted number.
    found = min(wanted, note_count(read))
    # Found per wanted.
    return found / wanted


# True when the output has a music note although the expected text has none (a "false note").
# Input: expected and read strings. Output: True or False, or None when the expected text DOES have notes (not applicable).
def false_note(expected, read):
    """Whether read invents a music note where expected has none; None when expected has notes."""
    # Only images that should have no notes can show a false note.
    if note_count(expected) > 0:
        return None
    # A false note is any note at all in the output.
    return note_count(read) > 0


# Turn Vision's lines for one image into one string, reading top to bottom and left to right.
# Input: a list of dicts as pgs_ocr prints them ("text", "x", "y", "w", "h"; y is the fraction from the TOP edge).
# Output: the lines joined with single spaces. Boxes whose vertical middles are within half a line height are treated as
# one row and ordered left to right, so a subtitle Vision split into two boxes still reads in the right order.
def join_lines(lines):
    """Join Vision's recognised lines in reading order into one normalised string."""
    # Nothing recognised gives the empty string.
    if not lines:
        return ''
    # Sort by the vertical middle of each box first.
    ordered = sorted(lines, key=lambda item: item.get('y', 0) + item.get('h', 0) / 2)
    # Rows built so far; each row is a list of boxes.
    rows = []
    # Place each box in the row it belongs to.
    for item in ordered:
        # Vertical middle of this box.
        middle = item.get('y', 0) + item.get('h', 0) / 2
        # Same row as the previous box when the middles are close (within half this box's height).
        if rows and abs(middle - rows[-1]['middle']) <= max(item.get('h', 0), 1e-6) / 2:
            # Add to the current row.
            rows[-1]['items'].append(item)
        else:
            # Start a new row.
            rows.append({'middle': middle, 'items': [item]})
    # Within each row go left to right; then join everything with spaces.
    parts = [item.get('text', '') for row in rows for item in sorted(row['items'], key=lambda i: i.get('x', 0))]
    # Tidy the spacing.
    return normalise(' '.join(parts))


# Score one image: the numbers that later get added up per category. Input: expected and read strings.
# Output: a dict with the edit distance, expected length, whether the line matched exactly, the note counts and false note.
def score_pair(expected, read):
    """Raw per-image numbers (no averaging) for one expected and read pair."""
    # Tidied copies for fair comparison.
    expected, read = normalise(expected), normalise(read)
    # Everything the summary needs, kept as counts so categories can be added up exactly.
    return {
        'distance': edit_distance(expected, read),
        'length': len(expected),
        'exact': expected == read,
        'notes_expected': note_count(expected),
        'notes_found': min(note_count(expected), note_count(read)),
        'false_note': false_note(expected, read),
    }


# Add up per-image scores into the four headline numbers for one group of images.
# Input: a list of score_pair dicts. Output: dict with images, cer, exact_rate, note_recall, false_note_rate (None = undefined).
def summarise(scores):
    """Combine per-image scores into character error rate, exact-line rate, note recall and false-note rate."""
    # How many images are in the group.
    count = len(scores)
    # Nothing to report for an empty group.
    if count == 0:
        return {'images': 0, 'cer': None, 'exact_rate': None, 'note_recall': None, 'false_note_rate': None}
    # Total characters expected, for the character error rate (summed, so long lines weigh more than short ones).
    total_length = sum(s['length'] for s in scores)
    # Total edits.
    total_distance = sum(s['distance'] for s in scores)
    # Total expected notes and total found.
    notes_expected = sum(s['notes_expected'] for s in scores)
    notes_found = sum(s['notes_found'] for s in scores)
    # Images that should have no notes, and how many of those got one anyway.
    clean = [s for s in scores if s['false_note'] is not None]
    # Count the invented ones.
    invented = sum(1 for s in clean if s['false_note'])
    # Assemble the headline numbers; None means "not defined for this group".
    return {
        'images': count,
        'cer': (total_distance / total_length) if total_length else None,
        'exact_rate': sum(1 for s in scores if s['exact']) / count,
        'note_recall': (notes_found / notes_expected) if notes_expected else None,
        'false_note_rate': (invented / len(clean)) if clean else None,
    }
