# Make small test clips and measure where their pictures and sound ended up.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Generated clips for joining tests (docs/plans/exact-starts.md E14), and measurements of the results.

Every clip has different pictures and different noise, so that each picture and each stretch of sound
can be found again in a joined file. Nothing here uses real recordings or plays anything.
"""
from array import array
from fractions import Fraction
import re
import shutil
import subprocess

FFMPEG = shutil.which('ffmpeg') if shutil.which('ffprobe') else None
H264, HEVC = 'h264', 'hevc'
# Picture rate and sound rate of each kind of clip.
KINDS = {H264: (Fraction(30), 48000), HEVC: (Fraction(24000, 1001), 44100)}
WIDTH, HEIGHT = 320, 180


def run(*arguments):
    return subprocess.run(list(map(str, arguments)), check=True, capture_output=True).stdout


def ffmpeg_version():
    """(major, minor) of the FFmpeg that makes these test files, or None. Used only where a test must say which FFmpeg
    behaviour it expects (#362): the old faults of 9.0.x that 9.1 fixed. Nothing else in the tests depends on a version."""
    if not FFMPEG:
        return None
    first = subprocess.run([FFMPEG, '-version'], capture_output=True, text=True).stdout.split('\n')[0]
    found = re.search(r'ffmpeg version \D?(\d+)\.(\d+)', first)
    return (int(found[1]), int(found[2])) if found else None


def has_encoder(name):
    return bool(FFMPEG) and f' {name} '.encode() in run(FFMPEG, '-hide_banner', '-encoders')


# AAC from FFmpeg declares 1024 samples of start-up sound; Apple's encoder declares 2112.
SOUND = {'aac': ('-c:a', 'aac', '-b:a', '128k', '-aac_pns', '0'), 'aac_at': ('-c:a', 'aac_at', '-b:a', '128k'),
         'ac3': ('-c:a', 'ac3', '-b:a', '192k'), 'eac3': ('-c:a', 'eac3', '-b:a', '192k'),
         'mp3': ('-c:a', 'libmp3lame', '-b:a', '128k'), 'pcm': ('-c:a', 'pcm_s16le'), 'alac': ('-c:a', 'alac'),
         'dts': ('-c:a', 'dca', '-strict', '-2', '-b:a', '768k')}


# A 1 ms burst of 4 kHz every 250 ms, from 7 ms, whose level counts the bursts from 0 to 5, so that its place can
# be read to a sample without matching noise (exact-starts E17).
BURSTS = "(0.3+0.1*mod(floor((t+0.243)/0.25),6))*sin(2*PI*4000*t)*lt(mod(t+0.243,0.25),0.001)"


# The seconds of AC-3 or E-AC-3 sound that make a clip's sound track run SHORTER than its AAC track on purpose (#362,
# group B). FFmpeg 9.0.x lost the end of AC-3 sound by itself, which made such clips by accident; 9.1 no longer does.
# 3.99 s fill 125 whole packets (4.000 s stored, the last one carrying 224 samples of end padding) beside 4.0107 s for
# the 188 packets of 4 s of AAC, the same stored lengths on 9.0.x and 9.1.
SHORT_AC3_SECONDS = 3.99


def make_clip(path, kind=H264, number=0, seconds=4, sound=True, codec='aac', sound_seconds=None, bursts=False,
              b_frames=3, picture_rate=None, open_gop=False, sar=None):
    """A closed-GOP clip with B-frames, a keyframe every second and mono sound. path decides the container.
    open_gop lets pictures stored after a keyframe be shown before it and depend on the group before.

    sar (such as '16/15') sets the shape of the pixels, which gives the clip another picture shape on screen.
    picture_rate replaces the kind's own. codec names an entry of SOUND (noise substitution is off for FFmpeg's AAC, since it makes a decoder's output
    depend on what it decoded before). sound_seconds makes the sound stop before the pictures do.
    """
    rate, sound_rate = KINDS[kind]
    rate = picture_rate or rate
    gop = round(rate)
    command = [FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
               f'testsrc2=s={WIDTH}x{HEIGHT}:r={rate}:d={seconds},hue=h={number * 67 % 360}']
    if sound:
        length = sound_seconds or seconds
        command += ['-f', 'lavfi', '-i', f"aevalsrc='{BURSTS}':s={sound_rate}:d={length}" if bursts else
                    f'anoisesrc=r={sound_rate}:a=0.3:seed={number + 11}:d={length}']
    command += ['-vf', 'setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709,format=yuv420p'
                + (f',setsar={sar}' if sar else '')]
    if kind == H264:
        command += ['-c:v', 'libx264', '-bf', b_frames, '-g', gop, '-keyint_min', gop, '-sc_threshold', '0',
                    *(('-x264-params', 'open-gop=1') if open_gop else ('-flags', '+cgop'))]
    else:
        command += ['-c:v', 'libx265', '-tag:v', 'hvc1', '-x265-params',
                    f'log-level=none:keyint={gop}:min-keyint={gop}:scenecut=0:bframes={b_frames}:'
                    f'open-gop={int(open_gop)}']
    if sound:
        command += [*SOUND[codec], '-ac', '1']
    # Without the writing program's own tag, a MOV clip has no recording detail that MKV would lose.
    run(*command, '-t', seconds, '-fflags', '+bitexact', path)
    return path


def add_sound(clip, other, path):
    """A copy of a clip with the sound of another as a second track."""
    run(FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', clip, '-i', other, '-map', '0', '-map', '1:a', '-c', 'copy',
        '-fflags', '+bitexact', path)
    return path


def add_text(clip, path, cues=(), chapters=()):
    """A Matroska copy of a clip with subtitles and chapters.

    cues are (start, end, words) and chapters (start, end, title), with times in milliseconds.
    """
    def clock(value):
        return f'{value // 3600000:02}:{value // 60000 % 60:02}:{value // 1000 % 60:02},{value % 1000:03}'

    command, inputs = [FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', clip], 1
    maps = ['-map', '0']
    if cues:
        subtitles = path.with_suffix('.srt')
        subtitles.write_text(''.join(f'{number}\n{clock(start)} --> {clock(end)}\n{words}\n\n'
                                     for number, (start, end, words) in enumerate(cues, 1)), encoding='utf-8')
        command += ['-i', subtitles]
        maps += ['-map', str(inputs)]
        inputs += 1
    if chapters:
        listed = path.with_suffix('.ffmeta')
        listed.write_text(';FFMETADATA1\n' + ''.join(
            f'[CHAPTER]\nTIMEBASE=1/1000\nSTART={start}\nEND={end}\ntitle={title}\n'
            for start, end, title in chapters), encoding='utf-8')
        command += ['-i', listed]
    run(*command, *maps, '-map_chapters', str(inputs) if chapters else '-1', '-c', 'copy',
        *(('-c:s', 'srt') if cues else ()), '-fflags', '+bitexact', path)
    return path


def picture_hashes(path, brightness=False):
    """The MD5 of every picture FFmpeg decodes, in display order, laid out as the Apple tool hashes them.

    With brightness, only the brightness plane of each picture is hashed.
    """
    text = run(FFMPEG, '-v', 'error', '-nostdin', '-i', path, '-map', '0:v:0', '-fps_mode', 'passthrough',
               *(('-vf', 'extractplanes=y', '-pix_fmt', 'gray') if brightness else ('-pix_fmt', 'nv12')),
               '-f', 'framemd5', '-').decode()
    return [line.split(',')[-1].strip() for line in text.splitlines() if line and not line.startswith('#')]


def first_picture_time(path):
    text = run(shutil.which('ffprobe'), '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'packet=pts_time',
               '-of', 'csv=p=0', path).decode()
    return min(Fraction(line.strip().strip(',')) for line in text.split() if line.strip(',') != 'N/A')


def timed_sound(path, rate):
    """The first sound track as mono 16-bit samples placed by their times. Sample 0 is time 0 of the file."""
    data = run(FFMPEG, '-v', 'error', '-nostdin', '-i', path, '-map', '0:a:0', '-af',
               'aresample=async=1:min_hard_comp=0.0005:first_pts=0', '-ac', '1', '-ar', rate, '-f', 's16le', '-')
    return array('h', data)


def find_sound(source, source_at, output, expected, reach=3000, length=1024):
    """How many samples later than expected the stretch of source starting at source_at appears in output.

    Returns (lag, mean difference per sample). A difference of 0 means the same samples.
    """
    wanted = source[source_at:source_at + length]
    if len(wanted) != length:
        raise ValueError('The source is too short for this measurement.')
    best = None
    # The likeliest places come first, so that poor places are given up on early.
    for lag in sorted(range(-reach, reach + 1), key=abs):
        start = expected + lag
        if start < 0 or start + length > len(output):
            continue
        total = 0
        for offset in range(0, length, 64):
            total += sum(abs(a - b) for a, b in zip(wanted[offset:offset + 64],
                                                    output[start + offset:start + offset + 64]))
            if best is not None and total >= best[0]:
                break
        else:
            best = total, lag
            if not total:
                break
    if best is None:
        raise ValueError('The output is too short for this measurement.')
    return best[1], best[0] / length


def sound_lags(source, output, rate, sections, offsets=(0.5, 2.0, 3.5)):
    """Where each section's sound landed, in milliseconds late against its own pictures.

    source maps a section to (its samples, the sample at which its first picture is shown).
    sections gives, for each, the time in the output at which that first picture is shown.
    Returns a list per section of (offset, lag in ms, mean difference).
    """
    results = []
    for (samples, origin), shown, chosen in zip(source, sections,
                                                offsets if isinstance(offsets[0], tuple) else [offsets] * len(sections)):
        row = []
        for offset in chosen:
            step = round(offset * rate)
            lag, difference = find_sound(samples, origin + step, output, round(shown * rate) + step)
            row.append((offset, lag * 1000 / rate, difference))
        results.append(row)
    return results


def picture_times(path):
    """The times FFmpeg gives the pictures it decodes, in display order."""
    text = run(shutil.which('ffprobe'), '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'frame=pts_time',
               '-of', 'csv=p=0', path).decode()
    return [float(line.split(',')[0]) for line in text.split()]


def one_run_sound(path, rate):
    """The first sound track decoded end to end, as a player that ignores its timing plays it, and the time its
    first sample has."""
    data = run(FFMPEG, '-v', 'error', '-nostdin', '-i', path, '-map', '0:a:0', '-ac', '1', '-ar', rate, '-f',
               's16le', '-')
    start = run(shutil.which('ffprobe'), '-v', 'error', '-select_streams', 'a:0', '-show_entries',
                'stream=start_time', '-of', 'csv=p=0', path).decode().strip().split(',')[0]
    return array('h', data), 0.0 if start in ('', 'N/A') else float(start)


def burst_places(samples, rate, start=0.0):
    """[(time, level)] of every burst: the time of its first sample at half its peak."""
    found, at, end = [], 0, len(samples)
    while at < end:
        if abs(samples[at]) <= 2500:
            at += 1
            continue
        stop, last, peak = at, at, 0
        while stop < end and stop - last < rate // 200:
            if abs(samples[stop]) > 2500:
                last = stop
            peak = max(peak, abs(samples[stop]))
            stop += 1
        first = at
        while abs(samples[first]) < peak / 2:
            first += 1
        found.append((start + first / rate, round(peak / 32767 * 10)))
        at = stop
    return found
