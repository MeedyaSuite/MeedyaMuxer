# subtitle_writer

Writes styled subtitles in several formats from one plain data model. Pure Python 3.9, standard library only. It imports nothing
from the MeedyaMuxer worker or app, so the folder can be lifted into MeedyaSuite-core (D-307, D-449) by copying it.

## Data model (`model.py`)

- `Run(text, colour=None, bold=False, italic=False, underline=False, changes=())` - a piece of text with one style. `colour` is
  `(r, g, b, a)` (0 to 255) or None for the track default. `changes` is `((time, colour), ...)`: from that time the run has the
  new colour (a sing-along word changing colour as it is sung). Text may contain `"\n"`.
- `Position(x, y, align='center')` - fractions (0 to 1) of the picture width and height; `y` is the top of the text; `align` is
  `'left'`, `'center'` or `'right'` for what `x` means.
- `Cue(start, end, runs, position=None, font_size=None)` - seconds; font size in picture pixels.
- `Document(cues, width=1920, height=1080, language='und', font_size=None, default_colour=(255,255,255,255), font='Serif')`.

## Writers

| Call | Output | Keeps |
|---|---|---|
| `write_tx3g_mp4(path, doc)` | subtitle-only MP4 or MOV, one 3GPP timed-text track (`sbtl` handler, `tx3g` entry) | colour, bold, italic, underline, every colour change (a sample per change); position as a `tbox` hint |
| `ass_text(doc)` | ASS | everything, including timed colour changes (`\t`) and position |
| `webvtt_text(doc)` | WebVTT | colour classes, b/i/u, position; a cue per colour state |
| `ttml_text(doc)` | TTML | everything, timed colour changes as `<set>`, regions for position |
| `srt_text(doc)` | SRT | colour (`<font>`), b/i/u; a cue per colour state; NO position (SRT cannot) |

`tx3g_samples(doc)` returns the samples before they are packed; `slices(cue)` cuts a cue where its colours change.

## Limits (measured, not guessed)

- One tx3g track cannot show two samples at once, so cues that overlap in time are stacked into one sample (top cue first) and
  show as one centred block. Apple's AVFoundation was measured to ignore the per-sample `tbox`, and to show bold on every run;
  colour and underline arrive exactly. Not tested: QuickTime Player, Apple TV, iOS, other players.
- SRT and WebVTT cannot change colour inside a cue, so a changing cue is several cues.
- Fonts, outlines and shadows are not modelled.

## Using it

    from subtitle_writer import Cue, Document, Run, write_tx3g_mp4, ass_text
    doc = Document([Cue(1.0, 3.0, [Run('Hello ', (255, 0, 0, 255), bold=True), Run('world')])], language='eng')
    write_tx3g_mp4('out.mp4', doc)

Then add it to a movie with `ffmpeg -i movie.mp4 -i out.mp4 -map 0 -map 1:s -c copy final.mp4` (MOV: add `-tag:s:N tx3g`).

## Tests

`python3 -m unittest discover -s tests -t .` from this folder's parent... precisely: from the folder that contains `subtitle_writer/`
run `python3 -m unittest subtitle_writer.tests.test_writers`. They need only Python.
