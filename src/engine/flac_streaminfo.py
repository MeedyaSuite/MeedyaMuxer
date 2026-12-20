# Make a cut FLAC track state its own length and checksum (#324, D-155).
# Copyright © 2026 MWBM Partners. All rights reserved.

# How it fits: remux_helper.py calls correct() on a finished MKV or MP4 after a cut. The FLAC specification
# (https://xiph.org/flac/format.html, RFC 9639 at https://www.rfc-editor.org/rfc/rfc9639.html) lays STREAMINFO out as: 2 bytes
# minimum block size, 2 maximum block size, 3 minimum frame size, 3 maximum frame size, then 20 bits sample rate, 3 bits
# channels minus 1, 5 bits bits-per-sample minus 1, 36 bits total samples, and 16 bytes MD5 of the sound. So bytes 10 to 17
# hold the end of the packed fields and the 36-bit sample count in their low bits, and bytes 18 to 33 are the MD5.
"""A FLAC track keeps a 34-byte description of itself (STREAMINFO) in the file's codec data: how many samples there are
in all, and an MD5 checksum of all of them. Cutting a section out of a recording copies that description unchanged, so
the cut track claims the length and checksum of the WHOLE original. Players mostly ignore both, but some show the wrong
length and a FLAC checker reports a checksum that does not match.

This module counts the samples that are really in the track and writes that count into the description, in place, and
sets the checksum to zero, which the FLAC format allows and which means "not stated". The sound packets are never
touched. Nothing else in the file changes, and the same 34 bytes are written, so no box or element changes size.
"""
# json: reads ffprobe output (https://docs.python.org/3/library/json.html).
import json
# mmap: treats the file as a block of memory so 34 bytes can be overwritten in place (https://docs.python.org/3/library/mmap.html).
import mmap
# subprocess: runs ffmpeg and ffprobe (https://docs.python.org/3/library/subprocess.html).
import subprocess

# Length of the STREAMINFO block body in bytes.
STREAMINFO = 34
# 36 one-bits: selects the total-samples field from the 64 bits at bytes 10-17.
SAMPLE_MASK = (1 << 36) - 1


# Read a track's STREAMINFO. Inputs: ffmpeg (program path), path (media file), index (stream number). Output: the 34
# bytes, or None when ffmpeg did not produce a plain FLAC header. Side effect: runs ffmpeg, which copies the track to a
# pipe in the raw .flac layout ("fLaC", a 4-byte block header, then STREAMINFO); only the first 42 bytes are kept.
def streaminfo(ffmpeg, path, index):
    """The 34 bytes of the track's STREAMINFO as the container holds them, or None."""
    # -c copy leaves the sound alone; -f flac writes a raw FLAC stream whose header FFmpeg builds from the codec data in the container. [:4 + 4 + STREAMINFO] keeps just the header.
    raw = subprocess.run([ffmpeg, '-v', 'error', '-nostdin', '-i', str(path), '-map', f'0:{index}', '-c', 'copy', '-f',
                          'flac', '-'], capture_output=True).stdout[:4 + 4 + STREAMINFO]
    # Skip the 8 header bytes; require the magic and the exact length, otherwise None.
    return raw[8:8 + STREAMINFO] if raw[:4] == b'fLaC' and len(raw) == 8 + STREAMINFO else None


# The total-samples count stored in a STREAMINFO. Input: the 34 bytes. Output: an integer (0 means unknown in the FLAC format).
def total_samples(info):
    # Read 8 bytes as a big-endian number, then keep the low 36 bits.
    return int.from_bytes(info[10:18], 'big') & SAMPLE_MASK


# Count the samples a track really decodes to. Inputs: ffmpeg, path, index, channels (from ffprobe). Output: samples per
# channel (an int). Raises RuntimeError when ffmpeg cannot decode the track. Side effect: runs a full decode, which can take a
# while for long recordings, but the sound is thrown away as it is counted.
def counted_samples(ffmpeg, path, index, channels):
    """How many samples (for each channel) the track decodes to, counted without keeping them."""
    # Bytes per sample frame: 4 bytes (32-bit) per channel. max(..., 1) avoids dividing by zero for a missing channel count.
    size = 4 * max(int(channels), 1)
    # Bytes seen so far.
    count = 0
    # Decode to raw signed 32-bit little-endian samples on a pipe (-f s32le); stderr is discarded.
    process = subprocess.Popen([ffmpeg, '-v', 'error', '-nostdin', '-i', str(path), '-map', f'0:{index}', '-f', 's32le',
                                '-'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    # finally makes sure the pipe is closed and the exit status is checked.
    try:
        # Read 1 MiB at a time until read returns empty bytes (end of the pipe); iter(function, sentinel) calls the function until it returns the sentinel.
        for chunk in iter(lambda: process.stdout.read(1 << 20), b''):
            # Only the length matters.
            count += len(chunk)
    # Runs on success and on error.
    finally:
        # Close our end of the pipe.
        process.stdout.close()
        # wait() returns the exit status; non-zero means the decode failed.
        if process.wait():
            # Report in words.
            raise RuntimeError('The FLAC sound could not be decoded to count its samples.')
    # Whole sample frames.
    return count // size


# Read the real frame sizes of a track. Inputs: ffprobe (program path), path (media file), index (stream number). Output:
# (samples in all, smallest block, largest block); the smallest leaves out the last block, which FLAC allows to be short.
# Raises RuntimeError when ffprobe cannot decode the track. Side effect: runs ffprobe, which decodes the whole track and
# prints one line per block. Needed for a join of FLAC made by different encoders (#661): each has its own block size, and
# a decoder refuses a block larger than the largest the stream information states.
def frame_sizes(ffprobe, path, index):
    """(samples in all, smallest block not counting the last, largest block) of the track's FLAC blocks."""
    # One number per line: the samples in each decoded block.
    done = subprocess.run([ffprobe, '-v', 'error', '-select_streams', str(index), '-show_entries', 'frame=nb_samples',
                           '-of', 'csv=p=0', str(path)], capture_output=True, text=True)
    # A failed decode is reported in words.
    if done.returncode:
        # Plain message.
        raise RuntimeError('The FLAC sound could not be decoded to read its block sizes.')
    # Each non-empty line is a number (ffprobe may add a trailing comma on some builds).
    sizes = [int(line.strip().strip(',')) for line in done.stdout.splitlines() if line.strip().strip(',')]
    # No blocks at all.
    if not sizes:
        # Nothing to report.
        raise RuntimeError('The FLAC sound has no blocks to read.')
    # The last block may be short, so it is left out of the smallest unless it is the only one.
    return sum(sizes), min(sizes[:-1] or sizes), max(sizes)


# Let every FLAC track of a finished file state the widest legal block sizes, so a decoder accepts blocks of any size while the real
# ones are measured. Inputs: ffmpeg and ffprobe (program paths), path (the MKV). Output: a list of plain sentences about tracks that
# could not be changed. Side effect: overwrites 10 bytes in place for each FLAC track. A track whose stated bytes cannot be found
# exactly once is left alone (the decode then simply fails and says so).
def widen_block_sizes(ffmpeg, ffprobe, path):
    """Make every FLAC track state block sizes 16 to 65535 and unknown frame sizes."""
    # The audio streams of the file.
    streams = json.loads(subprocess.run([ffprobe, '-v', 'error', '-show_entries', 'stream=index,codec_name', '-select_streams',
                                         'a', '-of', 'json', str(path)], check=True, capture_output=True, text=True).stdout)['streams']
    # The stated bytes of each FLAC track, with how many tracks state the same bytes.
    infos = [streaminfo(ffmpeg, path, stream['index']) for stream in streams if stream.get('codec_name') == 'flac']
    # Sentences about tracks left alone.
    lines = []
    # Nothing to do without FLAC.
    if not infos:
        # No lines.
        return lines
    # Open for reading and writing without truncating.
    with open(path, 'r+b') as handle:
        # Map the whole file so it can be searched and patched in place.
        data = mmap.mmap(handle.fileno(), 0)
        # finally closes the mapping.
        try:
            # Each distinct stated block.
            for info in {info for info in infos if info is not None}:
                # Every place the exact 34 bytes occur.
                places, at = [], data.find(info)
                # find returns -1 when there are no more.
                while at >= 0:
                    # Record it.
                    places.append(at)
                    # Continue after it.
                    at = data.find(info, at + 1)
                # The bytes must occur exactly once for each track that states them.
                if len(places) != infos.count(info):
                    # Say so; the track is left as it was.
                    lines.append('A FLAC track\'s stated block sizes could not be found exactly once, so they were left as they were.')
                    # Next block.
                    continue
                # 16 to 65535 samples per block, frame sizes not known.
                wide = (16).to_bytes(2, 'big') + (65535).to_bytes(2, 'big') + bytes(6) + info[10:]
                # Patch each place (same length, so nothing else moves).
                for place in places:
                    # Write.
                    data[place:place + STREAMINFO] = wide
            # Push the changes to the file.
            data.flush()
        # Always release the mapping.
        finally:
            # Close it.
            data.close()
    # Sentences about what was left alone.
    return lines


# stated_block_range: the smallest and largest block size to write into STREAMINFO. Inputs: the real smallest and largest block
# sizes found. Output: (smallest, largest), neither below 16: the FLAC standard calls a stated size under 16 invalid, and the last
# block of a clip can be shorter than that (decoders accept a short last block).
def stated_block_range(low, high):
    # Clamp both numbers up to the standard's minimum of 16.
    return max(low, 16), max(high, 16)


# Fix the stated length and checksum of FLAC tracks in a finished file. Inputs: ffmpeg and ffprobe (program paths), path
# (the MKV or MP4). Output: a list of plain sentences about what was done or left alone. Side effects: runs ffprobe, ffmpeg
# (several times per track), and overwrites 34 bytes in place for each corrected track. Raises RuntimeError if decoding
# fails (from counted_samples) and CalledProcessError if ffprobe fails.
def correct(ffmpeg, ffprobe, path, widen=False):
    """Correct every FLAC track of a finished MKV or MP4 file whose stated length is wrong. Returns plain lines saying
    what was done; a track that could not be corrected is named and left exactly as it was."""
    # lines: sentences to return; wanted: (stream index, STREAMINFO, real count, smallest and largest block) for tracks that need
    # correcting. With widen, the stated block sizes are first made wide enough for any block, so a join of FLAC made by
    # different encoders can be decoded and measured (#661).
    lines, wanted = (widen_block_sizes(ffmpeg, ffprobe, path) if widen else []), []
    # Ask ffprobe for index, codec and channel count of each audio stream, as JSON.
    streams = json.loads(subprocess.run([ffprobe, '-v', 'error', '-show_entries', 'stream=index,codec_name,channels',
                                         '-select_streams', 'a', '-of', 'json', str(path)], check=True,
                                        capture_output=True, text=True).stdout)['streams']
    # Look at every audio stream.
    for stream in streams:
        # Only FLAC has this problem.
        if stream.get('codec_name') != 'flac':
            # Next stream.
            continue
        # The stated description, or None if it could not be read.
        info = streaminfo(ffmpeg, path, stream['index'])
        # Cannot read: leave the track alone and say so.
        if info is None:
            # Track numbers for people start at 1.
            lines.append(f'FLAC track {stream["index"] + 1}: its stated length could not be read, so it was left as it was.')
            # Next stream.
            continue
        # What the sound really holds: its length and the block sizes it uses.
        real, low, high = frame_sizes(ffprobe, path, stream['index'])
        # A track whose stated length is its real length, and whose blocks all fit the stated sizes, is left alone, with
        # whatever checksum it states. (Joined FLAC from different encoders can hold blocks the first one's information
        # does not allow: #661.)
        # Already right.
        if (total_samples(info) == real and int.from_bytes(info[0:2], 'big') <= low and high <= int.from_bytes(info[2:4], 'big')
                and not widen):
            # Leave it, with whatever checksum it states.
            continue
        # Needs correcting.
        wanted.append((stream['index'], info, real, low, high))
    # Nothing to change.
    if not wanted:
        # Only the messages, if any.
        return lines
    # Tracks that state the same 34 bytes are corrected together, only when they really hold the same count.
    # Group by the exact 34 bytes: two tracks with identical STREAMINFO would be found at both places, so they are handled together.
    groups = {}
    # Build the groups.
    for index, info, real, low, high in wanted:
        # setdefault creates the list the first time a STREAMINFO is seen.
        groups.setdefault(info, []).append((index, real, low, high))
    # Open for reading and writing in binary, without truncating.
    with open(path, 'r+b') as handle:
        # Map the whole file (length 0 = whole file) so it can be searched and patched in place.
        data = mmap.mmap(handle.fileno(), 0)
        # finally closes the mapping.
        try:
            # One group at a time.
            for info, tracks in groups.items():
                # Every position where these exact 34 bytes occur in the file.
                places, at = [], data.find(info)
                # find returns -1 when there are no more.
                while at >= 0:
                    # Record it.
                    places.append(at)
                    # Continue searching after it.
                    at = data.find(info, at + 1)
                # Track numbers for messages.
                names = ', '.join(str(index + 1) for index, *_ in tracks)
                # Safety rule: the bytes must occur exactly once per track, and all tracks of a group must have the same real count; otherwise the right place cannot be known, so nothing is written.
                if len(places) != len(tracks) or len({found[1:] for found in tracks}) != 1:
                    # Say so.
                    lines.append(f'FLAC track {names}: its stated length could not be found exactly once, so it was '
                                 'left as it was.')
                    # Next group.
                    continue
                # The shared real sample count.
                real, low, high = tracks[0][1:]
                # A changeable copy of the 34 bytes.
                new = bytearray(info)
                # Block sizes the stated ones do not cover are replaced by the real range; the frame sizes are then stated as
                # not known (zero, which the format allows), because they were measured on the first clip only.
                if widen or not int.from_bytes(info[0:2], 'big') <= low or not high <= int.from_bytes(info[2:4], 'big'):
                    # Smallest and largest block (two 16-bit numbers), then six zero bytes for the frame sizes.
                    low, high = stated_block_range(low, high)
                    new[0:10] = low.to_bytes(2, 'big') + high.to_bytes(2, 'big') + bytes(6)
                # Keep the 28 packed bits above the count (sample rate, channels, bits per sample) and replace the low 36 bits with the real count.
                new[10:18] = ((int.from_bytes(info[10:18], 'big') & ~SAMPLE_MASK) | real).to_bytes(8, 'big')
                # Sixteen zero bytes = "checksum not stated", which the FLAC format allows.
                new[18:34] = bytes(16)
                # Patch every occurrence.
                for place in places:
                    # Same length as before, so nothing else in the file moves or changes size.
                    data[place:place + STREAMINFO] = bytes(new)
                # Report what was changed.
                lines.append(f'FLAC track {names}: its stated length is now {real} samples (it was '
                             f'{total_samples(info)}) and its checksum is stated as not known, because the sound was cut or joined.')
            # Push the changes to the file.
            data.flush()
        # Always release the mapping.
        finally:
            # Close it.
            data.close()
    # What was done.
    return lines
