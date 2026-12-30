# Turn an animated sing-along PGS subtitle track into clean sing-along text that keeps the disc colours and every colour swap.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Sing-along text from animated PGS (D-445, D-446, D-447, issue #598).

How it fits: remux_helper.py asks `detect()` whether a bitmap subtitle track is a sing-along track. Only then does it call the
rest. The pixel work is done by pgs_states.c (compiled by `compile_reader`), the text reading by pgs_ocr.swift (one Apple Vision
call per lyric line, never per picture) and the model is written out as ASS (MKV), WebVTT, TTML and, only when the user chose
SRT, per-state SRT. MP4 and MOV get 3GPP timed text (tx3g) with a colour run per word, written by the self-contained subtitle_writer package
(D-449) through `to_document()`. Everything here is plain Python 3 with no Apple calls, so another platform can reuse it.

The words and swap times come from the real pixel colours of the pictures, never from OCR tags. A line whose colours cannot be
recovered with confidence is listed in the model's review list and keeps its bitmap original (the .sup sidecar); nothing is
dropped silently."""
import colorsys
import json
import re
import os
import subprocess
from pathlib import Path

# The three colour states of a word, in the order of how orange the colour is.
STATES = ('unsung', 'current', 'sung')
# State numbers pgs_states.c writes: 0, 1, 2 for the states above and 3 for "could not tell".
UNKNOWN = 3
# What detection needs before it calls a track a sing-along track (measured on the real track and on plain ones, D-447).
MIN_MULTIWORD_CUES = 2
MIN_PROGRESSION_WORDS = 8
MIN_PROGRESSION_SHARE = 0.5
MIN_FAST_SHARE = 0.2
# A picture redrawn within this many seconds of the last one counts as "fast" (a sweep is redrawn many times a second).
FAST_GAP = 0.25
# A line shorter than this, or one with no readable state at all, is a fade fragment and not a lyric line.
MIN_CUE_SECONDS = 0.25
# A word that jumps to another state and straight back within this many seconds is measuring noise, not a swap.
BLIP_SECONDS = 0.45
# Vision must be at least this sure of a line before its colours are trusted to belong to its words.
MIN_CONFIDENCE = 0.5

# What every text form loses (said in the review, the notes and the guide).
LOSSES = ('bevel and outline shading', 'bold or size change of the word being sung', 'sparkles',
          'the gradient strip behind the text', 'fades in and out')


# How long a helper program may run before it is given up on (then the track is handled the ordinary way, with a plain message):
# a base time plus a time for every megabyte of the subtitle file and every picture asked for. The whole 1.1 GB real track takes about
# 11 seconds to read, so these are generous.
def helper_timeout(sup=None, pictures=0, base=180.0):
    """Return the number of seconds a reading helper may take."""
    megabytes = 0.0
    try:
        megabytes = os.path.getsize(sup) / 1048576.0 if sup else 0.0
    except OSError:
        pass
    return base + 0.5 * megabytes + 0.5 * pictures


# Compile pgs_states.c into a program. Input: source (the .c file), program (where to put it). Output: the program path.
# Raises subprocess.CalledProcessError when clang fails. Side effects: runs clang.
def compile_reader(source, program):
    """Compile the pixel reader with clang (plain C, no libraries beyond the maths library)."""
    subprocess.run(['/usr/bin/xcrun', 'clang', '-O2', str(source), '-o', str(program), '-lm'], check=True, capture_output=True, timeout=600)
    return Path(program)


# Run the pixel reader on a .sup file. Input: program (compiled reader), sup (path). Output: the reader's JSON as a dict.
# Raises subprocess.CalledProcessError on a file problem. Side effects: runs the program.
def read_states(program, sup):
    """Return the pixel reader's result for a PGS file."""
    done = subprocess.run([str(program), str(sup)], check=True, capture_output=True, text=True, timeout=helper_timeout(sup))
    return json.loads(done.stdout)


# The distinct known states of a word's history in order, with unknown readings ignored and repeats merged.
# Input: hist, a list of [time, state]. Output: a list of state numbers.
def state_path(hist):
    """Return the word's states in order, e.g. [0, 1, 2]."""
    path = []
    for _, state in hist:
        if state != UNKNOWN and (not path or path[-1] != state):
            path.append(state)
    return path


# Does a word's path pass unsung, then current, then sung (in that order, other states allowed between)? A word on a short
# line often shows only part of this (unsung to being sung, or being sung to sung); the whole sweep shows across the lines.
# Input: path as from state_path. Output: True or False.
def has_progression(path):
    """Return True when 0, 1 and 2 appear in order."""
    want = 0
    for state in path:
        if state == want:
            want += 1
            if want == 3:
                return True
    return False


# Does a word's path move one step forward at some point (unsung to being sung, or being sung to sung)?
# Input: path as from state_path. Output: True or False.
def has_forward_step(path):
    """Return True when a state is followed directly by the next one."""
    return any(b == a + 1 for a, b in zip(path, path[1:]))


# Decide whether a pixel-reader result describes a sing-along track. A normal subtitle track must NOT pass; when unsure the
# answer is no. Input: states (read_states result). Output: (True or False, dict of the measured numbers and the reason).
def detect(states):
    """Return (is_singalong, measurements)."""
    stats = states.get('stats', {})
    cues = states.get('cues', [])
    long_cues = [c for c in cues if c['end'] - c['start'] >= 0.5 and len(c['words']) >= 2]
    progression_cues = 0
    progression_words = 0
    full_words = 0
    for cue in long_cues:
        paths = [state_path(w['hist']) for w in cue['words']]
        count = sum(1 for path in paths if has_forward_step(path))
        full_words += sum(1 for path in paths if has_progression(path))
        progression_words += count
        if count >= 2:
            progression_cues += 1
    consecutive = stats.get('consecutive', 0)
    fast_share = stats.get('fast', 0) / consecutive if consecutive else 0.0
    numbers = {'colour_groups_differ': not states.get('degenerate', True), 'multiword_cues': len(long_cues),
               'cues_with_a_sweep': progression_cues, 'words_with_a_sweep': progression_words, 'words_with_full_sweep': full_words,
               'fast_redraw_share': round(fast_share, 3), 'palette_updates': stats.get('palette_only', 0),
               'palette_colour_changes': stats.get('palette_colour_changes', 0)}
    if states.get('degenerate', True):
        return False, dict(numbers, reason='the colours of the lettering do not differ, so there is no sweep')
    if len(long_cues) < MIN_MULTIWORD_CUES:
        return False, dict(numbers, reason='too few lines with two or more words')
    if progression_words < MIN_PROGRESSION_WORDS or progression_cues < MIN_MULTIWORD_CUES:
        return False, dict(numbers, reason='too few words move from unsung to being sung or from being sung to sung')
    if progression_cues < MIN_PROGRESSION_SHARE * len(long_cues):
        return False, dict(numbers, reason='most lines show no sweep')
    if fast_share < MIN_FAST_SHARE:
        return False, dict(numbers, reason='the pictures are not redrawn often enough to be an animation')
    return True, dict(numbers, reason='words move from unsung to being sung to sung across many lines, redrawn many times a second')


# Format full-range RGB as #RRGGBB.
def hex_rgb(rgb):
    """Return the colour as an upper-case #RRGGBB string."""
    return '#%02X%02X%02X' % tuple(rgb)


# The state colours as the disc has them, or brightened (D-447, D-448). Brightening keeps each colour's hue, raises the brightness
# of every state by one factor so the brightest reaches 95 percent, and widens the colourfulness (saturation) of every state by 1.6
# (at most full), so the three states stay clearly different over bright video: the disc's pale states are almost grey and would
# otherwise look alike once lifted. The exact disc colours are always kept in the model beside the brightened ones.
# Input: groups (the reader's groups list), brighten (bool). Output: dict state name -> (r, g, b).
def state_colours(groups, brighten=True):
    """Return the colour of each state."""
    colours = {g['state']: tuple(g['rgb']) for g in groups}
    if not brighten:
        return colours
    top = max(max(c) for c in colours.values())
    factor = max(1.0, 0.95 * 255 / top) if top else 1.0
    out = {}
    for name, rgb in colours.items():
        h, s, v = colorsys.rgb_to_hsv(*[c / 255 for c in rgb])
        out[name] = tuple(round(c * 255) for c in colorsys.hsv_to_rgb(h, min(1.0, s * 1.6), min(1.0, v * factor)))
    return out


# Clean the reader's cues: drop fade fragments, remove one-frame blips, make each word's swap list.
# Input: states (read_states result). Output: a list of cue dicts with start, end, x, y, band, box (x range), opaque and words,
# each word having box and swaps [(time, state number)], and 'unknown' (number of readings that could not be classified).
def clean_cues(states):
    """Return the lyric lines of the track in time order, each word with its colour swaps."""
    out = []
    for cue in states.get('cues', []):
        if cue['end'] - cue['start'] < MIN_CUE_SECONDS:
            continue
        words = []
        for word in cue['words']:
            hist = [list(h) for h in word['hist']]
            unknown = sum(1 for _, s in hist if s == UNKNOWN)
            known = [h for h in hist if h[1] != UNKNOWN]
            # Remove A -> B -> A where B lasts less than BLIP_SECONDS: one frame of noise, not a swap.
            changed = True
            while changed:
                changed = False
                for i in range(1, len(known) - 1):
                    if known[i - 1][1] == known[i + 1][1] and known[i][1] != known[i - 1][1]:
                        next_t = known[i + 1][0]
                        if next_t - known[i][0] <= BLIP_SECONDS:
                            del known[i:i + 2]
                            changed = True
                            break
            swaps = []
            for t, state in known:
                if not swaps or swaps[-1][1] != state:
                    swaps.append((t, state))
            if swaps:
                swaps[0] = (cue['start'], swaps[0][1])
            words.append({'box': word['box'], 'swaps': swaps, 'unknown': unknown})
        if not words or all(not w['swaps'] for w in words):
            continue
        out.append({'start': cue['start'], 'end': cue['end'], 'x': cue['x'], 'y': cue['y'], 'band': [cue['y0'], cue['y1']],
                    'opaque': cue.get('opaque'), 'words': words})
    return out


# How wide a letter is, roughly, for dividing a text token across the pixel words it covers (capitals of a serif face).
def letter_weight(ch):
    """Return a relative width for one character."""
    if ch in 'IiJjl1.,;:!\'|':
        return 0.45
    if ch in 'MW':
        return 1.45
    if ch in ' ':
        return 0.0
    return 1.0


# Put the OCR result for one line against the pixel word boxes. The PIXEL words are the truth for how many words there are, where
# they are and when they change colour; the text reading only supplies the letters (D-451). Every letter of every text token is
# placed at its estimated position inside the token's box and given to the pixel word that holds it (or the nearest one), so a token
# that joins two pixel words (the reader wrote "WEMISBEHAVE") is split at the gap, and two tokens that sit in one pixel word are joined
# with a space. Input: cue (from clean_cues), line (None, or a dict with text, confidence and words [{text, x0, x1}] in the picture's
# pixel columns, the same columns as the cue's word boxes).
# Output: (list of word texts or None, list of reasons the colours were not recovered, True when any text was split or joined by position).
def align_words(cue, line):
    """Give each pixel word the letters that lie on it and say why that could not be done."""
    reasons = []
    if line is None:
        return None, ['the picture could not be read as text'], False
    if line.get('confidence', 0) < MIN_CONFIDENCE:
        reasons.append('the text reading was not confident (%.2f)' % line.get('confidence', 0))
    tokens = [t for t in line.get('words', []) if t.get('text', '').strip()]
    if not tokens:
        return None, reasons + ['the text reading gave no words'], False
    boxes = [w['box'] for w in cue['words']]
    pieces = [[] for _ in boxes]  # per pixel word: list of (token number, letters)
    for number, token in enumerate(tokens):
        text = token['text'].strip()
        weights = [letter_weight(c) or 0.45 for c in text]
        total = sum(weights)
        left, width = token['x0'], max(1e-6, token['x1'] - token['x0'])
        run, done = [], 0.0
        for ch, weight in zip(text, weights):
            centre = left + (done + weight / 2) / total * width
            done += weight
            # The pixel word holding this letter, else the nearest.
            owner = min(range(len(boxes)), key=lambda k: 0 if boxes[k][0] <= centre <= boxes[k][1] else min(abs(centre - boxes[k][0]), abs(centre - boxes[k][1])))
            run.append((owner, ch))
        for owner in sorted({o for o, _ in run}):
            pieces[owner].append((number, ''.join(c for o, c in run if o == owner)))
    texts, adjusted = [], False
    for k, parts in enumerate(pieces):
        if not parts:
            return None, reasons + ['a pixel word had no text under it'], False
        texts.append(' '.join(t for _, t in parts))
        if len(parts) > 1:
            adjusted = True
    # A token spread over two pixel words was split by position.
    spread = {}
    for k, parts in enumerate(pieces):
        for number, _ in parts:
            spread.setdefault(number, set()).add(k)
    if any(len(v) > 1 for v in spread.values()):
        adjusted = True
    return texts, reasons, adjusted


# The old two-value form (kept for callers that do not need the "split by position" flag).
def match_words(cue, line):
    """Return (texts or None, reasons)."""
    texts, reasons, _ = align_words(cue, line)
    return texts, reasons


# Build the sing-along model. Input: states (reader result), ocr (list parallel to clean_cues(states): a line dict or None for
# each cue; see match_words), brighten (bool), source (the .sup file name, for the notes), language (track language or None).
# Output: the model dict: colours, cues (each with words and swaps), review (cues whose colours were not recovered), notes.
def build_model(states, ocr, brighten=True, source=None, language=None):
    """Return the data model every writer reads."""
    cues = clean_cues(states)
    colours = state_colours(states['groups'], brighten)
    disc = state_colours(states['groups'], False)
    model_cues, review, by_position = [], [], []
    for number, (cue, line) in enumerate(zip(cues, ocr)):
        texts, reasons, adjusted = align_words(cue, line)
        if any(not w['swaps'] for w in cue['words']):
            reasons.append('a word had no readable colour')
        recovered = texts is not None and not reasons
        text = ' '.join(texts) if texts else (line or {}).get('text', '')
        words = []
        for k, word in enumerate(cue['words']):
            swaps = [{'t': round(t, 3), 'state': STATES[s], 'rgb': hex_rgb(colours[STATES[s]]), 'disc_rgb': hex_rgb(disc[STATES[s]])} for t, s in word['swaps']]
            words.append({'text': texts[k] if texts else None, 'box': word['box'], 'swaps': swaps})
        entry = {'id': number, 'start': round(cue['start'], 3), 'end': round(cue['end'], 3), 'x': cue['x'], 'y': cue['y'],
                 'band': cue['band'], 'text': text, 'ocr_confidence': (line or {}).get('confidence'),
                 'status': 'ok' if recovered else 'colours not recovered', 'reasons': reasons, 'text_split_by_position': bool(adjusted and recovered), 'words': words}
        model_cues.append(entry)
        if adjusted and recovered:
            by_position.append({'id': number, 'start': entry['start'], 'end': entry['end'], 'text': text, 'reason': 'text split by position'})
        if not recovered:
            review.append({'id': number, 'start': entry['start'], 'end': entry['end'], 'text': text, 'reasons': reasons, 'disc_colours': {n: hex_rgb(c) for n, c in disc.items()}})
    left_out = [{'id': c['id'], 'start': c['start'], 'end': c['end'], 'reason': 'no readable text; left out of the text tracks; the picture is kept'} for c in model_cues if not c['text']]
    notes = [('The colours are the disc colours made brighter (same hue, the three states kept clearly apart); the exact disc colours are recorded in the .singalong.json file (disc_rgb) and in the picture original.' if brighten else 'The disc colours are used exactly as they are on the disc.'),
             'Lost in every text form (the bitmap original keeps them): ' + ', '.join(LOSSES) + '.']
    if left_out:
        notes.append('%d lines have no readable text and are left out of the text tracks (the picture original keeps them): see left_out in the .singalong.json file.' % len(left_out))
    if by_position:
        notes.append('%d lines had their text divided between the words by position (the colours and times are exact; the split of the letters is an estimate): see split_by_position in the .singalong.json file.' % len(by_position))
    if review:
        notes.append('%d lines are marked "colours not recovered": their text is kept in one colour and the picture original is the exact copy.' % len(review))
    return {'version': 1, 'source': source, 'language': language, 'canvas': states.get('canvas', [1920, 1080]),
            'colours': {name: hex_rgb(rgb) for name, rgb in colours.items()},
            'disc_colours': {name: hex_rgb(rgb) for name, rgb in disc.items()}, 'brightened': bool(brighten),
            'cues': model_cues, 'review': review, 'split_by_position': by_position, 'left_out': left_out, 'notes': notes}


# A #RRGGBB text colour as the package's (r, g, b, a) tuple.
def rgba(hex_colour):
    """Return (r, g, b, 255)."""
    return (int(hex_colour[1:3], 16), int(hex_colour[3:5], 16), int(hex_colour[5:7], 16), 255)


# The thin adapter between this model and the self-contained subtitle_writer package (D-449): turns the sing-along model into the
# package's plain Document. Each recovered word is a run in its first colour with its later swaps as timed changes; a line whose
# colours were not recovered is one run in the unsung colour. Positions are fractions of the picture.
# Input: model. Output: a subtitle_writer.Document.
def to_document(model):
    """Return the subtitle_writer Document for the model."""
    import subtitle_writer as sw
    width, height = model['canvas']
    cues = []
    for cue in model['cues']:
        if not cue['text']:
            continue
        runs = []
        if cue['status'] == 'ok':
            for k, word in enumerate(cue['words']):
                if k:
                    runs.append(sw.Run(' '))
                swaps = word['swaps']
                runs.append(sw.Run(word['text'], rgba(swaps[0]['rgb']), changes=tuple((s['t'], rgba(s['rgb'])) for s in swaps[1:])))
        else:
            runs.append(sw.Run(cue['text'], rgba(model['colours']['unsung'])))
        xs = [w['box'] for w in cue['words']]
        centre = cue['x'] + (min(b[0] for b in xs) + max(b[1] for b in xs)) / 2
        position = sw.Position(centre / width, (cue['y'] + cue['band'][0]) / height, 'center')
        cues.append(sw.Cue(cue['start'], cue['end'], runs, position, round((cue['band'][1] - cue['band'][0]) * 1.05)))
    return sw.Document(cues, width, height, model.get('language') or 'und', round(height / 24), rgba(model['colours']['unsung']), 'Georgia')


# The writers: each builds the document and hands it to the package. ASS for MKV; WebVTT, TTML (and SRT only when chosen) as sidecars.
def write_ass(model):
    """Return the .ass text."""
    import subtitle_writer as sw
    return sw.ass_text(to_document(model))


def write_vtt(model):
    """Return the .vtt text."""
    import subtitle_writer as sw
    return sw.webvtt_text(to_document(model))


def write_ttml(model):
    """Return the .ttml text."""
    import subtitle_writer as sw
    return sw.ttml_text(to_document(model))


def write_srt(model):
    """Return the .srt text (one cue per colour state)."""
    import subtitle_writer as sw
    return sw.srt_text(to_document(model))


def tx3g_samples(model):
    """Return the package's tx3g samples for the model."""
    import subtitle_writer as sw
    return sw.tx3g_samples(to_document(model))


# Write the timed-text MP4/MOV for the model. Output: the number of samples written.
def write_tx3g(model, path):
    """Write the tx3g file."""
    import subtitle_writer as sw
    return sw.write_tx3g_mp4(path, to_document(model))


# A time as h:mm:ss.mmm for the notes file.
def vtt_time(t):
    """Return the time as hh:mm:ss.mmm."""
    ms = round(t * 1000)
    return '%02d:%02d:%02d.%03d' % (ms // 3600000, ms // 60000 % 60, ms // 1000 % 60, ms % 1000)


# What each kind of sing-along file holds, in plain words, in the order the notes list them.
NOTE_KINDS = (('ass', 'ASS (.singalong.ass): the words with their colours and times, for players that read ASS.'),
              ('vtt', 'WebVTT (.singalong.vtt): the words with their colours and times, for players that read WebVTT.'),
              ('ttml', 'TTML (.singalong.ttml): the words with their colours and times, for other software.'),
              ('srt', 'SubRip (.singalong.srt): the words with their colours and times, in the simplest form.'),
              ('json', 'JSON (.singalong.json): every line, with the exact disc colours.'),
              ('tx3g', 'A timed-text track inside the MP4 or MOV.'))


# The plain-English notes written beside the output (and shown in the review): which files hold what, what is lost.
# Input: model, formats (the kinds of file made: 'ass', 'vtt', 'ttml', 'srt', 'json' and 'tx3g'; never file names, because the
# working names do not exist once the files are saved). Output: the text.
def notes_text(model, formats):
    """Return the notes file text."""
    lines = ['Sing-along text made from a picture subtitle track (the colours are the real colours of the disc).', '']
    lines += model['notes']
    if 'srt' in formats:
        lines += ['', 'SRT limits: SRT cannot change colour inside a line, so each line is written as one cue per colour state, with the colours as font tags; it cannot place the text, and it loses everything the other text forms lose.']
    lines += ['', 'What was made:'] + ['  ' + text for kind, text in NOTE_KINDS if kind in formats]
    lines += ['', 'The original picture subtitles are beside this file, or inside the MKV: they are the exact copy.']
    if model['review']:
        lines += ['', 'Lines whose colours were not recovered:']
        lines += ['  %s  %s  (%s)' % (vtt_time(r['start']), r['text'] or '(no text)', '; '.join(r['reasons'])) for r in model['review']]
    return '\n'.join(lines) + '\n'


# Simple check that a string is a #RRGGBB colour, for tests and the worker.
def is_hex_colour(value):
    """Return True when the value is #RRGGBB."""
    return bool(re.fullmatch(r'#[0-9A-Fa-f]{6}', str(value)))


# The time at which to take the picture that is read for a cue: the middle of the stretch where the line is fully drawn, or the
# middle of the cue when it never is. Input: cue (from clean_cues). Output: seconds.
def picture_time(cue):
    """Return the time of the picture to read for this cue."""
    span = cue.get('opaque') or [cue['start'], cue['end']]
    return (span[0] + span[1]) / 2


# Write the picture to read for each cue. Input: program (compiled pgs_states), sup (path), cues, folder (empty, made by the
# caller). Output: a list parallel to cues of dicts {file, width, height} (None when no picture could be written).
# Side effects: runs pgs_states --pictures and writes one BMP per cue in folder.
def render_pictures(program, sup, cues, folder):
    """Write one picture per cue and return where each is."""
    folder = Path(folder)
    order = sorted(range(len(cues)), key=lambda n: picture_time(cues[n]))
    times = folder / 'times.txt'
    times.write_text(''.join('%.3f\n' % picture_time(cues[n]) for n in order))
    done = subprocess.run([str(program), str(sup), '--pictures', str(folder), str(times)], check=True, capture_output=True, text=True,
                          timeout=helper_timeout(sup, len(cues)))
    found = {}
    for line in done.stdout.splitlines():
        number, _, _, _, width, height = line.split('\t')
        found[int(number)] = {'width': int(width), 'height': int(height)}
    out = [None] * len(cues)
    for place, n in enumerate(order):
        if place in found:
            out[n] = dict(found[place], file='%05d.bmp' % place)
    return out


# Pick the line of the OCR result that belongs to a cue (the one overlapping the cue's rows the most) and express its words in
# the picture's pixel columns. Input: cue, picture (from render_pictures), result (one JSON line of pgs_ocr, run with
# PGS_OCR_WORDS=1, as a dict, or None). Output: a dict {text, confidence, words [{text, x0, x1}]} or None.
def line_for_cue(cue, picture, result):
    """Return the OCR line for the cue, in pixel columns of the picture."""
    if not picture or not result or not result.get('lines'):
        return None
    width, height = picture['width'], picture['height']
    top, bottom = cue['band']
    best, best_overlap = None, 0
    for line in result['lines']:
        a, b = line['y'] * height, (line['y'] + line['h']) * height
        overlap = min(b, bottom) - max(a, top)
        if overlap > best_overlap:
            best, best_overlap = line, overlap
    if not best:
        return None
    words = [{'text': w['text'], 'x0': w['x0'] * width, 'x1': w['x1'] * width} for w in best.get('words', [])]
    return {'text': best.get('corrected_text', best['text']), 'confidence': best.get('confidence', 0), 'words': words}
