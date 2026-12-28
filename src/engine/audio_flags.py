# Read the matrix and surround flags that Dolby and DTS sound carries inside its own frames (D-155, D-156).
# Copyright © 2026 MWBM Partners. All rights reserved.

# How it fits: src/engine/remux_helper.py calls `stream_flags` on the source and on the written file of a trim (and the audio
# paths) and passes both results to `compare`; `describe` turns a flag set into the words shown in the Run Log. The
# AC-3 and E-AC-3 field layouts follow ETSI TS 102 366 (Annex D is the alternate bit stream syntax); the DTS core layout
# follows ETSI TS 102 114 (no links given: neither standard is in docs/code-reference-links.md).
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
# subprocess runs ffprobe and ffmpeg without a shell (https://docs.python.org/3/library/subprocess.html).
import subprocess

# AC-3 and E-AC-3 frames both start with the 16-bit sync word 0x0B77.
AC3_SYNC = b'\x0b\x77'
# DTS core frames start with the 32-bit sync word 0x7FFE8001.
DTS_CORE_SYNC = b'\x7f\xfe\x80\x01'
# The DTS-HD extension substream sync word 0x64582025; its presence after the core means a DTS-HD or DTS:X extension follows.
DTS_HD_SYNC = b'\x64\x58\x20\x25'
# Values of the DTS core header's extension id (EXT_AUDIO_ID) that this module names; other ids are shown as 'kind N'.
DTS_EXTENSIONS = {0: 'XCh (DTS-ES discrete 6.1)', 2: 'X96 (96/24)', 6: 'XXCh (more than 6.1)'}
# Returned instead of a flag dict whenever a frame cannot be read; never the same as "no flag".
UNREADABLE = 'unreadable'


# A tiny MSB-first bit reader over a bytes object: the AC-3, E-AC-3 and DTS headers are packed bit fields that do not
# line up with byte boundaries, so they cannot be read with struct. `at` is the next bit to read, counted from the first bit.
class Bits:
    # Stores the frame bytes and starts reading at bit 0.
    def __init__(self, data):
        # Keep the bytes and start at bit 0 (tuple assignment sets both attributes).
        self.data, self.at = data, 0

    # Read `count` bits and return them as an unsigned integer, first bit read being the most significant.
    # Raises ValueError('frame too short') when the data ends first; every caller turns that into UNREADABLE.
    def take(self, count):
        # Accumulator for the bits read so far.
        value = 0
        # One iteration per bit; the loop variable is unused.
        for _ in range(count):
            # Index of the byte holding the next bit (>> 3 divides by 8).
            byte = self.at >> 3
            # Past the end of the frame: stop rather than invent bits.
            if byte >= len(self.data):
                # Caught by the readers below.
                raise ValueError('frame too short')
            # Shift the accumulator left one place, then OR in the next bit: (at & 7) is the bit offset in the byte, and 7 minus it
            # gives the shift because bit 0 of the offset is the most significant bit of the byte.
            value = (value << 1) | ((self.data[byte] >> (7 - (self.at & 7))) & 1)
            # Advance to the next bit.
            self.at += 1
        # Hand back the integer.
        return value


# Reads the surround-related flags of one AC-3 frame. Input: frame, bytes starting at the 0x0B77 sync word. Output: a dict
# with dsurmod (Dolby Surround mode, 2 bits, only for 2/0 stereo), dsurexmod (Surround EX mode) and dheadphonmod
# (Headphone mode), the last two only when the frame uses the alternate bit stream syntax (bsid 6, Annex D) and states
# them; missing values are None. acmod (audio coding mode) is included. Returns UNREADABLE if the frame is too short.
def ac3_flags(frame):
    """Flags of one AC-3 frame (starting at its 0x0B77 sync word), or UNREADABLE."""
    # Any short read raises ValueError, handled at the bottom.
    try:
        # Wrap the frame for bit-level reading.
        bits = Bits(frame)
        # Skip syncword (16), crc1 (16), fscod (2) and frmsizecod (6): none of them is needed.
        bits.take(16 + 16 + 2 + 6)
        # Read bsid (bit stream id, 5 bits, to tell the syntax version) and discard bsmod (3 bits) in the same statement.
        bsid, _ = bits.take(5), bits.take(3)
        # acmod: the channel layout (2 is plain 2/0 stereo, the only mode that carries dsurmod).
        acmod = bits.take(3)
        # cmixlev (2 bits, centre mix level) is present when there is a centre channel (acmod odd, but not 1 = mono).
        if acmod & 1 and acmod != 1:
            # Skip 2 bits: cmixlev (centre mix level) is present but not needed.
            bits.take(2)
        # surmixlev (2 bits) is present when there is a surround channel (acmod bit 2 set).
        if acmod & 4:
            # Skip 2 bits: surmixlev (surround mix level) is present but not needed.
            bits.take(2)
        # dsurmod is stated only in 2/0 mode; otherwise None.
        dsurmod = bits.take(2) if acmod == 2 else None
        bits.take(1)                      # lfeon
        bits.take(5)                      # dialnorm
        # compre: a compression-gain word follows when the flag is set.
        if bits.take(1):
            bits.take(8)                  # compr
        # langcode: a language-code byte follows when the flag is set.
        if bits.take(1):
            bits.take(8)                  # langcod
        # audprodie: mixing level and room type (5 + 2 bits) follow when the flag is set.
        if bits.take(1):
            bits.take(7)                  # mixlevel, roomtyp
        # Dual mono (1+1) has a second set of the same fields for channel 2.
        if acmod == 0:
            # dialnorm2 for channel 2.
            bits.take(5)
            # compr2e flag.
            if bits.take(1):
                # compr2 value.
                bits.take(8)
            # langcod2e flag.
            if bits.take(1):
                # langcod2 value.
                bits.take(8)
            # audprodi2e flag.
            if bits.take(1):
                # mixlevel2 and roomtyp2.
                bits.take(7)
        bits.take(2)                      # copyrightb, origbs
        if bsid == 6:                     # the alternate bit stream syntax of Annex D
            # xbsi1e: in the alternate syntax this flag replaces the time-code flag and announces the downmix levels.
            if bits.take(1):
                # Skip the five downmix fields listed in the trailing note.
                bits.take(2 + 3 + 3 + 3 + 3)   # dmixmod, ltrtcmixlev, ltrtsurmixlev, lorocmixlev, lorosurmixlev (14 bits)
            # xbsi2e: announces the extra block that holds dsurexmod and dheadphonmod.
            if bits.take(1):
                # Read the Surround EX mode and the Headphone mode, in that order (dict literal values are evaluated in order).
                return {'dsurmod': dsurmod, 'dsurexmod': bits.take(2), 'dheadphonmod': bits.take(2), 'acmod': acmod}
            # Alternate syntax but no extra block: those two flags are not stated.
            return {'dsurmod': dsurmod, 'dsurexmod': None, 'dheadphonmod': None, 'acmod': acmod}
        # Ordinary syntax: these flags do not exist, so only dsurmod is reported.
        return {'dsurmod': dsurmod, 'dsurexmod': None, 'dheadphonmod': None, 'acmod': acmod}
    # A frame shorter than its header.
    except ValueError:
        # Not "no flag": the caller must treat the frame as unreadable.
        return UNREADABLE


# Reads the same flags from one E-AC-3 (Dolby Digital Plus) frame. Input: frame bytes from the 0x0B77 sync word. Output: dict
# like `ac3_flags`, or UNREADABLE when the frame has a mixing block (mixmdate) this module does not parse, or is too short.
def eac3_flags(frame):
    """Flags of one E-AC-3 frame, or UNREADABLE (a mixing block it states in a form not read here)."""
    # Short reads raise ValueError; a bad numblkscod lookup raises KeyError (see the except clause).
    try:
        # Wrap the frame for bit-level reading.
        bits = Bits(frame)
        # Skip the 16-bit sync word.
        bits.take(16)
        # Read strmtyp (stream type, 2 bits), discard substreamid (3) and frmsiz (11).
        strmtyp, _, _ = bits.take(2), bits.take(3), bits.take(11)
        # Skip fscod (sample-rate code, 2 bits) and numblkscod or fscod2 (2 bits): the flags below do not need them.
        bits.take(2)
        bits.take(2)
        # acmod (channel layout, 3 bits); then skip lfeon (the LFE flag, 1 bit), bsid (5) and dialnorm (5).
        acmod = bits.take(3)
        bits.take(1 + 5 + 5)
        # compre: a compression-gain byte follows when the flag is set.
        if bits.take(1):
            # Skip compr.
            bits.take(8)
        # Dual mono: second dialnorm and compression word follow.
        if acmod == 0:
            # Skip dialnorm2.
            bits.take(5)
            # compr2e flag.
            if bits.take(1):
                # Skip compr2.
                bits.take(8)
        # A dependent substream (strmtyp 1) may carry a channel-map: the flag, then 16 bits.
        if strmtyp == 1 and bits.take(1):
            # Skip chanmap.
            bits.take(16)
        if bits.take(1):                  # mixmdate: a block of mixing information, not read here
            # The mixing block is not read, so the flags cannot be told.
            return UNREADABLE
        # Start from "nothing stated"; the keys match `ac3_flags` so `describe` and `compare` treat both codecs alike.
        flags = {'dsurmod': None, 'dsurexmod': None, 'dheadphonmod': None, 'acmod': acmod}
        if bits.take(1):                  # infomdate
            # Skip bsmod (3), copyrightb (1) and origbs (1).
            bits.take(3 + 1 + 1)
            # dsurmod and dheadphonmod are stated only in 2/0 mode.
            if acmod == 2:
                # Read both, in that order.
                flags['dsurmod'], flags['dheadphonmod'] = bits.take(2), bits.take(2)
            # dsurexmod is stated for layouts with surround channels (acmod 6 or more).
            if acmod >= 6:
                # Read the Surround EX mode.
                flags['dsurexmod'] = bits.take(2)
        # Hand back what was stated.
        return flags
    # A short frame or an unexpected lookup.
    except (ValueError, KeyError):
        # Unreadable, not "no flag".
        return UNREADABLE


# Reads the representation type of the first asset of a DTS-HD extension substream (ETSI TS 102 114 V1.6.1, clause 7.5.3.2, Tables 7-5 and 7-6).
# Input: data, bytes that start at the extension substream's sync word 0x64582025. Output: the 3-bit nuRepresentationType (0 for mixing,
# 2 Lt/Rt matrix-encoded, 3 Lh/Rh "processed for headphone playback"), the text 'speakers' when the stream says its channels map one to
# one onto speakers, or None when the header does not state it or cannot be read. None means "not stated", NEVER "no".
# NOT checked against a real DTS-HD file (none exists on the build machine, issue #342): the bit path was cross-checked against FFmpeg's
# dca_exss.c and MediaInfo's File_Dts.cpp only. Any short read or odd value gives None. "Lh Rh" in a speaker mask means height speakers.
def exss_representation(data):
    """The representation type of the first asset of an extension substream, 'speakers', or None (not stated or unreadable)."""
    # Short reads raise ValueError; handled at the bottom.
    try:
        # Wrap the bytes for bit-level reading.
        bits = Bits(data)
        # Sync (32), user bits (8), extension substream index (2); then the header-size type: 0 means 8 + 16 bit sizes, 1 means 12 + 20.
        bits.take(32 + 8)
        index = bits.take(2)
        blown = bits.take(1)
        # Header size and frame size; only the width of the later per-asset size matters.
        bits.take(12 if blown else 8)
        bits.take(20 if blown else 16)
        # Static fields present? Without them the asset descriptor does not state the representation.
        if not bits.take(1):
            return None
        # Reference clock (2) and frame duration (3), then an optional 36-bit time stamp.
        bits.take(2 + 3)
        if bits.take(1):
            bits.take(36)
        # Presentations (3 bits + 1) and assets (3 bits + 1).
        presentations, assets = bits.take(3) + 1, bits.take(3) + 1
        # Which extension substreams each presentation uses: index + 1 bits each; then 8 bits for each substream in use.
        masks = [bits.take(index + 1) for _ in range(presentations)]
        for mask in masks:
            for position in range(index + 1):
                if mask >> position & 1:
                    bits.take(8)
        # Mix metadata: adjustment level (2), width of the output masks ((n + 1) * 4 bits), number of configurations (n + 1), a mask each.
        if bits.take(1):
            bits.take(2)
            width = (bits.take(2) + 1) * 4
            for _ in range(bits.take(2) + 1):
                bits.take(width)
        # Size of every asset (20 or 16 bits).
        for _ in range(assets):
            bits.take(20 if blown else 16)
        # First asset descriptor: size (9), index (3), type flag (1) with 4 bits, language flag (1) with 24 bits, info text flag (1) with a
        # 10-bit length then that many bytes.
        bits.take(9 + 3)
        if bits.take(1):
            bits.take(4)
        if bits.take(1):
            bits.take(24)
        if bits.take(1):
            bits.take(8 * (bits.take(10) + 1))
        # Bit resolution (5), maximum sample rate (4), total channels (8), then the one-to-one-with-speakers flag.
        bits.take(5 + 4 + 8)
        if bits.take(1):
            return 'speakers'
        # Not one to one: the 3-bit representation type follows. Values 1 and 4 to 7 are reserved and treated as not stated.
        value = bits.take(3)
        return value if value in (0, 2, 3) else None
    # A header shorter than its fields.
    except ValueError:
        # Not stated, not "no".
        return None


# Reads the DTS core header flags of one frame. Input: frame bytes from the 0x7FFE8001 sync word, including any appended
# extension substream. Output: dict with amode (channel arrangement code), extension (name of the core extension, or None)
# and substream (True when a DTS-HD extension substream follows the core); UNREADABLE when the frame is too short.
def dts_flags(frame):
    """Flags of one DTS frame (core, then any extension substream), or UNREADABLE."""
    # A lossless-only stream (dtsl) has no core: the frame starts with the extension substream, which is read for its representation only.
    if frame.startswith(DTS_HD_SYNC):
        # Core fields are not available; the substream is there by definition.
        found = {'amode': None, 'extension': None, 'substream': True}
        # Only a stated value is added, so streams that state nothing keep the same flag set as before.
        stated = exss_representation(frame)
        if stated is not None:
            found['representation'] = stated
        return found
    # Short reads raise ValueError, handled below.
    try:
        # Wrap the frame for bit-level reading.
        bits = Bits(frame)
        # Skip sync (32), ftype (1), short (5), cpf (1), nblks (7) and fsize (14).
        bits.take(32 + 1 + 5 + 1 + 7 + 14)
        # amode: the channel arrangement code.
        amode = bits.take(6)
        # Skip sfreq (4), rate (5), and the five single-bit flags (fixed bit, dynamic range, time stamp, auxiliary data, HDCD).
        bits.take(4 + 5 + 1 + 1 + 1 + 1 + 1)
        # EXT_AUDIO_ID (3 bits) and EXT_AUDIO (1 bit: whether the extension is present).
        extension_id, extension = bits.take(3), bits.take(1)
        # Name the extension only when the present flag is set; unknown ids are shown as 'kind N'.
        found = {'amode': amode, 'extension': DTS_EXTENSIONS.get(extension_id, f'kind {extension_id}') if extension else None,
                 # The DTS-HD substream sync word, searched for after the first 4 bytes so the core's own sync is not matched; > 0 means found.
                 'substream': frame.find(DTS_HD_SYNC, 4) > 0}
        # The representation type of the substream's first asset (headphone mix, Lt/Rt): added only when the stream states it.
        if found['substream']:
            stated = exss_representation(frame[frame.find(DTS_HD_SYNC, 4):])
            if stated is not None:
                found['representation'] = stated
        return found
    # The DTS frame could not be searched (ValueError).
    except ValueError:
        # Nothing could be read.
        return UNREADABLE


# Frame reader for each codec name (as FFmpeg names the raw format).
READERS = {'ac3': ac3_flags, 'eac3': eac3_flags, 'dts': dts_flags}
# Sync word each codec's frames must start with; E-AC-3 shares AC-3's.
SYNC = {'ac3': AC3_SYNC, 'eac3': AC3_SYNC, 'dts': (DTS_CORE_SYNC, DTS_HD_SYNC)}   # DTS: a core frame, or a lossless-only extension substream


# Gathers the distinct flag sets across the sound packets of one stream. Inputs: ffmpeg and ffprobe program paths, path the
# file, index the stream index, codec 'ac3', 'eac3' or 'dts', limit an optional maximum number of packets to read.
# Output: dict {tuple of sorted flag items (or UNREADABLE): packet count}, or None for a codec not handled here.
# Side effects: runs two subprocesses and holds the whole stream in memory. Raises CalledProcessError if either fails.
# Assumes the raw output keeps the packet boundaries that ffprobe reports, so the frames are cut by size.
def stream_flags(ffmpeg, path, index, codec, limit=None, ffprobe='ffprobe', seconds=None):
    """The distinct flag sets of the sound packets of one audio stream, as {tuple-of-items: count}, or None when the
    codec has no flags here. The packets are copied out as they are and cut apart at the sizes FFprobe states; nothing
    is decoded. A packet that does not begin with the codec's sync word counts as UNREADABLE."""
    # Codec has no flags this module reads.
    if codec not in READERS:
        # Report "not applicable" rather than an empty result.
        return None
    # Ask ffprobe for the size of every packet in the stream, one per line (csv=p=0 drops the field names). split() gives a list of bytes.
    # seconds (optional) limits the packet list to the first seconds, so a quick look does not list a whole film.
    sizes = subprocess.run([ffprobe, '-v', 'error', '-select_streams', str(index), *(('-read_intervals', f'%+{seconds}') if seconds else ()),
                            '-show_entries', 'packet=size', '-of', 'csv=p=0', str(path)], check=True, capture_output=True).stdout.split()
    # Copy the stream out unchanged (-c copy) as a raw ac3, eac3 or dts file on stdout (-f codec -), without reading stdin.
    data = subprocess.run([ffmpeg, '-v', 'error', '-nostdin', '-i', str(path), '-map', f'0:{index}', '-c', 'copy',
                           *(('-t', str(seconds)) if seconds else ()), '-f', codec, '-'], check=True, capture_output=True).stdout
    # found: result dict; at: byte offset of the next packet in data.
    found, at = {}, 0
    # Sizes may carry a trailing comma, which strip(b',') removes; [:limit] keeps only the first packets (all when None).
    for size in [int(value.strip(b',')) for value in sizes][:limit]:
        # Cut out this packet and move the offset on by its size (tuple assignment).
        frame, at = data[at:at + size], at + size
        # Read flags only from a packet that begins with the right sync word; anything else is unreadable.
        flags = READERS[codec](frame) if frame.startswith(SYNC[codec]) else UNREADABLE
        # A dict cannot be a dict key, so the flags become a sorted tuple of (name, value) pairs; unreadable stays the plain string.
        key = UNREADABLE if flags == UNREADABLE else tuple(sorted(flags.items()))
        # Count how many packets have this flag set.
        found[key] = found.get(key, 0) + 1
    # Hand back the counts.
    return found


# Turns one flag set (a key from `stream_flags`) into plain words for the Run Log. Input: key, a tuple of pairs or UNREADABLE.
# Output: a comma-separated string, or 'no matrix or extension flag' when nothing was stated.
def describe(key):
    """A short plain description of one flag set."""
    # Unreadable frames have no flags to describe.
    if key == UNREADABLE:
        # Fixed wording.
        return 'flags could not be read'
    # Rebuild the dict from the tuple of pairs.
    flags = dict(key)
    # Words collected in order.
    parts = []
    # For each flag, the value-to-words table (1 means "not" and 2 means present in Dolby's coding; 0 means not indicated and gets no words).
    names = {'dsurmod': {1: 'not Dolby Surround', 2: 'Dolby Surround (Pro Logic)'},
             'dsurexmod': {1: 'not Surround EX', 2: 'Dolby Surround EX'},
             'dheadphonmod': {1: 'not Headphone', 2: 'Dolby Headphone'}}
    # Check each flag in a fixed order.
    for name, words in names.items():
        # Only values that have words (1 or 2) are described.
        if flags.get(name) in words:
            # Add the words for that value.
            parts.append(words[flags[name]])
    # DTS core extension name, when present.
    if flags.get('extension'):
        # Add it.
        parts.append('DTS extension ' + flags['extension'])
    # What the DTS-HD substream says the sound is for (ETSI TS 102 114 Table 7-11): 3 is a headphone mix, 2 is matrix-encoded Lt/Rt.
    if flags.get('representation') == 3:
        parts.append('DTS headphone mix (processed for headphone playback)')
    elif flags.get('representation') == 2:
        parts.append('DTS Lt/Rt matrix-encoded')
    # DTS-HD extension substream flag.
    if flags.get('substream'):
        # Add the plain words.
        parts.append('DTS-HD extension substream')
    # `or` supplies the fallback when no part was added (an empty string is false).
    return ', '.join(parts) or 'no matrix or extension flag'


# Compares the flag sets of the source and the written file. Inputs: before and after, results of `stream_flags` (a dict,
# or None for "not read"). Output: list of plain problem sentences; empty means they agree. Used by the trim check so a
# difference stops the job (D-155, D-156).
def compare(before, after):
    """Plain problems when the flags of the result differ from the source's. Both are stream_flags() results.

    Every flag set found in the result must have been in the source, and a flag set that every source packet had must be
    in every packet of the result."""
    # Neither side could be read: nothing to compare, nothing wrong.
    if before is None and after is None:
        # Nothing to say.
        return []
    # Only one side could be read: say so rather than guess.
    if before is None or after is None:
        # One plain sentence.
        return ['the sound\'s matrix and extension flags could not be compared']
    # Problems found, returned at the end.
    problems = []
    # Every flag set the written file has must exist in the source.
    for key in after:
        # A new flag set appeared.
        if key not in before:
            # Name it in words.
            problems.append(f'the result has sound flags the source did not have ({describe(key)})')
    # A source with only one flag set means every packet had it.
    if len(before) == 1:
        # Fetch that single key (iterating the dict gives its keys).
        only = next(iter(before))
        # The written file must then hold only that same flag set.
        if set(after) != {only}:
            # Name the flag set that should have been everywhere.
            problems.append(f'the source sound is flagged "{describe(only)}" in every packet, but the result is not')
    # The source had several flag sets (the flag changes inside the stream), but the written file holds no readable packets at all.
    elif before and not set(after):
        # Say so.
        problems.append('the result holds no readable sound packets')
    # Hand back the problems.
    return problems


# Reads the DTS-HD representation type of a stream from its first packets only (for the Properties tab, which must stay quick).
# Inputs: ffmpeg program path, path, index (stream index), ffprobe path, packets (how many to read). Output: 3, 2, 0 or 'speakers' when every
# readable packet agrees, otherwise None (not stated, mixed or unreadable). Side effects: runs ffprobe and ffmpeg, limited to 5 seconds.
def headphone_representation(ffmpeg, path, index, ffprobe='ffprobe', packets=20):
    """The representation type the first packets of a DTS stream state, or None."""
    found = stream_flags(ffmpeg, path, index, 'dts', limit=packets, ffprobe=ffprobe, seconds=5)
    # Nothing readable.
    if not found:
        return None
    # The stated value of each flag set; any packet that states none makes the answer "not stated".
    values = {dict(key).get('representation') if key != UNREADABLE else None for key in found}
    return values.pop() if len(values) == 1 else None
