# subtitle_writer: write styled subtitles (colour, bold, italic, underline, position, timed colour changes) in several formats.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Public API (everything else is internal):

    Run, Cue, Position, Document     the data model (model.py)
    write_tx3g_mp4(path, doc)        subtitle-only MP4 or MOV with one 3GPP timed-text track (tx3g)
    tx3g_samples(doc)                the samples that would be written (for tests and tools)
    ass_text(doc), webvtt_text(doc), ttml_text(doc), srt_text(doc)   the text formats
    slices(cue)                      a cue cut where its colours change

Pure Python 3.9 standard library; no import of anything outside this folder. See README.md."""
from .model import Cue, Document, Position, Run, slices
from .tx3g import samples as tx3g_samples, write_mp4 as write_tx3g_mp4
from .ass import write as ass_text
from .webvtt import write as webvtt_text
from .ttml import write as ttml_text
from .srt import write as srt_text

__all__ = ['Cue', 'Document', 'Position', 'Run', 'slices', 'tx3g_samples', 'write_tx3g_mp4', 'ass_text', 'webvtt_text', 'ttml_text', 'srt_text']
