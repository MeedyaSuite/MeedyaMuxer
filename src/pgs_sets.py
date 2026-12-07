# Cut a PGS (Blu-ray picture subtitle) track at a section's start and end (D-154, plan package T6).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""A PGS track is a series of display sets. One draws or changes a picture (it holds at least one object), or clears the
screen (it holds none). Each states how it may be started from: an epoch start (0x80) and an acquisition point (0x40)
carry everything needed to show the picture, and a normal case (0x00) changes the picture of the set before it.

So a section's subtitles are cut by these rules, and any other case is refused, naming the time:
- a picture that is on screen at the start or at the end of the section is not cut through;
- the first set kept must be one a decoder can start from, so sets that only clear the screen are dropped until one is;
- a set that draws a picture and cannot be started from is not dropped silently: the section is refused.

The packets themselves are never changed. Nothing here writes a file; the sets are read with FFmpeg, which copies each
packet out as it is.
"""
from fractions import Fraction
import subprocess

EPOCH_START, ACQUISITION_POINT = 0x80, 0x40
PCS, END = 0x16, 0x80
CLOCK = 90000


def read_sets(data):
    """The display sets of a .sup stream: [{'pts': seconds, 'state': composition state, 'objects': count}]."""
    sets, at, current = [], 0, None
    while at + 13 <= len(data):
        if data[at:at + 2] != b'PG':
            raise ValueError('The picture subtitles could not be read as a PGS stream.')
        pts = int.from_bytes(data[at + 2:at + 6], 'big')
        kind, size = data[at + 10], int.from_bytes(data[at + 11:at + 13], 'big')
        body = data[at + 13:at + 13 + size]
        if len(body) < size:
            raise ValueError('The picture subtitles end in the middle of a segment.')
        if kind == PCS:
            if size < 11:
                raise ValueError('A picture subtitle header is too short.')
            current = {'pts': Fraction(pts, CLOCK), 'state': body[7], 'objects': body[10]}
        elif kind == END and current is not None:
            sets.append(current)
            current = None
        at += 13 + size
    return sets


def display_sets(ffmpeg, path, index):
    result = subprocess.run([ffmpeg, '-v', 'error', '-nostdin', '-i', str(path), '-map', f'0:{index}', '-c', 'copy',
                             '-f', 'sup', '-'], capture_output=True)
    if result.returncode:
        raise ValueError('The picture subtitles could not be read.')
    return read_sets(result.stdout)


def between(packets, sets, starts, ends, origin, label):
    """The packet numbers of a PGS track that a section keeps. packets is the track's packet table (one packet for each
    display set, in the same order); starts and ends are times in the clip's own clock, None for not cut there."""
    if len(packets) != len(sets):
        raise ValueError('The picture subtitles cannot be cut safely here: their packets do not match their display '
                         'sets one for one.')
    tolerance = Fraction(1, 1000)
    shown = [(sets[i]['pts'], sets[i + 1]['pts'] if i + 1 < len(sets) else None) for i in range(len(sets))]
    for i, (begins, finishes) in enumerate(shown):
        if not sets[i]['objects']:
            continue
        for cut in (starts, ends):
            if cut is None:
                continue
            # On screen at the cut: drawn before it and not cleared or changed until after it (or never).
            if begins < cut - tolerance and (finishes is None or finishes > cut + tolerance):
                until = '' if finishes is None else f' to {label(finishes - origin)}'
                raise ValueError(f'A subtitle is on screen across the cut at {label(begins - origin)}{until}. Move the '
                                 'Start or End time clear of it.')
    kept = [i for i, packet in enumerate(packets)
            if (starts is None or packet['pts'] >= starts - tolerance) and (ends is None or packet['pts'] < ends - tolerance)]
    if starts is None:
        return kept
    # The first set kept must be one a decoder can start from.
    while kept and sets[kept[0]]['state'] not in (EPOCH_START, ACQUISITION_POINT):
        if sets[kept[0]]['objects']:
            raise ValueError(f'A subtitle picture at {label(sets[kept[0]]["pts"] - origin)} depends on the one before it, '
                             'so a section cannot start just before it. Move the Start time earlier or later.')
        kept.pop(0)
    return kept
