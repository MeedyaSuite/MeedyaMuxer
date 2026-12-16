# Read the sound-description boxes of an MP4 or MOV that FFmpeg regenerates or drops (#323, D-155).
# Copyright © 2026 MWBM Partners. All rights reserved.

# How it fits: the MP4/MOV write paths in src/engine/remux_helper.py call `audio_entries` on the source and on the written file and
# pass both lists to `problems`; the sentences it returns stop the job so a copy never quietly loses the Dolby Atmos label or
# the ambisonic marking. Box layout follows the ISO base media file format (ISO/IEC 14496-12), described at
# https://www.loc.gov/preservation/digital/formats/fdd/fdd000079.shtml, with box names registered at
# https://mp4ra.org/registered-types/boxes. Boxes are size-prefixed: a 4-byte big-endian size then a 4-byte type, and a size
# of 1 means a 64-bit size follows. No link is listed for the dec3 (ETSI TS 102 366 Annex F) or SA3D (Spatial Audio box) layouts.
"""Three boxes inside the sound description of an MP4 or MOV track matter to Apple devices and are not carried by a copy:

- `dec3` ends, for Dolby Atmos in E-AC-3 (JOC), in two extra bytes: a flag and a complexity index. Devices use them to
  call the track Dolby Atmos. FFmpeg writes `dec3` again from the stream it copies and does not keep the source's
  extra bytes (measured on a generated file whose `dec3` was extended by hand).
- `udts` is the settings box of DTS:X Profile 2 (DTS-UHD) sound. A copy to MOV by FFmpeg drops it without any error (measured
  on a hand-made file), which leaves sound no player can open (D-310).
- `SA3D` marks the sound as ambisonic (its order, channel order and normalisation). FFmpeg does not read it as an
  ambisonic layout and a copy to MP4 or MOV does not write it (measured on a generated file with a hand-made `SA3D`).

This module only reads boxes; it writes nothing. A track it cannot read is reported as None, never as "has neither".
"""
# struct unpacks the big-endian size and type fields of boxes (https://docs.python.org/3/library/struct.html).
import struct

# Size in bytes of the fixed part of a version 0 sound sample entry after its 8-byte box header: 6 reserved bytes, a 2-byte data reference
# index, then version, revision, vendor, channel count, sample size, compression id, packet size and a 4-byte sample rate.
PLAIN_ENTRY = 28   # the fixed fields of a version 0 sound sample entry, after its 8-byte box header


# Gives the offset where a box's contents start. Inputs: data (bytes), at (offset of the box's first byte). Output: at + 8, or at + 16
# when the 32-bit size field is 1, which means a 64-bit size follows it. Reads only the 4-byte size field.
def body(data, at):
    """Where a box's contents begin: 8 bytes after its start, or 16 when its size is written in 64 bits."""
    # '>I' reads a big-endian unsigned 32-bit integer; [0] takes the single value from the tuple.
    return at + (16 if struct.unpack('>I', data[at:at + 4])[0] == 1 else 8)


# Generator over the boxes found between two offsets. Inputs: data, start and end offsets. Yields (offset, size, type) for each
# box, in order. Stops quietly at the first box that is too small or runs past `end`, so damaged data gives fewer boxes, never an error.
def boxes(data, start, end):
    # Offset of the next box to read.
    at = start
    # Need at least 8 bytes left for a box header.
    while at + 8 <= end:
        # '>I4s' reads a big-endian 32-bit size and a 4-byte type (bytes).
        size, kind = struct.unpack('>I4s', data[at:at + 8])
        # Size 1 means the real size is a 64-bit number just after the type, if it fits.
        if size == 1 and at + 16 <= end:
            # '>Q' reads a big-endian unsigned 64-bit integer.
            size = struct.unpack('>Q', data[at + 8:at + 16])[0]
        # A box smaller than its own header, or longer than the space, means damage; stop. (A size of 0, meaning "to the end of the file", is also stopped here.)
        if size < 8 or at + size > end:
            # Stop the generator.
            return
        # Hand one box to the caller.
        yield at, size, kind
        # Move to the next box.
        at += size


# Finds boxes by a path of types. Inputs: data; path, a list such as [b'mdia', b'hdlr'] whose first entry is looked for among the
# boxes between start and end; end defaults to the length of data. Output: list of (start offset, size) of every box at the end of the path.
# Recurses into each matching box's contents.
def find(data, path, start=0, end=None):
    """Every box at the end of the given path of box types, as (start, size) pairs."""
    # None means "to the end of the data".
    end = len(data) if end is None else end
    # Results, collected across all matches.
    found = []
    # Walk the boxes at this level.
    for at, size, kind in boxes(data, start, end):
        # Only boxes whose type is the next one on the path matter.
        if kind == path[0]:
            # At the end of the path keep the box; otherwise look inside it (its contents start after its header).
            found += [(at, size)] if len(path) == 1 else find(data, path[1:], body(data, at), at + size)
    # All the boxes found.
    return found


# Reads the Dolby Atmos (JOC) flag from the payload of a dec3 box (E-AC-3 specific box). Input: payload, the box contents
# (after its header). Output: (flag, complexity index) when the extra bytes are present, (False, None) when the box has none, or None when it cannot be read.
# Layout: 13 bits data rate and 3 bits for the number of independent substreams minus one; then for each substream 3 bytes, or 4 when it has dependent substreams.
def dec3_details(payload):
    """(joc flag, complexity index) from the payload of a dec3 box, or None when the box cannot be read."""
    # An IndexError (reading past the end of the payload) means a truncated box; handled below.
    try:
        # Low 3 bits of the second byte are the number of independent substreams minus 1.
        count = (payload[1] & 7) + 1
        # Substream records start after the 2-byte header.
        at = 2
        # One record per independent substream.
        for _ in range(count):
            # Number of dependent substreams: bits 4..1 of the third byte of the record.
            dependent = (payload[at + 2] >> 1) & 15
            # With dependent substreams a 9-bit channel map follows; without, one reserved bit. Both end on a byte, so a record is 4 bytes with dependent substreams and 3 without.
            at += 4 if dependent else 3
        # Whatever follows the last substream record is the extension bytes.
        rest = payload[at:]
    # Truncated.
    except IndexError:
        # Cannot be read: report None rather than guess.
        return None
    # Two extra bytes: bit 0 of the first is flag_ec3_extension_type_a (1 means Dolby Atmos JOC) and the second is complexity_index_type_a.
    if len(rest) >= 2:
        # Return the flag as True or False and the complexity index.
        return bool(rest[0] & 1), rest[1]
    # No extra bytes: not Atmos (False), no index.
    return False, None


# Reads the RepresentationType of a ddts box (the DTS settings box of an MP4 or MOV; ETSI TS 102 114 Annex E, Table E-4). Input: payload,
# the box contents. Output: the 3-bit value (3 = processed for headphone playback, 2 = Lt/Rt matrix-encoded, 0 = for mixing), or None when
# the box is too short or its ChannelLayout is not 0 (the value is valid only then). Layout: sampling frequency 32, max bit rate 32, average bit
# rate 32, PCM depth 8 (13 bytes), then frame duration 2, stream construction 5, core LFE 1, core layout 6, core size 14, stereo downmix 1,
# representation 3, channel layout 16. Not checked against a real file (issue #342).
def ddts_representation(payload):
    """The RepresentationType of a ddts box payload, or None when not stated or unreadable."""
    # 13 bytes, 3 bytes of core fields and the 16-bit channel layout: 19 bytes.
    if len(payload) < 19:
        # Too short to hold the field.
        return None
    # The representation type is the last 3 bits of the byte at offset 16; the channel layout is the next two bytes.
    return payload[16] & 7 if payload[17:19] == b'\x00\x00' else None


# Limit on the movie index we are willing to load: 256 MB.
MOST_MOOV = 256 * 1024 * 1024   # a movie index larger than this is not read (it would need that much memory)


# Loads only the movie index (moov box) of a file. Input: path. Output: bytes of the top-level moov box, or None when none is found, it is
# damaged or it is larger than MOST_MOOV. Side effect: reads the file in small steps; never loads the media data.
def read_moov(path):
    """The bytes of the top-level `moov` box only, found by walking the top-level boxes by their sizes, so a file of
    any size is never read whole. None when there is no readable `moov` or it is larger than MOST_MOOV."""
    # Any file or struct error means "not readable".
    try:
        # with-statement closes the file even if an error is raised (https://docs.python.org/3/reference/compound_stmts.html#with).
        with open(path, 'rb') as handle:
            # Seek to the end (whence 2) to learn the file size.
            handle.seek(0, 2)
            # tell() reports the position, which is now the length.
            length = handle.tell()
            # Offset of the next top-level box.
            at = 0
            # Need a full box header.
            while at + 8 <= length:
                # Jump to this box.
                handle.seek(at)
                # Read enough for a normal or 64-bit header.
                head = handle.read(16)
                # Normal 32-bit size and type.
                size, kind = struct.unpack('>I4s', head[:8])
                # Size 1: the real size is in the next 8 bytes.
                if size == 1 and len(head) == 16:
                    # Read the 64-bit size.
                    size = struct.unpack('>Q', head[8:16])[0]
                # Size 0: the box runs to the end of the file.
                elif size == 0:
                    # Compute that size.
                    size = length - at
                # Damaged or past the end of the file.
                if size < 8 or at + size > length:
                    # Give up.
                    return None
                # Found the movie index.
                if kind == b'moov':
                    # Too big to load safely.
                    if size > MOST_MOOV:
                        # Give up.
                        return None
                    # Go back to the start of the box.
                    handle.seek(at)
                    # Return the whole box, header included.
                    return handle.read(size)
                # Skip to the next top-level box.
                at += size
    # A read error or a short header (struct.error).
    except (OSError, struct.error):
        # Not readable.
        return None
    # No moov box found.
    return None


# Lists the sound tracks of a file with what matters here. Input: path. Output: list of dicts in file order, each with codec (the 4-letter sample
# entry type such as ec-3), dec3 (the tuple from dec3_details or None), sa3d (the SA3D payload bytes or None) and
# readable (True when the entry is a version this module can step through, so its child boxes were searched; False means the
# child boxes were not looked at, so "no dec3" or "no SA3D" is not proof); None when the file is not readable MP4 or MOV.
def audio_entries(path):
    """One dict for each sound track, in file order: {'codec': four letters, 'dec3': (joc, complexity) or None, 'sa3d':
    the payload bytes or None, 'readable': True when the entry's version could be stepped through}. 'readable' False means
    its child boxes were not searched. Returns None when the file cannot be read as MP4 or MOV."""
    # Load the movie index.
    data = read_moov(path)
    # Unreadable file.
    if data is None:
        # Report None, not an empty list.
        return None
    # One dict per sound track.
    found = []
    # Every track box inside moov.
    for track in find(data, [b'moov', b'trak']):
        # Find the track's handler box (hdlr), searched inside that track only.
        handler = find(data, [b'mdia', b'hdlr'], body(data, track[0]), track[0] + track[1])
        # The handler type sits 16 bytes after the box start (header 8, version and flags 4, pre-defined 4); 'soun' means sound. Other tracks are skipped.
        if not handler or data[handler[0][0] + 16:handler[0][0] + 20] != b'soun':
            # Not a sound track.
            continue
        # Find the sample description box (stsd) of this track.
        stsd = find(data, [b'mdia', b'minf', b'stbl', b'stsd'], body(data, track[0]), track[0] + track[1])
        # Default entry: nothing known yet.
        entry = {'codec': None, 'dec3': None, 'sa3d': None, 'udts': None, 'ddts_representation': None, 'readable': False}
        # Only if the track has a sample description.
        if stsd:
            # The first sample entry starts 16 bytes into stsd (header 8, version and flags 4, entry count 4).
            first = stsd[0][0] + 16
            # Make sure the entry header fits.
            if first + 8 <= len(data):
                # Entry size and its four-letter type, such as 'ec-3'.
                size, kind = struct.unpack('>I4s', data[first:first + 8])
                # Sound entry version, 2 bytes at offset 16 in the entry; 99 stands for "cannot tell".
                version = struct.unpack('>H', data[first + 16:first + 18])[0] if first + 18 <= len(data) else 99
                # How many bytes to skip to reach the child boxes: 28 for version 0 and 44 for version 1 (which adds four 32-bit fields); other versions are not stepped through.
                skip = {0: PLAIN_ENTRY, 1: PLAIN_ENTRY + 16}.get(version)
                # Keep the type as text; latin-1 maps every byte to a character, so it never fails.
                entry['codec'] = kind.decode('latin-1')
                # Only versions this module understands.
                if skip is not None:
                    # Mark it readable.
                    entry['readable'] = True
                    # A MOV keeps the codec's own boxes inside a 'wave' box.
                    # Stack of (start, end) ranges still to search for child boxes, starting with the entry's own children.
                    places = [(first + 8 + skip, first + size)]
                    # Until every range has been searched.
                    while places:
                        # Take one range.
                        low, high = places.pop()
                        # Walk the boxes in it.
                        for at, length, name in boxes(data, low, high):
                            # Look inside a wave box too.
                            if name == b'wave':
                                # Queue its contents for searching.
                                places.append((body(data, at), at + length))
                            # The E-AC-3 specific box.
                            elif name == b'dec3':
                                # Decode it (payload is the contents after the header).
                                entry['dec3'] = dec3_details(data[body(data, at):at + length])
                            # The spherical audio box.
                            elif name == b'SA3D':
                                # Keep its raw payload as bytes.
                                entry['sa3d'] = bytes(data[body(data, at):at + length])
                            # The DTS-UHD settings box (DTS:X Profile 2); FFmpeg drops it in a copy (D-310).
                            # The classic DTS settings box (ddts): its RepresentationType says headphone (3) or Lt/Rt (2) (D-311).
                            elif name == b'ddts':
                                # Keep the value only when the box says so.
                                entry['ddts_representation'] = ddts_representation(data[body(data, at):at + length])
                            elif name == b'udts':
                                # Keep its raw payload as bytes.
                                entry['udts'] = bytes(data[body(data, at):at + length])
        # Add this track to the list.
        found.append(entry)
    # Hand back the list.
    return found


# Compares the sound descriptions of the source and the written file. Inputs: before and after, results of audio_entries for the same tracks in the
# same order. Output: list of plain sentences, empty when nothing a device would notice changed. Compares nothing (empty list) when either side is
# unreadable or the track counts differ, so a layout change is left to other checks.
def problems(before, after):
    """Plain sentences for a sound description the copy changed in a way a device notices. Both are audio_entries()
    results for the same tracks in the same order."""
    # Cannot compare: say nothing.
    if before is None or after is None or len(before) != len(after):
        # Nothing to compare.
        return []
    # Sentences, returned at the end.
    lines = []
    # Pair tracks in order, numbered from 1 for the messages.
    for number, (old, new) in enumerate(zip(before, after), 1):
        # The source had an ambisonic marking and the copy's differs or lacks it.
        if old['sa3d'] is not None and new['sa3d'] != old['sa3d']:
            # Sentence for the Run Log.
            lines.append(f'Sound track {number} is marked as ambisonic sound (an SA3D box), and the new file would not '
                         'carry that marking')
        # The source was labelled Atmos (flag true) and the copy's details differ or are missing.
        if old['dec3'] and old['dec3'][0] and new['dec3'] != old['dec3']:
            # Sentence for the Run Log.
            lines.append(f'Sound track {number} is labelled Dolby Atmos in its MP4 or MOV description (the dec3 box), '
                         'and the new file would not carry that label')
        # The source had a DTS-UHD settings box and the copy's differs or lacks it (.get: older callers build entries without the key).
        if old.get('udts') is not None and new.get('udts') != old['udts']:
            # Sentence for the Run Log.
            lines.append(f'Sound track {number} is DTS:X Profile 2 (DTS-UHD), and the new file would not carry its settings box '
                         '(the udts box), so players could not open it')
    # Hand the sentences back.
    return lines
