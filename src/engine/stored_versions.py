#!/usr/bin/env python3
"""The versions stored inside a Dolby TrueHD track, and how to decode them (#812, D-644, D-645).

A TrueHD track can hold its own stereo and 5.1 mixes beside the 7.1. FFmpeg's decoder gives one of them when asked with
`-downmix`, placed before the input it applies to. Atmos objects cannot be decoded.

Copyright (c) 2026-2027 MWBM Partners Ltd. Kept free of remux_helper so it can move to MeedyaSuite-core (D-307).
Decoder options: https://ffmpeg.org/ffmpeg-codecs.html (TrueHD "downmix"); ebur128: https://ffmpeg.org/ffmpeg-filters.html#ebur128-1
"""
import re
import subprocess

import iamf_create

# Version name to (FFmpeg layout name, channels). Plain "5.1" must never be asked for: FFmpeg only warns and returns the
# full track, so the surround version is asked for as 5.1(side), which is what the track stores.
VERSIONS = {'5.1': ('5.1(side)', 6), 'stereo': ('stereo', 2)}
# Stated encodings under which a two-channel version counts as surround encoded (D-645).
SURROUND_MARKS = ('Dolby Surround', 'Dolby Pro Logic II')
# A loudness below anything audible: both meters report silence as this or as no value.
SILENT = float('-inf')
# How much louder our own mix must be before the stored version counts as quieter, in LU.
MARGIN = 1.0
# Long tracks are measured in this many stretches of this many seconds.
STRETCHES, STRETCH_SECONDS, WHOLE_BELOW = 5, 60, 300


def input_options(index, layout):
    """The options to place before the input whose stream `index` should give the version with this layout."""
    return (f'-downmix:{index}', layout)


def guard_input():
    """A global option: refuse to convert silently. With guard_filter, a track whose layout changes part-way stops FFmpeg."""
    return ('-noauto_conversion_filters',)


def guard_filter(layout, audio_filter=None):
    """The filter chain that accepts only `layout` from the decoder, then applies `audio_filter` (a relabelling)."""
    chain = [f'aformat=channel_layouts={layout}']
    if audio_filter:
        # channelmap works on planar sound only, and nothing is converted for us.
        chain += ['aresample=osf=s32p', audio_filter]
    return ','.join(chain + ['aresample=osf=s32'])


def parse_report(text):
    """(layout, stated matrix encoding or None) from an `ashowinfo` report; (None, None) when it holds no frame."""
    layout = re.search(r'\bchlayout:(\S+)', text)
    if not layout:
        return None, None
    mark = re.search(r'matrix encoding: (.+)', text)
    value = mark.group(1).strip() if mark else None
    return layout.group(1), None if value in (None, 'no matrix encoding') else value


def read_versions(ffmpeg, path, index, channels):
    """The versions with fewer channels than the track that the decoder really returns, each with the encoding the track
    states for it. An empty dict when there are none or the track cannot be read."""
    found = {}
    for name, (layout, count) in VERSIONS.items():
        if count >= channels:
            continue
        try:
            done = subprocess.run([ffmpeg, '-hide_banner', '-nostdin', '-v', 'info', *input_options(index, layout),
                                   '-i', str(path), '-map', f'0:{index}', '-af', 'ashowinfo', '-frames:a', '1',
                                   '-f', 'null', '-'], capture_output=True, text=True, errors='replace', timeout=120)
        except (OSError, subprocess.SubprocessError):
            return {}
        if done.returncode:
            return {}
        returned, mark = parse_report(done.stderr)
        if returned == layout:
            found[name] = {'layout': layout, 'channels': count, 'matrix': mark}
    return found


def stretches(seconds):
    """The (start, length) stretches to measure; [(None, None)] for the whole of a short or unknown-length track."""
    if not seconds or seconds < WHOLE_BELOW:
        return [(None, None)]
    return [(round(seconds * (2 * number + 1) / (2 * STRETCHES) - STRETCH_SECONDS / 2, 1), STRETCH_SECONDS)
            for number in range(STRETCHES)]


def loudness(ffmpeg, path, index, seconds, layout=None, audio_filter=None):
    """Integrated loudness in LUFS of the track, of its stored `layout`, or of the track through `audio_filter`.
    SILENT for silence; None when it could not be measured."""
    parts = stretches(seconds)
    command = [ffmpeg, '-hide_banner', '-nostdin', '-nostats', '-v', 'info']
    for start, length in parts:
        if start is not None:
            command += ['-ss', str(start), '-t', str(length)]
        if layout:
            command += input_options(index, layout)
        command += ['-i', str(path)]
    joined = ''.join(f'[{number}:{index}]' for number in range(len(parts)))
    chain = ([f'concat=n={len(parts)}:v=0:a=1'] if len(parts) > 1 else []) + ([audio_filter] if audio_filter else [])
    command += ['-filter_complex', joined + ','.join(chain + ['ebur128=framelog=quiet']) + '[out]',
                '-map', '[out]', '-f', 'null', '-']
    try:
        done = subprocess.run(command, capture_output=True, text=True, errors='replace')
    except OSError:
        return None
    if done.returncode or 'Integrated loudness' not in done.stderr:
        return None
    value = iamf_create.parse_loudness(done.stderr)['integrated']
    # The meter reports nothing, or its floor of -70 LUFS, for silence.
    return SILENT if value is None or value <= -70 else value


def needs_measuring(name, style, stated):
    """Whether loudness decides for this version. False: what the track states already rules it out."""
    if stated == 'Dolby Headphone':
        return False
    return not (name == 'stereo' and style == 'surround' and stated not in SURROUND_MARKS)


def choose(name, style, stated, stored, own):
    """Whether the stored version is used for an ordinary mix down, and why, in words (D-645). `name` is a VERSIONS name,
    `style` the downmix choice ('surround' or 'plain'), `stated` the encoding the track states for the version, `stored`
    and `own` the loudness of the stored version and of our own mix."""
    if stated == 'Dolby Headphone':
        return False, 'the stored version is made for headphones'
    if name == 'stereo' and style == 'surround' and stated not in SURROUND_MARKS:
        return False, f'the stored {name} does not say it has Dolby Surround encoding'
    if stored is None or own is None:
        return False, 'the loudness could not be compared'
    if stored == SILENT and own != SILENT:
        return False, f'the stored {name} is silent where a mix made here is not'
    if stored != SILENT and own != SILENT and own - stored > MARGIN:
        return False, f'the stored {name} is {own - stored:.1f} LU quieter than a mix made here'
    return True, f'the stored {name} is not quieter than a mix made here'
