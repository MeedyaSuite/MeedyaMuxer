# Cut a PGS (Blu-ray picture subtitle) track at a section's start and end (D-154, plan package T6).
# Copyright © 2026 MWBM Partners. All rights reserved.

# How it fits: remux_helper.py calls display_sets() once for each PGS track of a source (ffmpeg copies the track out as
# a .sup stream), then calls between() for each section to find which packets to keep. The segment layout read by
# read_sets() (a "PG" header, a 90 kHz time stamp and a segment type) is the Blu-ray PGS (HDMV presentation graphics)
# format; no verified link to its specification is listed in docs/code-reference-links.md.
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
# Fraction: exact times, so a 90 kHz tick never turns into a rounding error (https://docs.python.org/3/library/fractions.html).
from fractions import Fraction
# subprocess: runs ffmpeg (https://docs.python.org/3/library/subprocess.html).
import subprocess

# Composition states in a presentation composition segment: 0x80 begins a new epoch (everything needed is included),
# 0x40 is an acquisition point (also complete), 0x00 is a normal case that only changes the picture before it.
EPOCH_START, ACQUISITION_POINT = 0x80, 0x40
# Segment types: 0x16 = presentation composition segment (starts a display set), 0x80 = end of display set.
PCS, END = 0x16, 0x80
# PGS time stamps tick at 90,000 per second.
CLOCK = 90000


# Parse a .sup byte string into display sets. Input: data (bytes). Output: a list of dicts in stream order with
# 'pts' (Fraction of seconds), 'state' (the composition state byte) and 'objects' (how many pictures it draws).
# Raises ValueError if a segment does not start with "PG", a segment runs past the end of the data, or a composition
# segment is too short. Bytes after the last complete 13-byte header are ignored.
def read_sets(data):
    """The display sets of a .sup stream: [{'pts': seconds, 'state': composition state, 'objects': count}]."""
    # sets: finished display sets; at: read position; current: the set being collected (None between sets).
    sets, at, current = [], 0, None
    # Every segment has a 13-byte header: "PG", PTS (4), DTS (4), type (1), size (2).
    while at + 13 <= len(data):
        # Anything else means this is not a PGS stream (or the position is wrong).
        if data[at:at + 2] != b'PG':
            # Plain-English message for the person.
            raise ValueError('The picture subtitles could not be read as a PGS stream.')
        # Presentation time stamp in 90 kHz ticks, big-endian.
        pts = int.from_bytes(data[at + 2:at + 6], 'big')
        # Segment type (one byte) and the size of its body (two bytes, big-endian).
        kind, size = data[at + 10], int.from_bytes(data[at + 11:at + 13], 'big')
        # The body that follows the header.
        body = data[at + 13:at + 13 + size]
        # The stream stops in the middle of a segment.
        if len(body) < size:
            # Report it.
            raise ValueError('The picture subtitles end in the middle of a segment.')
        # A composition segment starts a new display set.
        if kind == PCS:
            # The fixed part of a composition segment is 11 bytes.
            if size < 11:
                # Report it.
                raise ValueError('A picture subtitle header is too short.')
            # Body byte 7 = composition state; byte 10 = number of composition objects (pictures drawn).
            current = {'pts': Fraction(pts, CLOCK), 'state': body[7], 'objects': body[10]}
        # An end segment completes the set being collected (an end with no set open is ignored).
        elif kind == END and current is not None:
            # Keep the finished set.
            sets.append(current)
            # Wait for the next composition segment.
            current = None
        # Move to the next segment. Other types (palette, object, window) are skipped.
        at += 13 + size
    # All display sets found.
    return sets


# Read the display sets of one subtitle track of a file. Inputs: ffmpeg (program path), path (the media file), index
# (the stream number in the file). Output: the read_sets() list. Raises ValueError when ffmpeg fails.
# Side effects: runs ffmpeg once; nothing is written to disk because the .sup output goes to a pipe.
def display_sets(ffmpeg, path, index):
    # -v error: quiet; -nostdin: never wait for keyboard input; -map picks the one stream; -c copy copies packets unchanged;
    # -f sup writes the raw PGS format; the final "-" sends it to standard output, which capture_output collects.
    result = subprocess.run([ffmpeg, '-v', 'error', '-nostdin', '-i', str(path), '-map', f'0:{index}', '-c', 'copy',
                             '-f', 'sup', '-'], capture_output=True)
    # A non-zero exit status means ffmpeg failed.
    if result.returncode:
        # Report it in words.
        raise ValueError('The picture subtitles could not be read.')
    # Parse the captured bytes.
    return read_sets(result.stdout)


# Decide which packets of a PGS track a section keeps. Inputs: packets (packet table with a 'pts' for each, same order
# as sets); sets (the read_sets() list); starts and ends (times on the clip's clock, None where there is no cut);
# origin (time subtracted for messages); label (a function that turns a time into words). Output: the list of kept
# indexes. Raises ValueError, naming the time, when a picture is on screen across a cut, when a set that draws a
# picture cannot be started from, or when the packet and set counts differ. See the module docstring for the rules (D-154).
def between(packets, sets, starts, ends, origin, label):
    """The packet numbers of a PGS track that a section keeps. packets is the track's packet table (one packet for each
    display set, in the same order); starts and ends are times in the clip's own clock, None for not cut there."""
    # The track is cut by packet, so each display set must be exactly one packet.
    if len(packets) != len(sets):
        # Refuse rather than guess.
        raise ValueError('The picture subtitles cannot be cut safely here: their packets do not match their display '
                         'sets one for one.')
    # One millisecond: times closer than this count as equal (rounding in the cut time).
    tolerance = Fraction(1, 1000)
    # For each set: when it appears and when the next set replaces it (None for the last, which stays to the end).
    shown = [(sets[i]['pts'], sets[i + 1]['pts'] if i + 1 < len(sets) else None) for i in range(len(sets))]
    # Check each set that draws something against each cut time.
    for i, (begins, finishes) in enumerate(shown):
        # A set that only clears the screen cannot be on screen.
        if not sets[i]['objects']:
            # Next set.
            continue
        # Both the start and the end of the section.
        for cut in (starts, ends):
            # Not cut at this end.
            if cut is None:
                # Check the other end.
                continue
            # On screen at the cut: drawn before it and not cleared or changed until after it (or never).
            # A picture drawn before the cut and still showing after it would have to be cut through, which is not allowed.
            if begins < cut - tolerance and (finishes is None or finishes > cut + tolerance):
                # Words for when it stops, if known.
                until = '' if finishes is None else f' to {label(finishes - origin)}'
                # Name the time so the person can move the cut.
                raise ValueError(f'A subtitle is on screen across the cut at {label(begins - origin)}{until}. Move the '
                                 'Start or End time clear of it.')
    # Packets inside the section: at or after the start and before the end (both with the tolerance).
    kept = [i for i, packet in enumerate(packets)
            if (starts is None or packet['pts'] >= starts - tolerance) and (ends is None or packet['pts'] < ends - tolerance)]
    # With no start cut the first kept set is the first of the track, which is always startable.
    if starts is None:
        # Nothing more to check.
        return kept
    # The first set kept must be one a decoder can start from.
    # Drop clear-screen sets until one a decoder can start from (epoch start or acquisition point) is first.
    while kept and sets[kept[0]]['state'] not in (EPOCH_START, ACQUISITION_POINT):
        # A picture that depends on an earlier set cannot start a section.
        if sets[kept[0]]['objects']:
            # Refuse and name the time.
            raise ValueError(f'A subtitle picture at {label(sets[kept[0]]["pts"] - origin)} depends on the one before it, '
                             'so a section cannot start just before it. Move the Start time earlier or later.')
        # Discard the clear-screen set at the front.
        kept.pop(0)
    # The packet numbers to keep.
    return kept
