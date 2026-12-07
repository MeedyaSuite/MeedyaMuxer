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
from bisect import bisect_left, bisect_right
from fractions import Fraction

import chapters

NS = 1_000_000_000
BIN_NS = 10_000_000
RANKS = {'low': 1, 'medium': 2, 'high': 3}
NAMES = {1: 'low', 2: 'medium', 3: 'high'}
SOURCES = ('scene', 'black', 'silence', 'every')
# What the person may change, with the safe default of each (every default is a setting; the plan's section 3.3).
DEFAULTS = {
    'sources': ['scene', 'black', 'silence'], 'sensitivity': 0.40, 'gapSceneSeconds': 120.0,
    'gapSilenceSeconds': 30.0, 'silenceDb': -50.0, 'silenceSeconds': 2.0, 'blackSeconds': 0.3, 'blackPercent': 98,
    'blackAt': 'end', 'leadInSeconds': 0.25, 'flashDistance': 10.0, 'aboutCount': None, 'everyMinutes': None,
    'everyParts': None, 'showWeak': False, 'rangeStartNs': None, 'rangeEndNs': None, 'maxCandidates': 2000,
    'maxRows': 500, 'pattern': 'Chapter {n}', 'language': 'und', 'startRow': True}
# A candidate this far below the sensitivity is kept as a Low suggestion (shown only with "Show weaker suggestions").
WEAK_SHARE = 0.75
HIGH_SCORE = 0.6
SIGNATURE = 144
TOLERANCE_NO_PICTURES_NS = 10_000_000
ORDERED_REFUSAL = ('An ordered set plays parts in a set order, so detected points do not fit it. Add them to a plain '
                   'set, then use Generate Edition from Chapter Filter.')


# ---------------------------------------------------------------- settings

def _number(value, name, low, high, whole=False):
    """A number inside limits (never a bool); ValueError with a plain sentence otherwise."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value or not low <= value <= high:
        raise ValueError(f'{name} must be a number from {low} to {high}.')
    return int(value) if whole else float(value)


def settings_from(given):
    """The settings with defaults filled in and every value checked. Unknown names are ignored."""
    given = given if isinstance(given, dict) else {}
    s = dict(DEFAULTS)
    s.update({key: given[key] for key in DEFAULTS if key in given})
    if (not isinstance(s['sources'], list) or any(item not in SOURCES for item in s['sources'])):
        raise ValueError('The sources to look at are not recognised.')
    s['sources'] = [item for item in SOURCES if item in s['sources']]
    s['sensitivity'] = _number(s['sensitivity'], 'The sensitivity', 0.01, 1.0)
    s['gapSceneSeconds'] = _number(s['gapSceneSeconds'], 'The gap between chapters', 0, 86400)
    s['gapSilenceSeconds'] = _number(s['gapSilenceSeconds'], 'The gap between chapters', 0, 86400)
    s['silenceDb'] = _number(s['silenceDb'], 'The silence level', -100, 0)
    s['silenceSeconds'] = _number(s['silenceSeconds'], 'The silence length', 0.01, 86400)
    s['blackSeconds'] = _number(s['blackSeconds'], 'The black length', 0.0, 86400)
    s['blackPercent'] = _number(s['blackPercent'], 'The black share', 1, 100, True)
    s['leadInSeconds'] = _number(s['leadInSeconds'], 'The lead-in', 0, 60)
    s['flashDistance'] = _number(s['flashDistance'], 'The flash distance', 0, 255)
    s['maxCandidates'] = _number(s['maxCandidates'], 'The candidate limit', 1, 100_000, True)
    s['maxRows'] = _number(s['maxRows'], 'The row limit', 1, 100_000, True)
    if s['blackAt'] not in ('end', 'start'):
        raise ValueError('Black chapters go at the end or at the start of the black.')
    for name in ('aboutCount', 'everyParts'):
        if s[name] is not None:
            s[name] = _number(s[name], 'The count', 1, 10_000, True)
    if s['everyMinutes'] is not None:
        s['everyMinutes'] = _number(s['everyMinutes'], 'The step in minutes', 0.1, 100_000)
    for name in ('rangeStartNs', 'rangeEndNs'):
        if s[name] is not None:
            s[name] = _number(s[name], 'The range', 0, 2 ** 62, True)
    if not isinstance(s['pattern'], str) or len(s['pattern']) > 500 or not isinstance(s['language'], str) \
            or len(s['language']) > 100:
        raise ValueError('The name pattern or language is not usable.')
    s['showWeak'], s['startRow'] = bool(s['showWeak']), bool(s['startRow'])
    return s


# ---------------------------------------------------------------- small helpers

def _sentence(ns):
    """Seconds with one decimal for a reason line: '2.0 s'."""
    return f'{ns / NS:.1f} s'


def _clock(ns):
    """Hours, minutes and seconds for a note: '41 min'."""
    return f'{round(ns / NS / 60)} min' if ns >= 120 * NS else f'{round(ns / NS)} s'


def at_or_before(times, ns):
    """The picture time at or before `ns` (the first picture when `ns` comes before every picture), by binary search."""
    place = bisect_right(times, ns)
    return times[place - 1] if place else times[0]


def nearest(times, ns):
    """The picture time nearest to `ns` (the earlier one when two are equally near), by binary search."""
    place = bisect_left(times, ns)
    if place == 0:
        return times[0]
    if place == len(times):
        return times[-1]
    before, after = times[place - 1], times[place]
    return before if ns - before <= after - ns else after


def to_sample(ns, rate):
    """The whole sample nearest to a time, as nanoseconds; milliseconds when the rate is not known."""
    if not rate:
        return round(Fraction(ns, 1_000_000)) * 1_000_000
    return round(Fraction(round(Fraction(ns * rate, NS)), rate) * NS)


def _distance(signature, a, b):
    """The mean absolute difference between two pictures' 16 by 9 grey signatures (0 to 255)."""
    one, two = a * SIGNATURE, b * SIGNATURE
    total = sum(abs(signature[one + k] - signature[two + k]) for k in range(SIGNATURE))
    return total / SIGNATURE


def _run_ends(flags):
    """[(first, last)] index runs of consecutive true flags."""
    runs, first = [], None
    for index, flag in enumerate(flags):
        if flag and first is None:
            first = index
        elif not flag and first is not None:
            runs.append((first, index - 1))
            first = None
    if first is not None:
        runs.append((first, len(flags) - 1))
    return runs


class _Candidate:
    """One possible chapter from one source, before merging."""

    def __init__(self, ns, source, rank, strength, reason, gap_ns, weak=False):
        self.ns, self.source, self.rank, self.strength = ns, source, rank, strength
        self.reason, self.gap_ns, self.weak = reason, gap_ns, weak
        self.used = False


# ---------------------------------------------------------------- the sources

def scene_candidates(signals, s):
    """Scene changes: pictures whose score reaches the sensitivity (or 75 per cent of it, as weak ones). Returns
    (candidates, flash count)."""
    times, score = signals.times, signals.scene
    gap = round(s['gapSceneSeconds'] * NS)
    found, flashes = [], 0
    low = s['sensitivity'] * WEAK_SHARE
    have_signature = len(signals.signature) == len(times) * SIGNATURE and times
    for index in range(1, len(times)):
        value = score[index]
        # A tiny allowance, so that a score exactly 75 per cent of the sensitivity is not lost to float rounding.
        if value + 1e-9 < low:
            continue
        reason = f'Scene change, {"strong" if value >= HIGH_SCORE else "clear"} ({value:.2f})'
        if have_signature and index + 3 < len(times) and \
                _distance(signals.signature, index - 1, index + 3) < s['flashDistance']:
            # The same picture before and soon after: a flash, not a cut.
            flashes += 1
            found.append(_Candidate(times[index], 'scene', 1, value, 'Possible flash (' + f'{value:.2f})', gap, True))
            continue
        if value >= HIGH_SCORE:
            rank = 3
        elif value >= s['sensitivity']:
            rank = 2
        else:
            rank = 1
        found.append(_Candidate(times[index], 'scene', rank, value, reason, gap, rank == 1))
    return found, flashes


def _quiet_share(signals, first_ns, last_ns, level):
    """How many nanoseconds of [first_ns, last_ns) have a level below `level` dB."""
    levels, origin = signals.levels, signals.header.get('startNs') or 0
    if not levels:
        return 0
    a = max((first_ns - origin) // BIN_NS, 0)
    b = min(-(-(last_ns - origin) // BIN_NS), len(levels))
    return sum(1 for k in range(a, b) if levels[k] < level) * BIN_NS


def black_candidates(signals, s):
    """Black runs: consecutive pictures at least `blackPercent` black, lasting `blackSeconds`. The chapter goes on the
    first picture after the run (or its first picture when asked)."""
    times, black = signals.times, signals.black
    found = []
    minimum = round(s['blackSeconds'] * NS)
    gap = round(s['gapSceneSeconds'] * NS)
    for first, last in _run_ends([value >= s['blackPercent'] for value in black]):
        if last + 1 >= len(times):
            continue
        length = times[last + 1] - times[first]
        if length < minimum:
            continue
        quiet = _quiet_share(signals, times[first], times[last + 1], s['silenceDb']) if signals.levels else 0
        silent = quiet * 2 >= length
        reason = f'Black {_sentence(length)}' + (f' and silence {_sentence(quiet)}' if silent else '')
        ns = times[last + 1] if s['blackAt'] == 'end' else times[first]
        found.append(_Candidate(ns, 'black', 3 if silent else 2, 1.0 if silent else min(length / (10 * NS), 0.99),
                                reason, gap))
    return found


def silence_candidates(signals, s):
    """Silences: runs of 10 ms stretches quieter than `silenceDb`, at least `silenceSeconds` long. The chapter goes
    where the sound starts again, less the lead-in (never more than half the silence)."""
    levels, origin = signals.levels, signals.header.get('startNs') or 0
    found = []
    wanted = round(s['silenceSeconds'] * 1000)
    gap = round(s['gapSilenceSeconds'] * NS)
    for first, last in _run_ends([value < s['silenceDb'] for value in levels]):
        if last + 1 >= len(levels):
            continue
        length = (last - first + 1) * BIN_NS
        if length // 1_000_000 < wanted:
            continue
        end = origin + (last + 1) * BIN_NS
        lead = min(round(s['leadInSeconds'] * NS), length // 2)
        double = length >= 2 * round(s['silenceSeconds'] * NS)
        found.append(_Candidate(end - lead, 'silence', 3 if double else 2, min(length / (20 * NS), 0.99),
                                f'Silence {_sentence(length)}', gap))
    return found


def every_candidates(signals, s, range_start, range_end):
    """Regular marks over the range: every N minutes, or N equal parts."""
    if s['everyMinutes'] is None and s['everyParts'] is None:
        return []
    length = range_end - range_start
    if length <= 0:
        return []
    step = Fraction(length, s['everyParts']) if s['everyParts'] else Fraction(s['everyMinutes'] * 60 * NS).limit_denominator(1000)
    if step < NS // 100:
        raise ValueError('That step would make far too many chapters.')
    found, at, number = [], Fraction(range_start), 0
    gap = round(min(step / 4, 30 * NS))
    while at < range_end and number < 10_000:
        label = 'Every ' + (f'{s["everyMinutes"]:g} min' if s['everyMinutes'] else f'part {number + 1}')
        found.append(_Candidate(round(at), 'every', 2, 0.0, label, gap))
        at += step
        number += 1
    return found


# ---------------------------------------------------------------- putting it together

def _snap(signals, ns):
    """The exact time a sound-based or regular suggestion gets: the picture at or before it (a file with pictures) or
    the nearest whole sample (a sound-only file). Picture-based suggestions already are picture times."""
    if signals.times:
        return at_or_before(signals.times, ns)
    return to_sample(ns, signals.header.get('soundRate') or 0)


def _radius(a, b):
    """How close (strictly closer than) two candidates must be to be merged: the shared gap of one source, the smaller gap
    across two. "At least N between chapters" means two chapters exactly N apart are both kept."""
    return a.gap_ns if a.source == b.source else min(a.gap_ns, b.gap_ns)


def _merge(candidates, signals):
    """Cluster candidates by strength: the strongest takes every unused neighbour within the radius. Returns rows."""
    candidates.sort(key=lambda item: item.ns)
    stamps = [item.ns for item in candidates]
    reach = max((item.gap_ns for item in candidates), default=0)
    rows = []
    for anchor in sorted(candidates, key=lambda item: (-item.rank, -item.strength, item.ns)):
        if anchor.used:
            continue
        anchor.used = True
        members = [anchor]
        for place in range(bisect_left(stamps, anchor.ns - reach), bisect_right(stamps, anchor.ns + reach)):
            other = candidates[place]
            if not other.used and (abs(other.ns - anchor.ns) < _radius(anchor, other) or other.ns == anchor.ns):
                other.used = True
                members.append(other)
        independent = {m.source for m in members if m.source in ('scene', 'black', 'silence')}
        rank = min(anchor.rank + (1 if len(independent) >= 2 else 0), 3)
        reasons = [anchor.reason] + [m.reason for m in members[1:] if m.reason != anchor.reason]
        rows.append({'ns': anchor.ns if anchor.source in ('scene', 'black') else _snap(signals, anchor.ns),
                     'sources': sorted({m.source for m in members}), 'reasons': reasons, 'rank': rank,
                     'strength': max(m.strength for m in members), 'weak': all(m.weak for m in members)})
    return rows


def _cap(found, limit, notes, what):
    """Keep the strongest `limit` candidates and say so when some were dropped."""
    if len(found) <= limit:
        return found
    notes.append(f'More than {limit:,} {what} were found, so only the strongest are kept. Raise the sensitivity or '
                 'the gap between chapters.')
    return sorted(found, key=lambda item: (-item.rank, -item.strength, item.ns))[:limit]


def suggest(signals, settings=None, existing=()):
    """Proposed chapters from the signals.

    `signals` has `header`, `times`, `scene`, `black`, `signature` and `levels` (see `chapter_signals.Signals`);
    `settings` is a dict (see DEFAULTS); `existing` is the start times (ns) of chapters the file already has. Returns
    {'rows': [...], 'counts': {...}, 'notes': [...]}: each row is {'ns', 'name', 'reasons', 'sources', 'confidence',
    'ticked', 'alreadyChapter', 'weak'} in time order. Raises ValueError for settings that cannot be used."""
    s = settings_from(settings)
    header = signals.header
    pictures, sound = bool(signals.times), bool(signals.levels)
    notes = []
    start = s['rangeStartNs'] if s['rangeStartNs'] is not None else (header.get('startNs') or 0)
    ends = [value for value in (s['rangeEndNs'], header.get('endNs'), header.get('duration')) if value is not None]
    end = min(ends) if ends else None
    if end is None and signals.times:
        end = signals.times[-1] + (header.get('frameNs') or 0)
    if end is None:
        end = (header.get('startNs') or 0) + len(signals.levels) * BIN_NS
    candidates = []
    flashes = 0
    wanted = s['sources']
    if 'scene' in wanted:
        if pictures:
            found, flashes = scene_candidates(signals, s)
            candidates += _cap(found, s['maxCandidates'], notes, 'scene changes')
        else:
            notes.append('This file has no pictures, so scene changes cannot be suggested.')
    if 'black' in wanted:
        if pictures:
            candidates += _cap(black_candidates(signals, s), s['maxCandidates'], notes, 'black runs')
        else:
            notes.append('This file has no pictures, so black pictures cannot be suggested.')
    if 'silence' in wanted:
        if sound:
            candidates += _cap(silence_candidates(signals, s), s['maxCandidates'], notes, 'silences')
        else:
            notes.append('This file has no sound that could be read, so silence cannot be suggested.')
    if 'every' in wanted:
        candidates += every_candidates(signals, s, start, end)
    # The part of the file that the signals cover and the person asked for.
    covered = header.get('pictureUntilNs'), header.get('soundUntilNs')
    candidates = [c for c in candidates if start <= c.ns <= end]
    if header.get('partial'):
        until = [value for value in covered if value is not None]
        if until:
            notes.append(f'Stopped early: these suggestions cover the first {_clock(min(until) - start)} only.')
    rows = _merge(candidates, signals)
    for row in rows:
        row['weak'] = row['weak'] or row['rank'] == 1
    if s['aboutCount']:
        rows = sorted(rows, key=lambda row: (-row['rank'], -row['strength'], row['ns']))[:s['aboutCount']]
    if len(rows) > s['maxRows']:
        notes.append(f'More than {s["maxRows"]} chapters were found, so only the strongest are shown.')
        rows = sorted(rows, key=lambda row: (-row['rank'], -row['strength'], row['ns']))[:s['maxRows']]
    if s['startRow'] and start == 0 and (pictures or sound):
        first = signals.times[0] if pictures else 0
        if not any(row['ns'] <= first for row in rows):
            rows.append({'ns': first, 'sources': ['start'], 'reasons': ['Start of the file'], 'rank': 3,
                         'strength': 1.0, 'weak': False})
    rows.sort(key=lambda row: row['ns'])
    tolerance = (header.get('frameNs') or 0) if pictures else TOLERANCE_NO_PICTURES_NS
    tolerance = tolerance or TOLERANCE_NO_PICTURES_NS
    kept, hidden = [], 0
    for row in rows:
        if row['weak'] and not s['showWeak']:
            hidden += 1
            continue
        row['confidence'] = NAMES[row['rank']]
        row['alreadyChapter'] = any(abs(row['ns'] - value) <= tolerance for value in existing)
        row['ticked'] = not row['alreadyChapter'] and row['rank'] > 1
        kept.append(row)
    kept = name_rows(kept, s['pattern'])
    for row in kept:
        row.pop('rank'), row.pop('strength')
    counts = {'total': len(kept), 'high': sum(r['confidence'] == 'high' for r in kept),
              'medium': sum(r['confidence'] == 'medium' for r in kept),
              'low': sum(r['confidence'] == 'low' for r in kept), 'hiddenWeak': hidden, 'flashes': flashes,
              'alreadyChapters': sum(r['alreadyChapter'] for r in kept)}
    return {'rows': kept, 'counts': counts, 'notes': notes}


def name_rows(rows, pattern, first=1):
    """Give every row a name from the pattern (`{n}`, `{nn}`, `{nnn}` as Renumber uses) in time order."""
    for number, row in enumerate(sorted(rows, key=lambda item: item['ns']), first):
        row['name'] = pattern.replace('{n}', str(number)).replace('{nn}', f'{number:02d}').replace('{nnn}', f'{number:03d}')
    return rows


# ---------------------------------------------------------------- adding the chosen rows

def check_target(edition):
    """Refuse a chapter set that suggestions cannot be added to: an ordered set (D-234, D-238) or a linked, read-only
    one (D-119)."""
    if not isinstance(edition, dict):
        raise ValueError('That chapter set does not exist.')
    if edition.get('readOnly'):
        raise ValueError(chapters.READ_ONLY_REASON)
    if edition.get('ordered'):
        raise ValueError(ORDERED_REFUSAL)


def add_to_document(document, edition_number, rows, mode='keep', language='und', parent_path=(), end_ns=None):
    """Put the chosen rows ([{'ns', 'name'}]) into one chapter set of a document, in place. Returns how many existing
    chapters were replaced.

    mode 'keep' leaves the chapters already there; 'replace' removes the chapters of that list first. `parent_path`
    names a chapter (positions from the top) to add the rows inside as sub-chapters. Each new chapter ends where the
    next one in its list starts, the last at `end_ns` (or the parent's end). Fresh UIDs avoid every UID in the document.
    The set must be a plain one (check_target)."""
    editions = document.get('editions')
    if not isinstance(edition_number, int) or isinstance(edition_number, bool) or not isinstance(editions, list) \
            or not 0 <= edition_number < len(editions):
        raise ValueError('That chapter set does not exist.')
    edition = editions[edition_number]
    check_target(edition)
    if mode not in ('keep', 'replace'):
        raise ValueError('Existing chapters are kept or replaced.')
    target, parent = edition['chapters'], None
    for position in parent_path:
        if not isinstance(position, int) or isinstance(position, bool) or not 0 <= position < len(target):
            raise ValueError('That chapter does not exist.')
        parent = target[position]
        target = parent['children']
    rows = [row for row in rows if isinstance(row, dict)]
    for row in rows:
        if isinstance(row.get('ns'), bool) or not isinstance(row.get('ns'), int) or row['ns'] < 0 \
                or row['ns'] > chapters.LARGEST_TIME or not isinstance(row.get('name'), str):
            raise ValueError('A suggested chapter needs a time in nanoseconds and a name.')
    if len(target) + len(rows) > chapters.MAX_CHAPTERS:
        raise ValueError('That would make more chapters than the editor can hold.')
    replaced = len(target) if mode == 'replace' else 0
    if mode == 'replace':
        del target[:]
    used = chapters.used_uids(document)
    fresh = [chapters.new_chapter(row['ns'], [{'name': row['name'], 'language': language}], chapters.new_uid(used))
             for row in sorted(rows, key=lambda item: item['ns'])]
    target.extend(fresh)
    chapters.sort_chapters(target)
    limit = end_ns if end_ns is not None else (parent['end'] if parent and parent.get('end') is not None else None)
    _set_ends(target, {id(chapter) for chapter in fresh}, limit)
    return replaced


def _set_ends(target, fresh, limit):
    """Give every chapter just added (`fresh` holds their `id()`s) an end: the next chapter's start, else `limit`
    when that is later than its start."""
    for place, chapter in enumerate(target):
        if id(chapter) not in fresh:
            continue
        following = target[place + 1]['start'] if place + 1 < len(target) else limit
        if following is not None and following > chapter['start']:
            chapter['end'] = following


def suggest_job(job):
    """The worker's `--chapter-suggest`: pure arithmetic over a stored analysis (no media is read, nothing is started).

    job: {'cache', 'key', 'settings', 'existing' (start times in ns)} returns the suggestions and, with the stored
    summary, what the file holds. With 'action': 'add' it instead puts chosen rows into a document:
    {'document', 'edition', 'rows', 'mode', 'language', 'parentPath', 'endNs'} returns {'document', 'replaced'}."""
    if not isinstance(job, dict):
        raise ValueError('The chapter job is not in the expected form.')
    if job.get('action') == 'add':
        document = job.get('document')
        if not isinstance(document, dict):
            raise ValueError('The chapter document is missing.')
        replaced = add_to_document(document, job.get('edition', 0), job.get('rows') or [], job.get('mode', 'keep'),
                                   job.get('language', 'und'), tuple(job.get('parentPath') or ()), job.get('endNs'))
        return {'document': document, 'replaced': replaced}
    import chapter_signals
    folder, key = job.get('cache'), job.get('key')
    if not isinstance(folder, str) or not folder or not isinstance(key, str) or not key.isalnum():
        raise ValueError('The analysis results were not named.')
    existing = job.get('existing') or []
    if not isinstance(existing, list) or len(existing) > chapters.MAX_CHAPTERS or \
            any(isinstance(item, bool) or not isinstance(item, int) for item in existing):
        raise ValueError('The existing chapter times are not usable.')
    signals = chapter_signals.load(folder, key)
    result = suggest(signals, job.get('settings'), existing)
    result['partial'] = bool(signals.header.get('partial'))
    return result
