# Write a subtitle-only MP4 or MOV holding one 3GPP timed-text (tx3g) track with colour, bold, italic and underline (D-447, D-449).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Platform-neutral MP4 writer following 3GPP TS 26.245 (timed text) and ISO/IEC 14496-12: ftyp, mdat and one moov/trak whose
handler type is 'sbtl' and whose sample entry is 'tx3g'. A tool such as ffmpeg then copies the track into a real output
(`-c copy`; for MOV also `-tag:s tx3g`).

A sample is: a two-byte text length, the UTF-8 text, a 'styl' box (one record per run: first character, end character, font
number, face flags, size, RGBA) and, when the cue has a position, a 'tbox' box (the text box of that sample). Gaps between samples
(and the time before the first) are empty samples. One track cannot show two samples at once, so cues that overlap in time are
stacked into one sample, top first. LIMITS: Apple's AVFoundation was measured to ignore 'tbox' (it delivers every sample centred
at the bottom), and its bold flag shows on every run; colour and underline arrive exactly. Positions are therefore only a hint."""
import struct
from pathlib import Path

from . import model

# Face flags of a style record.
BOLD, ITALIC, UNDERLINE = 1, 2, 4
# The media clock: 90 000 ticks a second.
TIMESCALE = 90000


# One MP4 box. Input: name (4 letters), body (bytes). Output: bytes.
def box(name, body=b''):
    """Return the bytes of a box."""
    return struct.pack('>I4s', 8 + len(body), name.encode('ascii')) + body


# A full box (version and flags first).
def full_box(name, body=b'', version=0, flags=0):
    """Return the bytes of a full box."""
    return box(name, struct.pack('>I', (version << 24) | flags) + body)


# The text and style records of a list of fixed (no timed changes) cues stacked into one sample.
# A font size as one byte (the tx3g style record holds 0 to 255): anything larger or smaller is clamped, never an error.
def clamp_size(value):
    """Return the size limited to 1 to 255."""
    return max(1, min(255, int(round(value))))


# A position or picture size as a signed 16-bit number (the tx3g text box holds -32768 to 32767).
def clamp16(value):
    """Return the value limited to 0 to 32767."""
    return max(0, min(32767, int(value)))


# Input: cues (model.Cue list, already cut at colour changes), size (default font size). Output: (text, runs) where runs are
# (first character, end character, face flags, size, (r, g, b, a)) tuples and positions count characters.
def stack(cues, size):
    """Join cues into one text with style runs, top cue first."""
    text, runs = '', []
    for n, cue in enumerate(sorted(cues, key=lambda c: c.position.y if c.position else 0)):
        if n:
            text += '\n'
        for run in cue.runs:
            face = (BOLD if run.bold else 0) | (ITALIC if run.italic else 0) | (UNDERLINE if run.underline else 0)
            if run.colour is not None or face:
                runs.append((len(text), len(text) + len(run.text), face, clamp_size(cue.font_size or size), tuple(max(0, min(255, int(c))) for c in (run.colour or (255, 255, 255, 255)))))
            text += run.text
    return text, runs


# The samples of a document: [{'start', 'end', 'text', 'runs', 'box'}], non-overlapping, in time order, one for every interval where
# anything on screen changes. box is (top, left, bottom, right) pixels of the top cue's position or None.
def samples(doc):
    """Return the samples (times in seconds) before they are packed into bytes."""
    size = clamp_size(model.size_of(doc, model.Cue(0, 0, [])))
    pieces = [(a, b, cue) for original in doc.cues for a, b, cue in model.slices(original)]
    times = sorted({t for a, b, _ in pieces for t in (a, b)})
    out = []
    for a, b in zip(times, times[1:]):
        active = [cue for s, e, cue in pieces if s <= a + 1e-6 and a < e - 1e-6]
        if not active:
            continue
        text, runs = stack(active, size)
        place = min((c.position for c in active if c.position), key=lambda p: p.y, default=None)
        rect = None
        if place:
            top = round(place.y * doc.height)
            rect = (clamp16(top), 0, clamp16(min(doc.height, top + 2 * size)), clamp16(doc.width))
        out.append({'start': a, 'end': b, 'text': text, 'runs': runs, 'box': rect})
    return out


# The bytes of one sample. Input: text, runs (see stack), box_rect (top, left, bottom, right) or None.
def build_sample(text, runs=(), box_rect=None):
    """Return the payload of one tx3g sample (the two-byte empty sample for empty text)."""
    data = text.encode('utf-8')
    if len(data) > 65535:
        raise ValueError('a timed-text sample can hold at most 65535 bytes of text')
    out = struct.pack('>H', len(data)) + data
    if runs and text:
        out += box('styl', struct.pack('>H', len(runs)) + b''.join(struct.pack('>HHHBB4B', min(first, 65535), min(end, 65535), 1, face, clamp_size(size), *rgba)
                                                                   for first, end, face, size, rgba in runs))
    if box_rect and text:
        out += box('tbox', struct.pack('>hhhh', *box_rect))
    return out


# The 'tx3g' sample entry: the track's default look (justification, text box, first style, font table).
def sample_entry(width, height, size, rgba, font='Serif', horizontal=1, vertical=-1):
    """Return the tx3g sample entry box."""
    name = font.encode('utf-8')
    body = b'\0' * 6 + struct.pack('>H', 1) + struct.pack('>I', 0) + struct.pack('>bb', horizontal, vertical) + bytes(4)
    body += struct.pack('>hhhh', 0, 0, clamp16(height), clamp16(width)) + struct.pack('>HHHBB4B', 0, 0, 1, 0, clamp_size(size), *rgba)
    return box('tx3g', body + box('ftab', struct.pack('>H', 1) + struct.pack('>HB', 1, len(name)) + name))


# The three-letter language code packed into 15 bits ('und' when it is not three letters).
def pack_language(code):
    """Return the packed language number."""
    code = code if len(code) == 3 and code.isalpha() else 'und'
    return sum((ord(c) - 0x60) << shift for c, shift in zip(code.lower(), (10, 5, 0)))


# Write the file; .mov gives a QuickTime brand, anything else an MP4 brand. Input: path, doc (model.Document).
# Output: the number of samples written including empty gap samples. Raises ValueError when there is nothing to write.
def write_mp4(path, doc):
    """Write a subtitle-only MP4 or MOV with one tx3g track."""
    size = clamp_size(model.size_of(doc, model.Cue(0, 0, [])))
    items, cursor = [], 0
    for s in samples(doc):
        start, end = round(s['start'] * TIMESCALE), round(s['end'] * TIMESCALE)
        if end <= start:
            continue
        if start > cursor:
            items.append((start - cursor, build_sample('')))
        items.append((end - start, build_sample(s['text'], s['runs'], s['box'])))
        cursor = end
    if not items:
        raise ValueError('there are no cues to write')
    brand = b'qt  ' if str(path).lower().endswith('.mov') else b'mp42'
    ftyp = box('ftyp', brand + struct.pack('>I', 0) + (b'qt  ' if brand == b'qt  ' else b'isom' + b'mp42'))
    mdat = box('mdat', b''.join(p for _, p in items))
    duration = sum(d for d, _ in items)
    runs = []
    for d, _ in items:
        if runs and runs[-1][1] == d:
            runs[-1][0] += 1
        else:
            runs.append([1, d])
    stts = full_box('stts', struct.pack('>I', len(runs)) + b''.join(struct.pack('>II', n, d) for n, d in runs))
    stsc = full_box('stsc', struct.pack('>IIII', 1, 1, len(items), 1))
    stsz = full_box('stsz', struct.pack('>II', 0, len(items)) + b''.join(struct.pack('>I', len(p)) for _, p in items))
    stco = full_box('stco', struct.pack('>II', 1, len(ftyp) + 8))
    stsd = full_box('stsd', struct.pack('>I', 1) + sample_entry(doc.width, doc.height, size, tuple(doc.default_colour), doc.font))
    stbl = box('stbl', stsd + stts + stsc + stsz + stco)
    dinf = box('dinf', full_box('dref', struct.pack('>I', 1) + full_box('url ', b'', 0, 1)))
    minf = box('minf', full_box('nmhd') + dinf + stbl)
    mdhd = full_box('mdhd', struct.pack('>IIIIHH', 0, 0, TIMESCALE, duration, pack_language(doc.language), 0))
    hdlr = full_box('hdlr', struct.pack('>I4s12s', 0, b'sbtl', b'') + b'SubtitleHandler\0')
    matrix = struct.pack('>9I', 0x10000, 0, 0, 0, 0x10000, 0, 0, 0, 0x40000000)
    tkhd = full_box('tkhd', struct.pack('>IIIII8sHHHH', 0, 0, 1, 0, round(duration * 1000 / TIMESCALE), b'', 0, 0, 0, 0) + matrix + bytes(8), 0, 3)
    trak = box('trak', tkhd + box('mdia', mdhd + hdlr + minf))
    mvhd = full_box('mvhd', struct.pack('>IIII', 0, 0, 1000, round(duration * 1000 / TIMESCALE)) + struct.pack('>IH', 0x10000, 0x100)
                    + bytes(10) + matrix + bytes(24) + struct.pack('>I', 2))
    Path(path).write_bytes(ftyp + mdat + box('moov', mvhd + trak))
    return len(items)
