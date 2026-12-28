# The plain data model of the subtitle writer: a document of cues, each made of styled runs (D-447, D-449).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Pure Python 3.9, standard library only. Nothing here knows about the app, a disc, or any one platform.

Times are seconds (float) on the output's own clock. A colour is a tuple (red, green, blue, alpha), each 0 to 255; alpha 255 is
opaque. A run is a piece of text with one style; text may contain "\\n" for a line break. A run can also carry timed colour changes
(`changes`): from the given time the run has the new colour (a sing-along word changing colour as it is sung)."""
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

Colour = Tuple[int, int, int, int]


# One piece of text with one style. changes: ((time, colour), ...) in time order; each takes effect at its time.
@dataclass(frozen=True)
class Run:
    """A styled piece of text."""
    text: str
    colour: Optional[Colour] = None
    bold: bool = False
    italic: bool = False
    underline: bool = False
    changes: Tuple[Tuple[float, Colour], ...] = ()


# Where a cue sits on the picture, as fractions (0 to 1) of its width and height: x is the left edge, the centre or the right edge
# of the text depending on align ('left', 'center' or 'right'), y is the top of the text.
@dataclass(frozen=True)
class Position:
    """A place on the picture."""
    x: float
    y: float
    align: str = 'center'


# One subtitle: shown from start to end, made of runs, optionally placed and optionally with its own font size (pixels).
@dataclass
class Cue:
    """One subtitle."""
    start: float
    end: float
    runs: List[Run]
    position: Optional[Position] = None
    font_size: Optional[int] = None


# A whole subtitle track. width and height are the picture the positions and font sizes refer to.
@dataclass
class Document:
    """A subtitle track."""
    cues: List[Cue] = field(default_factory=list)
    width: int = 1920
    height: int = 1080
    language: str = 'und'
    font_size: Optional[int] = None
    default_colour: Colour = (255, 255, 255, 255)
    font: str = 'Serif'


# The colour as #RRGGBB (alpha is not written).
def hex_colour(colour):
    """Return the colour as an upper-case #RRGGBB string."""
    return '#%02X%02X%02X' % tuple(colour[:3])


# The pixel font size of a cue: its own, else the document's, else one 24th of the picture height.
def size_of(doc, cue):
    """Return the font size in pixels."""
    return cue.font_size or doc.font_size or round(doc.height / 24)


# The whole text of a cue.
def cue_text(cue):
    """Return the runs joined."""
    return ''.join(run.text for run in cue.runs)


# The times inside a cue at which any colour changes, plus its start and end, sorted.
def boundaries(cue):
    """Return the sorted times where the cue's look changes."""
    times = {cue.start, cue.end}
    for run in cue.runs:
        times.update(t for t, _ in run.changes if cue.start < t < cue.end)
    return sorted(times)


# The colour of a run at a time: the last change at or before it, else the run's own colour (None means the track default).
def colour_at(run, t):
    """Return the colour in force for the run at time t."""
    colour = run.colour
    for when, new in run.changes:
        if when <= t + 1e-6:
            colour = new
    return colour


# A cue as it looks at one time: the same runs with no changes and the colour in force.
def frozen_at(cue, t):
    """Return a cue copy whose runs have fixed colours."""
    return Cue(cue.start, cue.end, [Run(r.text, colour_at(r, t), r.bold, r.italic, r.underline) for r in cue.runs], cue.position, cue.font_size)


# A cue cut into pieces where its colours change: [(start, end, fixed cue), ...]. A cue without changes is one piece.
def slices(cue):
    """Return the cue split at its colour changes."""
    times = boundaries(cue)
    return [(a, b, frozen_at(cue, a)) for a, b in zip(times, times[1:])]
