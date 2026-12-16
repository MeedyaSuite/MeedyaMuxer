# A compact summary of a chapter analysis, kept in the .meedyameta file so an unchanged file need not be scanned again (#539, D-348, D-386, D-388, D-389).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""The app's side of the chapter-analysis summary.

What this module does: it turns the numbers of a finished whole-file analysis (`chapter_signals`) into a small payload of
whole numbers, hands it to the bundled helper `meedya-analysis-block` to be made into the sealed block that sits in the
file's `.meedyameta` entry (`entries[i].extensions["com.meedyasuite.analysis"]`), and does the reverse: it asks the helper to
open a stored block, checks the payload as untrusted input (D-257) and rebuilds the signals the suggestion rules need.

What it does NOT do (D-389): it holds no copy of the block code. The packing, scrambling and sealing of the block are done
only by the helper, which is built from MeedyaSuite-core. Without the helper (a build that did not bundle it) the feature is
off and says so in the Run Log; nothing is read or written.

What the payload holds: numbers only. No path, no file name, no language, no tag and no tool version text (spec 20, D-272).
The one text value is the file's fingerprint (64 hexadecimal digits), which only identifies the file.

Because a summary is smaller than the full store, it covers only settings down to its `floors` (the loosest scene
sensitivity, the loudest silence level, the smallest black share, black length and silence length it still answers). A
request outside them is scanned again.

The helper contract (what this module relies on, nothing more):
  `meedya-analysis-block encode`  reads a JSON payload on standard input and prints the strict base64 block on standard output.
  `meedya-analysis-block decode`  reads a block on standard input and prints the JSON payload.
  A refusal exits with code 3 and prints only a reason word on standard error: not-a-block, newer-version, unknown-key,
  bad-tag, too-large, bad-compression or bad-payload.
"""
# Fraction finds the exact picture period, so time stamps that follow a frame rate such as 24000/1001 need no exceptions.
from fractions import Fraction
# json: the payload is JSON text on the helper's standard input and output. https://docs.python.org/3/library/json.html
import json
# logging: the Run Log lines. https://docs.python.org/3/library/logging.html
import logging
# os: tests that the helper is a runnable file. https://docs.python.org/3/library/os.html
import os
# re: reads the FFmpeg major number and checks the fingerprint text. https://docs.python.org/3/library/re.html
import re
# subprocess runs the helper with an argument list and no shell. https://docs.python.org/3/library/subprocess.html
import subprocess
# Path: the folder and the manifest name. https://docs.python.org/3/library/pathlib.html
from pathlib import Path

# The Run Log of the worker (the same logger name remux_helper uses); a line sent here lands in the job's log file when one is open.
LOG = logging.getLogger('MacRemuxHelper')

# The payload's own layout number. A payload with a bigger number is left alone as 'newer'.
PAYLOAD_VERSION = 1
# The key of the extension in an entry (spec 13.2, 13.5).
EXTENSION = 'com.meedyasuite.analysis'
# Largest block the entry may hold (spec 13.5): 256 KiB.
MAX_BLOCK = 262_144
# Each step is the loosest settings the summary still covers: (scene sensitivity from, silence level down to in dB). The first
# step that fits under MAX_BLOCK is used; a bigger file moves down the list (D-388).
STEPS = ((0.15, -30), (0.25, -40), (0.35, -50))
# Black share (per cent), black length and silence length (milliseconds) the summary always covers from.
BLACK_PERCENT_FLOOR = 90
# The shortest black run kept, in milliseconds.
BLACK_MS_FLOOR = 100
# The shortest silence kept, in milliseconds.
SILENCE_MS_FLOOR = 500
# One loudness value is a 10 ms stretch; the same constant chapter_signals uses.
BIN_NS = 10_000_000
# Pictures are compared by a 16 by 9 grey signature of this many numbers (chapter_signals.SIGNATURE).
SIGNATURE = 144
# How long the helper may take for one call, in seconds.
HELPER_SECONDS = 120
# Reason words the helper may print on refusal (the contract).
REASONS = ('not-a-block', 'newer-version', 'unknown-key', 'bad-tag', 'too-large', 'bad-compression', 'bad-payload')
# Largest picture and loudness counts a payload may state (the same limits as the store).
MAX_FRAMES = 3_000_000
# Loudness bins: 36,000,000 times 10 ms is 100 hours.
MAX_BINS = 36_000_000
# A reader's own bound on how many numbers one payload may hold, so a hostile block cannot use much memory (D-257).
MAX_NUMBERS = 8_000_000

# The sentences of the Run Log (counts and settings only, D-272). Kept here so tests and the guide use the same words.
LINE_USED = 'used the summary in the .meedyameta file, no scan needed'
# The summary exists but cannot answer the settings in use; the part after 'does not cover' is built by `uncovered`.
LINE_NOT_COVERED = 'summary does not cover {what}; scanned again'
# After a scan: the summary was written.
LINE_KEPT = 'kept a summary ({kb} KB)'
# A block this version cannot read, or for another version of the file, was not touched.
LINE_LEFT = 'a summary this version cannot read was left as it is'
# No helper program in this build.
LINE_NO_HELPER = 'no helper in this build, so the summary in the .meedyameta file is neither read nor kept'
# Even the highest floors did not make it small enough.
LINE_TOO_BIG = 'the summary is too big even at the highest floors, so none was kept'
# The write was refused (read-only file, two entries for the file and so on); the reason is plain words from the writer.
LINE_NOT_KEPT = 'no summary was kept: {why}'


def note(lines, text):
    """Add one Run Log line to `lines` and send it to the Run Log. Counts and settings only: the callers never pass a name or a path."""
    # The caller's list is returned in the reply of the analysis.
    lines.append(text)
    # The worker's log.
    LOG.info('Analysis summary: %s', text)


# ---------------------------------------------------------------- the helper

def helper_path(tools):
    """The helper program's path from the worker's tool list (`tools['analysis_block']`), or None when this build has none.

    This is the one lookup both the worker and the tests use: the worker puts the bundled program there (remux_helper.chapter_tools),
    a test puts its stand-in there."""
    # The tool list may be anything the caller built.
    path = tools.get('analysis_block') if isinstance(tools, dict) else None
    # It must be a runnable regular file.
    if isinstance(path, str) and path and os.path.isfile(path) and os.access(path, os.X_OK):
        # Usable.
        return path
    # Not there.
    return None


def _call(helper, mode, data):
    """Run the helper once. Returns (output bytes, reason word). The reason is None on success, a word from REASONS on a
    refusal (exit code 3), and 'helper-failed' for anything else (the program did not run, timed out or exited another way)."""
    # One run with an argument list, never a shell; the input goes on standard input.
    try:
        # capture_output keeps both streams; the time limit stops a stuck helper.
        done = subprocess.run([helper, mode], input=data, capture_output=True, timeout=HELPER_SECONDS)
    # The program could not start or took too long.
    except (OSError, subprocess.SubprocessError):
        # Not a refusal: the helper is broken.
        return b'', 'helper-failed'
    # Success.
    if done.returncode == 0:
        # The output.
        return done.stdout, None
    # A refusal prints only a reason word.
    if done.returncode == 3:
        # The word, cut short and compared with the known ones.
        word = done.stderr.decode('ascii', errors='replace').strip()[:40]
        # An unknown word still counts as a refusal.
        return b'', word if word in REASONS else 'not-a-block'
    # Any other exit code.
    return b'', 'helper-failed'


def encode(helper, payload):
    """The block text for a payload dict, or (None, reason). Returns (block, None) on success."""
    # The payload as compact JSON bytes.
    data = json.dumps(payload, separators=(',', ':')).encode('ascii')
    # Ask the helper.
    out, reason = _call(helper, 'encode', data)
    # Refused or failed.
    if reason:
        # Pass the word on.
        return None, reason
    # The block is plain base64 text; one trailing line end is allowed.
    block = out.decode('ascii', errors='replace').strip()
    # An empty answer is a failure.
    if not block:
        # Nothing came back.
        return None, 'helper-failed'
    # Done.
    return block, None


def decode(helper, block):
    """The payload dict for a block text, or (None, reason). Returns (payload, None) on success."""
    # Ask the helper to open it.
    out, reason = _call(helper, 'decode', block.encode('ascii', errors='replace'))
    # Refused or failed.
    if reason:
        # Pass the word on.
        return None, reason
    # The payload must be a JSON object.
    try:
        # json.loads of bytes.
        payload = json.loads(out)
    # Not JSON.
    except ValueError:
        # Treat as a bad payload.
        return None, 'bad-payload'
    # Only an object is a payload.
    if not isinstance(payload, dict):
        # Wrong shape.
        return None, 'bad-payload'
    # The payload.
    return payload, None


# ---------------------------------------------------------------- what a summary covers

def _floors(step):
    """The `floors` record for one step: whole numbers only (scene in hundredths, silence in dB, lengths in milliseconds)."""
    # Scene sensitivity from, in hundredths; silence level down to, in dB.
    return {'scene': round(step[0] * 100), 'silenceDb': step[1], 'blackPercent': BLACK_PERCENT_FLOOR,
            'blackMs': BLACK_MS_FLOOR, 'silenceMs': SILENCE_MS_FLOOR}


def uncovered(floors, s):
    """None when a summary with these `floors` can answer the settings `s` (a checked dict from chapter_suggest.settings_from),
    else a short phrase saying what it cannot, such as 'sensitivity below 0.20'."""
    # A store that came from a full scan has no floors and covers everything.
    if not floors:
        # Covered.
        return None
    # The scene sensitivity must be at or above the floor (a small allowance for float rounding).
    if s['sensitivity'] + 1e-9 < floors['scene'] / 100:
        # Name the floor.
        return f"sensitivity below {floors['scene'] / 100:.2f}"
    # A silence level above the floor (a louder level) would count sounds the summary did not keep.
    if s['silenceDb'] > floors['silenceDb']:
        # Name the floor.
        return f"a silence level above {floors['silenceDb']} dB"
    # A black share below the floor would count pictures the summary did not keep.
    if s['blackPercent'] < floors['blackPercent']:
        # Name the floor.
        return f"a black share below {floors['blackPercent']} per cent"
    # A black run shorter than the floor.
    if round(s['blackSeconds'] * 1000) < floors['blackMs']:
        # Name the floor.
        return f"black shorter than {floors['blackMs'] / 1000:g} seconds"
    # A silence shorter than the floor.
    if round(s['silenceSeconds'] * 1000) < floors['silenceMs']:
        # Name the floor.
        return f"silence shorter than {floors['silenceMs'] / 1000:g} seconds"
    # All five settings are inside the floors.
    return None


def ffmpeg_major(version_text):
    """The FFmpeg major number from the first line of `ffmpeg -version` (7 for 'ffmpeg version 7.1.1'), or 0 when it cannot be told."""
    # 'version 7.1.1', 'version n7.0' or 'version N-1234-g..' (a git build has no number: 0).
    found = re.search(r'version\s+n?(\d+)\.', version_text or '')
    # The number or 0.
    return int(found.group(1)) if found else 0


# ---------------------------------------------------------------- building the payload

def _grid(times):
    """The picture times as a regular grid with exceptions: {'n', 't0', 'num', 'den', 'exc': [index, offset, ...]}.
    A picture's time is t0 + the rounded value of index * num / den; `exc` lists the pictures that differ, with how far. A file whose
    times are too irregular (more than one in twenty off) gets {'n', 't0', 'deltas': [...]} instead."""
    # How many pictures.
    count = len(times)
    # No pictures: nothing to describe.
    if count == 0:
        # An empty grid.
        return {'n': 0, 't0': 0, 'num': 0, 'den': 1, 'exc': []}
    # The first time.
    first = times[0]
    # One picture: no period.
    if count == 1:
        # A one-picture grid.
        return {'n': 1, 't0': first, 'num': 0, 'den': 1, 'exc': []}
    # The exact average period, as a fraction.
    exact = Fraction(times[-1] - first, count - 1)
    # Candidates: the nearest simple fraction (1001/24000 s is 125125000/3 ns, which needs no exceptions) and the exact average.
    best = None
    # Try both and keep the one with fewer exceptions.
    for period in (exact.limit_denominator(12), exact):
        # Numbers for the formula.
        num, den = period.numerator, period.denominator
        # Exceptions: [index, how far the real time is from the formula].
        exceptions = []
        # Walk every picture.
        for index in range(count):
            # The formula's time, rounded half up in whole integers.
            expected = first + (2 * index * num + den) // (2 * den)
            # A picture that is somewhere else.
            if times[index] != expected:
                # Record where and by how much.
                exceptions += [index, times[index] - expected]
        # Keep the better description.
        if best is None or len(exceptions) < len(best[2]):
            # This one.
            best = (num, den, exceptions)
    # The winner.
    num, den, exceptions = best
    # Few exceptions: the grid is a good description.
    if len(exceptions) <= count // 10:
        # The grid.
        return {'n': count, 't0': first, 'num': num, 'den': den, 'exc': exceptions}
    # Irregular times (a variable frame rate): the gaps between pictures, in nanoseconds.
    return {'n': count, 't0': first, 'deltas': [times[i + 1] - times[i] for i in range(count - 1)]}


def _times_from_grid(grid):
    """The picture times from a payload's grid, checked (D-257). Raises ValueError for anything that is not a sound description."""
    # Shape and size.
    count, first = grid.get('n'), grid.get('t0')
    # Whole numbers in range.
    if not _whole(count, 0, MAX_FRAMES) or not _whole(first, 0, 2 ** 53):
        # Refuse.
        raise ValueError('grid')
    # No pictures.
    if count == 0:
        # Nothing to build.
        return []
    # The irregular form.
    if 'deltas' in grid:
        # The gaps.
        deltas = grid['deltas']
        # One gap fewer than pictures, each a positive whole number.
        if not isinstance(deltas, list) or len(deltas) != count - 1 or not all(_whole(item, 1, 2 ** 40) for item in deltas):
            # Refuse.
            raise ValueError('grid')
        # Add up the gaps.
        times = [first]
        # One picture per gap.
        for gap in deltas:
            # The next time.
            times.append(times[-1] + gap)
        # The times.
        return times
    # The formula's two numbers.
    num, den, exceptions = grid.get('num'), grid.get('den'), grid.get('exc')
    # Both whole, the bottom one at least 1.
    if not _whole(num, 0, 2 ** 53) or not _whole(den, 1, 2 ** 53) or not isinstance(exceptions, list) \
            or len(exceptions) % 2 or len(exceptions) > count * 2:
        # Refuse.
        raise ValueError('grid')
    # The times by the formula.
    times = [first + (2 * index * num + den) // (2 * den) for index in range(count)]
    # Apply each exception, which must be in rising order of picture number.
    last = -1
    # Pairs of picture number and offset.
    for position in range(0, len(exceptions), 2):
        # This pair.
        index, offset = exceptions[position], exceptions[position + 1]
        # A real picture, after the previous exception, with a whole offset.
        if not _whole(index, 0, count - 1) or index <= last or not _whole(offset, -2 ** 40, 2 ** 40):
            # Refuse.
            raise ValueError('grid')
        # Remember the position.
        last = index
        # Apply.
        times[index] += offset
    # The times must rise, because every search over them assumes it.
    if any(times[i] >= times[i + 1] for i in range(count - 1)):
        # Refuse.
        raise ValueError('grid')
    # The times.
    return times


def _whole(value, low, high):
    """True for a whole number (not a bool) from `low` to `high`."""
    # bool is a kind of int in Python and is not a number here.
    return isinstance(value, int) and not isinstance(value, bool) and low <= value <= high


def build_payload(facts, times, scene, black, signature, levels, step):
    """The payload dict for one finished analysis at one floors step. Numbers only (the one text is the fingerprint).

    facts: {'analyser', 'ffmpeg' (major), 'bytes', 'fingerprint', 'duration', 'mtime', 'video', 'sound', 'sounds', 'frameNs', 'rate',
    'frameLimit'?}. times, scene (0..65535), black (per cent), signature (bytes, 144 a picture), levels (tenths of a dB) are the
    store's arrays. step is one of STEPS."""
    # The settings this payload will answer.
    floors = _floors(step)
    # The scene score a candidate needs at the loosest sensitivity: 75 per cent of it (chapter_suggest.WEAK_SHARE), as a 0..65535 number.
    import chapter_suggest
    # Keep a score when (score / 65535) + 1e-9 reaches the weak limit, exactly as the rules test it.
    low = floors['scene'] / 100 * chapter_suggest.WEAK_SHARE
    # Count of pictures.
    count = len(times)
    # Scene changes: [picture, score, flash sum or -1], flattened.
    scenes = []
    # Picture 0 is never a cut.
    for index in range(1, count):
        # The rules' own test.
        if scene[index] / 65535 + 1e-9 < low:
            # Too weak at any covered sensitivity.
            continue
        # The flash test compares the picture before the cut with the one three after it; -1 when it cannot be made.
        flash = -1
        # Needs signatures for every picture and a picture three on.
        if len(signature) == count * SIGNATURE and index + 3 < count:
            # The sum of the 144 absolute differences (the rules divide it by 144).
            one, two = (index - 1) * SIGNATURE, (index + 3) * SIGNATURE
            # Exact whole-number sum.
            flash = sum(abs(signature[one + k] - signature[two + k]) for k in range(SIGNATURE))
        # Keep it.
        scenes += [index, scene[index], flash]
    # Black runs: each is [first picture, black per cents..., first loudness bin, loudness tenths...] as one object.
    runs = []
    # Walk the pictures for runs at or above the floor black share.
    first = None
    # One extra step at the end closes a run that reaches the last picture.
    for index in range(count + 1):
        # Is this picture black enough?
        dark = index < count and black[index] >= floors['blackPercent']
        # A run begins.
        if dark and first is None:
            # Remember where.
            first = index
        # A run ends here (the picture at `index` is the first not black, or the end).
        elif not dark and first is not None:
            # The last black picture.
            last = index - 1
            # A run that reaches the last picture has no picture after it to put a chapter on, and the rules skip it.
            if last + 1 < count and times[last + 1] - times[first] >= floors['blackMs'] * 1_000_000:
                # The loudness bins the run covers, as the rules count them (origin 0 for a whole file).
                a = max(times[first] // BIN_NS, 0)
                # One past the last bin, capped at the number of bins.
                b = min(-(-times[last + 1] // BIN_NS), len(levels))
                # The run.
                runs.append({'first': first, 'black': list(black[first:last + 1]), 'bin': a,
                             'levels': list(levels[a:b]) if a < b else []})
            # Not in a run now.
            first = None
    # Quiet runs: stretches of loudness bins quieter than the floor level and at least the shortest silence.
    quiet = []
    # Floor in tenths of a dB.
    limit = floors['silenceDb'] * 10
    # Start of the current quiet run.
    begin = None
    # One extra step at the end closes a run that reaches the last bin.
    for index in range(len(levels) + 1):
        # Is this bin quiet?
        low_bin = index < len(levels) and levels[index] < limit
        # A run begins.
        if low_bin and begin is None:
            # Remember where.
            begin = index
        # A run ends.
        elif not low_bin and begin is not None:
            # Long enough, and not touching the end (the rules skip a silence at the very end).
            if (index - begin) * 10 >= floors['silenceMs'] and index < len(levels):
                # [first bin, loudness tenths...] as one list.
                quiet.append([begin] + list(levels[begin:index]))
            # Not in a run now.
            begin = None
    # The payload: whole numbers and lists of them.
    return {'v': PAYLOAD_VERSION, 'analyser': facts['analyser'], 'ffmpeg': facts['ffmpeg'], 'bytes': facts['bytes'],
            'fp': facts['fingerprint'], 'duration': facts['duration'], 'mtime': facts['mtime'], 'video': facts['video'],
            'sound': facts['sound'], 'sounds': list(facts['sounds']), 'frameNs': facts['frameNs'], 'rate': facts['rate'],
            'bins': len(levels), 'floors': floors, 'grid': _grid(times), 'scene': scenes, 'black': runs, 'quiet': quiet}


# ---------------------------------------------------------------- reading a payload back

def _numbers(value, limit, low=-2 ** 53, high=2 ** 53):
    """True when `value` is a list of at most `limit` whole numbers inside the range."""
    # A list, short enough, of whole numbers.
    return isinstance(value, list) and len(value) <= limit and all(_whole(item, low, high) for item in value)


def check_payload(payload, facts):
    """None when the payload describes this very file and this analyser, else a short reason word. A block that opened
    correctly is still treated as untrusted (D-257): every number is checked before it is used."""
    # Layout version: a bigger number is a newer writer's.
    version = payload.get('v')
    # Not a number at all.
    if not _whole(version, 0, 2 ** 31):
        # Unusable.
        return 'bad-payload'
    # A newer layout this version cannot read.
    if version > PAYLOAD_VERSION:
        # Newer.
        return 'newer-version'
    # Another analyser or another FFmpeg major measures differently, so the numbers do not apply.
    if payload.get('analyser') != facts['analyser'] or payload.get('ffmpeg') != facts['ffmpeg']:
        # Another measurement.
        return 'other-measurement'
    # The file it describes: size, fingerprint and duration (within a millisecond, spec 6.3), and the same tracks.
    if payload.get('bytes') != facts['bytes'] or payload.get('fp') != facts['fingerprint'] \
            or payload.get('video') != facts['video'] or payload.get('sound') != facts['sound'] \
            or payload.get('sounds') != list(facts['sounds']):
        # Another file or other tracks.
        return 'other-file'
    # Durations: both unknown, or within 1,000,000 ns.
    one, two = payload.get('duration'), facts['duration']
    # One known and one not, or too far apart.
    if (one is None) != (two is None) or (one is not None and abs(one - two) > 1_000_000):
        # Another file.
        return 'other-file'
    # The frame length and the sound rate are whole numbers (or none).
    if (payload.get('frameNs') is not None and not _whole(payload['frameNs'], 0, 2 ** 53)) \
            or not _whole(payload.get('rate'), 0, 1_000_000) or not _whole(payload.get('bins'), 0, MAX_BINS):
        # Unusable.
        return 'bad-payload'
    # The floors must be five whole numbers.
    floors = payload.get('floors')
    # Shape.
    if not isinstance(floors, dict) or not all(_whole(floors.get(name), -1000, 100_000_000)
                                               for name in ('scene', 'silenceDb', 'blackPercent', 'blackMs', 'silenceMs')):
        # Unusable.
        return 'bad-payload'
    # Looks right.
    return None


def rebuild(payload):
    """(header additions, times, scene 0..65535, black per cents, signature (empty), levels in tenths of a dB) from a checked payload.
    Raises ValueError when a number is out of place (the payload is then not used)."""
    # The picture times.
    times = _times_from_grid(payload.get('grid') or {})
    # Picture count.
    count = len(times)
    # Loudness bin count: a whole number inside the limit.
    bins = payload.get('bins')
    # Refuse anything else.
    if not _whole(bins, 0, MAX_BINS):
        # Not a count.
        raise ValueError('bins')
    # Overall size guard (D-257): the lists together may not exceed the bound.
    if count + bins > MAX_NUMBERS:
        # Too much.
        raise ValueError('size')
    # Weak scores read as nothing; strong ones come from the list.
    scene = [0] * count
    # Flash sums by picture number, kept for the rules (they divide by 144).
    flash = {}
    # The list holds triples.
    items = payload.get('scene')
    # Shape: a multiple of three.
    if not _numbers(items, MAX_NUMBERS, -1, 2 ** 31) or len(items) % 3:
        # Refuse.
        raise ValueError('scene')
    # Each triple.
    for position in range(0, len(items), 3):
        # Picture, score, flash sum.
        index, score, total = items[position:position + 3]
        # A real picture (never 0), a score of 16 bits, a sum that 144 values of 255 can make, or -1.
        if not 1 <= index < count or not 0 <= score <= 65535 or total < -1 or total > 144 * 255:
            # Refuse.
            raise ValueError('scene')
        # Keep the score.
        scene[index] = score
        # A flash sum is known for this picture.
        if total >= 0:
            # The same division the rules make (sum of 144 differences over 144).
            flash[str(index)] = total / SIGNATURE
    # Black per cents: zero except inside the stored runs.
    black = [0] * count
    # Loudness tenths: loud (0 dB) except inside the stored runs.
    levels = [0] * bins
    # Each black run.
    runs = payload.get('black')
    # Shape.
    if not isinstance(runs, list) or len(runs) > MAX_NUMBERS:
        # Refuse.
        raise ValueError('black')
    # Each run is a dict.
    for run in runs:
        # Shape of one run.
        if not isinstance(run, dict) or not _numbers(run.get('black'), count, 0, 100) \
                or not _numbers(run.get('levels'), bins, -2000, 2000) or not _whole(run.get('first'), 0, count) \
                or not _whole(run.get('bin'), 0, bins):
            # Refuse.
            raise ValueError('black')
        # Where it starts and how far it goes.
        first, values = run['first'], run['black']
        # It must fit inside the pictures.
        if first + len(values) > count or run['bin'] + len(run['levels']) > bins:
            # Refuse.
            raise ValueError('black')
        # Put the black values in place.
        black[first:first + len(values)] = values
        # Put the loudness values in place.
        levels[run['bin']:run['bin'] + len(run['levels'])] = run['levels']
    # Each quiet run: [first bin, tenths...].
    for run in payload.get('quiet') or []:
        # Shape: at least a start and a value.
        if not isinstance(run, list) or len(run) < 2 or not _whole(run[0], 0, bins) or not _numbers(run[1:], bins, -2000, 2000) \
                or run[0] > bins - (len(run) - 1):
            # Refuse.
            raise ValueError('quiet')
        # Put the values in place.
        levels[run[0]:run[0] + len(run) - 1] = run[1:]
    # The header additions the suggestion rules read from a rebuilt store.
    return {'flash': flash, 'floors': dict(payload['floors']), 'fromSummary': True}, times, scene, black, b'', levels


# ---------------------------------------------------------------- the .meedyameta file

def identity_for(path, size, duration, fingerprint):
    """The `media` block (spec 6.2) for a media file, from facts the analysis already has."""
    # Imported here: only a run that uses the summary needs the sidecar modules.
    import meedyameta_sidecar
    import meedyameta_write
    # The same builder the save uses.
    return meedyameta_write.make_identity(Path(path).name, meedyameta_sidecar.container_of(path), size, duration, fingerprint)


def read(path, identity, facts, helper, s, lines):
    """Look for a usable summary beside `path`. Returns the rebuilt (header additions, times, scene, black, signature, levels) or None.

    Adds Run Log lines to `lines`. Never raises: any trouble means 'no summary' and the file is scanned. `s` is the checked settings dict."""
    # Imported here with the other reading code.
    import meedyameta
    # The manifest beside the media file.
    destination = Path(path).parent / meedyameta.manifest_name(Path(path).name)
    # Open it as untrusted input.
    try:
        # A missing file is simply no summary; a link or odd file is refused by the reader.
        with meedyameta.open_manifest(destination) as manifest:
            # The block of the entry that is this file, or a state word.
            found = manifest.analysis_block(identity)
    # No file, not readable or refused: nothing to use.
    except (OSError, meedyameta.MetaRefused):
        # Scan.
        return None
    # No entry for this file, or no block in it.
    if found['state'] == 'none':
        # Scan.
        return None
    # An entry the reader cannot rely on (two entries, a stale one) or a block of a shape this version does not know.
    if found['state'] != 'found':
        # A block that is there but unreadable is left as it is; say so once.
        if found['state'] == 'unreadable':
            # The Run Log line.
            note(lines, LINE_LEFT)
        # Scan.
        return None
    # Open the block with the helper.
    payload, reason = decode(helper, found['block'])
    # A block this version cannot read (newer, another key, damaged).
    if reason:
        # Say it was left alone (the helper's own failure is a different thing: nothing to say).
        if reason != 'helper-failed':
            # The Run Log line.
            note(lines, LINE_LEFT)
        # Scan.
        return None
    # The payload must describe this file, this analyser and this FFmpeg.
    problem = check_payload(payload, facts)
    # Something does not match.
    if problem:
        # A newer payload or a damaged one is left as it is; another measurement or file is simply not used.
        if problem in ('newer-version', 'bad-payload'):
            # The Run Log line.
            note(lines, LINE_LEFT)
        # Scan.
        return None
    # The settings in use must be inside the floors.
    why = uncovered(payload['floors'], s)
    # Not covered: scan again, and say what the summary cannot answer.
    if why:
        # The Run Log line.
        note(lines, LINE_NOT_COVERED.format(what=why))
        # Scan.
        return None
    # Rebuild the signals; a number out of place means the block is not used.
    try:
        # The rebuilt arrays.
        rebuilt = rebuild(payload)
    # Not sound after all.
    except (ValueError, KeyError, TypeError):
        # Treat it as unreadable and leave it.
        note(lines, LINE_LEFT)
        # Scan.
        return None
    # Used.
    note(lines, LINE_USED)
    # The rebuilt data.
    return rebuilt


def keep(path, identity, facts, arrays, helper, tools, lines):
    """After a complete whole-file scan, write the summary into the entry for this file. Adds Run Log lines. Never raises.

    arrays: (times, scene, black, signature, levels). The floors are raised step by step until the block fits, or no summary is kept."""
    # Imported here with the writing code.
    import meedyameta
    import meedyameta_write
    # The five arrays of the scan.
    times, scene, black, signature, levels = arrays
    # The first step that gives a block under the limit.
    block = None
    # Try each step in order.
    for step in STEPS:
        # The payload for this step.
        payload = build_payload(facts, times, scene, black, signature, levels, step)
        # Seal it with the helper.
        block, reason = encode(helper, payload)
        # Too big: the next step drops more.
        if reason == 'too-large' or (block is not None and len(block) > MAX_BLOCK):
            # Try the next step.
            block = None
            continue
        # Any other failure ends the attempt: the helper is broken.
        if reason:
            # Say so plainly.
            note(lines, LINE_NOT_KEPT.format(why='the helper could not make the block'))
            # Nothing kept.
            return
        # A block that fits.
        break
    # Nothing fitted.
    if block is None:
        # The Run Log line.
        note(lines, LINE_TOO_BIG)
        # Nothing kept.
        return
    # A block already in the entry that this version cannot read is never replaced; a readable one (any file state of ours) may be.
    def may_replace(existing):
        # The extension record as read from the file.
        text = existing.get('block') if isinstance(existing, dict) else None
        # An unknown shape is left alone.
        if not isinstance(text, str) or existing.get('version') != 1:
            # Keep it.
            return False
        # Ask the helper to open it.
        old, why = decode(helper, text)
        # A block the helper cannot open (newer, another key, damaged) is kept.
        if why:
            # Keep it.
            return False
        # An older payload of a newer layout, or of another file, is kept; one of this layout is ours to replace.
        return isinstance(old, dict) and old.get('v') == PAYLOAD_VERSION and old.get('fp') == facts['fingerprint'] \
            and old.get('bytes') == facts['bytes']
    # The folder and the manifest's name come from the file.
    folder, name = Path(path).parent, Path(path).name
    # Two tries: the second after the entry has been made.
    for attempt in range(2):
        # Try to put the block in.
        try:
            # Changes only the block in the entry of this file.
            meedyameta_write.set_analysis_block(folder, name, identity, block, can_replace=may_replace)
        # Refused: an entry is missing, or the block must stay, or the file may not be written.
        except meedyameta_write.WriteRefused as refused:
            # No entry yet: make one the usual way (D-249) and try again.
            if refused.reason == 'no-entry' and attempt == 0:
                # Make the entry.
                made = _make_entry(path, tools)
                # It could not be made: say why in plain words and stop.
                if made:
                    # The Run Log line.
                    note(lines, LINE_NOT_KEPT.format(why=made))
                    # Nothing kept.
                    return
                # Try again with the entry in place.
                continue
            # A block that must stay.
            if refused.reason == 'block-kept':
                # The Run Log line.
                note(lines, LINE_LEFT)
                # Nothing changed.
                return
            # Any other refusal: the writer's plain sentence.
            note(lines, LINE_NOT_KEPT.format(why=refused.message.replace(' Nothing was changed.', '')))
            # Nothing kept.
            return
        # The file could not be written.
        except (OSError, ValueError) as error:
            # A short note without a path.
            note(lines, LINE_NOT_KEPT.format(why=f'the .meedyameta file could not be written ({error.__class__.__name__})'))
            # Nothing kept.
            return
        # Written.
        note(lines, LINE_KEPT.format(kb=max(1, -(-len(block) // 1024))))
        # Done.
        return


def _make_entry(path, tools):
    """Make the entry for a media file that has none, the usual way (D-249: a full copy of the file's details). Returns None on
    success, or a plain sentence saying why it could not be made."""
    # Imported here: these modules read tags and chapters.
    import json as _json
    import chapter_files
    import meedyameta_sidecar
    # ffprobe's own description of the file, as the sidecar writer expects it.
    def probe(target):
        # Streams, format and chapters as JSON.
        return _json.loads(chapter_files._run([tools['ffprobe'], '-v', 'error', '-show_streams', '-show_format',
                                               '-show_chapters', '-of', 'json', str(target)]))
    # Plan the entry (mode 'always': the person asked for the .meedyameta file to be kept).
    plan = meedyameta_sidecar.prepare(path, Path(path).suffix, None, 'always', tools)
    # Nothing to write (should not happen with 'always').
    if plan is None:
        # Plain reason.
        return 'the .meedyameta entry could not be planned'
    # Write it and release the plan's folders.
    try:
        # finish() never raises and returns a sentence.
        sentence = plan.finish(Path(path), probe, tools)
    # Always release the plan's working folders.
    finally:
        # Remove them.
        plan.close()
    # A sentence that says it was not written is the reason.
    if 'not written' in sentence or 'could not be written' in sentence:
        # Pass it on, without the trailing words.
        return sentence
    # Made.
    return None
