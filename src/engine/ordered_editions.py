# The ordered-edition engine: what an ordered Matroska chapter set plays, in what order, and how long it lasts.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""The playback model of an ordered chapter set (an "ordered edition"), for issue #392 and decisions D-238, D-240.

A normal Matroska chapter set is only a table of contents. A set flagged ordered (EditionFlagOrdered) is a play
list: the player must play the chapters in the order they are stored, each from its start up to (but not including)
its end, and the pieces are joined end to end (RFC 9559 section 20.1.3, see docs/code-reference-links.md). So the
same stretch of the file may be played twice, or in a different order from the file, and the length of the edition
is the sum of its pieces, not the length of the file.

This module is pure Python 3.9. It runs no program, reads no file and uses no float: every time is a whole number of
nanoseconds (an int), so every sum and every mapping is exact. The chapter data is the plain dictionaries of
src/engine/chapters.py (an edition with 'chapters', each chapter with 'start', 'end', 'children', ...).

Main entry points:
    playback_ranges(edition)        the pieces an ordered edition plays, in stored order
    timeline(ranges)                the same pieces placed on the edition's own (virtual) clock
    total_length(line)              the exact length of the edition in nanoseconds
    source_to_virtual(line, t)      where file time t is played (a list: it can be played more than once)
    virtual_to_source(line, v)      which file time is playing at edition time v
    ordered_problems(edition, ...)  the checks that apply to an ordered edition (they replace the simple-chapter checks)

Who calls it: the chapter checks (src/engine/chapters.py), the Generate Edition job (src/engine/edition_filter.py) and the save
verification. Nested chapters follow the RFC reading (only the innermost chapters play, section 20.2.4) because that
is what the standard says; VLC plays the parent's whole range instead, so `readings_differ` tells the caller when the
two readings give a different play list and the editor warns that players disagree (measured, plan for #392).
"""
# collections.namedtuple gives the pieces of a play list names (start, end, path) while they stay tuples.
from collections import namedtuple

# The chapter model: the problem dictionaries and the label text are made by the same helpers as the simple checks.
import chapters

# One piece of an ordered edition in the FILE's own time: where it starts, where it ends (excluded), and the chapter's
# position path in the edition (a tuple of child positions, as chapters.walk gives it).
Piece = namedtuple('Piece', 'start end path')

# One piece placed on the edition's own clock: virtual start and end, then the file's start and end, then the path.
Placed = namedtuple('Placed', 'virtual_start virtual_end source_start source_end path')


# Refuse anything that is not a whole number of nanoseconds, because a float would make sums inexact (D-235).
def _whole(value, what):
    # bool is a subclass of int in Python, so it is refused by name; a float or text is not a whole number of ns.
    if isinstance(value, bool) or not isinstance(value, int):
        # A plain message, because the app shows it as it is.
        raise ValueError(f'{what} must be a whole number of nanoseconds.')
    # The caller gets the same number back, unchanged.
    return value


# The chapters of an edition as (path, chapter) pairs in STORED order, parents before their children.
def _stored(edition):
    # chapters.walk yields (path, chapter, siblings) in stored order, parents first; the siblings list is not needed.
    return [(path, chapter) for path, chapter, _siblings in chapters.walk(edition.get('chapters', []))]


# Whether a chapter has nested chapters. A chapter without any is a "leaf", and only leaves play (RFC 9559 20.2.4).
def _is_leaf(chapter):
    # An empty or missing 'children' list means no nesting.
    return not chapter.get('children')


# The pieces an ordered edition plays under one reading of nesting.
# leaves=True is the RFC reading (only the innermost chapters play); leaves=False is the "parent" reading that VLC
# uses (a top-level chapter plays its whole range and its nested chapters are ignored).
def _pieces(edition, leaves, honour_disabled):
    # The result list, filled in stored order.
    found = []
    # Visit every chapter in stored order with its path.
    for path, chapter in _stored(edition):
        # Under the parent reading only top-level chapters (path of length 1) play; their children are skipped.
        if not leaves and len(path) > 1:
            # A nested chapter plays nothing under the parent reading.
            continue
        # Under the leaf reading a chapter that has nested chapters plays nothing itself (its children do).
        if leaves and not _is_leaf(chapter):
            # Skip the parent; its leaves are visited later in this same loop.
            continue
        # A disabled chapter is skipped when the caller honours the flag (RFC element list: SHOULD skip).
        if honour_disabled and not chapter.get('enabled', True):
            # Not played, so not a piece.
            continue
        # A chapter with no end plays nothing: the RFC requires an end, and VLC plays no time for one (measured).
        if chapter.get('end') is None:
            # Left out of the play list; ordered_problems reports it as an error.
            continue
        # Exact integers only, so a float cannot slip into a sum.
        start = _whole(chapter['start'], 'A chapter start')
        # Same for the end.
        end = _whole(chapter['end'], 'A chapter end')
        # An end before the start is an error that plays nothing; it must not give a negative length.
        if end < start:
            # Left out; ordered_problems reports it.
            continue
        # Keep this piece; an end equal to the start is kept too (it plays nothing but stays a chapter).
        found.append(Piece(start, end, tuple(path)))
    # The pieces in the order they are stored, which is the order they play.
    return found


def playback_ranges(edition, honour_disabled=True):
    """The pieces an ordered edition plays, in stored order, as a list of `Piece(start, end, path)` in file time.

    Reading used (RFC 9559 section 20.2.4): only chapters without nested chapters play. A parent's own range is
    ignored, so a chapter and the chapters inside it are never counted twice. A chapter with no end, or with an end
    before its start, plays nothing and is left out. A chapter with end == start is kept and has length 0. A disabled
    chapter is skipped unless honour_disabled is False (VLC still plays it, so the editor warns instead).
    Raises ValueError when a time is not a whole number. The edition is not changed."""
    # The RFC reading is the leaf reading.
    return _pieces(edition, True, honour_disabled)


def parent_reading_ranges(edition, honour_disabled=True):
    """The pieces VLC would play for the same edition: every top-level chapter's whole range, nested ones ignored.

    Only used to find out whether players disagree (see `readings_differ`); it is not what is written or promised."""
    # The parent reading keeps top-level chapters only.
    return _pieces(edition, False, honour_disabled)


def readings_differ(edition):
    """True when the RFC reading (leaves) and the VLC reading (top-level range) play different pieces.

    A flat edition gives False. A nested edition gives True when the nested chapters do not cover exactly what the
    parents' ranges cover. The editor shows "players disagree on this edition" for True."""
    # Compare only the times, not the paths: a parent and a child that cover the same range play the same.
    leaf = [(piece.start, piece.end) for piece in playback_ranges(edition)]
    # The same list under the parent reading.
    top = [(piece.start, piece.end) for piece in parent_reading_ranges(edition)]
    # Equal lists mean every player plays the same thing.
    return leaf != top


def timeline(ranges):
    """Place the pieces end to end on the edition's own clock: a list of `Placed(virtual_start, virtual_end, ...)`.

    Each virtual start is the running sum of the lengths before it, so the total is exact. A piece of length 0 is
    kept (so positions match `ranges`) and occupies no time. Raises ValueError when a piece ends before it starts."""
    # The result and the running total of the lengths so far (the next piece's virtual start).
    placed, running = [], 0
    # Walk the pieces in stored order, which is the play order.
    for piece in ranges:
        # The length of this piece; an end before the start is refused, because it would run the clock backwards.
        length = _whole(piece.end, 'A piece end') - _whole(piece.start, 'A piece start')
        # A negative length cannot play.
        if length < 0:
            # Plain message for the caller to show.
            raise ValueError('A piece of the edition ends before it starts.')
        # Place it: it starts where the earlier pieces ended and lasts its own length.
        placed.append(Placed(running, running + length, piece.start, piece.end, piece.path))
        # The next piece starts after this one.
        running += length
    # The placed pieces in play order.
    return placed


def total_length(line):
    """The exact length in nanoseconds of a timeline (0 for an empty one)."""
    # The last piece ends where the whole edition ends; an empty edition lasts no time.
    return line[-1].virtual_end if line else 0


def source_to_virtual(line, time):
    """Every edition time at which file time `time` plays, as a list (empty when it is never played).

    A list, because a repeated range plays one moment of the file more than once. A piece owns its start and not its
    end (the end is excluded, RFC 9559 section 20.2.2), so at a boundary only the later piece owns the moment."""
    # Exact integer only.
    time = _whole(time, 'The time')
    # One answer for every piece that covers the time.
    return [piece.virtual_start + (time - piece.source_start)
            for piece in line if piece.source_start <= time < piece.source_end]


def virtual_to_source(line, time):
    """The file time that plays at edition time `time`, or None when `time` is before 0 or at or after the total.

    At a boundary the later piece owns the moment (the end of a piece is excluded). Pieces of length 0 own nothing."""
    # Exact integer only.
    time = _whole(time, 'The time')
    # Look for the one piece whose half-open span [virtual_start, virtual_end) holds the time.
    for piece in line:
        # A zero-length piece has an empty span, so this test is never true for it.
        if piece.virtual_start <= time < piece.virtual_end:
            # Same offset into the file as into the piece.
            return piece.source_start + (time - piece.virtual_start)
    # Nothing plays at that time.
    return None


# One problem dictionary in the same shape the simple checks use, so the app shows both kinds the same way.
def _issue(level, code, message, path, number):
    # chapters._problem builds {'level', 'code', 'message', 'edition', 'path', 'fix'}; no automatic fix is offered.
    return chapters._problem(level, code, message, path=path, edition=number)


def ordered_problems(edition, duration=None, file_segment_uid=None, number=None):
    """The problems of an ordered edition, as the dictionaries `chapters.check` returns. Errors block a save.

    These rules replace the simple-chapter rules ("same start", "overlaps the next", time order), which do not apply
    to a play list (D-238). Errors: a playing chapter with no end; an end before the start; a range that runs past
    the end of the file (when `duration` is given); a UID of zero or used twice in the edition; a segment UUID equal
    to the file's own (`file_segment_uid`, hex text). Warnings: a range that overlaps another (it plays twice); a
    zero-length chapter; nested chapters (players disagree); a disabled chapter (VLC still plays it); a parent with
    an end set (ignored for playback). `number` is the edition's position, passed back in each problem."""
    # The problems found, in the order they are found.
    problems = []
    # The edition's own UID must be a real one (1 to 2^64 - 1); zero is not allowed (RFC 9559 5.1.7.1.1).
    if not edition.get('uid') and edition.get('uid') is not None:
        # An edition UID of zero would be refused by MKVToolNix or replaced.
        problems.append(_issue('error', 'ordered-zero-uid', 'The chapter set has an identifier of 0.', [], number))
    # UIDs seen so far in this edition, to find a repeat; the edition's own counts too.
    seen = {edition['uid']} if edition.get('uid') else set()
    # The ranges that really play (positive length), kept for the overlap check below.
    playing = []
    # Visit every chapter, parents first, in stored order.
    for path, chapter in _stored(edition):
        # The label ("Chapter 2.1 "Name"") for messages.
        label = chapters._label(chapter, path)
        # A chapter UID of zero is not allowed; a repeat inside the edition is an error as well.
        uid = chapter.get('uid')
        # Zero (or missing) is reported once, as an error.
        if not uid:
            # Matroska numbers start at 1.
            problems.append(_issue('error', 'ordered-zero-uid', f'{label} has an identifier of 0.', path, number))
        # A UID that was already used in this edition.
        elif uid in seen:
            # Two chapters with one UID could not be told apart by a player or a tag.
            problems.append(_issue('error', 'ordered-duplicate-uid', f'{label} uses an identifier that is already '
                                   'used in this chapter set.', path, number))
        # Otherwise remember it.
        else:
            # Add to the seen set.
            seen.add(uid)
        # A same-file ordered edition must not name the file's own segment (RFC 9559 section 17.2).
        segment = (chapter.get('segmentUid') or '').replace(' ', '').casefold()
        # Compare in lower case without spaces, as the model stores it.
        if segment and file_segment_uid and segment == str(file_segment_uid).replace(' ', '').casefold():
            # A link to itself is not allowed by the standard.
            problems.append(_issue('error', 'ordered-own-segment', f'{label} links to this file itself, which '
                                   'Matroska does not allow.', path, number))
        # A chapter with nested chapters is a parent: warn about nesting and about an end that is ignored.
        if not _is_leaf(chapter):
            # Players read nesting differently (RFC: leaves; VLC: the parent's range).
            problems.append(_issue('warning', 'ordered-nested', f'{label} has nested chapters, and players disagree '
                                   'on how to play them.', path, number))
            # RFC 9559 20.2.4: a parent's end SHOULD NOT be set and is ignored for playback.
            if chapter.get('end') is not None:
                # Only a warning: it does no harm to leave it.
                problems.append(_issue('warning', 'ordered-parent-end', f'{label} has an end time, which players '
                                       'ignore because it has nested chapters.', path, number))
            # A parent plays nothing itself, so the range checks below do not apply to it.
            continue
        # A disabled chapter should be skipped, but VLC still plays it (measured), so tell the person.
        if not chapter.get('enabled', True):
            # Suggest removing it, which every player honours.
            problems.append(_issue('warning', 'ordered-disabled', f'{label} is switched off, but some players still '
                                   'play it. Remove it instead.', path, number))
        # An ordered chapter that plays must have an end (RFC 9559 Table 29).
        if chapter.get('end') is None:
            # Without it a player plays nothing for this chapter.
            problems.append(_issue('error', 'ordered-missing-end', f'{label} has no end time, so it plays nothing.',
                                   path, number))
            # Nothing more can be checked about its range.
            continue
        # The start and end as exact whole numbers.
        start, end = _whole(chapter['start'], 'A chapter start'), _whole(chapter['end'], 'A chapter end')
        # An end before the start would run the clock backwards.
        if end < start:
            # Blocks the save.
            problems.append(_issue('error', 'ordered-end-before-start', f'{label} ends before it starts.', path,
                                   number))
            # No range to compare.
            continue
        # A range past the end of the file cannot be played.
        if duration is not None and (end > duration or start > duration):
            # Blocks the save when the file's length is known.
            problems.append(_issue('error', 'ordered-past-end', f'{label} runs past the end of the file.', path,
                                   number))
        # An end equal to the start is legal but plays nothing.
        if end == start:
            # A warning, because it is probably a mistake.
            problems.append(_issue('warning', 'ordered-zero-length', f'{label} has no length, so it plays nothing.',
                                   path, number))
        # A range with a real length goes on to the overlap check.
        else:
            # Keep start, end, path and label together.
            playing.append((start, end, path, label))
    # Overlap check: sort by start, then remember the furthest end seen; a start before it overlaps something before.
    playing.sort(key=lambda item: (item[0], item[1]))
    # The furthest end so far and the label of the chapter that reaches it.
    reach, reach_label = None, ''
    # Sweep the sorted ranges once (n log n for the sort, n for the sweep).
    for start, end, path, label in playing:
        # A start before the furthest end means this range plays something that an earlier range already plays.
        if reach is not None and start < reach:
            # The same part of the file plays twice, which is the double playback the editor must warn about.
            problems.append(_issue('warning', 'ordered-overlap', f'{label} overlaps {reach_label}, so that part '
                                   'plays twice.', path, number))
        # Move the furthest end on when this range reaches further.
        if reach is None or end > reach:
            # Remember it and who owns it.
            reach, reach_label = end, label
    # The problems in a stable order: errors first, then warnings, each in the order found.
    return sorted(problems, key=lambda item: item['level'] != 'error')
