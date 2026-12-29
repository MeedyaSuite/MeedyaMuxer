# Line up the sections of a joined MP4 or MOV with its pictures and sound.
# Copyright © 2026 MWBM Partners. All rights reserved.

# FILE PURPOSE. This module plans and writes the edit lists (the 'edts'/'elst' boxes, see the Apple Edit atom page
# https://developer.apple.com/documentation/quicktime-file-format/edit_atom and the Edit list atom page
# https://developer.apple.com/documentation/quicktime-file-format/edit_list_atom) that line up the pictures and sound
# of an MP4 or MOV file made by joining several clips (the 'sections'). It never touches the media data (the 'mdat'
# box): it only rewrites the movie index (the 'moov' box, https://developer.apple.com/documentation/quicktime-file-format/movie_atoms)
# so that the sample tables, edit lists, track durations, chunk offsets and the Nero chapter list agree with each
# other. How it fits the project: the joining code works out facts about each section (picture count, sound packet
# counts, lead-in times) and calls plan_join_edits to get a plan, then write_join_edits to write the new file, then
# verify_join_edits (which asks ffprobe, part of FFmpeg: https://ffmpeg.org/ffprobe.html) to prove the written file
# really plays as planned. library_metadata supplies the low-level box reader and writer used throughout.
# Main entry points: sample_count, sample_times, place_sound, section_starts, sound_layout, plan_join_edits,
# apply_edits, new_index, write_join_edits, verify_join_edits, plain_export_lags, typical_sample.
# Vocabulary used below: a 'box' (also called an atom in QuickTime) is a size+name+payload record; a 'track' is one
# stream (video, sound, subtitle); a 'sample' is one stored picture, sound packet or text line; a 'tick' is one
# unit of a clock (a timescale of 600 means 600 ticks per second); an 'edit' says which stretch of a track's media
# plays during which stretch of the movie, and an edit with media time -1 is an empty edit (silence or black).
"""docs/plans/exact-starts.md 4.12 (#45, #65): only the movie index is rewritten.

Sound is never cut at a join. Each sound track plays as one run, with one edit that skips the first section's
start-up samples, and each section's pictures are placed where their own sound plays in that run. The picture
before a join is held until then, or ends early by less than its own length when the sound runs out first
(D-064). The video's decode times are rebuilt so that every video edit has the same
decode delay, which FFmpeg-based players need (E17 a). A sound track that runs longer than the pictures' layout
allows gets one edit per section instead, if it is AAC (4.10.5's planner). A section may also hide lead-in
pictures (D-040). Subtitle and chapter tracks get no edits: their sample times, and the chapter list some
players read, are moved with the pictures (4.5.3). No sample's data is changed, and a text sample that falls
wholly where nothing is shown leaves the table. Any other kind of track is refused. Times are whole ticks of the
file's own clocks.
"""
# Counter tallies how often each item occurs; used to compare the multiset of picture hashes and to find the usual
# picture duration. https://docs.python.org/3/library/collections.html
from collections import Counter
# Fraction is exact rational arithmetic, so times such as 1001/30000 s never pick up floating-point rounding errors.
# https://docs.python.org/3/library/fractions.html
from fractions import Fraction
# bisect finds, by binary search, the picture chunk that plays at a given second (time-ordered layout).
import bisect
# hashlib hashes the sound bytes of a PCM track that had samples left out, to prove the rest is unchanged.
import hashlib
# itertools.repeat gives the compact sample sizes their iteration without a list.
import itertools
# json parses the ffprobe output, which is requested in JSON form.
import json
# math supplies ceil and floor for working out whole sound packets.
import math
# os removes a half-written output file (os.unlink) and reads a file's size (os.path.getsize).
import os
# shutil.copyfileobj copies the untouched tail of the file in large blocks.
import shutil
# struct packs and unpacks the big-endian numbers inside MP4 boxes. https://docs.python.org/3/library/struct.html
import struct
# subprocess runs ffprobe. https://docs.python.org/3/library/subprocess.html
import subprocess

# library_metadata holds the shared box reader/writer (atoms, box, encode_boxes, find_boxes, mp4_movie_index).
import library_metadata as library
# plain_damage turns low-level parse errors on damaged files into ValueError with a plain-English message.
from damaged_input import plain_damage

# Box names that only hold other boxes; the code walks into these to reach the chunk offset tables inside.
# trak = one track, mdia = its media, minf = media information, stbl = the sample table.
CONTAINERS = {b'trak', b'mdia', b'minf', b'stbl'}
# Subtitle and chapter tracks that can be re-timed: their handlers and the form of their samples.
# Handler types ('hdlr' box) of tracks treated as text: 'sbtl' is a subtitle track, 'text' a QuickTime text track.
TEXT_HANDLERS = {b'sbtl', b'text'}
# Sample formats (first entry of 'stsd') the re-timer understands: 3GPP timed text and QuickTime text.
TEXT_FORMATS = {b'tx3g', b'text'}
# The sample tables such a track may hold. Any other would need re-timing too.
# stsd = sample descriptions, stts = decode time per sample, stsz = sample sizes, stsc = samples per chunk,
# stco / co64 = chunk offsets in the file (32-bit / 64-bit).
TEXT_TABLES = {b'stsd', b'stts', b'stsz', b'stsc', b'stco', b'co64'}
# The largest value a 32-bit unsigned field can hold; longer durations or offsets need the 64-bit forms.
LARGEST_32 = 0xFFFFFFFF
# The longest a section's last picture is held while sound runs on, beyond the section's own length (4.12).
# One tenth of a second, as an exact fraction (D-064 and docs/plans/exact-starts.md 4.12 describe the hold rule).
HOLD_LIMIT = Fraction(1, 10)
# How far sound may be from its pictures before it counts as out of step.
# One millisecond, as an exact fraction.
IN_STEP = Fraction(1, 1000)


# LayoutError is raised when a join's sound cannot be placed in step with its pictures. It subclasses ValueError so
# callers that catch ValueError still see it; its message is shown to the user, so it is written in plain words.
class LayoutError(ValueError):
    """A join whose sound cannot be placed in step. The message says why, in plain words."""


# DriftError is raised when a join's sound tracks cannot line up exactly, and the drift predicted for one of them is more than
# the limit the person set in Settings (D-496). Its message is complete, in plain words, and is shown as it is.
class DriftError(LayoutError):
    """A join whose sound would be further out of step than the person's limit allows. The message is complete."""


# Return the child boxes of a box payload as a dict {box name: payload}.
# Inputs: payload bytes of a container box. Output: dict (a repeated name keeps only the last one).
# Raises ValueError (from library.atoms) when a child box size is invalid.
def _children(payload):
    # library.atoms yields (name, payload) pairs; dict() turns them into a lookup table.
    return dict(library.atoms(payload))


# Read the timescale and duration out of an 'mvhd' (movie header) or 'mdhd' (media header) box payload, and say where
# the duration sits. Version 0 uses 32-bit times, version 1 uses 64-bit times, so the offsets differ.
# Output: (timescale, duration, byte position of the duration within the payload).
def _timed(header):
    """(timescale, duration, position of the duration) in an mvhd or mdhd."""
    # The first payload byte is the box version (0 or 1).
    if header[0] == 1:
        # Version 1: creation and modification times are 8 bytes each, so the timescale is at byte 20 and the 64-bit duration
        # ('>Q' = big-endian unsigned 64-bit) at byte 24.
        return struct.unpack_from('>I', header, 20)[0], struct.unpack_from('>Q', header, 24)[0], 24
    # Version 0: creation and modification times are 4 bytes each, so '>II' at byte 12 reads timescale and duration
    # together; the tuple is extended with the duration position 16.
    return struct.unpack_from('>II', header, 12) + (16,)


# Say where the duration sits in a 'tkhd' (track header) payload and how to read it: (byte position, struct format).
# Version 1 has 8-byte times and a 64-bit duration at byte 28; version 0 a 32-bit duration at byte 20.
def _track_duration_place(header):
    # Conditional expression choosing between the two layouts by the version byte.
    return (28, '>Q') if header[0] == 1 else (20, '>I')


# Read a track's edit list. Output: [(segment duration in movie ticks, media time)] where media time -1 marks an
# empty edit. A track with no 'edts' box has no edits, so the list is empty.
# Raises KeyError if an 'edts' box has no 'elst' inside, and struct.error if the box is too short.
def _edits(track):
    """[(duration in movie ticks, media time)] of a track, empty when it has no edit list."""
    # Look up the edit box (edts) among the track's child boxes; None when absent.
    edts = track.get(b'edts')
    # A missing or empty edts means no edits.
    if not edts:
        # No edits: return an empty list.
        return []
    # The edit list box ('elst') is the only child of 'edts' that is read.
    elst = _children(edts)[b'elst']
    # elst version 1 entries are 20 bytes (8-byte duration, 8-byte signed media time, 4-byte rate); version 0 entries are
    # 12 bytes (4-byte duration, 4-byte signed media time, 4-byte rate). Unsigned duration, signed media time (-1 = empty).
    form, size = ('>Qq', 20) if elst[0] == 1 else ('>Ii', 12)
    # Entries start at byte 8 (after version/flags and the 4-byte entry count at byte 4); list comprehension unpacks each.
    return [struct.unpack_from(form, elst, 8 + size * number)
            for number in range(struct.unpack_from('>I', elst, 4)[0])]


# Build a version-1 edit box ('edts' holding an 'elst') from [(duration in movie ticks, media time)].
# Version 1 is used so that durations and media times above 32 bits are possible. Output: the whole box as bytes.
def _edit_box(entries):
    # Each entry: '>QqI' = 8-byte unsigned duration, 8-byte signed media time, 4-byte media rate 0x10000 (1.0 in 16.16
    # fixed point, meaning normal speed). b''.join glues the packed entries together.
    body = b''.join(struct.pack('>QqI', duration, media, 0x10000) for duration, media in entries)
    # elst payload = version 1 and zero flags (4 bytes), the entry count (4 bytes), then the entries; wrapped in 'edts'.
    return library.box(b'edts', library.box(b'elst', bytes([1, 0, 0, 0]) + struct.pack('>I', len(entries)) + body))


# Work out how far a track's media clock runs ahead of the presentation clock, in seconds, from its existing edit list.
# This is how a lead-in (see D-040 and exact-starts 4.12) already in the source file is accounted for.
# Raises ValueError when the existing edit list has more than one real edit or more than one empty edit.
def _offset(track, movie_scale, media_scale):
    """How far the track's media clock is ahead of the presentation clock, in seconds."""
    # Read the existing edits.
    entries = _edits(track)
    # 'real' edits are those that play media (media time is not -1).
    real = [entry for entry in entries if entry[1] != -1]
    # Refuse any shape this writer cannot combine with its own edits: several real edits, several empty edits,
    # or only empty edits.
    if len(real) > 1 or len(entries) - len(real) > 1 or (entries and not real):
        # The message is shown to the user, so it is plain English.
        raise ValueError('A track already has an edit list that cannot be combined with a lead-in.')
    # No real edit: the media clock and presentation clock start together.
    if not real:
        # Return an exact zero.
        return Fraction(0)
    # Total length of the empty edits (silence before the media begins), in seconds: movie ticks divided by movie scale.
    waiting = sum(Fraction(duration, movie_scale) for duration, media in entries if media == -1)
    # The first real edit's start in the media (seconds) minus the wait before it plays.
    return Fraction(real[0][1], media_scale) - waiting


# Iterate over the (count, value) pairs of an 'stts' (decode time to sample) or 'ctts' (composition offset) box.
# Inputs: the box payload. Yields one tuple per table row. Raises struct.error when the box is too short.
def _runs(table):
    """The (count, value) pairs of an stts or ctts box."""
    # Version 1 of ctts stores signed offsets ('>i'); otherwise unsigned ('>I'). stts durations are always read unsigned.
    value = '>i' if table[0] == 1 else '>I'
    # Entry count is the 4-byte number at byte 4; each row is 8 bytes starting at byte 8.
    for number in range(struct.unpack_from('>I', table, 4)[0]):
        # The first 4 bytes of a row are the sample count.
        count = struct.unpack_from('>I', table, 8 + 8 * number)[0]
        # The next 4 bytes are the value (a decode duration, or a composition offset) in the format chosen above.
        yield count, struct.unpack_from(value, table, 12 + 8 * number)[0]


# Public: count how many samples a track holds, from its size table. Input: dict of sample-table boxes. Output: an
# int, or None when the track has neither 'stsz' nor 'stz2'. Raises ValueError when the table is too short.
def sample_count(table):
    """How many samples a track's sample-size table lists, or None when it has no such table. Raises ValueError for
    a table too short for the number it gives.
    """
    # stsz (sample sizes): walrus operator := assigns and tests in one step.
    if box := table.get(b'stsz'):
        # Bytes 4..12 hold the uniform sample size (0 means each sample has its own size) and the sample count.
        uniform, count = struct.unpack_from('>II', box, 4)
        # With a uniform size there is no per-sample list, so no table bits to check; otherwise 32 bits per sample.
        bits = 0 if uniform else 32
    # stz2 is the compact form: the field size in bits is in payload byte 7.
    elif box := table.get(b'stz2'):
        # Read the field size (bits per entry) and then the 32-bit sample count at byte 8.
        bits, count = box[7], struct.unpack_from('>I', box, 8)[0]
    # Neither table is present.
    else:
        # Tell the caller there is no size table.
        return None
    # Protect against a damaged box claiming more entries than it holds (table data starts at byte 12).
    if count * bits > 8 * (len(box) - 12):
        # Message shown to the user.
        raise ValueError('The table of sample sizes is shorter than it says.')
    # Report the count.
    return count


# Check that the 'stts' and 'ctts' tables each add up to the size table's sample count. Run before any table is expanded
# so a damaged file cannot make this module build a list of billions of entries. Raises ValueError on a mismatch.
def _check_counts(table, kinds=(b'stts', b'ctts')):
    """Raise ValueError unless each timing table covers as many samples as the size table lists. This is checked
    before any table is expanded, so that a damaged one cannot ask for billions of entries.
    """
    # The authoritative sample count, from the sizes.
    count = sample_count(table)
    # For each timing table kind.
    for kind in kinds:
        # Add up the sample counts of every run in the table and compare with the total.
        if count is not None and kind in table and sum(number for number, _ in _runs(table[kind])) != count:
            # Plain-English message for the user.
            raise ValueError('The video track timing tables disagree.')


# plain_damage re-raises low-level parsing errors from this function as ValueError saying the movie index is damaged.
# Work out the display time and duration of every sample of one track. Input: the track's child boxes. Output a list
# in stored (decode) order. Display time = decode time plus the composition offset from 'ctts', if any.
@plain_damage('movie index of the file')
def sample_times(track):
    """[(display time, duration)] of every sample, in stored order and the media's own ticks."""
    # Walk down trak > mdia > minf > stbl to the sample table.
    table = _children(_children(_children(track[b'mdia'])[b'minf'])[b'stbl'])
    # Make sure the tables agree before expanding them.
    _check_counts(table)
    # 'decode' is the running decode time; 'times' collects (decode time, duration) pairs.
    decode, times = 0, []
    # Each stts row says 'count samples of this duration'.
    for count, duration in _runs(table[b'stts']):
        # Repeat once per sample in the row.
        for _ in range(count):
            # Record the sample's decode time and duration.
            times.append((decode, duration))
            # Advance the decode clock.
            decode += duration
    # Composition offsets exist only for video with reordered (B) pictures.
    if b'ctts' in table:
        # Some writers store negative offsets in the unsigned form too, and FFmpeg reads both as signed.
        # Forcing the version byte to 1 makes _runs read the values as signed; each row is expanded to one offset per sample.
        offsets = [value for count, value in _runs(b'\x01' + table[b'ctts'][1:]) for _ in range(count)]
        # The offsets must cover exactly the samples counted from stts.
        if len(offsets) != len(times):
            # Message for the user.
            raise ValueError('The video track timing tables disagree.')
        # Display time = decode time + offset; zip pairs each sample with its offset.
        times = [(time + offset, duration) for (time, duration), offset in zip(times, offsets)]
    # Return the list.
    return times


# List every track of the movie. Input: the list of (name, payload) boxes inside moov. Output: a list of
# (position of the track within that list, handler type from 'hdlr' e.g. b'vide'/b'soun', child boxes dict).
def _tracks(movie):
    """[(position in the movie box, handler, boxes)] for every track."""
    # Collected tuples.
    result = []
    # enumerate numbers each box so the track can be found again by position.
    for position, (kind, payload) in enumerate(movie):
        # Only 'trak' boxes are tracks.
        if kind == b'trak':
            # Split the track into its child boxes.
            boxes = _children(payload)
            # Handler type is 4 bytes at payload bytes 8..12 of 'hdlr' (after version/flags and the predefined field).
            result.append((position, _children(boxes[b'mdia'])[b'hdlr'][8:12], boxes))
    # Hand back the list.
    return result


# Return the sample table (stbl children) of a track given its child boxes.
def _table(track):
    # Same walk as in sample_times: mdia > minf > stbl.
    return _children(_children(_children(track[b'mdia'])[b'minf'])[b'stbl'])


# Merge neighbouring runs that have the same duration, dropping empty runs. Input: iterable of (count, duration).
# Output: a shorter list of (count, duration) in the same order, which keeps 'stts' tables small.
def _merged(runs):
    """(count, duration) pairs with neighbours of the same duration put together."""
    # Output list.
    result = []
    # Walk the input runs.
    for count, duration in runs:
        # A run of zero samples says nothing.
        if not count:
            # Skip it.
            continue
        # Same duration as the last kept run?
        if result and result[-1][1] == duration:
            # Add the counts together (tuple assignment replaces the last element).
            result[-1] = result[-1][0] + count, duration
        # Otherwise start a new run.
        else:
            # Append the pair.
            result.append((count, duration))
    # Return merged runs.
    return result


# Build the words 'the sound of clip N (name)' used in error messages; name is added only when the section has one.
def _clip(number, part):
    # f-string with a conditional part in brackets.
    return f'the sound of clip {number}' + (f' ({part["name"]})' if part.get('name') else '')


# Round a time in seconds to whole milliseconds for messages, never less than 1 so a message never says '0 ms'.
def _whole_ms(seconds):
    # max with 1 keeps the minimum; round gives the nearest whole number.
    return max(round(seconds * 1000), 1)


# Work out, for one AAC sound track, where each section's sound edit starts and which media it plays (the 'sound-led'
# layout of exact-starts 4.12). AAC can be cut only on packet (frame) boundaries, so each section edit starts on one.
# Side effects: none. Raises ValueError (plain words) when sections cannot be lined up without a gap.
def place_sound(parts, starts, total, scale, rate):
    """Where each section's sound edit starts and what it plays, for one AAC track.

    parts holds, for each section, {packets, frame, lead, cut, name}: lead is the seconds from the first shown
    picture to the first sound packet, and cut says that packet follows sound that was cut away. starts are
    the sections' presentation times and total the length of the video, in movie ticks of 1/scale seconds.
    rate is the track's sample rate.

    The sound switches from one section to the next on a packet boundary of the later section, at or before its
    first picture. It may come as early as the first usable packet, since the picture before is held meanwhile
    (4.12). Returns (edits, rounding, lap): [(duration in ticks, media time or -1)], the largest
    rounding in seconds, and the longest a switch comes before its picture. Raises ValueError, in plain words,
    when the sections cannot be lined up without a gap.
    """
    # chosen: [((edit start in ticks, media time), end of that section's sound)]; 'before' counts media samples used so far;
    # 'rounding' and 'lap' are the worst rounding and the longest early switch; 'opening' is a leading empty edit.
    chosen, before, rounding, lap, opening = [], 0, Fraction(0), Fraction(0), 0
    # How close to a packet boundary counts as on it: one thousandth of a second, in sample units.
    tolerance = Fraction(rate, 1000)
    # Go section by section, numbering from 1 for messages; zip pairs each section's facts with its start time.
    for number, (part, start) in enumerate(zip(parts, starts), 1):
        # frame = samples per packet; held = samples this section's sound lasts.
        frame, held = part['frame'], part['packets'] * part['frame']
        # The section's picture start as exact seconds.
        picture = Fraction(start, scale)
        # The media position of the sound that belongs with the first shown picture, and the first usable one.
        # Position (in samples) of the sound that belongs with the section's first picture (lead is in seconds).
        belongs = before - part['lead'] * rate
        # First usable position: when the packet follows cut sound, its first packet is skipped (an AAC packet needs the packet before it to decode cleanly).
        usable = before + (frame if part['cut'] else 0)
        # The first section has no earlier sound to switch from.
        if number == 1:
            # Round to a whole sample; the first edit starts at tick 0.
            media, switch = round(belongs), 0
            # Sound that would start before it can be used must start later.
            if media < usable:
                # This section's sound starts after its first picture: the one empty edit a track may have.
                # Seconds of silence, converted to movie ticks.
                exact = (usable - belongs) / rate * scale
                # The empty edit's length is rounded to whole ticks; media starts at the first usable sample.
                opening, media = round(exact), usable
                # The real edit starts after the empty edit.
                switch = opening
                # Remember the rounding error of the empty edit, in seconds.
                rounding = max(rounding, abs(exact - opening) / scale)
            # Otherwise the sound lines up exactly (to the nearest sample).
            else:
                # Remember the rounding error of that, in seconds.
                rounding = max(rounding, abs(belongs - media) / rate)
            # The chosen media position must fall inside the section's own sound.
            if not before <= media < before + held:
                # Message shown to the user.
                raise ValueError(f'{_clip(number, part)} holds nothing where its first picture is shown')
        # Later sections: switch from the previous section's sound on a packet boundary.
        else:
            # The previous section's edit (start, media) and the end of its sound.
            previous, ended = chosen[-1]
            # Earliest packet boundary at or after the first usable sample, counted in packets from this section's start.
            first = max(math.ceil((usable - before) / frame), 0)
            # Latest packet boundary that is not after the belongs-with position plus tolerance.
            last = min(math.floor((belongs + tolerance - before) / frame), part['packets'] - 1)
            # Candidate (media position, exact start time in seconds) pairs, tried latest packet first.
            candidates = [(before + step * frame, picture - (belongs - before - step * frame) / rate)
                          for step in range(last, first - 1, -1)]
            # The same shortfall in seconds: how long after its first picture this section's usable sound begins.
            late = (usable - belongs) / rate
            # No packet boundary fits, yet this section's sound has to start after its first picture.
            if not candidates and belongs < usable:
                # A late start of more than one packet cannot be hidden: tell the user.
                if usable - belongs > frame:
                    # Message shown to the user.
                    raise ValueError(f'{_clip(number, part)} starts {_whole_ms(late)} ms after its pictures do')
                # A late start of up to one packet is allowed: use the first usable sample.
                candidates = [(usable, picture + late)]
            # Try each candidate in turn.
            for media, exact in candidates:
                # Convert the exact start in seconds to whole ticks.
                switch = round(exact * scale)
                # Where the earlier section's media position has reached by that switch.
                reached = previous[1] + Fraction(switch - previous[0], scale) * rate
                # The switch must come after the previous one and the earlier sound must not have run out.
                if switch > previous[0] and reached <= ended:
                    # Keep the larger rounding error.
                    rounding = max(rounding, abs(exact - Fraction(switch, scale)))
                    # First candidate that works wins.
                    break
            # for/else: this branch runs only when no candidate worked.
            else:
                # How far the earlier section's coded sound falls short of the end of its pictures.
                short = picture - Fraction(previous[0], scale) - Fraction(ended - previous[1], rate)
                # Earlier section's sound stops too soon.
                if short > 0:
                    # Message shown to the user.
                    raise ValueError(f'{_clip(number - 1, parts[number - 2])} stops {_whole_ms(short)} ms before its '
                                     'pictures do')
                # Later section's sound starts too late.
                if late > 0:
                    # Message shown to the user.
                    raise ValueError(f'{_clip(number, part)} starts {_whole_ms(late)} ms after its pictures do')
                # Neither explanation applies; fall back to a general message.
                raise ValueError(f'{_clip(number, part)} is too short to be lined up with its pictures')
            # Track the longest an edit switch comes before its picture.
            lap = max(lap, picture - Fraction(switch, scale))
        # Record the edit and where this section's sound ends in the media.
        chosen.append(((switch, media), before + held))
        # Move on by the length of this section's sound.
        before += held
    # Build the final edit list: a leading empty edit (media time -1) if the first section's sound starts late.
    edits = [(opening, -1)] if opening else []
    # Give each chosen switch a duration up to the next switch.
    for number, ((switch, media), ended) in enumerate(chosen):
        # Not the last section.
        if number + 1 < len(chosen):
            # Duration = next switch minus this switch, in movie ticks.
            duration = chosen[number + 1][0][0] - switch
        # The last section.
        else:
            # The last edit ends with the video, or where the last section's sound runs out.
            # Whichever comes first, in whole ticks (floor).
            duration = min(total - switch, math.floor(Fraction(ended - media, rate) * scale))
        # A zero or negative length cannot play.
        if duration <= 0:
            # Message shown to the user.
            raise ValueError(f'{_clip(number + 1, parts[number])} is too short to be lined up with its pictures')
        # Add the edit as (duration, media time).
        edits.append((duration, media))
    # Hand back the edits, worst rounding and longest early switch.
    return edits, rounding, lap


# True when a track is a re-timable subtitle or chapter track: a text handler whose first sample description is a
# known text format. Inputs: the handler type and the track's boxes.
def _is_text(handler, track):
    # The 'stsd' box holds sample descriptions; payload bytes 12..16 are the format code of the first one.
    description = _table(track).get(b'stsd', b'')
    # Both the handler and the format must match.
    return handler in TEXT_HANDLERS and description[12:16] in TEXT_FORMATS


# Build the function that moves a time in the unedited file to its time in the edited file. Used to re-time chapters
# and subtitles so they follow their pictures. Returns the inner function 'moved' (a closure over sections).
def visible_map(sections):
    """A function from a time in the file without edits to the time it has once each section is edited.

    sections holds (old start, new start, length, hidden) of each, in order, in seconds: old is where its first
    shown picture was, and hidden how long the pictures kept before that one lasted. A time where nothing is shown
    goes to the end of that range, which is where the next section starts: in the hidden pictures it is the start of
    their own section. A time within IN_STEP before a section's start is that start: chapters keep their own clock,
    and one that begins where a section does must not stay with the picture held before it.
    """
    # Inner function: maps one time in seconds to its new time.
    def moved(time):
        # Look at sections from the last to the first so the latest section whose range includes the time is found first.
        for old, new, length, hidden in reversed(sections):
            # The time belongs to this section when it is no earlier than the section's hidden lead-in, less IN_STEP.
            if time >= old - hidden - IN_STEP:
                # Clamp the offset inside the section to 0..length, then add the section's new start.
                return new + max(min(time - old, length), 0)
        # Before every section: use the first section's new start.
        return sections[0][1]

    # Hand back the mapping function.
    return moved


# Read every sample of a subtitle or chapter track from its tables. Output: [(decode time, duration, file offset, size,
# sample description number)]. Raises ValueError when the track has tables this module cannot re-time or they disagree.
def text_samples(track):
    """[(decode time, duration, file offset, size, description number)] of every sample of a text track."""
    # Sample table boxes of the track.
    table = _table(track)
    # Refuse unknown table kinds, and a track without sizes, because any other table would also need re-timing.
    if set(table) - TEXT_TABLES or b'stsz' not in table:
        # Message shown to the user.
        raise ValueError('A subtitle or chapter track has sample tables that cannot be re-timed')
    # The 'stsz' payload.
    sizes = table[b'stsz']
    # Uniform sample size (0 if sizes vary) and sample count.
    uniform, count = struct.unpack_from('>II', sizes, 4)
    # The decode-time table must cover the same number of samples.
    if sum(number for number, _ in _runs(table[b'stts'])) != count:
        # Message shown to the user.
        raise ValueError('The tables of a subtitle or chapter track disagree')
    # Either one repeated size, or the per-sample size list read starting at byte 12 ('>{count}I' = count unsigned 32-bit).
    sizes = [uniform] * count if uniform else list(struct.unpack_from(f'>{count}I', sizes, 12))
    # Expand 'stts' runs into one duration per sample.
    durations = [duration for number, duration in _runs(table[b'stts']) for _ in range(number)]
    # co64 holds 64-bit chunk offsets, stco 32-bit ones.
    wide = b'co64' in table
    # Pick whichever chunk-offset table exists.
    chunks = table[b'co64' if wide else b'stco']
    # Unpack the offsets, using 'Q' (64-bit) or 'I' (32-bit) per entry; the count is the 4-byte number at byte 4.
    chunks = struct.unpack_from(f'>{struct.unpack_from(">I", chunks, 4)[0]}{"Q" if wide else "I"}', chunks, 8)
    # 'stsc' rows (12 bytes: first chunk, samples per chunk, description number) say how many samples each chunk holds.
    runs = [struct.unpack_from('>III', table[b'stsc'], 8 + 12 * number)
            for number in range(struct.unpack_from('>I', table[b'stsc'], 4)[0])]
    # 'result' collects the output rows; 'decode' is the running decode time.
    result, decode = [], 0
    # Each stsc row applies from its first chunk (numbered from 1) until the next row starts.
    for position, (first, per_chunk, description) in enumerate(runs):
        # Last chunk covered by this row: just before the next row's first chunk, or the final chunk.
        last = runs[position + 1][0] - 1 if position + 1 < len(runs) else len(chunks)
        # Visit each chunk of the row (chunk numbers start at 1, the list at 0).
        for chunk in range(first - 1, last):
            # The first sample's file offset is the chunk's offset.
            offset = chunks[chunk]
            # Visit each sample in the chunk.
            for _ in range(per_chunk):
                # The overall sample number is how many have been listed so far.
                number = len(result)
                # Guard against tables that claim more samples than sizes or durations exist.
                if number >= len(sizes) or number >= len(durations):
                    # Message shown to the user.
                    raise ValueError('The tables of a subtitle or chapter track disagree')
                # Record the sample.
                result.append((decode, durations[number], offset, sizes[number], description))
                # The next sample in a chunk follows straight after this one.
                offset += sizes[number]
                # Advance the decode clock.
                decode += durations[number]
    # Everything must have lined up exactly.
    if len(result) != len(sizes) or len(sizes) != len(durations):
        # Message shown to the user.
        raise ValueError('The tables of a subtitle or chapter track disagree')
    # Hand back the list.
    return result


# Work out where each sample of a subtitle or chapter track goes after the pictures are re-timed, and drop samples
# that now last no time. Inputs: the track's boxes, the movie timescale and the 'moved' function from visible_map.
# Raises ValueError when the kept samples would leave a gap, not start with the video, or leave the track empty.
def retime_text_track(track, movie_scale, moved):
    """Where each sample of a subtitle or chapter track goes, as {kept, runs, duration, rate, ...}.

    The track ends up without an edit list, so its first kept sample must start at the beginning.
    """
    # The media timescale of the track, from its 'mdhd' header.
    rate = _timed(_children(track[b'mdia'])[b'mdhd'])[0]
    # How far its clock runs ahead of the presentation clock because of an existing edit list.
    offset = _offset(track, movie_scale, rate)
    # Samples kept, new (count, duration) runs, and where the previous kept sample ended in ticks.
    kept, runs, reached = [], [], 0
    # Go through every sample with its number.
    for number, (decode, duration, place, size, description) in enumerate(text_samples(track)):
        # Presentation time in seconds.
        time = Fraction(decode, rate) - offset
        # New start in ticks, via the mapping.
        start = round(moved(time) * rate)
        # New end in ticks.
        end = round(moved(time + Fraction(duration, rate)) * rate)
        # A sample that now lasts no time is dropped.
        if end <= start:
            # Skip it.
            continue
        # Kept samples must follow each other without a gap.
        if start != reached:
            # Message shown to the user.
            raise ValueError('A subtitle or chapter track would not start with the video, or would have a gap')
        # Remember where this sample ended.
        reached = end
        # Keep (sample number, file offset, size, description number).
        kept.append((number, place, size, description))
        # One new run of one sample with its new length.
        runs.append((1, end - start))
    # Nothing kept at all.
    if not kept:
        # Message shown to the user.
        raise ValueError('A subtitle or chapter track would be left empty')
    # Hand back the plan for this track; adjacent equal runs are merged.
    return {'kept': kept, 'runs': _merged(runs), 'duration': reached, 'rate': rate}


# Read a Nero 'chpl' chapter box. Output: (the bytes before the entries, [(start time in 100-nanosecond units, the
# one-byte title length plus title bytes)]). Raises ValueError if the box does not end exactly after the last entry.
# See https://developer.apple.com/documentation/quicktime-file-format/chapter_lists for QuickTime's own chapter lists.
def nero_chapters(box):
    """(what comes before the entries, [(start in 100 ns units, the title with its length)]) of a chpl box."""
    # Version 0 has a 4-byte header, any other version has 4 more reserved bytes.
    at = 8 if box[0] else 4
    # The entry count is one byte after the header; 'head' keeps the header bytes so they can be written back.
    count, at, head = box[at], at + 1, box[:at]
    # Output list.
    entries = []
    # Read each entry.
    for _ in range(count):
        # Each entry is an 8-byte start time then a 1-byte title length ('>QB').
        start, length = struct.unpack_from('>QB', box, at)
        # Keep the start and the title together with its length byte; the title follows 1 byte after the length position.
        entries.append((start, box[at + 8:at + 9 + length]))
        # Move to the next entry.
        at += 9 + length
    # Any leftover bytes mean the box is damaged.
    if at != len(box):
        # Message shown to the user.
        raise ValueError('The chapter list cannot be read')
    # Hand back header and entries.
    return head, entries


# Move every chapter start in a 'chpl' box with the 'moved' mapping. Of two chapters that now start together, only
# the later survives, because players cannot show two chapters at one time.
def retime_nero(box, moved):
    """The chapter list with every start moved. Of two that now start together, the later one stays."""
    # Read the old chapters.
    head, entries = nero_chapters(box)
    # New list.
    result = []
    # For each chapter.
    for start, title in entries:
        # 10,000,000 units of 100 ns per second: convert to seconds, move, convert back.
        new = round(moved(Fraction(start, 10_000_000)) * 10_000_000)
        # A chapter that now starts no later than the one before it replaces it.
        if result and result[-1][0] >= new:
            # Drop the earlier one.
            result.pop()
        # Add the moved chapter.
        result.append((new, title))
    # Write header, one-byte count, then each start as an unsigned 64-bit number followed by its title.
    return head + bytes([len(result)]) + b''.join(struct.pack('>Q', start) + title for start, title in result)


# Rebuild the video decode times so every edit has the same decode delay (exact-starts 4.12, E17 a). Needed because
# FFmpeg-based players show an edit late by as much as its decode delay exceeds that of the first edit.
# Raises ValueError (plain words) when pictures cannot be assigned to sections or new times would be invalid.
def decode_delay_tables(times, parts):
    """New decode times for the video, so that every edit has the same decode delay (4.12, E17 a).

    FFmpeg shows an edit late by as much as its decode delay (the edit's media time minus the decode time of the
    first picture, in stored order, that is shown inside it) exceeds that of the first edit. times is
    sample_times of the video: [(display time, duration)] in stored order. parts holds, for each section in
    order, (pictures, media, duration): its number of pictures, the display time of its first shown picture and
    how long its edit lasts, in the media's ticks.

    Only decode times and composition offsets change. Returns {stts: [(count, duration)], offsets: [composition
    offset of each picture], media: [each section's new edit media time], duration, delay}.
    """
    # found: the results so far; first: the index of the first picture of the current section in stored order.
    found, first = [], 0
    # One loop pass per section; the tuple is (picture count, media time of the first shown picture, edit duration).
    for count, media, duration in parts:
        # The display times of the pictures of this section.
        display = [time for time, _ in times[first:first + count]]
        # The same times in display order.
        order = sorted(display)
        # Pictures must be complete and no two may share a display time.
        if len(display) != count or not count or len(set(order)) != count:
            # Message shown to the user.
            raise ValueError('Two pictures of a section are shown at the same time, or pictures are missing')
        # Index (stored order) of the first picture at or after the first shown picture's time.
        at = next((number for number, time in enumerate(display) if time >= media), None)
        # The first shown picture must really exist.
        if at is None or media not in order:
            # Message shown to the user.
            raise ValueError('A section does not hold its first shown picture')
        # How much earlier than the first shown picture some hidden lead-in pictures sit.
        hidden = media - order[at]
        # How far a picture's display position lies after its stored position; reordering needs that much decode delay.
        reorder = max(placed - time for placed, time in zip(order, display))
        # Keep this section's facts.
        found.append((display, order, media, duration, hidden, reorder))
        # Move on to the next section's pictures.
        first += count
    # All the file's pictures must have been used.
    if first != len(times):
        # Message shown to the user.
        raise ValueError('The file does not hold the expected number of video pictures')
    # The common decode delay: the largest hidden-plus-reorder over all sections.
    delay = max(hidden + reorder for *_, hidden, reorder in found)
    # Output lists: new decode times, display times, edit media times, and where the previous edit ends in media time.
    decode, composed, media_times, end = [], [], [], 0
    # Rebuild section by section.
    for number, (display, order, media, duration, hidden, _) in enumerate(found):
        # Each picture's new decode time, in display order, so the section's own delay equals the common one.
        placed = [time - (delay - hidden) for time in order]
        # The first section starts at decode time 0.
        if number == 0:
            # Shift so the earliest decode time is 0.
            shift = -placed[0]
        # Later sections.
        else:
            # The media carries on where the edit before ends, so that the two can be one edit. Hidden pictures
            # come after that end instead, and decode times must always increase.
            # The largest of three lower limits on the shift.
            shift = max(end - media, end - order[0], decode[-1] + 1 - placed[0])
        # New decode times for this section.
        decode.extend(time + shift for time in placed)
        # New display times for this section.
        composed.extend(time + shift for time in display)
        # New media time at which this section's edit begins.
        media_times.append(media + shift)
        # Where this section's edit now ends.
        end = media + shift + duration
    # The last picture of the file lasts as long as pictures usually do.
    # Display order of the last section.
    order = found[-1][1]
    # Count the gaps between successive display times.
    steps = Counter(later - earlier for earlier, later in zip(order, order[1:]))
    # The most common gap, or the last picture's old duration when the section has one picture.
    last = steps.most_common(1)[0][0] if steps else times[-1][1]
    # Durations are the gaps between decode times, plus the guessed last one.
    durations = [later - earlier for earlier, later in zip(decode, decode[1:])] + [last]
    # Composition offset = display time minus decode time.
    offsets = [time - clock for time, clock in zip(composed, decode)]
    # Durations must be positive, offsets non-negative, and all must fit 32 bits.
    if min(durations) <= 0 or min(offsets) < 0 or max(durations + offsets) > LARGEST_32:
        # Message shown to the user.
        raise ValueError('The video decode times could not be rebuilt')
    # Return merged stts rows, offsets, edit media times, total duration and the common delay.
    return {'stts': _merged((1, each) for each in durations), 'offsets': offsets, 'media': media_times,
            'duration': sum(durations), 'delay': delay}


# Words 'clip N (name)' for messages; the name is added only when the section has one.
def _clip_name(number, section):
    # f-string with a conditional part.
    return f'clip {number}' + (f' ({section["name"]})' if section.get('name') else '')


# Name a sound codec as the app's messages give it, e.g. 'ac3' becomes 'AC-3'.
def sound_label(codec):
    """A codec's name as the app's messages give it."""
    # Lookup in a dict literal with a fallback via .get: PCM variants all become 'PCM', other names are upper-cased
    # with underscores turned into spaces.
    return {'ac3': 'AC-3', 'eac3': 'E-AC-3', 'truehd': 'TrueHD', 'opus': 'Opus', 'vorbis': 'Vorbis'}.get(
        codec, 'PCM' if str(codec).startswith('pcm_') else str(codec).upper().replace('_', ' '))


# For one sound track, work out each section's three positions in the track's sound played as one run, counted in
# sound samples: (first sample of the section, sample that belongs with the section's first shown picture, first
# sample that can be used). The last is one packet later when the section's first packet follows cut sound.
# Inputs: sections (see section_starts for the keys) and the sound track's number. Output: a list of triples.
def sound_positions(sections, number):
    """For one sound track, [(first sample M, sample p that belongs with the first shown picture, first usable
    sample R)] of each section, counted over the track's packets as one run."""
    # Output list and the running start of the next section's sound in the one run.
    result, before = [], 0
    # One pass per section.
    for section in sections:
        # The facts for this sound track of this section.
        sound = section['sound'][number]
        # Section start, then start minus 'lead' (seconds of lead times the sample rate gives samples).
        result.append((before, before - sound['lead'] * sound['rate'],
                       before + (sound['frame'] if sound['cut'] else 0)))
        # Move the running start on by this section's whole sound.
        before += sound['packets'] * sound['frame']
    # Hand back the triples.
    return result


# For each sound track, how many seconds later in the sound than section k's first picture the next section's sound
# is reached: the difference of the 'belongs with' positions, divided by the sample rate. Output: one Fraction per track.
def _sound_steps(sections, positions, k):
    """For each sound track, how far on from section k's first picture its own sound reaches the next section's."""
    # List comprehension over the tracks; positions[number] holds that track's triples (index 1 = belongs-with position).
    return [(track[k + 1][1] - track[k][1]) / sections[k]['sound'][number]['rate']
            for number, track in enumerate(positions)]


# For a join with a drift limit (D-496): how long a section's pictures are shown, from how far each sound track reaches the next
# section's sound. Never longer than the section plus HOLD_LIMIT, and never shorter than the section less its last picture's
# own shown time (less one IN_STEP), so that the last picture is still shown; sound that stops before that is left early and the
# drift check measures it. Inputs: the section, the list of steps (seconds, one per track). Output: seconds (Fraction).
def _limited_length(section, steps):
    """Shown length of a section under a drift limit: the shortest sound step, kept between the section less its last
    picture's time and the section plus HOLD_LIMIT."""
    # The most the last picture can give up and still be shown (never below 0).
    spare = max(section.get('last', Fraction(0)) - IN_STEP, Fraction(0))
    # No sound tracks: the plain length; otherwise the shortest step, capped above and floored below.
    return section['length'] if not steps else max(min(min(steps), section['length'] + HOLD_LIMIT), section['length'] - spare)


# From the section facts alone, work out how long each section's pictures must be shown. Rule (D-064, exact-starts
# 4.12): until the shortest sound track reaches the next section's sound, but at most HOLD_LIMIT longer than the
# section; the last section keeps its own length. Output: a list of lengths in seconds (Fractions), one per section.
# Raises ValueError when a section's last picture would not be shown at all. With limit above 0 (D-496) no ValueError: the
# length is limited instead (see _limited_length).
def shown_for(sections, limit=0):
    """How long each section's pictures must be shown, from the section facts alone: until the shortest sound track
    reaches the next section's sound, at most HOLD_LIMIT longer than the section; the last section its own length.
    Raises ValueError when that would leave a section's last picture unshown (limit 0 only).
    """
    # Positions for each of the sound tracks (every section holds the same number of tracks).
    positions = [sound_positions(sections, number) for number in range(len(sections[0]['sound']))]
    # One shown-length per section except the last.
    lengths = []
    # Visit every section but the last, numbering from 0.
    for k, section in enumerate(sections[:-1]):
        # How far on the sound of each track reaches the next section's.
        steps = _sound_steps(sections, positions, k)
        # With a drift limit the length is limited, never refused.
        if limit > 0:
            # Remember it.
            lengths.append(_limited_length(section, steps))
            # Next section.
            continue
        # The shortest track decides, capped at the section length plus HOLD_LIMIT; with no sound tracks use the length.
        length = min(min(steps), section['length'] + HOLD_LIMIT) if steps else section['length']
        # Shorter than the section's length by more than its allowed last-picture time (or one IN_STEP) loses a picture.
        if length < section['length'] - max(section.get('last', Fraction(0)), IN_STEP):
            # Message shown to the user.
            raise ValueError(f'Section {k + 1} would lose its last picture')
        # Remember the length.
        lengths.append(length)
    # The last section is shown for its own length.
    return lengths + [sections[-1]['length']]


# Work out where each section's pictures start so that they sit where their own sound plays (exact-starts 4.12).
# Output: (starts, total): each section start and the length of the whole video, in ticks of 1/scale seconds.
# Raises LayoutError when a sound track would have a gap longer than allowed between two sections, ValueError when
# sections have different numbers of sound tracks. With limit above 0 (D-496) a sound track that stops early never raises
# here: the pictures are limited instead (see _limited_length) and the drift check measures what is left.
def section_starts(sections, scale, limit=0):
    """Where each section's pictures start, placed where their own sound plays (4.12).

    sections holds, in order, {name, length, last, sound}: the seconds each lasts from its first shown picture,
    the seconds its last picture is shown and, for each sound track, {rate, packets, frame, lead, cut}. scale is
    the video's clock. Returns (starts, total): each section's start and the length of the video, in ticks. A
    section whose sound runs out less than one picture before its pictures do ends its last picture that much
    early (D-064). Raises LayoutError when a sound track would have a longer gap between two sections.
    """
    # The exact starts, then each rounded once to whole ticks.
    exact = exact_section_starts(sections, scale, limit)
    # Each start is rounded once, from the exact total, so that rounding cannot add up.
    # Round each exact start to whole ticks.
    starts = [round(time * scale) for time in exact]
    # Total length = last start plus the last section's length, in ticks.
    return starts, starts[-1] + round(sections[-1]['length'] * scale)


# Work out each section's exact start in seconds (the part of section_starts before the rounding). Inputs: the sections, the
# clock (only its tick, which sets how much shortfall is ignored) and the drift limit in milliseconds (0 = off, D-496).
# Output: a list of Fractions, the first 0. Raises as section_starts does.
def exact_section_starts(sections, scale, limit=0):
    """Each section's exact start in seconds, placed where its own sound plays (4.12)."""
    # Number of sound tracks, from the first section.
    tracks = len(sections[0]['sound'])
    # Every section must hold the same number of tracks.
    if any(len(section['sound']) != tracks for section in sections):
        # Message shown to the user.
        raise ValueError('The file does not hold the expected sound tracks')
    # Positions in the single run of each sound track.
    positions = [sound_positions(sections, number) for number in range(tracks)]
    # One tick as an exact fraction of a second.
    tick = Fraction(1, scale)
    # Exact start times in seconds; the first section starts at 0.
    exact = [Fraction(0)]
    # Look at each join (a pair of neighbouring sections), numbering the earlier one k.
    for k, section in enumerate(sections[:-1]):
        # The earlier section's nominal length in seconds.
        length = section['length']
        # How far each sound track reaches towards the next section.
        steps = _sound_steps(sections, positions, k)
        # With a drift limit the pictures are limited, never refused (D-496).
        if limit > 0:
            # Next start = this start + the limited length.
            exact.append(exact[-1] + _limited_length(section, steps))
            # Next join.
            continue
        # How much shorter the shortest sound is than the pictures (0 when there is no sound track).
        short = length - min(steps) if steps else 0
        # More than one tick short means the pictures would outlast the sound.
        if short > tick:
            # The track whose sound runs out first.
            number = steps.index(min(steps))
            # That track's facts in this section, and the next section's lead (late start) for it.
            sound, later = section['sound'][number], sections[k + 1]['sound'][number]['lead']
            # Seconds at which this section's own sound ends, counted from its first picture.
            ends = Fraction(sound['packets'] * sound['frame'], sound['rate']) + sound['lead']
            # The next section's sound starts late and this section's sound ends within a tick of its pictures: unfixable.
            if later > 0 and ends >= length - tick:
                # Message shown to the user (reads as 'the sound of clip 2 starts N ms after its pictures do').
                raise LayoutError(f'the sound of {_clip_name(k + 2, sections[k + 1])} starts {_whole_ms(short)} ms '
                                  'after its pictures do')
            # The last picture can end early only while some of its time is left, so that it is still shown.
            # Take the last picture's own shown time (0 when none is recorded).
            last = section.get('last', Fraction(0))
            # More shortfall than the last picture can give up cannot be hidden.
            if short > last - IN_STEP:
                # Start the explanation with this section's shortfall.
                reason = f'the sound of {_clip_name(k + 1, section)} stops {_whole_ms(short)} ms before its pictures do'
                # When the next section's sound also starts late, say so as well.
                if later > 0:
                    # Part of the shortfall is the next section's own late start.
                    reason = (f'the sound of {_clip_name(k + 1, section)} stops {_whole_ms(length - ends)} ms before '
                              f'its pictures do and that of {_clip_name(k + 2, sections[k + 1])} starts '
                              f'{_whole_ms(later)} ms after its own')
                # Say how far over the last picture's time the shortfall is, when both causes apply.
                if last and later > 0:
                    # Both causes apply: add the total shortfall and compare it with how long the last picture is shown.
                    reason += (f', {_whole_ms(short)} ms in all, longer than the last picture before the join is '
                               f'shown ({_whole_ms(last)} ms)')
                # Or, when only this section stops early, say the last picture is shown for less time than that.
                elif last:
                    # Only this section's own sound is short: name how long the last picture is shown.
                    reason += f', longer than its last picture is shown ({_whole_ms(last)} ms)'
                # Refuse the join with the explanation.
                raise LayoutError(reason)
        # Next start = this start + shown length, capped at length plus HOLD_LIMIT; with no sound tracks the plain length.
        exact.append(exact[-1] + (min(min(steps), length + HOLD_LIMIT) if steps else length))
    # The exact starts.
    return exact


# D-496: how many whole sound packets of each section a track keeps so that, played as one unbroken run, each section's
# sound lands as close as it can to where its pictures start. Packets are only ever taken from the END of a section's sound
# (its overrun plus at most half a packet) and the part left over is carried into the next join, so the error never adds up:
# at every join it is at most half a packet, whatever happened before. A tie keeps the packet (the sound is then late rather
# than early). The last section keeps everything. Inputs: the sections (see section_starts), the sound track's number, each
# section's start (ticks of 1/scale second; a Fraction of seconds with scale 1 is allowed, so a forecast can be exact) and
# scale. Output: {keep [packets kept in each section], errors [seconds, one per join: + the sound is late, - early],
# worst (seconds, largest size of an error), exact (True when the track is already in step within IN_STEP and nothing is
# taken out)}. Raises ValueError for sound of mixed rates or frame lengths.
def sound_trims(sections, number, starts, scale):
    """Whole packets each section keeps so that the track, played as one run, stays within half a packet of its pictures."""
    # This track's facts, one per section.
    parts = [section['sound'][number] for section in sections]
    # Sets of the distinct sample rates and distinct frame (packet) lengths found.
    rates, frames = {part['rate'] for part in parts}, {part['frame'] for part in parts}
    # Mixed rates or frame lengths cannot be played as one run.
    if len(rates) != 1 or len(frames) != 1:
        # Message shown to the user.
        raise ValueError('The sections hold sound of different rates or frame lengths')
    # Pull the single value out of each set.
    rate, frame = rates.pop(), frames.pop()
    # Positions in the run of everything the track holds.
    positions = sound_positions(sections, number)
    # Packets each section holds.
    counts = [part['packets'] for part in parts]
    # Where the first section's sound belongs (samples of the run).
    first = positions[0][1]
    # For every section, how many seconds its sound lies after its pictures (+ late).
    off = [(place - first) / rate - Fraction(start, scale) for (_, place, _), start in zip(positions, starts)]
    # Already in step everywhere: nothing is taken out and today's rule applies.
    if all(abs(value) <= IN_STEP for value in off):
        # Keep everything; the errors are those within a millisecond.
        return {'keep': counts, 'errors': off[1:], 'worst': max((abs(value) for value in off), default=Fraction(0)),
                'exact': True}
    # Packets kept, errors found, and where the next section's first packet falls in the kept run (samples).
    keep, errors, at = [], [], Fraction(0)
    # One join at a time.
    for k in range(len(sections) - 1):
        # Where the next section's first packet must fall for its sound to play with its pictures (samples).
        wanted = first + Fraction(starts[k + 1], scale) * rate + parts[k + 1]['lead'] * rate
        # Whole packets nearest to that; a tie keeps the packet; at least one and at most what the section holds.
        packets = max(1, min(counts[k], math.floor((wanted - at) / frame + Fraction(1, 2))))
        # Move on by what was kept.
        keep.append(packets)
        at += packets * frame
        # How far off that leaves the next section's sound, in seconds (+ late).
        errors.append((at - wanted) / rate)
    # The last section keeps all it has.
    keep.append(counts[-1])
    # Hand back the facts.
    return {'keep': keep, 'errors': errors, 'worst': max((abs(value) for value in errors), default=Fraction(0)),
            'exact': False}


# The sample ranges a track gives up when it keeps the first keep[k] packets of section k: [(first, end)], counted over all the
# packets of the track as the file stores them. Inputs: packets in each section and packets kept in each. Output: a list.
def dropped_ranges(counts, keep):
    """[(first, end)] ranges of the samples left out when each section keeps only its first keep[k] packets."""
    # Output and the first sample of the section being looked at.
    ranges, before = [], 0
    # Each section with the number it holds and keeps.
    for held, kept in zip(counts, keep):
        # Something is left out at the end of this section.
        if kept < held:
            # The samples after the kept ones.
            ranges.append((before + kept, before + held))
        # The next section starts after this one's last stored packet.
        before += held
    # Hand back the list.
    return ranges


# The words for a track's sound in a message: its label when the caller gave one (e.g. 'Dolby Digital'), otherwise the codec's name.
def _sound_words(sound):
    # The caller's label, or the codec's name.
    return sound.get('label') or sound_label(sound['codec'])


# HARD_CAP_MS: the most the sound may be LATE (after its picture), in milliseconds, in an MP4 or MOV join, whatever the person sets or agrees to; the
# same number as JOIN_DRIFT_HARD_CAP in remux_helper.py. EARLY_CAP_MS: the most it may be EARLY (before its picture); people notice early sound
# sooner than late sound (D-497, owner, 21 December 2026). Plus means late, minus means early.
HARD_CAP_MS = 100
EARLY_CAP_MS = 60


# cap_breach: the join whose drift is further out than the person's limit allows, with the caps that always apply (D-497). Inputs: the error in
# seconds at each join (plus late, minus early) and the limit in milliseconds. Output: the index of the worst offending join, or None. Late sound
# may be out by the limit (at most 100 ms); early sound by the limit but never more than 60 ms.
def cap_breach(errors, limit):
    # The offending joins, with how far over their own allowance each is.
    over = [(abs(error) - Fraction(min(limit, EARLY_CAP_MS) if error < 0 else min(limit, HARD_CAP_MS), 1000), index)
            for index, error in enumerate(errors)
            if abs(error) > Fraction(min(limit, EARLY_CAP_MS) if error < 0 else min(limit, HARD_CAP_MS), 1000)]
    # None over: fine; otherwise the one that is furthest over.
    return max(over)[1] if over else None


# beyond_cap: whether an error is past the cap for its direction, whatever the person's limit (D-497). Input: error in seconds. Output: bool.
def beyond_cap(error):
    # Early beyond 60 ms or late beyond 100 ms.
    return abs(error) > Fraction(EARLY_CAP_MS if error < 0 else HARD_CAP_MS, 1000)


# The complete refusal for a join whose predicted drift is over the limit (D-496). Inputs: the sections, the sound track's number,
# the index of the later clip of the join, the error in seconds (+ late, - early) and the limit in milliseconds. Output: text.
def drift_refusal(sections, number, index, error, limit):
    """The plain-English refusal for sound that would be further out of step than the limit allows."""
    # The track's facts in the clip that is out.
    sound = sections[index]['sound'][number]
    # Say how far and which way, against its pictures.
    # The caps are not Settings values: they can never be raised (D-497). Early sound is capped at 60 ms, late sound at 100 ms.
    cap = EARLY_CAP_MS if error < 0 else HARD_CAP_MS
    # The limit is itself at or above the cap of this direction, so the cap is what refuses.
    if limit >= cap:
        # Say so.
        return (f'Joining into MP4 or MOV would put the {_sound_words(sound)} sound of {_clip_name(index + 1, sections[index])} '
                f'{_whole_ms(abs(error))} ms {"early" if error < 0 else "late"} against its pictures, more than the {cap} ms '
                f'{"early" if error < 0 else "late"} that MeedyaMuxer ever allows. Choose MKV. Nothing was saved.')
    return (f'Joining into MP4 or MOV would put the {_sound_words(sound)} sound of {_clip_name(index + 1, sections[index])} '
            f'{_whole_ms(abs(error))} ms {"early" if error < 0 else "late"} against its pictures, more than the {limit} ms '
            'allowed in Settings, Joining. Choose MKV, or raise the limit. Nothing was saved.')


# The sentence about drift shown at the check and in the Run Log (D-496). Inputs: the largest drift in seconds, the words naming the
# track (e.g. 'French, Dolby Digital'), the clip it is from (counted from 1) and the limit in milliseconds. Output: text.
def drift_summary(worst, words, clip, limit):
    """The plain-English sentence about how far the sound can be from its pictures after the join."""
    # The sentence.
    return ('MP4 and MOV keep each sound track as one unbroken stream, so after a join the sound can be slightly off its pictures: '
            f'here up to {_whole_ms(worst)} ms ({words}, from clip {clip}). People notice from about 45 ms; your limit in Settings is '
            f'{limit} ms. Choose MKV to keep it exact.')


# Work out the edits of one sound track against the sections' starts. Output: {edits [(ticks, media time or -1)],
# runs (True when one edit plays the whole track), overrun (seconds the track runs past the pictures in all),
# rounding (largest rounding in seconds)}. Raises LayoutError when the sound cannot be lined up (this app handles
# PCM-like one-edit tracks and AAC; any other codec with a gap is refused) and ValueError for mixed rates.
def sound_layout(sections, number, starts, total, scale, limit=0):
    """The edits of one sound track against the sections' starts, as {edits, runs, overrun, rounding}.

    A track whose own run puts every section's sound where its pictures start gets one edit. Any other track runs
    past the pictures somewhere: AAC gets one edit per section, and overrun says by how much it runs past in all,
    in seconds. Any other codec is refused, unless limit (milliseconds, D-496) is above 0: then whole packets at the
    end of a section's sound are left out so that the track plays as one unbroken run, as close to its pictures as
    it can, and the result also holds trims (see sound_trims); more drift than the limit raises DriftError.
    """
    # This track's facts, one per section.
    parts = [section['sound'][number] for section in sections]
    # Sets of the distinct sample rates and distinct frame (packet) lengths found.
    rates, frames = {part['rate'] for part in parts}, {part['frame'] for part in parts}
    # Mixed rates or frame lengths cannot be played as one run.
    if len(rates) != 1 or len(frames) != 1:
        # Message shown to the user.
        raise ValueError('The sections hold sound of different rates or frame lengths')
    # Pull the single value out of each set.
    rate, frame = rates.pop(), frames.pop()
    # Positions in the one-run layout.
    positions = sound_positions(sections, number)
    # Total samples of this track's sound in the run.
    held = sum(part['packets'] for part in parts) * frame
    # Where the first section's sound belongs and its first usable sample.
    first, usable = positions[0][1], positions[0][2]
    # For every section, how many seconds its sound lies ahead of its pictures; tuple unpacking picks the middle value.
    off = [(p - first) / rate - Fraction(start, scale) for (_, p, _), start in zip(positions, starts)]
    # With a drift limit, a track other than AAC that is out of step plays as one run with packets left out (D-496).
    trimmed = None
    # Only a track that is out of step, only above 0, never AAC (which keeps its edit lists).
    if limit > 0 and parts[0]['codec'] != 'aac' and any(abs(value) > IN_STEP for value in off):
        # Which packets to keep, and the error each join is left with.
        trimmed = sound_trims(sections, number, starts, scale)
        # More drift than the person allows: refuse, in plain words.
        k = cap_breach(trimmed['errors'], limit)
        # One join is.
        if k is not None:
            # Which join, and which way: the worst one.
            # The sound of the later clip of that join.
            raise DriftError(drift_refusal(sections, number, k + 1, trimmed['errors'][k], limit))
        # What the track now holds in the one run.
        held = sum(trimmed['keep']) * frame
    # If every section is within IN_STEP (or the packets were taken out), one edit suffices.
    if trimmed or all(abs(value) <= IN_STEP for value in off):
        # The media start and a leading empty edit of 0 ticks.
        media, opening = round(first), 0
        # The sound cannot start before its first usable sample.
        if media < usable:
            # The sound starts after the first picture: the one empty edit a track may have.
            # The empty edit lasts as long as the delay, in ticks; media starts at the first usable sample.
            opening, media = round((usable - first) / rate * scale), usable
        # The start must fall inside the first section's own sound.
        if not media < parts[0]['packets'] * frame:
            # Message shown to the user.
            raise LayoutError(f'the sound of {_clip_name(1, sections[0])} holds nothing where its first picture is '
                              'shown')
        # Duration: until the video ends or the sound runs out, in whole ticks (floor).
        duration = min(total - opening, math.floor(Fraction(held - media, rate) * scale))
        # A non-positive duration cannot play.
        if duration <= 0:
            # Message shown to the user.
            raise LayoutError(f'the sound of {_clip_name(1, sections[0])} is too short to be lined up with its '
                              'pictures')
        # One edit (plus the empty one when there is one), played as a single run.
        laid = {'edits': ([(opening, -1)] if opening else []) + [(duration, media)], 'runs': True,
                'overrun': Fraction(0), 'rounding': Fraction(0)}
        # Packets were taken out: say which, and what that leaves.
        if trimmed:
            # The packets kept, the errors and the largest one.
            laid.update(keep=trimmed['keep'], errors=trimmed['errors'], worst=trimmed['worst'])
        # Hand back the edits.
        return laid
    # The codec name of the first section's sound (all sections of one track share it).
    codec = parts[0]['codec']
    # Packet-based edits per section are only possible for AAC.
    if codec != 'aac':
        # Find the first section whose sound is out of step.
        k = next(index for index, value in enumerate(off) if abs(value) > IN_STEP)
        # Describe the direction ('runs past' or 'stops before') the pictures.
        words, side = ('runs', 'past') if off[k] > 0 else ('stops', 'before')
        # The section before the out-of-step join.
        before = sections[k - 1]
        # The pictures may have ended early because another track's sound stops first.
        # True when this is the 'runs past' case and the pictures were shortened.
        early = off[k] > 0 and Fraction(starts[k] - starts[k - 1], scale) < before['length'] - IN_STEP
        # Explanation added to the message in that case.
        cause = ' (which end early because another of its sound tracks stops first)' if early else ''
        # Refuse with a plain explanation naming the codec.
        raise LayoutError(f'the {sound_label(codec)} sound of {_clip_name(k, before)} {words} '
                          f'{_whole_ms(abs(off[k]))} ms {side} its pictures{cause}, which this app cannot yet line '
                          'up in MP4 or MOV')
    # AAC: place the sound edit by edit.
    try:
        # Add each section's name to its sound facts and ask place_sound for the edits.
        edits, rounding, _ = place_sound([dict(part, name=section.get('name'))
                                          for part, section in zip(parts, sections)], starts, total, scale, rate)
    # place_sound reports problems as ValueError; turn them into LayoutError for the caller.
    except ValueError as error:
        # Chain the original error so the cause is kept.
        raise LayoutError(str(error)) from error
    # How far its own run passes the pictures, added over the joins.
    # Sum over each join of (sound advance minus picture advance), never below zero.
    overrun = sum((max((positions[k + 1][1] - positions[k][1]) / rate - Fraction(starts[k + 1] - starts[k], scale),
                       Fraction(0)) for k in range(len(sections) - 1)), Fraction(0))
    # Report edits, whether the track plays as one run (False here), the total overrun and the worst rounding.
    return {'edits': edits, 'runs': False, 'overrun': overrun, 'rounding': rounding}


# Plan the whole sound-led layout of a joined file (exact-starts 4.12). Inputs: movie, the list of (name, payload) boxes
# in moov (from library.mp4_movie_index), and sections. Output: a plan dict (keys listed below) used by apply_edits,
# verify_join_edits and the caller's reports. Raises ValueError and LayoutError with plain-English messages when the
# file's tracks cannot be re-timed or the sections cannot be lined up.
def plan_join_edits(movie, sections, limit=0):
    """Plan the sound-led layout of a joined file (4.12). movie is the list of boxes in moov.

    sections holds, in order, {name, pictures, lead_in, length, last, sound}: the number of video pictures, how many
    at the start stay hidden, the seconds the section lasts from its first shown picture, and for each sound
    track in movie order {codec, rate, packets, frame, lead, cut}. frame is the samples one packet holds (1 for
    PCM, where packets counts samples), lead is the seconds from the first shown picture to the section's first
    sound packet, and cut says that packet follows sound that was cut away.

    Subtitle and chapter tracks, and the chapter list in the movie's user data, are moved with the pictures.

    Returns {scale, total, starts (seconds), holds (seconds), edits, visible (video samples shown), video, timing,
    samples, aligned [(sound track, seconds it runs past)], rounding, text, sections (old start, new start, length
    and hidden time of each), pictures (the times of each section's shown pictures from its first), chapters (the new
    chapter list, or None)}.

    With limit (milliseconds, D-496) above 0 a sound track that cannot be lined up exactly plays as one unbroken run with
    whole packets at the end of a section's sound left out: samples then holds the packets kept, dropped the sample
    ranges [(first, end)] left out of each such track, and drift {limit, worst (seconds), tracks {number: [error of each
    join]}, cuts [(track, section, seconds left out)]}.
    """
    # Every track with its position, handler and boxes.
    tracks = _tracks(movie)
    # Exactly one video track is expected; the other kinds are sound and text.
    pictures = [entry for entry in tracks if entry[1] == b'vide']
    # Sound tracks.
    sounds = [entry for entry in tracks if entry[1] == b'soun']
    # Anything but exactly one video track is not supported.
    if len(pictures) != 1:
        # Message shown to the user.
        raise ValueError('The file does not hold exactly one video track')
    # Subtitle and chapter tracks that can be re-timed.
    texts = [entry for entry in tracks if _is_text(entry[1], entry[2])]
    # Every track must be one of the three kinds.
    if len(sounds) + len(texts) + 1 != len(tracks):
        # Message shown to the user.
        raise ValueError('The file has a track that cannot be re-timed')
    # Each section must list one sound entry per sound track.
    if any(len(section['sound']) != len(sounds) for section in sections):
        # Message shown to the user.
        raise ValueError('The file does not hold the expected sound tracks')
    # Position of the video track in the movie box.
    position, _, video = pictures[0]
    # Timescale of the movie header 'mvhd' (ticks per second of movie time).
    movie_scale = _timed(dict(movie)[b'mvhd'])[0]
    # Timescale of the video's own media clock.
    scale = _timed(_children(video[b'mdia'])[b'mdhd'])[0]
    # An edit list this writer cannot account for is refused before anything is planned.
    # The seconds by which the video's media clock leads (an existing lead-in).
    video_offset = _offset(video, movie_scale, scale)
    # Display time and duration of each video sample.
    times = sample_times(video)
    # The sections' picture counts must add up to the track's samples.
    if sum(section['pictures'] for section in sections) != len(times):
        # Message shown to the user.
        raise ValueError('The file does not hold the expected number of video pictures')
    # Place each section's pictures where their sound plays.
    starts, total = section_starts(sections, scale, limit)
    # A section's hold is negative where its last picture ends early.
    # The duration of each section's edit: from its start to the next one's (or to the total).
    durations = [later - earlier for earlier, later in zip(starts, starts[1:] + [total])]
    # Collected facts: shown samples, first-shown media times, hidden-picture seconds, picture times, running sample index.
    shown, firsts, unseen, relative, first = [], [], [], [], 0
    # One pass per section with its edit duration.
    for section, duration in zip(sections, durations):
        # Picture count and number of hidden lead-in pictures.
        count, hidden = section['pictures'], section.get('lead_in', 0)
        # The section's pictures in stored order.
        part = times[first:first + count]
        # Hidden lead-in must be fewer than the pictures.
        if not 0 <= hidden < len(part):
            # Message shown to the user.
            raise ValueError('A section has fewer pictures than its lead-in')
        # Media time of the first shown picture: sort the display times and skip the hidden ones.
        begin = sorted(time for time, _ in part)[hidden]
        # A picture before the start of the media timeline is not allowed.
        if begin < 0:
            # Message shown to the user.
            raise ValueError('A section would start before the video does')
        # Sample indexes of the pictures that are shown.
        visible = [first + number for number, (time, _) in enumerate(part) if time >= begin]
        # The shown count must match, and every shown picture must fall inside the edit.
        if len(visible) != count - hidden or any(times[number][0] >= begin + duration for number in visible):
            # Message shown to the user.
            raise ValueError('A section is shorter than its pictures')
        # Remember the first shown picture's media time.
        firsts.append(begin)
        # Seconds of hidden lead-in (earliest picture to first shown picture).
        unseen.append(Fraction(begin - min(time for time, _ in part), scale))
        # Display times of the shown pictures, relative to the first.
        relative.append(sorted(Fraction(times[number][0] - begin, scale) for number in visible))
        # Add the visible samples.
        shown.extend(visible)
        # Next section's first sample.
        first += count
    # Rebuild the video decode times so each edit has the same decode delay.
    tables = decode_delay_tables(times, [(section['pictures'], begin, duration)
                                         for section, begin, duration in zip(sections, firsts, durations)])
    # Merge sections' edits into a list; start with nothing.
    edits = []
    # One duration/media pair per section.
    for duration, media in zip(durations, tables['media']):
        # Where the media carries straight on, the two are one edit.
        # Compare the previous edit's end in media time with the new media start.
        if edits and edits[-1][1] + edits[-1][0] == media:
            # Extend the previous edit.
            edits[-1] = edits[-1][0] + duration, edits[-1][1]
        # Otherwise add a new edit.
        else:
            # Append the pair.
            edits.append((duration, media))
    # Gather the plan: keys scale, total, starts, holds, edits per track position, visible video samples, video tables, and
    # empty slots for sound timing, samples, aligned tracks and rounding that the sound loop below fills.
    plan = {'scale': scale, 'total': total, 'starts': [Fraction(start, scale) for start in starts],
            'holds': [Fraction(duration, scale) - section['length']
                      for section, duration in zip(sections[:-1], durations)],
            'edits': {position: edits}, 'visible': {position: shown}, 'video': {position: tables},
            'timing': {}, 'samples': {}, 'aligned': [], 'rounding': Fraction(0), 'limit': limit, 'dropped': {},
            'drift': {'limit': limit, 'worst': Fraction(0), 'tracks': {}, 'cuts': []}}
    # For each section: (old start in seconds, new start, length, hidden seconds), used by visible_map.
    plan['sections'] = [(Fraction(begin, scale) - video_offset, Fraction(start, scale), Fraction(duration, scale),
                         hidden) for begin, start, duration, hidden in zip(firsts, starts, durations, unseen)]
    # When each shown picture of a section comes, counted from its first.
    # Store the picture times.
    plan['pictures'] = relative
    # Build the time-mapping function for chapters and subtitles.
    moved = visible_map(plan['sections'])
    # Re-time each text track (subtitles and chapters).
    plan['text'] = {other: retime_text_track(boxes, movie_scale, moved) for other, _, boxes in texts}
    # Find the Nero chapter list ('chpl') inside the movie's 'udta' (user data) box.
    lists = [_children(payload)[b'chpl'] for kind, payload in movie
             if kind == b'udta' and b'chpl' in _children(payload)]
    # Move its chapter starts; None when the file has no chapter list.
    plan['chapters'] = retime_nero(lists[0], moved) if lists else None
    # Plan each sound track.
    for number, (other, _, boxes) in enumerate(sounds):
        # The sound track's media timescale (its sample rate).
        rate = _timed(_children(boxes[b'mdia'])[b'mdhd'])[0]
        # This track's facts per section.
        parts = [section['sound'][number] for section in sections]
        # Every section must use the track's rate.
        if any(part['rate'] != rate for part in parts):
            # Message shown to the user.
            raise ValueError('The sound track counts time at another rate than its samples')
        # Called for its error only: an edit list this writer cannot combine is refused.
        _offset(boxes, movie_scale, rate)
        # Packet counts per section.
        counts = [part['packets'] for part in parts]
        # The stts table must hold exactly as many samples as the sections list.
        if sum(count for count, _ in _runs(_table(boxes)[b'stts'])) != sum(counts):
            # Message shown to the user.
            raise ValueError('The file does not hold the expected number of sound packets')
        # Work out this track's edits.
        laid = sound_layout(sections, number, starts, total, scale, limit)
        # Samples per packet.
        frame = parts[0]['frame']
        # Packets kept in each section: all of them unless the layout took packets out (D-496).
        counts = laid.get('keep', counts)
        # Remember the sound track's edits.
        plan['edits'][other] = laid['edits']
        # The track's rebuilt time table: one run of equal packets, and the track's total length.
        plan['timing'][other] = [(sum(counts), frame)], sum(counts) * frame
        # Packet counts for each section.
        plan['samples'][other] = counts
        # Packets were taken out of this track: which samples, and what that leaves.
        if 'keep' in laid:
            # The samples left out, over all the packets the file stores for this track.
            plan['dropped'][other] = dropped_ranges([part['packets'] for part in parts], laid['keep'])
            # The error at each join, and the worst of all tracks.
            plan['drift']['tracks'][number] = laid['errors']
            plan['drift']['worst'] = max(plan['drift']['worst'], laid['worst'])
            # What was left out at the end of each section, in seconds.
            plan['drift']['cuts'].extend((number, k, Fraction((part['packets'] - kept) * frame, parts[0]['rate']))
                                         for k, (part, kept) in enumerate(zip(parts, laid['keep'])) if kept < part['packets'])
        # Keep the worst rounding of any track.
        plan['rounding'] = max(plan['rounding'], laid['rounding'])
        # A track whose edits are per section runs past the pictures.
        if not laid['runs']:
            # Record the track and by how much.
            plan['aligned'].append((number, laid['overrun']))
    # Hand back the plan.
    return plan


# Rewrite a sound track's 'mdia' box with the new media duration and the new one-run 'stts' time table.
# Inputs: the media box payload, the new stts runs, the new media duration in the media's ticks. Output: bytes.
# Raises ValueError when the duration will not fit a version-0 (32-bit) header.
def _retimed(payload, runs, duration, dropped=()):
    """A sound track's media box with its true sample durations; dropped lists sample ranges [(first, end)] left out (D-496)."""
    # Boxes rebuilt one by one.
    result = []
    # Visit each child box of the media box.
    for name, value in library.atoms(payload):
        # The media header 'mdhd' carries the duration.
        if name == b'mdhd':
            # Get the position of the duration in the header.
            _, _, place = _timed(value)
            # Version 1 has a 64-bit duration, version 0 a 32-bit one.
            form = '>Q' if value[0] == 1 else '>I'
            # A 32-bit field cannot hold a larger value.
            if form == '>I' and duration > LARGEST_32:
                # Message shown to the user.
                raise ValueError('A track is too long for its header')
            # Replace the old duration bytes with the new ones.
            value = value[:place] + struct.pack(form, duration) + value[place + struct.calcsize(form):]
        # 'minf' holds the sample table with the time table.
        elif name == b'minf':
            # Rebuild minf: for each child of minf, a 'stbl' is rebuilt and anything else (such as the media handler or data info) is copied.
            value = b''.join(library.box(kind, _retimed_stbl(child, runs, dropped) if kind == b'stbl' else child)
                             for kind, child in library.atoms(value))
        # Write the (possibly changed) box.
        result.append(library.box(name, value))
    # Join them.
    return b''.join(result)


# A sound track's sample table (the payload of its 'stbl' box) with the new time table and, when samples are left out, the sizes,
# chunk layout and chunk offsets without them. Inputs: the payload, the time table runs and the sample ranges left out.
# Output: bytes.
def _retimed_stbl(payload, runs, dropped):
    """A sample table with the new time table, and without the samples in dropped."""
    # Tables that change when samples are left out, and the chunk offset box that replaces the old one.
    changed, offsets = (_without_samples(dict(library.atoms(payload)), dropped) if dropped else ({}, None))
    # Rebuild child by child.
    result = []
    # Visit each child of the sample table.
    for inner, held in library.atoms(payload):
        # The chunk offset box is replaced by the new one.
        if offsets and inner in (b'stco', b'co64'):
            # The new offsets, under the name that fits them.
            result.append(library.box(*offsets))
        # The time table is always rebuilt; the other changed tables only when samples are left out.
        else:
            # Replace what changed; copy the rest.
            result.append(library.box(inner, _time_table(runs) if inner == b'stts' else changed.get(inner, held)))
    # Join them.
    return b''.join(result)


# Rebuild a sound track's sample size, chunk layout and chunk offset tables without the samples in ranges. A sample is the
# same bytes in the same place in the file; only the tables change. Inputs: the sample table's boxes as {name: payload} and the
# sample ranges [(first, end)] to leave out, in order and apart. Output: ({b'stsz': payload, b'stsc': payload}, (offset box
# name, payload)). Raises ValueError for a track whose table holds anything that would also have to be cut (stz2, sbgp, sdtp,
# stss, ctts) or whose tables are damaged. Pure; reads nothing from the file.
def _without_samples(table, ranges):
    """The sizes, chunk layout and chunk offsets of a sound track without the samples in ranges."""
    # Tables this does not know how to cut: refuse rather than leave them out of step with the samples.
    if any(kind in table for kind in (b'stz2', b'sbgp', b'sdtp', b'stss', b'ctts')):
        # Message shown to the user.
        raise ValueError('A sound track holds sample tables that cannot be shortened')
    # The sizes: a common size (non-zero) or one for each sample.
    uniform, count = struct.unpack_from('>II', table[b'stsz'], 4)
    # One size for each sample when there is no common size.
    sizes = list(struct.unpack_from(f'>{count}I', table[b'stsz'], 12)) if not uniform else None
    # Chunk layout rows: (first chunk, samples in each, description number).
    rows = [struct.unpack_from('>III', table[b'stsc'], 8 + 12 * number)
            for number in range(struct.unpack_from('>I', table[b'stsc'], 4)[0])]
    # Chunk offsets, from whichever table the track has.
    kind = b'co64' if b'co64' in table else b'stco'
    # Number of chunks.
    chunks = struct.unpack_from('>I', table[kind], 4)[0]
    # The offsets themselves.
    places = struct.unpack_from(f'>{chunks}{"Q" if kind == b"co64" else "I"}', table[kind], 8)
    # The new chunks as (offset, samples, description), and the sizes kept.
    made, kept_sizes = [], []
    # First sample of the chunk being looked at, and the row in use.
    sample, row = 0, 0
    # Each chunk in the file's order.
    for chunk in range(chunks):
        # The next row takes over from its first chunk.
        while row + 1 < len(rows) and rows[row + 1][0] <= chunk + 1:
            # Move on.
            row += 1
        # Samples in this chunk and their description.
        held, description = rows[row][1], rows[row][2]
        # The chunk's samples are numbered sample .. sample + held - 1; the kept stretches are what the ranges leave.
        at, stretch = sample, sample
        # Go through the ranges that touch this chunk, then the rest of the chunk.
        pieces = []
        # Ranges in order; one that ends before the chunk or starts after it does nothing.
        for first, end in ranges:
            # A range wholly before the chunk or wholly after it.
            if end <= sample or first >= sample + held:
                # Not this chunk's.
                continue
            # The stretch before the range is kept.
            if first > stretch:
                # Remember it.
                pieces.append((stretch, first))
            # The next kept stretch starts after the range.
            stretch = max(stretch, end)
        # What remains after the last range.
        if stretch < sample + held:
            # Keep it.
            pieces.append((stretch, sample + held))
        # Each kept stretch becomes a chunk of its own.
        for begin, stop in pieces:
            # Bytes before the stretch within the chunk.
            before = (begin - at) * uniform if uniform else sum(sizes[at:begin])
            # The new chunk.
            made.append((places[chunk] + before, stop - begin, description))
            # Its sizes.
            if not uniform:
                # Keep each size.
                kept_sizes.extend(sizes[begin:stop])
        # The next chunk's first sample.
        sample += held
    # A damaged table that does not add up.
    if sample != count:
        # Message shown to the user.
        raise ValueError('The sound track\u2019s sample tables disagree')
    # The new sample count.
    total = sum(number for _, number, _ in made)
    # New chunk layout: a row whenever the samples in a chunk or their description change.
    layout = [(index + 1, number, description) for index, (_, number, description) in enumerate(made)
              if index == 0 or (made[index - 1][1], made[index - 1][2]) != (number, description)]
    # The sizes box.
    stsz = bytes(4) + struct.pack('>II', uniform, total) + (b'' if uniform else struct.pack(f'>{total}I', *kept_sizes))
    # The layout box.
    stsc = bytes(4) + struct.pack('>I', len(layout)) + b''.join(struct.pack('>III', *row) for row in layout)
    # 64-bit offsets when any would not fit 32 bits.
    wide = any(place > LARGEST_32 for place, _, _ in made)
    # The offset box.
    offsets = (b'co64' if wide else b'stco',
               bytes(4) + struct.pack(f'>I{len(made)}{"Q" if wide else "I"}', len(made), *(place for place, _, _ in made)))
    # Hand back the new tables.
    return {b'stsz': stsz, b'stsc': stsc}, offsets


# Build the payload of an 'stts' box from [(count, duration)] runs: version/flags (4 zero bytes), entry count, then
# each entry as two big-endian unsigned 32-bit numbers.
def _time_table(runs):
    # bytes(4) is four zero bytes; the entry count follows.
    return (bytes(4) + struct.pack('>I', len(runs))
            + b''.join(struct.pack('>II', count, each) for count, each in runs))


# Rewrite a video track's 'mdia' box with the new media duration, new decode times ('stts') and new composition
# offsets ('ctts'). Inputs: the media box payload and the tables from decode_delay_tables. Output: bytes.
# Raises ValueError when the duration will not fit a version-0 (32-bit) header.
def _retimed_video(payload, tables):
    """The video track's media box with its new decode times and composition offsets."""
    # Boxes rebuilt one by one.
    result = []
    # Composition offsets as (count, offset) runs, equal neighbours merged.
    offsets = _merged((1, each) for each in tables['offsets'])
    # Visit each child box of the media box.
    for name, value in library.atoms(payload):
        # The media header 'mdhd' carries the duration.
        if name == b'mdhd':
            # Position of the duration in the header.
            _, _, place = _timed(value)
            # Version 1 has a 64-bit duration, version 0 a 32-bit one.
            form = '>Q' if value[0] == 1 else '>I'
            # A 32-bit field cannot hold a larger value.
            if form == '>I' and tables['duration'] > LARGEST_32:
                # Message shown to the user.
                raise ValueError('A track is too long for its header')
            # Replace the old duration bytes with the new ones.
            value = (value[:place] + struct.pack(form, tables['duration'])
                     + value[place + struct.calcsize(form):])
        # 'minf' holds the sample table.
        elif name == b'minf':
            # Rebuilt children of minf.
            parts = []
            # Visit each child of minf.
            for kind, child in library.atoms(value):
                # Only the sample table 'stbl' changes.
                if kind == b'stbl':
                    # Rebuilt sample table payload.
                    boxes = b''
                    # Visit each sample table box.
                    for inner, held in library.atoms(child):
                        # ctts is written again beside stts. cslg describes the old offsets, and is optional.
                        # Both are dropped here.
                        if inner in (b'ctts', b'cslg'):
                            # Skip the old box.
                            continue
                        # Every box except stts is copied unchanged.
                        if inner != b'stts':
                            # Copy it.
                            boxes += library.box(inner, held)
                            # Move on.
                            continue
                        # Write the new decode time table.
                        boxes += library.box(b'stts', _time_table(tables['stts']))
                        # Only when some picture has a non-zero composition offset is a 'ctts' needed.
                        if any(tables['offsets']):
                            # Write the composition offset table.
                            boxes += library.box(b'ctts', _time_table(offsets))
                    # Use the rebuilt payload as this child.
                    child = boxes
                # Write the box (rebuilt or copied).
                parts.append(library.box(kind, child))
            # Join the children of minf.
            value = b''.join(parts)
        # Write the media child.
        result.append(library.box(name, value))
    # Join them.
    return b''.join(result)


# Rewrite a subtitle or chapter track's 'mdia' box so it holds only the samples that are kept, one sample to a chunk,
# with new 'stts' (times), 'stsz' (sizes), 'stsc' (chunk layout) and chunk offset tables. Input: media box payload and
# the timing plan from retime_text_track. Output: bytes. Raises ValueError when the duration will not fit a header.
def _retimed_text(payload, timing):
    """A text track's media box with the new times of the samples it keeps, one sample to a chunk."""
    # The kept samples (number, file offset, size, description number).
    kept = timing['kept']
    # Each run of chunks that share a sample description needs one entry.
    # One sample to a chunk; start a new 'stsc' row at the first chunk and whenever the description changes.
    chunks = [(number, description) for number, (_, _, _, description) in enumerate(kept, 1)
              if number == 1 or kept[number - 2][3] != description]
    # New tables, keyed by box name.
    tables = {
        b'stts': _time_table(timing['runs']),
        b'stsz': bytes(4) + struct.pack(f'>II{len(kept)}I', 0, len(kept), *(size for _, _, size, _ in kept)),
        b'stsc': (bytes(4) + struct.pack('>I', len(chunks))
                  + b''.join(struct.pack('>III', number, 1, description) for number, description in chunks))}
    # File offsets of the kept samples.
    places = [place for _, place, _, _ in kept]
    # A 32-bit table cannot hold offsets above 4 GB.
    wide = max(places) > LARGEST_32
    # Chunk offset box name and payload: 'co64' (64-bit) or 'stco' (32-bit) with one offset per chunk.
    offsets = (b'co64' if wide else b'stco',
               bytes(4) + struct.pack(f'>I{len(places)}{"Q" if wide else "I"}', len(places), *places))
    # Boxes rebuilt one by one.
    result = []
    # Visit each child box of the media box.
    for name, value in library.atoms(payload):
        # The media header 'mdhd' carries the duration.
        if name == b'mdhd':
            # Position of the duration in the header.
            _, _, place = _timed(value)
            # Version 1 has a 64-bit duration, version 0 a 32-bit one.
            form = '>Q' if value[0] == 1 else '>I'
            # A 32-bit field cannot hold a larger value.
            if form == '>I' and timing['duration'] > LARGEST_32:
                # Message shown to the user.
                raise ValueError('A track is too long for its header')
            # Replace the old duration bytes with the new ones.
            value = value[:place] + struct.pack(form, timing['duration']) + value[place + struct.calcsize(form):]
        # 'minf' holds the sample table.
        elif name == b'minf':
            # Rebuild minf and its stbl: the chunk offset box is replaced, and the three new tables replace the old ones.
            value = b''.join(library.box(kind, b''.join(
                library.box(*offsets) if inner in (b'stco', b'co64') else library.box(inner, tables.get(inner, held))
                for inner, held in library.atoms(child)) if kind == b'stbl' else child)
                for kind, child in library.atoms(value))
        # Write the (possibly changed) box.
        result.append(library.box(name, value))
    # Join them.
    return b''.join(result)


# Apply the plan to the movie index. Input: the list of (name, payload) boxes of moov and the plan from
# plan_join_edits. Output: a new list of (name, payload) boxes: the movie header gets the new timescale and total
# duration, every track gets its new edit list and track duration, re-timed tracks get rebuilt media tables, and the
# chapter list is replaced. Raises ValueError when a duration will not fit a 32-bit field. Does not write any file.
def apply_edits(movie, plan):
    """The movie boxes with the planned edits, counted in the video track's clock."""
    # The movie header payload.
    header = dict(movie)[b'mvhd']
    # Its old timescale and the position of the duration in it.
    old_scale, _, place = _timed(header)
    # New timescale (the video clock) and total length from the plan.
    scale, total = plan['scale'], plan['total']
    # Converts a duration in old movie ticks to new ticks, rounded to the nearest whole tick (lambda = small anonymous function).
    convert = lambda ticks: round(Fraction(ticks * scale, old_scale))
    # Position of the timescale field (version 1 has 8-byte times).
    scale_place = 20 if header[0] == 1 else 12
    # Struct format for the duration field.
    form = '>Q' if header[0] == 1 else '>I'
    # Output boxes.
    result = []
    # Visit each box with its position.
    for position, (kind, payload) in enumerate(movie):
        # The movie header 'mvhd'.
        if kind == b'mvhd':
            # A 32-bit field cannot hold a longer movie.
            if form == '>I' and total > LARGEST_32:
                # Message shown to the user.
                raise ValueError('The movie is too long for its header.')
            # Write the new timescale and duration in place of the old ones.
            payload = (payload[:scale_place] + struct.pack('>I', scale) + struct.pack(form, total)
                       + payload[place + struct.calcsize(form):])
        # A track box.
        elif kind == b'trak':
            # The track's child boxes in order.
            boxes = list(library.atoms(payload))
            # The same as a dict for lookups.
            track = dict(boxes)
            # The edits planned for this track, if any.
            planned = plan['edits'].get(position)
            # Where the track header holds its duration and its width (struct format).
            at, width = _track_duration_place(track[b'tkhd'])
            # The old track duration, in old movie ticks.
            held = struct.unpack_from(width, track[b'tkhd'], at)[0]
            # A sound track may end before the video, where its last section's sound runs out.
            # New length: the sum of the planned edits, or the old length converted to the new clock.
            length = sum(duration for duration, _ in planned) if planned else convert(held)
            # Subtitle/chapter track plan, if any.
            text = plan.get('text', {}).get(position)
            # A re-timed text track.
            if text:
                # Its length follows its own samples.
                length = round(Fraction(text['duration'] * scale, text['rate']))
            # A 32-bit field cannot hold a longer track.
            if width == '>I' and length > LARGEST_32:
                # Message shown to the user.
                raise ValueError('A track is too long for its header.')
            # A track without new edits keeps its own, counted in the new clock.
            # Only when it has some edits.
            if not planned and not text and _edits(track):
                # Convert each duration to the new clock.
                planned = [(convert(duration), media) for duration, media in _edits(track)]
            # Rebuilt child boxes.
            rebuilt = []
            # Visit each child of the track.
            for name, value in boxes:
                # A re-timed text track has no edit list: its sample times say where each belongs.
                # Drop the old edit list.
                if name == b'edts' and (planned or text):
                    # Skip it.
                    continue
                # The track header 'tkhd' gets the new duration.
                if name == b'tkhd':
                    # Write the new duration bytes.
                    value = value[:at] + struct.pack(width, length) + value[at + struct.calcsize(width):]
                # The media box of a sound track gets new tables.
                elif name == b'mdia' and position in plan.get('timing', {}):
                    # Rebuild the sound track's media.
                    value = _retimed(value, *plan['timing'][position], plan.get('dropped', {}).get(position, ()))
                # The media box of the video gets new tables.
                elif name == b'mdia' and position in plan.get('video', {}):
                    # Rebuild the video's media.
                    value = _retimed_video(value, plan['video'][position])
                # The media box of a text track gets new tables.
                elif name == b'mdia' and text:
                    # Rebuild the text track's media.
                    value = _retimed_text(value, text)
                # Write the box.
                rebuilt.append(library.box(name, value))
                # The new edit list goes straight after the track header.
                if name == b'tkhd' and planned:
                    # Write the edit box.
                    rebuilt.append(_edit_box(planned))
            # Join the track's children.
            payload = b''.join(rebuilt)
        # The user-data box 'udta' holds the Nero chapter list.
        elif kind == b'udta' and plan.get('chapters') is not None:
            # Replace the 'chpl' box with the re-timed list, copying every other box.
            payload = b''.join(library.box(name, plan['chapters'] if name == b'chpl' else value)
                               for name, value in library.atoms(payload))
        # Add the box to the output.
        result.append((kind, payload))
    # Hand back the boxes.
    return result


# Turn chunk offset tables ('stco', 32-bit) whose entries that move would pass 4 GB into 64-bit ones ('co64'). Inputs:
# a box payload, 'after' (offsets at or past this point will move) and 'delta' (how far they move). Output: bytes.
# Called before move_chunk_offsets because widening changes the box size and so the delta.
def widen_chunk_offsets(body, after, delta):
    """Turn chunk offset tables whose moved entries pass 4 GB into 64-bit ones."""
    # Output bytes.
    result = b''
    # Visit every child box.
    for key, value in library.atoms(body):
        # Containers are searched recursively.
        if key in CONTAINERS:
            # Recurse into the container.
            value = widen_chunk_offsets(value, after, delta)
        # Only 32-bit offset tables can need widening.
        elif key == b'stco':
            # Number of entries is at byte 4.
            count = struct.unpack_from('>I', value, 4)[0]
            # Read them as 32-bit numbers.
            entries = struct.unpack_from(f'>{count}I', value, 8)
            # Any moved entry that would not fit 32 bits.
            if any(entry >= after and entry + delta > LARGEST_32 for entry in entries):
                # Rename the box to 'co64' and rewrite entries as 64-bit.
                key, value = b'co64', value[:8] + struct.pack(f'>{count}Q', *entries)
        # Write the child box.
        result += library.box(key, value)
    # Hand back the bytes.
    return result


# Add 'delta' to every chunk offset (in 'stco' or 'co64' tables) that points at or past 'after'. Keeps sample data
# findable when the movie index changes size and the media data after it moves. Input/output: payload bytes.
def move_chunk_offsets(body, after, delta):
    """Add delta to every chunk offset that points at or past after."""
    # Output bytes.
    result = b''
    # Visit every child box.
    for key, value in library.atoms(body):
        # Containers are searched recursively.
        if key in CONTAINERS:
            # Recurse into the container.
            value = move_chunk_offsets(value, after, delta)
        # Either kind of offset table.
        elif key in {b'stco', b'co64'}:
            # 32-bit entries ('I') for stco, 64-bit ('Q') for co64.
            form = 'I' if key == b'stco' else 'Q'
            # Number of entries is at byte 4.
            count = struct.unpack_from('>I', value, 4)[0]
            # Read the entries.
            entries = struct.unpack_from(f'>{count}{form}', value, 8)
            # Rewrite them, moving only the ones at or past 'after'.
            value = value[:8] + struct.pack(f'>{count}{form}', *(e + delta if e >= after else e for e in entries))
        # Write the child box.
        result += library.box(key, value)
    # Hand back the bytes.
    return result


# Build the new 'moov' box. Inputs: the new boxes, where the old index ended in the file and the old box's length.
# Output: the whole box as bytes whose chunk offsets already account for the index's change in size.
def new_index(movie, end_of_old, old_length):
    """The moov box to write, with chunk offsets following whatever moves behind it."""
    # Serialise the boxes.
    body = library.encode_boxes(movie)
    # How far the data after the old index moves.
    delta = 0
    # Widening a table changes the size, which changes how far things move, so settle that first.
    # At most three rounds: the size normally settles at once.
    for _ in range(3):
        # Widen the tables with the current delta.
        body = widen_chunk_offsets(body, end_of_old, delta)
        # The new box is 8 bytes (header) longer than its body.
        wanted = len(body) + 8 - old_length
        # The delta is settled.
        if wanted == delta:
            # Stop.
            break
        # Try again with the new delta.
        delta = wanted
    # Wrap the body, moving the offsets.
    return library.box(b'moov', move_chunk_offsets(body, end_of_old, delta))


# Write destination as source with the planned edits, keeping the order of the top-level boxes. The media data is copied
# byte for byte. Inputs: paths and sections. Output: the plan. Side effects: creates destination (mode 'xb', so an
# existing file is never overwritten). Raises ValueError for any problem found while planning or reading.
def write_join_edits(source, destination, sections, limit=0):
    """Write destination as source with the planned edits, keeping the order of the top-level boxes. limit is the drift
    limit in milliseconds (D-496; 0 = off)."""
    # Open the source for reading (closes the file even on error).
    with open(source, 'rb') as file:
        # Find the file size by seeking to the end.
        size = file.seek(0, 2)
        # Read the movie index.
        _, _, movie = library.mp4_movie_index(file)
        # Find where the 'moov' box sits and how long it is.
        _, start, length, _ = next(entry for entry in library.find_boxes(file, 0, size) if entry[0] == b'moov')
        # Plan the edits.
        plan = plan_join_edits(movie, sections, limit)
        # Write the new index, with chunk offsets accounting for the change in size.
        index = new_index(apply_edits(movie, plan), start + length, length)
        # Create the destination file; 'xb' fails if it exists.
        with open(destination, 'xb') as output:
            # Start at the beginning of the source.
            file.seek(0)
            # Bytes still to copy before the old index.
            remaining = start
            # Copy in blocks of 8 MiB (8 << 20).
            while remaining:
                # Read a block.
                block = file.read(min(remaining, 8 << 20))
                # End of file before the index is a damaged file.
                if not block:
                    # Message shown to the user.
                    raise ValueError('The file ended early.')
                # Write the block.
                output.write(block)
                # Count it.
                remaining -= len(block)
            # Write the new index.
            output.write(index)
            # Skip the old index in the source.
            file.seek(start + length)
            # Copy everything after it.
            shutil.copyfileobj(file, output, 8 << 20)
    # Return the plan.
    return plan


# Ask ffprobe to list the packets of a file, with a hash of each packet's data. Input: path of ffprobe, the media
# file and whether to ignore the file's edit lists (-ignore_editlist 1). Output: the list of packet dicts.
# Raises subprocess.CalledProcessError when ffprobe fails. See https://ffmpeg.org/ffprobe.html
def _packets(ffprobe, path, ignore_edits):
    # The argument list; a tuple pair is spliced in only when edit lists are ignored.
    command = [ffprobe, '-v', 'error', *(('-ignore_editlist', '1') if ignore_edits else ()), '-show_packets',
               '-show_data_hash', 'sha256', '-show_entries',
               'packet=stream_index,size,data_hash,dts,pts,pts_time,duration,flags,pos:packet_side_data=skip_samples',
               '-of', 'json', str(path)]
    # Run and parse; check=True raises on a non-zero exit; the packets key holds the list.
    return json.loads(subprocess.run(command, capture_output=True, text=True, check=True).stdout)['packets']


# List every part of the movie index that the join edits must NOT change, so that the old and new index can be
# compared for equality (check in verify_join_edits). Parts the edits are meant to rewrite are left out: edit lists,
# chunk offsets, the durations in the movie, track and media headers, the timing tables of re-timed tracks and the
# Nero chapter list. Inputs: the movie boxes and the positions of the re-timed sound, text and video tracks.
# Output: a list of (path of box names, payload) pairs.
def _unchanged_parts(movie, retimed=(), texts=(), pictures=(), cut=()):
    """Every part of the movie box that the edits must not touch. retimed names the sound tracks, texts the
    subtitle and chapter tracks, and pictures the video track. cut names the sound tracks that have samples left out
    (D-496), whose size and chunk-layout tables change too."""
    # Collected (path, payload) pairs.
    parts = []

    # Inner function: walk down one track, collecting every box that must stay the same. 'sound', 'text' and 'video' say
    # which kind of re-timed track this is, because each kind has different tables that are allowed to change.
    def walk(path, payload, sound, text, video, cut):
        # Visit each child box of this payload.
        for key, value in library.atoms(payload):
            # Container boxes are searched recursively, extending the path of names.
            if key in CONTAINERS:
                # Recurse into the container.
                walk(path + (key,), value, sound, text, video, cut)
            # Skip edit lists and chunk offsets always; skip the time table of sound tracks, the time, composition-offset and
            # 'cslg' tables of video, and the time, size and chunk-layout tables of text tracks.
            elif (key not in {b'edts', b'stco', b'co64'} and not (sound and key == b'stts')
                    and not (video and key in {b'stts', b'ctts', b'cslg'})
                    and not (text and key in {b'stts', b'stsz', b'stsc'})
                    and not (cut and key in {b'stsz', b'stsc'})):
                # The track header holds the track duration, which the edits change: cut it out before comparing.
                if key == b'tkhd':
                    # Where the duration sits and how wide it is.
                    at, width = _track_duration_place(value)
                    # Remove the duration bytes.
                    value = value[:at] + value[at + struct.calcsize(width):]
                # The media header holds the media duration, which changes for re-timed tracks.
                elif key == b'mdhd' and (sound or text or video):
                    # Position of the duration in the header.
                    place = _timed(value)[2]
                    # Cut out the duration (8 bytes in version 1, otherwise 4).
                    value = value[:place] + value[place + (8 if value[0] == 1 else 4):]
                # Keep the box under its path of names.
                parts.append((path + (key,), value))

    # Walk the movie's top-level boxes with their positions.
    for position, (key, value) in enumerate(movie):
        # The movie header holds the timescale and total duration, both of which change.
        if key == b'mvhd':
            # Position of the duration in the header.
            _, _, place = _timed(value)
            # Width of the duration field (8 bytes in version 1, otherwise 4).
            width = 8 if value[0] == 1 else 4
            # Remove the timescale (the 4 bytes just before the duration) and the duration.
            value = value[:place - 4] + value[place + width:]
            # Keep the rest of the movie header.
            parts.append(((key,), value))
        # A track box.
        elif key == b'trak':
            # Walk it, telling the walker which kind of track it is (position in the sets).
            walk((key,), value, position in retimed, position in texts, position in pictures, position in cut)
        # The user-data box may hold the chapter list, which changes.
        elif key == b'udta':
            # Keep every entry except 'chpl'.
            parts.append(((key,), [entry for entry in library.atoms(value) if entry[0] != b'chpl']))
        # Anything else is kept whole.
        else:
            # Keep it.
            parts.append(((key,), value))
    # Hand back the list.
    return parts


# Find the video track. Input: the movie boxes. Output: (position, boxes dict, media timescale).
# Raises StopIteration if there is no video track.
def _video(movie):
    """(position, boxes, media timescale) of the video track."""
    # The first track whose handler is 'vide'.
    position, _, boxes = next(entry for entry in _tracks(movie) if entry[1] == b'vide')
    # Report its media timescale, read from the media header.
    return position, boxes, _timed(_children(boxes[b'mdia'])[b'mdhd'])[0]


# From the written tables alone, say when (in seconds) each section's first picture is shown. This reads the new
# edit list of the video track and the picture times, so it checks the file, not the plan. Raises ValueError when
# the counts disagree or no edit shows a section's first picture.
def _written_starts(movie, sections):
    """When the written edits show each section's first picture, in seconds, read from the tables alone."""
    # The movie timescale, from the movie header.
    scale = _timed(dict(movie)[b'mvhd'])[0]
    # The video track and its media timescale.
    _, video, media_scale = _video(movie)
    # Display time and duration of every video picture.
    times = sample_times(video)
    # The sections' picture counts must add up to the pictures in the file.
    if sum(section['pictures'] for section in sections) != len(times):
        # Message shown to the user.
        raise ValueError('The written file does not hold the expected number of video pictures')
    # Output starts and the index of the first picture of the current section.
    starts, first = [], 0
    # Number the sections from 1 for messages.
    for number, section in enumerate(sections, 1):
        # Media time of the section's first shown picture: sort display times and skip the hidden lead-in ones.
        chosen = sorted(time for time, _ in times[first:first + section['pictures']])[section.get('lead_in', 0)]
        # Running position in the movie, in seconds, of the start of the current edit.
        at = Fraction(0)
        # Walk the video's edits in order.
        for duration, media in _edits(video):
            # Length of this edit in seconds.
            length = Fraction(duration, scale)
            # If the picture falls inside this real edit's media range.
            if media != -1 and 0 <= Fraction(chosen - media, media_scale) < length:
                # Its movie time is the edit's start plus its offset into the edit.
                starts.append(at + Fraction(chosen - media, media_scale))
                # Found: stop looking.
                break
            # Not here: advance to the next edit.
            at += length
        # for/else: no edit showed the picture.
        else:
            # Message shown to the user.
            raise ValueError(f'No video edit shows the first picture of section {number}')
        # Next section's first picture.
        first += section['pictures']
    # Hand back the starts.
    return starts


# Check 2 of the written file: every video edit has the same decode delay, and no composition offset is negative.
# FFmpeg-based players show an edit late by as much as its decode delay exceeds the first edit's (E17 a).
# Raises ValueError when the check fails.
def _check_decode_delay(movie):
    """Check 2: every video edit has the same decode delay, and no composition offset is negative."""
    # The video track.
    _, video, _ = _video(movie)
    # Its sample table.
    table = _table(video)
    # 'ctts' must be version 0 (unsigned) with no negative offsets.
    if b'ctts' in table and (table[b'ctts'][0] != 0 or any(value < 0 for _, value in _runs(table[b'ctts']))):
        # Message shown to the user.
        raise ValueError('The written video has a negative composition offset')
    # Display time and duration of each picture.
    times = sample_times(video)
    # Rebuild the decode times from 'stts' alone: collected list and running clock.
    decode, clock = [], 0
    # Each time-table row gives count samples of one duration.
    for count, duration in _runs(table[b'stts']):
        # Repeat for each sample.
        for _ in range(count):
            # This sample's decode time.
            decode.append(clock)
            # Advance the clock.
            clock += duration
    # The time tables must cover the same pictures.
    if len(decode) != len(times):
        # Message shown to the user.
        raise ValueError('The written video timing tables disagree')
    # One decode delay per edit.
    delays = []
    # Walk the edits (the segment duration is not needed).
    for _, media in _edits(video):
        # Decode time of the first stored picture shown inside the edit: its display time is at or after the edit's media start.
        first = next((clock for clock, (time, _) in zip(decode, times) if time >= media), None)
        # An empty edit, or an edit that shows nothing, is an error.
        if media == -1 or first is None:
            # Message shown to the user.
            raise ValueError('A written video edit shows no picture')
        # Delay = the edit's media start minus that decode time.
        delays.append(media - first)
    # All delays must be the same.
    if len(set(delays)) != 1:
        # Message shown to the user.
        raise ValueError('The video edits do not all have the same decode delay, so some players would show later '
                         'sections late')


# Check 3 of the written file: FFmpeg, reading the edit lists, shows each section's first picture where the tables put
# it, and the last picture of each section before the next section's first. Raises ValueError when it does not.
def _check_shown(movie, sections, stored, presented, stream):
    """Check 3: FFmpeg, reading the edit lists, shows each section's first picture where the tables put it.

    stored and presented are the packets without and with edit lists; stream is the video's number. A packet is
    matched to its picture by its place in the file.
    """
    # File position of each video packet in the listing without edit lists (its position in stored order).
    places = [packet.get('pos') for packet in stored if packet['stream_index'] == stream]
    # Map file position to the packet's number among the pictures.
    numbers = {place: number for number, place in enumerate(places)}
    # A packet without a position, or two at one place, cannot be matched.
    if None in numbers or len(numbers) != len(places):
        # Message shown to the user.
        raise ValueError('The places of the video pictures in the file could not be read')
    # Presentation times in seconds of each shown picture, keyed by the picture's number.
    shown = {}
    # Walk the packets as presented with edit lists on.
    for packet in presented:
        # Video packets that FFmpeg did not mark discarded ('D' flag).
        if packet['stream_index'] == stream and 'D' not in packet.get('flags', ''):
            # Match by file position; read the presentation time ('pts_time' is a decimal string).
            number, time = numbers.get(packet.get('pos')), packet.get('pts_time')
            # A packet that cannot be matched or has no time.
            if number is None or time in (None, 'N/A'):
                # Message shown to the user.
                raise ValueError('A shown picture could not be placed')
            # Store the time as an exact Fraction (parsed from the decimal string).
            shown.setdefault(number, []).append(Fraction(time))
    # First picture of the current section.
    first = 0
    # For each section and its written start, numbering from 1.
    for number, (section, start) in enumerate(zip(sections, _written_starts(movie, sections)), 1):
        # Presentation times of every shown picture of the section.
        times = [time for sample in range(first, first + section['pictures']) for time in shown.get(sample, ())]
        # No pictures shown, or the first one is more than a millisecond from the plan.
        if not times or abs(min(times) - start) > Fraction(1, 1000):
            # Describe how far off, in milliseconds, or say nowhere near.
            late = f'{float((min(times) - start) * 1000):.1f} ms from' if times else 'nowhere near'
            # Message shown to the user.
            raise ValueError(f'FFmpeg-based players would show section {number} {late} its planned time')
        # The last picture of the section must be shown before the next section starts.
        if number < len(sections) and max(times) >= _written_starts(movie, sections)[number]:
            # Message shown to the user.
            raise ValueError(f'The last picture of section {number} would not be shown before the next section')
        # Next section's first picture.
        first += section['pictures']


# Check 4 of the written file: from the written tables alone, every section's sound plays where its pictures
# start. Raises ValueError, in plain words, when a section is shown for the wrong time, a sound track is built in a
# way this app would not write, or the sound is out of step by more than IN_STEP.
def _check_sound(movie, sections, limit=0):
    """Check 4: from the written tables alone, every section's sound plays where its pictures start.

    The pictures' starts are read from the written video tables, which must show each section for at least its own
    length and at most HOLD_LIMIT longer, or, where its sound runs out first, for exactly the time shown_for gives.

    With limit (milliseconds) above 0 (D-496) a track other than AAC may have whole packets left out: its stored samples
    must then be the ones sound_trims says to keep, and every section's sound must be within the limit of its pictures.
    """
    # Movie timescale.
    scale = _timed(dict(movie)[b'mvhd'])[0]
    # Video track and its clock.
    _, video, video_scale = _video(movie)
    # Written start of each section in seconds.
    starts = _written_starts(movie, sections)
    # A source's times are not whole ticks of the written clock.
    # Tolerance: one tick of each clock.
    near = Fraction(1, scale) + Fraction(1, video_scale)
    # Total length of the video's edits in seconds.
    clock = sum((Fraction(duration, scale) for duration, _ in _edits(video)), Fraction(0))
    # Every section must list the same number of sound tracks.
    if any(len(section['sound']) != len(sections[0]['sound']) for section in sections):
        # Message shown to the user.
        raise ValueError('The written file does not hold the expected sound tracks')
    # Check each section's shown time against the rule, numbering from 1; zip lines up each section with the length
    # shown_for says, its written start, and its end (the next start, or the total).
    for number, (section, wanted, start, end) in enumerate(
            zip(sections, shown_for(sections, limit), starts, starts[1:] + [clock]), 1):
        # A section that ends early does so by exactly its sound's shortfall; any other is shown at least for its
        # own length and, before a join, held at most HOLD_LIMIT longer.
        # How much longer than its length the section is shown.
        hold = end - start - section['length']
        # The most it may be held: HOLD_LIMIT before a join, nothing for the last section.
        longest = HOLD_LIMIT if number < len(sections) else 0
        # Either the shortened section must match exactly, or any other must lie within the allowed hold.
        if (abs(end - start - wanted) > near if wanted < section['length'] - near
                else not -near <= hold <= longest + near):
            # Message shown to the user.
            raise ValueError(f'Section {number} is not shown for the time its sound requires')
    # The sound tracks of the file.
    sounds = [entry for entry in _tracks(movie) if entry[1] == b'soun']
    # One entry per track in each section.
    if any(len(section['sound']) != len(sounds) for section in sections):
        # Message shown to the user.
        raise ValueError('The written file does not hold the expected sound tracks')
    # Check each sound track.
    for number, (_, _, boxes) in enumerate(sounds):
        # The track's media timescale (its sample rate).
        rate = _timed(_children(boxes[b'mdia'])[b'mdhd'])[0]
        # The section facts for this track.
        parts = [section['sound'][number] for section in sections]
        # Samples per packet.
        frame = parts[0]['frame']
        # The time table rows as (count, duration).
        runs = list(_runs(_table(boxes)[b'stts']))
        # With a drift limit, a track other than AAC that was out of step holds only the packets sound_trims keeps (D-496).
        trimmed = sound_trims(sections, number, starts, 1) if limit > 0 and parts[0]['codec'] != 'aac' else None
        # A track that was in step has nothing taken out.
        if trimmed and trimmed['exact']:
            # Checked as before.
            trimmed = None
        # The sections as this track's own run holds them.
        placed = sections if not trimmed else [
            dict(section, sound=[dict(held_sound, packets=kept) if which == number else held_sound
                                 for which, held_sound in enumerate(section['sound'])])
            for section, kept in zip(sections, trimmed['keep'])]
        # Total samples the sound should hold.
        held = sum(section['sound'][number]['packets'] * section['sound'][number]['frame'] for section in placed)
        # Every written sample must last one frame, and the sum must match.
        if any(each != frame for _, each in runs) or sum(count for count, _ in runs) * frame != held:
            # Message shown to the user.
            raise ValueError('The written sound samples do not each last one sound frame')
        # The edits as (start in movie seconds, length in seconds, media time), and the running start.
        played, at = [], Fraction(0)
        # Walk the track's edits.
        for duration, media in _edits(boxes):
            # An edit that lasts no time is an error.
            if duration <= 0:
                # Message shown to the user.
                raise ValueError('A sound edit lasts no time')
            # Remember the edit.
            played.append((at, Fraction(duration, scale), media))
            # Advance the running start.
            at += Fraction(duration, scale)
        # One leading empty edit is allowed.
        if played and played[0][2] == -1:
            # Drop it.
            played = played[1:]
        # Any other empty edit, or none left, is an error.
        if not played or any(media == -1 for _, _, media in played):
            # Message shown to the user.
            raise ValueError('A sound track has an empty edit inside it')
        # True when the whole track is one edit.
        one = len(played) == 1
        # Otherwise AAC must have one edit per section.
        if not one and (len(played) != len(sections) or parts[0]['codec'] != 'aac' or trimmed):
            # Message shown to the user.
            raise ValueError('A sound track has neither one edit nor, for AAC, one edit for each section')
        # Positions in the track's sound played as one run.
        positions = sound_positions(placed, number)
        # How far out of step a section's sound may be: a millisecond, or the person's limit when packets were left out.
        allowed = IN_STEP if not trimmed else Fraction(limit, 1000) + near
        # For each section and its written start.
        for index, ((before, belongs, usable), start) in enumerate(zip(positions, starts)):
            # The edit that should cover this section.
            begin, duration, media = played[0 if one else index]
            # Per-section edits only.
            if not one:
                # Samples this section's sound lasts.
                size = parts[index]['packets'] * frame
                # The edit must stay inside its own section's sound.
                if not (before <= media and media + duration * rate <= before + size):
                    # Message shown to the user.
                    raise ValueError(f'The sound edit of section {index + 1} plays another section’s sound')
                # Later per-section edits must start on a whole sound packet.
                if index and (media - before) % frame:
                    # Message shown to the user.
                    raise ValueError(f'The sound edit of section {index + 1} does not start on a whole sound frame')
            # The sound edit must not start before its first usable sample.
            if (not one or not index) and media < usable:
                # Message shown to the user.
                raise ValueError(f'The sound edit of section {index + 1} starts before its sound can be used')
            # When the sample that belongs with the section's first picture is played.
            # Compare with the section's picture start.
            found = begin + (belongs - media) / rate - start
            # More than IN_STEP out of step.
            if abs(found) > allowed:
                # Message shown to the user (milliseconds to one decimal place).
                raise ValueError(f'The sound of section {index + 1} would be {float(found * 1000):.1f} ms out of '
                                 'step')
        # The sound edits must not last longer than the video edits.
        if at > clock:
            # Message shown to the user.
            raise ValueError('The sound edits last longer than the video edits')
        # Shorter only where the last section's sound has run out, to within one movie tick.
        # Shorter and yet sound is left.
        if at < clock and held - (played[-1][2] + played[-1][1] * rate) >= Fraction(rate, scale) + 1:
            # Message shown to the user.
            raise ValueError('The sound edits end before the video although sound is left')


# written_drift: how far each sound track other than AAC is from its pictures at each join of the file as written (D-497); read from the
# written tables alone. Input: the file path and the sections. Output: {track position: [error in seconds at each join; plus means late]}.
def written_drift(path, sections):
    """How far each sound track other than AAC is from its pictures at each join in the file as written (D-497).

    Read from the written tables alone: the sections' starts as the written edits show them, then the same sum sound_trims
    does. Input: the written file's path and the sections it was made from. Output: {track position: [error in seconds at each
    join; plus means the sound is late]}.
    """
    # Open the file for reading (the with-statement closes it even if an error is raised).
    with open(path, 'rb') as file:
        # Read the movie index.
        _, _, movie = library.mp4_movie_index(file)
    # When the written edits show each section's first picture.
    starts = _written_starts(movie, sections)
    # One list of errors for each sound track that is not AAC.
    return {number: sound_trims(sections, number, starts, 1)['errors']
            for number, sound in enumerate(sections[0]['sound']) if sound['codec'] != 'aac'}


# Check 1 of the written file, for AAC: the roll group ('sbgp' box, type 'roll'), which players need to place the
# sound after seeking and at the start (pre-roll), covers every sound packet. Raises ValueError when it does not.
def _check_sound_groups(movie, sections):
    """Check 1, for AAC: the roll group, which players need to place the sound, covers every packet."""
    # The sound tracks.
    sounds = [entry for entry in _tracks(movie) if entry[1] == b'soun']
    # For each track.
    for number, (_, _, boxes) in enumerate(sounds):
        # Only AAC tracks have roll groups.
        if sections[0]['sound'][number].get('codec') != 'aac':
            # Skip other codecs.
            continue
        # Number of packets covered; None when no roll group was found.
        covered = None
        # Visit each box of the sample table.
        for kind, value in library.atoms(_children(_children(boxes[b'mdia'])[b'minf'])[b'stbl']):
            # Only 'sbgp' boxes of grouping type 'roll'.
            if kind != b'sbgp' or value[4:8] != b'roll':
                # Skip any other.
                continue
            # Entry count position: after a version-1 box's extra 4-byte parameter, 12; otherwise 8.
            at = 12 if value[0] == 1 else 8
            # Start counting.
            covered = 0
            # Each entry is (sample count, group description index).
            for entry in range(struct.unpack_from('>I', value, at)[0]):
                # Read it.
                count, group = struct.unpack_from('>II', value, at + 4 + 8 * entry)
                # Group index 0 means no group, so those samples are not covered.
                covered += count if group else 0
        # The coverage must equal the packets of all the sections.
        if covered != sum(section['sound'][number]['packets'] for section in sections):
            # Message shown to the user.
            raise ValueError('The AAC roll group does not cover every sound packet, so some players would play '
                             'the sound early')


# Work out how much later than its first picture each sound track plays, in a file of one section that has none of
# this app's own edits, from the file's tables. Input: path and the section's facts {pictures, lead_in, sound}.
# Output: a list of seconds, one per sound track. Raises ValueError for a file with the wrong tracks or picture count.
def plain_export_lags(path, section):
    """How much later than its first picture each sound track plays in a file of one section that has no edits of
    this app's own, read from the file's tables. section holds {pictures, lead_in, sound}."""
    # Open the file for reading (the with-statement closes it even if an error is raised).
    with open(path, 'rb') as file:
        # Read the movie index.
        _, _, movie = library.mp4_movie_index(file)
    # Movie timescale.
    movie_scale = _timed(dict(movie)[b'mvhd'])[0]
    # All tracks.
    tracks = _tracks(movie)
    # The video track.
    pictures = [entry for entry in tracks if entry[1] == b'vide']
    # The sound tracks.
    sounds = [entry for entry in tracks if entry[1] == b'soun']
    # Exactly one video track and the expected sound tracks.
    if len(pictures) != 1 or len(section['sound']) != len(sounds):
        # Message shown to the user.
        raise ValueError('The file does not hold the expected tracks')
    # The video track's boxes.
    video = pictures[0][2]
    # Its media timescale.
    video_scale = _timed(_children(video[b'mdia'])[b'mdhd'])[0]
    # Display times.
    times = sample_times(video)
    # The pictures must match the section's count.
    if section['pictures'] != len(times):
        # Message shown to the user.
        raise ValueError('The file does not hold the expected number of video pictures')
    # First shown picture's media time (skipping hidden lead-in).
    shown = sorted(time for time, _ in times)[section.get('lead_in', 0)]
    # Its time in seconds, less the video's own edit offset.
    start = Fraction(shown, video_scale) - _offset(video, movie_scale, video_scale)
    # For each sound track: minus its lead (seconds from the first shown picture to its first sound packet), less the track's own edit offset, less the picture's start.
    return [-sound['lead'] - _offset(boxes, movie_scale, _timed(_children(boxes[b'mdia'])[b'mdhd'])[0]) - start
            for (_, _, boxes), sound in zip(sounds, section['sound'])]


# Find the usual length of one stored sample of the numbered sound track, in sound frames: the median of its
# time-table durations. Input: path and track number. Raises ValueError when the track holds no samples.
def typical_sample(path, number):
    """The usual length of one stored sample of the numbered sound track, in sound frames."""
    # Open the file.
    with open(path, 'rb') as file:
        # Read the movie index.
        _, _, movie = library.mp4_movie_index(file)
    # The boxes of the numbered sound track.
    boxes = [boxes for _, handler, boxes in _tracks(movie) if handler == b'soun'][number]
    # (duration, count) rows sorted by duration.
    runs = sorted((each, count) for count, each in _runs(_table(boxes)[b'stts']))
    # The middle sample position and a running count.
    middle, seen = sum(count for _, count in runs) // 2, 0
    # Walk the durations in order.
    for each, count in runs:
        # Add this row's samples.
        seen += count
        # The row holding the middle sample.
        if seen > middle:
            # Its duration is the median.
            return each
    # No samples at all.
    raise ValueError('A sound track holds no samples')


# Read the bytes of every sample of a text track from the file, using its tables. Output: [(bytes, description number)].
# Raises ValueError when the file ends early.
def _read_samples(path, track):
    """The bytes of every sample of a text track."""
    # Output list.
    result = []
    # Open the file for reading.
    with open(path, 'rb') as file:
        # Visit each sample's offset, size and description.
        for _, _, offset, size, description in text_samples(track):
            # Jump to the sample.
            file.seek(offset)
            # Read it.
            data = file.read(size)
            # A short read means the file ends early.
            if len(data) != size:
                # Message shown to the user.
                raise ValueError('The file ended early.')
            # Keep the bytes and the description number.
            result.append((data, description))
    # Hand back the list.
    return result


# Run ffprobe with the given extra options and return its JSON output as a Python dict. Raises
# subprocess.CalledProcessError when ffprobe fails. See https://ffmpeg.org/ffprobe.html
def _listing(ffprobe, path, *options):
    # Build the command; '-of json' asks for JSON output.
    command = [ffprobe, '-v', 'error', *options, '-of', 'json', str(path)]
    # Run it, capture the output, check=True raises on failure, then parse the JSON.
    return json.loads(subprocess.run(command, capture_output=True, text=True, check=True).stdout)


# Check 5 of the written file: the chapters and subtitles read back from it (through ffprobe) are where the pictures
# moved them. Inputs: the files before and after, the plan, the sections, the old and new movie boxes and the ffprobe
# path. Raises ValueError, in plain words, when a chapter or subtitle is wrong. Side effects: runs ffprobe.
def _check_text(before, after, plan, sections, old, new, ffprobe):
    """Check 5: chapters and subtitles read from the written file are where the pictures moved them."""
    # Movie timescale of the old file.
    movie_scale = _timed(dict(old)[b'mvhd'])[0]
    # Movie timescale of the new file.
    movie_scale_new = _timed(dict(new)[b'mvhd'])[0]
    # The old video track.
    video = next(entry for entry in _tracks(old) if entry[1] == b'vide')
    # Its media timescale.
    video_scale = _timed(_children(video[2][b'mdia'])[b'mdhd'])[0]
    # Its edit offset.
    video_offset = _offset(video[2], movie_scale, video_scale)
    # Worked out again here from the pictures of the file before and the edits written, not taken from the plan.
    # Display times of the old pictures.
    times = sample_times(video[2])
    # Start of each section in the written file.
    starts = _written_starts(new, sections)
    # Total length of the written video edits, in seconds.
    end = sum((Fraction(duration, movie_scale_new) for duration, _ in _edits(_video(new)[1])), Fraction(0))
    # The sections' mapping rows and the index of the first picture.
    moves, first = [], 0
    # Walk the sections with their written starts and the next start (or the end).
    for section, start, following in zip(sections, starts, starts[1:] + [end]):
        # Display times of this section's pictures, sorted.
        shown = sorted(time for time, _ in times[first:first + section['pictures']])
        # Media time of the first shown picture.
        media = shown[section.get('lead_in', 0)]
        # Build the same row visible_map expects: old start, new start, length, hidden seconds.
        moves.append((Fraction(media, video_scale) - video_offset, start, following - start,
                      Fraction(media - shown[0], video_scale)))
        # Next section's first picture.
        first += section['pictures']
    # The mapping function.
    moved = visible_map(moves)
    # One millisecond for comparing times.
    millisecond = Fraction(1, 1000)

    # Inner function: read the chapters of a file through ffprobe as (start, end, title).
    def chapters(path):
        # Exact start and end from the decimal strings, and the chapter title tag.
        return [(Fraction(chapter['start_time']), Fraction(chapter['end_time']),
                 chapter.get('tags', {}).get('title'))
                for chapter in _listing(ffprobe, path, '-show_chapters')['chapters']]

    # Where each chapter of the old file should now be.
    wanted = [(moved(start), moved(end), title) for start, end, title in chapters(before)]
    # Drop chapters that now last no time.
    wanted = [entry for entry in wanted if entry[1] > entry[0]]
    # The chapters actually written.
    found = chapters(after)
    # The counts and every start, end and title must agree to within a millisecond.
    if len(found) != len(wanted) or any(
            title != told or abs(start - begin) > millisecond or abs(end - finish) > millisecond
            for (start, end, title), (begin, finish, told) in zip(found, wanted)):
        # Message shown to the user.
        raise ValueError('The chapters are not where the pictures moved them')
    # The Nero chapter list in the movie's user data of the new file, if any.
    lists = [_children(payload).get(b'chpl') for kind, payload in new if kind == b'udta']
    # Drop the missing ones.
    held = [value for value in lists if value is not None]
    # If one exists, its starts must agree too.
    if held:
        # Read its starts, converting 100-nanosecond units to seconds.
        starts = [Fraction(start, 10_000_000) for start, _ in nero_chapters(held[0])[1]]
        # Compare counts and starts with the expected chapters.
        if len(starts) != len(wanted) or any(abs(start - entry[0]) > millisecond
                                             for start, entry in zip(starts, wanted)):
            # Message shown to the user.
            raise ValueError('The chapter list in the movie is not where the pictures moved it')
    # Tracks of the new file by position.
    written = {position: boxes for position, _, boxes in _tracks(new)}
    # Stream numbers of the old file's tracks by position.
    numbers = {position: number for number, (position, _, _) in enumerate(_tracks(old))}
    # Ask ffprobe for packets with their hashes.
    options = ('-show_packets', '-show_data_hash', 'sha256', '-show_entries',
               'packet=stream_index,pts_time,duration_time,data_hash')
    # Packet listings before and after.
    shown = [_listing(ffprobe, path, *options)['packets'] for path in (before, after)]
    # Check each subtitle or chapter track.
    for position, handler, boxes in _tracks(old):
        # Only tracks the plan re-timed.
        if position not in plan['text']:
            # Skip the others.
            continue
        # The timing plan.
        timing = plan['text'][position]
        # The old samples.
        samples = _read_samples(before, boxes)
        # The written file must hold exactly the kept samples, unchanged.
        if _read_samples(after, written[position]) != [samples[number] for number, _, _, _ in timing['kept']]:
            # Message shown to the user.
            raise ValueError('Writing the edits changed a subtitle or chapter sample')
        # A re-timed text track has no edit list.
        if _edits(written[position]):
            # Message shown to the user.
            raise ValueError('A subtitle or chapter track still has an edit list')
        # FFmpeg lists no packets for a chapter track, whose times the chapters above stand for.
        # Packets of this track before (mine) and after (theirs).
        mine, theirs = ([packet for packet in listing if packet['stream_index'] == numbers[position]]
                        for listing in shown)
        # What the packets after should look like.
        planned = []
        # Walk the old packets.
        for packet in mine:
            # Old start in seconds.
            start = Fraction(packet['pts_time'])
            # Moved start and end.
            begin, end = moved(start), moved(start + Fraction(packet.get('duration_time', '0')))
            # Only packets that still last a tick or more remain.
            if end - begin >= Fraction(1, timing['rate']):
                # Expected (start, length, hash).
                planned.append((begin, end - begin, packet['data_hash']))
        # FFprobe prints six decimal places, and the track counts in whole ticks.
        # Tolerance for comparing times.
        near = max(Fraction(1, timing['rate']), Fraction(2, 1_000_000))
        # Counts, hashes, starts and lengths must all match.
        if len(theirs) != len(planned) or any(
                packet['data_hash'] != digest or abs(Fraction(packet['pts_time']) - start) > near
                or abs(Fraction(packet.get('duration_time', '0')) - length) > 2 * near
                for packet, (start, length, digest) in zip(theirs, planned)):
            # Message shown to the user.
            raise ValueError('The subtitles are not where the pictures moved them')


# Pick the sound packets that FFmpeg plays: not marked as discarded, and less any wholly inside the samples it says to
# skip at the start. Input: the packet list from ffprobe. Output: the remaining packets.
def _heard(packets):
    """The sound packets FFmpeg plays: those it does not mark as discarded, less any wholly inside the samples it
    says to skip at the start. For some codecs it marks a packet before the first edit only in that way."""
    # Packets without the 'D' (discard) flag.
    kept = [packet for packet in packets if 'D' not in packet.get('flags', '')]
    # Number of samples to skip at the start: the sum of 'skip_samples' in the first kept packet's side data.
    skip = sum(item.get('skip_samples', 0) for item in kept[0].get('side_data_list', [])) if kept else 0
    # Index of the first packet that is played.
    first = 0
    # While a packet lasts no longer than the skip left, it is wholly inside the skipped samples.
    while first < len(kept) and 0 < kept[first].get('duration', 0) <= skip:
        # Use up that much skip.
        skip -= kept[first]['duration']
        # Move on.
        first += 1
    # Hand back the packets from the first played one.
    return kept[first:]


# True when every planned edit list reads back from the written file as planned.
def _edits_match(written, plan):
    # For every planned track: it must exist in the written file and its edits must equal the plan.
    return all(position in written and _edits(written[position]) == entries
               for position, entries in plan['edits'].items())


# _same_pcm: whether the sound of a PCM stream is the same bytes in both files once the samples that were left out are taken from the
# original (D-496). FFmpeg shows PCM in packets of many samples, so a cut inside one makes a different packet and the hashes cannot be
# compared; the bytes can. Inputs: the two file paths, the two packet lists (with 'pos' and 'size'), the stream number, the bytes of one
# sample and the left-out sample ranges [(first, end)]. Output: True when equal. Side effect: reads both files (once, in pieces).
def _same_pcm(before, after, original, stored, stream, block, ranges):
    """True when the stream's bytes in before, less the sample ranges, equal its bytes in after."""
    # Hash of the written file's bytes of the stream.
    written = hashlib.sha256()
    # Hash of the original's bytes without the samples left out.
    wanted = hashlib.sha256()
    # The written file: every packet of the stream, in order.
    with open(after, 'rb') as file:
        # Each packet.
        for packet in stored:
            # Only this stream's.
            if packet['stream_index'] == stream:
                # Read its bytes where it sits.
                file.seek(int(packet['pos']))
                # Add them.
                written.update(file.read(int(packet['size'])))
    # The byte ranges to leave out.
    skipped = [(first * block, end * block) for first, end in ranges]
    # Where the stream is now, in bytes of the original.
    at = 0
    # The original: every packet of the stream, in order.
    with open(before, 'rb') as file:
        # Each packet.
        for packet in original:
            # Only this stream's.
            if packet['stream_index'] != stream:
                # Next.
                continue
            # Read its bytes where it sits.
            file.seek(int(packet['pos']))
            # They are cut at the ends of any range that crosses them.
            data = file.read(int(packet['size']))
            # The bytes of this packet that stay: those outside every range.
            keep, place = bytearray(), 0
            # Each range that touches this packet, in order.
            for first, end in skipped:
                # Not touching.
                if end <= at or first >= at + len(data):
                    # Next range.
                    continue
                # The part before this range.
                keep += data[place:max(first - at, place)]
                # Move past the range.
                place = max(place, min(end - at, len(data)))
            # The part after the last range.
            keep += data[place:]
            # Add what stays.
            wanted.update(bytes(keep))
            # Move on.
            at += len(data)
    # Equal bytes.
    return written.digest() == wanted.digest()


# Verify the file written by write_join_edits against the plan. Compares packet data (SHA-256 hashes from ffprobe),
# the read-back edit lists, time tables, the rest of the movie index and what FFmpeg would show and play. Raises
# ValueError, with a plain message, on any difference. Side effects: runs ffprobe several times.
def verify_join_edits(before, after, plan, sections, ffprobe):
    """Raise unless after is before with exactly the planned edits and every section's sound in step."""
    # Sound tracks that had samples left out (D-496), by position, with the ranges.
    cut = {position: ranges for position, ranges in plan.get('dropped', {}).items() if ranges}
    # Packets of the original, ignoring its edit lists.
    original = _packets(ffprobe, before, True)
    # Packets of the written file, ignoring its edit lists.
    stored = _packets(ffprobe, after, True)
    # Read the old movie index.
    with open(before, 'rb') as file:
        # The movie index boxes (third item of the result).
        _, _, old = library.mp4_movie_index(file)
    # Read the new movie index.
    with open(after, 'rb') as file:
        # The movie index boxes (third item of the result).
        _, _, new = library.mp4_movie_index(file)
    # FFmpeg numbers tracks in the order the movie holds them.
    # Stream number of each track by position.
    numbers = {position: number for number, (position, _, _) in enumerate(_tracks(old))}
    # Streams of fixed-size samples (PCM): FFmpeg groups many samples in one packet, so their packets are not the file's samples and
    # a cut inside a packet cannot be compared packet by packet. Stream number to the bytes of one sample.
    blocks = {}
    # The original's packets without the ones left out: each stream's packets come in the order of its samples.
    if cut:
        # The old tracks by position.
        old_tracks = {position: boxes for position, _, boxes in _tracks(old)}
        # Each cut track's constant sample size, or 0 when its samples differ in size.
        for position in cut:
            # The 'stsz' payload: version and flags, the constant size, the count.
            constant = struct.unpack_from('>I', _table(old_tracks[position])[b'stsz'], 4)[0]
            # A constant size means one sample is one block of that many bytes (PCM).
            if constant:
                # Remember it for the stream.
                blocks[numbers[position]] = constant
        # Stream number of each cut track, by position (packet by packet: not the PCM ones).
        left_out = {numbers[position]: ranges for position, ranges in cut.items() if numbers[position] not in blocks}
        # How many packets of each stream have been seen.
        seen = Counter()
        # The packets that stay.
        remaining = []
        # Walk them in the order given.
        for packet in original:
            # PCM streams are compared by their bytes below.
            if packet['stream_index'] in blocks:
                # Left aside here.
                remaining.append(packet)
                # Next packet.
                continue
            # Which sample of its stream this is.
            index = seen[packet['stream_index']]
            seen[packet['stream_index']] += 1
            # Left out when inside one of the stream's ranges.
            if not any(first <= index < end for first, end in left_out.get(packet['stream_index'], ())):
                # Kept.
                remaining.append(packet)
        # From here on the original is what is left.
        original = remaining
        # The PCM streams: the original's bytes with the left-out samples removed must equal the written file's bytes.
        for position, ranges in cut.items():
            # Only the PCM ones.
            if numbers[position] in blocks:
                # Refuse when they differ.
                if not _same_pcm(before, after, original, stored, numbers[position], blocks[numbers[position]], ranges):
                    # Message shown to the user.
                    raise ValueError('Writing the edits changed a packet')
    # Positions of the sound tracks that were re-timed.
    retimed = set(plan['timing'])
    # Positions of the text tracks that were re-timed.
    texts = set(plan['text'])
    # Their stream numbers.
    text_streams = {numbers[position] for position in texts}

    # Inner function: the sorted (stream, size, hash) triples of packets, leaving out text tracks and the PCM tracks compared by bytes.
    def plain(packets):
        # Picture and sound times follow the new tables. Their packets must still be the same, in the same order.
        return sorted(((p['stream_index'], p['size'], p['data_hash'])
                       for p in packets if p['stream_index'] not in text_streams and p['stream_index'] not in blocks),
                      key=lambda packet: packet[0])

    # The packets of both files must be the same apart from times.
    if plain(original) != plain(stored):
        # Message shown to the user.
        raise ValueError('Writing the edits changed a packet')
    # New tracks by position.
    written = {position: boxes for position, _, boxes in _tracks(new)}
    # The edit lists must read back as planned.
    if not _edits_match(written, plan):
        # Message shown to the user.
        raise ValueError('The edit lists read back differently from the plan')
    # For each re-timed sound track: its planned time table and duration.
    for position, (runs, duration) in plan['timing'].items():
        # Its media boxes.
        media = _children(written[position][b'mdia'])
        # The time table and duration read back must equal the plan.
        if (list(_runs(_table(written[position])[b'stts'])) != runs
                or _timed(media[b'mdhd'])[1] != duration):
            # Message shown to the user.
            raise ValueError('The sound durations read back differently from the plan')
    # For each video track in the plan.
    for position, tables in plan['video'].items():
        # Its sample table.
        table = _table(written[position])
        # Read back the composition offsets, or zeros when the box was left out.
        offsets = ([value for count, value in _runs(table[b'ctts']) for _ in range(count)] if b'ctts' in table
                   else [0] * len(tables['offsets']))
        # Time table, offsets and duration must equal the plan.
        if (list(_runs(table[b'stts'])) != tables['stts'] or offsets != tables['offsets']
                or _timed(_children(written[position][b'mdia'])[b'mdhd'])[1] != tables['duration']):
            # Message shown to the user.
            raise ValueError('The video times read back differently from the plan')
    # Positions of the video tracks.
    pictures = set(plan['video'])
    # The remaining parts of the movie index must be the same before and after.
    if _unchanged_parts(old, retimed, texts, pictures, set(cut)) != _unchanged_parts(new, retimed, texts, pictures, set(cut)):
        # Message shown to the user.
        raise ValueError('Writing the edits changed more of the movie index than intended')
    # Check 1: the AAC roll groups.
    _check_sound_groups(new, sections)
    # Check 2: decode delays.
    _check_decode_delay(new)
    # Check 4: sound placement.
    _check_sound(new, sections, plan.get('limit', 0))
    # Check 5: chapters and subtitles.
    _check_text(before, after, plan, sections, old, new, ffprobe)
    # FFmpeg also lists packets it reads ahead and throws away, so only the ones it keeps are compared.
    # Packets as FFmpeg presents them with the edit lists on.
    presented = _packets(ffprobe, after, False)
    # Check 3: the first picture of every section.
    _check_shown(new, sections, stored, presented, numbers[_video(old)[0]])
    # The written movie timescale.
    scale = _timed(dict(new)[b'mvhd'])[0]
    # For each track of the old file.
    for position, handler, _ in _tracks(old):
        # Text tracks were checked above.
        if position in texts:
            # Skip them.
            continue
        # The track's stream number.
        number = numbers[position]
        # The presented packets of this track.
        mine_shown = [p for p in presented if p['stream_index'] == number]
        # Count of the hashes FFmpeg shows (for sound, only the packets it really plays).
        shown = Counter(p['data_hash'] for p in (mine_shown if handler == b'vide' else _heard(mine_shown))
                        if 'D' not in p.get('flags', ''))
        # Count of the hashes of the original packets.
        mine = [p['data_hash'] for p in original if p['stream_index'] == number]
        # Pictures.
        if handler == b'vide':
            # Exactly the planned pictures must be shown.
            if shown != Counter(mine[sample] for sample in plan['visible'][position]):
                # Message shown to the user.
                raise ValueError('Players would not show exactly the planned pictures')
        # Sound.
        else:
            # The track's media timescale.
            rate = _timed(_children(written[position][b'mdia'])[b'mdhd'])[0]
            # Windows (start, end) in media time of each planned real edit.
            windows = [(media, media + Fraction(duration * rate, scale))
                       for duration, media in plan['edits'][position] if media != -1]
            # Hashes of packets wholly inside an edit window, and those the window's edge cuts through.
            inside, touching = Counter(), Counter()
            # Walk the original packets.
            for packet in stored:
                # Only this track's.
                if packet['stream_index'] != number:
                    # Skip the others.
                    continue
                # Start and end of the packet in media time.
                first, last = packet['pts'], packet['pts'] + packet.get('duration', 0)
                # Wholly inside a window.
                if any(begin <= first and last <= end for begin, end in windows):
                    # Count it.
                    inside[packet['data_hash']] += 1
                # Or cut through by a window's edge.
                elif any(first < end and last > begin for begin, end in windows):
                    # Count it.
                    touching[packet['data_hash']] += 1
            # Every packet wholly inside an edit must play, and nothing outside every edit may. FFmpeg plays
            # whole packets, so one that an edit's start or end cuts through may play or not.
            # Sound that should play is missing, or sound that should not play does.
            if inside - shown or shown - inside - touching:
                # Message shown to the user.
                raise ValueError('Players would not play the planned sound')


# Web-optimised ("fast start") files: the movie index in front of the media data (D-116, #225).
# A free box right behind the index is the reserve that a later edit may grow the index into.
# Reserve left behind the index for video files: 256 KiB, in a 'free' box, so a later edit can grow the index in place.
RESERVE_VIDEO = 256 * 1024
# Reserve for sound-only files: 16 KiB.
RESERVE_SOUND = 16 * 1024


# Pass every chunk offset in a movie-index payload through 'mapper'. Inputs: the payload bytes, mapper (a function from
# an old offset to a new one), widen (let a 32-bit table become 64-bit when a new offset no longer fits) and plain (write
# every table as 32-bit, used to compare two indexes apart from the offsets). Output: the new payload bytes.
def _remap_offsets(body, mapper, widen=True, plain=False):
    """body with every chunk offset passed through mapper; a 32-bit table whose offsets no longer fit becomes 64-bit."""
    # Output bytes.
    result = b''
    # Visit each child box of this payload.
    for key, value in library.atoms(body):
        # Container boxes are searched recursively.
        if key in CONTAINERS:
            # Recurse into the container.
            value = _remap_offsets(value, mapper, widen, plain)
        # Chunk offset tables: 'stco' (32-bit) and 'co64' (64-bit).
        elif key in {b'stco', b'co64'}:
            # Entry format: 'I' unsigned 32-bit for stco, 'Q' unsigned 64-bit for co64.
            form = 'I' if key == b'stco' else 'Q'
            # Number of entries is the 4-byte number at byte 4.
            count = struct.unpack_from('>I', value, 4)[0]
            # Map each entry (entries start at byte 8).
            entries = [mapper(entry) for entry in struct.unpack_from(f'>{count}{form}', value, 8)]
            # In plain mode every table is written as stco.
            if plain:
                # Rename the box and use 32-bit entries.
                key, form = b'stco', 'I'
            # A 32-bit table whose new offsets no longer fit must become a 64-bit one.
            elif key == b'stco' and widen and any(entry > LARGEST_32 for entry in entries):
                # Rename the box and use 64-bit entries.
                key, form = b'co64', 'Q'
            # Keep the 8 header bytes and write the new entries.
            value = value[:8] + struct.pack(f'>{count}{form}', *entries)
        # Add the child box to the output.
        result += library.box(key, value)
    # Hand back the bytes.
    return result


# List the top-level boxes of an open file as (name, start, size, header size) tuples.
def _top_boxes(file):
    # find_boxes walks from byte 0 to the end; file.seek(0, 2) moves to the end and returns the file size.
    return list(library.find_boxes(file, 0, file.seek(0, 2)))


# True when the file is web-optimised for this reserve: the index ('moov') is before the first 'mdat', a 'free' box of
# at least 'reserve' bytes follows it, and no other empty box sits before the media data. Input: the top-level boxes.
def _web_optimised(boxes, reserve):
    """True when the index is in front of the media data, a free box of at least reserve follows it, and no other
    empty box (such as an old index an in-place edit left behind) sits in front of the media data."""
    # Names of the top-level boxes in order.
    kinds = [item[0] for item in boxes]
    # Positions of the index and of the first media data.
    index_at, first_data = kinds.index(b'moov'), kinds.index(b'mdat')
    # The index is after the media data: not fast start.
    if index_at > first_data:
        # Report it.
        return False
    # Any 'free' or 'skip' box before the media data other than the one right behind the index.
    if any(kind in {b'free', b'skip'} for number, kind in enumerate(kinds[:first_data]) if number != index_at + 1):
        # Report it.
        return False
    # Size of the 'free' box right behind the index, or 0.
    following = boxes[index_at + 1][2] if index_at + 1 < len(boxes) and kinds[index_at + 1] == b'free' else 0
    # It must be at least the reserve.
    return following >= reserve


# True when the file at 'path' is already web-optimised with at least 'reserve' bytes of reserve AND its tracks are laid
# out in time order (layout_problem says None, D-594): a file whose subtitle, caption or chapter data lies far from the
# picture is not "already done", so editing it with the setting on fixes it. A file without exactly one index and some
# media data is reported as not (False).
def already_web_optimised(path, reserve):
    # Open the file.
    with open(path, 'rb') as file:
        # Read its top-level boxes.
        boxes = _top_boxes(file)
    # Names of the boxes.
    kinds = [item[0] for item in boxes]
    # One index and some media data are needed.
    if kinds.count(b'moov') != 1 or b'mdat' not in kinds:
        # Report it.
        return False
    # The index in front with its reserve, and the media data of every track laid out in time order (D-594).
    return _web_optimised(boxes, reserve) and layout_problem(path) is None


# Where the movie index is: 'front' (before the media data), 'end' (after it) or None when the file has no single index and
# media data. Used to say in the Run Log why a rewrite happens.
def index_place(path):
    # Open the file.
    with open(path, 'rb') as file:
        # Read its top-level boxes.
        boxes = _top_boxes(file)
    # Names of the boxes.
    kinds = [item[0] for item in boxes]
    # One index and some media data are needed.
    if kinds.count(b'moov') != 1 or b'mdat' not in kinds:
        # Cannot say.
        return None
    # Front when the index comes before the first media data box.
    return 'front' if kinds.index(b'moov') < kinds.index(b'mdat') else 'end'


# Size of the 'free' box directly after the movie index, 0 when there is none.
def reserve_after_index(path):
    """The bytes of a free box right behind the movie index, 0 when there is none (or the index is not first)."""
    # Open the file.
    with open(path, 'rb') as file:
        # Read its top-level boxes.
        boxes = _top_boxes(file)
    # Walk the boxes with their numbers.
    for number, (kind, _, _, _) in enumerate(boxes):
        # Find the index.
        if kind == b'moov':
            # A 'free' box straight behind it.
            if number + 1 < len(boxes) and boxes[number + 1][0] == b'free':
                # Its size (the third item of the tuple).
                return boxes[number + 1][2]
            # No free box behind it.
            return 0
    # No index at all.
    return 0


# True when the movie index holds at least one video track (a handler of type 'vide').
def has_video(movie):
    # Visit each box of the movie index.
    for kind, payload in movie:
        # Tracks only.
        if kind == b'trak':
            # Read the track's media boxes.
            for name, value in library.atoms(dict(library.atoms(payload))[b'mdia']):
                # The handler box names the kind of track; its type is 4 bytes at byte 8.
                if name == b'hdlr' and value[8:12] == b'vide':
                    # Found video.
                    return True
    # No video track.
    return False


# Say how much reserve to leave: RESERVE_VIDEO for a file with video, RESERVE_SOUND for sound only. A file that is not
# an MP4 or MOV (read_movie gives None) is treated as sound only.
def reserve_for(path):
    """The reserve to leave: 256 KB for a file with video, 16 KB for sound only."""
    # The 'or []' stands in for a missing movie index.
    return RESERVE_VIDEO if has_video(read_movie(path) or []) else RESERVE_SOUND


# The size of one read when sample bytes are checked: large reads keep a big file moving at the speed of the disk.
DIGEST_BLOCK = 16 << 20


# The sizes of a track whose samples all have one size (uncompressed sound: one frame each), kept as two numbers instead of
# one list entry per sample (D-604). A 2-hour 48 kHz sound track has 345 million samples; as a list that is gigabytes.
# It behaves like the list it replaces for length, indexing, slicing, iteration and comparison.
class _SameSizes:
    """len(), indexing, slicing, iteration and == like [size] * count, without the list."""

    # Remember the size and the count.
    def __init__(self, size, count):
        """size is the byte size of every sample, count the number of samples."""
        # Both numbers.
        self.size, self.count = size, count

    # The number of samples.
    def __len__(self):
        """The number of samples."""
        # As given.
        return self.count

    # One size, or a shorter run of the same size for a slice.
    def __getitem__(self, place):
        """The size of one sample, or a _SameSizes for a slice."""
        # A slice: its length, from the usual rules for slices.
        if isinstance(place, slice):
            # How many samples the slice covers.
            return _SameSizes(self.size, len(range(*place.indices(self.count))))
        # One sample: negative places count from the end.
        if not -self.count <= place < self.count:
            # Like a list.
            raise IndexError('sample index out of range')
        # Every sample has the same size.
        return self.size

    # Visit every sample (slow for a long track; the digest and the layout code never do).
    def __iter__(self):
        """Each size in turn."""
        # The same number, count times.
        return itertools.repeat(self.size, self.count)

    # Equal to another _SameSizes of the same size and count, or to a list of the same numbers.
    def __eq__(self, other):
        """True when other holds the same count of the same size."""
        # Another compact list.
        if isinstance(other, _SameSizes):
            # Same two numbers (two empty ones are equal whatever the size).
            return self.count == other.count and (self.size == other.size or not self.count)
        # A real list or tuple.
        if isinstance(other, (list, tuple)):
            # Same length and every entry equal.
            return len(other) == self.count and all(item == self.size for item in other)
        # Anything else is not equal.
        return NotImplemented

    # Not hashable, like a list.
    __hash__ = None


# Running totals for _SameSizes: total[n] is the bytes of the first n samples. Only indexing is needed by _chunk_spans.
class _SameTotals:
    """total[n] = n * size, for a track whose samples all have one size."""

    # Remember the size.
    def __init__(self, size):
        """size is the byte size of every sample."""
        # Keep it.
        self.size = size

    # The bytes of the first n samples.
    def __getitem__(self, count):
        """count times the size."""
        # Simple product.
        return count * self.size


# Work out, for one track, where its samples lie in the file, as a list of (offset, length) stretches in track order.
# Chunks that follow each other directly in the file are joined into one stretch, so the file is read in long runs and
# not one small piece per chunk. Inputs: the sample sizes, the sample-to-chunk rows (first chunk, samples per chunk,
# description) and the chunk offsets. Output: (stretches, number of samples the chunks used). Each chunk is found by
# walking the rows once (a pointer that only moves forward), so the work grows with the number of chunks, not chunks
# times rows. Raises ValueError when the rows do not start at chunk 1.
def _chunk_spans(sizes, runs, chunks):
    """([(offset, length)], samples used) for a track; touching chunks are joined into one stretch."""
    # How many samples there are.
    count = len(sizes)
    # Every sample the same size (uncompressed sound, D-604): the bytes of a run of samples are its count times that size, so
    # no list of running totals (hundreds of millions of numbers for a long file) is built.
    if isinstance(sizes, _SameSizes):
        # The bytes of samples a..b are (b - a) * size.
        total = _SameTotals(sizes.size)
    # Otherwise running totals of the sizes: the bytes of samples a..b are total[b] - total[a].
    else:
        # Start at zero.
        total = [0]
        # Build them in one pass.
        for each in sizes:
            # Add this sample.
            total.append(total[-1] + each)
    # The stretches found so far.
    spans = []
    # The row in force, and the number of the next sample.
    row, sample = 0, 0
    # Visit each chunk, numbered from 1.
    for number, offset in enumerate(chunks, 1):
        # Move to the last row that starts at or before this chunk.
        while row + 1 < len(runs) and runs[row + 1][0] <= number:
            # The next row is in force.
            row += 1
        # No row covers this chunk.
        if not runs or runs[row][0] > number:
            # Message shown to the user.
            raise ValueError('The sample tables disagree.')
        # Samples in this chunk.
        per = runs[row][1]
        # Their bytes (a chunk that runs past the last sample is cut at it, and the caller's count check fails).
        length = total[min(sample + per, count)] - total[min(sample, count)]
        # Next chunk starts with the next sample.
        sample += per
        # Nothing in this chunk.
        if not length:
            # Nothing to read.
            continue
        # This chunk starts exactly where the last stretch ended: make that stretch longer.
        if spans and spans[-1][0] + spans[-1][1] == offset:
            # Longer by this chunk.
            spans[-1] = (spans[-1][0], spans[-1][1] + length)
        # Otherwise a new stretch.
        else:
            # Start it.
            spans.append((offset, length))
    # The stretches and the count of samples used.
    return spans, sample


# Feed the bytes of the given stretches, in order, to a digest. Inputs: a file opened for reading, the (offset, length)
# stretches and the hash object. Reads large blocks into one reused buffer, so no Python work happens per sample.
# Raises ValueError when a stretch lies outside the file.
def _hash_spans(file, spans, digest):
    """Feed the bytes of the stretches, in order, to the digest, reading DIGEST_BLOCK bytes at a time."""
    # One buffer is reused for every read.
    buffer = bytearray(DIGEST_BLOCK)
    # A view of it, so a short block can be hashed without copying.
    view = memoryview(buffer)
    # Visit each stretch.
    for offset, length in spans:
        # Jump to the start of the stretch.
        file.seek(offset)
        # Until the stretch is used up.
        while length:
            # Read the next block straight into the buffer.
            got = file.readinto(view[:min(length, DIGEST_BLOCK)])
            # A short read means the stretch lies outside the file.
            if not got:
                # Message shown to the user.
                raise ValueError('A sample lies outside the file.')
            # Feed the digest.
            digest.update(view[:got])
            # Less left.
            length -= got


# Sample entry formats that hold uncompressed sound: every sample of the track is one frame (one value for each channel).
PCM_FORMATS = {b'sowt', b'twos', b'in24', b'in32', b'fl32', b'fl64', b'raw ', b'lpcm', b'ipcm', b'fpcm'}
# The share of a file's media data (1 percent) that may be dropped as "nothing points at it" without proof (D-597).
SLACK_SHARE = 0.01


# The bits in one value of ISO uncompressed sound ('ipcm', 'fpcm'), read from the 'pcmC' box among the child boxes that
# follow the 36-byte sound entry header, or None when there is no readable 'pcmC' (D-601). Input: those child boxes.
def _pcm_box_bits(children):
    """Bits per sample from the 'pcmC' box (size, type, version and flags, format flags, sample size), or None."""
    # Walk the child boxes.
    at = 0
    # Each needs its 8-byte header.
    while at + 8 <= len(children):
        # Size and type.
        size, kind = struct.unpack_from('>I4s', children, at)
        # A broken size ends the search.
        if size < 8 or at + size > len(children):
            # Not found.
            return None
        # The box wanted: 4 bytes of version and flags, 1 of format flags, 1 of sample size.
        if kind == b'pcmC' and size >= 14:
            # The sample size in bits (16, 24 or 32; 32 or 64 for floating point).
            return children[at + 13] or None
        # Next box.
        at += size
    # Not found.
    return None


# The size in bytes of one frame of uncompressed sound, from the sample description (stsd) of a sound track, or None when
# the track is not uncompressed sound or its entries do not agree (S1, D-597). Input: the 'stsd' payload. Reads the QuickTime
# sound description version 0 (channels and bits per sample), version 1 (bytes per frame) and version 2 (bytes per packet).
def _pcm_frame_size(stsd):
    """Bytes in one frame of uncompressed sound according to the sample description, or None when it is not that."""
    # The sizes found, one per entry.
    found = set()
    # The entries start after the 4 version/flags bytes and the 4-byte count.
    count, at = struct.unpack_from('>I', stsd, 4)[0], 8
    # Each entry.
    for _ in range(count):
        # Size and format of the entry.
        size, kind = struct.unpack_from('>I4s', stsd, at)
        # A broken entry cannot be judged.
        if size < 36 or at + size > len(stsd):
            # Not sure.
            return None
        # Only uncompressed sound formats give a frame size.
        if kind not in PCM_FORMATS:
            # Not uncompressed sound.
            return None
        # The sound description version, and the channels and bits per sample of versions 0 and 1.
        version = struct.unpack_from('>H', stsd, at + 16)[0]
        # Channels and bits per sample (version 0 and 1 fields).
        channels, bits = struct.unpack_from('>HH', stsd, at + 24)
        # D-601: ISO 'ipcm' and 'fpcm' entries keep the real bits per sample in their 'pcmC' box, not in the fixed 16 above.
        wide = _pcm_box_bits(stsd[at + 36:at + size]) if kind in (b'ipcm', b'fpcm') else None
        # Only 'ipcm' and 'fpcm' look there, and a missing box is no answer.
        if kind in (b'ipcm', b'fpcm') and wide is None:
            # Not sure.
            return None
        # Version 2 keeps its own fields further on.
        if wide:
            # Whole bytes of one value for each channel.
            frame = channels * ((wide + 7) // 8)
        # Version 2 of the QuickTime description.
        elif version == 2 and size >= 72:
            # Bytes per audio packet (a packet of this format holds frames_per_packet frames).
            per_packet, frames = struct.unpack_from('>II', stsd, at + 64)
            # One frame is the packet divided by its frames.
            frame = per_packet // frames if frames and per_packet % frames == 0 else 0
        # Version 1 states the bytes per frame.
        elif version == 1 and size >= 52 and struct.unpack_from('>I', stsd, at + 44)[0]:
            # Take it.
            frame = struct.unpack_from('>I', stsd, at + 44)[0]
        # Version 0: channels times the bytes of one value.
        else:
            # Bits are rounded up to whole bytes.
            frame = channels * ((bits + 7) // 8)
        # A zero size is no answer.
        if frame <= 0:
            # Not sure.
            return None
        # Remember it.
        found.add(frame)
        # Next entry.
        at += size
    # All entries must agree.
    return found.pop() if len(found) == 1 else None


# The true size of every sample of a track, and a plain reason when it cannot be trusted (S1, D-597). Inputs: the sample
# table as a dict of boxes and the handler type. Output: (sizes, reason). Some older QuickTime files record uncompressed
# sound with a sample size of 1 and the real size of a frame only in the sound description, so the 'stsz' number alone is
# not believed for sound: the description decides. A reason (not None) means "the sizes are as written but something does
# not agree": the time-ordered rewrite must not be used for the file (the digests still use these sizes, both files alike).
def _sample_sizes(table, handler):
    """([size of each sample], None or the plain reason the sizes cannot be trusted)."""
    # Uniform size (0 when sizes vary) and sample count.
    constant, count = struct.unpack_from('>II', table[b'stsz'], 4)
    # Varying sizes are written out, one for each sample.
    if not constant:
        # Read them.
        sizes = list(struct.unpack_from(f'>{count}I', table[b'stsz'], 12))
        # Nothing to doubt, except uncompressed sound of whole frames.
        frame = _pcm_frame_size(table[b'stsd']) if handler == b'soun' and b'stsd' in table else None
        # Each sample must hold whole frames.
        if frame and frame > 1 and any(item % frame for item in sizes):
            # Say so.
            return sizes, 'the sound sample sizes do not agree with the sound description'
        # Believed.
        return sizes, None
    # A constant size on a track that is not sound is believed as it is.
    if handler != b'soun':
        # Believed.
        return [constant] * count, None
    # What the description says (None when it is not uncompressed sound, or the entries disagree).
    frame = _pcm_frame_size(table[b'stsd']) if b'stsd' in table else None
    # The size field and the description agree.
    if frame == constant:
        # Believed; kept as two numbers, not one entry per frame (D-604).
        return _SameSizes(constant, count), None
    # Uncompressed sound whose size field says something else, usually 1: the frame size of the description is the truth.
    if frame:
        # The corrected sizes; the rewrite is refused because the file's own tables disagree.
        return _SameSizes(frame, count), 'the sound sample size does not agree with the sound description'
    # A size of 1 cannot be checked on anything but 8-bit mono; with no description to check it, it is not believed.
    if constant == 1:
        # As written, with the reason.
        return _SameSizes(constant, count), 'a sound track has a sample size of 1 that cannot be checked'
    # Compressed sound with a constant size: believed.
    return [constant] * count, None


# One short digest of the sample-description number (the stsc third column) that every sample of a track uses, after
# the 'stsc' rows and chunk count are expanded to one number per sample (D-602). Regrouping samples into other chunks
# changes the rows but not this meaning; a sample that now names another description changes it. Runs of equal numbers are
# joined as they are read, so a file with millions of samples costs a few rows of memory. Inputs: the rows (first chunk,
# samples per chunk, description), the number of chunks, the number of samples. Output: hex text.
def _description_digest(runs, chunk_count, sample_count):
    """A digest of the description number of each sample, independent of how samples are grouped into chunks."""
    # hashlib is imported here because only this code needs it.
    import hashlib
    # The running digest.
    digest = hashlib.sha256()
    # The run being built: its description number and how many samples so far.
    current, many = None, 0
    # The row in force and the samples placed so far.
    row, sample = 0, 0
    # Each chunk, numbered from 1.
    for number in range(1, chunk_count + 1):
        # Move to the last row that starts at or before this chunk.
        while row + 1 < len(runs) and runs[row + 1][0] <= number:
            # The next row is in force.
            row += 1
        # No row covers this chunk.
        if not runs or runs[row][0] > number:
            # Message shown to the user.
            raise ValueError('The sample tables disagree.')
        # Samples in this chunk, cut at the last sample.
        per = min(runs[row][1], sample_count - sample)
        # Nothing more to place.
        if per <= 0:
            # Done.
            break
        # The same number as the run before: make it longer.
        if runs[row][2] == current:
            # Longer.
            many += per
        # Otherwise close the run and start a new one.
        else:
            # Close the old run.
            if current is not None:
                # Feed it in.
                digest.update(f'{current}:{many};'.encode())
            # Start the new one.
            current, many = runs[row][2], per
        # Next chunk starts with the next sample.
        sample += per
    # Close the last run.
    if current is not None:
        # Feed it in.
        digest.update(f'{current}:{many};'.encode())
    # The samples placed, so a short table differs from a full one.
    digest.update(f'n{sample}'.encode())
    # Hex text.
    return digest.hexdigest()


# Fingerprint every track of a file: its sample sizes and one SHA-256 digest of all its sample bytes, read through the
# chunk offsets. Used to prove that moving the index changed no sample. Raises ValueError for compact sizes, samples
# outside the file or tables that disagree.
def _digest_tracks(path):
    """For every track, its sample sizes and one digest of its sample bytes, read through the chunk offsets."""
    # hashlib is imported here because only this function needs it.
    import hashlib
    # The movie index.
    movie = read_movie(path)
    # One (sizes, digest) pair per track.
    result = []
    # Open the file for reading without Python's own buffer: the reads below are large and go straight to the buffer.
    with open(path, 'rb', buffering=0) as file:
        # Visit each box of the movie index.
        for kind, payload in movie:
            # Tracks only.
            if kind != b'trak':
                # Skip other boxes.
                continue
            # Walk down trak > mdia > minf > stbl to the sample table, turning each level into a dict of its child boxes.
            stbl = dict(library.atoms(dict(library.atoms(dict(library.atoms(payload))[b'mdia']))[b'minf']))[b'stbl']
            # The sample table as a dict.
            table = dict(library.atoms(stbl))
            # The compact size box 'stz2' is not supported here.
            if b'stz2' in table:
                # Message shown to the user.
                raise ValueError('Compact sample sizes are not supported.')
            # The handler type (such as vide, soun).
            handler = dict(library.atoms(dict(library.atoms(payload))[b'mdia']))[b'hdlr'][8:12]
            # The true size of each sample (S1, D-597): for uncompressed sound the sound description decides, so a wrong
            # 'stsz' number cannot make the digest skip bytes. Either one repeated size or the list of sizes.
            sizes = _sample_sizes(table, handler)[0]
            # Chunk offsets: 64-bit when 'co64' exists.
            if b'co64' in table:
                # The count is at byte 4 of the table; unpack that many 64-bit offsets starting at byte 8.
                chunks = struct.unpack_from(f'>{struct.unpack_from(">I", table[b"co64"], 4)[0]}Q', table[b'co64'], 8)
            # Otherwise 32-bit offsets from 'stco'.
            else:
                # Unpack that many 32-bit offsets starting at byte 8.
                chunks = struct.unpack_from(f'>{struct.unpack_from(">I", table[b"stco"], 4)[0]}I', table[b'stco'], 8)
            # The sample-to-chunk table.
            stsc = table[b'stsc']
            # Its rows: (first chunk, samples per chunk, description number).
            runs = [struct.unpack_from('>III', stsc, 8 + 12 * n) for n in range(struct.unpack_from('>I', stsc, 4)[0])]
            # The running digest, which sees the sample bytes in track order.
            digest = hashlib.sha256()
            # The stretches of the file the samples lie in, in track order, and how many samples they cover.
            spans, sample = _chunk_spans(sizes, runs, chunks)
            # Read each stretch in large blocks and feed it to the digest.
            _hash_spans(file, spans, digest)
            # Every sample must have been used.
            if sample != len(sizes):
                # Message shown to the user.
                raise ValueError('The sample tables disagree.')
            # Keep this track's sizes, its digest and the digest of the description number of every sample (D-602).
            result.append((sizes, digest.hexdigest(), _description_digest(runs, len(chunks), len(sizes))))
    # Hand back the list.
    return result


# The movie index with every chunk offset set to zero in a 32-bit table, so two files can be compared apart from where
# the data lies and how wide the offsets are. Output: bytes.
def _plain_index(path, chunking=True):
    """The movie index with every chunk offset set to zero in a 32-bit table, so two files can be compared apart from
    where the data lies and how wide the offsets are. With chunking False the chunk tables are left out altogether."""
    # Read the movie index.
    movie = read_movie(path)
    # Without the chunk tables: compare everything else.
    if not chunking:
        # The index with 'stsc', 'stco' and 'co64' removed.
        return _without_chunking(library.encode_boxes(movie))
    # Zero every offset and write all tables as 32-bit.
    return _remap_offsets(library.encode_boxes(movie), lambda entry: 0, plain=True)


# Collect (kind, payload) of the boxes make_fast_start must understand: 'saio' (encryption sample offsets), 'iloc'
# (item locations) and 'dref' (data references), looking inside the boxes that hold them. 'found' is filled in place;
# 'depth' limits how deep the search goes.
def _walk_boxes(body, found, depth=0):
    """Collect (kind, payload) for the boxes make_fast_start must understand, looking inside the boxes that hold them."""
    # Visit each child box.
    for key, value in library.atoms(body):
        # These two kinds hold file offsets that this code does not move.
        if key in {b'saio', b'iloc'}:
            # Remember the box.
            found.append((key, value))
        # Data references say whether media data lives in another file.
        elif key == b'dref':
            # Remember the box.
            found.append((key, value))
        # Look inside boxes that may hold them, but not more than 12 levels deep (a guard against damaged files).
        elif key in CONTAINERS | {b'dinf', b'edts', b'udta', b'meta', b'mvex'} and depth < 12:
            # A "meta" box is a full box in an MP4 (four bytes of version and flags first) and a plain one in QuickTime.
            # Skip the 4 version/flags bytes when the handler box follows after them.
            inner = value[4:] if key == b'meta' and value[8:12] == b'hdlr' else value
            # Search the inner payload.
            _walk_boxes(inner, found, depth + 1)


# Refuse files in which something other than the chunk offset tables points into the media data, because
# make_fast_start would leave it pointing at the wrong bytes. Inputs: the open file, its top-level boxes and the movie
# index payload. Raises ValueError, in plain words, naming the problem.
def _refuse_other_offsets(file, boxes, movie_body):
    """make_fast_start moves the media data and only rewrites the chunk offset tables. A file that also keeps offsets
    elsewhere (encryption sample information, item locations, data held in another file) would be left pointing at
    the wrong bytes, so it is refused and kept as it is."""
    # Found boxes of interest.
    found = []
    # Look inside the movie index.
    _walk_boxes(movie_body, found)
    # The top-level 'meta' box may hold item locations too.
    for kind, start, size, header in boxes:
        # Only 'meta' boxes.
        if kind == b'meta':
            # Jump to its payload.
            file.seek(start + header)
            # Read it.
            payload = file.read(size - header)
            # Search it, skipping the version/flags bytes when present.
            _walk_boxes(payload[4:] if payload[8:12] == b'hdlr' else payload, found)
    # Check each box found.
    for kind, value in found:
        # Encryption or sample information offsets.
        if kind == b'saio':
            # Refuse.
            raise ValueError('The file has encryption or sample information offsets, which moving the index would '
                             'leave wrong.')
        # Item locations.
        if kind == b'iloc':
            # Refuse.
            raise ValueError('The file has item locations (such as a still picture), which moving the index would '
                             'leave wrong.')
        # A data reference box: its entry count is at byte 4.
        count = struct.unpack_from('>I', value, 4)[0]
        # Walk the entries (they start at byte 8).
        for number, (entry, payload) in enumerate(library.atoms(value[8:])):
            # Ignore anything past the stated count.
            if number >= count:
                # Stop.
                break
            # Flag bit 1 means the data is in this same file; without it the data is elsewhere.
            if not payload[3] & 1:
                # Refuse.
                raise ValueError('The file keeps some of its media data in another file, so it cannot be '
                                 'web-optimised.')


# plain_damage re-raises low-level parsing errors from this function as ValueError saying the movie index is damaged.
# Write 'target' as 'source' with the movie index in front of the media data, followed by a free box of at least
# 'reserve' bytes (D-116, #225). The media bytes are copied unchanged and every chunk offset moves with them. Inputs:
# source and target paths, the reserve in bytes, an optional callback that receives progress from 0 to 1, and an optional
# about_to_write() called once after every refusal check, just before the rewrite starts (B81-b).
# Output: True when written, False when source already is fast start with that reserve. Side effects: creates target
# (mode 'xb', never overwrites) and removes it again if anything fails, including a Stop (BaseException).
@plain_damage('movie index of the file')
def make_fast_start(source, target, reserve=RESERVE_VIDEO, update_progress=None, about_to_write=None, note=None):
    """Write target as source with the movie index in front of the media data, followed by a free box of at least
    reserve bytes. Returns False, writing nothing, when source already is fast start with that much reserve.

    Refuses fragmented files, files with more than one index and compressed indexes with a ValueError. The media
    bytes are copied unchanged; every chunk offset moves with them, and a 32-bit table whose offsets pass 4 GiB
    becomes a 64-bit one. The result is checked: fast start, the reserve there, every track's sample sizes and
    sample bytes equal, and the rest of the index (duration, tracks, chapters) equal.

    note(text), when given, receives one plain sentence whenever the tracks are NOT put in playing order although they
    might need it (a file this code cannot re-order, or a re-ordered file that did not pass its own check, D-597)."""
    # The time-ordered writer first. If its result does not reach the layout it aims at (it should always), the old
    # box-by-box move is used instead of giving up (S2, D-597).
    try:
        # The normal attempt.
        return _make_fast_start(source, target, reserve, update_progress, about_to_write, note, True)
    # The check of the re-ordered copy said the layout was not reached; the copy is already removed.
    except _LayoutNotReached as error:
        # Tell the Run Log.
        if note:
            # Plain sentence.
            note(f'The tracks could not be put in playing order ({error}), so they stay in their old order.')
        # The box move, which changes no sample; the caller was told about the rewrite already.
        return _make_fast_start(source, target, reserve, update_progress, None, None, False)


# Raised when a time-ordered copy passed every sample check but still has tracks far from the picture; make_fast_start then
# uses the old box-by-box move.
class _LayoutNotReached(ValueError):
    """The re-ordered file did not reach the layout it aims at."""


# The body of make_fast_start. relayout_allowed False means the time-ordered writer is not tried (the retry after
# _LayoutNotReached).
def _make_fast_start(source, target, reserve, update_progress, about_to_write, note, relayout_allowed):
    """make_fast_start with the choice of whether the time-ordered writer may be used."""
    # A negative reserve counts as none.
    reserve = max(0, int(reserve))
    # A free box needs at least its 8-byte header.
    if 0 < reserve < 8:
        # Use the smallest possible one.
        reserve = 8
    # Open the source for reading.
    with open(source, 'rb') as file:
        # Top-level boxes.
        boxes = _top_boxes(file)
        # Names.
        kinds = [item[0] for item in boxes]
        # A fragmented file (movie fragments or a fragment index) cannot be handled.
        if b'moof' in kinds or b'mfra' in kinds:
            # Message shown to the user.
            raise ValueError('A fragmented file cannot be made web-optimised.')
        # Exactly one movie index is needed.
        if kinds.count(b'moov') != 1:
            # Message shown to the user.
            raise ValueError('Expected one movie index.')
        # Some media data is needed.
        if b'mdat' not in kinds:
            # Message shown to the user.
            raise ValueError('The file has no media data.')
        # Position of the index.
        index_at = kinds.index(b'moov')
        # Position of the first media data.
        first_data = kinds.index(b'mdat')
        # The index's file position, size and header size.
        _, moov_start, moov_size, moov_header = boxes[index_at]
        # Jump to its payload.
        file.seek(moov_start + moov_header)
        # Read it.
        body = file.read(moov_size - moov_header)
        # A compressed index ('cmov') cannot be rewritten.
        if b'cmov' in dict(library.atoms(body)):
            # Message shown to the user.
            raise ValueError('A compressed movie index cannot be made web-optimised.')
        # Refuse files with other offsets.
        _refuse_other_offsets(file, boxes, body)
        # Whether the tracks' data lies far apart, or the file holds unused space (D-594). A file whose tables cannot be read
        # for this is not judged (inside the safe wrapper: an empty track or unusual table must not stop the old move).
        try:
            # The verdict, or none when the writer is not to be tried.
            problem = _layout_problem(boxes, body) if relayout_allowed else None
        # Anything unusual: no opinion, the old rules decide.
        except (ValueError, KeyError, IndexError, struct.error):
            # Not judged.
            problem = None
        # Already fast start with enough reserve and in time order: write nothing.
        if _web_optimised(boxes, reserve) and problem is None:
            # Tell the caller nothing was written.
            return False
        # Every refusal is behind us and a rewrite really follows: let the caller say why.
        if about_to_write:
            # The caller's note.
            about_to_write()
        # A layout problem asks for the time-ordered writer (D-594); where it cannot be used (unusual tables, data outside
        # the media boxes, too many samples) the box-by-box move below is used as before.
        relayout = False
        # Why the tracks stay in their old order, for the Run Log (None when nothing is wrong with the order).
        stays = None
        # Only when the layout is not time-ordered.
        if problem is not None:
            # Try the time-ordered writer.
            try:
                # Write the copy; it removes a half-written target itself.
                _write_time_ordered(file, boxes, body, target, reserve, update_progress)
                # It worked.
                relayout = True
            # Not possible for this file: the old move below is used, which also refuses what it cannot do.
            except (ValueError, KeyError, IndexError, struct.error) as error:
                # A file that ends early is a real fault, not a reason to use another writer.
                if 'ended early' in str(error):
                    # Pass it on.
                    raise
                # The reason, in the Run Log's words.
                stays = str(error) if isinstance(error, ValueError) and str(error)[:1].islower() else 'its tables are unusual'
        # A file this code cannot judge: say why its tracks keep their order, whenever the file is written at all.
        elif relayout_allowed:
            # The reason, or None.
            stays = _layout_verdict(boxes, body)[1]
        # The tracks are not put in order: say why, in plain words.
        if stays and note:
            # The sentence.
            note(f'The data of the tracks was left in its old order: {stays}.')
        # The index is already in front with its reserve and the order could not be fixed: nothing more to write.
        if not relayout and problem is not None and _web_optimised(boxes, reserve):
            # Tell the caller nothing was written.
            return False
        # The old box-by-box move, when the time-ordered writer was not used.
        if not relayout:
            # The 'free' box right behind the index, if any.
            following = boxes[index_at + 1] if index_at + 1 < len(boxes) and boxes[index_at + 1][0] == b'free' else None
            # What stays in front of the media data, what is left out (the index, its own reserve and any other empty
            # box, such as the space an in-place edit left where an old index was), what follows.
            # The index and its own reserve are left out.
            left_out = {index_at} | ({index_at + 1} if following else set())
            # Any other empty box in front of the media data is left out too.
            left_out |= {number for number, item in enumerate(boxes[:first_data]) if item[0] in {b'free', b'skip'}}
            # Boxes that stay in front of the media data.
            head = [item for number, item in enumerate(boxes[:first_data]) if number not in left_out]
            # Boxes from the media data on.
            tail = [item for number, item in enumerate(boxes) if number >= first_data and number not in left_out]
            # Their total size.
            head_size = sum(item[2] for item in head)
            # The new free box, filled with zero bytes (the 8-byte header is part of the reserve).
            free_box = library.box(b'free', bytes(reserve - 8)) if reserve else b''
            # First guess of the new index size: the old one.
            index_size = moov_size
            # Repeat until the size settles (at most 4 rounds); widening tables can change it.
            for _ in range(4):
                # Where the media data starts: head, index and reserve come first.
                data_start = head_size + index_size + len(free_box)
                # New file positions of each tail box.
                segments, cursor = [], data_start
                # Visit each box after the index.
                for _, start, size, _ in tail:
                    # Remember its old start, its size and its new start.
                    segments.append((start, size, cursor))
                    # Move on.
                    cursor += size
                # New positions of the boxes kept in front.
                kept = [(item[1], item[2], position) for item, position in zip(head, _positions(head))]

                # Inner function: map an old chunk offset to its new place, by finding the box it lies in.
                def mapper(entry, places=kept + segments):
                    # Visit each (old start, size, new start).
                    for start, size, new in places:
                        # The offset is inside this box.
                        if start <= entry < start + size:
                            # Same place within the moved box.
                            return new + entry - start
                    # An offset outside every box cannot be moved.
                    raise ValueError('A chunk offset points outside the file\'s boxes.')
                # Build the new index with every offset mapped.
                moov = library.box(b'moov', _remap_offsets(body, mapper))
                # The size has settled.
                if len(moov) == index_size:
                    # Stop.
                    break
                # Try again with the new size.
                index_size = len(moov)
            # for/else: the size never settled.
            else:
                # Message shown to the user.
                raise ValueError('The new movie index would not settle in size.')
            # Expected total size of the file, for progress reporting.
            total = sum(item[2] for item in boxes) - moov_size - (following[2] if following else 0) + len(moov) + len(free_box)
            # Bytes written so far.
            written = 0
            # Create the target; 'xb' fails if it already exists.
            with open(target, 'xb') as output:
                # Remove the half-written file if anything goes wrong.
                try:
                    # Copy the boxes that stay in front.
                    for _, start, size, _ in head:
                        # Jump to the box.
                        file.seek(start)
                        # Copy it.
                        output.write(file.read(size))
                        # Count it.
                        written += size
                    # Write the new index and the reserve.
                    output.write(moov + free_box)
                    # Count them.
                    written += len(moov) + len(free_box)
                    # Copy the media data and everything after it.
                    for _, start, size, _ in tail:
                        # Jump to the box.
                        file.seek(start)
                        # Bytes of this box left.
                        left = size
                        # Copy in blocks of 8 MiB (8 << 20).
                        while left:
                            # Read a block.
                            block = file.read(min(left, 8 << 20))
                            # End of file before the box ends.
                            if not block:
                                # Message shown to the user.
                                raise ValueError('The file ended early.')
                            # Write the block.
                            output.write(block)
                            # Less left.
                            left -= len(block)
                            # Count it.
                            written += len(block)
                            # Report progress, never quite reaching 1 until the check has passed.
                            if update_progress:
                                # Progress from 0 to 0.99.
                                update_progress(min(0.99, written / max(1, total)))
                # Catch everything, including a Stop (KeyboardInterrupt and other BaseException subclasses).
                except BaseException:
                    # Close the file first so it can be removed.
                    output.close()
                    # Delete the partial file.
                    os.unlink(target)
                    # Pass the error on.
                    raise
    # The result must prove itself before the caller trusts it.
    try:
        # Check the layout, reserve, samples and index.
        _check_fast_start(source, target, reserve, relayout)
    # Any failure removes the file.
    except BaseException:
        # Delete it.
        os.unlink(target)
        # Pass the error on.
        raise
    # Report done.
    if update_progress:
        # Progress 1.0.
        update_progress(1.0)
    # Tell the caller the file was written.
    return True


# The start position of each item when the items follow each other, where each item's size is its third element.
def _positions(items):
    # Running position and the output.
    cursor, result = 0, []
    # Visit each item.
    for item in items:
        # Record its start.
        result.append(cursor)
        # Add its size.
        cursor += item[2]
    # Hand back the list.
    return result


# Time-ordered layout of the media data (D-594, refining D-116 and D-122).
# A streaming player reads the file from front to back. When the data of a subtitle, caption or chapter track sits in a
# block at the very end of the file, far from the picture it belongs to, the player jumps to the end and back at nearly
# every subtitle line, and a network stream stalls. The web-optimised rewrite therefore stores the samples of ALL tracks
# in the order they play: one block per track for each second of media time, the blocks sorted by their start time.
# Only the places of the data change: the sample sizes, times, edit lists and every other box stay as they were.

# The length of one block (chunk) of a track in the time-ordered layout, in seconds of media time.
CHUNK_SECONDS = 1
# The measurable rule for "far apart": a chunk of another track that lies more than this many bytes away from the
# picture chunk playing at the same time (8 MiB: a few seconds of ordinary video, but no more than one read-ahead) makes
# the layout "not time-ordered", and the web-optimised pass then rewrites the file.
GAP_LIMIT = 8 << 20
# Media data that no track points at, above this size (1 MiB), counts as leftover space and is dropped by the rewrite.
SLACK_LIMIT = 1 << 20
# More units than this (counted over all tracks) are not re-ordered by this code; such a file keeps the old box-by-box move
# and says so in the Run Log (D-602). A unit is one sample of an ordinary track, or one CHUNK of an uncompressed sound
# track: a chunk of sound frames is moved as one block, so a 2-hour sound track costs a few thousand units, not 345 million
# samples (D-604). The number is the one that was always safe for memory (about a gigabyte of per-sample lists).
SAMPLE_LIMIT = 12_000_000
# The plain reason a trimmed uncompressed sound track keeps the old order (D-605); a stable sentence other code may show.
TRIMMED_PCM_REASON = 'its uncompressed sound has been trimmed (cut at the start or end)'


# The delay of a track in seconds: a first edit with media time -1 is an empty edit that delays the track. Inputs: the
# child boxes of the 'trak' as a dict and the movie timescale. Output: seconds (0.0 when there is none).
def _track_delay(parts, movie_scale):
    """The delay, in seconds, that a leading empty edit puts in front of a track."""
    # No delay unless there is an empty first edit.
    delay = 0.0
    # The edit list, if any.
    edits = dict(library.atoms(parts[b'edts'])) if b'edts' in parts else {}
    # The first entry.
    if b'elst' in edits and struct.unpack_from('>I', edits[b'elst'], 4)[0]:
        # Version 1 has 64-bit fields, version 0 32-bit ones.
        length, media_time = (struct.unpack_from('>Qq', edits[b'elst'], 8) if edits[b'elst'][0] == 1
                              else struct.unpack_from('>Ii', edits[b'elst'], 8))
        # Empty edit.
        if media_time == -1:
            # Its length in seconds.
            delay = length / movie_scale
    # Hand it back.
    return delay


# Whether a track's edit list plays the whole sound from its very start, optionally after one empty (delay) edit. A track with
# no edit list does. Anything else (a start or end cut off, several pieces, a speed change) is a trimmed track (D-605). Inputs:
# the child boxes of the 'trak' as a dict, the movie timescale, the media timescale and the media duration in media ticks.
def _plays_whole_sound(parts, movie_scale, media_scale, media_duration):
    """True when the edits are none, or one edit from media time 0 covering the whole sound, optionally after a delay."""
    # No edit list: the whole sound plays.
    edits = dict(library.atoms(parts[b'edts'])) if b'edts' in parts else {}
    # An edit box without a list, or an empty list, changes nothing.
    if b'elst' not in edits or not struct.unpack_from('>I', edits[b'elst'], 4)[0]:
        # Whole.
        return True
    # Version 1 has 64-bit fields (20 bytes an entry), version 0 32-bit ones (12 bytes an entry).
    form, size = ('>QqI', 20) if edits[b'elst'][0] == 1 else ('>IiI', 12)
    # Every entry as (length in movie ticks, media time, speed).
    entries = [struct.unpack_from(form, edits[b'elst'], 8 + size * number)
               for number in range(struct.unpack_from('>I', edits[b'elst'], 4)[0])]
    # A leading empty edit is only a delay.
    if entries[0][1] == -1:
        # Drop it.
        entries = entries[1:]
    # Exactly one edit must remain, starting at the first sample.
    if len(entries) != 1 or entries[0][1] != 0:
        # Trimmed or cut in pieces.
        return False
    # The speed is a 16.16 number (1.0 is 0x00010000): any other speed plays the sound differently, so it is not the whole sound.
    if entries[0][2] != 0x00010000:
        # A speed change.
        return False
    # Its length in seconds against the sound's length (a millisecond and a tick of either clock are allowed for rounding).
    played, whole = entries[0][0] / movie_scale, media_duration / media_scale
    # The tolerance.
    slack = 0.001 + 1.0 / movie_scale + 1.0 / media_scale
    # Not shorter than the sound (a longer edit just ends with the sound).
    return played >= whole - slack


# The first sample at or after a media time, for a time-to-sample table kept as rows. Inputs: the rows as
# [(first sample, first time, samples, ticks each)], the row to start looking in, the sample to start from and the time.
# Output: (sample, row), where sample is the sample count when no sample starts that late.
def _first_sample_from(rows, row, sample, when):
    """(first sample number >= sample whose decode time is >= when, the row it is in)."""
    # Rows from the one in force.
    while row < len(rows):
        # This row's facts.
        first, begin, many, length = rows[row]
        # Samples of the row from 'sample' on.
        low = max(first, sample)
        # Rows of zero-length samples all start at 'begin'.
        if not length:
            # All of them are late enough, or none are.
            if begin >= when:
                # The first wanted one.
                return low, row
        # Samples with a length: the first index whose time is at least 'when'.
        else:
            # Steps from the row start, rounded up (never before the row's first sample).
            step = max(0, -((begin - when) // length))
            # Inside the row: found.
            if step < many:
                # Not before the wanted start.
                return max(low, first + step), row
        # Next row.
        row += 1
    # None starts that late.
    return (rows[-1][0] + rows[-1][2] if rows else 0), max(0, len(rows) - 1)


# Read an uncompressed sound track as units: one unit for each CHUNK_SECONDS of media time (and each change of sound
# description), made from whole stretches of frames, never frame by frame (D-604). The facts are the same ones the sample
# by sample reading gives, kept as pieces: where each piece starts in time, how many samples it has, its bytes, its
# description and the stretches of the file it comes from. Inputs: the track's sample table (a dict), the track number,
# handler, timescale, delay, the _SameSizes, the sample count, the media data ranges and their starts.
# Raises ValueError when the tables disagree or a chunk lies outside the media data, as the other reading does.
def _unit_track(table, number, handler, scale, delay, sizes, count, data_ranges, starts):
    """The track dict (with 'pieces', 'runs' and 'piece_description') of an uncompressed sound track, read chunk by chunk."""
    # Bytes of one frame.
    size = sizes.size
    # The time-to-sample rows as [(first sample, first time, samples, ticks each)].
    stts, rows, sample_now, time_now = table[b'stts'], [], 0, 0
    # Each (how many samples, how long each lasts) row.
    for item in range(struct.unpack_from('>I', stts, 4)[0]):
        # Read the row.
        many, length = struct.unpack_from('>II', stts, 8 + 8 * item)
        # Keep it, with where it starts.
        rows.append((sample_now, time_now, many, length))
        # Move on.
        sample_now += many
        time_now += many * length
    # The tables must agree on the number of samples.
    if sample_now != count:
        # Say so.
        raise ValueError('its sample tables disagree')
    # Chunk offsets and whether they are 64-bit.
    wide = b'co64' in table
    # The offsets table.
    offsets_box = table[b'co64'] if wide else table[b'stco']
    # Number of chunks and the offsets themselves.
    chunk_count = struct.unpack_from('>I', offsets_box, 4)[0]
    offsets = struct.unpack_from(f'>{chunk_count}{"Q" if wide else "I"}', offsets_box, 8)
    # Rows of the sample-to-chunk table: (first chunk, samples per chunk, description number).
    stsc = table[b'stsc']
    runs = [struct.unpack_from('>III', stsc, 8 + 12 * item) for item in range(struct.unpack_from('>I', stsc, 4)[0])]
    # The length of one block of media time, in ticks.
    window = scale * CHUNK_SECONDS

    # The time of a sample, from the row that holds it (the row pointer only moves forward). Returns (time, row).
    def when(sample, row):
        # Move to the row holding the sample.
        while row + 1 < len(rows) and rows[row + 1][0] <= sample:
            # Next row.
            row += 1
        # Its time.
        first, begin, _, length = rows[row]
        # The row start plus the samples since it.
        return begin + (sample - first) * length, row

    # The pieces, the stretches of each and its description, keyed by the piece's first sample.
    pieces, details, descriptions = [], {}, {}
    # The piece being built: first sample, block, description.
    first = block = description = None
    # Its bytes, stretches and the time it starts at.
    piece_bytes, piece_runs, piece_time = 0, [], 0
    # The time row in force, the row of the chunk table in force and the next sample.
    time_row, row, sample = 0, 0, 0
    # Each chunk from 1.
    for chunk, offset in enumerate(offsets, 1):
        # Advance to the last row that starts at or before this chunk.
        while row + 1 < len(runs) and runs[row + 1][0] <= chunk:
            # Next row.
            row += 1
        # No row covers the chunk.
        if not runs or runs[row][0] > chunk:
            # Say so.
            raise ValueError('its sample tables disagree')
        # How many samples this chunk holds, and their description.
        per, chunk_description = runs[row][1], runs[row][2]
        # Samples past the last one mean the tables disagree.
        if sample + per > count:
            # Say so.
            raise ValueError('its sample tables disagree')
        # The chunk's bytes must lie inside one media data range.
        place = bisect.bisect_right(starts, offset) - 1
        # Outside every range, or running past the end of its range.
        if place < 0 or offset + per * size > data_ranges[place][1]:
            # Not possible here.
            raise ValueError('a chunk lies outside the media data')
        # Cut the chunk at the block boundaries of media time.
        at, end = sample, sample + per
        # Until the chunk is used up.
        while at < end:
            # Time and block of the first sample left.
            moment, time_row = when(at, time_row)
            here = moment // window
            # Its piece ends before the first sample of the next block, or at the end of the chunk.
            stop = min(_first_sample_from(rows, time_row, at, (here + 1) * window)[0], end)
            # A new piece starts at the first sample, at a new block or at a new description.
            if first is None or here != block or chunk_description != description:
                # Close the one before.
                if first is not None:
                    # Record it.
                    pieces.append((first, at - first, piece_bytes, piece_time))
                    details[first], descriptions[first] = piece_runs, description
                # Begin the new one.
                first, block, description, piece_bytes, piece_runs = at, here, chunk_description, 0, []
                piece_time = moment / scale + delay
            # This stretch of the chunk.
            begin, length = offset + (at - sample) * size, (stop - at) * size
            # Touching the one before: make that stretch longer.
            if piece_runs and piece_runs[-1][0] + piece_runs[-1][1] == begin:
                # Longer.
                piece_runs[-1] = (piece_runs[-1][0], piece_runs[-1][1] + length)
            # Otherwise a new stretch.
            else:
                # Start it.
                piece_runs.append((begin, length))
            # Count the bytes and move on.
            piece_bytes += length
            at = stop
        # Next chunk.
        sample += per
    # Every sample must have been placed.
    if sample != count:
        # Say so.
        raise ValueError('its sample tables disagree')
    # The last piece.
    if first is not None:
        # Record it.
        pieces.append((first, count - first, piece_bytes, piece_time))
        details[first], descriptions[first] = piece_runs, description
    # The last decode time, for the density.
    last = when(count - 1, time_row)[0] if count else 0
    # The track: units, not samples.
    return {'number': number, 'handler': handler, 'scale': scale, 'delay': delay, 'sizes': sizes, 'wide': wide,
            'count': count, 'first': 0, 'last': last, 'used': count * size, 'pieces': pieces, 'runs': details,
            'piece_description': descriptions}


# Read what the time-ordered layout needs from the movie index payload: for every track with samples, its handler type,
# timescale, delay (seconds, from a leading empty edit), the size, decode time, description number and file offset of
# every sample. Inputs: the movie index payload (bytes) and the media data ranges [(start, end)] of the file. Output:
# a list of track dicts, each with 'number' (its place among all 'trak' boxes). Raises
# ValueError when the tables are unusual, disagree, point outside the media data, or are too big (SAMPLE_LIMIT).
def _layout_tracks(body, data_ranges):
    """The per-sample facts of every track that has samples, in the order of the 'trak' boxes (each dict has 'number')."""
    # The movie timescale (ticks per second) for edit-list delays.
    movie = dict(library.atoms(body))
    header = movie[b'mvhd']
    movie_scale = struct.unpack_from('>I', header, 20 if header[0] == 1 else 12)[0] or 1
    # Starts of the media data ranges, for a binary search.
    starts = [item[0] for item in data_ranges]
    # The tracks, and the number of samples so far.
    result, total = [], 0
    # Number of the next 'trak'.
    number = -1
    # Visit each child of the movie index.
    for kind, payload in library.atoms(body):
        # Tracks only.
        if kind != b'trak':
            # Skip the others.
            continue
        # This track's number.
        number += 1
        # Its boxes, down to the sample table.
        parts = dict(library.atoms(payload))
        media = dict(library.atoms(parts[b'mdia']))
        table = dict(library.atoms(dict(library.atoms(media[b'minf']))[b'stbl']))
        # A track without chunk offsets has no data to move.
        if b'stco' not in table and b'co64' not in table:
            # Leave it as it is.
            continue
        # The compact size table is not handled.
        if b'stz2' in table:
            # Not possible here.
            raise ValueError('it uses compact sample sizes')
        # Timescale of the track's own clock.
        mdhd = media[b'mdhd']
        scale = struct.unpack_from('>I', mdhd, 20 if mdhd[0] == 1 else 12)[0] or 1
        # Handler type (such as vide, soun, sbtl, text).
        handler = media[b'hdlr'][8:12]
        # The sample count and the one size every sample shares (0 when the sizes are written out one by one).
        constant, count = struct.unpack_from('>II', table[b'stsz'], 4)
        # The delay of the track (an empty first edit), needed by both ways of reading the samples.
        delay = _track_delay(parts, movie_scale)
        # D-608: sound compared as one hash (mu-law, A-law and NONE-tagged PCM as well as the fixed-frame formats) that has been
        # trimmed is never re-ordered either; the fixed-frame formats are judged below, once their sizes are known.
        if (handler == b'soun' and table.get(b'stsd', b'')[12:16] in PCM_COMPARE_FORMATS and constant
                and table.get(b'stsd', b'')[12:16] not in PCM_FORMATS
                and not _plays_whole_sound(parts, movie_scale, scale,
                                           struct.unpack_from('>Q', mdhd, 24)[0] if mdhd[0] == 1
                                           else struct.unpack_from('>I', mdhd, 16)[0])):
            # The same plain reason as for the other PCM formats.
            raise ValueError(TRIMMED_PCM_REASON)
        # Uniform uncompressed sound is read chunk by chunk, never sample by sample (D-604): the sizes come first, as two
        # numbers, so this costs nothing however long the track is.
        if constant:
            # The sizes from the shared helper (S1, D-597): the sound description decides for uncompressed sound.
            sizes, doubt = _sample_sizes(table, handler)
            # A size that cannot be trusted: the file keeps the old box-by-box move, which changes no sample.
            if doubt:
                # Say why.
                raise ValueError(doubt)
            # Uncompressed sound with a believed uniform frame size.
            if isinstance(sizes, _SameSizes):
                # D-605: a trimmed track (its edit list starts or ends part-way through the sound) is never re-ordered: FFmpeg
                # drops and cuts its packets by chunk, so a changed chunk layout changes what a comparison sees. The file
                # keeps the old box-by-box move (index to the front, data in its old order), as build 111 did.
                if not _plays_whole_sound(parts, movie_scale, scale,
                                          struct.unpack_from('>Q', mdhd, 24)[0] if mdhd[0] == 1
                                          else struct.unpack_from('>I', mdhd, 16)[0]):
                    # The plain reason (also shown for the repair scan).
                    raise ValueError(TRIMMED_PCM_REASON)
                # Count the chunks, not the frames, against the limit.
                total += struct.unpack_from('>I', table[b'co64'] if b'co64' in table else table[b'stco'], 4)[0]
                # Too many units for this method.
                if total > SAMPLE_LIMIT:
                    # Not possible here; the caller says so in the Run Log.
                    raise ValueError('it has too many samples to re-order')
                # Build the track from its chunks.
                result.append(_unit_track(table, number, handler, scale, delay, sizes, count, data_ranges, starts))
                # Next track.
                continue
        # Too many samples for this method.
        total += count
        if total > SAMPLE_LIMIT:
            # Not possible here; the caller says so in the Run Log.
            raise ValueError('it has too many samples to re-order')
        # One size per sample, from the shared helper (S1, D-597): the sound description decides for uncompressed sound.
        sizes, doubt = _sample_sizes(table, handler)
        # A size that cannot be trusted: the file keeps the old box-by-box move, which changes no sample.
        if doubt:
            # Say why.
            raise ValueError(doubt)
        # Decode time of each sample, from the time-to-sample table.
        times, now = [], 0
        stts = table[b'stts']
        # Each (how many samples, how long each lasts) row.
        for row in range(struct.unpack_from('>I', stts, 4)[0]):
            # Read the row.
            many, length = struct.unpack_from('>II', stts, 8 + 8 * row)
            # Each of those samples starts where the last ended.
            times.extend(range(now, now + many * length, length) if length else [now] * many)
            # Move on.
            now += many * length
        # The tables must agree on the number of samples.
        if len(times) != count:
            # Say so.
            raise ValueError('its sample tables disagree')
        # Chunk offsets and whether they are 64-bit.
        wide = b'co64' in table
        # The offsets table.
        offsets_box = table[b'co64'] if wide else table[b'stco']
        # Number of chunks.
        chunk_count = struct.unpack_from('>I', offsets_box, 4)[0]
        # The offsets themselves.
        offsets = struct.unpack_from(f'>{chunk_count}{"Q" if wide else "I"}', offsets_box, 8)
        # Rows of the sample-to-chunk table: (first chunk, samples per chunk, description number).
        stsc = table[b'stsc']
        rows = [struct.unpack_from('>III', stsc, 8 + 12 * item) for item in range(struct.unpack_from('>I', stsc, 4)[0])]
        # Offsets and description numbers of every sample, found chunk by chunk.
        sample_offsets, descriptions = [0] * count, [0] * count
        # The row in force and the next sample.
        row, sample = 0, 0
        # Each chunk from 1.
        for chunk, offset in enumerate(offsets, 1):
            # Advance to the last row that starts at or before this chunk.
            while row + 1 < len(rows) and rows[row + 1][0] <= chunk:
                # Next row.
                row += 1
            # No row covers the chunk.
            if not rows or rows[row][0] > chunk:
                # Say so.
                raise ValueError('its sample tables disagree')
            # How many samples this chunk holds, and their description.
            per, description = rows[row][1], rows[row][2]
            # Samples past the last one mean the tables disagree.
            if sample + per > count:
                # Say so.
                raise ValueError('its sample tables disagree')
            # The chunk's bytes must lie inside one media data range.
            length = sum(sizes[sample:sample + per])
            # The range it starts in.
            place = bisect.bisect_right(starts, offset) - 1
            # Outside every range, or running past the end of its range.
            if place < 0 or offset + length > data_ranges[place][1]:
                # Not possible here.
                raise ValueError('a chunk lies outside the media data')
            # Each sample of the chunk follows the one before.
            for item in range(sample, sample + per):
                # Its place and description.
                sample_offsets[item], descriptions[item] = offset, description
                # The next one starts after it.
                offset += sizes[item]
            # Next chunk.
            sample += per
        # Every sample must have been placed.
        if sample != count:
            # Say so.
            raise ValueError('its sample tables disagree')
        # Keep this track.
        result.append({'number': number, 'handler': handler, 'scale': scale, 'delay': delay, 'sizes': sizes,
                       'times': times, 'descriptions': descriptions, 'offsets': sample_offsets, 'wide': wide,
                       'count': count, 'first': times[0] if times else 0, 'last': times[-1] if times else 0,
                       'used': sum(sizes)})
    # All the tracks.
    return result


# Cut a track's samples into pieces of CHUNK_SECONDS of media time (a new piece also starts when the sample
# description changes). Input: a track dict. Output: a list of (first sample, sample count, bytes, start second). The
# start second includes the track's delay.
def _pieces(track):
    """[(first sample, count, bytes, start in seconds)] for a track, one piece for each CHUNK_SECONDS of media time."""
    # An uncompressed sound track was already cut into pieces when it was read, chunk by chunk (D-604).
    if 'pieces' in track:
        # As they were made.
        return track['pieces']
    # Short names.
    times, sizes, descriptions, scale = track['times'], track['sizes'], track['descriptions'], track['scale']
    # The pieces and the one being built (first sample, window, description, bytes).
    result, first, window, description, size = [], 0, None, None, 0
    # Visit each sample.
    for sample, when in enumerate(times):
        # Which block of media time it is in.
        block = when // (scale * CHUNK_SECONDS)
        # A new piece starts at the first sample, at a new block or at a new description.
        if window is None or block != window or descriptions[sample] != description:
            # Close the one before.
            if window is not None:
                # Record it.
                result.append((first, sample - first, size, times[first] / scale + track['delay']))
            # Begin the new one.
            first, window, description, size = sample, block, descriptions[sample], 0
        # Count this sample's bytes.
        size += sizes[sample]
    # The last piece.
    if window is not None:
        # Record it.
        result.append((first, len(times) - first, size, times[first] / scale + track['delay']))
    # All the pieces.
    return result


# The description number of the piece that starts at sample 'first' of a track. Output: the number.
def _piece_description(track, first):
    """The sample description number the samples of the piece starting at sample first use."""
    # Uncompressed sound keeps it with the piece.
    if 'piece_description' in track:
        # As recorded.
        return track['piece_description'][first]
    # Otherwise every sample has its own number, all equal inside a piece.
    return track['descriptions'][first]


# The stretches of the source file a piece is made of, as [(start, length)], neighbouring samples joined. Inputs: a track
# dict, the first sample of the piece and its sample count. Output: the list, in sample order.
def _piece_runs(track, first, count):
    """[(start, length)] stretches that hold the bytes of the piece, in sample order, touching ones joined."""
    # Uncompressed sound kept them with the piece.
    if 'runs' in track:
        # As recorded.
        return track['runs'][first]
    # The stretches and the one being built.
    result, begin, length = [], None, 0
    # Each sample, joining neighbours.
    for sample in range(first, first + count):
        # Where it lies and how long it is.
        where, size = track['offsets'][sample], track['sizes'][sample]
        # Next to the run so far.
        if begin is not None and begin + length == where:
            # Longer run.
            length += size
            # Next sample.
            continue
        # Keep the run so far.
        if begin is not None:
            # Keep.
            result.append((begin, length))
        # Start a new run.
        begin, length = where, size
    # The last run.
    if begin is not None:
        # Keep.
        result.append((begin, length))
    # All of them.
    return result


# The first byte of a piece's first sample and the end of its last sample, in the source file. Output: (first, end).
def _piece_span(track, first, count):
    """(first byte of the piece's first sample, end of its last sample) in the source file."""
    # Uncompressed sound: from the stretches.
    if 'runs' in track:
        # The first and last stretch.
        runs = track['runs'][first]
        # From the start of the first to the end of the last.
        return runs[0][0], runs[-1][0] + runs[-1][1]
    # Otherwise from the sample tables.
    return track['offsets'][first], track['offsets'][first + count - 1] + track['sizes'][first + count - 1]


# A track with fewer samples than this per minute of its own playing time is "sparse" (a still picture, a chapter picture
# every ten minutes) and is never the track the others are measured against (S2, D-597).
DENSE_PER_MINUTE = 30


# How many samples a track has for each minute it plays (0 for a track without samples). Input: a track dict.
def _density(track):
    """Samples per minute of the track's own playing time; at least one second is assumed so a short track is not huge."""
    # No samples, no density.
    if not track['count']:
        # Zero.
        return 0.0
    # The time the samples span, in seconds, but never less than one second.
    span = max(1.0, (track['last'] - track['first']) / track['scale'])
    # Samples per minute.
    return track['count'] * 60.0 / span


# The track the others are measured against and ordered after at the same second: the densest picture track, else the
# densest track of any kind (S2, D-597). A track with few samples a minute (one still picture, a chapter picture every
# ten minutes) never qualifies while a denser track exists, and an empty track never does. Input: the track dicts.
# Output: its position in the list. Raises ValueError when no track has a sample.
def _reference_track(tracks):
    """Position of the densest video track with at least DENSE_PER_MINUTE samples a minute, else of the densest track."""
    # Density of each track.
    density = [_density(track) for track in tracks]
    # Tracks with samples.
    filled = [place for place, value in enumerate(density) if value > 0]
    # Nothing to measure.
    if not filled:
        # Say so.
        raise ValueError('no track has a sample')
    # Dense picture tracks first.
    pictures = [place for place in filled if tracks[place]['handler'] == b'vide' and density[place] >= DENSE_PER_MINUTE]
    # The densest of them (the first on a tie).
    if pictures:
        # Found.
        return max(pictures, key=lambda place: (density[place], -place))
    # Otherwise the densest track of any kind (the first on a tie).
    return max(filled, key=lambda place: (density[place], -place))


# Every piece of every track in the order the time-ordered writer stores them: by start second, the reference track's piece
# first at the same second, then by track and piece number. Input: the track dicts and the reference track's position.
# Output: a sorted list of (start second, 0 for the reference else 1, track position, piece number, first sample, sample
# count, bytes). Shared by the writer and the layout check so both mean the same order.
def _ordered_pieces(tracks, reference):
    """The pieces of all tracks sorted into playing order."""
    # Every piece.
    pieces = []
    # Each track's pieces.
    for place, track in enumerate(tracks):
        # Number them in sample order.
        for number, (first, count, size, when) in enumerate(_pieces(track)):
            # Add.
            pieces.append((when, 0 if place == reference else 1, place, number, first, count, size))
    # The time order.
    pieces.sort()
    # Hand back.
    return pieces


# The bytes of media data that no track points at: the total of the media boxes' payloads against the bytes the tracks
# use. Input: the track dicts and the media data ranges. Output: (unused bytes, total bytes); unused is never negative.
def _unreferenced(tracks, ranges):
    """(media bytes no track points at, media bytes in all)."""
    # Bytes in the media boxes.
    total = sum(end - start for start, end in ranges)
    # Bytes the tracks use.
    used = sum(track['used'] for track in tracks)
    # Never negative (two tracks may share data).
    return max(0, total - used), total


# True when dropping 'unused' bytes of 'total' needs proof this code does not have: more than SLACK_LIMIT AND more than
# SLACK_SHARE of the media data (S1, D-597). Such a file is never re-ordered: it is moved box by box, losing nothing.
def _too_much_unreferenced(unused, total):
    """True when the unreferenced media bytes are too many to drop without proof."""
    # Both limits must be passed.
    return unused > SLACK_LIMIT and unused > total * SLACK_SHARE


# Judge the layout of a file for the time-ordered rewrite. Inputs: the top-level boxes and the movie index payload.
# Output: (problem, refusal). problem is a plain reason the layout is not time-ordered AND the writer can fix it, or None.
# refusal is a plain reason this code cannot judge or re-order the file (unusual tables, too many samples, a sound size it
# cannot trust, a large share of the media data that no track points at), or None; the old box-by-box move then decides
# and loses nothing. A file never has both. Never raises for the contents of the tables.
def _layout_verdict(boxes, body):
    """(plain reason the layout is not time-ordered or None, plain reason it cannot be judged or None)."""
    # Names of the top-level boxes.
    kinds = [item[0] for item in boxes]
    # The index's place.
    index_at = kinds.index(b'moov')
    # Empty boxes after the first media data (not the reserve right behind the index): what an in-place edit leaves where an
    # old index was. The ones in front of the media data are dropped by every rewrite anyway and do not count here.
    first_data = kinds.index(b'mdat')
    # Their total size.
    empty = sum(item[2] for number, item in enumerate(boxes) if number > first_data and item[0] in {b'free', b'skip'}
                and number != index_at + 1)
    # The media data boxes as (first payload byte, end).
    ranges = [(start + header, start + size) for kind, start, size, header in boxes if kind == b'mdat']
    # Read the tracks; unusual files are not judged.
    try:
        # The per-sample facts.
        tracks = _layout_tracks(body, ranges)
        # Nothing to compare: the index holds no samples.
        if not tracks or not any(track['count'] for track in tracks):
            # No opinion.
            return None, None
        # Bytes of media data that no track points at.
        unused, total = _unreferenced(tracks, ranges)
        # Too many to drop without proof (S1): the writer would refuse, so the file is not judged.
        if _too_much_unreferenced(unused, total):
            # No opinion.
            return None, 'a large part of its media data is not used by any track'
        # The rewrite can drop empty boxes and a little unused media data.
        if empty > SLACK_LIMIT:
            # Say so.
            return 'the file holds unused space between its boxes', None
        # Leftover space inside the media data.
        if unused > SLACK_LIMIT:
            # Say so.
            return 'the media data holds unused space that no track points at', None
        # One track alone cannot be far from itself.
        if len(tracks) < 2:
            # Fine.
            return None, None
        # The reference track and the order the writer would store everything in.
        reference = _reference_track(tracks)
        # Where each piece would lie in that order: (first byte, end byte), counted from the start of the media data.
        ideal, cursor = {}, 0
        # Each piece in order.
        for item in _ordered_pieces(tracks, reference):
            # Remember where it would lie.
            ideal[(item[2], item[3])] = (cursor, cursor + item[6])
            # Move on.
            cursor += item[6]
        # Where each piece lies now, and when it starts.
        actual, starts = {}, {}
        # Each track.
        for place, track in enumerate(tracks):
            # Each piece of it.
            for number, (first, count, _, when) in enumerate(_pieces(track)):
                # First byte of the first sample to the end of the last.
                actual[(place, number)] = _piece_span(track, first, count)
                # Its start second.
                starts[(place, number)] = when
        # The reference track's pieces by start second.
        anchors = sorted((starts[key], key) for key in actual if key[0] == reference)
        # Start seconds for the search.
        seconds = [item[0] for item in anchors]
        # The space between two (first, end) intervals.
        def gap(one, other):
            # Zero when they touch or overlap.
            return max(0, one[0] - other[1], other[0] - one[1])
        # Each piece of the other tracks.
        for key in actual:
            # Not the reference.
            if key[0] == reference:
                # Skip.
                continue
            # The reference piece playing then.
            anchor = anchors[max(0, bisect.bisect_right(seconds, starts[key]) - 1)][1]
            # Further from it than the order the writer stores them in puts it, by more than the limit (S2, D-597): in
            # a file with sparse pictures the writer's own order is the best there is, so the measure is the extra distance.
            if gap(actual[key], actual[anchor]) - gap(ideal[key], ideal[anchor]) > GAP_LIMIT:
                # Say so.
                return 'subtitle, caption or chapter data lies far from the picture it belongs to', None
    # Anything unusual: the file is not judged, and the reason goes to the Run Log.
    except (ValueError, KeyError, IndexError, struct.error) as error:
        # A plain reason: our own sentences are used as they are, anything else is named in general words.
        reason = str(error) if isinstance(error, ValueError) and error.args and str(error)[:1].islower() else \
            'its tables are unusual'
        # Not judged.
        return None, reason
    # Time-ordered enough.
    return None, None


# Say, in plain words, why the media data of a file is not laid out in time order and the writer can fix it, or None
# when it is, or when the file cannot be judged (see _layout_verdict). Inputs: the top-level boxes and the movie index
# payload. The reasons: unused boxes after the media data (over SLACK_LIMIT), media data nothing points at (over SLACK_LIMIT
# but not a large share), and a track whose data lies far (GAP_LIMIT) further from the picture than the time order puts it.
def _layout_problem(boxes, body):
    """A plain-English reason the layout is not time-ordered, or None."""
    # The first half of the verdict.
    return _layout_verdict(boxes, body)[0]


# Read the top-level boxes and the movie index payload of a plain one-index file with media data and no fragments, for the
# layout judgement. Output: (boxes, payload), or None for any other file (which is not judged).
def _layout_input(path):
    """(top-level boxes, movie index payload) of an ordinary one-index file, else None."""
    # Open the file.
    with open(path, 'rb') as file:
        # Its top-level boxes.
        boxes = _top_boxes(file)
        # Names.
        kinds = [item[0] for item in boxes]
        # Only a plain one-index file with media data and no fragments is judged.
        if kinds.count(b'moov') != 1 or b'mdat' not in kinds or b'moof' in kinds:
            # No opinion.
            return None
        # The index payload.
        _, start, size, header = boxes[kinds.index(b'moov')]
        # Read it.
        file.seek(start + header)
        # Both.
        return boxes, file.read(size - header)


# The same for a file on disk. Output: a plain-English reason, or None (also for a file that is not an ordinary one-index
# MP4 or MOV, which this code does not judge).
def layout_problem(path):
    """Why the file at path is not laid out in time order, or None."""
    # What to judge.
    found = _layout_input(path)
    # No opinion.
    if found is None:
        # Not judged.
        return None
    # A compressed index is not judged.
    try:
        # Judge it.
        return _layout_problem(*found)
    # Damaged tables give no opinion.
    except (ValueError, KeyError, IndexError, struct.error):
        # Not judged.
        return None


# The start of the words layout_state gives for a file whose data cannot be re-ordered (D-607).
OLD_ORDER_PREFIX = 'left in its old order: '
# The reasons _layout_verdict gives when the file itself is damaged (the tables contradict each other or point outside the media
# data). Such a file is not "left in its old order on purpose"; the state is 'cannot tell' (D-609).
DAMAGE_REASONS = ('its sample tables disagree', 'a chunk lies outside the media data', 'no track has a sample')


# Judge the layout of a file on disk for the "Fix streaming layout" action (D-596). Output: (state, words). State is one of
# 'fine' (index first and the data of every track in playing order), 'index at end' (a player must fetch the end of the file
# first), 'spread' (index first but a track's data lies far from the picture it belongs to, or the file holds unused space),
# 'cannot tell' (the tables could not be read, so nothing is claimed) or 'not supported' (fragmented, compressed or outside
# index, no media, not one index). 'words' is one plain sentence without a full stop. Reads only; layout_problem is unchanged.
def layout_state(path):
    """(state, words) for the file at path: fine, index at end, spread, cannot tell or not supported."""
    # Read the boxes and the index.
    try:
        # Open the file.
        with open(path, 'rb') as file:
            # Its top-level boxes.
            boxes = _top_boxes(file)
            # Names.
            kinds = [item[0] for item in boxes]
            # A fragmented file is rewritten by nothing here.
            if b'moof' in kinds or b'mfra' in kinds:
                # Say so.
                return 'not supported', 'the file is fragmented'
            # One index and some media data are needed.
            if kinds.count(b'moov') != 1:
                # Say so.
                return 'not supported', 'the file does not have exactly one movie index'
            # Some media data is needed.
            if b'mdat' not in kinds:
                # Say so.
                return 'not supported', 'the file has no media data'
            # The index payload.
            _, start, size, header = boxes[kinds.index(b'moov')]
            # Read it.
            file.seek(start + header)
            body = file.read(size - header)
            # A compressed index cannot be rewritten.
            if b'cmov' in dict(library.atoms(body)):
                # Say so.
                return 'not supported', 'the movie index is compressed'
            # Media kept in another file cannot be rewritten.
            try:
                # The refusal check of the rewrite itself.
                _refuse_other_offsets(file, boxes, body)
            # Its message is plain words.
            except ValueError as error:
                # Say so.
                return 'not supported', str(error).rstrip('. ')
        # The index's place.
        at_end = kinds.index(b'moov') > kinds.index(b'mdat')
        # The media data boxes as (first payload byte, end).
        ranges = [(begin + head, begin + length) for kind, begin, length, head in boxes if kind == b'mdat']
        # Whether the sample tables can be read at all (layout_problem gives None for both 'fine' and 'cannot judge').
        try:
            # The tracks that have samples.
            tracks = _layout_tracks(body, ranges)
            # Judged only when there is something to judge.
            judged = True
        # Unusual tables: no opinion.
        except (ValueError, KeyError, IndexError, struct.error):
            # Nothing is known about the tracks.
            tracks, judged = [], False
        # No samples at all.
        if judged and not tracks:
            # Say so.
            return 'not supported', 'the file has no media samples'
        # The reason, or None.
        problem = _layout_problem(boxes, body) if judged else None
        # Why the data cannot be put in playing order, when it cannot (trimmed uncompressed sound D-605, too many units D-602/D-604,
        # a large unused part): such a file is left in its old order, so it must not be called "fine" (D-607).
        old_order = _layout_verdict(boxes, body)[1]
        # Unusual or damaged tables are the general 'cannot tell', not an old-order file (D-609).
        if old_order == 'its tables are unusual' or old_order in DAMAGE_REASONS:
            # Damage is named, but the file is not claimed to be in a good order on purpose.
            damaged, old_order = old_order, None
        # Not damaged.
        else:
            # Nothing to say.
            damaged = None
    # Damaged tables give no opinion.
    except (ValueError, KeyError, IndexError, struct.error):
        # Not judged.
        return 'cannot tell', 'the file could not be read well enough to judge its layout'
    # The index at the end comes first: a player must fetch the end of the file before it can start.
    if at_end:
        # Say so.
        return 'index at end', 'the index is at the end of the file, so a player must fetch the end before it starts'
    # Index first but the data is spread.
    if problem:
        # The reason as the check words it.
        return 'spread', problem
    # The tables contradict themselves or point outside the media data: nothing is claimed (D-609).
    if damaged and damaged != 'its tables are unusual':
        # Say why.
        return 'cannot tell', f'the file could not be read well enough to judge its layout ({damaged})'
    # Index first, but the data cannot be re-ordered: said plainly, never "fine" (D-607).
    if old_order:
        # The file is kept as it is.
        return 'not supported', OLD_ORDER_PREFIX + old_order
    # The tables could not be read, so nothing is claimed.
    if not judged:
        # Say so.
        return 'cannot tell', 'the index is first, but the sample tables could not be read to judge the order of the data'
    # All good.
    return 'fine', 'the index is first and the data of every track is in playing order'


# Why the file at path cannot be judged or re-ordered by the time-ordered layout (a plain reason for the Run Log), or None
# when it can be, or is not an ordinary one-index file (S2, D-597).
def layout_refusal(path):
    """The plain reason the time-ordered layout cannot be used for the file, or None."""
    # What to judge.
    found = _layout_input(path)
    # No opinion.
    if found is None:
        # Nothing to say.
        return None
    # Judge it.
    try:
        # The second half of the verdict.
        return _layout_verdict(*found)[1]
    # Damaged tables: the general reason.
    except (ValueError, KeyError, IndexError, struct.error):
        # Say so.
        return 'its tables are unusual'


# Build the sample-to-chunk table (stsc) for pieces, given the pieces' (sample count, description) in sample order.
def _stsc_for(pieces):
    """The 'stsc' box payload for chunks that hold the given (sample count, description) pairs, runs joined."""
    # Rows: (first chunk, samples per chunk, description), a new row only when the pair changes.
    rows = []
    # Each chunk from 1.
    for chunk, (count, description) in enumerate(pieces, 1):
        # Same as the row before: nothing to add.
        if rows and rows[-1][1:] == (count, description):
            # Skip.
            continue
        # A new row.
        rows.append((chunk, count, description))
    # Version and flags 0, the row count, and the rows.
    return struct.pack('>II', 0, len(rows)) + b''.join(struct.pack('>III', *row) for row in rows)


# Put new sample-to-chunk and chunk offset tables into a track payload. Inputs: the payload of one 'trak', the new 'stsc'
# payload, and the new offsets. Output: the new 'trak' payload.
def _replace_chunking(payload, stsc, offsets, wide):
    """payload (one trak) with its stsc and chunk offset boxes replaced; other boxes are kept byte for byte."""
    # The result.
    result = b''
    # Visit each child.
    for key, value in library.atoms(payload):
        # Containers on the way to the sample table.
        if key in CONTAINERS:
            # Recurse.
            value = _replace_chunking(value, stsc, offsets, wide)
        # The sample-to-chunk table.
        elif key == b'stsc':
            # New one.
            value = stsc
        # The chunk offsets: 32-bit or 64-bit.
        elif key in {b'stco', b'co64'}:
            # Wide when asked or when an offset no longer fits.
            use_wide = wide or any(item > LARGEST_32 for item in offsets)
            # The new name and entries.
            key = b'co64' if use_wide else b'stco'
            # Version/flags, count, entries.
            value = struct.pack(f'>II{len(offsets)}{"Q" if use_wide else "I"}', 0, len(offsets), *offsets)
        # Add the child.
        result += library.box(key, value)
    # Done.
    return result


# The movie index payload with the new chunking of each track in place. Input: the payload and {track number: (stsc
# payload, offsets, wide)}. Output: the new payload.
def _rechunked_index(body, changes):
    """body (a movie index payload) with the stsc and chunk offsets of the tracks in changes replaced."""
    # The result and the number of the next 'trak'.
    result, number = b'', -1
    # Visit each child.
    for key, value in library.atoms(body):
        # Tracks are counted and changed.
        if key == b'trak':
            # Count it.
            number += 1
            # A track with new tables.
            if number in changes:
                # Replace them.
                value = _replace_chunking(value, *changes[number])
        # Add the child.
        result += library.box(key, value)
    # Done.
    return result


# Remove the chunking tables (stsc and chunk offsets) from a movie index payload, so two indexes can be compared apart
# from how the samples are grouped into chunks and where the chunks lie.
def _without_chunking(body):
    """body with every 'stsc', 'stco' and 'co64' box left out (the other boxes byte for byte)."""
    # The result.
    result = b''
    # Visit each child.
    for key, value in library.atoms(body):
        # The chunking tables go.
        if key in {b'stsc', b'stco', b'co64'}:
            # Skip.
            continue
        # Containers are searched.
        if key in CONTAINERS:
            # Recurse.
            value = _without_chunking(value)
        # Add the child.
        result += library.box(key, value)
    # Done.
    return result


# Write 'target' as 'source' with the index in front and the samples of all tracks in time order (see the heading
# above). Inputs as make_fast_start, plus the open source file, its boxes, the index payload and the reserve. Output: none.
# Raises ValueError when this layout cannot be made (the caller then uses the box-by-box move) or the file ends early;
# removes the half-written target on any failure.
def _write_time_ordered(file, boxes, body, target, reserve, update_progress):
    """Write the time-ordered, web-optimised copy of the open source into target (created with mode 'xb')."""
    # Names of the boxes and the place of the index and the first media data.
    kinds = [item[0] for item in boxes]
    first_data = kinds.index(b'mdat')
    # The media data ranges.
    ranges = [(start + header, start + size) for kind, start, size, header in boxes if kind == b'mdat']
    # The per-sample facts (raises ValueError when not possible).
    tracks = _layout_tracks(body, ranges)
    # Nothing to order.
    if not tracks:
        # Not possible here.
        raise ValueError('No samples to order.')
    # Media data no track points at is dropped by this writer: never more than a little of it without proof (S1, D-597).
    unused, total = _unreferenced(tracks, ranges)
    # Too much to drop.
    if _too_much_unreferenced(unused, total):
        # The caller uses the old box-by-box move, which keeps every byte.
        raise ValueError('a large part of its media data is not used by any track')
    # The reference track decides which block comes first at the same second.
    reference = _reference_track(tracks)
    # Every piece in the order they play: (start second, 0 for the reference else 1, track position, piece number, first,
    # count, bytes).
    pieces = _ordered_pieces(tracks, reference)
    # Boxes kept in front of the media data: everything but the index and empty boxes.
    head = [item for number, item in enumerate(boxes[:first_data]) if item[0] not in {b'moov', b'free', b'skip'}]
    # Boxes kept after the media data (not media data, not empty, not the index).
    tail = [item for item in boxes[first_data:] if item[0] not in {b'mdat', b'moov', b'free', b'skip'}]
    # The size of the kept boxes.
    head_size, tail_size = sum(item[2] for item in head), sum(item[2] for item in tail)
    # The new reserve box.
    free_box = library.box(b'free', bytes(reserve - 8)) if reserve else b''
    # Total media bytes and the header of the one new media box (16 bytes when it needs a 64-bit size).
    payload = sum(item[6] for item in pieces)
    header = 8 if payload + 8 <= LARGEST_32 else 16
    # The new sample-to-chunk table of each track.
    stscs = {}
    # Each track's pieces in sample order give its chunk table.
    for place, track in enumerate(tracks):
        # (count, description) of each piece in sample order.
        mine = sorted((item for item in pieces if item[2] == place), key=lambda item: item[3])
        # The table.
        stscs[place] = _stsc_for([(item[5], _piece_description(track, item[4])) for item in mine])
    # First guess of the index size: the old one.
    index_size = boxes[kinds.index(b'moov')][2]
    # Repeat until the size settles (widening a table can change it).
    for _ in range(4):
        # Where the media data starts.
        data_start = head_size + index_size + len(free_box) + header
        # New offset of each piece, per track in piece order.
        offsets = {place: [] for place in range(len(tracks))}
        # Walk the pieces in file order.
        cursor = data_start
        # The track's pieces are numbered in sample order, so fill by number.
        placed = {}
        # Each piece.
        for item in pieces:
            # Where it lands.
            placed[(item[2], item[3])] = cursor
            # Move on.
            cursor += item[6]
        # Offsets per track in sample order.
        for (place, number), where in sorted(placed.items()):
            # Add.
            offsets[place].append(where)
        # The changes for the index.
        changes = {tracks[place]['number']: (stscs[place], offsets[place], tracks[place]['wide']) for place in offsets}
        # The new index.
        moov = library.box(b'moov', _rechunked_index(body, changes))
        # Settled.
        if len(moov) == index_size:
            # Stop.
            break
        # Try again with the new size.
        index_size = len(moov)
    # The size never settled.
    else:
        # Say so.
        raise ValueError('The new movie index would not settle in size.')
    # Expected total, for progress.
    total = head_size + len(moov) + len(free_box) + header + payload + tail_size
    # Bytes written so far.
    written = 0
    # Create the target; 'xb' never overwrites.
    with open(target, 'xb') as output:
        # Remove the half-written file if anything goes wrong.
        try:
            # The kept boxes in front.
            for _, start, size, _ in head:
                # Copy each.
                file.seek(start)
                output.write(file.read(size))
                written += size
            # The index and the reserve.
            output.write(moov + free_box)
            written += len(moov) + len(free_box)
            # The header of the new media box.
            output.write(struct.pack('>I4s', payload + 8, b'mdat') if header == 8
                         else struct.pack('>I4sQ', 1, b'mdat', payload + 16))
            written += header
            # The pieces in time order.
            for item in pieces:
                # The track and the samples of this piece.
                track, first, count = tracks[item[2]], item[4], item[5]
                # Each stretch of the source this piece is made of (neighbouring samples are joined).
                for begin, length in _piece_runs(track, first, count):
                    # Copy it.
                    written += _copy_run(file, output, begin, length)
                # Report progress, never quite reaching 1 until the check has passed.
                if update_progress:
                    # From 0 to 0.99.
                    update_progress(min(0.99, written / max(1, total)))
            # The other boxes that followed the media data.
            for _, start, size, _ in tail:
                # Copy each.
                file.seek(start)
                output.write(file.read(size))
                written += size
        # Everything, including a Stop.
        except BaseException:
            # Close first so it can be removed.
            output.close()
            # Delete the partial file.
            os.unlink(target)
            # Pass the error on.
            raise


# Copy 'length' bytes from 'start' of the source to the output in blocks of at most 8 MiB. Output: bytes copied. Raises
# ValueError when the source ends early.
def _copy_run(file, output, start, length):
    """Copy length bytes from the source at start to the output; returns length."""
    # Go to the start.
    file.seek(start)
    # Bytes left.
    left = length
    # Block by block.
    while left:
        # Read.
        block = file.read(min(left, 8 << 20))
        # The file ended early.
        if not block:
            # Say so.
            raise ValueError('The file ended early.')
        # Write.
        output.write(block)
        # Less left.
        left -= len(block)
    # Done.
    return length


# Prove that a web-optimised file is right: movie index in front, reserve present, same samples, same index apart from
# offsets. Raises ValueError, in plain words, on a difference.
def _check_fast_start(source, target, reserve, relayout=False):
    # The layout must report fast start.
    if not library.movie_layout(target)['fast_start']:
        # Message shown to the user.
        raise ValueError('The web-optimised file does not have its movie index in front.')
    # The reserve behind the index must be at least what was asked for.
    if reserve_after_index(target) < reserve:
        # Message shown to the user.
        raise ValueError('The web-optimised file lacks its reserve.')
    # Every track's sample sizes and bytes must be equal.
    if _digest_tracks(source) != _digest_tracks(target):
        # Message shown to the user.
        raise ValueError('The web-optimised file does not hold the same samples.')
    # A check that does not depend on any sample size in the tables (S1, D-597): the media boxes of the new file must hold
    # the bytes of the old ones, bar the small leftover the writer may drop. A wrong size field can make a writer skip
    # bytes and the digests above agree with it; the box sizes cannot.
    if not library.media_bytes_kept(library.media_bytes(source), library.media_bytes(target)):
        # Message shown to the user.
        raise ValueError('The web-optimised file holds less media data than the original.')
    # The time-ordered layout leaves no track far from the picture (D-594).
    if relayout and layout_problem(target) is not None:
        # The caller falls back to the old box-by-box move (S2, D-597).
        raise _LayoutNotReached('a track still lies far from the picture it belongs to')
    # The rest of the index must be equal once offsets are ignored (and, after a time-ordered rewrite, once the grouping of
    # samples into chunks is ignored too: the sample bytes were compared above through each file's own tables).
    if _plain_index(source, not relayout) != _plain_index(target, not relayout):
        # Message shown to the user.
        raise ValueError('The web-optimised file changed the movie index.')


# Files that hide pictures (docs/plans/hidden-pictures.md, #151).

# The playing speed an edit list entry gives when it is the normal one, as a 16.16 fixed point number.
# Normal playing speed in an edit-list entry, as a 16.16 fixed-point number: 0x10000 is 1.0.
NORMAL_SPEED = 0x10000
# What an ISO media file (MP4, M4V, MOV, 3GP, 3G2) may start with.
# What an ISO media file (MP4, M4V, MOV, 3GP, 3G2) may start with: the type of its first top-level box (after 4 size bytes).
FIRST_BOXES = {b'ftyp', b'moov', b'mdat', b'wide', b'free', b'skip', b'pnot', b'uuid'}


# plain_damage re-raises low-level parsing errors from this function as ValueError saying the movie index is damaged.
# Read a track's edit list with the playing speed. Output: [(duration in movie ticks, media time, speed)], empty when
# there is no edit list. Version 1 entries are 20 bytes; version 0 entries 12 bytes; media time -1 is an empty edit.
# Unlike _edits this also keeps the rate field (the playing speed).
@plain_damage('movie index of the file')
def edit_entries(track):
    """[(duration in movie ticks, media time, speed)] of a track, empty when it has no edit list."""
    # The edit list box if the track has an edit box.
    elst = _children(track[b'edts']).get(b'elst') if track.get(b'edts') else None
    # No edit list.
    if not elst:
        # Nothing to return.
        return []
    # Entry format and width by version (the unsigned 32-bit times of version 0 and the signed media time in both).
    form, size = ('>QqI', 20) if elst[0] == 1 else ('>IiI', 12)
    # Unpack each entry.
    return [struct.unpack_from(form, elst, 8 + size * number)
            for number in range(struct.unpack_from('>I', elst, 4)[0])]


# Open a file and return the boxes of its movie index (a list of (name, payload)), or None when the file does not
# start like an MP4, M4V, MOV or the like. Raises ValueError for a damaged index.
def read_movie(path):
    """The boxes of a file's movie index, or None for a file that is not MP4, M4V, MOV or the like."""
    # Open the file.
    with open(path, 'rb') as file:
        # The first 8 bytes: size and type of the first box.
        header = file.read(8)
        # Too short, or not one of the expected first boxes.
        if len(header) < 8 or header[4:8] not in FIRST_BOXES:
            # Not an ISO media file.
            return None
        # Read the index (the third element of the result).
        return library.mp4_movie_index(file)[2]


# The track number ('track ID') from the track header: 4 bytes at byte 12 in version 0, byte 20 in version 1.
def _track_number(track):
    # The track header.
    header = track[b'tkhd']
    # Unpack the number.
    return struct.unpack_from('>I', header, 20 if header[0] == 1 else 12)[0]


# Public names for other modules (remux_helper) that need the track list and track IDs of a movie box, so they do not
# have to reach for the underscore names. They are the same functions: behaviour is unchanged (#440 C31).
movie_tracks = _tracks
track_number = _track_number


# Numbers of the tracks that other tracks use as chapter pictures or names ('chap' references inside 'tref'), which are
# not video anybody watches. Input: the list from _tracks. Output: a set of track numbers.
def _chapter_pictures(tracks):
    """The numbers of the tracks that hold chapter pictures or names, which are not video anybody watches."""
    # Output set.
    result = set()
    # Visit each track.
    for _, _, boxes in tracks:
        # A track reference box ('tref') holds typed lists of track numbers.
        for kind, value in library.atoms(boxes.get(b'tref', b'')):
            # The 'chap' type means chapter tracks.
            if kind == b'chap':
                # Unpack the list of 32-bit track numbers (ignoring stray bytes).
                result.update(struct.unpack(f'>{len(value) // 4}I', value[:len(value) // 4 * 4]))
    # Hand back the set.
    return result


# For a fragmented file, find the earliest display time, in media ticks, of a track's pictures in the first movie
# fragment ('moof') that holds any, or None. Fragmented files do not list pictures in the movie index. Inputs: file
# path, track number and the track's default sample duration. Walks the 'traf', 'tfhd', 'tfdt' and 'trun' boxes.
def _first_fragment_time(path, number, defaults):
    """The earliest display time, in media ticks, of a track's pictures in the first fragment that holds any, or
    None when that cannot be read. defaults holds the track's default sample duration from the movie index.
    """
    # Open the file.
    with open(path, 'rb') as file:
        # Walk the top-level boxes.
        for kind, offset, length, header in library.find_boxes(file, 0, file.seek(0, 2)):
            # Only movie fragments.
            if kind != b'moof':
                # Skip others.
                continue
            # Jump to the fragment's payload.
            file.seek(offset + header)
            # Visit each box inside the fragment.
            for name, fragment in library.atoms(file.read(length - header)):
                # Only track fragments ('traf').
                if name != b'traf':
                    # Skip others.
                    continue
                # Its child boxes, kept in order.
                parts = list(library.atoms(fragment))
                # And as a dict.
                boxes = dict(parts)
                # The track fragment header ('tfhd').
                head = boxes.get(b'tfhd', b'')
                # It must be for the wanted track (track ID at byte 4).
                if len(head) < 8 or struct.unpack_from('>I', head, 4)[0] != number:
                    # Skip other tracks.
                    continue
                # The header's flags (3 bytes after the version byte).
                flags = int.from_bytes(head[1:4], 'big')
                # Default sample duration from the movie index.
                duration = defaults
                # Flag 0x8: a default sample duration is given.
                if flags & 0x8:
                    # Its position: after any base data offset (flag 0x1, 8 bytes) and sample description index (flag 0x2, 4 bytes).
                    at = 8 + (8 if flags & 0x1 else 0) + (4 if flags & 0x2 else 0)
                    # Read it.
                    duration = struct.unpack_from('>I', head, at)[0]
                # Decode time clock, 0 unless a base media decode time is given.
                clock = 0
                # The 'tfdt' box gives it.
                if b'tfdt' in boxes:
                    # The box.
                    box = boxes[b'tfdt']
                    # 64-bit in version 1, 32-bit in version 0.
                    clock = struct.unpack_from('>Q' if box[0] == 1 else '>I', box, 4)[0]
                # No picture seen yet.
                earliest = None
                # Visit the track run boxes ('trun').
                for inner, run in parts:
                    # Only those.
                    if inner != b'trun':
                        # Skip others.
                        continue
                    # The run's flags say which fields each sample has.
                    flags = int.from_bytes(run[1:4], 'big')
                    # The number of samples in the run.
                    count = struct.unpack_from('>I', run, 4)[0]
                    # Position of the first sample entry: after a data offset (flag 0x1) and a first sample flags field (flag 0x4).
                    at = 8 + (4 if flags & 0x1 else 0) + (4 if flags & 0x4 else 0)
                    # Visit each sample.
                    for _ in range(count):
                        # Its duration: the default.
                        length_here = duration
                        # Flag 0x100: each sample has its own duration.
                        if flags & 0x100:
                            # Read it.
                            length_here = struct.unpack_from('>I', run, at)[0]
                            # Move on.
                            at += 4
                        # Skip the sample size (flag 0x200) and sample flags (flag 0x400) fields.
                        at += (4 if flags & 0x200 else 0) + (4 if flags & 0x400 else 0)
                        # The composition time offset.
                        shift = 0
                        # Flag 0x800: each sample has one.
                        if flags & 0x800:
                            # Read it (signed).
                            shift = struct.unpack_from('>i', run, at)[0]
                            # Move on.
                            at += 4
                        # This picture's display time.
                        time = clock + shift
                        # Keep the earliest.
                        earliest = time if earliest is None else min(earliest, time)
                        # Advance the decode clock.
                        clock += length_here
                # The first fragment with pictures decides.
                if earliest is not None:
                    # Report it.
                    return earliest
    # No fragment held any.
    return None


# For a fragmented file, say whether its edit list does more than play the whole track once. The index does not list
# the pictures, so anything else counts as hiding some. Inputs: the path, movie boxes, track number, edit entries and
# the movie timescale. Output: True or False.
def _fragments_hide(path, movie, number, entries, movie_scale):
    """Whether a fragmented file's edit list does more than play the whole track once. Its movie index does not
    list the pictures, so anything else counts as hiding some, because the app cannot tell.
    """
    # Edits that play media.
    real = [entry for entry in entries if entry[1] != -1]
    # No edit list: nothing is hidden.
    if not entries:
        # Report it.
        return False
    # More or fewer than one real edit.
    if len(real) != 1:
        # Report it.
        return True
    # The only real edit.
    duration, media, _ = real[0]
    # The movie extends box 'mvex' children.
    extends = dict(library.atoms(dict(movie)[b'mvex']))
    # An edit with a length.
    if duration:
        # A length is only the whole track when it reaches the length the file declares for itself.
        # The movie extends header gives the whole fragmented length.
        whole = extends.get(b'mehd')
        # Not given.
        if not whole:
            # Report it.
            return True
        # The declared length (64-bit in version 1).
        declared = struct.unpack_from('>Q' if whole[0] == 1 else '>I', whole, 4)[0]
        # The edit plus any empty edits, with a margin of one millisecond, must reach it.
        if duration + sum(each[0] for each in entries if each[1] == -1) + movie_scale // 1000 + 1 < declared:
            # Report it.
            return True
    # The track's default sample duration from its 'trex' box (at byte 12), or 0.
    default = next((struct.unpack_from('>I', value, 12)[0] for kind, value in library.atoms(dict(movie)[b'mvex'])
                    if kind == b'trex' and struct.unpack_from('>I', value, 4)[0] == number), 0)
    # Earliest display time in the first fragment.
    earliest = _first_fragment_time(path, number, default)
    # Hidden when it cannot be read, or the edit starts after the earliest picture.
    return earliest is None or media > earliest


# The formats of a sample description for HEVC and for H.264 video.
HEVC_FORMATS = {b'hvc1', b'hev1', b'dvh1', b'dvhe'}
# H.264 formats: avc1 and avc3 (plain AVC) and dva1 and dvav (Dolby Vision on AVC).
H264_FORMATS = {b'avc1', b'avc3', b'dva1', b'dvav'}
# HEVC picture types that nothing can decode when decoding starts at the keyframe they follow (RASL).
# HEVC unit types 8 and 9: the two kinds of random-access skipped leading pictures.
HEVC_SKIPPED_LEADING = {8, 9}
# H.264 unit type 5: an IDR (instantaneous decoder refresh) picture, a restart nothing before it is needed after.
H264_RESTART = 5


# Find where chosen samples lie in the file. Input: a sample table and a set of wanted sample numbers (from 0).
# Output: {sample number: (place in the file, size)}. Reads only the tables.
def _sample_places(table, wanted):
    """{sample number: (place in the file, size)} of the wanted samples, counted from 0."""
    # Sample sizes box.
    sizes = table[b'stsz']
    # Uniform size (0 when each differs).
    uniform = struct.unpack_from('>I', sizes, 4)[0]
    # Size of a sample: the uniform size, or read from the list (starting at byte 12); lambda is a small unnamed function.
    size = lambda number: uniform or struct.unpack_from('>I', sizes, 12 + 4 * number)[0]
    # Wide (64-bit) chunk offsets?
    wide = b'co64' in table
    # The chunk offset table.
    chunks = table[b'co64' if wide else b'stco']
    # Number of chunks.
    count = struct.unpack_from('>I', chunks, 4)[0]
    # Sample-to-chunk rows: (first chunk, samples per chunk, description).
    runs = [struct.unpack_from('>III', table[b'stsc'], 8 + 12 * number)
            for number in range(struct.unpack_from('>I', table[b'stsc'], 4)[0])]
    # Output, running sample number and the last one wanted.
    result, number, last = {}, 0, max(wanted)
    # Each row applies to a range of chunks.
    for position, (first, per_chunk, _) in enumerate(runs):
        # Chunks to the next row's start, or all the rest.
        following = runs[position + 1][0] if position + 1 < len(runs) else count + 1
        # Visit each chunk (numbered from 1).
        for chunk in range(first, following):
            # Offset of the chunk: 8 bytes or 4 bytes per entry, entries start at byte 8.
            place = struct.unpack_from('>Q' if wide else '>I', chunks, 8 + (8 if wide else 4) * (chunk - 1))[0]
            # Visit each sample.
            for _ in range(per_chunk):
                # Past the last one wanted: done.
                if number > last:
                    # Hand back the result.
                    return result
                # A wanted sample.
                if number in wanted:
                    # Remember where it is and how large.
                    result[number] = place, size(number)
                # The next sample follows straight after.
                place += size(number)
                # Next sample number.
                number += 1
    # Hand back the places.
    return result


# Generator over the unit types of one H.264 or HEVC sample. Each unit follows its own length (length_size bytes,
# big-endian). 'kind' is 'h264' or anything else for HEVC. Yields the unit type numbers. Stops at a zero length.
def _unit_types(data, length_size, kind):
    """The types of the units of one H.264 or HEVC sample, each of which follows its length."""
    # Position in the sample data.
    at = 0
    # While a whole length field and one more byte remain.
    while at + length_size < len(data):
        # Read the length big-endian.
        length = int.from_bytes(data[at:at + length_size], 'big')
        # A zero or negative length means damage or padding.
        if length <= 0:
            # Stop.
            return
        # The unit header byte.
        head = data[at + length_size]
        # H.264: the type is the low 5 bits; HEVC: bits 1 to 6 (shift right one, mask 6 bits).
        yield head & 0x1F if kind == 'h264' else head >> 1 & 0x3F
        # Move to the next unit.
        at += length_size + length


# What an esds box calls MPEG-4 Part 2 video.
MPEG4_VISUAL = 0x20


# Find the object type in an 'esds' (MPEG-4 elementary stream descriptor) box payload: the kind of stream it describes.
# Output: the number, or None when it cannot be found.
def _object_type(esds):
    """The kind of stream an esds box describes, or None."""
    # Skip the 4 version/flags bytes.
    at = 4
    # While a tag and a length byte remain.
    while at + 2 <= len(esds):
        # The descriptor tag (3 = ES descriptor, 4 = decoder configuration).
        tag = esds[at]
        # Move on.
        at += 1
        # A descriptor's length takes one byte for each seven bits.
        # Skip extra length bytes while the top bit says more follow.
        while at < len(esds) - 1 and esds[at] & 0x80:
            # Move on.
            at += 1
        # Skip the last length byte.
        at += 1
        # Tag 4 holds the object type as its first byte.
        if tag == 4:
            # Report it (when it exists).
            return esds[at] if at < len(esds) else None
        # Anything but tag 3, or too short.
        if tag != 3 or at + 3 > len(esds):
            # Cannot be read.
            return None
        # The ES descriptor's flags (after the 2-byte ES ID).
        flags = esds[at + 2]
        # Skip the ID, the flags, and the dependency field when flagged.
        at += 3 + (2 if flags & 0x80 else 0)
        # A URL string is present.
        if flags & 0x40:
            # Skip its length byte and string.
            at += 1 + esds[at]
        # Skip the OCR stream id when flagged.
        at += 2 if flags & 0x20 else 0
    # Not found.
    return None


# Find the pictures stored after the first stored picture (a keyframe) but shown before it, and which cannot be
# decoded because they need pictures from before that keyframe (an "open GOP" cut). Inputs: the path, the track's
# boxes and the display times. Output: a set of picture numbers, empty when it cannot be told. Reads sample bytes.
def _undecodable_leading(path, boxes, times):
    """The numbers of the pictures that are stored after the first stored picture, a keyframe, but shown before it,
    and that cannot be decoded because they need pictures from before that keyframe (an "open GOP" cut). No player
    shows them, whatever the edit list says. Empty when that cannot be told.
    """
    # The sample table.
    table = _table(boxes)
    # The sync sample tables (keyframes): 'stss', and 'stps' for partial syncs.
    listed = [table[kind] for kind in (b'stss', b'stps') if kind in table]
    # Numbers of the keyframes (stored from 0).
    syncs = {number - 1 for box in listed
             for number in struct.unpack_from(f'>{struct.unpack_from(">I", box, 4)[0]}I', box, 8)}
    # Without pictures, or when the first picture is not a keyframe, nothing can be said.
    if not times or b'stss' in table and 0 not in syncs:
        # Report it.
        return set()
    # The number of the next keyframe, or the end.
    following = min((number for number in syncs if number), default=len(times))
    # Pictures stored after the first one but displayed before it.
    leading = [number for number in range(1, following) if times[number][0] < times[0][0]]
    # Without such pictures or without sizes nothing can be said.
    if not leading or b'stsz' not in table:
        # Report it.
        return set()
    # The first sample description entry.
    entry = table[b'stsd'][8:]
    # Its format code (4 bytes at byte 4).
    form = entry[4:8]
    # Where the first picture and the leading ones lie in the file.
    places = _sample_places(table, {0, *leading})
    # Open the file for reading.
    with open(path, 'rb') as file:
        # Inner function: read one sample's bytes.
        def sample(number):
            # Where it is.
            place, size = places[number]
            # Jump there.
            file.seek(place)
            # Read it.
            return file.read(size)

        # H.264 and HEVC.
        if form in HEVC_FORMATS or form in H264_FORMATS:
            # Which of the two.
            kind = 'hevc' if form in HEVC_FORMATS else 'h264'
            # The visual sample description holds 78 bytes before its own boxes.
            # The boxes inside the sample description: skip its 8-byte header and the 78 bytes.
            setup = dict(library.atoms(entry[8 + 78:struct.unpack_from('>I', entry)[0]]))
            # The length-field size from the decoder configuration ('hvcC' at byte 21, 'avcC' at byte 4), low 2 bits plus 1.
            length_size = (setup[b'hvcC'][21] if kind == 'hevc' else setup[b'avcC'][4]) % 4 + 1
            # H.264.
            if kind == 'h264':
                # Nothing after a restart picture (IDR) can need a picture from before it.
                # An IDR unit in the first picture means all leading pictures stand alone.
                if H264_RESTART in _unit_types(sample(0), length_size, kind):
                    # Report none.
                    return set()
                # Otherwise all the leading pictures count as undecodable.
                return set(leading)
            # HEVC: check each leading picture's unit types.
            result = set()
            # Visit each.
            for number in leading:
                # Unit types below 32 are picture slices.
                types = [unit for unit in _unit_types(sample(number), length_size, kind) if unit < 32]
                # All slices are of the skippable kind.
                if types and all(unit in HEVC_SKIPPED_LEADING for unit in types):
                    # Count it.
                    result.add(number)
            # Hand back the set.
            return result
        # MPEG-2 and MPEG-4 Part 2 say in a group header whether the pictures before its first keyframe stand alone:
        # the header's start code, where the flags are after it, and the "closed" and "broken" bits.
        # The first picture's bytes.
        first = sample(0)
        # The MPEG-2 group-of-pictures start code, the flags' offset and the closed and broken bit masks.
        headers = [(b'\x00\x00\x01\xb8', 7, 0x40, 0x20)]
        # 'mp4v' may hold MPEG-4 Part 2.
        if form == b'mp4v':
            # The boxes inside the sample description.
            setup = dict(library.atoms(entry[8 + 78:struct.unpack_from('>I', entry)[0]]))
            # Is it MPEG-4 Part 2?
            if _object_type(setup.get(b'esds', b'')) == MPEG4_VISUAL:
                # Its group-of-VOP start code and masks.
                headers = [(b'\x00\x00\x01\xb3', 6, 0x20, 0x10)]
        # Look for the header.
        for code, place, closed, broken in headers:
            # Find the start code.
            at = first.find(code)
            # Found and long enough.
            if at >= 0 and len(first) > at + place:
                # The flag byte.
                flags = first[at + place]
                # The leading pictures are undecodable when the group is not closed or is broken.
                return set(leading) if flags & broken or not flags & closed else set()
    # Nothing could be told.
    return set()


# plain_damage re-raises low-level parsing errors from this function as ValueError saying the movie index is damaged.
# Read the edit lists of each video track of an MP4, M4V, MOV, 3GP or 3G2 file and say what is kept from view (#151).
# Output: a list with one dict per video track (see the docstring). Chapter picture tracks are skipped.
@plain_damage('movie index of the file')
def hidden_pictures(path):
    """What each video track of an MP4, M4V, MOV, 3GP or 3G2 file keeps from view, read from its index alone.

    Returns, for each video track, {track (its number among the file's tracks), kind ('video'), pictures (stored),
    hidden (pictures that no edit shows at all, apart from leading pictures that nothing can decode), stretches (edits that play pictures), speed_change, unknown (a fragmented file whose
    hidden pictures cannot be counted), edits [(seconds, media time in seconds or -1, speed)]}. A file of another
    kind gives an empty list. Raises ValueError, KeyError, IndexError or struct.error for a damaged index.
    """
    # The movie index.
    movie = read_movie(path)
    # Not an ISO media file.
    if movie is None:
        # Nothing to report.
        return []
    # Movie timescale.
    movie_scale = _timed(dict(movie)[b'mvhd'])[0]
    # The tracks.
    tracks = _tracks(movie)
    # Tracks that hold chapter pictures.
    chapters = _chapter_pictures(tracks)
    # File size, used to reject impossible picture counts.
    size = os.path.getsize(path)
    # Output list.
    result = []
    # Visit each track.
    for number, (_, handler, boxes) in enumerate(tracks):
        # Only video that is not a chapter picture track.
        if handler != b'vide' or _track_number(boxes) in chapters:
            # Skip others.
            continue
        # Media timescale.
        scale = _timed(_children(boxes[b'mdia'])[b'mdhd'])[0]
        # Both clocks must be non-zero.
        if not movie_scale or not scale:
            # Message shown to the user.
            raise ValueError('A clock in the movie index is zero.')
        # Number of pictures from the size table.
        count = sample_count(_table(boxes))
        # A count above the file size is impossible.
        if count is None or count > size:
            # Message shown to the user.
            raise ValueError('The file cannot hold the number of pictures its index lists.')
        # Edit entries with speeds.
        entries = edit_entries(boxes)
        # Entries that play media.
        real = [entry for entry in entries if entry[1] != -1]
        # Fragmented files have a 'mvex' box.
        fragmented = b'mvex' in dict(movie)
        # Display times and durations.
        times = sample_times(boxes)
        # Whether the hidden pictures cannot be counted.
        unknown = False
        # Pictures no edit shows.
        unshown = []
        # A fragmented file's edit list may hide pictures.
        if fragmented and _fragments_hide(path, movie, _track_number(boxes), entries, movie_scale):
            # The count cannot be known.
            unknown = True
        # Some edits play media.
        if real:
            # In media ticks. A single edit without a length plays to the end.
            # Media ranges played; the range's end is None for an open-ended edit.
            ranges = [(media, None if not duration and len(real) == 1 else
                       math.ceil(media + Fraction(duration * scale, movie_scale)))
                      for duration, media, _ in real]
            # A fragmented file's edits play to the end.
            if fragmented:
                # Open every range.
                ranges = [(media, None) for media, _ in ranges]
            # Check each picture.
            for picture, (time, length) in enumerate(times):
                # The picture's end time (at least one tick).
                last = time + max(length, 1)
                # A picture is shown when it overlaps any range.
                if not any(last > begin and (end is None or time < end) for begin, end in ranges):
                    # Remember the unshown picture.
                    unshown.append(picture)
        # Only empty edits.
        elif entries:
            # Only empty edits: nothing of the track is played.
            # Every picture is unshown.
            unshown = range(len(times))
        # Number of unshown pictures.
        hidden = len(unshown)
        # Some are unshown.
        if real and hidden:
            # Leading pictures that nothing can decode are not hidden pictures worth reporting.
            try:
                # Take them off the count.
                hidden -= len(_undecodable_leading(path, boxes, times).intersection(unshown))
            # The track's setup or places cannot be read.
            except (ValueError, KeyError, IndexError, struct.error):
                # Their setup or places cannot be read, so they stay counted.
                # Leave the count.
                pass
        # Add this track's facts.
        result.append({
            'track': number, 'kind': 'video', 'pictures': len(times), 'hidden': hidden, 'stretches': len(real),
            'speed_change': any(rate != NORMAL_SPEED for _, _, rate in real), 'unknown': unknown,
            'edits': [(Fraction(duration, movie_scale), -1 if media == -1 else Fraction(media, scale), rate)
                      for duration, media, rate in entries]})
    # Hand back the list.
    return result


# True when one entry of hidden_pictures is a track that keeps something from view: hidden pictures, several stretches,
# a speed change or a fragmented file whose pictures cannot be counted.
def hides(track):
    """Whether one entry of hidden_pictures is a track that keeps something from view."""
    # bool() turns the combined test into True or False.
    return bool(track['hidden'] or track['stretches'] > 1 or track['speed_change'] or track['unknown'])


# The sound tracks of an MP4 or MOV whose edit list does not play the whole sound from its start: a start or end cut off by an editor
# (D-611, D-605). Input: the file's path. Output: a set of track numbers (the position among all the file's tracks, as uneven_tracks counts).
# A file that is not an ISO media file gives an empty set. Raises ValueError, KeyError, IndexError or struct.error for a damaged index.
@plain_damage('movie index of the file')
def trimmed_sound_tracks(path):
    """The numbers of the sound tracks whose edit list plays only part of the sound (a trim), as an editor leaves them."""
    # The movie index.
    movie = read_movie(path)
    # Not an ISO media file.
    if movie is None:
        # Nothing to report.
        return set()
    # The movie clock.
    movie_scale = _timed(dict(movie)[b'mvhd'])[0]
    # The result.
    found = set()
    # Visit each track.
    for number, (_, handler, boxes) in enumerate(_tracks(movie)):
        # Only sound.
        if handler != b'soun':
            # Skip others.
            continue
        # The media clock and the media length of the track.
        mdhd = _children(boxes[b'mdia'])[b'mdhd']
        scale = struct.unpack_from('>I', mdhd, 20 if mdhd[0] == 1 else 12)[0] or 1
        length = struct.unpack_from('>Q', mdhd, 24)[0] if mdhd[0] == 1 else struct.unpack_from('>I', mdhd, 16)[0]
        # A track that plays less than all of its sound.
        if not _plays_whole_sound(boxes, movie_scale or 1, scale, length):
            # Remember it.
            found.add(number)
    # Hand back the set.
    return found


# What a track other than video holds, by its handler.
TRACK_KINDS = {b'soun': 'sound', b'sbtl': 'subtitle', b'text': 'subtitle', b'subt': 'subtitle', b'clcp': 'subtitle'}


# plain_damage re-raises low-level parsing errors from this function as ValueError saying the movie index is damaged.
# List the tracks other than video whose edit lists play more than one stretch or at another speed (#160). FFmpeg's
# copy of such a track does not keep it as the file plays it. Output: a list of dicts (see the docstring).
@plain_damage('movie index of the file')
def uneven_tracks(path):
    """The tracks other than video whose edit lists play more than one stretch, or play at another speed (#160).

    FFmpeg's copy of such a track does not keep it as the file plays it. A single stretch at normal speed, with or
    without a wait before it, is not listed. Read from the movie index alone. Each entry is {track (its number among
    the file's tracks), kind ('sound', 'subtitle' or 'other'), stretches, speed_change, unknown (the file is
    fragmented), hidden (0), edits [(seconds, media time in seconds or -1, speed)]}. A file that is not MP4, M4V,
    MOV or the like gives an empty list. Raises ValueError, KeyError, IndexError or struct.error for a damaged index.
    """
    # The movie index.
    movie = read_movie(path)
    # Not an ISO media file.
    if movie is None:
        # Nothing to report.
        return []
    # The tracks.
    tracks = _tracks(movie)
    # Chapter tracks.
    chapters = _chapter_pictures(tracks)
    # Output list.
    result = []
    # Visit each track.
    for number, (_, handler, boxes) in enumerate(tracks):
        # Only tracks other than video and chapters.
        if handler == b'vide' or _track_number(boxes) in chapters:
            # Skip others.
            continue
        # Edit entries with speeds.
        entries = edit_entries(boxes)
        # Entries that play media.
        real = [entry for entry in entries if entry[1] != -1]
        # True when any plays at another speed.
        speed = any(rate != NORMAL_SPEED for _, _, rate in real)
        # One stretch at normal speed is not listed.
        if len(real) < 2 and not speed:
            # Skip the track.
            continue
        # Movie timescale.
        movie_scale = _timed(dict(movie)[b'mvhd'])[0]
        # Media timescale.
        scale = _timed(_children(boxes[b'mdia'])[b'mdhd'])[0]
        # Both clocks must be non-zero.
        if not movie_scale or not scale:
            # Message shown to the user.
            raise ValueError('A clock in the movie index is zero.')
        # Add this track's facts.
        result.append({
            'track': number, 'kind': TRACK_KINDS.get(handler, 'other'), 'stretches': len(real),
            'speed_change': speed, 'unknown': b'mvex' in dict(movie), 'hidden': 0,
            'edits': [(Fraction(duration, movie_scale), -1 if media == -1 else Fraction(media, scale), rate)
                      for duration, media, rate in entries]})
    # Hand back the list.
    return result


# Say how many seconds later every sample of one track of the copy is than in the source. Inputs: the two tracks'
# boxes. Output: a Fraction of seconds. Raises ValueError (plain words, meant to follow 'because') when the two do not
# hold the same samples at the same times.
def _same_timing(source, copy):
    """How many seconds later every sample of one track of the copy is than in the source. Raises ValueError when
    the two do not hold the same samples at the same times.
    """
    # The media timescale of each track.
    scales = [_timed(_children(boxes[b'mdia'])[b'mdhd'])[0] for boxes in (source, copy)]
    # Whether the source is a subtitle or chapter track.
    text = _is_text(_children(source[b'mdia'])[b'hdlr'][8:12], source)
    # Without composition offsets the time tables can be compared as runs.
    if all(b'ctts' not in _table(boxes) for boxes in (source, copy)):
        # Runs of equal lengths, since uncompressed sound holds one sample for each moment of it.
        # FFmpeg ends a subtitle track with an empty sample that lasts no time, beside any it already has.
        # Runs in seconds, dropping empty-length runs for text tracks.
        runs = [[(count, Fraction(length, scale)) for count, length in _merged(_runs(_table(boxes)[b'stts']))
                 if length or not text]
                for boxes, scale in zip((source, copy), scales)]
        # Identical runs: no shift.
        if runs[0] == runs[1]:
            # Zero.
            return Fraction(0)
        # A writer may give the last sample another length.
        # Inner function: the runs without the last sample.
        def without_last(held):
            # The last run.
            count, length = held[-1]
            # The runs with one fewer in the last one.
            return _merged(held[:-1] + [(count - 1, length)])
        # Everything else must equal.
        if all(runs) and without_last(runs[0]) == without_last(runs[1]):
            # Zero.
            return Fraction(0)
        # Otherwise they differ.
        raise ValueError('its samples are timed differently')
    # With composition offsets compare each sample's times.
    old, new = (sample_times(boxes) for boxes in (source, copy))
    # The numbers of samples must match.
    if len(old) != len(new) or not old:
        # Message shown to the user.
        raise ValueError('it holds another number of samples')
    # The shift of the first sample in seconds.
    shift = Fraction(new[0][0], scales[1]) - Fraction(old[0][0], scales[0])
    # Compare each sample.
    for (time, length), (other, width) in zip(old, new):
        # Cross-multiplying avoids division: the shift must be the same for every sample, and each length the same (except the last).
        if (other * scales[0] - time * scales[1] != shift * scales[0] * scales[1]
                or width * scales[0] != length * scales[1] and (time, length) != old[-1]):
            # Message shown to the user.
            raise ValueError('its samples are timed differently')
    # The shift.
    return shift


# Rewrite an 'mvhd' or 'tkhd' payload in version 1 (64-bit times) so that a long duration fits. Inputs: the box name and
# payload. Output: the new payload. A version 1 header is returned unchanged.
def _long_header(kind, header):
    """An mvhd or tkhd in the form with 64-bit times, which a long duration needs."""
    # Already version 1.
    if header[0] == 1:
        # Nothing to change.
        return header
    # Creation and modification times (32-bit each).
    created, changed = struct.unpack_from('>II', header, 4)
    # New start: version 1, the flags, and the times widened to 64 bits.
    start = b'\x01' + header[1:4] + struct.pack('>QQ', created, changed)
    # Movie header.
    if kind == b'mvhd':
        # Timescale and duration.
        scale, duration = struct.unpack_from('>II', header, 12)
        # Widen the duration to 64 bits and keep the rest.
        return start + struct.pack('>IQ', scale, duration) + header[20:]
    # Track header: track number, reserved, duration.
    number, reserved, duration = struct.unpack_from('>III', header, 12)
    # Widen the duration and keep the rest.
    return start + struct.pack('>IIQ', number, reserved, duration) + header[24:]


# Build a version-1 edit box ('edts' with 'elst') from [(duration, media time, speed)], keeping each entry's speed.
def _full_edit_box(entries):
    # Each entry as '>QqI': 8-byte duration, 8-byte signed media time and 4-byte speed.
    body = b''.join(struct.pack('>QqI', *entry) for entry in entries)
    # elst payload: version 1 and zero flags, the entry count, then the entries.
    return library.box(b'edts', library.box(b'elst', bytes([1, 0, 0, 0]) + struct.pack('>I', len(entries)) + body))


# Give a copy's movie boxes the source's edit lists. Inputs: old and new movie boxes (source and copy) and sources, the
# map from copy track number to source track number. Output: the new list of boxes. Raises ValueError, in plain words,
# when an edit cannot be carried exactly. Does not write any file.
def carried_movie(old, new, sources):
    """The copy's movie boxes with the source's edit lists. old and new are the two lists of movie boxes, and sources
    maps the number of a track in the copy to the number of the source track it copies.

    The movie takes the source's clock, so that every edit's length is carried exactly. A track that copies nothing,
    such as a chapter track, keeps its own edits, counted in that clock. Raises ValueError, in plain words, when an
    edit cannot be carried exactly.
    """
    # The source's movie timescale (the copy takes it).
    scale = _timed(dict(old)[b'mvhd'])[0]
    # The copy's timescale.
    previous = _timed(dict(new)[b'mvhd'])[0]
    # Tracks of both.
    originals, copies = _tracks(old), _tracks(new)
    # The planned edits per track position, with an optional explicit duration.
    planned = {}
    # Visit each track of the copy.
    for number, (position, handler, boxes) in enumerate(copies):
        # Its own edits.
        held = edit_entries(boxes)
        # A track that copies nothing, such as a chapter track.
        if number not in sources:
            # It keeps its own edits.
            if held:
                # Counted in the new clock.
                planned[position] = [(round(Fraction(duration * scale, previous)), media, rate)
                                     for duration, media, rate in held], None
            # Without edits.
            else:
                # Its duration position in the track header.
                at, width = _track_duration_place(boxes[b'tkhd'])
                # Its duration.
                length = struct.unpack_from(width, boxes[b'tkhd'], at)[0]
                # Counted in the new clock.
                planned[position] = [], round(Fraction(length * scale, previous))
            # Next track.
            continue
        # The source track it copies.
        _, kind, source = originals[sources[number]]
        # The kinds of track must match.
        if kind != handler:
            # Message shown to the user.
            raise ValueError(f'track {number + 1} is of another kind than the one it copies')
        # Work out the shift between the source and the copy.
        try:
            # Compare them.
            shift = _same_timing(source, boxes)
        # Re-word the problem.
        except ValueError as error:
            # Message shown to the user.
            raise ValueError(f'track {number + 1} could not be matched with the source, because {error}') from error
        # Media timescales of the source and of the copy.
        clocks = [_timed(_children(each[b'mdia'])[b'mdhd'])[0] for each in (source, boxes)]
        # Edits for the copy.
        entries = []
        # Visit each of the source's edits.
        for duration, media, rate in edit_entries(source):
            # Empty edits have no media time.
            if media != -1:
                # The media time in the copy's own clock.
                moved = (Fraction(media, clocks[0]) + shift) * clocks[1]
                # It must be a whole number of ticks and not negative.
                if moved.denominator != 1 or moved < 0:
                    # Message shown to the user.
                    raise ValueError(f'an edit of track {number + 1} cannot be written exactly')
                # Whole ticks.
                media = int(moved)
            # Add the edit.
            entries.append((duration, media, rate))
        # With edits.
        if entries:
            # Plan them.
            planned[position] = entries, None
        # Without edits the track plays whole.
        else:
            # The source's duration position.
            at, width = _track_duration_place(source[b'tkhd'])
            # Plan an empty list and the source's duration.
            planned[position] = [], struct.unpack_from(width, source[b'tkhd'], at)[0]
    # Track lengths: sum of the edits, or the explicit duration.
    lengths = {position: sum(entry[0] for entry in entries) if entries else length
               for position, (entries, length) in planned.items()}
    # The movie lasts as long as its longest track.
    total = max(lengths.values())
    # Output boxes.
    result = []
    # Visit each box.
    for position, (kind, payload) in enumerate(new):
        # The movie header.
        if kind == b'mvhd':
            # Make it version 1.
            payload = _long_header(kind, payload)
            # Write the source's clock and the total length.
            payload = payload[:20] + struct.pack('>IQ', scale, total) + payload[32:]
        # A track.
        elif kind == b'trak':
            # Rebuilt children.
            rebuilt = []
            # The edits.
            entries = planned[position][0]
            # Visit each child.
            for name, value in library.atoms(payload):
                # The old edit list.
                if name == b'edts':
                    # Drop it.
                    continue
                # The track header.
                if name == b'tkhd':
                    # Make it version 1.
                    value = _long_header(name, value)
                    # Write the track's length.
                    value = value[:28] + struct.pack('>Q', lengths[position]) + value[36:]
                # Write the box.
                rebuilt.append(library.box(name, value))
                # The new edit list goes straight after the track header.
                if name == b'tkhd' and entries:
                    # Write it.
                    rebuilt.append(_full_edit_box(entries))
            # Join.
            payload = b''.join(rebuilt)
        # Add the box.
        result.append((kind, payload))
    # Hand back the boxes.
    return result


# Write the source's edit lists into destination, a copy of its tracks made without them, in place (the file is
# opened 'r+b' and only its movie index is written again). Inputs: paths and sources (see carried_movie). The copy's
# movie index must be at its end, as FFmpeg writes it. Raises ValueError otherwise.
def carry_edits(source, destination, sources):
    """Write the source's edit lists into destination, a copy of its tracks made without them, in place.

    sources maps the number of a track in destination to the number of the source track it copies. The copy's movie
    index must be at its end, as FFmpeg writes it, so only the index is written again.
    """
    # The source's movie index.
    old = read_movie(source)
    # No index.
    if old is None:
        # Message shown to the user.
        raise ValueError('The source has no movie index.')
    # Open the copy for reading and writing.
    with open(destination, 'r+b') as file:
        # Its index, and whether it is at the end of the file.
        offset, at_end, new = library.mp4_movie_index(file)
        # An index in the middle would need the data moved.
        if not at_end:
            # Message shown to the user.
            raise ValueError('The copy\'s movie index is not at its end.')
        # Build the new index.
        index = library.box(b'moov', library.encode_boxes(carried_movie(old, new, sources)))
        # Go to where the old index started.
        file.seek(offset)
        # Write the new one.
        file.write(index)
        # Cut off anything left over if the new index is shorter.
        file.truncate()


# For every stream of a file, the (size, hash) of each stored sample, read with ffprobe and without the edit lists.
# Output: {track number: [(size, hash)]}.
def _stored(ffprobe, path):
    """{track number: [(size, hash)]} of every stored sample, read without the edit lists."""
    # Output dict.
    result = {}
    # Visit each packet.
    for packet in _packets(ffprobe, path, True):
        # Group by stream, creating the list when first seen.
        result.setdefault(packet['stream_index'], []).append((packet['size'], packet.get('data_hash')))
    # Hand back the grouped samples.
    return result


# The formats of a sample description whose sound is compared as one hash of all its bytes when a copy is verified. A
# different set from PCM_FORMATS above, which is only for the frame size (D-601: the two shared a name and the later won).
PCM_COMPARE_FORMATS = {b'sowt', b'twos', b'in24', b'in32', b'fl32', b'fl64', b'lpcm', b'raw ', b'NONE', b'ipcm', b'fpcm',
                       b'ulaw', b'alaw'}


# Hash all the stored bytes of one track with ffmpeg, ignoring edit lists. Output: the hash as text (SHA-256).
# Raises subprocess.CalledProcessError when ffmpeg fails. See https://ffmpeg.org/ffmpeg.html
def _track_bytes(ffmpeg, path, number):
    """A hash of all the stored bytes of one track, read without the edit lists."""
    # Command: quiet, no stdin, ignore edit lists, read the file, pick the track.
    command = [ffmpeg, '-v', 'error', '-nostdin', '-ignore_editlist', '1', '-i', str(path), '-map', f'0:{number}',
               '-c', 'copy', '-f', 'hash', '-hash', 'sha256', 'pipe:1']
    # Run it, capture the output and strip the end of line.
    return subprocess.run(command, capture_output=True, text=True, check=True).stdout.strip()


# Check a copy made without edit lists and then given the source's: every copied track holds the source's samples and
# plays the same stretches of them. Raises ValueError, in plain words, naming the track. Runs ffprobe/ffmpeg.
def verify_carried(source, destination, sources, ffprobe, ffmpeg):
    """Raise unless every copied track holds the source's samples and plays the same stretches of them."""
    # The two movie indexes.
    old, new = read_movie(source), read_movie(destination)
    # Their tracks.
    originals, copies = _tracks(old), _tracks(new)
    # Their movie timescales.
    scales = [_timed(dict(movie)[b'mvhd'])[0] for movie in (old, new)]
    # Stored samples of each file.
    held, written = _stored(ffprobe, source), _stored(ffprobe, destination)
    # Check each copied track.
    for number, origin in sources.items():
        # Text tracks.
        if _is_text(originals[origin][1], originals[origin][2]):
            # Both sample lists.
            for samples in (held.get(origin, []), written.get(number, [])):
                # An empty subtitle sample holds two bytes. Those at the end only say that nothing follows.
                # Trailing empty samples.
                while samples and samples[-1][0] in ('2', 2):
                    # Remove it.
                    samples.pop()
        # Uncompressed (PCM) sound is compared as one hash of all its bytes, not packet by packet. Reason not recorded.
        if (originals[origin][1] == b'soun'
                and _table(originals[origin][2]).get(b'stsd', b'')[12:16] in PCM_COMPARE_FORMATS):
            # Compare a hash of all stored bytes.
            same = bool(held.get(origin)) and (_track_bytes(ffmpeg, source, origin)
                                               == _track_bytes(ffmpeg, destination, number))
        # Otherwise compare the lists.
        else:
            # Compare the lists.
            same = bool(held.get(origin)) and held[origin] == written.get(number)
        # They must match.
        if not same:
            # Message shown to the user.
            raise ValueError(f'track {number + 1} does not hold the same stored samples as the source')
        # The source and copy boxes.
        boxes = originals[origin][2], copies[number][2]
        # Shift between them.
        shift = _same_timing(*boxes)
        # Media clocks.
        clocks = [_timed(_children(each[b'mdia'])[b'mdhd'])[0] for each in boxes]
        # What each track plays: (length in seconds, media time in seconds, speed).
        played = [[(Fraction(duration, scale), -1 if media == -1 else Fraction(media, clock) + moved, rate)
                   for duration, media, rate in edit_entries(each)]
                  for each, scale, clock, moved in zip(boxes, scales, clocks, (shift, 0))]
        # They must match.
        if played[0] != played[1]:
            # Message shown to the user.
            raise ValueError(f'the edit list of track {number + 1} differs from the source\'s')
