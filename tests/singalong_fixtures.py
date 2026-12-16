# Make synthetic sing-along and ordinary PGS subtitle tracks for the tests (D-447, #598). No real disc data is used.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""A sing-along track is drawn here the way the real one is: each lyric line is a row of solid word blocks, the picture is
redrawn many times a second, and each word goes from unsung grey to being-sung pale gold to sung gold as the sweep reaches it.
The blocks stand in for letters (the finder only looks at coloured pixels, never at the shape of letters)."""
import struct

# The three disc colours of the fixture (full-range RGB). They match the measured colours of the real track on purpose.
UNSUNG, CURRENT, SUNG = (139, 138, 131), (146, 143, 119), (140, 135, 88)
# Dark outline colour (below the brightness cut-off, so it never counts as lettering).
OUTLINE = (30, 25, 10)


# Convert full-range RGB to the limited-range BT.709 (Y, Cr, Cb) bytes that PGS palettes hold.
# Input: an (r, g, b) tuple. Output: (y, cr, cb) integers.
def rgb_to_ycc(rgb):
    """Return the Y, Cr, Cb bytes of a colour."""
    r, g, b = rgb
    y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    cb = (b - y) / 1.8556
    cr = (r - y) / 1.5748
    return (round(16 + 219 * y / 255), round(128 + 224 * cr / 255), round(128 + 224 * cb / 255))


# One PGS segment: 'PG', the time (90 kHz ticks), a decoding time of 0, the kind and the size, then the payload.
def segment(pts, kind, payload):
    """Return the bytes of one segment."""
    return b'PG' + struct.pack('>IIBH', pts, 0, kind, len(payload)) + payload


# Run-length encode rows of palette indexes the way PGS does. Input: rows (a list of bytes-like rows). Output: bytes.
def rle(rows):
    """Return the run-length coded picture data."""
    out = bytearray()
    for row in rows:
        x = 0
        while x < len(row):
            colour, n = row[x], 1
            while x + n < len(row) and row[x + n] == colour:
                n += 1
            x += n
            while n:
                step = min(n, 16383)
                if colour and step == 1:
                    out.append(colour)
                elif colour == 0:
                    out += bytes([0, 0x40 | (step >> 8), step & 255]) if step > 63 else bytes([0, step])
                else:
                    out += bytes([0, 0xC0 | (step >> 8), step & 255, colour]) if step > 63 else bytes([0, 0x80 | step, colour])
                n -= step
        out += bytes([0, 0])
    return bytes(out)


# The palette entries of the fixture. Index 1 unsung, 2 current, 3 sung, 4 outline. alpha scales every visible entry (fades).
def palette_body(alpha=255, palette_id=0, swap=None):
    """Return the body of a palette segment; swap maps an index to a replacement RGB (a palette-only colour change)."""
    colours = {1: UNSUNG, 2: CURRENT, 3: SUNG, 4: OUTLINE}
    colours.update(swap or {})
    body = bytes([palette_id, 0])
    for index, rgb in colours.items():
        body += bytes([index, *rgb_to_ycc(rgb), alpha])
    return body


# One display set that draws a picture: composition, palette, picture and end segments.
# Input: pts (ticks), rows (picture rows of palette indexes), x and y (where it sits), alpha, state (0x80 epoch start, 0 normal).
def picture_set(pts, rows, x=0, y=800, alpha=255, state=0x80, number=0, palette_id=0):
    """Return the bytes of a display set holding a new picture."""
    h, w = len(rows), len(rows[0])
    pcs = struct.pack('>HHBHBBBB', 1920, 1080, 0x10, number, state, 0, palette_id, 1) + struct.pack('>HBBHH', 0, 0, 0, x, y)
    ods = struct.pack('>HBB', 0, 0, 0xC0) + struct.pack('>I', len(rle(rows)) + 4)[1:] + struct.pack('>HH', w, h) + rle(rows)
    return (segment(pts, 0x16, pcs) + segment(pts, 0x14, palette_body(alpha, palette_id)) + segment(pts, 0x15, ods)
            + segment(pts, 0x80, b''))


# A display set that only changes the palette (a fade step or a colour swap); the picture stays as drawn before.
def palette_set(pts, alpha=255, swap=None, number=0, palette_id=0, x=0, y=800):
    """Return the bytes of a palette-only display set."""
    pcs = struct.pack('>HHBHBBBB', 1920, 1080, 0x10, number, 0, 1, palette_id, 1) + struct.pack('>HBBHH', 0, 0, 0, x, y)
    return segment(pts, 0x16, pcs) + segment(pts, 0x14, palette_body(alpha, palette_id, swap)) + segment(pts, 0x80, b'')


# A display set that clears the screen.
def empty_set(pts, number=0):
    """Return the bytes of an empty display set."""
    pcs = struct.pack('>HHBHBBBB', 1920, 1080, 0x10, number, 0, 0, 0, 0)
    return segment(pts, 0x16, pcs) + segment(pts, 0x80, b'')


# The rows of a picture of one lyric line. words is a list of (width, index) pairs, one per word, drawn left to right with
# gaps of 24 pixels; height is the lettering height. Output: rows of palette indexes, 60 pixels high with an outline border.
def line_rows(words, height=44, gap=24, margin=20):
    """Return the picture rows of a line of word blocks, each filled with the given palette index."""
    width = margin * 2 + sum(w for w, _ in words) + gap * (len(words) - 1)
    rows = [bytearray(width) for _ in range(height + 2 * 8)]
    x = margin
    for w, index in words:
        for y in range(8, 8 + height):
            rows[y][x:x + w] = bytes([index]) * w
        x += w + gap
    return [bytes(r) for r in rows]


# Build a sing-along track. lines is a list of dicts: start (seconds), widths (word widths), step (seconds each word takes).
# The track redraws the picture every 1/12 s while a line is shown, fades in with palette-only sets and out the same way.
# Output: (bytes of the .sup, list of dicts with each line's expected word times: 'current' and 'sung' seconds per word).
def sing_along_track(lines, offset=100.0, redraw=1 / 12, fade_steps=3):
    """Return a synthetic sing-along .sup and the swap times it was built with."""
    out = bytearray()
    expected = []
    number = 0
    for line in lines:
        widths, step, start = line['widths'], line['step'], line['start']
        total = len(widths) * step + line.get('tail', 0.6)
        times = []
        for k in range(len(widths)):
            times.append({'current': round(start + 0.4 + k * step, 3), 'sung': round(start + 0.4 + (k + 1) * step, 3)})
        expected.append({'start': start, 'words': times, 'end': start + 0.4 + total})
        # Fade in with the first picture, then redraw until the line ends.
        t = start
        first = True
        end = start + 0.4 + total
        while t < end - 1e-9:
            states = []
            for k, w in enumerate(widths):
                if t >= times[k]['sung'] - 1e-9:
                    states.append((w, 3))
                elif t >= times[k]['current'] - 1e-9:
                    states.append((w, 2))
                else:
                    states.append((w, 1))
            number += 1
            pts = round((offset + t) * 90000)
            out += picture_set(pts, line_rows(states), x=400, y=800, state=0x80 if first else 0, number=number, alpha=60 if first else 255)
            if first:
                for j in range(fade_steps):
                    number += 1
                    out += palette_set(round((offset + t + 0.01 * (j + 1)) * 90000), alpha=60 + 65 * (j + 1) if j < 3 else 255, number=number, x=400)
            first = False
            t += redraw
        number += 1
        out += empty_set(round((offset + end) * 90000), number)
    return bytes(out), expected


# Build an ordinary subtitle track: one picture per line of plain text blocks in one colour (index 1), shown for 2 seconds.
# speakers=True draws alternate lines in a second colour (sung colour used as a speaker colour) to mimic DVB speaker colours.
def ordinary_track(count=20, speakers=False, offset=100.0):
    """Return the bytes of a plain subtitle track with count lines, none of which is a sweep."""
    out = bytearray()
    for n in range(count):
        t = 1 + n * 3.0
        index = 3 if speakers and n % 2 else 1
        rows = line_rows([(120, index), (200, index), (90, index), (160, index)])
        out += picture_set(round((offset + t) * 90000), rows, x=400, y=800, number=2 * n + 1)
        out += empty_set(round((offset + t + 2.0) * 90000), 2 * n + 2)
    return bytes(out)


# An ordinary track whose lines are drawn in the three disc colours, one colour per whole line (not a sweep): the three colours are
# found, so the reader's second pass runs, yet no word ever steps from one colour to the next, so it must not count as sing-along.
def ordinary_three_colour_track(count=12, offset=100.0):
    """Return the bytes of a plain track with whole lines in index 1, 2 or 3 in turn."""
    out = bytearray()
    for n in range(count):
        t = 1 + n * 3.0
        index = 1 + n % 3
        rows = line_rows([(120, index), (200, index), (90, index), (160, index)])
        out += picture_set(round((offset + t) * 90000), rows, x=400, y=800, number=2 * n + 1)
        out += empty_set(round((offset + t + 2.0) * 90000), 2 * n + 2)
    return bytes(out)


# A damaged file: one picture whose run-length data is endless coloured runs with no end of line (about 520 KB), enough to push an
# unchecked column counter past the largest whole number (D-452). Generated here; no real disc data.
def damaged_runs_track():
    """Return the bytes of a track with one picture of endless long runs, split over continuation segments."""
    run = bytes([0, 0xFF, 0xFF, 1])  # long run with a colour: 16383 pixels
    data = run * (2 ** 31 // 16383 + 2000)
    w, h = 100, 10
    first = data[:65535 - 11]
    segments = [segment(0, 0x15, struct.pack('>HBB', 0, 0, 0x80) + struct.pack('>I', len(data) + 4)[1:] + struct.pack('>HH', w, h) + first)]
    rest = data[len(first):]
    while rest:
        piece, rest = rest[:65535 - 4], rest[65535 - 4:]
        segments.append(segment(0, 0x15, struct.pack('>HBB', 0, 0, 0x40 if not rest else 0x00) + piece))
    pcs = segment(0, 0x16, struct.pack('>HHBHBBBB', 1920, 1080, 0x10, 1, 0x80, 0, 0, 1) + struct.pack('>HBBHH', 0, 0, 0, 0, 0))
    return pcs + segment(0, 0x14, palette_body()) + b''.join(segments) + segment(0, 0x80, b'')


# A track with far too many different bright colours (every display set has a palette of 255 new ones): the table of colours the
# reader keeps would fill up and an unguarded probe never ends (D-452). Generated here.
def many_colours_track(sets=250):
    """Return the bytes of a track whose palettes hold 255 new bright colours each."""
    triples = [(y, cr, cb) for y in range(80, 200) for cr in range(110, 146) for cb in range(110, 146)]
    out, k = bytearray(), 0
    rows = [bytes(range(1, 256))] * 2
    packed = rle(rows)
    for n in range(sets):
        pts = (n + 1) * 90000
        body = bytes([0, 0])
        for i in range(1, 256):
            y, cr, cb = triples[k]
            k += 1
            body += bytes([i, y, cr, cb, 255])
        ods = struct.pack('>HBB', 0, 0, 0xC0) + struct.pack('>I', len(packed) + 4)[1:] + struct.pack('>HH', 255, 2) + packed
        pcs = segment(pts, 0x16, struct.pack('>HHBHBBBB', 1920, 1080, 0x10, n, 0x80, 0, 0, 1) + struct.pack('>HBBHH', 0, 0, 0, 0, 0))
        out += pcs + segment(pts, 0x14, body) + segment(pts, 0x15, ods) + segment(pts, 0x80, b'')
        out += empty_set(pts + 45000, n)
    return bytes(out)
