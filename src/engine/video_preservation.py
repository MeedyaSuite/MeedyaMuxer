# Compare and restore native stereo and track relationship signals during remuxing.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Reference: https://developer.apple.com/documentation/quicktime-file-format/track_atom
#
# What this file is for: when a video is remuxed (copied from one container to
# another without re-encoding) the picture must keep its "native" 3D / multi-view
# markings and the links between video tracks (for example a depth track that
# depends on a base track). FFmpeg does not always carry these across, so this
# module (1) reads them from the source and the output, (2) lets the caller compare
# them, and (3) for MP4/QuickTime writes the stereo boxes and track references
# back into the finished file. It also reads a few Matroska (MKV) items by hand
# (segment title, attachments, per-track stereo and projection) because FFprobe
# does not report them all faithfully.
#
# How it fits: it sits next to library_metadata.py, which supplies the low-level
# MP4 box reader/writer helpers imported below. Callers are the remux and verify
# code paths (see tests/test_lesser_findings.py and tests/test_tidy_195.py for
# examples of how the functions are used).
#
# MP4 / MKV background:
# - MP4/QuickTime files are a tree of "boxes" (atoms): 4-byte size, 4-byte type, payload.
#   https://developer.apple.com/documentation/quicktime-file-format/movie_atoms
# - Matroska files are a tree of EBML elements (an ID, a size, then data).
#   https://www.rfc-editor.org/rfc/rfc8794.html and https://www.rfc-editor.org/rfc/rfc9559.html

"""Container and codec checks for copied stereoscopic video."""
# hashlib gives SHA-256, used to fingerprint attachment contents without keeping them in memory.
import hashlib
# os reads the Settings switch.
import os
# io.BytesIO lets the EBML reader walk a small in-memory byte string as if it were a file.
import io
# pathlib.Path is the standard object for file paths.
from pathlib import Path
# struct decodes big-endian floats/doubles stored in Matroska projection elements.
import struct
# subprocess runs FFmpeg for the second-view sampler; threading gives it a time limit.
import subprocess
import threading
# time.monotonic keeps the sampler's total time.
import time

# Low-level MP4 box helpers shared with the rest of the project:
# atoms() iterates (type, payload) pairs, box() builds one box, encode_boxes() builds many,
# mp4_movie_index() finds the 'moov' box and mp4_track_header() reads a track's ID.
from library_metadata import atoms, box, encode_boxes, mp4_movie_index, mp4_track_header


# Values of the MP4 'st3d' (stereoscopic 3D) mode byte for the two packed layouts supported
# in a plain MP4 output: 1 = top/bottom, 2 = left/right (side by side).
PACKED_MP4_MODES = {'top_bottom': 1, 'left_right': 2}
# Sample-entry child boxes that describe stereo or multi-view video and so must be
# preserved or compared: st3d (stereo mode), vexu (Apple spatial video), sv3d (spherical
# video), mvcC/mvcD (H.264 multiview config), lhvC/hvcE (HEVC layered / extension configuration;
# the exact meaning of hvcE is not recorded here).
STEREO_BOXES = {b'st3d', b'vexu', b'sv3d', b'mvcC', b'mvcD', b'lhvC', b'hvcE'}
# Track-reference ('tref') kinds that link one video track to another: vdep (video depth),
# dpnd (depends on), scal (scalable base layer), sbas (scalable base track).
VIDEO_REFERENCES = {b'vdep', b'dpnd', b'scal', b'sbas'}


# Normalize native stereo arrangement metadata from a probed stream.
def stereo_mode(stream):
    # Tag names differ in case between containers, so compare case-insensitively
    # (casefold is a stronger lower()). next(..., None) returns the first match or None.
    return next((value for key, value in stream.get('tags', {}).items()
                 if key.casefold() == 'stereo_mode'), None)


# Recognize video whose decoder configuration contains multiple views.
def is_multiview(stream):
    # FFprobe lists available view IDs as a comma-separated string; more than one means multi-view.
    views = str(stream.get('view_ids_available', '')).split(',')
    # Any one of these signs marks multi-view video: several view IDs, a multi-view codec tag
    # (mvc1/mvc2 = H.264 MVC; dva1/dvh1 are Dolby Vision tags, which this code treats as multi-view), a "multiview"
    # profile name, or the multilayer disposition flag. The last term returns the raw flag
    # (0 or 1), not a strict bool; callers only test truthiness.
    return (len(views) > 1 or stream.get('codec_tag_string') in {'mvc1', 'mvc2', 'dva1', 'dvh1'}
            or 'multiview' in (stream.get('profile') or '').casefold()
            or stream.get('disposition', {}).get('multilayer', 0))


# Collect stereoscopic side data that needs to survive the remux.
def stereo_data(stream):
    # FFprobe reports packed-3D info as a side-data item typed 'Stereo 3D'; return the first or None.
    return next((item for item in stream.get('side_data_list', [])
                 if item.get('side_data_type') == 'Stereo 3D'), None)


# Read native QuickTime video boxes and relationships before copying a track.
# Input: path of an MP4/MOV file. Output: {track_id: (boxes, references)} where boxes is,
# per sample description, a tuple of (box type, payload) stereo boxes, and references is a
# tuple of (kind, payload) track references. Raises ValueError (from the helpers) if the
# file's box structure is unreadable. Read-only: the file is only opened for reading.
def mp4_video_signals(path):
    # Open read-only binary; the with-statement closes the file even on error.
    with Path(path).open('rb') as file:
        # Only the movie ('moov') box contents are needed here; offset and position flags are not.
        _, _, movie = mp4_movie_index(file)
    # Result map: track ID -> (stereo boxes per sample entry, track references).
    signals = {}
    # Visit each child box of the movie box as (box type, payload bytes).
    for key, value in movie:
        # Only 'trak' (track) boxes inside the movie box matter.
        if key != b'trak':
            # Skip non-track boxes.
            continue
        # Materialise the track's child boxes so they can be scanned more than once.
        children = list(atoms(value))
        # Read the track ID from the 'tkhd' header; the second value is not needed.
        track_id, _ = mp4_track_header(children)
        # dict() keeps the last box of each type; tracks have one 'mdia', 'tref' etc.
        track = dict(children)
        # 'mdia' (media) holds the handler and sample tables; missing means an empty dict.
        media = dict(atoms(track[b'mdia'])) if b'mdia' in track else {}
        # The 'hdlr' payload's bytes 8..12 are the handler type; 'vide' marks a video track.
        # (Skip the 8 bytes of version/flags and pre-defined field first.)
        if media.get(b'hdlr', b'')[8:12] != b'vide':
            # Skip tracks that are not video (handler type 'vide').
            continue
        # Descend minf -> stbl (sample table) and index its boxes by type.
        table = dict(atoms(dict(atoms(media[b'minf']))[b'stbl']))
        # 'stsd' (sample descriptions): skip its 8 bytes (version/flags + entry count) to reach the entries.
        entries = list(atoms(table[b'stsd'][8:]))
        # For each sample entry, keep only its stereo-related child boxes. A video sample
        # entry has 78 fixed bytes (8 of box-style header fields plus 70 of video fields) before its child boxes.
        boxes = [tuple((box, data) for box, data in atoms(entry[78:]) if box in STEREO_BOXES)
                 for _, entry in entries if len(entry) >= 78]
        # Keep only the 'tref' (track reference) kinds that link video tracks.
        references = tuple((box, data) for box, data in atoms(track.get(b'tref', b''))
                           if box in VIDEO_REFERENCES)
        # Record both against this track's ID.
        signals[track_id] = boxes, references
    # All video tracks found, keyed by track ID.
    return signals


# True when an MP4 or MOV file has a video track with a second view (an 'lhvC' box in a sample description: Apple spatial video, MV-HEVC).
# Input: path. Output: bool; False when the file is not an MP4 or MOV or cannot be read (such a file is handled as before). Read-only.
def has_two_views(path):
    # Reading the box structure may fail for other containers or damaged files.
    try:
        # Any stereo box of any description of any video track; 'lhvC' is the second-view configuration.
        return any(tag == b'lhvC' for boxes, _ in mp4_video_signals(path).values() for entry in boxes for tag, _ in entry)
    # Not an MP4/MOV, or damaged: not known to be two-view.
    except (ValueError, KeyError, OSError, struct.error):
        # Say no; the older checks decide what happens.
        return False


# The answers of the second-view sampler (#478): 'found' (at least one second-view picture was seen), 'none' (the parts read held
# none) and 'unknown' (the file was not read, or the reading was not reliable).
SECOND_VIEWS_FOUND, SECOND_VIEWS_NONE, SECOND_VIEWS_UNKNOWN = 'found', 'none', 'unknown'
# How the sampler reads: this many short stretches of this many seconds each, spread through the file (#478).
SAMPLE_STRETCHES, SAMPLE_SECONDS = 4, 8.0
# The most bytes read from one stretch before it is stopped, and the most seconds one stretch may take.
SAMPLE_BYTE_LIMIT, SAMPLE_TIME_LIMIT = 512 * 1024 * 1024, 20
# The most seconds the whole sampling may take; stretches not started by then are left out.
SAMPLE_BUDGET = 60
# The same limits for a file on a network or cloud drive, where reading may have to download it (D-298); the byte cap per stretch is unchanged.
REMOTE_SAMPLE_TIME_LIMIT = REMOTE_SAMPLE_BUDGET = 300
# The environment key the app sets from the Settings switch (default on): '0' means do not check such files.
REMOTE_CHECK_KEY = 'MEEDYA_CHECK_REMOTE_SECOND_VIEWS'
# The sentence added to the answer for such a file.
REMOTE_NOTE = 'Checked (this file is on a network or cloud drive, so reading it may have downloaded it)'
# macOS file system names that are local disks. Anything else (a network share, a cloud drive's helper, a FUSE mount) is not read.
LOCAL_FILE_SYSTEMS = {'apfs', 'hfs', 'exfat', 'msdos', 'ntfs', 'udf', 'cd9660'}
# The flag macOS sets on a file whose data is in the cloud and not on this disk (SF_DATALESS).
DATALESS_FLAG = 0x40000000
# Answers already worked out in this run, by file, time and size and the sampling shape, so a repeat question reads nothing.
_SAMPLE_ANSWERS = {}
# Seconds the first-seconds read has already spent on a network or cloud file, by path, so the sampler that follows shares the one
# 300 s budget (D-298). The sampler takes the figure out when it starts. Each value is ((modified time, size), seconds): a figure
# noted for an earlier version of the file is ignored, so a file that changed between reads never inherits old time (#484).
_REMOTE_SPENT = {}


# The modified time and size of a file, which say whether it is still the same file. Input: the path. Output: (time, size) or (None, None).
def _file_marks(path):
    # Read the file's status.
    try:
        # Time in nanoseconds and size in bytes.
        info = Path(path).stat()
        # The two numbers.
        return info.st_mtime_ns, info.st_size
    # Unreadable.
    except OSError:
        # No numbers.
        return None, None


# Add seconds a network or cloud file's read took to the shared figure. Input: the path and the seconds.
def note_remote_spent(path, seconds):
    # The file as it is now.
    marks = _file_marks(path)
    # What is already counted for this very version of the file (none when the file changed).
    kept = _REMOTE_SPENT.get(str(path))
    # Only a figure for the same file version carries on.
    before = kept[1] if kept and kept[0] == marks else 0.0
    # Never negative, whatever the clock did.
    _REMOTE_SPENT[str(path)] = (marks, max(0.0, before + max(0.0, seconds)))


# Take the shared figure out and give it back. Input: the path. Output: seconds (0.0 when none, or when it belongs to an older
# version of the file); never negative.
def take_remote_spent(path):
    # Remove it whatever it holds, so a stale figure cannot linger.
    kept = _REMOTE_SPENT.pop(str(path), None)
    # Nothing noted, or a figure from another version of the file (or a bare number from an older caller).
    if not kept or not isinstance(kept, tuple) or kept[0] != _file_marks(path):
        # No time to take off.
        return 0.0
    # Never negative.
    return max(0.0, float(kept[1]))


# Count the HEVC pictures of the first layer and of the later layers in a stream of Annex B data (start codes 00 00 01).
# Input: an iterable of byte chunks. Output: (pictures in layer 0, pictures in a later layer). A picture here is a coded
# picture data unit (NAL unit types 0 to 31); nuh_layer_id is the 6-bit layer number in the second header byte, and a layer
# above 0 is a second view in MV-HEVC. Chunk edges may fall anywhere; the last four bytes of each chunk are carried over.
def count_layer_units(chunks):
    # The two counts.
    base = layered = 0
    # Bytes kept from the previous chunk.
    carry = b''
    # Walk the chunks as they come.
    for chunk in chunks:
        # Joined data to scan.
        data = carry + chunk
        # First start code.
        at = data.find(b'\x00\x00\x01')
        # Only a start code with its two header bytes complete can be read now.
        while at >= 0 and at + 5 <= len(data):
            # The NAL unit type: bits 1 to 6 of the first header byte.
            kind = (data[at + 3] >> 1) & 63
            # Types 0 to 31 hold picture data.
            if kind < 32:
                # The layer number: the last bit of the first byte and the top five bits of the second.
                if ((data[at + 3] & 1) << 5) | (data[at + 4] >> 3):
                    # A later layer: a second view.
                    layered += 1
                else:
                    # The first layer.
                    base += 1
            # Next start code.
            at = data.find(b'\x00\x00\x01', at + 3)
        # Keep the unread tail (a start code whose header is not all here yet starts in these four bytes).
        carry = data[-4:]
    # The counts.
    return base, layered


# The three answers of classify_second_view (#480).
ONE_VIEW, SECOND_VIEW_WITHOUT_SETUP, SECOND_VIEW_WITH_SETUP = 'one-view', 'second-view-without-setup', 'second-view-with-setup'
# How much of the start of an MKV is read to classify it, and the most bytes kept from that read.
CLASSIFY_SECONDS, CLASSIFY_BYTE_LIMIT, CLASSIFY_TIME_LIMIT = 5, 64 * 1024 * 1024, 30
# The classifications already worked out, by file, time, size and track.
_CLASSIFY_ANSWERS = {}


# The nuh_layer_id and type of an HEVC NAL unit from its first two header bytes.
# Input: the two bytes. Output: (layer, type). The layer is the last bit of byte 0 and the top five bits of byte 1.
def nal_layer_and_type(first, second):
    # Layer, then type (bits 1 to 6 of the first byte).
    return ((first & 1) << 5) | (second >> 3), (first >> 1) & 63


# Whether an HEVC decoder configuration (hvcC) lists a unit of the given types in a later layer.
# Input: the hvcC bytes and the NAL unit types to look for. Output: True or False. Anything malformed gives False.
def hvcc_has_layered(codec_private, kinds):
    # The array count is byte 22, after the 22-byte fixed part.
    if len(codec_private or b'') < 23:
        # No arrays.
        return False
    # Where the next array starts.
    at = 23
    # Walk the arrays: one byte of type, two of count, then each unit with a two-byte length.
    for _ in range(codec_private[22]):
        # The array header must fit.
        if at + 3 > len(codec_private):
            # Malformed.
            return False
        # How many units it holds.
        count = int.from_bytes(codec_private[at + 1:at + 3], 'big')
        # Past the header.
        at += 3
        # Each unit.
        for _ in range(count):
            # Its length must fit.
            if at + 2 > len(codec_private):
                # Malformed.
                return False
            # The unit's length.
            size = int.from_bytes(codec_private[at:at + 2], 'big')
            # The unit itself.
            unit = codec_private[at + 2:at + 2 + size]
            # Past it.
            at += 2 + size
            # A unit too short to have its header, or running past the end, is malformed.
            if size < 2 or len(unit) < size:
                # Malformed.
                return False
            # Read the header.
            layer, kind = nal_layer_and_type(unit[0], unit[1])
            # A later-layer unit of a wanted type.
            if layer > 0 and kind in kinds:
                # Found.
                return True
    # None.
    return False


# Say whether a file's video track holds a second eye and the settings needed to show it (#480). Pure: no file is touched.
# Input: the track's decoder configuration (hvcC bytes), samples as stored in an MKV (each unit is a length then the unit),
# and the length size in bytes (hvcC byte 21 & 3, plus 1). Output: ONE_VIEW (no unit in a layer above 0),
# SECOND_VIEW_WITHOUT_SETUP (such units but no layer-1 SPS and PPS in the configuration or the samples) or
# SECOND_VIEW_WITH_SETUP. Raises ValueError when the samples do not parse, so the caller can fail closed.
def classify_second_view(codec_private, sample_bytes, length_size):
    # The length size must be 1 to 4.
    if length_size not in (1, 2, 3, 4):
        # Not usable.
        raise ValueError('unusable length size')
    # Types of units seen above layer 0, and whether any of them is a picture.
    later_kinds = set()
    # Where the next unit starts.
    at = 0
    # Walk the length-prefixed units.
    while at < len(sample_bytes):
        # The length must fit.
        if at + length_size > len(sample_bytes):
            # Cut off.
            raise ValueError('truncated length')
        # The unit's length.
        size = int.from_bytes(sample_bytes[at:at + length_size], 'big')
        # The unit's bytes.
        unit = sample_bytes[at + length_size:at + length_size + size]
        # Past it.
        at += length_size + size
        # A unit that runs past the end, or has no header, is not a sample we can trust.
        if len(unit) < size or size < 2:
            # Not usable.
            raise ValueError('bad unit')
        # Layer and type.
        layer, kind = nal_layer_and_type(unit[0], unit[1])
        # Remember later-layer units.
        if layer > 0:
            # By type.
            later_kinds.add(kind)
    # No later-layer picture (types 0 to 31): one eye only.
    if not any(kind < 32 for kind in later_kinds):
        # One view.
        return ONE_VIEW
    # The setup: a later-layer SPS (33) and PPS (34) in the configuration or in the stream.
    has_sps = 33 in later_kinds or hvcc_has_layered(codec_private, {33})
    # And the PPS.
    has_pps = 34 in later_kinds or hvcc_has_layered(codec_private, {34})
    # Both are needed.
    return SECOND_VIEW_WITH_SETUP if has_sps and has_pps else SECOND_VIEW_WITHOUT_SETUP


# Read the first seconds of a video track as stored (no conversion), read only, bounded.
# Input: path, FFmpeg program, track number in the file. Output: the bytes, or None when they could not be read reliably.
# Local files only (sample_skip_reason); at most CLASSIFY_BYTE_LIMIT bytes and CLASSIFY_TIME_LIMIT seconds; an output that hit the
# byte limit is cut mid-unit, so it is trimmed to whole units by the caller's parse; a run that failed gives None.
def read_stored_samples(path, ffmpeg, index, length_size):
    # A file that may not be read.
    if sample_skip_reason(path) or not ffmpeg:
        # Not read.
        return None
    # Copy the track's packets as stored, to standard output, with no conversion.
    command = [ffmpeg, '-v', 'error', '-nostdin', '-i', str(path), '-map', f'0:{index}', '-t', str(CLASSIFY_SECONDS),
               '-c', 'copy', '-f', 'data', '-']
    # Start it.
    try:
        # The process.
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    # Cannot run.
    except OSError:
        # Not read.
        return None
    # Stop a run that goes on too long.
    timer = threading.Timer(REMOTE_SAMPLE_TIME_LIMIT if remote_reason(path) else CLASSIFY_TIME_LIMIT, process.kill)
    # Start the clock.
    timer.start()
    # When the read began, so a network file's time can be counted against the shared budget.
    began = time.monotonic()
    # Pieces read.
    pieces = []
    # Bytes so far.
    taken = 0
    # The program's exit code when it ended by itself (None when it was stopped here).
    code = None
    # Read to the end or the limit.
    try:
        # Until the program ends.
        while taken < CLASSIFY_BYTE_LIMIT:
            # One piece.
            piece = process.stdout.read(1 << 20)
            # The end.
            if not piece:
                # Let it finish and take its exit code (a program that will not finish leaves the code at None).
                try:
                    # Its exit code.
                    code = process.wait(timeout=5)
                # Still running.
                except subprocess.TimeoutExpired:
                    # No code: not a reliable reading.
                    code = None
                # Stop.
                break
            # Keep it.
            pieces.append(piece)
            # Count it.
            taken += len(piece)
    # Always stop the clock and the program.
    finally:
        # Stop the clock.
        timer.cancel()
        # Close the pipe.
        process.stdout.close()
        # End the program if it is still running.
        process.kill()
        # Collect it.
        process.wait()
        # Remember the time a network or cloud file took, for the sampler's share of the 300 s.
        if remote_reason(path):
            # Added to what is already counted.
            note_remote_spent(path, time.monotonic() - began)
    # A run that ended by itself with an error, or was stopped by the clock, is not a reliable reading.
    if taken < CLASSIFY_BYTE_LIMIT and code != 0:
        # Not read.
        return None
    # Joined.
    data = b''.join(pieces)
    # When the limit was reached the last unit is probably cut; keep only whole units.
    if taken >= CLASSIFY_BYTE_LIMIT:
        # Walk to the last whole unit.
        at = end = 0
        # Each unit.
        while at + length_size <= len(data):
            # Its end.
            stop = at + length_size + int.from_bytes(data[at:at + length_size], 'big')
            # Whole?
            if stop > len(data):
                # Cut here.
                break
            # Whole unit.
            at = end = stop
        # Keep the whole units.
        data = data[:end]
    # Nothing read.
    return data or None


# Why a file must not be sampled, or '' when it may be. Input: the path. Output: plain words or ''.
# Cloud and network files are read too (owner decision of 8 December 2026, D-298): the app reads a whole file for any remux
# anyway, and a skipped check leaves a one-eye file looking like real 3D. They are skipped only when the Settings switch
# 'Check cloud and network files for a missing second eye' is off (the environment key MEEDYA_CHECK_REMOTE_SECOND_VIEWS is '0').
def sample_skip_reason(path):
    # A file that cannot be examined at all.
    try:
        # Its status.
        Path(path).stat()
    # Unreadable.
    except OSError:
        # Plain words.
        return 'the file could not be read'
    # A remote file with the switch off.
    if remote_reason(path) and os.environ.get(REMOTE_CHECK_KEY) == '0':
        # Plain words.
        return 'switched off in Settings'
    # May be read.
    return ''


# Why a file is not on a local disk, or '' when it is. Input: the path. Output: plain words or ''.
# Used to give such a file a longer time limit and to say so (D-298); it never stops a read by itself.
def remote_reason(path):
    # Where the file is.
    text = str(Path(path).expanduser().resolve())
    # Cloud drives that live inside the home folder.
    if '/Library/CloudStorage/' in text or '/Library/Mobile Documents/' in text:
        # Plain words.
        return 'the file is on a cloud drive'
    # The status flags of the file.
    try:
        # Flags.
        flags = getattr(Path(text).stat(), 'st_flags', 0)
    # Unreadable: the other check says so.
    except OSError:
        # Nothing to add.
        return ''
    # Data held in the cloud only.
    if flags & DATALESS_FLAG:
        # Plain words.
        return 'the file is stored in the cloud and not on this disk'
    # The file system holding it.
    import output_names
    # Its name, such as 'apfs'.
    kind = output_names.filesystem_type(Path(text).parent)
    # Not known to be a local disk.
    if kind not in LOCAL_FILE_SYSTEMS:
        # Plain words.
        return 'the file is not on a local disk' + (f' ({kind})' if kind else '')
    # Local.
    return ''


# Read a few short stretches of an HEVC video track and count its second-view pictures, read only (#478).
# Input: path, the clip length in seconds, the FFmpeg program, the video track number in the file (or None for the first),
# and the sampling shape. Output: (state, words): state is SECOND_VIEWS_FOUND, SECOND_VIEWS_NONE or SECOND_VIEWS_UNKNOWN and
# the words say what was done. The whole file is never read; a file off a local disk, or shorter than the stretches, is not read.
def sample_second_views(path, duration, ffmpeg, index=None, stretches=SAMPLE_STRETCHES, seconds=SAMPLE_SECONDS):
    # The status of the file keys the saved answer; an unreadable file gets no key numbers and is refused below.
    try:
        # Time and size.
        info = Path(path).stat()
        # The key numbers.
        marks = (info.st_mtime_ns, info.st_size)
    # Unreadable.
    except OSError:
        # No numbers.
        marks = (None, None)
    # Saved answer for this very file and shape.
    key = (str(path), *marks, index, stretches, seconds)
    # Use it.
    if key in _SAMPLE_ANSWERS:
        # Time noted for this file's first-seconds read belongs to a run that is no longer going to happen: drop it (#484).
        _REMOTE_SPENT.pop(str(path), None)
        # Same answer, nothing read.
        return _SAMPLE_ANSWERS[key]
    # Work it out.
    answer = _sample_second_views(path, duration, ffmpeg, index, stretches, seconds)
    # Keep it for the next question.
    _SAMPLE_ANSWERS[key] = answer
    # Done.
    return answer


# The work behind sample_second_views, without the saved answers. Same input and output.
def _sample_second_views(path, duration, ffmpeg, index, stretches, seconds):
    # The clip length must be a usable number.
    try:
        # Seconds as a number.
        length = float(duration)
    # Not a number.
    except (TypeError, ValueError):
        # Nothing to place the stretches in.
        return SECOND_VIEWS_UNKNOWN, 'the length of the clip is not known'
    # The stretches must fit with room to spare.
    if not length >= stretches * seconds:
        # Plain words.
        return SECOND_VIEWS_UNKNOWN, 'the clip is shorter than the parts that would be read'
    # A file that may not be read.
    reason = sample_skip_reason(path)
    # Stop with it.
    if reason:
        # Plain words.
        return SECOND_VIEWS_UNKNOWN, reason
    # No FFmpeg, no reading.
    if not ffmpeg:
        # Plain words.
        return SECOND_VIEWS_UNKNOWN, 'FFmpeg was not found'
    # Whether the file is on a network or cloud drive (longer limits, and the answer says so).
    remote = bool(remote_reason(path))
    # The time each stretch and the whole check may take.
    limit, budget = (REMOTE_SAMPLE_TIME_LIMIT, REMOTE_SAMPLE_BUDGET) if remote else (SAMPLE_TIME_LIMIT, SAMPLE_BUDGET)
    # Time the first-seconds read already used on this network or cloud file counts against the one budget (D-298).
    spent = take_remote_spent(path) if remote else 0.0
    # The moment after which no new stretch is started.
    deadline = time.monotonic() + budget - spent
    # Totals over the stretches that gave a usable reading.
    base = layered = good = 0
    # Spread the stretches evenly, none touching the very start or end.
    for number in range(stretches):
        # Where this stretch starts.
        start = (length - seconds) * (number + 0.5) / stretches
        # Out of time: leave the rest.
        if time.monotonic() >= deadline:
            # Stop starting stretches.
            break
        # Copy the video track as Annex B data to standard output; the second view's pictures stay in it.
        command = [ffmpeg, '-v', 'error', '-nostdin', '-ss', f'{start:.3f}', '-t', f'{seconds:g}', '-i', str(path), '-map',
                   '0:v:0' if index is None else f'0:{index}', '-c', 'copy', '-bsf:v', 'hevc_mp4toannexb', '-f', 'hevc', '-']
        # Start it, reading its output in pieces.
        try:
            # The process.
            process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        # Cannot run.
        except OSError:
            # Next stretch.
            continue
        # Stop a stretch that runs too long.
        timer = threading.Timer(min(limit, max(1.0, deadline - time.monotonic())), process.kill)
        # Start the clock.
        timer.start()
        # Read it, up to the byte limit.
        try:
            # Pieces of output, stopped at the limit.
            def pieces(limit=SAMPLE_BYTE_LIMIT):
                # Bytes read so far.
                taken = 0
                # Until the program ends or the limit is reached.
                while taken < limit:
                    # One piece.
                    piece = process.stdout.read(1 << 20)
                    # The end.
                    if not piece:
                        # Stop.
                        return
                    # Count it.
                    taken += len(piece)
                    # Give it out.
                    yield piece
            # Count the pictures of this stretch.
            first, later = count_layer_units(pieces())
        # Always stop the clock and the program.
        finally:
            # Stop the clock.
            timer.cancel()
            # Close the pipe.
            process.stdout.close()
            # End the program if it is still running.
            process.kill()
            # Collect it.
            process.wait()
        # A stretch with no pictures at all gave nothing to go on.
        if first + later:
            # Add it up.
            base, layered, good = base + first, layered + later, good + 1
    # What is said about a remote file.
    note = f'. {REMOTE_NOTE}' if remote else ''
    # Any second-view picture settles it.
    if layered:
        # Plain words.
        return SECOND_VIEWS_FOUND, f'{layered} second-view pictures were found in {good} parts read{note}'
    # Needs at least two readable stretches to say "none" at all.
    if good >= 2 and base:
        # Plain words.
        return SECOND_VIEWS_NONE, f'no second-view pictures were found in {good} parts read ({base} pictures of the first view){note}'
    # The time ran out on a remote file.
    if remote and time.monotonic() >= deadline:
        # Plain words.
        return SECOND_VIEWS_UNKNOWN, 'the file took too long to read from the network or cloud drive'
    # Not reliable.
    return SECOND_VIEWS_UNKNOWN, 'too few of the parts could be read'


# Walk bounded EBML elements to inspect Matroska track metadata.
# A generator: yields (element id, data start offset, data end offset) for each child element
# found between the file's current position and `end`, leaving the reader at each element's
# end afterwards. Raises ValueError for a malformed header or a child that overruns its parent.
# See the EBML rules: https://www.rfc-editor.org/rfc/rfc8794.html
def ebml_children(file, end):
    # Read an EBML variable-width integer and return the decoded value with its length.
    def vint(first, identifier):
        # An empty read, or a first byte of 0, cannot start a valid variable-length integer.
        if len(first) != 1 or first[0] == 0:
            # Reject an impossible ID or size start byte.
            raise ValueError('Invalid Matroska element header.')
        # The count of leading zero bits in the first byte gives the total width in bytes (1 to 8).
        width = 9 - first[0].bit_length()
        # Read the remaining width-1 bytes.
        tail = file.read(width - 1)
        # A short read means the file ended mid-header.
        if len(tail) != width - 1:
            # The file ended inside an element header.
            raise ValueError('Truncated Matroska element header.')
        # Combine the bytes as a big-endian number.
        value = int.from_bytes(first + tail, 'big')
        # Element IDs keep their length-marker bits (so they match the published IDs);
        # sizes drop the marker bit by XOR with it. Returns (value, width).
        return value if identifier else value ^ (1 << (7 * width)), width
    # Keep reading elements until the parent's end offset is reached.
    while file.tell() < end:
        # Read the one-byte start of the ID; vint reads any further bytes. The width is not needed.
        item, _ = vint(file.read(1), True)
        # Read the size field the same way, keeping its width.
        size, width = vint(file.read(1), False)
        # Where this element's data begins.
        start = file.tell()
        # An all-ones size means "unknown size": the element runs to the end of its parent.
        finish = end if size == (1 << (7 * width)) - 1 else start + size
        # A child may not extend beyond its parent: the file is damaged.
        if finish > end:
            # Damaged file: a child must fit inside its parent.
            raise ValueError('A Matroska element extends past its parent.')
        # Hand this element to the caller...
        yield item, start, finish
        # ...then skip to the next sibling, whatever the caller read.
        file.seek(finish)


# Read the segment title from a Matroska file. Input: file path. Output: the title text, or
# None. Side effects: none (read-only). Raises ValueError for a damaged element header.
def mkv_segment_title(path):
    """The title in the Matroska segment information, or None when there is none.

    FFprobe reports a TITLE tag in its place when a file has both.
    """
    # Normalise to a Path so str and Path callers both work.
    path = Path(path)
    # Read-only binary open; closed automatically.
    with path.open('rb') as file:
        # Top-level elements, bounded by the file size.
        for kind, start, end in ebml_children(file, path.stat().st_size):
            # 0x18538067 is the Segment element; skip anything else (such as the EBML header).
            if kind != 0x18538067:
                # Not the Segment: skip it.
                continue
            # Position at the Segment's data so its children can be read.
            file.seek(start)
            # Look through the Segment's children.
            for kind, start, end in ebml_children(file, end):
                # 0x1549a966 is Info (segment information).
                if kind != 0x1549a966:
                    # Not Info: skip it.
                    continue
                # Move to the start of Info's data so its children can be read.
                file.seek(start)
                # Look through Info's children.
                for kind, start, end in ebml_children(file, end):
                    # 0x7ba9 is Title. Strip trailing NULs some writers add; decode UTF-8, replacing bad bytes.
                    if kind == 0x7ba9:
                        # Return the Title text.
                        return file.read(end - start).rstrip(b'\0').decode('utf-8', 'replace')
                # Info was found but had no Title.
                return None
    # No Segment, or no Info element.
    return None


# List every attachment in a Matroska file. Input: file path. Output: list of
# (UID, file name bytes, SHA-256 hex digest of the content); each part may be None or empty
# when the attachment lacks that field. Read-only; content is hashed in 1 MiB pieces so
# large attachments (fonts, cover art) never need to fit in memory.
# See https://www.matroska.org/technical/attachments.html
def mkv_attachments(path):
    """(identifier, file name, content digest) for every Matroska attachment."""
    # Accept a str or Path and work with a Path from here on.
    path = Path(path)
    # Accumulates one tuple per attached file.
    found = []
    # Open read-only in binary mode; the with-statement closes the file even on error.
    with path.open('rb') as file:
        # Children of the top level (the file's end is its size).
        for kind, start, end in ebml_children(file, path.stat().st_size):
            # 0x18538067 = Segment.
            if kind != 0x18538067:
                # Not the Segment: skip it.
                continue
            # Position the reader at the Segment's data.
            file.seek(start)
            # Children of the Segment.
            for kind, start, end in ebml_children(file, end):
                # 0x1941a469 = Attachments (the list of attached files).
                if kind != 0x1941a469:
                    # Not Attachments: skip it.
                    continue
                # Position at the Attachments data.
                file.seek(start)
                # Each child is one attachment entry.
                for kind, start, end in ebml_children(file, end):
                    # 0x61a7 = AttachedFile (one attachment).
                    if kind != 0x61a7:
                        # Not an AttachedFile: skip it.
                        continue
                    # Position at this attachment's data.
                    file.seek(start)
                    # Defaults used if the attachment omits a field.
                    identity, name, content = None, b'', None
                    # Fields of one attachment.
                    for kind, start, end in ebml_children(file, end):
                        # 0x46ae = FileUID, an unsigned integer.
                        if kind == 0x46ae:
                            # Read the UID bytes and convert them as a big-endian unsigned integer.
                            identity = int.from_bytes(file.read(end - start), 'big')
                        # 0x466e = FileName (kept as bytes, trailing NULs removed).
                        elif kind == 0x466e:
                            # Read the file name bytes and remove trailing NUL padding.
                            name = file.read(end - start).rstrip(b'\0')
                        # 0x465c = FileData, the attached file's bytes: hash instead of storing.
                        elif kind == 0x465c:
                            # SHA-256 hasher fed in pieces, so large attachments are never held in memory.
                            digest = hashlib.sha256()
                            # Bytes still to read.
                            left = end - start
                            # Walrus operator reads up to 1 MiB; an empty read (end of file) stops the loop.
                            while left and (block := file.read(min(left, 1 << 20))):
                                # Add this piece to the digest.
                                digest.update(block)
                                # Count the bytes still to read.
                                left -= len(block)
                            # The finished digest as lowercase hex text.
                            content = digest.hexdigest()
                    # One tuple per attachment (any part may be None or empty if absent).
                    found.append((identity, name, content))
    # The list of every attachment found.
    return found


# Read the stereo and relationship signals of each Matroska video track.
# Input: file path. Output: list of (video settings dict, relationships tuple), one per
# video track in file order; [] if no Tracks element exists. Read-only; may raise ValueError
# on damaged headers.
def mkv_video_signals(path):
    """Read per-track Matroska stereo mode, projection and track relationships."""
    # Accept a str or Path and work with a Path.
    path = Path(path)
    # Open read-only in binary mode; closed automatically.
    with path.open('rb') as file:
        # Children of the top level (file size is the end).
        for kind, start, end in ebml_children(file, path.stat().st_size):
            # 0x18538067 = Segment.
            if kind != 0x18538067:
                # Not the Segment: skip it.
                continue
            # Position at the Segment's data.
            file.seek(start)
            # Children of the Segment.
            for kind, start, end in ebml_children(file, end):
                # 0x1654ae6b = Tracks (the list of tracks).
                if kind != 0x1654ae6b:
                    # Not Tracks: skip it.
                    continue
                # One entry per video track.
                result = []
                # Position at the Tracks data.
                file.seek(start)
                # Each child is one track entry.
                for kind, start, end in ebml_children(file, end):
                    # 0xae = TrackEntry (one track).
                    if kind != 0xae:
                        # Not a TrackEntry: skip it.
                        continue
                    # values: track-level fields; video: fields from the Video sub-element.
                    values, video = {}, {}
                    # Position at this track's data.
                    file.seek(start)
                    # Fields of one track entry.
                    for kind, start, end in ebml_children(file, end):
                        # 0x83 = TrackType (1 = video); 0x6624 is TrackTranslate in the Matroska element list. It is not a track
                        # join; it is kept only so the raw bytes can be compared before and after the copy (a changed value
                        # means the track was altered).
                        if kind in (0x83, 0x6624):
                            # Keep raw bytes: the track type (0x83) and the 0x6624 field, compared as raw bytes.
                            values[kind] = file.read(end - start)
                        # 0xe0 = Video settings sub-element.
                        elif kind == 0xe0:
                            # Position at the Video settings data.
                            file.seek(start)
                            # Fields inside the Video element.
                            for kind, start, end in ebml_children(file, end):
                                # 0x53b8 = StereoMode, 0x53b9 = OldStereoMode, 0x7670 = Projection.
                                if kind in (0x53b8, 0x53b9, 0x7670):
                                    # The raw bytes of the field.
                                    payload = file.read(end - start)
                                    # Numbers are decoded to ints; the Projection element stays raw bytes for later comparison.
                                    video[kind] = int.from_bytes(payload, 'big') if kind != 0x7670 else payload
                    # Keep only video tracks (TrackType 1).
                    if int.from_bytes(values.get(0x83, b''), 'big') == 1:
                        # StereoMode 0 means "mono" (the default), so drop it to compare like with like.
                        if video.get(0x53b8) == 0:
                            # Remove the default so tracks that omit it compare equal.
                            del video[0x53b8]
                        # Relationships: only the 0x6624 value, when present.
                        result.append((video, tuple((key, values[key]) for key in (0x6624,) if key in values)))
                # Only the first Segment with a Tracks list is read.
                return result
    # No Segment or no Tracks element: no video signals.
    return []


# Make one track's Matroska signals comparable between two files.
# Input: (video settings, relationships) as returned by mkv_video_signals. Output: the same
# shape with the projection element decoded into a sorted tuple of (id, value) pairs, with
# default values left out. Pure function; may raise ValueError if the projection bytes are damaged.
def comparable_signals(signal):
    """One track's Matroska video signals with the projection read as values.

    The same projection can be written with its parts in another order, with numbers of another width, or with
    parts that only state the usual value (a flat picture, not turned).
    """
    # Unpack the (video fields, relationships) pair.
    video, relationships = signal
    # 0x7670 = Projection element, as raw bytes (or absent).
    projection = video.get(0x7670)
    # Nothing to normalise without a projection.
    if projection is None:
        # Nothing to decode: return the input unchanged.
        return video, relationships
    # Decoded (id, value) pairs collected here.
    values = []
    # Each part of the Projection element as (id, size, value).
    for identity, _, value in _projection_parts(projection):
        # 0x7672 = ProjectionPrivate (opaque bytes, kept as they are).
        if identity == 0x7672:
            # Keep the private data as it is.
            values.append((identity, value))
        # 0x7671 = ProjectionType: 0 is rectangular (flat), the default, so only keep non-zero values, as an integer.
        elif identity == 0x7671:
            # Only a non-zero projection type differs from the default.
            if any(value):
                # Store the type as an integer.
                values.append((identity, int.from_bytes(value, 'big')))
        # 4 or 8 byte values are the float/double angles (yaw, pitch, roll); '>f' / '>d' are big-endian float / double.
        elif len(value) in (4, 8):
            # Walrus operator: keep the angle only when it is non-zero (zero is the default).
            if number := struct.unpack('>f' if len(value) == 4 else '>d', value)[0]:
                # Store the non-zero angle.
                values.append((identity, number))
        # Anything else is kept verbatim.
        else:
            # Keep unknown parts as they are.
            values.append((identity, value))
    # Copy of the video settings without the raw projection.
    result = {key: value for key, value in video.items() if key != 0x7670}
    # Add the decoded projection back only if something non-default remains. Sorting makes the order irrelevant.
    if values:
        # Sorted tuple so the order the writer used does not matter.
        result[0x7670] = tuple(sorted(values))
    # The comparable pair.
    return result, relationships


# Generator used by comparable_signals: yields (element ID, start, raw bytes) for each part of a
# Matroska Projection element held in memory.
def _projection_parts(projection):
    # Wrap the bytes in a file-like object so the file-based EBML reader can be reused.
    with io.BytesIO(projection) as data:
        # Each child element of the projection: (element ID, start offset, end offset) in the byte string.
        for identity, start, end in ebml_children(data, len(projection)):
            # Move to the element's data and return its bytes.
            data.seek(start)
            # Yield one part at a time (a generator), so nothing is built that is not asked for.
            yield identity, start, data.read(end - start)


# Decide whether a Matroska Projection element only carries a flat-picture orientation.
# Input: raw Projection bytes. Output: True when it holds no 360-degree/spherical information and
# at most a 180-degree turn (or a mirror); False otherwise or if it cannot be parsed.
# Pure function; never raises for short or odd input.
def only_orientation(projection):
    """Whether a Matroska projection element says no more than how to turn or mirror a flat picture."""
    # position walks the bytes; values maps element ID -> raw value.
    position, values = 0, {}
    # Walk the projection part by part until all its bytes are used.
    while position < len(projection):
        # Each part is a two-byte identity, a one-byte size and the value.
        # Reject a part that is cut short, or whose size byte lacks the 0x80 one-byte-size marker.
        if position + 3 > len(projection) or not projection[position + 2] & 0x80:
            # A part that is cut short or has an unexpected size byte: not orientation-only.
            return False
        # Two-byte ID.
        kind = int.from_bytes(projection[position:position + 2], 'big')
        # One-byte size with the marker bit masked off.
        size = projection[position + 2] & 0x7f
        # The value bytes; if fewer than `size` remain the data is truncated.
        value = projection[position + 3:position + 3 + size]
        # The value was shorter than its declared size.
        if len(value) != size:
            # Truncated value: not orientation-only.
            return False
        # Remember the value and move to the next part.
        values[kind] = value
        # Step past this part: 2 ID bytes, 1 size byte and the value.
        position += 3 + size

    # Decode an angle element: a 4-byte float or 8-byte double, or 0.0 when absent or another length.
    def angle(kind):
        # The stored value of this element, or empty bytes when it is absent.
        value = values.get(kind, b'')
        # struct.unpack with '>f' reads a big-endian 4-byte float and '>d' an 8-byte double; any other length counts as 0.0 (https://docs.python.org/3/library/struct.html).
        return struct.unpack('>f' if len(value) == 4 else '>d', value)[0] if len(value) in (4, 8) else 0.0

    # True only if: just the known parts are present (type, yaw 0x7673, pitch 0x7674, roll 0x7675),
    # the type is rectangular (zero), pitch is zero, and yaw is 0 or +/-180 degrees.
    # Roll (0x7675) is the picture's in-plane rotation, which counts as orientation (D-043), so any roll value is allowed on
    # purpose and its value is not checked.
    return (set(values) <= {0x7671, 0x7673, 0x7674, 0x7675} and not any(values.get(0x7671, b''))
            and angle(0x7674) == 0 and abs(angle(0x7673)) in (0.0, 180.0))


# Clear the "array completeness" flag in an HEVC decoder configuration so MP4 and MKV copies compare equal.
# Input: bytes of an hvcC record. Output: a bytes copy with the flags cleared, or None when the
# record is too short, has an unknown version or is cut off.
def hevc_configuration_without_completeness(data):
    """HEVC setup data with each parameter-set list's "complete" mark cleared, or None when it cannot be read.

    MP4 and MKV set that mark differently for the same parameter sets, so it is cleared before comparing.
    This is the one place that does it (P19, #72).
    """
    # The fixed part of hvcC is 23 bytes, and byte 0 (configurationVersion) must be 1.
    if len(data) < 23 or data[0] != 1:
        # Too short, or an unknown version: it cannot be read, so give no answer.
        return None
    # A mutable copy so single bytes can be changed.
    result = bytearray(data)
    # The parameter-set arrays start after the 23 fixed bytes.
    offset = 23
    # data[22] is numOfArrays: how many parameter-set lists follow (VPS, SPS, PPS...).
    for _ in range(data[22]):
        # Each list starts with 1 byte (completeness bit + type) and a 2-byte count.
        if offset + 3 > len(data):
            # Cut off before the list header: give no answer.
            return None
        # Clear the top bit (array_completeness) and the reserved bit below it, which FFmpeg also rewrites (MakeMKV rips set it, #620).
        result[offset] &= 0x3f
        # Number of parameter sets in this list.
        count = int.from_bytes(data[offset + 1:offset + 3], 'big')
        # Move past the 3-byte list header.
        offset += 3
        # Step over each parameter set in this list.
        for _ in range(count):
            # Each parameter set is a 2-byte length then that many bytes.
            if offset + 2 > len(data):
                # Cut off inside a length field: give no answer.
                return None
            # The length of this parameter set.
            size = int.from_bytes(data[offset:offset + 2], 'big')
            # Move past its length field and its bytes.
            offset += 2 + size
    # Bytes after the last list are kept as they are, so two copies of the same setup data still compare equal (#195).
    return bytes(result) if offset <= len(data) else None


# Return hvcC data with completeness flags cleared, or unchanged when it cannot be parsed.
# Used before comparing source and output decoder setup. Pure function.
def normalized_hevc_configuration(data):
    """Account for FFmpeg rewriting the hvcC array-completeness flags; unreadable data is returned as it is."""
    # None means the data could not be read as an hvcC record.
    cleared = hevc_configuration_without_completeness(data)
    # Fall back to the original bytes in that case so the comparison still happens.
    return data if cleared is None else cleared


# The 24-byte 'pack' box that tells macOS how two eyes share one picture.
# Input: 'left_right' (side by side) or 'top_bottom'. Output: the whole box, size and name included. Pure function.
# Measured on macOS 15 (decision 290): the box is 'pack' holding a 'pkin' full box, whose 4 zero bytes are version and flags
# (without them macOS refuses the whole file) followed by 'side' or 'over'. It sits inside the 'vexu' box after 'eyes'.
def frame_packing_box(mode):
    # 'side' means side by side, 'over' means one picture over the other (top and bottom).
    word = {'left_right': b'side', 'top_bottom': b'over'}[mode]
    # pkin = packing kind; version/flags word first, then the four-letter word.
    return box(b'pack', box(b'pkin', b'\x00\x00\x00\x00' + word))


# Write the frame-packing boxes into video tracks of a finished MOV or MP4 whose index is at the end of the file.
# Input: path, and `kinds` mapping an output track ID to 'left_right' or 'top_bottom'. Side effects: rewrites the 'moov' box
# in place (media data is not moved). In each video sample entry of those tracks the old 'st3d' and 'vexu' boxes are dropped
# and rebuilt as 'st3d' straight after the codec setup box (FFmpeg's reader rejects it after 'pasp') and 'vexu' (eyes, then
# pack) at the end. Raises ValueError when the index is not last, a track is missing, or an entry is too short.
def add_frame_packing(path, kinds):
    """Add the 'pack' box macOS reads for side by side and top and bottom layouts (decision 290)."""
    # Walk down the path of box names and change the box at its end, returning the rebuilt payload.
    def visit(payload, names, change):
        # Rebuilt (type, payload) pairs.
        result = []
        # Each child box.
        for kind, data in atoms(payload):
            # On the path: go deeper, or change it at the last name.
            if kind == names[0]:
                # Descend or apply.
                data = visit(data, names[1:], change) if len(names) > 1 else change(data)
            # Keep the box.
            result.append((kind, data))
        # Rebuild this level.
        return encode_boxes(result)

    # Read and write without truncating, so the index can be rewritten in place.
    with Path(path).open('r+b') as file:
        # Where the index starts, whether it is last, and its children.
        offset, at_end, movie = mp4_movie_index(file)
        # A longer index may only overwrite the end of the file.
        if not at_end:
            # Refuse rather than damage media data.
            raise ValueError('The frame-packed layout box needs a staged tail index.')
        # The tracks still waiting to be changed.
        pending = dict(kinds)
        # Each box of the movie, with its position.
        for i, (kind, payload) in enumerate(movie):
            # Only tracks matter.
            if kind != b'trak':
                # Not a track box: leave it as it is.
                continue
            # The track's ID.
            track_id, _ = mp4_track_header(list(atoms(payload)))
            # Tracks not asked for are left alone.
            if track_id not in pending:
                # This track was not asked for: leave it as it is.
                continue
            # The layout for this track; popping lets leftovers be reported.
            mode = pending.pop(track_id)

            # Rebuild the sample descriptions of this track.
            def descriptions(data):
                # The rebuilt entries.
                updated = []
                # Skip the 8 bytes of version and entry count.
                for entry_type, entry in atoms(data[8:]):
                    # A video entry has 78 fixed bytes before its child boxes.
                    if len(entry) < 78:
                        # Too short to hold the fixed video fields: refuse.
                        raise ValueError('Invalid video sample entry.')
                    # Keep every box except the old layout boxes.
                    others = [(key, value) for key, value in atoms(entry[78:]) if key not in (b'st3d', b'vexu')]
                    # The codec setup box is the first of these; st3d goes straight after it.
                    others.insert(1 if others else 0, (b'st3d', bytes([0, 0, 0, 0, PACKED_MP4_MODES[mode]])))
                    # vexu: the eyes marker then the pack box.
                    others.append((b'vexu', bare_eyes_box() + frame_packing_box(mode)))
                    # Fixed part and the rebuilt children.
                    updated.append((entry_type, entry[:78] + encode_boxes(others)))
                # Re-attach version and count.
                return data[:8] + encode_boxes(updated)

            # Follow mdia -> minf -> stbl -> stsd to the descriptions.
            movie[i] = kind, visit(payload, (b'mdia', b'minf', b'stbl', b'stsd'), descriptions)
        # A named track that is not in the file is an error.
        if pending:
            # A requested track is missing from the file: refuse.
            raise ValueError('Could not find every video track for the frame-packed layout box.')
        # Write the new index over the old one.
        file.seek(offset)
        # The new movie box.
        file.write(box(b'moov', encode_boxes(movie)))
        # Cut off any leftover bytes.
        file.truncate()


# The 'eyes' box as it sits inside 'vexu': 'stri' holds a version/flags word then flag byte 3 (left and right eye views).
def bare_eyes_box():
    # 'eyes' wraps 'stri'.
    return box(b'eyes', box(b'stri', b'\x00\x00\x00\x00\x03'))


# Identify the basic stereo arrangement that can be represented in an MP4 output.
# Input: (stereo boxes per sample entry, track references) from mp4_video_signals. Output:
# 'top_bottom', 'left_right', or None when the track is anything more complicated (extra boxes,
# references, differing entries). Pure function.
def plain_mp4_stereo_mode(signal):
    # Split the pair: the stereo boxes of each sample entry, and the track references.
    entries, references = signal
    # Tracks with references, or with no stereo boxes at all, are not "plain".
    if references or not entries:
        # Not a plain arrangement: give no mode.
        return None
    # The exact bytes of an Apple 'vexu' payload holding only a 'eyes'/'stri' box whose flags say
    # a stereo view marker. It is treated as a bare marker that adds nothing beyond st3d
    # (the meaning of each byte is not recorded here: Reason not recorded).
    bare_eyes = b'\x00\x00\x00\x15eyes\x00\x00\x00\rstri\x00\x00\x00\x00\x03'
    # The stereo mode found for each sample entry.
    modes = []
    # Look at every sample entry of the track.
    for entry in entries:
        # The 'st3d' payloads of this entry; exactly one is required.
        layout = [data for key, data in entry if key == b'st3d']
        # st3d payload = 4 bytes version/flags + 1 mode byte; match it against the known packed modes.
        mode = next((name for name, code in PACKED_MP4_MODES.items()
                     if layout and layout[0] == bytes([0, 0, 0, 0, code])), None)
        # The vexu payloads the entry may hold: the bare marker, or the marker followed by the 'pack' box that
        # states the same layout as st3d (macOS reads the frame-packed layout only from there; decision 290).
        allowed = {bare_eyes} | ({bare_eyes + frame_packing_box(mode)} if mode else set())
        # Reject unless there is one st3d and nothing else except an allowed vexu.
        if len(layout) != 1 or any(key != b'st3d' and (key, data) not in {(b'vexu', item) for item in allowed}
                                   for key, data in entry):
            # More than one layout box, or any other box: not plain.
            return None
        # The mode found from the st3d payload.
        modes.append(mode)
    # All sample entries must agree; otherwise there is no single plain mode.
    return modes[0] if len(set(modes)) == 1 else None


# Translate retained video references to their new IDs after a mux.
# Input: references as (kind, payload of 4-byte big-endian source track IDs) and `ids`, a map
# from source track ID to output track ID. Output: tuple of (kind, payload with new IDs).
# Raises ValueError when a payload length is not a multiple of 4 or a target track has no output.
def mapped_references(references, ids):
    # The new payloads, built in order.
    mapped = []
    # Each reference kind with its payload of track IDs.
    for kind, data in references:
        # Track IDs are 4 bytes each, so any other length is corrupt.
        if len(data) % 4:
            # A payload that is not a whole number of 4-byte IDs is corrupt.
            raise ValueError('Invalid MP4 video track references.')
        # Split the payload into integers.
        targets = [int.from_bytes(data[i:i + 4], 'big') for i in range(0, len(data), 4)]
        # A reference to a track that did not make it into the output cannot be kept.
        if any(target not in ids for target in targets):
            # A reference to a track missing from the output cannot be kept.
            raise ValueError('A stereoscopic MP4 video reference has no matching output track.')
        # Rebuild the payload from the new IDs.
        mapped.append((kind, b''.join(ids[target].to_bytes(4, 'big') for target in targets)))
    # Return an immutable tuple of the mapped references.
    return tuple(mapped)


# Write saved stereo boxes and track references back into a finished MP4 file.
# Inputs: path of the output file, `signals` (from mp4_video_signals on the source), and `ids`
# (source track ID -> output track ID). Side effects: rewrites the file's 'moov' box in place
# and truncates the file to its new end; the media data is not moved. Raises ValueError when
# the index is not at the end of the file, a sample description count changed, an entry is
# invalid, or some source track has no match in the output.
def restore_mp4_video_signals(path, signals, ids):
    """Restore native descriptors in a staged tail index, retaining media offsets."""
    # Walk the native box hierarchy while checking for the requested video signals.
    def visit(payload, children, change):
        # Rebuilt (type, payload) pairs.
        result = []
        # Go through each child box of this level.
        for kind, data in atoms(payload):
            # When this box is the next one on the path, either go deeper or apply the change at the last level.
            if kind == children[0]:
                # Descend one more level, or apply the change at the last level of the path.
                data = visit(data, children[1:], change) if len(children) > 1 else change(data)
            # Keep the box, changed or not.
            result.append((kind, data))
        # Rebuild this level as bytes; encode_boxes writes the new sizes.
        return encode_boxes(result)

    # 'r+b' opens for reading and writing without truncating, so the index can be rewritten in place.
    with Path(path).open('r+b') as file:
        # offset: where 'moov' starts; at_end: whether it is the last box; movie: its child boxes.
        offset, at_end, movie = mp4_movie_index(file)
        # Rewriting 'moov' in place is only safe when it is last: its size may change and nothing may follow it
        # (a moov before the media data would shift every sample offset).
        if not at_end:
            # Refuse: the movie index is not last, so rewriting it could move media data.
            raise ValueError('Stereoscopic MP4 metadata needs a staged tail index.')
        # Map output track ID -> (stereo boxes, references with IDs translated), for tracks that have any signal.
        lookup = {ids[source_id]: (entries, mapped_references(refs, ids))
                  for source_id, (entries, refs) in signals.items() if any(entries) or refs}
        # enumerate gives the position so the changed track can replace its entry in `movie`.
        for i, (kind, payload) in enumerate(movie):
            # Only track boxes are of interest.
            if kind != b'trak':
                # Not a track box: leave it as it is.
                continue
            # The track's child boxes.
            track = list(atoms(payload))
            # The track's ID, from its header box (the second value is not needed).
            track_id, _ = mp4_track_header(track)
            # Tracks with nothing to restore are left alone.
            if track_id not in lookup:
                # No saved signal for this track: next track.
                continue
            # pop() removes it so any left over at the end can be reported.
            entries, references = lookup.pop(track_id)

            # Restore stereo boxes inside each verified sample description.
            def descriptions(data):
                # Skip the 8 bytes of version/flags + entry count to reach the entries.
                current = list(atoms(data[8:]))
                # The output must have the same number of sample entries as the source.
                if len(current) != len(entries):
                    # A different number of sample entries means the output does not match the source.
                    raise ValueError('Stereoscopic video sample description count changed.')
                # The rebuilt entries.
                updated = []
                # Pair each output entry with the saved stereo boxes for the same position.
                for (entry_type, entry), tags in zip(current, entries):
                    # A video sample entry needs its 78 fixed bytes.
                    if len(entry) < 78:
                        # An entry shorter than the fixed fields is invalid.
                        raise ValueError('Invalid stereoscopic video sample entry.')
                    # Keep the entry's non-stereo child boxes (codec setup etc.).
                    existing = [(key, value) for key, value in atoms(entry[78:]) if key not in STEREO_BOXES]
                    # Fixed part + other boxes + the saved stereo boxes.
                    updated.append((entry_type, entry[:78] + encode_boxes(existing + list(tags))))
                # Re-attach the 8-byte header in front of the rebuilt entries.
                return data[:8] + encode_boxes(updated)

            # Rebuild the track with changed descriptions, following the path mdia -> minf -> stbl -> stsd.
            updated = list(atoms(visit(payload, (b'mdia', b'minf', b'stbl', b'stsd'), descriptions)))
            # Only when references were saved for this track.
            if references:
                # Existing track references of other kinds are kept...
                refs = [(key, data) for box_type, value in updated if box_type == b'tref'
                        for key, data in atoms(value) if key not in VIDEO_REFERENCES]
                # ...the old 'tref' box is dropped...
                updated = [(key, data) for key, data in updated if key != b'tref']
                # ...and a new one is added with the kept and restored references.
                updated.append((b'tref', encode_boxes(refs + list(references))))
            # Put the rebuilt track back in the movie.
            movie[i] = kind, encode_boxes(updated)
        # Any source track still in the lookup had no counterpart in the output file.
        if lookup:
            # Saved signals with no matching output track mean the files do not correspond.
            raise ValueError('Could not match all stereoscopic MP4 tracks.')
        # Go back to where 'moov' began and write the new one over it.
        file.seek(offset)
        # Write the new movie box.
        file.write(box(b'moov', encode_boxes(movie)))
        # The new box may be shorter than the old, so cut off any leftover bytes.
        file.truncate()


# The per-file Stereoscopic choice (#447, D-280). 'auto' keeps what the file says; 'off' marks the video as flat (2D);
# the other four state a packed layout: side by side or top and bottom, with the left or the right eye first. The names
# are FFmpeg's names for the Matroska StereoMode values 1, 11, 3 and 2.
STEREO_CHOICES = ('auto', 'off', 'left_right', 'right_left', 'top_bottom', 'bottom_top')
# The choices that state a layout (not 'auto' or 'off').
LAYOUT_CHOICES = ('left_right', 'right_left', 'top_bottom', 'bottom_top')
# The bare eye-view marker inside Apple's 'vexu' box that goes with a packed layout in an MP4; plain_mp4_stereo_mode accepts it.
BARE_VEXU = bare_eyes_box()


# Read a job's Stereoscopic value. Input: the value (None or missing means auto). Output: one of STEREO_CHOICES.
# Raises ValueError with a plain-English reason when the value is not one of them.
def normalise_choice(value):
    # No value is the default: keep what the file says.
    if value is None or value == '':
        # Auto.
        return 'auto'
    # A known name, in any capitals.
    if isinstance(value, str) and value.strip().casefold() in STEREO_CHOICES:
        # The canonical name.
        return value.strip().casefold()
    # Anything else cannot be understood: say what is accepted.
    raise ValueError('The Stereoscopic choice must be Auto, Off, Side by side or Top and bottom (left or right eye first). '
                     'Nothing was saved.')


# The stereo boxes a sample description gets for a choice. Input: a choice. Output: a tuple of
# (box type, payload) pairs: empty for 'off'; for the left-eye-first layouts the 'st3d' layout box and 'vexu', which holds
# the eye marker and the 'pack' box macOS reads (decisions 290 and 294), in MP4 and MOV alike. Right-eye-first layouts are refused by the
# caller (a layout box cannot say which eye is first), so they raise ValueError here.
def choice_boxes(choice):
    # Flat video carries no layout box.
    if choice == 'off':
        # Nothing to write.
        return ()
    # Only the two left-first layouts can be stated.
    if choice not in PACKED_MP4_MODES:
        # A caller bug: right-first layouts must be refused earlier.
        raise ValueError('MP4 and MOV can only say side by side or top and bottom with the left eye first.')
    # st3d: 4 bytes of version and flags, then the mode byte; then vexu: the eye marker and the pack box.
    return ((b'st3d', bytes([0, 0, 0, 0, PACKED_MP4_MODES[choice]])),
            (b'vexu', bare_eyes_box() + frame_packing_box(choice)))


# The stereo boxes of one sample description after a choice, in the order the file holds them: the layout box first, the
# other stereo boxes, then 'vexu'. Input: the description's stereo boxes (tuple of pairs) and the choice. Output: a tuple of pairs. Pure function.
def boxes_after_choice(entry, choice):
    # The boxes the choice writes: nothing, or the layout box and 'vexu'.
    chosen = choice_boxes(choice)
    # Every stereo box except the old layout box and eye marker.
    others = tuple((key, data) for key, data in entry if key not in (b'st3d', b'vexu'))
    # Layout box, the others, then vexu.
    return chosen[:1] + others + chosen[1:]


# Write a choice's layout boxes into the sample descriptions of some video tracks of a finished MP4 or MOV, in place.
# Input: path, the track IDs to change and the choice ('off' or a left-first layout). Side effects: rewrites the movie
# index (which must be the last box) and truncates the file; the media data is not moved. Raises ValueError when the
# index is not at the end, a track is missing or an entry is invalid. Other boxes of each description are kept as they are.
def set_mp4_layout(path, track_ids, choice):
    # The wanted track IDs; any left over at the end were not found.
    wanted = set(track_ids)

    # Rewrite the descriptions of one track's 'stsd' payload.
    def descriptions(data):
        # Skip version, flags and the entry count to reach the entries.
        entries = list(atoms(data[8:]))
        # The rebuilt entries.
        rebuilt = []
        # Each description.
        for entry_type, entry in entries:
            # A video description has 78 fixed bytes.
            if len(entry) < 78:
                # Not a video description.
                raise ValueError('Invalid stereoscopic video sample entry.')
            # Children other than the layout box and the eye marker are kept, in order.
            keep = [(key, value) for key, value in atoms(entry[78:]) if key not in (b'st3d', b'vexu')]
            # The chosen boxes: the layout box goes straight after the codec setup box (FFmpeg's reader rejects it after 'pasp')
            # and 'vexu' goes last, as add_frame_packing writes them.
            chosen = choice_boxes(choice)
            # The layout box first (when there is one), then the rest, then vexu.
            keep[1 if keep else 0:1 if keep else 0] = chosen[:1]
            # Fixed part and the rebuilt children.
            rebuilt.append((entry_type, entry[:78] + encode_boxes(keep + list(chosen[1:]))))
        # The header again, then the entries.
        return data[:8] + encode_boxes(rebuilt)

    # Walk mdia, minf, stbl, stsd and change the descriptions at the end of that path.
    def walk(data, names):
        # Rebuilt children of this level.
        result = []
        # Each child.
        for key, value in atoms(data):
            # On the path: go deeper, or change the descriptions at the last level.
            if key == names[0]:
                # Deeper or changed.
                value = walk(value, names[1:]) if len(names) > 1 else descriptions(value)
            # Keep it.
            result.append((key, value))
        # This level as bytes.
        return encode_boxes(result)

    # Open for reading and writing without truncating.
    with Path(path).open('r+b') as file:
        # Where the movie index starts, whether it is last, and its child boxes.
        offset, at_end, movie = mp4_movie_index(file)
        # Rewriting the index is only safe when nothing follows it.
        if not at_end:
            # Refuse rather than move media data.
            raise ValueError('The stereo layout needs a staged tail index.')
        # Go through the movie index.
        for i, (kind, payload) in enumerate(movie):
            # Only tracks.
            if kind != b'trak':
                # Not a track.
                continue
            # Its ID, from the track header.
            track_id, _ = mp4_track_header(list(atoms(payload)))
            # Not one of the wanted tracks: leave it.
            if track_id not in wanted:
                # Next track.
                continue
            # Found it.
            wanted.discard(track_id)
            # The rebuilt track.
            movie[i] = kind, walk(payload, (b'mdia', b'minf', b'stbl', b'stsd'))
        # A wanted track that was not in the file.
        if wanted:
            # The files do not correspond.
            raise ValueError('Could not find the video track to mark.')
        # Write the new index over the old one.
        file.seek(offset)
        # The movie box.
        file.write(box(b'moov', encode_boxes(movie)))
        # The new box may be shorter.
        file.truncate()


# A probed stream as it would read after a choice. Input: the stream and the choice. Output: a copy (the original is
# untouched) whose stereo_mode tag says the choice and whose 'Stereo 3D' side data is dropped (the written file's own is
# read back); 'off' has no stereo_mode tag.
def stream_after_choice(stream, choice):
    # Nothing changes for auto.
    if choice == 'auto':
        # The same stream.
        return stream
    # A copy, so the probed source stays as probed.
    changed = dict(stream)
    # The tags without any stereo_mode (any capitals).
    tags = {key: value for key, value in stream.get('tags', {}).items() if key.casefold() != 'stereo_mode'}
    # A layout adds its tag.
    if choice in LAYOUT_CHOICES:
        # FFprobe names the layout the same way as the choice.
        tags['stereo_mode'] = choice
    # Put the tags back.
    changed['tags'] = tags
    # The old layout side data goes.
    changed['side_data_list'] = [item for item in stream.get('side_data_list', []) if item.get('side_data_type') != 'Stereo 3D']
    # The copy.
    return changed
