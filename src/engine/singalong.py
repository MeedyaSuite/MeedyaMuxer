# Turn an animated sing-along PGS subtitle track into clean sing-along text that keeps the disc colours and every colour swap.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Sing-along text from animated PGS (D-445, D-446, D-447, issue #598).

How it fits: remux_helper.py asks `detect()` whether a bitmap subtitle track is a sing-along track. Only then does it call the
rest. The pixel work is done by pgs_states.c (compiled by `compile_reader`), the text reading by pgs_ocr.swift (one Apple Vision
call per lyric line, never per picture) and the model is written out as ASS (MKV), WebVTT, TTML and, only when the user chose
SRT, per-state SRT. MP4 and MOV get 3GPP timed text (tx3g) with a colour run per word, written by Tx3gWriter.swift from
`tx3g_samples()`. Everything here is plain Python 3 with no Apple calls, so another platform can reuse it.

The words and swap times come from the real pixel colours of the pictures, never from OCR tags. A line whose colours cannot be
recovered with confidence is listed in the model's review list and keeps its bitmap original (the .sup sidecar); nothing is
dropped silently."""
import json
import re
import subprocess
from pathlib import Path
from xml.sax.saxutils import escape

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


# Compile pgs_states.c into a program. Input: source (the .c file), program (where to put it). Output: the program path.
# Raises subprocess.CalledProcessError when clang fails. Side effects: runs clang.
def compile_reader(source, program):
    """Compile the pixel reader with clang (plain C, no libraries beyond the maths library)."""
    subprocess.run(['/usr/bin/xcrun', 'clang', '-O2', str(source), '-o', str(program), '-lm'], check=True, capture_output=True)
    return Path(program)


# Run the pixel reader on a .sup file. Input: program (compiled reader), sup (path). Output: the reader's JSON as a dict.
# Raises subprocess.CalledProcessError on a file problem. Side effects: runs the program.
def read_states(program, sup):
    """Return the pixel reader's result for a PGS file."""
    done = subprocess.run([str(program), str(sup)], check=True, capture_output=True, text=True)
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


# Does a word's path pass unsung, then current, then sung (in that order, other states allowed between)?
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


# Decide whether a pixel-reader result describes a sing-along track. A normal subtitle track must NOT pass; when unsure the
# answer is no. Input: states (read_states result). Output: (True or False, dict of the measured numbers and the reason).
def detect(states):
    """Return (is_singalong, measurements)."""
    stats = states.get('stats', {})
    cues = states.get('cues', [])
    long_cues = [c for c in cues if c['end'] - c['start'] >= 0.5 and len(c['words']) >= 2]
    progression_cues = 0
    progression_words = 0
    for cue in long_cues:
        count = sum(1 for w in cue['words'] if has_progression(state_path(w['hist'])))
        progression_words += count
        if count >= 2:
            progression_cues += 1
    consecutive = stats.get('consecutive', 0)
    fast_share = stats.get('fast', 0) / consecutive if consecutive else 0.0
    numbers = {'colour_groups_differ': not states.get('degenerate', True), 'multiword_cues': len(long_cues),
               'cues_with_a_sweep': progression_cues, 'words_with_a_sweep': progression_words,
               'fast_redraw_share': round(fast_share, 3), 'palette_updates': stats.get('palette_only', 0),
               'palette_colour_changes': stats.get('palette_colour_changes', 0)}
    if states.get('degenerate', True):
        return False, dict(numbers, reason='the colours of the lettering do not differ, so there is no sweep')
    if len(long_cues) < MIN_MULTIWORD_CUES:
        return False, dict(numbers, reason='too few lines with two or more words')
    if progression_words < MIN_PROGRESSION_WORDS or progression_cues < MIN_MULTIWORD_CUES:
        return False, dict(numbers, reason='too few words go from unsung to being sung to sung')
    if progression_cues < MIN_PROGRESSION_SHARE * len(long_cues):
        return False, dict(numbers, reason='most lines show no sweep')
    if fast_share < MIN_FAST_SHARE:
        return False, dict(numbers, reason='the pictures are not redrawn often enough to be an animation')
    return True, dict(numbers, reason='words go from unsung to being sung to sung across many lines, redrawn many times a second')


# Format full-range RGB as #RRGGBB.
def hex_rgb(rgb):
    """Return the colour as an upper-case #RRGGBB string."""
    return '#%02X%02X%02X' % tuple(rgb)


# The state colours as the disc has them, or brightened. Brightening multiplies the brightness (the largest of red, green and
# blue) of every state by one factor chosen so the brightest state reaches 95 percent. Hue and saturation do not change, so
# the three states stay as different from each other as on the disc.
# Input: groups (the reader's groups list), brighten (bool). Output: dict state name -> (r, g, b).
def state_colours(groups, brighten=False):
    """Return the colour of each state."""
    colours = {g['state']: tuple(g['rgb']) for g in groups}
    if not brighten:
        return colours
    top = max(max(c) for c in colours.values())
    factor = max(1.0, 0.95 * 255 / top) if top else 1.0
    return {name: tuple(min(255, round(v * factor)) for v in c) for name, c in colours.items()}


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


# Put the OCR result for one line against the pixel word boxes. Input: cue (from clean_cues), line (None, or a dict with text,
# confidence and words [{text, x0, x1}] in the picture's pixel columns, the same columns as the cue's word boxes).
# Output: (list of word texts or None, list of reasons the colours were not recovered).
def match_words(cue, line):
    """Give each pixel word the text of the OCR word that overlaps it most, and say why it could not."""
    reasons = []
    if line is None:
        return None, ['the picture could not be read as text']
    if line.get('confidence', 0) < MIN_CONFIDENCE:
        reasons.append('the text reading was not confident (%.2f)' % line.get('confidence', 0))
    ocr_words = line.get('words', [])
    if len(ocr_words) != len(cue['words']):
        reasons.append('the text has %d words but the pixels show %d' % (len(ocr_words), len(cue['words'])))
        return None, reasons
    texts, used = [], []
    for word in cue['words']:
        # The OCR word whose columns overlap this pixel word most.
        index = max(range(len(ocr_words)), key=lambda n: min(ocr_words[n]['x1'], word['box'][1]) - max(ocr_words[n]['x0'], word['box'][0]))
        used.append(index)
        texts.append(ocr_words[index]['text'])
    if len(set(used)) != len(used):
        # Two pixel words claimed the same text word: the pairing is wrong.
        reasons.append('the words could not be matched one to one')
    return texts, reasons


# Build the sing-along model. Input: states (reader result), ocr (list parallel to clean_cues(states): a line dict or None for
# each cue; see match_words), brighten (bool), source (the .sup file name, for the notes), language (track language or None).
# Output: the model dict: colours, cues (each with words and swaps), review (cues whose colours were not recovered), notes.
def build_model(states, ocr, brighten=False, source=None, language=None):
    """Return the data model every writer reads."""
    cues = clean_cues(states)
    colours = state_colours(states['groups'], brighten)
    disc = state_colours(states['groups'], False)
    model_cues, review = [], []
    for number, (cue, line) in enumerate(zip(cues, ocr)):
        texts, reasons = match_words(cue, line)
        if any(not w['swaps'] for w in cue['words']):
            reasons.append('a word had no readable colour')
        recovered = texts is not None and not reasons
        text = ' '.join(texts) if texts else (line or {}).get('text', '')
        words = []
        for k, word in enumerate(cue['words']):
            swaps = [{'t': round(t, 3), 'state': STATES[s], 'rgb': hex_rgb(colours[STATES[s]])} for t, s in word['swaps']]
            words.append({'text': texts[k] if texts else None, 'box': word['box'], 'swaps': swaps})
        entry = {'id': number, 'start': round(cue['start'], 3), 'end': round(cue['end'], 3), 'x': cue['x'], 'y': cue['y'],
                 'band': cue['band'], 'text': text, 'ocr_confidence': (line or {}).get('confidence'),
                 'status': 'ok' if recovered else 'colours not recovered', 'reasons': reasons, 'words': words}
        model_cues.append(entry)
        if not recovered:
            review.append({'id': number, 'start': entry['start'], 'end': entry['end'], 'text': text, 'reasons': reasons})
    notes = ['The disc colours are used exactly as they are on the disc%s.' % (' (brightened, keeping each colour and its difference from the others)' if brighten else ''),
             'Lost in every text form (the bitmap original keeps them): ' + ', '.join(LOSSES) + '.']
    if review:
        notes.append('%d lines are marked "colours not recovered": their text is kept in one colour and the picture original is the exact copy.' % len(review))
    return {'version': 1, 'source': source, 'language': language, 'canvas': states.get('canvas', [1920, 1080]),
            'colours': {name: hex_rgb(rgb) for name, rgb in colours.items()},
            'disc_colours': {name: hex_rgb(rgb) for name, rgb in disc.items()}, 'brightened': bool(brighten),
            'cues': model_cues, 'review': review, 'notes': notes}


# The state a word is in at a time (the last swap at or before it; the first state before its first swap).
def state_at(word, t):
    """Return the swap dict in force for the word at time t."""
    current = word['swaps'][0]
    for swap in word['swaps']:
        if swap['t'] <= t + 1e-6:
            current = swap
    return current


# Where a cue sits, in pixels on the picture: centre of its words and top of its band.
def cue_position(cue):
    """Return (centre x, top y) on the full picture."""
    xs = [w['box'] for w in cue['words']]
    return cue['x'] + (min(b[0] for b in xs) + max(b[1] for b in xs)) / 2, cue['y'] + cue['band'][0]


# The colour a not-recovered line is drawn in: the unsung colour, one colour for the whole line.
def plain_colour(model):
    """Return the unsung colour."""
    return model['colours']['unsung']


# The cues that carry text (a line that was never read has no text and cannot be shown).
def shown_cues(model):
    """Return the cues that have text."""
    return [c for c in model['cues'] if c['text']]


# The word texts of a cue; a line whose words could not be matched is one piece of text.
def word_texts(cue):
    """Return the list of word texts, or the whole text as one item."""
    if all(w['text'] is not None for w in cue['words']):
        return [w['text'] for w in cue['words']]
    return [cue['text']]


# The colour changes of one cue as (time, state) boundaries inside it, sorted, including the cue's own start and end.
def boundaries(cue):
    """Return the sorted times where anything about the cue changes."""
    times = {cue['start'], cue['end']}
    if cue['status'] == 'ok':
        for word in cue['words']:
            times.update(s['t'] for s in word['swaps'] if cue['start'] <= s['t'] < cue['end'])
    return sorted(times)


# ASS colour text for a #RRGGBB colour (ASS stores blue, green, red).
def ass_colour(hex_colour):
    """Return &HBBGGRR&."""
    r, g, b = hex_colour[1:3], hex_colour[3:5], hex_colour[5:7]
    return '&H%s%s%s&' % (b, g, r)


# The colour as a style line wants it: &H00BBGGRR (no closing &).
def ass_style_colour(hex_colour):
    """Return &H00BBGGRR."""
    return '&H00' + ass_colour(hex_colour)[2:-1]


# An ASS time (h:mm:ss.cc).
def ass_time(t):
    """Return the time in ASS form, rounded to a hundredth of a second."""
    cs = round(t * 100)
    return '%d:%02d:%02d.%02d' % (cs // 360000, cs // 6000 % 60, cs // 100 % 60, cs % 100)


# ASS text for MKV: one event per lyric line; each word has its first colour and a timed colour change for every swap. The \k
# karaoke tags are not used because they can only show two colours.
# Input: model. Output: the file text.
def write_ass(model):
    """Return the .ass file text."""
    width, height = model['canvas']
    unsung = model['colours']['unsung']
    lines = ['[Script Info]', 'ScriptType: v4.00+', 'PlayResX: %d' % width, 'PlayResY: %d' % height, 'WrapStyle: 2', '',
             '[V4+ Styles]',
             'Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, '
             'Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, '
             'MarginV, Encoding',
             'Style: Sing,Georgia,%d,%s,&H000000FF,&H00000000,&H64000000,0,0,0,0,100,100,0,0,1,2,1,8,0,0,0,1'
             % (round(height / 24), ass_style_colour(unsung)), '', '[Events]',
             'Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text']
    for cue in shown_cues(model):
        start = round(cue['start'] * 100) / 100
        cx, top = cue_position(cue)
        size = round((cue['band'][1] - cue['band'][0]) * 1.05)
        parts = []
        if cue['status'] == 'ok':
            for word in cue['words']:
                first = word['swaps'][0]
                tags = '\\c%s' % ass_colour(first['rgb'])
                for swap in word['swaps'][1:]:
                    ms = round((swap['t'] - start) * 1000)
                    tags += '\\t(%d,%d,\\c%s)' % (ms, ms + 1, ass_colour(swap['rgb']))
                parts.append('{%s}%s' % (tags, escape_ass(word['text'])))
            text = ' '.join(parts)
        else:
            text = '{\\c%s}%s' % (ass_colour(plain_colour(model)), escape_ass(cue['text']))
        lines.append('Dialogue: 0,%s,%s,Sing,,0,0,0,,{\\an8\\pos(%d,%d)\\fs%d}%s' % (ass_time(cue['start']), ass_time(cue['end']), cx, top, size, text))
    return '\n'.join(lines) + '\n'


# Make text safe inside an ASS event: braces start override tags and a backslash starts one.
def escape_ass(text):
    """Return the text with { } and backslashes replaced by lookalike-free safe forms."""
    return text.replace('\\', '/').replace('{', '(').replace('}', ')')


# A WebVTT time (hh:mm:ss.mmm).
def vtt_time(t):
    """Return the time in WebVTT form."""
    ms = round(t * 1000)
    return '%02d:%02d:%02d.%03d' % (ms // 3600000, ms // 60000 % 60, ms // 1000 % 60, ms % 1000)


# WebVTT sidecar: one cue per line per state interval, each word in a colour class, so all three colours are exact.
# Input: model. Output: the file text.
def write_vtt(model):
    """Return the .vtt file text."""
    width, height = model['canvas']
    out = ['WEBVTT', '', 'STYLE'] + ['::cue(.%s) { color: %s; }' % (name, model['colours'][name]) for name in STATES] + ['']
    for cue in shown_cues(model):
        cx, top = cue_position(cue)
        place = 'line:%.1f%% position:%.1f%% align:center' % (top / height * 100, cx / width * 100)
        times = boundaries(cue)
        for a, b in zip(times, times[1:]):
            if cue['status'] == 'ok':
                text = ' '.join('<c.%s>%s</c>' % (state_at(w, a)['state'], escape(w['text'])) for w in cue['words'])
            else:
                text = '<c.unsung>%s</c>' % escape(cue['text'])
            out += ['%s --> %s %s' % (vtt_time(a), vtt_time(b), place), text, '']
    return '\n'.join(out)


# A TTML clock time in seconds.
def ttml_time(t):
    """Return seconds with three decimals and an s."""
    return '%.3fs' % t


# TTML sidecar: one paragraph per lyric line; each word is a span whose colour changes at the exact times of its swaps.
# Input: model. Output: the file text.
def write_ttml(model):
    """Return the .ttml file text."""
    width, height = model['canvas']
    regions, paragraphs = {}, []
    for cue in shown_cues(model):
        cx, top = cue_position(cue)
        key = (round(cx / width * 100), round(top / height * 100))
        name = regions.setdefault(key, 'r%d' % (len(regions) + 1))
        if cue['status'] == 'ok':
            spans = []
            for word in cue['words']:
                first = word['swaps'][0]
                sets = ''.join('<set begin="%s" end="%s" tts:color="%s"/>' % (ttml_time(s['t'] - cue['start']), ttml_time(cue['end'] - cue['start']), s['rgb'])
                               for s in word['swaps'][1:])
                spans.append('<span tts:color="%s">%s%s</span>' % (first['rgb'], sets, escape(word['text'])))
            body = ' '.join(spans)
        else:
            body = '<span tts:color="%s">%s</span>' % (plain_colour(model), escape(cue['text']))
        paragraphs.append('<p region="%s" begin="%s" end="%s">%s</p>' % (name, ttml_time(cue['start']), ttml_time(cue['end']), body))
    layout = ''.join('<region xml:id="%s" tts:origin="%d%% %d%%" tts:extent="60%% 12%%" tts:textAlign="center"/>'
                     % (name, max(0, min(40, x - 30)), min(88, y)) for (x, y), name in regions.items())
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<tt xmlns="http://www.w3.org/ns/ttml" xmlns:tts="http://www.w3.org/ns/ttml#styling" '
            'xml:lang="%s">\n<head><layout>%s</layout></head>\n<body><div>\n%s\n</div></body></tt>\n'
            % (model.get('language') or 'und', layout, '\n'.join(paragraphs)))


# An SRT time (hh:mm:ss,mmm).
def srt_time(t):
    """Return the time in SRT form."""
    return vtt_time(t).replace('.', ',')


# SRT, only when the user chose SRT: SRT cannot change colour inside a cue, so each state interval of a line is its own cue
# with a <font color> on every word. Input: model. Output: the file text.
def write_srt(model):
    """Return the .srt file text (one cue per state interval)."""
    out, n = [], 0
    for cue in sorted(shown_cues(model), key=lambda c: (c['start'], c['band'][0])):
        times = boundaries(cue)
        for a, b in zip(times, times[1:]):
            if cue['status'] == 'ok':
                text = ' '.join('<font color="%s">%s</font>' % (state_at(w, a)['rgb'], escape(w['text'])) for w in cue['words'])
            else:
                text = '<font color="%s">%s</font>' % (plain_colour(model), escape(cue['text']))
            n += 1
            out += [str(n), '%s --> %s' % (srt_time(a), srt_time(b)), text, '']
    return '\n'.join(out)


# The sample list for the 3GPP timed text writer: for every interval where anything on screen changes, the text of all lines
# showing then (top line first, one per row) and a colour run [first character, last character + 1, r, g, b] for every word.
# Input: model. Output: a list of dicts {start, end, text, styles}.
def tx3g_samples(model):
    """Return the samples Tx3gWriter.swift writes."""
    cues = shown_cues(model)
    times = sorted({t for c in cues for t in boundaries(c)})
    samples = []
    for a, b in zip(times, times[1:]):
        visible = sorted([c for c in cues if c['start'] <= a + 1e-6 and a < c['end'] - 1e-6], key=lambda c: c['band'][0] + c['y'])
        if not visible:
            continue
        text, styles = '', []
        for n, cue in enumerate(visible):
            if n:
                text += '\n'
            if cue['status'] == 'ok':
                for k, word in enumerate(cue['words']):
                    if k:
                        text += ' '
                    rgb = state_at(word, a)['rgb']
                    styles.append([len(text), len(text) + len(word['text']), int(rgb[1:3], 16), int(rgb[3:5], 16), int(rgb[5:7], 16)])
                    text += word['text']
            else:
                rgb = plain_colour(model)
                styles.append([len(text), len(text) + len(cue['text']), int(rgb[1:3], 16), int(rgb[3:5], 16), int(rgb[5:7], 16)])
                text += cue['text']
        samples.append({'start': round(a, 3), 'end': round(b, 3), 'text': text, 'styles': styles})
    return samples


# The plain-English notes written beside the output (and shown in the review): which files hold what, what is lost.
# Input: model, formats (list of the file names written). Output: the text.
def notes_text(model, formats):
    """Return the notes file text."""
    lines = ['Sing-along text made from a picture subtitle track (the colours are the real colours of the disc).', '']
    lines += model['notes']
    lines += ['', 'Files: ' + ', '.join(formats), 'The original picture subtitles (.sup) are kept beside them: they are the exact copy.']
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
    done = subprocess.run([str(program), str(sup), '--pictures', str(folder), str(times)], check=True, capture_output=True, text=True)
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
