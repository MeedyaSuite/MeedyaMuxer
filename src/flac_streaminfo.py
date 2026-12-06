# Make a cut FLAC track state its own length and checksum (#324, D-155).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""A FLAC track keeps a 34-byte description of itself (STREAMINFO) in the file's codec data: how many samples there are
in all, and an MD5 checksum of all of them. Cutting a section out of a recording copies that description unchanged, so
the cut track claims the length and checksum of the WHOLE original. Players mostly ignore both, but some show the wrong
length and a FLAC checker reports a checksum that does not match.

This module counts the samples that are really in the track and writes that count into the description, in place, and
sets the checksum to zero, which the FLAC format allows and which means "not stated". The sound packets are never
touched. Nothing else in the file changes, and the same 34 bytes are written, so no box or element changes size.
"""
import json
import mmap
import subprocess

STREAMINFO = 34
SAMPLE_MASK = (1 << 36) - 1


def streaminfo(ffmpeg, path, index):
    """The 34 bytes of the track's STREAMINFO as the container holds them, or None."""
    raw = subprocess.run([ffmpeg, '-v', 'error', '-nostdin', '-i', str(path), '-map', f'0:{index}', '-c', 'copy', '-f',
                          'flac', '-'], capture_output=True).stdout[:4 + 4 + STREAMINFO]
    return raw[8:8 + STREAMINFO] if raw[:4] == b'fLaC' and len(raw) == 8 + STREAMINFO else None


def total_samples(info):
    return int.from_bytes(info[10:18], 'big') & SAMPLE_MASK


def counted_samples(ffmpeg, path, index, channels):
    """How many samples (for each channel) the track decodes to, counted without keeping them."""
    size = 4 * max(int(channels), 1)
    count = 0
    process = subprocess.Popen([ffmpeg, '-v', 'error', '-nostdin', '-i', str(path), '-map', f'0:{index}', '-f', 's32le',
                                '-'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        for chunk in iter(lambda: process.stdout.read(1 << 20), b''):
            count += len(chunk)
    finally:
        process.stdout.close()
        if process.wait():
            raise RuntimeError('The FLAC sound could not be decoded to count its samples.')
    return count // size


def correct(ffmpeg, ffprobe, path):
    """Correct every FLAC track of a finished MKV or MP4 file whose stated length is wrong. Returns plain lines saying
    what was done; a track that could not be corrected is named and left exactly as it was."""
    streams = json.loads(subprocess.run([ffprobe, '-v', 'error', '-show_entries', 'stream=index,codec_name,channels',
                                         '-select_streams', 'a', '-of', 'json', str(path)], check=True,
                                        capture_output=True, text=True).stdout)['streams']
    lines, wanted = [], []
    for stream in streams:
        if stream.get('codec_name') != 'flac':
            continue
        info = streaminfo(ffmpeg, path, stream['index'])
        if info is None:
            lines.append(f'FLAC track {stream["index"] + 1}: its stated length could not be read, so it was left as it was.')
            continue
        real = counted_samples(ffmpeg, path, stream['index'], stream['channels'])
        # A track whose stated length is its real length is left alone, with whatever checksum it states.
        if total_samples(info) == real:
            continue
        wanted.append((stream['index'], info, real))
    if not wanted:
        return lines
    # Tracks that state the same 34 bytes are corrected together, only when they really hold the same count.
    groups = {}
    for index, info, real in wanted:
        groups.setdefault(info, []).append((index, real))
    with open(path, 'r+b') as handle:
        data = mmap.mmap(handle.fileno(), 0)
        try:
            for info, tracks in groups.items():
                places, at = [], data.find(info)
                while at >= 0:
                    places.append(at)
                    at = data.find(info, at + 1)
                names = ', '.join(str(index + 1) for index, _ in tracks)
                if len(places) != len(tracks) or len({real for _, real in tracks}) != 1:
                    lines.append(f'FLAC track {names}: its stated length could not be found exactly once, so it was '
                                 'left as it was.')
                    continue
                real = tracks[0][1]
                new = bytearray(info)
                new[10:18] = ((int.from_bytes(info[10:18], 'big') & ~SAMPLE_MASK) | real).to_bytes(8, 'big')
                new[18:34] = bytes(16)
                for place in places:
                    data[place:place + STREAMINFO] = bytes(new)
                lines.append(f'FLAC track {names}: its stated length is now {real} samples (it was '
                             f'{total_samples(info)}) and its checksum is stated as not known, because the sound was cut.')
            data.flush()
        finally:
            data.close()
    return lines
