# Read the matrix and surround flags that Dolby and DTS sound carries inside its own frames (D-155, D-156).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""A trim copies sound packets without changing a byte, and the flags that say "this is Dolby Surround", "this is
Surround EX", "this is Headphone" or "this has a DTS-ES or 96/24 extension" live inside those packets. So they are
kept whenever the packets are. This module reads them anyway, from the frames of the source and of the result, so that
the Run Log can say what the sound is and a difference stops the job.

What it reads, and what it cannot:
- AC-3: the Dolby Surround mode (dsurmod), the Surround EX mode (dsurexmod) and the Headphone mode (dheadphonmod).
- E-AC-3: the same three, when the frame states its mix information in the form FFmpeg writes. A frame with a mixing
  block is read through it; anything unreadable is reported as unreadable, never as "no flag".
- DTS core: the extension flag and kind (DTS-ES discrete 6.1 "XCh", 96/24 "X96", "XXCh") and the number of channels
  mode; and whether the frame is followed by an extension substream (DTS-HD, DTS:X). DTS-ES Matrix 6.1 and DTS Neo
  are not stated by a flag this module can read, and are not claimed.
Everything here is read from bytes. Nothing is decoded and nothing is played.
"""
import subprocess

AC3_SYNC = b'\x0b\x77'
DTS_CORE_SYNC = b'\x7f\xfe\x80\x01'
DTS_HD_SYNC = b'\x64\x58\x20\x25'
DTS_EXTENSIONS = {0: 'XCh (DTS-ES discrete 6.1)', 2: 'X96 (96/24)', 6: 'XXCh (more than 6.1)'}
UNREADABLE = 'unreadable'


class Bits:
    def __init__(self, data):
        self.data, self.at = data, 0

    def take(self, count):
        value = 0
        for _ in range(count):
            byte = self.at >> 3
            if byte >= len(self.data):
                raise ValueError('frame too short')
            value = (value << 1) | ((self.data[byte] >> (7 - (self.at & 7))) & 1)
            self.at += 1
        return value


def ac3_flags(frame):
    """Flags of one AC-3 frame (starting at its 0x0B77 sync word), or UNREADABLE."""
    try:
        bits = Bits(frame)
        bits.take(16 + 16 + 2 + 6)
        bsid, _ = bits.take(5), bits.take(3)
        acmod = bits.take(3)
        if acmod & 1 and acmod != 1:
            bits.take(2)
        if acmod & 4:
            bits.take(2)
        dsurmod = bits.take(2) if acmod == 2 else None
        bits.take(1)                      # lfeon
        bits.take(5)                      # dialnorm
        if bits.take(1):
            bits.take(8)                  # compr
        if bits.take(1):
            bits.take(8)                  # langcod
        if bits.take(1):
            bits.take(7)                  # mixlevel, roomtyp
        if acmod == 0:
            bits.take(5)
            if bits.take(1):
                bits.take(8)
            if bits.take(1):
                bits.take(8)
            if bits.take(1):
                bits.take(7)
        bits.take(2)                      # copyrightb, origbs
        if bsid == 6:                     # the alternate bit stream syntax of Annex D
            if bits.take(1):
                bits.take(2 + 3 + 3 + 3 + 3)   # dmixmod, ltrtcmixlev, ltrtsurmixlev, lorocmixlev, lorosurmixlev (14 bits)
            if bits.take(1):
                return {'dsurmod': dsurmod, 'dsurexmod': bits.take(2), 'dheadphonmod': bits.take(2), 'acmod': acmod}
            return {'dsurmod': dsurmod, 'dsurexmod': None, 'dheadphonmod': None, 'acmod': acmod}
        return {'dsurmod': dsurmod, 'dsurexmod': None, 'dheadphonmod': None, 'acmod': acmod}
    except ValueError:
        return UNREADABLE


def eac3_flags(frame):
    """Flags of one E-AC-3 frame, or UNREADABLE (a mixing block it states in a form not read here)."""
    try:
        bits = Bits(frame)
        bits.take(16)
        strmtyp, _, _ = bits.take(2), bits.take(3), bits.take(11)
        fscod = bits.take(2)
        second = bits.take(2)             # numblkscod, or fscod2 (the lower sample rates) when fscod is 3
        count = {0: 1, 1: 2, 2: 3, 3: 6}[second] if fscod != 3 else 6
        acmod, lfeon, _, _ = bits.take(3), bits.take(1), bits.take(5), bits.take(5)
        if bits.take(1):
            bits.take(8)
        if acmod == 0:
            bits.take(5)
            if bits.take(1):
                bits.take(8)
        if strmtyp == 1 and bits.take(1):
            bits.take(16)
        if bits.take(1):                  # mixmdate: a block of mixing information, not read here
            return UNREADABLE
        flags = {'dsurmod': None, 'dsurexmod': None, 'dheadphonmod': None, 'acmod': acmod}
        if bits.take(1):                  # infomdate
            bits.take(3 + 1 + 1)
            if acmod == 2:
                flags['dsurmod'], flags['dheadphonmod'] = bits.take(2), bits.take(2)
            if acmod >= 6:
                flags['dsurexmod'] = bits.take(2)
        return flags
    except (ValueError, KeyError):
        return UNREADABLE


def dts_flags(frame):
    """Flags of one DTS frame (core, then any extension substream), or UNREADABLE."""
    try:
        bits = Bits(frame)
        bits.take(32 + 1 + 5 + 1 + 7 + 14)
        amode = bits.take(6)
        bits.take(4 + 5 + 1 + 1 + 1 + 1 + 1)
        extension_id, extension = bits.take(3), bits.take(1)
        return {'amode': amode, 'extension': DTS_EXTENSIONS.get(extension_id, f'kind {extension_id}') if extension else None,
                'substream': frame.find(DTS_HD_SYNC, 4) > 0}
    except ValueError:
        return UNREADABLE


READERS = {'ac3': ac3_flags, 'eac3': eac3_flags, 'dts': dts_flags}
SYNC = {'ac3': AC3_SYNC, 'eac3': AC3_SYNC, 'dts': DTS_CORE_SYNC}


def stream_flags(ffmpeg, path, index, codec, limit=None, ffprobe='ffprobe'):
    """The distinct flag sets of the sound packets of one audio stream, as {tuple-of-items: count}, or None when the
    codec has no flags here. The packets are copied out as they are and cut apart at the sizes FFprobe states; nothing
    is decoded. A packet that does not begin with the codec's sync word counts as UNREADABLE."""
    if codec not in READERS:
        return None
    sizes = subprocess.run([ffprobe, '-v', 'error', '-select_streams', str(index), '-show_entries', 'packet=size',
                            '-of', 'csv=p=0', str(path)], check=True, capture_output=True).stdout.split()
    data = subprocess.run([ffmpeg, '-v', 'error', '-nostdin', '-i', str(path), '-map', f'0:{index}', '-c', 'copy',
                           '-f', codec, '-'], check=True, capture_output=True).stdout
    found, at = {}, 0
    for size in [int(value.strip(b',')) for value in sizes][:limit]:
        frame, at = data[at:at + size], at + size
        flags = READERS[codec](frame) if frame.startswith(SYNC[codec]) else UNREADABLE
        key = UNREADABLE if flags == UNREADABLE else tuple(sorted(flags.items()))
        found[key] = found.get(key, 0) + 1
    return found


def describe(key):
    """A short plain description of one flag set."""
    if key == UNREADABLE:
        return 'flags could not be read'
    flags = dict(key)
    parts = []
    names = {'dsurmod': {1: 'not Dolby Surround', 2: 'Dolby Surround (Pro Logic)'},
             'dsurexmod': {1: 'not Surround EX', 2: 'Dolby Surround EX'},
             'dheadphonmod': {1: 'not Headphone', 2: 'Dolby Headphone'}}
    for name, words in names.items():
        if flags.get(name) in words:
            parts.append(words[flags[name]])
    if flags.get('extension'):
        parts.append('DTS extension ' + flags['extension'])
    if flags.get('substream'):
        parts.append('DTS-HD extension substream')
    return ', '.join(parts) or 'no matrix or extension flag'


def compare(before, after):
    """Plain problems when the flags of the result differ from the source's. Both are stream_flags() results.

    Every flag set found in the result must have been in the source, and a flag set that every source packet had must be
    in every packet of the result."""
    if before is None and after is None:
        return []
    if before is None or after is None:
        return ['the sound\'s matrix and extension flags could not be compared']
    problems = []
    for key in after:
        if key not in before:
            problems.append(f'the result has sound flags the source did not have ({describe(key)})')
    if len(before) == 1:
        only = next(iter(before))
        if set(after) != {only}:
            problems.append(f'the source sound is flagged "{describe(only)}" in every packet, but the result is not')
    elif before and not set(after):
        problems.append('the result holds no readable sound packets')
    return problems
