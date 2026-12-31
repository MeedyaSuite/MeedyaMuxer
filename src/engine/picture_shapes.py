# Recordings that change picture shape: find the shapes, keep them in MP4 and MOV, declare one in MKV (P32, D-049, D-087).
# Copyright © 2026 MWBM Partners. All rights reserved.

# How this file fits: broadcast captures (MPEG-2, H.264 or HEVC) can change picture shape, for example 4:3 to 16:9, part
# way through. This module (1) finds the shapes with ffprobe (runs_of, distinct), (2) for an MP4 or MOV copy, rewrites the
# movie index so each shape has its own sample description (write_entries), and (3) for an MKV, picks the one shape
# the file will declare and words the loss notice (pick, notice). The callers are the remux and join paths in
# remux_helper.py. FFmpeg and FFprobe options are described at https://ffmpeg.org/ffmpeg.html and https://ffmpeg.org/ffprobe.html .
# The MP4 and QuickTime movie index (moov, trak, stbl, stsd, stsc, stco, co64) is described at
# https://developer.apple.com/documentation/quicktime-file-format/movie_atoms and in ISO/IEC 14496-12 (no iso.org link is
# listed in docs/code-reference-links.md; see the Library of Congress description
# https://www.loc.gov/preservation/digital/formats/fdd/fdd000079.shtml ).
"""A broadcast recording may switch between 4:3 and 16:9 inside one stream. The container of a copy can say only
what its sample descriptions say. Measured with Apple's reader (D-087): one sample description per shape is followed,
and a change inside the video data alone is not (MPEG-2) or stops decoding (H.264, HEVC). MKV can declare one shape."""
# bisect_right does a binary search in a sorted list; used to find which sample description applies to a sample number.
# See https://docs.python.org/3/library/bisect.html .
from bisect import bisect_right
# Fraction keeps times and aspect ratios exact (no rounding drift). See https://docs.python.org/3/library/fractions.html .
from fractions import Fraction
# json parses ffprobe's JSON output. See https://docs.python.org/3/library/json.html .
import json
# os.replace swaps the finished file into place in one step.
import os
# Path builds file locations in the work folder without hand-joining strings with slashes.
from pathlib import Path
# shutil.rmtree removes the work folder when finished.
import shutil
# struct reads and writes the big-endian numbers inside MP4 boxes. See https://docs.python.org/3/library/struct.html .
import struct
# subprocess runs ffmpeg and ffprobe. See https://docs.python.org/3/library/subprocess.html .
import subprocess
# tempfile makes the private work folder. See https://docs.python.org/3/library/tempfile.html .
import tempfile

# library_metadata holds the MP4 box reading and writing helpers (atoms, find_boxes, encode_boxes, mp4_movie_index).
import library_metadata as library
# plain_damage turns a damaged-file crash (bad struct data, missing box) into a plain ValueError message.
from damaged_input import plain_damage
# mp4_edits.new_index rebuilds the movie index so chunk offsets that point behind it move with it.
import mp4_edits

# Table: ffprobe codec name -> (FFmpeg raw-stream name, tag to force). Only these three codecs can have their sample description lifted. hevc needs the hvc1 tag so Apple's reader accepts it.
# The video codecs whose sample description can be lifted from a copy of one picture.
CODECS = {'mpeg2video': ('mpegvideo', None), 'h264': ('h264', None), 'hevc': ('hevc', 'hvc1')}
# A video sample description's own fields take 78 bytes. Its child boxes follow them.
# Bytes at the start of a video sample entry that are fixed fields (reserved, width, height, resolution, frame count, compressor name, depth); the child boxes (avcC, pasp...) follow at this offset.
PAYLOAD_HEAD = 78
# The child boxes that hold the codec setup data (AVC, HEVC, MPEG-4 elementary stream descriptor).
CONFIG_BOXES = (b'avcC', b'hvcC', b'esds')


# Turn text such as '4:3' (a picture or pixel shape) into an exact Fraction.
# Input: text. Output: a positive Fraction, or None when the file does not say (anything that is not 'a:b', or a zero or negative ratio). Never raises.
def ratio(text):
    """A picture or pixel shape as a fraction, or None when the file does not say."""
    # Guard: bad text raises ValueError or a zero denominator raises ZeroDivisionError, both handled below.
    try:
        # Split 'w:h' on the colon; ffprobe writes N/A or 0:1 when it does not know, which is handled by the checks around this.
        top, bottom = str(text).split(':')
        # Fraction(int, int) keeps the ratio exact, so 4:3 stays 4/3 and later comparisons have no rounding error; int() raises ValueError on non-numbers.
        value = Fraction(int(top), int(bottom))
    # The ratio text was not two whole numbers, or the second was zero.
    except (ValueError, ZeroDivisionError):
        # Return None: the file did not give a usable shape, and callers treat that as 'unknown' rather than a mistake.
        return None
    # A zero or negative ratio is meaningless, so it is treated as unknown too.
    return value if value > 0 else None


# Return the ffmpeg arguments that make H.264 or HEVC from MP4 style into a plain Annex B stream (start-code format).
# Input: ffprobe codec name. Output: a tuple of arguments, empty for other codecs. See https://ffmpeg.org/ffmpeg-bitstream-filters.html .
def stream_conversion(codec):
    """The step that turns H.264 or HEVC from an MP4, MOV or MKV into a plain stream. Without it FFmpeg's raw writer
    guesses from the first packet alone, and a first unit of 256 to 511 bytes (its length then looks like a start
    code) leaves the stream unconverted and unreadable (R19-A S2)."""
    # Only H.264 and HEVC need the bitstream filter named <codec>_mp4toannexb; MPEG-2 is already a plain stream.
    return ('-bsf:v', f'{codec}_mp4toannexb') if codec in ('h264', 'hevc') else ()


# Read the true shape of every key picture from the video itself. Inputs: ffmpeg and ffprobe paths, codec name, the file and the stream number.
# Output: list of (width, height, pixel shape or None). Raises RuntimeError when ffprobe fails. Side effects: starts two programs joined by a pipe.
def raw_key_shapes(ffmpeg, codec, ffprobe, path, stream):
    """The (width, height, pixel shape) of each key picture as the video itself states it, in order. FFprobe shows only
    the container's value for every picture of an MKV, MP4 or MOV, so the video is read out as a raw stream first."""
    # Look up the raw-stream name for writing and for reading this codec (STREAM_FORMS below).
    writer, reader = STREAM_FORMS[codec]
    # Start ffmpeg writing the raw video of one stream to its standard output ('-' at the end). -nostdin keeps it from reading the keyboard, -c copy does not re-encode; Popen starts it without waiting.
    sender = subprocess.Popen((ffmpeg, '-v', 'error', '-nostdin', '-i', str(path), '-map', f'0:{stream}', '-c', 'copy',
                               *stream_conversion(codec), '-f', writer, '-'), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    # try/finally so the sender is always cleaned up even if ffprobe fails.
    try:
        # ffprobe reads the raw stream from standard input ('-i -') and lists only key pictures (-skip_frame nokey) with their size and pixel shape as JSON.
        result = subprocess.run((ffprobe, '-v', 'error', '-f', reader, '-skip_frame', 'nokey', '-show_entries',
                                 'frame=width,height,sample_aspect_ratio', '-of', 'json', '-i', '-'),
                                stdin=sender.stdout, capture_output=True, text=True)
    # finally always runs, whether or not ffprobe worked, so the ffmpeg process started above is never left running.
    finally:
        # Close our copy of the pipe so ffmpeg is not left waiting on a reader if ffprobe stopped early.
        sender.stdout.close()
        # Wait for ffmpeg to exit so no zombie process is left.
        sender.wait()
    # A non-zero exit code means ffprobe could not read the stream.
    if result.returncode:
        # Report the last 200 characters of ffprobe's error text so a long message stays readable.
        raise RuntimeError('The picture shapes inside the video could not be read: ' + result.stderr.strip()[-200:])
    # One tuple per frame; frame.get avoids a KeyError when ffprobe omits the pixel shape, and ratio() turns the text into a Fraction.
    return [(frame['width'], frame['height'], ratio(frame.get('sample_aspect_ratio')))
            for frame in json.loads(result.stdout or '{}').get('frames', [])]


# Find the stretches of the video that keep one picture shape.
# Inputs: ffprobe path, the file, the stream number, the duration in seconds and optionally raw=(ffmpeg path, codec name).
# Output: a list of dicts (see the docstring), each with an exact Fraction start and end. Raises RuntimeError when ffprobe fails or the two readings of the key pictures disagree in count.
def runs_of(ffprobe, path, stream, duration, raw=None):
    """The stretches of one video track that keep one shape: [{'start', 'end', 'width', 'height', 'sar', 'time'}].
    Only key pictures are read, where a new shape can begin. Times are seconds as text from FFprobe. raw is
    (ffmpeg, codec name) for an MKV, MP4 or MOV, whose shapes are read from the video itself and times from the file."""
    # Ask ffprobe for the key pictures of one stream: -skip_frame nokey ignores other frames, -select_streams picks the stream, JSON output is parsed below.
    result = subprocess.run((ffprobe, '-v', 'error', '-skip_frame', 'nokey', '-select_streams', str(stream),
                             '-show_entries', 'frame=pts_time,pkt_dts_time,width,height,sample_aspect_ratio',
                             '-of', 'json', str(path)), capture_output=True, text=True)
    # A non-zero exit code means ffprobe failed (unreadable file or bad stream number).
    if result.returncode:
        # Include only the last 200 characters of ffprobe's message so a long error stays readable; the plain sentence comes first.
        raise RuntimeError('The picture shapes could not be read: ' + result.stderr.strip()[-200:])
    # Parse the JSON; a file with no frames gives an empty list.
    frames = json.loads(result.stdout).get('frames', [])
    # For MKV, MP4 and MOV ffprobe shows only the container's value for each picture, so read the shapes from the raw video too.
    inside = raw_key_shapes(raw[0], raw[1], ffprobe, path, stream) if raw else None
    # The two lists must line up one to one, otherwise a shape cannot be tied to a time.
    if inside is not None and len(inside) != len(frames):
        # Refuse rather than guess where the shape changes.
        raise RuntimeError('The key pictures of the video and of the file do not match, so where the picture shape '
                           'changes cannot be placed.')
    # The runs found so far, one dict per stretch of one shape.
    found = []
    # Walk the key pictures in file order; enumerate gives the position that pairs each frame with the raw video's shape list.
    for number, frame in enumerate(frames):
        # The time of the picture: the presentation time, or the decode time when it is missing.
        when = frame.get('pts_time', frame.get('pkt_dts_time'))
        # Skip a picture that has no usable time (some streams report 'N/A'), since a run cannot start at an unknown time.
        if when in (None, 'N/A'):
            # Go on to the next picture.
            continue
        # The shape is (width, height, pixel shape): from the raw video when available, else from ffprobe's own value for this frame.
        shape = inside[number] if inside is not None else (frame['width'], frame['height'], ratio(frame.get('sample_aspect_ratio')))
        # Start a new run when this is the first picture or the shape changed.
        if not found or found[-1]['shape'] != shape:
            # Record the shape, the time as ffprobe text, and the start as an exact Fraction.
            found.append({'shape': shape, 'time': when, 'start': Fraction(when)})
    # Second pass, once all starts are known: fill in each run's end time, size fields and origin.
    for number, run in enumerate(found):
        # A run ends where the next starts; the last ends at the duration (never before its own start).
        run['end'] = found[number + 1]['start'] if number + 1 < len(found) else max(Fraction(duration), run['start'])
        # Unpack the shape tuple into named fields for callers.
        run['width'], run['height'], run['sar'] = run['shape']
        # Said to the user from the first picture, not from the file's own clock, which may start at 1.4 s or more.
        # Remember where the first picture is, so times shown to the user count from there.
        run['origin'] = found[0]['start']
    # Return the list of runs, each with start, end, width, height, sar and time.
    return found


# Group runs by shape. Input: the runs from runs_of. Output: a list of dicts {'shape', 'seconds', 'runs'} in order of first appearance.
def distinct(runs):
    """The different shapes in order of first appearance, each with the seconds it is shown."""
    # The distinct shapes seen so far, in order of first appearance.
    shapes = []
    # Visit each run in time order.
    for run in runs:
        # Search the shapes already collected for the run's shape.
        for shape in shapes:
            # The run's shape was already seen.
            if shape['shape'] == run['shape']:
                # break leaves the search loop and skips the for-else block below, so no new entry is added.
                break
        # for-else: runs only when the loop did not break, i.e. the shape is new.
        else:
            # A new entry for a shape first seen now, with zero seconds so far and no runs yet.
            shape = {'shape': run['shape'], 'seconds': Fraction(0), 'runs': []}
            # Add the new shape to the end so the order stays 'first appearance'.
            shapes.append(shape)
        # Add the time this run is shown; `shape` is the matching entry (either found or just created).
        shape['seconds'] += run['end'] - run['start']
        # Remember each run of this shape so the notice can say where the shape is shown.
        shape['runs'].append(run)
    # The dictionary of shapes.
    return shapes


# Describe a shape in words for the user.
# Input: (width, height, pixel shape or None). Output: for example '16:9 (1920x1080)'; with no pixel shape, just 'WxH'.
def name_shape(shape):
    # Unpack the (width, height, pixel shape) tuple into names.
    width, height, sar = shape
    # Without a pixel shape the display shape is unknown, so only the size is named.
    if sar is None:
        # Return the size alone, for example 720x576.
        return f'{width}x{height}'
    # Display shape = width/height multiplied by the pixel shape (sample aspect ratio).
    display = Fraction(width, height) * sar
    # Display shapes people recognise by name, as exact fractions.
    known = {Fraction(4, 3): '4:3', Fraction(16, 9): '16:9', Fraction(1): '1:1', Fraction(21, 9): '21:9'}
    # Pick the named shape within 1/50 of the measured value (so 1.78 counts as 16:9); next() takes the first match or None.
    near = next((name for value, name in known.items() if abs(display - value) < Fraction(1, 50)), None)
    # Use the name, or the number to two decimals followed by ':1'; always append the pixel size.
    return f'{near or f"{float(display):.2f}:1"} ({width}x{height})'


# Choose which shape an MKV will declare. Inputs: the list from distinct and a choice text ('longest', 'first' or 'choose:N', N counting from 1).
# Output: an index into shapes. Raises RuntimeError in plain words when the choice does not match.
def pick(shapes, choice):
    """The shape an MKV declares: 'longest' (the one shown longest, the first on a tie), 'first' or 'choose:N'."""
    # No choice or 'longest': pick the shape with the most seconds; on a tie -number makes the earlier one win.
    if choice in (None, '', 'longest'):
        # max over indexes with a key of (seconds, -index).
        return max(range(len(shapes)), key=lambda number: (shapes[number]['seconds'], -number))
    # 'first': use the first shape seen, whatever its length.
    if choice == 'first':
        # Index 0, the first shape.
        return 0
    # 'choose:N' with N a whole number from 1 to the number of shapes.
    if choice.startswith('choose:') and choice[7:].isdigit() and 1 <= int(choice[7:]) <= len(shapes):
        # The user counts from 1 and the list from 0, so subtract one.
        return int(choice[7:]) - 1
    # Anything else is an error; the message tells the user what is allowed.
    raise RuntimeError(f'The picture shape choice "{choice}" does not match the {len(shapes)} shapes in this '
                       'recording. Choose the longest, the first, or a shape by its number.')


# Say in words where a shape is shown. Input: runs and the shape. Output: text like '0.0 s to 12.5 s, 30.0 s to 40.0 s'.
# Times count from the first picture (run['origin']), so they match what the user sees.
def times(runs, shape):
    """Where a shape is shown, in words."""
    # Join one 'a s to b s' phrase per run of this shape; float(...) turns the exact Fraction into a number, :.1f rounds to one decimal.
    return ', '.join(f'{float(run["start"] - run.get("origin", 0)):.1f} s to '
                     f'{float(run["end"] - run.get("origin", 0)):.1f} s' for run in runs if run['shape'] == shape)


# Build the D-032 notice for an MKV: it can declare only one shape, so the others are lost as a declaration.
# Inputs: the shapes and the index kept. Output: the notice text. Does not raise.
def notice(shapes, kept):
    """The D-032 notice for an MKV that can declare only one shape."""
    # The shapes that were not kept, each of which gets a sentence in the notice.
    others = [shape for number, shape in enumerate(shapes) if number != kept]
    # Sentence one: names the kept shape and where it is shown. The next lines add a sentence for every other shape and the closing sentence.
    return (f'This recording changes picture shape. MKV can declare only one, so the file says '
            f'{name_shape(shapes[kept]["shape"])}, which is shown at {times(shapes[kept]["runs"], shapes[kept]["shape"])}. '
            + ' '.join(f'The part shown as {name_shape(shape["shape"])} ({times(shape["runs"], shape["shape"])}) '
                       'is kept. The video itself still carries the change, so players that follow the picture\'s own '
                       'signals show each part in its own shape; most players show the declared shape.' for shape in others)
            + ' MP4 and MOV keep every shape.')


# Find which video sample each run starts at. Inputs: ffprobe path, the file, the stream number and the runs.
# Output: (list of sample numbers counted from 0 in file order, total number of packets). Raises RuntimeError when the packets cannot be listed or a run cannot be tied to exactly one key packet.
def switch_samples(ffprobe, path, stream, runs):
    """The number of the sample (counted from 0, in file order) at which each run begins."""
    # List every packet's time and flags as CSV (no header, 'p=0' hides the section name).
    result = subprocess.run((ffprobe, '-v', 'error', '-select_streams', str(stream), '-show_entries',
                             'packet=pts_time,flags', '-of', 'csv=p=0', str(path)), capture_output=True, text=True)
    # A non-zero exit code means ffprobe could not list the packets.
    if result.returncode:
        # Plain-words error naming the thing that failed.
        raise RuntimeError('The video packets could not be listed.')
    # The sample numbers found, one per run.
    starts = []
    # Split each line into [time, flags...] (flags like 'K__' mark a key packet).
    packets = [line.split(',') for line in result.stdout.splitlines() if line]
    # Look for each run's first key packet in turn.
    for run in runs:
        # find the packets with the same time text whose flags contain 'K' (key picture); tuple unpacking (when, *flags) takes the time and gathers the remaining fields (such as 'K_') into a list.
        matches = [number for number, (when, *flags) in enumerate(packets) if when == run['time']
                   and 'K' in ''.join(flags)]
        # There must be exactly one match, or the run cannot be placed.
        if len(matches) != 1:
            # Plain-words error: zero matches or several means the run cannot be tied to a single packet, so the file is not written.
            raise RuntimeError('A change of picture shape could not be placed on one video packet.')
        # Keep the number of the one matching packet.
        starts.append(matches[0])
    # Return the start sample of each run and the total packet count, which callers compare against the sample table.
    return starts, len(packets)


# Section: reading and rewriting the movie index of an MP4 or MOV file.
# ---- the movie index of an MP4 or MOV file ----

# Find the Nth video-track box ('trak') in the movie index. Inputs: the list of (type, payload) boxes in moov and a track number counted from 0 among trak boxes.
# Output: (position of the box in moov, list of its child boxes). Raises RuntimeError when there is no such track.
def _track_of(movie, number):
    """The number-th track box of the movie index, counted from 0, as (position in movie, boxes)."""
    # Index of the last trak box passed; starts at -1 so the first trak becomes 0.
    seen = -1
    # Walk the children of moov with their position, which the caller needs to put the changed track back.
    for position, (kind, payload) in enumerate(movie):
        # Only 'trak' boxes are tracks; mvhd and others are skipped.
        if kind == b'trak':
            # Count this track.
            seen += 1
            # This is the wanted track number.
            if seen == number:
                # Return where it sits and its children (atoms parses the payload).
                return position, list(library.atoms(payload))
    # Fell out of the loop: the file has fewer tracks.
    raise RuntimeError('The track is not in the movie index.')


# Get the media box (mdia) and the sample table children (stbl) of a track. Input: the track's child boxes. Output: (mdia children dict, stbl child list).
# Raises KeyError if a box is missing; callers that need a plain message wrap it with plain_damage.
def _tables(track):
    # Find mdia in the track and parse its children into a dict by box type.
    mdia = dict(library.atoms(dict(track)[b'mdia']))
    # Descend mdia -> minf -> stbl and keep its children as a list.
    stbl = list(library.atoms(dict(library.atoms(mdia[b'minf']))[b'stbl']))
    # Return the media box's children (dict by type) and the sample table's children (list), as the callers expect.
    return mdia, stbl


# plain_damage turns a damaged table (KeyError, struct.error and so on) into a ValueError that says the sample table of the file is damaged.
@plain_damage('sample table of the file')
# Read the sample tables. Input: the stbl children. Output: (offset of each sample, size of each sample, the sample description number of each sample (counted from 1), the sample entry boxes).
# Raises RuntimeError when the tables disagree. Tables used: stsd (descriptions), stsz (sizes), stco or co64 (chunk offsets), stsc (samples per chunk).
def sample_table(stbl):
    """What the sample tables say: (offsets, sizes, descriptions per sample, entry boxes)."""
    # Turn the list of (type, payload) pairs into a dict by type, so each table is found by name (stsd, stsz, stco, stsc).
    tables = dict(stbl)
    # stsd starts with 4 bytes version/flags then a 4-byte entry count; unpack_from('>I') reads a big-endian unsigned 32-bit integer at offset 4.
    entries_count = struct.unpack_from('>I', tables[b'stsd'], 4)[0]
    # The entries follow the 8-byte header; each is a box.
    entries = list(library.atoms(tables[b'stsd'][8:]))
    # The count in the header must match the entries found.
    if len(entries) != entries_count:
        # Plain-words error: the entry count in the header disagrees with the entries parsed.
        raise RuntimeError('The sample descriptions could not be read.')
    # The sample size box (stsz).
    sizes_box = tables[b'stsz']
    # stsz holds a fixed sample size (0 when sizes differ) then the sample count, each a 32-bit integer after 4 bytes of version/flags.
    fixed, count = struct.unpack_from('>II', sizes_box, 4)
    # If a fixed size is given every sample has it; otherwise read one 32-bit size per sample from offset 12.
    sizes = [fixed] * count if fixed else list(struct.unpack_from(f'>{count}I', sizes_box, 12))
    # Chunk offsets are 64-bit (co64) in large files and 32-bit (stco) in others.
    if b'co64' in tables:
        # Read count 64-bit offsets ('Q' is unsigned 64-bit); the count is at offset 4 and the offsets start at 8. The inner call uses double quotes so the f-string can hold single quotes.
        chunks = struct.unpack_from(f'>{struct.unpack_from(">I", tables[b"co64"], 4)[0]}Q', tables[b'co64'], 8)
    else:
        # The same read with 32-bit offsets ('I') from the stco box.
        chunks = struct.unpack_from(f'>{struct.unpack_from(">I", tables[b"stco"], 4)[0]}I', tables[b'stco'], 8)
    # stsc rows are three 32-bit numbers: first chunk, samples per chunk, description number; 12 bytes each from offset 8.
    runs = [struct.unpack_from('>III', tables[b'stsc'], 8 + 12 * number)
            for number in range(struct.unpack_from('>I', tables[b'stsc'], 4)[0])]
    # The results (file offset and description number of each sample) plus a running sample counter.
    offsets, described, sample = [], [], 0
    # Walk the chunks, numbered from 1 as the file numbers them.
    for number, chunk in enumerate(chunks, 1):
        # Find the stsc row that covers this chunk: the last row whose first chunk is at or before this chunk.
        _, per_chunk, entry = next(item for item in reversed(runs) if item[0] <= number)
        # Where the next sample starts in the file: the chunk's first byte.
        place = chunk
        # Once per sample in this chunk.
        for _ in range(per_chunk):
            # Stop at the sample count (the last chunk may hold fewer).
            if sample >= count:
                # Leave the inner loop: the last chunk may hold fewer than the table says.
                break
            # Record the sample's file offset.
            offsets.append(place)
            # Record which description it uses (a 1-based number).
            described.append(entry)
            # The next sample in the chunk follows this one directly.
            place += sizes[sample]
            # Count the sample.
            sample += 1
    # All samples must be accounted for by the chunks.
    if sample != count:
        # Plain-words error: the chunk tables describe a different number of samples than stsz, so they cannot be trusted.
        raise RuntimeError('The sample tables do not agree on how many samples there are.')
    # Return offsets, sizes, description numbers (1-based) and the entry boxes.
    return offsets, sizes, described, entries


# Table: ffprobe codec name -> (FFmpeg name to write the raw video, name to read it back).
# The names FFmpeg gives a video stream written on its own: to write it, and to read it.
STREAM_FORMS = {'mpeg2video': ('mpeg2video', 'mpegvideo'), 'h264': ('h264', 'h264'), 'hevc': ('hevc', 'hevc')}


# Text added to errors for H.264: open-GOP key pictures lean on earlier pictures, so they cannot be given a description of their own.
OPEN_GOP_HINT = ('This is usual for H.264 whose key pictures lean on the pictures before them (open GOP), which cannot '
                 'be given a description of their own; make the clips again with closed groups of pictures. ')


# The hint is only true of H.264 (R20): it says nothing useful for HEVC or MPEG-2, and a join cannot be helped by MKV.
# Return the hint for H.264 and nothing for other codecs.
def open_gop_hint(codec):
    # Conditional expression picks the hint or an empty string.
    return OPEN_GOP_HINT if codec == 'h264' else ''


# Lift the sample description (the stsd entry with its setup data) for one picture shape by cutting a short stretch from the source and letting ffmpeg write a one-picture MP4 or MOV.
# Inputs: ffmpeg and ffprobe paths, the source file and stream, codec, output extension (.mp4 or .mov), the run, a work folder.
# Output: the entry as (type, payload). Raises RuntimeError in plain words when any step fails. Side effects: writes and then deletes two work files in the work folder.
def lift_entry(ffmpeg, ffprobe, source, stream, codec, extension, run, work):
    """The sample description FFmpeg writes for the first key picture of a run, read from the source itself, which is
    where the setup data of each shape is (an MP4 keeps it outside the pictures)."""
    # Names to write and to read this codec as a raw stream.
    writer, reader = STREAM_FORMS[codec]
    # A work file that will hold the raw cut; its extension is the reader name so ffprobe recognises the format.
    window = Path(work, 'window.' + reader)
    # Start three seconds before the run so the cut reaches a key picture before it; never before 0.
    start = max(Fraction(0), run['start'] - 3)
    # Cut 8 seconds starting there and write them as a raw stream: -seek_timestamp 1 makes -ss use the file's own timestamps, -c copy does not re-encode, and the conversion step is added for H.264 and HEVC.
    cut = subprocess.run((ffmpeg, '-v', 'error', '-y', '-nostdin', '-seek_timestamp', '1', '-ss', f'{float(start):.3f}',
                          '-t', '8', '-i', str(source), '-map', f'0:{stream}', '-c', 'copy',
                          *stream_conversion(codec), '-f', writer, str(window)), capture_output=True, text=True)
    # Both a non-zero exit code and a missing output file mean the cut failed.
    if cut.returncode or not window.is_file():
        # Plain-words error followed by the end of ffmpeg's message.
        raise RuntimeError('The pictures at a change of shape could not be read: ' + cut.stderr.strip()[-200:])
    # List the key pictures of the cut with their byte position and shape.
    listing = subprocess.run((ffprobe, '-v', 'error', '-skip_frame', 'nokey', '-show_entries',
                              'frame=pkt_pos,width,height,sample_aspect_ratio', '-of', 'json', str(window)),
                             capture_output=True, text=True)
    # Find the byte position of the first key picture that has this run's shape (next() with a default None).
    where = next((int(frame['pkt_pos']) for frame in json.loads(listing.stdout or '{}').get('frames', [])
                  if frame.get('pkt_pos', 'N/A') != 'N/A'
                  and (frame['width'], frame['height'], ratio(frame.get('sample_aspect_ratio'))) == run['shape']), None)
    # Nothing matched: say so, with the open-GOP hint for H.264.
    if where is None:
        # Plain-words error; for H.264 the open-GOP hint explains the usual cause and the fix.
        raise RuntimeError('The first picture of a new shape could not be found in the source. ' + open_gop_hint(codec))
    # A second work file to hold the stream from that picture on.
    stream_file = Path(work, 'picture.' + reader)
    # Write the bytes from that picture onward, so the picture is the first one ffmpeg sees.
    stream_file.write_bytes(window.read_bytes()[where:])
    # The one-picture file ffmpeg will write; its entry is what is lifted.
    target = Path(work, 'lifted' + extension)
    # Build the ffmpeg command: read the raw stream at 25 frames a second, copy, write one frame; '-strict experimental' allows codec setups that are not marked stable.
    command = [ffmpeg, '-v', 'error', '-y', '-nostdin', '-f', reader, '-r', '25', '-i', str(stream_file), '-c', 'copy',
               '-frames:v', '1', '-strict', 'experimental']
    # HEVC must carry the hvc1 tag, which Apple's reader requires.
    if codec == 'hevc':
        # Add the hvc1 tag so the HEVC entry uses the form Apple's reader accepts.
        command += ['-tag:v', 'hvc1']
    # Run ffmpeg to write the one-picture MOV or MP4 and keep the result to check it.
    made = subprocess.run(command + ['-f', 'mov' if extension == '.mov' else 'mp4', str(target)],
                          capture_output=True, text=True)
    # Delete the raw cut; it has served its purpose.
    window.unlink()
    # Delete the trimmed stream file for the same reason.
    stream_file.unlink()
    # Both a non-zero exit code and a missing output file mean ffmpeg failed.
    if made.returncode or not target.is_file():
        # Plain error with the open-GOP hint for H.264 and the tail of ffmpeg's message.
        raise RuntimeError('The setup data of a new picture shape could not be read. ' + open_gop_hint(codec)
                           + 'FFmpeg said: ' + made.stderr.strip()[-200:])
    # Open the one-picture file read-only in binary mode; the with-statement closes it even on an error.
    with open(target, 'rb') as file:
        # Read its movie index (the offset and flag are not needed here).
        _, _, movie = library.mp4_movie_index(file)
    # The one-picture file has exactly one track, number 0.
    _, track = _track_of(movie, 0)
    # Read its sample table and take the first entry box ([3] is the entries list).
    entry = sample_table(_tables(track)[1])[3][0]
    # Delete the one-picture file now that the entry is read.
    target.unlink()
    # Return the sample entry as (type, payload).
    return entry


# Read the picture shape a video sample entry states: its size and its pixel shape.
# Input: an entry as (type, payload). Output: (width, height, pixel shape as a Fraction); a missing pasp box counts as 1:1. Never raises for a normal entry.
def entry_shape(entry):
    """The (width, height, pixel shape) a video sample description states, in the form runs_of uses."""
    # Width and height are two 16-bit numbers at bytes 24 to 28 of the entry's fixed fields (see compose_entry).
    width, height = struct.unpack('>HH', entry[1][24:28])
    # The pixel shape box (pasp) holds two 32-bit numbers: horizontal and vertical spacing.
    spacing = dict(library.atoms(entry[1][PAYLOAD_HEAD:])).get(b'pasp')
    # Without a box the pixels are square; with one, use its two numbers (a zero is treated as square).
    top, bottom = struct.unpack('>II', spacing[:8]) if spacing and len(spacing) >= 8 else (1, 1)
    # Return the exact shape.
    return width, height, Fraction(top, bottom) if top and bottom else Fraction(1)


# Make the entry for a new shape: the first shape's entry with the new shape's width, height, setup data and pixel shape.
# Inputs: the first entry and the lifted entry, each (type, payload). Output: a new (type, payload). Raises RuntimeError when the new shape has no setup data box although the first had one.
def compose_entry(first, lifted):
    """The first picture shape's entry with the new shape's size, setup data and pixel shape."""
    # Copy the first 78 bytes of the entry (the fixed fields) into something that can be changed.
    head = bytearray(first[1][:PAYLOAD_HEAD])
    # Copy the width and height (4 bytes at offset 24, 16-bit each) from the lifted entry; the offset follows the visual sample entry layout.
    head[24:28] = lifted[1][24:28]
    # Keep the first entry's child boxes except the setup data and the pixel shape (pasp), which are replaced.
    children = [(name, value) for name, value in library.atoms(first[1][PAYLOAD_HEAD:])
                if name not in CONFIG_BOXES and name != b'pasp']
    # The lifted entry's child boxes by type, from which setup data and pixel shape are taken.
    taken = dict(library.atoms(lifted[1][PAYLOAD_HEAD:]))
    # The new setup data boxes, in the order of CONFIG_BOXES.
    config = [(name, taken[name]) for name in CONFIG_BOXES if name in taken]
    # MPEG-2 in a MOV carries its setup data in the pictures, so it may have no box for it.
    # No setup box in the new entry while the first had one is an error.
    if not config and any(name in CONFIG_BOXES for name, _ in library.atoms(first[1][PAYLOAD_HEAD:])):
        # Plain-words error: without setup data the new shape could not be decoded.
        raise RuntimeError('The new picture shape has no setup data box.')
    # The setup data comes first, as FFmpeg writes it.
    # Order: setup data first, then the pixel shape if there is one, then the other children.
    boxes = config + ([(b'pasp', taken[b'pasp'])] if b'pasp' in taken else []) + children
    # Return the type and the new payload (head plus encoded child boxes).
    return first[0], bytes(head) + library.encode_boxes(boxes)


# Build new stbl children: a description list holding every entry, and chunks cut where the description changes.
# Inputs: the stbl children, the entries, the (sample number, description number) switches, the chunk offsets and sizes (sizes is not used). Output: the new list of boxes.
def _rebuilt(stbl, entries, switches, offsets, sizes):
    """The sample tables with every entry and the chunks cut where the description changes."""
    # The stbl children by type.
    tables = dict(stbl)
    # Old stsc rows: (first chunk, samples per chunk, description).
    old_runs = [struct.unpack_from('>III', tables[b'stsc'], 8 + 12 * number)
                for number in range(struct.unpack_from('>I', tables[b'stsc'], 4)[0])]
    # Number of chunks in the old table, from whichever offset box the file has.
    chunk_count = struct.unpack_from('>I', tables[b'co64' if b'co64' in tables else b'stco'], 4)[0]
    # Samples per chunk for each old chunk, and a running sample counter.
    chunk_sizes, sample = [], 0
    # For each chunk number, counted from 1 as the file numbers them.
    for number in range(1, chunk_count + 1):
        # find its samples per chunk from the old row that covers it.
        per_chunk = next(item for item in reversed(old_runs) if item[0] <= number)[1]
        # Keep the count for this chunk.
        chunk_sizes.append(per_chunk)
    # New offsets, new stsc rows and the last row's (count, entry) to merge equal neighbours.
    new_offsets, new_runs, last = [], [], None
    # The sample numbers where a new description begins.
    starts = [start for start, _ in switches]
    # Go through the old chunks in order; a chunk is split where the description changes.
    for per_chunk in chunk_sizes:
        # Remember the number of this chunk's first sample.
        group_start = sample
        # Until every sample of the chunk is placed.
        while sample < group_start + per_chunk:
            # find the description for this sample (bisect finds the last switch at or before it).
            entry = switches[bisect_right(starts, sample) - 1][1]
            # By default the piece runs to the end of the chunk.
            stop = group_start + per_chunk
            # If another description switch follows...
            if bisect_right(starts, sample) < len(starts):
                # cut this piece at that switch, so one piece never has two descriptions.
                stop = min(stop, starts[bisect_right(starts, sample)])
            # The piece starts where the sample was first in the old file.
            new_offsets.append(offsets[sample])
            # Add a new stsc row only when the (count, entry) differ from the last one.
            if last != (stop - sample, entry):
                # Rows are (first chunk number counted from 1, samples per chunk, description number).
                new_runs.append((len(new_offsets), stop - sample, entry))
                # Remember this row so an identical neighbour can be merged into it.
                last = (stop - sample, entry)
            # Move on to the next piece of the chunk.
            sample = stop
    # Use 64-bit chunk offsets (co64) when any offset needs more than 32 bits.
    wide = any(offset > 0xFFFFFFFF for offset in new_offsets)
    # New stsd: version/flags, entry count, then each entry as a box.
    stsd = struct.pack('>II', 0, len(entries)) + b''.join(library.box(*entry) for entry in entries)
    # New stsc: version/flags, row count, then each row as three 32-bit numbers.
    stsc = struct.pack('>II', 0, len(new_runs)) + b''.join(struct.pack('>III', *run) for run in new_runs)
    # New chunk offset table with 32 or 64-bit offsets.
    chunk = struct.pack('>II', 0, len(new_offsets)) + struct.pack(f'>{len(new_offsets)}{"Q" if wide else "I"}',
                                                                  *new_offsets)
    # The new list of stbl children.
    rebuilt = []
    # Go through the old children in their original order, so the other tables keep their position.
    for name, value in stbl:
        # Replace the description list (stsd).
        if name == b'stsd':
            # Use the newly built description list.
            value = stsd
        # Replace the samples-per-chunk table (stsc).
        elif name == b'stsc':
            # Use the newly built samples-per-chunk table.
            value = stsc
        # Replace the chunk offset table (stco or co64).
        elif name in (b'stco', b'co64'):
            # Use the type that fits the offsets: co64 if any is wide, else stco; the other boxes are unchanged.
            name, value = (b'co64' if wide else b'stco'), chunk
        # Keep the box, whether or not it was replaced.
        rebuilt.append((name, value))
    # Return the new stbl children.
    return rebuilt


# Write one sample description per shape into an MP4 or MOV file, in a private work folder.
# Inputs: the paths, the extension, the stream number, the runs, the sample numbers where runs start, a parent work folder. Output: the number of entries written. Raises like _write_entries.
def write_entries(ffmpeg, ffprobe, source, source_stream, path, extension, stream, runs, starts, work):
    """Give the video track of an MP4 or MOV one sample description for each shape (see _write_entries). The work files
    live in a folder of their own with a name made for this call, so that no output a user names can collide with
    them (R19-A M4)."""
    # Make a uniquely named folder so no user-named output can collide with the work files.
    scratch = tempfile.mkdtemp(prefix='.meedya-shape-work-', dir=work)
    # try/finally removes the folder whatever happens.
    try:
        # Do the real work with the private folder as its work folder.
        return _write_entries(ffmpeg, ffprobe, source, source_stream, path, extension, stream, runs, starts, scratch)
    # finally always runs, even when _write_entries raises.
    finally:
        # Delete the private folder and ignore errors so a clean-up problem cannot hide the real result.
        shutil.rmtree(scratch, ignore_errors=True)


# The real work. The samples are not touched, only the movie index changes; the new index is written to a work file and then put in place with os.replace, so a failure leaves the original file unchanged.
def _write_entries(ffmpeg, ffprobe, source, source_stream, path, extension, stream, runs, starts, work):
    """Give the video track of an MP4 or MOV one sample description for each shape, switching at the run starts.
    The samples are not touched. Raises, with the file left as it was, when anything does not match."""
    # Open the file read-only in binary mode to read its movie index.
    with open(path, 'rb') as file:
        # Read the movie index; the first two results are not needed here.
        _, _, movie = library.mp4_movie_index(file)
        # Find the moov box: its start offset and its total length (find_boxes yields kind, offset, length, header length).
        _, start, length, _ = next(item for item in library.find_boxes(file, 0, file.seek(0, 2)) if item[0] == b'moov')
    # Find the video track and its position among moov's children.
    position, track = _track_of(movie, stream)
    # Get the track's sample table children (the media box that _tables also returns is not needed here).
    stbl = _tables(track)[1]
    # Read the samples' places, sizes, descriptions and entries.
    offsets, sizes, described, entries = sample_table(stbl)
    # The file must have exactly one description used by every sample, otherwise it is already changed.
    if len(entries) != 1 or set(described) != {1}:
        # Plain-words error: a file that already has several descriptions is not changed again.
        raise RuntimeError('The video already has several sample descriptions.')
    # The codec of the first (and only) entry (see _entry_kind).
    codec_name = _entry_kind(entries[0])
    # Only the codecs in CODECS can have a description lifted.
    if codec_name not in CODECS:
        # Plain-words error naming what is not yet supported.
        raise RuntimeError('Picture shape changes are not written for this kind of video yet.')
    # Maps each shape already given an entry to its description number; the first shape is entry 1.
    # Runs of one shape with different setup data ('setup', where the caller gives it) get a description each.
    made = {(runs[0]['shape'], runs[0].get('setup')): 1}
    # The first entry the written file holds states ONE shape for the whole track (for example the shape a temporary MKV
    # declared, which may be the longest part and not the first). Make entry 1 carry the first run's own shape.
    first_entry = entries[0]
    # Only a mismatch is touched, so a file whose first entry is already right is written exactly as before.
    if entry_shape(first_entry) != runs[0]['shape'] and runs[0]['shape'][2] is not None:
        # Lift the first run's description from the source, like the later shapes.
        lifted_first = lift_entry(ffmpeg, ffprobe, runs[0].get('source', source), runs[0].get('stream', source_stream),
                                  codec_name, extension, runs[0], work)
        # Keep the written entry's other fields and swap in the first run's size, setup data and pixel shape.
        first_entry = compose_entry(entries[0], lifted_first)
    # The new entry list starts with the (possibly corrected) first entry as number 1.
    new_entries = [first_entry]
    # Go through the runs in time order.
    for number, run in enumerate(runs):
        # Skip a shape that already has an entry.
        if (run['shape'], run.get('setup')) in made:
            # Go on to the next run.
            continue
        # A join lifts each shape from the staged clip that has it (run['source'], run['stream']).
        lifted = lift_entry(ffmpeg, ffprobe, run.get('source', source), run.get('stream', source_stream), codec_name,
                            extension, run, work)
        # Make the new shape's entry from the first one and the lifted one.
        new_entries.append(compose_entry(first_entry, lifted))
        # Record the new entry's number, which is its 1-based position in the list.
        made[run['shape'], run.get('setup')] = len(new_entries)
    # For each run, the sample where it starts and the description to use.
    switches = [(starts[number], made[run['shape'], run.get('setup')]) for number, run in enumerate(runs)]
    # If the first run does not start at sample 0, add a switch at 0 for the first description.
    if switches[0][0] != 0:
        # Insert a switch at sample 0 so the first run's entry applies from the beginning.
        switches.insert(0, (0, 1))
    # Build the new sample tables from the entries and switches.
    rebuilt = _rebuilt(stbl, new_entries, switches, offsets, sizes)
    # The new list of the track's child boxes.
    new_track = []
    # Go through the old track children in order.
    for name, value in track:
        # Only the media box (mdia) changes; the other boxes are kept as they are.
        if name == b'mdia':
            # New children of minf, the media information box.
            minf = []
            # Go through mdia's children.
            for inner, content in library.atoms(value):
                # Only minf changes; other children are kept.
                if inner == b'minf':
                    # Rebuild minf's children, swapping in the new stbl.
                    content = library.encode_boxes([(key, library.encode_boxes(rebuilt) if key == b'stbl' else part)
                                                    for key, part in library.atoms(content)])
                # Keep the (possibly changed) child.
                minf.append((inner, content))
            # Encode the new minf list as the media box's payload.
            value = library.encode_boxes(minf)
        # Keep the (possibly changed) child of the track.
        new_track.append((name, value))
    # Copy of the list so the original is not changed.
    movie = list(movie)
    # Put the rebuilt track back in the movie list at the same position.
    movie[position] = (b'trak', library.encode_boxes(new_track))
    # Chunk offsets that point behind the movie index move with it, as in a join's edits.
    # Build the new moov: offsets after the old index are shifted by the size change.
    index = mp4_edits.new_index(movie, start + length, length)
    # The work file (name chosen to be private to this call).
    target = Path(work, '.meedya-shape-work' + extension)
    # Open the source for reading and the work file for exclusive writing ('xb' refuses an existing file). The handle is called `original` so it does not hide the `source` parameter.
    with open(path, 'rb') as original, open(target, 'xb') as output:
        # Bytes before the old movie index that are still to be copied.
        remaining = start
        # Copy until none remain.
        while remaining:
            # Read at most 8 MiB at a time (8 << 20 is 8 times 2 to the power 20) to keep memory use small.
            block = original.read(min(remaining, 8 << 20))
            # Write the block to the work file.
            output.write(block)
            # Reduce the remaining count by the amount read; a short read ends at end of file.
            remaining -= len(block)
        # Write the new movie index in place of the old one.
        output.write(index)
        # Skip the old movie index in the source.
        original.seek(start + length)
        # Copy everything after it (walrus operator assigns and tests in one step).
        while block := original.read(8 << 20):
            # Write each block of the rest of the file.
            output.write(block)
    # Read the work file back and check it against the plan before it replaces the original.
    check(target, stream, offsets, sizes, switches, len(new_entries), start + length, len(index) - length)
    # Swap it in; os.replace is atomic on the same volume.
    os.replace(target, path)
    # Return the number of sample descriptions the file now has.
    return len(new_entries)


# Map a sample entry's type to the ffprobe codec name. Input: (type, payload). Output: the name, or None for unknown types.
def _entry_kind(entry):
    # Table of sample-entry types: MPEG-2 (mp4v, m2v1), H.264 (avc1, avc3) and HEVC (hvc1, hev1); other types give None through .get.
    return {b'mp4v': 'mpeg2video', b'avc1': 'h264', b'avc3': 'h264', b'hvc1': 'hevc', b'hev1': 'hevc',
            b'm2v1': 'mpeg2video'}.get(entry[0])


# Re-read the written file and prove the plan was followed: same samples in the same places, each with the planned description. Raises RuntimeError when it does not match, which stops the swap.
def check(path, stream, offsets, sizes, switches, entry_count, moved_from, delta):
    """Read the written file back: the same samples in the same places, each described by the planned entry."""
    # Open the written file read-only in binary mode.
    with open(path, 'rb') as file:
        # Read the movie index of the written file.
        _, _, movie = library.mp4_movie_index(file)
    # Find the video track.
    _, track = _track_of(movie, stream)
    # Read the new tables: offsets, sizes, description numbers and entries.
    written, lengths, described, entries = sample_table(_tables(track)[1])
    # Offsets expected: those at or after the old index's end are shifted by delta.
    expected = [offset + delta if offset >= moved_from else offset for offset in offsets]
    # The sample numbers where each description begins.
    starts = [start for start, _ in switches]
    # The description each sample should have, from the planned switches.
    wanted = [switches[bisect_right(starts, number) - 1][1] for number in range(len(sizes))]
    # Compare offsets, sizes, descriptions and the entry count.
    if written != expected or lengths != sizes or described != wanted or len(entries) != entry_count:
        # Plain-words error; the original file is untouched because the swap has not happened yet.
        raise RuntimeError('The new sample descriptions do not describe the samples as planned, so the file was '
                           'not changed.')


# Hash every parameter set in the sample descriptions of a video track, so a check that reads only what FFmpeg shows can count the ones kept for other shapes.
# Inputs: file and stream number. Output: a set of SHA-256 hex strings. H.264 reads avcC, HEVC reads hvcC (the codec setup records of ISO/IEC 14496-15, no link listed).
def entry_sets(path, stream):
    """The hashes of every parameter set that the sample descriptions of a video track hold (H.264 and HEVC), so that a
    check which reads only what FFmpeg shows can count the ones kept for the other shapes."""
    # Imported here rather than at the top; reason not recorded (hashlib is in the standard library, so this only delays loading it).
    import hashlib
    # Open the file read-only in binary mode.
    with open(path, 'rb') as file:
        # Read the movie index.
        _, _, movie = library.mp4_movie_index(file)
    # Find the video track.
    _, track = _track_of(movie, stream)
    # The set of hashes found.
    found = set()
    # Walk the sample entries of the track (index [3] of the sample table).
    for _, payload in sample_table(_tables(track)[1])[3]:
        # The child boxes of the entry by type, for example avcC or hvcC.
        children = dict(library.atoms(payload[PAYLOAD_HEAD:]))
        # The parameter-set bytes found and a read position inside the record.
        units, at = [], 0
        # H.264: the setup record is the avcC box.
        if b'avcC' in children:
            # The avcC record bytes.
            box = children[b'avcC']
            # After 5 bytes of header comes the count of sequence parameter sets.
            at = 5
            # Read two lists in turn: sequence parameter sets, then picture parameter sets; the loop variable also tells which list it is.
            for which in range(2):
                # The first count is in the low 5 bits; the second is a full byte.
                count = box[at] & (0x1f if which == 0 else 0xff)
                # Step past the count byte.
                at += 1
                # Once for each parameter set in the list.
                for _unit in range(count):
                    # Each set is a 16-bit big-endian length followed by its bytes.
                    size = struct.unpack_from('>H', box, at)[0]
                    # Keep the set's bytes.
                    units.append(box[at + 2:at + 2 + size])
                    # Move past the length field and the set.
                    at += 2 + size
        # HEVC: the setup record is the hvcC box.
        elif b'hvcC' in children:
            # The hvcC record bytes.
            box = children[b'hvcC']
            # The arrays start at byte 23 of the record.
            at = 23
            # Byte 22 holds the number of arrays (video, sequence and picture parameter sets and so on).
            for _ in range(box[22]):
                # Each array has a 16-bit count after a 1-byte type.
                count = struct.unpack_from('>H', box, at + 1)[0]
                # Step past the array type byte and the 16-bit count.
                at += 3
                # Once for each parameter set in the array.
                for _unit in range(count):
                    # Each set is a 16-bit big-endian length followed by its bytes.
                    size = struct.unpack_from('>H', box, at)[0]
                    # Keep the set's bytes.
                    units.append(box[at + 2:at + 2 + size])
                    # Move past the length field and the set.
                    at += 2 + size
        # Add the SHA-256 of each set to the result (set comprehension).
        found |= {hashlib.sha256(unit).hexdigest() for unit in units}
    # Return the set of hashes.
    return found
