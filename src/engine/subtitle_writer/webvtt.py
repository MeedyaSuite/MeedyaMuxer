# Write WebVTT (D-447, D-449).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""A cue is cut where its colours change (WebVTT has no timed colour inside a cue other than karaoke timestamps, which show only two
colours), so each piece is its own cue. Colours are classes (`.cRRGGBB`) with a STYLE rule each; bold, italic and underline are
<b>, <i>, <u>. A cue with a position gets line, position and align settings."""
from xml.sax.saxutils import escape as xml_escape

from . import model


# WebVTT time hh:mm:ss.mmm.
def vtt_time(t):
    """Return the time in WebVTT form."""
    ms = round(t * 1000)
    return '%02d:%02d:%02d.%03d' % (ms // 3600000, ms // 60000 % 60, ms // 1000 % 60, ms % 1000)


# The WebVTT text. Input: doc. Output: str.
def write(doc):
    """Return the .vtt file text."""
    body, used = [], {}
    for original in doc.cues:
        for a, b, cue in model.slices(original):
            text = ''
            for run in cue.runs:
                piece = xml_escape(run.text)
                if run.underline:
                    piece = '<u>' + piece + '</u>'
                if run.italic:
                    piece = '<i>' + piece + '</i>'
                if run.bold:
                    piece = '<b>' + piece + '</b>'
                if run.colour is not None:
                    name = 'c' + model.hex_colour(run.colour)[1:]
                    used[name] = model.hex_colour(run.colour)
                    piece = '<c.%s>%s</c>' % (name, piece)
                text += piece
            place = ''
            if cue.position:
                place = ' line:%.1f%% position:%.1f%% align:%s' % (cue.position.y * 100, cue.position.x * 100, cue.position.align)
            body += ['%s --> %s%s' % (vtt_time(a), vtt_time(b), place), text, '']
    style = ['::cue(.%s) { color: %s; }' % (name, hexed) for name, hexed in sorted(used.items())]
    return '\n'.join(['WEBVTT', ''] + (['STYLE'] + style + [''] if style else []) + body)
