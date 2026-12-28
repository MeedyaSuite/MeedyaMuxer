# Make small test clips and measure where their pictures and sound ended up.
# Copyright © 2026 MWBM Partners. All rights reserved.

# How it fits the project: the join, trim and chapter tests need real media files whose every picture and every stretch of
# sound can be recognised again after a copy or a join, so a timing fault shows up as a number. This module
# makes such clips with ffmpeg (different picture hue and noise seed for each clip), adds sound or text tracks, and
# measures results: picture MD5 hashes, picture times, where a stretch of sound landed, and the places of marker bursts.
# Most tests import it (see tests/test_media_fixtures.py for its own checks). FFMPEG is None when ffmpeg or ffprobe is missing,
# and tests skip in that case.
"""Generated clips for joining tests (docs/plans/exact-starts.md E14), and measurements of the results.

Every clip has different pictures and different noise, so that each picture and each stretch of sound
can be found again in a joined file. Nothing here uses real recordings or plays anything.
"""
# array gives compact typed arrays; 'h' holds signed 16-bit samples, the way raw s16le audio is read.
from array import array
# Fraction keeps frame rates exact (24000/1001 is not representable as a float).
from fractions import Fraction
# re parses the ffmpeg version text.
import re
# shutil.which finds tools on PATH.
import shutil
# subprocess runs the tools.
import subprocess

# Path of ffmpeg, but only when ffprobe is installed too (tests need both); otherwise None.
FFMPEG = shutil.which('ffmpeg') if shutil.which('ffprobe') else None
# Names of the two video kinds.
H264, HEVC = 'h264', 'hevc'
# Picture rate and sound rate of each kind of clip.
# For each kind: (picture rate, sound sample rate). H.264 clips are 30 fps at 48 kHz; HEVC clips are 23.976 fps (24000/1001) at 44.1 kHz.
KINDS = {H264: (Fraction(30), 48000), HEVC: (Fraction(24000, 1001), 44100)}
# Picture size, small to keep clips fast.
WIDTH, HEIGHT = 320, 180


# Helper: run a program and return its standard output bytes. Arguments are converted to str so paths work. Raises CalledProcessError on a non-zero exit (check=True).
def run(*arguments):
    # Run with stdout and stderr captured and return stdout.
    return subprocess.run(list(map(str, arguments)), check=True, capture_output=True).stdout


# Report the installed FFmpeg version as (major, minor), or None.
def ffmpeg_version():
    """(major, minor) of the FFmpeg that makes these test files, or None. Used only where a test must say which FFmpeg
    behaviour it expects (#362): the old faults of 9.0.x that 9.1 fixed. Nothing else in the tests depends on a version."""
    # No ffmpeg installed.
    if not FFMPEG:
        # So no version.
        return None
    # First line of "ffmpeg -version".
    first = subprocess.run([FFMPEG, '-version'], capture_output=True, text=True).stdout.split('\n')[0]
    # Look for "ffmpeg version 9.1..." allowing a leading letter (n9.1) in git builds.
    found = re.search(r'ffmpeg version \D?(\d+)\.(\d+)', first)
    # Convert to integers, or None if the line was not recognised.
    return (int(found[1]), int(found[2])) if found else None


# Does this ffmpeg have the named encoder? Searches the encoder list for " name ". False when ffmpeg is missing.
def has_encoder(name):
    # Short-circuit: no ffmpeg means False without running anything.
    return bool(FFMPEG) and f' {name} '.encode() in run(FFMPEG, '-hide_banner', '-encoders')


# Audio encoder options by codec name used by make_clip: AAC from FFmpeg declares 1024 samples of start-up sound; Apple's encoder declares 2112.
# AAC from FFmpeg declares 1024 samples of start-up sound; Apple's encoder declares 2112.
# FFmpeg AAC (noise substitution off) and Apple's AudioToolbox AAC.
SOUND = {'aac': ('-c:a', 'aac', '-b:a', '128k', '-aac_pns', '0'), 'aac_at': ('-c:a', 'aac_at', '-b:a', '128k'),
         # AC-3 and E-AC-3 at 192 kbit/s.
         'ac3': ('-c:a', 'ac3', '-b:a', '192k'), 'eac3': ('-c:a', 'eac3', '-b:a', '192k'),
         # MP3 (libmp3lame), uncompressed PCM, Apple Lossless.
         'mp3': ('-c:a', 'libmp3lame', '-b:a', '128k'), 'pcm': ('-c:a', 'pcm_s16le'), 'alac': ('-c:a', 'alac'),
         # DTS (the encoder is called dca, needs -strict -2 as it is experimental).
         'dts': ('-c:a', 'dca', '-strict', '-2', '-b:a', '768k')}


# A 1 ms burst of 4 kHz every 250 ms, from 7 ms, whose level counts the bursts from 0 to 5, so that its place can
# be read to a sample without matching noise (exact-starts E17).
# An ffmpeg expression (aevalsrc) giving the sound: sine at 4000 Hz, level 0.3 to 0.8 depending on the burst number (floor((t+0.243)/0.25) modulo 6), gated to 1 ms by lt(mod(...),0.001).
BURSTS = "(0.3+0.1*mod(floor((t+0.243)/0.25),6))*sin(2*PI*4000*t)*lt(mod(t+0.243,0.25),0.001)"


# The seconds of AC-3 or E-AC-3 sound that make a clip's sound track run SHORTER than its AAC track on purpose (#362,
# group B). FFmpeg 9.0.x lost the end of AC-3 sound by itself, which made such clips by accident; 9.1 no longer does.
# The seconds of AC-3 or E-AC-3 sound that make a clip's sound track run SHORTER than its AAC track on purpose (#362,
# group B). FFmpeg 9.0.x lost the end of AC-3 sound by itself, which made such clips by accident; 9.1 no longer does.
# 3.99 s fill 125 whole packets (4.000 s stored, the last one carrying 224 samples of end padding) beside 4.0107 s for
# the 188 packets of 4 s of AAC, the same stored lengths on 9.0.x and 9.1.
# The value used by tests that need a deliberately short AC-3 track.
SHORT_AC3_SECONDS = 3.99


# Make one test clip and return its path. kind: H264 or HEVC; number: makes the picture and noise differ per clip; seconds: length; sound: whether to include audio; codec: key of SOUND; sound_seconds: shorter sound; bursts: marker bursts instead of noise; b_frames: B-frame count; picture_rate: override the frame rate; open_gop: open instead of closed groups of pictures; sar: pixel shape.
def make_clip(path, kind=H264, number=0, seconds=4, sound=True, codec='aac', sound_seconds=None, bursts=False,
              b_frames=3, picture_rate=None, open_gop=False, sar=None):
    """A closed-GOP clip with B-frames, a keyframe every second and mono sound. path decides the container.
    open_gop lets pictures stored after a keyframe be shown before it and depend on the group before.

    sar (such as '16/15') sets the shape of the pixels, which gives the clip another picture shape on screen.
    picture_rate replaces the kind's own. codec names an entry of SOUND (noise substitution is off for FFmpeg's AAC, since it makes a decoder's output
    depend on what it decoded before). sound_seconds makes the sound stop before the pictures do.
    """
    # Look up the kind's picture and sound rates.
    rate, sound_rate = KINDS[kind]
    # A caller-supplied picture rate wins.
    rate = picture_rate or rate
    # Group-of-pictures length: one keyframe per second, as whole frames.
    gop = round(rate)
    # Start building the ffmpeg command: quiet, no stdin, overwrite; first input is a lavfi test pattern (synthetic source).
    command = [FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
               f'testsrc2=s={WIDTH}x{HEIGHT}:r={rate}:d={seconds},hue=h={number * 67 % 360}']
    # If sound is wanted...
    if sound:
        # Sound length: the shorter one if given, else the clip's length.
        length = sound_seconds or seconds
        # Second input: either the burst expression or seeded white noise (the seed changes per clip so each differs).
        command += ['-f', 'lavfi', '-i', f"aevalsrc='{BURSTS}':s={sound_rate}:d={length}" if bursts else
                    f'anoisesrc=r={sound_rate}:a=0.3:seed={number + 11}:d={length}']
    # Video filter: tag colour as BT.709, 4:2:0 pixels, and optionally set the pixel aspect ratio.
    command += ['-vf', 'setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709,format=yuv420p'
                + (f',setsar={sar}' if sar else '')]
    # H.264 branch.
    if kind == H264:
        # libx264 with the chosen B-frames, fixed keyframe interval, no scene-cut keyframes.
        command += ['-c:v', 'libx264', '-bf', b_frames, '-g', gop, '-keyint_min', gop, '-sc_threshold', '0',
                    # Open GOP when asked, else closed GOP flags.
                    *(('-x264-params', 'open-gop=1') if open_gop else ('-flags', '+cgop'))]
    # Otherwise HEVC.
    else:
        # libx265 tagged hvc1 (Apple compatible) with the same fixed GOP settings.
        command += ['-c:v', 'libx265', '-tag:v', 'hvc1', '-x265-params',
                    # x265 parameters: quiet, keyframe spacing, no scene cut, B-frames.
                    f'log-level=none:keyint={gop}:min-keyint={gop}:scenecut=0:bframes={b_frames}:'
                    # Open GOP flag as 0 or 1.
                    f'open-gop={int(open_gop)}']
    # Add the audio encoder options and mix down to mono.
    if sound:
        command += [*SOUND[codec], '-ac', '1']
    # Without the writing program's own tag, a MOV clip has no recording detail that MKV would lose.
    # Run: limit the length, make the output byte-reproducible (+bitexact) and write the file.
    run(*command, '-t', seconds, '-fflags', '+bitexact', path)
    # Return the path.
    return path


# Copy a clip and add the sound of another file as a second audio track, without re-encoding. Returns the new path.
def add_sound(clip, other, path):
    """A copy of a clip with the sound of another as a second track."""
    # Map everything from the first input and the audio from the second; copy streams unchanged.
    run(FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', clip, '-i', other, '-map', '0', '-map', '1:a', '-c', 'copy',
        '-fflags', '+bitexact', path)
    # Return the path.
    return path


# Make a Matroska copy of a clip with SRT subtitles and ffmetadata chapters, without re-encoding.
def add_text(clip, path, cues=(), chapters=()):
    """A Matroska copy of a clip with subtitles and chapters.

    cues are (start, end, words) and chapters (start, end, title), with times in milliseconds.
    """
    # Helper: milliseconds to the SubRip time form HH:MM:SS,mmm.
    def clock(value):
        # Integer division and modulo pick out hours, minutes, seconds and milliseconds.
        return f'{value // 3600000:02}:{value // 60000 % 60:02}:{value // 1000 % 60:02},{value % 1000:03}'

    # The command so far (one input) and a counter of inputs.
    command, inputs = [FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', clip], 1
    # Stream mapping: everything from input 0.
    maps = ['-map', '0']
    # If there are subtitle cues...
    if cues:
        # ...write them beside the output as an .srt file...
        subtitles = path.with_suffix('.srt')
        # ...one numbered cue per tuple.
        subtitles.write_text(''.join(f'{number}\n{clock(start)} --> {clock(end)}\n{words}\n\n'
                                     for number, (start, end, words) in enumerate(cues, 1)), encoding='utf-8')
        # ...add it as an input...
        command += ['-i', subtitles]
        # ...map it...
        maps += ['-map', str(inputs)]
        # ...and count it.
        inputs += 1
    # If there are chapters...
    if chapters:
        # ...write an ffmetadata file...
        listed = path.with_suffix('.ffmeta')
        # ...with a header and one CHAPTER block per chapter (millisecond time base).
        listed.write_text(';FFMETADATA1\n' + ''.join(
            f'[CHAPTER]\nTIMEBASE=1/1000\nSTART={start}\nEND={end}\ntitle={title}\n'
            for start, end, title in chapters), encoding='utf-8')
        # ...add it as an input.
        command += ['-i', listed]
    # Run: take chapters from that input (or none, -1), copy streams.
    run(*command, *maps, '-map_chapters', str(inputs) if chapters else '-1', '-c', 'copy',
        # Subtitles in SRT form when present, bit-exact output.
        *(('-c:s', 'srt') if cues else ()), '-fflags', '+bitexact', path)
    # Return the path.
    return path


# Hash every decoded picture of the first video stream, in display order, formatted as the Apple tool does. brightness=True hashes only the brightness plane.
def picture_hashes(path, brightness=False):
    """The MD5 of every picture FFmpeg decodes, in display order, laid out as the Apple tool hashes them.

    With brightness, only the brightness plane of each picture is hashed.
    """
    # Decode to the framemd5 muxer, which prints one hash per picture; passthrough keeps frame timing as is.
    text = run(FFMPEG, '-v', 'error', '-nostdin', '-i', path, '-map', '0:v:0', '-fps_mode', 'passthrough',
               # NV12 pixel layout (what Apple's decoder outputs), or only the Y plane as grey when brightness is requested.
               *(('-vf', 'extractplanes=y', '-pix_fmt', 'gray') if brightness else ('-pix_fmt', 'nv12')),
               # Output to standard output and decode to text.
               '-f', 'framemd5', '-').decode()
    # Keep the last comma separated column (the MD5) of each non-comment line.
    return [line.split(',')[-1].strip() for line in text.splitlines() if line and not line.startswith('#')]


# The smallest presentation time of the first video stream's packets, as an exact Fraction.
def first_picture_time(path):
    # Ask ffprobe for each packet's pts_time as CSV.
    text = run(shutil.which('ffprobe'), '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'packet=pts_time',
               # Output as plain CSV and decode to text.
               '-of', 'csv=p=0', path).decode()
    # The minimum over valid times (N/A packets are skipped).
    return min(Fraction(line.strip().strip(',')) for line in text.split() if line.strip(',') != 'N/A')


# Decode the first audio track to raw samples. rate: the sample rate to resample to. Returns array of signed 16-bit samples.
def timed_sound(path, rate):
    """The first sound track as mono 16-bit samples placed by their times. Sample 0 is time 0 of the file."""
    # Decode as mono s16le from stdout; aresample async=1 pads gaps with silence so each sample is placed at its time.
    data = run(FFMPEG, '-v', 'error', '-nostdin', '-i', path, '-map', '0:a:0', '-af',
               # first_pts=0 makes sample 0 correspond to time 0 of the file.
               'aresample=async=1:min_hard_comp=0.0005:first_pts=0', '-ac', '1', '-ar', rate, '-f', 's16le', '-')
    # Put the bytes into a typed array of 16-bit values.
    return array('h', data)


# Locate a stretch of source sound in an output. Reach is how many samples either side to try; length is the stretch size.
def find_sound(source, source_at, output, expected, reach=3000, length=1024):
    """How many samples later than expected the stretch of source starting at source_at appears in output.

    Returns (lag, mean difference per sample). A difference of 0 means the same samples.
    """
    # The stretch to look for.
    wanted = source[source_at:source_at + length]
    # If the source is too short...
    if len(wanted) != length:
        # ...raise.
        raise ValueError('The source is too short for this measurement.')
    # No best match yet.
    best = None
    # The likeliest places come first, so that poor places are given up on early.
    # Try lags ordered by distance from zero.
    for lag in sorted(range(-reach, reach + 1), key=abs):
        # Where to look in the output.
        start = expected + lag
        # Skip places outside the output.
        if start < 0 or start + length > len(output):
            continue
        # Running sum of differences.
        total = 0
        # In 64 sample blocks...
        for offset in range(0, length, 64):
            # ...add the absolute differences.
            total += sum(abs(a - b) for a, b in zip(wanted[offset:offset + 64],
                                                    output[start + offset:start + offset + 64]))
            # Give up on this lag as soon as it is already worse than the best.
            if best is not None and total >= best[0]:
                break
        else:
            # A complete comparison: this lag is the new best.
            best = total, lag
            # A perfect match (zero difference) cannot be beaten.
            if not total:
                # So stop searching.
                break
    # If nothing could be compared...
    if best is None:
        # ...raise.
        raise ValueError('The output is too short for this measurement.')
    # The best lag, and the average difference per sample.
    return best[1], best[0] / length


def sound_lags(source, output, rate, sections, offsets=(0.5, 2.0, 3.5)):
    # Measure how late each section's sound is against its pictures in a joined output. offsets: the points inside each section to measure at.
    """Where each section's sound landed, in milliseconds late against its own pictures.

    source maps a section to (its samples, the sample at which its first picture is shown).
    sections gives, for each, the time in the output at which that first picture is shown.
    Returns a list per section of (offset, lag in ms, mean difference).
    """
    # Output list.
    results = []
    # One row per section; offsets is either one list for all or one list per section.
    for (samples, origin), shown, chosen in zip(source, sections,
                                                offsets if isinstance(offsets[0], tuple) else [offsets] * len(sections)):
        # This section's measurements.
        row = []
        # For each measuring point...
        for offset in chosen:
            # ...convert seconds to a sample count...
            step = round(offset * rate)
            # ...find the stretch in the output where it should be, plus the section start.
            lag, difference = find_sound(samples, origin + step, output, round(shown * rate) + step)
            # Record the point, the lag in milliseconds and the difference.
            row.append((offset, lag * 1000 / rate, difference))
        # Add the section's row.
        results.append(row)
    # Return all rows.
    return results


# Presentation times of every decoded picture of the first video stream, in display order.
def picture_times(path):
    """The times FFmpeg gives the pictures it decodes, in display order."""
    # Ask ffprobe for each frame's pts_time as CSV.
    text = run(shutil.which('ffprobe'), '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'frame=pts_time',
               # Plain CSV.
               '-of', 'csv=p=0', path).decode()
    # Take the first column as a float.
    return [float(line.split(',')[0]) for line in text.split()]


# Decode the first sound track end to end and return (samples, start time), the way a player that ignores timing would.
def one_run_sound(path, rate):
    """The first sound track decoded end to end, as a player that ignores its timing plays it, and the time its
    first sample has."""
    # Raw mono s16le samples without timing correction.
    data = run(FFMPEG, '-v', 'error', '-nostdin', '-i', path, '-map', '0:a:0', '-ac', '1', '-ar', rate, '-f',
               # Output to standard output.
               's16le', '-')
    # The audio stream's start_time reported by ffprobe.
    start = run(shutil.which('ffprobe'), '-v', 'error', '-select_streams', 'a:0', '-show_entries',
                # Take the first CSV column.
                'stream=start_time', '-of', 'csv=p=0', path).decode().strip().split(',')[0]
    # Samples, and the start time as a float (0.0 when empty or N/A).
    return array('h', data), 0.0 if start in ('', 'N/A') else float(start)


# Find every burst in a decoded recording. Returns [(time, level)]; level is the burst number read from its peak.
def burst_places(samples, rate, start=0.0):
    """[(time, level)] of every burst: the time of its first sample at half its peak."""
    # Results, the scan position and the end.
    found, at, end = [], 0, len(samples)
    # Walk the samples.
    while at < end:
        # Quiet sample: skip it.
        if abs(samples[at]) <= 2500:
            # Move on.
            at += 1
            # And look at the next one.
            continue
        # Start of a burst: stop position, last loud position and peak.
        stop, last, peak = at, at, 0
        # Extend the burst until 5 ms (rate/200 samples) pass without a loud sample.
        while stop < end and stop - last < rate // 200:
            # Loud sample...
            if abs(samples[stop]) > 2500:
                # ...remember where.
                last = stop
            # Track the peak.
            peak = max(peak, abs(samples[stop]))
            # Advance.
            stop += 1
        # The burst's first loud sample.
        first = at
        # Back-up to the first sample at half the peak: the time its level crosses half height.
        while abs(samples[first]) < peak / 2:
            # Step forward until it does.
            first += 1
        # Record the time (seconds) and the level from the peak (0 to 5).
        found.append((start + first / rate, round(peak / 32767 * 10)))
        # Continue after the burst.
        at = stop
    # Return all bursts.
    return found


# Builds the settings box (udts) of a DTS-UHD sample entry from numbers. Inputs: profile_code (the stored value, profile minus 2), mask (32-bit
# channel mask), representation (0 to 7). One presentation, 1024-sample frames, 48 kHz, no ID tag. Output: the whole box as bytes.
# Layout follows ETSI TS 103 491 Annex B.2.2.3 as the app's own reader (src/engine/dts_variant.py) reads it.
def udts_box(profile_code=0, mask=0x1, representation=0):
    # Bits are collected as text and cut into bytes at the end.
    bits = ''

    # Appends a number as a fixed-width bit string.
    def put(value, width):
        nonlocal bits
        bits += format(value, f'0{width}b')
    put(profile_code, 6)
    put(1, 2)
    put(0, 3)
    put(0, 5)
    put(mask, 32)
    put(1, 1)
    put(0, 2)
    put(representation, 3)
    put(0, 3)
    put(0, 1)
    # IDTagPresent for the one presentation, then pad to whole bytes.
    put(0, 1)
    bits += '0' * (-len(bits) % 8)
    body = int(bits, 2).to_bytes(len(bits) // 8, 'big')
    return (len(body) + 8).to_bytes(4, 'big') + b'udts' + body


# Makes a SYNTHETIC DTS-UHD MP4: an AAC clip whose sound sample entry is rewritten to dtsx or dtsy with a udts box. The sound bytes are NOT
# real DTS-UHD; only the container-level signalling is, so tests built on it prove nothing about real files (issue #342).
# Inputs: path (output .mp4 or .mov), fourcc ('dtsx' = Profile 2, 'dtsy' = Profile 3 or higher), profile_code, mask, representation.
# Needs ffmpeg; returns path. Side effect: writes the file.
def dts_uhd_mp4(path, fourcc='dtsx', profile_code=0, mask=0x1, representation=0):
    # struct reads and writes the box sizes; os removes the helper clip.
    import os
    import struct
    # A plain AAC clip to rewrite, made next to the output.
    plain = str(path) + '.plain.mp4'
    make_clip(plain, seconds=1)
    with open(plain, 'rb') as handle:
        data = bytearray(handle.read())
    # Boxes that only hold other boxes, walked to reach the sample description (stsd).
    containers = {b'moov', b'trak', b'mdia', b'minf', b'stbl'}

    # Walks boxes between start and end; returns (offsets of the containing boxes, offset of the sound track's stsd) or None.
    def walk(start, end, trail):
        at = start
        while at + 8 <= end:
            size, kind = struct.unpack('>I4s', data[at:at + 8])
            if kind in containers:
                found = walk(at + 8, at + size, trail + [at])
                if found:
                    return found
            # Only the sound track: its first entry is mp4a (the video entry is avc1 and is skipped).
            if kind == b'stsd' and data[at + 20:at + 24] == b'mp4a':
                return trail + [at], at
            at += size
        return None
    # The top-level moov box.
    at, moov = 0, None
    while at < len(data):
        size, kind = struct.unpack('>I4s', data[at:at + 8])
        if kind == b'moov':
            moov = (at, size)
        at += size
    trail, stsd = walk(moov[0] + 8, moov[0] + moov[1], [moov[0]])
    entry = stsd + 16
    old_size = struct.unpack('>I', data[entry:entry + 4])[0]
    # The fixed 28 bytes of the sound entry are kept; the esds box is replaced by the udts box.
    body = bytes(data[entry + 8:entry + 36]) + udts_box(profile_code, mask, representation)
    new = struct.pack('>I', 8 + len(body)) + fourcc.encode() + body
    delta = len(new) - old_size
    data[entry:entry + old_size] = new
    # Every box that contains the entry grows or shrinks by the same amount.
    for place in trail:
        size = struct.unpack('>I', data[place:place + 4])[0]
        data[place:place + 4] = struct.pack('>I', size + delta)
    # When the media data comes after the movie index, its chunk offsets move too.
    if moov[0] < data.find(b'mdat'):
        at = data.find(b'stco')
        while at > 0:
            count = struct.unpack('>I', data[at + 8:at + 12])[0]
            for number in range(count):
                place = at + 12 + 4 * number
                data[place:place + 4] = struct.pack('>I', struct.unpack('>I', data[place:place + 4])[0] + delta)
            at = data.find(b'stco', at + 4)
    with open(path, 'wb') as handle:
        handle.write(data)
    # The helper clip is not kept.
    os.remove(plain)
    return path
