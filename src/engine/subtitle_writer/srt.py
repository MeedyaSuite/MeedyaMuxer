# Write SRT (D-447, D-449).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""SRT cannot change colour inside a cue and cannot place text. So a cue is cut where its colours change, each piece is its own cue,
and every run is wrapped in <font color>, <b>, <i>, <u> as players commonly read them. Positions are NOT written (the limit of the format)."""
from xml.sax.saxutils import escape as xml_escape

from . import model


# SRT time hh:mm:ss,mmm.
def srt_time(t):
    """Return the time in SRT form."""
    ms = round(t * 1000)
    return '%02d:%02d:%02d,%03d' % (ms // 3600000, ms // 60000 % 60, ms // 1000 % 60, ms % 1000)


# The SRT text. Input: doc. Output: str.
def write(doc):
    """Return the .srt file text (one cue per colour state)."""
    pieces = sorted((a, b, cue) for original in doc.cues for a, b, cue in model.slices(original))
    out = []
    for number, (a, b, cue) in enumerate(pieces, 1):
        text = ''
        for run in cue.runs:
            piece = xml_escape(run.text)
            for flag, tag in ((run.underline, 'u'), (run.italic, 'i'), (run.bold, 'b')):
                if flag:
                    piece = '<%s>%s</%s>' % (tag, piece, tag)
            if run.colour is not None:
                piece = '<font color="%s">%s</font>' % (model.hex_colour(run.colour), piece)
            text += piece
        out += [str(number), '%s --> %s' % (srt_time(a), srt_time(b)), text, '']
    return '\n'.join(out)
