# Author standalone captions and edit positioned text and bitmap companions in staged files.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Reference: https://developer.apple.com/documentation/quicktime-file-format/track_reference_type_atom

# This module authors caption and subtitle tracks inside an already-written MP4/MOV file without re-encoding the video
# or audio.
# How it fits: the helper (src/engine/remux_helper.py) calls it when a job asks for CEA-608/708 closed captions, positioned
# timed text (tx3g), or LRC lyrics turned into subtitles. It never touches the picture or sound samples; it only appends
# caption sample data to the end of the file and writes a new movie index (moov box) that points at it.
# Main entry points: encode_srt (make temporary donor files with GStreamer), attach (copy donor caption tracks into the
# target and link them to the video tracks), position_timed_text (rewrite tx3g cues with per-cue positions), lrc_subrip
# (LRC lyrics to SubRip text), reframe_pgs (move PGS bitmap subtitles onto a cropped canvas), and cea_plan (decide which
# caption tracks are still needed; defined further down).
# MP4/QuickTime background: a file is a tree of "boxes" (also called atoms), each with a 4-byte size and a 4-byte type;
# see https://developer.apple.com/documentation/quicktime-file-format and the sample table at
# https://developer.apple.com/documentation/quicktime-file-format/sample_table_atom
# struct (https://docs.python.org/3/library/struct.html) is used throughout to read and write the big-endian numbers
# inside boxes.
"""Attach authored QuickTime caption samples without re-encoding the movie."""
# Fraction keeps frame rates and timescale ratios exact (24000/1001 is not a whole number, and a float would drift).
# The Fraction type does exact arithmetic.
from fractions import Fraction
# escape converts & < > in lyric text so it cannot be mistaken for SubRip markup.
from html import escape
# HTMLParser (standard library) is the base class of ReviewedCaption; it tolerates the loose i/b/u/font markup found in
# SubRip text.
from html.parser import HTMLParser
# groupby merges neighbouring equal values; used to turn per-character styles into style runs for the tx3g 'styl' box.
from itertools import groupby
# Path gives file reading and opening with less string handling than os.path.
from pathlib import Path
# re is used for the LRC timestamp patterns.
import re
# struct reads and writes the fixed-width big-endian fields of MP4 boxes.
import struct
# subprocess runs the GStreamer launcher (see encode_srt).
import subprocess

# language_tags is the project's own module for language codes; it is used by the CEA plan below to turn a language code
# into a tag.
import language_tags
# Box helpers shared with the metadata writer: atoms() splits a payload into (type, payload) child boxes, box() wraps
# one payload as a box, encode_boxes() joins children into bytes, find_boxes() walks boxes in a file region, and
# mp4_track_header() reads a track's ID and alternate group.
from library_metadata import atoms, box, encode_boxes, find_boxes, mp4_track_header


# ReviewedCaption: an HTML-style parser used for reviewed caption cue text.
# Input: the text of one cue, fed through HTMLParser.feed(), possibly containing <i>, <u>, <b> and <font color=...>
# tags.
# Output: self.lines, a list of lines, each a list of run dictionaries {'text', 'italic', 'underline', 'bold', 'color'},
# so a later step can apply the same styling to a caption or timed-text sample.
# No file, process or network side effects; only its own attributes change.
# Parse reviewed cue text into runs with the attributes needed by caption exports.
class ReviewedCaption(HTMLParser):
    # Initialize parser state before receiving events from the input document.
    # Called once when the parser object is made.
    def __init__(self):
        # HTMLParser sets up its own internal state first; skipping this would break feed().
        super().__init__()
        # stack holds the currently open styling tags, innermost last, each as (tag name, attribute dictionary).
        self.stack = []
        # lines starts with one empty line; a newline in the text starts the next list.
        self.lines = [[]]

    # Capture the start of a supported element and retain its attributes for subsequent text.
    # Called by HTMLParser for each opening tag; tag is lower-cased by the parser and attrs is a list of (name, value)
    # pairs.
    def handle_starttag(self, tag, attrs):
        # Only the four supported styling tags are tracked; any other tag is ignored and its text is kept as plain text.
        if tag in {'i', 'u', 'b', 'font'}:
            # Remember the tag together with its attributes (for example the colour of a font tag).
            self.stack.append((tag, dict(attrs)))

    # Close the active formatting context so it does not leak into the next text span.
    # Called for each closing tag. The stack is searched from the innermost end so that mis-nested markup closes the
    # nearest matching tag.
    def handle_endtag(self, tag):
        # Walk the stack indexes from the last one down to 0 (range with a negative step).
        for index in range(len(self.stack) - 1, -1, -1):
            # Stop at the first entry whose tag name matches the closing tag.
            if self.stack[index][0] == tag:
                # del removes just that entry; tags opened after it stay open (mis-nested markup is tolerated).
                del self.stack[index]
                # Only the closest match is closed, so a repeated tag keeps the outer one open.
                break

    # Append the decoded text using the formatting context active at this position.
    # Called with each run of plain text between tags (entities are already decoded because HTMLParser's default
    # convert_charrefs is on).
    def handle_data(self, data):
        # Split on newlines: index 0 continues the current line, later pieces start a new line.
        for index, text in enumerate(data.split('\n')):
            # A non-zero index means a newline was seen, so open a fresh line.
            if index:
                # Start the next (empty) line.
                self.lines.append([])
            # Skip empty pieces (for example when the text ends in a newline) so no empty runs are created.
            if text:
                # dict(stack) turns the (tag, attrs) pairs into a mapping from tag name to attributes; if a tag is open
                # twice the inner one wins.
                style = dict(self.stack)
                # Colour comes only from a font tag's color attribute; None when there is no font tag or no color
                # attribute.
                color = style.get('font', {}).get('color')
                # Add one run: the text with flags for each active style and the colour.
                self.lines[-1].append({'text': text, 'italic': 'i' in style, 'underline': 'u' in style,
                                       'bold': 'b' in style, 'color': color})


# lrc_subrip: convert an LRC lyrics file into SubRip (.srt) text that GStreamer's subparse can read.
# LRC lines look like "[01:23.45]words"; enhanced LRC adds per-word stamps like "<01:23.90>word"; "[offset:+500]" shifts
# all lines. The docstring below states the contract.
# Inputs: source (path of the .lrc file), limit_ms (media duration in milliseconds; no cue may end after it).
# Returns: the SubRip text as one string, ending with a newline.
# Raises: ValueError for word stamps that go backwards in a line, or when no lyric survives within the media duration.
# OSError/UnicodeDecodeError come from reading the file. No side effects (it only reads source).
# Word highlighting: for enhanced lines each time slice becomes its own cue with the sung word wrapped in <b>.
def lrc_subrip(source, limit_ms):
    """Render line cues and enhanced timestamps as individually styled SubRip cues."""
    # Regular expression text for a clock: minutes (any digits), seconds 00-59, and an optional fraction of 1 to 3
    # digits after '.' or ':'. The three groups are minutes, seconds and fraction.
    clock = r'(\d+):([0-5]\d)(?:[.:](\d{1,3}))?'
    # Line stamp pattern: a clock inside square brackets, as in "[01:23.45]".
    line_stamp = re.compile(r'\[' + clock + r'\]')
    # Word stamp pattern: a clock inside angle brackets, as in "<01:23.90>" (enhanced LRC).
    word_stamp = re.compile('<' + clock + '>')
    # offset is the LRC [offset:] tag in milliseconds; it stays 0 when the file has none.
    offset = 0
    # lines maps each start time (ms) to a list of lyric versions; each version is a list of (relative time, word)
    # pairs.
    lines = {}

    # Convert the captured timestamp components into a uniform millisecond clock.
    def milliseconds(match):
        # The three captured parts: minutes, seconds and the decimal fraction.
        minutes, seconds, fraction = match.groups()
        # Total milliseconds: whole seconds times 1000 plus the fraction padded to three digits.
        return (int(minutes) * 60 + int(seconds)) * 1000 + int((fraction or '').ljust(3, '0'))

    # Read the whole file: utf-8-sig drops a byte-order mark if present; splitlines() accepts any newline style;
    # enumerate(..., 1) numbers lines from 1 for error messages.
    for number, line in enumerate(Path(source).read_text(encoding='utf-8-sig').splitlines(), 1):
        # Trim spaces around the line.
        line = line.strip()
        # Match a whole-line offset tag such as "[offset:+250]" (re.fullmatch must match the entire line; re.I ignores
        # case).
        delay = re.fullmatch(r'\[offset:\s*([+-]?\d+)\]', line, re.I)
        # A match means this line is the offset tag and not a lyric.
        if delay:
            # Positive LRC offsets bring lyrics forward, matching FFmpeg's LRC demuxer.
            # Keep the offset as an integer number of milliseconds (delay[1] is group 1, the signed number).
            offset = int(delay[1])
            # Nothing else to do for an offset line.
            continue
        # starts collects every leading [mm:ss.xx] stamp, because LRC allows several stamps on one line for a repeated
        # lyric.
        starts = []
        # Walrus operator (:=) assigns and tests in one step: keep taking stamps from the front of the line while one
        # matches.
        while stamp := line_stamp.match(line):
            # Store the stamp as milliseconds.
            starts.append(milliseconds(stamp))
            # Drop the matched stamp (and spaces after it) from the front of the line.
            line = line[stamp.end():].lstrip()
        # No leading stamp: this line is a comment or a tag such as [ar:...], not a lyric.
        if not starts:
            # Skip it.
            continue
        # Find all inline word stamps (enhanced LRC) in the remaining text.
        stamps = list(word_stamp.finditer(line))
        # words list: the first entry (relative time 0) is the text before the first word stamp, or the whole line when
        # there are no word stamps.
        words = [(0, line[:stamps[0].start()] if stamps else line)]
        # Walk each word stamp with its position.
        for index, stamp in enumerate(stamps):
            # The word text runs from the end of this stamp to the start of the next stamp (or to the end of the line
            # for the last one).
            tail_end = stamps[index + 1].start() if index + 1 < len(stamps) else len(line)
            # Store (stamp time minus the line's first start, word text) so the times are relative to the line start.
            words.append((milliseconds(stamp) - starts[0], line[stamp.end():tail_end]))
        # Compare each entry with the next (zip of the list with itself shifted by one): a later word with an earlier
        # time is invalid.
        if any(left[0] > right[0] for left, right in zip(words, words[1:])):
            # Name the line number so the owner can find the bad line.
            raise ValueError(f'LRC line {number} has out-of-order word timestamps.')
        # The same lyric may appear at several start times.
        for start in starts:
            # setdefault returns the existing list for that time or stores and returns a new empty one.
            entries = lines.setdefault(start, [])
            # Do not add the same words twice at the same time.
            if words not in entries:
                # Add this lyric version at this time.
                entries.append(words)

    # timestamp(value): format milliseconds as the SubRip clock "HH:MM:SS,mmm" (SubRip uses a comma before the
    # milliseconds).
    # Normalize timestamp values for this pass so arithmetic uses consistent units.
    def timestamp(value):
        # divmod gives (quotient, remainder): split milliseconds into seconds and milliseconds.
        seconds, millis = divmod(value, 1000)
        # Split seconds into minutes and seconds.
        minutes, seconds = divmod(seconds, 60)
        # Split minutes into hours and minutes.
        hours, minutes = divmod(minutes, 60)
        # Zero-padded fields: :02 is two digits, :03 is three digits.
        return f'{hours:02}:{minutes:02}:{seconds:02},{millis:03}'

    # cues collects finished SubRip cue texts.
    cues = []
    # Process lyric times in order (the dictionary keys sorted).
    times = sorted(lines)
    # index is needed to look at the next time.
    for index, time in enumerate(times):
        # Apply the file offset: a positive offset makes a lyric appear earlier. The value can be negative.
        start = time - offset
        # A cue ends at the next lyric's start (or 3 seconds after its own start for the last one), but never after the
        # media duration.
        end = min(limit_ms, times[index + 1] - offset if index + 1 < len(times) else start + 3000)
        # Drop a cue that would end before it starts or entirely before time 0 (a large positive offset) or past the
        # media end.
        if end <= max(0, start):
            # Skip it.
            continue
        # Keep only versions that contain at least one non-blank word.
        entries = [words for words in lines[time] if any(word.strip() for _, word in words)]
        # Nothing visible at this time.
        if not entries:
            # Skip it.
            continue
        # changes lists the moments where the visible text can change: the cue start (never below 0), the cue end, and
        # every word stamp strictly inside the cue. A set removes duplicates and sorted() orders them.
        changes = sorted({max(0, start), end} | {start + stamp for words in entries for stamp, _ in words
                                                  if max(0, start) < start + stamp < end})
        # Each consecutive pair of change times is one time slice, which becomes one SubRip cue.
        for left, right in zip(changes, changes[1:]):
            # rendered holds one text line per lyric version that is active together at this time.
            rendered = []
            # Handle each version in turn.
            for words in entries:
                # Only enhanced lyrics (more than one entry, meaning at least one word stamp) get word highlighting.
                enhanced = len(words) > 1
                # active is the index of the last word whose start time is at or before this slice start, so it is the
                # word being sung.
                active = max(i for i, (stamp, _) in enumerate(words) if start + stamp <= left)
                # text collects the escaped words of this line.
                text = []
                # Walk every word with its index.
                for i, (_, word) in enumerate(words):
                    # Escape & < > so the text cannot inject markup (quote=False leaves quote marks alone).
                    word = escape(word, quote=False)
                    # Bold the sung word only, and only if it has visible text.
                    if enhanced and active == i and word.strip():
                        # Count leading spaces so the bold tags go around the letters, not the spaces.
                        leading = len(word) - len(word.lstrip())
                        # Length of the text without trailing spaces, i.e. where the letters end.
                        trailing = len(word.rstrip())
                        # Rebuild the word with <b> and </b> placed around the letters.
                        word = word[:leading] + '<b>' + word[leading:trailing] + '</b>' + word[trailing:]
                    # Keep the (possibly bolded) word.
                    text.append(word)
                # Join the words and trim the ends so each lyric is one clean line.
                rendered.append(''.join(text).strip())
            # Build one SubRip cue: sequence number, "start --> end" time line, then the lyric lines.
            cues.append(f'{len(cues) + 1}\n{timestamp(left)} --> {timestamp(right)}\n' + '\n'.join(rendered))
    # No lyric survived the duration limit.
    if not cues:
        # Tell the user instead of producing an empty subtitle file.
        raise ValueError('The LRC file has no lyric cues within the media duration.')
    # SubRip cues are separated by one blank line; end the file with a newline.
    return '\n\n'.join(cues) + '\n'


# reframe_pgs: generator that rewrites a PGS (Blu-ray Presentation Graphic Stream, .sup) subtitle stream so it fits a
# cropped video.
# Why: when black bars are cropped from the video, bitmap subtitles must keep the same pictures but move onto the
# smaller canvas.
# Input: source (path of a .sup file), crop = (left, top, right, bottom) pixels removed. remux_helper.py also calls it
# with negative amounts to undo an earlier crop, which makes the canvas larger.
# Yields (segment header bytes, new payload bytearray) for every segment of each display set, translated; the caller
# writes them out. Bitmaps themselves are never changed.
# Raises ValueError for a bad or truncated file or when a bitmap or window would cross a cropped edge. Because it is a
# generator, errors appear while the caller iterates, not when it is called.
# Format: each segment has a 13-byte header ('PG', 4-byte PTS, 4-byte DTS, 1-byte type, 2-byte size). Types used here:
# 0x16 presentation composition, 0x17 window definition, 0x15 object (bitmap) definition, 0x80 end of display set.
def reframe_pgs(source, crop):
    """Yield SUP display sets translated to a different canvas without changing their images."""
    # Unpack the four crop amounts.
    left, top, right, bottom = crop
    # objects remembers each bitmap's (width, height) by object ID, because a later composition only refers to a bitmap
    # by ID.
    objects = {}
    # Open the file read-only in binary mode; with-statement closes it even if an error is raised.
    with Path(source).open('rb') as file:
        # display collects the segments of the display set being read.
        display = []
        # Becomes True once one complete display set has been seen.
        saw_display = False
        # Read 13-byte headers until the file ends (walrus: an empty read is falsy and ends the loop).
        while header := file.read(13):
            # A short header or a missing 'PG' signature means this is not a valid PGS stream.
            if len(header) != 13 or header[:2] != b'PG':
                # Refuse the file.
                raise ValueError('Invalid PGS segment header.')
            # Bytes 11 and 12 of the header hold the payload size, big-endian.
            size = int.from_bytes(header[11:], 'big')
            # Read the payload.
            data = file.read(size)
            # Fewer bytes than the header promised: the file was cut off.
            if len(data) != size:
                # Refuse the file.
                raise ValueError('Truncated PGS segment.')
            # Byte 10 of the header is the segment type.
            kind = header[10]
            # Keep the whole segment until the display set ends, so it can be checked and rewritten as a unit.
            display.append((header, data))
            # Anything other than the end-of-display-set segment (0x80) means keep reading.
            if kind != 0x80:
                # Read the next segment.
                continue
            # Gather the composition segments (0x16) of this display set.
            compositions = [data for header, data in display if header[10] == 0x16]
            # There must be exactly one composition, at least 11 bytes long (the fixed part).
            if len(compositions) != 1 or len(compositions[0]) < 11:
                # Refuse a malformed display set.
                raise ValueError('Expected one composition per PGS display set.')
            # Use the single composition.
            composition = compositions[0]
            # Byte 7 of the composition is its state; 0x80 marks the start of a new epoch, when old bitmaps are no
            # longer valid.
            if composition[7] & 0x80:
                # Forget all remembered bitmap sizes.
                objects.clear()
            # struct.unpack_from with '>HH' reads the video width and height (two big-endian 16-bit numbers) from the
            # start of the composition.
            width, height = struct.unpack_from('>HH', composition)
            # The new canvas size is the old size minus the cropped margins.
            width, height = width - left - right, height - top - bottom
            # PGS stores sizes in 16 bits, so the new canvas must be 1 to 65535 in each direction.
            if not (0 < width <= 65535 and 0 < height <= 65535):
                # Refuse a crop that leaves nothing or too much.
                raise ValueError('The crop leaves no valid PGS canvas.')
            # Collect the sizes of any bitmaps defined in this display set.
            for segment, object_data in display:
                # Type 0x15 (object definition) whose sequence flag, byte 3, has bit 0x80 set means this segment starts
                # the bitmap; its width and height are only present in that first fragment.
                if segment[10] == 0x15 and len(object_data) >= 4 and object_data[3] & 0x80:
                    # The size fields end at byte 11, so a shorter payload is truncated.
                    if len(object_data) < 11:
                        # Refuse the file.
                        raise ValueError('Truncated PGS bitmap dimensions.')
                    # Object ID is the first two bytes (the trailing comma unpacks the one-item tuple).
                    object_id, = struct.unpack_from('>H', object_data)
                    # Width and height of the bitmap sit at byte 7.
                    objects[object_id] = struct.unpack_from('>HH', object_data, 7)

            # Translate the bitmap position and reject any rectangle that crosses the new canvas.
            # translate: move a rectangle's top-left corner left and up by the crop amounts, and check the whole
            # rectangle still lies inside the new canvas. Inputs: x, y, w, h in original canvas pixels. Returns the new
            # (x, y). Raises ValueError if the rectangle crosses a cropped edge. It is defined inside the loop so it
            # sees the current width and height.
            def translate(x, y, w, h):
                # Shift the position by the cropped left and top margins.
                x, y = x - left, y - top
                # Chained comparison: the rectangle must start at or after 0 and end at or before the new width and
                # height.
                if not (0 <= x < x + w <= width and 0 <= y < y + h <= height):
                    # Refuse the crop rather than cut a bitmap in half.
                    raise ValueError('A PGS bitmap or window overlaps a cropped edge.')
                # Return the shifted corner.
                return x, y

            # Rewrite each segment of this display set.
            for segment, data in display:
                # Work on a mutable copy so numbers can be changed in place.
                modified = bytearray(data)
                # A composition segment: write the new canvas size and move every object position.
                if segment[10] == 0x16:
                    # pack_into writes the new width and height at the start of the segment (big-endian 16-bit each).
                    struct.pack_into('>HH', modified, 0, width, height)
                    # Composition objects start at byte 11.
                    offset = 11
                    # Byte 10 of the composition holds how many composition objects follow.
                    for _ in range(data[10]):
                        # Each object needs at least 8 bytes.
                        if offset + 8 > len(data):
                            # Refuse a truncated composition.
                            raise ValueError('Truncated PGS composition object.')
                        # Read object ID, window ID, flags and x, y position (format: 16-bit, byte, byte, 16-bit,
                        # 16-bit).
                        object_id, _, flags, x, y = struct.unpack_from('>HBBHH', data, offset)
                        # The bitmap's size must have been seen earlier in this epoch.
                        if object_id not in objects:
                            # Refuse a composition that shows a bitmap that was never defined.
                            raise ValueError('A PGS composition refers to an unavailable bitmap.')
                        # Start with the bitmap's full size.
                        w, h = objects[object_id]
                        # extra counts the optional crop fields (0 or 8 bytes) that follow the object.
                        extra = 0
                        # Flag 0x80 means the object carries a crop rectangle (an extra x, y, width, height).
                        if flags & 0x80:
                            # The crop rectangle needs 8 more bytes after the 8 fixed ones.
                            if offset + 16 > len(data):
                                # Refuse a truncated composition.
                                raise ValueError('Truncated PGS bitmap crop.')
                            # Read the crop rectangle (four 16-bit numbers).
                            crop_x, crop_y, crop_w, crop_h = struct.unpack_from('>HHHH', data, offset + 8)
                            # The crop rectangle must be non-empty and lie inside the bitmap.
                            if not (0 < crop_w <= w - crop_x and 0 < crop_h <= h - crop_y):
                                # Refuse an invalid crop.
                                raise ValueError('Invalid PGS bitmap crop.')
                            # Only the cropped part is shown, so that is the size to check against the canvas.
                            w, h = crop_w, crop_h
                            # Remember that this object takes 8 more bytes.
                            extra = 8
                        # Write the new x, y at bytes 4 to 7 of the object ('*' passes the two returned numbers as
                        # separate arguments).
                        struct.pack_into('>HH', modified, offset + 4, *translate(x, y, w, h))
                        # Move to the next composition object.
                        offset += 8 + extra
                    # All bytes must be used by the objects, otherwise the segment has unexpected extra data.
                    if offset != len(data):
                        # Refuse unexpected data.
                        raise ValueError('Unexpected data in a PGS composition.')
                # Type 0x17: the window definition list (rectangles on screen where subtitles can appear).
                elif segment[10] == 0x17:
                    # Payload is one count byte plus nine bytes for each window; anything else is invalid.
                    if not data or len(data) != 1 + 9 * data[0]:
                        # Refuse an invalid list.
                        raise ValueError('Invalid PGS window list.')
                    # Windows start at byte 1; step 2 skips the count and window ID, and each entry is nine bytes.
                    for offset in range(2, len(data), 9):
                        # Read the window's x, y, width and height (four 16-bit numbers).
                        x, y, w, h = struct.unpack_from('>HHHH', data, offset)
                        # Write the shifted window position back.
                        struct.pack_into('>HH', modified, offset, *translate(x, y, w, h))
                # Give the caller the segment's original header and its new payload.
                yield segment, modified
            # Start collecting the next display set.
            display.clear()
            # Mark that at least one display set was read.
            saw_display = True
        # No display set at all and no stray segments: the file is empty or has no valid content.
        if not saw_display and not display:
            # Tell the user the stream has nothing to convert.
            raise ValueError('The PGS stream contains no display sets.')
        # Segments are left over after the last end segment.
        if display:
            # Refuse a stream that was cut off before its end segment.
            raise ValueError('A PGS display set is missing its end segment.')


# GStreamer reads a backslash in a file location as an escape, so such a path would be cut short and the tool's own
# message would be shown. Say it plainly first (R9).
# refuse_backslash(*paths): raise ValueError if any of the given paths contains a backslash. Inputs: any number of
# path-like values. No side effects.
def refuse_backslash(*paths):
    # str(path) allows Path objects as well as strings; any() stops at the first match.
    if any('\\' in str(path) for path in paths):
        # Tell the user plainly why the file cannot be used.
        raise ValueError('A file name with a backslash cannot be used for caption conversion.')


# CEA_FRAME_RATES: the frame rates a CEA caption stream can carry, as exact fractions.
CEA_FRAME_RATES = tuple(Fraction(rate) for rate in ('24000/1001', '24', '25', '30000/1001', '30',
                                                    '50', '60000/1001', '60'))


# cea_frame_rate: choose the frame rate to encode CEA captions at. A copy made from a Matroska file often has its
# timestamps rounded to whole milliseconds, so FFmpeg's "real frame rate" guess for it can be wrong (100/1 for a 25 fps
# film) while the average is a little off (24.85). Inputs: candidates, Fraction values in order of trust (real frame rate,
# average frame rate, source frame rate). Returns the first candidate that is exactly a CEA rate; otherwise the only CEA
# rate within 1 per cent of a candidate; otherwise None. No side effects.
def cea_frame_rate(*candidates):
    # Keep usable positive values only.
    values = [value for value in candidates if value and value > 0]
    # An exact match wins.
    for value in values:
        if value in CEA_FRAME_RATES:
            return value
    # Otherwise the nearest supported rate to a candidate, if it is close enough to be the same rate.
    for value in values:
        close = [rate for rate in CEA_FRAME_RATES if abs(rate - value) / rate <= Fraction(1, 100)]
        # Exactly one rate in reach: that is it. Two (24 and 23.976, 30 and 29.97, 60 and 59.94 are 0.1% apart) cannot be told
        # apart from an average, so no guess is made and the caller reports the rate as unsupported.
        if len(close) == 1:
            return close[0]
    # Nothing is close.
    return None


# encode_srt: run GStreamer to turn a subtitle file (SubRip or anything its subparse element reads, such as the SubRip
# produced by lrc_subrip) into temporary CEA-708 and/or CEA-608 caption tracks inside small QuickTime donor files.
# Inputs: launcher (path of the gst-launch tool), source (subtitle file), folder (Path of a scratch folder), frame_rate
# (Fraction of the video), formats (which of 708 and 608 to make).
# Returns the list of donor .mov files created (cea-708.mov, cea-608.mov). attach() later copies their caption tracks
# into the real file.
# Raises ValueError for a backslash in a path or a frame rate CEA cannot carry, and RuntimeError when GStreamer fails or
# writes no file. Side effects: runs a subprocess (timeout 600 s) and writes files in folder.
# Build temporary CEA donor tracks with the GStreamer pipeline for the selected formats.
def encode_srt(launcher, source, folder, frame_rate, formats=(708, 608)):
    # Refuse paths GStreamer would misread.
    refuse_backslash(source, folder)
    # The frame rates the caption encoders accept, held as exact fractions so 30000/1001 compares equal to
    # Fraction('30000/1001').
    supported = {Fraction(rate) for rate in ('24000/1001', '24', '25', '30000/1001', '30',
                                              '50', '60000/1001', '60')}
    # A frame rate outside that list cannot be written into a CEA caption stream.
    if frame_rate not in supported:
        # Say so, naming what is wrong.
        raise ValueError('The source video frame rate is unsupported for CEA encoding.')
    # GStreamer caps text for the frame rate, for example "(fraction)30000/1001".
    rate = f'(fraction){frame_rate.numerator}/{frame_rate.denominator}'
    # outputs collects the donor files made.
    outputs = []
    # Each CEA flavour has its own GStreamer caps format names: raw is the plain byte format, encoded is the transport
    # form stored in the movie (CDP packets for 708, S334-1A for 608).
    for kind, raw, encoded in ((708, 'cc_data', 'cdp'), (608, 'raw', 's334-1a')):
        # Skip a format that was not asked for.
        if kind not in formats:
            # Move to the next format.
            continue
        # Each donor is a QuickTime file named after its format.
        output = folder / f'cea-{kind}.mov'
        # qtmux needs a reference video track. Only the caption track is attached.
        command = [str(launcher), '-q', 'qtmux', 'name=m', 'movie-timescale=48000',
                   # Argument list (no shell involved, so no quoting problems): qtmux joins the pieces into a movie with
                   # a 48000 movie timescale and 90000 track timescale; filesink writes the file.
                   'trak-timescale=90000', '!', 'filesink', f'location={output}',
                   # A one-frame black test video feeds the muxer, because qtmux wants a video track as a timing
                   # reference.
                   'videotestsrc', 'num-buffers=1', 'pattern=black', '!',
                   # Give the black frame a small size and the real frame rate, then compress it with jpegenc.
                   f'video/x-raw,width=64,height=64,framerate={rate}', '!', 'jpegenc',
                   # Read the subtitle file with subparse, which turns it into timed text buffers.
                   '!', 'm.video_0', 'filesrc', f'location={source}', '!', 'subparse', '!',
                   # tttocea708 or tttocea608 converts the text to caption data; mode=pop-on shows each cue as a
                   # complete block (rather than rolling text).
                   f'tttocea{kind}', 'mode=pop-on']
        # Choose the options for 708 or 608.
        if kind == 708:
            # 708 options: use service number 1 and carry 608-compatibility data on channel 1.
            command.extend(('service-number=1', 'cea608-channel=1'))
        else:
            # 608 option: start captions on row 13 (near the bottom of the screen).
            command.append('origin-row=13')
        # Pipeline tail: declare the raw caption format, convert it to the stored format with ccconverter, and attach it
        # to the muxer's caption pad.
        command.extend(('!', f'closedcaption/x-cea-{kind},format={raw},framerate={rate}',
                        '!', 'ccconverter', '!',
                        f'closedcaption/x-cea-{kind},format={encoded},framerate={rate}',
                        '!', 'm.caption_0'))
        # Run GStreamer and wait: capture_output keeps its messages, text=True makes them strings, timeout stops a hung
        # run after ten minutes (raises subprocess.TimeoutExpired).
        result = subprocess.run(command, capture_output=True, text=True, timeout=600)
        # Fail when the tool returned a non-zero code or did not write the expected file.
        if result.returncode or not output.is_file():
            # Include GStreamer's own error text to help diagnose.
            raise RuntimeError(f'CEA-{kind} encoding failed. {result.stderr.strip()}')
        # Record the successful donor.
        outputs.append(output)
    # Hand back all donors.
    return outputs


# Read the unfragmented movie index and locate the donor media boxes.
# movie_index(file): read where the movie index sits in an open MP4/MOV file and what it holds. Input: an open binary
# file object. Returns (offset of the 'moov' box, list of the moov's child boxes as (type, payload), list of 'mdat'
# media data boxes). Raises ValueError if there is not exactly one moov or the file is fragmented (has 'moof' boxes).
# Moves the file position.
def movie_index(file):
    # file.seek(0, 2) moves to the end and returns the file size, so find_boxes walks every top-level box from 0 to the
    # end.
    boxes = list(find_boxes(file, 0, file.seek(0, 2)))
    # Pick out the movie ('moov') boxes.
    movies = [entry for entry in boxes if entry[0] == b'moov']
    # Attaching captions needs one index and no fragments (a fragmented file spreads its index over many 'moof' boxes).
    if len(movies) != 1 or any(entry[0] == b'moof' for entry in boxes):
        # Refuse anything else.
        raise ValueError('Caption attachment requires a nonfragmented movie with one index.')
    # Take the offset, size and header length of the single moov entry.
    _, offset, size, header = movies[0]
    # Skip the box header to the payload.
    file.seek(offset + header)
    # Return the moov offset, its children split into (type, payload) pairs, and the media data boxes.
    return offset, list(atoms(file.read(size - header))), [entry for entry in boxes if entry[0] == b'mdat']


# Read the movie clock from the appropriate version of the header.
# scale(header): return the movie timescale (units per second) from an 'mvhd' box payload. Version 0 stores it at byte
# 12, version 1 (64-bit times) at byte 20. Raises ValueError for another version.
def scale(header):
    # Byte 0 of the payload is the version.
    if header[0] not in (0, 1):
        # Refuse an unknown version.
        raise ValueError('Unsupported movie header version.')
    # Read a big-endian 32-bit number at the version's position.
    return struct.unpack_from('>I', header, 20 if header[0] == 1 else 12)[0]


# Return the ordered caption track IDs referenced by each video track.
# linked_captions(movie): map each track ID to the caption track IDs it links to. Input: the children of a 'moov' box.
# Returns a dictionary {track ID: [caption track IDs in order]}. It reads the track reference box 'tref' of type 'clcp'
# (closed caption link; see https://developer.apple.com/documentation/quicktime-file-format/track_reference_type_atom).
# No side effects.
def linked_captions(movie):
    # The result stays empty for tracks with no links.
    result = {}
    # Look at each child of the movie box.
    for kind, payload in movie:
        # Only 'trak' boxes are tracks.
        if kind != b'trak':
            # Skip other boxes (mvhd, udta and so on).
            continue
        # Split the track into its child boxes.
        track = list(atoms(payload))
        # The track's own ID (the alternate group is ignored here).
        track_id, _ = mp4_track_header(track)
        # Get the 'clcp' reference payload from the track reference ('tref') box; b'' when absent.
        refs = dict(atoms(dict(track).get(b'tref', b''))).get(b'clcp', b'')
        # Only keep tracks that actually link captions.
        if refs:
            # iter_unpack reads the payload as a series of big-endian 32-bit track IDs.
            result[track_id] = [value for value, in struct.iter_unpack('>I', refs)]
    # Return the track IDs of each reference.
    return result


# Convert edit durations between movie clocks without rewriting media timestamps.
# rescale_edits(payload, ratio): change the durations in a track's edit box ('edts') from the donor movie's clock to the
# target movie's clock. Inputs: the edts payload and ratio (Fraction target timescale / donor timescale). Returns the
# new edts payload. Media times are left alone because they are in the track's own media clock. Raises ValueError for a
# bad edit list. See https://developer.apple.com/documentation/quicktime-file-format/edit_list_atom
def rescale_edits(payload, ratio):
    # Split into child boxes.
    parts = list(atoms(payload))
    # Walk the parts with their position.
    for index, (key, data) in enumerate(parts):
        # Only edit list ('elst') boxes need changing.
        if key != b'elst':
            # Leave other children as they are.
            continue
        # An 'elst' payload needs at least 8 bytes (version, flags, entry count) and version 0 or 1.
        if len(data) < 8 or data[0] not in (0, 1):
            # Refuse an unreadable edit list.
            raise ValueError('Invalid caption edit list header.')
        # Version 1 stores 64-bit durations.
        wide = data[0] == 1
        # Entry layout: duration, media time (signed) and media rate (4 bytes), in 32-bit or 64-bit form.
        layout = '>Qq4s' if wide else '>Ii4s'
        # Entry count is at bytes 4 to 7.
        count, = struct.unpack_from('>I', data, 4)
        # The data length must match exactly the entry count times the entry size.
        if len(data) != 8 + count * struct.calcsize(layout):
            # Refuse a list whose length disagrees with its count.
            raise ValueError('Invalid caption edit list.')
        # Scale every duration to the target clock and round to a whole number.
        edits = [(round(duration * ratio), media_time, rate)
                 for duration, media_time, rate in struct.iter_unpack(layout, data[8:])]
        # If any new duration no longer fits in 32 bits, switch to the 64-bit layout.
        wide = wide or any(duration > 0xffffffff for duration, _, _ in edits)
        # Choose the layout again after the possible switch.
        layout = '>Qq4s' if wide else '>Ii4s'
        # Replace the box: new version byte, the old flags and entry count bytes (data[1:8]), then the rewritten
        # entries.
        parts[index] = key, bytes([int(wide)]) + data[1:8] + b''.join(
            struct.pack(layout, *edit) for edit in edits)
    # Join the children back into a payload.
    return encode_boxes(parts)


# Update caption chunk addresses while preserving the rest of the sample table.
# relocate_chunks(payload, path, positions): rewrite the chunk offset table of a donor caption track so it points at
# where the samples were copied in the target file. Inputs: payload of a box; path, a tuple of sets of box types to
# descend through (for example minf, then stbl, then stco or co64); positions, a dictionary {old file offset: new file
# offset}. Returns the new payload. The result always uses 'co64' (64-bit offsets) so large files work. Raises
# ValueError for an unmatched, duplicated or inconsistent table, or an offset not in positions.
def relocate_chunks(payload, path, positions):
    # Split the payload into child boxes.
    children = list(atoms(payload))
    # Records that exactly one matching child has been seen.
    matched = False
    # Look at each child.
    for index, (kind, data) in enumerate(children):
        # Only follow the boxes the path names at this level.
        if kind not in path[0]:
            # Leave other boxes alone.
            continue
        # A second matching box would make the table ambiguous.
        if matched:
            # Refuse the track.
            raise ValueError('Ambiguous caption chunk table.')
        # Remember this level was found.
        matched = True
        # More levels remain: recurse into this child.
        if len(path) > 1:
            # Replace the child with the rewritten one.
            children[index] = kind, relocate_chunks(data, path[1:], positions)
            # Done with this child.
            continue
        # At the last level read the offsets (8 bytes each in 'co64', 4 bytes in 'stco'), skipping the 8-byte
        # version/count header.
        entries = list(struct.iter_unpack('>Q' if kind == b'co64' else '>I', data[8:]))
        # The stored count must match what was read, and an empty table is invalid.
        if int.from_bytes(data[4:8], 'big') != len(entries) or not entries:
            # Refuse a table that is inconsistent.
            raise ValueError('Invalid caption chunk table.')
        # Every old offset must have been copied (be a key of positions).
        if any(offset not in positions for offset, in entries):
            # Refuse a track pointing at data outside what was copied.
            raise ValueError('Caption chunks must refer to the supplied file.')
        # Write a 'co64' box: the original version and count bytes plus every new offset as 64 bits.
        children[index] = b'co64', data[:8] + b''.join(
            struct.pack('>Q', positions[offset]) for offset, in entries)
    # The path was never found.
    if not matched:
        # Refuse the track.
        raise ValueError('Missing caption chunk table.')
    # Join the children back into a payload.
    return encode_boxes(children)


# Assign a destination track ID, alternate group and language to the donor header.
# author_track(track, new_id, ratio, positions, language, group, preserve=False): turn a donor caption track into a
# track that can be added to the target movie. Inputs: track, the donor 'trak' payload; new_id, the track ID to give it;
# ratio, Fraction target-timescale / donor-timescale; positions, {old chunk offset: new offset} from the copy; language,
# an ISO 639-2/T code such as 'eng' or '' to keep the donor's; group, the alternate group number (tracks in one group
# are alternatives of each other, so a player shows only one); preserve, keep the track enabled. Returns the new 'trak'
# payload as bytes. Raises ValueError for an unknown header version or a track that references other tracks. No file
# side effects.
def author_track(track, new_id, ratio, positions, language, group, preserve=False):
    # Child boxes are collected here in their original order.
    updated = []
    # Walk each child box of the track.
    for key, data in atoms(track):
        # The track header ('tkhd') holds the ID, duration, group and flags.
        if key == b'tkhd':
            # Copy it into a mutable bytearray.
            header = bytearray(data)
            # Track enabled only on user selection, rather than at movie startup.
            # Unless the caller wants to keep the donor's setting, clear the enabled bit.
            if not preserve:
                # Bit 0 of the flags (byte 3 of the box) is 'track enabled'; &= ~1 clears it so players start with
                # captions off.
                header[3] &= ~1
            # Header version 0 uses 32-bit times, version 1 uses 64-bit times.
            if header[0] not in (0, 1):
                # Refuse an unknown version.
                raise ValueError('Unsupported caption track header version.')
            # True for a version 1 (64-bit) header.
            wide = header[0] == 1
            # Where the 'duration' field sits (byte 28 in version 1, byte 20 in version 0) and how to read it ('>Q' is a
            # big-endian 64-bit number, '>I' 32-bit).
            offset, fmt = (28, '>Q') if wide else (20, '>I')
            # Read the donor duration, in the donor movie's clock.
            duration, = struct.unpack_from(fmt, header, offset)
            # An all-ones value means the duration is unknown, and must not be scaled.
            unknown = duration == ((1 << (64 if wide else 32)) - 1)
            # A known duration is converted to the target movie's clock.
            if not unknown:
                # Round to a whole number of time units.
                duration = round(duration * ratio)
            # A version 0 header cannot hold a duration that needs 32 bits or more, so upgrade it to version 1.
            if not wide and duration >= 0xffffffff and not unknown:
                # Read the creation and modification times (two 32-bit numbers at byte 4).
                created, modified = struct.unpack_from('>II', header, 4)
                # Build a version 1 header: version byte 1, the old flags, times widened to 64 bits, the old track ID
                # and reserved bytes, the duration as 64 bits, and the rest of the old header unchanged.
                header = bytearray(b'\x01' + header[1:4] + struct.pack('>QQ', created, modified)
                                   + header[12:20] + struct.pack('>Q', duration) + header[24:])
                # From here the header is version 1: update the flag and field positions.
                wide, offset, fmt = True, 28, '>Q'
            # Write the new track ID (byte 20 in version 1, byte 12 in version 0).
            struct.pack_into('>I', header, 20 if wide else 12, new_id)
            # Write the alternate group (byte 46 in version 1, byte 34 in version 0).
            struct.pack_into('>H', header, 46 if wide else 34, group)
            # Write the (possibly scaled) duration.
            struct.pack_into(fmt, header, offset, duration)
            # Back to immutable bytes.
            data = bytes(header)
        # The edit list container ('edts'): its durations are in movie time units, so rescale them.
        elif key == b'edts':
            # rescale_edits returns the converted payload.
            data = rescale_edits(data, ratio)
        # The media box ('mdia') holds the sample table and the language.
        elif key == b'mdia':
            # Point the chunk offset table at the copied sample data: path is mdia children minf, then stbl, then stco
            # or co64.
            data = relocate_chunks(data, ({b'minf'}, {b'stbl'}, {b'stco', b'co64'}), positions)
            # Only when a language override was supplied.
            if language:
                # Split the media box into children.
                media = list(atoms(data))
                # Look for the media header.
                for index, (kind, contents) in enumerate(media):
                    # 'mdhd' holds the media clock, duration and language.
                    if kind == b'mdhd':
                        # Mutable copy of its payload.
                        header = bytearray(contents)
                        # Pack the language: three letters, each stored as five bits (letter minus 0x60, so 'a' is 1),
                        # packed into a 15-bit number. ord() gives the character code.
                        packed = sum((ord(letter) - 96) << (10 - 5 * i)
                                     for i, letter in enumerate(language))
                        # Write it at byte 32 (version 1) or byte 20 (version 0).
                        struct.pack_into('>H', header, 32 if header[0] == 1 else 20, packed)
                        # Replace this child with the edited header.
                        media[index] = kind, bytes(header)
                # Rebuild the media box without any 'elng' (extended language tag) box, because it would no longer match
                # the new language.
                data = encode_boxes((kind, value) for kind, value in media if kind != b'elng')
        # Track references would point at tracks of the donor file.
        elif key == b'tref':
            # Refuse a donor that links to other tracks.
            raise ValueError('The supplied caption track references other tracks.')
        # Keep the (possibly changed) child.
        updated.append((key, data))
    # Join the children into the finished track payload.
    return encode_boxes(updated)


# Expand sample-to-chunk runs into byte ranges needed when copying caption media.
# caption_chunks(track): generator that lists where a caption track's sample data lies in its donor file. Input: the
# donor 'trak' payload. Yields (file offset, byte length) for each chunk, in order. Raises ValueError for an
# inconsistent sample table. The sample table maps samples to chunks: 'stsz' sample sizes, 'stsc' samples-per-chunk
# runs, and 'stco' or 'co64' chunk offsets (see
# https://developer.apple.com/documentation/quicktime-file-format/sample_table_atom).
def caption_chunks(track):
    # Walk down from the track to its sample table box.
    table = track
    # Path of boxes: media, media information, sample table.
    for key in (b'mdia', b'minf', b'stbl'):
        # Take the child with that name (KeyError if missing, which would surface as an unreadable donor).
        table = dict(atoms(table))[key]
    # Index the sample table's children by type.
    fields = dict(atoms(table))
    # 'stsz' holds the sample sizes.
    sizes = fields[b'stsz']
    # Bytes 4 to 11 hold the fixed sample size (0 means each sample has its own size) and the sample count.
    fixed, count = struct.unpack_from('>II', sizes, 4)
    # Either every sample has the fixed size, or read one 32-bit size per sample starting at byte 12.
    sizes = [fixed] * count if fixed else [entry[0] for entry in struct.iter_unpack('>I', sizes[12:])]
    # Chunk offsets are 64-bit in 'co64' and 32-bit in 'stco'.
    offset_type = b'co64' if b'co64' in fields else b'stco'
    # Read all chunk offsets after the 8-byte version and count header.
    offsets = [value for value, in struct.iter_unpack('>Q' if offset_type == b'co64' else '>I',
                                                      fields[offset_type][8:])]
    # 'stsc' maps chunk numbers to samples per chunk.
    table = fields[b'stsc']
    # Each run is three 32-bit numbers: first chunk, samples per chunk, sample description index.
    runs = list(struct.iter_unpack('>III', table[8:]))
    # Consistency checks: the size list matches the count, there is at least one run, the first run starts at chunk 1,
    # offsets are unique, and the stored entry counts match what was read.
    if (len(sizes) != count or not runs or runs[0][0] != 1 or len(set(offsets)) != len(offsets)
            or len(runs) != int.from_bytes(table[4:8], 'big')
            or len(offsets) != int.from_bytes(fields[offset_type][4:8], 'big')):
        # Refuse an unusable table.
        raise ValueError('Invalid caption sample table.')
    # index is the next sample number; run is the current run.
    index, run = 0, 0
    # Walk the chunks, numbered from 1.
    for position, offset in enumerate(offsets, 1):
        # Move to the next run when this chunk number reaches its first chunk.
        while run + 1 < len(runs) and runs[run + 1][0] <= position:
            # Advance one run.
            run += 1
        # Samples held by this chunk.
        samples = runs[run][1]
        # A chunk must hold at least one sample and not run past the sample count.
        if samples <= 0 or index + samples > count:
            # Refuse an impossible chunk.
            raise ValueError('Invalid caption chunk length.')
        # The chunk's byte length is the sum of its sample sizes.
        yield offset, sum(sizes[index:index + samples])
        # Move on to the first sample of the next chunk.
        index += samples
    # All samples must belong to some chunk.
    if index != count:
        # Refuse a table where chunks do not cover every sample.
        raise ValueError('The caption chunks do not account for all samples.')


# attach(path, donors, video_ids, subtitle_ids, preserved_links): add caption tracks from donor files to the movie at
# path, in place. The docstring below gives the donor tuple format. Inputs: path, the target MP4/MOV (callers pass a
# staged copy); donors, a list of (donor file, track ID in it, language code or ''); video_ids, the video track IDs that
# should link to the new captions; subtitle_ids, existing subtitle tracks whose alternate group the captions share;
# preserved_links, None to link every video track to every new caption, or {video track ID: [donor caption IDs]} to keep
# the original links.
# Returns the new track IDs in order. Raises ValueError for a missing track, no free alternate group, media outside the
# donor's media data, or a truncated donor. Side effects: appends one 'mdat' box per donor (with 64-bit size) and a new
# 'moov' box at the end of the file, then renames the old 'moov' to 'free' so players skip it. The video and audio
# samples are not touched.
def attach(path, donors, video_ids, subtitle_ids=(), preserved_links=None):
    """Add (movie path, track ID, language override) entries in selection order."""
    # Open the target for reading and writing without truncating it.
    with Path(path).open('r+b') as destination:
        # Find the movie index; the media data list is not needed here.
        old_index, movie, _ = movie_index(destination)
        # 'mvhd' payload: it also holds the next free track ID in its last 4 bytes.
        header = dict(movie)[b'mvhd']
        # Map each existing track ID to its alternate group.
        groups = dict(mp4_track_header(list(atoms(item))) for kind, item in movie if kind == b'trak')
        # New tracks get IDs starting at the larger of the movie's recorded next ID and one more than the highest ID in
        # use.
        next_id = max(int.from_bytes(header[-4:], 'big'), max(groups, default=0) + 1)
        # Alternate groups used by the chosen subtitle tracks (0 means no group).
        existing = {groups[track_id] for track_id in subtitle_ids if groups.get(track_id)}
        # Alternate groups used by all other tracks.
        occupied = {group for track_id, group in groups.items() if track_id not in subtitle_ids}
        # Prefer the lowest group that only the subtitle tracks use, so captions and subtitles are alternatives of each
        # other; 0 if none.
        group = min(existing - occupied, default=0)
        # Otherwise pick a new group.
        if not group:
            # The first number from 1 to 32767 not used by any track (alternate group is a 16-bit field).
            group = next((value for value in range(1, 32768) if value not in groups.values()), None)
        # No number left.
        if group is None:
            # Tell the user.
            raise ValueError('No subtitle alternate group is available.')
        # Track payloads built so far, as (track ID, payload).
        added = []
        # Maps a donor's own track ID to the ID it received here. It is read only when `preserved_links` is given, and that
        # caller (restore_caption_tracks) passes donors that all come from ONE source file, so their track IDs are unique.
        # With donors from several files the same track ID could repeat and the later donor would overwrite the earlier one,
        # so `preserved_links` must not be combined with donors from different files.
        donor_ids = {}
        # Position the file at its end, where the new media data is appended.
        destination.seek(0, 2)
        # Handle each donor in the order given, so the order matches the user's selection.
        for source, track_id, language in donors:
            # Open the donor read-only.
            with Path(source).open('rb') as donor:
                # Read its movie index and its media data boxes.
                _, donor_movie, media = movie_index(donor)
                # Find the donor's 'trak' with the wanted ID.
                tracks = [item for kind, item in donor_movie if kind == b'trak'
                          and mp4_track_header(list(atoms(item)))[0] == track_id]
                # Exactly one must match.
                if len(tracks) != 1:
                    # Refuse an unknown or duplicate track.
                    raise ValueError('The supplied caption track could not be identified.')
                # Ratio of the target movie clock to the donor movie clock, for durations.
                ratio = Fraction(scale(header), scale(dict(donor_movie)[b'mvhd']))
                # Where the donor's caption chunks are.
                chunks = list(caption_chunks(tracks[0]))
                # Will map each donor chunk offset to its new offset in the target.
                positions = {}
                # Total byte length of the caption data.
                length = sum(size for _, size in chunks)
                # Write a new 'mdat' box header with a 64-bit length: size field 1, type 'mdat', then the 8-byte total
                # (payload plus the 16 header bytes).
                destination.write(struct.pack('>I4sQ', 1, b'mdat', length + 16))
                # Copy one chunk at a time.
                for offset, size in chunks:
                    # The chunk must lie wholly inside one of the donor's own 'mdat' boxes, so a damaged table cannot
                    # copy arbitrary bytes.
                    if not any(start + head <= offset and offset + size <= start + total
                               for _, start, total, head in media):
                        # Refuse a chunk that points outside the media data.
                        raise ValueError('Caption chunks must stay inside the supplied media data.')
                    # Remember where this chunk now starts in the target.
                    positions[offset] = destination.tell()
                    # Move to the chunk in the donor.
                    donor.seek(offset)
                    # Bytes still to copy.
                    remaining = size
                    # Copy in pieces of at most 1 MiB to limit memory use.
                    while remaining:
                        # Read the next piece.
                        payload = donor.read(min(remaining, 1024 * 1024))
                        # No data left although bytes remain: the donor is cut short.
                        if not payload:
                            # Refuse a truncated donor.
                            raise ValueError('The caption media data ended early.')
                        # Append the piece to the target.
                        destination.write(payload)
                        # Count it off.
                        remaining -= len(payload)
                # Build the new track payload with its new ID, scaled durations, new chunk offsets, language and group.
                added.append((next_id, author_track(tracks[0], next_id, ratio, positions, language,
                                                    group, preserve=preserved_links is not None)))
                # Remember the donor-to-new ID mapping.
                donor_ids[track_id] = next_id
                # The next donor gets the next ID.
                next_id += 1
        # Track reference payload: the new track IDs as a run of big-endian 32-bit numbers.
        references = b''.join(struct.pack('>I', track_id) for track_id, _ in added)
        # Rebuilt movie children go here.
        updated = []
        # Go through the old movie's children.
        for kind, data in movie:
            # The movie header: update the next track ID.
            if kind == b'mvhd':
                # Keep all but the last 4 bytes and write the new next ID there.
                data = header[:-4] + struct.pack('>I', next_id)
            # A track box.
            elif kind == b'trak':
                # Split it into children.
                items = list(atoms(data))
                # Read its ID.
                track_id, _ = mp4_track_header(items)
                # Only video tracks that should link to captions.
                if track_id in video_ids:
                    # With preserved links, only the captions that were originally linked to this video are referenced.
                    if preserved_links is not None:
                        # Translate each donor caption ID to its new ID.
                        references = b''.join(struct.pack('>I', donor_ids[caption_id])
                                              for caption_id in preserved_links.get(track_id, []))
                        # No captions for this video track: keep the track unchanged.
                        if not references:
                            # Keep it as it was.
                            updated.append((kind, data))
                            # Move to the next child.
                            continue
                    # Read the existing track reference box ('tref'), if any.
                    refs = list(atoms(dict(items).get(b'tref', b'')))
                    # Its existing 'clcp' (closed caption) list, kept so earlier links survive.
                    current = dict(refs).get(b'clcp', b'')
                    # Remove the old 'clcp' entry; the merged one is added next.
                    refs = [(key, payload) for key, payload in refs if key != b'clcp']
                    # Add 'clcp' with the old IDs followed by the new ones.
                    refs.append((b'clcp', current + references))
                    # Remove the old 'tref' box.
                    items = [(key, payload) for key, payload in items if key != b'tref']
                    # Add the rebuilt one.
                    items.append((b'tref', encode_boxes(refs)))
                    # Rebuild the track payload.
                    data = encode_boxes(items)
            # Keep the child (changed or not).
            updated.append((kind, data))
        # Add the new caption tracks after the existing ones.
        updated.extend((b'trak', track) for _, track in added)
        # Write the new movie index at the end of the file.
        destination.write(box(b'moov', encode_boxes(updated)))
        # Go back to the old index's type field (4 bytes after its start).
        destination.seek(old_index + 4)
        # Rename the old 'moov' to 'free' so readers ignore it.
        destination.write(b'free')
    # Hand back the new track IDs.
    return [track_id for track_id, _ in added]


# Split timed-text text bytes from optional modifier boxes.
# tx3g_layout(sample): split one 3GPP timed-text ('tx3g') sample. A sample is a 16-bit text length, the UTF-8 text, then
# optional modifier boxes (styl for styles, tbox for the text box and so on). Input: sample bytes. Returns (length plus
# text bytes, list of (type, payload) modifier boxes). Raises ValueError for a truncated sample or a length that
# overruns it.
def tx3g_layout(sample):
    # Need at least the two length bytes.
    if len(sample) < 2:
        # Refuse a truncated sample.
        raise ValueError('Truncated timed-text sample.')
    # Position where the text ends: two length bytes plus the stored length.
    end = 2 + int.from_bytes(sample[:2], 'big')
    # The text cannot run past the sample.
    if end > len(sample):
        # Refuse an invalid length.
        raise ValueError('Invalid timed-text sample text length.')
    # Return the length-and-text part and the parsed modifier boxes after it.
    return sample[:end], list(atoms(sample[end:]))


# Update style records for reviewed colored text ranges.
# apply_text_colors(text, boxes, colors, default_style): add colour runs to the 'styl' modifier box of one tx3g sample.
# Inputs: text, the UTF-8 text bytes without the length; boxes, the sample's modifier boxes; colors, one entry per
# character (3 bytes of RGB, or None for no change); default_style, the (font ID, face flags, size, RGBA) tuple from the
# sample description. Returns the new list of modifier boxes. Raises ValueError if the existing styles are inconsistent
# or the colour count differs from the character count.
def apply_text_colors(text, boxes, colors, default_style):
    # One style record: start char, end char, font ID (16 bits each), face flags and size (one byte each) and the RGBA
    # colour (4 bytes).
    record = struct.Struct('>HHHBB4s')
    # The existing 'styl' payload (count then records), or a count of zero when absent.
    styles = next((data for key, data in boxes if key == b'styl'), b'\0\0')
    # Read all existing style records.
    existing = list(record.iter_unpack(styles[2:]))
    # The stored record count must match and the colours must line up with the characters.
    if len(existing) != int.from_bytes(styles[:2], 'big') or len(text.decode('utf-8')) != len(colors):
        # Refuse text the colours cannot be matched to.
        raise ValueError('Cannot match reviewed colours to the encoded subtitle characters.')
    # Give every character the default style first.
    values = [default_style] * len(colors)
    # Apply each existing record over its character range.
    for start, end, font, face, size, rgba in existing:
        # The range must be non-empty and inside the text.
        if not 0 <= start < end <= len(values):
            # Refuse an invalid range.
            raise ValueError('Invalid timed-text style range.')
        # Fill the range with that record's style.
        values[start:end] = [(font, face, size, rgba)] * (end - start)
    # Walk the characters with their reviewed colours.
    for index, rgb in enumerate(colors):
        # A None colour keeps the character's style.
        if rgb:
            # Take the style of this character.
            font, face, size, rgba = values[index]
            # Replace the first three colour bytes (red, green, blue) and keep the old alpha byte.
            values[index] = font, face, size, rgb + rgba[3:]
    # Turn the per-character styles back into runs: start and end positions.
    runs, start = [], 0
    # groupby yields each run of equal consecutive styles.
    for value, group in groupby(values):
        # The run ends after as many characters as it has.
        end = start + sum(1 for _ in group)
        # Runs equal to the default need no record.
        if value != default_style:
            # Pack one record.
            runs.append(record.pack(start, end, *value))
        # The next run begins where this one ended.
        start = end
    # Keep every other modifier box and add the new 'styl' box with its record count.
    return [(key, data) for key, data in boxes if key != b'styl'] + [
        (b'styl', len(runs).to_bytes(2, 'big') + b''.join(runs))]


# Apply positions and styles to timed-text payloads while recording offsets.
# position_samples(file, table, positions, destination_offset, positioned, default_box): rebuild one tx3g track's sample
# table and sample bytes with per-cue text boxes and colours. Inputs: file, the open movie; table, the 'stbl' payload;
# positions, {file offset of a sample: (text rectangle or None, colour list)}; destination_offset, where the rewritten
# sample bytes will start in the file; positioned, True when the sample description is to be flagged as positioned;
# default_box, a (top, left, bottom, right) text box for the description or None. Returns (new stbl payload, new sample
# bytes). Raises ValueError for an unexpected table or sample, or cues it cannot match. It reads the file but does not
# write to it.
def position_samples(file, table, positions, destination_offset, positioned, default_box):
    # Child boxes of the sample table.
    entries = list(atoms(table))
    # Index them by type.
    fields = dict(entries)
    # Sample descriptions: 'stsd' holds an 8-byte header (version and flags, entry count) and then the entries.
    descriptions = list(atoms(fields[b'stsd'][8:]))
    # Exactly one description, and it must be a long enough 'tx3g'.
    if (int.from_bytes(fields[b'stsd'][4:8], 'big') != 1 or len(descriptions) != 1
            or descriptions[0][0] != b'tx3g' or len(descriptions[0][1]) < 38):
        # Refuse a track that is not plain timed text.
        raise ValueError('Expected one tx3g subtitle sample description.')
    # The payload of the 'tx3g' description.
    description = descriptions[0][1]
    # The default style record sits at byte 30: font ID, face flags, size and RGBA colour.
    default_style = struct.unpack_from('>HBB4s', description, 30)
    # The sample sizes box.
    sizes = fields[b'stsz']
    # Fixed size (0 when sizes vary) and sample count.
    fixed, count = struct.unpack_from('>II', sizes, 4)
    # Per-sample sizes, as in caption_chunks.
    sizes = [fixed] * count if fixed else [size for size, in struct.iter_unpack('>I', sizes[12:])]
    # 32-bit or 64-bit chunk offsets.
    offset_type = b'co64' if b'co64' in fields else b'stco'
    # Read the chunk offsets.
    chunks = list(struct.iter_unpack('>Q' if offset_type == b'co64' else '>I', fields[offset_type][8:]))
    # Samples-per-chunk runs.
    runs = list(struct.iter_unpack('>III', fields[b'stsc'][8:]))
    # Same consistency checks as caption_chunks.
    if (len(sizes) != count or not runs or runs[0][0] != 1 or
            len(chunks) != int.from_bytes(fields[offset_type][4:8], 'big') or
            len(runs) != int.from_bytes(fields[b'stsc'][4:8], 'big')):
        # Refuse an unusable table.
        raise ValueError('Invalid timed-text sample table.')
    # New sample bytes, new sizes and new chunk offsets are collected here.
    payload, updated_sizes, updated_chunks = bytearray(), [], []
    # Next sample number and current run.
    index, run = 0, 0
    # Positions not yet matched; leftovers are an error.
    remaining_positions = dict(positions)
    # Walk the chunks, numbered from 1.
    for chunk_index, (offset,) in enumerate(chunks, 1):
        # Move to the run that applies to this chunk.
        while run + 1 < len(runs) and runs[run + 1][0] <= chunk_index:
            # Advance one run.
            run += 1
        # Samples in this chunk.
        per_chunk = runs[run][1]
        # A chunk must have at least one sample and not pass the count.
        if not per_chunk or index + per_chunk > count:
            # Refuse an impossible chunk.
            raise ValueError('Invalid timed-text chunk size.')
        # The rewritten chunk will start here: the destination start plus the bytes written so far.
        updated_chunks.append(destination_offset + len(payload))
        # Jump to the chunk in the file.
        file.seek(offset)
        # Handle each sample of the chunk.
        for size in sizes[index:index + per_chunk]:
            # Remember this sample's file position, the key into positions.
            position = file.tell()
            # Read the sample.
            sample = file.read(size)
            # Short read: the file is cut off.
            if len(sample) != size:
                # Refuse a truncated file.
                raise ValueError('Timed-text sample could not be read.')
            # Is this a cue that needs rewriting?
            if position in remaining_positions:
                # Split text and modifier boxes.
                text, boxes = tx3g_layout(sample)
                # A visible cue has text after the two length bytes.
                if len(text) <= 2:
                    # Refuse an empty cue.
                    raise ValueError('Expected a visible timed-text cue.')
                # Take this cue's rectangle and colours and mark it handled.
                rectangle, colors = remaining_positions.pop(position)
                # Colours were reviewed for this cue.
                if colors:
                    # Rewrite the style box.
                    boxes = apply_text_colors(text[2:], boxes, colors, default_style)
                # A text box was reviewed for this cue.
                if rectangle:
                    # Drop any old 'tbox' box.
                    boxes = [(kind, data) for kind, data in boxes if kind != b'tbox']
                    # Add the new one: four signed 16-bit numbers (top, left, bottom, right).
                    boxes.append((b'tbox', struct.pack('>hhhh', *rectangle)))
                # Rebuild the sample: text first, then the boxes.
                sample = text + encode_boxes(boxes)
            # Add the sample to the new media data.
            payload.extend(sample)
            # Remember its new size.
            updated_sizes.append(len(sample))
        # Move on to the next chunk's first sample.
        index += per_chunk
    # Every reviewed cue must have been found and every sample used.
    if remaining_positions or index != count:
        # Refuse the file otherwise, rather than write a partly updated track.
        raise ValueError('Some subtitle cues could not be matched to their samples.')
    # Rebuilt table children go here.
    new_entries = []
    # Rewrite the sample table children.
    for kind, data in entries:
        # The sample description: when positioned, set display-flag bit 0x20000000 (reason for this bit is not recorded
        # here).
        if kind == b'stsd' and positioned:
            # Read the 4-byte display flags at byte 8 and add that bit.
            flags = int.from_bytes(description[8:12], 'big') | 0x20000000
            # Put the new flags back.
            description = description[:8] + flags.to_bytes(4, 'big') + description[12:]
            # A default text box was given.
            if default_box:
                # Write it at bytes 18 to 25 of the description (four signed 16-bit numbers).
                description = description[:18] + struct.pack('>hhhh', *default_box) + description[26:]
            # Keep the 8-byte 'stsd' header and write the single changed entry.
            data = data[:8] + box(b'tx3g', description)
        # The sample sizes: replace with one explicit size per rewritten sample (fixed size 0, then count).
        elif kind == b'stsz':
            # Header bytes, then the new count and sizes.
            data = data[:4] + struct.pack('>II', 0, count)
            # Append one 32-bit size per sample.
            data += b''.join(struct.pack('>I', size) for size in updated_sizes)
        # The chunk offsets.
        elif kind == offset_type:
            # Switch to 'co64' so the new offsets can be larger than 32 bits.
            kind = b'co64'
            # Write the new chunk offsets as 64-bit numbers.
            data = data[:8] + b''.join(struct.pack('>Q', offset) for offset in updated_chunks)
        # Keep the child.
        new_entries.append((kind, data))
    # Return the new table and the new sample bytes.
    return encode_boxes(new_entries), payload


# position_timed_text(path, tracks): rewrite the samples of selected tx3g tracks in the movie at path with positions,
# colours and a video-sized canvas. Input: path of the file (edited in place) and tracks, {track ID: (width, height,
# {sample position: (rectangle, colours)}, default text box)}. Returns nothing. Raises ValueError if a named track is
# missing. Side effects: appends a new 'mdat' with the rewritten samples and a new 'moov' at the end, and renames the
# old 'moov' to 'free'. Other tracks keep their data.
def position_timed_text(path, tracks):
    """Rewrite selected timed-text samples with per-cue text boxes."""
    # Open the movie for reading and writing.
    with Path(path).open('r+b') as file:
        # Find the movie index.
        old_index, movie, _ = movie_index(file)
        # File size: where the new data starts.
        end = file.seek(0, 2)
        # New sample bytes of each rewritten track, in order.
        payloads = []
        # Rebuilt movie children.
        updated = []
        # Track IDs found, to compare with the request.
        found = set()
        # Go through the movie's children.
        for kind, data in movie:
            # Only tracks can be rewritten.
            if kind == b'trak':
                # Split the track into children.
                track = list(atoms(data))
                # Its ID.
                track_id, _ = mp4_track_header(track)
                # Only for the requested tracks.
                if track_id in tracks:
                    # Note it was found.
                    found.add(track_id)
                    # Unpack the settings for this track.
                    width, height, positions, default_box = tracks[track_id]
                    # A canvas size was given.
                    if width:
                        # Identity transformation matrix for the track header: nine signed 32-bit numbers (1.0 in 16.16
                        # form for the diagonal and 1.0 in 2.30 form for the last).
                        matrix = struct.pack('>9i', 1 << 16, 0, 0, 0, 1 << 16, 0, 0, 0, 1 << 30)
                        # In the track header ('tkhd') replace the width and height (the last 8 bytes, 16.16 numbers);
                        # when a default text box is set the whole 36-byte matrix before them is replaced as well (last
                        # 44 bytes in all). Other child boxes are kept.
                        track = [(key, (value[:-44] + matrix if default_box else value[:-8])
                                  + struct.pack('>II', width << 16, height << 16)
                                  if key == b'tkhd' else value) for key, value in track]
                    # Descend: media box, then media information box.
                    media = list(atoms(dict(track)[b'mdia']))
                    # Read the media information box.
                    info = list(atoms(dict(media)[b'minf']))
                    # Rebuild the sample table; new samples will start after the 8-byte header of the new 'mdat' and the
                    # earlier tracks' bytes.
                    table, payload = position_samples(file, dict(info)[b'stbl'], positions,
                                                      end + 8 + sum(map(len, payloads)), bool(width), default_box)
                    # Keep the new bytes for the 'mdat'.
                    payloads.append(payload)
                    # Put the new sample table back into the media information.
                    info = [(key, table if key == b'stbl' else value) for key, value in info]
                    # Put the media information back into the media box.
                    media = [(key, encode_boxes(info) if key == b'minf' else value) for key, value in media]
                    # Rebuild the track with the new media box.
                    data = encode_boxes((key, encode_boxes(media) if key == b'mdia' else value)
                                        for key, value in track)
            # Keep the (changed or unchanged) child.
            updated.append((kind, data))
        # Every requested track must have been found.
        if found != tracks.keys():
            # Refuse before writing anything.
            raise ValueError('Could not match all positioned subtitle tracks.')
        # Go to the end of the file.
        file.seek(end)
        # Write the new media data box.
        file.write(box(b'mdat', b''.join(payloads)))
        # Write the new movie index.
        file.write(box(b'moov', encode_boxes(updated)))
        # Go to the old index's type field.
        file.seek(old_index + 4)
        # Rename it to 'free' so players ignore it.
        file.write(b'free')


# ---------------------------------------------------------------------------------------------------------------------
# The CEA plan (issue #388, D-233). One place decides which subtitles still need a CEA-608 or CEA-708 caption track, so
# the screen (the file inspection) and the job (the run) cannot disagree.
# Subtitle and caption codec names are as ffprobe reports them: https://ffmpeg.org/ffprobe.html
# ---------------------------------------------------------------------------------------------------------------------

# Text subtitle codecs the worker can turn into caption tracks.
CEA_TEXT_CODECS = {'subrip', 'ass', 'ssa', 'mov_text'}
# Bitmap (picture) subtitle codecs; text recognition may turn them into text first.
CEA_BITMAP_CODECS = {'hdmv_pgs_subtitle', 'dvd_subtitle', 'dvb_subtitle'}
# The codec tag ffprobe gives a separate caption track, mapped to the caption kind it holds.
CEA_TRACK_TAGS = {'c608': 608, 'c708': 708}
# The caption kinds this plan judges, each on its own.
CEA_KINDS = (608, 708)
# Language codes that say nothing about the language ("undetermined", "no linguistic content", "uncoded", "multiple").
CEA_UNKNOWN_LANGUAGES = {'und', 'zxx', 'mis', 'mul', ''}


# The language of a track as one comparable key, or None when the track does not say.
# Input: stream (an ffprobe stream dict). Output: a short language code such as 'en' or 'fr', or None for "cannot tell".
# Two codes for the same language (eng and en, fre and fra) give the same key. No side effects.
def cea_language_key(stream):
    # The language tag lives under "tags" in the ffprobe output; dict.get with a default avoids a KeyError when absent.
    code = str((stream.get('tags') or {}).get('language') or '').strip().lower()
    # Only the main language part counts, so 'en-US' and 'en' match.
    code = code.replace('_', '-').split('-')[0]
    # A code that names no language means "cannot tell".
    if code in CEA_UNKNOWN_LANGUAGES:
        # None keeps the option available (owner rule: when unsure, keep it available).
        return None
    # A two-letter code is already the key; a three-letter code is turned into its two-letter form where one exists.
    key = code if len(code) == 2 else language_tags.tag_from_code(code)
    # An unrecognised code also means "cannot tell".
    return None if key in CEA_UNKNOWN_LANGUAGES else key


# Whether a language already has a caption track of one kind in the file.
# Inputs: plan (the dict from cea_plan), kind (608 or 708), language_key (from cea_language_key, or None).
# Output: True only when the language is known and the file already has a separate caption track of that kind in it.
# A language of None is never covered, so such a subtitle never blocks the option. No side effects.
def cea_covered(plan, kind, language_key):
    # "in" on a list of keys; the keys are stored under the kind as text because JSON object keys are text.
    return language_key is not None and language_key in plan['existing'][str(kind)]


# The words for a language in a reason line.
# Inputs: stream, name_of (a function from a language tag to a readable name, or None). Output: for example "English",
# or the raw tag when no name function was given, or "no language" when the track has none. No side effects.
def cea_language_words(stream, name_of=None):
    # The key, or None when the track does not say.
    key = cea_language_key(stream)
    # No language: say so.
    if key is None:
        # Return the plain text for no language.
        return 'no language'
    # Use the readable name when the caller gave one.
    return name_of(key) if name_of else key


# sdh_picture_track: say whether a stream is a picture subtitle (PGS, VobSub or DVB) made for the deaf and hard of hearing.
# Input: one stream dictionary from ffprobe. Output: True or False. No side effects.
# Why: such a track keeps its SDH role as a text track and is not turned into CEA captions (D-457).
def sdh_picture_track(stream):
    # Only the picture subtitle codecs count.
    if stream.get('codec_name') not in CEA_BITMAP_CODECS:
        # Not a picture subtitle.
        return False
    # The title and handler name, where the word SDH may appear.
    label = ' '.join(str((stream.get('tags') or {}).get(key, '')) for key in ('title', 'handler_name'))
    # SDH is the disposition flag or the word in the title.
    return bool((stream.get('disposition') or {}).get('hearing_impaired') or re.search(r'\bSDH\b', label, re.I))


# Works out, for each of CEA-608 and CEA-708, which subtitles still need a caption track, and why the others do not.
# Inputs: movie (an ffprobe dict with "streams"); embedded ('present', 'absent' or 'unknown': whether caption data was
# found inside the video picture data, which does NOT count as an existing caption track for MP4 and MOV); name_of
# (optional function from a language tag to a readable name, used in the reason lines).
# Output: a JSON-ready dict:
#   motionVideo: True when the file has a moving video track (captions are linked to one);
#   embedded: the value passed in;
#   existing: {"608": [language keys], "708": [language keys]} of the separate caption tracks already in the file;
#   "608" and "708" (the shape the app decodes), each holding
#     from: stream numbers (ffprobe index, as numbers) a caption track would still be made from,
#     skipped: {"stream number as text": reason line} for the others,
#     kinds: {"stream number as text": "text" or "bitmap"} for every subtitle the plan looked at,
#     unsure: the streams in "from" that are there only because the app cannot tell (no language, or a bitmap
#       subtitle that needs text recognition first),
#     covered: readable names of the languages that already have a caption track of this kind.
# Rules (owner decision A, 7 December 2026): the two kinds are judged separately and matched by language; a subtitle or
# caption track with no language never blocks; a bitmap subtitle marked SDH stays a sidecar and is not a source; with no
# moving video nothing is made. No side effects.
def cea_plan(movie, embedded='unknown', name_of=None):
    # All streams of the file.
    streams = movie.get('streams', [])
    # A moving video track: a video stream that is not attached cover art.
    motion = any(stream.get('codec_type') == 'video' and not (stream.get('disposition') or {}).get('attached_pic')
                 for stream in streams)
    # The separate caption tracks already present, by kind (the codec tag tells them apart).
    existing = {str(kind): [] for kind in CEA_KINDS}
    # Look at each stream once.
    for stream in streams:
        # A separate caption track has the tag c608 or c708.
        kind = CEA_TRACK_TAGS.get(stream.get('codec_tag_string'))
        # Not a caption track.
        if kind is None:
            # Next stream.
            continue
        # Its language, or None when it has none.
        key = cea_language_key(stream)
        # Only a known language can cover a subtitle; a track with no language is ignored here.
        if key is not None and key not in existing[str(kind)]:
            # Remember the language for this kind.
            existing[str(kind)].append(key)
    # The result so far; the per-kind answers are filled in below.
    plan = {'motionVideo': motion, 'embedded': embedded, 'existing': existing,
            **{str(kind): {'from': [], 'skipped': {}, 'kinds': {}, 'unsure': [], 'covered': []} for kind in CEA_KINDS}}
    # Each stream that could be a source.
    for stream in streams:
        # Only subtitle streams.
        if stream.get('codec_type') != 'subtitle':
            # Next stream.
            continue
        # Separate caption tracks are results, never sources.
        if stream.get('codec_tag_string') in CEA_TRACK_TAGS:
            # Next stream.
            continue
        # Text or bitmap; any other codec cannot be made into captions.
        codec = stream.get('codec_name')
        # Classify it.
        form = 'text' if codec in CEA_TEXT_CODECS else 'bitmap' if codec in CEA_BITMAP_CODECS else None
        # Not usable as a source.
        if form is None:
            # Next stream.
            continue
        # The stream number used in the plan.
        number = stream['index']
        # A picture subtitle for the deaf and hard of hearing keeps its role as a text track and makes no captions (D-457).
        sdh = sdh_picture_track(stream)
        # Language words for the reasons.
        language = cea_language_words(stream, name_of)
        # Judge each kind on its own.
        for kind in CEA_KINDS:
            # This kind's lists.
            entry = plan[str(kind)]
            # Record what sort of subtitle it is.
            entry['kinds'][str(number)] = form
            # No moving video: captions need one to link to.
            if not motion:
                # Say why nothing is made.
                entry['skipped'][str(number)] = 'This file has no video track to link captions to.'
            # SDH picture subtitles are not made into captions.
            elif form == 'bitmap' and sdh:
                # Say why.
                entry['skipped'][str(number)] = 'An SDH picture subtitle keeps its own role as a text track, not made into captions.'
            # The language already has this kind of caption track.
            elif cea_covered(plan, kind, cea_language_key(stream)):
                # The wording the owner asked for, for example "English CEA-608 already present, not added."
                entry['skipped'][str(number)] = f'{language} CEA-{kind} already present, not added.'
                # Remember the language name once, for the app's "Every subtitle already has ..." line.
                if language not in entry['covered']:
                    # Add it.
                    entry['covered'].append(language)
            # Otherwise a caption track would be made from it.
            else:
                # Add the stream number.
                entry['from'].append(number)
                # A guess, not a sure thing: a bitmap subtitle (text recognition may fail) or no language to compare.
                if form == 'bitmap' or cea_language_key(stream) is None:
                    # Mark it unsure so the app can say so and stay enabled.
                    entry['unsure'].append(number)
    # Return the plan.
    return plan
