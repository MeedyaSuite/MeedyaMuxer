# Write ASS (Advanced SubStation Alpha) text for MKV and other players (D-447, D-449).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""One Dialogue event per cue. Each run gets its colour, bold, italic and underline as override tags; a run's timed colour changes
are \\t transforms at the exact time (the \\k karaoke tags are NOT used: they can only show two colours). A cue with a position is
placed with \\pos and an alignment (\\an7, \\an8 or \\an9). Times are rounded to hundredths of a second, the ASS resolution."""
from . import model


# ASS colour in an override tag (&HBBGGRR&).
def tag_colour(colour):
    """Return the colour as &HBBGGRR&."""
    return '&H%02X%02X%02X&' % (colour[2], colour[1], colour[0])


# ASS time h:mm:ss.cc.
def ass_time(t):
    """Return the time rounded to a hundredth of a second."""
    cs = round(t * 100)
    return '%d:%02d:%02d.%02d' % (cs // 360000, cs // 6000 % 60, cs // 100 % 60, cs % 100)


# Braces start override tags and a backslash starts one; line breaks become \N.
def escape(text):
    """Return text safe inside an event."""
    return text.replace('\\', '/').replace('{', '(').replace('}', ')').replace('\n', '\\N')


# The ASS text of a document. Input: doc (model.Document). Output: str.
def write(doc):
    """Return the .ass file text."""
    first = tag_colour(doc.default_colour)
    colour = '&H00' + first[2:-1]
    lines = ['[Script Info]', 'ScriptType: v4.00+', 'PlayResX: %d' % doc.width, 'PlayResY: %d' % doc.height, 'WrapStyle: 2', '',
             '[V4+ Styles]',
             'Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, '
             'StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding',
             'Style: Default,%s,%d,%s,&H000000FF,&H00000000,&H64000000,0,0,0,0,100,100,0,0,1,2,1,2,20,20,40,1'
             % ('Georgia' if doc.font == 'Serif' else doc.font, model.size_of(doc, model.Cue(0, 0, [])), colour),
             '', '[Events]', 'Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text']
    for cue in doc.cues:
        start = round(cue.start * 100) / 100
        parts = []
        for run in cue.runs:
            tags = ''
            if run.colour is not None:
                tags += '\\c' + tag_colour(run.colour)
            tags += '\\b%d\\i%d\\u%d' % (run.bold, run.italic, run.underline)
            for when, new in run.changes:
                if cue.start < when < cue.end:
                    ms = round((when - start) * 1000)
                    tags += '\\t(%d,%d,\\c%s)' % (ms, ms + 1, tag_colour(new))
            parts.append('{%s}%s' % (tags, escape(run.text)))
        place = ''
        if cue.position:
            an = {'left': 7, 'center': 8, 'right': 9}.get(cue.position.align, 8)
            place = '\\an%d\\pos(%d,%d)' % (an, round(cue.position.x * doc.width), round(cue.position.y * doc.height))
        size = '\\fs%d' % cue.font_size if cue.font_size else ''
        lines.append('Dialogue: 0,%s,%s,Default,,0,0,0,,{%s%s}%s' % (ass_time(cue.start), ass_time(cue.end), place, size, ''.join(parts)))
    return '\n'.join(lines) + '\n'
