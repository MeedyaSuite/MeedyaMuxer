# Turn the analysed signals of a file into a list of proposed chapters, using plain rules and the person's settings.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Rules half of "Suggest Chapters" (#294, phase 1, package S3).

`suggest(signals, settings, existing)` is pure arithmetic: the numbers kept by `chapter_signals.py` and some settings go
in, a list of proposed chapters comes out, in well under a second for a two-hour film, so the sheet can call it after
every slider change without reading the media again. Nothing here opens a file, starts a program or touches the
network. The rules are the plan's section 3.3 and 3.4:

  * Scene change: a picture whose score reaches the sensitivity; a one-picture flash (the picture before and the picture
    three later look the same) is not a cut.
  * Black: a run of black pictures; the chapter goes on the first picture after it (or at its start when asked), and a
    black run with silence is High confidence (a programme break).
  * Silence: a run quieter than a level for at least a length; the chapter goes where the sound starts again, less a
    lead-in, so that the first word is not clipped.
  * Every N minutes, or N equal parts, over the range.
  * Suggestions close together are merged into one row naming every reason; two independent sources agreeing raises the
    confidence one band; a minimum gap, an optional "about N chapters" and caps keep the list short.
Times: a picture-based suggestion is the exact time of a picture. A sound-based one in a file with pictures goes to the
picture at or before it; in a sound-only file it goes to the nearest whole sample. Every suggestion is therefore on a
picture (or sample) and passes the `not-on-a-frame` check. Adding the chosen rows to a chapter set is `add_to_document`
(plain sets only; Keep or Replace), done here so that the app and the worker agree, as every other bulk change does.
"""
# bisect_left/bisect_right do binary search on a sorted list in O(log n); used to find the picture nearest a time and the
# candidates inside a merge radius without scanning the whole list. See https://docs.python.org/3/library/bisect.html
from bisect import bisect_left, bisect_right
# Fraction is exact rational arithmetic, so sample and step times never pick up floating-point rounding drift.
# See https://docs.python.org/3/library/fractions.html
from fractions import Fraction

# The shared chapter-document helpers (new_chapter, new_uid, sort_chapters, limits); this file only adds rows through them.
import chapters
# The summary kept in the .meedyameta file: only its pure `uncovered` check is used here (what a summary's floors can answer).
import chapter_summary

# Nanoseconds in one second: every time in the chapter documents and in the stored signals is an integer in nanoseconds.
NS = 1_000_000_000
# One loudness bin in chapter_signals is 10 ms; this is that length in nanoseconds, so a bin number times BIN_NS is a time.
BIN_NS = 10_000_000
# Confidence bands as numbers, so two sources agreeing can add 1 to the rank; NAMES maps the number back for the UI.
RANKS = {'low': 1, 'medium': 2, 'high': 3}
# Reverse lookup of RANKS: the number back to the word the sheet shows.
NAMES = {1: 'low', 2: 'medium', 3: 'high'}
# The three independent kinds of evidence plus the regular 'every' marks (which are not evidence, only a grid).
# Their order here is the order settings_from() keeps them in, whatever order the caller sent.
SOURCES = ('scene', 'black', 'silence', 'every')
# What the person may change, with the safe default of each (every default is a setting; the plan's section 3.3).
# The full settings dictionary with its safe default for each key; settings_from() ignores any key not listed here.
# Seconds are floats, 'Ns' keys are integer nanoseconds, None means 'not set'. 'blackPercent' is how black a picture must be.
DEFAULTS = {
    'sources': ['scene', 'black', 'silence'], 'sensitivity': 0.40, 'gapSceneSeconds': 120.0,
    'gapSilenceSeconds': 30.0, 'silenceDb': -50.0, 'silenceSeconds': 2.0, 'blackSeconds': 0.3, 'blackPercent': 98,
    'blackAt': 'end', 'leadInSeconds': 0.25, 'flashDistance': 10.0, 'aboutCount': None, 'everyMinutes': None,
    'everyParts': None, 'showWeak': False, 'rangeStartNs': None, 'rangeEndNs': None, 'maxCandidates': 2000,
    'maxRows': 500, 'pattern': 'Chapter {n}', 'language': 'und', 'startRow': True, 'edgeSeconds': 10.0}
# A candidate scoring at least WEAK_SHARE of the sensitivity (but below it) is kept as a Low suggestion.
# A candidate this far below the sensitivity is kept as a Low suggestion (shown only with "Show weaker suggestions").
WEAK_SHARE = 0.75
# A scene score from this value up is rated High confidence; between the sensitivity and this it is Medium.
HIGH_SCORE = 0.6
# Each picture's grey thumbnail is 16 x 9 = 144 numbers in chapter_signals; this is the length of one signature slice.
SIGNATURE = 144
# Matching tolerance (10 ms) for 'already a chapter' in a sound-only file, where there is no picture length to use.
TOLERANCE_NO_PICTURES_NS = 10_000_000
# The fixed sentence shown when someone tries to add suggestions to an ordered set (see check_target).
ORDERED_REFUSAL = ('An ordered set plays parts in a set order, so detected points do not fit it. Add them to a plain '
                   'set, then use Generate Edition from Chapter Filter.')


# Settings checking: nothing reaches the rules below until every value has been range-checked here.
# ---------------------------------------------------------------- settings

# Check one numeric setting. `low`/`high` are inclusive limits and `whole` asks for an int result. A bool is refused
# even though bool is a subclass of int in Python, and `value != value` is True only for NaN, which would pass range tests.
# Raises ValueError with a plain sentence the sheet can show; returns the value as int or float.
def _number(value, name, low, high, whole=False):
    """A number inside limits (never a bool); ValueError with a plain sentence otherwise."""
    # Reject bools, non-numbers, NaN and out-of-range values in one test; the message names the setting and its limits.
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value or not low <= value <= high:
        # The sentence names the setting and the allowed range so the person knows what to change.
        raise ValueError(f'{name} must be a number from {low} to {high}.')
    # Whole-number settings come back as int (the nanosecond ranges), everything else as float.
    return int(value) if whole else float(value)


# Build the complete, checked settings from whatever the caller sent. Any bad value raises ValueError, so a run never starts
# with half-valid settings. Returns a new dict; the caller's dict and DEFAULTS are not modified.
def settings_from(given):
    """The settings with defaults filled in and every value checked. Unknown names are ignored."""
    # Anything that is not a dict (None, a list) counts as 'no settings given'.
    given = given if isinstance(given, dict) else {}
    # Start from a copy of the defaults so that missing keys keep their safe values.
    s = dict(DEFAULTS)
    # Copy over only keys that DEFAULTS knows, which silently drops unknown names (documented behaviour).
    s.update({key: given[key] for key in DEFAULTS if key in given})
    # The sources must be a list of known names; anything else is an error rather than being guessed at.
    if (not isinstance(s['sources'], list) or any(item not in SOURCES for item in s['sources'])):
        # An unknown or wrongly typed source list is refused rather than guessed at.
        raise ValueError('The sources to look at are not recognised.')
    # Rebuild the list in the fixed SOURCES order and without duplicates.
    s['sources'] = [item for item in SOURCES if item in s['sources']]
    # Range-check each number: sensitivity from 0.01 (very easy to trigger) to 1.0 (only the strongest cuts).
    s['sensitivity'] = _number(s['sensitivity'], 'The sensitivity', 0.01, 1.0)
    # Gaps are in seconds, up to a day, and 0 means 'no minimum gap'.
    s['gapSceneSeconds'] = _number(s['gapSceneSeconds'], 'The gap between chapters', 0, 86400)
    # The silence gap uses the same limits as the scene gap (0 to one day) but is its own setting.
    s['gapSilenceSeconds'] = _number(s['gapSilenceSeconds'], 'The gap between chapters', 0, 86400)
    # Silence level in dB relative to full scale: 0 is the loudest possible, -100 is effectively nothing.
    s['silenceDb'] = _number(s['silenceDb'], 'The silence level', -100, 0)
    # A silence must last at least 10 ms and at most a day to count.
    s['silenceSeconds'] = _number(s['silenceSeconds'], 'The silence length', 0.01, 86400)
    # A black run may be 0 seconds long (any black picture counts) up to a day.
    s['blackSeconds'] = _number(s['blackSeconds'], 'The black length', 0.0, 86400)
    # Percentage of a picture that must be black (1 to 100), whole numbers only.
    s['blackPercent'] = _number(s['blackPercent'], 'The black share', 1, 100, True)
    # Lead-in: how far before the sound restarts the chapter is placed, up to a minute.
    s['leadInSeconds'] = _number(s['leadInSeconds'], 'The lead-in', 0, 60)
    # Flash distance is a mean grey-level difference (0 to 255), so 255 is the largest possible value.
    s['flashDistance'] = _number(s['flashDistance'], 'The flash distance', 0, 255)
    # Shortest first or last chapter in seconds (D-345), up to a day; 0 switches the rule off.
    s['edgeSeconds'] = _number(s['edgeSeconds'], 'The shortest chapter at the start and end', 0, 86400)
    # Caps on the work the merge has to do: candidates per source, then rows in the final list.
    s['maxCandidates'] = _number(s['maxCandidates'], 'The candidate limit', 1, 100_000, True)
    # The final list may hold at most this many rows (1 to 100,000).
    s['maxRows'] = _number(s['maxRows'], 'The row limit', 1, 100_000, True)
    # Only 'end' (first picture after the black) and 'start' (first black picture) are meaningful.
    if s['blackAt'] not in ('end', 'start'):
        # Any other blackAt value is refused with a plain sentence.
        raise ValueError('Black chapters go at the end or at the start of the black.')
    # aboutCount and everyParts are optional whole counts; None leaves them off.
    for name in ('aboutCount', 'everyParts'):
        # Only a count that was given is checked; None stays None (meaning 'not set').
        if s[name] is not None:
            # A count from 1 to 10,000 as a whole number.
            s[name] = _number(s[name], 'The count', 1, 10_000, True)
    # The step in minutes may be fractional (0.1 is six seconds) but not zero, which would never advance.
    if s['everyMinutes'] is not None:
        # Convert and range-check the optional step.
        s['everyMinutes'] = _number(s['everyMinutes'], 'The step in minutes', 0.1, 100_000)
    # The range is optional; when given it is an integer nanosecond time up to 2**62 (kept inside 64-bit signed storage).
    for name in ('rangeStartNs', 'rangeEndNs'):
        # Only a range end that was given is checked.
        if s[name] is not None:
            # Whole nanoseconds from 0 up to 2**62.
            s[name] = _number(s[name], 'The range', 0, 2 ** 62, True)
    # Name pattern and language are free text from the sheet; cap their length so a huge string cannot reach the document.
    if not isinstance(s['pattern'], str) or len(s['pattern']) > 500 or not isinstance(s['language'], str) \
            or len(s['language']) > 100:
        # Tell the person the pattern or language is not usable (wrong type or too long).
        raise ValueError('The name pattern or language is not usable.')
    # Coerce the two switches to real booleans (the sheet may send 0/1).
    s['showWeak'], s['startRow'] = bool(s['showWeak']), bool(s['startRow'])
    # The checked, completed settings dict.
    return s


# Small helpers: text for reasons and notes, and the three time-matching routines (picture, nearest, sample).
# ---------------------------------------------------------------- small helpers

# Format a nanosecond length as seconds with one decimal for the reason text shown beside a suggestion.
def _sentence(ns):
    """Seconds with one decimal for a reason line: '2.0 s'."""
    # f-string with `:.1f` formats the seconds value with one decimal place.
    return f'{ns / NS:.1f} s'


# Format a length for a note: whole minutes from two minutes up, otherwise whole seconds.
def _clock(ns):
    """Hours, minutes and seconds for a note: '41 min'."""
    # Whole minutes from two minutes up, otherwise whole seconds; round() gives the nearest whole number.
    return f'{round(ns / NS / 60)} min' if ns >= 120 * NS else f'{round(ns / NS)} s'


# Return the picture time at or before `ns`. bisect_right gives the insertion point after any equal time, so the entry
# just before it is the last time <= ns. If ns is before every picture the first picture is used. `times` must be sorted.
def at_or_before(times, ns):
    """The picture time at or before `ns` (the first picture when `ns` comes before every picture), by binary search."""
    # bisect_right: index of the first time greater than ns; 0 means every picture is later than ns.
    place = bisect_right(times, ns)
    # Conditional expression: the previous entry when one exists, else the first picture.
    return times[place - 1] if place else times[0]


# Return the picture time nearest `ns`; on an exact tie the earlier picture wins. `times` must be sorted and non-empty.
def nearest(times, ns):
    """The picture time nearest to `ns` (the earlier one when two are equally near), by binary search."""
    # bisect_left: index of the first time >= ns, so times[place - 1] is the nearest one before it.
    place = bisect_left(times, ns)
    # ns is at or before the first picture: nothing earlier exists.
    if place == 0:
        # Nothing earlier than the first picture: use the first.
        return times[0]
    # ns is after every picture: nothing later exists.
    if place == len(times):
        # Nothing later than the last picture: use the last.
        return times[-1]
    # The two neighbours that bracket ns.
    before, after = times[place - 1], times[place]
    # `<=` makes a tie go to the earlier picture; this is the documented rule.
    return before if ns - before <= after - ns else after


# Snap a time to a whole audio sample so a sound-only chapter lands on a real sample boundary. `rate` is samples per
# second. Fraction keeps the division exact. With an unknown rate (0 or None) it falls back to whole milliseconds.
def to_sample(ns, rate):
    """The whole sample nearest to a time, as nanoseconds; milliseconds when the rate is not known."""
    # No sample rate known: round to the nearest millisecond instead.
    if not rate:
        # Round to the nearest whole millisecond, then scale back to nanoseconds.
        return round(Fraction(ns, 1_000_000)) * 1_000_000
    # ns * rate / NS is the sample number; rounding it, then dividing by rate and scaling back gives the sample's time in ns.
    return round(Fraction(round(Fraction(ns * rate, NS)), rate) * NS)


# Compare two pictures by their grey signatures: the average per-cell absolute difference on a 0 to 255 scale.
# `a` and `b` are picture indexes; the signature array holds SIGNATURE numbers per picture, one picture after another.
def _distance(signature, a, b):
    """The mean absolute difference between two pictures' 16 by 9 grey signatures (0 to 255)."""
    # Start offsets of the two pictures' slices inside the flat signature list.
    one, two = a * SIGNATURE, b * SIGNATURE
    # Sum of absolute differences over the 144 cells (generator expression, no temporary list).
    total = sum(abs(signature[one + k] - signature[two + k]) for k in range(SIGNATURE))
    # Divide by the cell count for a mean, so the result does not depend on the signature size.
    return total / SIGNATURE


# Turn a list of true/false flags into (first, last) index pairs, one per unbroken stretch of true values.
# A stretch still open at the end of the list is closed at the last index.
def _run_ends(flags):
    """[(first, last)] index runs of consecutive true flags."""
    # `first` is None while not inside a run, else the index where the current run began.
    runs, first = [], None
    # enumerate gives each flag with its position.
    for index, flag in enumerate(flags):
        # A true flag outside a run starts a new run here.
        if flag and first is None:
            # Remember where this run began.
            first = index
        # A false flag inside a run closes it at the previous index.
        elif not flag and first is not None:
            # Close the run at the previous position and save it.
            runs.append((first, index - 1))
            # Not inside a run any more.
            first = None
    # The list ended inside a run: close it at the last index.
    if first is not None:
        # Close the final open run at the last index.
        runs.append((first, len(flags) - 1))
    # The list of (first, last) pairs.
    return runs


# One possible chapter from one source before merging. ns is its time; rank 1 to 3 is the confidence band; strength
# orders equal ranks (bigger is stronger); gap_ns is the minimum spacing for its source; weak marks Low-only candidates;
# `used` is set by _merge() when the candidate has been absorbed into a row.
class _Candidate:
    """One possible chapter from one source, before merging."""

    # Plain attribute storage: no validation, the source functions below build these from checked settings.
    def __init__(self, ns, source, rank, strength, reason, gap_ns, weak=False):
        # Tuple assignment stores the first four values on the object.
        self.ns, self.source, self.rank, self.strength = ns, source, rank, strength
        # And the remaining three.
        self.reason, self.gap_ns, self.weak = reason, gap_ns, weak
        # Not yet taken by any merged row.
        self.used = False


# The sources: each turns the stored signals into _Candidate objects and does no merging.
# ---------------------------------------------------------------- the sources

# Scene changes from the per-picture score. Picture 0 has no predecessor so it is never a cut. Candidates at or above 75%
# of the sensitivity are kept (the lower ones as weak). Returns (list of candidates, count of flashes seen).
def scene_candidates(signals, s):
    """Scene changes: pictures whose score reaches the sensitivity (or 75 per cent of it, as weak ones). Returns
    (candidates, flash count)."""
    # Picture times (ns) and the per-picture scene score from chapter_signals.
    times, score = signals.times, signals.scene
    # Minimum spacing for scene candidates, converted to integer nanoseconds.
    gap = round(s['gapSceneSeconds'] * NS)
    # `found` collects candidates; `flashes` counts the one-picture flashes that were set aside.
    found, flashes = [], 0
    # The lowest score still kept (as a weak suggestion).
    low = s['sensitivity'] * WEAK_SHARE
    # Flash checking needs one signature per picture; `and times` also guards the empty case (the result is falsy then).
    have_signature = len(signals.signature) == len(times) * SIGNATURE and times
    # The distances a summary kept (picture number as text, distance), or none for a store from a full scan.
    kept_flash = signals.header.get('flash') if not have_signature and isinstance(signals.header.get('flash'), dict) else {}
    # Start at picture 1: the score at index 0 would compare it to nothing.
    for index in range(1, len(times)):
        # This picture's scene score.
        value = score[index]
        # A tiny allowance, so that a score exactly 75 per cent of the sensitivity is not lost to float rounding.
        if value + 1e-9 < low:
            # Below even the weak threshold: not a candidate at all.
            continue
        # Human-readable reason shown to the person, with the score to two decimals.
        reason = f'Scene change, {"strong" if value >= HIGH_SCORE else "clear"} ({value:.2f})'
        # Flash test: compare the picture before the cut (index - 1) with the one three after it (index + 3). If they look alike
        # the cut was a flash (a camera flash or a one-picture glitch) and not a real change of scene.
        # A store rebuilt from the summary in the .meedyameta file has no signatures; it kept this distance for every scene change instead.
        near = _distance(signals.signature, index - 1, index + 3) if have_signature and index + 3 < len(times) \
            else kept_flash.get(str(index))
        if near is not None and near < s['flashDistance']:
            # The same picture before and soon after: a flash, not a cut.
            # Count it so the sheet can tell the person how many flashes were ignored.
            flashes += 1
            # Kept only as a rank 1 (Low) weak candidate, so it shows with 'Show weaker suggestions'.
            found.append(_Candidate(times[index], 'scene', 1, value, 'Possible flash (' + f'{value:.2f})', gap, True))
            # Skip the normal rating below for this picture.
            continue
        # Rate the cut: High from HIGH_SCORE up, Medium from the sensitivity up, otherwise Low (a weak one).
        if value >= HIGH_SCORE:
            # Strong score: High confidence.
            rank = 3
        # Not High: check the person's sensitivity.
        elif value >= s['sensitivity']:
            # The sensitivity is reached but not the High score: Medium.
            rank = 2
        else:
            # Between 75 per cent of the sensitivity and the sensitivity: Low (a weak candidate).
            rank = 1
        # Add the candidate; it is weak exactly when it is rank 1.
        found.append(_Candidate(times[index], 'scene', rank, value, reason, gap, rank == 1))
    # Return both the candidates and the flash count.
    return found, flashes


# Measure how much of [first_ns, last_ns) is quiet, in whole 10 ms bins, by counting bins below `level` dB.
# Used to decide whether a black run also had silence. Returns nanoseconds; 0 when there is no sound data.
def _quiet_share(signals, first_ns, last_ns, level):
    """How many nanoseconds of [first_ns, last_ns) have a level below `level` dB."""
    # `levels` is one loudness number per 10 ms bin; `origin` is the time of bin 0 (the file's start time, or 0).
    levels, origin = signals.levels, signals.header.get('startNs') or 0
    # No loudness data at all: nothing is quiet.
    if not levels:
        # No loudness data: nothing is quiet.
        return 0
    # First bin that overlaps the range (floor division, never below 0).
    a = max((first_ns - origin) // BIN_NS, 0)
    # One past the last bin: -(-x // n) is ceiling division in integer arithmetic; capped at the number of bins.
    b = min(-(-(last_ns - origin) // BIN_NS), len(levels))
    # Count the quiet bins in the range and convert the count to nanoseconds.
    return sum(1 for k in range(a, b) if levels[k] < level) * BIN_NS


# Black runs: consecutive pictures whose black percentage reaches `blackPercent` and that last at least `blackSeconds`.
# Where the chapter goes follows the 'blackAt' setting. A run with at least half its length quiet is a programme break (High).
def black_candidates(signals, s):
    """Black runs: consecutive pictures at least `blackPercent` black, lasting `blackSeconds`. The chapter goes on the
    first picture after the run (or its first picture when asked)."""
    # Picture times and each picture's percentage of black pixels.
    times, black = signals.times, signals.black
    # Candidates found.
    found = []
    # Shortest black run to count, in nanoseconds.
    minimum = round(s['blackSeconds'] * NS)
    # Merge spacing: black runs share the scene gap setting.
    gap = round(s['gapSceneSeconds'] * NS)
    # One pass over each stretch of pictures that are black enough; _run_ends returns (first, last) picture indexes.
    for first, last in _run_ends([value >= s['blackPercent'] for value in black]):
        # A run that reaches the very last picture has no picture after it to put a chapter on, so it is skipped.
        if last + 1 >= len(times):
            # Skip this run.
            continue
        # Length of the run is measured to the first picture after it, so it spans the whole black stretch.
        length = times[last + 1] - times[first]
        # Too short to count.
        if length < minimum:
            # Skip this run: too short.
            continue
        # How much of the run was also quiet; only checked when sound levels exist.
        quiet = _quiet_share(signals, times[first], times[last + 1], s['silenceDb']) if signals.levels else 0
        # `quiet * 2 >= length` means at least half the run was quiet: that is a break, not a dark scene.
        silent = quiet * 2 >= length
        # Reason text, extended with the silence length when the run was also quiet.
        reason = f'Black {_sentence(length)}' + (f' and silence {_sentence(quiet)}' if silent else '')
        # Chapter on the first picture after the black ('end') or on the first black picture ('start').
        ns = times[last + 1] if s['blackAt'] == 'end' else times[first]
        # Rank 3 (High) with silence, else 2 (Medium). Strength grows with run length, reaching 0.99 at 10 s.
        found.append(_Candidate(ns, 'black', 3 if silent else 2, 1.0 if silent else min(length / (10 * NS), 0.99),
                                reason, gap))
    # All black candidates.
    return found


# Silences: runs of 10 ms bins quieter than `silenceDb` lasting at least `silenceSeconds`. The chapter goes where the
# sound starts again, less the lead-in, so the first word is not clipped. A silence at the very end of the file is skipped.
def silence_candidates(signals, s):
    """Silences: runs of 10 ms stretches quieter than `silenceDb`, at least `silenceSeconds` long. The chapter goes
    where the sound starts again, less the lead-in (never more than half the silence)."""
    # Loudness bins and the time of bin 0.
    levels, origin = signals.levels, signals.header.get('startNs') or 0
    # Candidates found.
    found = []
    # Minimum length in whole milliseconds (compared as integers to avoid float rounding).
    wanted = round(s['silenceSeconds'] * 1000)
    # Merge spacing for silence candidates (its own setting).
    gap = round(s['gapSilenceSeconds'] * NS)
    # Each stretch of bins below the silence level, as (first bin, last bin).
    for first, last in _run_ends([value < s['silenceDb'] for value in levels]):
        # A run that touches the end of the file has no restart of sound to mark, so skip it.
        if last + 1 >= len(levels):
            # Skip this run.
            continue
        # Run length in nanoseconds: bins in the run times 10 ms.
        length = (last - first + 1) * BIN_NS
        # Compare in milliseconds so that exactly 2.0 s counts as 2.0 s.
        if length // 1_000_000 < wanted:
            # Skip this run: shorter than wanted.
            continue
        # Time at which the sound starts again: the start of the bin after the run.
        end = origin + (last + 1) * BIN_NS
        # Lead-in before that time, never more than half the silence so the chapter stays inside it.
        lead = min(round(s['leadInSeconds'] * NS), length // 2)
        # A silence at least twice the minimum is rated High; a shorter one Medium.
        double = length >= 2 * round(s['silenceSeconds'] * NS)
        # Medium (2) or High (3 when twice the minimum) rank; strength grows with length and reaches 0.99 at 20 s.
        found.append(_Candidate(end - lead, 'silence', 3 if double else 2, min(length / (20 * NS), 0.99),
                                f'Silence {_sentence(length)}', gap))
    # All silence candidates.
    return found


# Regular marks over [range_start, range_end): every `everyMinutes`, or the range split into `everyParts` equal parts.
# Returns [] when neither is set or the range is empty. Raises ValueError if the step would be under 10 ms.
def every_candidates(signals, s, range_start, range_end):
    """Regular marks over the range: every N minutes, or N equal parts."""
    # Neither option chosen: no regular marks.
    if s['everyMinutes'] is None and s['everyParts'] is None:
        # No regular option set: no marks.
        return []
    # Length of the range in nanoseconds.
    length = range_end - range_start
    # Empty or reversed range: nothing to mark.
    if length <= 0:
        # An empty or reversed range: no marks.
        return []
    # Step as an exact Fraction: range / parts, or minutes converted to ns (limit_denominator keeps it tidy).
    step = Fraction(length, s['everyParts']) if s['everyParts'] else Fraction(s['everyMinutes'] * 60 * NS).limit_denominator(1000)
    # NS // 100 is 10 ms; anything smaller would flood the list.
    if step < NS // 100:
        # A step under 10 ms is refused with a plain sentence.
        raise ValueError('That step would make far too many chapters.')
    # `at` walks along the range in exact arithmetic; `number` counts the marks (and stops runaway loops).
    found, at, number = [], Fraction(range_start), 0
    # Merge radius: a quarter of the step, at most 30 s, so neighbouring marks never merge with each other.
    gap = round(min(step / 4, 30 * NS))
    # Stop at the end of the range, or after 10,000 marks as a hard safety cap.
    while at < range_end and number < 10_000:
        # Label: 'Every N min' for a time step, else 'part N'.
        label = 'Every ' + (f'{s["everyMinutes"]:g} min' if s['everyMinutes'] else f'part {number + 1}')
        # Round the exact position to whole nanoseconds; Medium rank, strength 0 so real evidence always outranks it.
        found.append(_Candidate(round(at), 'every', 2, 0.0, label, gap))
        # Advance by one step.
        at += step
        # Count this mark.
        number += 1
    # All regular marks.
    return found


# Putting it together: snapping, merging, capping and the public suggest() entry point.
# ---------------------------------------------------------------- putting it together

# Give a sound-based or regular candidate an exact picture or sample time. Returns nanoseconds.
def _snap(signals, ns):
    """The exact time a sound-based or regular suggestion gets: the picture at or before it (a file with pictures) or
    the nearest whole sample (a sound-only file). Picture-based suggestions already are picture times."""
    # Pictures exist: use the picture at or before the time (so the chapter is on a real frame).
    if signals.times:
        # The picture at or before the time, so the chapter sits on a real frame.
        return at_or_before(signals.times, ns)
    # Sound-only file: snap to the nearest whole sample using the stored sound rate (0 if unknown).
    return to_sample(ns, signals.header.get('soundRate') or 0)


# Merge distance for two candidates: the source's own gap when both come from the same source, else the smaller of
# the two gaps. Strictly-closer comparison in _merge means chapters exactly one gap apart are both kept.
def _radius(a, b):
    """How close (strictly closer than) two candidates must be to be merged: the shared gap of one source, the smaller gap
    across two. "At least N between chapters" means two chapters exactly N apart are both kept."""
    # Same source: its own gap; different sources: the smaller of the two gaps.
    return a.gap_ns if a.source == b.source else min(a.gap_ns, b.gap_ns)


# Group candidates into rows. The strongest unused candidate (the anchor) absorbs every unused neighbour within the radius,
# so one scene cut, one black run and one silence at the same point become one row with several reasons. Two or more
# different kinds of evidence raise the rank one band. Returns row dicts (not yet named or filtered).
def _merge(candidates, signals):
    """Cluster candidates by strength: the strongest takes every unused neighbour within the radius. Returns rows."""
    # Sort by time so a binary search can find neighbours.
    candidates.sort(key=lambda item: item.ns)
    # Parallel list of times for bisect.
    stamps = [item.ns for item in candidates]
    # Widest gap of any candidate: the furthest an anchor can possibly reach.
    reach = max((item.gap_ns for item in candidates), default=0)
    # Merged rows to return.
    rows = []
    # Visit candidates strongest first: highest rank, then strength, then earliest.
    for anchor in sorted(candidates, key=lambda item: (-item.rank, -item.strength, item.ns)):
        # Already absorbed by an earlier anchor.
        if anchor.used:
            # Skip it: already taken.
            continue
        # Mark the anchor taken so it is not absorbed again.
        anchor.used = True
        # The anchor is the first member of its row.
        members = [anchor]
        # Only the slice of candidates within `reach` of the anchor needs checking.
        for place in range(bisect_left(stamps, anchor.ns - reach), bisect_right(stamps, anchor.ns + reach)):
            # The neighbour being considered.
            other = candidates[place]
            # Absorb it if still free and strictly closer than the radius, or at exactly the same time.
            if not other.used and (abs(other.ns - anchor.ns) < _radius(anchor, other) or other.ns == anchor.ns):
                # Mark the neighbour as taken.
                other.used = True
                # And add it to this row.
                members.append(other)
        # Which distinct kinds of evidence are present (the 'every' grid does not count as evidence).
        independent = {m.source for m in members if m.source in ('scene', 'black', 'silence')}
        # Two or more kinds raise confidence one band, never above High (3).
        rank = min(anchor.rank + (1 if len(independent) >= 2 else 0), 3)
        # Reasons: the anchor's first, then each other member's, skipping repeats.
        reasons = [anchor.reason] + [m.reason for m in members[1:] if m.reason != anchor.reason]
        # Scene and black times are already picture times; the others are snapped to a picture or sample.
        rows.append({'ns': anchor.ns if anchor.source in ('scene', 'black') else _snap(signals, anchor.ns),
                     'sources': sorted({m.source for m in members}), 'reasons': reasons, 'rank': rank,
                     'strength': max(m.strength for m in members), 'weak': all(m.weak for m in members)})
    # Rows whose final (snapped) times are equal become one row: combined reasons and sources, the higher confidence.
    joined = {}
    # Walk the rows; the first row at a time stays and later ones at that time are folded into it.
    for row in rows:
        # The earlier row at this time, if any.
        first = joined.get(row['ns'])
        # No earlier row: this one stands.
        if first is None:
            # Remember it by its time.
            joined[row['ns']] = row
            # Next row.
            continue
        # Same time: combine the kinds of evidence, the reasons (no repeats), the strength and the rank.
        first['sources'] = sorted(set(first['sources']) | set(row['sources']))
        # Reasons keep their order and drop repeats.
        first['reasons'] += [reason for reason in row['reasons'] if reason not in first['reasons']]
        # The higher confidence and strength win.
        first['rank'], first['strength'] = max(first['rank'], row['rank']), max(first['strength'], row['strength'])
        # Weak only when both were weak.
        first['weak'] = first['weak'] and row['weak']
    # Rows come back unsorted; suggest() sorts them in time order later.
    return list(joined.values())


# Keep only the strongest `limit` candidates of one source and add a note if any were dropped. `what` names the source
# in the note ('scene changes'). Returns the (possibly shortened) list.
def _cap(found, limit, notes, what):
    """Keep the strongest `limit` candidates and say so when some were dropped."""
    # Under the limit: nothing to drop.
    if len(found) <= limit:
        # The merged rows, in strength order (suggest() sorts them by time later).
        return found
    # Tell the person, with the advice that actually reduces the count.
    notes.append(f'More than {limit:,} {what} were found, so only the strongest are kept. Raise the sensitivity or '
                 'the gap between chapters.')
    # Sort strongest first and cut to the limit.
    return sorted(found, key=lambda item: (-item.rank, -item.strength, item.ns))[:limit]


# Public entry point: signals + settings + existing chapter times in, proposed chapters out. Pure arithmetic: no file is
# read and no program started, so the sheet can call it on every slider change. Raises ValueError for bad settings.
def suggest(signals, settings=None, existing=()):
    """Proposed chapters from the signals.

    `signals` has `header`, `times`, `scene`, `black`, `signature` and `levels` (see `chapter_signals.Signals`);
    `settings` is a dict (see DEFAULTS); `existing` is the start times (ns) of chapters the file already has. Returns
    {'rows': [...], 'counts': {...}, 'notes': [...]}: each row is {'ns', 'name', 'reasons', 'sources', 'confidence',
    'ticked', 'alreadyChapter', 'weak', 'frame'} in time order ('frame' is the picture number, counting from 0 as
    `--chapter-picture` does, or None for a sound-only file). Raises ValueError for settings that cannot be used."""
    # Validate and complete the settings first, so nothing below needs to re-check them.
    s = settings_from(settings)
    # The summary the analysis stored: start/end times, frame length, whether the analysis stopped early.
    header = signals.header
    # Which kinds of data exist in this file.
    pictures, sound = bool(signals.times), bool(signals.levels)
    # Notes shown under the list (limits hit, sources unavailable).
    notes = []
    # A store rebuilt from the summary in the .meedyameta file cannot answer settings outside its floors (a slider moved afterwards).
    outside = chapter_summary.uncovered(header.get('floors'), s)
    # Say so, and what to do about it.
    if outside:
        # Plain words for the sheet.
        notes.append(f'These suggestions come from the short summary kept in the .meedyameta file, which does not cover {outside}, '
                     'so some suggestions may be missing. Choose Analyse Again to scan the file.')
    # Range start: the person's choice, else the stored start time, else 0.
    start = s['rangeStartNs'] if s['rangeStartNs'] is not None else (header.get('startNs') or 0)
    # Range end: the earliest of the chosen end, the stored end and the stored duration (whichever exist).
    ends = [value for value in (s['rangeEndNs'], header.get('endNs'), header.get('duration')) if value is not None]
    # `None` when no end is known anywhere yet.
    end = min(ends) if ends else None
    # Fall back to the last picture plus one picture length.
    if end is None and signals.times:
        # No end anywhere: use the last picture plus one picture length.
        end = signals.times[-1] + (header.get('frameNs') or 0)
    # Last resort for a sound-only file: the number of loudness bins times 10 ms.
    if end is None:
        # No pictures either: use the number of 10 ms bins as the length.
        end = (header.get('startNs') or 0) + len(signals.levels) * BIN_NS
    # All candidates from all sources before merging.
    candidates = []
    # Flash count reported back (scene source only).
    flashes = 0
    # Sources the person turned on.
    wanted = s['sources']
    # Scene changes need pictures; without them say so rather than stay silent.
    if 'scene' in wanted:
        # Scene changes need pictures; with them, find the candidates.
        if pictures:
            # Also get the number of flashes set aside.
            found, flashes = scene_candidates(signals, s)
            # Add them, limited to the strongest maxCandidates (with a note if some were dropped).
            candidates += _cap(found, s['maxCandidates'], notes, 'scene changes')
        else:
            # Without pictures, say why nothing was suggested from this source.
            notes.append('This file has no pictures, so scene changes cannot be suggested.')
    # Black pictures need pictures too.
    if 'black' in wanted:
        # Black runs also need pictures.
        if pictures:
            # Add them, limited like the scene candidates.
            candidates += _cap(black_candidates(signals, s), s['maxCandidates'], notes, 'black runs')
        else:
            # Without pictures, say why.
            notes.append('This file has no pictures, so black pictures cannot be suggested.')
    # Silence needs readable sound.
    if 'silence' in wanted:
        # Silences need readable sound.
        if sound:
            # Add them, limited like the others.
            candidates += _cap(silence_candidates(signals, s), s['maxCandidates'], notes, 'silences')
        else:
            # Without readable sound, say why.
            notes.append('This file has no sound that could be read, so silence cannot be suggested.')
    # Regular marks need neither pictures nor sound, only the range.
    if 'every' in wanted:
        # Add the regular marks over the range.
        candidates += every_candidates(signals, s, start, end)
    # The part of the file that the signals cover and the person asked for.
    covered = header.get('pictureUntilNs'), header.get('soundUntilNs')
    # Drop candidates outside the chosen range.
    # A range end the person (or the sub-chapter parent) gave is not itself inside the range: a chapter there would start where the next one does.
    candidates = [c for c in candidates if start <= c.ns and (c.ns < end if s['rangeEndNs'] is not None else c.ns <= end)]
    # If the analysis was stopped early, tell the person how much of the file the suggestions cover.
    if header.get('partial'):
        # Which of the two covered-until times exist.
        until = [value for value in covered if value is not None]
        # At least one exists.
        if until:
            # The earlier of the two is how far every source was read.
            notes.append(f'Stopped early: these suggestions cover the first {_clock(min(until) - start)} only.')
    # Merge nearby candidates into rows.
    rows = _merge(candidates, signals)
    # A row is weak when all its members were weak or when its final rank is Low.
    for row in rows:
        # Weak if all members were weak, or if the final rank is Low.
        row['weak'] = row['weak'] or row['rank'] == 1
    # 'About N chapters': keep the N strongest rows.
    if s['aboutCount']:
        # Keep only the strongest N rows when the person asked for 'about N chapters'.
        rows = sorted(rows, key=lambda row: (-row['rank'], -row['strength'], row['ns']))[:s['aboutCount']]
    # Hard cap on the list length, again keeping the strongest.
    if len(rows) > s['maxRows']:
        # Say the list was shortened.
        notes.append(f'More than {s["maxRows"]} chapters were found, so only the strongest are shown.')
        # And keep the strongest maxRows.
        rows = sorted(rows, key=lambda row: (-row['rank'], -row['strength'], row['ns']))[:s['maxRows']]
    # Offer a chapter at the very start of the file, when the range starts at 0, no row is already there and the file has data.
    if s['startRow'] and start == 0 and (pictures or sound):
        # The time of the first picture, or 0 for a sound-only file.
        first = signals.times[0] if pictures else 0
        # Add a start row only when nothing is already at or before the first picture.
        if not any(row['ns'] <= first for row in rows):
            # Rank 3 (High) and strength 1.0 so it is always ticked and never hidden.
            rows.append({'ns': first, 'sources': ['start'], 'reasons': ['Start of the file'], 'rank': 3,
                         'strength': 1.0, 'weak': False})
    # Time order for display and for naming.
    rows.sort(key=lambda row: row['ns'])
    # Sub-chapter mode (a range end is given): the one general rule, applied to the FINAL snapped times. A row must start at or
    # after the range start and early enough to leave one picture (1 ms in a sound-only file) before the range end.
    if s['rangeEndNs'] is not None:
        # One picture, or 1 ms with no pictures.
        one = (header.get('frameNs') or 0) if pictures else 0
        # A zero or missing picture length also falls back to 1 ms.
        one = one or 1_000_000
        # The latest start that still leaves one picture.
        latest = s['rangeEndNs'] - one
        # The rows that stay, by time.
        inside = {}
        # Walk in time order.
        for row in rows:
            # A row snapped to before the start moves to the first picture at or after the start (or to the start itself).
            if row['ns'] < start:
                # The first picture at or after the start, else the start.
                place = bisect_left(signals.times, start) if pictures else None
                # No such picture: the row cannot be kept.
                if pictures and place >= len(signals.times):
                    # Drop it.
                    continue
                # Move it.
                row['ns'] = signals.times[place] if pictures else start
            # Too late to leave one picture before the end: dropped.
            if row['ns'] > latest:
                # Drop it.
                continue
            # A row at a time already kept is merged into the first (reasons joined), never kept twice.
            first = inside.get(row['ns'])
            # Not seen: keep it.
            if first is None:
                # Remember it by time.
                inside[row['ns']] = row
            else:
                # Combine as _merge does.
                first['sources'] = sorted(set(first['sources']) | set(row['sources']))
                # Reasons without repeats.
                first['reasons'] += [reason for reason in row['reasons'] if reason not in first['reasons']]
                # Higher confidence and strength; weak only when both are.
                first['rank'], first['strength'] = max(first['rank'], row['rank']), max(first['strength'], row['strength'])
                # Weak only when both were weak.
                first['weak'] = first['weak'] and row['weak']
        # Back to a time-ordered list.
        rows = sorted(inside.values(), key=lambda row: row['ns'])
    # #534: two rows on neighbouring pictures would make a chapter shorter than one picture, which the check refuses (real picture
    # times are rounded and can be a hair under the stored picture length). The later row is folded into the earlier one.
    if pictures and header.get('frameNs'):
        # The shortest allowed chapter: one picture.
        one_picture = header['frameNs']
        # Rows that stay.
        spaced = []
        # Walk in time order.
        for row in rows:
            # Too close to the row before it.
            if spaced and row['ns'] - spaced[-1]['ns'] < one_picture:
                # Fold in as the same-time merge does.
                first = spaced[-1]
                # Sources, reasons, rank and strength combine.
                first['sources'] = sorted(set(first['sources']) | set(row['sources']))
                # Reasons without repeats.
                first['reasons'] += [reason for reason in row['reasons'] if reason not in first['reasons']]
                # Higher confidence and strength; weak only when both are.
                first['rank'], first['strength'] = max(first['rank'], row['rank']), max(first['strength'], row['strength'])
                # Weak only when both were weak.
                first['weak'] = first['weak'] and row['weak']
            else:
                # Far enough from the one before: keep it.
                spaced.append(row)
        # Continue with the spaced rows.
        rows = spaced
    # D-345: after every other rule, drop a suggestion that would leave the first or last chapter shorter than the setting.
    # The start-of-file row stays, and existing chapters are never looked at or changed.
    if s['edgeSeconds'] > 0 and rows:
        # The shortest length in nanoseconds.
        edge = int(s['edgeSeconds'] * 1_000_000_000)
        # Where the first chapter begins: the first picture at or after the start (the start itself with no pictures).
        place = bisect_left(signals.times, start) if pictures else None
        origin = signals.times[place] if pictures and place < len(signals.times) else start
        # The first chapter is measured from the first picture, not from the range start (#542 item 5).
        # The far edge: the end of the file, or the parent's end in sub-chapter mode (`end` already holds both).
        rows = [row for row in rows if row['ns'] <= origin or (row['ns'] - origin >= edge and end - row['ns'] >= edge)]
    # How close an existing chapter must be to count as 'already a chapter': one picture length, or 10 ms with no pictures.
    tolerance = (header.get('frameNs') or 0) if pictures else TOLERANCE_NO_PICTURES_NS
    # A zero or missing picture length also falls back to 10 ms.
    tolerance = tolerance or TOLERANCE_NO_PICTURES_NS
    # `kept` is the final list; `hidden` counts weak rows not shown.
    kept, hidden = [], 0
    # Decide for each row whether it is shown, and fill in its display fields.
    for row in rows:
        # Weak rows are hidden unless the person asked for them.
        if row['weak'] and not s['showWeak']:
            # Count the hidden weak rows.
            hidden += 1
            # Do not list it.
            continue
        # Convert the numeric rank into 'low', 'medium' or 'high' for the UI.
        row['confidence'] = NAMES[row['rank']]
        # True when an existing chapter starts within the tolerance of this suggestion.
        row['alreadyChapter'] = any(abs(row['ns'] - value) <= tolerance for value in existing)
        # Pre-tick rows that are not already chapters and are at least Medium confidence.
        row['ticked'] = not row['alreadyChapter'] and row['rank'] > 1
        # Keep this row.
        kept.append(row)
    # Give each row its picture number: the index of its picture in the stored picture times, which are the same sorted
    # times `grab_frame` counts from 0, so the sheet can preview exactly this picture. A sound-only file has none.
    for row in kept:
        # The row time is a picture time already; at_or_before makes sure of a picture even if it were not.
        row['frame'] = bisect_right(signals.times, row['ns']) - 1 if pictures else None
        # A time before the first picture uses the first picture (the same rule as at_or_before).
        if pictures and row['frame'] < 0:
            # Picture number 0 is the first picture.
            row['frame'] = 0
    # Number the rows in time order using the person's name pattern.
    kept = name_rows(kept, s['pattern'])
    # The internal ranking fields are not part of the result.
    for row in kept:
        # Remove the internal ranking keys; the sheet does not need them (tuple expression runs both pops).
        row.pop('rank'), row.pop('strength')
    # Totals for the sheet header.
    counts = {'total': len(kept), 'high': sum(r['confidence'] == 'high' for r in kept),
              'medium': sum(r['confidence'] == 'medium' for r in kept),
              'low': sum(r['confidence'] == 'low' for r in kept), 'hiddenWeak': hidden, 'flashes': flashes,
              'alreadyChapters': sum(r['alreadyChapter'] for r in kept)}

    # rows: the suggestions; counts: totals for the sheet; notes: sentences to show.
    return {'rows': kept, 'counts': counts, 'notes': notes}


# Name rows from a pattern: {n} plain number, {nn} two digits, {nnn} three digits (as the Renumber command does). Rows are
# numbered in time order starting at `first`; each row gets a 'name' key. Returns the same list.
def name_rows(rows, pattern, first=1):
    """Give every row a name from the pattern (`{n}`, `{nn}`, `{nnn}` as Renumber uses) in time order."""
    # enumerate(..., first) starts the count at `first` instead of 0.
    for number, row in enumerate(sorted(rows, key=lambda item: item['ns']), first):
        # str.replace for each placeholder; the formatted forms zero-pad (f-string :02d / :03d).
        row['name'] = pattern.replace('{n}', str(number)).replace('{nn}', f'{number:02d}').replace('{nnn}', f'{number:03d}')
    # The same list, now with names.
    return rows


# Adding the chosen rows to a chapter document; shared with the app so both agree on the result.
# ---------------------------------------------------------------- adding the chosen rows

# Raise ValueError if suggestions cannot be added to this chapter set: missing, read-only (D-119) or ordered (D-234, D-238).
def check_target(edition):
    """Refuse a chapter set that suggestions cannot be added to: an ordered set (D-234, D-238) or a linked, read-only
    one (D-119)."""
    # Not a dict means the set number pointed at nothing.
    if not isinstance(edition, dict):
        # Not a dict: the set number pointed at nothing.
        raise ValueError('That chapter set does not exist.')
    # A set linked from another file is read-only; chapters.READ_ONLY_REASON is the shared sentence.
    if edition.get('readOnly'):
        # A set linked from another file is read-only (D-119).
        raise ValueError(chapters.READ_ONLY_REASON)
    # An ordered set plays parts in order, so detected points do not fit.
    if edition.get('ordered'):
        # An ordered set cannot take detected points (D-234, D-238).
        raise ValueError(ORDERED_REFUSAL)


# Insert rows into one chapter set of `document` in place. Raises ValueError for a bad set, mode, path, row or size.
# Side effect: modifies `document`. Returns the number of chapters removed by 'replace'.
def add_to_document(document, edition_number, rows, mode='keep', language='und', parent_path=(), end_ns=None, moved=None, skipped=None, frame_ns=None, created=None):
    """Put the chosen rows ([{'ns', 'name'}]) into one chapter set of a document, in place. Returns how many existing
    chapters were replaced.

    mode 'keep' leaves the chapters already there; 'replace' removes the chapters of that list first. `parent_path`
    names a chapter (positions from the top) to add the rows inside as sub-chapters. Each new chapter ends where the
    next one in its list starts, the last at `end_ns` (or the parent's end). Fresh UIDs avoid every UID in the document.
    The set must be a plain one (check_target). An existing chapter whose explicit end would run past the start of a new
    chapter right after it gets its end moved to that start (the check's own fix `end-at-next-start`); no other chapter is
    touched. `moved`, when a list, receives one item per end moved, so the caller can say how many. A row at exactly the time an existing chapter of
    that list starts is skipped (never made a second chapter there); `skipped`, when a list, receives one item for each.
    `created`, when a list, receives the new chapter dicts themselves (so the caller can give only them a picture)."""
    # The list of chapter sets (editions) in the document.
    editions = document.get('editions')
    # Reject a non-integer (or bool) set number, a missing list, or a number out of range.
    if not isinstance(edition_number, int) or isinstance(edition_number, bool) or not isinstance(editions, list) \
            or not 0 <= edition_number < len(editions):
        # Bad set number.
        raise ValueError('That chapter set does not exist.')
    # The chosen set.
    edition = editions[edition_number]
    # Refuse ordered or read-only sets before changing anything.
    check_target(edition)
    # Only 'keep' and 'replace' exist.
    if mode not in ('keep', 'replace'):
        # Any other mode is refused.
        raise ValueError('Existing chapters are kept or replaced.')
    # `target` is the list rows go into; `parent` is the chapter they go inside (None for the top level).
    target, parent = edition['chapters'], None
    # Walk down the parent path, one position per level.
    for position in parent_path:
        # Each position must be a real integer index into the current list.
        if not isinstance(position, int) or isinstance(position, bool) or not 0 <= position < len(target):
            # A parent position that does not exist.
            raise ValueError('That chapter does not exist.')
        # Descend: this chapter becomes the parent.
        parent = target[position]
        # Its children list is where the rows go.
        target = parent['children']
    # Ignore anything in the rows list that is not a dict.
    rows = [row for row in rows if isinstance(row, dict)]
    # Every row needs a non-negative integer time within the format limit and a text name.
    for row in rows:
        # A row must be a time within limits and a name.
        if isinstance(row.get('ns'), bool) or not isinstance(row.get('ns'), int) or row['ns'] < 0 \
                or row['ns'] > chapters.LARGEST_TIME or not isinstance(row.get('name'), str):
            # One plain sentence for every kind of bad row.
            raise ValueError('A suggested chapter needs a time in nanoseconds and a name.')
    # Refuse to exceed the editor's chapter limit, counting the chapters that remain after a replace (none in replace mode).
    if (0 if mode == 'replace' else len(target)) + len(rows) > chapters.MAX_CHAPTERS:
        # Refuse to exceed the editor's chapter limit.
        raise ValueError('That would make more chapters than the editor can hold.')
    # How many chapters 'replace' will remove (reported to the caller).
    replaced = len(target) if mode == 'replace' else 0
    # Replace mode empties the list first; `del target[:]` clears it in place so other references stay valid.
    if mode == 'replace':
        # Empty the list in place.
        del target[:]
    # Sub-chapters must start before their parent's end: rows at or after the limit are skipped.
    cap = end_ns if end_ns is not None else (parent['end'] if parent and parent.get('end') is not None else None)
    # One picture (1 ms when the caller gave no picture length): the least a sub-chapter may last.
    one = frame_ns or 1_000_000
    # Only for sub-chapters; a top-level row may sit anywhere the file has.
    if parent is not None:
        # The parent's start; a row before it is outside.
        low = parent['start'] if isinstance(parent.get('start'), int) else 0
        # The latest start that leaves one picture before the end (no limit when the end is unknown).
        high = cap - one if cap is not None else None
        # A row is outside when it starts before the parent or too late.
        outside = [row for row in rows if row['ns'] < low or (high is not None and row['ns'] > high)]
        # Rows outside are counted as skipped.
        if skipped is not None:
            # One item per row left out.
            skipped.extend(outside)
        # Keep only the rows inside.
        rows = [row for row in rows if row not in outside]
    # Two rows at one time would make one chapter with no length: keep the first.
    seen = set()
    # The rows left after removing repeats.
    unique = []
    # Walk in the order given.
    for row in rows:
        # A repeat is skipped and counted.
        if row['ns'] in seen:
            # Count it.
            if skipped is not None:
                # One item for this repeat.
                skipped.append(row)
            # Next row.
            continue
        # First row at this time.
        seen.add(row['ns'])
        # Keep it.
        unique.append(row)
    # Carry on with the unique rows.
    rows = unique
    # Rows at the exact time an existing chapter starts are skipped: a second chapter there would give the old one no length.
    taken = {chapter['start'] for chapter in target}
    # Keep the others; the skipped ones are counted for the caller.
    kept_rows = [row for row in rows if row['ns'] not in taken]
    # One item per skipped row.
    if skipped is not None:
        # Record each skipped row.
        skipped.extend(row for row in rows if row['ns'] in taken)
    # Only the kept rows become chapters.
    rows = kept_rows
    # UIDs already in use anywhere in the document, so the new ones are unique.
    used = chapters.used_uids(document)
    # Build new chapter objects in time order, each with one display (name and language) and a fresh UID.
    fresh = [chapters.new_chapter(row['ns'], [{'name': row['name'], 'language': language}], chapters.new_uid(used))
             for row in sorted(rows, key=lambda item: item['ns'])]
    # The caller may want the new chapters themselves.
    if created is not None:
        # In time order, the order they were built in.
        created.extend(fresh)
    # Append, then re-sort the list so the new chapters take their places in time order.
    target.extend(fresh)
    # Keep the list in time order.
    chapters.sort_chapters(target)
    # End limit for the last new chapter: the explicit end, else the parent's end when it has one.
    limit = end_ns if end_ns is not None else (parent['end'] if parent and parent.get('end') is not None else None)
    # Give each new chapter an end (identified by id() because the list was re-sorted).
    _set_ends(target, {id(chapter) for chapter in fresh}, limit, moved)
    # Tell the caller how many existing chapters were replaced.
    return replaced


# Set the end time of each newly added chapter: the start of the next chapter in the list, or `limit` for the last. No end
# is set if that would not be later than the start.
def _set_ends(target, fresh, limit, moved=None):
    """Give every chapter just added (`fresh` holds their `id()`s) an end: the next chapter's start, else `limit`
    when that is later than its start."""
    # Look at each chapter with its position.
    for place, chapter in enumerate(target):
        # Only chapters that were just added get an end; existing ones keep theirs, except for the overlap case below.
        if id(chapter) not in fresh:
            # An existing chapter with an explicit end that runs past the start of a new chapter right after it: move
            # only that end to the new chapter's start (the same result as the check's fix `end-at-next-start`).
            if place + 1 < len(target) and id(target[place + 1]) in fresh and chapter.get('end') is not None \
                    and chapter['end'] > target[place + 1]['start'] >= chapter['start']:
                # Move the end.
                chapter['end'] = target[place + 1]['start']
                # Record it for the caller's count.
                if moved is not None:
                    # One item per end moved.
                    moved.append(place)
            # Existing chapters otherwise keep their own end.
            continue
        # The next chapter's start, or the limit when this is the last one.
        following = target[place + 1]['start'] if place + 1 < len(target) else limit
        # Only a later time makes a valid end.
        if following is not None and following > chapter['start']:
            # Set the end.
            chapter['end'] = following


# The plain reason new chapters cannot get a picture from this file, or None when they can. Looks at the file only: whether the
# format keeps pictures is the app's rule. `pictures` is the chapter_pictures module (passed so it is imported only when needed).
def picture_reason(source, tools, pictures):
    """The sentence saying why no chapter picture can be taken from `source` (sound only, Dolby Vision profile 5), else None.
    HDR is not a refusal (D-368): its pictures are made with approximate colours and carry a note instead."""
    # chapter_files is imported here, as chapter_pictures does.
    import chapter_files
    # One probe.
    info = chapter_files.probe_summary(source, tools)
    # A sound-only file has no frame to take.
    if not info.get('hasVideo') or info.get('videoIndex') is None:
        # The plain reason.
        return 'This file has no pictures, so no frame can be used as a chapter picture.'
    # Dolby Vision profile 5, from the same check the save uses.
    return pictures.automatic_unavailable(source, tools, info)


# Worker entry point for --chapter-suggest. Two jobs: 'add' puts rows into a document; otherwise it loads a stored
# analysis and runs suggest(). No media is read and no program started. Raises ValueError for malformed jobs.
def suggest_job(job):
    """The worker's `--chapter-suggest`: pure arithmetic over a stored analysis (no media is read, nothing is started).

    job: {'cache', 'key', 'settings', 'existing' (start times in ns)} returns the suggestions and, with the stored
    summary, what the file holds. With 'action': 'clear' ({'cache': folder}) it removes the stored analyses and returns
    {'removed': n}. With 'action': 'add' it instead puts chosen rows into a document:
    {'document', 'edition', 'rows', 'mode', 'language', 'parentPath', 'endNs'} returns {'document', 'replaced'}; with
    'pictures': true (and 'source', 'pictureFolder') the NEW chapters also get a first-frame picture and the reply adds
    'pictures', 'pictureProblems', 'pictureReason' and, when HDR colours are approximate, 'pictureNote'. With 'action': 'pictures'
    ({'source'}) it returns {'reason', 'pictureNote'}: why new chapters could not get a picture from this file, or None, and the
    approximate-colours sentence for HDR."""
    # The job must be a dict decoded from JSON.
    if not isinstance(job, dict):
        # A job that is not a dict is refused.
        raise ValueError('The chapter job is not in the expected form.')
    # 'clear' mode: the Clear Analysis Cache button; removes every stored analysis in the folder and nothing else.
    if job.get('action') == 'clear':
        # Imported here, like the suggesting path below.
        import chapter_signals
        # The folder must be given as text.
        if not isinstance(job.get('cache'), str) or not job.get('cache'):
            # Refuse a missing folder in plain words.
            raise ValueError('The analysis results were not named.')
        # clear_cache returns how many stores it removed.
        return {'removed': chapter_signals.clear_cache(job['cache'])}
    # 'add' mode: edit a chapter document and hand it back.
    if job.get('action') == 'add':
        # The document to edit.
        document = job.get('document')
        # It must be a dict.
        if not isinstance(document, dict):
            # 'add' needs a document.
            raise ValueError('The chapter document is missing.')
        # All fields are optional with defaults; parentPath arrives as a list and is turned into a tuple.
        moved, skipped, created = [], [], []
        # A picture for each new chapter (D-344) needs the file and the folder the pictures go in.
        pictures = job.get('pictures') is True
        # Refuse a picture request that cannot be carried out, before anything is changed.
        if pictures and (not isinstance(job.get('source'), str) or not job['source']
                         or not isinstance(job.get('pictureFolder'), str) or not job['pictureFolder']):
            # The file and the folder are both needed.
            raise ValueError('Chapter pictures need the file and the picture folder.')
        # Existing chapter ends that ran past a new chapter are moved to its start (counted in `moved`). The chapters are
        # placed first: Keep, Replace and the end moves never touch a picture.
        replaced = add_to_document(document, job.get('edition', 0), job.get('rows') or [], job.get('mode', 'keep'),
                                   job.get('language', 'und'), tuple(job.get('parentPath') or ()), job.get('endNs'),
                                   moved, skipped, job.get('frameNs'), created)
        # The edited document, the count of replaced chapters and the count of existing ends moved.
        result = {'document': document, 'replaced': replaced, 'endsMoved': len(moved), 'skipped': len(skipped)}
        # Then the pictures, for the NEW chapters only.
        if pictures and created:
            # Imported here: only this path starts a program (FFmpeg), and only through chapter_pictures.
            import chapter_pictures
            # One line of progress for each picture, in words and as a fraction (the app shows both and lets the person Stop).
            def say(done, total):
                # A plain step line, then the fraction; flush so the app sees them now.
                print('MEEDYA_STEP=' + (f'Taking the picture for chapter {min(done + 1, total)} of {total}' if done < total else 'Pictures taken'), flush=True)
                print(f'MEEDYA_PROGRESS={done / total:.3f}', flush=True)
            # PNG beside the PNG pictures the file already holds, else JPEG.
            added, failed, reason = chapter_pictures.grab_frames(created, job['source'], job['pictureFolder'], job['tools'],
                                                                 chapter_pictures.document_format(document), say,
                                                                 context=chapters.plain_chapters(document))
            # How many pictures were added, which chapters got none, and why none could be made at all.
            result.update({'pictures': added, 'pictureProblems': failed, 'pictureReason': reason})
            # Say so when any new picture has approximate colours (HDR without the exact filter), D-368.
            if any((chapter.get('picture') or {}).get('approximate') for chapter in created):
                # The same sentence the editor shows beside the pictures.
                result['pictureNote'] = chapter_pictures.APPROXIMATE_NOTE
        # The reply.
        return result
    # 'pictures' mode: can this file give new chapters a picture at all? One probe and one colour check (D-344).
    if job.get('action') == 'pictures':
        # The file to look at.
        if not isinstance(job.get('source'), str) or not job['source']:
            # No file named.
            raise ValueError('The file for the chapter pictures was not named.')
        # Imported here, like the other picture path.
        import chapter_pictures
        # The reason none can be made (sound only, Dolby Vision profile 5, HDR that cannot be converted), or None.
        reason = picture_reason(job['source'], job['tools'], chapter_pictures)
        # An HDR film still gets pictures, with approximate colours: say so (D-368).
        note = None if reason else (chapter_pictures.APPROXIMATE_NOTE
                                    if chapter_pictures.automatic_approximate(job['source'], job['tools']) else None)
        # The reason (none when pictures can be made) and the note.
        return {'reason': reason, 'pictureNote': note}
    # Imported here, not at the top: only the suggesting path needs it, and it is not needed for 'add' jobs.
    import chapter_signals
    # `cache` is the folder holding stored analyses; `key` names one (letters and digits only).
    folder, key = job.get('cache'), job.get('key')
    # Refuse a missing folder or a key that could be a path (isalnum rejects slashes and dots).
    if not isinstance(folder, str) or not folder or not isinstance(key, str) or not key.isalnum():
        # The folder and key must be given and the key must be letters and digits only.
        raise ValueError('The analysis results were not named.')
    # Start times (ns) of chapters that already exist.
    existing = job.get('existing') or []
    # Must be a list of integers (not bools) and not longer than the editor can hold.
    if not isinstance(existing, list) or len(existing) > chapters.MAX_CHAPTERS or \
            any(isinstance(item, bool) or not isinstance(item, int) for item in existing):
        # The existing chapter times must be a list of whole numbers.
        raise ValueError('The existing chapter times are not usable.')
    # Read the stored analysis; chapter_signals.load raises ValueError for a missing or damaged one.
    signals = chapter_signals.load(folder, key)
    # Run the rules.
    result = suggest(signals, job.get('settings'), existing)
    # Tell the app whether the analysis stopped early.
    result['partial'] = bool(signals.header.get('partial'))
    # The suggestions, plus whether the analysis stopped early.
    return result
