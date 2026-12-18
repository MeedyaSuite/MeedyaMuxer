# Picture-shape flags (AFD) for H.264 and HEVC video: rules, the small SEI writer and the checks (#618, stage 8, D-467).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Stage 8 of build 91 (docs/plans/build91-crop-hints.md): the Active Format Description (AFD) writer.

What this module does: when the Setting "Add picture-shape flags (AFD)" is on and the person confirmed black-bar stretches (the section
`com.meedyasuite.display` of the .meedyameta file, spec 13.6), it works out an AFD code for EVERY picture of an H.264 or HEVC video
(the stretch's code inside a confirmed stretch, code 8 "same as the coded frame" everywhere else), builds the one small SEI message that
carries it (ATSC A/53 part 4 / SMPTE ST 2016-1 style "user data registered by ITU-T T.35", identifier `DTG1`) and puts it into each
picture just before its first slice. The rewrite itself runs inside `remux_helper.stage_afd_video`, through the MP4 staging rewrite that
keeps every sample time, never through a raw-stream remux (a raw remux dropped two pictures in the #618 research). The finished file is
read back with the stage 3 AFD reader and compared with the plan; any difference stops the job and saves nothing.

What it does NOT do: it never adds AFD to a video that already carries any (D-105), never writes without a confirmed stretch (D-133), never
touches the original or the .meedyameta file, never re-encodes, and detects nothing. MPEG-2 (which carries AFD in user data) is not
supported yet. The codes come from public ATSC and SMPTE documents; no codec code is involved (D-117 is unaffected).

Two kinds of "no": `Refused` (a ValueError with a plain-English reason) means nothing was changed and the job goes on without AFD; a
RuntimeError ending "Nothing was saved." means a write did not read back as meant and the job stops. Every number from a file or a tool
is range-checked (D-257)."""
# os: the environment variable of the Setting. https://docs.python.org/3/library/os.html
import os
# Fraction: exact aspect ratios. https://docs.python.org/3/library/fractions.html
from fractions import Fraction

# Sibling modules: the section reader, the AFD reader of stage 3, the shared MP4 and NAL helpers, and the stage 7 picture mapping.
import display_section
import display_signals
import display_write
import dv_level5
import hdr_metadata

# The environment variable the app sets from the Setting ("1" on, anything else off).
ENVIRONMENT_KEY = 'MEEDYA_AFD'
# The codecs this writes for.
CODECS = ('h264', 'hevc')
# The codes this writes: 4 (wider than 16:9, centred), 9 (4:3 centred), 10 (16:9 centred), 11 (14:9 centred). 8 means "the whole frame".
WRITTEN_CODES = (4, 9, 10, 11)
# The code for a picture that is inside no stretch: the same as the coded frame.
WHOLE_FRAME = 8
# How close (as a share) a shape must be to a named one.
TOLERANCE = Fraction(3, 100)

# The plain-English reasons (one place, so the app, the Run Log and the guide say the same words).
REASON_CODEC = 'Picture-shape flags can be added to H.264 and HEVC video only.'
REASON_HAS_AFD = 'This video already carries picture-shape flags (AFD).'
REASON_NONE = display_write.REASON_NONE
REASON_NO_SHAPE = 'None of the confirmed stretches has a shape these flags can describe.'
REASON_NO_PICTURE = 'No picture of this video falls inside a confirmed black-bar stretch.'
REASON_OVERLAP = 'Two confirmed black-bar stretches overlap, so picture-shape flags cannot be placed.'
REASON_MPEG2 = 'Picture-shape flags are not added to MPEG-2 video yet.'


class Refused(ValueError):
    """A refusal made before the new file was changed. The text is plain English and is shown in the Run Log as it is."""


# Whether the Setting is on for this worker. Input: none (reads the environment). Output: True only for "1".
def enabled():
    # Off unless the app said "1".
    return os.environ.get(ENVIRONMENT_KEY) == '1'


# The unit type of one NAL unit. Input: the codec ('h264' or 'hevc') and the unit's bytes (header first). Output: the type number.
def nal_kind(codec, nal):
    # H.264 keeps the type in the low five bits of the first byte; HEVC in the six bits after the top bit.
    return nal[0] & 0x1F if codec == 'h264' else (nal[0] >> 1) & 0x3F


# Whether a unit is picture data (a slice). Input: the codec and the unit. Output: True for a slice of the base layer. H.264 slices are
# types 1 to 5; HEVC slices are types 0 to 31 and the base layer has layer number 0 (a second layer is another view, not the picture).
def _is_picture_data(codec, nal):
    # H.264.
    if codec == 'h264':
        # Types 1 to 5 hold picture data.
        return 1 <= nal[0] & 0x1F <= 5
    # HEVC: a slice type, and a header long enough to read the layer from.
    if len(nal) < 2 or nal_kind(codec, nal) >= 32:
        # Not picture data.
        return False
    # The layer number is one bit of the first byte and five of the second: zero is the base layer.
    return (nal[0] & 1) == 0 and (nal[1] >> 3) == 0


# One SEI unit holding one message, escaped and closed. Input: the codec, the message type, its payload bytes and (HEVC) the temporal
# number plus one of the picture it belongs to. Output: the unit bytes with the header first. Emulation-prevention bytes are added
# wherever 00 00 would be followed by 00, 01, 02 or 03 (so the unit can never be mistaken for a start code), and the stop bit is last.
def sei_wrap(codec, kind, payload, temporal_plus_one=1):
    # The message: type and size in the extended form (one 0xFF per 255), then the payload.
    body = hdr_metadata._number(kind) + hdr_metadata._number(len(payload)) + bytes(payload)
    # H.264 SEI: one header byte (type 6, not used for reference); HEVC prefix SEI: type 39, layer 0, the picture's temporal number.
    header = b'\x06' if codec == 'h264' else bytes((39 << 1, temporal_plus_one & 7 or 1))
    # Escape, then the stop bit that ends the data (it is 0x80, so it never needs escaping).
    return header + hdr_metadata.escape_rbsp(body + b'\x80')


# The payload of the AFD message: USA (0xB5), ATSC (0x0031), "DTG1", active_format_flag set (0x41), then 1111 and the four-bit code.
# Input: the code 0 to 15. Output: nine bytes. Raises Refused for anything else.
def afd_payload(code):
    # A four-bit code only (a bool is not a code).
    if not isinstance(code, int) or isinstance(code, bool) or not 0 <= code <= 15:
        # Wrong.
        raise Refused('The picture-shape code is not a number from 0 to 15.')
    # Fixed words and the code.
    return bytes([0xB5, 0x00, 0x31]) + b'DTG1' + bytes([0x41, 0xF0 | code])


# The SEI unit that carries one AFD code. Input: the codec, the code and (HEVC) the temporal number plus one. Output: the unit bytes.
# Header 0x06 for H.264; 0x4E and the temporal byte for HEVC (a prefix SEI).
def sei_nal(codec, code, temporal_plus_one=1):
    # The unit of payload type 4 (user data registered by ITU-T T.35).
    return sei_wrap(codec, 4, afd_payload(code), temporal_plus_one)


# Whether any unit of a picture already carries AFD (or something shaped like it that cannot be read). Input: the codec and the units.
# Output: True when it does. Shares the parser of stage 3.
def has_afd(codec, nals):
    # The SEI types and the header size of the codec.
    spec = display_signals.CODECS[codec]
    # Each unit.
    for nal in nals:
        # Only SEI units can carry it.
        if nal_kind(codec, nal) in spec['sei']:
            # Its messages.
            codes, skipped = display_signals.afd_messages(nal, spec['header'])
            # Any message, readable or not.
            if codes or skipped:
                # Present.
                return True
    # None.
    return False


# The position of the first picture-data unit. Input: the codec and the units of one picture. Output: the position or None.
def _first_slice(codec, nals):
    # Each unit.
    for place, nal in enumerate(nals):
        # The first slice.
        if _is_picture_data(codec, nal):
            # Found.
            return place
    # None.
    return None


# Put one AFD unit into one picture. Input: the sample (one access unit, units with a length in front), the length-field size, the codec
# and the code. Output: the new sample. The unit goes immediately before the first slice, so it is after the access-unit delimiter,
# the parameter sets and any other SEI (an H.264 buffering-period message stays first). Raises Refused for a picture that already
# carries AFD or has no picture data.
def insert(sample, length_size, codec, code):
    # The units.
    nals = hdr_metadata.split_nals(sample, length_size)
    # A video that already says its shape is kept (D-105).
    if has_afd(codec, nals):
        # Refuse.
        raise Refused(REASON_HAS_AFD)
    # Where the picture data starts.
    place = _first_slice(codec, nals)
    # A sample without a picture.
    if place is None:
        # Refuse.
        raise Refused('A video sample holds no picture data, so picture-shape flags cannot be added.')
    # An HEVC prefix SEI takes the temporal number of the picture it belongs to.
    temporal = (nals[place][1] & 7) if codec == 'hevc' else 1
    # Insert.
    nals.insert(place, sei_nal(codec, code, temporal))
    # Back into one sample.
    return hdr_metadata.join_nals(nals, length_size)


# Prove that a new sample is the old one plus exactly one AFD unit in the planned place. Input: the old sample, the new sample, the
# length-field size, the codec and the planned code. Output: none. Raises RuntimeError (plain English, ends "Nothing was saved.") on any
# difference: another unit changed, the unit is not just before the first slice, or its bytes are not the planned message.
def verify_sample(old, new, length_size, codec, code):
    # Both as units.
    before, after = hdr_metadata.split_nals(old, length_size), hdr_metadata.split_nals(new, length_size)
    # Where the old picture's data starts.
    place = _first_slice(codec, before)
    # One more unit, in place.
    if place is None or len(after) != len(before) + 1:
        # Wrong shape.
        raise RuntimeError('A picture changed by more than one added unit. Nothing was saved.')
    # The temporal number the unit must carry.
    temporal = (before[place][1] & 7) if codec == 'hevc' else 1
    # The old units without the new one are exactly the old picture, and the new one is the planned message just before the slice.
    if after[:place] + after[place + 1:] != before or after[place] != sei_nal(codec, code, temporal):
        # Differs.
        raise RuntimeError('A picture-shape flag is not exactly the planned one or is not in the planned place. Nothing was saved.')


# The AFD code that describes a confirmed stretch, or None when the shape is not one of the named ones. Input: the crop box (left, top,
# right, bottom, in stored pixels), the stored (width, height) and the sample aspect ratio (a Fraction, or None for square). Output: 4, 9,
# 10, 11 or None. The shown part's aspect is compared with the coded frame's display aspect, within 3 per cent, and the picture must be
# centred (each pair of opposite sides within 2 pixels or 1 per cent of the size). Bars on all four sides, or off-centre, give None.
def code_for_run(crop, stored, sar):
    # The coded frame.
    width, height = stored
    # The sides.
    left, top, right, bottom = (crop[side] for side in display_section.SIDES)
    # The part that is shown.
    shown_w, shown_h = width - left - right, height - top - bottom
    # Nothing left, or nonsense.
    if shown_w <= 0 or shown_h <= 0 or min(left, top, right, bottom) < 0:
        # No code.
        return None
    # Centred: how far the two sides of each pair may differ.
    if abs(left - right) > max(2, width // 100) or abs(top - bottom) > max(2, height // 100):
        # Off-centre.
        return None
    # Bars on one pair of sides only: a window-box (all four) has no code.
    if (left or right) and (top or bottom):
        # No code.
        return None
    # Square pixels unless stated.
    pixel = sar or Fraction(1)
    # The display shape of the whole frame and of the shown part.
    frame, picture = Fraction(width) * pixel / height, Fraction(shown_w) * pixel / shown_h

    # Whether a shape is within the tolerance of a named one.
    def near(value, target):
        # Relative difference.
        return abs(value - target) <= target * TOLERANCE
    # Bars above and below: the picture is wider than the frame.
    if picture > frame * (1 + TOLERANCE) and (top or bottom):
        # A 16:9 picture in a 4:3 frame.
        if near(picture, Fraction(16, 9)) and near(frame, Fraction(4, 3)):
            # Code 10.
            return 10
        # A 14:9 picture in a narrower frame.
        if near(picture, Fraction(14, 9)) and frame < picture:
            # Code 11.
            return 11
        # Wider than 16:9.
        if picture > Fraction(16, 9) * (1 + TOLERANCE):
            # Code 4.
            return 4
        # Another shape.
        return None
    # Bars at the sides: the picture is narrower than the frame.
    if picture < frame * (1 - TOLERANCE) and (left or right):
        # A 4:3 picture in a wider frame.
        if near(picture, Fraction(4, 3)):
            # Code 9.
            return 9
        # A 14:9 picture in a wider frame.
        if near(picture, Fraction(14, 9)):
            # Code 11.
            return 11
    # Anything else.
    return None


# The confirmed stretches the codes would be written for. Input: the section record (or None) and the stored (width, height). Output:
# (runs sorted by start, None) or (None, reason). A run counts when a person confirmed it and it has a crop box. A video that already
# states AFD (a read signal from `afd`) is kept and refused (D-105); overlapping confirmed runs are refused.
def confirmed_runs(record, stored):
    # The checked runs (none for a section about another picture size).
    runs, _ = display_section.parse(record, stored) if record is not None else ([], [])
    # Only what a person confirmed and that cuts something.
    confirmed = sorted((run for run in runs if run['confirmed'] and 'crop' in run), key=lambda run: (run['start'], run['end']))
    # A video that already says its shape is kept.
    if any(run['source'] == 'afd' for run in runs):
        # Say so.
        return None, REASON_HAS_AFD
    # Nothing confirmed.
    if not confirmed:
        # Say so.
        return None, REASON_NONE
    # No overlap: a picture must belong to one stretch only.
    for before, after in zip(confirmed, confirmed[1:]):
        # The next one starts before this one ends.
        if after['start'] < before['end']:
            # Ambiguous.
            return None, REASON_OVERLAP
    # The runs.
    return confirmed, None


# The stretches that have a code, and the ones that do not. Input: the runs, the stored size and the sample aspect ratio. Output: (list
# of (run, code), list of (start, end) of the stretches with no code).
def coded_runs(runs, stored, sar):
    # Each run's code.
    coded, skipped = [], []
    # Walk them.
    for run in runs:
        # Its code.
        code = code_for_run(run['crop'], stored, sar)
        # A shape these flags can describe.
        if code is not None:
            # Keep it.
            coded.append((run, code))
        # Another shape.
        else:
            # Remember its times.
            skipped.append((run['start'], run['end']))
    # Both lists.
    return coded, skipped


# The code of every picture. Input: the presentation time of each picture IN STORED ORDER in whole nanoseconds from the start of the file
# (None for an unknown time), the confirmed runs, the stored size and the sample aspect ratio. Output: (codes, skipped) where `codes`
# has one number per picture (the run's code inside a stretch, 8 everywhere else, so every picture carries a flag and a player never
# keeps a stale one) and `skipped` lists the (start, end) of stretches with no describable shape. Raises Refused when no stretch has a
# shape or no picture falls inside one.
def codes_per_picture(times, runs, stored, sar):
    # Which stretches can be described.
    coded, skipped = coded_runs(runs, stored, sar)
    # None can.
    if not coded:
        # Say so.
        raise Refused(REASON_NO_SHAPE)
    # Which stretch each picture is in (a picture without a time raises ValueError, a Refused-like stop).
    try:
        # By the picture's own time, so reordered (B-frame) pictures land in the right stretch.
        places = dv_level5.positions([run for run, _ in coded], times)
    # A picture without a time.
    except ValueError as error:
        # Refuse.
        raise Refused(str(error)) from None
    # No picture inside any stretch.
    if not any(place is not None for place in places):
        # Say so.
        raise Refused(REASON_NO_PICTURE)
    # One code per picture.
    return [WHOLE_FRAME if place is None else coded[place][1] for place in places], skipped


# Why picture-shape flags cannot be added for this SOURCE file, from what can be known before the job runs (the queue row and the
# guide's reasons). Input: the probe and the section record (or None). Output: None when they may be added, else the plain reason.
# Never raises.
def reason_for_source(movie, record):
    # The first video and the one the section is about.
    stored = display_section.stored_size(movie)
    # The stream.
    stream, _ = display_write._video_at(movie, record.get('video') if isinstance(record, dict) else 1)
    # No video.
    if stored is None or stream is None:
        # Nothing to flag.
        return REASON_NONE
    # MPEG-2 is a named gap.
    if stream.get('codec_name') in ('mpeg2video', 'mpeg1video'):
        # Say so.
        return REASON_MPEG2
    # H.264 and HEVC only.
    if stream.get('codec_name') not in CODECS:
        # Say so.
        return REASON_CODEC
    # The size of this very video.
    size = (stream.get('width'), stream.get('height'))
    # The confirmed stretches.
    runs, why = confirmed_runs(record, size)
    # Refused.
    if why:
        # The reason.
        return why
    # A shape these flags can describe.
    coded, _ = coded_runs(runs, size, display_signals._sar(stream))
    # None.
    if not coded:
        # Say so.
        return REASON_NO_SHAPE
    # May be added.
    return None


# Whether the Setting would actually change this file: the confirmed stretches exist and these flags can describe them. Input: the file's
# FFprobe description and the picture-area record. Output: True or False. A Setting that is on but has nothing to add must not count as a
# change, because a change stops a file with edit lists from being copied the ordinary way.
def would_change(movie, record):
    # Same rules as the real step, so the two never disagree.
    return reason_for_source(movie, record) is None


# Check a finished file against the plan: one code per picture, in order, equal to the plan, and the same picture count. Input: the file,
# the video number from 1, the tools (ffmpeg, ffprobe) and the planned codes in stored order. Output: none. Raises RuntimeError (plain
# English, ends "Nothing was saved.") when the video cannot be found or read, or any picture's code or the count differs.
def check_output(path, number, tools, codes):
    # The file's streams.
    movie = display_section._probe(path, tools)
    # The video.
    stream, _ = display_write._video_at(movie, number)
    # Not there.
    if stream is None:
        # Say so.
        raise RuntimeError('The video with picture-shape flags could not be found in the new file. Nothing was saved.')
    # Read every picture with the stage 3 reader.
    try:
        # Entries as (picture number, code), the picture count and the malformed count.
        entries, pictures, skipped = display_signals.afd_scan(path, stream, tools)
    # ffmpeg could not read it.
    except (RuntimeError, OSError) as error:
        # Plain message.
        raise RuntimeError(f'The picture-shape flags could not be read back from the new file ({error}). Nothing was saved.') from None
    # Every picture must carry its planned code and nothing may be malformed.
    if pictures != len(codes) or skipped or [(number, code) for number, code in entries] != list(enumerate(codes)):
        # Differs.
        raise RuntimeError('The picture-shape flags read back from the new file are not the ones that were meant. Nothing was saved.')
