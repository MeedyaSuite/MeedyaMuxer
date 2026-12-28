# Inspect HDR and edit HEVC HDR metadata without re-encoding the picture.
# Copyright © 2026 MWBM Partners. All rights reserved.

# What this file is for: the rules and byte-level editing used to inspect HDR (high dynamic range) video and to change
# its metadata without re-encoding the picture. It covers Dolby Vision, HDR10 (static mastering metadata) and HDR10+
# (dynamic metadata) in HEVC video.
# How it fits: src/engine/remux_helper.py calls this module to (1) classify a video stream from ffprobe data
# (analyze_stream), (2) decide which conversions are allowed (stream_blocker, eligibility, validate_ops), (3) build
# the Dolby Vision configuration and the dovi_tool generator settings, and (4) rewrite the samples of a stream-copied
# MP4 so RPU data (Dolby Vision per-frame metadata) and HDR10+ SEI messages (supplemental enhancement information) are
# added or removed while the compressed picture bytes stay identical (rewrite_mp4_samples, transform_sample,
# set_mp4_dovi_boxes, set_mp4_hdr_boxes).
# The external tools dovi_tool and hdr10plus_tool only generate metadata; this file does the sample edits itself so
# the sample count, order and timestamps stay exact.
# Useful references: ITU-T H.265 (https://www.itu.int/rec/T-REC-H.265) for NAL units and SEI, Dolby Vision overview
# (https://www.dolby.com/technologies/dolby-vision/), ffprobe (https://ffmpeg.org/ffprobe.html).
"""HDR analysis and Dolby Vision / HDR10+ conversion rules for copied HEVC video.

Pure logic: standard library only, importable without FFmpeg or the HDR tools.
External tools (dovi_tool, hdr10plus_tool) only make metadata. Samples are edited
here so sample count, order and timestamps stay exact.
"""
# Fraction: exact rational numbers, so values such as 24000/1001 frames per second or luminance fractions never suffer
# floating point error.
from fractions import Fraction
# hashlib: SHA-256 digest of the rewritten samples, returned so callers can prove what was written.
import hashlib
# Path: file paths as objects, used to open MP4 files.
from pathlib import Path
# re: regular expressions, used for emulation prevention and Annex B start codes.
import re
# struct: packs and unpacks fixed-size binary fields (big-endian numbers) in MP4 boxes.
import struct

# split_sei: reads the messages inside an HEVC SEI NAL unit (shared with the embedded captions code).
from embedded_captions import split_sei
# MP4 box helpers from library_metadata: atoms (read child boxes), box (build one box), encode_boxes (build many),
# find_boxes (scan a file), mp4_movie_index (locate the 'moov' box) and mp4_track_header (read a track's id).
from library_metadata import atoms, box, encode_boxes, find_boxes, mp4_movie_index, mp4_track_header
# video_preservation, imported as stereo_video: helpers that recognise stereoscopic and multiview video, which this
# module refuses to edit.
import video_preservation as stereo_video

# HEVC NAL unit type 62 (unspecified type UNSPEC62), which Dolby Vision uses to carry the RPU (reference processing
# unit: the per-frame Dolby Vision metadata).
RPU_NAL = 62
# NAL unit type 63 (UNSPEC63): the Dolby Vision enhancement layer unit.
EL_NAL = 63
# NAL unit type 39: a prefix SEI unit, where HDR10+ metadata lives.
PREFIX_SEI = 39
# NAL unit types 36 and 37: end of sequence and end of bitstream markers. A Dolby Vision RPU must be placed before
# them.
EOS_EOB = {36, 37}
# Start bytes of an HDR10+ SEI payload (ITU-T T.35 registered data): country code 0xB5 (USA), provider code 0x003C,
# provider oriented code 0x0001, application id 4 (SMPTE ST 2094-40).
HDR10PLUS_T35 = b'\xb5\x00\x3c\x00\x01\x04'
# The conversion names offered to the app and accepted by validate_ops.
# 'add-hdr10plus' (measured HDR10+, H5) and 'dv-from-measured' (Dolby Vision 8.1 from measured per-scene data, H6) were added with the measured routes.
ACTIONS = ('dv-from-hdr10plus', 'dv-from-hdr10', 'dv84-from-hlg', 'strip-dv', 'strip-hdr10plus', 'dv-to-81',
           'add-hdr10plus', 'dv-from-measured')
# Actions that are named in the interface but not yet available.
RESERVED_ACTIONS = ()
# The reason shown for a reserved action; #21 is the tracker issue for HLG to Dolby Vision 8.4.
RESERVED_REASON = 'Planned for HLG to Dolby Vision 8.4 (#21).'
# How many frames are sampled to look for per-frame HDR side data.
HDR_SAMPLE_FRAMES = 24
# MP4 sample-entry child box types that hold the Dolby Vision configuration: dvcC, dvvC and dvwC (which one depends on
# the profile; see dovi_box_type).
DOVI_BOX_TYPES = (b'dvcC', b'dvvC', b'dvwC')
# Allowed sources when generating Dolby Vision: none, HDR10+, plain HDR10, HLG (Dolby Vision 8.4, D-549) or 'measured'
# (Dolby Vision 8.1 from per-scene brightness measured by MeedyaMuxer itself, see hdr_measure.py).
GENERATE_SOURCES = (None, 'hdr10plus', 'hdr10', 'hlg', 'measured')


# ---------------------------------------------------------------- analysis

# Parse rational metadata without silently treating invalid data as a genuine zero.
# Convert a value to an exact Fraction, or None when it is missing, malformed or has a zero denominator.
def _fraction(value):
    # Fraction accepts ints, decimal text and 'n/d' text, and keeps the value exact (24000/1001 stays exact).
    try:
        # Malformed or missing data, or a zero denominator, becomes None so callers can tell 'unknown' from a genuine
        # zero.
        return Fraction(value)
    # The text could not be turned into a fraction.
    except (TypeError, ValueError, ZeroDivisionError):
        # Return None instead.
        return None


# Normalize optional numeric side data from FFprobe.
# Convert a value to an int, or None when it cannot be read.
def _int(value):
    # int() accepts numbers and numeric text such as '10' (ffprobe gives most numbers as text).
    try:
        # Missing or malformed values become None rather than an exception, because ffprobe fields are often absent.
        return int(value)
    # The value is missing or not a number.
    except (TypeError, ValueError):
        # Return None instead.
        return None


# Search both stream and sampled frame metadata for the requested side-data type.
# Generator that walks the stream-level side data first, then each sampled frame's side data, yielding (where it came
# from, item).
def _side_items(stream, frames):
    # Stream-level side data, for example the container's Dolby Vision record.
    for item in stream.get('side_data_list', []):
        # Tag each item 'stream' so the caller knows it came from the stream (the container), not from sampled frames.
        yield 'stream', item
    # Then every sampled frame, which can carry its own side data.
    for frame in frames:
        # Each sampled frame can carry its own side data; HDR10+ and Dolby Vision RPU data often appear only at frame
        # level.
        for item in frame.get('side_data_list', []):
            # Tag it 'frames'; analyze_stream only trusts frame-level Dolby Vision data when the container has no
            # record.
            yield 'frames', item


# Derive bit depth when FFprobe exposes it through pixel format rather than a numeric field.
# Work out the bit depth of a video stream. Returns an int (8, 10 or 12) or None when unknown.
def _bit_depth(stream):
    # Prefer the number ffprobe gives directly.
    depth = _int(stream.get('bits_per_raw_sample'))
    # A non-zero value is final.
    if depth:
        # A non-zero value is final; ffprobe reports 0 or nothing when it does not know.
        return depth
    # Otherwise look at the pixel format name (for example 'yuv420p10le'); '' when it is missing.
    pix_fmt = stream.get('pix_fmt') or ''
    # Check 12 before 10 so a name such as 'yuv420p12le' is not misread; '8' is never tested because plain names have
    # no digit.
    for bits in (12, 10):
        # Plain substring test on the pixel format name (for example '10' in 'yuv420p10le').
        if str(bits) in pix_fmt:
            # Report the depth that was found in the pixel format name.
            return bits
    # A named pixel format without 10 or 12 in it means 8-bit; no pixel format at all means the depth is unknown
    # (None).
    return 8 if pix_fmt else None


def analyze_stream(stream, frames, scan_complete):
    # Classify the HDR formats of one video stream. stream is ffprobe's stream dictionary, frames is a list of sampled
    # frame dictionaries (or None) and scan_complete says whether the frames were really sampled. Returns a dictionary
    # with the formats found, Dolby Vision details, mastering display and content light level figures and a short
    # summary text.
    """Classify the HDR formats of one video stream from ffprobe stream and frame data."""
    # Treat a missing frame list as empty.
    frames = frames or []
    # Start with nothing found: the Dolby Vision details dictionary, the HDR10+ flag, mastering display metadata and
    # content light level.
    dolby_vision, hdr10plus, mastering, content_light = None, False, None, None
    # Look at every side-data item from the stream and the frames.
    for origin, item in _side_items(stream, frames):
        # The side-data type name in lower case (casefold is a strong lower()); empty text when missing.
        kind = (item.get('side_data_type') or '').casefold()
        # The container's Dolby Vision configuration record (ffprobe name 'DOVI configuration record').
        if kind == 'dovi configuration record':
            # Copy the container's record into one dictionary: profile and level numbers and the compatibility id
            # (which kind of base layer the stream has).
            dolby_vision = {
                # Numbers go through _int so bad data becomes None instead of an error.
                'profile': _int(item.get('dv_profile')), 'level': _int(item.get('dv_level')),
                'compatibility': _int(item.get('dv_bl_signal_compatibility_id')),
                # RPU present and enhancement layer present flags, converted to True or False.
                'rpu': bool(item.get('rpu_present_flag')), 'el': bool(item.get('el_present_flag')),
                # The base layer is assumed present when its flag is missing (default 1); 'source' records that the
                # data came from the container.
                'bl': bool(item.get('bl_present_flag', 1)), 'source': 'container'}
        # Per-frame Dolby Vision data (an RPU) seen in frames, when there is no container record.
        elif origin == 'frames' and ('dolby vision' in kind or 'dovi' in kind):
            # Only use it when no record was found already.
            if dolby_vision is None:
                # From frame data alone the profile, level and compatibility are unknown; an RPU is present, there is
                # no enhancement layer and the base layer is assumed.
                dolby_vision = {'profile': None, 'level': None, 'compatibility': None,
                                'rpu': True, 'el': False, 'bl': True, 'source': 'frames'}
        # SMPTE ST 2094-40 data is HDR10+ (dynamic metadata); the name may also say HDR10+.
        elif '2094-40' in kind or 'hdr10+' in kind:
            # Mark HDR10+ as present; one match anywhere is enough.
            hdr10plus = True
        # Mastering display metadata (the display the video was graded on); only the first one counts.
        elif kind == 'mastering display metadata' and mastering is None and 'max_luminance' in item:
            # Maximum luminance as an exact fraction in nits.
            luminance = _fraction(item.get('max_luminance'))
            # Skip it when the value could not be read.
            if luminance is not None:
                # Keep the maximum luminance (an exact fraction in nits) and the minimum luminance.
                mastering = {'max_luminance': luminance,
                             # A missing or unreadable minimum luminance counts as 0.
                             'min_luminance': _fraction(item.get('min_luminance')) or Fraction(0)}
        # Content light level metadata: MaxCLL and MaxFALL; only the first one counts.
        elif kind == 'content light level metadata' and content_light is None:
            # MaxCLL is the brightest pixel in the video, in nits.
            content_light = {'max_cll': _int(item.get('max_content')) or 0,
                             # MaxFALL (maximum frame-average light level) is the highest frame-average brightness in
                             # nits; a missing value counts as 0.
                             'max_fall': _int(item.get('max_average')) or 0}

    # Set of every transfer characteristic seen in the stream and in the sampled frames (set union with |).
    transfers = {stream.get('color_transfer')} | {frame.get('color_transfer') for frame in frames}
    # smpte2084 is the PQ transfer function used by HDR10 and Dolby Vision.
    pq = 'smpte2084' in transfers
    # The Dolby Vision base-layer compatibility id, when there is a record.
    compatibility = dolby_vision['compatibility'] if dolby_vision else None
    # HLG (hybrid log-gamma) is the 'arib-std-b67' transfer, or Dolby Vision compatibility id 4.
    hlg = 'arib-std-b67' in transfers or compatibility == 4
    # The base layer is acceptable when there is no Dolby Vision, the id is unknown, or the id is 1 or 6, which the
    # code treats as an HDR10-compatible base.
    base_ok = dolby_vision is None or compatibility is None or compatibility in (1, 6)
    # HDR10 means PQ, BT.2020 colour primaries, mastering metadata, and a compatible base.
    hdr10 = bool(pq and stream.get('color_primaries') == 'bt2020' and mastering and base_ok)
    # Build the list of formats in a fixed order.
    formats = []
    # List 'dolby-vision' first because it is the most specific format.
    if dolby_vision:
        # List 'dolby-vision' first because it is the most specific format.
        formats.append('dolby-vision')
    # Then HDR10+, which is dynamic metadata on top of an HDR10 base.
    if hdr10plus:
        # Then HDR10+, which is dynamic metadata layered on an HDR10 base.
        formats.append('hdr10plus')
    # Then HDR10 when mastering metadata and a compatible base were found.
    if hdr10:
        # Plain HDR10 is only reported when its mastering metadata and a compatible base layer were found.
        formats.append('hdr10')
    # PQ without mastering metadata is reported as 'pq' instead.
    elif pq and base_ok:
        # PQ video without mastering metadata is reported as 'pq' so the user still sees it is HDR.
        formats.append('pq')
    # Then HLG, which can appear alongside other formats.
    if hlg:
        # HLG can be reported alongside the other formats (for example Dolby Vision 8.4).
        formats.append('hlg')
    # Nothing HDR found means standard dynamic range.
    if not formats:
        # Nothing HDR was found, so the stream is standard dynamic range.
        formats.append('sdr')
    # Gather everything into one analysis dictionary: stream number, codec, picture size, frame rate, bit depth,
    # colour fields, the formats, the details above and whether the frames were really scanned.
    analysis = {
        'stream': stream.get('index'), 'codec': stream.get('codec_name'),
        'width': stream.get('width'), 'height': stream.get('height'),
        'frame_rate': stream.get('avg_frame_rate') or stream.get('r_frame_rate'),
        'bit_depth': _bit_depth(stream), 'transfer': stream.get('color_transfer'),
        'primaries': stream.get('color_primaries'), 'matrix': stream.get('color_space'),
        # 'tv' (limited) or 'pc' (full) range; missing counts as limited when the brightness is measured.
        'color_range': stream.get('color_range'),
        'formats': formats, 'dolby_vision': dolby_vision, 'hdr10plus': hdr10plus,
        'mastering': mastering, 'content_light': content_light,
        # scan says whether frame-level data was really sampled; eligibility() uses it to refuse conversions that need
        # confirmed frame data.
        'scan': 'frames' if scan_complete else 'stream-only'}
    # Add the short text summary that the app shows.
    analysis['summary'] = summary_text(analysis)
    # Return the analysis dictionary used by the rest of this module and by remux_helper.py.
    return analysis


# Describe the detected profile and base compatibility for inspection.
# Describe the Dolby Vision profile for display, for example 'Dolby Vision 8.1' or 'Dolby Vision 7.6 (enhancement
# layer)'.
def dolby_vision_label(dolby_vision):
    # No record, or no profile: say the profile is unknown.
    if not dolby_vision or dolby_vision.get('profile') is None:
        # Say plainly that the profile is not known rather than guessing a number.
        return 'Dolby Vision (profile unknown)'
    # Profile number and base compatibility id.
    profile, compatibility = dolby_vision['profile'], dolby_vision.get('compatibility')
    # Start the label with the profile number, for example 'Dolby Vision 8'.
    label = f'Dolby Vision {profile}'
    # A non-zero compatibility id is appended after a dot.
    if compatibility:
        # Append the base-layer compatibility id after a dot, giving names such as 'Dolby Vision 8.1'.
        label += f'.{compatibility}'
    # An enhancement layer is flagged in brackets.
    if dolby_vision.get('el'):
        # Flag an enhancement layer so the user can see the stream has two layers.
        label += ' (enhancement layer)'
    # Return the finished text, for example 'Dolby Vision 8.1'.
    return label


# Combine detected formats into a short track description.
# Turn the list of formats into text such as 'Dolby Vision 8.1 · HDR10+ · HLG'.
def summary_text(analysis):
    # Display names for the formats other than Dolby Vision.
    names = {'hdr10plus': 'HDR10+', 'hdr10': 'HDR10', 'pq': 'PQ HDR (no mastering metadata)',
             'hlg': 'HLG', 'sdr': 'SDR'}
    # List comprehension: Dolby Vision gets the detailed label from dolby_vision_label, every other format name is
    # looked up in the table above.
    parts = [dolby_vision_label(analysis['dolby_vision']) if name == 'dolby-vision' else names[name]
             for name in analysis['formats']]
    # Join with a middle dot, for example 'Dolby Vision 8.1 · HDR10+ · HLG'.
    return ' · '.join(parts)


# ---------------------------------------------------------------- eligibility

# The reason given when the enhancement layer is held in a second video track.
DUAL_TRACK_BLOCKER = 'Dual-track Dolby Vision layout is not supported.'


# Decide whether a stream cannot be changed and return the reason as text, or None when it can. stream and movie are
# ffprobe dictionaries; mkv_signal is (set of EBML element ids found, track relationships) for Matroska files or None.
def stream_blocker(stream, movie, mkv_signal=None):
    """Return a reason this stream cannot be changed, or None."""
    # The editing code understands HEVC NAL units only; H.264 and others are refused.
    if stream.get('codec_name') != 'hevc':
        # Reason shown to the user in the interface.
        return 'Dolby Vision and HDR10+ changes support HEVC only.'
    # Cover art is stored as a video stream.
    if stream.get('disposition', {}).get('attached_pic'):
        # Cover art is stored as a video stream in some containers; it is not real video.
        return 'Cover art is not video.'
    # Stereoscopic video: a stereo_mode tag or Stereo 3D side data.
    if stereo_video.stereo_mode(stream) or stereo_video.stereo_data(stream):
        # Stereoscopic (3D) and multiview video would lose a view if edited this way, so it is refused.
        return 'Stereoscopic and multiview video is not supported.'
    # Dolby Vision 'dvh1' sample entries are treated as multiview and are not supported.
    if stream.get('codec_tag_string') == 'dvh1':
        # An ordinary one-view profile 5 file also uses the dvh1 tag: say what it really is (D-551), not "multiview".
        record = next((item for item in stream.get('side_data_list', []) if item.get('side_data_type') == 'DOVI configuration record'), None)
        # Real two-view video (several view ids or a multilayer flag) keeps the multiview refusal below.
        one_view = len(str(stream.get('view_ids_available', '')).split(',')) <= 1 and not stream.get('disposition', {}).get('multilayer', 0)
        # Profile 5 with a single view.
        if record is not None and one_view and _int(record.get('dv_profile')) == 5:
            # Refuse with the true reason: profile 5 keeps its own colours, and converting it is left to MeedyaConverter.
            return 'Dolby Vision profile 5 uses its own colours; converting it is left to MeedyaConverter.'
        # Dolby Vision 'dvh1' sample entries are treated as multiview and are not supported (same check as
        # is_multiview, with a more specific message).
        # NOTE: is_multiview() below already treats codec tag dvh1 as multiview, so this check is redundant apart from
        # giving a more specific message.
        return 'Dolby Vision "dvh1" sample entries are treated as multiview and are not supported.'
    # Other multiview markers (view ids, multiview profile names) also rule the stream out.
    if stereo_video.is_multiview(stream):
        # Refuse: the same message as for stereo, because multiview streams have more than one view.
        return 'Stereoscopic and multiview video is not supported.'
    # A stream marked as dependent is part of a two-track Dolby Vision layout.
    if stream.get('disposition', {}).get('dependent'):
        # Dual-track Dolby Vision keeps the enhancement layer in a second video track, which this editing cannot
        # handle.
        return DUAL_TRACK_BLOCKER
    # Check the other video streams too: the dependent track may be a different stream.
    for other in movie.get('streams', []):
        # Another video stream in the same file is marked as the dependent (enhancement) track of this one.
        if (other is not stream and other.get('codec_type') == 'video'
                and other.get('disposition', {}).get('dependent')):
            # Refuse: the dual-track layout is not supported.
            return DUAL_TRACK_BLOCKER
    # Interlaced video is not supported; progressive and unknown are fine.
    if stream.get('field_order') not in (None, 'progressive', 'unknown'):
        # Refuse: interlaced pictures are not handled by this code.
        return 'Interlaced video is not supported.'
    # For Matroska files, extra signals were read from the container.
    if mkv_signal is not None:
        # Unpack the pair: element ids and track relationships.
        fields, relationships = mkv_signal
        # EBML ids 0x53B8 (stereo mode), 0x53B9 (old stereo mode) and 0x7670 (projection) or any track relationship
        # block this change.
        if any(key in fields for key in (0x53b8, 0x53b9, 0x7670)) or relationships:
            # Refuse: the file carries Matroska stereo, projection or track relationship data that a copy would not
            # preserve.
            return 'Video with Matroska stereo, projection or track relationships is not supported.'
    # The change supports 10-bit video only.
    if (_bit_depth(stream) or 0) != 10:
        # Dolby Vision profile 8.1 and HDR10+ generation here is only defined for 10-bit video.
        return 'Only 10-bit video is supported.'
    # HEVC profile must be Main 10 when ffprobe names one.
    if stream.get('profile') and stream['profile'] != 'Main 10':
        # The conversions are only tested with HEVC Main 10; other profiles (for example Main 4:4:4) are refused.
        return 'Only HEVC Main 10 video is supported.'
    # No blocker found: the stream can be changed.
    return None


# Plain-English reasons the Dolby Vision 7 to 8.1 choice is greyed out (#582, D-429).
TO81_REASONS = {
    'none': 'This video has no Dolby Vision.',
    'unknown': 'The Dolby Vision profile of this video could not be read.',
    'no-rpu': 'This Dolby Vision video carries no per-picture data to convert.',
    'p5': ('Dolby Vision 5 stores its picture in Dolby\'s own colour format, so changing only the data would show wrong '
           'colours. Converting it means re-encoding the video, which is not offered yet.'),
    'p81': 'This video is already Dolby Vision 8.1.',
    'p82': 'Dolby Vision 8.2 is not changed to 8.1: its base picture is not an HDR10 picture.',
    'p84': ('Dolby Vision 8.4 has an HLG picture underneath, so it cannot become 8.1 without changing the picture '
            '(HLG to Dolby Vision 8.4 is tracked in #21).'),
    'p20': 'Dolby Vision 20 holds two-view spatial video, and no conversion to 8.1 exists for it.',
    'old': 'Dolby Vision 4, 9 and 10 are not changed to 8.1.',
    'other': 'Only Dolby Vision 7 is changed to 8.1.',
    'p7-base': ('This Dolby Vision 7 video does not have the base picture that changing to 8.1 needs (an HDR10 base, '
                'compatibility 6), so it is not changed.'),
    'split-layer': ('This file has another video track that may be the Dolby Vision second layer. Changing it to 8.1 is not '
                    'supported, so it is left as it is.'),
    'dual-stream': ('This Dolby Vision 7 video is held in two separate streams (a base picture and an extra-detail '
                    'picture). Changing it to 8.1 is not offered for that layout yet.'),
}


def to81_decision(dolby_vision):
    # Decide whether Dolby Vision 7 to 8.1 is allowed for a Dolby Vision record. Returns (ok, reason).
    # No record at all.
    if not dolby_vision:
        # Nothing to convert.
        return False, TO81_REASONS['none']
    # The profile number and the base compatibility id.
    profile, compatibility = dolby_vision.get('profile'), dolby_vision.get('compatibility')
    # Without a number nothing safe can be said.
    if profile is None:
        # The record came from frame data only.
        return False, TO81_REASONS['unknown']
    # Profile 7: the one profile this changes, provided the per-picture data is there.
    if profile == 7:
        # Two separate streams (the base layer is not in this stream): not offered.
        if not dolby_vision.get('bl', True):
            return False, TO81_REASONS['dual-stream']
        # The base picture must be HDR10 compatible (compatibility 6); anything else is refused up front.
        if compatibility != 6:
            return False, TO81_REASONS['p7-base']
        # The conversion rewrites the per-picture data, so it must exist.
        return (True, '') if dolby_vision.get('rpu', True) else (False, TO81_REASONS['no-rpu'])
    # Profile 5: wrong colours without a re-encode.
    if profile == 5:
        # Refused for now.
        return False, TO81_REASONS['p5']
    # Profile 8: say which kind.
    if profile == 8:
        # 8.1 is the target already; 8.2 and 8.4 are not converted.
        return False, TO81_REASONS.get({1: 'p81', 2: 'p82', 4: 'p84'}.get(compatibility), TO81_REASONS['other'])
    # Two-view spatial video.
    if profile == 20:
        # No dovi_tool mode exists for it.
        return False, TO81_REASONS['p20']
    # The old profiles.
    if profile in (4, 9, 10):
        # Not converted.
        return False, TO81_REASONS['old']
    # Anything else.
    return False, TO81_REASONS['other']


# The picture area (width times height) of an analysed track, or 0 when it is unknown.
def _area(analysis):
    """Width x height of an analysis dict."""
    return (analysis.get('width') or 0) * (analysis.get('height') or 0)


# Finds the video tracks whose Dolby Vision 7 to 8.1 change must be refused because the file looks like a base picture and a separate second-layer track (D-437).
# Input: analyses (list of analysis dicts of the file's video tracks, in track order; each has width, height, dolby_vision and eligible). Output: set of track positions (indexes in the list) to refuse. Pure: it changes nothing.
def split_layer_tracks(analyses):
    """Positions in `analyses` that look like one half of a base layer + separate second layer pair."""
    refused = set()
    # One video track alone is never half of a pair.
    if len(analyses) < 2:
        return refused
    for position, analysis in enumerate(analyses):
        record = analysis.get('dolby_vision') or {}
        # A track without Dolby Vision has nothing to refuse.
        if not record:
            continue
        size = (analysis.get('width'), analysis.get('height'))
        # (a) another video track in the file has a different frame size: an enhancement layer is usually smaller than its base picture.
        # Only an HEVC track that is not larger than this one can be its second layer (D-438): a different codec (an H.264 angle, a
        # motion-JPEG preview) or a bigger picture is an unrelated track. Tracks of the same size are also unrelated, so several
        # same-size tracks that each carry their own Dolby Vision stay allowed.
        different = any(other.get('codec') == 'hevc' and (other.get('width'), other.get('height')) != size
                        and _area(other) <= _area(analysis) for k, other in enumerate(analyses) if k != position)
        # (b) this track carries the second layer without a base layer, or it is a later track with Dolby Vision data beside a first track without any.
        second_layer_only = bool(record) and record.get('el') and record.get('bl') is False
        data_beside_plain_first = bool(record) and position > 0 and not analyses[0].get('dolby_vision')
        if different or second_layer_only or data_beside_plain_first:
            refused.add(position)
    return refused


# Takes the Dolby Vision 7 to 8.1 choice away from tracks that look like half of a base layer + second layer pair, and says why.
# Input: analyses (dict of stream index to analysis dict, as the worker builds it). Output: none; it marks the analyses (split_layer) and recomputes their eligible set and reasons.
def refuse_split_layer_81(analyses):
    """Apply split_layer_tracks to a whole file's analyses."""
    ordered = [analyses[key] for key in sorted(analyses)]
    for position in split_layer_tracks(ordered):
        analysis = ordered[position]
        # Only tracks that were going to be offered need the mark; the mark is kept so that validate_ops refuses the job too.
        if 'dv-to-81' in analysis['eligible']:
            analysis['split_layer'] = True
            analysis['eligible'], analysis['reasons'] = eligibility(analysis, analysis.get('blocker'))


# Says why the brightness of this video cannot be measured (the pictures are read as BT.2020 non-constant-luminance, 10-bit PQ),
# or returns None when it can. A matrix other than bt2020nc is refused because the colour conversion would be wrong; a missing
# colour range counts as limited, as players treat it. Input: analysis. Output: a sentence or None.
def measure_blocker(analysis):
    """Reason the brightness cannot be measured, or None."""
    # The colour matrix must be BT.2020 non-constant luminance.
    if analysis.get('matrix') != 'bt2020nc':
        return 'The brightness can only be measured on BT.2020 video (colour matrix bt2020nc).'
    # The conversion is written for 10-bit pictures.
    if analysis.get('bit_depth') != 10:
        return 'The brightness can only be measured on 10-bit video.'
    # PQ pictures only.
    if analysis.get('transfer') != 'smpte2084':
        return 'The brightness can only be measured on a PQ (HDR10) picture.'
    return None


# Whether the video is full range (colour_range pc). Anything else, including a missing value, is limited range.
def is_full_range(analysis):
    """True only for an explicit full-range video."""
    return analysis.get('color_range') == 'pc'


def eligibility(analysis, blocker=None):
    # Work out which conversion actions are allowed for an analysed stream. Returns (set of allowed action names,
    # dictionary of action to the reason it is unavailable). blocker is a reason from stream_blocker, or None.
    """Return (eligible action set, {action: reason for actions that are unavailable})."""
    # A blocker disables every real action with the same reason.
    reasons = {action: blocker for action in ACTIONS} if blocker else {}
    # The two-streams layout of profile 7 gets the plain reason written for the Dolby Vision 7 to 8.1 choice.
    if blocker == DUAL_TRACK_BLOCKER:
        reasons['dv-to-81'] = TO81_REASONS['dual-stream']
    # The reserved actions always carry their own reason.
    reasons.update({action: RESERVED_REASON for action in RESERVED_ACTIONS})
    # With a blocker nothing is allowed.
    if blocker:
        # Return an empty set and the reason for every action.
        return set(), reasons
    # The formats found and the Dolby Vision details.
    formats, dolby_vision = analysis['formats'], analysis['dolby_vision']
    # Content light level figures (empty when none).
    light = analysis.get('content_light') or {}
    # Did the frame scan really happen?
    complete = analysis.get('scan') == 'frames'
    # The set of allowed actions, filled by decide() below.
    eligible = set()

    # decide() is defined below: it adds an action to the allowed set, or records the reason the action is
    # unavailable.
    # Record a supported operation or the reason it should be disabled.
    def decide(action, ok, reason):
        # The action can be done: mark it as eligible.
        if ok:
            # Record the action as eligible.
            eligible.add(action)
        else:
            # Record why the action is disabled.
            reasons[action] = reason

    # The reason shown when frame sampling failed.
    scan_reason = 'The frames could not be sampled, so the metadata could not be confirmed.'
    # HDR10+ to Dolby Vision needs HDR10+ metadata, no Dolby Vision yet, HDR10 mastering information and a completed
    # frame scan.
    decide('dv-from-hdr10plus', 'hdr10plus' in formats and dolby_vision is None and 'hdr10' in formats
           and complete,
           'This video already has Dolby Vision.' if dolby_vision else
           (scan_reason if 'hdr10plus' in formats and not complete else
            'Needs HDR10+ metadata with HDR10 mastering information.'))
    # HDR10 to Dolby Vision needs HDR10, no Dolby Vision, no HDR10+ (that route is better), non-zero MaxCLL and
    # MaxFALL and a completed frame scan.
    decide('dv-from-hdr10', 'hdr10' in formats and dolby_vision is None and 'hdr10plus' not in formats
           and bool(light.get('max_cll')) and bool(light.get('max_fall')) and complete,
           'This video already has Dolby Vision.' if dolby_vision else
           ('HDR10+ metadata is present. Use HDR10+ to Dolby Vision.' if 'hdr10plus' in formats else
            (scan_reason if not complete else
             'Needs HDR10 mastering metadata with MaxCLL and MaxFALL.')))
    # HLG to Dolby Vision 8.4 (D-549): an HLG picture in BT.2020 colours with no Dolby Vision and no HDR10+ yet, and a
    # completed frame scan. No mastering data is needed (HLG has none); the picture itself is never changed.
    decide('dv84-from-hlg', 'hlg' in formats and analysis.get('primaries') == 'bt2020' and dolby_vision is None
           and 'hdr10plus' not in formats and complete,
           'This video already has Dolby Vision.' if dolby_vision else
           (scan_reason if 'hlg' in formats and not complete else
            ('HDR10+ cannot sit on an HLG picture.' if 'hdr10plus' in formats else
             'Needs an HLG video with BT.2020 colours.')))
    # Dolby Vision 8.1 from measured per-scene brightness (H6): an HDR10 picture with no Dolby Vision and no HDR10+ (that route
    # is better), a completed scan and a picture that can be measured. MaxCLL and MaxFALL are not needed: they are measured.
    measure_reason = measure_blocker(analysis)
    decide('dv-from-measured', 'hdr10' in formats and dolby_vision is None and 'hdr10plus' not in formats and complete
           and measure_reason is None,
           'This video already has Dolby Vision.' if dolby_vision else
           ('HDR10+ metadata is present. Use HDR10+ to Dolby Vision.' if 'hdr10plus' in formats else
            (scan_reason if 'hdr10' in formats and not complete else
             (measure_reason if 'hdr10' in formats and measure_reason else 'Needs an HDR10 video.'))))
    # HDR10+ added by measuring (H5): an HDR10 picture without HDR10+, a completed scan and a picture that can be measured; Dolby
    # Vision may be absent, profile 8 with an HDR10 base (8.1), or profile 7 (which must be changed to 8.1 in the same job).
    plus_dv = dolby_vision
    if plus_dv is None:
        plus_dv_ok, plus_dv_reason = True, ''
    elif plus_dv.get('profile') == 8 and plus_dv.get('compatibility') == 1:
        plus_dv_ok, plus_dv_reason = True, ''
    elif plus_dv.get('profile') == 7:
        plus_dv_ok, plus_dv_reason = to81_decision(plus_dv)
        # A half of a base-and-second-layer pair cannot be converted, so HDR10+ is refused with it.
        if plus_dv_ok and analysis.get('split_layer'):
            plus_dv_ok, plus_dv_reason = False, TO81_REASONS['split-layer']
    else:
        plus_dv_ok, plus_dv_reason = False, 'HDR10+ can only be added to Dolby Vision 8.1 or to profile 7 changed to 8.1.'
    decide('add-hdr10plus', 'hdr10' in formats and 'hdr10plus' not in formats and complete and measure_reason is None and plus_dv_ok,
           'This video already has HDR10+.' if 'hdr10plus' in formats else
           (scan_reason if not complete else
            (hdr10plus_base_refusal(analysis) if hdr10plus_base_refusal(analysis) and 'hdr10' not in formats else
             ('Needs an HDR10 video.' if 'hdr10' not in formats else
              (measure_reason if measure_reason else plus_dv_reason)))))
    # The profile number of the existing Dolby Vision record, if any.
    profile = dolby_vision['profile'] if dolby_vision else None
    # Its base-layer compatibility id (1 and 6 are the ones the code treats as HDR10 compatible).
    compatibility = dolby_vision['compatibility'] if dolby_vision else None
    # A Dolby Vision removal is safe for profile 7 or 8 with an HDR10-compatible base (leaves HDR10), and for profile 8
    # compatibility 2 (SDR base, leaves SDR) and 4 (HLG base, leaves HLG): the base picture is kept as it is.
    decide('strip-dv', (profile in (7, 8) and compatibility in (1, 6)) or (profile == 8 and compatibility in (2, 4)),
           'No Dolby Vision metadata.' if not dolby_vision else
           'Only profile 7 or 8 with an HDR10, SDR or HLG base can be removed safely.')
    # Removing HDR10+ needs HDR10+ present.
    decide('strip-hdr10plus', 'hdr10plus' in formats,
           scan_reason if not complete else 'No HDR10+ metadata.')
    # Changing Dolby Vision 7 to 8.1 (#582, D-429): only profile 7 qualifies; every other profile gets its own plain reason.
    decide('dv-to-81', *to81_decision(dolby_vision))
    # A track found to be half of a base layer + separate second layer pair is refused too (D-437; set by refuse_split_layer_81).
    if analysis.get('split_layer') and 'dv-to-81' in eligible:
        eligible.discard('dv-to-81')
        reasons['dv-to-81'] = TO81_REASONS['split-layer']
    # Return the allowed actions and the reason for every action that is not allowed.
    return eligible, reasons


# ---------------------------------------------------------------- operations

def normalize_ops(item):
    # Check one job entry from the app and return the operations dictionary {'generate', 'strip_dolby_vision',
    # 'strip_hdr10plus'}. Raises ValueError for a wrong shape or value.
    """Validate one job item and return the operations dict."""
    # The entry must be a dictionary (an object in JSON).
    if not isinstance(item, dict):
        # Reject anything but a JSON object, with a message the app can show.
        raise ValueError('Each hdr_streams entry must be an object.')
    # Which source to generate Dolby Vision from, or None.
    generate = item.get('generate_dolby_vision')
    # Only the known sources are accepted.
    if generate not in GENERATE_SOURCES:
        # Reject unknown values; !r in the f-string prints the value with its quotes so spaces are visible.
        raise ValueError(f'Unknown generate_dolby_vision value {generate!r}.')
    # Start the result with the generate choice.
    ops = {'generate': generate}
    # The two yes/no strip switches.
    for key in ('strip_dolby_vision', 'strip_hdr10plus'):
        # A missing switch means False.
        value = item.get(key, False)
        # Only real true or false values are accepted; text such as 'yes' or the number 1 is rejected so a typo cannot
        # silently enable a change.
        if not isinstance(value, bool):
            # Stop with a message that names the offending key.
            raise ValueError(f'{key} must be true or false.')
        # Store the validated switch in the result.
        ops[key] = value
    # Dolby Vision 7 to 8.1 (#582): a yes/no choice, plus whether the person approved losing a full second layer (FEL).
    # add_hdr10plus (H5): add HDR10+ made from the measured brightness of each scene.
    for key, name in (('convert_dolby_vision_81', 'to81'), ('accept_fel_loss', 'accept_fel'), ('add_hdr10plus', 'add_plus')):
        # A missing switch means False; only real true or false is accepted.
        value = item.get(key, False)
        if not isinstance(value, bool):
            raise ValueError(f'{key} must be true or false.')
        ops[name] = value
    # Return the checked operations dictionary used by the rest of this module.
    return ops


# Tell callers whether the requested operations require any HDR rewrite.
# Return True when at least one HDR change is requested.
def ops_active(ops):
    # bool() of the 'or' chain: True when any Dolby Vision source is chosen or either strip switch is on.
    return bool(ops['generate'] or ops['strip_dolby_vision'] or ops['strip_hdr10plus'] or ops.get('to81') or ops.get('level5')
                or ops.get('add_plus'))


# Require every requested action to be eligible for the inspected stream.
# Raise ValueError unless every requested action is allowed for this stream. The error message names the stream
# summary, the reason and the action.
def validate_ops(analysis, ops, blocker=None):
    # Which actions are allowed and why the others are not.
    eligible, reasons = eligibility(analysis, blocker)

    # Reject a requested operation with the stream’s actual eligibility reason.
    # Raise for one action that is not allowed.
    def require(action):
        # Only act when the action is missing from the allowed set.
        if action not in eligible:
            # Message: the stream summary, the reason (or 'not eligible') and the action name in brackets.
            raise ValueError(f'{analysis.get("summary", "Video")}: {reasons.get(action, "not eligible")}'
                             f' ({action})')

    # Making and removing Dolby Vision in one pass makes no sense.
    if ops['generate'] and ops['strip_dolby_vision']:
        # Reject the combination before looking at individual actions.
        raise ValueError('Generating and removing Dolby Vision cannot be combined.')
    # Level 5 (#618, D-466) is only added to video that already has Dolby Vision, and not together with adding or removing it.
    if ops.get('level5'):
        # Added or removed Dolby Vision in the same run.
        if ops['generate'] or ops['strip_dolby_vision']:
            raise ValueError('Level 5 cannot be combined with adding or removing Dolby Vision.')
        # There must be Dolby Vision already, and profile 7 needs the 8.1 change.
        profile = (analysis.get('dolby_vision') or {}).get('profile')
        if 'dolby-vision' not in analysis.get('formats', []):
            raise ValueError('This video has no Dolby Vision. Level 5 is only added to video that already has it.')
        if profile == 7 and not ops.get('to81'):
            raise ValueError('Choose Change Dolby Vision 7 to 8.1 as well, or leave this off.')
    # Changing 7 to 8.1 rewrites Dolby Vision, so it cannot be combined with adding or removing it.
    if ops.get('to81') and (ops['generate'] or ops['strip_dolby_vision']):
        raise ValueError('Changing Dolby Vision 7 to 8.1 cannot be combined with adding or removing Dolby Vision.')
    # The conversion needs its own action to be allowed (profile 7 and so on).
    if ops.get('to81'):
        require('dv-to-81')
    # Generate from HDR10+ needs that action to be allowed.
    if ops['generate'] == 'hdr10plus':
        # require() raises ValueError with the reason when this action is not eligible.
        require('dv-from-hdr10plus')
    # Generate from HDR10 needs its action.
    elif ops['generate'] == 'hdr10':
        # Same check for the HDR10 route.
        require('dv-from-hdr10')
    # Generate from HLG needs its action (Dolby Vision 8.4).
    elif ops['generate'] == 'hlg':
        # Same check for the HLG route.
        require('dv84-from-hlg')
    # Dolby Vision 8.1 from measured data needs its action.
    if ops['generate'] == 'measured':
        require('dv-from-measured')
    # Adding measured HDR10+ (H5, D-552): never with a removal, never on an HLG or SDR base, and a profile 7 film needs the 8.1 change.
    if ops.get('add_plus'):
        # Adding and removing in one pass makes no sense.
        if ops['strip_hdr10plus'] or ops['strip_dolby_vision']:
            raise ValueError('Adding HDR10+ cannot be combined with removing HDR10+ or Dolby Vision.')
        # HDR10+ is never put on an HLG (or SDR) base: HDR10+ describes a PQ picture (D-550, D-552).
        if hdr10plus_base_refusal(analysis):
            raise ValueError(f'{analysis.get("summary", "Video")}: {hdr10plus_base_refusal(analysis)}')
        # The action must be allowed (HDR10, no HDR10+, measurable, compatible Dolby Vision).
        require('add-hdr10plus')
        # A profile 7 film must be changed to 8.1 in the same job (HDR10+ is not added next to a second layer).
        if (analysis.get('dolby_vision') or {}).get('profile') == 7 and not ops.get('to81'):
            raise ValueError('Choose Change Dolby Vision 7 to 8.1 as well, or leave HDR10+ off.')
    # Removing Dolby Vision needs strip-dv.
    if ops['strip_dolby_vision']:
        # Same check for removing Dolby Vision.
        require('strip-dv')
    # Removing HDR10+ needs strip-hdr10plus.
    if ops['strip_hdr10plus']:
        # Same check for removing HDR10+.
        require('strip-hdr10plus')


# Say why HDR10+ cannot be added to this picture, or return None when it can. HDR10+ describes a PQ (HDR10) picture, so an
# HLG base, an SDR base or a Dolby Vision base that is not HDR10 compatible is refused.
def hdr10plus_base_refusal(analysis):
    # The Dolby Vision record and the transfer (picture brightness curve) of the video.
    dolby_vision, transfer = analysis.get('dolby_vision'), analysis.get('transfer')
    # Compatibility id of the Dolby Vision base, if any.
    compatibility = dolby_vision.get('compatibility') if dolby_vision else None
    # HLG: by transfer, by format, or by Dolby Vision 8.4.
    if 'hlg' in analysis.get('formats', []) or transfer == 'arib-std-b67' or compatibility == 4:
        return 'HDR10+ cannot be added to an HLG picture.'
    # SDR base (Dolby Vision 8.2, or plain SDR).
    if compatibility == 2 or 'sdr' in analysis.get('formats', []):
        return 'HDR10+ cannot be added to an SDR picture.'
    # Anything else needs a PQ picture.
    if transfer != 'smpte2084' and 'hdr10' not in analysis.get('formats', []) and 'pq' not in analysis.get('formats', []):
        return 'HDR10+ needs an HDR10 (PQ) picture.'
    return None


# Return external tools only for operations that generate Dolby Vision.
# Return the set of external programs that must be installed for these operations; only generating Dolby Vision needs
# any.
def required_tools(ops):
    # Dictionary lookup keyed by the generate choice; .get returns an empty set when nothing is generated, because
    # stripping needs no external tool.
    needed = {'hdr10plus': {'hdr10plus_tool', 'dovi_tool'}, 'hdr10': {'dovi_tool'}, 'hlg': {'dovi_tool'},
              'measured': {'dovi_tool'}}.get(ops['generate'], set())
    # Adding measured HDR10+ is checked afterwards with hdr10plus_tool (an independent reader of the written messages).
    if ops.get('add_plus'):
        needed = needed | {'hdr10plus_tool'}
    # Changing 7 to 8.1 and adding Level 5 both run dovi_tool's editor.
    return needed | {'dovi_tool'} if (ops.get('to81') or ops.get('level5')) else needed


# Describe which formats should remain after the requested operations.
# Predict the HDR formats the output will have after the operations, without changing the input. Returns a dictionary
# with formats, the predicted Dolby Vision record and what it was generated from.
def predicted_result(analysis, ops):
    # Copy the list so the analysis itself is not changed.
    formats = list(analysis['formats'])
    # Current Dolby Vision details.
    dolby_vision = analysis['dolby_vision']
    # The requested generate source.
    generated = ops['generate']
    # Generating adds Dolby Vision.
    if generated:
        # Put 'dolby-vision' first and keep the other names in order without listing it twice.
        formats = ['dolby-vision'] + [name for name in formats if name != 'dolby-vision']
        # A generated stream is Dolby Vision profile 8, compatibility 1 (an HDR10-compatible base layer), with an RPU,
        # no enhancement layer and a base layer.
        # HLG gives Dolby Vision 8.4 (compatibility 4); every other source gives 8.1.
        dolby_vision = {'profile': 8, 'compatibility': 4 if generated == 'hlg' else 1, 'level': None, 'rpu': True,
                        'el': False, 'bl': True, 'source': 'generated'}
    # Changing 7 to 8.1: still Dolby Vision, now profile 8 with an HDR10-compatible base, no second layer.
    converted = bool(ops.get('to81'))
    if converted:
        dolby_vision = {'profile': 8, 'compatibility': 1, 'level': (dolby_vision or {}).get('level'), 'rpu': True,
                        'el': False, 'bl': True, 'source': 'converted'}
    # Adding measured HDR10+ puts 'hdr10plus' after Dolby Vision (when that is listed) and before HDR10.
    if ops.get('add_plus') and 'hdr10plus' not in formats:
        formats.insert(1 if formats and formats[0] == 'dolby-vision' else 0, 'hdr10plus')
    # Removing Dolby Vision drops it from the list.
    if ops['strip_dolby_vision']:
        # Drop 'dolby-vision' from the predicted formats (the list comprehension keeps the rest in order).
        formats = [name for name in formats if name != 'dolby-vision']
        # No Dolby Vision details remain.
        dolby_vision = None
        # An SDR video with only a Dolby Vision 8.2 record is plain SDR once it is removed.
        if not formats:
            formats = ['sdr']
    # Removing HDR10+ drops it from the list.
    if ops['strip_hdr10plus']:
        # Drop 'hdr10plus' from the predicted formats.
        formats = [name for name in formats if name != 'hdr10plus']
    # Return the prediction: remux_helper.py uses it for the track title and the job summary.
    result = {'formats': formats, 'dolby_vision': dolby_vision, 'generated_from': generated}
    # Say that the Dolby Vision came from a profile 7 conversion (only added when it applies).
    if converted:
        result['converted_from'] = 7
    return result


def title_variants(result):
    # Translate the formats of a result into the variant names used by video_track_title in remux_helper.py. Returns a
    # list of names.
    """Variant names in the vocabulary of video_track_title."""
    # Formats the result is predicted to have.
    formats = result['formats']
    # Collects the names in display order.
    variants = []
    # Dolby Vision is named first when present.
    if 'dolby-vision' in formats:
        # Add the name Dolby Vision.
        variants.append('Dolby Vision')
    # HDR10+ is named in preference to plain HDR because it already implies an HDR10 base.
    if 'hdr10plus' in formats:
        # Add the name HDR10+.
        variants.append('HDR10+')
    # Plain HDR10 or PQ without extras is shown as just 'HDR'.
    elif 'hdr10' in formats or 'pq' in formats:
        # Add the plain name HDR.
        variants.append('HDR')
    # HLG can be listed together with the others.
    if 'hlg' in formats:
        # Add the name HLG.
        variants.append('HLG')
    # Return the names for the track title.
    return variants


# Format requested changes and state which HDR formats the output is expected to retain.
# Format the requested changes for the job summary, for example 'Dolby Vision 8.1 from HDR10+' or 'Remove Dolby Vision
# (Keep HDR10+)'. analysis is optional and lets the text say which format remains. Returns text.
def describe_ops(ops, analysis=None):
    # The phrases that are joined at the end.
    parts = []
    # Generating Dolby Vision: say which source the metadata is made from; the result is always Dolby Vision 8.1.
    if ops['generate']:
        # Name the source the metadata is made from.
        parts.append({'hdr10plus': 'Dolby Vision 8.1 from HDR10+', 'hlg': 'Dolby Vision 8.4 from HLG',
                      'measured': 'Dolby Vision 8.1 from measured scenes'}.get(
            ops['generate'], 'Dolby Vision 8.1 from HDR10'))
    # Changing 7 to 8.1.
    if ops.get('to81'):
        parts.append('Dolby Vision 7 to 8.1')
    # Level 5 picture-area data (#618, D-466).
    if ops.get('level5'):
        parts.append('Dolby Vision Level 5')
    # HDR10+ made by measuring each scene (H5).
    if ops.get('add_plus'):
        parts.append('HDR10+ from measured scenes')
    # Removing Dolby Vision with an analysis gives a more precise sentence that says what stays.
    if ops['strip_dolby_vision'] and analysis is not None:
        # Both removals requested: only the HDR10 base layer stays.
        if ops['strip_hdr10plus']:
            # Return this sentence at once; it covers both removals.
            return 'Remove Dolby Vision and HDR10+ (Keep HDR10 Base)'
        # What remains after removal: HDR10+ when it is present, otherwise the HDR10 base layer.
        compat = (analysis.get('dolby_vision') or {}).get('compatibility')
        kept = 'HDR10+' if 'hdr10plus' in analysis['formats'] else {2: 'SDR Base', 4: 'HLG Base'}.get(compat, 'HDR10 Base')
        # Say what is removed and what is kept.
        return f'Remove Dolby Vision (Keep {kept})'
    # Removal without an analysis uses a short phrase.
    if ops['strip_dolby_vision']:
        # Add the removal phrase to the list.
        parts.append('remove Dolby Vision')
    # Removing HDR10+ is requested.
    if ops['strip_hdr10plus']:
        # Add the removal phrase to the list.
        parts.append('remove HDR10+')
    # Join the phrases, or say 'no change' when none were added.
    return ' · '.join(parts) or 'no change'


# ---------------------------------------------------------------- Dolby Vision helpers

# VERIFY: (level, max pixels per second, max width) must be checked against Dolby's
# "Dolby Vision Profiles and Levels" specification. Not verified in this build.
# Table of Dolby Vision levels: (level number, maximum pixels per second, maximum width in pixels). A video fits a
# level when both limits are met. The VERIFY comment above says these figures are not yet checked against Dolby's
# specification.
DOVI_LEVELS = (
    (1, 22118400, 1280), (2, 27648000, 1280), (3, 49766400, 1920), (4, 62208000, 2560),
    (5, 124416000, 3840), (6, 199065600, 3840), (7, 248832000, 3840), (8, 398131200, 3840),
    (9, 497664000, 3840), (10, 995328000, 3840), (11, 995328000, 7680), (12, 1990656000, 7680),
    (13, 3981312000, 7680))


# The brightness in whole nits (rounded up) of a 12-bit PQ code: the inverse of pq_code. Input: code (0 to 4095). Output: int.
def measured_nits(code):
    """Nits of a 12-bit PQ code, rounded up."""
    # SMPTE ST 2084 constants.
    m1, m2, c1, c2, c3 = 2610 / 16384, 2523 / 32, 3424 / 4096, 2413 / 128, 2392 / 128
    power = (code / 4095) ** (1 / m2)
    light = (max(power - c1, 0) / (c2 - c3 * power)) ** (1 / m1)
    # Whole nits, rounded up (the tiny epsilon keeps exact values from creeping up through floating point error).
    return int(-(-(light * 10000 - 1e-6) // 1))


def pq_code(nits):
    # SMPTE ST 2084 (PQ) inverse transform: convert an absolute luminance in nits to a 12-bit code (0 to 4095). Used
    # for the Level 1 values of generated Dolby Vision metadata.
    """12-bit SMPTE ST 2084 code for an absolute luminance in nits."""
    # ST 2084 constant m1 = 2610/16384 and m2 = 2523/4096 * 128.
    m1, m2 = 2610 / 16384, 2523 / 4096 * 128
    # ST 2084 constants c1 = 3424/4096, c2 = 2413/4096 * 32 and c3 = 2392/4096 * 32.
    c1, c2, c3 = 3424 / 4096, 2413 / 4096 * 32, 2392 / 4096 * 32
    # Clamp the luminance to 0..10000 nits, scale to 0..1 and raise it to m1.
    y = max(0.0, min(1.0, float(nits) / 10000)) ** m1
    # Apply the PQ formula, scale to 12 bits and round to a whole code.
    return round(4095 * ((c1 + c2 * y) / (1 + c3 * y)) ** m2)


# Select a codec level compatible with the picture size and frame rate.
def dovi_level(width, height, fps):
    # Frame rate as an exact fraction (fps may be text such as '24000/1001').
    rate = Fraction(fps)
    # Pixels per second the decoder must handle.
    pixels = width * height * rate
    # Try the levels from lowest to highest.
    for level, max_pps, max_width in DOVI_LEVELS:
        # The first level whose limits are both large enough.
        if max_pps >= pixels and max_width >= max(width, height):
            # Return the first (lowest) level that fits.
            return level
    # No level is big enough: stop with a message instead of writing a record that decoders would reject.
    raise ValueError('The video exceeds the highest Dolby Vision level.')


def dovi_record(profile, level, compatibility, rpu=True, el=False, bl=True, compression=0):
    # Build the 24-byte Dolby Vision configuration record stored in a dvcC or dvvC box. profile and level are numbers,
    # compatibility is the base-layer id, rpu, el and bl say which layers exist and compression is the metadata
    # compression code.
    """24-byte Dolby Vision configuration record (dvcC / dvvC payload)."""
    # Pack profile (7 bits), level (6 bits) and the three layer flags into 16 bits.
    flags = (profile << 9) | (level << 3) | (int(rpu) << 2) | (int(el) << 1) | int(bl)
    # Bytes: version 1.0 (two bytes), the 16 flag bits, one byte holding the compatibility id (4 bits) and compression
    # (2 bits), then 19 zero bytes of reserved space; 24 bytes in all.
    return (bytes((1, 0)) + flags.to_bytes(2, 'big')
            + bytes(((compatibility << 4) | (compression << 2),)) + bytes(19))


def record_fields(record):
    # Read a record back into the field names ffprobe uses.
    """The ffprobe-style fields encoded in a configuration record."""
    # The flag word (profile, level and layer flags) is bytes 2 and 3 of the record.
    flags = int.from_bytes(record[2:4], 'big')
    # Profile is the top 7 bits; level is the next 6 bits.
    return {'dv_profile': flags >> 9, 'dv_level': (flags >> 3) & 0x3f,
            # Base compatibility id is the top 4 bits of byte 4.
            'dv_bl_signal_compatibility_id': record[4] >> 4,
            # The RPU, enhancement layer and base layer flags are the lowest three bits.
            'rpu_present_flag': (flags >> 2) & 1, 'el_present_flag': (flags >> 1) & 1,
            'bl_present_flag': flags & 1}


# Choose the appropriate sample-entry child box for the Dolby Vision profile.
# Choose box type. The profile is the top 7 bits of the flag word.
def dovi_box_type(record):
    # The profile is the top 7 bits of the 16-bit flag word (shift right by 9).
    profile = int.from_bytes(record[2:4], 'big') >> 9
    # Choose by profile: dvcC for profiles up to 7, dvvC for 8 to 10, dvwC above that. Reason for these limits is not
    # recorded here; see Dolby's documentation.
    return b'dvcC' if profile <= 7 else (b'dvvC' if profile <= 10 else b'dvwC')


# Encode the selected Dolby Vision configuration as a sample-entry child.
# Build the complete sample-entry child box for the record.
def dovi_box(record):
    # The box type depends on the profile; box() adds the size and type header.
    return box(dovi_box_type(record), record)


# FFprobe prints the metadata compression as a word.
# Names ffprobe uses for the metadata compression setting and the numbers stored in the record.
COMPRESSION_CODES = {'none': 0, 'limited': 1, 'extended': 2}


# Build a native record from existing FFprobe Dolby Vision fields. The compression may be a word or a number.
# Make a record from an ffprobe 'DOVI configuration record' side-data item. Raises KeyError when dv_profile or
# dv_level is missing.
def record_from_side_data(item):
    # The compression may be a word (for example 'none') or a number.
    given = item.get('dv_md_compression', 0)
    # Copy the item with the compression turned into a number; unknown words become 0 (none).
    item = dict(item, dv_md_compression=COMPRESSION_CODES.get(given, 0) if isinstance(given, str) else given)
    # Build the record from the fields.
    return dovi_record(
        # Profile, level and compatibility (0 when missing).
        item['dv_profile'], item['dv_level'], item.get('dv_bl_signal_compatibility_id', 0),
        # Layer flags; the base layer is assumed present when the flag is missing.
        rpu=bool(item.get('rpu_present_flag')), el=bool(item.get('el_present_flag')),
        bl=bool(item.get('bl_present_flag', 1)), compression=item.get('dv_md_compression', 0) or 0)


def generator_config(analysis, frame_count, source, profile='8.1', shots=None):
    # Build the JSON settings for 'dovi_tool generate' (the schema is in dovi_tool's docs/generator.md). source is
    # 'hdr10' or 'hdr10plus'; the settings use the mastering display and light level figures. Raises ValueError
    # without mastering metadata.
    """JSON config for `dovi_tool generate` (schema from dovi_tool docs/generator.md)."""
    # Mastering display details from the analysis.
    mastering = analysis.get('mastering')
    # Light level figures, or an empty dictionary.
    light = analysis.get('content_light') or {}
    # HLG to Dolby Vision 8.4 (D-549): HLG carries no mastering data, so fixed typical values stand in (1000 nits peak,
    # 0.0001 nit black, no light levels) with one shot over every frame and a mid-range Level 1 (measured data from a
    # throwaway encode is preferred; this is the fallback).
    if source == 'hlg':
        return {'cm_version': 'V40', 'profile': '8.4', 'length': frame_count,
                'level6': {'max_display_mastering_luminance': 1000, 'min_display_mastering_luminance': 1,
                           'max_content_light_level': 0, 'max_frame_average_light_level': 0},
                'shots': [{'start': 0, 'duration': frame_count,
                           'metadata_blocks': [{'Level1': {'min_pq': 0, 'max_pq': 3079, 'avg_pq': 1229}}]}]}
    # Generation is impossible without mastering display metadata (Level 6 needs it).
    if not mastering:
        # Refuse with a message the user can understand.
        raise ValueError('Dolby Vision generation needs mastering display metadata.')
    # Settings: Dolby's content mapping version V40, the profile and the number of frames.
    # Measured scenes (H6): the file's own MaxCLL and MaxFALL when it has them, else the brightest measured pixel (nits, rounded up)
    # and 0 for MaxFALL (unknown), and one shot per scene carrying its own measured Level 1 values (see hdr_measure.level1_shots).
    if source == 'measured':
        # The shots are required: without them there is nothing measured to write.
        if not shots:
            raise ValueError('Measured Dolby Vision needs the measured scenes.')
        # MaxCLL: from the file when given; else the highest measured maximum (in 12-bit PQ codes) turned into nits.
        peak_code = max(shot['metadata_blocks'][0]['Level1']['max_pq'] for shot in shots)
        config = {'cm_version': 'V40', 'profile': profile, 'length': frame_count,
                  'level6': {'max_display_mastering_luminance': round(mastering['max_luminance']),
                            'min_display_mastering_luminance': round(mastering['min_luminance'] * 10000),
                            'max_content_light_level': light.get('max_cll') or measured_nits(peak_code),
                            'max_frame_average_light_level': light.get('max_fall') or 0},
                  'shots': shots}
        return config
    config = {
        'cm_version': 'V40', 'profile': profile, 'length': frame_count,
        # Level 6 metadata: the mastering display and light level figures.
        'level6': {
            # Maximum mastering luminance in nits, rounded.
            'max_display_mastering_luminance': round(mastering['max_luminance']),
            # Minimum mastering luminance in units of 0.0001 nits.
            'min_display_mastering_luminance': round(mastering['min_luminance'] * 10000),
            # MaxCLL, or 0 when unknown.
            'max_content_light_level': light.get('max_cll') or 0,
            # MaxFALL, or 0 when unknown.
            'max_frame_average_light_level': light.get('max_fall') or 0}}
    # With plain HDR10 as the source there is no per-frame data, so a single shot covering all frames is described.
    if source == 'hdr10':
        # With plain HDR10 as the source there is no per-frame data, so one 'shot' covering every frame is described.
        config['shots'] = [{
            'start': 0, 'duration': frame_count,
            'metadata_blocks': [{'Level1': {
                # Level 1 values: minimum 0, maximum from MaxCLL and average from MaxFALL, as 12-bit PQ codes. These
                # are approximations (an average frame brightness is used for the average, not a measured one).
                # NOTE: using MaxFALL as the Level 1 average and MaxCLL as the maximum is an approximation (no
                # per-shot analysis is done); Reason not recorded beyond the dovi_tool generator schema.
                'min_pq': 0, 'max_pq': pq_code(light.get('max_cll') or 0),
                'avg_pq': pq_code(light.get('max_fall') or 0)}}]}]
    # Return the settings; remux_helper.py writes them as JSON for dovi_tool.
    return config


# ---------------------------------------------------------------- NAL and SEI editing

# Decode length-prefixed HEVC NAL boundaries without touching compressed payload bytes.
# Split a sample (one video access unit) into NAL units. In MP4 each NAL unit is preceded by a length field of
# length_size bytes (see ISO/IEC 14496-15 and ITU-T H.265). Returns a list of NAL byte strings and does not change the
# bytes. Raises ValueError for damaged data.
def split_nals(sample, length_size):
    # nals collects the units; offset is the read position inside the sample.
    nals, offset = [], 0
    # Until the sample is used up.
    while offset < len(sample):
        # A length field must fit in what is left of the sample.
        if offset + length_size > len(sample):
            # Truncated data: stop with a message instead of reading garbage.
            raise ValueError('Truncated NAL unit length.')
        # Read the big-endian length (the byte count of the NAL unit that follows).
        size = int.from_bytes(sample[offset:offset + length_size], 'big')
        # Move past the length field to the start of the NAL unit.
        offset += length_size
        # A zero length or a unit running past the end of the sample means the sample is damaged.
        if size == 0 or offset + size > len(sample):
            # Stop: editing damaged samples could corrupt the output.
            raise ValueError('Invalid length-prefixed video access unit.')
        # Keep the NAL unit bytes exactly as stored (slicing copies them unchanged).
        nals.append(sample[offset:offset + size])
        # Move to the length field of the next unit.
        offset += size
    # Return all NAL units in order.
    return nals


# Reassemble edited NAL units using the destination’s existing length size.
# Join NAL units back into a sample, each preceded by its length in length_size bytes. Inverse of split_nals.
def join_nals(nals, length_size):
    # Generator expression builds length + unit for each unit; to_bytes writes the length big-endian; b''.join
    # concatenates without extra copies.
    return b''.join(len(nal).to_bytes(length_size, 'big') + nal for nal in nals)


# Extract the HEVC NAL unit type from the header.
# Return the HEVC NAL unit type from the 2-byte NAL header (ITU-T H.265 section 7.3.1.2).
def nal_type(nal):
    # The type is the 6 bits after the top bit of the first header byte: shift right one place, then mask with 63.
    return (nal[0] >> 1) & 63


# Reapply HEVC emulation prevention after changing the SEI payload.
# Insert an 'emulation prevention' byte 0x03 after every 00 00 that is followed by 00, 01, 02 or 03, so edited data
# cannot be mistaken for a start code. Needed after changing an SEI payload.
def escape_rbsp(rbsp):
    # re.sub with a lookahead (?=...): the following byte is checked but not consumed, so overlapping patterns are
    # still found.
    return re.sub(rb'\x00\x00(?=[\x00-\x03])', b'\x00\x00\x03', rbsp)


# Encode a size or type value in the extended SEI integer representation.
# Encode a number the way SEI headers do: one 0xFF byte for each full 255, then the remainder in a final byte.
def _number(value):
    # b'\xff' * (value // 255) repeats the 0xFF byte; bytes((value % 255,)) makes the single remainder byte.
    return b'\xff' * (value // 255) + bytes((value % 255,))


# Reassemble a SEI NAL while preserving unrelated messages.
# Build an SEI NAL unit again from its 2-byte header and a list of (message type, payload) pairs, keeping every
# message the caller passes in.
def encode_sei_nal(header, messages):
    # Each message is its type, its size and its payload; both type and size use the extended number format of
    # _number.
    rbsp = b''.join(_number(kind) + _number(len(payload)) + payload for kind, payload in messages)
    # Append the 0x80 trailing bits (RBSP stop bit), apply emulation prevention and put the NAL header in front.
    return header + escape_rbsp(rbsp + b'\x80')


# Recognize the registered ITU-T payload that carries HDR10+.
# A message is HDR10+ when it is payload type 4 (user data registered by ITU-T T.35) and starts with the HDR10+
# identifier bytes.
def _is_hdr10plus(kind, payload):
    # Both conditions must hold: other T.35 messages (for example closed captions) are left alone.
    return kind == 4 and payload.startswith(HDR10PLUS_T35)


def remove_hdr10plus(nal):
    # Remove HDR10+ messages from one NAL unit. Returns (NAL or None when nothing is left, number removed). Only
    # prefix SEI units are looked at.
    """Return (nal or None, removed count) for a prefix SEI NAL unit."""
    # Other NAL types are returned unchanged.
    if nal_type(nal) != PREFIX_SEI:
        # Not an SEI unit, so there is nothing to remove.
        return nal, 0
    # Read all SEI messages (header length 2 bytes for HEVC).
    messages = list(split_sei(nal, 2))
    # Count the HDR10+ messages.
    removed = sum(1 for kind, payload in messages if _is_hdr10plus(kind, payload))
    # Nothing to remove: keep the original unit so its bytes stay identical.
    if not removed:
        # Return the unit unchanged and report zero removed.
        return nal, 0
    # Keep every message that is not HDR10+.
    kept = [(kind, payload) for kind, payload in messages if not _is_hdr10plus(kind, payload)]
    # Rebuild the unit from the remaining messages with the original 2-byte header; an empty result becomes None so
    # the caller drops the whole unit.
    return (encode_sei_nal(nal[:2], kept) if kept else None), removed


# Return detected HDR10+ payloads for byte-level comparison.
def hdr10plus_payloads(nals):
    # Collect the payload bytes of every HDR10+ message in the given NAL units, so before and after can be compared.
    return [payload for nal in nals if nal_type(nal) == PREFIX_SEI
            # List comprehension over the prefix SEI units and their messages; keeps only the payload bytes of HDR10+
            # messages.
            for kind, payload in split_sei(nal, 2) if _is_hdr10plus(kind, payload)]


# Builds the prefix SEI NAL unit that carries one HDR10+ message (ITU-T H.265 D.2: payload type 4, user data registered by T.35).
# Input: payload (the 49 bytes from hdr_measure.t35_payload), slice_nal (the first picture-data NAL unit of the sample, whose
# temporal id the new unit must share). Output: the NAL unit bytes. Raises ValueError for a slice that is not on the base layer.
def hdr10plus_sei(payload, slice_nal):
    """The SEI NAL unit for one HDR10+ message, on the same temporal sub-layer as the picture."""
    # Only the base layer (layer id 0) is described; a slice on another layer means a layout this does not edit.
    if (slice_nal[0] & 1) or (slice_nal[1] >> 3):
        raise ValueError('The picture is not on the base layer, so HDR10+ was not added.')
    # NAL header: type 39 (prefix SEI), layer 0, and the slice's own temporal id plus one.
    header = bytes((PREFIX_SEI << 1, slice_nal[1] & 7))
    # One message of type 4; encode_sei_nal adds the size, the stop bit and the emulation prevention bytes.
    return encode_sei_nal(header, [(4, payload)])


def transform_sample(sample, length_size, ops, rpu=None, plus=None):
    # Apply the requested operations to one sample. length_size is the NAL length field size, ops the requested
    # operations and rpu an optional RPU NAL unit to insert. Returns (new sample bytes, dictionary of how many units
    # were removed). Raises ValueError when the sample is damaged or already has an RPU.
    """Apply the operations to one sample. Returns (new sample, stats)."""
    # Split the sample into NAL units (raises ValueError if it is damaged).
    nals = split_nals(sample, length_size)
    # Counters for the report: RPUs, enhancement layer units and HDR10+ messages removed.
    stats = {'rpu_removed': 0, 'el_removed': 0, 'hdr10plus_removed': 0}
    # Changing 7 to 8.1: the converted RPU replaces the one RPU of the sample in place, and enhancement layer units go.
    to81 = bool(ops.get('to81'))
    # An edited RPU replaces the sample's own: for the 7 to 8.1 change and for Level 5 alone (#618, D-466).
    replace = to81 or bool(ops.get('replace_rpu'))
    if replace:
        # The converted unit must be given, and the sample must hold exactly one RPU (type 62) to replace.
        if rpu is None:
            raise ValueError('The converted Dolby Vision RPU is missing.')
        if sum(1 for nal in nals if nal_type(nal) == RPU_NAL) != 1:
            raise ValueError('The sample does not hold exactly one Dolby Vision RPU.')
        stats['rpu_replaced'] = 0
    # The NAL units to keep, in their original order.
    result = []
    # Visit each NAL unit of the sample in order.
    for nal in nals:
        # The NAL unit type decides what to do with the unit.
        kind = nal_type(nal)
        # Removing Dolby Vision drops RPU and enhancement layer units.
        if ops.get('strip_dolby_vision') and kind in (RPU_NAL, EL_NAL):
            # Count which kind it was (RPU or enhancement layer).
            stats['rpu_removed' if kind == RPU_NAL else 'el_removed'] += 1
            # continue leaves this unit out of the result, which removes it from the sample.
            continue
        # Changing 7 to 8.1: drop the enhancement layer unit and swap the RPU where it stands.
        if to81 and kind == EL_NAL:
            stats['el_removed'] += 1
            continue
        if replace and kind == RPU_NAL:
            stats['rpu_replaced'] += 1
            result.append(rpu)
            continue
        # Removing HDR10+ means editing prefix SEI units.
        if ops.get('strip_hdr10plus') and kind == PREFIX_SEI:
            # Remove the HDR10+ messages.
            nal, removed = remove_hdr10plus(nal)
            # Count how many HDR10+ messages were removed from this unit.
            stats['hdr10plus_removed'] += removed
            # If nothing is left in the unit it is dropped completely.
            if nal is None:
                # Leave it out of the result.
                continue
        # Keep the unit (possibly edited) in the result.
        result.append(nal)
    # An HDR10+ message was supplied (measured HDR10+, H5): one prefix SEI goes just before the first picture-data unit.
    if plus is not None:
        # A picture that already has HDR10+ would end up with two messages.
        if hdr10plus_payloads(result):
            raise ValueError('The sample already contains HDR10+ metadata.')
        # The first VCL NAL unit (types 0 to 31 hold picture data).
        place = next((position for position, nal in enumerate(result) if nal_type(nal) < 32), None)
        # No picture data: nothing to attach the message to.
        if place is None:
            raise ValueError('The sample holds no picture data.')
        result.insert(place, hdr10plus_sei(plus, result[place]))
    # A new RPU was supplied: insert it into this sample.
    if rpu is not None and not replace:
        # A sample must never end up with two RPUs, which would break Dolby Vision decoding.
        if any(nal_type(nal) == RPU_NAL for nal in result):
            # Stop with a message rather than write a broken stream.
            raise ValueError('The sample already contains a Dolby Vision RPU.')
        # Start at the end of the sample...
        position = len(result)
        # ...but step back over any end-of-sequence or end-of-bitstream units, because an RPU must come before them.
        while position and nal_type(result[position - 1]) in EOS_EOB:
            # Move the insert position back one unit.
            position -= 1
        # Insert the new RPU unit at the chosen position.
        result.insert(position, rpu)
    # Rebuild the sample bytes (units with their length fields) and return it with the statistics.
    return join_nals(result, length_size), stats


def core_signature(nals):
    # Return the NAL units that must stay identical after any HDR metadata change: everything except RPUs, enhancement
    # layers and HDR10+ messages. Used to prove that the picture data was not touched.
    """NAL units that must survive any HDR metadata change unchanged."""
    # The units that remain, in order.
    signature = []
    # Look at each unit.
    for nal in nals:
        # Its type.
        kind = nal_type(nal)
        # RPU and enhancement layer units are Dolby Vision data, not picture data, so they are left out of the
        # signature.
        if kind in (RPU_NAL, EL_NAL):
            # Leave this unit out of the signature.
            continue
        # SEI units may hold HDR10+ messages.
        if kind == PREFIX_SEI:
            # Remove HDR10+ messages from this SEI unit before comparing.
            nal, _ = remove_hdr10plus(nal)
            # A unit that held only HDR10+ messages disappears from the signature.
            if nal is None:
                # Leave this unit out of the signature.
                continue
        # Keep every other unit exactly as it is.
        signature.append(nal)
    # Return the list; callers compare the signature before and after to prove the picture data is unchanged.
    return signature


def parse_rpu_summary(text):
    # Read the "Profile:" line of `dovi_tool info --summary` (checked against dovi_tool 2.3.4: "Profile: 7 (FEL)",
    # "Profile: 7 (MEL)", "Profile: 8"). Returns {'profile': number or None, 'el_type': 'FEL', 'MEL' or None}.
    """Profile number and second-layer type from dovi_tool's summary text."""
    found = re.search(r'^\s*Profile:\s*(\d+)([^\n]*)', text or '', re.MULTILINE)
    # No such line: nothing can be said.
    if not found:
        return {'profile': None, 'el_type': None}
    # A mixed film prints "7 (FEL, MEL)": any FEL counts as FEL (it needs approval); only a MEL-only summary is MEL.
    kinds = set(re.findall(r'\b(FEL|MEL)\b', found.group(2)))
    el_type = 'FEL' if 'FEL' in kinds else ('MEL' if kinds else None)
    return {'profile': int(found.group(1)), 'el_type': el_type}


def rpu_file_bytes(units):
    # Write RPU NAL units (with their 2-byte header) as dovi_tool's RPU file: a 00 00 00 01 start code, then the unit
    # without its header, exactly as `dovi_tool extract-rpu` writes it. Emulation prevention bytes stay as stored.
    """dovi_tool RPU file contents for a list of type 62 NAL units."""
    return b''.join(b'\x00\x00\x00\x01' + unit[2:] for unit in units)


def split_annexb(data):
    # Split an Annex B byte stream (NAL units separated by 00 00 01 start codes) into NAL units without start codes.
    # Used for dovi_tool output.
    """Split an Annex B byte stream into NAL units without start codes."""
    # nals collects the units; last is the position just after the most recent start code (None before the first).
    nals, last = [], None
    # Find every 3-byte start code 00 00 01 (a 4-byte start code also contains it).
    for match in re.finditer(rb'\x00\x00\x01', data):
        # A unit ends where the next start code begins (and only if a unit has started).
        if last is not None:
            # Save the unit bytes between the two start codes.
            nals.append(data[last:match.start()])
        # The next unit begins right after this start code.
        last = match.end()
    # The last unit runs to the end of the data.
    if last is not None:
        # Save the final unit.
        nals.append(data[last:])
    # Strip trailing zero bytes (the zero_byte of a 4-byte start code) and drop empty units.
    return [nal for nal in (nal.rstrip(b'\x00') for nal in nals) if nal]


def generated_rpu_nals(data, frame_count):
    # Turn the RPU records written by dovi_tool into HEVC NAL units. Raises ValueError when the count differs from
    # frame_count or a record has the wrong shape.
    """Convert dovi_tool's Annex B RPU records to HEVC NAL units."""
    # Split dovi_tool's output into one record per frame.
    records = split_annexb(data)
    # dovi_tool writes exactly one RPU per frame; any other count means the generation went wrong or the video was
    # cut.
    if len(records) != frame_count:
        # Stop with the two counts in the message.
        raise ValueError(f'Expected {frame_count} Dolby Vision RPUs, found {len(records)}.')
    # HEVC NAL header for type 62 (RPU): 0x7C 0x01 (type 62 shifted left one bit, layer 0, temporal id 1).
    header = b'\x7c\x01'
    # Every Dolby Vision RPU payload begins with these three bytes; used to check the data.
    prefix = b'\x19\x08\x09'
    # Collects the finished NAL units.
    nals = []
    # Number the records from 1 so error messages can name the failing one.
    for index, record in enumerate(records, 1):
        # Strip the NAL header when the record already has one, so it is not doubled.
        payload = record[len(header):] if record.startswith(header) else record
        # A payload without the expected prefix is not a Dolby Vision RPU.
        if not payload.startswith(prefix):
            # Stop with a message that names the failing record.
            raise ValueError(f'Generated Dolby Vision RPU {index} has an invalid payload prefix.')
        # Put the NAL header in front so the result is a complete NAL unit.
        nals.append(header + payload)
    # Return one NAL unit per frame, in frame order.
    return nals


def presentation_ranks(pts_list):
    # Map each sample, in decode order, to its position in presentation order. pts_list holds presentation times.
    # Raises ValueError when a time is missing or two samples share one.
    """Map each decode-order sample to its presentation-order index."""
    # Every sample needs a presentation time, otherwise its place in the display order is unknown.
    if any(pts is None for pts in pts_list):
        # Stop: the order cannot be worked out without times.
        raise ValueError('A video packet has no presentation time.')
    # Sample numbers sorted by presentation time (key=lambda looks up each sample's time).
    order = sorted(range(len(pts_list)), key=lambda i: pts_list[i])
    # Result list, one rank per sample.
    ranks = [0] * len(pts_list)
    # Walk the sorted order; rank is the position in presentation order and i the decode-order sample number.
    for rank, i in enumerate(order):
        # Neighbours in the sorted order with equal times share a presentation time, which would make the order
        # ambiguous.
        if rank and pts_list[order[rank - 1]] == pts_list[i]:
            # Stop: two samples with one presentation time cannot be put in order.
            raise ValueError('Two video packets share a presentation time.')
        # Store the rank for that sample (decode order index i).
        ranks[i] = rank
    # Return the ranks; used to give each generated RPU to the right frame.
    return ranks


# ---------------------------------------------------------------- MP4 video sample rewrite

# Identify the single video track whose copied samples are being staged.
# Return True when the 'mdia' box says the handler type is 'vide' (video).
def _is_video_track(children):
    # Read the media box children; empty when there is no 'mdia' box.
    media = dict(atoms(children[b'mdia'])) if b'mdia' in children else {}
    # The hdlr box payload has 4 bytes of version/flags and 4 reserved bytes, then the 4-byte handler type; 'vide'
    # marks a video track.
    return media.get(b'hdlr', b'')[8:12] == b'vide'


# Find the native sample tables required for a verified rewrite.
def _sample_table(children):
    # Return the sample table (stbl) children of a track as a dictionary of box type to payload.
    media = dict(atoms(children[b'mdia']))
    # Walk media box, then media information (minf), then the sample table (stbl); returns its children by type (stsd,
    # stsz, stsc, stco/co64).
    return dict(atoms(dict(atoms(media[b'minf']))[b'stbl']))


# Replace children along the requested box path while copying unrelated boxes.
def _edit_path(payload, path, change):
    # Rebuild a box payload, changing the box found by following the path of box types. change is called with the
    # payload of the last box in the path. Returns the new payload bytes.
    result = []
    # Look at every child box of this payload.
    for kind, data in atoms(payload):
        # Only the box named first in the path is changed; others are copied as they are.
        if kind == path[0]:
            # At the last step apply change; otherwise go one level deeper with the rest of the path.
            data = change(data) if len(path) == 1 else _edit_path(data, path[1:], change)
        # Keep every child, changed or not.
        result.append((kind, data))
    # Rebuild the payload from the children with fresh size headers.
    return encode_boxes(result)


def _stsd_with_record(stsd, record):
    # Return a new sample description (stsd) with the Dolby Vision box in every entry replaced by record, or removed
    # when record is None. Raises ValueError for an entry that is too short.
    """Replace any Dolby Vision configuration box in every sample entry."""
    # Collects the rebuilt sample entries.
    entries = []
    # stsd has 8 bytes (version/flags and entry count) before the entries.
    for entry_type, entry in atoms(stsd[8:]):
        # A video sample entry has 78 bytes of fixed fields before its child boxes; a shorter entry is damaged.
        if len(entry) < 78:
            # Stop: the entry is too short to be a video sample entry.
            raise ValueError('Invalid video sample entry.')
        # Keep the child boxes that are not Dolby Vision configuration boxes, which also removes old copies.
        children = [(kind, data) for kind, data in atoms(entry[78:]) if kind not in DOVI_BOX_TYPES]
        # A record was given (not None): add it.
        if record is not None:
            # Add the box type that matches the profile (dvcC, dvvC or dvwC).
            children.append((dovi_box_type(record), record))
        # Rebuild the entry from its 78 fixed bytes and the new children.
        entries.append((entry_type, entry[:78] + encode_boxes(children)))
    # Rebuild the table with the original 8 header bytes.
    return stsd[:8] + encode_boxes(entries)


# The four-letter codes of the mastering display and content light level boxes.
MASTERING_BOX, LIGHT_BOX = b'mdcv', b'clli'
# The four-letter code of the ambient viewing environment box.
AMBIENT_BOX = b'amve'


# The ambient viewing environment item to write for a video: the source's own when its side data has one, else the usual
# 10 lux room with the D65 white point (what Apple's encoder writes for HLG, D-549). Returns an ffprobe-style side-data item.
def ambient_item(items):
    # The source's own item wins.
    for item in items or ():
        # Only a complete one is usable.
        if item.get('side_data_type') == 'Ambient viewing environment' and all(
                key in item for key in ('ambient_illuminance', 'ambient_light_x', 'ambient_light_y')):
            return dict(item)
    # 10 lux (100000 in steps of 0.0001), white point x 0.3127 and y 0.3290 (15635 and 16450 in steps of 0.00002).
    return {'side_data_type': 'Ambient viewing environment', 'ambient_illuminance': '100000/10000',
            'ambient_light_x': '15635/50000', 'ambient_light_y': '16450/50000'}


# Round value * scale to the nearest whole number (adding one half before truncating with int).
def _scaled(value, scale):
    # Fraction keeps the arithmetic exact; the + 1/2 rounds to the nearest whole number when int() truncates.
    return int(Fraction(value) * scale + Fraction(1, 2))


def hdr_boxes(items):
    # Build the mdcv (mastering display colour volume) and clli (content light level) boxes from ffprobe's side data.
    # Returns a list of (box type, payload). Raises KeyError when a needed field is missing.
    """The mastering display (mdcv) and content light level (clli) boxes for ffprobe's side data items."""
    # Collects (type, payload) pairs.
    boxes = []
    # Check each side-data item; only two kinds matter.
    for item in items:
        # The side-data type name exactly as ffprobe prints it.
        kind = item.get('side_data_type')
        # Mastering display metadata becomes an mdcv (mastering display colour volume) box.
        if kind == 'Mastering display metadata':
            # Green, blue and red, then the white point, in steps of 0.00002; then the two luminances, in 0.0001 nits.
            # Green, blue and red primaries (x then y each) in steps of 0.00002; the existing comment above describes
            # the order.
            numbers = [_scaled(item[f'{colour}_{axis}'], 50000) for colour in ('green', 'blue', 'red')
                       for axis in ('x', 'y')]
            # Add the white point x and y, scaled the same way.
            numbers += [_scaled(item['white_point_x'], 50000), _scaled(item['white_point_y'], 50000)]
            # Pack as 8 big-endian 16-bit numbers then 2 big-endian 32-bit numbers (24 bytes): chromaticities, then
            # maximum and minimum luminance.
            boxes.append((MASTERING_BOX, struct.pack('>8H2I', *numbers, _scaled(item['max_luminance'], 10000),
                                                     _scaled(item['min_luminance'], 10000))))
        # Ambient viewing environment (the room the picture was graded for) becomes an amve box (D-549): the light level in
        # 0.0001 lux as a 32-bit number, then the light's colour x and y in steps of 0.00002 as two 16-bit numbers.
        elif kind == 'Ambient viewing environment':
            boxes.append((AMBIENT_BOX, struct.pack('>IHH', _scaled(item['ambient_illuminance'], 10000),
                                                   _scaled(item['ambient_light_x'], 50000),
                                                   _scaled(item['ambient_light_y'], 50000))))
        # Content light level metadata becomes a clli box.
        elif kind == 'Content light level metadata':
            # Two big-endian 16-bit numbers: MaxCLL and MaxFALL.
            boxes.append((LIGHT_BOX, struct.pack('>2H', int(item['max_content']), int(item['max_average']))))
    # Return the boxes for the caller to add to the sample entry.
    return boxes


def _stsd_with_boxes(stsd, boxes):
    # Return a new stsd with the mdcv and clli boxes replaced in every entry. Raises ValueError for a short entry.
    """Replace the mastering display and content light level boxes of every sample entry."""
    # The box types that will be replaced, so old copies are removed.
    replaced = {kind for kind, _ in boxes}
    # The new entries.
    entries = []
    # Skip the 8 header bytes of stsd, then read each sample entry.
    for entry_type, entry in atoms(stsd[8:]):
        # A video entry has 78 fixed bytes before its children.
        if len(entry) < 78:
            # Stop with a message.
            raise ValueError('Invalid video sample entry.')
        # Keep other children, dropping the old mdcv and clli boxes.
        children = [(kind, data) for kind, data in atoms(entry[78:]) if kind not in replaced]
        # Add the new boxes and rebuild the entry from its fixed bytes and children.
        entries.append((entry_type, entry[:78] + encode_boxes(children + boxes)))
    # Rebuild the table with the original 8 header bytes.
    return stsd[:8] + encode_boxes(entries)


def set_mp4_hdr_boxes(path, items_by_track_id):
    # Write mastering display and light level boxes into the final MP4/MOV, in place. items_by_track_id maps a track
    # id to ffprobe side-data items. The moov box must be last in the file so it can grow. Raises ValueError otherwise
    # or when a track is not found.
    """Write HDR10 mastering display and content light level boxes into a final MP4/MOV whose moov is at the end."""
    # Open for reading and writing in binary mode; the moov box is rewritten in place.
    with Path(path).open('r+b') as file:
        # Find the moov box: its offset, whether it is the last box in the file, and its children.
        offset, at_end, movie = mp4_movie_index(file)
        # A moov box in the middle of the file cannot grow without moving the media data.
        if not at_end:
            # Stop: the file's movie box is not last, so it cannot be rewritten in place.
            raise ValueError('HDR10 MP4 metadata needs a staged tail index.')
        # Build the new boxes for each requested track id.
        pending = {track_id: hdr_boxes(items) for track_id, items in items_by_track_id.items()}
        # Loop over the movie children with their positions so one can be replaced.
        for i, (kind, payload) in enumerate(movie):
            # Only track boxes are changed.
            if kind != b'trak':
                # Not a track box: leave it unchanged.
                continue
            # Read the track id from the track header box.
            track_id, _ = mp4_track_header(list(atoms(payload)))
            # Skip tracks nobody asked for.
            if track_id not in pending:
                # No change requested for this track: leave it unchanged.
                continue
            # Take the boxes for this track and mark the track as done.
            boxes = pending.pop(track_id)
            # Replace the track with a copy whose stsd has the new boxes; the lambda's default argument fixes this
            # track's boxes at definition time (late-binding trap).
            movie[i] = kind, _edit_path(payload, (b'mdia', b'minf', b'stbl', b'stsd'),
                                        lambda data, boxes=boxes: _stsd_with_boxes(data, boxes))
        # Some requested track id did not exist.
        if pending:
            # Stop: a requested track id was not found in the file.
            raise ValueError('Could not match all HDR10 MP4 tracks.')
        # Go back to where the moov box started.
        file.seek(offset)
        # Write the new, longer moov box.
        file.write(box(b'moov', encode_boxes(movie)))
        # Cut off any old bytes left after the new box (the box could have become shorter).
        file.truncate()


# The clean aperture box (`clap`): which part of the stored picture is shown (#618, stage 6, D-465).
CLAP_BOX = b'clap'


# The 32 bytes of a `clap` box payload for a crop. Input: the stored (width, height) and a crop dict with left, top, right, bottom
# (whole pixels cut from each side). Output: eight signed 32-bit numbers: shown width over 1, shown height over 1, then the
# horizontal and vertical offset of the shown part's centre from the picture's centre, each as (left - right) over 2 and
# (top - bottom) over 2. Raises ValueError when the crop is not inside the picture.
def clap_payload(size, crop):
    # The sides as plain numbers.
    left, top, right, bottom = (crop[side] for side in ('left', 'top', 'right', 'bottom'))
    # The shown part must exist and lie inside the picture.
    if min(left, top, right, bottom) < 0 or left + right >= size[0] or top + bottom >= size[1]:
        # Refuse.
        raise ValueError('The crop does not fit inside the picture.')
    # Width and height as numerator over 1; offsets as numerator over 2 (half pixels are exact this way).
    return struct.pack('>8i', size[0] - left - right, 1, size[1] - top - bottom, 1, left - right, 2, top - bottom, 2)


# A new stsd with one `clap` box in its only sample entry, placed before `pasp` when there is one (so `pasp` stays as it was).
# Input: the stsd payload and the clap payload. Output: the new stsd payload. Raises ValueError for more than one sample
# entry (a crop would have to be the same for pictures that differ, D-087, D-110), an entry that already has a clap, or a short entry.
def _stsd_with_clap(stsd, payload):
    # The entries after the 8 header bytes.
    entries = list(atoms(stsd[8:]))
    # Exactly one picture description.
    if len(entries) != 1:
        # Refuse.
        raise ValueError('This video has more than one picture description, so a crop cannot be added.')
    # Its type and bytes.
    entry_type, entry = entries[0]
    # A video entry has 78 fixed bytes before its child boxes.
    if len(entry) < 78:
        # Damaged.
        raise ValueError('Invalid video sample entry.')
    # The child boxes.
    children = list(atoms(entry[78:]))
    # Keep what is already there (D-105).
    if any(kind == CLAP_BOX for kind, _ in children):
        # Refuse.
        raise ValueError('This video already says how to crop its picture.')
    # Before pasp when it exists, else at the end.
    place = next((index for index, (kind, _) in enumerate(children) if kind == b'pasp'), len(children))
    # Insert.
    children.insert(place, (CLAP_BOX, payload))
    # Rebuild the table with the original 8 header bytes.
    return stsd[:8] + encode_boxes([(entry_type, entry[:78] + encode_boxes(children))])


# Write one `clap` box into the only picture description of the named video tracks of a final MP4/MOV, in place (#618, D-465).
# Input: the path and {track id: (stored (width, height), crop dict)}. The movie box must be last in the file so it can grow, as for
# `set_mp4_hdr_boxes`; only that box is rewritten, every other byte stays. Raises ValueError otherwise, when a track is not found, or
# for the refusals of `_stsd_with_clap`. Nothing is written when any track is refused.
def set_mp4_clap(path, crops_by_track_id):
    # Open for reading and writing in binary mode; the moov box is rewritten in place.
    with Path(path).open('r+b') as file:
        # Find the moov box.
        offset, at_end, movie = mp4_movie_index(file)
        # A moov box in the middle of the file cannot grow without moving the media data.
        if not at_end:
            # Refuse.
            raise ValueError('A crop needs the movie index at the end of the file.')
        # The payload for each requested track.
        pending = {track_id: clap_payload(size, crop) for track_id, (size, crop) in crops_by_track_id.items()}
        # Walk the movie's children.
        for i, (kind, payload) in enumerate(movie):
            # Only tracks.
            if kind != b'trak':
                # Next.
                continue
            # The track id.
            track_id, _ = mp4_track_header(list(atoms(payload)))
            # Not asked for.
            if track_id not in pending:
                # Next.
                continue
            # Take its payload.
            clap = pending.pop(track_id)
            # Replace the track with a copy whose stsd holds the clap.
            movie[i] = kind, _edit_path(payload, (b'mdia', b'minf', b'stbl', b'stsd'), lambda data, clap=clap: _stsd_with_clap(data, clap))
        # A requested track was not found.
        if pending:
            # Refuse before anything is written.
            raise ValueError('Could not find the video track to crop.')
        # Back to where the moov box started.
        file.seek(offset)
        # Write the new moov box.
        file.write(box(b'moov', encode_boxes(movie)))
        # Cut any old bytes left after it.
        file.truncate()


def read_video_track(path, allow_h264=False):
    # Read the layout of the video track in a stream-copied MP4: sample sizes, chunk offsets, sample-to-chunk runs,
    # the sample entry and the ftyp box. Raises ValueError for unsupported layouts.
    """Describe the single video track of a stream-copied MP4 (sample sizes, chunks, entry)."""
    # Convert the argument to a Path.
    path = Path(path)
    # Open for reading in binary mode; the with-statement closes it.
    with path.open('rb') as file:
        # Read the moov box children.
        _, _, movie = mp4_movie_index(file)
        # Rewind so the top-level boxes can be scanned from the beginning.
        file.seek(0)
        # Default value in case no ftyp box is found.
        ftyp = b''
        # Scan the top-level boxes; each item is (type, offset, size, header size).
        for kind, offset, size, _ in find_boxes(file, 0, path.stat().st_size):
            # Only the file type box is wanted.
            if kind == b'ftyp':
                # Move to the start of the ftyp box.
                file.seek(offset)
                # Read the whole box including its header; it is copied to the output unchanged.
                ftyp = file.read(size)
    # The children of every track, as dictionaries of box type to payload.
    tracks = [dict(atoms(payload)) for kind, payload in movie if kind == b'trak']
    # Keep only the video tracks.
    video = [children for children in tracks if _is_video_track(children)]
    # Exactly one video track is supported.
    if len(video) != 1:
        # Stop: the file must have exactly one video track.
        raise ValueError('Expected exactly one video track.')
    # The sample tables of that track (stsd, stsz, stsc, stco or co64).
    table = _sample_table(video[0])
    # The sample entries; stsd has 8 bytes of version, flags and count before them.
    entries = list(atoms(table[b'stsd'][8:]))
    # Exactly one HEVC entry (hvc1 or hev1) is supported; H.264 (avc1 or avc3) only when asked for (picture-shape flags, D-467).
    allowed = (b'hvc1', b'hev1') + ((b'avc1', b'avc3') if allow_h264 else ())
    if len(entries) != 1 or entries[0][0] not in allowed:
        # Stop: other sample entry types are not handled.
        raise ValueError('Unsupported sample entry. Only a single hvc1 or hev1 entry is supported.')
    # Take the entry type and its bytes.
    entry_type, entry = entries[0]
    # The hvcC (HEVC) or avcC (H.264) box holds the decoder configuration; it follows the 78 fixed bytes of the entry.
    config = next((data for kind, data in atoms(entry[78:]) if kind == (b'avcC' if entry_type in (b'avc1', b'avc3') else b'hvcC')), None)
    # It must exist and hold at least 22 bytes (HEVC) or 5 (H.264) so the length size can be read.
    if config is None or len(config) < (5 if entry_type in (b'avc1', b'avc3') else 22):
        # Stop: without the box the NAL length size is unknown.
        raise ValueError('The sample entry has no decoder configuration.')
    # A compact size table (stz2) is not supported; only stsz is.
    if b'stsz' not in table:
        # Stop: the compact size table is not handled.
        raise ValueError('Unsupported compact sample size table.')
    # The sample size table (stsz).
    size_table = table[b'stsz']
    # Skip 4 bytes of version and flags, then read the fixed sample size (0 when sizes vary) and the sample count.
    fixed, count = struct.unpack_from('>II', size_table, 4)
    # A fixed size applies to every sample; otherwise the count of 32-bit sizes follows after 12 bytes.
    sizes = [fixed] * count if fixed else list(struct.unpack_from(f'>{count}I', size_table, 12))
    # The sample-to-chunk table (stsc).
    stsc = table[b'stsc']
    # Read each (first chunk, samples per chunk, description index) run: 12 bytes each after the 8-byte header.
    runs = [struct.unpack_from('>III', stsc, 8 + 12 * i) for i in range(struct.unpack_from('>I', stsc, 4)[0])]
    # 64-bit chunk offsets (co64) are used when present.
    if b'co64' in table:
        # The 64-bit chunk offset table.
        raw = table[b'co64']
        # The entry count is a big-endian 32-bit number at byte 4, after the version and flags.
        total = struct.unpack_from('>I', raw, 4)[0]
        # Read that many big-endian 64-bit offsets starting at byte 8.
        offsets = list(struct.unpack_from(f'>{total}Q', raw, 8))
    # Otherwise 32-bit chunk offsets (stco).
    elif b'stco' in table:
        # The 32-bit chunk offset table.
        raw = table[b'stco']
        # The entry count is a big-endian 32-bit number at byte 4, after the version and flags.
        total = struct.unpack_from('>I', raw, 4)[0]
        # Read that many big-endian 32-bit offsets starting at byte 8.
        offsets = list(struct.unpack_from(f'>{total}I', raw, 8))
    # Neither chunk offset table exists.
    else:
        # Stop: the sample data cannot be located.
        raise ValueError('The video track has no chunk offsets.')
    # Return the layout; the NAL length size is in the low 2 bits of byte 21 of the hvcC record, plus one.
    return {'entry_type': entry_type, 'entry': entry, 'length_size': ((config[4] if entry_type in (b'avc1', b'avc3') else config[21]) & 3) + 1,
            'sizes': sizes, 'chunk_offsets': offsets, 'stsc': runs, 'ftyp': ftyp}


def iter_samples(path, layout):
    # Generator that yields the sample bytes of the video track in decode order, using the layout from
    # read_video_track. Raises ValueError when the tables disagree or the file is cut short.
    """Yield video samples in decode order."""
    # Pull the three tables out of the layout dictionary.
    sizes, runs, offsets = layout['sizes'], layout['stsc'], layout['chunk_offsets']
    # Position in the size table.
    index = 0
    # Open the file for reading; the with-statement closes it.
    with Path(path).open('rb') as file:
        # Visit each chunk with its file offset, counting chunks from 1 as the stsc table does.
        for chunk, offset in enumerate(offsets, 1):
            # Samples per chunk come from the last run whose first chunk is at or before this chunk.
            per_chunk = [count for first, count, _ in runs if first <= chunk][-1]
            # Go to the start of the chunk.
            file.seek(offset)
            # Read each sample of this chunk, one after another.
            for _ in range(per_chunk):
                # More samples in the chunk table than sizes: the tables disagree.
                if index >= len(sizes):
                    # Stop: the tables disagree.
                    raise ValueError('The chunk table describes more samples than the size table.')
                # Read exactly the number of bytes the size table gives.
                sample = file.read(sizes[index])
                # A short read means the file is truncated.
                if len(sample) != sizes[index]:
                    # Stop: the file ends before the sample does.
                    raise ValueError('Truncated video sample.')
                # Give the sample to the caller and pause until the next one is wanted.
                yield sample
                # Move to the next entry in the size table.
                index += 1
    # The chunk table described fewer samples than the size table lists.
    if index != len(sizes):
        # Stop: the tables disagree.
        raise ValueError('The chunk table describes fewer samples than the size table.')


def rewrite_mp4_samples(source, destination, transform, record, progress=None, allow_h264=False):
    # Copy a one-track MP4 to destination, replacing each sample with the result of transform(k, sample). record is
    # the new Dolby Vision record (or None to remove it). progress(fraction) is called now and then. Returns (sample
    # count, combined sha256 hex). Writes the destination file.
    # NOTE: nothing here checks that the file has only one track. read_video_track insists on exactly one VIDEO track,
    # but any audio or other track in the source would keep chunk offsets that point into the old file and would no
    # longer match the output. Callers (remux_helper.py) must pass a video-only file.
    """Copy a one-track MP4, replacing each sample with transform(k, sample).

    Only stsz, stsc, chunk offsets and the Dolby Vision box are rewritten, so
    timing tables stay untouched. Returns (sample count, combined sha256 hex).
    """
    # Read the layout of the source (raises if it is not a one-video-track MP4).
    layout = read_video_track(source, allow_h264)
    # Open the source briefly to read the movie box again.
    with Path(source).open('rb') as file:
        # Read the moov box children again for rewriting later.
        _, _, movie = mp4_movie_index(file)
    # Sizes of the new samples (they change when RPUs or SEI messages are added or removed).
    new_sizes = []
    # A running SHA-256 over the digests of all new samples.
    combined = hashlib.sha256()
    # Sample count for progress.
    total = len(layout['sizes'])
    # Open the destination for writing in binary mode.
    with Path(destination).open('wb') as out:
        # Copy the file type box first so the output is the same kind of file.
        out.write(layout['ftyp'])
        # Remember where the mdat box header starts so its size can be patched later.
        header = out.tell()
        # Write an mdat header with a 64-bit size: size field 1 means 'size follows the type', and 0 is a placeholder
        # patched below.
        out.write(struct.pack('>I4sQ', 1, b'mdat', 0))
        # Media data starts here; this is the offset of the single chunk written later.
        data_start = out.tell()
        # Go through every sample in decode order.
        for k, sample in enumerate(iter_samples(source, layout)):
            # Ask the caller's function for the replacement sample (for example with an RPU added).
            new = transform(k, sample)
            # Write the new sample to the output media data.
            out.write(new)
            # Remember the new size for the rebuilt sample size table.
            new_sizes.append(len(new))
            # Hash each sample, then add that digest to the combined hash; callers compare it to prove what was
            # written.
            combined.update(hashlib.sha256(new).digest())
            # Report progress every 64 samples to keep the output small.
            if progress and total and k % 64 == 0:
                # Fraction done, between 0 and 1.
                progress(k / total)
        # File position after the last sample.
        end = out.tell()
        # Return to the mdat header written earlier.
        out.seek(header)
        # Patch the real 64-bit size now that the media data length is known.
        out.write(struct.pack('>I4sQ', 1, b'mdat', end - header))
        # Go back to the end to write the movie box.
        out.seek(end)
        # Number of samples written.
        count = len(new_sizes)

        # Rebuild this sample table while remapping the offsets for the rewritten media.
        # Nested helper: rebuild the sample table with the new sizes, a single chunk, a matching chunk offset and the
        # new Dolby Vision box. Timing tables (stts, ctts, stss) are copied unchanged, so sample timing and key-frame
        # flags stay exact.
        def rebuild_table(stbl):
            # Children of the rebuilt sample table.
            children = []
            # Look at every box in the sample table.
            for kind, data in atoms(stbl):
                # The sample size table: replace it.
                if kind == b'stsz':
                    # Version and flags 0, no fixed size, then the new count and every new size as 32-bit numbers.
                    data = struct.pack('>III', 0, 0, count) + struct.pack(f'>{count}I', *new_sizes)
                # The sample-to-chunk table: replace it.
                elif kind == b'stsc':
                    # Version/flags 0, one entry: starts at chunk 1, all samples in that chunk, description index 1.
                    data = struct.pack('>IIIII', 0, 1, 1, count, 1)
                # Chunk offset tables (32-bit stco or 64-bit co64) are replaced by a single 64-bit co64.
                elif kind in (b'stco', b'co64'):
                    # Version/flags 0, one entry, the offset where the media data starts; renames the box to co64.
                    kind, data = b'co64', struct.pack('>IIQ', 0, 1, data_start)
                # The sample description: replace the Dolby Vision configuration box.
                elif kind == b'stsd':
                    # Add, change or remove the Dolby Vision box as requested by record.
                    data = _stsd_with_record(data, record)
                # Keep the box, changed or not.
                children.append((kind, data))
            # Build the box payload from the children.
            return encode_boxes(children)

        # New children of the movie box.
        rebuilt = []
        # Look at every child of the movie box.
        for kind, payload in movie:
            # Only the video track is rewritten; the NOTE above the function explains that other tracks are not
            # adjusted.
            if kind == b'trak' and _is_video_track(dict(atoms(payload))):
                # Rewrite the sample table of that track.
                payload = _edit_path(payload, (b'mdia', b'minf', b'stbl'), rebuild_table)
            # Keep every child, changed or not.
            rebuilt.append((kind, payload))
        # Write the new movie box after the media data (a tail moov, which later edits can grow).
        out.write(box(b'moov', encode_boxes(rebuilt)))
    # Tell the caller we are done.
    if progress:
        # Report 100 percent.
        progress(1.0)
    # Return the number of samples and the combined hash.
    return count, combined.hexdigest()


def set_mp4_dovi_boxes(path, records_by_track_id):
    # Replace Dolby Vision configuration boxes in a final MP4/MOV, in place. records_by_track_id maps a track id to a
    # record (or None). The moov box must be last. Raises ValueError otherwise or when a track is not found.
    """Replace Dolby Vision configuration boxes in a final MP4/MOV whose moov is at the end."""
    # Open for reading and writing.
    with Path(path).open('r+b') as file:
        # Find the moov box: its offset, whether it is last in the file, and its children.
        offset, at_end, movie = mp4_movie_index(file)
        # The moov box must be last so it can grow.
        if not at_end:
            # Stop: the moov box is not last, so it cannot grow in place.
            raise ValueError('Dolby Vision MP4 metadata needs a staged tail index.')
        # Copy the requests so the caller's dictionary is not changed.
        pending = dict(records_by_track_id)
        # Loop over the movie children.
        for i, (kind, payload) in enumerate(movie):
            # Only track boxes can hold a Dolby Vision box.
            if kind != b'trak':
                # Leave other movie children unchanged.
                continue
            # Read the track id from the track header (tkhd) box.
            track_id, _ = mp4_track_header(list(atoms(payload)))
            # Skip tracks nobody asked for.
            if track_id not in pending:
                # No change requested for this track: leave it unchanged.
                continue
            # Take the record and mark the track as done.
            record = pending.pop(track_id)
            # Replace the track with a copy whose stsd has the new record; the lambda default argument fixes this
            # track's record.
            movie[i] = kind, _edit_path(payload, (b'mdia', b'minf', b'stbl', b'stsd'),
                                        lambda data, record=record: _stsd_with_record(data, record))
        # Some requested track id did not exist.
        if pending:
            # Stop: a requested track id was not found in the file.
            raise ValueError('Could not match all Dolby Vision MP4 tracks.')
        # Go back to where the moov box started.
        file.seek(offset)
        # Write the rebuilt movie box at the old position.
        file.write(box(b'moov', encode_boxes(movie)))
        # Cut off any old bytes left after the new box.
        file.truncate()
