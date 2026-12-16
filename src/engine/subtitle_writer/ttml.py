# Write TTML (D-447, D-449).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""One paragraph per cue, one span per run (tts:color, tts:fontWeight, tts:fontStyle, tts:textDecoration). A run's timed colour
changes are <set> elements at the exact time, so every colour of a sing-along word is kept. A positioned cue gets a region."""
from xml.sax.saxutils import escape as xml_escape

from . import model


# TTML clock time in seconds.
def ttml_time(t):
    """Return seconds with three decimals and an s."""
    return '%.3fs' % t


# The TTML text. Input: doc. Output: str.
def write(doc):
    """Return the .ttml file text."""
    regions, paragraphs = {}, []
    for cue in doc.cues:
        region = ''
        if cue.position:
            key = (round(cue.position.x * 100), round(cue.position.y * 100), cue.position.align)
            region = ' region="%s"' % regions.setdefault(key, 'r%d' % (len(regions) + 1))
        spans = []
        for run in cue.runs:
            attributes = ''
            if run.colour is not None:
                attributes += ' tts:color="%s"' % model.hex_colour(run.colour)
            if run.bold:
                attributes += ' tts:fontWeight="bold"'
            if run.italic:
                attributes += ' tts:fontStyle="italic"'
            if run.underline:
                attributes += ' tts:textDecoration="underline"'
            sets = ''.join('<set begin="%s" end="%s" tts:color="%s"/>' % (ttml_time(t - cue.start), ttml_time(cue.end - cue.start), model.hex_colour(c))
                           for t, c in run.changes if cue.start < t < cue.end)
            text = xml_escape(run.text).replace('\n', '<br/>')
            spans.append('<span%s>%s%s</span>' % (attributes, sets, text))
        paragraphs.append('<p%s begin="%s" end="%s">%s</p>' % (region, ttml_time(cue.start), ttml_time(cue.end), ''.join(spans)))
    layout = ''.join('<region xml:id="%s" tts:origin="%d%% %d%%" tts:extent="60%% 12%%" tts:textAlign="%s"/>'
                     % (name, max(0, min(40, x - 30)) if align == 'center' else (0 if align == 'left' else 40), min(88, y), align)
                     for (x, y, align), name in regions.items())
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<tt xmlns="http://www.w3.org/ns/ttml" xmlns:tts="http://www.w3.org/ns/ttml#styling" '
            'xml:lang="%s">\n<head><layout>%s</layout></head>\n<body><div>\n%s\n</div></body></tt>\n' % (doc.language, layout, '\n'.join(paragraphs)))
